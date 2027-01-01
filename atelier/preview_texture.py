# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Wrap shipped GPU blocks for original colour textures in Showcase."""
import struct
from pathlib import Path


# KTX 2.0 with Vulkan sRGB formats and Khronos basic data format descriptors.
# Each format describes its GPU family, VkFormat, DFD model and DFD sample ranges.
# https://registry.khronos.org/KTX/specs/2.0/ktxspec.v2.html
_FORMATS = {
    'DXT1': ('s3tc', 134, 128, 8, ((0, 64, 1),)),
    'DXT5': ('s3tc', 138, 130, 16, ((0, 64, 31), (64, 64, 0))),
    'BC7': ('bptc', 146, 134, 16, ((0, 128, 0),)),
}
_FORMATS['BC1'] = _FORMATS['DXT1']
_FORMATS['BC3'] = _FORMATS['DXT5']
_IDENTIFIER = b'\xabKTX 20\xbb\r\n\x1a\n'
_HEADER = struct.Struct('<12s13I2Q')
_LEVEL = struct.Struct('<3Q')


def _chain_sizes(sizes, total):
    """Return sizes for a whole, contiguous prefix of the remaining mips."""
    for end, size in enumerate(sizes, 1):
        total -= size
        if total == 0:
            return sizes[:end]
        if total < 0:
            break
    return ()


def _read_chain(path, sizes):
    with path.open('rb') as source:
        levels = tuple(source.read(size) for size in sizes)
        return levels if tuple(map(len, levels)) == tuple(sizes) and not source.read(1) else ()


def read_colour_mips(base, width, height, fmt, families):
    """Read a recognisable large mip chain from the same sidecars as the PNG decoder."""
    layout = _FORMATS.get(fmt)
    if not layout or layout[0] not in families or min(width, height) <= 0:
        return None
    # WebGL block uploads accept a whole number of blocks per level. Full powers of
    # two also avoid approximating an unusually shaped cooked layout here.
    if width & (width - 1) or height & (height - 1):
        return None
    block_bytes = layout[3]
    dims = [(max(1, width >> level), max(1, height >> level)) for level in range(max(width, height).bit_length())]
    sizes = [((w + 3) // 4) * ((h + 3) // 4) * block_bytes for w, h in dims]
    optional, streamed = Path(str(base) + '.uptnl'), Path(str(base) + '.ubulk')
    optional_bytes = optional.stat().st_size if optional.is_file() else 0
    streamed_bytes = streamed.stat().st_size if streamed.is_file() else 0
    if not streamed_bytes:
        return None
    # Like decode_dds, prefer the optional mip when it matches a declared level.
    # A block-sized tail can match multiple tiny levels, so use the first match.
    if optional_bytes in sizes:
        level = sizes.index(optional_bytes)
        w, h = dims[level]
        tail = _chain_sizes(sizes[level + 1:], streamed_bytes)
        if 2048 <= max(w, h) <= 4096 and min(w, h) >= 512 and tail:
            first = _read_chain(optional, (optional_bytes,))
            rest = _read_chain(streamed, tail)
            if first and rest:
                return w, h, first + rest
        return None
    for level, (w, h) in enumerate(dims):
        if 2048 <= max(w, h) <= 4096 and min(w, h) >= 512:
            chain = _chain_sizes(sizes[level:], streamed_bytes)
            if len(chain) > 1:
                levels = _read_chain(streamed, chain)
                if levels:
                    return w, h, levels
    return None


def wrap_colour_mips(width, height, fmt, levels):
    """Return a KTX 2.0 container with the supplied BC blocks, without re-encoding."""
    _, vk_format, model, block_bytes, samples = _FORMATS[fmt]
    dfd_size = 24 + 16 * len(samples)
    # RGB uses BT.709 primaries and the sRGB transfer. Alpha stays straight.
    dfd = struct.pack('<IIHH4B4B8B', dfd_size + 4, 0, 2, dfd_size,
                      model, 1, 2, 0, 3, 3, 0, 0, block_bytes, 0, 0, 0, 0, 0, 0, 0)
    dfd += b''.join(struct.pack('<HBBIII', offset, bits - 1, channel, 0, 0, 0xffffffff)
                    for offset, bits, channel in samples)
    dfd_start = _HEADER.size + len(levels) * _LEVEL.size
    header = _HEADER.pack(_IDENTIFIER, vk_format, 1, width, height, 0, 0, 1, len(levels), 0,
                          dfd_start, len(dfd), 0, 0, 0, 0)
    padding = b'\0' * (-(dfd_start + len(dfd)) % block_bytes)
    offset = dfd_start + len(dfd) + len(padding)
    level_index = []
    # The largest level is index zero, but payloads are stored smallest first.
    for data in reversed(levels):
        level_index.append(_LEVEL.pack(offset, len(data), len(data)))
        offset += len(data)
    return b''.join((header, *reversed(level_index), dfd, padding, *reversed(levels)))
