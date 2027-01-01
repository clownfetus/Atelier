# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Review typed Widget Blueprint colours and patch their cooked export payloads."""
import json
import math
import shutil
import struct
import tempfile
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from atelier import config, jobs, paths, tools
from atelier.storage import publish_files


_COLOUR = struct.Struct("<4f")
_EXTENSIONS = (".uasset", ".uexp", ".ubulk", ".uptnl")
_PREVIEW_LIMIT = 50


def is_widget(game_rel):
    return game_rel.replace("\\", "/").rsplit("/", 1)[-1].lower().startswith("wbp_")


def _type(node):
    tag = node.get("$type")
    return tag.split(",", 1)[0].rsplit(".", 1)[-1] if isinstance(tag, str) else ""


def _encode(values):
    if (not isinstance(values, (list, tuple)) or len(values) != 4 or
            any(type(value) not in (int, float) and value not in ("+0", "-0") for value in values)):
        raise ValueError("Invalid Widget Blueprint colour value")
    try:
        numbers = [float(value) for value in values]
        if all(math.isfinite(value) for value in numbers):
            return _COLOUR.pack(*numbers)
    except (OverflowError, struct.error):
        pass
    raise ValueError("Widget Blueprint colour values must fit in a finite 32-bit float")


@dataclass
class _Property:
    path: tuple
    name: str
    value: dict
    active: bool
    offset: int | None = None

    def encoded(self):
        return _encode([self.value[channel] for channel in "RGBA"])


def _specified(slate_children):
    rule = next((child for child in slate_children if isinstance(child, dict) and
                 child.get("Name") == "ColorUseRule"), None)
    if rule is None or rule.get("IsZero") is True:
        return True
    value = rule.get("Value")
    return type(value) is int and value == 0 or isinstance(value, str) and value.rsplit("::", 1)[-1] == "UseColor_Specified"


def _properties(nodes, path, names, active=True):
    # Typed nested colour discovery is adapted from Rivals VFX Editor's colorParser.ts.
    # The cooked edit path only considers decoded structs with known float32 channel data.
    for index, node in enumerate(nodes):
        if not isinstance(node, dict) or node.get("IsZero") is True:
            continue
        kind, value = _type(node), node.get("Value")
        child_path = (*path, index)
        name = node.get("Name") or f"[{index}]"
        child_names = (*names, str(name))
        if kind == "StructPropertyData" and node.get("StructType") == "LinearColor":
            if (isinstance(value, list) and len(value) == 1 and isinstance(value[0], dict) and
                    _type(value[0]) == "LinearColorPropertyData" and value[0].get("IsZero") is not True):
                rgba = value[0].get("Value")
                if isinstance(rgba, dict) and _type(rgba) == "FLinearColor" and all(channel in rgba for channel in "RGBA"):
                    yield _Property(child_path, " › ".join(child_names), rgba, active)
        elif kind in ("StructPropertyData", "ArrayPropertyData") and isinstance(value, list):
            specified = active and (node.get("StructType") != "SlateColor" or _specified(value))
            yield from _properties(value, child_path, child_names, specified)


def _export_colours(document):
    for index, export in enumerate(document.get("Exports") or []):
        if isinstance(export, dict) and isinstance(export.get("Data"), list):
            name = str(export.get("ObjectName") or f"Export {index + 1}")
            yield export, list(_properties(export["Data"], (index,), (name,)))


def _locate(data, header_size, export, properties):
    offset, size = export.get("SerialOffset"), export.get("SerialSize")
    if type(offset) is not int or type(size) is not int:
        return
    start, end = offset - header_size, offset - header_size + size
    if not 0 <= start < end <= len(data):
        return
    groups = defaultdict(list)
    for prop in properties:
        try:
            groups[prop.encoded()].append(prop)
        except ValueError:
            continue
    for encoded, matches in groups.items():
        # Duplicate values are editable only when every matching byte sequence in this export
        # corresponds to a typed property. Native read-back confirms the property order.
        offsets = []
        pos = data.find(encoded, start, end)
        while pos != -1 and len(offsets) < len(matches):
            offsets.append(pos)
            pos = data.find(encoded, pos + 1, end)
        if pos == -1 and len(offsets) == len(matches):
            for prop, at in zip(matches, offsets):
                prop.offset = at


def _read_document(package, destination):
    jobs.checkpoint()
    result = tools.uat(["to_json", str(package), config.USMAP, str(destination)])
    document = destination / (package.stem + ".json")
    if result.returncode or not document.is_file():
        raise RuntimeError("Could not decode the Widget Blueprint with the current game mappings")
    decoded = json.loads(document.read_text(encoding="utf-8-sig"))
    if not isinstance(decoded, dict) or not isinstance(decoded.get("Exports"), list):
        raise ValueError("Could not decode the Widget Blueprint’s exports")
    return decoded


@dataclass
class _Package:
    source: Path
    payload_path: Path
    data: bytes
    document: dict
    colours: dict


def _load(game_rel, directory):
    from atelier.handlers.texture import ensure_work_base, missing_reason

    base = ensure_work_base(game_rel, prefer_exact=True)
    if not base or not Path(base + ".uasset").is_file():
        raise RuntimeError(missing_reason(game_rel, "Widget Blueprint"))
    source = Path(base + ".uasset").resolve()
    payload_path = source.with_suffix(".uexp")
    separate = payload_path.is_file()
    if not separate:
        payload_path = source
    data = payload_path.read_bytes()
    document = _read_document(source, directory)
    imports = document.get("Imports") if isinstance(document, dict) else None
    if not isinstance(imports, list) or not any(isinstance(node, dict) and
            node.get("ObjectName") == "WidgetBlueprintGeneratedClass" for node in imports):
        raise ValueError("Package is missing a decoded Widget Blueprint class")
    colours = {}
    header_size = source.stat().st_size if separate else 0
    for export, properties in _export_colours(document):
        _locate(data, header_size, export, properties)
        colours.update((prop.path, prop) for prop in properties if prop.active)
    return _Package(source, payload_path, data, document, colours)


