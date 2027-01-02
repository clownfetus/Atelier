# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import os, sys, re, shutil, struct, concurrent.futures, tempfile, threading
from contextlib import nullcontext
from pathlib import Path
from atelier.storage import (PUBLICATION_PREFIX, PublicationRecoveryError, container_files,
                             publication_scope, publish_files)
from atelier.config import (IMPORT_ROOT, WORK_IMPORT_ROOT, ASSETS_MODS, PAKS, USMAP, _CACHE,
                            check_prereqs, get_import_root, project_base, project_base_legacy,
                            dir_glob)
from atelier.tools import retoc_unpack_failures, uat, uat_json, uat_pooled
from atelier.paths import char_id, game_rel_for_skin, pak_game_path, skin_entries, filter_subpath, skin_rel

_model_extract_lock=threading.Lock()

# ── DDS passthrough ────────────────────────────────────────────────────────────
# Some textures MUST keep their exact block data, not be re-encoded from PNG. The dyeing/recolour
# masks (T_*_ColorID, slot "DyeingTexture" on M_Common_* masters) pack a REGION INDEX into alpha as
# 7 quantised steps of 255/7 ≈ 36.43 — Region 1..7 in the material's "Region N - ColorA/ColorB/
# ColorGChannel/ColorBChannel" params. They ship DXT5 (independent alpha block), Filter=TF_Nearest
# and SRGB=false precisely so a sample snaps to an exact step. Round-tripping that through a
# recompressor can drift alpha across a step boundary and silently reassign a patch to the wrong
# region — a normal map tolerates that kind of drift, an index map does not.
_BPB = {"DXT1": 8, "BC1": 8, "DXT5": 16, "BC3": 16, "BC5": 16, "BC7": 16, "BC4": 8, "BC6H": 16}

# The format name UE reports is NOT always a legal DDS FOURCC. "BC5" in particular is not one --
# readers expect ATI2 (or BC5U) -- and BC6H/BC7 have no legacy code at all, so they need the DX10
# extension header. Writing the reported name verbatim made every BC5 NORMAL MAP fail to decode:
# PIL rejected the header, the caller silently fell back to UAssetTool, and that hits the
# stripped-top-mip problem this whole function exists to avoid -- yielding a 4x4 image that looks
# like a decode quirk and would ship as a destroyed normal map if painted and injected.
_FOURCC = {"DXT1": b"DXT1", "BC1": b"DXT1", "DXT3": b"DXT3", "DXT5": b"DXT5", "BC3": b"DXT5",
           "BC4": b"ATI1", "BC5": b"ATI2"}
_DXGI   = {"BC6H": 95, "BC7": 98}          # BC6H_UF16, BC7_UNORM

def _dds_header(w, h, fmt, linear):
    dxgi = _DXGI.get(fmt)
    hdr = bytearray(128); hdr[0:4] = b"DDS "
    struct.pack_into("<I", hdr, 4, 124)                                # dwSize
    struct.pack_into("<I", hdr, 8, 0x1 | 0x2 | 0x4 | 0x1000 | 0x80000) # CAPS|HEIGHT|WIDTH|PIXELFORMAT|LINEARSIZE
    struct.pack_into("<I", hdr, 12, h); struct.pack_into("<I", hdr, 16, w)
    struct.pack_into("<I", hdr, 20, linear)                            # dwPitchOrLinearSize
    struct.pack_into("<I", hdr, 28, 1)                                 # dwMipMapCount
    struct.pack_into("<I", hdr, 76, 32)                                # ddspf.dwSize
    struct.pack_into("<I", hdr, 80, 0x4)                               # ddspf.dwFlags = FOURCC
    hdr[84:88] = b"DX10" if dxgi else _FOURCC.get(fmt, (fmt + "\0\0\0\0")[:4].encode("ascii"))
    struct.pack_into("<I", hdr, 108, 0x1000)                           # dwCaps = TEXTURE
    if dxgi:                                                           # DDS_HEADER_DXT10
        ext = struct.pack("<IIIII", dxgi, 3, 0, 1, 0)                  # fmt, TEXTURE2D, 0, 1 slice, 0
        return bytes(hdr) + ext
    return bytes(hdr)

# (abs uasset path, size, mtime_ns) -> {"w", "h", "fmt", "mips"}. The header of an extracted
# texture never changes without its file changing, so this is safe to keep for the process.
_INFO_CACHE = {}
_INFO_LOCK = threading.Lock()


def texture_info(uasset_base):
    """{"w", "h", "fmt", "mips"} for an extracted texture: declared size, pixel format without the
    PF_ prefix, and how many mips the asset carries. Empty dict when unreadable.

    Reads the header through a pooled worker's get_texture_info (~0.2s) instead of a full one-shot
    decode written to a scratch PNG, and remembers the answer per file version."""
    ua = os.path.abspath(uasset_base + ".uasset")
    try:
        st = os.stat(ua)
    except OSError:
        return {}
    stamps = [(st.st_size, st.st_mtime_ns)]
    for ext in ('.uexp', '.ubulk', '.uptnl'):
        try:
            companion = os.stat(uasset_base + ext)
            stamps.append((companion.st_size, companion.st_mtime_ns))
        except OSError:
            stamps.append(None)
    key = (os.path.normcase(ua), *stamps)
    with _INFO_LOCK:
        hit = _INFO_CACHE.get(key)
    if hit is not None:
        return dict(hit)
    info = {}
    d = uat_pooled({"action": "get_texture_info", "file_path": ua, "usmap_path": USMAP})
    data = (d or {}).get("data") or {}
    if d and d.get("success") and data.get("is_texture") and data.get("width"):
        fmt = str(data.get("pixel_format") or "")
        info = {"w": int(data["width"]), "h": int(data["height"]),
                "fmt": fmt[3:] if fmt.startswith("PF_") else fmt,
                "mips": int(data.get("mip_count") or 0)}
    else:
        # Older tool, or the probe failed: the one-shot decode log carries the same header.
        fd, probe = tempfile.mkstemp(prefix="_texinfo-", suffix=".png", dir=_CACHE)
        os.close(fd)
        try:
            r = uat(["extract_texture", ua, os.path.abspath(probe), "--usmap", USMAP])
        finally:
            try: os.remove(probe)
            except OSError: pass
        log = (r.stdout or "") + (r.stderr or "")
        m = re.search(r"Texture:\s*(\d+)x(\d+),\s*format=PF_(\w+)", log)
        mm = re.search(r"Mip count:\s*(\d+)", log)
        if m:
            info = {"w": int(m.group(1)), "h": int(m.group(2)), "fmt": m.group(3),
                    "mips": int(mm.group(1)) if mm else 0}
    if info:
        with _INFO_LOCK:
            if len(_INFO_CACHE) > 4096:
                _INFO_CACHE.clear()
            _INFO_CACHE[key] = info
    return dict(info)


def _tex_info(uasset_base):
    """(declared_w, declared_h, fourcc) -- see texture_info."""
    i = texture_info(uasset_base)
    return (i["w"], i["h"], i["fmt"]) if i else (0, 0, "")

def decode_dds(import_base, uasset_base):
    """Write the LARGEST SHIPPED mip as a .dds next to import_base, block data untouched.

    MR strips the top mip on big textures: the header still declares e.g. 4096x4096 while the
    largest data actually shipped is 2048x2048. UAssetTool maps mip[i] -> DataResource[i], so with
    mip0 absent every level is off by one, each size check fails, and it degrades to the 4x4 tail
    (measured: T_1037303_Hair_D/-Hair_ID decode as 4x4). Storage varies — .uptnl holds the top mip
    when present, otherwise the .ubulk chain starts at it — so find it rather than assume.
    Returns the dds path, or None if no block data is recoverable."""
    w, h, fmt = _tex_info(uasset_base)
    bpb = _BPB.get(fmt)
    if not bpb or not w:
        return None
    for src in (".uptnl", ".ubulk"):
        p = uasset_base + src
        if not os.path.exists(p):
            continue
        data = open(p, "rb").read()
        for level in range(max(w, h).bit_length()):
            mw, mh = max(1, w >> level), max(1, h >> level)
            size = max(1, (mw + 3) // 4) * max(1, (mh + 3) // 4) * bpb
            # .uptnl is exactly the top mip; .ubulk is a chain whose head is ~3/4 of the whole
            if size == len(data) or (src == ".ubulk" and size <= len(data) and size > len(data) * 0.6):
                out = import_base + ".dds"
                os.makedirs(os.path.dirname(out), exist_ok=True)
                open(out, "wb").write(_dds_header(mw, mh, fmt, size) + data[:size])
                return out
    return None

def _decode_png_file(uasset_path, out_png, mip=0):
    """Publish only a successful PNG, retaining the previous file on decoder failure.

    UAssetToolRivals reports success independently of file creation. A failed
    worker may leave partial output; it must never become a project texture.
    """
    out_png = os.path.abspath(out_png)
    os.makedirs(os.path.dirname(out_png), exist_ok=True)
    # UAssetTool rewrites the output extension to .png. Keep that extension and
    # stage in reserved bookkeeping so project scans cannot list a partial edit.
    staging = os.path.join(os.path.dirname(out_png), '.atelier')
    os.makedirs(staging, exist_ok=True)
    descriptor, staged = tempfile.mkstemp(prefix='decode-', suffix='.png', dir=staging)
    os.close(descriptor)

    def publish(success):
        if not success:
            return False
        try:
            from PIL import Image
            with Image.open(staged) as image:
                if image.format != 'PNG':
                    return False
                image.verify()
        except (OSError, ValueError, SyntaxError):
            return False
        os.replace(staged, out_png)
        return True

    try:
        d = uat_pooled({'action':'extract_texture_png', 'file_path':os.path.abspath(uasset_path),
                        'output_path':staged, 'usmap_path':USMAP, 'mip_index':mip, 'format':'png'})
        if publish(d and d.get('success') is True):
            return True
        # Clear failed output before trying the older one-shot interface.
        if os.path.exists(staged):
            os.remove(staged)
        result = uat(['extract_texture', os.path.abspath(uasset_path), staged, '--format', 'PNG', '--usmap', USMAP, '--mip', str(mip)])
        return publish(result.returncode == 0)
    finally:
        if os.path.exists(staged):
            os.remove(staged)


def decode_png(import_base, uasset_base):
    """Decode one extracted UE texture to .png. Existing output survives failures."""
    if not os.path.exists(uasset_base + '.uasset'):
        return
    from atelier.handlers import hdr_texture
    if hdr_texture.extract_files(import_base, uasset_base):
        return
    if not _decode_png_file(uasset_base + '.uasset', import_base + '.png'):
        from atelier.handlers.cooked_texture import decode_png as recover_png
        if recover_png(uasset_base, import_base + '.png'):
            return
        print(f'  [warn] PNG decode failed for {os.path.basename(import_base)}', file=sys.stderr)

def decode_batch(uasset_paths, output_root=None, base_root=None):
    """Parallel-decode many extracted .uasset textures to .png.
    output_root: where PNGs go (default IMPORT_ROOT). base_root: root used to compute relative paths (default IMPORT_ROOT)."""
    paths = [os.path.abspath(p) for p in uasset_paths if os.path.exists(p)]
    if not paths: return {}
    return uat_json({"action": "batch_extract_texture_png", "file_paths": paths,
                     "output_path": os.path.abspath(output_root or IMPORT_ROOT),
                     "base_path":   os.path.abspath(base_root   or IMPORT_ROOT),
                     "usmap_path": USMAP, "format": "png", "parallel": True})

def decode_flat(game_rels, output_dir):
    """Parallel-decode extracted uassets to output_dir mirrored by game_rel subfolders (project_base),
    so same-named textures under different skins don't overwrite each other."""
    import atelier.asset_cache as _ac
    from contextvars import copy_context
    from atelier import jobs
    os.makedirs(output_dir, exist_ok=True)
    def _one(gr):
        jobs.checkpoint()
        cb = _ac.cache_base(gr) or find_extracted(gr)
        if not _work_asset_exists(gr, cb): return
        dst = project_base(gr, output_dir)
        if os.path.exists(dst + ".png"):
            return  # Existing painted project textures must survive an import retry.
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".import-", dir=os.path.dirname(dst)) as scratch:
            temporary = os.path.join(scratch, os.path.basename(dst))
            decode_png(temporary, cb)
            jobs.checkpoint()
            if os.path.isfile(temporary + ".png") and not os.path.exists(dst + ".png"):
                from PIL import Image
                with Image.open(temporary + ".png") as image:
                    image.verify()
                if os.path.isfile(temporary + '.dds'):
                    from atelier.storage import publish_project_files
                    publish_project_files(output_dir, [{'path': gr+ext, 'before': None, 'source': temporary+ext}
                                                      for ext in ('.dds', '.png')])
                else:
                    os.replace(temporary + ".png", dst + ".png")
    grs = list(game_rels)
    if not grs: return
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, len(grs))) as ex:
        futures = [ex.submit(copy_context().run, _one, gr) for gr in grs]
        for future in futures:
            future.result()

