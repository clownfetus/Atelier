"""Session logs: the header each log starts with, 30-day retention, and interface errors.

Atelier tees stdout and stderr into one file per launch under ``<data>/_logs`` (see
``window.py``). Nothing here writes a path, a username or project contents into the log:
the header names the build and the system only.
"""
import datetime
import os
import platform
import re
import shutil
import sys
import threading
import time

LOG_RETENTION_DAYS = 30
# Only files Atelier itself names are pruned, so a developer's `_logs/review/...` reports and
# anything else kept beside the logs are never touched.
_SESSION_LOG = re.compile(r"\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}\.txt")
_VERSION = re.compile(r"\d+(?:\.\d+){1,3}")


def session_log_name(now=None):
    return (now or datetime.datetime.now()).strftime("%Y-%m-%d_%H-%M-%S") + ".txt"


def prune_logs(logs_dir, days=LOG_RETENTION_DAYS, now=None):
    """Delete session logs last written more than `days` ago. Returns how many were removed."""
    cutoff = (time.time() if now is None else now) - days * 86400
    removed = 0
    try:
        entries = list(os.scandir(logs_dir))
    except OSError:
        return 0
    for entry in entries:
        if not _SESSION_LOG.fullmatch(entry.name):
            continue
        try:
            if entry.is_file(follow_symlinks=False) and entry.stat(follow_symlinks=False).st_mtime < cutoff:
                os.remove(entry.path)
                removed += 1
        except OSError:
            pass  # A log another Atelier still holds open on Windows stays until next time.
    return removed


def app_version(version_file):
    try:
        with open(version_file, encoding="utf-8") as source:
            version = source.read(100).strip()
    except OSError:
        return "development"
    return version if _VERSION.fullmatch(version) else "development"


def install_type(frozen=None, system=None, environ=None):
    frozen = getattr(sys, "frozen", False) if frozen is None else frozen
    system = platform.system() if system is None else system
    environ = os.environ if environ is None else environ
    if not frozen:
        return "source"
    if system == "Windows":
        return "Windows app"
    if environ.get("APPIMAGE"):
        return "Linux AppImage"
    return f"{system} build"


def os_description():
    system = platform.system() or sys.platform
    if system == "Windows":
        release = platform.version() or platform.release()
        return f"Windows {release}"
    if system == "Linux":
        try:
            info = platform.freedesktop_os_release()
            name = info.get("PRETTY_NAME") or info.get("NAME") or "Linux"
        except OSError:
            name = "Linux"
        return f"{name} (kernel {platform.release()})"
    return f"{system} {platform.release()}"


def free_disk_gb(path):
    try:
        return shutil.disk_usage(path).free / 1024**3
    except OSError:
        return None


def log_header(version_file, data_root, now=None):
    """Lines that open each session log. They carry no paths or names."""
    now = (now or datetime.datetime.now()).astimezone()
    free = free_disk_gb(data_root)
    lines = [
        f"Atelier {app_version(version_file)} · {install_type()}",
        f"Started {now.isoformat(sep=' ', timespec='seconds')}",
        f"System: {os_description()} · {platform.machine() or 'unknown'} · Python {platform.python_version()}",
        "Free disk on the data drive: " + (f"{free:.1f} GB" if free is not None else "unknown"),
    ]
    return "\n".join(f"[atelier] {line}" for line in lines) + "\n"


def log_game_build(read_build):
    """Record the installed game build once the configuration has loaded. Never raises."""
    try:
        build = read_build()
        text = str(build) if isinstance(build, int) and build >= 0 else "not found"
    except Exception:
        text = "unreadable"
    print(f"[atelier] Game build: {text}", flush=True)


# ── interface errors ─────────────────────────────────────────────────────────

_FIELD_LIMITS = {"kind": 40, "message": 1000, "source": 300, "screen": 80, "stack": 4000}
_RATE_WINDOW = 60.0
_RATE_LIMIT = 30
_rate_lock = threading.Lock()
_rate_times = []
_rate_dropped = 0


def _clean(value, limit, multiline=False):
    if not isinstance(value, str):
        return ""
    if multiline:
        value = value.replace("\r\n", "\n").replace("\r", "\n")
    # Control characters could forge other log lines or terminal sequences.
    value = "".join(c if c.isprintable() or (multiline and c == "\n") else " " for c in value)
    value = value.strip()
    return value[:limit] + ("…" if len(value) > limit else "")


def _allow(now):
    global _rate_dropped
    with _rate_lock:
        while _rate_times and _rate_times[0] <= now - _RATE_WINDOW:
            _rate_times.pop(0)
        if len(_rate_times) >= _RATE_LIMIT:
            _rate_dropped += 1
            return False, 0
        _rate_times.append(now)
        dropped, _rate_dropped = _rate_dropped, 0
        return True, dropped


def format_interface_error(body):
    """The log text for one interface error report, or None when it carries no message."""
    if not isinstance(body, dict):
        return None
    fields = {name: _clean(body.get(name), limit, multiline=name == "stack")
              for name, limit in _FIELD_LIMITS.items()}
    if not fields["message"]:
        return None
    count = body.get("count")
    count = count if isinstance(count, int) and 1 < count < 10**6 else 1
    head = f"[interface] {fields['kind'] or 'error'}: {fields['message']}"
    details = [f"at {fields['source']}" if fields["source"] else "",
               f"screen {fields['screen']}" if fields["screen"] else "",
               f"repeated {count} times" if count > 1 else ""]
    details = " · ".join(part for part in details if part)
    lines = [head + (f" ({details})" if details else "")]
    lines += [f"[interface]   {line}" for line in fields["stack"].split("\n") if line.strip()]
    return "\n".join(lines)


def record_interface_error(body, stream=None, now=None):
    """Write one interface error to the session log. Returns False when it was dropped."""
    text = format_interface_error(body)
    if text is None:
        return False
    allowed, dropped = _allow(time.monotonic() if now is None else now)
    if not allowed:
        return False
    stream = sys.stderr if stream is None else stream
    if dropped:
        print(f"[interface] {dropped} more errors were not logged (over {_RATE_LIMIT} a minute)",
              file=stream)
    print(text, file=stream, flush=True)
    return True
