"""One cancellable pass over a mods folder, restricted to moved texture links."""
from collections import defaultdict
from datetime import datetime
import json
import os
from pathlib import Path
import re
import tempfile
import uuid

from atelier import config, index, jobs, mod_inputs
from atelier.handlers import repatch
from atelier.storage import PUBLICATION_PREFIX
from atelier.texture_history import MOUNT


def _candidate(package, lookup, materials):
    """Skip loose packages that cannot need a repair without copying their payloads.

    A material may import a missing texture even if the package contains no
    textures of its own. Archives go through the normal bounded staging path.
    """
    if package.signed:
        raise ValueError("This package has a companion signature.")
    if not {".utoc", ".ucas"} <= package.files.keys():
        raise ValueError("Texture repair requires a matching .utoc and .ucas.")
    if package.archive:
        return True
    import io_lib
    toc = io_lib.parse_toc(package.files[".utoc"])
    entries = io_lib.parse_dir_index(toc)
    if not entries:
        raise ValueError("No asset paths could be read from the package.")
    candidate = False
    for path, _ in entries:
        if not path.lower().endswith(".uasset"):
            continue
        relative, mount = index._virtual_path(path)
        if mount != MOUNT:
            continue
        name = relative.rsplit("/", 1)[-1].lower()
        if name.startswith("mi_"):
            materials[relative[:-7].lower()].add(package.name)
            candidate = True
        if name.startswith("t_") and relative.lower() not in lookup:
            candidate = True
    return candidate


def _repair(package, row, lookup, materials, scratch, output):
    if not _candidate(package, lookup, materials):
        return
    stem = re.sub(r'[/\\:*?"<>|.\x00-\x1f]', '', Path(package.name).stem)[:60] or "Mod"
    base = output / f"{stem}_{package.id[:10]}_Repatched_9999999_P"
    source = package.archive or package.files[".utoc"]
    result = repatch.repatch_mod(source, str(base), package=package, links_only=True,
                                 work_dir=str(scratch / "repatch"))
    row["issues"].extend(result.get("skipped", []))
    if not result["ok"]:
        row["issues"].append(result["error"])
        return
    manifest = result["manifest"]
    for owner in manifest.get("supplied_materials", ()):
        materials[owner.lower()].add(package.name)
    if result.get("unchanged"):
        return
    row["files"] = [Path(path).name for path in mod_inputs.iostore_outputs(base)]
    row["links"] = manifest["texture_links"]
    for link in row["links"]:
        materials[link["material"].lower()].add(package.name)


def repair_folder(source, exports, work):
    if not source or not Path(source).is_dir():
        raise ValueError("Set your mods folder in Settings or choose a folder in Repatch.")
    root = Path(source).resolve()
    exports = Path(exports).resolve()
    if config.PAKS and Path(config.PAKS).resolve().is_relative_to(root):
        raise ValueError("Choose a mods folder, away from the base game containers.")
    if exports.is_relative_to(root):
        raise ValueError("Choose a mods folder outside Atelier’s export destination.")
    lookup = index.index_lookup()
    if not lookup or index.index_warnings():
        raise ValueError("The game index is incomplete. Check the game files in Settings.")
    if not os.path.isfile(config.USMAP):
        raise ValueError("Select the current game mapping in Settings before repairing textures.")
    jobs.progress("Finding mod packages…")
    rows = []

    def record(name):
        row = {"name": name, "files": [], "links": [], "issues": []}
        rows.append(row)
        return row

    packages = mod_inputs.catalog(str(root), archive_problem=lambda name, error: record(name)["issues"].append(error))
    if not packages and not rows:
        raise ValueError("No mod packages found in this folder.")
    materials = defaultdict(set)
    exports.mkdir(parents=True, exist_ok=True)
    destination = exports / f"Texture repairs {datetime.now():%Y-%m-%d %H%M%S}-{uuid.uuid4().hex[:6]}"
    # Stage on the export volume. Only a completed run becomes visible, in one rename.
    with tempfile.TemporaryDirectory(dir=exports, prefix=PUBLICATION_PREFIX) as temporary:
        output = Path(temporary, "copies")
        output.mkdir()
        for number, package in enumerate(packages, 1):
            jobs.progress(f"Checking {package.name}…", number, len(packages))
            row = record(package.name)
            try:
                with tempfile.TemporaryDirectory(dir=work) as scratch:
                    _repair(package, row, lookup, materials, Path(scratch), output)
            except Exception as error:
                row["issues"].append(str(error))

        # A separate mod may already supply a material that the repair reintroduces.
        # Keep such copies apart from the ones without known conflicts.
        batch = {"checked": len(rows), "saved": 0, "review": 0, "unchanged": 0, "links": 0}
        for row in rows:
            jobs.checkpoint()
            for owner in sorted({link["material"] for link in row["links"]}):
                others = materials[owner.lower()] - {row["name"]}
                if others:
                    row["issues"].append(f"{owner} also appears in {', '.join(sorted(others))}.")
            if row["issues"]:
                batch["review"] += 1
            elif not row["files"]:
                batch["unchanged"] += 1
            if row["files"]:
                batch["saved"] += 1
                batch["links"] += len(row["links"])
                folder = "Review" if row["issues"] else "Repaired"
                (output / folder).mkdir(exist_ok=True)
                for name in row["files"]:
                    (output / name).rename(output / folder / name)
                row["files"] = [f"{folder}/{name}" for name in row["files"]]
        if any(path.is_file() for path in output.iterdir()):
            raise ValueError("The repair produced an incomplete set of files. No copies were saved.")
        report = "Texture repairs.json"
        (output / report).write_text(json.dumps({**batch, "packages": rows}, ensure_ascii=False, indent=2),
                                     encoding="utf-8")
        jobs.begin_publication("Saving the texture repair report and verified copies…")
        output.rename(destination)
    return {"ok": True, "batch": batch, "packages": rows, "report": (destination / report).as_posix(),
            "artifacts": [(destination / name).as_posix() for row in rows for name in row["files"]]}
