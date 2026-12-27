import os, re, sys, json, hashlib, threading
from functools import cache
from atelier.config import PAKS, _CACHE, dir_glob  # sets MR_TOOLS env var before io_lib reads it
import io_lib

_INDEX      = None
_INDEX_LOCK = threading.Lock()  # serialises ensure_index builds across request threads
_PROGRESS = {"stage": "idle", "current": 0, "total": 0}
_PROGRESS_LOCK = threading.Lock()


def index_progress():
    with _PROGRESS_LOCK:
        return dict(_PROGRESS)


def _progress(stage, current=0, total=0):
    with _PROGRESS_LOCK:
        _PROGRESS.update(stage=stage, current=current, total=total)

_FAILED     = []    # [{container, error}] from the most recent build — see index_warnings()
_OPT_MIPS   = set() # virtual paths (lower, no ext) with a .uptnl available — see has_optional_mip
_CACHE_FILE = os.path.join(_CACHE, "cli_index_cache.json")
_CACHE_VER  = "v14"  # bump to invalidate cached indexes (v14: optional top mips are recorded)

# Content mount prefixes we care about.  All pak formats (base and patch) embed raw utoc paths
# like ../../../Marvel/Content/Marvel/... or ../../../Marvel/Content/Marvel_LQ/... — the leading
# junk varies but Marvel/Content/Marvel[_LQ]/ is the stable anchor.  Using find() below handles
# any arbitrary prefix before that anchor without needing to enumerate all variants.
_CONTENT_PREFIXES = (
    "Marvel/Content/Marvel/",
    "Marvel/Content/Marvel_LQ/",
)
_JUNK_RE = re.compile(r"^(?:\.\./)+")

# Marvel_LQ is a SECOND content mount holding low-quality twins of Marvel/ assets, and the two
# share subpaths exactly (UI/Textures/X exists in both). Flattening both to the browse root made
# them one virtual path, and the dedup below then kept the HQ one and dropped the LQ one — so an
# LQ asset was unreachable whenever its HQ twin existed, which is every one of them. That is
# fawnls' missing "Marvel_LQ" node (2026-08-22), and it is the same collision the MarvelGAS plugin
# mount hit; the fix is the same fix — give it its own synthetic root and keep the full mount as
# the reconstruction prefix.
_LQ_PREFIX = "Marvel/Content/Marvel_LQ/"
_LQ_ROOT   = "Marvel_LQ"

def plugin_root(mount):
    """'Marvel/Plugins/MarvelGAS/Content/' -> 'Plugins/MarvelGAS'; '' for any non-plugin mount.

    A plugin mounts at its OWN root in the engine, so its content must not be flattened into the
    main tree the way Engine/Content is. MarvelGAS ships 'UI/Common/Textures/AbilityIcon' and so
    does Marvel/Content/Marvel — as bare subpaths the two are the same virtual path, so the dedup
    in ensure_index() silently kept whichever container it read last, and the loser's assets were
    simply absent. That is how the team-up ability icons ended up unreachable (wendall555,
    shafsta) and why the ones that did show up answered to a different path than FModel's."""
    parts = mount.strip("/").split("/")
    if len(parts) >= 3 and parts[-1].lower() == "content" and parts[-3].lower() == "plugins":
        return "Plugins/" + parts[-2]
    return ""

def virtual_root(mount):
    """The synthetic browse root this mount's content is filed under, '' when it mounts at the root.

    Two mounts get one: a plugin ('Plugins/<Name>', see plugin_root) and Marvel_LQ. Both name the
    MOUNT rather than a folder inside it, so mount_join has to take them back off before joining —
    nothing may concatenate a virtual path onto a prefix by hand."""
    if mount == _LQ_PREFIX:
        return _LQ_ROOT
    return plugin_root(mount)


def is_lq(game_rel):
    """True for a virtual path under the Marvel_LQ mount."""
    gr = (game_rel or "").replace("\\", "/")
    return gr.lower() == _LQ_ROOT.lower() or gr.lower().startswith(_LQ_ROOT.lower() + "/")


def lq_counterpart(game_rel):
    """The Marvel_LQ twin of an HQ virtual path (or the HQ twin of an LQ one). Pure string work —
    it says nothing about whether that asset exists; ask the index for that."""
    gr = (game_rel or "").replace("\\", "/")
    if is_lq(gr):
        return gr[len(_LQ_ROOT) + 1:]
    return _LQ_ROOT + "/" + gr if gr else gr


