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
            assert args.donor in {r['game_rel'] for r in hair.choices(args.mesh)['candidates']}
            original = hair._load(args.mesh)
            donor = hair._load(args.donor)
            fit = hair.prepare(args.mesh, args.donor)
            assert fit['ok'] and not routes.all_imported()
            with meshfit_preview.use(fit['fit_token']) as trial:
                assert mesh.is_current_preview(trial.preview) and trial.blend is None
            passed('Review uses an isolated, current preview without changing the project')
            result = meshfit_preview.accept(fit['fit_token'])
            assert result['state'] == 'hair-swap'
            assert [row['game_rel'] for row in routes.all_imported()] == [args.mesh]
            assert mesh.is_current_preview(routes._model_glb(args.mesh))
            record = hair.saved(args.mesh)
            assert record['donor'] == args.donor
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
            for i, lod in enumerate(cooked.lods):
                replacements = {original.levels[i].index(index): donor.levels[i].index(donor.roles[key][0])
                                for key, (index, _) in original.roles.items()}
                target_parts, donor_parts = hair._sections(original.model, i), hair._sections(donor.model, i)
                parts = hair._sections(cooked, i)
                extra = {}
                if original.strands:
                    assert len(parts) == len(target_parts)+1
                    mixed = original.levels[i].index(original.strands[0])
                    face = target_parts[mixed]
                    lines = donor_parts[donor.levels[i].index(donor.strands[0])]
                    face_mask = ~hair_strands.strand_mask(face, original.model.bones)
                    line_mask = hair_strands.strand_mask(lines, donor.model.bones)
                    extra[mixed] = hair_strands.portion(face, face_mask)
                    extra[len(parts)-1] = hair_strands.portion(lines, line_mask)
                    assert not hair_strands.strand_mask(parts[mixed], cooked.bones).any()
                    assert len(parts[-1]['triangles']) == int(line_mask[lines['triangles'][:,0]].sum())
                    assert cooked.materials[original.strands[0]]['pkg_idx'] == original.model.materials[original.strands[0]]['pkg_idx']
                else:
                    assert len(parts) == len(target_parts)
                for j, part in enumerate(parts):
                    source = extra.get(j) or (donor_parts[replacements[j]] if j in replacements else target_parts[j])
                    for field in ('positions', 'triangles', 'uv', 'normal', 'tangent', 'color'):
                        np.testing.assert_array_equal(part[field], source[field])
                    assert part['seams'] == source['seams']
                    if j == len(target_parts):
                        continue
                    assert part['bonemap'] == target_parts[j]['bonemap']
                    if j not in replacements:
                        np.testing.assert_array_equal(part['weight'], source['weight'])
                        np.testing.assert_array_equal(part['global_idx'], source['global_idx'])
            if original.strands:
                passed('Loose strands have their own donor material. Facial geometry, weights, UVs and original material survive at every detail level.')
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
