# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import os, json, shutil, stat, tempfile, threading, hashlib, copy
from collections import Counter
from functools import lru_cache
from pathlib import Path
from struct import error as StructError
from atelier.path_safety import ordinary_location
from atelier.added_assets import recorded_file_type
from atelier.storage import atomic_json, publish_files, publish_project_json
from atelier.config import (WORK_IMPORT_ROOT, PAKS, USMAP, _CACHE, CACHE_3DVIEW, get_import_root, validate_game_rel,
                            project_base, project_base_legacy)
from atelier.tools import reuse_json_worker, uat
from atelier import jobs
from atelier.paths import pak_game_path
from atelier.unreal_refs import link_replacement_import

_original_lock = threading.Lock()
_SOURCE_KEY = "_atelier_material_source"
_PARENT_KEY = "_atelier_material_parent"
_DIFFUSE_KEY = "_atelier_replacement_diffuse"
_MOD_TEXTURES_KEY = "_atelier_mod_textures"
_MOD_LAYOUT_KEY = "_atelier_mod_layout"
_PRIVATE_KEY = "_atelier_private_texture_owners"

def is_material(path_or_name):
    name = os.path.basename(path_or_name)
    # The indexed game paths include .uasset. Added asset records use extensionless paths.
    kind = recorded_file_type(os.fspath(path_or_name)) if not name.lower().endswith('.uasset') else None
    return kind == 'material' if kind else name.upper().startswith("MI_")

def _f(x):
    try: return float(x)
    except (TypeError, ValueError): return 0.0

def _gn(lst, n):
    for p in lst or []:
        if isinstance(p, dict) and p.get("Name") == n: return p
    return None

def _ex_props(e): return e.get("Data") or e.get("Value") or []

class UndecodedMaterial(RuntimeError):
    pass

def _undecoded(d):
    """When the mapping file is older than the game (after each update, until a newer mapping is
    downloaded and Atelier restarts), to_json falls back to an opaque RawExport whose parameter
    lists are unreadable: edits to it were dropped while the save reported success."""
    exports = d.get("Exports") or [{}]
    return "RawExport" in str(exports[0].get("$type", ""))

def _holds_nothing(d):
    """An undecoded copy carries no edits, only vanilla bytes, unless it records a replacement."""
    return _undecoded(d) and not d.get(_SOURCE_KEY) and not d.get(_PARENT_KEY)

def _check_material_path(game_rel):
    """A project path also keys material settings. Never accept a second spelling."""
    from atelier.unreal_names import is_windows_device_name
    parts = validate_game_rel(game_rel)
    if ("\\" in game_rel or parts[0].casefold() == ".atelier" or "." in parts[-1]
            or any(is_windows_device_name(part.split(".", 1)[0]) for part in parts)):
        raise ValueError("Use the material's exact browser path.")


def _require_material_owner(document, game_rel):
    """An explicit package or object identity must agree, even at a root-level path."""
    folder = document.get("FolderName")
    exports = document.get("Exports") or [{}]
    name = exports[0].get("ObjectName")
    # The index gives plugins and the low-quality mount their own browser roots.
    package = "/Game/Marvel/" + game_rel
    if game_rel.startswith("Plugins/"):
        package = game_rel.removeprefix("Plugins")
    elif game_rel.startswith("Marvel_LQ/"):
        package = "/Game/" + game_rel
    # Early projects may have neither identity. A donor snapshot is retargeted
    # to the edited package, so its source marker is independent of this check.
    if ((folder and folder != "None" and folder != package)
            or (name and name != game_rel.rsplit("/", 1)[-1])):
        raise ValueError("This material file belongs to a different package. "
                         "Check its original path before editing.")


def _stale_copy(path, *, legacy_for=None):
    try:
        with open(path, encoding="utf-8-sig") as stream:
            document = json.load(stream)
    except (OSError, ValueError):
        return False  # Unreadable copies keep reporting their own error to the caller.
    if legacy_for is not None:
        _require_material_owner(document, legacy_for)
    return _holds_nothing(document)

def _require_decoded(d, game_rel):
    """Refuse a material UAssetTool could not decode, instead of editing or shipping nothing."""
    if _undecoded(d):
        raise UndecodedMaterial(
            f"{os.path.basename(game_rel)} can't be read with the current mapping file "
            f"({os.path.basename(USMAP) or 'none'}), which is older than this game update, so nothing "
            "was changed. Atelier downloads a newer mapping when one is published; restart Atelier "
            "after it has.")
    return d

def _mat_pname(entry):
    pinfo = _gn(entry["Value"], "ParameterInfo")
    return (_gn(pinfo["Value"], "Name") or {}).get("Value") if pinfo else None

def _mat_color(entry):
    pv = _gn(entry["Value"], "ParameterValue"); v = pv.get("Value") if pv else None
    if (isinstance(v, list) and v and isinstance(v[0], dict)
            and isinstance(v[0].get("Value"), dict) and "R" in v[0]["Value"]):
        return v[0]["Value"]
    return None

def _mat_params(d, *, precision=5):
    number = lambda value: _f(value) if precision is None else round(_f(value), precision)
    ex = d["Exports"][0]
    vp = _gn(_ex_props(ex), "VectorParameterValues")
    sp = _gn(_ex_props(ex), "ScalarParameterValues")
    colors, scalars = [], []
    for e in (vp or {}).get("Value") or ():
        nm = _mat_pname(e); lc = _mat_color(e)
        if nm and lc: colors.append({"name": nm, "rgba": [number(lc[k]) for k in "RGBA"]})
    for e in (sp or {}).get("Value") or ():
        nm = _mat_pname(e); pv = _gn(e["Value"], "ParameterValue")
        if nm and pv is not None and not isinstance(pv.get("Value"), (list, dict)):
            scalars.append({"name": nm, "value": number(pv.get("Value"))})
    return colors, scalars

def texture_slots(d):
    """{slot: {entry, value, import, package, game_rel, class}} for the MI's texture params
    (BaseColor/Normal/ORM/…), resolved through the Imports table. Each TextureParameterValue's
    ParameterValue is an import link (negative index); that import's outer Package holds the
    /Game/Marvel/… path → storage-relative game_rel. `entry`/`value` are the live JSON nodes, so a
    caller can repoint the slot (custom_texture does); only slots under /Game/Marvel are listed."""
    ex = d["Exports"][0]
    tp = _gn(_ex_props(ex), "TextureParameterValues")
    imports = d.get("Imports", [])
    out = {}
    for e in (tp or {}).get("Value", []):
        nm = _mat_pname(e)
        pv = _gn(e["Value"], "ParameterValue")
        idx = pv.get("Value") if pv else None
        if not nm or not isinstance(idx, int) or idx >= 0:
            continue
        ii = -idx - 1
        if not (0 <= ii < len(imports)):
            continue
        from atelier.unreal_refs import imported_package
        package = imported_package(d, idx)
        if package:
            pkg_import, game_rel = package
            out[nm] = {"entry": e, "value": pv, "import": imports[ii], "package": pkg_import,
                       "game_rel": game_rel,
                       "class": imports[ii].get("ClassName") or ""}
    return out

