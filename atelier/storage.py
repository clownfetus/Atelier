# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Atomic sidecar writes and recoverable publication of complete mod file sets."""
from contextlib import contextmanager
import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
import threading

from atelier.path_safety import ordinary_location

_publish_lock = threading.RLock()
_project_tx_lock = threading.RLock()


@contextmanager
def project_transaction():
    """Coordinate single-record changes with project batch publication and recovery."""
    with _project_tx_lock:
        yield


PUBLICATION_PREFIX = ".atelier-publish-"
RECORDED_PUBLICATION_PREFIX = PUBLICATION_PREFIX + "replacement-"


class PublicationRecoveryError(RuntimeError):
    """A replacement could not be rolled back; callers must not reuse its output."""


def _filesystem_path(path, *, force=False):
    """Use Windows extended paths internally without changing public artifact paths."""
    path = os.fspath(path)
    if os.name != 'nt' or path.startswith('\\\\?\\'):
        return path
    absolute = os.path.abspath(path)
    if not force and len(absolute) < 248:
        return path
    return '\\\\?\\UNC\\' + absolute[2:] if absolute.startswith('\\\\') else '\\\\?\\' + absolute


def atomic_json(path, data, *, _publish=None, **kwargs):
    path = _filesystem_path(path, force=True)
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".atelier-write-", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, **kwargs)
            f.flush()
            os.fsync(f.fileno())
        if _publish is None:
            os.replace(tmp, path)
        else:
            _publish(tmp)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def _digest(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def container_files(base):
    """Require every member before replacing any previous mod."""
    files = [base + ext for ext in (".pak", ".ucas", ".utoc")]
    missing = [os.path.basename(p) for p in files if not os.path.isfile(p) or not os.path.getsize(p)]
    if missing:
        raise RuntimeError("Incomplete mod output: " + ", ".join(missing))
    return files


def _plain_name(name):
    return (isinstance(name, str) and name not in ("", ".", "..")
            and os.path.basename(name) == name
            and not any(c in name for c in '/\\:'))


def _rollback(folder, destination, entries, *, guarded=False):
    if guarded:
        for i, entry in reversed(list(enumerate(entries))):
            target = _filesystem_path(os.path.join(destination, entry["name"]))
            staged = os.path.join(folder, 'new', entry['name'])
            _recover_entry(folder, i, target, entry, staged=staged)
        return
    # Keep legacy copy-based journals recoverable after an interrupted rollback.
    for entry in entries:
        name = entry["name"]
        if not _plain_name(name):
            raise RuntimeError("Invalid publication journal")
        target = _filesystem_path(os.path.join(destination, name))
        if entry["had_old"]:
            backup = os.path.join(folder, "backup", name)
            if not os.path.isfile(backup):
                raise RuntimeError("Missing publication backup: " + name)
            restore = os.path.join(folder, "new", name)
            shutil.copy2(backup, restore)
            os.replace(restore, target)
        elif os.path.exists(target):
            os.remove(target)


def _mod_publication_keys(names):
    """Compare bundle families, including differently cased, numbered UCAS companions."""
    keys = set()
    for name in names:
        name = name.casefold().rstrip(" .")
        keys.add(name)
        stem, ext = os.path.splitext(name)
        if ext in (".pak", ".utoc", ".ucas", ".sig"):
            keys.add(stem)
        if ext == ".ucas" and (partition := re.fullmatch(r"(.+)_s[1-9][0-9]*", stem)):
            keys.add(partition[1])
    return keys


def _legacy_entries(data):
    if not isinstance(data, dict) or data.get("state") not in ("publishing", "committed"):
        raise PublicationRecoveryError("Invalid publication journal.")
    entries = data.get("entries")
    if (not isinstance(entries, list) or not entries or
            any(not isinstance(item, dict) or not _plain_name(item.get("name")) or
                type(item.get("had_old")) is not bool for item in entries) or
            len({item["name"].casefold().rstrip(" .") for item in entries}) != len(entries)):
        raise PublicationRecoveryError("Invalid publication journal.")
    return entries


def recover_publications(destination, *, mod_targets=None):
    """Recover interrupted publications before writing to this destination.

    Caller must hold the publication lock. A known disjoint bundle can be left
    alone during an export install; unreadable journals cannot establish that.
    """
    public = os.fspath(destination)
    destination = _filesystem_path(destination)
    if not os.path.isdir(destination):
        return
    target_keys = _mod_publication_keys(mod_targets) if mod_targets is not None else None
    for name in os.listdir(destination):
        if not name.startswith(PUBLICATION_PREFIX) or name.startswith(RECORDED_PUBLICATION_PREFIX):
            continue
        folder = _filesystem_path(os.path.join(destination, name), force=True)
        if not os.path.isdir(folder) or os.path.islink(folder) or os.path.isjunction(folder):
            continue
        journal = os.path.join(folder, "journal.json")
        if not os.path.lexists(journal):
            continue  # preparation had not reached the point where any output could change
        if os.path.islink(journal) or not os.path.isfile(journal):
            raise PublicationRecoveryError("Invalid publication journal.")
        try:
            with open(journal, encoding="utf-8") as f:
                data = json.load(f)
            entries = _legacy_entries(data)
        except (OSError, ValueError) as error:
            raise PublicationRecoveryError("Invalid publication journal.") from error
        if data["state"] == "publishing":
            if target_keys is not None and target_keys.isdisjoint(
                    _mod_publication_keys(entry["name"] for entry in entries)):
                continue
            # A guarded journal moves each original only after writing its own receipt.
            guarded = data.get("version") == 2
            if guarded and any("before" not in entry for entry in entries):
                raise PublicationRecoveryError("Invalid reviewed publication journal.")
            for entry in (() if guarded else entries):
                if entry["had_old"]:
                    backup = os.path.join(folder, "backup", entry["name"])
                    if not os.path.isfile(backup) or os.path.islink(backup):
                        raise PublicationRecoveryError(
                            f"Missing publication backup: {entry['name']}. "
                            "Use a clean mods folder for this export until the earlier install is recovered.")
            try:
                _rollback(folder, destination, entries, guarded=guarded)
                # If cleanup is interrupted, its journal must never request a second rollback.
                atomic_json(journal, {**data, "state": "committed"})
            except OSError as error:
                raise PublicationRecoveryError(
                    f"An earlier install in {public} is still locked ({error}). "
                    "Close Marvel Rivals if it is running, then try again.") from error
        _remove_publication(folder)


def _remove_publication(folder, receipt=None):
    shutil.rmtree(folder, ignore_errors=True)
    if receipt and not os.path.lexists(folder):
        try:
            os.unlink(receipt)
        except OSError:
            pass


def recover_recorded_publications(directory, should_recover):
    """Recover from app-owned receipts without scanning the destination for journals."""
    if not os.path.isdir(directory):
        return
    with _publish_lock, os.scandir(directory) as receipts:
        for receipt in receipts:
            name, suffix = os.path.splitext(receipt.name)
            if suffix != ".json" or not name.startswith(RECORDED_PUBLICATION_PREFIX):
                continue
            if not receipt.is_file(follow_symlinks=False):
                continue
            with open(receipt.path, encoding="utf-8") as stream:
                record = json.load(stream)
            destination = record["destination"]
            names, entries = record["names"], record["entries"]
            if not should_recover(destination, names):
                continue
            if record["state"] not in ("preparing", "publishing", "committed"):
                raise PublicationRecoveryError("Invalid replacement recovery state.")
            folder = _filesystem_path(os.path.join(destination, name), force=True)
            if os.path.islink(folder) or os.path.isjunction(folder):
                raise PublicationRecoveryError("The replacement recovery folder changed.")
            if record["state"] == "publishing":
                if any(os.path.islink(path) or os.path.isjunction(path) or not os.path.isdir(path)
                       for path in (os.path.join(folder, "new"), os.path.join(folder, "backup"))):
                    raise PublicationRecoveryError("The replacement recovery folders are missing or changed.")
                if set(names) != {entry["name"] for entry in entries}:
                    raise PublicationRecoveryError("The replacement recovery file list changed.")
                changed = []
                for entry in entries:
                    member = entry["name"]
                    if not _plain_name(member):
                        raise PublicationRecoveryError("Invalid replacement recovery filename.")
                    target = _filesystem_path(os.path.join(destination, member))
                    if os.path.lexists(target) and (os.path.islink(target) or not os.path.isfile(target)):
                        raise PublicationRecoveryError(f"{member} changed since the interrupted replacement.")
                    digest = _digest(target) if os.path.isfile(target) else None
                    if digest not in (entry["old_sha"], entry["new_sha"]):
                        raise PublicationRecoveryError(f"{member} changed since the interrupted replacement.")
                    if entry["had_old"]:
                        backup = os.path.join(folder, "backup", member)
                        if os.path.islink(backup) or not os.path.isfile(backup) or _digest(backup) != entry["old_sha"]:
                            raise PublicationRecoveryError(f"The recovery copy of {member} is missing or changed.")
                    if digest != entry["old_sha"]:
                        changed.append(entry)
                _rollback(folder, destination, changed)
            _remove_publication(folder, receipt.path)


def publish_files(sources, destination, *, remove_names=(), before_replace=None, recovery_directory=None,
                  recover_mod_only=False, published_digests=None, verify_output=None):
    """Copy, verify, back up, then replace. Restore previous files on any failure.

    A multi-file mod is not an atomic filesystem object. A durable journal and
    backups allow the next publication to recover after process interruption.
    Optional companion names in the destination are removed in the same
    transaction. No files outside the explicit artifact set are touched.
    If supplied, before_replace validates the destination after staging.
    recovery_directory records the transaction in app-owned state.
    recover_mod_only scopes legacy recovery to this install's bundle families.
    published_digests, if supplied, receives the verified hashes only after commit.
    verify_output guards a reviewed bundle against competing writes up to commit.
    """
    from atelier.jobs import Cancelled
    guarded = verify_output is not None
    if guarded and recovery_directory:
        raise ValueError("Reviewed bundles use their own publication journal.")
    sources = [_filesystem_path(os.path.abspath(p)) for p in sources]
    names = [os.path.basename(p) for p in sources]
    remove_names = list(remove_names)
    targets = names + remove_names
    if any(not _plain_name(n) for n in targets):
        raise ValueError("Invalid mod artifact name")
    if not sources or len({n.lower() for n in targets}) != len(targets):
        raise ValueError("Empty or duplicate mod artifact set")
    for p in sources:
        if not os.path.isfile(p) or not os.path.getsize(p):
            raise RuntimeError("Missing or empty mod artifact: " + os.path.basename(p))
    public_destination = os.path.abspath(destination)
    if recovery_directory:
        public_destination = os.path.realpath(public_destination)
    destination = _filesystem_path(public_destination)
    with _publish_lock:
        os.makedirs(destination, exist_ok=True)
        prefix = PUBLICATION_PREFIX
        if recovery_directory:
            prefix = RECORDED_PUBLICATION_PREFIX
            os.makedirs(recovery_directory, exist_ok=True)
        else:
            recover_publications(destination, mod_targets=targets if recover_mod_only else None)
        # Journal children add enough depth to exceed MAX_PATH even when each
        # final asset path fits. This spelling also covers rollback and cleanup.
        folder = tempfile.mkdtemp(prefix=prefix, dir=_filesystem_path(destination, force=True))
        receipt = (os.path.join(recovery_directory, os.path.basename(folder) + ".json")
                   if recovery_directory else None)
        entries, publishing = [], False
        digests = {}

        def record(state):
            value = {"state": state, "entries": entries}
            if guarded:
                value["version"] = 2
            if receipt:
                value.update(destination=public_destination, names=targets)
            atomic_json(receipt or os.path.join(folder, "journal.json"), value)

        try:
            if receipt:
                record("preparing")
            os.makedirs(os.path.join(folder, "new"))
            os.makedirs(os.path.join(folder, "backup"))
            for src, name in zip(sources, names):
                staged = os.path.join(folder, "new", name)
                shutil.copy2(src, staged)
                digests[name] = _digest(staged)
                if _digest(src) != digests[name]:
                    raise RuntimeError("Artifact copy failed verification: " + name)
            for name in targets:
                target = _filesystem_path(os.path.join(destination, name))
                if guarded:
                    before = _revision(target)
                    entries.append({"name": name, "had_old": before is not None, "before": before})
                    continue
                had_old = os.path.exists(target)
                backup = os.path.join(folder, "backup", name)
                if had_old:
                    shutil.copy2(target, backup)
                entry = {"name": name, "had_old": had_old}
                if receipt:
                    entry.update(old_sha=_digest(backup) if had_old else None, new_sha=digests.get(name))
                entries.append(entry)
            if before_replace is not None:
                before_replace()
            record("publishing")
            publishing = True
            if guarded:
                outputs = {}
                for i, entry in enumerate(entries):
                    name = entry["name"]
                    target = _filesystem_path(os.path.join(destination, name))
                    staged = os.path.join(folder, "new", name) if name in digests else None
                    outputs[target] = _replace_reviewed(folder, i, target, staged, entry,
                                                        error="The export changed. Review the filename again.")
                    if staged is not None and outputs[target][-1] != digests[name]:
                        raise ValueError("A staged export changed. Rebuild the mod.")
                verify_output()
                if any(_revision(path) != after for path, after in outputs.items()):
                    raise ValueError("The exported files changed. Review the filename again.")
            else:
                for name in names:
                    os.replace(os.path.join(folder, "new", name), _filesystem_path(os.path.join(destination, name)))
                for name in remove_names:
                    try:
                        os.remove(_filesystem_path(os.path.join(destination, name)))
                    except FileNotFoundError:
                        pass
            record("committed")
        except (Exception, Cancelled) as error:
            if publishing:
                try:
                    _rollback(folder, destination, entries, guarded=guarded)
                    record("committed")  # Nothing needs recovery if cleanup is interrupted.
                except Exception as rollback_error:
                    raise PublicationRecoveryError(
                        f"Publication failed ({error}); recovery pending at {folder}: "
                        f"{rollback_error}") from error
            _remove_publication(folder, receipt)
            raise
        # A cleanup failure after commit must not turn a successful publication into a failure.
        _remove_publication(folder, receipt)
        if published_digests is not None:
            published_digests.update(digests)
    return [os.path.join(public_destination, n) for n in names]


def recover_destination(destination):
    with _publish_lock:
        recover_publications(destination)


@contextmanager
def publication_scope(destination, *, mod_targets=None):
    """Inspect a recovered destination and publish against it before another Atelier write."""
    with _publish_lock:
        recover_publications(destination, mod_targets=mod_targets)
        yield


def project_identity(root):
    """Bind reviewed edits to an existing directory, even when the name is reused."""
    info = os.lstat(root)
    if (not stat.S_ISDIR(info.st_mode) or not info.st_ino
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or not ordinary_location(os.path.abspath(root), exact=False, host_root=root)):
        raise ValueError("Choose an ordinary project folder before saving.")
    return info.st_dev, info.st_ino


def _project_target(root, relative):
    from atelier.config import project_base
    path = project_base(relative, root)
    if not ordinary_location(path, exact=False, host_root=root):
        raise ValueError("A project write cannot follow a link or junction.")
    return path


_STALE = "An asset changed after preview. Review the batch again before saving."


def _revision(path):
    """Distinguish our staged file from a later writer, even with identical bytes."""
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError("A project write requires an ordinary, unlinked file.")
    with open(path, "rb") as stream:
        if not os.path.samestat(info, os.fstat(stream.fileno())):
            raise RuntimeError(_STALE)
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return [info.st_dev, info.st_ino, digest]


def _finish_known_link(source, target):
    """Finish only our two-name hard-link move, never remove a destination.

    POSIX publication can stop after link() creates the destination but before
    unlink() removes the staging name. Keep the destination's bytes for the
    ordinary revision-based rollback, which preserves later writers.
    """
    try:
        a, b = os.lstat(source), os.lstat(target)
    except FileNotFoundError:
        return False
    if (stat.S_ISREG(a.st_mode) and stat.S_ISREG(b.st_mode)
            and a.st_nlink == b.st_nlink == 2 and os.path.samestat(a, b)):
        os.unlink(source)
        return True
    return False


def _place(source, target):
    """Publish only into an empty slot. A competing creator always wins."""
    try:
        if os.name == "nt":
            os.rename(source, target)
        else:
            try:
                os.link(source, target)
                os.unlink(source)
            except FileExistsError:
                raise
            except OSError:
                _finish_known_link(source, target)
                raise
    except FileExistsError:
        raise RuntimeError(_STALE) from None


def _replace_reviewed(folder, i, target, staged, entry, *, check=None, error=_STALE):
    """Claim the actual old file, then publish into the vacant slot without replacing a late edit."""
    after = _revision(staged) if staged is not None else None
    if staged is not None and after is None:
        raise RuntimeError(error)
    from atelier.jobs import Cancelled
    base = os.path.join(folder, str(i))
    backup = base + ".bak"
    atomic_json(base + ".pending", {"after": after})
    try:
        if check is not None:
            check()
        if _revision(target) != entry["before"]:
            raise RuntimeError(error)
        if entry["before"] is not None:
            os.rename(target, backup)
    except (Exception, Cancelled):
        # A precondition failure or failed claim did not publish anything.
        # Distinguish a concurrent deletion here from an interrupted move
        # whose backup has since disappeared.
        if not os.path.lexists(backup):
            os.unlink(base + ".pending")
        raise
    if entry["before"] is not None and _revision(backup) != entry["before"]:
        # We claimed a competing edit. Return it only if the slot is still free.
        _place(backup, target)
        raise RuntimeError(error)
    if staged is not None:
        _place(staged, target)
    os.rename(base + ".pending", base + ".applied")
    return after


def _require_recovery_revision(path, revision, label):
    if _revision(path) != revision:
        raise PublicationRecoveryError(
            f"An interrupted save has a missing or changed {label}. "
            "Keep the original folder and its recovery files intact and seek help.")


def _recover_entry(folder, i, target, entry, *, staged=None):
    # A receipt is written *before* moving the old file. With no receipt we
    # could not have published anything, even if someone created that path.
    base = os.path.join(folder, str(i))
    backup = base + ".bak"
    displaced = base + ".rollback"
    applied = os.path.isfile(base + ".applied")
    marker = base + (".applied" if applied else ".pending")
    if not os.path.isfile(marker):
        if os.path.lexists(backup) or os.path.lexists(displaced):
            raise PublicationRecoveryError("Missing project write receipt.")
        return
    with open(marker, encoding="utf-8") as stream:
        receipt = json.load(stream)
    expected, prior = receipt["after"], entry["before"]
    if os.name != 'nt':
        if not applied and staged is not None and expected is not None:
            _finish_known_link(staged, target)
        if receipt.get("restoring") and prior is not None:
            _finish_known_link(backup, target)
    # A previous attempt may have stopped between moving a file out of the
    # way and checking who owned it. Never clean up a competing writer's file.
    moved = _revision(displaced)
    if moved is not None and moved != expected:
        raise PublicationRecoveryError(
            "A file changed during rollback. Keep the original folder and its recovery files intact and seek help.")
    current = _revision(target)
    if current == prior:
        return  # Already restored.
    if receipt.get("restoring"):
        # We did not finish verifying the restored file. The backup still
        # needs to be present unless the target itself matched above.
        _require_recovery_revision(backup, prior, "backup")
    if current is not None and current != expected:
        return  # A different writer owns this file.
    if current is None and applied and expected is not None and moved is None:
        return  # A later editor removed our published file.
    if prior is not None:
        _require_recovery_revision(backup, prior, "backup")
    if current is not None:
        os.rename(target, displaced)
        if _revision(displaced) != expected:
            _place(displaced, target)
            return
    if prior is not None:
        # Persist the verification window so a retry cannot mistake a
        # failed restore for an unrelated later edit and discard the journal.
        atomic_json(marker, {"after": expected, "restoring": True})
        _require_recovery_revision(backup, prior, "backup")
        _place(backup, target)
        _require_recovery_revision(target, prior, "restored file")
        atomic_json(marker, {"after": expected})


def check_project_copy(root):
    """A copy cannot recover a half-written project using another file's identity.

    Called under the source reservations. Copying must not modify an unopened
    project. Recovery belongs to the original project when it is opened.
    """
    name = os.path.basename(root)
    metadata = os.path.normcase(os.path.join(root, ".atelier"))
    reserved = os.path.join(metadata, "transactions")
    try:
        project_identity(root)
        # A nested alias could bring another project's recovery files into
        # this one. Check before starting a duplicate or opening an archive.
        pending = [root]
        while pending:
            directory = pending.pop()
            with os.scandir(directory) as entries:
                if os.path.normcase(directory) == reserved:
                    if next(entries, None) is not None:
                        raise PublicationRecoveryError(
                            f'Open “{name}” to recover a pending save, then try again. '
                            'If copying stays blocked, keep the original project intact and seek help.')
                    continue
                for entry in entries:
                    info = os.lstat(entry.path)
                    folder = stat.S_ISDIR(info.st_mode)
                    if not folder and os.path.normcase(entry.path) in (metadata, reserved):
                        raise ValueError("Invalid recovery directory")
                    if (getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                            or not folder and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1)):
                        raise PublicationRecoveryError(
                            f'“{name}” contains a linked or special file or folder. '
                            'Use ordinary files and folders before copying the project.')
                    if folder:
                        pending.append(entry.path)
    except (OSError, ValueError) as error:
        raise PublicationRecoveryError(
            f'Cannot check files in “{name}”. Check access to the project and '
            'its .atelier folder before copying. Keep all recovery files intact.') from error


