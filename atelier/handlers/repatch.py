"""Rebuild material and texture overrides and repair supported cooked assets."""
from itertools import batched
import os
from pathlib import Path
import re
import shutil
from subprocess import SubprocessError
import tempfile
import zipfile

from atelier import hostos, jobs, mod_archive, mod_inputs
from atelier.config import PAKS, _CACHE, USMAP, dir_glob, get_aes_key, project_base, validate_game_rel
from atelier.handlers import cooked_repair as cooked
from atelier.handlers.material_rebuild import (MATERIAL_BATCH, decode_source, decode_source_batch, parameter_values,
                                               save_rebuilt_material, stage_rebuilt_material)
from atelier.paths import pak_game_path
from atelier.repair_mappings import OlderMappings
from atelier.storage import _filesystem_path, publish_files
from atelier.tools import SHADER_RETOC, container_retoc, retoc_key_invocation, retoc_unpack_failures, uat

_PREFIX = "Marvel/Content/Marvel/"

def _vanilla_base(gr):
    """Extract the CURRENT-patch vanilla asset for game_rel; return its base path (no ext) or None."""
    # the shared resolver: exact --filter path, both patch layouts, provenance-checked asset cache
    from atelier.handlers.texture import ensure_work_base
    wb = ensure_work_base(gr)
    return wb if wb and os.path.exists(wb + ".uasset") else None

def _game_rel(asset_path):
    """Unpacked asset path → Atelier game_rel (everything after Marvel/Content/Marvel/, no .uasset)."""
    p = asset_path.replace("\\", "/")
    i = p.find(_PREFIX)
    if i < 0:
        return None
    gr = p[i + len(_PREFIX):]
    return gr[:-7] if gr.lower().endswith(".uasset") else gr


def _unpacked_assets(root):
    """Find assets beyond Windows' path limit, but give the native tools ordinary paths."""
    extended = _filesystem_path(root, force=True)
    return sorted({root + path[len(extended):] for path in dir_glob(extended, "**/*.uasset", recursive=True)})


_MAX_ZIP_BYTES = 2 * 1024 * 1024 * 1024  # 2 GiB total extracted container cap
_CONTAINER_EXTS = (".pak", ".ucas", ".utoc")


def _extract_containers_safely(zip_path, dst, budget):
    """Expand only regular mod containers into the private staging directory."""
    with mod_archive.open_zip(zip_path, budget=budget) as archive:
        for entry in archive.infolist():
            if entry.is_dir() or not entry.filename.lower().endswith(_CONTAINER_EXTS):
                continue
            path = dst.joinpath(*mod_archive.member_parts(entry.orig_filename))
            if not path.resolve().is_relative_to(dst.resolve()):
                raise ValueError('An archive entry escapes the staging directory.')
            path.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(entry) as source, path.open("xb") as output:
                for block in budget.blocks(source, entry.file_size):
                    output.write(block)


def _resolve_source(mod_source, work):
    """Prepare all legacy Repatch inputs, cleaning up the private directory on failure."""
    if os.path.isdir(mod_source):
        paths = mod_inputs.folder_inputs(mod_source)
    elif mod_source.lower().endswith(".zip"):
        paths = [mod_source]
    else:
        paths = mod_inputs.loose_files(mod_source)
    budget = mod_archive.ImportBudget(_MAX_ZIP_BYTES)
    loose = mod_archive.ImportBudget(mod_archive.MAX_EXPANDED_BYTES)
    src = Path(work, "src")
    src.mkdir(parents=True)
    try:
        for path in paths:
            if path.lower().endswith(".zip"):
                _extract_containers_safely(path, src, budget)
            elif path.lower().endswith(_CONTAINER_EXTS):
                with open(path, 'rb') as source:
                    size = os.fstat(source.fileno()).st_size
                    loose.reserve(size)
                    with (src / Path(path).name).open('xb') as output:
                        for block in loose.blocks(source, size):
                            output.write(block)
        return str(src)
    except BaseException:
        shutil.rmtree(src)
        raise


