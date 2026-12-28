"""Optional repairs to cooked assets in a private mod rebuild workspace."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil

from atelier import hostos, jobs, mod_inputs
from atelier.config import TOOLS, validate_game_rel
from atelier.storage import _filesystem_path, publish_files

_TOOL = os.path.join(TOOLS, "asset-repair", "AtelierAssetRepair.exe")
_STATS = ("assets_changed", "visited_anim_nodes", "ported_anim_nodes",
          "skipped_existing_chains", "patched_hidden_material_lods")
_SIDECARS = (".uexp", ".ubulk", ".uptnl", ".m.ubulk")
_PACKED_TYPES = (".uasset", ".umap", ".ushaderbytecode", ".assetinfo.json") + _SIDECARS


def arguments(options):
    if not isinstance(options, dict):
        raise ValueError("Choose valid cooked asset repair options.")
    args = []
    if options.get("kawaii") is True:
        args.append("--kawaii")
        if options.get("rebuild_chains") is True:
            args.append("--rebuild-chains")
        settings = options.get("settings")
        if settings is not None:
            if not isinstance(settings, dict):
                raise ValueError("KawaiiPhysics settings must be a JSON object.")
            encoded = json.dumps(settings, ensure_ascii=True, allow_nan=False)
            if len(encoded) > 12_000:
                raise ValueError("KawaiiPhysics settings exceed the supported size.")
            args.extend(("--options-json", encoded))

    visibility = options.get("visibility", "off")
    if visibility == "auto":
        args.append("--hidden-materials")
    elif visibility == "masks":
        mesh = "/".join(validate_game_rel(options.get("mesh")))
        if not mesh.lower().endswith(".uasset"):
            raise ValueError("Choose the .uasset path of the mesh to apply visibility masks to.")
        if not mesh.casefold().startswith("marvel/content/marvel/"):
            mesh = "Marvel/Content/Marvel/" + mesh
        values = options.get("bitmaps")
        if not isinstance(values, str) or len(values) > 1400:
            raise ValueError("Enter comma-separated decimal or hexadecimal LOD masks.")
        masks = [value.strip() for value in values.split(",")]
        if len(masks) > 64 or any(not re.fullmatch(r"0[xX][0-9a-fA-F]+|[0-9]+", v) for v in masks):
            raise ValueError("Enter comma-separated decimal or hexadecimal LOD masks.")
        numbers = [int(v, 16 if v.lower().startswith("0x") else 10) for v in masks]
        if any(number >= 2**64 for number in numbers):
            raise ValueError("Each LOD mask must fit in 64 bits.")
        args.extend(("--hidden-material-mesh", mesh, "--hidden-material-bitmaps",
                     ",".join(map(str, numbers))))
    elif visibility != "off":
        raise ValueError("Choose a supported hidden-material repair mode.")
    return args


def apply(stage, usmap, args):
    if not os.path.isfile(usmap):
        raise ValueError("Select the current game mapping in Settings before repairing cooked assets.")
    jobs.progress("Checking cooked physics and material visibility…")
    result = hostos.run_exe([_TOOL, str(stage), "--usmap", usmap, *args],
                            capture_output=True, text=True, errors="replace", timeout=600)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "Native asset repair failed.").strip()
        raise RuntimeError(detail[-800:])
    report = json.loads(result.stdout)
    if not isinstance(report, dict) or any(type(report.get(key)) is not int or report[key] < 0 for key in _STATS):
        raise RuntimeError("The asset repair tool returned an invalid report.")
    problems = report.get("errors", [])
    if not isinstance(problems, list) or any(not isinstance(problem, str) for problem in problems):
        raise RuntimeError("The asset repair tool returned invalid skipped repairs.")
    return {key: report[key] for key in _STATS}, problems


def overlay_rebuilt_assets(source, stage, rebuilt):
    """Replace full loose package sets for successful material and texture rebuilds."""
    for asset in rebuilt:
        relative = Path(asset).relative_to(source)
        # A long username and mod name can push the private copy past Windows' path limit.
        source_file = Path(_filesystem_path(asset, force=True))
        destination = Path(_filesystem_path(Path(stage, relative), force=True))
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source_file, destination)
        for extension in _SIDECARS:
            old_sidecar = destination.with_suffix(extension)
            new_sidecar = source_file.with_suffix(extension)
            if new_sidecar.is_file():
                shutil.copyfile(new_sidecar, old_sidecar)
            else:
                old_sidecar.unlink(missing_ok=True)


def isolate_optional_mips(container, root):
    """retoc can concatenate the game and mod optional mips in either order.

    Resolve ownership by package ID in the selected TOC. Only touch the private
    unpack directory. Only keep bytes read back from the selected container.
    """
    import io_lib

    root = Path(_filesystem_path(root, force=True))
    optional = list(root.rglob("*.uptnl"))
    if not optional:
        return
    toc = io_lib.parse_toc(str(container))
    owners = {name.replace("\\", "/").removeprefix("../../../").lower(): toc.chunk_ids[i][:8]
              for name, i in io_lib.parse_dir_index(toc) if name.lower().endswith(".uasset")}
    chunks = {}
    for i, chunk in enumerate(toc.chunk_ids):
        if chunk[-1] == 3:
            if chunk[:8] in chunks:
                raise ValueError("Multiple optional mips share the same package ID.")
            chunks[chunk[:8]] = i
    for path in optional:
        jobs.checkpoint()
        owner = owners.get(path.relative_to(root).with_suffix(".uasset").as_posix().lower())
        if not owner:
            raise ValueError(f"Cannot identify the optional mip for {path.name}.")
        if owner not in chunks:
            path.unlink()
            continue
        i = chunks[owner]
        size = toc.offlen[i][1]
        extracted = path.stat().st_size
        if not 0 < size <= extracted or size > 256 * 1024 * 1024:
            raise ValueError(f"Invalid optional mip size for {path.name}.")
        original = io_lib.read_chunk(toc, str(Path(container).with_suffix(".ucas")), i)
        with path.open("r+b") as stream:
            if len(original) != size:
                raise ValueError(f"Optional mip read-back failed for {path.name}.")
            if stream.read(size) != original:
                stream.seek(-size, os.SEEK_END)
                if stream.read(size) != original:
                    raise ValueError(f"Optional mip read-back failed for {path.name}.")
                stream.seek(0)
                stream.write(original)
            if extracted != size:
                stream.truncate(size)


def _packed_inventory(root):
    inventory = {}
    root = Path(_filesystem_path(root, force=True))
    for path in root.rglob("*"):
        if not path.is_file() or not path.name.lower().endswith(_PACKED_TYPES):
            continue
        jobs.checkpoint()
        name = path.relative_to(root).as_posix().casefold()
        if name in inventory:
            raise RuntimeError("The mod contains package paths that differ only by letter case.")
        digest = None
        if path.name.lower().endswith((".ubulk", ".uptnl")):
            with path.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").digest()
        inventory[name] = digest
    return inventory


def publish(stage, companion, output, work, pack, unpack, *, verify=None):
    stage = Path(stage)
    packed_dir = Path(work, "packed")
    jobs.progress("Packing repaired assets…")
    pack(stage, packed_dir)
    packed = packed_dir / Path(output).name
    artifacts = mod_inputs.iostore_outputs(packed)
    if companion:
        shutil.copyfile(companion, packed.with_suffix(".pak"))

    jobs.progress("Verifying repaired packages…")
    readback = Path(work, "read-back")
    readback.mkdir()
    unpack(packed.with_suffix(".utoc"), readback)
    if _packed_inventory(stage) != _packed_inventory(readback):
        raise RuntimeError("Package read-back did not match the staged assets.")
    if verify:
        verify(readback)
    jobs.checkpoint()
    publish_files(artifacts, str(Path(output).parent))
