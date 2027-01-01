# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Opt-in before/after CUE4Parse compatibility check using the installed read-only game.

Example: python tests/native_cue_compatibility.py --config <isolated mr_config.json>
         --reference <old AtelierNative executable> --candidate <new executable> --out <scratch>
For a framework-dependent candidate DLL pass --dotnet <dotnet executable>.
Never writes to the game's Pak or mods directories.
"""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import statistics
import struct
import subprocess
import time

ROOT = 'Marvel/Content/Marvel/'
LOKI = 'Characters/1016/'
LADY = ('1016002', '1016502', '1016504')
MAGIK_MESH = 'Characters/1029/1029100/Meshes/10290/SK_10290_1029100'
MAGIK_IDLE = 'Characters/1029/1029001/Animations/10290/Idle_N'
STATIC = 'Characters/1064/1064500/Weapons/Pot/Meshes/SM_WP_1064500_Pot'


def mesh(skin, lobby=False):
    suffix = '_Lobby' if lobby else ''
    return f'{LOKI}{skin}/Meshes/SK_1016_{skin}{suffix}'


def preview_assets():
    return [mesh(skin, lobby) for skin in ('1016001', *LADY)
            for lobby in (False, True)] + [MAGIK_MESH, STATIC]


def idle(skin, lobby=False):
    if skin == '1016001':
        return (f'{LOKI}{skin}/Animations/HeroDetails/Lobby_Stand_Idle' if lobby
                else f'{LOKI}{skin}/Animations/Idle_N')
    return (f'{LOKI}{skin}/Animations/HeroDetails/HoverIdle' if lobby
            else f'{LOKI}1016502/Animations/Idle_N')


def extras(item):
    value = item.get('extras')
    if isinstance(value, str):
        # The old SharpGLTF writer sometimes stored this as encoded JSON.
        value = json.loads(value)
    return value if isinstance(value, dict) else {}


def glb_summary(path):
    with path.open('rb') as handle:
        magic, version, total, size, tag = struct.unpack('<5I', handle.read(20))
        assert (magic, version, tag) == (0x46546C67, 2, 0x4E4F534A)
        assert total == path.stat().st_size
        gltf = json.loads(handle.read(size))
    primitives = [primitive for group in gltf['meshes'] for primitive in group['primitives']]
    accessors = gltf['accessors']
    nodes = gltf.get('nodes', [])
    parents = {i: node.get('name', '') for node in nodes for i in node.get('children', [])}
    joints = {i for skin in gltf.get('skins', []) for i in skin['joints']}
    position_boxes = [(accessors[p['attributes']['POSITION']]['min'],
                       accessors[p['attributes']['POSITION']]['max']) for p in primitives]
    bounds = [[fn(pair[i][axis] for pair in position_boxes) for axis in range(3)]
              for i, fn in enumerate((min, max))]
    return {
        'bounds': bounds,
        'triangles': sum(accessors[p['indices']]['count'] // 3 for p in primitives),
        'attributes': sorted({key for p in primitives for key in p['attributes']}),
        'bones': sorted((nodes[i]['name'], parents.get(i, '')) for i in joints),
        'bind_pose': {nodes[i]['name']: (nodes[i].get('translation', [0, 0, 0]),
                                        nodes[i].get('rotation', [0, 0, 0, 1]),
                                        nodes[i].get('scale', [1, 1, 1])) for i in joints},
        'morphs': sorted({name for item in gltf['meshes'] for name in extras(item).get('targetNames', [])}),
        'materials': {str(extras(m).get('atelier_slot_index')): m.get('name')
                      for m in gltf.get('materials', [])},
    }


def call(process, **request):
    process.stdin.write(json.dumps({'id': 'compatibility', **request}) + '\n')
    process.stdin.flush()
    line = process.stdout.readline()
    assert line, f'Import server closed while handling {request["action"]}'
    response = json.loads(line)
    assert response.get('ok'), (request['action'], request.get('asset'), response.get('error'))
    return response['data'], response['elapsed_ms']


def argv_for(path, dotnet):
    resolved = str(path.resolve())
    return [dotnet, resolved] if path.suffix.casefold() == '.dll' else [resolved]


def snapshot(argv, config, root):
    root.mkdir(parents=True, exist_ok=True)
    options = ['--paks', config['paks'], '--aes', config['aes_key'], '--usmap', config['usmap']]
    with (root / 'import.log').open('w', encoding='utf-8') as log:
        with subprocess.Popen([*argv, 'serve'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log,
                              text=True, encoding='utf-8', cwd=root) as process:
            try:
                init, cold = call(process, action='initialize', paks=config['paks'], aes=config['aes_key'],
                                  usmap=config['usmap'], cache_root=str(root / 'cache'))
                previews, warm = {}, []
                for asset in preview_assets():
                    data, millis = call(process, action='mesh', asset=ROOT + asset)
                    warm.append(millis)
                    model = root / 'cache' / 'gltf' / (ROOT + asset + '.glb')
                    assert Path(data['path']) == model
                    geometry = glb_summary(model)
                    slots = data['metadata']['slots']
                    gltf_slots = [slot for slot in data['metadata']['gltf_materials'] if slot]
                    assert geometry['triangles'] > 0 and 'POSITION' in geometry['attributes']
                    assert slots and gltf_slots, (asset, 'no source-slot metadata')
                    assert len(gltf_slots) == len(geometry['materials'])
                    assert all(0 <= slot['slot_index'] < len(slots) for slot in gltf_slots)
                    assert not geometry['morphs'], (asset, 'preview must not contain morphs')
                    previews[asset] = dict(geometry=geometry, slots=slots, elapsed_ms=millis)
                _, rest = call(process, action='mesh', asset=ROOT + mesh('1016002'))
                texture, _ = call(process, action='texture', asset=ROOT + LOKI + '1016002/Textures/T_1016002_Body_D')
                block_digest = hashlib.sha256(Path(texture.pop('path')).read_bytes()).hexdigest()
                stats, _ = call(process, action='stats')
                assert init['protocol'] == 1 and stats['initializations'] == 1, (init, stats)
                assert stats['pid'] == init['pid']
                portable, _ = call(process, action='export_mesh', asset=ROOT + mesh('1016002'),
                                   out=str(root / 'portable'), lods='all', morphs=True)
                model = Path(portable['path'])
                assert model.is_file() and model.is_relative_to(root / 'portable')
                exports = {str(path.relative_to(root / 'portable')).replace(os.sep, '/'): glb_summary(path)
                           for path in (root / 'portable').rglob('*.glb')}
            finally:
                process.stdin.close()
                process.wait(timeout=20)
    poses = {}
    for skin in ('1016001', *LADY):
        for lobby in (False, True):
            asset, clip = mesh(skin, lobby), idle(skin, lobby)
            target = root / ('pose-' + Path(asset).name + '.json')
            clock = time.perf_counter()
            run = subprocess.run([*argv, 'animation', *options, '--mesh', ROOT + asset,
                                  '--animation', ROOT + clip, '--out', str(target)],
                                 capture_output=True, text=True, cwd=root, timeout=90)
            assert run.returncode == 0, (asset, clip, run.stderr)
            pose = json.loads(target.read_bytes())
            assert pose['version'] == 2 and pose['space'] == 'atelier-gltf-local'
            assert pose['source'] == ROOT + clip
            tracks = {track['bone']: track for track in pose['tracks']}
            sampled = {}
            for name in ('hand_r', 'weapon_r', 'Scepter_Root', 'Scepter_Align', 'Scepter_hand_ik'):
                track = tracks[name]
                count = len(track['times'])
                sampled[name] = [(track['positions'][3*i:3*i+3], track['rotations'][4*i:4*i+4])
                                 for i in (0, count // 3, count // 2, count - 1)]
            poses[asset] = {'tracks': len(tracks), 'duration': pose['duration'], 'sampled': sampled,
                            'elapsed_ms': round((time.perf_counter() - clock) * 1000)}
    return {'init_ms': cold, 'mount_files': init['files'], 'preview_median_ms': statistics.median(warm),
            'repeat_preview_ms': rest, 'texture': {'sha256': block_digest, **texture},
            'previews': previews, 'exports': exports, 'poses': poses}


def assert_glb_parity(old, new, label):
    for key in old:
        if key not in ('bounds', 'bind_pose'):
            assert old[key] == new[key], (label, key)
    for lhs, rhs in zip(old['bounds'], new['bounds'], strict=True):
        assert max(abs(a - b) for a, b in zip(lhs, rhs, strict=True)) < 1e-5, (label, 'bounds', lhs, rhs)


    # Matching joint names and upright rest geometry do not prove that a
    # decoded animation uses the same local basis as the mesh's inverse binds.
    assert old['bind_pose'].keys() == new['bind_pose'].keys(), (label, 'bind joints')
    for name, (p, q, s) in old['bind_pose'].items():
        np, nq, ns = new['bind_pose'][name]
        assert max(abs(a - b) for a, b in zip(p, np, strict=True)) < 1e-5, (label, name, 'bind translation')
        assert max(abs(a - b) for a, b in zip(s, ns, strict=True)) < 1e-5, (label, name, 'bind scale')
        assert abs(sum(a * b for a, b in zip(q, nq, strict=True))) > .9999, (label, name, 'bind rotation', q, nq)


def assert_animation_parity(old, new):
    assert old.keys() == new.keys()
    for asset in old:
        reference, candidate = old[asset], new[asset]
        assert reference['tracks'] == candidate['tracks'] and abs(reference['duration'] - candidate['duration']) < .001, asset
        for track in reference['sampled']:
            for (p, q), (np, nq) in zip(reference['sampled'][track], candidate['sampled'][track], strict=True):
                assert max(abs(a - b) for a, b in zip(p, np, strict=True)) < .002, (asset, track, p, np)
                # A quaternion and its negation denote the same rotation.
                assert abs(sum(a * b for a, b in zip(q, nq, strict=True))) > .9999, (asset, track, q, nq)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', required=True, type=Path)
    parser.add_argument('--reference', required=True, type=Path)
    parser.add_argument('--candidate', required=True, type=Path)
    parser.add_argument('--dotnet', default='dotnet')
    parser.add_argument('--out', required=True, type=Path)
    args = parser.parse_args()
    config = json.loads(args.config.read_text(encoding='utf-8-sig'))
    out = args.out.resolve()
    paks = Path(config['paks']).resolve()
    assert not out.is_relative_to(paks) and out != Path().resolve(), 'Use an isolated output directory'
    assert not (out / 'reference').exists() and not (out / 'candidate').exists(), 'Use a fresh output directory'
    notes = {}
    for label, native in [('reference', args.reference), ('candidate', args.candidate)]:
        notes[label] = snapshot(argv_for(native, args.dotnet), config, out / label)
        print(f'Captured {label}: {notes[label]["preview_median_ms"]}ms median preview export', flush=True)
        (out / 'snapshots.json').write_text(json.dumps(notes, indent=2), encoding='utf-8')
    old, new = notes['reference'], notes['candidate']
    assert old['texture'] == new['texture'], 'Compressed texture blocks or cache metadata changed'
    assert old['previews'].keys() == new['previews'].keys()
    for asset in old['previews']:
        assert old['previews'][asset]['slots'] == new['previews'][asset]['slots'], (asset, 'slots')
        assert_glb_parity(old['previews'][asset]['geometry'], new['previews'][asset]['geometry'], asset)
    assert old['exports'].keys() == new['exports'].keys(), 'Portable LOD paths changed'
    for path in old['exports']:
        assert_glb_parity(old['exports'][path], new['exports'][path], path)
    assert_animation_parity(old['poses'], new['poses'])
    print('PASS original paths, eight Loki preview and animation pairs, Magik bind pose, static mesh, slot bindings, texture blocks and portable LODs', flush=True)


if __name__ == '__main__':
    main()
