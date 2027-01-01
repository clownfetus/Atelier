# SPDX-License-Identifier: GPL-3.0-only
# Parameter identity and raw-export recovery adapted from X-zant/Repak-X (GPL-3.0),
# revision 1bb9c9398305673bb8426f32ca191394257a9ed5:
# repak-x/src/modules/vfx-updater/lib/materialParams.ts and repak-x/src/vfx_updater/commands.rs.
# Modified for Atelier on 26 November 2026.
# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Rebuild cooked material overrides onto the equivalent current-patch material."""
import hashlib
import json
import math
import os
from pathlib import Path
import struct
import tempfile

from atelier import config, jobs, tools
from atelier.handlers import material
from atelier.paths import pak_game_path
from atelier.properties import mark_changed
from atelier.storage import publish_project_json


_PARAMETER_LISTS = {"scalar": "ScalarParameterValues", "vector": "VectorParameterValues"}
_ASSOCIATIONS = ("LayerParameter", "BlendParameter", "GlobalParameter")
_ZERO = {"scalar": 0.0, "vector": (0.0, 0.0, 0.0, 0.0)}


def _label(key):
    kind, name, association, index = key
    return f"{name} ({kind}, {association}, index {index})"


def _fields(value, owner):
    if not isinstance(value, list) or any(not isinstance(field, dict) for field in value):
        raise ValueError(f"Invalid material properties in {owner}")
    return value


def _field(fields, name):
    fields = [field for field in fields if field.get("Name") == name]
    if len(fields) > 1:
        raise ValueError(f"Ambiguous material property {name}")
    return fields[0] if fields else None


def _tag(node):
    tag = node.get("$type")
    return tag.split(",", 1)[0].rsplit(".", 1)[-1] if isinstance(tag, str) else ""


def _parameter_key(kind, fields):
    info = _field(fields, "ParameterInfo") or {}
    identity = _fields(info.get("Value"), "ParameterInfo")
    name = (_field(identity, "Name") or {}).get("Value")
    if not isinstance(name, str) or not name:
        raise ValueError(f"A material {kind} is missing its parameter name")
    association_field = _field(identity, "Association")
    association = "GlobalParameter"
    if association_field is not None:
        association = association_field.get("Value")
        if association is None and association_field.get("IsZero") is True:
            association = "LayerParameter"
        elif type(association) is int and 0 <= association < len(_ASSOCIATIONS):
            association = _ASSOCIATIONS[association]
        elif isinstance(association, str):
            association = association.rsplit("::", 1)[-1]
    index_field = _field(identity, "Index")
    index = -1
    if index_field is not None:
        index = 0 if index_field.get("IsZero") is True else index_field.get("Value")
    if association not in _ASSOCIATIONS or type(index) is not int:
        raise ValueError(f"Invalid material parameter association or index for {name}")
    return kind, name, association, index


def _number(value, key):
    if type(value) not in (int, float) and value not in ("+0", "-0"):
        raise ValueError(f"Invalid numeric value for {_label(key)}")
    try:
        number = float(value)
        if math.isfinite(number):
            struct.pack("<f", number)
            return number
    except OverflowError:
        pass
    raise ValueError(f"Invalid numeric value for {_label(key)}")


def _parameter_value(key, node):
    kind = key[0]
    if node is None:
        return _ZERO[kind]
    expected_type = "FloatPropertyData" if kind == "scalar" else "StructPropertyData"
    if _tag(node) not in ("", expected_type) or (kind == "vector" and
            node.get("StructType") not in (None, "LinearColor")):
        raise ValueError(f"Invalid parameter type for {_label(key)}")
    if node.get("IsZero") is True:
        return _ZERO[kind]
    if kind == "scalar":
        return _number(node.get("Value"), key)
    contents = _fields(node.get("Value"), _label(key))
    if len(contents) == 1 and _tag(contents[0]) in ("", "LinearColorPropertyData"):
        colour = contents[0].get("Value")
        if isinstance(colour, dict) and all(channel in colour for channel in "RGBA"):
            return tuple(_number(colour[channel], key) for channel in "RGBA")
    raise ValueError(f"Invalid colour value for {_label(key)}")


def _parameters(export):
    values = {}
    props = _fields(export.get("Data", export.get("Value")), "the material export")
    for kind, name in _PARAMETER_LISTS.items():
        array = _field(props, name)
        if array is None or array.get("IsZero") is True:
            continue
        for entry in _fields(array.get("Value"), name):
            fields = _fields(entry.get("Value"), name)
            key = _parameter_key(kind, fields)
            node = _field(fields, "ParameterValue")
            values.setdefault(key, []).append((entry, node, _parameter_value(key, node)))
    return values