def decode_thumb(uasset_path, thumb_path):
    """Decode the lowest available mip to a small thumbnail PNG (tries mip 4 → 3 → 2 → 0)."""
    os.makedirs(os.path.dirname(thumb_path), exist_ok=True)
    # Ask for the mip count once and decode the right level on a warm worker: the loop below
    # launches a process per guess, and a single-mip UI texture paid for three failures first.
    mips = texture_info(os.path.splitext(uasset_path)[0]).get("mips") or 0
    if mips:
        mip = next(m for m in (4, 3, 2, 0) if m < mips)
        if _decode_png_file(uasset_path, thumb_path, mip):
            return True
    for mip in (4, 3, 2, 0):
        if _decode_png_file(uasset_path, thumb_path, mip):
            return True
    return False

# Where UAssetTool drops a PATCH-pak asset. Older builds used ent/Marvel[_LQ]/ instead of the full
# Marvel/Content/Marvel[_LQ]/ path that base paks use; the current build writes the mount path for
# both (verified 2026-09-19 against Patch_-Windows_1.1.3870120_P). Both layouts have to be
# considered, and not only for old tools: a work cache filled before the tool update still holds
# ent/ copies, so the same asset can exist on disk TWICE — one of them from before the game patch.
_PATCH_UAT_PREFIX = {
    "Marvel/Content/Marvel/":    "ent/Marvel/",
    "Marvel/Content/Marvel_LQ/": "ent/Marvel_LQ/",
}

_WORK_EXTS = (".uasset", ".uexp", ".ubulk", ".uptnl")


def _uat_candidates(virt_noext, pfx, is_patch, work_root):
    """Every on-disk path a UAssetTool build might have written this asset to, current layout first."""
    from atelier.index import mount_join
    prefixes = [pfx]
    if is_patch:
        legacy = _PATCH_UAT_PREFIX.get(pfx)
        if legacy:
            prefixes.append(legacy)
    return [os.path.join(work_root, *mount_join(px, virt_noext).split("/")) for px in prefixes]


def work_candidates(game_rel, *, work_root=None):
    """The candidate work-cache paths for game_rel (see _uat_candidates), or [] if it is not indexed."""
    from atelier.index import index_lookup
    hit = index_lookup().get(game_rel.lower() + ".uasset")
    if not hit:
        return []
    virt_path, container, pfx = hit
    return _uat_candidates(virt_path[:-7], pfx, container.lower().endswith("_p.utoc"),
                           work_root or WORK_IMPORT_ROOT)

def extract_info(game_rel, *, work_root=None):
    """Return (cache_base_path, pak, pfx) from the pak index (no ext on path).
    cache_base_path is where the extractor writes the file in the selected work root.
    Returns (None, None, None) if the asset is absent from the index."""
    from atelier.index import index_lookup
    hit = index_lookup().get(game_rel.lower() + ".uasset")
    if not hit:
        print(f"[extract_info] {game_rel}: NOT IN INDEX", file=sys.stderr, flush=True)
        return (None, None, None)
    virt_path, container, pfx = hit
    # Both layouts are candidates (see _PATCH_UAT_PREFIX). Take the one that is actually on disk;
    # with none there, keep the current-layout prediction so callers still get the path an
    # extraction is about to write.
    cands = _uat_candidates(virt_path[:-7], pfx, container.lower().endswith("_p.utoc"),
                            work_root or WORK_IMPORT_ROOT)
    cp = next((c for c in cands if os.path.exists(c + ".uasset")), cands[0])
    print(f"[extract_info] {game_rel}: container={container} pfx={pfx} "
          f"candidates={len(cands)} chosen={cp}", file=sys.stderr, flush=True)
    return (cp, container, pfx)

def find_extracted(game_rel, *, work_root=None):
    """Fallback: walk the selected work root for the extracted .uasset.
    Used when the predicted path doesn't exist (e.g. stale index, unexpected UAT output prefix).

    Two passes, and the order is the point:
      1. the FULL mount path (Marvel/Plugins/MarvelGAS/Content/UI/T_X) — exact, cannot cross mounts;
      2. only for non-plugin assets, the bare game_rel tail, because UAT writes patch-pak assets
         under 'ent/Marvel/...' instead of their mount path (see _PATCH_UAT_PREFIX) and pass 1
         cannot see through that.
    Pass 2 is withheld from plugin assets deliberately: a tail like 'Marvel/Wwise/.../sfx.uasset'
    also matches the MAIN mount's copy at 'Marvel/Content/Marvel/Wwise/.../sfx.uasset', so the
    "fallback" silently answers with a different asset -- the exact substitution text.py documents.
    """
    from atelier.index import split_plugin_root
    root, _rest = split_plugin_root(game_rel)
    work_abs = os.path.abspath(work_root or WORK_IMPORT_ROOT)
    wants = ["/" + pak_game_path(game_rel).replace("\\", "/").lower() + ".uasset"]
    if not root:
        # the legacy patch layout (ent/Marvel/...) and, last, the bare game_rel tail
        wants += ["/" + c.replace("\\", "/").lower()[len(work_abs) + 1:] + ".uasset"
                  for c in work_candidates(game_rel, work_root=work_abs)[1:]]
        wants.append("/" + game_rel.replace("\\", "/").lower() + ".uasset")
    mesh = _is_mesh(game_rel)
    for want in wants:
        for dirpath, dirs, files in os.walk(work_abs):
            if mesh:
                dirs[:] = [name for name in dirs if not name.startswith(PUBLICATION_PREFIX)]
            for fname in files:
                if not fname.lower().endswith(".uasset"):
                    continue
                full = os.path.join(dirpath, fname)
                if full.replace("\\", "/").lower().endswith(want):
                    # os.walk took a snapshot before recovery. A first publication may
                    # have left behind a file that rollback removes.
                    if mesh and not _work_asset_exists(game_rel, full[:-7]):
                        continue
                    print(f"[find_extracted] {game_rel}: found at {full}", file=sys.stderr, flush=True)
                    return full[:-7]
    print(f"[find_extracted] {game_rel}: NOT FOUND in {work_abs}", file=sys.stderr, flush=True)
    return None

def missing_reason(game_rel, kind="asset", check_index=True):
    """Explain WHY an asset could not be resolved, distinguishing three very different states.

    All three used to surface as the single sentence "not found in game paks", which made four
    unrelated reports look identical and none of them triageable:

      * not indexed      - no container Atelier read contains it (it may genuinely not exist)
      * container failed - some containers did not parse, so the asset may be inside one of them.
                           Almost always a wrong or stale AES key.
      * extract failed   - it IS in the index, but UAssetTool produced no file for it.

    check_index=False for asset kinds the index does not carry (levels are .umap; index.py only
    records .uasset), so the caller never claims "not in the index" about something that was
    never indexable in the first place.
    """
    from atelier.index import ensure_index, index_warnings
    try:
        ensure_index()
        failed = index_warnings()
    except Exception:
        failed = []

    cp = pak = None
    if check_index:
        try:
            cp, pak, _pfx = extract_info(game_rel)
        except Exception:
            cp = pak = None

    if cp is not None:
        return (f"{kind} could not be extracted: {game_rel}. It IS in the asset index "
                f"(container {pak}), but the extractor produced no file for it. Check the newest "
                f"log in _logs for an extract failure.")

    if failed:
        names = ", ".join(f["container"] for f in failed[:3])
        more  = f" (+{len(failed) - 3} more)" if len(failed) > 3 else ""
        return (f"{kind} not found: {game_rel}. {len(failed)} pak container(s) failed to read - "
                f"{names}{more} - so it may be inside one of them. That is usually a wrong or "
                f"stale AES key; re-check the key in Settings.")

    if check_index:
        return (f"{kind} not found: {game_rel}. It is not in any indexed pak container - check "
                f"the asset path, or that the game files are up to date.")
    return (f"{kind} not found: {game_rel}. Every pak container read cleanly, so the paks do not "
            f"appear to contain it - check the path, or that the game files are up to date.")


