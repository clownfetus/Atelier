# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import os, sys, glob, re, json, fnmatch, threading
from contextlib import contextmanager
from contextvars import ContextVar
from atelier import hostos as _hostos

ROOT        = (os.path.dirname(sys.executable) if getattr(sys, "frozen", False)
               else os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# Opt-in development/test isolation. Existing installs keep exactly the same layout.
# An experimental build gets its own data folder (atelier/channel.py, docs/EXPERIMENTAL_BUILDS.md).
from atelier import channel as _channel
DATA_ROOT = _channel.data_root(ROOT)
CONFIG_FILE = os.path.join(DATA_ROOT, "mr_config.json")

# Official Galacta archives can sit beside stock packages in legacy installs.
# Keep these exact stems in sync with AtelierNative's GameProvider.IsStockArchive.
MODLOADER_STEMS = frozenset({"!projectgalacta_9999999_p", "!pg_vfxlab-addon_9999999_p"})

_cfg_lock = threading.RLock()

def _load_config():
    with _cfg_lock:
        try:
            with open(CONFIG_FILE, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}

def _save_config(**updates):
    """Read-modify-write CONFIG_FILE under a lock; a value of None removes the key.

    Every config write goes through here. _auto_fetch_aes runs on a background thread, so two
    read-modify-write cycles overlapping would drop whichever landed first, and a crash mid-dump
    left an unparseable config that _load_config silently read back as {} -- i.e. as a fresh
    install. The temp file plus os.replace makes the swap atomic."""
    import tempfile, time
    with _cfg_lock:
        cfg = _load_config()
        for k, v in updates.items():
            if v is None: cfg.pop(k, None)
            else:         cfg[k] = v
        parent = os.path.dirname(os.path.abspath(CONFIG_FILE))
        os.makedirs(parent, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".mr_config-", suffix=".tmp", dir=parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(cfg, f, indent=2)
                f.flush()
            for attempt in range(5):
                try:
                    os.replace(tmp, CONFIG_FILE)
                    break
                except PermissionError as error:
                    if getattr(error, "winerror", None) not in (5, 32) or attempt == 4:
                        raise
                    time.sleep(0.02 * (2 ** attempt))
        finally:
            if os.path.exists(tmp):
                try: os.remove(tmp)
                except OSError: pass
        return cfg

def dir_glob(directory, pattern, recursive=False):
    """glob `pattern` inside `directory`, with the directory half escaped and the pattern left live.

    Nearly every path this app globs is user-controlled somewhere upstream: the game's Paks folder,
    the install root, a mod name. `[` and `]` are glob metacharacters AND legal in Windows
    filenames, so a Steam library at D:/[Steam]/... turns `glob(PAKS + "/*.utoc")` into a character
    class that matches nothing -- zero containers found, an empty asset browser, and no error
    anywhere saying so. Escaping only the directory keeps both halves meaning what they say."""
    return glob.glob(os.path.join(glob.escape(directory), pattern), recursive=recursive)

def has_pak_files(directory):
    """True when `directory` holds at least one vanilla pak container. THE answer to "is this a
    paks folder" -- Setup and the prereq check must never disagree about it again.

    They used to: Setup tested for a literal pakchunkCharacter-Windows.ucas while _prereq_issues()
    globbed pakchunk*.utoc, so on a bracketed path one said the folder was valid and the other said
    "No pak files found". scandir + fnmatchcase has no metacharacter surface at all, so the answer
    cannot depend on how the path happens to be spelled."""
    try:
        with os.scandir(directory) as it:
            return any(e.is_file() and fnmatch.fnmatchcase(e.name.lower(), "pakchunk*.utoc")
                       for e in it)
    except OSError:
        return False

_PAKS_SUFFIX = "/steamapps/common/MarvelRivals/MarvelGame/Marvel/Content/Paks"

def _steam_roots():
    """Steam install roots to search, most likely first. The Windows list is the historical one;
    on Linux the game runs under Proton but its files still live in a normal Steam library, so
    the same libraryfolders.vdf walk applies — only the roots differ."""
    if os.name == "nt":
        return [r"C:/Program Files (x86)/Steam", r"C:/Program Files/Steam"]
    home = os.path.expanduser("~")
    return [os.path.join(home, ".local/share/Steam"),
            os.path.join(home, ".steam/steam"),
            os.path.join(home, ".steam/root"),
            os.path.join(home, ".var/app/com.valvesoftware.Steam/.local/share/Steam"),  # flatpak
            os.path.join(home, "snap/steam/common/.local/share/Steam")]

def _build_paks_candidates():
    roots = _steam_roots()
    cands = [roots[0] + _PAKS_SUFFIX]
    for root in roots:
        try:
            vdf = os.path.join(root, "steamapps", "libraryfolders.vdf")
            for m in re.finditer(r'"path"\s*"([^"]+)"',
                                 open(vdf, encoding="utf-8", errors="ignore").read()):
                lib = m.group(1).replace("\\\\", "/").replace("\\", "/")
                cands.append(lib + _PAKS_SUFFIX)
        except Exception: pass
    return cands

def _detect_paks():
    cands = _build_paks_candidates()
    for c in cands:
        if has_pak_files(c): return c
    return cands[0]

def paks_suggestion():
    """Return the auto-detected valid paks path, or empty string if not found."""
    for c in _build_paks_candidates():
        if has_pak_files(c):
            return c
    return ""

def save_paks_config(paks_path):
    _save_config(paks=paks_path.replace("\\", "/"))

def save_setup_config(paks_path, aes_key, usmap_path=None):
    """Save paks path, AES key (without 0x prefix), and optionally USMAP path together.

    The key is recorded here but WRITTEN by set_aes_key() -- see its docstring for why there is
    exactly one writer for Tools/AES_KEY.txt."""
    updates = {"paks": paks_path.replace("\\", "/"), "aes_key": aes_key}
    if usmap_path is not None:
        updates["usmap"] = usmap_path.replace("\\", "/")
    _save_config(**updates)

def save_usmap_config(usmap_path):
    _save_config(usmap=usmap_path.replace("\\", "/"))

def get_usmap_check_context():
    cfg = _load_config()
    return (cfg.get("paks"), cfg.get("usmap"), cfg.get("usmap_checked_game"),
            cfg.get("usmap_retry_until", 0))


def save_usmap_check_result(ts, game, settings, usmap_path=None, *, retry_until=0):
    """Record a successful check and its optional restart pin together."""
    with _cfg_lock:
        if get_usmap_check_context()[:2] != settings:
            return False  # Setup was saved while the remote check was running.
        updates = {"usmap_checked_at": ts, "usmap_checked_game": game,
                   "usmap_retry_until": retry_until}
        if usmap_path:
            updates["usmap"] = usmap_path.replace("\\", "/")
        _save_config(**updates)
        return True


def get_usmap_checked_at():
    return _load_config().get("usmap_checked_at", 0)

def save_usmap_checked_at(ts):
    _save_config(usmap_checked_at=ts)

_cfg            = _load_config()
CONFIG_HAS_PAKS = bool(_cfg.get("paks"))
TOOLS = _cfg.get("tools") or os.path.join(DATA_ROOT, "Tools")
AES_KEY_FILE = os.path.join(TOOLS, "AES_KEY.txt")  # written ONLY by set_aes_key()

def _unblock_bundled_tools():
    """Strip the Mark-of-the-Web (:Zone.Identifier ADS) from bundled tools so .NET/Oodle will load
    them. Only inspects _MEIPASS, TOOLS, and top-level executables in ROOT — never walking user
    projects, _cache, or _webview directories."""
    if os.name != "nt":
        return
    try:
        seen = set()
        # Top-level binaries in ROOT (e.g. Atelier.exe) without recursing into user data.
        try:
            for entry in os.scandir(ROOT):
                if entry.is_file() and entry.name.lower().endswith((".exe", ".dll", ".pyd")):
                    try: os.remove(entry.path + ":Zone.Identifier")
                    except OSError: pass
        except OSError:
            pass
        for base in (getattr(sys, "_MEIPASS", None), TOOLS):
            if not base or not os.path.isdir(base):
                continue
            key = os.path.normcase(os.path.realpath(base))
            if key in seen:
                continue
            seen.add(key)
            for root, _dirs, files in os.walk(base):
                for f in files:
                    if f.lower().endswith((".exe", ".dll", ".pyd")):
                        try:
                            os.remove(os.path.join(root, f) + ":Zone.Identifier")
                        except OSError:
                            pass  # no ADS on this file — fine
    except Exception:
        pass

if getattr(sys, "frozen", False):
    _unblock_bundled_tools()   # BEFORE MR_TOOLS / io_lib so the Oodle & .NET DLLs load un-tainted

PAKS  = (_cfg.get("paks") or _detect_paks()).replace("\\", "/")
os.environ["MR_TOOLS"] = TOOLS  # must be set before io_lib is imported anywhere


def _auto_fetch_aes():
    """Best-effort background fetch of the current MR AES key from the community depot, so a key
    rotation is handled without a config edit or app rebuild. Goes through set_aes_key(), so the
    fetched key reaches Tools/AES_KEY.txt (read by UAssetTool), io_lib and the saved config in one
    step -- a rotation used to reach only the file, and the stale saved key then clobbered it on
    the next launch. The key has been stable since launch; this is a safety net. Never blocks startup."""
    try:
        import urllib.request, json as _json
        req = urllib.request.Request(
            "https://raw.githubusercontent.com/SpaceDepot/rivals-depot/refs/heads/main/AES.json",
            headers={"User-Agent": "Atelier/1.0"})
        with urllib.request.urlopen(req, timeout=10) as r:
            data = _json.loads(r.read().decode("utf-8", "replace"))
        # Only mainKey is read. Per-container keys published alongside it (enc_guid -> key) are a
        # separate piece of work — see docs/PHASES.md #2.
        if set_aes_key(str(data.get("mainKey", "")).strip()):
            print("  [aes] key rotated — updated from the depot, re-indexing", file=sys.stderr)
    except Exception:
        pass


def get_aes_key():
    """Current AES key (no 0x prefix), for passing to retoc via -a so a key rotation needs no
    rebuild. Returns "" if AES_KEY.txt is missing — callers are only reachable once
    _prereq_issues() has confirmed the file exists."""
    try:
        with open(AES_KEY_FILE, encoding="utf-8") as f:
            k = f.read().strip()
        return k[2:] if k[:2].lower() == "0x" else k
    except Exception:
        return ""


def retoc_env():
    """Pass the current container read key privately to the source-built shader tool."""
    env = os.environ.copy()
    key = get_aes_key()
    if key:
        env["ATELIER_RETOC_AES_KEY"] = key
    else:
        env.pop("ATELIER_RETOC_AES_KEY", None)
    return env


def normalize_aes_key(key):
    """A 64-hex-char key without the 0x prefix. Raises ValueError on anything else."""
    key = (key or "").strip()
    if key[:2].lower() == "0x":
        key = key[2:]
    if len(key) != 64 or any(c not in "0123456789abcdefABCDEF" for c in key):
        raise ValueError("AES key must be 64 hexadecimal characters (an optional 0x prefix is fine)")
    return key


def invalidate_asset_evidence():
    """Retire stock facts and pending material reviews without warming the readers."""
    for name in ("atelier.asset_evidence", "atelier.handlers.material_pairing", "atelier.handlers.hair_layers"):
        invalidate = getattr(sys.modules.get(name), "invalidate", None)
        if invalidate is not None:
            invalidate()


def invalidate_index():
    """Drop the in-memory asset index so the next browse rebuilds it.

    The DISK cache needs no explicit purge: index._utoc_key() now folds in a fingerprint of the
    AES key, so a cache built under a different key can never be served back. That is the whole
    reason entering the correct key in Setup used to do nothing — the rebuild was forced, then
    immediately satisfied from a disk cache whose key covered only the .utoc files."""
    idx = sys.modules.get("atelier.index")
    if idx is not None:
        idx._INDEX = None
    invalidate_asset_evidence()


def set_aes_key(key, persist=True):
    """THE writer for Tools/AES_KEY.txt. Returns True if the key actually changed.

    There used to be three: the startup write from config, the background depot fetch, and Setup's
    save handler — none of them agreeing on who won. A stale saved key overwrote a freshly fetched
    one on every launch, and a fetch landing after io_lib's import left io_lib and UAssetTool
    (which reads the file) decrypting with DIFFERENT keys inside one session. Routing every write
    through here keeps the file, io_lib.AES_KEY, the saved config and the asset index consistent by
    construction. persist=False records nothing in the config — used for the startup write, where
    the config IS the source.

    Raises ValueError if the key isn't 64 hex chars, so a typo in Setup is reported as a typo
    instead of being written out and resurfacing later as an empty asset browser."""
    key     = normalize_aes_key(key)
    changed = get_aes_key().lower() != key.lower()
    os.makedirs(TOOLS, exist_ok=True)
    with open(AES_KEY_FILE, "w", encoding="utf-8") as f:
        f.write(key)
    if persist:
        _save_config(aes_key=key)
    # io_lib reads the file exactly once, at import. Without this assignment an in-session key
    # change reaches UAssetTool but not our own pak reader.
    try:
        import io_lib
        io_lib.AES_KEY = bytes.fromhex(key)
    except Exception:
        pass
    if changed:
        invalidate_index()
    return changed


# Startup, in a defined order. The saved key goes in FIRST and synchronously, so io_lib (imported
# right after this module) and UAssetTool agree from the very first pak read. The depot fetch is
# started after: it is the only source that knows about a rotation, and because set_aes_key()
# persists it, what it finds survives the next launch instead of being clobbered by the old key.
_aes_key_cfg = _cfg.get("aes_key", "").strip()
if _aes_key_cfg:
    try:
        set_aes_key(_aes_key_cfg, persist=False)
    except Exception:
        pass   # an unusable saved key surfaces through _prereq_issues(), not as an import crash

if getattr(sys, "frozen", False):
    threading.Thread(target=_auto_fetch_aes, daemon=True).start()

def _usmap_build(p):
    """Build number from a usmap filename (5.3.2-3684529+++… → 3684529), or -1 if it has none."""
    m = re.search(r"-(\d{6,})", os.path.basename(p))
    return int(m.group(1)) if m else -1

def _pak_build(p):
    name = os.path.basename(os.fspath(p).replace("\\", "/"))
    m = re.fullmatch(r"(?:Patch_|pakchunk.*)-Windows_\d+\.\d+\.(\d+)(?:_P)?\.utoc", name, re.I)
    return int(m.group(1)) if m else -1

def _game_build():
    return max((_pak_build(p) for p in dir_glob(PAKS, "*.utoc") if os.path.isfile(p)), default=-1)

_STOCK_USMAP_CONTAINERS = re.compile(
    r"(?:global|pakchunk[A-Za-z0-9_.-]*|Patch_-Windows_\d+(?:\.\d+){0,2}_P)\.utoc", re.I
)


def usmap_game_fingerprint():
    """Identify a mounted stock revision even when its UTOCs omit build numbers.

    Hash only top-level stock filenames and stat metadata, not game file contents.
    Keep this independent of the asset index, installed mods and the AES key.
    """
    from hashlib import sha256

    signature = []
    try:
        mount = os.path.normcase(os.path.realpath(PAKS))
        with os.scandir(PAKS) as entries:
            for entry in entries:
                if _STOCK_USMAP_CONTAINERS.fullmatch(entry.name) and entry.is_file(follow_symlinks=False):
                    st = entry.stat(follow_symlinks=False)
                    signature.append((entry.name.lower(), st.st_size, st.st_mtime_ns))
    except OSError:
        return None  # No trustworthy fingerprint while the mount is unavailable.
    if signature:
        return sha256(json.dumps([mount, sorted(signature)]).encode("utf-8")).hexdigest()
    return None


def _stale_usmap_builds():
    mapping, game = _usmap_build(USMAP), _game_build()
    return (mapping, game) if 0 <= mapping < game else None

# Mappings are NEVER bundled with the installer — they are game-derived data and shipping them is a
# copyright risk. Tools/Mappings is therefore empty on a fresh install and every .usmap in it got
# there remotely: Setup pulls the newest from GitHub (routes.api_download_usmap) and the 3-day
# check keeps it current, also checking immediately after stock containers change.
#
# That is also why the configured path can simply win here. The pin only ever goes stale if some
# NEWER usmap appears that the downloader didn't place — which used to happen when the installer
# shipped its own copies, and meant a pinned path shadowed them forever. With nothing bundled,
# there is no such source, so no ranking against the pin is needed.
_usmap_cfg = _cfg.get("usmap", "").strip()
if _usmap_cfg and os.path.exists(_usmap_cfg):
    USMAP = _usmap_cfg
else:
    # Fallback when the pin is unset or dangling. Rank by build number, never by filename —
    # alphabetical sort picks the older build, and parsing a fresh season with old mappings makes
    # UAssetTool fail to deserialize PostProcessSettings and base64-dump the PPV (slow + unusable).
    _usmaps = [u for u in dir_glob(os.path.join(TOOLS, "Mappings"), "*.usmap")
               if "_latest" not in os.path.basename(u).lower()]
    # "" is the correct answer for a fresh install: _prereq_issues() turns it into the Setup
    # error that drives the user to the download button.
    USMAP = max(_usmaps, key=_usmap_build) if _usmaps else ""
from atelier.hostos import CNW  # noqa: E402  (re-exported: many modules import it from config)

ASSETS           = os.path.join(DATA_ROOT, "assets")
IMPORT_ROOT      = os.path.join(ASSETS, "imported")
PROJECTS_ROOT    = os.path.join(ASSETS, "projects")
ASSETS_MODS      = os.path.join(ASSETS, "exported")
_CACHE           = os.path.join(DATA_ROOT, "_cache")
WORK_IMPORT_ROOT = os.path.join(_CACHE, "import")


def asset_cache_revision():
    """Identify the game and mapping used to decode assets, even after in-place updates."""
    from hashlib import sha256

    try:
        info = os.stat(USMAP or "")
        mapping = (os.path.normcase(os.path.realpath(USMAP)), info.st_size, info.st_mtime_ns)
    except OSError:
        mapping = None
    game = usmap_game_fingerprint()
    if not game and not mapping:
        return None
    revision = json.dumps([game, mapping]).encode("utf-8")
    return sha256(revision).hexdigest()[:16]


def _viewport_cache_dir():
    """Keep original materials, slot names and texture previews with their startup game and mapping."""
    return os.path.join(_CACHE, "3dview", asset_cache_revision() or "unconfigured")


CACHE_3DVIEW = _viewport_cache_dir()
GUI_DIR     = os.path.join(getattr(sys, "_MEIPASS", ROOT), "gui")
# Bundled data, NOT user data: frozen it lands in _internal/ alongside gui/, not next to the exe.
# Reading it as ROOT/version silently failed in every packaged build, so the update check bailed
# out early and no user was ever offered an in-app update.
VERSION_FILE = os.path.join(getattr(sys, "_MEIPASS", ROOT), "version")

_active_project = _cfg.get("active_project", "")
_operation_root = ContextVar("atelier_project_root", default=None)


def _path_comparison_key(path):
    """Compare resolved Windows paths with or without an extended-length prefix.

    During directory creation realpath() can preserve the prefix on only one operand.
    Normalize the drive/UNC spelling for containment checks, never for file I/O.
    Other device namespaces are deliberately not treated as ordinary paths.
    """
    path = os.path.normcase(path)
    if os.path.sep == "\\":
        if path.startswith("\\\\?\\unc\\"):
            return "\\\\" + path[8:]
        if re.match(r"^\\\\\?\\[a-z]:\\", path):
            return path[4:]
    return path


def project_dir(name, root=None, must_exist=False):
    """A plain project name directly inside the project root, never an alias outside it."""
    if (not isinstance(name, str) or not name or name in (".", "..")
            or name != name.strip() or name.endswith(".")
            or any(ord(c) < 32 or c in '/\\:*?"<>|' for c in name)
            or re.fullmatch(r"(?i:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?", name)):
        raise ValueError("invalid project name")
    root = os.path.realpath(root or PROJECTS_ROOT)
    path = os.path.join(root, name)
    if _path_comparison_key(os.path.dirname(os.path.realpath(path))) != _path_comparison_key(root):
        raise ValueError("project must be inside the projects folder")
    if must_exist and not os.path.isdir(path):
        raise ValueError("project not found")
    return path


def validate_game_rel(game_rel):
    if not isinstance(game_rel, str):
        raise ValueError("invalid asset path")
    parts = game_rel.replace("\\", "/").split("/")
    if any(not p or p in (".", "..") or p.endswith((" ", "."))
           or any(ord(c) < 32 or c in ':*?"<>|' for c in p) for p in parts):
        raise ValueError("invalid asset path")
    return parts


@contextmanager
def project_context(root):
    """Pin a request/worker to the project it started with, independent of UI navigation."""
    token = _operation_root.set(os.path.realpath(root))
    try:
        yield
    finally:
        _operation_root.reset(token)

def get_import_root():
    global _active_project
    if _operation_root.get() is not None:
        return _operation_root.get()
    if _active_project:
        return project_dir(_active_project)
    return IMPORT_ROOT

def project_base(game_rel, root=None):
    """Unique on-disk stem (no extension) for a project asset. Mirrors the game_rel's folder path as
    subfolders so two assets that share a basename (e.g. same-named materials under different skins)
    never collide — the old flat basename layout silently overwrote them. Legacy flat files are still
    read via project_base_legacy() for back-compat."""
    parts = validate_game_rel(game_rel)
    if parts[0].lower() == '.atelier-trash':
        raise ValueError('Project bookkeeping cannot be used as a game asset.')
    root = os.path.realpath(root or get_import_root())
    path = os.path.join(root, *parts)
    root_key = _path_comparison_key(root)
    if os.path.commonpath([root_key, _path_comparison_key(os.path.realpath(path))]) != root_key:
        raise ValueError("asset must be inside the project folder")
    return path

def project_base_legacy(game_rel, root=None):
    """Return a usable flat fallback, or the exact stem if the flat name has another owner.

    Added packages can live at the root in their own right. Their source marker
    takes precedence over the disposable extraction cache, as in tray discovery.
    """
    parts = validate_game_rel(game_rel)
    flat = project_base(parts[-1], root)
    if len(parts) > 1:
        from atelier import asset_cache
        owner = asset_cache.by_name(parts[-1])
        if (owner and owner.casefold() != '/'.join(parts).casefold()) or os.path.isfile(flat + '.asset.json'):
            return project_base(game_rel, root)
    return flat

def project_game_rel(path, root=None):
    """Reverse of project_base: a project file path -> its game_rel (relative subfolder path, no ext)."""
    rel = os.path.relpath(path, root or get_import_root()).replace("\\", "/")
    return rel.rsplit(".", 1)[0] if "." in os.path.basename(rel) else rel

def get_active_project():
    global _active_project
    return _active_project

def set_active_project(name):
    global _active_project
    if name:
        project_dir(name)
    _save_config(active_project=name or None)
    _active_project = name

def get_mods_folder():
    """The folder mods are installed into when 'Copy to %s/' is on (the game's ~mods dir, which can
    be named anything). Empty string when unset — copy-on-install is gated on this being configured.
    Read fresh from disk each call so edits in Settings take effect without a restart."""
    value = _load_config().get("mods_folder")
    return value.replace("\\", "/") if isinstance(value, str) and "\x00" not in value else ""

def save_mods_folder(path):
    _save_config(mods_folder=path.replace("\\", "/") if path else None)

def get_blender_path():
    """User-configured blender.exe path from Settings, empty string when unset (falls back to
    ATELIER_BLENDER / auto-detection — see atelier.handlers.meshedit.find_blender).
    Read fresh from disk each call so edits in Settings take effect without a restart."""
    return (_load_config().get("blender_path", "") or "").replace("\\", "/")

def save_blender_path(path):
    _save_config(blender_path=path.replace("\\", "/") if path else None)

def get_image_editor():
    """The program textures open in from the right-click menu, set in Settings. Empty string when
    unset: textures then open in the desktop's default image app. Read fresh from disk each call so
    edits in Settings take effect without a restart."""
    return (_load_config().get("image_editor", "") or "").replace("\\", "/")

def save_image_editor(path):
    _save_config(image_editor=path.replace("\\", "/") if path else None)

def _prereq_issues(need_tool=True):
    issues = []
    if not has_pak_files(PAKS):
        issues.append(("error", f"No pak files found at: {PAKS}"))
    if not os.path.exists(AES_KEY_FILE):
        issues.append(("error", f"AES_KEY.txt not found at: {AES_KEY_FILE}"))
    tool = os.path.join(TOOLS, "UAssetTool.exe")
    if need_tool and not (os.path.isfile(tool) or _hostos.native_tool(tool)):
        expected = tool if _hostos.IS_WINDOWS else f"{tool[:-4]} (native) or {tool} (Wine)"
        issues.append(("error", f"UAssetTool not found at: {expected}"))
    if need_tool:
        level, msg = _hostos.tools_ready()
        if level != "ok":
            issues.append((level, msg))
    if need_tool and not USMAP:
        issues.append(("error", f"No .usmap mapping file found in: {os.path.join(TOOLS, 'Mappings')}"))
    builds = _stale_usmap_builds()
    if builds:
        mapping, game = builds
        issues.append(("warning", f"The mapping file is for game build {mapping}, but the game is build {game}. "
                       "Colour edits can't be saved until a newer mapping is downloaded. "
                       "Restart Atelier after the download to use it."))
    if not os.path.exists(os.path.join(TOOLS, "MarvelRivalsCharacterIDs.md")):
        issues.append(("warning", "MarvelRivalsCharacterIDs.md not found — character names will show as IDs"))
    return issues

def check_prereqs(need_tool=True):
    errors = [msg for level, msg in _prereq_issues(need_tool) if level == "error"]
    if errors:
        raise RuntimeError("\n".join(errors))

def _nonempty_install_files(folder):
    try:
        with os.scandir(folder) as entries:
            return {entry.name.casefold() for entry in entries
                    if entry.is_file() and entry.stat().st_size}
    except OSError:
        return set()


def _galacta_install_issues(paks):
    """Check the documented install layout without opening packages or plugins."""
    if not paks:
        return []
    paks = os.path.realpath(paks)
    files = _nonempty_install_files(paks)
    if not any(name.endswith((".pak", ".utoc")) for name in files):
        return []

    # Check a complete bundle in one folder, not a union of partial bundles.
    # The Companion App supports a custom Mods folder; keep the old Paks
    # location as a detection fallback, not as an installation recommendation.
    configured = get_mods_folder()
    candidates = [paks]
    if configured:
        candidates.append(os.path.realpath(configured))
    for parent in (paks, os.path.dirname(paks), os.path.dirname(os.path.dirname(paks))):
        try:
            with os.scandir(parent) as children:
                candidates.extend(child.path for child in children
                                  if child.name.casefold() in {"mods", "~mods"}
                                  and child.is_dir())
        except OSError:
            pass

    def complete_bundle(names):
        return any(re.fullmatch(r"!?projectgalacta(?:_\d+)?_p\.pak", name)
                   and all(name[:-4] + ext in names for ext in (".ucas", ".utoc"))
                   for name in names)

    paks_key = os.path.normcase(paks)
    issues = []
    if not complete_bundle(files) and not any(
        complete_bundle(_nonempty_install_files(folder))
        for folder in dict.fromkeys(map(os.path.realpath, candidates))
        if os.path.normcase(folder) != paks_key
    ):
        issues.append(("warning", "Project Galacta is missing or incomplete in the Mods folder "
                       "(the configured Mods folder and legacy Paks location were also checked). "
                       "Skin Swapper and Skin VFX need it in game."))

    win64 = os.path.join(os.path.dirname(os.path.dirname(paks)), "Binaries", "Win64")
    binaries = _nonempty_install_files(win64)
    plugins = _nonempty_install_files(os.path.join(win64, "plugins"))
    if not _hostos.IS_WINDOWS:
        plugins |= _nonempty_install_files(os.path.join(win64, "Plugins"))
    if "dsound.dll" not in binaries or "marvelrivalsutocsignaturebypass.asi" not in plugins | binaries:
        issues.append(("warning", "The standard UTOC bypass files were not detected in the game folder. "
                       "Check the setup before using Project Galacta in game."))
    return issues


def get_prereq_status():
    issues = _prereq_issues(need_tool=True) + _galacta_install_issues(PAKS)
    # Containers that failed to read are reported here too. Never force a build — if the index
    # has not been built yet this is simply empty, and the browse path reports it instead.
    try:
        import atelier.index as _idx
        for f in _idx.index_warnings():
            issues.append(("warning",
                           f"Pak container {f['container']} could not be read ({f['error']}). "
                           f"Assets inside it are missing from the browser — usually a wrong or "
                           f"stale AES key."))
    except Exception:
        pass
    return {
        "ok":     not any(level == "error" for level, _ in issues),
        "issues": [{"level": level, "message": msg} for level, msg in issues],
    }
