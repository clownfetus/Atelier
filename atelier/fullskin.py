# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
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
# Both Arctic variants contain the same red suit (70fdb650df24), and
# both Frost variants contain the default suit (2a4fb9aa7e8c). Keep the
# exact portraits and allow a later container to supply corrected renders.
_PLACEHOLDER_CUTOUTS = {
    'patch_-windows_1.1.4265000_p.utoc': {'1034005', '1034006', '1053006', '1053007'},
}


def source(skin, *, portrait=False):
    if not isinstance(skin, str) or not re.fullmatch(r'[0-9]{7}', skin):
        return None
    exact = (f'UI/Textures/Show/Skin/img_skin_{skin}.uasset' if portrait else
             f'{_ROOT}/img_skin_{skin}_full.uasset')
    lookup = index.index_lookup()
    for path in (exact, 'Marvel_LQ/' + exact):
        hit = lookup.get(path.lower())
        # Non-game packages copied into Paks can shadow an indexed path.
        # In that case do not present the override as the game original.
        if hit and _GAME_CONTAINER.fullmatch(hit[1]):
            if not portrait and skin in _PLACEHOLDER_CUTOUTS.get(hit[1].casefold(), ()):
                continue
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


def _subject_crop(image):
    """Trim transparent canvas for UI, keeping translucent parts and detached props."""
    alpha = image.getchannel('A')
    box = alpha.point(lambda value: 255 if value >= 8 else 0).getbbox() or alpha.getbbox()
    if not box:
        return image
    left, top, right, bottom = box
    pad = max(2, round(0.045 * max(right - left, bottom - top)))
    return image.crop((max(0, left - pad), max(0, top - pad),
                       min(image.width, right + pad), min(image.height, bottom + pad)))


def _subject_target(original):
    return original.parent / 'subject-v1' / original.name


def _framed_preview(original, image=None):
    """Reuse the cold decode's pixels, or frame a previously cached audit image."""
    target = _subject_target(original)
    folder = target.parent
    if target.is_file():
        return target
    if image is None:
        with Image.open(original) as cached:
            return _framed_preview(original, cached.convert('RGBA'))
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.frame-', dir=folder) as temp:
        scratch = Path(temp) / target.name
        _subject_crop(image).save(scratch, format='WEBP', lossless=True, method=1)
        scratch.replace(target)
    return target


def _native_preview(stem):
    """Read the exact game texture directly without legacy package conversion."""
    from atelier import import_server
    try:
        path = import_server.texture(stem)
        if not path:
            return None
        with Image.open(path) as raw:
            image = raw.convert('RGBA')
        image.thumbnail((_MAX_EDGE, _MAX_EDGE), Image.Resampling.LANCZOS)
        return image if image.getchannel('A').getbbox() else None
    except (import_server.ImportError, OSError):
        return None


def _prune_previous(skin, target):
    # Native-framed requests need not produce a raw audit file.
    subject = _subject_target(target)
    for current in (target, subject):
        for stale in current.parent.glob(f'{skin}-*.webp'):
            if stale != current:
                try:
                    stale.unlink()
                except OSError:
                    pass


def render(skin, *, framed=False, portrait=False):
    """Return (cached lossless WebP, exact asset stem, container) or None."""
    with operations.project_use(config._CACHE):
        hit = source(skin, portrait=portrait)
        if not hit:
            return None
        asset, container, mount = hit
        stem = asset[:-7]
        stamp = asset_cache.source_stamp(container)
        if not stamp or not stamp[0]:
            return None
        key = sha256(repr((config.PAKS, asset, container, mount, stamp)).encode()).hexdigest()
        # Portraits are never FullSkin references, even for the same costume.
        folder = Path(config._CACHE) / ('skin-portraits-v1' if portrait else 'fullskin-v1')
        target = folder / f'{skin}-{key}.webp'
        with key_lock('fullskin', skin):
            subject = _subject_target(target)
            if framed and subject.is_file():
                return subject, stem, container
            if target.is_file():
                return (_framed_preview(target) if framed else target), stem, container
            if framed:
                with _DECODE_SLOTS:
                    image = _native_preview(stem)
                    if image is not None:
                        if asset_cache.source_stamp(container) != stamp:
                            return None
                        output = _framed_preview(target, image)
                        _prune_previous(skin, target)
                        return output, stem, container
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
                    # The audit path retains its established encoding and hash;
                    # only the UI derivative uses the cheaper encoder settings.
                    image.save(scratch / 'render.webp', format='WEBP', lossless=True)
                if asset_cache.source_stamp(container) != stamp:
                    return None
                (scratch / 'render.webp').replace(target)
                output = _framed_preview(target, image) if framed else target
            _prune_previous(skin, target)
            return output, stem, container
