"""One cancellable pass over a mods folder, restricted to moved texture links."""
from collections import defaultdict
from datetime import datetime
import json
import os
from pathlib import Path
import re
import shutil
import struct
import tempfile
import uuid
import zipfile

from atelier import config, index, jobs, mod_archive, mod_inputs
from atelier.handlers import repair_history, repair_import_scan, repatch
from atelier.storage import PUBLICATION_PREFIX, _filesystem_path
from atelier.texture_history import MOUNT


def _owners(entries, name, materials):
    for path, _ in entries:
        relative, mount = index._virtual_path(path)
        if mount == MOUNT and relative.lower().endswith(".uasset"):
            if relative.rsplit("/", 1)[-1].lower().startswith("mi_"):
                materials[relative[:-7].lower()].add(name)


def _skipped_owners(package, materials, *, scratch=None):
    """Retain a skipped mod's ownership, or send other copies to Review."""
    if ".utoc" not in package.files:
        return False
    import io_lib
    try:
        path = package.files[".utoc"]
        if package.archive:
            # Only a verified single-package ZIP can have a replacement receipt.
            # Read its directory without staging the entire payload.
            if scratch is None or Path(package.archive).suffix.lower() != ".zip":
                return False
            with mod_archive.open_zip(package.archive) as archive:
                entry = archive.getinfo(path)
                if entry.file_size > 64 * 1024 * 1024 or not mod_archive.regular_zip_member(entry):
                    return False
                path = Path(scratch, "directory.utoc")
                path.write_bytes(archive.read(entry))
        toc = io_lib.parse_toc(path)
        entries = io_lib.parse_dir_index(toc)
        _owners(entries, package.name, materials)
        return bool(entries) and repair_import_scan.complete_exports(toc, entries)
    except (OSError, ValueError, RuntimeError, IndexError, AttributeError, KeyError, struct.error, zipfile.BadZipFile):
        return False


def _candidate(package, lookup, materials, row):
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
    _owners(entries, package.name, materials)
    if not repair_import_scan.complete_exports(toc, entries):
        return True
    if repair_import_scan.is_vfx_only(entries):
        row["skipped"] = "VFX-only mod"
        return False
    has_materials = False
    for path, _ in entries:
        if not path.lower().endswith(".uasset"):
            continue
        relative, mount = index._virtual_path(path)
        if mount != MOUNT:
            return True
        name = relative.rsplit("/", 1)[-1].lower()
        if name.startswith("mi_"):
            has_materials = True
        if name.startswith("t_") and repair_import_scan.needs_texture_check(relative, lookup):
            return True
    if not has_materials:
        return False
    # A clean loose package can include gigabytes of mesh and texture data.
    # Check its material imports in place before copying the entire payload.
    if (package.files.keys() <= {".pak", ".ucas", ".utoc"}
            and repair_import_scan.inspect(package.files[".utoc"], lookup).unchanged):
        if problem := mod_inputs.password_problem(package.files.values(), None):
            raise ValueError(problem)
        return False
    return True


def _repair(package, row, lookup, materials, scratch, output):
    if not _candidate(package, lookup, materials, row):
        return
    stem = re.sub(r'[/\\:*?"<>|.\x00-\x1f]', '', Path(package.name).stem).strip()[:60] or "Mod"
    base = output / f"{stem}_{package.id[:10]}_Repatched_9999999_P"
    source = package.archive or package.files[".utoc"]
    work = scratch / "repatch"
    try:
        result = repatch.repatch_mod(source, str(base), package=package, links_only=True, work_dir=str(work))
    finally:
        # The caller's temporary folder cannot remove files beyond Windows' path limit itself.
        shutil.rmtree(_filesystem_path(work, force=True), ignore_errors=True)
    row["issues"].extend(result.get("skipped", []))
    if not result["ok"]:
        row["issues"].append(result["error"])
        return
    if result.get("vfx_only"):
        row["skipped"] = "VFX-only mod"
    manifest = result["manifest"]
    for owner in manifest.get("supplied_materials", ()):
        materials[owner.lower()].add(package.name)
    if result.get("unchanged"):
        return
    row["files"] = [Path(path).name for path in mod_inputs.iostore_outputs(base)]
    row["links"] = manifest["texture_links"]
    if manifest.get("rebuilt_materials"):
        row["rebuilt_materials"] = manifest["rebuilt_materials"]
    for link in row["links"]:
        materials[link["material"].lower()].add(package.name)


