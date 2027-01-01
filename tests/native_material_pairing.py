# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Opt-in installed paired material and private texture regression. Export only."""
import argparse
from dataclasses import dataclass
import json
from pathlib import Path
import struct
from unittest.mock import patch

from native_asset_case import Case, MOUNT, digest, isolated, sha

BODY = 'Characters/Common/Materials/M_Common_Body'
TINT = ('vector', 'BaseTint', 'GlobalParameter', -1)
RGB = [.25, .5, .75]


@dataclass(frozen=True)
class Pair:
    skin: str
    mesh: str
    slot: int
    source: str
    target: str
    base: str
    users: int
    fourth: int

    @property
    def edit(self):
        return {'game_rel': self.source, 'colors': {'BaseTint': [*RGB, self.fourth]}, 'scalars': {}}

    @property
    def selection(self):
        return dict(skin_id=self.skin, mesh=self.mesh, slot_index=self.slot)


EMMA = Pair('1053003', 'Characters/1053/1053003/Meshes/SK_1053_1053003', 1,
            'Characters/1053/1053003/Materials/MI_1053003_Equip_04',
            'Characters/1053/1053003/Materials/Lobby/MI_1053003_Equip_02',
            'Characters/1053/1053003/Texture/T_1053003_Equip_02_D', 8, 1)
WIDOW = Pair('1033003', 'Characters/1033/1033003/Meshes/SK_1033_1033003', 3,
             'Characters/1033/1033003/Materials/MI_1033003_Equip_02',
             'Characters/1033/1033003/Materials/Lobby/MI_1033003_Equip_02',
             'Characters/1033/1033003/Textures/T_1033003_Equip_02_D', 4, 0)
WRONG = 'Characters/1053/1053003/Materials/Lobby/MI_1053003_Equip_04'
CRYSTAL = 'Characters/1053/1053003/Materials/MI_1053003_Equip_08'
CRYSTAL_LOBBY = 'Characters/1053/1053003/Materials/Lobby/MI_1053003_Equip_07'


def f32(value):
    return struct.pack('<f', value).hex()


def zen_imports(data):
    """Pair each package with its public export hash at the original import slot.

    The pilot has one imported object per package. The stock reader returns
    names in first-use order. Refuse duplicates and unused entries rather
    than guessing how to align a more complicated table.
    """
    from atelier.handlers import repair_import_scan
    names = repair_import_scan.imports(data)
    hashes, start, end = struct.unpack_from('<3I', data, 24)
    names_at, = struct.unpack_from('<I', data, 48)
    count, = struct.unpack_from('<I', data, names_at)
    assert count and count == len(names)
    objects, slots = [], []
    for (value,) in struct.iter_unpack('<Q', data[start:end]):
        if value >> 62 == 2:
            assert len(objects) < count
            export = value & 0xffffffff
            key, = struct.unpack_from('<Q', data, hashes + 8 * export)
            assert key
            slots.append(('object', len(objects)))
            objects.append((names[len(objects)], export, f'{key:016x}'))
        else:
            slots.append(('script' if value >> 62 == 1 else 'empty', f'{value:016x}'))
    assert len(objects) == count
    return dict(objects=objects, slots=slots)


def zen_package(toc_path, path):
    from atelier import index
    import io_lib
    toc = io_lib.parse_toc(str(toc_path))
    [slot] = [i for raw, i in io_lib.parse_dir_index(toc)
              if index._virtual_path(raw) == (path + '.uasset', MOUNT)]
    assert toc.chunk_ids[slot][-1] == 1
    assert 0 < toc.offlen[slot][1] <= 4 << 20
    data = io_lib.read_chunk(toc, str(toc_path.with_suffix('.ucas')), slot)
    assert len(data) == toc.offlen[slot][1]
    return dict(package=toc.chunk_ids[slot].hex(), **zen_imports(data))


def checked_imports(saved, reopened, proof):
    """The isolated converter cannot name objects from packages outside the mod.

    Resolve only its exact Object/Export_N markers, after independently verifying
    every Zen import. Require the same outer, class for named objects, and count.
    """
    indices = {package: index for package, index, _ in proof['objects']}
    assert len(saved) == len(reopened)
    for original, actual in zip(saved, reopened):
        if original == actual:
            continue
        assert len(original) == len(actual) == 2 and actual[0] == original[0]
        package = original[0][2]
        assert package in indices and original[0][1] == 'Package'
        assert actual[1] == ('/Script/CoreUObject', 'Object', f'Export_{indices[package]}')
    return saved