def parameter_values(export):
    """Read full-precision overrides while detecting ambiguous source identities."""
    parameters = _parameters(export)
    ambiguous = [_label(key) for key, matches in parameters.items() if len(matches) != 1]
    if ambiguous:
        raise ValueError("Ambiguous material parameters: " + ", ".join(ambiguous))
    return {key: entries[0][2] for key, entries in parameters.items()}


def _matches(export, edits, missing_message):
    target = _parameters(export)
    missing = [_label(key) for key in edits if key not in target]
    ambiguous = [_label(key) for key in edits if key in target and len(target[key]) != 1]
    problems = []
    if missing:
        problems.append(missing_message + ", ".join(missing))
    if ambiguous:
        problems.append("Ambiguous current material parameters: " + ", ".join(ambiguous))
    if problems:
        raise RuntimeError(". ".join(problems))
    return {key: target[key][0] for key in edits}


def _float_bytes(value):
    if isinstance(value, tuple):
        return struct.pack("<4f", *value)
    return struct.pack("<f", value)


def editor_number(value, key):
    """Submitted controls must survive conversion to a cooked float."""
    if type(value) not in (int, float):
        raise ValueError(f"Choose a finite number for {key[1]}.")
    number = _number(value, key)
    if number and struct.unpack("<f", _float_bytes(number))[0] == 0:
        raise ValueError(f"The value for {key[1]} is too small to store.")
    return number


def editable_colour(entry, node):
    """Omitted structs may retain display values that the cooker never writes."""
    if not node or node.get("IsZero") or entry.get("IsZero"):
        return None
    colour = material._mat_color(entry)
    if colour and not node["Value"][0].get("IsZero"):
        return colour


def validate_named_edits(export, colors, scalars):
    """A name can select one editable parameter, never all matching layers."""
    if not isinstance(colors, dict) or not isinstance(scalars, dict):
        raise ValueError("Choose valid material controls.")
    if not colors and not scalars:
        return
    named = {}
    for key, rows in _parameters(export).items():
        group = named.setdefault((key[0], key[1].casefold()), [])
        group.extend((key, entry, node) for entry, node, _ in rows)
    for kind, edits in (("vector", colors), ("scalar", scalars)):
        for name, value in edits.items():
            if not isinstance(name, str) or not name:
                raise ValueError("Choose a named material control.")
            matches = named.get((kind, name.casefold()), ())
            if len(matches) > 1:
                raise ValueError(f"The material has ambiguous parameters named {name}. "
                                 "Check the material layers before editing.")
            if not matches or matches[0][0][1] != name:
                raise ValueError(f"The material has no matching parameter named {name}. Reopen it and try again.")
            key, entry, node = matches[0]
            if (not node or entry.get("IsZero") or _field(entry["Value"], "ParameterInfo").get("IsZero")
                    or (kind == "vector" and not editable_colour(entry, node))):
                raise ValueError(f"The material has no editable value for {name}.")
            if kind == "vector":
                if not isinstance(value, (list, tuple)) or len(value) != 4:
                    raise ValueError(f"Choose four colour components for {name}.")
                for channel in value:
                    editor_number(channel, key)
            else:
                editor_number(value, key)


def _write_value(entry, node, value):
    is_vector = isinstance(value, tuple)
    if node is None:
        node = {"Name": "ParameterValue", "IsZero": True,
                "$type": ("UAssetAPI.PropertyTypes.Structs.StructPropertyData, UAssetAPI"
                          if is_vector else
                          "UAssetAPI.PropertyTypes.Objects.FloatPropertyData, UAssetAPI")}
        if is_vector:
            node["StructType"] = "LinearColor"
        entry["Value"].append(node)
    was_zero = node.get("IsZero") is True
    mark_changed(entry, node)
    if is_vector:
        if was_zero or not node.get("Value"):
            node["Value"] = [{
                "$type": "UAssetAPI.PropertyTypes.Structs.LinearColorPropertyData, UAssetAPI",
                "Name": "ParameterValue",
                "Value": {"$type": "UAssetAPI.UnrealTypes.FLinearColor, UAssetAPI"},
            }]
        node["Value"][0]["Value"].update(zip("RGBA", value))
    else:
        node["Value"] = value