def is_plugin_asset(game_rel):
    """True for a virtual path under a plugin mount (Plugins/MarvelGAS/...) — see index.plugin_root."""
    from atelier.index import split_plugin_root
    return bool(split_plugin_root(game_rel)[0])

def prefers_retoc():
    """True when container reads should go through retoc rather than UAssetTool.

    Always on Linux. The native UAssetTool build refuses to decompress without Oodle
    (`liboo2corelinux64.so.9`, which is not redistributable and is not the ABI Tools/libooz.so
    provides), while retoc decodes the same chunks on its own. It is also far faster on any host —
    a full path goes straight to the right container instead of scanning ~548k packages for a
    basename — and that full path is what disambiguates assets that share a basename across mounts.
    Windows keeps the UAssetTool path it has always used; nothing there changes.
    """
    from atelier import hostos
    return not hostos.IS_WINDOWS


def _retoc_container(game_rel):
    """The .utoc holding this asset, from the index, or None to mean 'try them all'."""
    try:
        _cp, pak, _pfx = extract_info(game_rel)
    except Exception:
        return None
    if not pak:
        return None
    path = os.path.join(PAKS, pak)
    return path if os.path.exists(path) else None


def _needs_mesh_dependencies(game_rel):
    # Skeletal meshes can reference post-process animation Blueprints in patch containers.
    return os.path.basename(game_rel).lower().startswith("sk_")


def _is_mesh(game_rel):
    return os.path.basename(game_rel).lower().startswith(("sk_", "sm_"))


def _work_publication_scope(game_rel, base):
    if base and _is_mesh(game_rel):
        root = os.path.normcase(os.path.realpath(WORK_IMPORT_ROOT))
        destination = os.path.realpath(os.path.dirname(base))
        canonical = os.path.normcase(destination)
        if canonical == root or canonical.startswith(root + os.sep):
            return publication_scope(destination)
    return nullcontext()


def _work_asset_exists(game_rel, base):
    if not base:
        return False
    with _work_publication_scope(game_rel, base):
        return os.path.isfile(base + ".uasset")


def cached_work_base(game_rel):
    """Return an existing recorded work asset after recovering any interrupted mesh write."""
    from atelier import asset_cache
    base = (asset_cache.get(game_rel) or {}).get("cache_path")
    return base if _work_asset_exists(game_rel, base) else None


def _extraction_output(staged):
    work = os.path.abspath(WORK_IMPORT_ROOT)
    os.makedirs(work, exist_ok=True)
    # A failed tool can leave a .uasset behind. Keep staged writes outside the
    # work tree so fallback path searches cannot mistake them for cached files.
    if staged:
        return tempfile.TemporaryDirectory(prefix=".extract-", dir=os.path.dirname(work))
    return nullcontext(work)


def _collect_extracted(game_rels, *, staging=None, search=False):
    from atelier.jobs import checkpoint
    found = {}
    work = {"work_root": staging} if staging else {}
    for gr in game_rels:
        stem, pak, pfx = extract_info(gr, **work)
        if search and (not stem or not os.path.isfile(stem + ".uasset")):
            stem = find_extracted(gr, **work)
        if not stem or not os.path.isfile(stem + ".uasset"):
            continue
        if staging:
            checkpoint()
            final_stem = os.path.join(WORK_IMPORT_ROOT, os.path.relpath(stem, staging))
            extensions = [ext for ext in _WORK_EXTS if os.path.isfile(stem + ext)]
            files = [stem + ext for ext in extensions]
            obsolete = [os.path.basename(final_stem) + ext for ext in _WORK_EXTS if ext not in extensions]
            publish_files(files, os.path.dirname(final_stem), remove_names=obsolete)
            stem = final_stem
        found[gr] = (stem, pak, pfx)
    return found


def _extract_legacy(game_rels, *, serial=False, search=False, stage_output=False):
    staged = stage_output or any(_is_mesh(gr) for gr in game_rels)
    with _extraction_output(staged) as output:
        arguments = ["extract_iostore_legacy", PAKS, output] + uat_filter(game_rels)
        if serial:
            from atelier import jobs
            with jobs.cancellable_lock(_model_extract_lock):
                result = uat(arguments)
        else:
            result = uat(arguments)
        if result.returncode != 0:
            detail = ((result.stdout or '') + (result.stderr or '')).strip()[-500:]
            print(f"  [warn] extract_iostore_legacy rc={result.returncode} for {game_rels[0]}: {detail}",
                  file=sys.stderr, flush=True)
            if staged:
                return {}
        return _collect_extracted(game_rels, staging=output if staged else None, search=search)


def extract_via_retoc(game_rels, *, stage_output=False):
    """Unpack assets by their FULL mount paths. Takes one game_rel or many.

    Returns {game_rel: (stem, pak, pfx)}. Locating the extracted file already costs an index
    lookup, so the container and prefix it yields are handed back with it — callers record those
    in the asset cache and would otherwise repeat the same lookup per asset.

    Two reasons this is the better extractor, and one that is a correctness issue:
    `extract_iostore_legacy --filter` matches BASENAMES, and MarvelGAS ships assets whose basenames
    also exist under Marvel/Content/Marvel — given the ambiguous name UAssetTool writes one asset's
    bytes to the other asset's path, silently (verified for the hero-ability StringTables; see
    text.py::_extract_via_retoc). retoc names the exact package instead. It also takes repeated
    --filter flags, so a whole batch is one call, and the index already knows which container each
    asset lives in, so there is nothing to scan.
    """
    from atelier.config import MODLOADER_STEMS, get_aes_key, dir_glob
    from atelier.tools import container_retoc, retoc_key_invocation
    from atelier import hostos
    RETOC = container_retoc()
    if isinstance(game_rels, str):
        game_rels = [game_rels]
    game_rels = [g for g in game_rels if g]
    if not game_rels:
        return {}
    # Group by the container the index says holds each asset; anything unplaced gets the full sweep.
    by_cont = {}
    for gr in game_rels:
        by_cont.setdefault(_retoc_container(gr), []).append(gr)
    sweep = by_cont.pop(None, [])
    if sweep:
        # Patch containers override base chunks in-game, so they must win here too.
        utocs = sorted(path for path in dir_glob(PAKS, "*.utoc")
                       if Path(path).stem.lower() not in MODLOADER_STEMS)
        utocs.sort(key=lambda p: 0 if "patch" in os.path.basename(p).lower() else 1)
        for utoc in utocs:
            by_cont.setdefault(utoc, []).extend(sweep)

    found = {}
    for utoc, grs in by_cont.items():
        todo = [g for g in grs if g not in found]
        if not todo:
            continue
        key_args, env = retoc_key_invocation(RETOC, get_aes_key())
        args = [RETOC, *key_args, "unpack", utoc]
        for gr in todo:
            args += ["--filter", "../../../" + pak_game_path(gr) + ".uasset"]
        args += ["--game-paks-dir", PAKS]
        full_scan = any(_needs_mesh_dependencies(gr) for gr in todo)
        if full_scan:
            args.append("--full-iostore-check")
        staged = stage_output or any(_is_mesh(gr) for gr in todo)
        with _extraction_output(staged) as output:
            try:
                kwargs = {"capture_output": True, "text": True}
                if env is not None:
                    kwargs["env"] = env
                r = hostos.run_exe(args + ["-o", output], **kwargs)
            except Exception as e:
                print(f"  [warn] retoc unpack failed on {os.path.basename(utoc)}: {e}",
                      file=sys.stderr, flush=True)
                continue
            detail = '\n'.join(part for part in (r.stdout, r.stderr) if part)
            if r.returncode != 0 or (staged and retoc_unpack_failures(detail)):
                print(f"  [warn] retoc unpack rc={r.returncode} on {os.path.basename(utoc)}: "
                      f"{detail.strip()[-300:]}",
                      file=sys.stderr, flush=True)
                if staged:
                    continue
            found.update(_collect_extracted(todo, staging=output if staged else None))
    return found


def extract_many(game_rels, *, stage_output=False):
    """Extract a batch and record it in the asset cache. {game_rel: stem} for everything that landed.

    The batch entry point for import-all / thumbnail prefetch / export, so those paths get retoc's
    one-call extract on Linux instead of a per-asset UAssetTool scan.
    Cancellable thumbnail batches stage their extraction before publishing it to the work cache.
    """
    import atelier.asset_cache as _ac
    game_rels = [g for g in (game_rels or []) if g]
    if not game_rels:
        return {}
    found = {}  # game_rel -> (stem, pak, pfx)
    if prefers_retoc() or any(is_plugin_asset(g) for g in game_rels):
        found = extract_via_retoc(game_rels, stage_output=stage_output)
    missing = [g for g in game_rels if g not in found]
    if missing and not prefers_retoc():
        found.update(_extract_legacy(missing, stage_output=stage_output))
    entries = [(gr, stem, pak or "", pfx or "") for gr, (stem, pak, pfx) in found.items()]
    if entries:
        _ac.record_many(entries)
    return {gr: stem for gr, (stem, _pak, _pfx) in found.items()}