def controls(document, path):
    """Record dependency identities, switches and all numeric fields at cooked precision."""
    from atelier.handlers import material, material_rebuild
    export = material._material_export(document, path)
    values = material_rebuild.parameter_values(export)
    assert TINT in values
    numeric = [[*key, [f32(n) for n in (value if isinstance(value, (tuple, list)) else [value])]]
               for key, value in sorted(values.items()) if key != TINT]
    imports = document['Imports']

    def chain(row, seen=()):
        name = (row.get('ClassPackage'), row.get('ClassName'), row['ObjectName'])
        index = row.get('OuterIndex') or 0
        if not index:
            return (name,)
        assert type(index) is int and -len(imports) <= index < 0 and index not in seen
        return (*chain(imports[-index - 1], (*seen, index)), name)

    flags = [prop for prop in material._ex_props(export)
             if prop.get('Name', '').startswith(('Static', 'BasePropertyOverrides'))]
    return dict(tint=list(values[TINT]), numeric_count=len(numeric), numeric_sha256=digest(numeric),
                switches_sha256=digest(flags), imports=sorted(chain(row) for row in imports),
                parent=material._instance_parent(document),
                texture_keys=material_rebuild._texture_layout(export),
                textures=material._mat_textures(document))


def stock(pair):
    from atelier import config, index
    from atelier.handlers import material
    result = {}
    for path in (pair.source, pair.target):
        name, container, mount = index.index_lookup()[path.lower() + '.uasset']
        assert name == path + '.uasset' and mount == MOUNT
        doc = material.read_indexed_material_document(path, container, mount)
        raw = controls(doc, path)
        assert raw['tint'] == [1, 1, 1, pair.fourth]
        assert raw['parent'] == BODY and raw['textures']['BaseColor'] == pair.base
        native = material._import_parameters(path, original=True)
        assert native and native['surface']['parent_path'] == BODY
        [tint] = [c['rgba'] for c in native['colors'] if c['name'] == 'BaseTint']
        assert tint == raw['tint'] and native['textures']['BaseColor'] == pair.base
        result[path] = dict(controls=raw, sha256=digest(doc), mount=mount, container=container,
                            zen=zen_package(Path(config.PAKS) / container, path))
    return result


def compare(original, actual, expected):
    assert set(original) == set(actual)
    for name, value in original.items():
        if name != 'tint':
            assert actual[name] == value, 'An unrelated control changed: ' + name
    assert list(map(f32, actual['tint'])) == list(map(f32, expected)), 'Changed colour or fourth component'
    return dict(tint=actual['tint'], tint_f32=list(map(f32, actual['tint'])),
                unchanged_inputs_sha256=digest({k: v for k, v in actual.items() if k != 'tint'}),
                dependencies=actual['imports'], other_numeric_fields=actual['numeric_count'])


def saved(case, path):
    return case.project / (path + '.json')


def hashes(case, pair):
    return {p: sha(saved(case, p)) if saved(case, p).exists() else None
            for p in (pair.source, pair.target, WRONG, pair.base)}


def check_reopened(case, pair, original, selected, label):
    from atelier import added_assets
    assert sorted(selected) == case.imported()
    assert WRONG not in selected and pair.base not in selected
    before = hashes(case, pair)
    receipt, packages = case.export(selected, label)
    assert hashes(case, pair) == before
    receipt['readback'] = {}
    [toc] = [file for file in (case.report / label / 'containers').glob('*.utoc') if file.name != 'global.utoc']
    # global.utoc supplies script objects, never mod content.
    for path, asset in packages.items():
        proof = zen_package(toc, path)
        assert proof == original[path]['zen'], 'The cooked import map or object hashes changed.'
        decoded = case.report / label / 'decoded' / ('gameplay' if path == pair.source else 'lobby')
        assert not decoded.exists()
        compiled = added_assets._read_package(str(asset.with_suffix('')), decoded)
        actual = controls(compiled, path)
        # A single edit may have come from the fully resolved native cache.
        # Check that richer project graph against the isolated readback too.
        project = controls(json.loads(saved(case, path).read_bytes()), path)
        project_graph = checked_imports(project['imports'], actual['imports'], proof)
        assert project == dict(actual, imports=project_graph)
        actual['imports'] = checked_imports(original[path]['controls']['imports'], actual['imports'], proof)
        readback = compare(original[path]['controls'], actual, [*RGB, pair.fourth])
        readback['zen'] = proof
        readback['sha256'] = digest(compiled)
        readback['project_sha256'] = sha(saved(case, path))
        readback['stock_sha256'] = original[path]['sha256']
        receipt['readback'][path] = readback
    return receipt


