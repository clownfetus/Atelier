# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Preserve cooked payloads when only the Unreal package header needs rewriting."""
import base64
from pathlib import Path


def preserve_export_bytes(doc, uasset, *, trim_tail=0):
    """Validate every byte range before giving the native writer opaque exports.

    This is for header edits that preserve existing name/import indices. Callers
    must compare the writer's .uexp with the expected bytes before publication.
    Only the texture repair path supplies a previously verified duplicate tail.
    """
    if doc.get('ObjectVersionUE5') != 'DATA_RESOURCES':
        return False
    path = Path(uasset)
    header = path.stat().st_size
    payload = path.with_suffix('.uexp').read_bytes()
    exports = doc.get('Exports') or []
    if trim_tail and (trim_tail != 8 or len(exports) != 1):
        raise RuntimeError('The texture export trailer could not be validated')
    ranges = []
    for export in exports:
        offset, size = export.get('SerialOffset'), export.get('SerialSize')
        if (type(offset) is not int or type(size) is not int or size <= trim_tail
                or not 0 <= offset - header <= len(payload) - size):
            raise RuntimeError('The encoded package export range could not be validated')
        start = offset - header
        ranges.append((start, start + size))
    cursor = 0
    for start, end in sorted(ranges):
        if start != cursor:
            raise RuntimeError('The encoded package has an unsupported export layout')
        cursor = end
    if not ranges or cursor != len(payload) - 4 or payload[-4:] != b'\xc1\x83\x2a\x9e':
        raise RuntimeError('The encoded package payload could not be preserved completely')
    for export, (start, end) in zip(exports, ranges, strict=True):
        export['$type'] = 'UAssetAPI.ExportTypes.RawExport, UAssetAPI'
        export['Data'] = base64.b64encode(payload[start:end-trim_tail]).decode('ascii')
        export['Extras'] = ''
    return True