def project_copy_exclusions(root, directory, names):
    """Leave local recovery data and staged payloads out of duplicates and ZIPs."""
    metadata = os.path.normcase(directory) == os.path.normcase(os.path.join(root, ".atelier"))
    return {name for name in names
            if (metadata and os.path.normcase(name) == "transactions")
            or (re.fullmatch(r"\.atelier-write-[a-z0-9_]{8}", name)
                and not os.path.isdir(os.path.join(directory, name)))}


def recover_project_writes(root):
    """Roll back an interrupted bulk save before serving project data again."""
    base = _project_target(root, ".atelier/transactions")
    if not os.path.isdir(base):
        return
    with project_transaction():
        if not os.path.isdir(base):
            return
        names = os.listdir(base)
        if not names:
            return
        for name in names:
            if not _plain_name(name):
                continue
            folder = os.path.join(base, name)
            journal = os.path.join(folder, "journal.json")
            if (not os.path.isfile(journal) or os.path.islink(folder)
                    or getattr(os.path, "isjunction", lambda _: False)(folder)):
                continue
            with open(journal, encoding="utf-8") as stream:
                data = json.load(stream)
            if data["state"] != "committed":
                for i, entry in enumerate(data["entries"]):
                    target = _project_target(root, entry["path"])
                    if data.get("version") == 2:
                        _recover_entry(folder, i, target, entry)
                    elif entry["had_old"]:
                        backup = os.path.join(folder, str(i) + ".bak")
                        with open(backup, "rb") as stream:
                            payload = stream.read()
                        _atomic_bytes(target, payload)
                    elif os.path.exists(target):
                        os.remove(target)
            shutil.rmtree(folder)


