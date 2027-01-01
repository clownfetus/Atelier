# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Back up and replace a selected loose mod or ZIP after repair verification."""
from copy import copy
from hashlib import sha256
import json
import os
from pathlib import Path, PurePosixPath
import stat
import tempfile
import zipfile

from atelier import config, jobs, mod_archive, mod_inputs, window_game
from atelier.storage import publish_files, recover_recorded_publications


def _originals(package):
    return [Path(package.archive)] if package.archive else [Path(path) for path in package.files.values()]


def _location(path):
    folder = path.parent.resolve()
    configured_mods = config.get_mods_folder()
    mods = Path(configured_mods).resolve() if configured_mods else None
    installed = mods is not None and folder.is_relative_to(mods)
    if config.PAKS:
        paks = Path(config.PAKS).resolve()
        if folder.is_relative_to(paks):
            relative = folder.relative_to(paks)
            built_in_mods = bool(relative.parts and relative.parts[0].casefold() == "~mods")
            if not (built_in_mods or (installed and paks in mods.parents)):
                return "Choose a mod outside the base game packages to replace it.", False
            installed = True
    return "", installed


def _restriction(package):
    if package.signed:
        return "Replacing this package would invalidate its companion signature.", False
    if package.archive and Path(package.archive).suffix.lower() != ".zip":
        return "Extract the 7z or RAR and choose the loose mod files to replace them.", False
    if package.files.keys() != {".pak"} and not {".utoc", ".ucas"} <= package.files.keys():
        return "Choose a complete mod package to replace it.", False
    return _location(_originals(package)[0])


def _recovery_directory():
    return Path(config.DATA_ROOT, "_state", "repatch-recovery")


def recover(source=None):
    selected = Path(source).resolve() if source is not None else None
    folder_selected = selected is not None and selected.is_dir()

    def should_recover(destination, names):
        folder = Path(destination)
        if selected is not None and folder_selected:
            if not folder.is_relative_to(selected):
                return False
        elif selected is not None and (folder != selected.parent or not any(
                Path(name).stem.casefold() == selected.stem.casefold() for name in names)):
            return False
        reason, installed = _location(folder / "package")
        if reason or (installed and window_game._game_running()):
            if selected is not None:
                raise ValueError(reason or "Close Marvel Rivals before recovering an interrupted replacement.")
            return False
        return True

    recover_recorded_publications(_recovery_directory(), should_recover)


def _file_stamps(originals):
    stamps = {}
    try:
        for path in originals:
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise ValueError("Replacement requires regular local mod files.")
            stamps[path] = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
    except FileNotFoundError as error:
        raise ValueError("The mod files changed. Choose the package again.") from error
    return stamps


def _stamps(package):
    originals = _originals(package)
    if not package.archive and set(map(Path, mod_inputs.loose_files(
            originals[0], include_non_regular=True))) != set(originals):
        raise ValueError("The mod files changed. Choose the package again.")
    return _file_stamps(originals)


def _selection_token(snapshot):
    return sha256(json.dumps(sorted((str(path), stamp) for path, stamp in snapshot.items())).encode()).hexdigest()


def describe(package, *, published_files=None):
    reason, _installed = _restriction(package)
    if reason:
        return {"can_replace": False, "replacement_reason": reason}
    try:
        paths = _originals(package) if published_files is None else published_files
        return {"can_replace": True, "replace_token": _selection_token(_file_stamps(paths))}
    except (OSError, ValueError) as error:
        return {"can_replace": False, "replacement_reason": str(error)}


def capture(package, *, expected=None):
    """Record the source that must still be present when the repaired copy is ready."""
    reason, installed = _restriction(package)
    if reason:
        raise ValueError(reason)
    if installed and window_game._game_running():
        raise ValueError("Close Marvel Rivals before replacing an installed mod.")
    snapshot = _stamps(package)
    if expected is not None and _selection_token(snapshot) != expected:
        raise ValueError("The mod files changed since selection. Choose the package again.")
    return snapshot


def _check_unchanged(package, snapshot):
    if _stamps(package) != snapshot:
        raise ValueError("The mod files changed during repair. Choose the package again.")


def _copy_stream(source, target):
    while block := source.read(4 * 1024**2):
        jobs.checkpoint()
        target.write(block)