def publish_report(output, destination, batch, rows, *, history, private=False, check_session=None):
    """Publish a completed set and its report together on the destination volume."""
    report = "Texture repairs.json"
    (output / report).write_text(json.dumps({**batch, "packages": rows}, ensure_ascii=False, indent=2),
                                 encoding="utf-8")
    if private:
        jobs.checkpoint()
    else:
        receipts = history.copies(output, destination, rows)
        if check_session is not None:
            check_session()
        jobs.begin_publication("Saving the texture repair report and verified copies…")
    output.rename(destination)
    if not private:
        history.remember(receipts)
    return {"ok": True, "batch": batch, "packages": rows, "report": (destination / report).as_posix(),
            "artifacts": [(destination / name).as_posix() for row in rows for name in row["files"]]}


def repair_folder(source, exports, work, *, prepared=None):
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
    history = repair_history.History()
    materials = defaultdict(set)
    exports.mkdir(parents=True, exist_ok=True)
    destination = exports / f"Texture repairs {datetime.now():%Y-%m-%d %H%M%S}-{uuid.uuid4().hex[:6]}"
    # Stage on the export volume. Only a completed run becomes visible, in one rename.
    with tempfile.TemporaryDirectory(dir=exports, prefix=PUBLICATION_PREFIX) as temporary:
        output = Path(temporary, "copies")
        output.mkdir()
        unchecked_owners = []
        already_fixed, skipped = 0, 0

        def scan_progress(stage, completed, package=None):
            if prepared is None:
                if package is not None:
                    jobs.progress(stage, completed + 1, len(packages))
                return
            jobs.progress(stage, completed if package is None else completed + 1, len(packages),
                          folder_check={"name": package, "completed": completed, "total": len(packages),
                                        "already_fixed": already_fixed, "skipped": skipped})

        for number, package in enumerate(packages, 1):
            jobs.checkpoint()
            scan_progress(f"Checking {package.name}…", number - 1, package.name)
            row = record(package.name)
            if prepared is not None:
                prepared.append((package, row))
            with tempfile.TemporaryDirectory(dir=temporary) as pending:
                private = Path(pending)
                try:
                    with jobs.skippable_mod(package.name), tempfile.TemporaryDirectory(dir=work) as scratch:
                        if history.matches(package) and _skipped_owners(package, materials, scratch=scratch):
                            row["already_fixed"] = True
                        else:
                            _repair(package, row, lookup, materials, Path(scratch), private)
                        if {path.name for path in private.iterdir()} != set(row["files"]):
                            raise ValueError("Repair produced an incomplete set of files.")
                except jobs.ModSkipped:
                    row.update(skipped="Skipped by request", files=[], links=[], issues=[])
                    if not _skipped_owners(package, materials):
                        unchecked_owners.append(package.name)
                except Exception as error:
                    row["files"], row["links"] = [], []
                    row["issues"].append(str(error))
                else:
                    # No skip can be accepted after the scope closes. Move only this completed
                    # package into the unpublished batch; the outer rename is still atomic.
                    for name in row["files"]:
                        (private / name).rename(output / name)
                already_fixed += bool(row.get("already_fixed")) and not row["issues"]
                skipped += bool(row.get("skipped"))

        # A separate mod may already supply a material that the repair reintroduces.
        # Keep such copies apart from the ones without known conflicts.
        scan_progress("Checking for conflicts and verifying the folder…", len(packages))
        batch = {"checked": len(rows), "saved": 0, "review": 0, "unchanged": 0, "links": 0}
        for row in rows:
            jobs.checkpoint()
            changed = {link["material"] for link in row["links"]}
            changed.update(row.get("rebuilt_materials", ()))
            for owner in sorted(changed):
                others = materials[owner.lower()] - {row["name"]}
                if others:
                    row["issues"].append(f"{owner} also appears in {', '.join(sorted(others))}.")
            if row["files"] and unchecked_owners:
                row["issues"].append("Could not check material conflicts with skipped mods: "
                                     + ", ".join(unchecked_owners) + ".")
            if row["issues"]:
                batch["review"] += 1
            elif row.get("already_fixed"):
                batch["already_fixed"] = batch.get("already_fixed", 0) + 1
            elif not row["files"] and not row.get("skipped"):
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
        vfx_skipped = sum(row.get("skipped") == "VFX-only mod" for row in rows)
        if vfx_skipped:
            batch["vfx_skipped"] = vfx_skipped
        user_skipped = sum(row.get("skipped") == "Skipped by request" for row in rows)
        if user_skipped:
            batch["user_skipped"] = user_skipped
        return publish_report(output, destination, batch, rows, history=history, private=prepared is not None)
