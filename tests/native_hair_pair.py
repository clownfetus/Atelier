# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Opt-in Storm hair comparison across Gameplay and Lobby. Disposable data, Export only."""
import argparse
from pathlib import Path

from native_asset_case import Case, MOUNT, isolated, sha

TARGET = 'Characters/1015/1015502/Meshes/SK_1015_1015502'
DONOR = 'Characters/1015/1015800/Meshes/SK_1015_1015800'
FORMS = {'gameplay': (TARGET, DONOR), 'lobby': (TARGET + '_Lobby', DONOR + '_Lobby')}
DEPENDENCIES = ('CreateBeforeSerializationDependencies', 'SerializationBeforeSerializationDependencies',
                'CreateBeforeCreateDependencies', 'SerializationBeforeCreateDependencies')


def check_response(endpoint, reply):
    if not reply.get('ok'):
        raise ValueError(reply.get('error') or f'{endpoint} refused this request.')
    if endpoint.startswith('jobs/'):
        job = reply['job']
        if job['state'] in ('failed', 'cancelled', 'interrupted'):
            raise ValueError(job.get('error') or (job.get('result') or {}).get('error') or job['state'])
    if endpoint == 'project/export_dependencies' and reply['action'] == 'block':
        raise ValueError(str([(r.get('code'), r.get('path')) for r in reply['issues']]))
    if endpoint == 'install_mod' and reply.get('skipped'):
        raise ValueError('Skipped during export: ' + str(reply['skipped']))
    return reply


class StormCase(Case):
    def request(self, endpoint, body=None, *, query=None):
        return check_response(endpoint, super().request(endpoint, body, query=query))


def chosen_parts(response, donor):
    candidates = [r for r in response['candidates'] if r['game_rel'] == donor]
    if not candidates:
        blocked = next((r['reason'] for r in response.get('blocked', ()) if r['game_rel'] == donor), None)
        raise ValueError(blocked or response.get('reason') or 'The exact donor is absent from the chooser.')
    [choice] = candidates
    return choice['parts']


def layout(model, document):
    """Read the binary slots, owning export and authored remaps from the same package."""
    from atelier.handlers import mesh, mesh_lods, meshgraft
    from atelier.unreal_refs import imported_package
    name = Path(model.base).name
    maps = mesh_lods.material_maps(document, name)
    assert len(maps) == len(model.lods) > 0, 'Incomplete LOD material maps'
    keys, names = mesh.material_slot_names(model.materials), mesh.material_fnames(model.materials)
    owner = meshgraft._slot_export(document, len(model.uasset), model.materials[0]['pkg_off'])
    assert owner['ObjectName'] == name
    refs = {ref for field in DEPENDENCIES for ref in owner.get(field) or ()}
    loads = {pkg[1] for ref in refs if (pkg := imported_package(document, ref))}
    slots = []
    for i, slot in enumerate(model.materials):
        assert meshgraft._slot_export(document, len(model.uasset), slot['pkg_off']) is owner
        ref = slot['pkg_idx']
        pkg = imported_package(document, ref)
        slots.append(dict(key=keys[i], name=names[i], material=pkg[1] if pkg else None, linked=ref in refs))
    levels = []
    for level, (lod, mapping) in enumerate(zip(model.lods, maps)):
        sections = [[section['mat'], mesh_lods.material_index(section, mapping)] for section in lod['sections']]
        assert sections and all(0 <= index < len(slots) for _, index in sections), level
        levels.append(dict(storage=lod['buf'], sections=sections,
                           disabled=[i for i, s in enumerate(lod['sections']) if s.get('disabled')],
                           vertices=sum(s['num_verts'] for s in lod['sections']),
                           triangles=sum(s['num_tris'] for s in lod['sections'])))
    return dict(bones=len(model.bones), maps=maps, loads=sorted(loads), slots=slots, lods=levels)


def compare_layout(before, donor, after, repoints):
    """Preserve existing load edges and original section indices even when the cut adds slots."""
    expected = set(before['loads']) | set(repoints.values())
    actual = set(after['loads'])
    assert actual == expected, ('Changed mesh load dependencies', sorted(expected - actual), sorted(actual - expected))
    assert repoints and set(repoints.values()) <= {r['material'] for r in donor['slots'] if r['linked']}
    for key in ('bones', 'maps'):
        assert before[key] == after[key], key
    old = before['slots']
    assert len(old) <= len(after['slots'])
    assert set(repoints) <= {r['key'] for r in after['slots']}
    for i, slot in enumerate(after['slots']):
        key = slot['key']
        if i < len(old):
            assert (slot['name'], key) == (old[i]['name'], old[i]['key']), key
        if key in repoints:
            assert slot['material'] == repoints[key] and slot['linked'], key
        else:
            assert i < len(old) and slot == old[i], key
    assert len(before['lods']) == len(after['lods']) == len(after['maps'])
    used = set()
    for level, (source, result) in enumerate(zip(before['lods'], after['lods'])):
        assert source['storage'] == result['storage'], level
        assert source.get('disabled', []) == result.get('disabled', []), ('Changed hidden sections', level)
        n = len(source['sections'])
        assert result['sections'][:n] == source['sections'], ('Changed LOD section mapping', level)
        for raw, effective in result['sections'][n:]:
            assert len(old) <= raw == effective < len(after['slots']), ('Invalid split at LOD', level)
        used.update(after['slots'][index]['key'] for _, index in result['sections'])
    assert set(repoints) <= used, 'A repointed slot has no geometry'


