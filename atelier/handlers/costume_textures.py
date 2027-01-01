# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Forward texture references from installed costume materials, not folder-name guesses."""
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from contextvars import copy_context
from functools import lru_cache
import re
from struct import error as StructError
from subprocess import TimeoutExpired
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
_READ_ERRORS = _ERRORS + (AttributeError, TypeError, StructError, TimeoutExpired)
_COOKED_LAYOUTS = OrderedDict()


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


def colour_id_materials(mask, project_materials):
    """Verify the current DyeingTexture slot, including separate gameplay and Lobby packages."""
    from atelier import index, texture_history
    from atelier.handlers.dye import dye_off_target, MASK_SLOT

    parts = config.validate_game_rel(mask)
    if not (re.search(r'(?:^|_)colou?r_?id(?:_|$)', parts[-1], re.I)
            or re.search(r'/colou?r_?id/[^/]+_id$', mask, re.I)):
        raise ValueError("Choose a Colour ID texture.")
    # Weapons can live several folders below the material using them. Search the whole
    # costume, and include known cross-costume references and the project's own edits.
    costume = re.match(r'(.+?/\d{7}/)', mask)
    lookup = index.index_lookup()
    candidates = {}
    for owner in texture_history.material_candidates(mask, MASK_SLOT):
        if exact := _installed(owner, lookup):
            candidates[exact.casefold()] = exact
    equipment = ""
    if costume:
        prefixes = {costume[1]}
    elif mask.casefold().startswith("characters/common/"):
        # Common masks were moved out of their costumes. Check the other materials in
        # those costumes too, including Lobby variants added after the move.
        prefixes = {match[1] for path in candidates.values() if (match := re.match(r'(.+?/\d{7}/)', path))}
        if not prefixes:
            # Some shared weapon paths retain only the equipment name.
            hero = re.search(r'_colou?r_?id_(\d{4})(?:_\d{3})?$', parts[-1], re.I)
            part = re.search(r'^T_Common_(?:WP_)?([a-z]{4,})_', parts[-1], re.I)
            if hero:
                prefixes = {f"Characters/{hero[1]}/"}
            elif part:
                prefixes = {"Characters/"}
                equipment = part[1].casefold()
    else:
        prefixes = {re.split(r'/textures?/', mask, flags=re.I)[0] + '/'}
    for prefix in prefixes:
        for path, _, mount in index.prefix_entries(prefix):
            if mount == MOUNT and equipment in path.casefold() and re.search(r'/MI_[^/]+\.uasset$', path, re.I):
                candidates[path[:-7].casefold()] = path[:-7]
    for path in project_materials:
        candidates[path.casefold()] = path

    matches = []
    for path in candidates.values():
        jobs.checkpoint()
        try:
            if (dye_off_target(path) or "").casefold() == mask.casefold():
                matches.append(path)
        except _ERRORS:
            continue
    return sorted(matches, key=lambda p: ("/lobby/" in p.casefold(), p.casefold()))


def _folder_bindings(folder, visible, lookup):
    """Only roll a former path up as far as the nearest surviving Library folder."""
    from atelier import texture_history

    prefix = folder.casefold() + "/"
    for records in (texture_history.stock_bindings(), texture_history.verified_moves(),
                    texture_history.RELOCATIONS, texture_history.retired()):
        for previous, bindings in records.items():
            key = previous.casefold()
            if not key.startswith(prefix):
                continue
            parent = key.rpartition("/")[0]
            if visible is not None:
                while len(parent) >= len(prefix) and parent not in visible:
                    parent = parent.rpartition("/")[0]
            if parent != prefix[:-1]:
                continue
            mounted = _installed(previous, lookup)
            for owner, slot, *destination in bindings:
                # A still-mounted file may have *some* consumers redirected. Never
                # infer that from a changed slot alone. Require an explicit move.
                if mounted and not destination:
                    continue
                if exact := _installed(owner, lookup):
                    yield exact, previous, slot, destination[0] if destination else None


