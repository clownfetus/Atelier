# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Opt-in Polar Panther read-only route and binding check on an isolated installation."""
import argparse
from collections import Counter
from pathlib import Path

from native_asset_case import Case, MOUNT, digest, isolated, sha

SKIN = '1026002'
CHARACTER = 'Characters/1026/' + SKIN + '/'
EFFECTS = 'VFX/Particles/Characters/1026/'
ACTORS = {CHARACTER + SKIN + suffix for suffix in ('_ChildBP', '_ShowBP')}
SYSTEMS = {EFFECTS + SKIN + '/NS_1026002_Glow_86_0' + n for n in '1234'}
SEQUENCES = {CHARACTER + 'Animations/MVP/LS_1026002308_' + k: count for k, count in (
    ('MVP_VFX', 49), ('MVP_VFXShell', 11), ('MVPlight', 7))}
ENDPOINT = 'assembly/costume_effects'


def snapshot(folder):
    return {str(path.relative_to(folder)): sha(path) for path in folder.rglob('*') if path.is_file()}


def check(root, result):
    from atelier import index
    case = Case(root, 'actors')
    record = result['cases'][SKIN] = {'timings': case.timings, 'inspections': {}}
    assert not case.imported()
    before = snapshot(case.project)
    candidates = sorted(n[:-7] for n, _, mount in index.prefix_entries(EFFECTS)
                        if mount == MOUNT and n.endswith('.uasset') and '/NS_' in n
                        and SKIN in n.split('/')[4:-1])
    record['candidates'] = candidates
    overview = record['references'] = case.job(ENDPOINT, {'skin_id': SKIN})
    links, sequences, actors, unobserved = [], Counter(), set(), set()
    for group in overview['groups']:
        sources = set(group['sources'])
        for effect in group['effects']:
            path = effect['game_rel']
            links.append(path)
            assert effect['action'] == 'block' and effect['outcome'] == 'complete', path
            assert {row['source'] for row in effect['proof']} == sources
            for row in effect['proof']:
                assert row['imports'] and row['source_export'] is not None
                assert all(i['package'] and i['property'] and i['object'] for i in row['imports'])
            if group['context'] == 'actor':
                assert set(group['forms']) == {'gameplay', 'lobby'} and sources == ACTORS
                assert all(p['source_class'] == 'BlueprintGeneratedClass' and p['actors'] for p in effect['proof'])
                actors.add(path)
            elif group['context'] == 'sequence':
                assert path.startswith(EFFECTS + 'MVP/' + SKIN + '/') and not group['forms']
                assert all(p['source_class'] == 'LevelSequence' for p in effect['proof'])
                sequences.update(sources)
            else:
                assert group['context'] == 'unobserved' and not sources and not group['forms']
                assert path.startswith(EFFECTS + 'Emote/' + SKIN + '/')
                unobserved.add(path)
    assert not overview['issues'] and overview['outcome'] == 'complete' and overview['eligible'] == 0
    assert actors == SYSTEMS and sequences == SEQUENCES and len(unobserved) == 6
    assert sorted(links) == candidates and overview['total'] == len(candidates) == 77
    print('PASS 77 systems. Four actor, 67 sequence and six with no observed importer.', flush=True)
    for path in sorted(actors):
        answer = case.job(ENDPOINT, {'skin_id': SKIN, 'inspect': path})
        detail = record['inspections'][path] = answer['inspection']
        assert answer['generation'] == overview['generation'] and digest(answer['groups']) == digest(overview['groups'])
        assert detail['game_rel'] == path and detail['class'] == 'NiagaraSystem'
        assert detail['eligible'] == 0 and detail['action'] == 'block' and detail['sidecar'] == 'absent'
        assert detail['outcome'] == answer['outcome'] == 'partial'
        assert len(detail['unsupported_exports']) == 3 and detail['total_exports'] == 15
        bindings = [b for g in detail['groups'] for b in g['bindings']]
        assert len(bindings) == len({b['export_index'] for b in bindings}) == 12
        assert all('purpose' in b['codes'] and b['action'] == 'block' and b['reasons'] for b in bindings)
        assert all(g['samples_sha256'] and len(g['export_indices']) == len(g['bindings']) for g in detail['groups'])
        print('PASS', path.rsplit('/', 1)[-1], len(detail['groups']), 'groups, 12 bindings, three unsupported', flush=True)
    assert not case.imported() and snapshot(case.project) == before
    record['project_unchanged'] = True


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report-dir', type=Path, required=True)
    with isolated(parser.parse_args().report_dir) as (out, report):
        check(out, report)
