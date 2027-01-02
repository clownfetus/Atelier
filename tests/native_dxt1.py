# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Check ordinary and selective PNG injection against a complete stock DXT1 package.

Use a 2048² opaque character diffuse with an optional top mip. All writes are
temporary. The two reference encodings are read independently of the injector.
"""
import argparse
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def blocks(tool, mapping, package):
    folder = package.parent / (package.stem + '-metadata')
    folder.mkdir()
    invoke(tool, 'to_json', package, mapping, folder)
    doc = json.loads(next(folder.rglob('*.json')).read_text(encoding='utf-8-sig'))
    assert 'PF_DXT1' in doc['NameMap']
    streams = {72: '.uexp', 0x10501: '.ubulk', 0x10D01: '.uptnl'}
    result = []
    for index, resource in enumerate(doc['DataResources']):
        path = package.with_suffix(streams[resource['LegacyBulkDataFlags']])
        count = max(1, 512 >> index)
        size = count * count * 8
        assert size == resource['RawSize'] == resource['SerialSize']
        with path.open('rb') as f:
            f.seek(resource['SerialOffset'])
            result.append(np.frombuffer(f.read(size), dtype='V8').reshape(count, count))
    assert len(result) == 12
    return result


def invoke(*args):
    return subprocess.run(args, capture_output=True, text=True, check=True, timeout=120).stdout


def verify(stock, full, actual, changed):
    total = 0
    for level, (original, reference, output) in enumerate(zip(stock, full, actual, strict=True)):
        n = original.shape[0]
        side = min(4, len(changed))
        affected = changed.reshape(n, side, n, side).any(axis=(1, 3))
        total += int(affected.sum())
        assert np.array_equal(output[~affected], original[~affected]), f'untouched mip {level}'
        assert np.array_equal(output[affected], reference[affected]), f'edited mip {level}'
        if len(changed) > 1:
            changed = changed.reshape(len(changed)//2, 2, -1, 2).any(axis=(1, 3))
    return total


def check(tool, mapping, base, root):
    from atelier.handlers.texture import _dds_header

    source = root / 'stock' / base.name
    source.parent.mkdir()
    for suffix in ('.uasset', '.uexp', '.ubulk', '.uptnl'):
        shutil.copyfile(base.with_suffix(suffix), source.with_suffix(suffix))
    stock = blocks(tool, mapping, source)
    top = stock[0].tobytes()
    header = _dds_header(2048, 2048, 'DXT1', len(top))
    with Image.open(io.BytesIO(header + top)) as image:
        pixels = np.asarray(image.convert('RGBA'))
    assert pixels[..., 3].min() == 255, 'Choose an opaque DXT1 source'
    png = root / 'edit.png'
    invoke(tool, 'extract_texture', source, png, '--format', 'PNG', '--usmap', mapping, '--mip', '0')
    with Image.open(png) as imported:
        assert np.array_equal(np.asarray(imported.convert('RGBA')), pixels), 'import decoder mismatch'

    def inject(label, selective=True):
        output = root / label / base.name
        output.parent.mkdir()
        flags = ['--preserve-dxt1'] if selective else []
        log = invoke(tool, 'inject_texture', source, png, output, '--usmap', mapping, *flags)
        return output, log

    edit = pixels.copy()
    edit[64:128, 64:128, :3] ^= 255
    Image.fromarray(edit).save(png)
    result, log = inject('aligned')
    assert 'DXT1 blocks encoded: 348/349527' in log, log
    print('PASS aligned 64 × 64 edit, 348 blocks')

    edit[1023:1025, 1023:1025, 1] ^= 1
    edit[-1, -1, 0] ^= 1
    Image.fromarray(edit).save(png)
    full = blocks(tool, mapping, inject('reference', False)[0])
    result, log = inject('selective')
    touched = verify(stock, full, blocks(tool, mapping, result), (edit != pixels).any(axis=2))
    assert f'DXT1 blocks encoded: {touched}/349527' in log, log
    print(f'PASS local changes, {touched} blocks across all 12 mips')

    paint = pixels.copy()
    paint[12:412, 4:404, :3] ^= 255
    Image.fromarray(paint).save(png)
    full = blocks(tool, mapping, inject('wide-reference', False)[0])
    result, log = inject('wide')
    touched = verify(stock, full, blocks(tool, mapping, result), (paint != pixels).any(axis=2))
    assert touched > 8192 and f'DXT1 blocks encoded: {touched}/349527' in log, log
    print(f'PASS multiple batches, {touched} blocks across all 12 mips')

    Image.fromarray(pixels).save(png)
    result, log = inject('unchanged')
    assert 'DXT1 blocks encoded: 0/349527' in log
    assert all(np.array_equal(a, b) for a, b in zip(stock, blocks(tool, mapping, result), strict=True))
    print('PASS untouched image, including original lower mip bytes')

    def fallback(label, image):
        Image.fromarray(image).save(png)
        a, _ = inject(label + '-ordinary', False)
        b, log = inject(label)
        assert 'DXT1 blocks encoded:' not in log, label
        for ext in ('.uasset', '.uexp', '.ubulk', '.uptnl'):
            first, second = a.with_suffix(ext), b.with_suffix(ext)
            assert first.exists() == second.exists()
            if first.exists():
                assert first.read_bytes() == second.read_bytes(), (label, ext)
        print('PASS ordinary fallback', label)

    fallback('resize', edit[::2, ::2])
    fallback('dense', pixels ^ np.array([1, 0, 0, 0], dtype='uint8'))
    # One quarter of the top blocks, but every lower block is touched.
    scattered = pixels.copy()
    scattered[::8, ::8, 1] ^= 1
    fallback('scattered', scattered)
    edit[0, 0, 3] = 0
    fallback('alpha', edit)
    edit[0, 0, 3] = 255
    source.with_suffix('.ubulk').unlink()
    fallback('missing-middle', edit)
    shutil.copyfile(base.with_suffix('.ubulk'), source.with_suffix('.ubulk'))
    source.with_suffix('.uptnl').write_bytes(top[:-1])
    fallback('short-top', edit)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('tool', 'usmap', 'base'):
        parser.add_argument('--' + key, type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='atelier-dxt1-') as folder:
        os.environ['ATELIER_DATA_DIR'] = folder
        check(args.tool.resolve(), args.usmap.resolve(), args.base.resolve(), Path(folder))
