# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Opt-in, read-only cooking survey. Sample several costumes per hero, including Lobby forms."""
import argparse
from collections import Counter, defaultdict
import json
import os
from pathlib import Path
import random
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def sample(paths, count, seed):
    """Stratify by hero and report the seed for repeatable follow-up checks."""
    from atelier.handlers.hair_swap import _BODY
    groups = defaultdict(lambda: defaultdict(list))
    for path in sorted(paths):
        if m := _BODY.fullmatch(path):
            groups[m[1]][bool(m[5])].append(path)
    rng = random.Random(seed)
    for hero, forms in groups.items():
        bodies = forms[False]
        selected = rng.sample(bodies, min(count, len(bodies)))
        yield from selected
        if forms[True]:
            paired = [body + '_Lobby' for body in selected if body + '_Lobby' in forms[True]]
            yield rng.choice(paired or forms[True])


def inspect(path):
    from atelier.handlers import hair_swap, mesh, meshedit, meshstudio, mesh_lods, meshsurvey, skinnames
    result = dict(path=path, label=skinnames.skin_name(path.split('/')[2]))
    try:
        slots = [s for s in meshstudio.cooked_slots(path)
                 if re.search('hair|braid|bang|strand|ponytail|头发|发丝', str(s), re.I)]
        result['slots'] = slots
        if not slots:
            return dict(result, status='no labelled hair')
        base = meshedit._resolve_base(path)
        result['layout'] = meshsurvey.probe(base)['status']
        model = mesh.Mesh(base)
        maps = mesh_lods.load_material_maps(base)
        names = mesh.material_fnames(model.materials)
        selected = {slot['index'] for slot in slots}
        result['lods'] = []
        for i, lod in enumerate(model.lods):
            rank = lod.get('layout', {}).get('source_index', i)
            mapping = maps[rank] if rank < len(maps) else []
            parts = []
            for part in lod['sections']:
                index = mesh_lods.material_index(part, mapping)
                if index in selected:
                    palette = [model.bones[k]['name'] for k in model.section_bonemap(part)]
                    parts.append(dict(index=index, name=names[index], bones=palette, vertices=part['num_verts'],
                                      triangles=part['num_tris'], cloth=part.get('cloth_asset', -1)))
            result['lods'].append(dict(level=rank, parts=parts, channels=model.uvs(lod).shape[1],
                                       colours=model.colors(lod) is not None, influences=lod['max_bone_influences']))
        body = hair_swap._load(path)
        result['roles'] = sorted(body.roles)
        result['attachments'] = body.attachments
        result['lines'] = 'separate' if body.standalone else 'mixed' if body.strands else 'integrated'
        if body.strands:
            counts = []
            for level in range(len(body.levels)):
                lines = hair_swap._lines(body, level, hair_swap._sections(body.model, level))
                counts.append(len(lines['triangles']) if lines else 0)
            result['line_triangles'] = counts
        result['status'] = 'separate scalp'
    except (ValueError, RuntimeError, OSError, NotImplementedError) as error:
        result.update(status=type(error).__name__, reason=str(error)[:240])
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report-dir', type=Path, required=True)
    parser.add_argument('--seed', type=int, default=20261217)
    parser.add_argument('--per-hero', type=int, default=2)
    parser.add_argument('--start-at', type=int, default=1,
                        help='Resume the same seeded sample in a fresh report at this 1-based mesh number.')
    args = parser.parse_args()
    if not os.environ.get('ATELIER_DATA_DIR') or args.per_hero < 1:
        parser.error('Use configured disposable data and at least one Gameplay sample per hero.')
    from atelier import config
    from atelier.web import routes
    from atelier.index import index_lookup
    root = args.report_dir.resolve()
    paks = Path(config.PAKS).resolve()
    if root.exists() or root.is_relative_to(paks) or Path(config.DATA_ROOT).resolve().is_relative_to(paks):
        parser.error('Use a new report folder and disposable data outside the game Paks.')
    root.mkdir(parents=True)
    counts = Counter()
    try:
        paths = list(sample((p[:-7] for p, _, _ in index_lookup().values() if p.endswith('.uasset')),
                            args.per_hero, args.seed))
        if not 1 <= args.start_at <= len(paths):
            parser.error('Start within the selected sample.')
        (root/'selection.json').write_text(json.dumps(dict(seed=args.seed, paths=paths), indent=2), 'utf-8')
        print('SAMPLE', len(paths), 'meshes across', len({p.split('/')[1] for p in paths}), 'heroes', flush=True)
        with (root/'meshes.jsonl').open('w', encoding='utf-8') as output:
            for number, path in enumerate(paths[args.start_at-1:], args.start_at):
                try:
                    row = inspect(path)
                except Exception as error:
                    row = dict(path=path, status='unexpected', reason=f'{type(error).__name__} {str(error)[:140]}')
                output.write(json.dumps(row, ensure_ascii=False) + '\n')
                output.flush()
                counts[row['status']] += 1
                print('CHECKED', number, path.split('/')[-1], row['status'], flush=True)
        print('TOTALS', dict(counts), flush=True)
        if not paths or counts['unexpected']:
            raise SystemExit(1)
    finally:
        routes.shutdown(6)


if __name__ == '__main__':
    main()