def missing_optional_mip(game_rel, cache_base):
    """True when this cached copy predates the HQ texture DLC and the paks now offer its top mip.

    The DLC ships as pakchunk<X>optional-Windows containers carrying ONLY .uptnl files — the top
    mip of textures whose .uasset stays in its ordinary chunk. Nothing else can see that a copy is
    out of date: ensure_work_base's provenance check compares the container the index names for the
    .uasset, and that container did not change — a DIFFERENT container appeared beside it. So a
    machine that installs the DLC would keep serving its pre-DLC, half-resolution copies forever,
    which is the opposite of what the person just downloaded.

    Deliberately one-directional. Uninstalling the DLC makes has_optional_mip False again, and a
    cached copy that still holds the top mip is then BETTER than anything the paks can hand back —
    so this never asks for it to be thrown away.
    """
    if not cache_base or not os.path.exists(cache_base + ".uasset"):
        return False
    if os.path.exists(cache_base + ".uptnl"):
        return False
    import atelier.asset_cache as _ac
    if (_ac.get(game_rel) or {}).get("mip_refreshed"):
        return False          # already tried; see _note_mip_attempt
    try:
        from atelier.index import has_optional_mip
        return has_optional_mip(game_rel)
    except Exception:
        return False


def uptnl_dimension(uptnl_path):
    """The pixel dimension of a .uptnl top mip, from its byte length alone. None if it doesn't fit.

    A .uptnl is exactly one square mip of block-compressed data, so len == (d/4)^2 * bytes_per_block
    and d is a power of two. The two block sizes cannot collide: solving (d/4)^2*16 == (d'/4)^2*8
    gives d' = d*sqrt(2), which is never also a power of two. That makes this exact without asking
    the asset what format it is -- which matters, because the alternative is a UAssetTool call per
    texture just to answer "is this one bigger now".
    """
    try:
        n = os.path.getsize(uptnl_path)
    except OSError:
        return None
    for p2 in range(14, 1, -1):
        d = 1 << p2
        blocks = max(1, d // 4) ** 2
        if n in (blocks * 8, blocks * 16):
            return d
    return None


def stale_mip_imports(import_root=None):
    """Project textures whose PNG is below the resolution the paks can now give: [{game_rel, ...}].

    The work cache repairs itself (see ensure_work_base), but a project PNG does not: import
    deliberately never overwrites one, because it is the user's artwork. So after the HQ texture
    DLC lands, the textures already in a project stay at the resolution they were decoded at, and
    nothing says so.

    Measured off the PNG rather than off cache state, so the answer does not change depending on
    whether the work copy has been re-extracted yet. This only REPORTS -- re-importing is the
    user's call, because for an edited texture it means redoing the edit at the larger size.
    """
    from atelier.config import get_import_root, project_game_rel
    root = import_root or get_import_root()
    if not os.path.isdir(root):
        return []
    try:
        from atelier.index import optional_mips
        opts = optional_mips()
    except Exception:
        return []
    if not opts:
        return []
    import atelier.asset_cache as _ac
    from PIL import Image
    out = []
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in ('.atelier', '.atelier-trash')]
        for fname in files:
            if not fname.endswith(".png"):
                continue
            fpath = os.path.join(dirpath, fname)
            gr = project_game_rel(fpath, root)
            if "/" not in gr:
                gr = _ac.by_name(gr) or gr
            if gr.lower() not in opts:
                continue
            try:
                with Image.open(fpath) as im:
                    have = max(im.size)
            except Exception:
                continue
            cb  = _ac.cache_base(gr)
            top = uptnl_dimension(cb + ".uptnl") if cb and os.path.exists(cb + ".uptnl") else None
            if top is None:
                # The paks have a top mip and the work copy does not, so this PNG was decoded
                # before the DLC. We cannot say how much bigger it should be until the re-extract
                # happens, only that it is not current.
                out.append({"game_rel": gr, "name": os.path.basename(gr), "have": have, "full": 0})
            elif have < top:
                out.append({"game_rel": gr, "name": os.path.basename(gr), "have": have, "full": top})
    return out


def _purge_ambiguous(game_rel):
    """Delete every work-cache copy when there is more than one, so the re-extract cannot lose.

    A game patch moves an asset from a base chunk into a patch chunk. Extract it before the patch
    and again after, with a tool update in between, and BOTH layouts end up on disk — the same
    asset twice, one of them pre-patch. Nothing on disk says which is which, so the only answer
    that cannot serve stale bytes is to drop both and extract again.

    Deliberately a no-op when there is a single copy: extraction overwrites that path anyway, and
    deleting it would throw away a usable asset if the extractor then fails.
    """
    cands = [c for c in work_candidates(game_rel) if _work_asset_exists(game_rel, c)]
    if len(cands) < 2:
        return False
    print(f"  [warn] {game_rel}: {len(cands)} work-cache copies (a patch moved it); re-extracting",
          file=sys.stderr, flush=True)
    _purge_work(game_rel)
    return True


def _purge_work(game_rel):
    """Delete every work-cache copy of game_rel, whichever layout it is in. Returns the count.

    Used where a copy is KNOWN stale rather than merely ambiguous. Leaving it would be worse than
    losing it: extract_info happily finds it again afterwards and the asset cache re-records the
    pre-patch bytes under the new container, so the invalidation would achieve nothing at all.
    """
    n = 0
    for c in work_candidates(game_rel):
        with _work_publication_scope(game_rel, c):
            if os.path.exists(c + ".uasset"):
                n += 1
            for ext in _WORK_EXTS:
                try: os.remove(c + ext)
                except OSError: pass
    return n


def uat_filter(game_rels):
    """`--filter` arguments for these assets: full virtual paths, never basenames.

    `--filter` matches against the VIRTUAL path, so it takes a game_rel as-is (verified: the
    basename MI_1011001_1011_Body extracts 2 assets, the game_rel extracts the 1 that was asked
    for, and the mount-prefixed form matches nothing). A basename is both wasteful — every
    same-named asset in the game gets converted — and unsafe: where two mounts share one, the
    tool writes one asset's bytes to the other's path, which is the substitution text.py
    documents for the hero-ability StringTables.

    Plugin assets are the exception: their game_rel starts with Atelier's synthetic
    'Plugins/<Name>' root (index.plugin_root), which the tool never sees, so as a filter it
    matches no packages. They go by their full mount path instead, which the tool resolves by
    direct lookup (verified 2026-11-11: Marvel/Plugins/MarvelGAS/Content/Marvel/VFX/... extracts
    exactly the one asset). That matters because retoc cannot unpack patch containers, and since
    the October patches about half of MarvelGAS, most hero-ability VFX among it, lives in them —
    UAssetTool is the only extractor those assets have.

    Long batches go through the patterns-FILE form the tool also accepts. 500 paths is ~40 KB of
    command line and Windows caps at ~32 KB, so a large import would otherwise fail on the
    argument list rather than on anything real.
    """
    rels = {str(g).replace("\\", "/") for g in game_rels if g}
    pats = sorted(pak_game_path(g) if is_plugin_asset(g) else g for g in rels)
    if not pats:
        return []
    if sum(len(x) + 1 for x in pats) > 8000:
        # Per thread: two large batches at once must not overwrite each other's pattern list.
        fp = os.path.join(_CACHE, f"_uat_filter-{os.getpid()}-{threading.get_ident()}.txt")
        os.makedirs(_CACHE, exist_ok=True)
        with open(fp, "w", encoding="utf-8") as f:
            f.write("\n".join(pats) + "\n")
        return ["--filter", os.path.abspath(fp)]
    return ["--filter"] + pats


def _note_mip_attempt(game_rel, base):
    """After an extraction: if the paks claim a top mip we still do not have, stop asking for it."""
    if not base or os.path.exists(base + ".uptnl"):
        return
    try:
        from atelier.index import has_optional_mip
        if not has_optional_mip(game_rel):
            return
    except Exception:
        return
    import atelier.asset_cache as _ac
    _ac.mark(game_rel, mip_refreshed=True)
    print(f"  [warn] {game_rel}: the paks hold an optional top mip but the extractor did not "
          f"produce one — keeping the largest mip it did (clear _cache to retry)",
          file=sys.stderr, flush=True)


def ensure_work_base(game_rel,prefer_exact=False):
    """See _ensure_work_base. Serialised per asset: the viewport, Model Studio and an export often
    ask for the same texture at once, and two extractions of one asset into the same folder were
    both slow and liable to read each other's half-written files. The second caller now waits and
    takes the first one's cached result."""
    from atelier.inflight import key_lock
    with key_lock("work", game_rel):
        return _ensure_work_base(game_rel, prefer_exact)


def prefetch_exact(game_rels, *, for_export=False):
    """Fetch uncached assets together before a loop of individual ensure_work_base calls.

    Use retoc first for exact model reads. Export uses the same reader as individual
    texture injection and stages each batch outside the work cache.

    Best effort: anything this misses is extracted by ensure_work_base exactly as before, which
    also still performs the staleness checks for assets that were already cached."""
    from atelier.added_assets import source_base
    todo = []
    for gr in dict.fromkeys(g for g in (game_rels or []) if g):
        if for_export and is_plugin_asset(gr):
            continue  # Keep the plugin mount's individual disambiguation.
        if source_base(gr):
            continue
        if cached_work_base(gr):
            continue
        todo.append(gr)
    if len(todo) < 2:
        return {}
    # Hold every asset's lock (sorted, so two prefetches cannot deadlock) so a viewport request for
    # one of them waits for this batch instead of extracting the same files underneath it.
    from contextlib import ExitStack
    from atelier.inflight import key_lock
    with ExitStack() as held:
        for gr in sorted(todo, key=str.lower):
            held.enter_context(key_lock("work", gr))
        if for_export:
            from atelier import jobs
            # A viewport request may have populated the cache while we waited.
            # Match stage_inject's reader (UAssetTool on Windows, retoc on
            # Linux) and publish only files from a successful staged extraction.
            missing = [gr for gr in todo if not cached_work_base(gr)]
            if len(missing) < 2:
                return {}
            with jobs.cancellable_lock(_model_extract_lock):
                found = extract_many(missing, stage_output=True)
            for gr, stem in found.items():
                _note_mip_attempt(gr, stem)
            return found
        return _prefetch_locked(todo)


