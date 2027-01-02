"""Problem reports and ideas: what a report contains, with names and home folders removed.

A report is built on this PC as a folder of plain files, then packed into one ZIP. The person
can open every file before anything leaves the PC, so the preview and the upload are the same
bytes. Logs and the person's own text have the home folder, the username and the computer name
replaced before the preview is built. Project archives come from the project export and are
not rewritten; the form says so beside the project list.

Never included: the AES key, ``mr_config.json``, other applications' files or a folder listing.
"""
import base64
import binascii
import datetime
import getpass
import json
import os
import platform
import re
import secrets
import shutil
import subprocess
import time
import unicodedata
import zipfile

from atelier import diagnostics

SCHEMA = 1
MAX_BUNDLE_BYTES = 90 * 1024**2   # Cloudflare's free plan accepts 100 MB per request.
MAX_LOG_DAYS = 30                 # Logs are kept for 30 days (diagnostics.LOG_RETENTION_DAYS).
MAX_LOG_BYTES = 2 * 1024**2       # Per session log; the start and the end are kept.
_LOG_HEAD_BYTES = 64 * 1024
_TEXT_LIMITS = {"what_happened": 5000, "trying_to_do": 5000, "name": 80}
_CONTEXT_LIMITS = {"screen": 80, "error": 2000, "job": 200}
KINDS = ("problem", "idea")
MAX_SCREENSHOTS = 5
MAX_SCREENSHOT_BYTES = 4 * 1024**2      # Five fit in the 32 MB JSON body the local server accepts.
_IMAGE_TYPES = {b"\x89PNG\r\n\x1a\n": "png", b"\xff\xd8\xff": "jpg", b"RIFF": "webp"}
_BUNDLE_ID = re.compile(r"[A-Za-z0-9_-]{16,64}")
_BUNDLE_MAX_AGE = 3600
# Files that must never leave the PC, whichever archive they turn up in.
_FORBIDDEN_NAMES = {"mr_config.json", "aes_key.txt"}


# ── removing names and home folders ──────────────────────────────────────────

def _path_forms(path):
    """The spellings a path can take in a log: either slash, JSON-escaped, Wine's Z: drive
    and URL-encoded spaces (which also covers file URLs)."""
    path = path.rstrip("\\/")
    if len(path) < 3:
        return []
    back, fwd = path.replace("/", "\\"), path.replace("\\", "/")
    forms = {back, fwd, back.replace("\\", "\\\\")}
    if fwd.startswith("/"):
        forms |= {"Z:" + back, "Z:" + back.replace("\\", "\\\\")}
    forms |= {f.replace(" ", "%20") for f in list(forms)}
    return sorted(forms, key=len, reverse=True)


def _short_name(username):
    """Windows' 8.3 short form of a long or spaced profile folder, e.g. RAKINI~1."""
    compact = re.sub(r"[^A-Za-z0-9]", "", username).upper()
    if len(compact) < 3 or (len(username) <= 8 and compact == username.upper()):
        return None
    return compact[:6] + "~"


class Redactor:
    """Replace the home folder, username and computer name in text.

    Paths are replaced first, longest first, so a data folder inside the home folder becomes
    ``<data>`` rather than ``<home>\\...``. The username is then replaced where it sits in any
    profile path, and everywhere else as a whole word when it is three characters or longer:
    a shorter name would also match ordinary words. The computer name needs four.
    """

    def __init__(self, home=None, username=None, hostname=None, data_root=None, secrets_=()):
        self.home = home if home is not None else os.path.expanduser("~")
        self.username = username if username is not None else _current_username()
        self.hostname = hostname if hostname is not None else platform.node()
        rules = []
        paths = [(data_root, "<data>"), (self.home, "<home>")]
        forms = [(form, label) for path, label in paths if path for form in _path_forms(path)]
        for form, label in sorted(forms, key=lambda item: len(item[0]), reverse=True):
            rules.append((re.compile(re.escape(form), re.I), label))
        name = self.username or ""
        if name:
            escaped = re.escape(name)
            rules.append((re.compile(r"(?i)((?:\\\\|[\\/])(?:Users|home|Documents and Settings)(?:\\\\|[\\/]))"
                                     + escaped + r"(?=$|[\\/\s\"'])"), r"\1<user>"))
            short = _short_name(name)
            if short:
                rules.append((re.compile(re.escape(short) + r"\d\b", re.I), "<user>"))
            if len(name) >= 3:
                rules.append((re.compile(r"(?<![\w])" + escaped + r"(?![\w])", re.I), "<user>"))
        host = self.hostname or ""
        if len(host) >= 4 and host.lower() not in {"localhost", "localhost.localdomain"}:
            rules.append((re.compile(r"(?<![\w-])" + re.escape(host) + r"(?![\w-])", re.I), "<computer>"))
        for value in secrets_:
            if value and len(value) >= 8:
                rules.append((re.compile(re.escape(value), re.I), "<removed>"))
        # An AES key in the form the tools print it, whichever key it is.
        rules.append((re.compile(r"0x[0-9A-Fa-f]{64}\b"), "<removed key>"))
        self._rules = rules

    def __call__(self, text):
        for pattern, replacement in self._rules:
            text = pattern.sub(replacement, text)
        return text