def proposal(case, pair, *, model=False, conflict=False):
    source = pair.source
    context = {'selection': pair.selection} if model else {}
    details = case.request('material_params', query={'game_rel': source, 'inspect': '1'})
    assert details.get('inspect')
    context['edit_revision'] = details['edit_revision']
    assert details['ok'] and details['pair_available'] and not details.get('lobby_material')
    discovery = case.request('material_pair', dict(game_rel=source, colors={}, scalars={}, **context))
    assert discovery['ok'] and discovery.get('target') == pair.target, discovery.get('code')
    assert discovery.get('review_id') and discovery['preselect'] is not conflict
    review = case.request('material_pair', dict(pair.edit, previous=discovery['review_id'], **context))
    assert review['ok'] and review['target'] == pair.target
    assert review['action'] == ('review' if conflict else 'allow')
    assert review['preselect'] is not conflict and review['review_id'] != discovery['review_id']
    impact = review['texture_impact']
    assert impact['path'] == pair.base and impact['ownership'] == 'shared' and impact['outcome'] == 'complete'
    assert len(set(impact['importers'])) == impact['importer_count'] == pair.users
    assert {pair.source, pair.target} <= set(impact['importers'])
    record = {k: review[k] for k in ('action', 'target', 'code', 'preselect', 'conflicts', 'texture_impact')}
    payload = dict(pair.edit, inten={}, sync_lobby=True, review_id=review['review_id'],
                   edit_revision=details['edit_revision'])
    return record, payload


def coverage(case, pair, both):
    result = case.job('project/coverage', {'skin_id': pair.skin})
    assert set(result['covered']) == set(case.imported())
    [row] = [r for r in result['rows'] if any(c['gameRel'] == pair.source for c in r['gameplay'])]
    assert row['status'] == 'separate' and len(row['gameplay']) == len(row['lobby']) == 1
    assert row['gameplay'][0]['edited'] and row['lobby'][0]['edited'] is both
    assert row['lobby'][0]['gameRel'] == pair.target and row['gameplay'][0]['slotIndex'] == pair.slot
    assert row['pair_decision']['target'] == pair.target and row['pair_decision']['action'] == 'allow'
    assert not row['pair_decision'].get('review_id')
    return dict(row=row, partial=result['partial'], unmatched=result['unmatched'])


def both_and_single(root, result, pair):
    case = Case(root, pair.skin + '-paired')
    record = result['cases'][pair.skin] = dict(timings=case.timings)
    assert not case.imported()
    original = record['stock'] = stock(pair)
    record['before'] = hashes(case, pair)
    record['decision'], payload = proposal(case, pair, model=pair is EMMA)
    assert not case.imported()
    response = case.request('material_save', payload)
    assert response['ok'] and response['lobby_saved'] == pair.target
    assert not response['partial'] and not response.get('lobby_skipped') and response['undo_id']
    record['after'] = hashes(case, pair)
    assert not case.request('material_save', payload)['ok'] and record['after'] == hashes(case, pair)
    record['coverage'] = coverage(case, pair, True)
    record['pair'] = check_reopened(case, pair, original, [pair.source, pair.target], 'both')
    print('PASS', pair.skin, 'exact pair exported and reopened', flush=True)
    if pair is WIDOW:
        from atelier.handlers import material
        for path in (pair.source, pair.target):
            # Reset reads the native stock graph, which names more of the
            # dependencies than the single-container indexed decoder can.
            pristine = material._original_document(path)
            native = controls(pristine, path)
            proof = original[path]['zen']
            form = 'gameplay' if path == pair.source else 'lobby'
            compiled = case.report / 'both' / 'decoded' / form / (Path(path).name + '.json')
            isolated = controls(json.loads(compiled.read_bytes()), path)
            graph = checked_imports(native['imports'], isolated['imports'], proof)
            assert native == dict(original[path]['controls'], imports=graph)
            assert case.request('material_reset', {'game_rel': path})['ok']
            reset = json.loads(saved(case, path).read_bytes())
            assert reset == pristine and controls(reset, path) == native
        record['reset'] = hashes(case, pair)
        assert not case.request('material_pair_undo', dict(undo_id=response['undo_id']))['ok']
        assert hashes(case, pair) == record['reset']
    else:
        assert case.request('material_pair_undo', dict(undo_id=response['undo_id']))['ok']
        assert not case.imported() and hashes(case, pair) == record['before']
        assert not case.request('material_pair_undo', dict(undo_id=response['undo_id']))['ok']
        record['undo'] = True
    # A reset may leave a saved stock document. Use a clean project to prove
    # that choosing Gameplay alone really leaves the other path absent.
    single = Case(root, pair.skin + '-single')
    record['single_timings'] = single.timings
    proposal(single, pair, model=pair is WIDOW)
    opening = single.request('material_params', query={'game_rel': pair.source, 'inspect': '1'})
    reply = single.request('material_save', dict(pair.edit, sync_lobby=False, inten={},
                                                  edit_revision=opening['edit_revision']))
    assert reply['ok'] and not reply['partial'] and not reply.get('lobby_saved')
    assert not saved(single, pair.target).exists()
    record['single_coverage'] = coverage(single, pair, False)
    record['single'] = check_reopened(single, pair, original, [pair.source], 'gameplay')
    print('PASS', pair.skin, 'Gameplay only, no Lobby material or texture shipped', flush=True)