def _prefetch_locked(todo):
    import atelier.asset_cache as _ac
    from atelier.tools import container_retoc
    RETOC = container_retoc()
    found = {}
    if os.path.isfile(RETOC):
        try:
            found = extract_via_retoc(todo)
        except PublicationRecoveryError:
            raise
        except Exception as e:
            print(f"  [warn] batched retoc extract failed: {e}", file=sys.stderr, flush=True)
    # Without retoc (or for what it missed, e.g. patch containers) one UAssetTool legacy extract
    # with every full path as a filter replaces one ~15s container scan per asset. Plugin assets
    # stay with the per-asset path, which knows how to disambiguate them.
    rest = [g for g in todo if g not in found and not is_plugin_asset(g)]
    if len(rest) >= 2 and not prefers_retoc():
        found.update(_extract_legacy(rest, serial=True))
    if found:
        _ac.record_many([(gr, stem, pak or "", pfx or "") for gr, (stem, pak, pfx) in found.items()])
        for gr, (stem, _pak, _pfx) in found.items():
            _note_mip_attempt(gr, stem)
    return {gr: stem for gr, (stem, _pak, _pfx) in found.items()}


def _ensure_work_base(game_rel,prefer_exact=False):
    """Extracted .uasset stem (no ext) under WORK_IMPORT_ROOT, extracting from the paks on a miss.
    Returns None if the asset isn't in the game at all. Model Studio requests
    exact container/path extraction first to avoid repeated full-game scans and
    basename collisions; a required legacy fallback runs one at a time."""
    from atelier.added_assets import source_base
    added = source_base(game_rel)
    if added:
        return added
    import atelier.asset_cache as _ac
    cached = _ac.get(game_rel)
    if cached:
        cb  = cached.get("cache_path") or ""
        cache_exists = _work_asset_exists(game_rel, cb)
        rec = (cached.get("pak") or "").lower()
        _cp, pak, _pfx = extract_info(game_rel)
        # Provenance check: the container the index names now vs the one this copy came from. They
        # differ exactly when a game patch has taken the asset over, and the cached bytes are then
        # the pre-patch ones -- the shape of "my materials broke after the update".
        stale_mip = missing_optional_mip(game_rel, cb)
        stale_source = bool(pak and cached.get("source_stamp") != _ac.source_stamp(pak))
        stale_mesh = _is_mesh(game_rel) and cached.get("extraction_version") != _ac.EXTRACTION_VERSION
        if cache_exists and (not rec or not pak or rec == pak.lower()) \
                and not stale_mip and not stale_source and not stale_mesh:
            return cb
        if stale_mip:
            print(f"  [warn] {game_rel}: cached before the HQ texture DLC (no .uptnl, and the paks "
                  f"now have one) — re-extracting", file=sys.stderr, flush=True)
            _purge_work(game_rel)
        elif stale_mesh:
            print(f"  [warn] {game_rel}: cached before mesh extraction was verified — re-extracting",
                  file=sys.stderr, flush=True)
            _purge_work(game_rel)
        elif stale_source or (rec and pak and rec != pak.lower()):
            print(f"  [warn] {game_rel}: cached from {rec}, index now says {pak.lower()} — re-extracting",
                  file=sys.stderr, flush=True)
            _purge_work(game_rel)      # the copy on disk is pre-patch too, not just the entry
        # Older tools sometimes emitted an unpredicted layout. Purge the
        # recorded copy too so find_extracted cannot rediscover stale bytes.
        if stale_mip or stale_source or stale_mesh or (rec and pak and rec != pak.lower()):
            cache_root = os.path.normcase(os.path.realpath(WORK_IMPORT_ROOT)) + os.sep
            if cb and os.path.normcase(os.path.realpath(cb)).startswith(cache_root):
                with _work_publication_scope(game_rel, cb):
                    for ext in _WORK_EXTS:
                        try: os.remove(cb + ext)
                        except FileNotFoundError: pass
        _ac.remove(game_rel)
    _purge_ambiguous(game_rel)
    # Full-path extract first wherever it applies: on Linux (UAssetTool cannot read containers
    # without Oodle) and for plugin assets anywhere (a basename cannot tell them from their twins).
    if prefer_exact or prefers_retoc() or is_plugin_asset(game_rel):
        hit = extract_via_retoc([game_rel]).get(game_rel)
        if hit:
            rb, pak, pfx = hit
            _ac.record(game_rel, rb, pak or "", pfx or "")
            _note_mip_attempt(game_rel, rb)
            return rb
        # Fall through to UAssetTool rather than giving up: retoc cannot currently extract from a
        # PATCH container ("FPackageId(...) has no path name entry"), which is ~5% of the index but
        # includes the most recently changed assets. On Windows UAssetTool covers those; on Linux it
        # reports the missing-Oodle reason, which is the honest answer rather than "not found".
    hit = _extract_legacy([game_rel], serial=prefer_exact, search=True).get(game_rel)
    if hit:
        base, pak, pfx = hit
        _ac.record(game_rel, base, pak or "", pfx or "")
        _note_mip_attempt(game_rel, base)
        return base
    return None

def decode_to_png(import_base, uasset_base):
    """Decode one extracted texture to import_base + '.png', preferring the largest SHIPPED mip.

    MR strips the top mip on big textures, so UAssetTool on its own can degrade to the 4x4 tail
    (see decode_dds); recover the real block data first and convert that, falling back to
    UAssetTool's decode. Leaves a .dds beside import_base as a by-product of the recovery, so
    callers that must not produce one (a PROJECT folder, where a .dds outranks the .png at inject
    time) should decode into a cache dir and copy only the .png out."""
    os.makedirs(os.path.dirname(import_base), exist_ok=True)
    from atelier.handlers import hdr_texture
    if hdr_texture.extract_files(import_base, uasset_base):
        return import_base + '.png'
    out_png = import_base + ".png"
    dds = None
    try:
        dds = decode_dds(import_base, uasset_base)
    except Exception as e:
        print(f"  [warn] decode_dds failed for {os.path.basename(import_base)}: {e}", file=sys.stderr)
    if dds and os.path.exists(dds):
        try:
            from PIL import Image
            Image.open(dds).convert("RGBA").save(out_png)
        except Exception as e:
            print(f"  [warn] dds->png failed for {os.path.basename(import_base)}: {e}", file=sys.stderr)
    if not os.path.exists(out_png):
        decode_png(import_base, uasset_base)
    return out_png if os.path.exists(out_png) else None

# ── per-texture export options ────────────────────────────────────────────────
# Three requests that all land on the same call (inject_texture) and were each answered with "you
# need UE for that":
#   #20 ch3rr13 + hobbyr34 — NoMipMaps / texture group. UAssetTool already takes `--no-mips`
#       (Mode A: one inline mip, no .ubulk); the texture GROUP is an ordinary LODGroup enum on the
#       export, so it is a to_json/from_json edit on the asset we just injected.
#   #21 norskpl — duplicate UI textures into Marvel_LQ, so an LQ-quality client sees the edit too.
#   #22 pushingpetals — remove a texture rather than replace it.
#
# On #22, plainly: a mod pak CANNOT delete an asset. It can only override one. "Remove" therefore
# means shipping a fully transparent texture over it, which is what people do by hand today — so
# the option is named for what it does (blank) rather than for what it is wished to be.

# Offered in the UI; anything else the user's asset already declares is preserved rather than
# forced onto this list. TEXTUREGROUP_UI is the one that matters for the request (UI textures
# being mip-blurred), the rest are here so a character/VFX texture can be put back.
TEXTURE_GROUPS = ("TEXTUREGROUP_Character", "TEXTUREGROUP_CharacterNormalMap",
                  "TEXTUREGROUP_CharacterSpecular", "TEXTUREGROUP_UI", "TEXTUREGROUP_Effects",
                  "TEXTUREGROUP_EffectsNotFiltered", "TEXTUREGROUP_World",
                  "TEXTUREGROUP_WorldNormalMap", "TEXTUREGROUP_Skybox")


def texture_props(work_base):
    """{lod_group, filter, srgb} as the vanilla asset declares them, or {} if it can't be read.

    The UI needs the CURRENT texture group to show as the starting value — offering a dropdown
    that defaults to something the asset isn't is how a user "sets" a group they already had and
    ships a changed asset for no reason."""
    out_dir = os.path.join(_CACHE, "texprops")
    os.makedirs(out_dir, exist_ok=True)
    jp = os.path.join(out_dir, os.path.basename(work_base) + ".json")
    try:
        if os.path.exists(jp):
            os.remove(jp)
        uat(["to_json", os.path.abspath(work_base + ".uasset"), USMAP, os.path.abspath(out_dir)])
        import json as _json
        d = _json.load(open(jp, encoding="utf-8-sig"))
        ex = d["Exports"][0]
        props = ex.get("Data") or ex.get("Value") or []
        got = {}
        for pr in props:
            if pr.get("Name") == "LODGroup":   got["lod_group"] = pr.get("Value")
            elif pr.get("Name") == "Filter":   got["filter"]     = pr.get("Value")
            elif pr.get("Name") == "SRGB":     got["srgb"]       = pr.get("Value")
        return got
    except Exception as e:
        print(f"  [warn] texture_props failed for {os.path.basename(work_base)}: {e}",
              file=sys.stderr, flush=True)
        return {}


def set_texture_group(out_ua, group):
    """Rewrite an already-staged texture's LODGroup in place. Returns True if it was changed.

    Deliberately a SECOND pass over inject_texture's output rather than an edit of the vanilla
    asset before injection: injection is the step that rebuilds the mip chain and the bulk files,
    so anything done before it is thrown away. from_json writes only .uasset/.uexp, which is why
    this can run over a staged asset at all — the .ubulk/.uptnl beside it are left exactly as
    inject_texture wrote them, and the mips still resolve (verified end to end: inject -> set
    group -> extract_texture returns the same 1024x1024 image with the new group in its JSON).
    """
    if not group or group not in TEXTURE_GROUPS:
        return False
    import json as _json
    work = os.path.join(_CACHE, "texgroup")
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work, exist_ok=True)
    stem = os.path.basename(out_ua)[:-7]
    uat(["to_json", os.path.abspath(out_ua), USMAP, os.path.abspath(work)])
    jp = os.path.join(work, stem + ".json")
    if not os.path.exists(jp):
        raise RuntimeError("texture group: to_json produced no JSON")
    d = _json.load(open(jp, encoding="utf-8-sig"))
    ex = d["Exports"][0]
    props = ex.get("Data") or ex.get("Value") or []
    hit = next((pr for pr in props if pr.get("Name") == "LODGroup"), None)
    if hit is None:
        # The property is only serialised when it differs from the class default, so a texture
        # sitting on the default group has no LODGroup entry to edit. Say so instead of appending
        # a property whose wrapper type we would be guessing at.
        raise RuntimeError("this texture does not serialise a LODGroup, so it cannot be retargeted")
    if hit.get("Value") == group:
        return False
    hit["Value"] = group
    with open(jp, "w", encoding="utf-8") as fh:
        _json.dump(d, fh)
    tmp_ua = os.path.join(work, "out", stem + ".uasset")
    os.makedirs(os.path.dirname(tmp_ua), exist_ok=True)
    uat(["from_json", os.path.abspath(jp), os.path.abspath(tmp_ua), USMAP])
    if not os.path.exists(tmp_ua):
        raise RuntimeError("texture group: from_json produced no uasset")
    for ext in (".uasset", ".uexp"):                  # NOT .ubulk/.uptnl — those stay as injected
        src = tmp_ua[:-7] + ext
        if os.path.exists(src):
            shutil.copyfile(src, out_ua[:-7] + ext)
    return True


