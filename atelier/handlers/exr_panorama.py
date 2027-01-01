# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Read bounded linear-sRGB scanline panoramas using the official OpenEXR bindings."""
import io
import math
import struct

import numpy as np

MAX_EXR_WIDTH = 4096
MAX_EXR_BYTES = 112 * 1024 * 1024
_HEADER_LIMIT = 65536
# OpenEXR chromaticities attribute order: red, green, blue, white xy.
_LINEAR_SRGB = (.64, .33, .30, .60, .15, .06, .3127, .3290)
_ERROR = 'Choose a single-part, 2:1 scanline EXR panorama up to 4096 × 2048 with linear sRGB RGB channels.'


def _cstring(data, start):
    end = data.find(b'\0', start, start + 32)
    if end < 0:
        raise ValueError(_ERROR)
    return data[start:end], end + 1


def _dimensions(data):
    prefix = data[:_HEADER_LIMIT]
    # Magic + version 2 with no tiled, multipart, non-image or long-name flags.
    if not prefix.startswith(b'v/1\x01\x02\x00\x00\x00'):
        raise ValueError(_ERROR)
    cursor = 8
    attrs = {}
    while True:
        name, cursor = _cstring(prefix, cursor)
        if not name:
            break
        kind, cursor = _cstring(prefix, cursor)
        if not kind or name in attrs or cursor + 4 > len(prefix):
            raise ValueError(_ERROR)
        length = struct.unpack_from('<I', prefix, cursor)[0]
        cursor += 4
        if length > len(prefix) - cursor:
            raise ValueError(_ERROR)
        attrs[name] = kind, prefix[cursor:cursor + length]
        cursor += length

    def value(name, kind, required_length=None):
        actual_kind, payload = attrs.get(name, (None, b''))
        if actual_kind != kind or required_length is not None and len(payload) != required_length:
            raise ValueError(_ERROR)
        return payload

    window = value(b'dataWindow', b'box2i', 16)
    x0, y0, x1, y1 = struct.unpack('<4i', window)
    width, height = x1 + 1, y1 + 1
    if (x0 != 0 or y0 != 0 or width < 4 or width > MAX_EXR_WIDTH or width % 4 or width != 2 * height
            or value(b'displayWindow', b'box2i', 16) != window):
        raise ValueError(_ERROR)
    # NO, ZIPS, ZIP and PIZ preserve floating data (unlike DWAA/DWAB, B44, or PXR24).
    if value(b'compression', b'compression', 1)[0] not in (0, 2, 3, 4):
        raise ValueError('Export the EXR panorama with None, ZIPS, ZIP or PIZ compression.')
    if value(b'lineOrder', b'lineOrder', 1)[0] not in (0, 1):
        raise ValueError(_ERROR)
    if b'type' in attrs and value(b'type', b'string') != b'scanlineimage':
        raise ValueError(_ERROR)
    if b'chromaticities' in attrs:
        xy = struct.unpack('<8f', value(b'chromaticities', b'chromaticities', 32))
        if not all(math.isclose(actual, expected, rel_tol=0, abs_tol=.0001)
                   for actual, expected in zip(xy, _LINEAR_SRGB)):
            raise ValueError('Convert the EXR panorama to linear sRGB/Rec.709 before importing.')
    raw_channels = value(b'channels', b'chlist')
    channels = set()
    cursor = 0
    while True:
        channel, cursor = _cstring(raw_channels, cursor)
        if not channel:
            break
        if channel in channels or cursor + 16 > len(raw_channels):
            raise ValueError(_ERROR)
        pixel_type, sx, sy = struct.unpack_from('<i4xii', raw_channels, cursor)
        cursor += 16
        if pixel_type not in (1, 2) or sx != 1 or sy != 1:
            raise ValueError(_ERROR)
        channels.add(channel)
    if channels != {b'R', b'G', b'B'} or cursor != len(raw_channels):
        raise ValueError(_ERROR)
    return width, height


def decode(data):
    """Return top-to-bottom, interoperable linear float32 RGBA; RGB must exist, alpha is one."""
    if len(data) > MAX_EXR_BYTES:
        raise ValueError('Choose an EXR panorama up to 112 MB.')
    width, height = _dimensions(data)  # Check format and bound all pixel allocations before native decode.
    try:
        import OpenEXR
    except ImportError as exc:
        raise ValueError('The OpenEXR decoder is missing. Reinstall Atelier or restore its source dependencies.') from exc
    pixels = np.ones((height, width, 4), dtype=np.float32)
    try:
        with OpenEXR.File(io.BytesIO(data), separate_channels=True, num_threads=0) as image:
            if len(image.parts) != 1:
                raise ValueError('The EXR panorama could not be decoded. Check that the file is complete.')
            channels = image.channels()
            for index, channel in enumerate('RGB'):
                values = channels[channel].pixels
                if values.shape != (height, width) or values.dtype not in (np.float16, np.float32):
                    raise ValueError(_ERROR)
                pixels[..., index] = values
    except (RuntimeError, OSError, KeyError, IndexError) as exc:
        raise ValueError('The EXR panorama could not be decoded. Check that the file is complete.') from exc
    if not np.isfinite(pixels).all() or np.max(np.abs(pixels)) > 65504:
        raise ValueError('EXR values must be finite and fit the template’s 16-bit float range (up to 65504).')
    return pixels