def transfer_parameters(export, edits, *, missing_message="Missing current material parameters: "):
    """Set values on their matching current entries and retain the current struct metadata."""
    for key, (entry, node, before) in _matches(export, edits, missing_message).items():
        value = edits[key]
        if _float_bytes(before) != _float_bytes(value):
            _write_value(entry, node, value)


def transfer_components(export, key, value, mask):
    """Update only reviewed vector components, retaining raw signed-zero fields."""
    entry, node, before = _matches(export, (key,), "Missing current material parameter: ")[key]
    colour = editable_colour(entry, node)
    if key[0] != "vector" or not colour:
        raise ValueError("This colour has no editable authored components.")
    for index in mask:
        if _float_bytes(before[index]) != _float_bytes(value[index]):
            mark_changed(entry, node)
            colour["RGBA"[index]] = value[index]


def _decode(asset, game_rel, mapping, work, converter):
    with tempfile.TemporaryDirectory(prefix=".material-read-", dir=work) as conversion:
        jobs.checkpoint()
        result = converter(["to_json", os.path.abspath(asset), mapping, conversion])
        if result.returncode != 0:
            reason = (result.stderr or result.stdout or "to_json failed").strip()[-500:]
            raise RuntimeError(f"Material decode failed: {reason}")
        expected = os.path.join(conversion, os.path.basename(game_rel) + ".json")
        if not os.path.isfile(expected):
            raise RuntimeError("Material conversion produced no JSON")
        with open(expected, encoding="utf-8-sig") as stream:
            document = json.load(stream)

    return _validated(document, game_rel, mapping)


def _validated(document, game_rel, mapping):
    if not isinstance(document, dict) or not isinstance(document.get("Exports"), list):
        raise ValueError("Material conversion produced invalid JSON")
    _fields(document["Exports"], "the exports table")
    _fields(document.get("Imports"), "the imports table")
    export = material._material_export(document, game_rel)
    if _tag(export) == "RawExport":
        raise material.UndecodedMaterial(f"{os.path.basename(game_rel)} is undecoded with {os.path.basename(mapping)}")
    if _tag(export) != "NormalExport" or not isinstance(export.get("Data"), list):
        raise ValueError("MaterialInstanceConstant conversion produced invalid export data")
    return document, export


# Bound resident documents and the time between progress updates. UAssetTool
# parallelises each batch internally, loading the mapping once for all files.
MATERIAL_BATCH = 16


def _batch(action, files, mapping, output):
    """Use fresh output paths and accept a batch only when every file was converted."""
    paths = {owner: Path(path).resolve() for owner, path in files.items()}
    if (len(paths) < 2 or len(set(paths.values())) != len(paths)
            or not all(path.is_file() for path in paths.values())):
        return {}
    base = Path(os.path.commonpath([p.parent for p in paths.values()]))
    suffix = ".json" if action == "batch_to_json" else ".uasset"
    targets = {owner: output / path.relative_to(base).with_suffix(suffix) for owner, path in paths.items()}
    jobs.checkpoint()
    result = tools.uat_json({"action": action, "file_paths": list(map(str, paths.values())),
                             "base_path": str(base), "output_path": str(output.resolve()),
                             "usmap_path": os.path.abspath(mapping)})
    jobs.checkpoint()
    counts = result.get("data")
    if (result.get("success") and isinstance(counts, dict) and counts.get("success_count") == len(paths)
            and counts.get("fail_count") == 0 and all(p.is_file() and p.stat().st_size for p in targets.values())):
        return targets
    return {}


def decode_batch(files, mapping, work, *, raw=None):
    """Leave unsupported workers, raw exports and invalid documents to the individual reader."""
    if len(files) < 2 or not mapping or not os.path.isfile(mapping):
        return {}
    documents = {}
    try:
        with tempfile.TemporaryDirectory(prefix=".read-", dir=work) as folder:
            outputs = _batch("batch_to_json", files, mapping, Path(folder))
            for owner, path in outputs.items():
                jobs.checkpoint()
                try:
                    with path.open(encoding="utf-8-sig") as stream:
                        documents[owner] = _validated(json.load(stream), owner, mapping)
                except material.UndecodedMaterial:
                    if raw is not None:
                        raw.add(owner)
                except (ValueError, RuntimeError, OSError):
                    continue
    except (ValueError, RuntimeError, OSError):
        return {}
    return documents


