# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Per-project state that isn't a file on disk: sidebar selection, per-asset export options,
and the Atelier version that authored the project.

Stored at <project_dir>/.atelier/project.json — nested inside the project folder so it travels
for free with the os.rename / shutil.copytree / shutil.rmtree project operations in
atelier/web/routes.py (a duplicated project correctly inherits the source's selection).
TWO DELIBERATE CHOICES HERE:

1. Selection is stored as the DESELECTED set. Explicit imports and dropped files default to
   included. Images copied automatically for a Blender scene start unticked in the tray and
   existing profiles. Missing metadata still means "nothing turned off" for older projects.

2. A project.json backfilled onto a project that predates this module records
   created_version="unknown" — NOT the running version. Claiming a legacy project was authored
   by the current build is a lie that a future compatibility check or auto-porter would act on,
   skipping the very projects most likely to need porting. "unknown" means "older than version
   tracking", which is the truth and is what a porter should key off.

THE THIRD THING STORED HERE — per-asset export options (asset_opts) — follows the same rule as
selection: absent means "the defaults", never "off". An option only exists in the file once the
user has actually set it, so a project made before Phase 4 opens with every texture on the normal
mip chain and its vanilla texture group, which is what it was built with.

Nothing here warns or blocks on version. The texture/material/curve/vfx project formats are
unchanged from 0.2.3 and pre-Noobs builds, so those projects load as-is; this only records
provenance so a LATER version has the facts it needs to decide.
"""
from contextlib import contextmanager
import json
import os
import tempfile
import time

from atelier.config import VERSION_FILE
from atelier.storage import atomic_json, project_transaction, recover_project_writes

_SUBDIR   = ".atelier"
_FILE     = "project.json"
_VERSION  = 1
_UNKNOWN  = "unknown"   # project predates version stamping — never guess a number here

class ProjectMetadataError(ValueError):
    """An existing project record could not be read or saved safely."""

# Asset options whose default is not "off". Only a value that differs from its asset's default is
# stored, so switching one writes the difference and an untouched asset follows the default.
#
# no_mips defaults ON only for UI textures. UI art is drawn at a fixed size, where a mip chain only
# blurs it (the request it was added for). On character and world textures a single mip makes
# distant surfaces shimmer and read brighter, specular (_S) maps worst of all -- that was the
# "every export looks slightly brighter / has glare" report while it defaulted on for everything.
ASSET_OPT_DEFAULTS = {"no_mips": False}


def is_ui_texture(game_rel):
    """True for assets under a UI folder (UI/..., Marvel_LQ/UI/..., a plugin's .../UI/...)."""
    return any(part.lower() == "ui" for part in (game_rel or "").replace("\\", "/").split("/")[:-1])


def asset_opt_defaults(game_rel=None):
    return {**ASSET_OPT_DEFAULTS, "no_mips": is_ui_texture(game_rel)}


def current_version():
    """The running Atelier version string, or "" if it can't be read (never fatal)."""
    try:
        with open(VERSION_FILE, encoding="utf-8") as f:
            return f.read().strip()
    except Exception:
        return ""


def _paths(project_dir):
    d = os.path.join(project_dir, _SUBDIR)
    return d, os.path.join(d, _FILE)


def _retry_sharing_lock(action):
    """Share the config writer's short, bounded retry for Windows file contention."""
    for attempt in range(5):
        try:
            return action()
        except PermissionError as error:
            if getattr(error, "winerror", None) not in (5, 32) or attempt == 4:
                raise
            time.sleep(0.02 * (2 ** attempt))


def _read_document(project_dir):
    _, path = _paths(project_dir)

    def read():
        with open(path, encoding="utf-8-sig") as stream:
            return json.load(stream)

    try:
        try:
            data = _retry_sharing_lock(read)
        except FileNotFoundError:
            # A broken link isn't a new project; never overwrite it as though it were.
            try:
                os.lstat(path)
            except FileNotFoundError:
                return None
            raise
        if not isinstance(data, dict):
            raise ValueError("metadata must be an object")
        for key in ("workspace", "asset_opts", "recolours", "profiles", "deselected", "palette"):
            expected = list if key in ("deselected", "palette") else dict
            if data.get(key) is not None and not isinstance(data[key], expected):
                raise ValueError(f"invalid metadata field: {key}")
    except (OSError, ValueError) as error:
        raise ProjectMetadataError(
            "Could not read project metadata (project.json). Atelier will not replace it with defaults. "
            "Try again if the file is busy, or restore it from a known-good backup."
        ) from error
    return data


def load(project_dir):
    """Read saved metadata, using legacy defaults only when project.json is absent."""
    # Windows does not allow replacement while another request holds a read open.
    with project_transaction():
        d = _read_document(project_dir)
    if d is None:
        d = {}
    return {
        **d,  # Keep fields written by newer Atelier versions or other compatible tools.
        "version":         d.get("version", _VERSION),
        "created_version": d.get("created_version", _UNKNOWN),
        "last_version":    d.get("last_version", _UNKNOWN),
        "last_opened_at":  d.get("last_opened_at", 0) if isinstance(d.get("last_opened_at", 0), (int, float)) else 0,
        "workspace":       d.get("workspace") if isinstance(d.get("workspace"), dict) else {},
        "deselected":      [s for s in (d.get("deselected") or []) if isinstance(s, str)],
        "asset_opts":      {k: v for k, v in (d.get("asset_opts") or {}).items()
                            if isinstance(k, str) and isinstance(v, dict)},
        "recolours":       {k: v for k, v in (d.get("recolours") or {}).items()
                            if isinstance(k, str) and isinstance(v, dict)},
        "palette":         [c for c in (d.get("palette") or []) if isinstance(c, str) and len(c) == 7 and c.startswith("#")][:16],
        "profiles":        {k: v for k, v in (d.get("profiles") or {}).items()
                            if isinstance(k, str) and isinstance(v, dict)},
    }


@contextmanager
def _edit(project_dir):
    # Hold the same lock across read, modification and write as batch publication.
    with project_transaction():
        recover_project_writes(project_dir)
        yield


_UNREVIEWED = object()


def _write(project_dir, data, *, new_asset=None, reviewed=_UNREVIEWED, verify=None):
    _, path = _paths(project_dir)
    data["version"] = _VERSION
    data["last_version"] = current_version() or data.get("last_version") or _UNKNOWN
    try:
        if new_asset is not None or reviewed is not _UNREVIEWED or verify is not None:
            # The first instant edit must publish both the tray entry and its options or neither.
            from atelier.storage import _digest, publish_project_json
            if reviewed is _UNREVIEWED:
                reviewed = _digest(path) if os.path.isfile(path) else None
            changes = [] if new_asset is None else [new_asset]
            changes.append({"path": _SUBDIR + "/" + _FILE, "before": reviewed, "data": data})
            return publish_project_json(project_dir, changes, verify=verify)
        _retry_sharing_lock(lambda: atomic_json(path, data, indent=1, allow_nan=False))
    except (OSError, ValueError) as error:
        raise ProjectMetadataError(
            "Could not save project metadata (project.json). The earlier file was kept. "
            "Check that the project folder is writable, then try again."
        ) from error


def stamp_new(project_dir):
    """Record that THIS build authored a brand-new project. Call only on project creation —
    calling it on an existing folder would overwrite genuine provenance with the current version."""
    with _edit(project_dir):
        if _read_document(project_dir) is not None:
            return
        _write(project_dir, {"created_version": current_version() or _UNKNOWN, "deselected": []})


def get_deselected(project_dir):
    """Set of game_rels the user has switched OFF for export in this project."""
    return set(load(project_dir)["deselected"])


def mark_opened(project_dir, *, reset=False):
    with _edit(project_dir):
        data = load(project_dir)
        data["last_opened_at"] = 0 if reset else time.time()
        _write(project_dir, data)


def set_workspace(project_dir, workspace):
    with _edit(project_dir):
        data = load(project_dir)
        data["workspace"] = workspace
        _write(project_dir, data)


def workspace(project_dir):
    saved = load(project_dir)["workspace"]
    if saved.get("skin_id"):
        return saved
    import re
    skins = set()
    for root, dirs, files in os.walk(project_dir):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        if not any(f.endswith((".json", ".png")) for f in files):
            continue
        match = re.match(r"Characters/\d{4}/(\d{6,10})(?:/|$)", os.path.relpath(root, project_dir).replace("\\", "/"), re.I)
        if match:
            skins.add(match[1])
    return {"skin_id": skins.pop()} if len(skins) == 1 else {}


def publish_blender_textures(project_dir, copies):
    """Publish new painting inputs and their initial exclusions as one recoverable edit."""
    from atelier.storage import _digest, publish_project_files
    with _edit(project_dir), tempfile.TemporaryDirectory() as scratch:
        data = load(project_dir)
        for entry in [data, *data['profiles'].values()]:
            excluded = set(entry.get('deselected') or [])
            entry['deselected'] = sorted(excluded.union(copies))
        _write(scratch, data)
        _, metadata = _paths(project_dir)
        changes = [{'path': _SUBDIR + '/' + _FILE, 'source': _paths(scratch)[1],
                    'before': _digest(metadata) if os.path.isfile(metadata) else None}]
        for gr, sources in copies.items():
            changes.extend({'path': gr + ext, 'source': path, 'before': None}
                           for ext, path in sources.items())
        publish_project_files(project_dir, changes)


def _tray_exclusions(project_dir, data, deselected, selected):
    excluded = {g for g in deselected if isinstance(g, str) and g}
    if selected is not None:
        if not isinstance(selected, list) or not all(isinstance(g, str) for g in selected):
            raise ValueError('selected must be a list of paths')
        # A debounced save can predate a Blender import. Retain exclusions
        # for unseen project images, without reviving deleted tray entries.
        from atelier.config import project_base
        for gr in set(data['deselected']).difference(selected, excluded):
            try:
                if os.path.isfile(project_base(gr, project_dir) + '.png'):
                    excluded.add(gr)
            except ValueError:
                continue
    return sorted(excluded)


def set_deselected(project_dir, game_rels, *, selected=None):
    with _edit(project_dir):
        d = load(project_dir)
        d["deselected"] = _tray_exclusions(project_dir, d, game_rels, selected)
        _write(project_dir, d)


def get_palette(project_dir):
    return list(load(project_dir)["palette"])


def set_palette(project_dir, colours):
    import re
    cleaned = []
    seen = set()
    for value in colours or []:
        if not isinstance(value, str):
            continue
        hexv = value.strip().lower()
        if re.fullmatch(r"#[0-9a-f]{6}", hexv) and hexv not in seen:
            seen.add(hexv)
            cleaned.append(hexv)
        if len(cleaned) >= 16:
            break
    with _edit(project_dir):
        d = load(project_dir)
        d["palette"] = cleaned
        _write(project_dir, d)
    return cleaned


def get_profiles(project_dir):
    return dict(load(project_dir)["profiles"])


def save_profile(project_dir, name, deselected, mod_name="", *, paths_at_save=None, selected=None):
    label = (name or "").strip()[:48]
    if not label:
        raise ValueError("Profile name is required.")
    entry = {
        "mod_name": (mod_name or "").strip()[:80],
    }
    # A snapshot is only for comparison. New edits still default to included.
    # Absence means an older profile with no history. An empty list is meaningful.
    if paths_at_save is not None:
        entry["paths_at_save"] = sorted(set(paths_at_save))
    with _edit(project_dir):
        d = load(project_dir)
        entry['deselected'] = _tray_exclusions(project_dir, d, deselected or [], selected)
        profiles = dict(d.get("profiles") or {})
        if label not in profiles and len(profiles) >= 24:
            raise ValueError("A project can save at most 24 selection profiles.")
        profiles[label] = entry
        d["profiles"] = profiles
        _write(project_dir, d)
    return profiles


def delete_profile(project_dir, name):
    label = (name or "").strip()
    with _edit(project_dir):
        d = load(project_dir)
        profiles = dict(d.get("profiles") or {})
        profiles.pop(label, None)
        d["profiles"] = profiles
        _write(project_dir, d)
    return profiles


def get_asset_opts(project_dir, game_rel=None):
    """Per-asset export options. One asset's dict with game_rel, or the whole {game_rel: opts} map.

    Keys in use (all optional; absent means ASSET_OPT_DEFAULTS, else "vanilla behaviour"):
      no_mips   bool - ship a single top mip instead of the full chain (inject_texture --no-mips);
                       defaults on for UI textures only (asset_opt_defaults)
      lod_group str  - override the texture's LODGroup/TEXTUREGROUP_* (its texture group)
      blank     bool - ship the texture fully transparent instead of the edited PNG
      dye_off   bool - on a MATERIAL: also ship a neutral ColorID mask so the dye system stops
                       overpainting the BaseColor (see handlers/dye.py::stage_dye_off)
      lq_twin   bool - also stage the Marvel_LQ copy of this asset (only if that mount exists)
      hidden_sections list - on a MESH: exact cooked slot identities hidden in every staged LOD;
                       absent/empty means all sections shown (see handlers/meshvisibility.py)
      color_inten {param: float} - on a MATERIAL / MPC / Niagara asset: the HDR intensity split the
                       colour editor showed for each colour parameter (stored value = swatch x
                       intensity). Derived as max(rgb, 1) when absent, which is how every asset
                       edited before this key existed still reads. It is stored because deriving it
                       is not round-trip stable: a colour set under an intensity above 1 comes back
                       with the multiplier folded in, reading brighter than the one that was typed.
    """
    opts = load(project_dir)["asset_opts"]
    if game_rel is None:
        return opts
    return dict(opts.get(game_rel) or {})


def effective_asset_opts(opts, game_rel=None):
    """One asset's stored options with its defaults filled in, as export and the dialog read them."""
    return {**asset_opt_defaults(game_rel), **(opts or {})}


def set_asset_opts(project_dir, game_rel, opts, *, new_material=None, expected_intensity=_UNREVIEWED, verify=None):
    """Merge `opts` into one asset's options. A key set to its default (None/False/"" unless
    ASSET_OPT_DEFAULTS says otherwise) is REMOVED rather than stored: "not in the file" and "the
    default" must stay the same state, or a later default change would silently not reach
    projects that had only ever looked at the control."""
    if not game_rel:
        return {}
    with _edit(project_dir):
        revision = _UNREVIEWED
        if expected_intensity is not _UNREVIEWED or verify is not None or new_material is not None:
            from atelier.storage import _digest
            _, path = _paths(project_dir)
            revision = _digest(path) if os.path.isfile(path) else None
        d   = load(project_dir)
        cur = dict(d["asset_opts"].get(game_rel) or {})
        if expected_intensity is not _UNREVIEWED and cur.get("color_inten") != expected_intensity:
            raise ProjectMetadataError("Colour intensity changed. Reopen the material.")
        for k, v in (opts or {}).items():
            if v in (None, "") or v == asset_opt_defaults(game_rel).get(k, False):
                cur.pop(k, None)
            else:
                cur[k] = v
        if cur:
            d["asset_opts"][game_rel] = cur
        else:
            d["asset_opts"].pop(game_rel, None)
        new_asset = None if new_material is None else {"path": game_rel + ".json", "before": None, "data": new_material}
        _write(project_dir, d, new_asset=new_asset, reviewed=revision, verify=verify)
        return cur


def forget_asset(project_dir, game_rel, selection=False):
    """Drop an asset's options — called when the asset itself is deleted from the project, so a
    re-import doesn't silently inherit settings from an edit the user threw away."""
    with _edit(project_dir):
        d = load(project_dir)
        changed = d["asset_opts"].pop(game_rel, None) is not None or (selection and game_rel in d['deselected'])
        changed = d["recolours"].pop(game_rel, None) is not None or changed
        if selection:
            d['deselected'] = [gr for gr in d['deselected'] if gr != game_rel]
        if changed:
            _write(project_dir, d)


def restore_asset(project_dir, game_rel, saved):
    """Restore only this edit's options and selection, preserving unrelated project changes."""
    with _edit(project_dir):
        d = load(project_dir)
        if saved.get('opts'):
            d['asset_opts'][game_rel] = saved['opts']
        else:
            d['asset_opts'].pop(game_rel, None)
        if saved.get('recolour'):
            d['recolours'][game_rel] = saved['recolour']
        else:
            d['recolours'].pop(game_rel, None)
        d['deselected'] = [gr for gr in d['deselected'] if gr != game_rel]
        if saved.get('deselected'):
            d['deselected'].append(game_rel)
        _write(project_dir, d)


def get_recolour(project_dir, game_rel):
    """The blend recipe a texture was last baked with, and the PNG stamp it produced (or None)."""
    saved = load(project_dir)["recolours"].get(game_rel)
    return dict(saved) if saved else None


def set_recolour(project_dir, game_rel, recolour):
    """Record (or with None, drop) the recipe behind a texture's recolour bake."""
    with _edit(project_dir):
        d = load(project_dir)
        if recolour:
            d["recolours"][game_rel] = recolour
        elif d["recolours"].pop(game_rel, None) is None:
            return
        _write(project_dir, d)