def unique_texture_slots(document, owner):
    """A repeated name (for example on two layers) is not a unique slot."""
    export = _material_export(document, owner)
    if export is not document["Exports"][0]:
        raise ValueError("The first export is not the selected material.")
    array = _gn(_ex_props(export), "TextureParameterValues") or {}
    counts = Counter((_mat_pname(entry) or "").casefold() for entry in array.get("Value") or [])
    slots = texture_slots(document)
    if any(counts[name.casefold()] != 1 for name in slots):
        raise ValueError("The material has ambiguous texture parameters.")
    return slots


def texture_slot_path(slot, *, unresolved=False):
    """retoc reports an import as Object when the package has disappeared."""
    if not slot or (slot["class"] != "Texture2D" and not (unresolved and slot["class"] == "Object")):
        return None
    path = slot["game_rel"]
    if (slot["import"]["ObjectName"] == path.rsplit("/", 1)[-1]
            and slot["package"]["ClassName"] == "Package" and not slot["package"]["OuterIndex"]):
        return path
    return None


def _mat_textures(d):
    """{slot: game_rel} for the MI's texture params — see texture_slots."""
    return {slot: s["game_rel"] for slot, s in texture_slots(d).items()}


def _base_colour_slot(d, preferred=""):
    from atelier.handlers.meshmat import texture_role

    primary, inferred = [], []
    for name, slot in texture_slots(d).items():
        if slot["class"] != "Texture2D":
            continue
        role = texture_role(name)
        if role == "basecolor":
            primary.append((name, slot))
        elif role is None and slot["game_rel"].casefold().endswith("_d"):
            inferred.append((name, slot))
    matching = [candidate for candidate in primary + inferred if candidate[0].casefold() == preferred.casefold()]
    candidates = matching or primary or inferred
    if len(candidates) != 1:
        return None
    name, slot = candidates[0]
    # The editor's name-keyed lookup collapses parameters that share a name across layers.
    prop = _gn(_ex_props(d["Exports"][0]), "TextureParameterValues")
    if sum((_mat_pname(entry) or "").casefold() == name.casefold() for entry in prop["Value"]) != 1:
        return None
    return name, slot


def _has_project_diffuse(game_rel):
    if os.path.isfile(project_base(game_rel) + ".png"):
        return True
    legacy = project_base_legacy(game_rel)
    if not os.path.isfile(legacy + ".png") or os.path.isfile(legacy + ".asset.json"):
        return False
    from atelier.asset_cache import by_name
    from atelier.index import by_basename

    name = os.path.basename(game_rel)
    owner = by_name(name)
    if owner:
        return owner.casefold() == game_rel.casefold()
    matches = by_basename(name)
    return len(matches) == 1 and matches[0].casefold() == game_rel.casefold()


def _mat_surface(d):
    """Display metadata only; never rewrite the game's cooked shader or its parameters.

    Rivals serializes the instance's base property values alongside its overrides.
    Keep its blend mode, mask threshold and sidedness instead of treating every
    glTF material as an opaque surface. Shader-specific effects remain an approximation.
    """
    props = _ex_props(d["Exports"][0])
    overrides = _gn(props, "BasePropertyOverrides") or {}
    values = {p.get("Name"): p.get("Value") for p in overrides.get("Value", [])}
    scalar = {p["name"].lower(): p["value"] for p in _mat_params(d)[1]}
    parent = _gn(props, "Parent") or {}
    idx = parent.get("Value")
    imports = d.get("Imports", [])
    parent_name = imports[-idx-1].get("ObjectName", "") if isinstance(idx, int) and -len(imports) <= idx < 0 else ""
    from atelier.unreal_refs import imported_package
    package = imported_package(d, idx) if isinstance(idx, int) and -len(imports) <= idx < 0 else None
    blend = str(values.get("BlendMode") or "")
    if not blend:
        blend = "BLEND_Translucent" if "translucent" in parent_name.lower() else "BLEND_Opaque"
    return {"blend_mode": blend, "two_sided": bool(values.get("TwoSided", False)),
            "opacity": max(0.0, min(1.0, float(scalar.get("opacitymultiplier", scalar.get("opacity", 1.0))))),
            "mask_clip": max(0.0, min(1.0, _f(values.get("OpacityMaskClipValue", .3333)))),
            "parent": parent_name, "parent_path": package[1] if package else None}

def _mat_texture_classes(d):
    """{slot: UE class name} ('Texture2D', 'TextureCube', …) — only Texture2D slots can take a
    custom texture, and the editor says so instead of offering a button that would fail."""
    return {slot: s["class"] for slot, s in texture_slots(d).items()}

def _apply_mat_edits(d, colors, scalars, *, from_editor=False):
    from atelier.properties import mark_changed
    from atelier.handlers import material_rebuild

    def changed(previous, submitted):
        # Both the native inspector and _mat_params show five decimal places.
        # Keep the raw cooked component (including signed zero) on a round-trip.
        if not from_editor:
            return True
        original = _f(previous)
        return (submitted != round(original, 5)
                and material_rebuild._float_bytes(original) != material_rebuild._float_bytes(submitted))

    ex = d["Exports"][0]
    if from_editor:
        material_rebuild.validate_named_edits(ex, colors, scalars)
    applied = False
    vp = _gn(_ex_props(ex), "VectorParameterValues")
    sp = _gn(_ex_props(ex), "ScalarParameterValues")
    for e in (vp or {}).get("Value") or ():
        nm = _mat_pname(e)
        if nm in colors:
            lc = _mat_color(e)
            if lc:
                edits = {k: value for k, value in zip("RGBA", map(float, colors[nm]), strict=True)
                         if k not in lc or changed(lc[k], value)}
                if edits:
                    mark_changed(e, _gn(e["Value"], "ParameterValue"))
                    lc.update(edits)
                    applied = True
    for e in (sp or {}).get("Value") or ():
        nm = _mat_pname(e)
        if nm in scalars:
            pv = _gn(e["Value"], "ParameterValue")
            if pv is not None and changed(pv.get("Value"), float(scalars[nm])):
                mark_changed(e, pv)
                pv["Value"] = float(scalars[nm])
                applied = True
    return applied

def mat_json(game_rel, out_dir=None, prefer_exact=False, *, inspect=False):
    """Read project material JSON or publish one validated conversion per asset."""
    from atelier.inflight import key_lock
    with key_lock('material-json', os.path.realpath(out_dir or get_import_root()), game_rel):
        return _mat_json(game_rel, out_dir, prefer_exact, inspect=inspect)