def rejected_requests(root, result):
    from atelier import storage
    pair = EMMA
    case, other = Case(root, 'reject'), Case(root, 'other')
    record = result['cases']['rejected'] = {'timings': case.timings}
    for label, path in [('wrong_slot', pair.source), ('unmatched', CRYSTAL),
                        ('ambiguous', 'Characters/1053/1053003/Materials/MI_1053003_Hair_02'),
                        ('foreign', 'Characters/1031/1031001/Materials/MI_1031001_Equip_01')]:
        body = dict(game_rel=path, colors={}, scalars={})
        if label == 'wrong_slot':
            body['selection'] = dict(pair.selection, slot_index=10)
        review = case.request('material_pair', body)
        assert review['action'] == 'block' and not review.get('review_id')
        if label == 'unmatched':
            assert review['target'] == CRYSTAL_LOBBY and review['inspectable']
        record[label] = {k: review[k] for k in ('code', 'reason', 'target', 'inspectable')}
    assert not case.imported()
    _, payload = proposal(case, pair)
    assert not other.request('material_save', payload)['ok'] and not other.imported()
    prior = dict(game_rel=pair.target, colors={'BaseTint': [.125, 1, 1, pair.fourth]}, scalars={})
    assert case.request('material_save', prior)['ok']
    before = hashes(case, pair)
    assert not case.request('material_save', payload)['ok']
    assert hashes(case, pair) == before
    record['stale'] = before
    review, overwrite = proposal(case, pair, conflict=True)
    assert review['conflicts'] == [dict(field='BaseTint.R', current=.125, proposed=RGB[0])]
    assert not case.request('material_save', overwrite)['ok'] and hashes(case, pair) == before
    _, replace = proposal(case, pair, conflict=True)
    reply = case.request('material_save', dict(replace, replace_lobby=True))
    assert reply['ok'] and not reply['partial'] and reply['lobby_saved'] == pair.target
    assert case.request('material_pair_undo', dict(undo_id=reply['undo_id']))['ok']
    assert hashes(case, pair) == before and case.imported() == [pair.target]
    record['prior'] = dict(conflicts=review['conflicts'], restored=True)
    fail = Case(root, 'failure')
    _, valid = proposal(fail, pair)
    actual_write, calls = storage.atomic_json, []

    def fail_lobby(path, *args, **kwargs):
        if Path(path) in (saved(fail, pair.source), saved(fail, pair.target)):
            calls.append(Path(path).relative_to(fail.project).as_posix())
            if len(calls) == 2:
                assert saved(fail, pair.source).is_file()
                raise OSError('Simulated second material failure')
        return actual_write(path, *args, **kwargs)

    with patch.object(storage, 'atomic_json', side_effect=fail_lobby):
        answer = fail.request('material_save', valid)
    assert not answer['ok'] and calls == [pair.source + '.json', pair.target + '.json']
    assert not fail.imported() and not any(hashes(fail, pair).values())
    assert not fail.request('material_save', valid)['ok']
    record['failed_transaction'] = dict(attempted=calls, applied=fail.imported(), replay_blocked=True)
    print('PASS selection, project, existing Lobby edit, stale review, second write, rollback and replay', flush=True)


