# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import os, re, json, hashlib, threading
from atelier.added_assets import recorded_file_type
from atelier.catalogue import catalogue
from atelier.config import ROOT, get_import_root, project_base, project_base_legacy, project_game_rel, validate_game_rel
from atelier.handlers import skinnames
from atelier.handlers.widget_colours import is_widget
from atelier.index import ensure_index, get_content_prefix, index_lookup, mount_join
from atelier.paths import skin_entries, skin_rel, game_rel_for_skin, pak_rel

def _imported_exists(game_rel, ext):
    """A project copy exists at the unique subfolder path, or at the legacy flat path (back-compat)."""
    return (ext == '.blend' and os.path.exists(project_base(game_rel)+'.mesh.json')) or (os.path.exists(project_base(game_rel) + ext)
            or os.path.exists(project_base_legacy(game_rel) + ext))

def _swatch_hex(rgba):
    """A colour as the editor shows it: the stored value divided by its HDR intensity, max(rgb, 1)."""
    r, g, b = rgba[:3]
    scale = max(r, g, b, 1)
    return '#' + ''.join(f'{round(min(1, max(0, v / scale)) * 255):02x}' for v in (r, g, b))

def _edited_colors(game_rel):
    """The project copy's colour parameters, read from its JSON (None when there is no copy)."""
    from atelier.handlers.material import _mat_params
    for base in (project_base(game_rel), project_base_legacy(game_rel)):
        try:
            with open(base + '.json', encoding='utf-8-sig') as f:
                return _mat_params(json.load(f))[0]
        except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError):
            continue
    return None

def _edited_swatches(game_rel, limit=6):
    """An edited material's colours for its card. Distinct colours only, in parameter order."""
    return material_swatches(_edited_colors(game_rel), limit)

def material_swatches(colours, limit=6):
    out = []
    for color in colours or []:
        value = _swatch_hex(color['rgba'])
        if value not in out:
            out.append(value)
        if len(out) == limit:
            break
    return out

def edited_colour_changes(game_rel, limit=6):
    """The colours an edit changed, as {name, before, after} in parameter order. Parameters are
    matched by name against the game's original, so a colour the edit left alone never shows as a
    change; one the original lacks has no before. Raises when the original cannot be read."""
    from atelier.handlers.material import read_material_original
    edited = _edited_colors(game_rel)
    if edited is None:
        return []
    original = {c['name']: _swatch_hex(c['rgba']) for c in read_material_original(game_rel).get('colors', [])}
    out = []
    for color in edited:
        after = _swatch_hex(color['rgba'])
        before = original.get(color['name'])
        if before != after:
            out.append({'name': color['name'], 'before': before, 'after': after})
        if len(out) == limit:
            break
    return out

# Paths (relative to Marvel/Content/Marvel/) where skin browsing is used
# (immediate children are char IDs, grandchildren are skin IDs navigated via _browse_skin).
HERO_PATHS = ["Characters"]

# Paths where 4-digit children = char IDs and 7-digit grandchildren = skin IDs for label display.
# Browsing inside these (at skin level) uses _browse_pak_level, not _browse_skin.
CHAR_LABEL_PATHS = ["Characters", "VFX/Materials/Characters"]

# Folders pinned to the top at the root level (in order).
ROOT_PINNED = ("characters", "vfx", "ui", "nameplates", "plugins", "marvel_lq")

# Nameplates are three separate assets that must ALL be replaced for one plate to change, and
# nothing in the tree says so: winterwintour found the blueprint node empty, ghostex101 and diiea
# both hunted for the files, and shafsta had to post the paths by hand. They live far apart under
# UI/Textures, so a curated section is the only place they can be seen together.
NAMEPLATE_PATHS = [
    ("UI/Textures/Show/NameplateFrame",  "In game — the plate shown over your head"),
    ("UI/Textures/Item/NameplateFrame",  "Cosmetic menu — the selection grid"),
    ("UI/Textures/Show/PlayerheadFrame", "Cropped icon — the round frame on your portrait"),
]

_HOME_CONTENT = None
_HOME_CONTENT_LOCK = threading.Lock()


