"""Read, swap, pack, reopen and restore two real installed costume meshes in scratch."""
import argparse
import os
from pathlib import Path
import shutil
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report-dir', type=Path, required=True)
    parser.add_argument('--mesh', default='Characters/1015/1015502/Meshes/SK_1015_1015502')
    parser.add_argument('--donor', default='Characters/1015/1015800/Meshes/SK_1015_1015800')
    parser.add_argument('--parts', nargs='+', help='Preview only these verified hair part IDs')
    args = parser.parse_args()
    if not os.environ.get('ATELIER_DATA_DIR'):
        parser.error('Set ATELIER_DATA_DIR to configured disposable data.')
    from atelier import config, tools
    from atelier.handlers import hair_swap as hair, hair_strands, mesh, meshfit_preview, meshreplace, texture
    from atelier.handlers.meshgraft import verify_repoints
    from atelier.storage import atomic_json
    from atelier.web import routes
    report = args.report_dir.resolve()
    data, paks = Path(config.DATA_ROOT).resolve(), Path(config.PAKS).resolve()
    if report.exists() or data == ROOT or report.is_relative_to(paks) or data.is_relative_to(paks):
        parser.error('Use disposable data and a fresh report outside the game Paks directory.')
    report.mkdir(parents=True)
    project = Path(config.project_dir('Hair swap check ' + os.urandom(6).hex()))
    project.mkdir(exist_ok=False, parents=True)
    checks = []

    def passed(message):
        checks.append(message)
        print('PASS ' + message, flush=True)

    def game_stamps():
        return {p.name:(p.stat().st_size, p.stat().st_mtime_ns) for p in paks.iterdir() if p.is_file()}

    before = game_stamps()
    try:
        with config.project_context(str(project)):
            choices = hair.choices(args.mesh, preferred=args.donor, selected=args.parts)
            [choice] = [r for r in choices['candidates'] if r['game_rel'] == args.donor]
            original = hair._load(args.mesh)
            donor = hair._load(args.donor, donor=True)
            fit = hair.prepare(args.mesh, args.donor, choice['parts'])
            selected = {row['id'] for row in fit['validation']['parts'] if row['selected']}
            if args.parts:
                assert selected == set(args.parts)
            if choice['parts']:
                assert selected == set(choice['parts'])
            assert fit['ok'] and not routes.all_imported()
            with meshfit_preview.use(fit['fit_token']) as trial:
                assert mesh.is_current_preview(trial.preview) and trial.blend is None
            passed('Review uses an isolated, current preview without changing the project')
            result = meshfit_preview.accept(fit['fit_token'])
            assert result['state'] == 'hair-swap'
            assert [row['game_rel'] for row in routes.all_imported()] == [args.mesh]
            assert mesh.is_current_preview(routes._model_glb(args.mesh))
            record = hair.saved(args.mesh)
            assert record['donor'] == args.donor and set(record['parts']) == selected
            passed('Accept stores a validated recipe and preview on the exact target mesh')
            built = texture.build_mod('AtelierHairTest', [], [], str(report/'exported'), mesh_items=[args.mesh])
            assert built['ok'] and not built['skipped'] and built['applied_paths'] == [args.mesh], built
            containers, unpacked = report/'paks', report/'reopened'
            containers.mkdir()
            for source in [*map(Path, built['artifacts']), *paks.glob('global.*')]:
                shutil.copy2(source, containers/source.name)
            proc = tools.uat(['extract_iostore_legacy', str(containers), str(unpacked), '--filter', Path(args.mesh).name])
            assert proc.returncode == 0, 'Could not reopen the exported package'
            [uasset] = list(unpacked.rglob(Path(args.mesh).name+'.uasset'))
            cooked = mesh.Mesh(str(uasset.with_suffix('')))
            assert cooked.bones == original.model.bones
            assert len(cooked.lods) == len(original.model.lods)
            verify_repoints(str(uasset), fit['validation']['material_donors'])
            if original.scalp_masks and 'hair-1' in selected:
                names = mesh.material_fnames(cooked.materials)
                face = names[original.roles[1][0]]
                cut = names[len(original.model.materials)]
                assert record['cut_slot'] == cut and face != cut
                bindings = hair.meshstudio.preview_bindings(args.mesh, [
                    dict(key=name, name=name) for name in (face, cut)])
                face_material = bindings[0]['game_rel']
                assert face_material and 'mapping_error' in bindings[1]
                hair.preview_bindings(bindings)
                assert bindings[0]['game_rel'] == face_material and not bindings[0].get('hair_swap')
                assert bindings[1]['game_rel'] == donor.roles[1][1] and bindings[1]['hair_swap']
                assert 'mapping_error' not in bindings[1] and 'slot_index' not in bindings[1]
                passed('Studio keeps the original face material and binds the separate cut to its donor')
            for i, lod in enumerate(cooked.lods):
                assert lod['hi_prec_tangent'] == original.model.lods[i]['hi_prec_tangent']
                assert lod['num_tex_coords'] == original.model.lods[i]['num_tex_coords']
                replacements = {original.levels[i].index(index): donor.levels[i].index(donor.roles[key][0])
                                for key, (index, _) in original.roles.items() if f'hair-{key}' in selected}
                target_parts, donor_parts = hair._sections(original.model, i), hair._sections(donor.model, i)
                parts = hair._sections(cooked, i)
                extra = {}
                next_section = len(target_parts)
                if original.scalp_masks or donor.scalp_masks:
                    from scipy.spatial import cKDTree
                    slot = original.roles[1][0]
                    index = original.levels[i].index(slot)
                    anchor = target_parts[index]
                    if original.scalp_masks:
                        mask = original.scalp_masks[i]
                        anchor = hair_strands.portion(anchor, mask)
                        assert cooked.materials[slot]['pkg_idx'] == original.model.materials[slot]['pkg_idx']
                    if index in replacements:
                        incoming = donor_parts[replacements[index]]
                        if donor.scalp_masks:
                            incoming = hair_strands.portion(incoming, donor.scalp_masks[i])
                        if original.scalp_masks:
                            del replacements[index]
                            extra[index] = hair_strands.portion(target_parts[index], ~mask)
                            index = next_section
                            next_section += 1
                            assert parts[index]['mat'] == len(original.model.materials)
                        extra[index] = incoming
                        nearest = cKDTree(anchor['positions']).query(incoming['positions'])[1]
                        for field in ('global_idx', 'weight'):
                            np.testing.assert_array_equal(parts[index][field], anchor[field][nearest])
                        anchor = parts[index]
                for key, outline, field in [('strands', False, 'strand'), ('outline', True, 'rim')]:
                    if not any(part.startswith('hair-') for part in selected) and key not in selected:
                        continue
                    old_idx = original.detail_index(i, outline=outline)
                    new_idx = donor.detail_index(i, outline=outline)
                    detail = None
                    if key in selected and new_idx is not None:
                        whole = donor_parts[new_idx]
                        if not outline and donor.standalone:
                            detail = whole
                        else:
                            mask = (donor.rim_masks if outline else donor.masks)[i]
                            if mask.any():
                                detail = hair_strands.portion(whole, mask)
                                assert len(detail['triangles']) == int(mask[whole['triangles'][:, 0]].sum())
                    added = bool(detail and record.get(field + '_slot'))
                    if old_idx is not None and (added or not detail):
                        face = target_parts[old_idx]
                        mask = original.rim_masks[i] if outline else None if original.standalone else original.masks[i]
                        if mask is None or mask.all():
                            extra[old_idx] = dict(face, triangles=np.zeros_like(face['triangles']))
                        elif mask.any():
                            extra[old_idx] = hair_strands.portion(face, ~mask)
                        mat = (original.rim if outline else original.strands)[0]
                        assert cooked.materials[mat]['pkg_idx'] == original.model.materials[mat]['pkg_idx']
                    if detail:
                        index = next_section if added else old_idx
                        extra[index] = detail
                        if added and original.scalp_masks:
                            nearest = cKDTree(anchor['positions']).query(detail['positions'])[1]
                            for attr in ('global_idx', 'weight'):
                                np.testing.assert_array_equal(parts[index][attr], anchor[attr][nearest])
                        count_key = 'outline_triangles' if outline else 'strand_triangles'
                        assert len(parts[index]['triangles']) == fit['validation'][count_key][i]
                        if added:
                            next_section += 1
                        else:
                            replacements[index] = new_idx
                assert len(parts) == next_section
                for j, part in enumerate(parts):
                    source = extra.get(j) or (donor_parts[replacements[j]] if j in replacements else target_parts[j])
                    for field in ('positions', 'triangles', 'color'):
                        np.testing.assert_array_equal(part[field], source[field])
                    channels = source['uv'].shape[1]
                    np.testing.assert_array_equal(part['uv'][:, :channels], source['uv'])
                    if part['uv'].shape[1] != channels:
                        assert (channels, part['uv'].shape[1]) == (3, 4)
                        assert j in replacements or j >= len(target_parts)
                        assert not part['uv'][:, 3].any()
                    for field in ('normal', 'tangent', 'tan_w'):
                        if ((j in replacements or j >= len(target_parts))
                                and lod['hi_prec_tangent'] != donor.model.lods[i]['hi_prec_tangent']):
                            tolerance = 0.5 / 32767 if lod['hi_prec_tangent'] else 1 / 255
                            np.testing.assert_allclose(part[field], source[field], rtol=0, atol=tolerance + 1e-7)
                        else:
                            np.testing.assert_array_equal(part[field], source[field])
                    assert part['seams'] == source['seams']
                    if j >= len(target_parts):
                        continue
                    assert part['bonemap'] == target_parts[j]['bonemap']
                    if j not in replacements:
                        np.testing.assert_array_equal(part['weight'], source['weight'])
                        np.testing.assert_array_equal(part['global_idx'], source['global_idx'])
            if 'strands' in selected:
                passed('Loose strands have the donor material. Facial geometry, weights, UVs and original material survive at every detail level.')
            passed('Reopened package has the donor hair, original non-hair geometry, verified materials and target skeleton at every detail level')
            assert meshreplace.revert(args.mesh)['state'] == 'original'
            assert meshreplace.is_original(args.mesh) and not hair.saved(args.mesh)
            assert not Path(config.project_base(args.mesh)+'.mesh.glb').exists()
            passed('Restore original removes the swap and preview, keeping the tray item')
        assert game_stamps() == before
        passed('Game packages untouched and no mod installed')
        atomic_json(str(report/'results.json'), dict(ok=True, checks=checks, in_game_verified=False,
                                                    target=args.mesh, donor=args.donor, validation=fit['validation']))
    finally:
        routes.shutdown(5)


if __name__ == '__main__':
    main()
