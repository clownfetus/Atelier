# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Stream a private single-UCAS view for native readers that only open the first payload."""
from itertools import accumulate
import struct

from atelier import jobs


MAGIC = b'-==--==--==--==-'
_BLOCK = 1024 * 1024


def partition_count(header):
    if header[:16] != MAGIC:
        return None
    if len(header) < 56:
        raise ValueError('The selected IoStore header is incomplete.')
    return int.from_bytes(header[52:56], 'little') if header[16] >= 3 else 1


def _copy(source, output, length):
    while length:
        jobs.checkpoint()
        data = source.read(min(_BLOCK, length))
        if not data:
            raise ValueError('An IoStore file ended before its declared size.')
        output.write(data)
        length -= len(data)


def join(toc, parts, target, size_limit):
    """Retain all payload bytes, remapping virtual partition offsets to physical file offsets."""
    sizes = [part.stat().st_size for part in parts]
    bases = list(accumulate(sizes, initial=0))
    toc_size = toc.stat().st_size
    if bases[-1] + toc_size > size_limit:
        raise ValueError('The partitioned mod exceeds the Open Mod size limit.')
    with toc.open('rb') as source, target.open('xb') as dest:
        header = bytearray(source.read(144))
        if len(header) != 144 or partition_count(header) != len(parts):
            raise ValueError('The numbered UCAS files do not match the IoStore header.')
        if header[80] & 4:
            raise ValueError('This reader cannot join signed multi-part IoStore containers.')
        version = header[16]
        header_size, entries, blocks, block_stride = struct.unpack_from('<4I', header, 20)
        partition_size = struct.unpack_from('<Q', header, 88)[0]
        seeds = struct.unpack_from('<I', header, 84)[0] if version >= 4 else 0
        overflow = struct.unpack_from('<I', header, 96)[0] if version >= 5 else 0
        # Each chunk ID is 12 bytes and each offset/length entry is 10.
        table = header_size + 22 * entries + 4 * (seeds + overflow)
        end_table = table + blocks * block_stride
        if header_size < len(header) or block_stride != 12 or end_table > toc_size or not partition_size:
            raise ValueError('The partitioned IoStore block table is invalid.')
        struct.pack_into('<I', header, 52, 1)
        struct.pack_into('<Q', header, 88, (1 << 64) - 1)
        dest.write(header)
        _copy(source, dest, table - len(header))
        while blocks:
            jobs.checkpoint()
            batch = min(blocks, 8192)
            rows = bytearray(source.read(batch * block_stride))
            if len(rows) != batch * block_stride:
                raise ValueError('The partitioned IoStore block table is truncated.')
            for pos in range(0, len(rows), block_stride):
                offset = int.from_bytes(rows[pos:pos + 5], 'little')
                size = int.from_bytes(rows[pos + 5:pos + 8], 'little')
                if header[80] & 2:
                    size = (size + 15) & ~15
                part, local = divmod(offset, partition_size)
                if part >= len(parts) or local + size > sizes[part]:
                    raise ValueError('An IoStore block points outside its numbered UCAS file.')
                rows[pos:pos + 5] = (bases[part] + local).to_bytes(5, 'little')
            dest.write(rows)
            blocks -= batch
        _copy(source, dest, toc_size - end_table)
    with target.with_suffix('.ucas').open('xb') as dest:
        for path, size in zip(parts, sizes):
            with path.open('rb') as source:
                _copy(source, dest, size)