def _home_content(labels=None):
    """What the loaded index can show, cached until that index is replaced: the lower-cased path of
    every folder with a listed asset beneath it at any depth, and whether the curated Nameplates
    section has content. A newly published label snapshot can make additional folders visible."""
    global _HOME_CONTENT
    index = ensure_index()
    labels = labels or None
    with _HOME_CONTENT_LOCK:
        if _HOME_CONTENT is not None and _HOME_CONTENT[0] is index and _HOME_CONTENT[1] is labels:
            return _HOME_CONTENT[2:]
        listed, nameplates = set(), False
        plate_prefixes = tuple(path.casefold() + '/' for path, _ in NAMEPLATE_PATHS)
        for game_rel, _container, _mount in index:
            if not game_rel.lower().endswith('.uasset'):
                continue
            path, _, name = game_rel.rpartition('/')
            lower = game_rel.casefold()
            if _indexed_file_type(name, path, _asset_label(game_rel, labels)) is None:
                continue
            folder = path.lower()
            while folder and folder not in listed:   # a folder already seen has its parents too
                listed.add(folder)
                folder = folder.rpartition('/')[0]
            if lower.startswith(plate_prefixes):
                nameplates = True
        _HOME_CONTENT = (index, labels, listed, nameplates)
        return listed, nameplates


def _project_folders(rel_path):
    """Lower-cased names of the folders directly under rel_path where the active project keeps a
    file. A project mirrors game paths, so this keeps a folder visible for an imported copy the
    index can't vouch for: one the game has since removed, or a texture imported through a material
    whose name isn't listed. A directory the project has emptied doesn't count."""
    try:
        with os.scandir(project_base(rel_path) if rel_path else get_import_root()) as found:
            folders = [entry for entry in found if entry.is_dir()]
    except (OSError, ValueError):
        return set()
    return {entry.name.lower() for entry in folders
            if any(files for _dir, _subdirs, files in os.walk(entry.path))}

def char_name(cid):
    return skinnames.char_name(cid) or f"Character {cid}"


def skin_name(sid):
    return skinnames.skin_name(sid) or sid


def token(game_rel):
    return hashlib.md5(game_rel.encode()).hexdigest()[:20]

def game_rel_from_token(tok):
    """Reverse-lookup game_rel from a token by scanning the active project (subfolder-mirrored)."""
    import atelier.asset_cache as _ac
    import_root = get_import_root()
    if not os.path.isdir(import_root): return None
    for dirpath, _dirs, files in os.walk(import_root):
        _dirs[:] = [d for d in _dirs if d not in ('.atelier', '.atelier-trash')]
        for fname in files:
            if not fname.endswith(".png"): continue
            gr = project_game_rel(os.path.join(dirpath, fname), import_root)
            if "/" not in gr and not os.path.isfile(project_base(gr, import_root) + '.asset.json'):
                gr = _ac.by_name(gr) or gr
            if token(gr) == tok:
                return gr
    return None

# Only these asset kinds are surfaced in the browser.
LISTED_FILE_TYPES = ("material", "texture", "vfx", "curve", "mesh", "widget")
# Editable non-texture assets persist as <basename>.json in the active project (textures use .png).
JSON_EDIT_TYPES = ("material", "curve", "vfx", "widget")

def _classify_file(name, rel_path=""):
    nl = name.lower()
    if nl.endswith(".uasset"): nl = nl[:-7]
    if nl.startswith("t_"):
        return "texture"
    if is_widget(nl):
        return "widget"
    # MPC_* = MaterialParameterCollection: UE's GLOBAL scalar/vector parameters, which is what a
    # skin's VFX glow colours are driven from (diiea, 1031306 — "global vector parameters"). Handled
    # by the VFX editor, so it rides the "vfx" type through browse/import/export rather than adding
    # a whole asset kind for one parameter list.
    if nl.startswith(("ns_", "fx_", "vfx_", "nfx_", "p_", "niagara_", "mpc_")):
        return "vfx"
    # C_* = CurveLinearColor, Curve_* = CurveVector/Float (confirmed via UAssetTool `detect`).
    if nl.startswith(("c_", "curve_")):
        return "curve"
    if nl.startswith("mi_"):
        return "material"
    # Renderable meshes (skeletal/static) — exclude skeleton/physics/anim helper assets.
    if nl.startswith(("sk_", "sm_")) and not any(s in nl for s in ("_skeleton", "physics", "_anim")):
        return "mesh"
    # Path-context fallback: anything sitting inside a Textures folder is a texture.
    if "/textures/" in ("/" + rel_path.lower() + "/"):
        return "texture"
    return "other"