def moved_textures(folder, visible=None):
    """Resolve former texture names against current, mounted material slots."""
    from atelier import import_server, index
    from atelier.web.browse import stock_texture_has_library_card

    parts = config.validate_game_rel(folder)
    if (len(parts) < 3 or parts[0].lower() not in ('characters', 'vfx') or '\\' in folder
            or (parts[1].isdigit() and len(parts[2]) == 7 and parts[2].isdigit()
                and not parts[2].startswith(parts[1]))):
        raise ValueError("Choose a costume texture folder.")
    lookup = index.index_lookup()
    if not lookup:
        return []
    candidates = {}
    for owner, previous, slot, destination in _folder_bindings(folder, visible, lookup):
        candidates.setdefault(owner, set()).add((previous, slot, destination))

    # The native reader only sees game data. Opening a folder must never apply
    # project overrides or launch the fallback extraction pipeline.
    found = {}
    for owner, slots in candidates.items():
        jobs.checkpoint()
        try:
            material = import_server.material(owner) or {}
        except jobs.Cancelled:
            raise
        except _ERRORS:
            continue
        for previous, slot, destination in slots:
            if (material.get("texture_classes") or {}).get(slot, "Texture2D") != "Texture2D":
                continue
            path = _installed((material.get("textures") or {}).get(slot), lookup)
            if not path or path.casefold() == previous.casefold() or not stock_texture_has_library_card(path):
                continue
            if destination and destination.casefold() != path.casefold():
                continue
            found[previous.casefold(), path.casefold()] = {"previous": previous, "path": path}
    return [found[key] for key in sorted(found)]


def _shared(path):
    # Discovery caution only. Never infer exclusive use from a local folder.
    return bool(re.search(r'(?:^|/)(?:common|commondedup|shared|\d{4}commonmaterial)(?:/|$)', path, re.I))


def texture_impact(path, reference, generation, *, limit=None):
    """Summarise one pinned reverse record. Direct imports cannot prove active use."""
    outcome, users = 'unverified', []
    if reference and reference.path == path:
        outcome = reference.outcome if reference.generation == generation else 'stale'
        if outcome in ('complete', 'partial'):
            users = sorted(set(reference.importers))
            if reference.issues or len(users) != len(reference.importers):
                outcome = 'partial'
    if len(users) > 1:
        ownership = 'shared'
        count = str(len(users)) if outcome == 'complete' else f'at least {len(users)}'
        reason = f'This texture is shared by {count} installed packages.'
        recovery = 'Review the affected packages or check Make private in Assembly.'
    elif len(users) == 1 and outcome == 'complete':
        ownership = 'exclusive_within_scope'
        reason = 'One installed package imports this texture. It may serve several surfaces.'
        recovery = 'Check the material and its surfaces before editing the texture.'
    else:
        ownership = 'unknown'
        reason = ('No direct package import was found.' if outcome == 'complete'
                  else 'The installed users of this texture could not be verified.')
        recovery = 'Check the material links and refresh the game index before editing.'
    shown = users[:limit]
    return dict(ownership=ownership, importers=shown, importer_count=len(users),
                importers_truncated=len(shown) < len(users), scope='Direct imports in the installed package store',
                outcome=outcome, reason=reason, recovery=recovery)


def impact(paths, *, limit=None):
    """Batch a requested inspection, never a catalogue or editor startup scan."""
    from atelier import asset_evidence
    paths = tuple(dict.fromkeys(paths))
    if not paths:
        return {}
    generation = asset_evidence.generation()
    references = asset_evidence.references_many(paths, generation)
    return {path: texture_impact(path, references.get(path), generation, limit=limit) for path in paths}


def collect(materials, index):
    from atelier.web.browse import stock_texture_has_library_card

    grouped = {}
    for part, material, params in materials:
        for slot, path in (params.get("textures") or {}).items():
            if not (exact := _installed(path, index)):
                continue
            row = grouped.setdefault((part, exact), {"group": part, "path": exact,
                "library_link": stock_texture_has_library_card(exact),
                "shared": _shared(exact), "roles": set(), "materials": set()})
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


def _cooked_layout(path, document, base):
    """Keep only the compact slot table, never the decoded mesh or project state."""
    from atelier.handlers.meshstudio import stock_slot_layout
    slots = stock_slot_layout(path, base, document)
    if not 0 < len(slots) <= 256:
        raise ValueError('The installed slot table is missing or too large.')
    return tuple(dict(index=s['index'], slot=s['slot'], mi=s['mi'],
                      via='unknown' if s['problems'] and s['via'] != 'empty' else s['via'])
                 for s in slots)


def _load_layouts(paths, native):
    """Import cold meshes once. Group any remaining reads by exact winning container."""
    from atelier import asset_evidence, import_server
    from atelier.handlers.costume_components import _Stock
    from atelier.inflight import key_lock

    with key_lock('costume-slot-layouts'):
        stamp = asset_evidence.reader_revision()
        stock = _Stock()
        keys = {path: (stamp, path, winner) for path in paths if (winner := stock.indexed(path))}
        layouts = {}
        for path, key in keys.items():
            jobs.checkpoint()
            if key in _COOKED_LAYOUTS:
                layouts[path] = _COOKED_LAYOUTS[key]
            elif native:
                try:
                    import_server.mesh(path)
                    if slots := import_server.mesh_slots(path):
                        layouts[path] = slots
                except _READ_ERRORS:
                    continue
        missing = keys.keys() - layouts.keys()
        try:
            fresh = stock.batch(missing, 'mesh_layout', _cooked_layout) if missing else {}
        except _READ_ERRORS:
            fresh = {}  # A decoder timeout must not discard successful native imports.
        jobs.checkpoint()
        if asset_evidence.reader_revision() != stamp:
            return {}
        layouts.update(fresh)
        for path, slots in fresh.items():
            _COOKED_LAYOUTS[keys[path]] = slots
        while len(_COOKED_LAYOUTS) > 128:
            _COOKED_LAYOUTS.popitem(last=False)
        return layouts