def _current_username():
    try:
        return getpass.getuser()
    except Exception:
        return os.environ.get("USERNAME") or os.environ.get("USER") or ""


def username_facts(username=None, home=None):
    """What a fix may need to know about the username, instead of the name itself."""
    username = username if username is not None else _current_username()
    home = home if home is not None else os.path.expanduser("~")
    letters = [c for c in username if c.isalpha()]
    return {
        "length": len(username),
        "has_spaces": " " in username,
        "has_accents": any(ord(c) > 127 and "LATIN" in unicodedata.name(c, "") for c in letters),
        "has_non_latin": any("LATIN" not in unicodedata.name(c, "") for c in letters),
        "home_folder_length": len(home.rstrip("\\/")),
    }


def path_facts(paths):
    """The longest of the given paths, as a length only."""
    lengths = [len(p) for p in paths if isinstance(p, str)]
    return {"longest_path_length": max(lengths, default=0), "paths_over_260": sum(n >= 260 for n in lengths)}


# ── system details ──────────────────────────────────────────────────────────

def _run(command, timeout):
    from atelier import hostos
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout,
                                creationflags=hostos.CNW, errors="replace")
    except (OSError, subprocess.SubprocessError):
        return ""
    return result.stdout if result.returncode == 0 else ""


def graphics_cards():
    if platform.system() == "Windows":
        out = _run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                    "(Get-CimInstance Win32_VideoController).Name"], 10)
        return [line.strip() for line in out.splitlines() if line.strip()]
    if shutil.which("lspci"):
        out = _run(["lspci"], 5)
        return [line.split(": ", 1)[1].strip() for line in out.splitlines()
                if re.search(r"VGA|3D controller|Display controller", line) and ": " in line]
    return []


def blender_version(find_blender):
    try:
        path = find_blender()
    except Exception:
        return "not found"
    if not path:
        return "not found"
    for line in _run([path, "--version"], 30).splitlines():
        if line.startswith("Blender "):
            return line.strip()
    return "unreadable"


def system_details(version_file, data_root, read_game_build, find_blender):
    """Always included in a report, and shown in the form."""
    try:
        build = read_game_build()
        build = build if isinstance(build, int) and build >= 0 else None
    except Exception:
        build = None
    free = diagnostics.free_disk_gb(data_root)
    return {
        "atelier_version": diagnostics.app_version(version_file),
        "install_type": diagnostics.install_type(),
        "os": diagnostics.os_description(),
        "architecture": platform.machine(),
        "graphics": graphics_cards(),
        "game_build": build,
        "blender": blender_version(find_blender),
        "free_disk_gb": round(free, 1) if free is not None else None,
    }


_details_cache = {}


def cached_system_details(*args, max_age=600):
    """system_details, reused for ten minutes: Blender can take seconds to report its version."""
    now = time.monotonic()
    hit = _details_cache.get(args)
    if hit and now - hit[0] < max_age:
        return dict(hit[1])
    details = system_details(*args)
    _details_cache.clear()
    _details_cache[args] = (now, details)
    return dict(details)


# ── logs ─────────────────────────────────────────────────────────────────────

def recent_logs(logs_dir, days, now=None, max_bytes=MAX_LOG_BYTES):
    """Session logs written to in the last `days` days, oldest first, as (name, text)."""
    cutoff = (time.time() if now is None else now) - days * 86400
    found = []
    try:
        entries = list(os.scandir(logs_dir))
    except OSError:
        return []
    for entry in entries:
        if not diagnostics._SESSION_LOG.fullmatch(entry.name):
            continue
        try:
            if not entry.is_file(follow_symlinks=False) or entry.stat().st_mtime < cutoff:
                continue
            with open(entry.path, "rb") as source:
                size = os.fstat(source.fileno()).st_size
                if size <= max_bytes:
                    data = source.read()
                else:
                    head = source.read(_LOG_HEAD_BYTES)
                    source.seek(size - (max_bytes - _LOG_HEAD_BYTES))
                    tail = source.read()
                    left_out = size - len(head) - len(tail)
                    data = head + f"\n[… {left_out:,} bytes left out of the middle …]\n".encode() + tail
        except OSError:
            continue
        found.append((entry.name, data.decode("utf-8", errors="replace")))
    return sorted(found)