def stock_texture_has_library_card(game_rel):
    """Use the Library's stock naming rules, not a material reference alone."""
    return _classify_file(game_rel.rsplit("/", 1)[-1], game_rel) == "texture"


def _asset_label(path, labels):
    # These are already virtual package paths from the index. Preserve their
    # exact basenames and mount roots instead of stripping soft-object suffixes.
    return labels.get(path.casefold().removesuffix('.uasset')) if path and labels else None


def _indexed_file_type(name, rel_path, label):
    """Keep editing routes for supported assets; reveal exact metadata-only package references."""
    if label and label['kind'] in ('emote', 'mvp'):
        return 'animation'
    kind = _classify_file(name, rel_path)
    if kind in LISTED_FILE_TYPES:
        return kind
    return 'other' if label else None


def project_file_type(game_rel):
    """Prefer recorded addition types and audio edit sidecars to game naming conventions."""
    added_type = recorded_file_type(game_rel)
    if added_type:
        return added_type
    if os.path.isfile(project_base(game_rel) + ".audio.json"):
        return "audio"
    normalized = game_rel.replace("\\", "/")
    return _classify_file(os.path.basename(normalized), os.path.dirname(normalized))

def _label_folder(rel_path, folder_name):
    """Return display label for folder_name found at rel_path under Marvel/Content/Marvel/."""
    if not rel_path and folder_name.lower() == "marvel_lq":
        # Its own root since v13 of the index. It used to be flattened onto the main tree, where
        # every LQ asset collided with its HQ twin and lost — so the node people were told to look
        # for could not appear even on an install that had one (fawnls, 2026-08-22).
        return "Marvel_LQ — the low-quality twin mount (UI mods may need this copy too)"
    if not rel_path and folder_name.lower() == "plugins":
        # Name the mount the way FModel does, so "Marvel/Plugins/MarvelGAS/..." from a guide or a
        # screenshot leads somewhere. shafsta's team-up ability icons were in here the whole time,
        # under a path that matched nothing anyone had been told to look for.
        return "Plugins — separately-mounted game content (MarvelGAS, …)"
    if rel_path in CHAR_LABEL_PATHS and re.match(r"^\d{4}$", folder_name):
        return f"{folder_name} — {char_name(folder_name)}"
    for hp in CHAR_LABEL_PATHS:
        m = re.match(rf"^{re.escape(hp)}/(\d{{4}})$", rel_path, re.IGNORECASE)
        if m and re.match(r"^\d{7}$", folder_name):
            sname  = skin_name(folder_name)
            suffix = folder_name[-3:]
            return f"{suffix} — Skin {suffix}" if sname == folder_name else f"{suffix} — {sname}"
    return folder_name

def _browse_pak_level(rel_path, labels=None):
    """List immediate children (folders AND asset files) at rel_path from the pak index.
    rel_path is virtual (relative to the content mount, e.g. 'UI/Textures/HeroGallery_V3')."""
    rel_path   = rel_path.strip("/")
    search_pfx = (rel_path.lower() + "/") if rel_path else ""

    # lower_name -> original_name. Memoised per index (index.children), so revisiting a level
    # costs a dict lookup instead of a walk of every indexed asset.
    from atelier.index import children
    folders, files = children(rel_path)
    listed = _home_content(labels)[0]
    in_project = _project_folders(rel_path)

    result = []
    for fname_lower in sorted(folders):
        if search_pfx + fname_lower not in listed and fname_lower not in in_project:
            continue
        fname = folders[fname_lower]
        label = _label_folder(rel_path, fname)
        child = f"{rel_path}/{fname}" if rel_path else fname
        item = {"type": "folder", "name": fname, "label": label, "rel_path": child}
        result.append(item)
    if not rel_path:
        pinned = [r for r in result if r["name"].lower() in ROOT_PINNED]
        others = [r for r in result if r["name"].lower() not in ROOT_PINNED]
        result = sorted(pinned, key=lambda r: ROOT_PINNED.index(r["name"].lower())) + others
    for name_lower in sorted(files):
        name = files[name_lower]
        gr = f"{rel_path}/{name}" if rel_path else name
        ft = _indexed_file_type(name, rel_path, _asset_label(gr, labels))
        if ft is None:
            continue
        read_only = ft not in LISTED_FILE_TYPES
        is_mat = ft == "material"
        imported = not read_only and _imported_exists(
            gr, ".blend" if ft == 'mesh' else ".json" if ft in JSON_EDIT_TYPES else ".png")
        result.append({
            "type":      "asset",
            "file_type": ft,
            "name":      name,
            "label":     name,
            "rel_path":  gr,
            "game_rel":  gr,
            "imported":  imported,
            "token":     token(gr) if imported else None,
            **({"read_only": True} if read_only else {}),
            **({"swatches": _edited_swatches(gr)} if is_mat and imported else {}),
        })
    return result