# Which pixel formats carry a real alpha channel. This decides whether "blank" can mean INVISIBLE
# or only BLACK, and it is not a detail: inject_texture keeps the base asset's pixel format, so a
# fully transparent PNG injected into a DXT1 texture comes back opaque black (measured on
# T_1050103_Body_01_D). Shipping that as "removed" would be the same trap thetruedaveed fell into
# from the other side — a black image that still renders — so the app has to say which of the two
# it is about to do rather than promise transparency it cannot deliver.
_ALPHA_FORMATS = {"DXT5", "BC3", "DXT3", "BC2", "BC7", "B8G8R8A8", "R8G8B8A8", "A8R8G8B8", "A8",
                  "FloatRGBA", "A16B16G16R16"}


def texture_format(work_base):
    """The pixel format UE declares for this texture ('DXT1', 'BC7', …), or '' if unreadable."""
    try:
        return _tex_info(work_base)[2] or ""
    except Exception:
        return ""


def format_has_alpha(fmt):
    """Whether a texture in this format can be made transparent at all."""
    return (fmt or "") in _ALPHA_FORMATS


def blank_png(out_png, size):
    """A fully transparent RGBA PNG — the only thing a mod pak can do that reads as "removed"."""
    from PIL import Image
    os.makedirs(os.path.dirname(out_png), exist_ok=True)
    w, h = size
    Image.new("RGBA", (max(1, int(w)), max(1, int(h))), (0, 0, 0, 0)).save(out_png)
    return out_png


def texture_size(game_rel, work_base=None):
    """(w, h) for a texture: the project PNG's size if it has one, else what the asset declares.

    The project copy wins because it is what the user is looking at — blanking a texture they have
    been painting at 2048 should not quietly ship a 4096 one because that is the size in a header
    whose top mip the game strips (see decode_dds)."""
    for base in (project_base(game_rel), project_base_legacy(game_rel)):
        png = base + ".png"
        if os.path.exists(png):
            try:
                from PIL import Image
                with Image.open(png) as im:
                    return im.size
            except Exception:
                pass
    if work_base:
        w, h, _fmt = _tex_info(work_base)
        if w and h:
            return (w, h)
    return (1024, 1024)


def _stock_diffuse(game_rel, work_base):
    """Block reuse requires a current exact source, even on a legacy cache hit."""
    from atelier import asset_cache
    from atelier.index import index_lookup
    if not game_rel.startswith('Characters/') or not game_rel.endswith('_D'):
        return False
    source = asset_cache.get(game_rel) or {}
    pak = source.get('pak')
    stamp = source.get('source_stamp')
    path = game_rel + '.uasset'
    prefix = 'Marvel/Content/Marvel/'
    return bool(pak and isinstance(stamp, list) and all(stamp)
                and source.get('cache_path') == work_base and source.get('pfx') == prefix
                and index_lookup().get(path.lower()) == (path, pak, prefix)
                and stamp == asset_cache.source_stamp(pak))


def stage_inject(stage, game_rel, opts=None):
    """Stage one texture: inject the edited PNG into the vanilla .uasset via UAssetTool.
    Staged file is placed at the pak game path so create_mod_iostore packs it correctly.

    opts (from project_meta.get_asset_opts) may carry:
      blank      - ship a fully transparent texture instead of the edited PNG (#22)
      no_mips    - single inline mip instead of the full chain (#20); defaults on for UI only
      lod_group  - retarget the texture's LODGroup (#20)
      lq_twin    - also stage the Marvel_LQ copy, when this install has that mount (#21)
    """
    from atelier.project_meta import effective_asset_opts
    opts = effective_asset_opts(opts, game_rel)
    # Prefer the unique subfolder path; fall back to a legacy flat png if that's where it already lives.
    import_base = project_base(game_rel)
    if not os.path.exists(import_base + ".png") and os.path.exists(project_base_legacy(game_rel) + ".png"):
        import_base = project_base_legacy(game_rel)
    # Export must work after the disposable extraction cache was cleared, and
    # must use the same provenance/mip checks as import after a game update.
    work_base = ensure_work_base(game_rel)
    if not work_base or not os.path.exists(work_base + ".uasset"):
        raise RuntimeError(missing_reason(game_rel, "texture"))
    from atelier.handlers import hdr_texture
    if hdr_texture.candidate(work_base):
        return hdr_texture.stage(stage, game_rel, work_base, import_base, opts)
    blank_note = ""
    if opts.get("blank"):
        # Generated fresh into the cache, never into the project: the project PNG is the user's
        # artwork, and blanking is an EXPORT choice they can switch off again without having lost it.
        src = blank_png(project_base(game_rel, os.path.join(_CACHE, "blank")) + ".png",
                        texture_size(game_rel, work_base))
        fmt = texture_format(work_base)
        blank_note = ("blanked" if format_has_alpha(fmt)
                      else f"blanked to opaque black — {fmt or 'this format'} has no alpha channel")
    else:
        # An authored DDS still wins. The ordinary injector decodes that input and
        # regenerates mips, so it must never be treated as a stock PNG edit.
        src = import_base + ".dds"
        if not os.path.exists(src):
            src = import_base + ".png"
            if not os.path.exists(src):
                os.makedirs(os.path.dirname(import_base), exist_ok=True)
                decode_png(import_base, work_base)
                if not os.path.exists(src):
                    raise RuntimeError("PNG missing and decode failed — re-import this texture")
    pak_gr = pak_game_path(game_rel)
    out_ua = os.path.join(stage, *pak_gr.split("/")) + ".uasset"
    print(f"[stage_inject] {game_rel}: pak_game_path={pak_gr}  src={os.path.basename(src)}  stage_ua={out_ua}",
          file=sys.stderr, flush=True)
    os.makedirs(os.path.dirname(out_ua), exist_ok=True)
    args = ["inject_texture", os.path.abspath(work_base + ".uasset"), os.path.abspath(src),
            os.path.abspath(out_ua), "--usmap", USMAP]
    from atelier.added_assets import record as added_record
    added = added_record(game_rel)
    if opts.get("no_mips"):
        args.append("--no-mips")
    elif not added and not any(opts.values()) and src.endswith('.png') and _stock_diffuse(game_rel, work_base):
        args.append("--preserve-dxt1")
    r = uat(args)
    if r.returncode or not os.path.isfile(out_ua) or not os.path.getsize(out_ua):
        raise RuntimeError("inject failed: " + (((r.stderr or "") + (r.stdout or "")).strip()[-200:] or "unknown"))
    notes = []
    group_changed = False
    if opts.get("no_mips"):
        notes.append("no mips")
    if opts.get("lod_group"):
        # A failure here must not take the texture edit down with it: the injected asset is already
        # correct and shippable, the group is an extra the user asked for. Report, keep the texture.
        try:
            if set_texture_group(out_ua, opts["lod_group"]):
                group_changed = True
                notes.append(opts["lod_group"].replace("TEXTUREGROUP_", "group "))
        except Exception as e:
            print(f"  [warn] {game_rel}: texture group not applied: {e}", file=sys.stderr, flush=True)
            notes.append("texture group FAILED: %s" % e)
    if (added and added['file_type'] == 'texture') or group_changed:
        from atelier.handlers.custom_texture import repair_export_tail
        with tempfile.TemporaryDirectory(prefix='texture-tail-') as scratch:
            repair_export_tail(out_ua, scratch)
    if opts.get("lq_twin"):
        n = stage_lq_twin(stage, game_rel, out_ua)
        notes.append("+Marvel_LQ copy" if n else "no Marvel_LQ mount in these paks")
    name = os.path.basename(game_rel)
    if blank_note:
        notes.insert(0, blank_note)
    return name + (" (" + ", ".join(notes) + ")" if notes else "")


def stage_lq_twin(stage, game_rel, staged_ua):
    """Copy an already-staged asset to its Marvel_LQ path as well. Returns True if it was staged.

    norskpl's ask (#21): a client running low texture quality loads the Marvel_LQ copy, so a mod
    that only overrides the HQ one does nothing for it. The copy is the same injected bytes at the
    other mount path — the LQ asset is a lower-res twin, not a different asset, and an override
    replaces it whole.

    Returns False, and stages nothing, when the install has no Marvel_LQ mount. That is the case on
    a current install (checked on build 3870120: zero Marvel_LQ paths in any of the 21 containers),
    and staging into a mount the game does not have would only pad the mod with a path nothing ever
    looks up."""
    from atelier.index import has_lq_mount, lq_counterpart, is_lq
    if is_lq(game_rel) or not has_lq_mount():
        return False
    lq_pak = pak_game_path(lq_counterpart(game_rel))
    dst = os.path.join(stage, *lq_pak.split("/")) + ".uasset"
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    for ext in _WORK_EXTS:
        src = staged_ua[:-7] + ext
        if os.path.exists(src):
            shutil.copyfile(src, dst[:-7] + ext)
    return True


_build_lock = threading.Lock()  # legacy staging helpers still share scratch filenames


def review_export(items, *, imported=None):
    """Inspect the actual selection only when Review mod asks for it."""
    from atelier.handlers.export_dependencies import Selection
    return Selection(items, imported=imported).report()