def repatch_mod(mod_source, out_base, unlock=None, stage_as_project=False, work_dir=None, *,
                cooked_repair=None, package=None, before_project_save=None, links_only=False):
    """Repatch one mod → out_base.{pak,ucas,utoc}. Returns {ok, applied, skipped, manifest, pak}.
    unlock: password to open a mod an older Atelier locked; the repatched output is never locked.
    stage_as_project: ALSO load each asset into the active project (pre-edited) for remixing.
    before_project_save can publish the verified mod before saving any project assets."""
    if links_only:
        cooked_repair = {"relink_textures": True}
    try:
        cooked_args = cooked.arguments(cooked_repair) if cooked_repair is not None else None
    except ValueError as error:
        return {"ok": False, "error": str(error)}
    aes = "0x" + get_aes_key()
    own_work = work_dir is None
    work = work_dir or tempfile.mkdtemp(
        prefix="repatch-" + (re.sub(r"\W+", "_", os.path.basename(mod_source))[:32] or "mod") + "-",
        dir=os.path.join(_CACHE, "repatch") if os.makedirs(os.path.join(_CACHE, "repatch"), exist_ok=True) is None else _CACHE,
    )
    if not own_work:
        shutil.rmtree(_filesystem_path(work, force=True), ignore_errors=True); os.makedirs(work)
    try:
        return _repatch_mod_in_work(mod_source, out_base, aes, work, stage_as_project,
                                    cooked_args, package, unlock, before_project_save,
                                    texture_options=cooked_repair, links_only=links_only)
    finally:
        if own_work:
            shutil.rmtree(_filesystem_path(work, force=True), ignore_errors=True)


def _unpack(reader, container, output, aes, *, include_shaders=False):
    key_args, env = retoc_key_invocation(reader, aes)
    with mod_inputs.native_input(container) as native:
        args = [reader, *key_args, "unpack", native,
                "--game-paks-dir", PAKS, "--full-iostore-check"]
        if include_shaders and os.path.normcase(reader) == os.path.normcase(SHADER_RETOC):
            args.append("--include-shaders")
        kwargs = {"capture_output": True, "text": True, "errors": "replace", "timeout": 300}
        if env is not None:
            kwargs["env"] = env
        result = hostos.run_exe([*args, "-o", str(output)], **kwargs)
    log = "\n".join(part for part in (result.stdout, result.stderr) if part)
    if result.returncode != 0 or retoc_unpack_failures(log):
        detail = log.strip()[-500:] or f"retoc exited with code {result.returncode}."
        raise RuntimeError(f"Could not unpack {os.path.basename(container)}. {detail}")
    if include_shaders:
        cooked.isolate_optional_mips(container, output)


def _pack_cooked(reader, stage, output, aes):
    key_args, env = retoc_key_invocation(reader, aes)
    kwargs = {"capture_output": True, "text": True, "errors": "replace", "timeout": 600}
    if env is not None:
        kwargs["env"] = env
    result = hostos.run_exe([reader, *key_args, "pack", str(stage), "--game-paks-dir", PAKS,
                            "-o", str(output)], **kwargs)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "Native pack failed.").strip()
        raise RuntimeError(detail[-800:])


def select_package(source, package_id=None):
    if package_id and os.path.isdir(source):
        packages = mod_inputs.catalog(source, archive_problem=lambda name, error: None)
    else:
        packages = mod_inputs.catalog(source)
    if not packages:
        raise ValueError("The source contains no mod packages.")
    if not package_id and len(packages) == 1:
        return packages[0], False
    for package in packages:
        if package.id == package_id:
            return package, len(packages) > 1
    raise ValueError("Choose the package you want to repatch.")


def _restore_companion(companion, work, skipped):
    from atelier.handlers.file_repair import restore_legacy_pak
    from atelier.legacy_pak import PakError

    if not companion:
        return None, 0
    staged = Path(work, "restored.pak")
    try:
        count = restore_legacy_pak(Path(companion), staged)
    except (OSError, PakError) as error:
        skipped.append(f"Companion PAK file list kept. {error}")
        return companion, 0
    return (staged, count) if count else (companion, 0)


def _restore_standalone_pak(source, out_base, work):
    skipped = []
    restored, count = _restore_companion(source, work, skipped)
    if not count:
        return {"ok": False, "error": "No applicable PAK repair was found.", "skipped": skipped}
    output = Path(out_base + ".pak")
    staged = Path(work, output.name)
    shutil.copyfile(restored, staged)
    publish_files([str(staged)], str(output.parent))
    return {"ok": True, "pak": str(output), "pak_only": True, "skipped": skipped, "applied": [],
            "manifest": {"restored_pak_entries": count}}


def _texture_packages(assets):
    """Do not share a converted document between two packages mounted at the same path."""
    packages, seen = {}, set()
    for asset in assets:
        if gr := _game_rel(asset):
            if gr.casefold() in seen:
                raise ValueError(f"Multiple packages use the same game path: {gr}")
            seen.add(gr.casefold())
            packages[gr] = asset
    return packages