def _atomic_bytes(path, payload, *, _publish=None):
    parent = os.path.dirname(path)
    os.makedirs(parent, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".atelier-write-", dir=parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        if _publish is None:
            os.replace(temporary, path)
        else:
            _publish(temporary)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)


def publish_project_json(root, changes, *, verify=None):
    """Compare all previews first, then persist JSON as one recoverable batch.

    changes: [{path: project-relative path, before: SHA256 or None, data: JSON}].
    Verify independent inputs before the first replacement and before commit.
    A failure restores our writes without reverting an independent later edit.
    """
    return _publish_project_changes(root, changes, lambda target, change, publish:
                                    atomic_json(target, change["data"], allow_nan=False, _publish=publish), verify=verify)


def publish_project_files(root, changes, *, verify=None):
    """Check target hashes and optionally verify independent inputs before and after writing."""
    def write(target, change, publish):
        if change.get('remove') is True:
            publish(None)
            return
        with open(change["source"], "rb") as stream:
            payload = stream.read()
        _atomic_bytes(target, payload, _publish=publish)
    return _publish_project_changes(root, changes, write, verify)


def _publish_project_changes(root, changes, write, verify=None):
    import uuid
    from atelier.jobs import Cancelled
    with project_transaction():
        recover_project_writes(root)
        targets = [_project_target(root, c["path"]) for c in changes]
        if len(set(os.path.normcase(p) for p in targets)) != len(targets):
            raise ValueError("Duplicate bulk save target")
        entries = []
        for target, change in zip(targets, changes):
            before = _revision(target)
            if (before and before[-1]) != change["before"]:
                raise RuntimeError(_STALE)
            entries.append({"path": change["path"], "before": before})
        folder = _project_target(root, ".atelier/transactions/" + str(uuid.uuid4()))
        os.makedirs(folder)
        journal = os.path.join(folder, "journal.json")
        completed = []
        try:
            atomic_json(journal, {"version": 2, "state": "publishing", "entries": entries})
            for i, (target, change, entry) in enumerate(zip(targets, changes, entries)):
                def check():
                    if verify is not None and not completed:
                        verify()
                    if _project_target(root, entry["path"]) != target:
                        raise RuntimeError(_STALE)

                def publish(staged):
                    completed.append(_replace_reviewed(folder, i, target, staged, entry, check=check))
                write(target, change, publish)
            if verify is not None:
                verify()
            if len(completed) != len(entries) or any(
                    _revision(_project_target(root, e["path"])) != rev for e, rev in zip(entries, completed)):
                raise RuntimeError(_STALE)
            atomic_json(journal, {"version": 2, "state": "committed", "entries": entries})
        except (Exception, Cancelled) as error:
            try:
                recover_project_writes(root)
                if not os.path.exists(journal) and os.path.isdir(folder) and not os.listdir(folder):
                    os.rmdir(folder)
            except Exception as rollback_error:
                raise PublicationRecoveryError(
                    f"Bulk save failed ({error}); recovery pending at {folder}: {rollback_error}") from error
            raise
        shutil.rmtree(folder, ignore_errors=True)