def split_plugin_root(game_rel):
    """('Plugins/MarvelGAS', 'UI/...') for a plugin virtual path, else ('', game_rel)."""
    gr = (game_rel or "").replace("\\", "/")
    parts = gr.split("/")
    if len(parts) >= 3 and parts[0].lower() == "plugins":
        return "/".join(parts[:2]), "/".join(parts[2:])
    return "", gr

def mount_join(mount, game_rel):
    """mount + virtual path -> the real content-mount path, undoing plugin_root()'s synthetic root.

    Plain concatenation is wrong for plugins: the synthetic root ('Plugins/MarvelGAS') names the
    mount, it is not a folder inside it, so joining it blindly produces
    'Marvel/Plugins/MarvelGAS/Content/Plugins/MarvelGAS/UI/...' — a path that exists nowhere, and a
    mod staged there overrides nothing (the same trap text.py's full_pak_path already documents)."""
    root = virtual_root(mount)
    gr = (game_rel or "").replace("\\", "/")
    if root and gr.lower().startswith(root.lower() + "/"):
        gr = gr[len(root) + 1:]
    return mount.rstrip("/") + "/" + gr

def _virtual_path(raw):
    """Find the content-mount anchor anywhere in the raw path; return (virtual_rel_path, content_prefix) or (None, None).
    Using find() instead of startswith-after-strip handles any leading junk (../../, ent/, etc.).

    Marvel[_LQ] game content mounts at the browse ROOT (Characters/..., Textures/...). ANY other mount
    (Engine/Content/EngineSky/T_Sky_Stars, Engine/Content/MapTemplates/..., etc.) is indexed too — its
    subpath after '/Content/' becomes the virtual path (MapTemplates/Sky/T_Sky_Stars) and its mount
    ('Engine/Content/') is the reconstruction prefix, so pfx+virtual still rebuilds the real pak path
    and the top folder shows up as a browsable/searchable section.

    Marvel_LQ and PLUGIN mounts (Marvel/Plugins/<Name>/Content/) are the exceptions: they get a
    virtual root of their own ('Marvel_LQ', 'Plugins/<Name>' — see virtual_root()) and keep their
    FULL mount as the prefix so the path can be rebuilt. mount_join() is the inverse; nothing may
    concatenate the two by hand."""
    clean = raw.replace("\\", "/")
    cl = clean.lower()
    for pfx in _CONTENT_PREFIXES:
        idx = cl.find(pfx.lower())
        if idx >= 0:
            sub = clean[idx + len(pfx):]
            return ((_LQ_ROOT + "/" + sub) if pfx == _LQ_PREFIX else sub), pfx
    ci = cl.find("/content/")
    if ci >= 0:
        # The FULL mount, not just its last folder: 'MarvelGAS/Content/' loses the 'Marvel/Plugins/'
        # it lives under, and every path rebuilt from it points nowhere.
        mount = _JUNK_RE.sub("", clean[:ci].lstrip("/")) + "/Content/"
        sub   = clean[ci + len("/content/"):]         # subpath after /Content/
        root  = plugin_root(mount)
        return ((root + "/" + sub) if root else sub), mount
    return None, None

# Containers a mod loader drops into Paks. They are not game content: indexing them would let a
# loader's own assets shadow vanilla paths, and every loader update would invalidate the cache.
_MODLOADER_STEMS = {"!projectgalacta_9999999_p"}

def _index_utocs():
    # Ascending ASCII/Unicode order (case-insensitive): '-' (45) before '_' (95), so base paks
    # (pakchunkFoo-Windows) sort before patch paks (Patch_-Windows_YYYYMMDD_P), and patch paks
    # sort chronologically.  Later entries override earlier ones for the same virtual path.
    # dir_glob, not glob: PAKS is user-supplied and a library under D:/[Steam]/... would otherwise
    # match zero containers and index nothing, silently.
    utocs = dir_glob(PAKS, "*.utoc")
    utocs = [f for f in utocs
             if os.path.splitext(os.path.basename(f))[0].lower() not in _MODLOADER_STEMS]
    # Process all base containers strictly before any _P.utoc patch containers so patches always win.
    return sorted(utocs, key=lambda p: (os.path.basename(p).lower().endswith("_p.utoc"), os.path.basename(p).lower()))