# ── the bundle ───────────────────────────────────────────────────────────────

def _clip(value, limit):
    if not isinstance(value, str):
        return ""
    value = value.replace("\r\n", "\n").strip()
    return value[:limit]


def clean_request(body):
    """Validate the form's fields. Raises ValueError with a message for the person."""
    if not isinstance(body, dict):
        raise ValueError("The report is empty.")
    kind = body.get("kind", "problem")
    if kind not in KINDS:
        raise ValueError("Unknown report type.")
    fields = {name: _clip(body.get(name), limit) for name, limit in _TEXT_LIMITS.items()}
    if not fields["what_happened"]:
        raise ValueError("Say what happened." if kind == "problem" else "Describe your idea.")
    context = body.get("context") if isinstance(body.get("context"), dict) else {}
    context = {name: _clip(context.get(name), limit) for name, limit in _CONTEXT_LIMITS.items()}
    log_days = body.get("log_days", 0)
    if isinstance(log_days, bool) or not isinstance(log_days, int) or not 0 <= log_days <= MAX_LOG_DAYS:
        raise ValueError(f"Choose between 0 and {MAX_LOG_DAYS} days of logs.")
    projects = body.get("projects", [])
    if not isinstance(projects, list) or not all(isinstance(p, str) and p.strip() for p in projects):
        raise ValueError("Projects must be a list of names.")
    projects = list(dict.fromkeys(p.strip() for p in projects))
    if kind == "idea" and (log_days or projects):
        raise ValueError("Ideas don't include logs or projects.")
    screenshots = clean_screenshots(body.get("screenshots", []))
    return {"kind": kind, **fields, "context": context, "log_days": log_days, "projects": projects,
            "screenshots": screenshots}


def _image_type(data):
    for magic, kind in _IMAGE_TYPES.items():
        if data.startswith(magic) and (kind != "webp" or data[8:12] == b"WEBP"):
            return kind
    return None


def clean_screenshots(items):
    """Pasted, dropped or chosen screenshots, sent by the form as data URLs. Only PNG, JPEG and
    WebP pictures are kept, checked by their first bytes rather than by what the page says."""
    if items in (None, []):
        return []
    if not isinstance(items, list):
        raise ValueError("Screenshots must be a list.")
    if len(items) > MAX_SCREENSHOTS:
        raise ValueError(f"Add at most {MAX_SCREENSHOTS} screenshots.")
    shots = []
    for item in items:
        text = item.get("data") if isinstance(item, dict) else item
        if not isinstance(text, str) or "," not in text or len(text) > MAX_SCREENSHOT_BYTES * 4 // 3 + 200:
            raise ValueError("A screenshot is too large or couldn't be read. Keep each under 4 MB.")
        try:
            data = base64.b64decode(text.split(",", 1)[1], validate=True)
        except (binascii.Error, ValueError):
            raise ValueError("A screenshot couldn't be read.") from None
        kind = _image_type(data)
        if not kind:
            raise ValueError("Screenshots must be PNG, JPEG or WebP pictures.")
        if len(data) > MAX_SCREENSHOT_BYTES:
            raise ValueError("A screenshot is over 4 MB.")
        shots.append((kind, data))
    return shots


def _prune_bundles(root):
    cutoff = time.time() - _BUNDLE_MAX_AGE
    try:
        entries = list(os.scandir(root))
    except OSError:
        return
    for entry in entries:
        try:
            if _BUNDLE_ID.fullmatch(entry.name) and entry.is_dir() and entry.stat().st_mtime < cutoff:
                shutil.rmtree(entry.path, ignore_errors=True)
        except OSError:
            pass


def _copy_project_archive(source, target):
    """Copy a project export, leaving out any file that must never be sent."""
    with zipfile.ZipFile(source) as archive:
        forbidden = [i for i in archive.infolist()
                     if os.path.basename(i.filename.rstrip("/")).lower() in _FORBIDDEN_NAMES]
        if not forbidden:
            shutil.copyfile(source, target)
            return
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as out:
            for info in archive.infolist():
                if info not in forbidden:
                    with archive.open(info) as data, out.open(info, "w") as copy:
                        shutil.copyfileobj(data, copy, 1024 * 1024)


