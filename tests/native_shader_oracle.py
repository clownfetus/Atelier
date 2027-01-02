# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Check one explicit cooked SM6 BasePass permutation in a configured Windows scratch profile.

This is a read-only stock lookup. The default fixture is a shader with a known
type and vertex factory. No code is extracted, modified or executed.
"""
import argparse
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--asset', default='Characters/1028/1028500/Materials/MI_1028500_Weapon_01')
    parser.add_argument('--quality', default='Num')
    parser.add_argument('--vertex-factory', default='2812ce80e249a3bc')
    parser.add_argument('--shader-type', default='4507f03a199c6526')
    parser.add_argument('--permutation', type=int, default=0)
    parser.add_argument('--pipeline')
    parser.add_argument('--inspect', action='store_true', help='Show candidate resources without selecting a pass')
    args = parser.parse_args()
    if not os.environ.get('ATELIER_DATA_DIR'):
        parser.error('Set ATELIER_DATA_DIR to a configured scratch profile')
    from atelier import shader_oracle
    if args.inspect:
        material, package = shader_oracle.inspect_material(args.asset)
        print(json.dumps(dict(material=material, package=package), indent=2))
        return
    result = shader_oracle.lookup_pixel(args.asset, quality=args.quality, vertex_factory=args.vertex_factory,
                                        shader_type=args.shader_type, permutation=args.permutation,
                                        pipeline=args.pipeline)
    assert result['frequency'] == 3 and result['chain'][0] == args.asset
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