def verify_review(items, check):
    """Recheck the same saved edits just before publishing a profile batch."""
    from atelier.handlers.export_dependencies import Selection
    Selection(items, publish=True).require(check)


def _output_versions(directory, names):
    """Guard the gap while validating inputs, including newly appearing and obsolete files."""
    from atelier import index
    from atelier.mod_inputs import _regular_file, replacement_names
    versions = {}
    try:
        for name in replacement_names(directory, names):
            path = os.path.join(directory, name)
            try:
                info = os.lstat(path)
            except FileNotFoundError:
                versions[name] = None
                continue
            if not _regular_file(info) or info.st_nlink != 1:
                raise ValueError('Choose an export filename without linked files or folders.')
            size, mtime, identity = index.file_stamp(path, info)
            if identity is None:
                from hashlib import file_digest
                with open(path, 'rb') as stream:
                    identity = file_digest(stream, 'sha256').digest()
            versions[name] = (size, mtime, identity)
        return os.path.normcase(os.path.realpath(directory)), versions
    except OSError as error:
        raise ValueError('The export files could not be checked. Review the filename again.') from error


def build_mod(mod_name, tex_items, mat_items, out_dir, force=True, curve_items=None, vfx_items=None,
              mesh_items=None, asset_opts=None,
              *, audio_items=None, private_output=False, before_replace=None, relay_assets=False,
              dependency_check=None):
    """Build privately, validate every container, then publish with rollback.

    Profile batches use private output because they publish together after all builds.
    """
    from atelier import jobs
    jobs.checkpoint()
    if (not mod_name or os.path.basename(mod_name) != mod_name or mod_name in (".", "..")
            or any(c in mod_name for c in '/\\:*?"<>|')):
        return {"ok": False, "error": "invalid mod name"}
    if not _build_lock.acquire(blocking=False):
        return {"ok": False, "error": "Another mod build is in progress; try again when it finishes."}
    work = None
    try:
        from atelier.handlers.export_dependencies import Selection
        groups = {'texture': tex_items, 'material': [row['game_rel'] for row in mat_items],
                  'curve': [row['game_rel'] for row in curve_items or []], 'vfx': vfx_items,
                  'mesh': mesh_items, 'audio': audio_items}
        paths = [p for group in groups.values() for p in group or []]
        kinds = {p: kind for kind, group in groups.items() for p in group or []}
        selection = Selection(paths, kinds=None if dependency_check is not None or private_output else kinds)
        try:
            selection.require(dependency_check if dependency_check is not None else selection.check)
        except ValueError as error:
            return {'ok': False, 'error': str(error), 'issues': selection.issues, 'skipped': []}
        if selection.reviewed:
            selection.critical.update(groups['material'])
            for path, kind in kinds.items():
                expected = selection.kinds[path]
                if ((kind != expected and (kind, expected) != ('vfx', 'widget'))
                        or (asset_opts or {}).get(path, {}) != selection.options.get(path, {})):
                    raise ValueError('The export options changed. Review the mod again.')
        os.makedirs(_CACHE, exist_ok=True)
        work = jobs.build_workspace(_CACHE)
        staged_out = os.path.join(work, "output")
        os.makedirs(staged_out)
        result = _build_mod_staged(mod_name, tex_items, mat_items, staged_out, force,
                                   curve_items, vfx_items,
                                   mesh_items, asset_opts, stage_dir=os.path.join(work, "assets"),
                                   audio_items=audio_items, relay_assets=relay_assets, selection=selection)
        if not result.get("ok"):
            return result
        audio_paks = result.get("audio_mods", [])
        paks = dict.fromkeys([result["pak"], *audio_paks])
        sources = []
        for pak in paks:
            if pak in audio_paks:
                sources.append(pak)  # Wwise edits are loose PAKs without IoStore companions.
            else:
                sources.extend(container_files(pak[:-4]))
        jobs.checkpoint()
        if not private_output:
            if relay_assets:
                jobs.export_phase("publish")
            jobs.begin_publication()
        from atelier.mod_inputs import publish_mod
        names = [os.path.basename(path) for path in sources]
        destination = _output_versions(out_dir, names)
        def verify():
            if before_replace is not None:
                before_replace()
            elif set(destination[1]) != set(names):
                # An input guard cannot consent to removing unreviewed loose-PAK companions.
                raise ValueError('Existing mod companions need a separate filename. Choose Keep both or a new name.')
            selection.recheck()
            if _output_versions(out_dir, names) != destination:
                raise ValueError('The export files changed. Review the filename again before exporting.')
        result["artifacts"] = publish_mod(sources, out_dir, before_replace=verify,
                                          verify_inputs=selection.recheck)
        if private_output:
            result['dependency_check'] = selection.check
        result["pak"] = os.path.join(os.path.abspath(out_dir), os.path.basename(result["pak"]))
        result["audio_mods"] = [os.path.join(os.path.abspath(out_dir), os.path.basename(p))
                                for p in result.get("audio_mods", [])]
        return result
    except Exception as e:
        return {"ok": False, "error": str(e)}
    finally:
        if work:
            shutil.rmtree(work, ignore_errors=True)
        _build_lock.release()


def _staged_packages(private, stage):
    """Only promote ordinary package files, with an exact header for each sidecar."""
    root = Path(private)
    files, packages, stems = [], set(), set()
    for path in root.rglob('*'):
        if path.is_symlink() or path.is_junction():
            raise ValueError('The built package contains a linked file or folder.')
        if not path.is_file() or path.suffix.lower() not in _WORK_EXTS:
            continue
        stat = path.stat()
        if path.suffix not in _WORK_EXTS or stat.st_nlink != 1:
            raise ValueError('The built package contains an invalid or linked file.')
        relative = path.relative_to(root)
        stem = relative.with_suffix('').as_posix()
        stems.add(stem)
        if path.suffix == '.uasset':
            if not stat.st_size:
                raise ValueError('A built package is empty.')
            packages.add(stem)
        files.append((path, Path(stage)/relative))
    if not packages:
        raise ValueError('No package was produced.')
    if stems != packages or len({p.casefold() for p in packages}) != len(packages):
        raise ValueError('The built package contains an unmatched companion or a duplicate name.')
    return packages, files


def _build_mod_staged(mod_name, tex_items, mat_items, out_dir, force=True, curve_items=None, vfx_items=None,
                      mesh_items=None, asset_opts=None,
                      stage_dir=None, audio_items=None, relay_assets=False, *, selection):
    """Pack texture edits (inject) + material/curve param edits + Niagara curve edits +
    Blender mesh edits into one mod. tex_items: [game_rel];
    mat_items: [{game_rel, colors, scalars}]; curve_items: [{game_rel, edits}];
    vfx_items/mesh_items: [game_rel] (edits come from the sidecar / .blend).
    asset_opts: {game_rel: opts} per-asset export options — see project_meta.get_asset_opts."""
    from atelier.handlers.material import stage_material
    from atelier.handlers.curve import stage_curve
    from atelier.handlers.vfx import stage_vfx
    from atelier import jobs
    asset_opts = asset_opts or {}
    out_dir = os.path.abspath(out_dir); stem = f"{mod_name}_9999999_P"; base = os.path.join(out_dir, stem)
    stage = stage_dir
    os.makedirs(stage)
    applied, skipped = [], []
    if relay_assets:
        jobs.export_phase("build")
    # A model uploaded with its material bundle must keep those dependencies even
    # when a caller builds only the mesh row. The material builder includes each
    # content-addressed custom texture beside the edited material package.
    mat_items=list(mat_items)
    selected_materials={row['game_rel'] for row in mat_items}
    for material_rel in sorted(selection.bundled - selected_materials):
        mat_items.append({'game_rel': material_rel})
    # Mesh staging exports geometry only. Texture injection reads the project
    # PNGs the artist saved separately in Blender or their image editor.
    applied_paths = []
    failed = set()
    promoted = set()

    def stage_one(gr, kind, encode, *args, failure='', **kwargs):
        # A converter can write a package, sidecars and LQ copies before failing
        # validation. Nothing in this directory is visible to the packer yet.
        with tempfile.TemporaryDirectory(prefix='item-', dir=os.path.dirname(stage)) as private:
            try:
                label = encode(private, gr, *args, **kwargs)
                actual, files = _staged_packages(private, stage)
                if selection.reviewed or kind in ('mesh', 'mat') or gr in selection.critical:
                    if kind == 'dye-off':
                        from atelier.handlers.dye import dye_off_target
                        expected = {pak_game_path(dye_off_target(gr))}
                    else:
                        expected = {pak_game_path(p) for p in {gr} | selection.custom.get(gr, set())}
                    if kind == 'tex' and (asset_opts.get(gr) or {}).get('lq_twin'):
                        from atelier.index import has_lq_mount, is_lq, lq_counterpart
                        if not is_lq(gr) and has_lq_mount():
                            expected.add(pak_game_path(lq_counterpart(gr)))
                    if actual != expected:
                        raise RuntimeError('The built packages differ from the reviewed selection.')
                names = {p.casefold() for p in actual}
                if promoted & names or any(target.exists() for _, target in files):
                    raise RuntimeError('Another selected edit already writes this package.')
            except Exception as error:
                skipped.append(f"{os.path.basename(gr)}: {failure}{error}")
                if kind != 'dye-off':
                    failed.add(gr)
                return False
            jobs.checkpoint()
            # A failed promotion aborts the whole private build. It must never
            # be downgraded to a skip after part of the package has moved.
            for path, target in files:
                target.parent.mkdir(parents=True, exist_ok=True)
                os.replace(path, target)
            promoted.update(names)
            applied.append(kind + ' ' + label)
            if gr not in applied_paths:
                applied_paths.append(gr)
            return True

    def encode_mesh(private, gr):
        from atelier.handlers.meshedit import stage_mesh
        info = stage_mesh(gr, private)
        lods = len(info.get('visibility') or info['applied'])
        detail = 'unchanged' if info.get('unchanged') and not info.get('visibility') else f'{lods} LODs'
        return f"{os.path.basename(gr)} ({detail}" + ('; hidden sections' if info.get('visibility') else '') + ')'

    def asset_start(label, kind, path):
        # Publish only a real start. Validation/promotion still controls the
        # applied_paths receipt; a piece arriving isn't proof of a saved edit.
        extras = {"export_asset": (kind, path)} if relay_assets else {}
        jobs.progress(label + os.path.basename(path), **extras)

    for gr in (mesh_items or []):
        asset_start("Building mesh ", "mesh", gr)
        stage_one(gr, 'mesh', encode_mesh)
    # Bound the extraction workspace and lock set. Every texture still goes
    # through ensure_work_base for source stamps, optional mips and misses.
    texture_batch = 8
    for i, game_rel in enumerate(tex_items):
        asset_start("Encoding texture ", "texture", game_rel)
        if mat_items and selection.reviewed and i % texture_batch == 0 and i + 1 < len(tex_items):
            try:
                prefetch_exact(tex_items[i:i+texture_batch], for_export=True)
            except PublicationRecoveryError:
                raise
            except (OSError, RuntimeError, ValueError) as error:
                print(f"  [warn] texture prefetch failed: {error}", file=sys.stderr, flush=True)
        stage_one(game_rel, 'tex', stage_inject, asset_opts.get(game_rel))
    verified_imports = {}
    for m in mat_items:
        gr = m["game_rel"]
        asset_start("Building material ", "material", gr)
        # Validate texture links against the successfully promoted packages.
        # All new material files stay isolated until their own readback passes.
        if not stage_one(gr, 'mat', stage_material, m.get("colors", {}), m.get("scalars", {}),
                         dependency_stage=stage, reviewed_origin=selection.material_origin,
                         verified_imports=verified_imports):
            continue
        if (asset_opts.get(gr) or {}).get("dye_off"):
            from atelier.handlers.dye import stage_dye_off
            stage_one(gr, 'dye-off', stage_dye_off, failure='dye overlay not disabled: ')
    if missing := sorted(failed & selection.critical):
        return {'ok': False, 'skipped': skipped,
                'error': 'A required edit failed to build. Check ' + ', '.join(missing)
                         + ' and review the mod again. ' + ' '.join(skipped)}
    for c in (curve_items or []):
        jobs.progress("Building curve " + os.path.basename(c["game_rel"]))
        stage_one(c["game_rel"], 'curve', stage_curve, c.get("edits", {}))
    for gr in (vfx_items or []):
        jobs.progress("Building VFX " + os.path.basename(gr))
        stage_one(gr, 'vfx', stage_vfx)
    staged_any = bool(applied)   # anything that must go through create_mod_iostore (small assets)
    audio_out = []
    if audio_items:
        if relay_assets:
            jobs.export_phase("pack")
        jobs.progress("Packing Wwise audio mod…")
        from atelier.handlers.audio import build_audio_pak
        audio_pak_name = f"{mod_name}_Audio_9999999_P.pak" if staged_any else f"{mod_name}_9999999_P.pak"
        ares = build_audio_pak(audio_items, os.path.join(out_dir, audio_pak_name))
        skipped.extend(ares.get("skipped") or [])
        if ares.get("ok") and ares.get("pak"):
            audio_out.append(ares["pak"])
            applied.extend(ares.get("applied") or [])
            applied_paths.extend(ares.get("applied_paths") or (audio_items if not ares.get("skipped") else []))
    if not applied:
        return {"ok": False, "error": "nothing staged: " + "; ".join(skipped), "skipped": skipped}
    os.makedirs(out_dir, exist_ok=True)
    if staged_any:
        if relay_assets:
            jobs.export_phase("pack")
        jobs.progress("Packing mod containers…")
        packed = uat(["create_mod_iostore", os.path.abspath(base), os.path.abspath(stage), "--usmap", USMAP])
        if not packed or packed.returncode or not os.path.isfile(base + ".utoc"):
            return {"ok": False, "error": "create_mod_iostore failed", "skipped": skipped}
    pak = (base + ".pak") if staged_any else (audio_out[0] if audio_out else base + ".pak")
    return {"ok": True, "applied": applied, "applied_paths": applied_paths,
            "skipped": skipped, "pak": pak, "audio_mods": audio_out}