def _costume_layouts(selected):
    """Native slots are published by mesh import. Never fall back to a Paks-wide scan."""
    from atelier import import_server

    layouts = {}
    paths = dict.fromkeys(row['game_rel'] for row in selected)
    native = import_server.available()
    if native:
        for path in paths:
            jobs.checkpoint()
            try:
                if slots := import_server.mesh_slots(path):
                    layouts[path] = slots
            except _READ_ERRORS:
                continue
    if missing := [path for path in paths if path not in layouts]:
        try:
            layouts.update(_load_layouts(missing, native))
        except _READ_ERRORS:
            pass  # Keep verified siblings. The caller records every missing layout.
    return layouts


def find(skin_id, view, *, project_slots=False, body_only=False):
    if not isinstance(skin_id, str) or not re.fullmatch(r"[0-9]{7}", skin_id):
        raise ValueError("Choose a costume first.")
    if view not in ("gameplay", "lobby"):
        raise ValueError("Choose Gameplay or Lobby.")
    from atelier.handlers.costume_components import review_components
    with review_components(skin_id, view) if project_slots else nullcontext():
        return _find(skin_id, view, project_slots=project_slots, body_only=body_only)


def _find(skin_id, view, *, project_slots, body_only):
    from atelier.handlers.material import read_material_original, read_material
    from atelier.handlers.material_preview import preview_inputs
    from atelier.handlers.meshstudio import material_bindings
    from atelier.index import index_lookup

    index = index_lookup()
    if not index:
        raise RuntimeError("The installed game index is unavailable.")
    issues = {}

    def issue(code, path, reason, recovery='Check the installed game files and review the costume again.'):
        issues[code, path] = dict(code=code, path=path, reason=reason, recovery=recovery)

    records = {}
    for row in _meshes(skin_id, view):
        if body_only and row.get('kind') != 'body':
            continue
        if row.get("kind") not in ("body", "weapon", "deployable", "ability_equipment"):
            issue('mesh_kind', row.get('game_rel') or skin_id, 'This component type could not be checked.',
                  'Inspect the attachment separately in Model Studio.')
            continue
        if (path := _installed(row.get("game_rel"), index)) and path == row["game_rel"]:
            shape = row.get("lobby_shape")
            key = (path, shape)
            if key not in records or row["kind"] == "ability_equipment":
                records[key] = {**row, "game_rel": path}
        else:
            issue('mesh_missing', row.get('game_rel') or skin_id, 'The exact installed mesh was not found.')
    if len(records) > 32:
        issue('mesh_limit', skin_id, 'Only the first 32 meshes were checked.')
    elif not records and not issues:
        issue('mesh_missing', skin_id, 'No meshes were found for this form.')
    selected = list(records.values())[:32]

    @lru_cache(maxsize=1)
    def layouts():
        return _costume_layouts(selected)

    def read_slots(path):
        return layouts().get(path, ())

    targets = set()
    slots = []
    with tempfile.TemporaryDirectory(prefix="atelier-costume-refs-") as scratch, (
            nullcontext() if project_slots else config.project_context(scratch)):
        for row in selected:
            jobs.checkpoint()
            # Resolve differently authored forms separately so an ambiguous assignment in
            # one view does not silently turn a different texture into a Library link.
            try:
                bindings = list(material_bindings(skin_id, [row], stock_slots=True, slot_reader=read_slots))
                if project_slots:
                    from atelier.handlers.hair_swap import preview_bindings
                    added = preview_bindings(bindings)
                    if added:
                        # Form comparison and pairing require installed slot indices.
                        # A preview-only index would identify a different surface.
                        issue('project_hair', row['game_rel'],
                              f'The saved hair swap adds {", ".join(added)} outside the installed slot table.',
                              'Inspect the added hair layers in Model Studio for each form.')
            except jobs.Cancelled:
                raise
            except _READ_ERRORS:
                issue('mesh_binding', row['game_rel'], 'This mesh or its material assignments could not be read.')
                continue
            if not bindings:
                issue('mesh_layout', row['game_rel'], 'The installed material slots could not be read.')
            for binding in bindings:
                if binding.get("hidden") or binding.get("preview_ability_weapon"):
                    continue
                if binding.get("mapping_error") or binding.get("mapping_via") == "ambiguous":
                    issue('mesh_mapping', row['game_rel'], 'A material slot is unreadable or ambiguous.')
                    continue
                if project_slots and (binding.get("mapping_via") not in ("imports", "component")
                        or binding.get("preview_game_rel") or binding.get("preview_hidden")
                        or binding.get("shared_slots") or binding.get("material_set_override")
                        or not binding.get("slot_name") or type(binding.get("slot_index")) is not int):
                    if binding.get("mapping_via") != "empty":
                        issue('project_slot', row['game_rel'], 'A slot is unverified, shared or overridden.',
                              'Check the visible sections and material assignments in Model Studio.')
                    continue
                if binding.get("mapping_via") not in ("imports", "component") and not (
                        binding.get("material_set_override") and binding.get("mapping_via") != "name"):
                    if binding.get("mapping_via") != "empty":
                        issue('mesh_mapping', row['game_rel'], 'A material slot is unreadable or ambiguous.')
                    continue
                if ((path := _installed(binding.get("game_rel"), index)) and path == binding['game_rel']
                        and path.rsplit("/", 1)[-1].lower().startswith("mi_")):
                    targets.add((group(row["kind"], path), path))
                    if project_slots:
                        slots.append(dict(mesh=row["game_rel"], slot=binding["slot_name"],
                                          slotIndex=binding["slot_index"], material=path,
                                          shape=row.get("lobby_shape"), kind=row["kind"]))
                else:
                    issue('material_missing', row['game_rel'], 'An exact installed material instance was not found.')

        @lru_cache(maxsize=192)
        def read(path):
            return (read_material(path, cache_only=True, bounded=True) if project_slots
                    else read_material_original(path, bounded=True))

        def inspect(path):
            jobs.checkpoint()
            missing = []

            def read_parent(parent):
                try:
                    if _installed(parent, index) != parent:
                        raise ValueError("No exact installed material parent.")
                    return read(parent)
                except _READ_ERRORS:
                    # preview_inputs can still use the child's own texture links.
                    missing.append(parent if isinstance(parent, str) else path)
                    raise ValueError("The installed parent could not be read.") from None

            try:
                # Inherited inputs are accepted only through an exact installed parent path.
                return preview_inputs(read(path), read_parent, lambda _: ()), missing
            except jobs.Cancelled:
                raise
            except _READ_ERRORS:
                return None, missing

        paths = sorted({path for _, path in targets})
        if len(paths) > 128:
            issue('material_limit', skin_id, 'Only the first 128 materials were checked.')
        resolved = {}
        with ThreadPoolExecutor(max_workers=4) as pool:
            pending = {path: pool.submit(copy_context().run, inspect, path) for path in paths[:128]}
            for path, future in pending.items():
                resolved[path], missing = future.result()
                for parent in missing:
                    issue('material_parent', parent, 'The inherited material inputs could not be checked.')
                if not resolved[path]:
                    issue('material_unreadable', path, 'The material inputs could not be read.')
        if project_slots:
            from atelier.handlers.custom_texture import assignments
            from atelier.added_assets import recorded_file_type
            for slot in slots:
                params = resolved.get(slot["material"]) or {}
                custom = assignments(slot["material"])
                slot["textures"] = {}
                for key, path in (params.get("textures") or {}).items():
                    if key in custom or not isinstance(path, str) or not path:
                        issue('texture_assignment', slot['material'], 'A texture assignment is custom or unreadable.',
                              'Review the texture assignments in Model Studio.')
                        continue
                    exact = _installed(path, index) or (path if recorded_file_type(path) == "texture" else None)
                    if exact and exact == path:
                        slot["textures"][key] = exact
                    else:
                        issue('texture_missing', slot['material'], 'A linked texture could not be found.')
            if not slots and not issues:
                issue('slot_missing', skin_id, 'No visible project material slots were found.')
            return {"slots": slots, "partial": bool(issues), "issues": list(issues.values())}
        materials = []
        for part, path in sorted(targets):
            if not (params := resolved.get(path)):
                continue
            textures = params.get('textures') or {}
            exact = {key: p for key, p in textures.items() if p and _installed(p, index) == p}
            if len(exact) != len(textures):
                issue('texture_missing', path, 'An exact installed texture could not be found.')
            materials.append((part, path, {'textures': exact}))
        rows = collect(materials, index)
        impacts = impact((row['path'] for row in rows), limit=32)
        for row in rows:
            row.update(impacts[row['path']])
            if row['ownership'] != 'unknown':
                row['shared'] = row['ownership'] == 'shared'
        return {"ok": True, "view": view, "textures": rows, "partial": bool(issues), "issues": list(issues.values())}
