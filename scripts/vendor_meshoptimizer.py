# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Reproduce the pinned meshoptimizer WASM from its official, checked JS build.

Usage: python scripts/vendor_meshoptimizer.py [--component simplifier|encoder|decoder] [--source file]
The native modules and MIT license live in atelier/vendor/meshoptimizer.
The unmodified browser decoder lives in gui/vendor/meshoptimizer.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
from urllib.request import urlopen

COMMIT = 'f0a684f11ead064e176775c9b796f82a55910e92'
ROOT = Path(__file__).resolve().parents[1]
COMPONENTS = {
    'simplifier': ('meshopt_simplifier.js', 'f5b8d8a7a9394d7fffac357f68bab8b92d52c18a7b2c17796ece047ec3a6b741',
                   'atelier/vendor/meshoptimizer/simplifier.wasm',
                   'a357a388a66eb7b039d888c8f44e3de1fd23c1e82f4ad19d89f48f080340e9b2'),
    'encoder': ('meshopt_encoder.js', '22c128be3e22b187e2d2661882fc62f51e995f409c0fe14c9f6358cfbaff1611',
                'atelier/vendor/meshoptimizer/encoder.wasm',
                '84305b280972b8f497331d61194fda16de0f9b95b1d2b13a557034f91e973a6c'),
    'decoder': ('meshopt_decoder.mjs', '10b313edaa0e322b0c1b46443f6c8b186b42139fe1eca189d50c09511d0ebedc',
                'gui/vendor/meshoptimizer/meshopt_decoder.mjs', None),
}


def unpack_wasm(raw):
    source = raw.decode('utf-8')
    packed = re.search(r"var wasm\s*=\s*'([^']+)';", source)[1]
    table_text = re.search(r'var wasmpack = new Uint8Array\((\[[^]]+\])\)', source)[1]
    table = json.loads(re.sub(r',\s*]', ']', table_text))
    encoded = [ord(ch)-97 if ord(ch)>96 else ord(ch)-39 if ord(ch)>64 else ord(ch)+4 for ch in packed]
    result = bytearray(); offset = 0
    while offset < len(encoded):
        value = encoded[offset]; offset += 1
        if value < 60:
            result.append(table[value])
        else:
            result.append((value-60)*64+encoded[offset]); offset += 1
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path)
    parser.add_argument('--component', choices=COMPONENTS, default='simplifier')
    args = parser.parse_args()
    filename, digest, target, wasm_digest = COMPONENTS[args.component]
    if args.source:
        raw = args.source.read_bytes()
    else:
        url = f'https://raw.githubusercontent.com/zeux/meshoptimizer/{COMMIT}/js/{filename}'
        with urlopen(url, timeout=30) as response:
            raw = response.read(1_000_000)
    if hashlib.sha256(raw).hexdigest() != digest:
        raise SystemExit('Upstream source checksum mismatch')
    result = unpack_wasm(raw) if wasm_digest else raw
    expected = wasm_digest or digest
    if hashlib.sha256(result).hexdigest() != expected:
        raise SystemExit('Vendored file checksum mismatch')
    target = ROOT / target
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(result)
    print(f'Verified {len(result)} bytes: {expected}')


if __name__ == '__main__':
    main()