@cache
def _windows_basic_info():
    import ctypes
    import msvcrt
    from ctypes import wintypes

    class FileBasicInfo(ctypes.Structure):
        _fields_ = [('created', ctypes.c_int64), ('accessed', ctypes.c_int64),
                    ('written', ctypes.c_int64), ('changed', ctypes.c_int64),
                    ('attributes', wintypes.DWORD)]

    read = ctypes.WinDLL('kernel32').GetFileInformationByHandleEx
    read.argtypes = (wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD)
    read.restype = wintypes.BOOL

    def identity(path):
        # On Windows st_ctime has historically meant creation time. Ask
        # for ChangeTime on the same handle as the file ID instead.
        info = FileBasicInfo()
        # A raw descriptor avoids the stream's extra stat on every stock
        # file. Still open for reading and query both identities on it.
        fd = os.open(path, os.O_RDONLY | os.O_BINARY | os.O_NOINHERIT)
        try:
            stat = os.fstat(fd)
            handle = msvcrt.get_osfhandle(fd)
            if read(handle, 0, ctypes.byref(info), ctypes.sizeof(info)) and info.changed and stat.st_ino:
                return stat.st_dev, stat.st_ino, info.changed
        finally:
            os.close(fd)
        return None

    return identity


def file_stamp(path, stat):
    """Portable public stamp plus a machine-local identity for reuse decisions."""
    if os.name == 'nt':
        identity = _windows_basic_info()(path)
    else:
        identity = (stat.st_dev, stat.st_ino, stat.st_ctime_ns) if stat.st_ino else None
    return stat.st_size, stat.st_mtime_ns, identity


def stock_signature():
    """Ordered index inputs plus every sibling the native stock provider can read.

    Only on demand. A new importer or an updated UCAS partition can invalidate
    ownership even when the directory cache and selected texture are unchanged.
    """
    ordered = tuple(_index_utocs())
    files = []
    with os.scandir(PAKS) as entries:
        for entry in entries:
            stem, ext = os.path.splitext(entry.name.lower())
            if (ext not in ('.utoc', '.ucas', '.pak') or stem in _MODLOADER_STEMS
                    or not entry.is_file()):
                continue
            files.append((entry.name, *file_stamp(entry.path, entry.stat())))
    return ordered, tuple(sorted(files))


def _aes_fingerprint():
    """Identifies the key an index was built under, without writing the key itself into the cache.
    Read live from io_lib (not captured at import) because config.set_aes_key rewrites it in place."""
    return hashlib.sha256(io_lib.AES_KEY or b"").hexdigest()[:16]

def _utoc_key():
    """Cache identity for a built index: the containers it was built FROM and the key it was built
    WITH.  The key half is the whole point — an index built with a wrong AES key is empty or
    partial, and without it that empty index was served back forever because the paks themselves
    never changed.  Correcting the key in Setup therefore did nothing and only a reinstall (which
    wipes _cache wholesale) appeared to help."""
    parts = [_CACHE_VER, "aes:" + _aes_fingerprint()]
    for f in _index_utocs():
        s = os.stat(f)
        parts.append(f"{os.path.basename(f)}:{s.st_size}:{int(s.st_mtime)}")
    return "|".join(parts)

_LOOKUP = None          # virt_lower -> (virt, container, pfx), rebuilt when _INDEX is replaced
_LOOKUP_FOR = None
_LOOKUP_LOCK = threading.Lock()


def index_lookup():
    """The index keyed by lower-cased virtual path.

    ensure_index() returns a ~550k-entry LIST, and the per-asset resolvers scan it linearly. One
    scan per asset was tolerable; the patch-layout work needs several per asset, and a bulk import
    is hundreds of assets — that product is what turns a quadratic into a stall. Built once per
    index and handed out thereafter.
    """
    global _LOOKUP, _LOOKUP_FOR
    # Warm-up and the first real request often arrive together. Ownership
    # checks use the identity of this dict to detect a replaced installation.
    with _LOOKUP_LOCK:
        for _ in range(2):
            idx = ensure_index()
            if _LOOKUP is not None and _LOOKUP_FOR is idx:
                lookup = _LOOKUP
            else:
                lookup = {vp.lower(): (vp, cont, pfx) for vp, cont, pfx in idx}   # later entries win
            # Compare with the list that supplied the paths, including on a
            # cache hit. A refresh may complete just after the first read.
            if ensure_index() is idx:
                _LOOKUP, _LOOKUP_FOR = lookup, idx
                return lookup
            del lookup  # a refresh won during the scan
    raise ValueError("The installed index changed during lookup. Try again.")