def private_dependency(root, result):
    from atelier import added_assets, config
    from atelier.handlers import meshstudio, material
    case = Case(root, 'private')
    pair = EMMA
    with config.project_context(str(case.project)):
        [link] = [row for row in meshstudio.cooked_slots(pair.mesh) if row['mi'] == pair.source]
        assert link['index'] == pair.slot and link['via'] == 'imports'
    selected = dict(mesh=pair.mesh, material=pair.source, gameRel=pair.base, slotIndex=link['index'],
                    slot=link['slot'], textureSlot='BaseColor', fileType='texture')
    # These routes run the real binding, ownership and package preconditions.
    plan = case.job('private_texture/review', selected)['review']
    assert not case.imported()
    created = case.job('private_texture/create', plan)
    target = created['asset']['game_rel']
    assert case.imported() == sorted([target, pair.source]) and target != pair.base
    record = result['cases']['private'] = dict(owner=pair.source, path=target, original=pair.base, timings=case.timings)
    omitted = case.export([pair.source], 'omitted', refuse=True)
    assert any(r['code'] == 'omitted_texture' and r['path'] == target for r in omitted['issues'])
    record['omitted'] = omitted
    path = case.project / (target + '.png')
    raw = path.read_bytes()
    # A missing file and an unticked file are distinct cases. Move only this
    # new fixture, restoring its exact bytes before the positive control.
    # The report can live on another disk. Keep the reversible rename local
    # to this new project and outside the supported texture extensions.
    parked = path.with_suffix('.held')
    assert not parked.exists() and path.resolve().is_relative_to(case.project)
    path.rename(parked)
    try:
        missing = case.export([pair.source], 'missing', refuse=True)
        assert any(r['code'] == 'missing_texture' and r['path'] == target for r in missing['issues'])
        record['missing'] = missing
    finally:
        assert not path.exists()
        parked.rename(path)
    assert path.read_bytes() == raw
    built, assets = case.export([target, pair.source], 'private-pair',
                                sidecars={target: ['.ubulk', '.uptnl']})
    readback = added_assets._read_package(str(assets[pair.source].with_suffix('')), case.report / 'decoded')
    assert material._mat_textures(readback)['BaseColor'] == target
    assert assets[target].stat().st_size and pair.base not in assets
    record.update(export=built, reopened_link=target)
    print('PASS omitted and missing private dependency blocked, included package points to its private copy', flush=True)


def private_both_forms(root, result):
    from atelier import added_assets
    from atelier.handlers import material
    case = Case(root, 'private-both')
    pair = EMMA  # The matching surfaces use different material names.
    choices = case.job('private_texture/slots', dict(gameRel=pair.base, skin=pair.skin))['slots']
    [selected] = [row for row in choices if row['material'] == pair.source and row['textureSlot'] == 'BaseColor']
    plan = case.job('private_texture/review', dict(selected, bothForms=True))['review']
    assert plan['counterpart']['material'] == pair.target and not case.imported()
    created = case.job('private_texture/create', plan)
    target = created['asset']['game_rel']
    selected = [target, pair.source, pair.target]
    assert case.imported() == sorted(selected)
    built, assets = case.export(selected, 'paired-copy', sidecars={target: ['.ubulk', '.uptnl']})
    for i, owner in enumerate(selected[1:]):
        doc = added_assets._read_package(str(assets[owner].with_suffix('')), case.report / f'decoded-{i}')
        assert material._mat_textures(doc)['BaseColor'] == target
    result['cases']['private_both'] = dict(export=built, timings=case.timings, original=pair.base, target=target)
    print('PASS Reopened Gameplay and Lobby materials use one private texture', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report-dir', type=Path, required=True)
    args = parser.parse_args()
    with isolated(args.report_dir) as (root, result):
        for pair in (EMMA, WIDOW):
            both_and_single(root, result, pair)
        rejected_requests(root, result)
        private_dependency(root, result)
        private_both_forms(root, result)


if __name__ == '__main__':
    main()