def _browse_skin(skin_id, subpath, labels=None):
    """Browse immediate children of subpath inside skin_id (unchanged traversal logic)."""
    entries = skin_entries(skin_id)
    subpath = subpath.strip("/")
    prefix  = (subpath + "/") if subpath else ""

    folders = {}
    files   = {}

    for pak_path, _cont in entries:
        rel = skin_rel(pak_path, skin_id)
        if not rel.lower().startswith(prefix.lower()):
            continue
        rest = rel[len(prefix):]
        if not rest:
            continue
        if "/" in rest:
            folder_name = rest.split("/")[0]
            folder_path = (prefix + folder_name).strip("/")
            folders[folder_name] = folder_path
        else:
            gr = game_rel_for_skin(skin_id, (prefix + rest).strip("/"))
            files[rest] = {"rel_path": (prefix + rest).strip("/"), "game_rel": gr}

    listed = _home_content(labels)[0]
    in_project = _project_folders(game_rel_for_skin(skin_id, subpath).rstrip("/"))

    result = []
    for name in sorted(folders, key=str.lower):
        if game_rel_for_skin(skin_id, folders[name]).lower() in listed or name.lower() in in_project:
            result.append({"type": "folder", "name": name, "label": name, "rel_path": folders[name]})
    for name in sorted(files, key=str.lower):
        td     = files[name]
        # By its folder, as every other listing classifies. The asset's own path would make one
        # named "Textures" a texture here, inside a folder _home_content counts as empty.
        gr = td["game_rel"]
        ft = _indexed_file_type(name, subpath, _asset_label(gr, labels))
        if ft is None:
            continue
        read_only = ft not in LISTED_FILE_TYPES
        is_mat = ft == "material"
        imported = not read_only and _imported_exists(
            gr, ".blend" if ft == 'mesh' else ".json" if ft in JSON_EDIT_TYPES else ".png")
        tok      = token(td["game_rel"]) if imported else None
        result.append({
            "type":      "asset",
            "file_type": ft,
            "name":      name,
            "label":     name,
            "rel_path":  td["rel_path"],
            "game_rel":  td["game_rel"],
            "imported":  imported,
            "token":     tok,
            **({"read_only": True} if read_only else {}),
            **({"swatches": _edited_swatches(td["game_rel"])} if is_mat and imported else {}),
        })
    return result

def _browse_nameplates():
    """The curated Nameplates section: the three real UI/Textures paths, side by side.

    Each entry is an ordinary folder pointing straight at its real location, so navigating in lands
    in the normal tree (breadcrumbs, import-all and thumbnails all keep working) — this only answers
    "where are they", which is the part that cost three people an afternoon each. A path the current
    paks don't have is listed anyway and said to be missing, because "it isn't there" is itself the
    answer to the question, and silently hiding it would recreate the empty node people reported."""
    from atelier.index import prefix_entries
    have = {rp for rp, _desc in NAMEPLATE_PATHS if prefix_entries(rp + "/")}
    out = []
    for rp, desc in NAMEPLATE_PATHS:
        missing = rp not in have
        out.append({"type": "folder", "name": rp.split("/")[-1],
                    "label": f"{desc}{' · not in your paks' if missing else ''}",
                    "rel_path": rp})
    return out

