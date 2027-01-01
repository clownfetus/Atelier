# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Opt-in Windows readback of Atelier-generated BC7 DDS with Microsoft's pinned texdiag."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from unittest.mock import patch


TEXDIAG_TAG = 'may2026'
TEXDIAG_SHA256 = '411c303c98ba73e4423376f717ac139347dd749bf80a7fc1a22368ab1088ff56'
EXACT_MSE = 0.000002  # texdiag prints six decimal places; one 8-bit step squared is > 0.000015.
PALETTE = ((208, 36, 94, 78), (20, 176, 110, 194), (236, 120, 28, 14), (42, 198, 220, 246))
TAIL = (166, 72, 32, 132)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _mode6(rgba):
    """One exact constant BC7 block, with both endpoints the same and all selectors zero."""
    if any(not 0 <= x <= 254 or x & 1 for x in rgba):
        raise ValueError('The controlled BC7 endpoints must be even bytes.')
    bits, offset = (1 << 6), 7  # Unary BC7 mode 6 marker.
    for component in rgba:
        for _endpoint in range(2):
            bits |= (component >> 1) << offset
            offset += 7
    # Two zero p-bits, a three-bit anchor and fifteen four-bit zero selectors follow.
    return bits.to_bytes(16, 'little')


def _colours(width, height, change=lambda rgba: rgba):
    return [change(PALETTE[(i + i//4) % len(PALETTE)]) for i in range(width * height // 16)]


def _reference(width, height, colours, target):
    from PIL import Image
    image = Image.new('RGBA', (width, height))
    for y in range(height):
        for x in range(width):
            image.putpixel((x, y), colours[(y//4)*(width//4) + x//4])
    image.save(target)  # An independent, uncompressed DDS writer, not Atelier's header helper.


def make_cases(root):
    from atelier.handlers import texture
    top = _colours(16, 8)
    detail = _colours(8, 4)
    _reference(16, 8, top, root/'top-reference.dds')
    _reference(8, 4, detail, root/'stripped-reference.dds')
    formats = {
        'top': ('.uptnl', top, None),
        'stripped': ('.ubulk', detail, TAIL),
        'wrong-level': ('.ubulk', [TAIL], None),
        'swapped-red-blue': ('.ubulk', [(b, g, r, a) for r, g, b, a in detail], TAIL),
        'opaque-alpha': ('.ubulk', [(r, g, b, 254) for r, g, b, _a in detail], TAIL),
    }
    result = {}
    for name, (extension, colours, tail) in formats.items():
        fixture = root/f'{name}-fixture'
        payload = b''.join(map(_mode6, colours))
        chain = payload + (_mode6(tail) if tail else b'')
        fixture.with_suffix(extension).write_bytes(chain)
        # Exercise the production byte selection and header writer. Only Unreal's metadata probe
        # is replaced: these synthetic fixtures deliberately ship no cooked Unreal package.
        with patch.object(texture, '_tex_info', return_value=(16, 8, 'BC7')):
            path = texture.decode_dds(str(root/name), str(fixture))
        if not path:
            raise ValueError(f'Atelier produced no DDS for {name}.')
        dds = Path(path)
        if dds.read_bytes()[148:] != payload:
            raise ValueError(f'Atelier changed {name} block bytes or selected the wrong payload.')
        result[name] = dds
    return result


def _metadata(log):
    match = dict(re.findall(r'^\s*(width|height|depth|mipLevels|arraySize|format|dimension)\s*=\s*(\w+)\s*$', log, re.MULTILINE))
    keys = ('width', 'height', 'depth', 'mipLevels', 'arraySize', 'format', 'dimension')
    if set(match) != set(keys):
        raise ValueError(f'Missing texdiag info fields: {set(keys) - set(match)}.')
    return {key: int(match[key]) if key not in ('format', 'dimension') else match[key] for key in keys}


def _mse(log):
    match = re.search(r'^Result:\s+[\d.]+\s+\(([\d.]+) ([\d.]+) ([\d.]+) ([\d.]+)\)', log, re.MULTILINE)
    if not match:
        raise ValueError('Texdiag did not return four per-channel MSE values.')
    return [float(value) for value in match.groups()]


def _check(ok, why):
    if not ok:
        raise ValueError(why)


def run_oracle(texdiag, root):
    if sys.platform != 'win32':
        raise ValueError('Texdiag is a Windows-only developer check.')
    if not texdiag.is_file() or sha(texdiag) != TEXDIAG_SHA256:
        raise ValueError(f'Use the official {TEXDIAG_TAG} x64 texdiag.exe with SHA-256 {TEXDIAG_SHA256}.')
    root.mkdir(parents=True, exist_ok=False)
    receipt = {'tool': 'Microsoft DirectXTex texdiag', 'release': TEXDIAG_TAG,
               'tool_sha256': TEXDIAG_SHA256, 'runner': sys.platform,
               'scope': 'Synthetic BC7 DDS extraction, not native game or cooked mod validation',
               'cases': {}}

    def invoke(log_name, args, success=True):
        process = subprocess.run([str(texdiag), *args], cwd=root, capture_output=True, timeout=30)
        # The tool ships Windows text output; compare ASCII keywords only.
        log = (process.stdout + process.stderr).decode('utf-8', errors='replace').replace('\r\n', '\n')
        log_path = root/f'{log_name}.txt'
        log_path.write_text(log, encoding='utf-8')
        _check((process.returncode == 0) == success,
               f'Texdiag returned {process.returncode}; see {log_path}.')
        return log

    try:
        receipt['version'] = invoke('texdiag-version', ['--version']).strip()
        with patch.dict(os.environ, {'ATELIER_DATA_DIR': str(root/'app-data')}):
            cases = make_cases(root)

        for name, dds in cases.items():
            actual = _metadata(invoke(name+'-info', ['info', '-nologo', dds.name]))
            width, height = (16, 8) if name == 'top' else (4, 2) if name == 'wrong-level' else (8, 4)
            _check(actual == {'width': width, 'height': height, 'depth': 1,
                              'mipLevels': 1, 'arraySize': 1, 'format': 'BC7_UNORM', 'dimension': '2D'},
                   f'{name}: unexpected DDS shape or format: {actual}.')
            reference = 'top-reference.dds' if name == 'top' else 'stripped-reference.dds'
            evidence = {'metadata': actual, 'dds_sha256': sha(dds), 'expected_image': reference}
            if name == 'wrong-level':
                log = invoke(name+'-compare', ['compare', '-nologo', dds.name, reference], success=False)
                _check('same width & height' in log, 'Wrong mip must fail on dimensions, not decoding.')
                evidence['control'] = 'rejected mismatched width/height'
            else:
                error = _mse(invoke(name+'-compare', ['compare', '-nologo', dds.name, reference]))
                evidence['rgba_mse'] = error
                if name == 'swapped-red-blue':
                    _check(error[0] > .01 and error[2] > .01 and error[1] < EXACT_MSE and error[3] < EXACT_MSE,
                           'The control must show red/blue swaps, but no green or alpha change.')
                elif name == 'opaque-alpha':
                    _check(all(v < EXACT_MSE for v in error[:3]) and error[3] > .01,
                           'The control must show an alpha-only change.')
                else:
                    _check(all(v < EXACT_MSE for v in error),
                           f'{name}: exterior readback disagrees with known RGBA values.')
            receipt['cases'][name] = evidence
            print('PASS', name, evidence)
        receipt['status'] = 'passed'
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        receipt.update(status='failed', error=str(error))
        raise
    finally:
        (root/'results.json').write_text(json.dumps(receipt, indent=2)+'\n', encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--texdiag', type=Path, required=True, help='Verified texdiag.exe; never downloaded by the check')
    parser.add_argument('--report-dir', type=Path, required=True, help='A new directory for synthetic fixtures and receipts')
    args = parser.parse_args()
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    run_oracle(args.texdiag.resolve(), args.report_dir.resolve())


if __name__ == '__main__':
    main()