def _resolve_edits(package, document):
    edits = document.get("widget_edits", []) if isinstance(document, dict) else None
    if not isinstance(edits, list):
        raise ValueError("Invalid saved Widget Blueprint colour edits")
    result = {}
    for entry in edits:
        if (not isinstance(entry, dict) or not isinstance(entry.get("path"), list) or
                any(type(index) is not int or index < 0 for index in entry["path"])):
            raise ValueError("Invalid saved Widget Blueprint colour path")
        path = tuple(entry["path"])
        prop = package.colours.get(path)
        if (prop is None or prop.offset is None or entry.get("name") != prop.name or
                _encode(entry.get("original")) != prop.encoded() or path in result):
            raise ValueError("A saved colour’s game property has changed or is unavailable in this game version")
        _encode(entry.get("value"))
        result[path] = entry
    return result


def _verified_files(package, edits, directory):
    """Only publish a same-size edit decoded as exactly the reviewed typed changes."""
    patched = bytearray(package.data)
    last_end = 0
    ordered = sorted(((package.colours[path], _encode(entry["value"])) for path, entry in edits.items()),
                     key=lambda item: item[0].offset)
    for prop, value in ordered:
        offset = prop.offset
        end = offset + _COLOUR.size
        if offset < last_end or patched[offset:end] != prop.encoded():
            raise ValueError("Could not verify the cooked Widget Blueprint colour locations")
        patched[offset:end] = value
        last_end = end
    changed = directory / "patched"
    changed.mkdir()
    files = []
    for extension in _EXTENSIONS:
        source = package.source.with_suffix(extension)
        if source.is_file():
            target = changed / source.name
            if source == package.payload_path:
                target.write_bytes(patched)
            else:
                shutil.copy2(source, target)
            files.append(target)
    if edits:
        # from_json can fail or change unrelated Blueprint exports. Compare the original
        # decode with the patched decode instead, retaining the original package layout.
        decoded = _read_document(changed / package.source.name, changed)
        by_path = {prop.path: prop for _, group in _export_colours(decoded) for prop in group}
        for prop, expected in ordered:
            actual = by_path.get(prop.path)
            if actual is None or actual.encoded() != expected:
                raise ValueError("Could not verify the edited Widget Blueprint colour after read-back")
            prop.value.update({channel: actual.value[channel] for channel in "RGBA"})
        if decoded != package.document:
            raise ValueError("Could not verify that the Widget Blueprint’s other properties were unchanged")
    return files


def preview(game_rel, document, transform, query):
    with tempfile.TemporaryDirectory(prefix="atelier-widget-review-") as scratch:
        directory = Path(scratch)
        package = _load(game_rel, directory)
        edits = _resolve_edits(package, document)
        colours, total, unavailable = [], 0, 0
        changes = 0
        sample = None
        for path, prop in package.colours.items():
            if query not in prop.name.casefold():
                continue
            total += 1
            if prop.offset is None:
                unavailable += 1
                continue
            original_bytes = prop.encoded()
            original = _COLOUR.unpack(original_bytes)
            before = list(_COLOUR.unpack(_encode(edits[path]["value"]))) if path in edits else list(original)
            after_bytes = _encode(transform(before) if transform else before)
            after = list(_COLOUR.unpack(after_bytes))
            for old, new in zip(before, after):
                if old != new:
                    changes += 1
                    sample = sample or {"before": old, "after": new}
            if after_bytes == original_bytes:
                edits.pop(path, None)
            else:
                edits[path] = {"path": list(path), "name": prop.name, "original": list(original), "value": after}
            if len(colours) < _PREVIEW_LIMIT:
                colours.append({"name": prop.name, "before": before, "after": after})
        if changes and edits:
            _verified_files(package, edits, directory)
        notes = []
        if not total:
            notes.append("No matching Widget Blueprint colours" if query else "No decoded Widget Blueprint colours")
        if unavailable:
            notes.append(f"Unavailable colours with unconfirmed cooked locations ({unavailable})")
        return {"document": {**document, "widget_edits": list(edits.values())}, "changes": changes, "sample": sample,
                "note": ". ".join(notes) or None, "colours": colours, "colour_count": total - unavailable}


def stage_widget(stage, game_rel):
    candidates = (config.project_base(game_rel), config.project_base_legacy(game_rel))
    sidecar = next((path for base in candidates if (path := Path(base + ".json")).is_file()), None)
    document = json.loads(sidecar.read_text(encoding="utf-8-sig")) if sidecar else {}
    if isinstance(document, dict) and document.get("widget_edits", []) == []:
        raise ValueError("No saved Widget Blueprint colour edits")
    with tempfile.TemporaryDirectory(prefix="atelier-widget-build-") as scratch:
        directory = Path(scratch)
        package = _load(game_rel, directory)
        edits = _resolve_edits(package, document)
        files = _verified_files(package, edits, directory)
        destination = (Path(stage) / paths.pak_game_path(game_rel)).parent
        publish_files(files, destination)
    return game_rel.rsplit("/", 1)[-1]
