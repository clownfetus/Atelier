"""Read exact stock FullSkin cut-outs from the mounted game, never from a project."""
from hashlib import sha256
from pathlib import Path
import re
import tempfile
import threading

from PIL import Image

from atelier import asset_cache, config, index, operations
from atelier.inflight import key_lock

_ROOT = 'UI/Textures/Show/Skin/FullSkin'
_MESH_FOLDER = re.compile(r'Characters/([0-9]{4})/([0-9]{7})/Meshes/?', re.I)
_DECODE_SLOTS = threading.BoundedSemaphore(2)
_MAX_EDGE = 1024
_GAME_CONTAINER = re.compile(r'(?:pakchunk[A-Za-z0-9_.-]*|Patch_-Windows_[0-9.]+_P)\.utoc', re.I)


def source(skin):
    if not isinstance(skin, str) or not re.fullmatch(r'[0-9]{7}', skin):
        return None
    exact = f'{_ROOT}/img_skin_{skin}_full.uasset'
    lookup = index.index_lookup()
    for path in (exact, 'Marvel_LQ/' + exact):
        hit = lookup.get(path.lower())
        # Non-game packages copied into Paks can shadow an indexed path.
        # In that case do not present the override as the game original.
        if hit and _GAME_CONTAINER.fullmatch(hit[1]):
            return hit
    return None


def url(skin):
    return f'/api/catalogue/fullskin/{skin}' if source(skin) else None


def mesh_folder_cover(path):
    match = _MESH_FOLDER.fullmatch(path.replace('\\', '/'))
    return url(match[2]) if match and match[2].startswith(match[1]) else None


def _decode_original(game_rel, container, scratch):
    from atelier.handlers.texture import decode_to_png, ensure_work_base
    # The normal extraction pipeline may also resolve user-added assets. Only
    # accept a cached extraction recorded against the current indexed container.
    stamp = asset_cache.source_stamp(container)
    base = ensure_work_base(game_rel, prefer_exact=True)
    extraction = asset_cache.get(game_rel) or {}
    if (not base or extraction.get('cache_path') != base
            or (extraction.get('pak') or '').casefold() != container.casefold()
            or extraction.get('source_stamp') != stamp
            or asset_cache.source_stamp(container) != stamp):
        return None
    return decode_to_png(str(scratch / 'original'), base)


def render(skin):
    """Return (cached lossless WebP, exact asset stem, container) or None."""
    with operations.project_use(config._CACHE):
        hit = source(skin)
        if not hit:
            return None
        asset, container, mount = hit
        stem = asset[:-7]
        stamp = asset_cache.source_stamp(container)
        if not stamp or not stamp[0]:
            return None
        key = sha256(repr((config.PAKS, asset, container, mount, stamp)).encode()).hexdigest()
        folder = Path(config._CACHE) / 'fullskin-v1'
        target = folder / f'{skin}-{key}.webp'
        with key_lock('fullskin', skin):
            if target.is_file():
                return target, stem, container
            folder.mkdir(parents=True, exist_ok=True)
            with _DECODE_SLOTS, tempfile.TemporaryDirectory(prefix='.decode-', dir=folder) as temp:
                scratch = Path(temp)
                png = _decode_original(stem, container, scratch)
                if not png:
                    return None
                with Image.open(png) as raw:
                    image = raw.convert('RGBA')
                    image.thumbnail((_MAX_EDGE, _MAX_EDGE), Image.Resampling.LANCZOS)
                    if not image.getchannel('A').getbbox():
                        return None
                    image.save(scratch / 'render.webp', format='WEBP', lossless=True)
                if asset_cache.source_stamp(container) != stamp:
                    return None
                (scratch / 'render.webp').replace(target)
            # Prune earlier stamps for this exact costume, not other caches.
            for stale in folder.glob(f'{skin}-*.webp'):
                if stale != target:
                    try:
                        stale.unlink()
                    except OSError:
                        pass
            return target, stem, container