_VIEW = None            # (sorted lower keys, sorted entries, basename map), per index
_VIEW_FOR = None
_VIEW_LOCK = threading.Lock()
_CHILDREN = {}          # prefix_lower -> (folders, files), cleared with _VIEW


def _view():
    """Sorted + basename views of the index, built once per index.

    The browser, skin lookups and material/texture name resolution all used to walk the whole
    ~567k-entry list per call (0.13-0.38s each, measured 2026-10-20, many calls per Model Studio
    open). Sorting once lets a prefix query bisect straight to its subtree, and the basename map
    answers "which assets are called T_X" without a scan."""
    global _VIEW, _VIEW_FOR
    # Publish only a view of the currently installed index. A warm worker
    # may have started before a refresh while waiting for this lock.
    with _VIEW_LOCK:
        for _ in range(2):
            idx = ensure_index()
            if _VIEW is not None and _VIEW_FOR is idx:
                return _VIEW
            entries = sorted(((vp.lower(), vp, cont, pfx) for vp, cont, pfx in idx), key=lambda e: e[0])
            keys = [e[0] for e in entries]
            names = {}
            for low, vp, _cont, _pfx in entries:
                if low.endswith(".uasset"):
                    names.setdefault(low[low.rfind("/") + 1:-7], []).append(vp[:-7])
            if ensure_index() is idx:
                _CHILDREN.clear()
                _VIEW, _VIEW_FOR = (keys, entries, names), idx
                return _VIEW
    raise ValueError("The installed index changed while building views. Try again.")


def prefix_entries(prefix):
    """[(virt, container, mount)] whose virtual path starts with `prefix` (case-insensitive),
    in sorted order. An empty prefix returns the whole index."""
    import bisect
    keys, entries, _names = _view()
    p = (prefix or "").replace("\\", "/").lower()
    if not p:
        return [e[1:] for e in entries]
    lo = bisect.bisect_left(keys, p)
    hi = bisect.bisect_left(keys, p + "￿", lo)
    return [e[1:] for e in entries[lo:hi]]


def by_basename(name):
    """game_rels (no extension) of every asset whose basename is `name` (case-insensitive)."""
    n = (name or "").lower()
    if n.endswith(".uasset"):
        n = n[:-7]
    return list(_view()[2].get(n, ()))


def children(rel_path):
    """({lower: name} folders, {lower: name} .uasset basenames sans ext) directly under rel_path.

    Memoised per index: the browser asks for the same levels over and over (the root alone took
    ~0.4s per visit) and the answer cannot change until the paks do."""
    rel = (rel_path or "").strip("/")
    pfx = (rel.lower() + "/") if rel else ""
    for _ in range(2):
        view = _view()
        with _VIEW_LOCK:
            if view is not _VIEW or _VIEW_FOR is not ensure_index():
                continue
            hit = _CHILDREN.get(pfx)
            if hit is not None:
                return hit
        folders, files = {}, {}
        n = len(pfx)
        for virt, _cont, _mount in prefix_entries(pfx):
            rest = virt[n:]
            if not rest:
                continue
            cut = rest.find("/")
            if cut >= 0:
                name = rest[:cut]
                folders.setdefault(name.lower(), name)
            elif rest.lower().endswith(".uasset"):
                name = rest[:-7]
                files.setdefault(name.lower(), name)
        with _VIEW_LOCK:
            if view is _VIEW and _VIEW_FOR is ensure_index():
                _CHILDREN[pfx] = (folders, files)
                return folders, files
    raise ValueError("The installed index changed while listing folders. Try again.")


def warm_views():
    """Build the lookup views off the request path (called once the index is ready)."""
    def _run():
        try:
            index_lookup(); _view(); children("")
        except Exception as e:
            print(f"  [warn] index view warm-up failed: {e}", file=sys.stderr)
    threading.Thread(target=_run, name="index-warm", daemon=True).start()


