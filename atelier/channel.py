# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Which Atelier this is: the normal release or an experimental build.

Standard library only. window.py and config.py read it before anything else, so an
experimental build never opens normal Atelier's data folder or port. See
docs/EXPERIMENTAL_BUILDS.md for the whole flow.

An experimental build is marked by a `channel` file beside `version` in the frozen bundle
(JSON written by .github/workflows/experiment.yml), or by ATELIER_CHANNEL=experimental
when running from source. The environment can turn a normal build into an experimental
one, never the other way round: an experimental build must not share normal data.
"""
import datetime
import json
import os
import re
import shutil
import sys

NORMAL = "normal"
EXPERIMENTAL = "experimental"
NORMAL_PORT = 8767
EXPERIMENTAL_PORT = 8768
EXPIRY_DAYS = 30
TAG_PREFIX = "experiment-"
# Copies sent back to normal Atelier keep their name when it is free.
COPY_BACK_SUFFIX = " (from experiment)"
COPY_IN_SUFFIX = " (copy)"

_ROOT = (os.path.dirname(sys.executable) if getattr(sys, "frozen", False)
         else os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def install_root():
    return _ROOT


def _bundle_root():
    # Bundled data sits in _internal/ in frozen builds, like `version` (see config.VERSION_FILE).
    return getattr(sys, "_MEIPASS", _ROOT)


def _clean_text(value, limit):
    text = re.sub(r"[\x00-\x1f\x7f]+", " ", str(value or "")).strip()
    return text[:limit]


def _parse_built(value):
    if not value:
        return None
    try:
        when = datetime.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=datetime.timezone.utc)
    return when.astimezone(datetime.timezone.utc)


def read_channel_file(bundle=None):
    """The bundled channel metadata, or {} when there is none or it cannot be read."""
    path = os.path.join(bundle or _bundle_root(), "channel")
    try:
        with open(path, encoding="utf-8") as stream:
            raw = stream.read(64 * 1024).strip()
    except OSError:
        return {}
    if raw.startswith("{"):
        try:
            data = json.loads(raw)
        except ValueError:
            # A damaged file still says this is not a normal build.
            return {"channel": EXPERIMENTAL}
        return data if isinstance(data, dict) else {"channel": EXPERIMENTAL}
    return {"channel": raw.lower()}


def metadata(environ=None, bundle=None):
    """Channel name and, for an experimental build, the idea, branch, run and build time."""
    env = os.environ if environ is None else environ
    data = read_channel_file(bundle)
    from_file = str(data.get("channel", "")).lower() == EXPERIMENTAL
    from_env = env.get("ATELIER_CHANNEL", "").strip().lower() == EXPERIMENTAL
    if not (from_file or from_env):
        return {"channel": NORMAL}
    if not from_file:
        data = {"idea": env.get("ATELIER_EXPERIMENT_IDEA", ""),
                "branch": env.get("ATELIER_EXPERIMENT_BRANCH", ""),
                "built": env.get("ATELIER_EXPERIMENT_BUILT", "")}
    try:
        run = int(data.get("run") or 0)
    except (TypeError, ValueError):
        run = 0
    built = _parse_built(data.get("built"))
    features = data.get("features") if isinstance(data.get("features"), list) else []
    return {
        "channel": EXPERIMENTAL,
        "idea": _clean_text(data.get("idea"), 120) or "an early build",
        "branch": _clean_text(data.get("branch"), 120),
        "suffix": branch_suffix(data.get("branch") or ""),
        "run": max(run, 0),
        "tag": _clean_text(data.get("tag"), 160),
        "built": built.isoformat().replace("+00:00", "Z") if built else "",
        "features": [str(name) for name in features if isinstance(name, str)][:50],
    }


def is_experimental(environ=None, bundle=None):
    return metadata(environ, bundle)["channel"] == EXPERIMENTAL


def branch_suffix(branch):
    """`experiment/123-brush-size` -> `123-brush-size`, safe for a tag and a file name."""
    branch = str(branch or "")
    if branch.startswith("refs/heads/"):
        branch = branch[len("refs/heads/"):]
    if branch.startswith("experiment/"):
        branch = branch[len("experiment/"):]
    return re.sub(r"[^a-z0-9]+", "-", branch.lower()).strip("-")[:60]


def _local_app_data(environ):
    return environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")


def _xdg_data(environ):
    return environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")


def normal_data_root(environ=None, frozen=None, root=None):
    """Where normal Atelier keeps its data, as seen from this process.

    Source checkouts use the checkout. Installs use %LOCALAPPDATA%\\Atelier on Windows (the
    installer's default folder) and $XDG_DATA_HOME/Atelier for the AppImage (its AppRun).
    ATELIER_NORMAL_DATA_DIR overrides the guess, for example for a custom install folder."""
    env = os.environ if environ is None else environ
    if env.get("ATELIER_NORMAL_DATA_DIR"):
        return os.path.realpath(env["ATELIER_NORMAL_DATA_DIR"])
    frozen = getattr(sys, "frozen", False) if frozen is None else frozen
    if not frozen:
        return os.path.realpath(root or _ROOT)
    if os.name == "nt":
        return os.path.realpath(os.path.join(_local_app_data(env), "Atelier"))
    return os.path.realpath(os.path.join(_xdg_data(env), "Atelier"))


def experimental_home(environ=None):
    env = os.environ if environ is None else environ
    base = _local_app_data(env) if os.name == "nt" else _xdg_data(env)
    return os.path.realpath(os.path.join(base, "Atelier Experimental"))


def _same(a, b):
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def data_root(root=None, environ=None, frozen=None, bundle=None):
    """Atelier's data folder. ATELIER_DATA_DIR always wins.

    An experimental build installed in its own folder keeps its data there, as normal
    installs do. From a source checkout, or if it would land in normal Atelier's data
    folder, it uses its own per-user folder instead."""
    env = os.environ if environ is None else environ
    root = root or _ROOT
    if env.get("ATELIER_DATA_DIR"):
        return os.path.realpath(env["ATELIER_DATA_DIR"])
    if not is_experimental(env, bundle):
        return root
    frozen = getattr(sys, "frozen", False) if frozen is None else frozen
    if frozen and not _same(root, normal_data_root(env, frozen, root)):
        return root
    return experimental_home(env)


def default_port(environ=None, bundle=None):
    return EXPERIMENTAL_PORT if is_experimental(environ, bundle) else NORMAL_PORT


def window_title(environ=None, bundle=None):
    return "Atelier Experimental" if is_experimental(environ, bundle) else "Atelier"


def expiry(meta, now=None):
    """(expires_at, expired) for an experimental build; (None, False) without a build time."""
    built = _parse_built(meta.get("built")) if meta.get("channel") == EXPERIMENTAL else None
    if built is None:
        return None, False
    expires = built + datetime.timedelta(days=EXPIRY_DAYS)
    now = now or datetime.datetime.now(datetime.timezone.utc)
    return expires, now >= expires


def newest_experiment(releases, meta):
    """The newest GitHub pre-release of this build's experiment, or None.

    Only pre-releases tagged `experiment-<suffix>-<run>` with a higher run number count.
    Normal releases and other experiments are never offered to an experimental build."""
    suffix = meta.get("suffix")
    if meta.get("channel") != EXPERIMENTAL or not suffix:
        return None
    pattern = re.compile(re.escape(TAG_PREFIX + suffix) + r"-(\d{1,9})")
    best = None
    for release in releases if isinstance(releases, list) else []:
        if not isinstance(release, dict) or release.get("draft") or not release.get("prerelease"):
            continue
        match = pattern.fullmatch(str(release.get("tag_name", "")))
        if not match:
            continue
        run = int(match.group(1))
        if run > meta.get("run", 0) and (best is None or run > best[0]):
            best = (run, release)
    return best[1] if best else None


def free_project_name(folder, name, suffix):
    """`name`, or `name<suffix>`, `name<suffix> 2`, ... whichever is free in `folder`."""
    candidate, number = name, 1
    while os.path.lexists(os.path.join(folder, candidate)):
        number += 1
        candidate = name + suffix + ("" if number == 2 else f" {number - 1}")
    return candidate


def list_projects(folder):
    """Plain project folders directly inside `folder`."""
    try:
        entries = sorted(os.scandir(folder), key=lambda entry: entry.name.lower())
    except OSError:
        return []
    return [entry.name for entry in entries
            if not entry.name.startswith(".") and entry.is_dir(follow_symlinks=False)]


def copy_projects(source_root, target_root, names, suffix, ignore=None, check=None, after_copy=None):
    """Copy projects between Atelier's projects folders. Never moves or overwrites.

    Returns [{"name", "copied_as"}] or [{"name", "error"}] per project. `check(path)` may refuse
    a project (the caller passes storage.check_project_copy); `after_copy(path)` runs on each copy."""
    results = []
    os.makedirs(target_root, exist_ok=True)
    available = set(list_projects(source_root))
    for name in names:
        if name not in available:
            results.append({"name": name, "error": "Project not found."})
            continue
        source = os.path.join(source_root, name)
        # Stage beside the projects folder, not in it, so a running Atelier never lists a half copy.
        partial = os.path.join(os.path.dirname(os.path.abspath(target_root)), f".atelier-copying-{name}")
        try:
            if check:
                check(source)
            copied_as = free_project_name(target_root, name, suffix)
            target = os.path.join(target_root, copied_as)
            shutil.rmtree(partial, ignore_errors=True)
            shutil.copytree(source, partial, symlinks=True,
                            ignore=(lambda directory, entries: ignore(source, directory, entries)) if ignore else None)
            # The name appears only once every file is in place.
            os.rename(partial, target)
            if after_copy:
                after_copy(target)
            results.append({"name": name, "copied_as": copied_as})
        except Exception as error:  # noqa: BLE001 - reported per project
            shutil.rmtree(partial, ignore_errors=True)
            results.append({"name": name, "error": str(error) or error.__class__.__name__})
    return results