def _browse_game_dispatch(path, labels=None):
    """Unified browse entry point. path is relative to Marvel/Content/Marvel/."""
    path = (path or "").strip("/")
    if not path:
        _listed, nameplates = _home_content(labels)
        synthetic = {'nameplates'}
        res = [item for item in _browse_pak_level('', labels) if item['type'] != 'folder'
               or item['name'].casefold() not in synthetic]
        if nameplates:
            res.insert(0, {"type": "folder", "name": "Nameplates",
                           "label": "Nameplates (all three paths)", "rel_path": "Nameplates"})
        return res
    if path.lower() == "nameplates":
        return _browse_nameplates()
    for hp in HERO_PATHS:
        m = re.match(rf"^{re.escape(hp)}/(\d{{4}})/(\d{{7}})(?:/(.*))?$", path, re.IGNORECASE)
        if m:
            cid      = m.group(1)
            skin_id  = m.group(2)
            subpath  = (m.group(3) or "").strip("/")
            items    = _browse_skin(skin_id, subpath, labels)
            skin_pfx = f"{hp}/{cid}/{skin_id}"
            for item in items:
                if item["type"] == "folder":
                    item["rel_path"] = f"{skin_pfx}/{item['rel_path']}"
            return items
    return _browse_pak_level(path, labels)


def browse_dispatch(path):
    from atelier.added_assets import library_items
    from atelier.handlers.asset_labels import get_labels
    path = (path or '').strip('/')
    labels = get_labels(wait=False)
    items = _browse_game_dispatch(path, labels)
    existing = {item.get('rel_path', item.get('game_rel', '')).casefold() for item in items}
    items.extend(item for item in library_items(path) if item['rel_path'].casefold() not in existing)
    from atelier.handlers.hdr_texture import project_info as hdr_project_info
    result = [catalogue.decorate(item, asset_label=_asset_label(item.get('game_rel'), labels)) for item in items]
    for item in result:
        game_rel = item.get('game_rel')
        if game_rel and 'asset_path' not in item:
            filename = game_rel + '.uasset'
            indexed = index_lookup().get(filename.lower())
            if indexed:
                filename, _, mount = indexed
            else:
                mount = get_content_prefix(game_rel)
            item['asset_path'] = mount_join(mount, filename)
        if item.get('file_type') == 'texture' and item.get('imported'):
            item.update(hdr_project_info(project_base(game_rel)))
    return result

# ── kept for backwards compat (CLI / any callers) ────────────────────────────

def all_char_ids():
    from atelier.index import children
    return sorted(n for n in children("Characters")[0].values() if re.fullmatch(r"\d{4}", n))

def char_skin_ids(cid):
    from atelier.index import children
    return sorted(n.lower() for n in children(f"Characters/{cid}")[0].values()
                  if re.match(r"^\d{7}$", n))

_HERO_LABEL_RES = [re.compile(rf"^{re.escape(hp)}/(\d{{4}})/(\d{{7}})/", re.IGNORECASE)
                   for hp in CHAR_LABEL_PATHS]

def project_edits_in_folder(import_root, dirpath, files, game_rel=None):
    """Classify one folder without loading previews, catalogue labels or editor values."""
    import atelier.asset_cache as _ac
    filenames = set(files)
    for fname in sorted(files):
        fpath = os.path.join(dirpath, fname)
        if fname.endswith(('.asset.json', '.graft.json')):
            continue
        if fname.endswith('.audio.json'):
            gr = project_game_rel(fpath[:-len('.audio.json')] + '.wav', import_root)
            ext = '.audio.json'
        elif fname.endswith('.mesh.json'):
            gr=project_game_rel(fpath[:-len('.mesh.json')]+'.blend',import_root)
            ext='.blend'
        elif fname.endswith('.blend') and fname[:-len('.blend')]+'.mesh.json' in filenames:
            continue
        elif fname.endswith('.wav') and fname[:-len('.wav')]+'.audio.json' in filenames:
            continue
        elif fname.endswith(".png"):
            ext = ".png"
        elif fname.endswith(".blend.mat.json"):
            continue                                # meshedit's texture manifest, not an edit
        elif fname.endswith(".json"):
            ext = ".json"
        elif fname.endswith(".blend"):
            ext = ".blend"
        else:
            continue
        if not fname.endswith(('.mesh.json', '.audio.json')):gr = project_game_rel(fpath, import_root)
        added = os.path.basename(gr) + '.asset.json' in filenames
        if "/" not in gr and not added:
            gr = _ac.by_name(gr) or gr
        if game_rel is not None and gr != game_rel:
            continue
        name = os.path.basename(gr)
        added_type = recorded_file_type(gr, import_root) if added else None
        if ext == ".audio.json":
            ft = "audio"
        elif added_type:
            if ext != {'texture': '.png', 'material': '.json', 'mesh': '.blend'}[added_type]:
                continue
            ft = added_type
        elif ext == ".png":
            ft = "texture"
        elif ext == ".blend":
            ft = "mesh"                             # a Blender mesh edit awaiting build
            if _classify_file(name) != "mesh":
                continue
        else:
            ft = _classify_file(name)               # material | curve | vfx
            if ft not in JSON_EDIT_TYPES:
                continue
        yield gr, ft, fpath, ext