def get_content_prefix(game_rel):
    """Return the content mount prefix for a virtual game_rel (used to reconstruct full pak paths).
    Falls back to the primary HQ prefix for assets not in the index."""
    gr = game_rel.lower()
    if not gr.endswith(".uasset"):
        gr += ".uasset"
    hit = index_lookup().get(gr)
    if hit:
        return hit[2]
    # Not indexed. The fallback still has to respect the synthetic root, or an LQ path rebuilds
    # against the HQ mount and the staged mod overrides the wrong asset (silently, as always).
    return _LQ_PREFIX if is_lq(game_rel) else "Marvel/Content/Marvel/"

def index_warnings():
    """Containers that failed to parse during the most recent index build: [{container, error}].

    A container fails almost exclusively because its directory index decrypted to garbage — i.e.
    the AES key is wrong for it — and the asset browser then silently misses everything inside it.
    The UI surfaces this so "Atelier shows nothing" is reportable instead of mysterious."""
    return list(_FAILED)


class _IndexEncoder(json.JSONEncoder):
    """Encode the v14 lists in batches without buffering a second full index.

    Normal json.dump streams individual fields for hundreds of thousands
    of rows. Keep its default separators, escaping and order, but batch the
    two large lists so the encoder and the file each see fewer calls.
    """

    def iterencode(self, data, _one_shot=False):
        batch = 1024
        yield "{"
        for number, (key, value) in enumerate(data.items()):
            if number:
                yield self.item_separator
            yield json.dumps(key) + self.key_separator
            if not isinstance(value, list):
                yield json.dumps(value)
                continue
            yield "["
            for start in range(0, len(value), batch):
                if start:
                    yield self.item_separator
                yield json.dumps(value[start:start+batch])[1:-1]
            yield "]"
        yield "}"


def ensure_index():
    global _INDEX, _FAILED, _OPT_MIPS
    # Fast path without the lock: once built, _INDEX is only ever replaced wholesale.
    if _INDEX is not None: return _INDEX
    with _INDEX_LOCK:
        # Re-check under the lock. _INDEX is not assigned until the whole walk below finishes,
        # so without this a second request arriving during a build (the threaded server runs
        # each one in its own thread) sees None and redundantly indexes every container again.
        if _INDEX is not None: return _INDEX
        _progress('loading-cache')
        key = _utoc_key()
        try:
            with open(_CACHE_FILE, encoding="utf-8") as cached:
                c = json.load(cached)
            if c.get("key") == key:
                _FAILED = [dict(f) for f in c.get("failed", [])]
                _OPT_MIPS = set(c.get("optional_mips") or [])
                _INDEX = [tuple(e) for e in c["entries"]]
                _progress('ready')
                warm_views()
                return _INDEX
            del c  # Release the old index before loading the new containers.
        except Exception: pass
        utocs = _index_utocs()
        print(f"  Indexing {len(utocs)} pak containers (first run, cached after)...", file=sys.stderr)
        # Dedup by virtual path (lower-cased). Priority rules (highest wins):
        #   1. Patch paks (_P.utoc) always win — they are game updates.
        #   2. Within same prefix, later utoc (alphabetically) wins — chronological patch order.
        # There is deliberately NO "HQ beats LQ" rule any more: Marvel_LQ now carries its own virtual
        # root, so an HQ asset and its LQ twin are two different paths and neither can evict the other.
        # The old rule was the reason the LQ mount was invisible even where the game shipped one.
        seen = {}  # virt_lower -> (virt, cont, pfx)
        opt_mips = set()
        failed = []
        for number, utoc in enumerate(utocs):
            _progress('indexing', number, len(utocs))
            t = None
            try:
                t    = io_lib.parse_toc(utoc)
                ents = io_lib.parse_dir_index(t)
            except Exception as e:
                print(f"  [warn] {os.path.basename(utoc)}: {e}", file=sys.stderr)
                # enc_guid identifies WHICH key a container wants. Recording it on every failure means
                # a patch pak shipped under a second key shows up as a distinct non-zero guid in the
                # warning list instead of having to be re-derived from scratch (docs/PHASES.md #2).
                failed.append({"container": os.path.basename(utoc), "error": str(e),
                               "encrypted": bool(t.encrypted) if t is not None else None,
                               "enc_guid":  t.enc_guid.hex() if t is not None else ""})
                continue
            cont     = os.path.basename(utoc)
            for p, _ in ents:
                pl = p.lower()
                if pl.endswith(".uptnl"):
                    # The HQ texture DLC ships as pakchunk<X>optional-Windows containers holding
                    # NOTHING but .uptnl files — the top mip of textures whose .uasset stays in the
                    # ordinary chunk. Recording which assets have one is what lets ensure_work_base
                    # tell a work-cache copy extracted before the DLC from one extracted after: the
                    # .uasset's container never changes, so nothing else can see the difference.
                    # Free here, because this loop already walks every entry of every container.
                    vp, _pfx = _virtual_path(p[:-6] + ".uasset")
                    if vp is not None:
                        opt_mips.add(vp[:-7].lower())
                    continue
                if not pl.endswith(".uasset"):
                    continue
                vp, pfx = _virtual_path(p)
                if vp is None:
                    continue
                seen[vp.lower()] = (vp, cont, pfx)
        if not failed and seen:
            from atelier import texture_history
            texture_history.compare(seen)
        _FAILED   = failed
        _OPT_MIPS = opt_mips
        _INDEX    = list(seen.values())
        # Only persist a CLEAN index. A build where containers failed is usually a wrong/stale AES key,
        # and the cache key (_utoc_key) covers only the .utoc files — so caching that result pins the
        # damage until the paks change or _cache is wiped, which is why "reinstall it" was the only
        # cure. Leaving it uncached costs one re-index per launch and lets fixing the key recover.
        _progress('ready', len(utocs), len(utocs))
        if failed:
            print(f"  [warn] {len(failed)} of {len(utocs)} containers failed to index — "
                  f"not caching this build", file=sys.stderr)
            try:
                if os.path.exists(_CACHE_FILE): os.remove(_CACHE_FILE)
            except OSError: pass
        else:
            from atelier.storage import atomic_json
            atomic_json(_CACHE_FILE, {"key": key, "entries": _INDEX, "failed": [],
                                      "optional_mips": sorted(_OPT_MIPS)}, cls=_IndexEncoder)
        warm_views()
        return _INDEX