# ── CLI commands ───────────────────────────────────────────────────────────────

def cmd_list(arg):
    check_prereqs(need_tool=False)
    arg     = arg.replace("\\", "/")
    skin_id, _, subpath = arg.partition("/")
    entries = skin_entries(skin_id)
    if not entries:
        print(f"No entries found for skin {skin_id}"); return
    if subpath:
        entries = filter_subpath(entries, skin_id, subpath)
    if not entries:
        print(f"No entries matched under {arg!r}"); return
    seen = set()
    for p, _ in sorted(entries, key=lambda x: x[0].lower()):
        line = f"{skin_id}/{skin_rel(p, skin_id)}"
        if line not in seen:
            seen.add(line); print(line)

def cmd_import(arg):
    check_prereqs()
    import atelier.asset_cache as _ac
    arg     = arg.replace("\\", "/")
    skin_id, _, subpath = arg.partition("/")
    entries = skin_entries(skin_id)
    if not entries:
        print(f"No entries found for skin {skin_id}"); return
    if subpath:
        entries = filter_subpath(entries, skin_id, subpath)
    if not entries:
        print(f"No entries matched {arg!r}"); return

    game_rels = []
    seen = set()
    for p, _ in entries:
        sr = skin_rel(p, skin_id)
        if sr.lower().endswith(".uasset"): sr = sr[:-7]
        gr = game_rel_for_skin(skin_id, sr)
        if gr.lower() not in seen:
            seen.add(gr.lower()); game_rels.append(gr)

    print(f"  Extracting {len(game_rels)} asset(s) from game via UAssetTool...", file=sys.stderr)
    os.makedirs(WORK_IMPORT_ROOT, exist_ok=True)
    r = uat(["extract_iostore_legacy", PAKS, os.path.abspath(WORK_IMPORT_ROOT)] + uat_filter(game_rels))
    if "Extraction complete" not in (r.stdout or ""):
        print(f"  [warn] extract: {((r.stderr or '') + (r.stdout or '')).strip()[-300:]}", file=sys.stderr)

    cache_entries = []
    for gr in game_rels:
        cp, pak, pfx = extract_info(gr)
        if cp: cache_entries.append((gr, cp, pak, pfx))
    _ac.record_many(cache_entries)

    decode_flat(game_rels, IMPORT_ROOT)

    n_png = sum(1 for gr in game_rels
                if os.path.exists(project_base(gr, IMPORT_ROOT) + ".png"))
    print(f"Extracted {len(game_rels)} asset(s), decoded {n_png} PNG -> {IMPORT_ROOT}")

def _split_glob_prefix(prefix):
    if "/" in prefix:
        d, f = prefix.rsplit("/", 1)
        return d, f
    return "", prefix

def expand_export_args(args):
    """Resolve export args to [(game_rel_no_ext, display_label), ...], expanding wildcards."""
    results = []
    for arg in args:
        arg = arg.replace("\\", "/")
        if os.path.isabs(arg):
            abs_arg = arg.replace("/", os.sep)
            try:
                rel = os.path.relpath(abs_arg, WORK_IMPORT_ROOT)
                if not rel.startswith(".."):
                    arg = rel.replace("\\", "/")
                else:
                    arg = os.path.relpath(abs_arg, IMPORT_ROOT).replace("\\", "/")
            except ValueError:
                print(f"  [warn] path not under import roots: {arg}", file=sys.stderr); continue
        noext = arg[:-7] if arg.lower().endswith(".uasset") else arg
        if re.match(r"^\d{7}(/|$)", noext):
            skin_id  = noext[:7]
            tex_part = noext[8:] if len(noext) > 8 else ""
            if not tex_part:
                print(f"  [warn] no texture path after skin_id in {arg!r}", file=sys.stderr); continue
            if "*" in tex_part:
                dir_part, file_prefix = _split_glob_prefix(tex_part.split("*")[0])
                import atelier.asset_cache as _ac
                cid      = char_id(skin_id)
                skin_pfx = f"characters/{cid.lower()}/{skin_id.lower()}/"
                for gr, info in _ac.iter_skin(cid, skin_id):
                    if not os.path.exists(info["cache_path"] + ".uasset"): continue
                    r = gr[len(skin_pfx):]
                    if dir_part and not r.lower().startswith(dir_part.lower()): continue
                    if file_prefix and not os.path.basename(r).lower().startswith(file_prefix.lower()): continue
                    results.append((gr, f"{skin_id}/{r}"))
            else:
                results.append((game_rel_for_skin(skin_id, tex_part), f"{skin_id}/{tex_part}"))
        else:
            if "*" in noext:
                dir_part, file_prefix = _split_glob_prefix(noext.split("*")[0])
                import atelier.asset_cache as _ac
                for gr, info in (_ac.iter_prefix(dir_part) if dir_part else _ac.iter_prefix("")):
                    if not os.path.exists(info["cache_path"] + ".uasset"): continue
                    if file_prefix and not os.path.basename(gr).lower().startswith(file_prefix.lower()): continue
                    results.append((gr, gr))
            else:
                results.append((noext, noext))
    seen = set(); out = []
    for item in results:
        if item[0] not in seen: seen.add(item[0]); out.append(item)
    return out

def cmd_export(mod_name, tex_args, out_dir, force):
    check_prereqs()
    pairs = expand_export_args(tex_args)
    if not pairs:
        print("No files resolved for export"); return

    out_dir  = os.path.abspath(out_dir)
    stem     = f"{mod_name}_9999999_P"
    existing = [fp for ext in (".pak", ".ucas", ".utoc")
                for fp in (os.path.join(out_dir, stem + ext),) if os.path.exists(fp)]
    if existing and not force:
        print(f"Mod '{stem}' already exists in {out_dir}.")
        try:   ans = input("Overwrite? [y/N] ").strip().lower()
        except EOFError: ans = ""
        if ans != "y":
            print("Aborted."); return
    result = build_mod(mod_name, [gr for gr, _label in pairs], [], out_dir, force=True)
    for skipped in result.get("skipped", []):
        print(f"  [warn] skipped: {skipped}", file=sys.stderr)
    if not result.get("ok"):
        raise RuntimeError(result.get("error", "Export failed"))
    print(f"Packed {len(result['applied'])} texture(s) -> {result['pak'][:-4]}.{{pak,ucas,utoc}}")
