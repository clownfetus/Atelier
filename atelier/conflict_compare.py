# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Read one installed/outgoing Texture2D pair for a pending install review."""
import base64
import io
import math
import os
from pathlib import Path
import tempfile

from atelier import install_conflicts, jobs, mod_inputs

_PREVIEW = 448
_CHANGED = 'The mod files changed. Review the installation again before comparing textures.'


def _package(folder, name):
    root = Path(folder).resolve()
    path = root / name
    if (not path.resolve().is_relative_to(root) or path.suffix.lower() not in mod_inputs.CONTAINERS
            or not mod_inputs._regular_file(path.lstat())):
        raise ValueError('This mod is not a regular package in the reviewed folder.')
    candidates = mod_inputs.catalog(str(path))
    if len(candidates) != 1:
        raise ValueError('Could not identify one mod to compare.')
    bundle = candidates[0]
    if any(not Path(member).resolve().is_relative_to(root) for member in bundle.files.values()):
        raise ValueError('The mod companions are outside the reviewed folder.')
    return bundle


def installed_versions(review, stamp):
    """Private review state only. Inaccessible mods must not break Keep export."""
    versions = {}
    for item in review['warning'].get('conflicts', ()):
        name = item['mod']
        try:
            bundle = _package(review['destination'], name)
            versions[name] = {path: stamp(path) for path in bundle.files.values()}
        except (OSError, ValueError, RuntimeError):
            versions[name] = None
    return versions


def _item(items, index):
    if type(index) is not int or not 0 <= index < len(items):
        raise ValueError('Choose a package in the current conflict list.')
    return items[index]


def selection(review, body, stamp):
    """Resolve only server-recorded indices. Never accept a path or new companion from the page."""
    item = _item(review['warning']['conflicts'], body.get('conflict'))
    raw = _item(item['paths'], body.get('path_index'))
    key = install_conflicts._path_key(raw)
    if not key or key[0] != 'package' or not raw.lower().endswith('.uasset'):
        raise ValueError('Only readable 2D textures can be compared.')
    installed = _package(review['destination'], item['mod'])
    if {path: stamp(path) for path in installed.files.values()} != review['installed_versions'].get(item['mod']):
        raise ValueError(_CHANGED)
    # Check the original directory entries before resolving aliases. The package
    # reader expands short Windows paths when it lists siblings.
    if any(stamp(path) != version for path, version in review['sources'].items()):
        raise ValueError(_CHANGED)
    sources = {Path(path).resolve(): version for path, version in review['sources'].items()}
    matches = []
    for (folder, _), group in install_conflicts._groups(sources).items():
        if key not in install_conflicts._read_bundle(group, folder, [], source='export'):
            continue
        bundle = _package(folder, next(iter(group.values())).name)
        if any(sources.get(Path(path)) != stamp(path) for path in bundle.files.values()):
            raise ValueError(_CHANGED)
        matches.append(bundle)
    if len(matches) != 1:
        raise ValueError('Could not identify one exported package for this texture.')
    return installed, matches[0], key


def _png(image):
    buffer = io.BytesIO()
    image.save(buffer, 'PNG')
    return 'data:image/png;base64,' + base64.b64encode(buffer.getvalue()).decode('ascii')


def _details(image):
    from PIL import Image
    preview = image.copy()
    preview.thumbnail((_PREVIEW, _PREVIEW), Image.Resampling.LANCZOS)
    alpha = image.getchannel('A') if 'A' in image.getbands() else Image.new('L', image.size, 255)
    low, high = alpha.getextrema()
    alpha.thumbnail((_PREVIEW, _PREVIEW), Image.Resampling.LANCZOS)
    return dict(width=image.width, height=image.height, alpha_min=low, alpha_max=high,
                preview=_png(preview), alpha=_png(alpha))


def _difference(left, right):
    """Count every original RGBA pixel, including hidden RGB. Keep isolated changes in the map."""
    import numpy as np
    from PIL import Image
    if left.size != right.size:
        return None
    width, height = left.size
    step = max(1, math.ceil(max(width, height) / _PREVIEW))
    columns, rows = math.ceil(width / step), math.ceil(height / step)
    mask = np.zeros((rows, columns), dtype=bool)
    count = alpha_count = 0
    for y in range(0, height, step * 16):
        jobs.checkpoint()
        end = min(y + step * 16, height)
        box = (0, y, width, end)
        delta = np.asarray(left.crop(box).convert('RGBA')) != np.asarray(right.crop(box).convert('RGBA'))
        changed = delta.any(axis=2)
        count += int(np.count_nonzero(changed))
        alpha_count += int(np.count_nonzero(delta[:, :, 3]))
        padded = np.pad(changed, ((0, (y-end) % step), (0, columns * step - width)))
        mask[y//step:math.ceil(end/step)] = padded.reshape(-1, step, columns, step).any(axis=(1, 3))
    heat = np.where(mask[..., None], [255, 184, 83], [31, 33, 39]).astype('uint8')
    return dict(count=count, alpha_count=alpha_count, total=width*height, map=_png(Image.fromarray(heat)))


def compare_pngs(a, b):
    from PIL import Image
    with Image.open(a, formats=['PNG']) as left, Image.open(b, formats=['PNG']) as right:
        if any(im.mode not in ('RGB', 'RGBA', 'L', 'LA') or max(im.size) > 8192 for im in (left, right)):
            raise ValueError('Compare supports 8-bit textures up to 8192 × 8192.')
        return dict(installed=_details(left), outgoing=_details(right), delta=_difference(left, right))


def compare(installed, outgoing, key):
    from atelier.handlers import mod_open
    with tempfile.TemporaryDirectory(prefix='atelier-compare-') as folder:
        paths = []
        for side, bundle in [('installed', installed), ('outgoing', outgoing)]:
            jobs.checkpoint()
            jobs.progress(f'Reading the {side} texture…')
            work = mod_open._long(os.path.join(folder, side))
            paths.append(mod_open.read_one_texture(bundle, work, lambda raw: install_conflicts._path_key(raw) == key))
        jobs.progress('Checking colour and alpha at full size…')
        return compare_pngs(*paths)