def all_imported(game_rel=None):
    """Walk the active project dir (subfolder-mirrored by game_rel) and return all imported assets.
    Files stored under a subfolder path carry their own game_rel; legacy flat files (no subfolder)
    are resolved through asset_cache by basename."""
    import atelier.project_meta as _pm
    from atelier.handlers.hdr_texture import project_info as hdr_project_info
    if game_rel is not None:
        validate_game_rel(game_rel)
    import_root = get_import_root()
    if not os.path.isdir(import_root): return []
    # Export options are invisible on the asset itself — a texture set to ship blank looks exactly
    # like one that ships normally — so the sidebar has to be able to mark them.
    all_opts = _pm.get_asset_opts(import_root)
    items = []
    if game_rel is None:
        folders = os.walk(import_root)
    else:
        # A completed import can return its tray entry without walking the whole
        # project or waiting for a second request behind other queued imports.
        parents = dict.fromkeys(os.path.dirname(base) for base in
                                (project_base(game_rel), project_base_legacy(game_rel)))
        folders = ((parent, [], os.listdir(parent)) for parent in parents if os.path.isdir(parent))
    for dirpath, _dirs, files in folders:
        # Atelier's own per-project bookkeeping, not user edits. Pruned by name rather than left
        # to _classify_file, which rejects "manifest"/"project" only by accident of prefix.
        _dirs[:] = [d for d in _dirs if d not in ('.atelier', '.atelier-trash')]
        for gr, ft, fpath, ext in project_edits_in_folder(import_root, dirpath, files, game_rel):
            name = os.path.basename(gr)
            cid = sid = None
            audio_extra = {}
            if ext == ".audio.json":
                try:
                    with open(fpath, encoding="utf-8") as af:
                        am = json.load(af)
                    if am.get("hero_id"):
                        cid = str(am["hero_id"])
                    # Raw media IDs repeat across languages. Keep the source
                    # recognisable in Review mod without creating a custom note.
                    media_id = str(am.get("media_id") or name)
                    name = am.get("label") or " · ".join(filter(None, (
                        am.get("group_label") or am.get("bank_stem"), am.get("locale"), f"#{media_id}",
                    )))
                    audio_extra = {
                        "audio_label": am.get("label") or "",
                        "audio_subtitle": am.get("subtitle") or "",
                        "audio_bank": am.get("bank_stem") or "",
                        "audio_locale": am.get("locale") or "",
                    }
                except Exception:
                    pass
            for hr in _HERO_LABEL_RES:
                m = hr.match(gr)
                if m:
                    cid, sid = m.group(1), m.group(2)
                    break
            try:
                stat = os.stat(fpath)
            except FileNotFoundError:
                # An external editor may replace the file while the tray is scanning.
                continue
            items.append(catalogue.decorate({
                "token": token(gr), "game_rel": gr, "name": name,
                "file_type": ft,
                "skin_id":   sid or "", "char_id": cid or "",
                "char_name": char_name(cid) if cid else "",
                "skin_name": skin_name(sid) if sid else "",
                "mtime": int(stat.st_mtime),
                "edit_version": f"{stat.st_mtime_ns}-{stat.st_size}",
                **({"preview_version": str(stat.st_mtime_ns)} if ext == ".png" else {}),
                "opts": all_opts.get(gr) or {},
                **audio_extra,
                **(hdr_project_info(fpath[:-4]) if ext == '.png' else {}),
            }))
    # A Blender import can publish new images during the walk. Read their
    # initial exclusions after discovery, under the project metadata lock.
    deselected = _pm.get_deselected(import_root)
    for item in items:
        item['selected'] = item['game_rel'] not in deselected
    return items