def _repair_folder_materials(assets, clean_imports, links, stage, rebuilt):
    """Decode in native batches, then update links and staged files in input order."""
    materials = []
    for asset in assets:
        jobs.checkpoint()
        if os.path.basename(asset).lower().startswith("mi_") and (gr := _game_rel(asset)) not in clean_imports:
            materials.append((asset, gr))
    if not materials:
        return 0

    work, mapping = links.work, links.mapping
    older_mappings = OlderMappings(mapping)

    number = recovered = 0
    for group in batched(materials, MATERIAL_BATCH):
        jobs.checkpoint()
        files = {gr: asset for asset, gr in group if gr}
        decoded, legacy = decode_source_batch(files, mapping, older_mappings, work)
        for asset, gr in group:
            jobs.checkpoint()
            number += 1
            base = os.path.basename(asset)
            jobs.progress(f"Checking material {number}/{len(materials)}: {base}")
            used_older = False
            try:
                if gr is None:
                    raise ValueError(f"path not under {_PREFIX}")
                validate_game_rel(gr)
                if gr in legacy:
                    (document, _), used_older = legacy[gr], True
                elif gr in decoded:
                    (document, _), used_older = decoded[gr], False
                else:
                    (document, _), used_older = decode_source(asset, gr, mapping, older_mappings, work, uat)
                if relinked := links.repair_material(stage, gr, document, recovered=used_older):
                    rebuilt.append(relinked)
                    recovered += int(used_older)
            except Exception as error:
                if used_older:
                    raise ValueError(f"{gr}: could not rebuild the older material. {error}") from error
                kept = "kept original cooked material. " if gr is not None else ""
                links.skipped.append(f"{gr or base}: {kept}{error}")
    return recovered