def build_bundle(root, request, *, system, redactor, logs_dir, project_archive, facts=None, now=None):
    """Write the report's files under `root/<id>/files`, pack them into `root/<id>/report.zip`
    and return the manifest the preview shows. `project_archive(name)` returns the path of a
    project export ZIP."""
    os.makedirs(root, exist_ok=True)
    _prune_bundles(root)
    bundle_id = secrets.token_urlsafe(18)
    base = os.path.join(root, bundle_id)
    files_dir = os.path.join(base, "files")
    os.makedirs(files_dir)
    written = []

    def write_text(rel, text):
        path = os.path.join(files_dir, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as target:
            target.write(text)
        written.append(rel)

    logs = recent_logs(logs_dir, request["log_days"], now=now) if request["log_days"] else []
    for name, text in logs:
        write_text(f"logs/{name}", redactor(text))
    for name in request["projects"]:
        safe = re.sub(r"[^\w .-]", "_", name).strip(" .") or "project"
        rel = f"projects/{safe}.zip"
        target = os.path.join(files_dir, "projects", safe + ".zip")
        os.makedirs(os.path.dirname(target), exist_ok=True)
        _copy_project_archive(project_archive(name), target)
        written.append(rel)

    shot_names = []
    for number, (kind, data) in enumerate(request.get("screenshots") or [], 1):
        rel = f"screenshots/screenshot-{number}.{kind}"
        target = os.path.join(files_dir, "screenshots", f"screenshot-{number}.{kind}")
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "wb") as out:
            out.write(data)
        written.append(rel)
        shot_names.append(rel.split("/", 1)[1])

    created = (datetime.datetime.fromtimestamp(now, datetime.timezone.utc) if now is not None
               else datetime.datetime.now(datetime.timezone.utc))
    report = {
        "schema": SCHEMA,
        "kind": request["kind"],
        "created": created.isoformat(timespec="seconds"),
        "what_happened": redactor(request["what_happened"]),
        "trying_to_do": redactor(request["trying_to_do"]),
        "name": request["name"],
        "context": {key: redactor(value) for key, value in request["context"].items()},
        "system": system,
        "facts": facts or {},
        "attachments": {"log_days": request["log_days"], "logs": [n for n, _ in logs],
                        "projects": request["projects"], "screenshots": shot_names},
    }
    write_text("report.json", json.dumps(report, indent=2, ensure_ascii=False) + "\n")

    zip_path = os.path.join(base, "report.zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for rel in sorted(written):
            # Project exports are already compressed.
            method = zipfile.ZIP_STORED if rel.endswith((".zip", ".png", ".jpg", ".webp")) else zipfile.ZIP_DEFLATED
            archive.write(os.path.join(files_dir, *rel.split("/")), rel, compress_type=method)
    total = os.path.getsize(zip_path)
    files = [{"path": rel, "bytes": os.path.getsize(os.path.join(files_dir, *rel.split("/"))),
              "type": "json" if rel.endswith(".json") else "zip" if rel.endswith(".zip")
              else "image" if rel.startswith("screenshots/") else "text"}
             for rel in sorted(written)]
    manifest = {"id": bundle_id, "kind": request["kind"], "files": files, "total_bytes": total,
                "limit_bytes": MAX_BUNDLE_BYTES, "over_limit": total > MAX_BUNDLE_BYTES}
    with open(os.path.join(base, "manifest.json"), "w", encoding="utf-8") as target:
        json.dump(manifest, target)
    return manifest


def bundle_path(root, bundle_id, rel=None):
    """The bundle's ZIP, or one of its files, when `bundle_id` and `rel` name a real entry.
    Raises ValueError otherwise."""
    if not isinstance(bundle_id, str) or not _BUNDLE_ID.fullmatch(bundle_id):
        raise ValueError("This report preview has expired. Open the form again.")
    base = os.path.join(root, bundle_id)
    try:
        with open(os.path.join(base, "manifest.json"), encoding="utf-8") as source:
            manifest = json.load(source)
    except (OSError, ValueError):
        raise ValueError("This report preview has expired. Open the form again.") from None
    if rel is None:
        return os.path.join(base, "report.zip"), manifest
    entry = next((f for f in manifest["files"] if f["path"] == rel), None)
    if entry is None:
        raise ValueError("That file isn't part of this report.")
    return os.path.join(base, "files", *rel.split("/")), entry


def archive_listing(path):
    """The entries of an attached project archive, for the preview."""
    with zipfile.ZipFile(path) as archive:
        return [{"path": i.filename, "bytes": i.file_size} for i in archive.infolist() if not i.is_dir()]
