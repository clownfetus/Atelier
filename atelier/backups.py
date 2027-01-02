# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Project backups: a content-addressed store outside Atelier's data folder.

Standard library only (the project file lister and the project lock are passed in), so the
store can be tested on its own. Layout of the backups folder:

    objects/ab/cdef...        each file's bytes, stored once, named by SHA-256
    snapshots/<slug>/<UTC time>-0<sequence>-<reason>.json
                              one backup: project name, reason, time and, for each file, its
                              relative path, size, mtime and hash
    tmp/                      files being written; anything left here after a crash is junk

A backup is written as objects first and its manifest last, each through a temporary file and
an atomic rename, so a crash never leaves a half manifest and a manifest never names a missing
object. One lock serialises backups, pruning and restores in this process. The garbage
collector leaves unreferenced objects younger than an hour alone, in case another Atelier
(for example an experimental build) writes to the same folder.

Reasons: `settled` (a project changed and then stayed unchanged for the settle time),
`before-update`, `before-experiment` (an experimental build copied a normal project in),
`before-copy-back` (an experimental build copies its projects back into normal Atelier) and
`manual`. Automatic backups follow the on/off setting; a manual backup always runs.
"""
import datetime
import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
import threading
import time
from contextlib import nullcontext

from atelier import kept_settings

REASONS = ("settled", "before-update", "before-experiment", "before-copy-back", "manual")
AUTOMATIC = frozenset(REASONS) - {"manual"}
DEFAULTS = {"enabled": True, "folder": "", "max_gb": 20, "settle_seconds": 120}
MIN_FREE_BYTES = 2 * 1024 ** 3
MIN_FREE_FRACTION = 0.05
GC_GRACE_SECONDS = 3600
SCAN_INTERVAL = 20
FORMAT = 1
_SNAPSHOT_RE = re.compile(r"(?P<slug>[A-Za-z0-9._-]{1,80})/(?P<stem>\d{8}T\d{6}Z(?:-\d+)?-(?P<reason>[a-z-]{1,32}))")
# A leading zero distinguishes the new cross-project, same-second sequence
# from legacy names (which used an unpadded number only for a repeated reason).
_ORDERED_NAME_RE = re.compile(r"(?P<stamp>\d{8}T\d{6}Z)-0(?P<sequence>[1-9]\d*)-[a-z-]{1,32}\.json")
_HASH_RE = re.compile(r"[0-9a-f]{64}")
GB = 1024 ** 3


class BackupError(ValueError):
    """A request the person can correct; the message is shown as written."""


def default_folder(environ=None, data_root=None, home=None):
    """Documents/Atelier Backups on Windows, ~/Atelier Backups elsewhere ("Atelier
    Experimental Backups" for an experimental build).

    Reset data deletes the data folder's contents, so the default is never inside it. An
    isolated instance (ATELIER_DATA_DIR, as tests and review builds use) keeps its backups in a
    sibling folder instead of the person's real backups."""
    env = os.environ if environ is None else environ
    if env.get("ATELIER_BACKUP_DIR"):
        return os.path.realpath(env["ATELIER_BACKUP_DIR"])
    if env.get("ATELIER_DATA_DIR") and data_root:
        data_root = os.path.realpath(data_root)
        return os.path.join(os.path.dirname(data_root), os.path.basename(data_root) + " Backups")
    home = home or (env.get("USERPROFILE") if os.name == "nt" else None) or os.path.expanduser("~")
    from atelier import channel
    # An experimental build keeps its own backups: its projects are copies with the same names.
    name = "Atelier Experimental Backups" if channel.is_experimental(env) else "Atelier Backups"
    if os.name == "nt":
        return os.path.join(home, "Documents", name)
    return os.path.join(home, name)


def _key(path):
    return os.path.normcase(os.path.realpath(path))


def inside(path, folder):
    """True when `path` is `folder` or anywhere below it, after resolving links."""
    path, folder = _key(path), _key(folder)
    try:
        return os.path.commonpath([path, folder]) == folder
    except ValueError:  # different drives
        return False


def slug(name):
    """A stable, file-safe folder name for a project's snapshots."""
    readable = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-.")[:60] or "project"
    return f"{readable}-{hashlib.sha256(name.encode('utf-8')).hexdigest()[:8]}"


def _plain_walk(root):
    for folder, subdirs, files in os.walk(root):
        subdirs.sort()
        yield os.path.relpath(folder, root), sorted(files)


def _default_lister(root):
    from atelier import project_files
    return project_files.walk(root)


def _atomic_json(path, data):
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".manifest-", suffix=".tmp", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(data, stream, indent=1, sort_keys=True)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)


