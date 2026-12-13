"""Reconcile historical material slots with the installed game in a private Repatch stage."""
from collections import defaultdict
from functools import lru_cache
import gzip
from itertools import batched
import json
from pathlib import Path
import tempfile

from atelier import config, import_server, index, jobs, texture_history
from atelier.handlers import material, material_rebuild, texture
from atelier.texture_history import MOUNT
from atelier.unreal_names import add_names

CATALOGUE = Path(__file__).resolve().parents[1] / "texture_bindings.json.gz"
GAME = "/Game/Marvel/"


@lru_cache(maxsize=1)
def _history():
    with gzip.open(CATALOGUE, "rt", encoding="utf-8") as stream:
        return json.load(stream)


def _redirect_import(document, slot, target):
    """Keep the existing import indices and dependencies, removing the dead package."""
    obj, package = slot["import"], slot["package"]
    outer = obj["OuterIndex"]
    imports = document["Imports"]
    if (type(outer) is not int or not -len(imports) <= outer < 0 or imports[-outer-1] is not package
            or any(imp is not obj and imp.get("OuterIndex") == outer for imp in imports)):
        raise ValueError("The texture shares its package with other imports.")
    name = target.rsplit("/", 1)[-1]
    package["ObjectName"] = GAME + target
    obj.update(ObjectName=name, ClassName="Texture2D", ClassPackage="/Script/Engine")
    add_names(document, GAME + target, name, "Texture2D", "/Script/Engine")