def _mat_json(game_rel, out_dir=None, prefer_exact=False, *, inspect=False):
    """Extract the MI + convert to JSON as <basename>.json. Returns the json path.
    The active project dir always takes priority (edits/explicit imports live there); if no
    project copy exists, the JSON is produced in out_dir (defaults to the project dir — the
    explicit import/edit flows). Pass out_dir=CACHE_3DVIEW for viewport-only reads that shouldn't
    pollute the project folder."""
    from atelier.handlers.texture import ensure_work_base
    import_root = get_import_root()
    change = _project_document(import_root, game_rel, inspect=inspect)
    target = str(Path(import_root) / change["path"])
    if change["before"] is not None and not _holds_nothing(change["data"]):
        return target
    # A stale RawExport carries no edits. Only an explicit import may repair it in place.
    cache_only = out_dir is not None and Path(out_dir) == Path(CACHE_3DVIEW)
    repair = change["before"] is not None and not cache_only
    project = repair or out_dir is None or Path(out_dir).resolve() == Path(import_root)
    jp = target if project else project_base(game_rel, out_dir) + ".json"
    if not project and _ordinary_file(Path(jp), host_root=out_dir) and not _stale_copy(jp, legacy_for=game_rel):
        return jp

    def publish(source, *, cached=False):
        data = json.loads(Path(source).read_bytes())
        _require_material_owner(data, game_rel)
        _require_decoded(data, game_rel)
        if project:
            change["data"] = data
            _publish_document(import_root, game_rel, change)
        else:
            jobs.checkpoint()
            if cached:
                atomic_json(jp, data)
            else:
                os.replace(source, jp)
        return jp

    if not cache_only and change["before"] is None:
        # Reuse stock from the viewport without exposing a half-written project document.
        cached = Path(project_base(game_rel, CACHE_3DVIEW) + ".json")
        if _ordinary_file(cached, host_root=CACHE_3DVIEW) and not _stale_copy(cached, legacy_for=game_rel):
            return publish(cached, cached=True)
    # One extractor for every handler: it picks retoc or UAssetTool per host and records the
    # asset cache itself (texture.ensure_work_base).
    work_base = ensure_work_base(game_rel,**({'prefer_exact':True} if prefer_exact else {}))
    if not work_base or not os.path.exists(work_base + ".uasset"):
        from atelier.handlers.texture import missing_reason as TX_missing_reason
        raise RuntimeError(TX_missing_reason(game_rel, "material"))
    sub = os.path.dirname(jp)                         # the game_rel subfolder under out_dir
    os.makedirs(sub, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.material-', dir=sub) as scratch:
        result = uat(["to_json", os.path.abspath(work_base + ".uasset"), USMAP, os.path.abspath(scratch)])
        if result.returncode != 0:
            raise RuntimeError("Material conversion failed. Check the mapping file and try again.")
        converted = os.path.join(scratch, os.path.basename(jp))
        if not os.path.exists(converted): raise RuntimeError("to_json produced no JSON")
        return publish(converted)

def read_material(game_rel, cache_only=False, *, bounded=False):
    """{colors:[{name,rgba}], scalars:[{name,value}], textures:{slot:game_rel}} for an MI instance.
    cache_only=True routes any freshly-extracted JSON into CACHE_3DVIEW instead of the project
    folder — used by the 3D viewport's automatic per-mesh material reads."""
    if bounded and not cache_only:
        raise ValueError("A bounded material read cannot import a project document.")
    if cache_only:
        _check_material_path(game_rel)
        native = _import_parameters(game_rel)
        if native is not None:
            return native
        if bounded:
            saved = _project_document(get_import_root(), game_rel, inspect=True)["data"]
            if saved is not None and not _holds_nothing(saved):
                return _parameters(_require_decoded(saved, game_rel))
            return _coverage_parameters(game_rel)
    path = mat_json(game_rel, out_dir=CACHE_3DVIEW if cache_only else None, prefer_exact=cache_only, inspect=True)
    with open(path, encoding="utf-8-sig") as stream:
        d = json.load(stream)
    _require_material_owner(d, game_rel)
    return _parameters(_require_decoded(d, game_rel))


def _parameters(d):
    colors, scalars = _mat_params(d)
    return {"colors": colors, "scalars": scalars, "textures": _mat_textures(d), "surface": _mat_surface(d),
            "texture_classes": _mat_texture_classes(d), "material_source": d.get(_SOURCE_KEY, ""),
            "material_parent": d.get(_PARENT_KEY, "")}


def _import_parameters(game_rel, original=False):
    from atelier import import_server
    if not import_server.available():
        return None
    from atelier.added_assets import source_base
    if source_base(game_rel):
        return None
    if not original and (os.path.isfile(project_base(game_rel)+'.json')
                         or os.path.isfile(project_base_legacy(game_rel)+'.json')):
        return None  # Saved edits and donor snapshots always win over vanilla data.
    try:
        return import_server.material(game_rel)
    except import_server.ImportError:
        return None  # Unsupported material layouts retain the exact editor reader.

def _original_document(game_rel):
    """Read a pristine document without creating, changing or resetting a project copy.

    mat_json() deliberately prioritizes project edits, even for cache-only reads, so
    original comparison must use the vanilla viewport cache/extractor directly.
    Native output is parsed before atomic publication; failure keeps every existing
    project file and cache entry intact, and the next request can retry.
    """
    from atelier.handlers.texture import ensure_work_base, missing_reason
    from atelier.tools import tex_semaphore

    from atelier.added_assets import source_base
    added = source_base(game_rel)
    if added:
        # Added packages may share a path in different projects; their originals are project-owned.
        from atelier.added_assets import _read_package
        with tempfile.TemporaryDirectory(prefix='atelier-added-material-') as temporary:
            return _read_package(added, temporary)

    jp = project_base(game_rel, CACHE_3DVIEW) + ".json"

    def read(path):
        with open(path, encoding="utf-8-sig") as stream:
            data = json.load(stream)
        _require_decoded(data, game_rel)
        _mat_params(data)  # validate before cache publication
        _mat_textures(data)
        return data

    # One original conversion at a time prevents duplicate work and same-asset
    # races without an unbounded table of per-asset locks.
    with _original_lock:
        if os.path.isfile(jp):
            try:
                return read(jp)
            except (json.JSONDecodeError, KeyError, IndexError, TypeError, UndecodedMaterial):
                pass  # An incomplete or undecoded old cache can be repaired after a successful decode.
        with tex_semaphore:
            work_base = ensure_work_base(game_rel)
            if not work_base or not os.path.isfile(work_base + ".uasset"):
                raise RuntimeError(missing_reason(game_rel, "material"))
            os.makedirs(CACHE_3DVIEW, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix=".material-original-", dir=CACHE_3DVIEW) as temporary:
                result = uat(["to_json", os.path.abspath(work_base + ".uasset"), USMAP,
                              os.path.abspath(temporary)])
                if result.returncode != 0:
                    raise RuntimeError("Could not read original material: " +
                                       ((result.stderr or result.stdout or "to_json failed").strip()[-500:]))
                output = os.path.join(temporary, os.path.basename(jp))
                if not os.path.isfile(output):
                    raise RuntimeError("Original material conversion produced no JSON")
                data = read(output)
                atomic_json(jp, data)
                return data


def read_material_original(game_rel, *, bounded=False):
    """Original comparison bypasses saved edits, including a replacement's donor snapshot."""
    native = _import_parameters(game_rel, original=True)
    if native is not None:
        return native
    if bounded:
        return _coverage_parameters(game_rel)
    d = _original_document(game_rel)
    colors, scalars = _mat_params(d)
    return {"colors": colors, "scalars": scalars, "textures": _mat_textures(d), "surface": _mat_surface(d)}


@lru_cache(maxsize=128)
def _indexed_parameters(game_rel, container, mount, revision):
    """Up to 8 MiB of compact stock parameters. Failed conversions remain retryable."""
    from atelier import asset_evidence
    document = read_indexed_material_document(game_rel, container, mount)
    _require_material_owner(document, game_rel)
    raw = json.dumps(_parameters(document), allow_nan=False, separators=(',', ':')).encode()
    if len(raw) > 65536:
        raise ValueError("The material parameters are too large for this review.")
    if asset_evidence.reader_revision() != revision:
        raise ValueError("The installed material changed. Refresh the review.")
    jobs.checkpoint()
    return raw


def _coverage_parameters(game_rel):
    """Fallback for unsupported native reads. Never open the entire installation to find a slot."""
    from atelier import asset_evidence, index
    from atelier.inflight import key_lock
    _check_material_path(game_rel)
    path = game_rel + '.uasset'
    with key_lock('coverage-material', game_rel):
        revision = asset_evidence.reader_revision()
        entry = index.index_lookup().get(path.casefold())
        if (not entry or entry[0] != path or entry[2] != 'Marvel/Content/Marvel/' or
                not isinstance(entry[1], str) or not entry[1].lower().endswith('.utoc')):
            raise ValueError("The material has no exact mounted package.")
        raw = _indexed_parameters(game_rel, entry[1], entry[2], revision)
        return json.loads(raw)


def _material_container_stamp(source):
    paths = (source, source.with_suffix('.ucas'))
    return tuple((info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
                 for info in (path.stat() for path in paths))


def _indexed_material_source(source, game_rel, mount, expected=None):
    """Check the exact directory entry in the selected TOC and fingerprint its payload."""
    import io_lib
    from atelier.index import _virtual_path

    try:
        stamp = _material_container_stamp(source)
        toc = io_lib.parse_toc(source)
        entries = io_lib.parse_dir_index(toc)
    except (OSError, IndexError, ValueError, StructError) as error:
        raise ValueError(f'Indexed source container {source.name} is unavailable or unreadable. '
                         'Check the scratch Paks and key, then restart the scratch server.') from error
    matches = [(path, i) for path, i in entries if _virtual_path(path) == (game_rel + '.uasset', mount)]
    if len(matches) != 1:
        raise ValueError(f'Indexed source container {source.name} lacks a unique exact mounted material '
                         f'entry for {game_rel}. Restart the scratch server with the matching Paks.')
    path, i = matches[0]
    if expected is not None:
        # The source can change between the review and conversion, even
        # when the directory and selected package ID stay the same.
        chunk = toc.chunk_ids[i]
        size = toc.offlen[i][1]
        if (chunk[-1] != 1 or not 0 < size <= 128 << 20
                or int.from_bytes(chunk[:8], 'little') != int(expected[0], 16)):
            raise ValueError('The reviewed material package changed.')
        raw = io_lib.read_chunk(toc, str(source.with_suffix('.ucas')), i)
        if len(raw) != size or hashlib.sha256(raw).hexdigest() != expected[1]:
            raise ValueError('The reviewed material contents changed.')
    return path, stamp


def _extract_indexed_material(source, raw_path, game_rel, mount, temporary):
    import io_lib
    from atelier import hostos
    from atelier.config import get_aes_key
    from atelier.handlers.texture import _uat_candidates, prefers_retoc
    from atelier.index import mount_join
    from atelier.tools import container_retoc, retoc_key_invocation, retoc_unpack_failures

    # Give each extractor only the selected container and the optional global
    # script metadata. A Paks-directory sweep could otherwise select another asset.
    metadata = temporary / 'metadata'
    metadata.mkdir()
    global_toc = source.with_name('global.utoc')
    has_global = global_toc.is_file() and global_toc.with_suffix('.ucas').is_file()
    if has_global:
        toc = io_lib.parse_toc(global_toc)
        # The UE5 ExportBundleData chunk type carries cooked asset packages.
        if any(chunk[-1] == 1 for chunk in toc.chunk_ids):
            raise ValueError('The global metadata container has asset packages. Check the scratch source Paks.')
    is_patch = source.name.lower().endswith('_p.utoc')
    if prefers_retoc():
        if has_global:
            for path in (global_toc, global_toc.with_suffix('.ucas')):
                # Keep scratch link-free even if the client kills an active read.
                shutil.copyfile(path, metadata / path.name)
        output = temporary / 'retoc'
        reader = container_retoc()
        key_args, env = retoc_key_invocation(reader, get_aes_key())
        args = [reader, *key_args, 'unpack', str(source), '--filter',
                raw_path, '--game-paks-dir', str(metadata), '-o', str(output)]
        try:
            kwargs = {"capture_output": True, "text": True}
            if env is not None:
                kwargs["env"] = env
            result = hostos.run_exe(args, **kwargs)
        except OSError:
            pass  # The legacy reader below still uses only the selected container.
        else:
            if result.returncode == 0 and not retoc_unpack_failures((result.stdout or '') + (result.stderr or '')):
                for base in _uat_candidates(game_rel, mount, is_patch, output):
                    if os.path.isfile(base + '.uasset'):
                        return base

    empty = temporary / 'legacy-input'
    empty.mkdir()
    output = temporary / 'legacy'
    args = ['extract_iostore_legacy', str(empty), str(output), '--mod', str(source),
            '--filter', mount_join(mount, game_rel) + '.uasset']
    if has_global:
        args += ['--global', str(global_toc)]
    result = uat(args)
    if result.returncode == 0:
        for base in _uat_candidates(game_rel, mount, is_patch, output):
            if os.path.isfile(base + '.uasset'):
                return base
    raise ValueError(f'Could not extract {game_rel} from indexed source container {source.name}. '
                     'Check the pinned native tools and matching source files.')


def _indexed_material(game_rel, container, mount, expected=None):
    """Decode exactly one indexed package, bypassing project and viewport caches."""
    from atelier.added_assets import _read_package
    from atelier.tools import tex_semaphore

    validate_game_rel(game_rel)
    if (len(validate_game_rel(container)) != 1 or not container.lower().endswith(".utoc")
            or "\\" in game_rel):
        raise ValueError("Choose an exact indexed material and container.")
    source = (Path(PAKS) / container).absolute()
    os.makedirs(CACHE_3DVIEW, exist_ok=True)
    with jobs.cancellable_lock(tex_semaphore), tempfile.TemporaryDirectory(
            prefix='.indexed-material-', dir=CACHE_3DVIEW) as directory:
        temporary = Path(directory)
        raw_path, stamp = _indexed_material_source(source, game_rel, mount, expected)
        jobs.checkpoint()
        base = _extract_indexed_material(source, raw_path, game_rel, mount, temporary)
        jobs.checkpoint()
        document = _read_package(base, temporary / 'json')
        jobs.checkpoint()
        try:
            unchanged = _material_container_stamp(source) == stamp
        except OSError:
            unchanged = False
        if not unchanged:
            raise ValueError(f'Indexed source container {container} changed during inspection. '
                             'Restart the scratch server once the source is stable.')
    try:
        export = _material_export(document, game_rel)
    except ValueError as error:
        raise ValueError("The indexed package does not contain the requested MaterialInstanceConstant.") from error
    _require_decoded({"Exports": [export]}, game_rel)
    return document, export


def read_indexed_material_document(game_rel, container, mount, *, expected=None):
    """Return the full document only if the editor addresses the selected export."""
    document, export = _indexed_material(game_rel, container, mount, expected)
    if export is not document["Exports"][0]:
        raise ValueError("The first export is not the selected material.")
    return document


def read_indexed_material_parameters(game_rel, container, mount):
    """Read only authored parameters from the indexed cooked material instance."""
    _, export = _indexed_material(game_rel, container, mount)
    return _mat_params({"Exports": [export]}, precision=None)


def _material_path(game_rel, *, allow_base=False):
    """Accept a browser path or a copied UE object/package path, never a filesystem path."""
    from atelier.index import get_content_prefix
    if not isinstance(game_rel, str):
        raise ValueError("Choose a material path")
    gr = game_rel.strip().replace("\\", "/")
    if gr.startswith("/Game/Marvel/"):
        gr = gr[len("/Game/Marvel/"):]
    if gr.lower().endswith(".uasset"):
        gr = gr[:-7]
    elif "." in gr.rsplit("/", 1)[-1]:
        package, obj = gr.rsplit(".", 1)
        if obj == package.rsplit("/", 1)[-1]:
            gr = package
    validate_game_rel(gr)
    name = os.path.basename(gr).upper()
    if not (is_material(gr) or allow_base and name.startswith("M_")) or "." in name:
        raise ValueError("Choose a material" if allow_base else "Choose a material instance")
    # These are the package paths understood by the material/texture readers.
    if gr.casefold().startswith(("plugins/", "marvel_lq/")) or \
            get_content_prefix(gr).rstrip("/").casefold() != "marvel/content/marvel":
        raise ValueError("Choose a material from the main game content")
    return gr


def _material_export(d, game_rel):
    tops = [e for e in d.get("Exports", [])
            if not e.get("OuterIndex") and e.get("ObjectName") == os.path.basename(game_rel)]
    if len(tops) != 1:
        raise ValueError("Material must have one matching top-level export")
    index = tops[0].get("ClassIndex")
    imports = d.get("Imports", [])
    if not isinstance(index, int) or index >= 0 or -index > len(imports) or \
            imports[-index - 1].get("ObjectName") != "MaterialInstanceConstant":
        raise ValueError("Only MaterialInstanceConstant assets can be used as replacements")
    return tops[0]


def _retarget_material(d, source, target):
    """Keep the entire donor (including shader data and import indices); rename only its identity."""
    ex = _material_export(d, source)
    ex["ObjectName"] = os.path.basename(target)
    old, new = "/Game/Marvel/" + source, "/Game/Marvel/" + target
    # Exact package/object self references only. Never rewrite the donor character's
    # texture/parent paths: those must continue to resolve to the installed game assets.
    def visit(value):
        if isinstance(value, str):
            if value == old:
                return new
            obj = old + "." + os.path.basename(source)
            if value == obj or value.startswith(obj + ":"):
                return new + "." + os.path.basename(target) + value[len(obj):]
        elif isinstance(value, list):
            return [visit(v) for v in value]
        elif isinstance(value, dict):
            return {k: visit(v) for k, v in value.items()}
        return value
    d = visit(d)
    from atelier.unreal_names import add_names
    add_names(d, os.path.basename(target), new)
    if isinstance(d.get("FolderName"), str) and d["FolderName"].startswith("/"):
        d["FolderName"] = new
    return d


def _check_replacement_parents(d, source, target):
    """Overriding an ancestor of the donor would make its parent chain recursive."""
    visited = {source.casefold()}
    while True:
        ex = _material_export(d, source)
        parent = _gn(_ex_props(ex), "Parent")
        idx = (parent or {}).get("Value")
        imports = d.get("Imports", [])
        if not isinstance(idx, int) or idx >= 0:
            return
        if -idx > len(imports):
            raise ValueError("Material has an invalid parent reference")
        imp = imports[-idx - 1]
        outer = imp.get("OuterIndex")
        if not isinstance(outer, int) or outer >= 0 or -outer > len(imports):
            raise ValueError("Material has an invalid parent package")
        package = imports[-outer - 1].get("ObjectName", "")
        if package.casefold() == ("/Game/Marvel/" + target).casefold():
            raise ValueError("This source inherits from the target material. Choose a source with a different parent chain.")
        if imp.get("ClassName") != "MaterialInstanceConstant":
            return
        source = _material_path(package)
        if source.casefold() in visited or len(visited) >= 64:
            raise ValueError("Source material has a recursive or excessively deep parent chain")
        visited.add(source.casefold())
        d = _original_document(source)


def _parent_class(game_rel):
    """Verify the new parent exists and is a material, rather than trusting its filename."""
    d = _original_document(game_rel)
    exports = [e for e in d.get("Exports", [])
               if not e.get("OuterIndex") and e.get("ObjectName") == os.path.basename(game_rel)]
    imports = d.get("Imports", [])
    index = exports[0].get("ClassIndex") if len(exports) == 1 else None
    if type(index) is not int or not -len(imports) <= index < 0:
        raise ValueError("Parent must have one matching material export")
    kind = imports[-index-1].get("ObjectName")
    if kind not in ("Material", "MaterialInstanceConstant"):
        raise ValueError("Parent must be a material or material instance")
    return kind


def _set_material_parent(d, target, parent, kind):
    """Append isolated imports so texture slots sharing an old package keep their identity."""
    from atelier.properties import mark_changed
    from atelier.unreal_names import add_names
    ex = _material_export(d, target)
    prop = _gn(_ex_props(ex), "Parent")
    imports = d.get("Imports", [])
    index = prop.get("Value") if prop else None
    if type(index) is not int or not -len(imports) <= index < 0:
        raise ValueError("Material has no supported parent reference")
    obj = imports[-index-1]
    outer = obj.get("OuterIndex")
    if type(outer) is not int or not -len(imports) <= outer < 0:
        raise ValueError("Material has no supported parent package")
    package = "/Game/Marvel/" + parent
    if (imports[-outer-1].get("ObjectName") == package and
            obj.get("ObjectName") == os.path.basename(parent) and obj.get("ClassName") == kind):
        return False
    pkg, obj = copy.deepcopy(imports[-outer-1]), copy.deepcopy(obj)
    pkg.update(ObjectName=package, OuterIndex=0)
    imports.append(pkg)
    obj.update(ObjectName=os.path.basename(parent), ClassName=kind, OuterIndex=-len(imports))
    imports.append(obj)
    mark_changed(ex, prop)
    prop["Value"] = -len(imports)
    link_replacement_import(d, ex, index, prop["Value"])
    add_names(d, package, os.path.basename(parent), kind)
    d[_PARENT_KEY] = parent
    return True


def _check_project_parents(documents):
    """Check proposed parents together with saved project parents, including cross-asset cycles."""
    from atelier.unreal_refs import imported_package
    pending = {gr.casefold(): d for gr, d in documents.items()}
    resolved, dependencies = {}, {}

    def read(gr):
        key = gr.casefold()
        if key in pending:
            return pending[key]
        if key not in resolved:
            for base in (project_base(gr), project_base_legacy(gr)):
                if os.path.isfile(base + ".json"):
                    with open(base + ".json", "rb") as stream:
                        payload = stream.read()
                    dependencies[base + ".json"] = hashlib.sha256(payload).hexdigest()
                    resolved[key] = json.loads(payload.decode("utf-8-sig"))
                    break
                dependencies[base + ".json"] = None
            else:
                resolved[key] = _original_document(gr)
        return resolved[key]

    for start, document in documents.items():
        seen, gr, d = set(), start, document
        while True:
            jobs.checkpoint()
            key = gr.casefold()
            if key in seen or len(seen) >= 64:
                raise ValueError("Material parent chain is recursive or excessively deep")
            seen.add(key)
            ex = _material_export(d, gr)
            prop = _gn(_ex_props(ex), "Parent")
            index = prop.get("Value") if prop else None
            imports = d.get("Imports", [])
            if index in (None, 0):
                break
            if type(index) is not int or not -len(imports) <= index < 0:
                raise ValueError("Material has an invalid parent reference")
            kind = imports[-index-1].get("ClassName")
            if kind == "Material":
                break
            if kind != "MaterialInstanceConstant":
                raise ValueError("Material has an unsupported parent class")
            package = imported_package(d, index)
            if not package:
                raise ValueError("Material has an invalid parent package")
            gr = _material_path(package[1])
            d = read(gr)
    return dependencies


def repoint_texture(d, slot, reference):
    from atelier.handlers.meshgraft import _add_import
    from atelier.properties import mark_changed

    game_rel = reference["game_rel"]
    validate_game_rel(game_rel)
    name = reference["object"]
    if (slot["game_rel"].casefold() == game_rel.casefold() and
            slot["import"]["ObjectName"].casefold() == name.casefold()):
        return
    old_index = slot["value"]["Value"]
    package = _add_import(d, "/Game/Marvel/" + game_rel, 0, slot["package"])
    new_index = _add_import(d, name, package, slot["import"])
    mark_changed(slot["entry"], slot["value"])
    slot["value"]["Value"] = new_index
    link_replacement_import(d, d["Exports"][0], old_index, new_index)


def _replacement_document(target, original, source, donor):
    d = _retarget_material(donor, source, target)
    d[_SOURCE_KEY] = source
    original_slot = _base_colour_slot(original) if original is not None else None
    if original_slot:
        original_name, texture = original_slot
        game_rel = texture["game_rel"]
        if game_rel.casefold().endswith("_d") and _has_project_diffuse(game_rel):
            donor_slot = _base_colour_slot(d, original_name)
            if donor_slot:
                name, slot = donor_slot
                reference = {"slot": name, "game_rel": game_rel, "object": texture["import"]["ObjectName"]}
                repoint_texture(d, slot, reference)
                d[_DIFFUSE_KEY] = reference
    return d


def replace_material(game_rel, source_game_rel, *, verify=None, before_publish=None):
    """Save an independent donor snapshot at the target; the donor's project edits are untouched.

    Provenance travels inside the project JSON so it and the snapshot publish atomically.
    Export consumes that marker itself and rebuilds from the current vanilla donor.
    """
    target, source = _material_path(game_rel), _material_path(source_game_rel)
    if target != game_rel:
        raise ValueError("Use the target's browser asset path")
    if target.casefold() == source.casefold():
        raise ValueError("Choose a different material, or restore game defaults")
    before = _replacement_snapshot(target)
    original = _original_document(target)
    _require_material_owner(original, target)
    _material_export(original, target)
    donor = _original_document(source)
    _require_material_owner(donor, source)
    _check_replacement_parents(donor, source, target)
    d = _replacement_document(target, original, source, donor)
    params = _parameters(d)
    _publish_replacement(target, d, before, verify=verify, before_publish=before_publish)
    return params


def _replacement_snapshot(game_rel):
    """Pin the selected document and the settings a replacement will clear."""
    root = get_import_root()
    change = _project_document(root, game_rel)
    meta = {"path": ".atelier/project.json", "before": None}
    path = Path(root) / meta["path"]
    if _ordinary_file(path):
        meta["before"] = hashlib.sha256(path.read_bytes()).hexdigest()
    return root, change, meta


def _publish_replacement(game_rel, d, before, *, verify=None, before_publish=None):
    """Replace the document and clear incompatible options in one recoverable transaction."""
    from atelier import project_meta
    root, change, meta = before
    _require_material_owner(d, game_rel)
    change["data"] = _require_decoded(d, game_rel)
    if meta["before"] is not None:
        metadata = project_meta.load(root)
        options = metadata["asset_opts"].get(game_rel, {})
        for key in ("custom_textures", "color_inten", "dye_off"):
            options.pop(key, None)
        if not options:
            metadata["asset_opts"].pop(game_rel, None)
        metadata["last_version"] = project_meta.current_version() or metadata["last_version"]
        meta["data"] = metadata
    if before_publish is not None:
        before_publish(game_rel, None, [change])
    _publish_document(root, game_rel, change, metadata=meta, verify=verify)


def export_texture_links(game_rel):
    """Return exact saved texture dependencies, without extracting or editing a material."""
    from atelier.handlers import custom_texture
    try:
        for base in (project_base(game_rel), project_base_legacy(game_rel)):
            path = Path(base + ".json")
            if not path.is_file():
                continue
            # Most materials have no imported links. Avoid decoding their full
            # Unreal documents each time the Mod tray refreshes.
            raw = path.read_bytes()
            if _MOD_TEXTURES_KEY.encode() not in raw:
                return []
            saved = json.loads(raw)
            _require_material_owner(saved, game_rel)
            links = saved.get(_MOD_TEXTURES_KEY)
            if not isinstance(links, dict) or _holds_nothing(saved):
                return []
            custom = custom_texture.assignments(game_rel)
            return list(dict.fromkeys(target for slot, target in links.items()
                                      if slot not in custom and isinstance(target, str) and target))
    except (OSError, ValueError, TypeError, AttributeError, IndexError, KeyError):
        # Leave unreadable project files visible. Staging reports the original error.
        pass
    return []


def _link_mod_textures(document, game_rel, links, *, stage=None, custom=()):
    """Reconnect exact project textures after rebasing the material on the current game."""
    if not links:
        return
    if not isinstance(links, dict):
        raise ValueError("Invalid imported material texture links.")
    slots = unique_texture_slots(document, game_rel)
    for name, target in links.items():
        if name in custom:
            continue  # A later assignment in the material editor takes precedence.
        validate_game_rel(target)
        if not texture_slot_path(slots.get(name)) or recorded_file_type(target) != "texture":
            raise ValueError(f"Check the imported texture for {name}: {target}")
        if stage is not None and not Path(stage, pak_game_path(target) + ".uasset").is_file():
            raise ValueError(f"Include {target} in the Mod tray with {game_rel} and check that it exports.")
        repoint_texture(document, slots[name], {"game_rel": target, "object": target.rsplit("/", 1)[-1]})


def _instance_parent(document):
    from atelier.unreal_refs import imported_package
    parent = _gn(_ex_props(document["Exports"][0]), "Parent") or {}
    package = imported_package(document, parent.get("Value"))
    return package[1] if package else None


def _check_mod_layout(document, game_rel, links):
    """A self-contained, decoded instance may have a different shader and slot layout."""
    from atelier.index import index_lookup
    mount = "/Game/Marvel/"
    _require_decoded(document, game_rel)
    if (document.get("FolderName") != mount + game_rel or len(document["Exports"]) != 1
            or document.get("DataResources") or not _instance_parent(document)):
        raise ValueError("The imported material no longer matches its package.")
    slots = unique_texture_slots(document, game_rel)
    for name, target in links.items():
        if texture_slot_path(slots.get(name)) != target:
            raise ValueError(f"Check the imported texture for {name}: {target}")
    lookup = index_lookup()
    if game_rel.lower() + ".uasset" not in lookup:
        raise ValueError(f"The game no longer contains {game_rel}.")
    for record in document["Imports"]:
        path = record.get("ObjectName", "")
        if record.get("ClassName") != "Package" or path.startswith("/Script/"):
            continue
        target = path.removeprefix(mount)
        if not path.startswith(mount) or (target not in links.values() and target.lower() + ".uasset" not in lookup):
            raise ValueError(f"Check the imported material reference {path}. Try Repatch a mod.")
    _check_project_parents({game_rel: document})


def import_mod_material(game_rel, document, links, *, complete):
    """Keep a mod author's shader when current stock cannot represent its texture slots."""
    _require_decoded(document, game_rel)
    before = _replacement_snapshot(game_rel)
    current = _original_document(game_rel)
    stock = _mat_textures(current)
    parent = _instance_parent(document)
    # A new texture in an existing slot can be reapplied to fresh game data.
    # A different parent, extra slot or deliberate game texture swap cannot.
    different_slots = any(name not in stock or (name not in links and stock[name] != path)
                          for name, path in _mat_textures(document).items())
    if complete and parent and (parent != _instance_parent(current) or different_slots):
        _check_mod_layout(document, game_rel, links)
        current = document
        current[_MOD_LAYOUT_KEY] = True
    else:
        colors, scalars = _mat_params(document, precision=None)
        _apply_mat_edits(current, {c["name"]: c["rgba"] for c in colors},
                         {s["name"]: s["value"] for s in scalars})
        if not complete:
            links = {name: path for name, path in links.items() if name in stock}
    if links:
        _link_mod_textures(current, game_rel, links)
        current[_MOD_TEXTURES_KEY] = links
    _publish_replacement(game_rel, current, before)


def _ordinary_file(path, *, host_root=None):
    # On Windows equality between Path objects ignores case. Check the actual spelling.
    if not ordinary_location(path, host_root=host_root or get_import_root()):
        raise ValueError("The material has another name or an unexpected location.")
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError("The material has another name or an unexpected location.")
    return True


class _AmbiguousMaterial(ValueError):
    """A package has two independently editable project documents."""


def _saved_material_path(game_rel, root=None, *, inspect=False):
    """Resolve one ordinary document using the same eligible layouts as export review."""
    _check_material_path(game_rel)
    current = Path(project_base(game_rel, root) + ".json")
    legacy = Path(project_base_legacy(game_rel, root) + ".json")
    saved = current if _ordinary_file(current) else None
    # Diagnostic reads retain their exact-file preference. Review tokens and
    # every publication, including repairs during import, need one winner.
    if inspect and saved is not None:
        return saved
    if legacy != current and _ordinary_file(legacy):
        if saved is not None:
            raise _AmbiguousMaterial(f"There are two project files for {game_rel}. "
                                     "Check the flat copy and the copy in its folder before editing.")
        return legacy
    return saved


def first_edit_document(game_rel):
    """Prepare a preview's first edit without adding the material to the project yet."""
    if _saved_material_path(game_rel) is not None:
        return None
    return _original_document(game_rel)


def lobby_material(game_rel):
    """Explicit lookup for Python callers. The editor uses a cancellable review."""
    from atelier.handlers import material_pairing
    result = material_pairing.check(game_rel)
    return result["target"] if result["action"] == "allow" else None


def _project_document(root, game_rel, *, inspect=False):
    """Capture the document and its revision together, before any stock or cache read."""
    path = _saved_material_path(game_rel, root, inspect=inspect)
    if path is None:
        return {"path": game_rel + ".json", "before": None, "data": None}
    raw = path.read_bytes()
    document = json.loads(raw)
    _require_material_owner(document, game_rel)
    return {"path": path.relative_to(root).as_posix(), "before": hashlib.sha256(raw).hexdigest(),
            "data": document}


def _material_change(game_rel, *, original=None):
    """Prepare the actual file used for editing, including older flat projects."""
    change = _project_document(get_import_root(), game_rel)
    if change["before"] is None or (original is None and _holds_nothing(change["data"])):
        # A pairing review has already decoded the exact winning package.
        change["data"] = json.loads(original) if original is not None else _original_document(game_rel)
        _require_material_owner(change["data"], game_rel)
    _require_decoded(change["data"], game_rel)
    return change


_MATERIAL_CHANGED = "The material changed. Reopen it before saving."


def _publish_document(root, game_rel, change, *, metadata=None, verify=None):
    """Storage checks the target bytes. Also guard which document wins in the project."""
    target = Path(root) / change["path"]
    changes = [change]
    if metadata is not None and metadata["before"] is not None:
        changes.append(metadata)
    published = False

    def guard():
        nonlocal published
        expected = target if published or change["before"] is not None else None
        try:
            if get_import_root() != root or _saved_material_path(game_rel, root) != expected:
                raise RuntimeError(_MATERIAL_CHANGED)
        except _AmbiguousMaterial as error:
            raise RuntimeError(_MATERIAL_CHANGED) from error
        if metadata is not None and metadata["before"] is None and os.path.lexists(Path(root) / metadata["path"]):
            raise RuntimeError(_MATERIAL_CHANGED)
        if not published and verify is not None:
            verify()  # The opening revision refers to the old bytes only.
        published = True

    jobs.checkpoint()
    publish_project_json(root, changes, verify=guard)


def save_material(game_rel, colors, scalars, *, sync_lobby=False, review_id=None, replace_lobby=False,
                  before_publish=None, verify=None):
    """Persist an individual edit or a separately reviewed change to both forms.

    For an individual edit, verify() may reject a stale opening revision before
    reading and once more against the old input at the point of publication.
    """
    if type(sync_lobby) is not bool:
        raise ValueError("Choose whether to include Lobby.")
    if sync_lobby:
        from atelier.handlers import material_pairing
        return material_pairing.save(game_rel, colors, scalars, review_id=review_id,
                                     replace_lobby=replace_lobby, before_publish=before_publish)
    from atelier import operations, storage
    root = get_import_root()
    with operations.project_use(root, write=True):
        if verify is not None:
            verify()
        change = _material_change(game_rel)
        applied = _apply_mat_edits(change["data"], colors, scalars, from_editor=True)
        cols, scals = _mat_params(change["data"])
        with storage.project_transaction():
            if change["before"] is not None and not applied:
                expected = Path(root) / change["path"]
                if get_import_root() != root or _saved_material_path(game_rel, root) != expected:
                    raise RuntimeError(_MATERIAL_CHANGED)
                raw = expected.read_bytes()
                if hashlib.sha256(raw).hexdigest() != change["before"]:
                    raise RuntimeError(_MATERIAL_CHANGED)
                if not _holds_nothing(json.loads(raw)):
                    jobs.checkpoint()
                    if verify is not None:
                        verify()
                    return {"colors": cols, "scalars": scals, "unchanged": True}
            if before_publish is not None:
                before_publish(game_rel, None, [change])
            _publish_document(root, game_rel, change, verify=verify)
    return {"colors": cols, "scalars": scals}

def reset_material(game_rel, *, verify=None, before_publish=None):
    """Read pristine data before replacing saved edits; extraction failure preserves the project."""
    before = _replacement_snapshot(game_rel)
    d = _original_document(game_rel)
    params = _parameters(d)
    _publish_replacement(game_rel, d, before, verify=verify, before_publish=before_publish)
    return params

def _compile_material(document, json_path, compiled, mapping):
    with open(json_path, "w", encoding="utf-8") as stream:
        json.dump(document, stream)
    os.makedirs(os.path.dirname(compiled), exist_ok=True)
    result = uat(["from_json", json_path, compiled, mapping])
    if result.returncode != 0 or not os.path.isfile(compiled):
        raise RuntimeError("Material build failed: " +
                           ((result.stderr or result.stdout or "from_json produced no uasset").strip()[-500:]))


def _publish_material(compiled, destination):
    sources = [compiled[:-7] + ext for ext in (".uasset", ".uexp", ".ubulk", ".uptnl")
               if os.path.isfile(compiled[:-7] + ext)]
    publish_files(sources, destination)


@reuse_json_worker()
def stage_material(stage, game_rel, colors, scalars, *, use_project=True, dependency_stage=None,
                   reviewed_origin=None, verified_imports=None):
    """Rebase saved values onto current vanilla or validate an imported custom layout.

    Custom textures assigned to the material's slots are built and staged alongside it.
    Direct callers may supply name-keyed edits without using saved project files.
    """
    from atelier.handlers.texture import ensure_work_base, missing_reason
    from atelier.handlers import custom_texture
    from atelier.handlers.material_rebuild import parameter_values, transfer_parameters, validate_named_edits

    custom = custom_texture.assignments(game_rel) if use_project else {}
    colors, scalars = colors or {}, scalars or {}
    edits = {}
    source, parent, diffuse = game_rel, None, None
    mod_textures, layout = {}, None
    private = {}
    project_bases = (project_base(game_rel), project_base_legacy(game_rel)) if use_project else ()
    for base in project_bases:
        if os.path.isfile(base + ".json"):
            with open(base + ".json", encoding="utf-8-sig") as stream:
                saved = json.load(stream)
            _require_material_owner(saved, game_rel)
            if not _holds_nothing(saved):
                _require_decoded(saved, game_rel)
                mod_textures = saved.pop(_MOD_TEXTURES_KEY, {})
                private = saved.pop(_PRIVATE_KEY, {})
                if saved.pop(_MOD_LAYOUT_KEY, False):
                    _check_mod_layout(saved, game_rel, mod_textures)
                    layout = saved
                else:
                    edits = parameter_values(saved["Exports"][0])
                if saved.get(_SOURCE_KEY):
                    source = _material_path(saved[_SOURCE_KEY])
                    diffuse = saved.get(_DIFFUSE_KEY)
                if saved.get(_PARENT_KEY):
                    parent = _material_path(saved[_PARENT_KEY], allow_base=True)
            break
    # Explicit editor values keep their name-keyed behaviour and take precedence over project values.
    explicit = {"scalar": scalars, "vector": colors}
    edits = {key: value for key, value in edits.items() if key[1] not in explicit[key[0]]}
    pak_gr = pak_game_path(game_rel)
    out_ua = os.path.join(stage, *pak_gr.split("/")) + ".uasset"
    os.makedirs(os.path.dirname(out_ua), exist_ok=True)
    os.makedirs(_CACHE, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".material-export-", dir=_CACHE) as temporary:
        jp = os.path.join(temporary, os.path.basename(source) + ".json")
        origin = reviewed_origin(game_rel, None if layout is not None else source) if reviewed_origin else None
        if layout is not None:
            d = layout
        elif origin is not None:
            # Work copies serve previews and may outlive their original winner.
            # Rebase the saved fields on exactly the package checked by Review mod.
            try:
                from atelier.handlers import material_imports
                d = read_indexed_material_document(source, *origin[:2], expected=origin[2:])
                _require_material_owner(d, source)
                material_imports.restore(d, source, origin, verified=verified_imports)
            except (OSError, ValueError, RuntimeError, LookupError, StructError) as error:
                raise ValueError(f'Could not verify the reviewed material {source}. '
                                 'Refresh the game index and review the mod again.') from error
        else:
            if reviewed_origin is not None:
                from atelier.added_assets import source_base
                work_base = source_base(source)
            else:
                work_base = ensure_work_base(source)
            if not work_base or not os.path.isfile(work_base + ".uasset"):
                raise RuntimeError(missing_reason(source, "material"))
            result = uat(["to_json", os.path.abspath(work_base + ".uasset"), USMAP, temporary])
            if result.returncode != 0:
                raise RuntimeError("Could not decode current material: " +
                                   ((result.stderr or result.stdout or "to_json failed").strip()[-500:]))
            if not os.path.isfile(jp):
                raise RuntimeError("Current material conversion produced no JSON")
            with open(jp, encoding="utf-8-sig") as stream:
                d = _require_decoded(json.load(stream), source)
            _require_material_owner(d, source)
        if source != game_rel:
            if not parent:
                _check_replacement_parents(d, source, game_rel)
            d = _retarget_material(d, source, game_rel)
            if diffuse:
                slot_name = diffuse["slot"]
                current_slot = _base_colour_slot(d, slot_name)
                if not current_slot or current_slot[0].casefold() != slot_name.casefold():
                    raise RuntimeError(f"Current material no longer has the saved base colour slot: {slot_name}")
                repoint_texture(d, current_slot[1], diffuse)
        if parent:
            _set_material_parent(d, game_rel, parent, _parent_class(parent))
            d.pop(_PARENT_KEY, None)
        if parent or source != game_rel:
            _check_project_parents({game_rel: d})
        if edits:
            transfer_parameters(d["Exports"][0], edits,
                                missing_message="Current material no longer has saved parameters: ")
        current_colors, current_scalars = _mat_params(d)
        missing = sorted((colors.keys() - {c["name"] for c in current_colors}) |
                         (scalars.keys() - {s["name"] for s in current_scalars}))
        if missing:
            raise RuntimeError("Current material no longer has saved parameters: " + ", ".join(missing))
        validate_named_edits(d["Exports"][0], colors, scalars)
        _apply_mat_edits(d, colors, scalars)
        if private:
            from atelier.private_texture import verify_export
            verify_export(game_rel, d, private, mod_textures, custom)
        _link_mod_textures(d, game_rel, mod_textures, stage=dependency_stage or stage, custom=custom)
        textures = custom_texture.apply(d, game_rel, custom, os.path.join(temporary, "custom"))
        compiled = os.path.join(temporary, "compiled", os.path.basename(out_ua))
        _compile_material(d, jp, compiled, USMAP)
        if layout is not None or private:
            from atelier.handlers.material_rebuild import _decode
            rebuilt, _ = _decode(compiled, game_rel, USMAP, temporary, uat)
            if _instance_parent(rebuilt) != _instance_parent(d) or _mat_textures(rebuilt) != _mat_textures(d):
                raise RuntimeError("The imported material lost a parent or texture link during export.")
        # Failed conversions never leave partial packages in the shared stage. Custom textures go
        # in first: an orphaned texture is inert while a missing reference would break the material.
        for files, tex_gr in textures:
            tex_ua = os.path.join(stage, *pak_game_path(tex_gr).split("/")) + ".uasset"
            os.makedirs(os.path.dirname(tex_ua), exist_ok=True)
            publish_files(files, os.path.dirname(tex_ua))
        _publish_material(compiled, os.path.dirname(out_ua))
    if textures:
        return f"{os.path.basename(game_rel)} (+{len(textures)} custom texture{'s' if len(textures) != 1 else ''})"
    return os.path.basename(game_rel)