def indexed(path):
    from atelier.index import index_lookup
    name, container, mount = index_lookup()[path.lower() + '.uasset']
    assert name == path + '.uasset' and mount == MOUNT, path
    return container


def donor_inputs(path):
    """Check every direct parent and authored texture against its exact installed path."""
    from atelier.handlers import material
    container = indexed(path)
    doc = material.read_indexed_material_document(path, container, MOUNT)
    parent = material._instance_parent(doc)
    assert parent, ('No installed parent', path)
    slots = material.unique_texture_slots(doc, path)
    textures = {name: slot['game_rel'] for name, slot in slots.items()}
    array = material._gn(material._ex_props(doc['Exports'][0]), 'TextureParameterValues') or {}
    for row in array.get('Value') or ():
        ref = material._gn(row['Value'], 'ParameterValue') or {}
        if ref.get('Value'):
            assert material._mat_pname(row) in textures, ('Unresolved texture', path)
    return dict(container=container, parent=parent, textures=textures,
                packages={p: indexed(p) for p in sorted({parent, *textures.values()})})


def review(case, row):
    from atelier import added_assets
    from atelier.handlers import hair_swap as hair, mesh, meshfit_preview
    target, donor = row['target'], row['donor']
    before = case.imported()
    row['phase'] = 'chooser'
    options = case.job('hair_swap/choices', dict(game_rel=target, preferred=donor))
    row['chooser'] = dict(checked=options['checked'], unreadable=options['unreadable'])
    try:
        parts = chosen_parts(options, donor)
    except ValueError:
        # Check the same donor's preview refusal independently. Never accept a disagreement.
        try:
            unexpected = case.job('hair_swap/preview', dict(game_rel=target, donor=donor))
        except ValueError as error:
            row['preview_refusal'] = str(error)
        else:
            case.request('mesh_fit_discard', dict(fit_token=unexpected['fit_token']))
            row['preview_refusal'] = 'Chooser and preview disagree. Discarded the preview.'
        raise
    row['chooser']['parts'] = parts
    row.update(phase='source meshes', sources={})
    for label, path in (('target_mesh', target), ('donor_mesh', donor)):
        body = hair._load(path, donor=path == donor)
        row['sources'][path] = dict(container=indexed(path), hashes=body.stamp)
        base = body.model.base
        assert Path(base).name == Path(path).name
        row[label] = layout(body.model, added_assets._read_package(base, case.report / row['form'] / label))
        assert body.levels == [[s[1] for s in level['sections']] for level in row[label]['lods']], path
        if path == target:
            row['streamed'] = bool(body.model.ubulk)
        del body
    row['phase'] = 'preview'
    fit = case.job('hair_swap/preview', dict(game_rel=target, donor=donor, parts=parts))
    assert (fit['game_rel'], fit['donor'], fit['state']) == (target, donor, 'fit-preview')
    selected = [r['id'] for r in fit['validation']['parts'] if r['selected']]
    assert selected and (parts is None or set(selected) == set(parts))
    assert case.imported() == before and not hair.saved(target)
    with meshfit_preview.use(fit['fit_token']) as trial:
        assert trial.game_rel == target and mesh.is_current_preview(trial.preview) and trial.blend is None
        row['preview_sha256'] = sha(trial.preview)
    row['phase'] = 'accept'
    saved = case.job('mesh_fit_accept', dict(fit_token=fit['fit_token'], reviewed=True))
    assert saved['game_rel'] == target and saved['state'] == 'hair-swap'
    assert case.imported() == sorted([*before, target])
    record = hair.saved(target)
    assert record['donor'] == donor and record['parts'] == selected
    assert sha(hair.preview(target, record)) == row['preview_sha256']
    assert record['validation'] == fit['validation'] == saved['validation']
    assert record['target_files'] == row['sources'][target]['hashes']
    assert record['donor_files'] == row['sources'][donor]['hashes']
    row.update(parts=selected,
               validation={k: v for k, v in fit['validation'].items() if k != 'material_previews'},
               recipe_sha256=sha(case.project / (target + '.mesh.json')))


