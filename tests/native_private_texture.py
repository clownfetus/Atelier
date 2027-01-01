# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Review, link, export and reopen a real costume slot using isolated data."""
import argparse
import os
from pathlib import Path
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report-dir', type=Path, required=True)
    parser.add_argument('--mesh', default='Characters/1015/1015800/Meshes/SK_1015_1015800')
    parser.add_argument('--owner', default='Characters/1015/1015800/Materials/MI_1015800_Hair_01')
    parser.add_argument('--slot', default='BaseColor')
    args = parser.parse_args()
    if not os.environ.get('ATELIER_DATA_DIR'):
        parser.error('Use disposable application data.')
    from atelier import config, added_assets, private_texture, tools
    from atelier.handlers import texture, material, meshstudio
    from atelier.web import routes
    from atelier.storage import atomic_json

    root, paks = args.report_dir.resolve(), Path(config.PAKS).resolve()
    if root.exists() or root.is_relative_to(paks) or Path(config.DATA_ROOT).resolve().is_relative_to(paks):
        parser.error('Use a fresh report outside the installed game.')
    project = root/'project'
    project.mkdir(parents=True)
    owner = args.owner
    try:
        with config.project_context(str(project)):
            [link] = [item for item in meshstudio.cooked_slots(args.mesh) if item['mi'] == owner]
            source = material._mat_textures(material._original_document(owner))[args.slot]
            plan = private_texture.review(dict(mesh=args.mesh, material=owner, gameRel=source,
                                               slotIndex=link['index'], slot=link['slot'],
                                               textureSlot=args.slot, fileType='texture'))['review']
            assert not routes.all_imported()
            print('PASS Reviewing the slot leaves the test project empty')
            created = private_texture.create(plan)
            target = created['asset']['game_rel']
            assert material.export_texture_links(owner) == [target]
            assert material.read_material(owner, cache_only=True)['textures'][args.slot] == target
            print('PASS The saved material resolves the new copy')
            built = texture.build_mod('PrivateTest', [target], [dict(game_rel=owner)], str(root/'build'))
            assert built['ok'] and not built['skipped'] and set(built['applied_paths']) == {owner, target}, built
            containers = root/'containers'
            containers.mkdir()
            for file in [*map(Path, built['artifacts']), *paks.glob('global.*')]:
                shutil.copy2(file, containers/file.name)
            out = root/'reopened'
            proc = tools.uat(['extract_iostore_legacy', str(containers), str(out),
                              '--filter', Path(owner).name, Path(target).name])
            assert proc.returncode == 0
            [file] = list(out.rglob(Path(owner).name+'.uasset'))
            [image] = list(out.rglob(Path(target).name+'.uasset'))
            reopened = added_assets._read_package(str(file.with_suffix('')), str(root/'readback'))
            assert material._mat_textures(reopened)[args.slot] == target and image.stat().st_size
            print('PASS Reopened material points to the private texture in the package')
            atomic_json(root/'results.json', dict(mesh=args.mesh, material=owner, texture=target,
                                                  slot=args.slot, original=source, in_game_verified=False))
    finally:
        routes.shutdown(6)


if __name__ == '__main__':
    main()
