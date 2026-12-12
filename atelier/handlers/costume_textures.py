"""Forward texture references from installed costume materials, not folder-name guesses."""
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from functools import lru_cache
import re
import tempfile

from atelier import config, jobs
from atelier.handlers.meshmat import texture_role

MOUNT = "Marvel/Content/Marvel/"
GROUPS = ("Body", "Head", "Equipment", "Ability equipment")
_ROLES = {
    "basecolor": "Base colour", "normal": "Normal", "orm": "Packed mask", "specular": "Specular",
    "emissive": "Emissive", "opacity": "Opacity", "iris": "Iris", "sclera": "Sclera",
    "dyeing": "Colour ID",
}
_ERRORS = (OSError, RuntimeError, ValueError, KeyError, IndexError)


def group(kind, material):
    if kind == "ability_equipment":
        return "Ability equipment"
    label = material.rsplit("/", 1)[-1].casefold()
    if kind != "body" or re.search(r"(?:^|_)(?:equip[0-9]*|weapons?|armour|armor|cape)(?:_|$)", label):
        return "Equipment"
    if re.search(r"(?:^|_)(?:head|hair|eyes?|face|brows?|lash|eyelash|mouth|teeth|tooth)(?:[0-9_]|$)", label):
        return "Head"
    return "Body"


def _installed(path, index):
    entry = index.get(path.casefold() + ".uasset") if isinstance(path, str) else None
    if entry and entry[2] == MOUNT:
        return entry[0][:-7]
    return None


def collect(materials, index):
    from atelier.web.browse import stock_texture_has_library_card

    grouped = {}
    for part, material, params in materials:
        for slot, path in (params.get("textures") or {}).items():
            if not (exact := _installed(path, index)):
                continue
            row = grouped.setdefault((part, exact), {"group": part, "path": exact,
                "library_link": stock_texture_has_library_card(exact),
                "shared": bool(re.search(r'(?:^|/)(?:common|commondedup|shared|\d{4}commonmaterial)(?:/|$)',
                                         exact, re.I)), "roles": set(), "materials": set()})
            role = _ROLES.get(texture_role(slot))
            if role is None and re.search(r'colou?r_?id|dyeing', slot, re.I):
                role = "Colour ID"
            row["roles"].add(role or slot)
            row["materials"].add(material.rsplit("/", 1)[-1])
    return [{**row, "roles": sorted(row["roles"], key=str.casefold),
                    "materials": sorted(row["materials"], key=str.casefold)}
            for row in sorted(grouped.values(), key=lambda row: (
                GROUPS.index(row["group"]), "Base colour" not in row["roles"], row["path"].rsplit("/", 1)[-1].casefold()))]


def _meshes(skin_id, view):
    from atelier.handlers.costume_components import installed_components
    from atelier.handlers.meshstudio import skin_meshes
    from atelier.paths import skin_entries

    if view == "lobby":
        # The indexed ShowBPs enumerate the exact shapes/material overrides.
        return [{**row, "lobby_shape": row["shape"]} for row in installed_components(skin_id, lobby=True)]
    # Summoned rigs sit outside the standing actor's mesh list. Look only at the
    # costume's own exact package layout, not material name similarity or VFX.
    family = r"Demon|Summon|Minion|Pet" if skin_id.startswith("1029") else r"Summon|Minion|Pet"
    summon = re.compile(
        rf"Characters/{skin_id[:4]}/{skin_id}/Weapons/({family})/Meshes/"
        rf"(?:SK|SM)_WP_{skin_id}_\1\.uasset", re.I)
    abilities = {path[:-7]: {"game_rel": path[:-7], "kind": "ability_equipment"}
                 for path, _ in skin_entries(skin_id) if summon.fullmatch(path)}
    authored = [*installed_components(skin_id), *abilities.values()]
    # Some equipment is used outside the initial pose; expose the non-VFX costume meshes too.
    authored.extend(row for row in skin_meshes(skin_id)
                    if not row.get("preview_ability_weapon") and not row.get("ability_effect"))
    return authored


def find(skin_id, view):
    if not isinstance(skin_id, str) or not re.fullmatch(r"[0-9]{7}", skin_id):
        raise ValueError("Choose a costume first.")
    if view not in ("gameplay", "lobby"):
        raise ValueError("Choose Gameplay or Lobby.")
    from atelier.handlers.material import read_material_original
    from atelier.handlers.material_preview import preview_inputs
    from atelier.handlers.meshstudio import material_bindings
    from atelier.index import index_lookup

    index = index_lookup()
    if not index:
        raise RuntimeError("The installed game index is unavailable.")
    records = {}
    for row in _meshes(skin_id, view):
        if row.get("kind") not in ("body", "weapon", "deployable", "ability_equipment"):
            continue
        if (path := _installed(row.get("game_rel"), index)):
            shape = row.get("lobby_shape")
            key = (path, shape)
            if key not in records or row["kind"] == "ability_equipment":
                records[key] = {**row, "game_rel": path}
    partial = len(records) > 32
    selected = list(records.values())[:32]
    targets = set()
    with tempfile.TemporaryDirectory(prefix="atelier-costume-refs-") as scratch, config.project_context(scratch):
        for row in selected:
            jobs.checkpoint()
            # Resolve differently authored forms separately so an ambiguous assignment in
            # one view does not silently turn a different texture into a Library link.
            try:
                bindings = list(material_bindings(skin_id, [row], stock_slots=True))
            except _ERRORS:
                partial = True
                continue
            for binding in bindings:
                if binding.get("hidden") or binding.get("preview_ability_weapon"):
                    continue
                if binding.get("mapping_error") or binding.get("mapping_via") == "ambiguous":
                    partial = True
                    continue
                if binding.get("mapping_via") not in ("imports", "component") and not (
                        binding.get("material_set_override") and binding.get("mapping_via") != "name"):
                    partial |= binding.get("mapping_via") != "empty"
                    continue
                if (path := _installed(binding.get("game_rel"), index)) and path.rsplit("/", 1)[-1].lower().startswith("mi_"):
                    targets.add((group(row["kind"], path), path))

        @lru_cache(maxsize=192)
        def read(path):
            return read_material_original(path)

        def read_parent(parent):
            exact = _installed(parent, index)
            if not exact:
                raise ValueError("No exact installed material parent.")
            return read(exact)

        def inspect(path):
            jobs.checkpoint()
            try:
                # Inherited inputs are accepted only through an exact installed parent path.
                return preview_inputs(read(path), read_parent, lambda _: ())
            except _ERRORS:
                return None

        paths = sorted({path for _, path in targets})
        partial |= len(paths) > 128
        with ThreadPoolExecutor(max_workers=4) as pool:
            pending = {path: pool.submit(copy_context().run, inspect, path) for path in paths[:128]}
            resolved = {path: future.result() for path, future in pending.items()}
        partial |= any(not params for params in resolved.values())
        materials = [(part, path, resolved[path]) for part, path in sorted(targets) if resolved.get(path)]
        return {"ok": True, "view": view, "textures": collect(materials, index), "partial": partial}