def decode_source_batch(files, mapping, older_mappings, work):
    """Only confirmed raw instances may use an older mapping. Keep each retry bounded."""
    raw = set()
    decoded = decode_batch(files, mapping, work, raw=raw)
    recovered = {}
    if len(raw) > 1:
        for older in older_mappings.paths():
            remaining = {key: path for key, path in files.items() if key in raw}
            recovered.update(decode_batch(remaining, older, work))
            raw.difference_update(recovered)
            if len(raw) < 2:
                break
    return decoded, recovered


def compile_batch(documents, mapping, folder):
    """Keep all batch output private until the worker confirms the entire group."""
    if len(documents) < 2 or not mapping or not os.path.isfile(mapping):
        return {}
    try:
        files = {}
        for owner, document in documents.items():
            jobs.checkpoint()
            config.validate_game_rel(owner)
            path = Path(folder, "in", owner + ".json")
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("x", encoding="utf-8") as stream:
                json.dump(document, stream)
            files[owner] = path
        return _batch("batch_from_json", files, mapping, Path(folder, "out"))
    except (ValueError, RuntimeError, OSError):
        return {}


def decode_source(asset, game_rel, mapping, older_mappings, work, converter):
    """Only a confirmed raw material is eligible for older source mappings."""
    try:
        return _decode(asset, game_rel, mapping, work, converter), False
    except material.UndecodedMaterial as error:
        attempts = 0
        detail = ""
        for older in older_mappings.paths():
            attempts += 1
            try:
                return _decode(asset, game_rel, older, work, converter), True
            except material.UndecodedMaterial:
                continue
            except (ValueError, RuntimeError, OSError) as rejected:
                detail = detail or f" {os.path.basename(older)}: {rejected}"
        raise RuntimeError(
            f"Material remained undecoded after trying the current mapping and {attempts} "
            f"older mapping{'s' if attempts != 1 else ''}.{detail}"
        ) from error


def _check_cooked_overrides(source, current):
    """A numeric rebase may replace the cooked package only if its remaining contents agree."""
    source_doc, source_export = source
    current_doc, current_export = current
    numeric = set(_PARAMETER_LISTS.values())
    source_props = [p for p in source_export["Data"] if p["Name"] not in numeric]
    current_props = [p for p in current_export["Data"] if p["Name"] not in numeric]
    differences = []
    if source_props != current_props:
        names = sorted({p["Name"] for p in source_props + current_props})
        differences.extend(name for name in names
                           if [p for p in source_props if p["Name"] == name] !=
                              [p for p in current_props if p["Name"] == name])
    # Texture and parent properties may have identical numeric indices pointing to different objects.
    if source_doc["Imports"] != current_doc["Imports"]:
        differences.append("package references")
    for field in ("SoftObjectPathList", "SoftPackageReferenceList", "DataResources", "BulkData"):
        if source_doc.get(field) != current_doc.get(field):
            differences.append(field)
    if (source_export.get("Extras") != current_export.get("Extras") or
            (source_export.get("Extras") and source_doc.get("NameMap") != current_doc.get("NameMap"))):
        differences.append("cooked shader data or its name table")
    if ([e for e in source_doc["Exports"] if e is not source_export] !=
            [e for e in current_doc["Exports"] if e is not current_export]):
        differences.append("additional exports")
    if differences:
        raise ValueError("A scalar/colour rebuild would replace " + ", ".join(differences))


def _texture_layout(export):
    """Include layer identity even when two shader versions use the same slot name."""
    array = _field(export["Data"], "TextureParameterValues") or {}
    return sorted(_parameter_key("texture", entry["Value"]) for entry in array.get("Value") or [])


def _parent_identity(document):
    path = material._instance_parent(document)
    parent = _field(document["Exports"][0]["Data"], "Parent") or {}
    index = parent.get("Value")
    if not path or type(index) is not int or not -len(document["Imports"]) <= index < 0:
        raise ValueError("Cannot verify the material parent.")
    item = document["Imports"][-index - 1]
    return path, item["ObjectName"], item["ClassName"]


