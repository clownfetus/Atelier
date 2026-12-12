"""Reconcile historical material slots with the installed game in a private Repatch stage."""
from collections import Counter, defaultdict
from functools import lru_cache
import gzip
import json
from pathlib import Path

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


def _slots(document, owner):
    """A repeated name (for example on two layers) is not a unique slot."""
    export = material._material_export(document, owner)
    if export is not document["Exports"][0]:
        raise ValueError("The first export is not the selected material.")
    array = material._gn(material._ex_props(export), "TextureParameterValues") or {}
    counts = Counter((material._mat_pname(entry) or "").casefold() for entry in array.get("Value") or [])
    slots = material.texture_slots(document)
    if any(counts[name.casefold()] != 1 for name in slots):
        raise ValueError("The material has ambiguous texture parameters.")
    return slots


def _texture(slot, *, unresolved=False):
    """retoc reports an import as Object when the package has disappeared."""
    if not slot or (slot["class"] != "Texture2D" and not (unresolved and slot["class"] == "Object")):
        return None
    path = slot["game_rel"]
    if (slot["import"]["ObjectName"] == path.rsplit("/", 1)[-1]
            and slot["package"]["ClassName"] == "Package" and not slot["package"]["OuterIndex"]):
        return path
    return None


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
        self._current = {}
        self._owners = defaultdict(lambda: defaultdict(set))
        self._lookup = index.index_lookup()
        if not self._lookup or index.index_warnings():
            raise ValueError("The game index is incomplete. Check the game files in Settings.")
        self._local = texture_history.retired()
        self.extra = self._extra_links(packages, extra_links)
        for path, asset in packages.items():
            jobs.checkpoint()
            if not path.rsplit("/", 1)[-1].lower().startswith("t_") or self.mounted(path):
                continue
            links = self._bindings(path) or self.extra.get(path)
            if not links:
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
            for owner, slot in links:
                if live := self.mounted(owner):
                    self._owners[live][slot].add(path)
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
            if (path not in packages or self.mounted(path) or self._bindings(path)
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

    def _original(self, owner):
        # Never use project-added packages or a viewport JSON from before the update.
        with config.project_context(self.work):
            base = texture.ensure_work_base(owner, prefer_exact=True)
        if not base:
            raise ValueError(f"Could not extract {owner}.")
        document, _ = material_rebuild._decode(base + ".uasset", owner, self.mapping, self.work, material.uat)
        self._current[owner] = {name: _texture(slot) for name, slot in _slots(document, owner).items()}
        return document

    def _destination(self, old):
        destinations = set()
        for owner, name in self._bindings(old):
            jobs.checkpoint()
            live = self.mounted(owner)
            if not live:
                continue
            if live not in self._current:
                # A single old normal map can be used by dozens of materials.
                # Resolve their live bindings with one mounted reader when possible.
                try:
                    data = import_server.material(live)
                except import_server.ImportError:
                    data = None
                if data and data.get("texture_classes"):
                    self._current[live] = {s: p for s, p in data["textures"].items()
                                           if data["texture_classes"].get(s) == "Texture2D"}
                else:
                    self._original(live)
            path = self._current[live].get(name)
            if path and (target := self.mounted(path)):
                destinations.add(target)
        if len(destinations) != 1:
            reason = "ambiguous current textures" if destinations else "no confirmed current texture"
            raise ValueError(f"{old} — {reason}.")
        return destinations.pop()

    def _save(self, stage, owner, document, changes):
        if not changes:
            return None
        target = Path(stage, MOUNT, owner + ".uasset")
        expected = {name: slot["game_rel"] for name, slot in _slots(document, owner).items()}
        material._compile_material(document, str(Path(self.work, "relink.json")), str(target), self.mapping)
        self.expected[owner] = expected
        self.changes.extend({"material": owner, "slot": name, "before": before, "after": after}
                            for name, before, after in changes)
        return str(target)

    def repair_material(self, stage, owner, document):
        """Fix missing external inputs without rebasing over a mod author's custom material."""
        slots = _slots(document, owner)
        changes = []
        for name, paths in self._owners.get(self.mounted(owner), {}).items():
            if _texture(slots.get(name), unresolved=True) not in paths:
                self.skipped.append(f"{owner} · {name} — kept the mod's own material assignment.")
        imports = defaultdict(list)
        for name, slot in slots.items():
            if old := _texture(slot, unresolved=True):
                self._referenced.add(old.lower())
                if old.lower() not in self.packages and not self.mounted(old):
                    imports[id(slot["import"])].append((name, old))
        for uses in imports.values():
            name, old = uses[0]
            try:
                target = self._destination(old)
            except ValueError as error:
                self.skipped.append(f"{owner} · {name} — {error}")
                continue
            _redirect_import(document, slots[name], target)
            changes.extend((slot_name, old, target) for slot_name, old in uses)
        return self._save(stage, owner, document, changes)

    def add_materials(self, stage, rebuilt):
        """Supply only missing owners. A bundled material always takes precedence."""
        owners = [owner for owner in self._owners if owner.lower() not in self.packages]
        with config.project_context(self.work):
            texture.prefetch_exact(owners)
        for owner in owners:
            jobs.checkpoint()
            jobs.progress(f"Restoring texture links in {owner.rsplit('/', 1)[-1]}…")
            try:
                document = self._original(owner)
                slots = _slots(document, owner)
                changes = []
                for name, paths in self._owners[owner].items():
                    before = _texture(slots.get(name))
                    if len(paths) != 1 or not before or not self.mounted(before):
                        self.skipped.append(f"{owner} · {name} — no unique current texture binding.")
                        continue
                    path = next(iter(paths))
                    material._repoint_diffuse(document, slots[name], {
                        "game_rel": path, "object": path.rsplit("/", 1)[-1]})
                    changes.append((name, before, path))
                if asset := self._save(stage, owner, document, changes):
                    rebuilt.append(asset)
            except (OSError, ValueError, RuntimeError, KeyError, TypeError) as error:
                self.skipped.append(f"{owner} — could not restore texture links. {error}")
        # Do not publish a partial replacement if a specific user choice failed.
        applied = {(change["after"], change["material"], change["slot"]) for change in self.changes}
        for path, bindings in self.extra.items():
            for owner, name in bindings:
                if (path, owner, name) not in applied:
                    raise ValueError(f"Could not link {path} to {owner} · {name}. Check the material and slot.")

    def verify(self, root):
        for owner, expected in self.expected.items():
            jobs.checkpoint()
            asset = Path(root, MOUNT, owner + ".uasset")
            document, _ = material_rebuild._decode(str(asset), owner, self.mapping, self.work, material.uat)
            slots = _slots(document, owner)
            if ({name: slot["game_rel"] for name, slot in slots.items()} != expected
                    or any(_texture(slots.get(change["slot"])) != change["after"]
                           for change in self.changes if change["material"] == owner)):
                raise ValueError(f"Texture link read-back failed for {owner}.")