def _iso(timestamp):
    return datetime.datetime.fromtimestamp(timestamp, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _age_key(path):
    """Sort oldest first. New names carry an integer sequence within each UTC second.

    Old names retain their mtime ordering; if it ties, the filename is only a
    stable display tiebreaker, not evidence of which backup was newer.
    """
    name = os.path.basename(path)
    ordered = _ORDERED_NAME_RE.fullmatch(name)
    if ordered:
        return ordered["stamp"], 1, int(ordered["sequence"]), name
    try:
        written = os.stat(path).st_mtime_ns
    except OSError:
        written = 0
    return name[:16], 0, written, name


def _next_snapshot_stem(folder, stamp, reason):
    """Allocate a sequence from on-disk names, across reasons and projects.

    The backup lock serialises writes in this process. The names survive restarts
    and remain valid snapshot IDs in older Atelier builds.
    """
    number = 0
    base = os.path.join(folder, "snapshots")
    try:
        with os.scandir(base) as scan:
            directories = [entry.path for entry in scan if entry.is_dir(follow_symlinks=False)]
    except FileNotFoundError:
        directories = []
    for directory in directories:
        for name in os.listdir(directory):
            if not name.startswith(stamp + "-0"):
                continue
            ordered = _ORDERED_NAME_RE.fullmatch(name)
            if ordered:
                number = max(number, int(ordered["sequence"]))
    return f"{stamp}-0{number + 1}-{reason}"


def _format_bytes(count):
    return f"{count / GB:.1f} GB" if count >= GB else f"{count / 1024 ** 2:.0f} MB"


class Backups:
    """All backup work for one data folder and its projects folder."""

    def __init__(self, data_root, projects_root, *, environ=None, list_files=None, project_lock=None,
                 check_project=None, after_restore=None, clock=time.time, disk_usage=shutil.disk_usage,
                 staging_root=None, default=None):
        self.data_root = os.path.realpath(data_root)
        self.projects_root = projects_root
        self.environ = os.environ if environ is None else environ
        self.list_files = list_files or _default_lister
        self.project_lock = project_lock or (lambda root: nullcontext())
        self.check_project = check_project
        self.after_restore = after_restore
        self.clock = clock
        self.disk_usage = disk_usage
        self.staging_root = staging_root or os.path.join(self.data_root, "_cache", "backup-restore")
        self._default = default
        self.lock = threading.RLock()
        self.last_result = {}

    # ── settings ──────────────────────────────────────────────────────────────

    def default_folder(self):
        return self._default or default_folder(self.environ, self.data_root)

    def settings(self):
        stored = kept_settings.read(self.data_root, "backups")
        settings = dict(DEFAULTS)
        if isinstance(stored.get("enabled"), bool):
            settings["enabled"] = stored["enabled"]
        if isinstance(stored.get("folder"), str):
            settings["folder"] = stored["folder"]
        for key in ("max_gb", "settle_seconds"):
            value = stored.get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
                settings[key] = value
        settings["default_folder"] = self.default_folder()
        settings["folder"] = settings["folder"] or settings["default_folder"]
        return settings

    def folder_problem(self, folder):
        """Why `folder` cannot hold backups, or None."""
        if not folder or not os.path.isabs(folder):
            return "Choose a full folder path for backups."
        if inside(folder, self.data_root) or inside(self.data_root, folder):
            return ("Choose a folder outside Atelier’s data folder. Reset data deletes that folder, "
                    "and your backups with it.")
        if inside(folder, self.projects_root):
            return "Choose a folder outside your projects folder."
        if os.path.exists(folder) and not os.path.isdir(folder):
            return "That path is a file. Choose a folder for backups."
        return None

    def update_settings(self, enabled=None, folder=None, max_gb=None):
        with self.lock:
            stored = kept_settings.read(self.data_root, "backups")
            if enabled is not None:
                if not isinstance(enabled, bool):
                    raise BackupError("Backups must be on or off.")
                stored["enabled"] = enabled
            if folder is not None:
                folder = str(folder).strip()
                if folder:
                    folder = os.path.expanduser(folder)
                    problem = self.folder_problem(folder)
                    folder = os.path.abspath(folder)
                    if problem:
                        raise BackupError(problem)
                    stored["folder"] = "" if _key(folder) == _key(self.default_folder()) else folder
                else:
                    stored["folder"] = ""
            if max_gb is not None:
                if isinstance(max_gb, bool) or not isinstance(max_gb, (int, float)) or not 1 <= max_gb <= 100000:
                    raise BackupError("Set the maximum size to a number of GB from 1 to 100000.")
                stored["max_gb"] = int(max_gb) if float(max_gb).is_integer() else float(max_gb)
            kept_settings.write(self.data_root, "backups", stored)
            return self.settings()

    # ── paths ─────────────────────────────────────────────────────────────────

    def _folder(self):
        return self.settings()["folder"]

    def _objects(self, folder):
        return os.path.join(folder, "objects")

    def _object_path(self, folder, digest):
        return os.path.join(folder, "objects", digest[:2], digest[2:])

    def _snapshot_dir(self, folder, name):
        return os.path.join(folder, "snapshots", slug(name))

    # ── disk space ────────────────────────────────────────────────────────────

    def disk_warning(self, folder=None):
        """A message when the backups drive has less than 2 GB or 5 % free, else None."""
        folder = folder or self._folder()
        probe = folder
        while probe and not os.path.exists(probe):
            parent = os.path.dirname(probe)
            if parent == probe:
                break
            probe = parent
        try:
            usage = self.disk_usage(probe)
        except OSError as error:
            return f"Backups stopped: cannot read free space on the backups drive ({error.strerror or error})."
        needed = max(MIN_FREE_BYTES, int(usage.total * MIN_FREE_FRACTION))
        if usage.free < needed:
            return (f"Backups stopped: the drive with your backups has {_format_bytes(usage.free)} free. "
                    f"Atelier needs {_format_bytes(needed)} free to keep backing up. "
                    "Free up space or choose another backups folder.")
        return None

    # ── manifests ─────────────────────────────────────────────────────────────

    def _manifests(self, folder):
        """Every readable manifest as (snapshot_id, path, data), oldest first."""
        rows = []
        base = os.path.join(folder, "snapshots")
        try:
            slugs = sorted(os.listdir(base))
        except OSError:
            return rows
        for project_slug in slugs:
            directory = os.path.join(base, project_slug)
            try:
                names = sorted(name for name in os.listdir(directory) if name.endswith(".json") and not name.startswith("."))
            except OSError:
                continue
            for name in names:
                path = os.path.join(directory, name)
                snapshot = f"{project_slug}/{name[:-5]}"
                if not _SNAPSHOT_RE.fullmatch(snapshot):
                    continue
                try:
                    with open(path, encoding="utf-8") as stream:
                        data = json.load(stream)
                except (OSError, ValueError):
                    continue
                if isinstance(data, dict) and isinstance(data.get("files"), list):
                    rows.append((snapshot, path, data))
        rows.sort(key=lambda row: (*_age_key(row[1]), row[0]))
        return rows

    def _latest(self, folder, name):
        directory = self._snapshot_dir(folder, name)
        try:
            names = sorted((n for n in os.listdir(directory) if n.endswith(".json") and not n.startswith(".")),
                           key=lambda n: _age_key(os.path.join(directory, n)))
        except OSError:
            return None
        for manifest in reversed(names):
            try:
                with open(os.path.join(directory, manifest), encoding="utf-8") as stream:
                    data = json.load(stream)
                if isinstance(data, dict) and isinstance(data.get("files"), list):
                    return data
            except (OSError, ValueError):
                continue
        return None

    # ── scanning ──────────────────────────────────────────────────────────────

    def projects(self):
        try:
            entries = sorted(os.scandir(self.projects_root), key=lambda entry: entry.name.lower())
        except OSError:
            return []
        return [entry.name for entry in entries
                if not entry.name.startswith(".") and entry.is_dir(follow_symlinks=False)]

    def _project_root(self, name):
        if not isinstance(name, str) or name in ("", ".", "..") or name.startswith(".") or re.search(r'[/\\:*?"<>|\x00-\x1f]', name):
            raise BackupError("Choose a project to back up.")
        root = os.path.join(self.projects_root, name)
        if not os.path.isdir(root) or os.path.islink(root):
            raise BackupError(f"“{name}” is not in your projects folder.")
        return root

    def scan(self, root):
        """The project's files as {relative path: (size, mtime_ns)}, plus its empty folders."""
        files, folders = {}, []
        for rel_dir, names in self.list_files(root):
            rel_dir = "" if rel_dir in (".", "") else rel_dir.replace(os.sep, "/")
            if not names and rel_dir:
                folders.append(rel_dir)
            for name in names:
                path = os.path.join(root, rel_dir, name)
                try:
                    info = os.lstat(path)
                except OSError:
                    continue
                if not stat.S_ISREG(info.st_mode):
                    continue
                files[f"{rel_dir}/{name}" if rel_dir else name] = (info.st_size, info.st_mtime_ns)
        return files, sorted(folders)

    @staticmethod
    def signature(files, folders):
        digest = hashlib.sha256()
        for rel in sorted(files):
            size, mtime = files[rel]
            digest.update(f"{rel}\0{size}\0{mtime}\n".encode("utf-8"))
        for rel in folders:
            digest.update(f"{rel}/\n".encode("utf-8"))
        return digest.hexdigest()

    @classmethod
    def manifest_signature(cls, manifest):
        if not manifest:
            return None
        files = {row["path"]: (row["size"], row["mtime_ns"]) for row in manifest.get("files", [])}
        return cls.signature(files, manifest.get("folders", []))

    # ── storing ───────────────────────────────────────────────────────────────

    def _store(self, folder, source, expected):
        """Copy one file into the store while hashing it; return (digest, size)."""
        tmp = os.path.join(folder, "tmp")
        os.makedirs(tmp, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix="object-", dir=tmp)
        digest, size = hashlib.sha256(), 0
        try:
            with os.fdopen(fd, "wb") as output, open(source, "rb") as stream:
                while chunk := stream.read(1024 * 1024):
                    digest.update(chunk)
                    output.write(chunk)
                    size += len(chunk)
                output.flush()
                os.fsync(output.fileno())
            after = os.stat(source)
            if (after.st_size, after.st_mtime_ns) != expected or size != expected[0]:
                raise BackupError("A file changed while it was being backed up.")
            value = digest.hexdigest()
            target = self._object_path(folder, value)
            if os.path.exists(target):
                os.remove(temporary)
            else:
                os.makedirs(os.path.dirname(target), exist_ok=True)
                os.replace(temporary, target)
            return value, size
        finally:
            if os.path.exists(temporary):
                os.remove(temporary)

    def back_up(self, name, reason="manual"):
        """Back up one project. Returns {"project", "state", "message", "snapshot"?}.

        States: created, unchanged, off (automatic backup while backups are off), low-disk,
        failed."""
        if reason not in REASONS:
            raise BackupError(f"Unknown backup reason: {reason}")
        with self.lock:
            result = self._back_up(name, reason)
            self.last_result = result
            return result

    def _back_up(self, name, reason):
        settings = self.settings()
        if reason in AUTOMATIC and not settings["enabled"]:
            return {"project": name, "state": "off", "message": "Backups are off."}
        folder = settings["folder"]
        problem = self.folder_problem(folder)
        if problem:
            return {"project": name, "state": "failed", "message": problem}
        warning = self.disk_warning(folder)
        if warning:
            return {"project": name, "state": "low-disk", "message": warning}
        try:
            root = self._project_root(name)
            with self.project_lock(root):
                if self.check_project:
                    self.check_project(root)
                files, folders = self.scan(root)
                previous = self._latest(folder, name)
                if previous and self.manifest_signature(previous) == self.signature(files, folders):
                    return {"project": name, "state": "unchanged",
                            "message": f"“{name}” has not changed since its last backup."}
                known = {}
                for row in (previous or {}).get("files", []):
                    known[(row["path"], row["size"], row["mtime_ns"])] = row["sha256"]
                rows, total = [], 0
                for rel in sorted(files):
                    size, mtime = files[rel]
                    digest = known.get((rel, size, mtime))
                    if not digest or not os.path.isfile(self._object_path(folder, digest)):
                        digest, size = self._store(folder, os.path.join(root, *rel.split("/")), (size, mtime))
                    rows.append({"path": rel, "size": size, "mtime_ns": mtime, "sha256": digest})
                    total += size
        except OSError as error:
            return {"project": name, "state": "failed",
                    "message": f"Could not back up “{name}”: {error.strerror or error}."}
        except (RuntimeError, ValueError) as error:
            # BackupError, a project that is busy (operations.BusyError) or has a pending save to
            # recover (storage.PublicationRecoveryError): the next scan tries again.
            return {"project": name, "state": "failed", "message": str(error)}
        now = self.clock()
        stamp = datetime.datetime.fromtimestamp(now, datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        directory = self._snapshot_dir(folder, name)
        manifest = {"format": FORMAT, "project": name, "reason": reason, "created": _iso(now),
                    "bytes": total, "files": rows, "folders": folders}
        try:
            stem = _next_snapshot_stem(folder, stamp, reason)
            _atomic_json(os.path.join(directory, stem + ".json"), manifest)
        except OSError as error:
            return {"project": name, "state": "failed",
                    "message": f"Could not save the backup of “{name}”: {error.strerror or error}."}
        self._prune(folder, settings)
        return {"project": name, "state": "created", "snapshot": f"{slug(name)}/{stem}",
                "message": f"Backed up “{name}”."}

    def back_up_all(self, reason="manual"):
        return [self.back_up(name, reason) for name in self.projects()]

    # ── limits ────────────────────────────────────────────────────────────────

    def _objects_on_disk(self, folder):
        sizes = {}
        base = self._objects(folder)
        try:
            prefixes = os.listdir(base)
        except OSError:
            return sizes
        for prefix in prefixes:
            try:
                entries = list(os.scandir(os.path.join(base, prefix)))
            except OSError:
                continue
            for entry in entries:
                digest = prefix + entry.name
                if _HASH_RE.fullmatch(digest):
                    try:
                        info = entry.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    sizes[digest] = (info.st_size, info.st_mtime)
        return sizes

    def total_bytes(self, folder=None):
        folder = folder or self._folder()
        objects = sum(size for size, _ in self._objects_on_disk(folder).values())
        manifests = 0
        for _snapshot, path, _data in self._manifests(folder):
            try:
                manifests += os.path.getsize(path)
            except OSError:
                pass
        return objects + manifests

    def prune(self):
        with self.lock:
            settings = self.settings()
            return self._prune(settings["folder"], settings)

    def _prune(self, folder, settings):
        """Remove the oldest backups past the size limit, keeping each project's latest.

        Then remove objects no backup names. Returns the snapshot ids removed."""
        limit = int(settings["max_gb"] * GB)
        manifests = self._manifests(folder)
        objects = self._objects_on_disk(folder)
        refs = {}
        for _snapshot, _path, data in manifests:
            for digest in {row.get("sha256") for row in data["files"]}:
                refs[digest] = refs.get(digest, 0) + 1
        sizes = {}
        for _snapshot, path, _data in manifests:
            try:
                sizes[path] = os.path.getsize(path)
            except OSError:
                sizes[path] = 0
        total = sum(size for size, _ in objects.values()) + sum(sizes.values())
        latest = {}
        for snapshot, path, _data in manifests:
            project = snapshot.split("/", 1)[0]
            age = _age_key(path)[:-1]  # Exclude the arbitrary filename tiebreaker.
            if project not in latest or age > latest[project][0]:
                latest[project] = (age, {path})
            elif age == latest[project][0]:
                # Never discard a potentially newest legacy backup just because
                # its reason sorts earlier when the filesystem timestamps tie.
                latest[project][1].add(path)
        keep = {path for _age, paths in latest.values() for path in paths}
        removed = []
        doomed = set()
        for snapshot, path, data in manifests:  # oldest first
            if total <= limit:
                break
            if path in keep:
                continue
            try:
                os.remove(path)
            except OSError:
                continue
            removed.append(snapshot)
            total -= sizes.get(path, 0)
            for digest in {row.get("sha256") for row in data["files"]}:
                refs[digest] -= 1
                if refs[digest] == 0 and digest in objects:
                    doomed.add(digest)
                    total -= objects[digest][0]
        cutoff = self.clock() - GC_GRACE_SECONDS
        for digest, (_size, mtime) in objects.items():
            if digest in doomed or (refs.get(digest, 0) <= 0 and mtime < cutoff):
                try:
                    os.remove(self._object_path(folder, digest))
                except OSError:
                    pass
        self._clean_tmp(folder, cutoff)
        return removed

    def _clean_tmp(self, folder, cutoff):
        tmp = os.path.join(folder, "tmp")
        try:
            entries = list(os.scandir(tmp))
        except OSError:
            return
        for entry in entries:
            try:
                if entry.is_file(follow_symlinks=False) and entry.stat().st_mtime < cutoff:
                    os.remove(entry.path)
            except OSError:
                pass

    # ── reading ───────────────────────────────────────────────────────────────

    @staticmethod
    def _summary(snapshot, data):
        return {"id": snapshot, "project": data.get("project", ""), "reason": data.get("reason", ""),
                "created": data.get("created", ""), "bytes": data.get("bytes", 0),
                "files": len(data.get("files", []))}

    def list(self, name):
        folder = self._folder()
        wanted = slug(name)
        rows = [self._summary(snapshot, data) for snapshot, _path, data in self._manifests(folder)
                if snapshot.split("/", 1)[0] == wanted and data.get("project") == name]
        return list(reversed(rows))

    def status(self):
        with self.lock:
            settings = self.settings()
            folder = settings["folder"]
            problem = self.folder_problem(folder)
            warning = problem or self.disk_warning(folder)
            manifests = self._manifests(folder)
            projects = {}
            for snapshot, _path, data in manifests:
                name = data.get("project", "")
                row = projects.setdefault(name, {"name": name, "count": 0, "latest": None})
                row["count"] += 1
                row["latest"] = self._summary(snapshot, data)
            present = set(self.projects())
            for name in present:
                projects.setdefault(name, {"name": name, "count": 0, "latest": None})
            for row in projects.values():
                row["in_projects"] = row["name"] in present
            if not settings["enabled"]:
                state = "off"
            elif warning:
                state = "stopped"
            else:
                state = "on"
            return {"settings": settings, "state": state, "warning": warning,
                    "total_bytes": self.total_bytes(folder),
                    "limit_bytes": int(settings["max_gb"] * GB),
                    "projects": sorted(projects.values(), key=lambda row: row["name"].lower()),
                    "last": self.last_result or None}

    # ── restoring ─────────────────────────────────────────────────────────────

    def _read_snapshot(self, folder, snapshot):
        if not isinstance(snapshot, str) or not _SNAPSHOT_RE.fullmatch(snapshot):
            raise BackupError("Choose a backup to restore.")
        project_slug, stem = snapshot.split("/", 1)
        path = os.path.join(folder, "snapshots", project_slug, stem + ".json")
        try:
            with open(path, encoding="utf-8") as stream:
                data = json.load(stream)
        except (OSError, ValueError):
            raise BackupError("That backup is no longer in the backups folder.") from None
        if not isinstance(data, dict) or not isinstance(data.get("files"), list) or slug(str(data.get("project", ""))) != project_slug:
            raise BackupError("That backup cannot be read.")
        return data

    @staticmethod
    def _safe_relative(rel):
        parts = rel.split("/") if isinstance(rel, str) else []
        if (not parts or any(part in ("", ".", "..") or re.search(r'[\\:*?"<>|\x00-\x1f]', part) for part in parts)):
            raise BackupError("That backup names a file outside its project.")
        return parts

    def restore_name(self, name, when=None):
        day = datetime.datetime.fromtimestamp(when or self.clock()).strftime("%Y-%m-%d")
        base = f"{name} (restored {day})"
        candidate, number = base, 1
        while os.path.lexists(os.path.join(self.projects_root, candidate)):
            number += 1
            candidate = f"{base} {number}"
        return candidate

    def restore(self, snapshot):
        """Create a new project from a backup. Never overwrites: returns {"name", "path"}."""
        with self.lock:
            folder = self._folder()
            data = self._read_snapshot(folder, snapshot)
            name = str(data["project"])
            rows = []
            for row in data["files"]:
                digest = row.get("sha256", "")
                if not _HASH_RE.fullmatch(str(digest)):
                    raise BackupError("That backup cannot be read.")
                if not os.path.isfile(self._object_path(folder, digest)):
                    raise BackupError("Some files of that backup are missing from the backups folder. "
                                      "Choose an older backup.")
                rows.append((self._safe_relative(row.get("path")), digest, row))
            folders = [self._safe_relative(rel) for rel in data.get("folders", [])]
            os.makedirs(self.staging_root, exist_ok=True)
            os.makedirs(self.projects_root, exist_ok=True)
            staging = tempfile.mkdtemp(prefix="restore-", dir=self.staging_root)
            try:
                project = os.path.join(staging, "project")
                os.makedirs(project)
                for parts in folders:
                    os.makedirs(os.path.join(project, *parts), exist_ok=True)
                for parts, digest, row in rows:
                    target = os.path.join(project, *parts)
                    os.makedirs(os.path.dirname(target), exist_ok=True)
                    check = hashlib.sha256()
                    with open(self._object_path(folder, digest), "rb") as source, open(target, "xb") as output:
                        while chunk := source.read(1024 * 1024):
                            check.update(chunk)
                            output.write(chunk)
                    if check.hexdigest() != digest:
                        raise BackupError("A file in that backup is damaged. Choose an older backup.")
                    mtime = row.get("mtime_ns")
                    if isinstance(mtime, int):
                        os.utime(target, ns=(mtime, mtime))
                new_name = self.restore_name(name)
                final = os.path.join(self.projects_root, new_name)
                try:
                    os.rename(project, final)
                except OSError:
                    if os.path.lexists(final):
                        raise BackupError(f"“{new_name}” already exists. Try again.") from None
                    shutil.move(project, final)  # staging on another drive
            finally:
                shutil.rmtree(staging, ignore_errors=True)
            if self.after_restore:
                self.after_restore(final)
            return {"name": new_name, "path": final, "from": self._summary(snapshot, data)}


class Scheduler:
    """Back up projects that changed and then settled. Polls sizes and mtimes; no watcher.

    `tick()` does one pass and is what the tests call; `start()` runs it on a daemon thread
    every SCAN_INTERVAL seconds until `stop()`."""

    def __init__(self, backups, interval=SCAN_INTERVAL, clock=time.monotonic):
        self.backups = backups
        self.interval = interval
        self.clock = clock
        self._seen = {}
        self._stop = threading.Event()
        self._thread = None

    def tick(self):
        settings = self.backups.settings()
        if not settings["enabled"]:
            self._seen.clear()
            return []
        now = self.clock()
        settle = max(0, settings.get("settle_seconds", 120))
        results = []
        names = self.backups.projects()
        for name in list(self._seen):
            if name not in names:
                del self._seen[name]
        for name in names:
            if self._stop.is_set():
                break
            root = os.path.join(self.backups.projects_root, name)
            try:
                current = Backups.signature(*self.backups.scan(root))
            except OSError:
                continue
            seen = self._seen.get(name)
            if seen is None or seen[0] != current:
                if seen is None:
                    latest = self.backups._latest(settings["folder"], name)
                    if Backups.manifest_signature(latest) == current:
                        self._seen[name] = (current, now, True)
                        continue
                self._seen[name] = (current, now, False)
                continue
            _signature, since, done = seen
            if done or now - since < settle:
                continue
            result = self.backups.back_up(name, "settled")
            if result["state"] in ("created", "unchanged"):
                self._seen[name] = (current, since, True)
            results.append(result)
        return results

    def _run(self):
        while not self._stop.wait(self.interval):
            try:
                self.tick()
            except Exception as error:  # noqa: BLE001 - never let the thread die
                print(f"[backups] scan failed: {error}")

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="atelier-backups", daemon=True)
        self._thread.start()

    def stop(self, timeout=5):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout)
            return not self._thread.is_alive()
        return True


_service = None
_service_lock = threading.Lock()


def service():
    """The app's Backups for its data and projects folders, created on first use."""
    global _service
    with _service_lock:
        if _service is None:
            from atelier import config, operations, storage
            from atelier import project_meta

            def restored(root):
                project_meta.mark_opened(root, reset=True)
            _service = Backups(config.DATA_ROOT, config.PROJECTS_ROOT,
                               project_lock=lambda root: operations.project_use(root, write=True),
                               check_project=storage.check_project_copy, after_restore=restored)
        return _service


def before_update():
    """Back up every project before the updater replaces Atelier. Never blocks the update."""
    try:
        results = service().back_up_all("before-update")
    except Exception as error:  # noqa: BLE001 - an update must still be possible
        print(f"[backups] Backup before update failed: {error}")
        return []
    for result in results:
        if result["state"] not in ("created", "unchanged", "off"):
            print(f"[backups] Before update, {result['project']}: {result['message']}")
    return results