def rebase_legacy_material(owner, source, current):
    """Transfer compatible overrides without carrying an obsolete unversioned header.

    The current instance owns the shader, streaming metadata and property layout.
    Only a matching parent, static settings and set of parameters can represent
    the supplied instance. A different shader or an extra export needs review.
    """
    old, new = (material._material_export(doc, owner) for doc in (source, current))
    if (len(source["Exports"]) != 1 or len(current["Exports"]) != 1
            or _parent_identity(source) != _parent_identity(current)
            or source.get("FolderName") != current.get("FolderName")
            or any(source.get(key) != current.get(key) for key in
                   ("DataResources", "BulkData", "SoftObjectPathList", "SoftPackageReferenceList"))):
        raise ValueError("The older material does not match the current package or parent.")

    runtime = {"Parent", "TextureStreamingData", "TextureParameterValues", *_PARAMETER_LISTS.values()}
    if ([p for p in old["Data"] if p["Name"] not in runtime] !=
            [p for p in new["Data"] if p["Name"] not in runtime]):
        raise ValueError("The older material has different static settings.")

    edits = parameter_values(old)
    if edits.keys() != parameter_values(new).keys():
        raise ValueError("The older material has different scalar or colour parameters.")
    slots = material.unique_texture_slots(source, owner)
    targets = material.unique_texture_slots(current, owner)
    layout = _texture_layout(old)
    if len(slots) != len(layout) or layout != _texture_layout(new) or slots.keys() != targets.keys():
        raise ValueError("The older material has different texture parameters.")

    transfer_parameters(new, edits)
    for name, slot in slots.items():
        path = material.texture_slot_path(slot, unresolved=True)
        target = targets[name]
        if not path or not material.texture_slot_path(target, unresolved=True):
            raise ValueError(f"Cannot transfer the older material's {name} texture.")
        if path != target["game_rel"]:
            material.repoint_texture(current, target, {"game_rel": path, "object": path.rsplit("/", 1)[-1]})
    return current


def override_signature(document, owner):
    """Compare full-precision numeric edits and parameter identities after packing."""
    export = material._material_export(document, owner)
    return (_parent_identity(document), _texture_layout(export), material._mat_textures(document),
            {key: _float_bytes(value) for key, value in parameter_values(export).items()})


def stage_rebuilt_material(stage, game_rel, edits, mapping, work, *, cooked_source=None):
    """Build and read back the current material before adding its files to the package stage."""
    from atelier.handlers.texture import ensure_work_base, missing_reason

    config.validate_game_rel(game_rel)
    with tempfile.TemporaryDirectory(prefix=".material-rebuild-", dir=work) as temporary:
        # Added packages belong to the selected project and can share a path with a live asset.
        with config.project_context(temporary):
            base = ensure_work_base(game_rel, prefer_exact=True)
            if not base or not os.path.isfile(base + ".uasset"):
                raise RuntimeError(missing_reason(game_rel, "material"))
        document, export = _decode(base + ".uasset", game_rel, mapping, temporary, material.uat)
        if cooked_source is not None:
            _check_cooked_overrides(cooked_source, (document, export))
        transfer_parameters(export, edits)
        name = os.path.basename(game_rel)
        converted = os.path.join(temporary, name + ".json")
        compiled = os.path.join(temporary, "compiled", name + ".uasset")
        material._compile_material(document, converted, compiled, mapping)
        try:
            readback, checked = _decode(compiled, game_rel, mapping, temporary, material.uat)
            target = _matches(checked, edits, "Missing parameters: ")
            if cooked_source is not None:
                _check_cooked_overrides(cooked_source, (readback, checked))
        except (ValueError, RuntimeError, OSError) as error:
            raise RuntimeError(f"Rebuilt material read-back failed: {error}") from error
        mismatches = [_label(key) for key, (_, _, actual) in target.items()
                      if _float_bytes(edits[key]) != _float_bytes(actual)]
        if mismatches:
            raise RuntimeError("Rebuilt material read-back did not preserve: " + ", ".join(mismatches))
        destination = os.path.join(stage, *pak_game_path(game_rel).split("/"))
        material._publish_material(compiled, os.path.dirname(destination))
        return readback


def save_rebuilt_material(game_rel, edits, readback):
    """Stage a verified result in the existing project layout, preserving unrelated edits."""
    root = os.path.realpath(config.get_import_root())
    target = config.project_base(game_rel, root) + ".json"
    path = next((path for path in (target, config.project_base_legacy(game_rel, root) + ".json")
                 if os.path.isfile(path)), target)
    before = None
    document = readback
    if os.path.isfile(path):
        with open(path, "rb") as stream:
            previous = stream.read()
        before = hashlib.sha256(previous).hexdigest()
        saved = json.loads(previous.decode("utf-8-sig"))
        if not material._holds_nothing(saved):
            material._require_decoded(saved, game_rel)
            transfer_parameters(saved["Exports"][0], edits, missing_message="Missing project parameters: ")
            document = saved
    publish_project_json(root, [{"path": os.path.relpath(path, root).replace("\\", "/"),
                                 "before": before, "data": document}])
