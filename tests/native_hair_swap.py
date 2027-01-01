# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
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
    from atelier.handlers import hair_swap as hair, mesh, meshfit_preview, meshreplace, texture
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
            compare_geometry(original, donor, cooked, selected, record, fit)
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


def compare_skin(part, source, nearest=None):
    """Check every decoded influence, including the decoder's local-zero padding."""
    assert part['bonemap'] == source['bonemap']
    actual, expected = np.asarray(part['weight']), np.asarray(source['weight'])
    assert actual.shape == np.shape(part['global_idx'])
    assert expected.shape == np.shape(source['global_idx'])
    for field in ('weight', 'global_idx'):
        observed, wanted = np.asarray(part[field]), np.asarray(source[field])
        if nearest is not None:
            wanted = wanted[nearest]
        if observed.shape != wanted.shape:
            # A variable LOD is padded to the largest count anywhere in that LOD
            # (at least eight). Replacing the widest vertex can change this even
            # for untouched sections. Only the exact decoder fill is permissible.
            assert observed.ndim == wanted.ndim == 2 and len(observed) == len(wanted)
            a, b = observed.shape[1], wanted.shape[1]
            assert min(a, b) >= 8
            fill = source['bonemap'][0] if field == 'global_idx' else 0
            if a < b:
                observed = np.pad(observed, ((0, 0), (0, b - a)), constant_values=fill)
            else:
                wanted = np.pad(wanted, ((0, 0), (0, a - b)), constant_values=fill)
        np.testing.assert_array_equal(observed, wanted)


def compare_geometry(original, donor, cooked, selected, record, fit):
    """Match every reopened section to its original or selected donor geometry."""
    from atelier.handlers import hair_swap as hair, hair_strands
    from scipy.spatial import cKDTree

    original = hair._fit_receiver(original, donor)
    assert bool(original.hair_layers) == ('hair_layers' in record)
    if original.hair_layers:
        assert record['hair_layers'] == [list(row) for row in original.hair_layers]
        assert record['strand_fit'] == 3 and not record['strand_slot'] and 'hair-1' in selected
        slots = [original.roles[1][0], original.strands[0]]
        names = hair.mesh.material_fnames(original.model.materials)
        assert fit['validation']['layer_slots'] == [[i, names[i]] for i in slots]
        changed = {slots[0]}
        links = {names[slots[0]]: donor.roles[1][1]}
        if 'strands' in selected:
            changed.add(slots[1])
            links[names[slots[1]]] = donor.strands[1]
        if 'outline' in selected:
            links[record['rim_slot']] = donor.rim[1]
        assert record['bindings'] == links
        for index, mat in enumerate(original.model.materials):
            if index not in changed:
                assert cooked.materials[index]['pkg_idx'] == mat['pkg_idx']
    assert cooked.bones == original.model.bones
    assert len(cooked.lods) == len(original.model.lods)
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
                compare_skin(parts[index], anchor, nearest)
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
                # A reused slot can be bound on higher LODs even if a lower LOD has no strands.
                if not (original.hair_layers and key == 'strands' and key in selected):
                    assert cooked.materials[mat]['pkg_idx'] == original.model.materials[mat]['pkg_idx']
            if detail:
                index = next_section if added else old_idx
                extra[index] = detail
                if added and original.scalp_masks:
                    nearest = cKDTree(anchor['positions']).query(detail['positions'])[1]
                    compare_skin(parts[index], anchor, nearest)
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
            if original.hair_layers:
                assert part['mat'] == (target_parts[j]['mat'] if j < len(target_parts) else len(original.model.materials))
            if original.hair_layers and (j in replacements or j >= len(target_parts)):
                # Reused layers borrow only their original section's full skin rows. A new
                # outline borrows from the fitted cut (whose rows are checked independently).
                cut = parts[original.levels[i].index(slots[0])]
                anchor = target_parts[j] if j in replacements else cut
                distance, nearest = cKDTree(anchor['positions']).query(part['positions'])
                if j >= len(target_parts) or j == original.detail_index(i):
                    assert np.median(distance) <= 4 and np.max(distance) <= 15
                    if j in replacements:
                        near = cKDTree(cut['positions']).query(part['positions'])[0]
                        assert np.median(near) <= 4 and np.max(near) <= 15
                else:
                    assert np.median(distance) <= 8 and np.max(distance) <= 40
                compare_skin(part, anchor, nearest)
            if j >= len(target_parts):
                continue
            assert part['bonemap'] == target_parts[j]['bonemap']
            if j not in replacements:
                compare_skin(part, source)


if __name__ == '__main__':
    main()