def _backup(package, originals, directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    stem = originals[0].stem[:60].strip(" .") or "mod"
    stream = tempfile.NamedTemporaryFile(dir=directory, prefix=stem + "-", suffix=".zip", delete=False)
    backup = Path(stream.name)
    try:
        with stream:
            if package.archive:
                with originals[0].open("rb") as source:
                    _copy_stream(source, stream)
            else:
                with zipfile.ZipFile(stream, "w") as archive:
                    for path in originals:
                        info = zipfile.ZipInfo.from_file(path, path.name, strict_timestamps=False)
                        with path.open("rb") as source, archive.open(info, "w") as entry:
                            _copy_stream(source, entry)
            stream.flush()
            os.fsync(stream.fileno())
    except BaseException:
        backup.unlink(missing_ok=True)
        raise
    return backup


def _target_names(package, outputs):
    files = package.files
    if (files.keys() == {".pak"}) != (outputs.keys() == {".pak"}):
        raise ValueError("Replacement requires a complete repaired package.")
    anchor = files.get(".utoc") or files[".pak"]
    prefix = os.path.splitext(anchor)[0]
    return {extension: files.get(extension, prefix + extension) for extension in outputs}


def _zip_member_key(name):
    return PurePosixPath(name.replace("\\", "/")).as_posix().strip("/").casefold()


def _rewrite_zip(original, target, outputs, names, selected_names):
    by_name = {name: outputs[extension] for extension, name in names.items()}
    with mod_archive.open_zip(original) as source, zipfile.ZipFile(target, "x") as archive:
        members = source.infolist()
        selected = [info for info in members if info.orig_filename in selected_names]
        if (len(selected) != len(selected_names) or {info.orig_filename for info in selected} != selected_names
                or not all(mod_archive.regular_zip_member(info) for info in selected)):
            raise ValueError("The ZIP contains an ambiguous entry for the selected mod.")
        original_names = {_zip_member_key(info.orig_filename) for info in members}
        new_names = by_name.keys() - selected_names
        if any(_zip_member_key(name) in original_names for name in new_names):
            raise ValueError("A ZIP entry conflicts with a repaired companion file.")
        if any(extension.startswith("_s") and _zip_member_key(os.path.splitext(name)[0] + ".utoc") in original_names
               for extension, name in names.items()):
            raise ValueError("A numbered UCAS file would overlap a separate mod in the ZIP.")
        archive.comment = source.comment
        for info in members:
            jobs.checkpoint()
            replacement = by_name.pop(info.orig_filename, None)
            if replacement is None and info.orig_filename in selected_names:
                continue  # The rebuilt TOC no longer references this selected partition.
            if replacement is None:
                with source.open(info) as stream, archive.open(copy(info), "w") as entry:
                    _copy_stream(stream, entry)
            else:
                changed = copy(info)
                changed.file_size = replacement.stat().st_size
                with replacement.open("rb") as stream, archive.open(changed, "w") as entry:
                    _copy_stream(stream, entry)
        for name, path in by_name.items():
            info = zipfile.ZipInfo.from_file(path, name, strict_timestamps=False)
            with path.open("rb") as stream, archive.open(info, "w") as entry:
                _copy_stream(stream, entry)


def publish(package, snapshot, artifacts, work, backups, *, check_session=None, history=None):
    _check_unchanged(package, snapshot)
    originals = _originals(package)
    outputs = mod_inputs.output_members(artifacts)
    names = _target_names(package, outputs)
    jobs.progress("Backing up the original mod…")
    backup = _backup(package, originals, backups)
    try:
        _check_unchanged(package, snapshot)
    except (OSError, ValueError):
        backup.unlink(missing_ok=True)
        raise

    staged = Path(work) / "replacement"
    staged.mkdir()
    if package.archive:
        target = staged / originals[0].name
        jobs.progress("Preparing the repaired ZIP…")
        _rewrite_zip(backup, target, outputs, names, set(package.files.values()))
        prepared = [target]
    else:
        prepared = []
        for extension, output in outputs.items():
            target = staged / Path(names[extension]).name
            with output.open("rb") as source, target.open("xb") as stream:
                _copy_stream(source, stream)
            prepared.append(target)

    destination = originals[0].parent
    obsolete = [] if package.archive else [Path(path).name for key, path in package.files.items() if key not in outputs]

    def confirm_destination():
        if check_session is not None:
            check_session()
        if capture(package) != snapshot:
            raise ValueError("The mod files changed during repair. Choose the package again.")
        for path in prepared:
            target = destination / path.name
            if target not in snapshot and os.path.lexists(target):
                raise ValueError("A new file appeared beside the mod. Choose the package again.")
        if not package.archive and any(extension.startswith("_s") and Path(name).with_suffix(".utoc").exists()
                                       for extension, name in names.items()):
            raise ValueError("A numbered UCAS file would overlap a separate mod.")

    confirm_destination()
    jobs.checkpoint()
    jobs.begin_publication("Replacing the original mod…")
    digests = {}
    paths = publish_files(prepared, destination, remove_names=obsolete, before_replace=confirm_destination,
                          recovery_directory=_recovery_directory(), published_digests=digests)
    if history is not None:
        history.remember([(destination, digests)])
    return list(map(Path, paths)), backup