def readback(case, row, asset):
    from atelier import added_assets
    from atelier.handlers import hair_swap as hair, mesh, meshgraft
    from native_hair_swap import compare_geometry
    target, donor = row['target'], row['donor']
    assert asset.name == Path(target).name + '.uasset'
    assert sha(case.project / (target + '.mesh.json')) == row['recipe_sha256']
    record = hair.saved(target)
    assert sha(hair.preview(target, record)) == row['preview_sha256']
    original = hair._load(target)
    other = hair._load(donor, donor=True)
    assert original.stamp == record['target_files'] and other.stamp == record['donor_files']
    cooked = mesh.Mesh(str(asset.with_suffix('')))
    folder = case.report / row['form'] / 'reopened'
    row['reopened'] = layout(cooked, added_assets._read_package(cooked.base, folder))
    row['phase'] = 'material and load dependencies'
    info = row['validation']
    repoints = info['material_donors']
    compare_layout(row['target_mesh'], row['donor_mesh'], row['reopened'], repoints)
    meshgraft.verify_repoints(str(asset), repoints)
    row['inputs'] = {path: donor_inputs(path) for path in sorted(set(repoints.values()))}
    row['phase'] = 'geometry and skin weights'
    assert len(cooked.bones) == info['rig_bones'] and len(cooked.lods) == info['lods']
    compare_geometry(original, other, cooked, set(row['parts']), record, {'validation': info})
    options, roles, slots, _, layers, _ = hair._fit_plan(original, other, row['parts'], [])
    names = mesh.material_slot_names(cooked.materials)
    assert repoints == {names[i]: path for i, path in slots.items()}
    for level, lod in enumerate(cooked.lods):
        # Include every influence on each replaced or appended section, including those beyond eight.
        expected = hair._fit_level(original, other, level, options, roles, layers)[2]
        actual = hair.copy_skin_rows(cooked, lod, hair._sections(cooked, level))
        assert expected == actual, ('Skin weights changed', level)
    row['phase'] = 'verified'


def restore(case):
    from atelier.handlers import hair_swap, meshreplace
    lobby = TARGET + '_Lobby'
    files = [case.project / (lobby + ext) for ext in ('.mesh.json', '.mesh.glb')]
    before = {file.suffix: sha(file) for file in files}
    receipt = case.job('revert_imported', dict(game_rel=TARGET))
    assert receipt['game_rel'] == TARGET and receipt['state'] == 'original'
    assert not hair_swap.saved(TARGET) and meshreplace.is_original(TARGET)
    assert not (case.project / (TARGET + '.mesh.glb')).exists()
    assert case.imported() == sorted([TARGET, lobby]) and hair_swap.saved(lobby)['donor'] == DONOR + '_Lobby'
    assert before == {file.suffix: sha(file) for file in files}
    return dict(gameplay='original', lobby='hair-swap', unchanged_lobby=before)


def run(case, result):
    assert not case.imported()
    selected, sidecars = [], {}
    for form, (target, donor) in FORMS.items():
        result['phase'] = form
        row = result['cases'][form] = dict(form=form, target=target, donor=donor, phase='chooser')
        try:
            review(case, row)
        except ValueError as exc:
            row['refusal'] = str(exc)
            result.setdefault('first_failure', dict(form=form, phase=row['phase'], reason=row['refusal']))
            assert case.imported() == sorted(selected)
            continue
        selected.append(target)
        if row['streamed']:
            sidecars[target] = ['.ubulk']
    if selected:
        result['phase'] = 'export'
        result['export'], reopened = case.export(selected, 'pair', sidecars=sidecars)
        for row in result['cases'].values():
            if row['target'] in selected:
                result['phase'] = row['form']
                row['phase'] = 'reopen'
                try:
                    readback(case, row, reopened[row['target']])
                except (AssertionError, KeyError, OSError, RuntimeError, ValueError) as error:
                    row['failure'] = str(error)[:500] or type(error).__name__
                    result.setdefault('first_failure', dict(form=row['form'], phase=row['phase'], reason=row['failure']))
    if 'first_failure' in result:
        raise AssertionError(result['first_failure'])
    result['phase'] = 'restore'
    result['restore'] = restore(case)
    result['phase'] = 'complete'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report-dir', type=Path, required=True)
    args = parser.parse_args()
    with isolated(args.report_dir) as (root, result):
        from atelier import config
        case = StormCase(root, 'storm')
        result.update(project=case.name, timings=case.timings)
        with config.project_context(str(case.project)):
            try:
                run(case, result)
            except Exception as error:
                phase = result.get('phase', 'review')
                row = result['cases'].get(phase, {})
                result.setdefault('first_failure', dict(form=row.get('form'), phase=row.get('phase', phase),
                                                        reason=str(error)[:500] or type(error).__name__))
                raise


if __name__ == '__main__':
    main()