class TextureRepair:
    """Resolve moves only through known, still-mounted material and parameter identities.

    Supplied textures stay in the mod's namespace. Overriding their new shared
    destination would recolour unrelated costumes and merge independent edits.
    """

    def __init__(self, packages, work, mapping, skipped, extra_links=()):
        self.packages = {path.lower() for path in packages}
        self.work = work
        self.mapping = mapping
        self.skipped = skipped
        self.changes = []
        self._unknown = {}
        self._referenced = set()
        self.expected = {}
        self.rebased = {}
        self._current = {}
        self._summaries = {}
        self._owners = defaultdict(lambda: defaultdict(set))
        self._expected_moves = {}
        self._lookup = index.index_lookup()
        if not self._lookup or index.index_warnings():
            raise ValueError("The game index is incomplete. Check the game files in Settings.")
        self._local = texture_history.retired()
        self.extra = self._extra_links(packages, extra_links)
        for path, asset in packages.items():
            jobs.checkpoint()
            if not path.rsplit("/", 1)[-1].lower().startswith("t_"):
                continue
            # A texture can still exist while some of its old materials now use
            # a shared input. Only explicit moves apply to a still-mounted path.
            if self.mounted(path) and not texture_history.moves_for(path):
                continue
            links = self._repair_targets(path)
            if not links:
                if not self.mounted(path) and not texture_history.moves_for(path):
                    self._unknown[path.lower()] = path
                continue
            from atelier.handlers.mesh import find_name_table
            try:
                with open(asset, "rb") as stream:
                    _, names = find_name_table(stream.read(1024 * 1024), min_run=6)
                if not {GAME + path, "Texture2D", "Default__Texture2D"}.issubset(names):
                    raise ValueError("The package does not identify this 2D texture.")
            except (OSError, ValueError) as error:
                skipped.append(f"{path} — {error}")
                continue
            for (owner, slot), expected in links.items():
                if live := self.mounted(owner):
                    self._owners[live][slot].add(path)
                    if expected:
                        self._expected_moves[live, slot, path] = expected
                else:
                    skipped.append(f"{path} — material {owner} is no longer mounted.")

    @property
    def unlinked(self):
        # A mod may introduce its own texture and already wire it into its own material.
        return [path for key, path in self._unknown.items() if key not in self._referenced]

    def _bindings(self, path):
        known = dict.fromkeys(map(tuple, _history().get(path, ())))
        # The reviewed 11.5 moves fill gaps in older caches. Only use their
        # material and slot here. The installed game supplies today's target.
        for owner, slot, _ in texture_history.RELOCATIONS.get(path, ()):
            known[owner, slot] = None
        known.update(dict.fromkeys(self._local.get(path, ())))
        return list(known)

    def _repair_targets(self, path):
        # Independent slot history follows subsequent game renames. For a new
        # table-only match, require the exact stock input verified at capture.
        targets = {} if self.mounted(path) else dict.fromkeys(self._bindings(path) or self.extra.get(path, ()))
        for owner, slot, current in texture_history.moves_for(path):
            if current.lower() in self.packages:
                targets.pop((owner, slot), None)
            elif owner.lower() not in self.packages:
                targets.setdefault((owner, slot), current)
        return targets

    def mounted(self, path):
        entry = self._lookup.get(path.lower() + ".uasset")
        return entry[0][:-7] if entry and entry[2] == MOUNT else None

    def _extra_links(self, packages, rows):
        """One-run choices may only supply missing history for a selected mod texture."""
        if not isinstance(rows, (list, tuple)) or len(rows) > 128:
            raise ValueError("Provide up to 128 extra texture links.")
        extra = defaultdict(list)
        for row in rows:
            if not isinstance(row, dict) or not all(isinstance(row.get(k), str) for k in ("texture", "material", "slot")):
                raise ValueError("Choose a texture, a material path and a texture slot.")
            path, owner, name = row["texture"], row["material"].strip(), row["slot"].strip()
            if (path not in packages or self.mounted(path) or self._bindings(path) or texture_history.moves_for(path)
                    or not path.rsplit("/", 1)[-1].lower().startswith("t_")):
                raise ValueError("Choose a texture without a known binding in this mod.")
            owner = owner.removeprefix(GAME).removesuffix(".uasset")
            package, dot, obj = owner.rpartition(".")
            if dot and obj == package.rsplit("/", 1)[-1]:
                owner = package
            config.validate_game_rel(owner)
            if not owner.rsplit("/", 1)[-1].lower().startswith("mi_") or self.mounted(owner) != owner:
                raise ValueError(f"{owner} — use the exact material path from the current Library.")
            if owner.lower() in self.packages:
                raise ValueError(f"{owner} — this mod supplies its own material.")
            if not name:
                raise ValueError("Enter the texture slot name shown on the material.")
            extra[path].append((owner, name))
        return extra

    def _stock_asset(self, owner):
        # Never use project-added packages or a viewport JSON from before the update.
        with config.project_context(self.work):
            base = texture.ensure_work_base(owner, prefer_exact=True)
        if not base:
            raise ValueError(f"Could not extract {owner}.")
        return base + ".uasset"

    def _original(self, owner):
        document, _ = material_rebuild._decode(self._stock_asset(owner), owner, self.mapping, self.work, material.uat)
        return self._bindings_for(owner, document)

    @staticmethod
    def _bindings_for(owner, document):
        slots = material.unique_texture_slots(document, owner)
        return document, slots, {name: material.texture_slot_path(slot) for name, slot in slots.items()}

    def _verify_move_owners(self, bindings):
        # The mounted reader collapses repeated layer names. A table-only move
        # needs the complete stock parameters, even after an earlier summary read.
        owners = dict.fromkeys(live for (owner, _), expected in bindings.items()
                               if expected and (live := self.mounted(owner)) and live not in self._current)
        if len(owners) > 1:
            with config.project_context(self.work):
                texture.prefetch_exact(owners)
        for group in batched(owners, material_rebuild.MATERIAL_BATCH):
            jobs.checkpoint()
            assets = {owner: self._stock_asset(owner) for owner in group}
            decoded = material_rebuild.decode_batch(assets, self.mapping, self.work)
            for owner, asset in assets.items():
                jobs.checkpoint()
                pair = decoded.get(owner) or material_rebuild._decode(asset, owner, self.mapping, self.work, material.uat)
                _, _, self._current[owner] = self._bindings_for(owner, pair[0])

    def _destination(self, old):
        destinations = set()
        bindings = dict.fromkeys(self._bindings(old))
        for owner, slot, current in texture_history.moves_for(old):
            bindings.setdefault((owner, slot), current)
        self._verify_move_owners(bindings)
        for (owner, name), expected in bindings.items():
            jobs.checkpoint()
            live = self.mounted(owner)
            if not live:
                continue
            if live not in self._current and live not in self._summaries:
                # A single old normal map can be used by dozens of materials.
                # Resolve their live bindings with one mounted reader when possible.
                try:
                    data = import_server.material(live)
                except import_server.ImportError:
                    data = None
                if data and data.get("texture_classes"):
                    self._summaries[live] = {s: p for s, p in data["textures"].items()
                                             if data["texture_classes"].get(s) == "Texture2D"}
                else:
                    _, _, self._current[live] = self._original(live)
            slots = self._current[live] if live in self._current else self._summaries[live]
            path = slots.get(name)
            if expected and path != expected:
                raise ValueError(f"{old} — the texture for {live} · {name} changed again.")
            if path and (target := self.mounted(path)):
                destinations.add(target)
        if len(destinations) != 1:
            reason = "ambiguous current textures" if destinations else "no confirmed current texture"
            raise ValueError(f"{old} — {reason}.")
        return destinations.pop()

    def _save(self, stage, owner, document, changes, compiled=None):
        if not changes and owner not in self.rebased:
            return
        target = Path(stage, MOUNT, owner + ".uasset")
        expected = {name: slot["game_rel"] for name, slot in material.unique_texture_slots(document, owner).items()}
        if compiled:
            material._publish_material(str(compiled), str(target.parent))
        else:
            material._compile_material(document, str(Path(self.work, "relink.json")), str(target), self.mapping)
        self.expected[owner] = expected
        self.changes.extend({"material": owner, "slot": name, "before": before, "after": after}
                            for name, before, after in changes)
        return str(target)

    def repair_material(self, stage, owner, document, *, recovered=False):
        """Keep supplied assignments and migrate obsolete layouts using the installed game."""
        slots = material.unique_texture_slots(document, owner)
        changes = []
        for name, paths in self._owners.get(self.mounted(owner), {}).items():
            if material.texture_slot_path(slots.get(name), unresolved=True) not in paths:
                self.skipped.append(f"{owner} · {name} — kept the mod's own material assignment.")
        imports = defaultdict(list)
        for name, slot in slots.items():
            if old := material.texture_slot_path(slot, unresolved=True):
                self._referenced.add(old.lower())
                if old.lower() not in self.packages and not self.mounted(old):
                    imports[id(slot["import"])].append((name, old))
        for uses in imports.values():
            name, old = uses[0]
            try:
                target = self._destination(old)
            except ValueError as error:
                if recovered:
                    raise
                self.skipped.append(f"{owner} · {name} — {error}")
                continue
            _redirect_import(document, slots[name], target)
            changes.extend((slot_name, old, target) for slot_name, old in uses)
        if recovered:
            # The old mapping is for reading only. Even a sibling with no
            # moved slots may have the same obsolete material layout.
            if self.mounted(owner) != owner:
                raise ValueError("No matching current material was found.")
            current, _, _ = self._original(owner)
            signature = material_rebuild.override_signature(document, owner)
            document = material_rebuild.rebase_legacy_material(owner, document, current)
            self.rebased[owner] = signature
        return self._save(stage, owner, document, changes)

    def _restore_slots(self, owner, data):
        document, slots, current = data
        self._current[owner] = current
        changes = []
        for name, paths in self._owners[owner].items():
            path = next(iter(paths)) if len(paths) == 1 else None
            before = current.get(name)
            expected = self._expected_moves.get((owner, name, path))
            if expected and before == path:
                continue
            if expected and before != expected:
                self.skipped.append(f"{owner} · {name} — the current texture does not match the known move.")
                continue
            if not path or not before or not self.mounted(before):
                self.skipped.append(f"{owner} · {name} — no unique current texture binding.")
                continue
            material.repoint_texture(document, slots[name], {
                "game_rel": path, "object": path.rsplit("/", 1)[-1]})
            changes.append((name, before, path))
        return changes

    def _restore_group(self, group, stage, rebuilt):
        assets, pending, changes = {}, {}, {}
        for owner in group:
            jobs.checkpoint()
            try:
                config.validate_game_rel(owner)
                assets[owner] = self._stock_asset(owner)
            except (OSError, ValueError, RuntimeError) as error:
                self.skipped.append(f"{owner} — could not restore texture links. {error}")

        decoded = material_rebuild.decode_batch(assets, self.mapping, self.work)
        for owner, asset in assets.items():
            jobs.checkpoint()
            jobs.progress(f"Restoring texture links in {owner.rsplit('/', 1)[-1]}…")
            try:
                pair = decoded.get(owner) or material_rebuild._decode(asset, owner, self.mapping, self.work, material.uat)
                changes[owner] = self._restore_slots(owner, self._bindings_for(owner, pair[0]))
                if changes[owner]:
                    pending[owner] = pair[0]
            except (OSError, ValueError, RuntimeError, KeyError, TypeError) as error:
                self.skipped.append(f"{owner} — could not restore texture links. {error}")

        if not pending:
            return
        with tempfile.TemporaryDirectory(prefix=".link-", dir=self.work) as folder:
            compiled = material_rebuild.compile_batch(pending, self.mapping, folder)
            for owner, document in pending.items():
                jobs.checkpoint()
                try:
                    rebuilt.append(self._save(stage, owner, document, changes[owner], compiled.get(owner)))
                except (OSError, ValueError, RuntimeError, KeyError, TypeError) as error:
                    self.skipped.append(f"{owner} — could not restore texture links. {error}")

    def add_materials(self, stage, rebuilt):
        """Supply only missing owners. A bundled material always takes precedence."""
        owners = [owner for owner in self._owners if owner.lower() not in self.packages]
        with config.project_context(self.work):
            texture.prefetch_exact(owners)
        for group in batched(owners, material_rebuild.MATERIAL_BATCH):
            self._restore_group(group, stage, rebuilt)
        # Do not publish a partial replacement if a specific user choice failed.
        applied = {(change["after"], change["material"], change["slot"]) for change in self.changes}
        for path, bindings in self.extra.items():
            for owner, name in bindings:
                if (path, owner, name) not in applied:
                    raise ValueError(f"Could not link {path} to {owner} · {name}. Check the material and slot.")

    def verify(self, root):
        changed = defaultdict(list)
        for change in self.changes:
            changed[change["material"]].append((change["slot"], change["after"]))
        for group in batched(self.expected, material_rebuild.MATERIAL_BATCH):
            files = {owner: str(Path(root, MOUNT, owner + ".uasset")) for owner in group}
            decoded = material_rebuild.decode_batch(files, self.mapping, self.work)
            for owner, asset in files.items():
                jobs.checkpoint()
                pair = decoded.get(owner) or material_rebuild._decode(asset, owner, self.mapping, self.work, material.uat)
                if (owner in self.rebased and
                        material_rebuild.override_signature(pair[0], owner) != self.rebased[owner]):
                    raise ValueError(f"Material override read-back failed for {owner}.")
                slots = material.unique_texture_slots(pair[0], owner)
                if ({name: slot["game_rel"] for name, slot in slots.items()} != self.expected[owner]
                        or any(material.texture_slot_path(slots.get(name)) != path
                               for name, path in changed[owner])):
                    raise ValueError(f"Texture link read-back failed for {owner}.")