def _repatch_mod_in_work(mod_source, out_base, aes, work, stage_as_project, cooked_args, package, unlock,
                         before_project_save, *, texture_options=None, links_only=False):
    combined = cooked_args is not None
    companion = None
    try:
        if combined:
            selected = package or select_package(mod_source)[0]
            if selected.signed:
                return {"ok": False, "error": "Repatching would invalidate this package's companion signature."}
            files = mod_inputs.stage(selected, os.path.join(work, "src"))
            if problem := mod_inputs.password_problem(files, unlock):
                return {"ok": False, "locked": True, "error": problem}
            utocs = [path for path in files if path.endswith(".utoc")]
            companion = next((path for path in files if path.endswith(".pak")), None)
            if len(files) == 1 and companion and not links_only:
                return _restore_standalone_pak(companion, out_base, work)
            if not utocs or not any(path.endswith(".ucas") for path in files):
                return {"ok": False, "error": "The selected mod needs matching .utoc and .ucas files."}
        else:
            from atelier.handlers import modlock
            src = _resolve_source(mod_source, work)
            if not modlock.unlock(src, unlock):
                return {"ok": False, "locked": True,
                        "error": "This mod is password-protected — enter the password to repatch it."}
            utocs = dir_glob(src, "**/*.utoc", recursive=True)
    except (ValueError, zipfile.BadZipFile, OSError) as error:
        shutil.rmtree(os.path.join(work, "src"), ignore_errors=True)
        return {"ok": False, "error": str(error)}
    if not utocs:
        return {"ok": False, "error": "no .pak/.ucas/.utoc found in the mod"}

    clean_imports = frozenset()
    if links_only:
        from atelier import index
        from atelier.handlers import repair_import_scan
        lookup = index.index_lookup()
        if lookup and not index.index_warnings():
            preflight = repair_import_scan.inspect(utocs[0], lookup)
            clean_imports = preflight.clean
            if preflight.unchanged:
                return {"ok": True, "unchanged": True, "skipped": [],
                        "vfx_only": preflight.vfx_only, "manifest": {
                            "packages": len(preflight.assets), "supplied_materials": list(preflight.materials)}}

    skipped = []
    pair_fixes = names_restored = 0
    if combined and not links_only:
        from atelier.handlers.file_repair import stage_confirmed_material_pair
        jobs.progress("Checking the container's material layout…")
        try:
            utoc, pair_fixes = stage_confirmed_material_pair(Path(utocs[0]), Path(work, "restored-pair"))
            utocs = [str(utoc)]
        except (OSError, ValueError, RuntimeError) as error:
            skipped.append(f"Original container layout kept. {error}")
        jobs.progress("Checking the companion PAK file list…")
        companion, names_restored = _restore_companion(companion, work, skipped)

    unpacked = os.path.join(work, os.path.basename(out_base) if combined else "unpacked")
    os.makedirs(unpacked)
    reader = container_retoc()
    try:
        for utoc in utocs:
            _unpack(reader, utoc, unpacked, aes, include_shaders=combined)
    except (OSError, RuntimeError, ValueError, SubprocessError) as error:
        return {"ok": False, "error": str(error)}
    assets = _unpacked_assets(unpacked)
    if not assets:
        return {"ok": False, "error": "retoc could not unpack the mod's assets"}

    stage = os.path.join(work, "stage"); os.makedirs(stage)
    applied, rebuilt_assets = [], []
    project_materials, project_textures = [], []
    manifest = {"packages": len(assets), "materials": 0, "textures": 0, "skipped": 0,
                "staged_project": 0, "recovered_materials": 0}
    if combined:
        manifest.update(restored_pak_entries=names_restored, repaired_material_layouts=pair_fixes)
    if cooked_args:
        try:
            report, problems = cooked.apply(unpacked, USMAP, cooked_args)
            manifest.update(report)
            skipped.extend(problems)
        except (OSError, RuntimeError, ValueError, SubprocessError) as error:
            return {"ok": False, "error": f"Could not repair cooked assets. {error}"}
    links = None
    if texture_options and texture_options.get("relink_textures") is True:
        from atelier.handlers.texture_repair import TextureRepair
        jobs.progress("Checking for moved textures…")
        try:
            packages = _texture_packages(assets)
            if links_only:
                manifest["supplied_materials"] = [gr for gr in packages if os.path.basename(gr).lower().startswith("mi_")]
            links = TextureRepair(packages, work, USMAP, skipped, texture_options.get("extra_links", []))
            links.add_materials(stage, rebuilt_assets)
        except (ValueError, OSError, RuntimeError, SubprocessError) as error:
            return {"ok": False, "error": f"Could not check moved textures. {error}", "skipped": skipped}
    if links_only:
        try:
            count = _repair_folder_materials(assets, clean_imports, links, stage, rebuilt_assets)
            if count:
                # The fast import check proves that texture paths exist, not
                # that the sibling materials use the current property layout.
                if clean_imports:
                    siblings = [asset for asset in assets if _game_rel(asset) in clean_imports]
                    count += _repair_folder_materials(siblings, (), links, stage, rebuilt_assets)
                manifest["recovered_materials"] = count
                manifest["rebuilt_materials"] = list(links.rebased)
        except ValueError as error:
            return {"ok": False, "error": str(error), "skipped": skipped}
        to_rebuild = ()
    else:
        # Single-package repatches also rebuild textures and current-format overrides.
        older_mappings = OlderMappings(USMAP)
        to_rebuild = assets
    for position, asset in enumerate(to_rebuild, 1):
        base = os.path.basename(asset)
        gr = _game_rel(asset)
        recovered = False
        jobs.progress(f"Rebuilding {base}", position, len(to_rebuild))
        if gr is None:
            skipped.append(f"{base}: path not under {_PREFIX}")
            continue
        try:
            parts = validate_game_rel(gr)
            low = base.lower()
            if low.startswith("mi_"):
                (source_doc, source_export), recovered = decode_source(asset, gr, USMAP, older_mappings, work, uat)
                if links and (relinked := links.repair_material(stage, gr, source_doc, recovered=recovered)):
                    rebuilt_assets.append(relinked)
                    manifest["recovered_materials"] += int(recovered)
                    if recovered:
                        manifest["materials"] += 1
                        applied.append(f"Rebuilt older material {base}")
                    continue
                edits = parameter_values(source_export)
                if not edits:
                    raise ValueError("Source material has no scalar or vector overrides")
                rebuilt = stage_rebuilt_material(stage, gr, edits, USMAP, work,
                                                 cooked_source=(source_doc, source_export) if combined else None)
                rebuilt_assets.append(os.path.join(stage, *pak_game_path(gr).split("/")) + ".uasset")
                if stage_as_project:
                    project_materials.append((gr, edits, rebuilt))
                scalars = sum(key[0] == "scalar" for key in edits)
                applied.append(f"material {base} ({scalars} scalars, {len(edits) - scalars} colours)")
                manifest["materials"] += 1
                manifest["recovered_materials"] += int(recovered)
            elif low.startswith("t_"):
                if links and not links.mounted(gr):
                    continue  # The cooked texture remains in the package with all its mip data.
                mod_png = os.path.join(work, "tex", *parts) + ".png"
                os.makedirs(_filesystem_path(os.path.dirname(mod_png), force=True), exist_ok=True)
                uat(["extract_texture", os.path.abspath(asset), os.path.abspath(mod_png), "--usmap", USMAP])
                if not os.path.exists(_filesystem_path(mod_png)):
                    skipped.append(f"{base}: mod texture decode failed")
                    continue
                vanilla = _vanilla_base(gr)
                if not vanilla:
                    skipped.append(f"{base}: current vanilla texture not found")
                    continue
                out_ua = os.path.join(stage, *pak_game_path(gr).split("/")) + ".uasset"
                os.makedirs(_filesystem_path(os.path.dirname(out_ua), force=True), exist_ok=True)
                uat(["inject_texture", os.path.abspath(vanilla + ".uasset"), os.path.abspath(mod_png),
                     os.path.abspath(out_ua), "--usmap", USMAP])
                if not os.path.exists(_filesystem_path(out_ua)):
                    skipped.append(f"{base}: inject failed")
                    continue
                if stage_as_project:
                    project_textures.append((gr, mod_png))
                rebuilt_assets.append(out_ua)
                applied.append(f"texture {base}")
                manifest["textures"] += 1
            elif not combined:
                skipped.append(f"{base}: unsupported type")
        except Exception as error:
            if recovered and links:
                return {"ok": False, "error": f"{gr}: could not rebuild the older material. {error}", "skipped": skipped}
            kept = "kept original cooked material. " if combined and base.lower().startswith("mi_") else ""
            skipped.append(f"{gr if links else base}: {kept}{error}")
    if links and links.unlinked:
        manifest["unlinked_textures"] = links.unlinked
        skipped.extend(f"{path} — no historical texture binding found. Kept the mod file."
                       for path in links.unlinked)
    if links and links.changes:
        manifest["texture_links"] = links.changes
        applied.append(f"Restored {len(links.changes)} texture link" + ("s" if len(links.changes) != 1 else ""))
        if stage_as_project:
            skipped.append("Repaired texture links are in the cooked output only. They cannot be staged as project edits.")
    manifest["skipped"] = len(skipped)

    if not applied and not (manifest.get("assets_changed") or names_restored or pair_fixes):
        if links_only:
            return {"ok": True, "unchanged": True, "skipped": skipped, "manifest": manifest}
        return {"ok": False, "error": "No applicable changes were found.", "skipped": skipped, "manifest": manifest}
    try:
        if combined:
            cooked.overlay_rebuilt_assets(stage, unpacked, rebuilt_assets)
            cooked.publish(unpacked, companion, out_base, work,
                           lambda root, target: _pack_cooked(reader, root, target, aes),
                           lambda source, target: _unpack(reader, source, target, aes, include_shaders=True),
                           verify=links.verify if links else None)
        else:
            jobs.progress("Packing rebuilt files…")
            with tempfile.TemporaryDirectory(prefix=".repatch-pack-", dir=work) as temporary:
                packed = os.path.join(temporary, os.path.basename(out_base))
                result = uat(["create_mod_iostore", packed, os.path.abspath(stage), "--usmap", USMAP])
                if result.returncode != 0:
                    detail = (result.stderr or result.stdout or "native packaging failed").strip()[-500:]
                    raise RuntimeError(detail)
                mod_inputs.publish_outputs(mod_inputs.iostore_outputs(packed), os.path.dirname(os.path.abspath(out_base)))
    except (OSError, RuntimeError, ValueError, SubprocessError) as error:
        return {"ok": False, "error": f"Could not package the repaired mod. {error}", "applied": applied,
                "skipped": skipped, "manifest": manifest}

    if project_materials or project_textures:
        if before_project_save is not None:
            before_project_save()
        jobs.begin_publication("Staging rebuilt project assets…")
    for gr, edits, rebuilt in project_materials:
        try:
            save_rebuilt_material(gr, edits, rebuilt)
            manifest["staged_project"] += 1
        except Exception as error:
            skipped.append(f"{os.path.basename(gr)}: could not stage in project: {error}")
    for gr, image in project_textures:
        try:
            publish_files([image], os.path.dirname(project_base(gr)))
            manifest["staged_project"] += 1
        except Exception as error:
            skipped.append(f"{os.path.basename(gr)}: could not stage in project: {error}")
    manifest["skipped"] = len(skipped)
    return {"ok": True, "applied": applied, "skipped": skipped, "manifest": manifest, "pak": out_base + ".pak"}