_MOUNTS = None          # {prefix: count}, rebuilt when _INDEX is replaced — see index_lookup
_MOUNTS_FOR = None


def content_mounts():
    """{mount_prefix: asset_count} for every content mount the index actually read.

    "More asset roots (UI/Textures, Marvel_LQ)" was answered with "it should be fixed now" and then
    reopened by fawnls, who still had no Marvel_LQ — and there was no way to tell whether the root
    was hidden by a bug or simply not in his install. This makes that a fact the app can state.

    Cached against the index it was counted from, for the same reason index_lookup is: this is a
    full scan of ~550k entries, and has_lq_mount() below is asked once per staged texture during an
    export. One scan per index, not one per asset.
    """
    global _MOUNTS, _MOUNTS_FOR
    idx = ensure_index()
    if _MOUNTS is None or _MOUNTS_FOR is not idx:
        counts = {}
        for _vp, _cont, pfx in idx:
            counts[pfx] = counts.get(pfx, 0) + 1
        _MOUNTS, _MOUNTS_FOR = counts, idx
    return dict(_MOUNTS)


def has_lq_mount():
    """Whether THIS install ships the Marvel_LQ content mount at all.

    Checked on a full Season 10 install (build 3870120, 21 containers): it does not — zero paths
    anywhere contain Marvel_LQ. Anything that duplicates an asset into that mount therefore has to
    ask first and do nothing when the answer is no, rather than staging a path the game will never
    look up (texture.stage_lq_twin)."""
    return _LQ_PREFIX in content_mounts()


def optional_mips():
    """The set of virtual paths (lower-cased, no extension) that have a .uptnl in the paks."""
    ensure_index()
    return _OPT_MIPS


def has_optional_mip(game_rel):
    """Whether the paks currently offer a separate top mip for this texture.

    True only while the HQ texture DLC is installed. Uninstalling it makes this False again, which
    is the correct answer: a cached copy that still HAS the top mip is better than what the paks
    can now provide, and nothing should throw it away.
    """
    gr = (game_rel or "").replace("\\", "/")
    if gr.lower().endswith(".uasset"):
        gr = gr[:-7]
    return gr.lower() in optional_mips()
