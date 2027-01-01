# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Slot provenance, texture semantics and reversible all-LOD section exports.

The byte-buffer fixture uses the real index patcher and file writer. Native
decoding and the cooked-container parser are checked separately on real models.
"""
import atexit
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
temporary = tempfile.TemporaryDirectory(prefix='atelier-model-studio-')
atexit.register(temporary.cleanup)
os.environ['ATELIER_DATA_DIR'] = temporary.name
from atelier import asset_cache, config, project_meta, project_trash, storage
from atelier.handlers import material, mesh, meshmat, meshstudio, meshsurvey, meshvisibility, meshreplace, meshedit, texture
from atelier.web import browse


class BufferMesh:
    """Labelled synthetic layout, real Mesh byte editing and persistence methods."""
    _blob = mesh.Mesh._blob
    degenerate_triangles = mesh.Mesh.degenerate_triangles
    save = mesh.Mesh.save

    def __init__(self, base):
        self.base = base
        self.uasset = bytearray(Path(base + '.uasset').read_bytes())
        self.uexp = bytearray(Path(base + '.uexp').read_bytes())
        self.ubulk = bytearray(Path(base + '.ubulk').read_bytes())
        layout = json.loads(self.uasset)
        self.materials = layout['materials']
        self.lods = layout['lods']
        self._layout = [{'blob': lod['buf']} for lod in self.lods]


def fixture(base, materials=None):
    base.parent.mkdir(parents=True, exist_ok=True)
    # The same slot occurs in TWO sections in each LOD. The old helper's next()
    # silently edited just the first section; a second visible island survived.
    lods = []
    for i in range(3):
        lods.append({'buf': 'ubulk' if i < 2 else 'uexp', 'idx_stride': 2,
                     'idx_off': i*64 if i < 2 else 0,
                     'sections': [{'mat': 0, 'base_index': 0, 'num_tris': 1, 'base_vertex': 0},
                                  {'mat': 0, 'base_index': 3, 'num_tris': 1, 'base_vertex': 3},
                                  {'mat': 1, 'base_index': 6, 'num_tris': 1, 'base_vertex': 6}]})
    doc = {'materials': materials or [{'slot_name': 'MI_Body'}, {'slot_name': 'MI_Hair'}], 'lods': lods}
    Path(str(base)+'.uasset').write_bytes(json.dumps(doc).encode())
    data = struct.pack('<9H', *range(9)) + b'opaque vertices, weights and morphs'.ljust(46,b'!')
    Path(str(base)+'.uexp').write_bytes(data)
    Path(str(base)+'.ubulk').write_bytes(data*2)


class Studio(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        context = config.project_context(str(self.root/'project')); context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        self.gr = 'Characters/1029/1029001/Meshes/SK_Body'
        mapping = patch('atelier.handlers.mesh_lods.load_material_maps', return_value=[])
        mapping.start(); self.addCleanup(mapping.stop)
        self.slots = [{'index': 0, 'slot': 'MI_Body', 'mi': 'Characters/1029/1029001/Materials/MI_Body', 'via': 'imports'},
                      {'index': 1, 'slot': 'MI_Hair', 'mi': 'Characters/1029/1029001/Materials/MI_Hair', 'via': 'imports'}]

    def test_reextracts_a_cached_skeletal_mesh_with_full_dependencies(self):
        game_paks = self.root / 'paks'
        game_paks.mkdir()
        container = game_paks / 'pakchunkCharacter-Windows.utoc'
        container.touch()
        work = self.root / 'work'
        prefix = 'Marvel/Content/Marvel/'
        relative = Path(prefix + self.gr)
        base = work / relative
        base.parent.mkdir(parents=True)
        asset = base.with_suffix('.uasset')
        asset.write_bytes(b'old cache with unresolved imports')

        def unpack(args, **kwargs):
            self.assertIn('--full-iostore-check', args)
            self.assertIn('../../../' + prefix + self.gr + '.uasset', args)
            self.assertFalse(asset.exists())
            extracted = (Path(args[-1]) / relative).with_suffix('.uasset')
            extracted.parent.mkdir(parents=True)
            extracted.write_bytes(b'mesh with resolved imports')
            return SimpleNamespace(returncode=0, stdout='', stderr='')

        entries = {self.gr.lower() + '.uasset': (self.gr + '.uasset', container.name, prefix)}
        with patch.multiple(asset_cache, _data={}, _names={}, _PATH=str(self.root / 'cache.json')), \
                patch.multiple(texture, WORK_IMPORT_ROOT=str(work), PAKS=str(game_paks)), \
                patch.object(config, 'PAKS', str(game_paks)), \
                patch('atelier.index.index_lookup', return_value=entries), \
                patch.object(texture, '_note_mip_attempt'), \
                patch('atelier.index.has_optional_mip', return_value=False), \
                patch('atelier.hostos.run_exe', side_effect=unpack) as run:
            asset_cache.record(self.gr, str(base), container.name, prefix, extraction_version=1)
            self.assertEqual(texture.ensure_work_base(self.gr, prefer_exact=True), str(base))
            self.assertEqual(asset.read_bytes(), b'mesh with resolved imports')
            self.assertEqual(texture.ensure_work_base(self.gr, prefer_exact=True), str(base))
            run.assert_called_once()

    def test_failed_mesh_extraction_discards_partial_output_and_can_retry(self):
        paks = self.root / 'paks'
        paks.mkdir()
        container = paks / 'pakchunkCharacter-Windows.utoc'
        container.touch()
        work = self.root / 'work'
        prefix = 'Marvel/Content/Marvel/'
        asset = work / (prefix + self.gr + '.uasset')
        attempts = 0

        def write_asset(output, contents):
            dest = Path(output) / (prefix + self.gr + '.uasset')
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(contents)
            return dest

        def retoc(args, **kwargs):
            self.assertIn('--full-iostore-check', args)
            dest = write_asset(args[-1], b'incomplete retoc output')
            dest.with_suffix('.ubulk').write_bytes(b'incomplete bulk data')
            return SimpleNamespace(returncode=1, stdout='', stderr='retoc failed')

        def legacy(args):
            nonlocal attempts
            attempts += 1
            dest = write_asset(args[2], b'legacy output')
            if attempts == 1:
                return SimpleNamespace(returncode=1, stdout='', stderr='legacy failed')
            dest.with_suffix('.uexp').write_bytes(b'complete export data')
            return SimpleNamespace(returncode=0, stdout='', stderr='')

        entries = {self.gr.lower() + '.uasset': (self.gr + '.uasset', container.name, prefix)}
        with patch.multiple(asset_cache, _data={}, _names={}, _PATH=str(self.root / 'cache.json')), \
                patch.multiple(texture, WORK_IMPORT_ROOT=str(work), PAKS=str(paks), uat=legacy), \
                patch.object(config, 'PAKS', str(paks)), \
                patch('atelier.index.index_lookup', return_value=entries), \
                patch('atelier.index.has_optional_mip', return_value=False), \
                patch('atelier.hostos.run_exe', side_effect=retoc):
            self.assertIsNone(texture.ensure_work_base(self.gr, prefer_exact=True))
            self.assertIsNone(asset_cache.get(self.gr))
            self.assertFalse(asset.exists())
            # A pre-fix tool could leave a companion with no cache entry or .uasset.
            asset.parent.mkdir(parents=True)
            asset.with_suffix('.ubulk').write_bytes(b'old orphaned bulk data')
            self.assertEqual(texture.ensure_work_base(self.gr, prefer_exact=True), str(asset.with_suffix('')))
            self.assertEqual(asset.read_bytes(), b'legacy output')
            self.assertEqual(asset.with_suffix('.uexp').read_bytes(), b'complete export data')
            self.assertFalse(asset.with_suffix('.ubulk').exists())
            self.assertEqual(texture.ensure_work_base(self.gr, prefer_exact=True), str(asset.with_suffix('')))
            self.assertEqual(attempts, 2)

    @contextmanager
    def mesh_publication_fixture(self, work, *, previous=True, recorded=True):
        prefix = 'Marvel/Content/Marvel/'
        base = work / (prefix + self.gr)
        base.parent.mkdir(parents=True)
        sources = self.root / 'staging'
        sources.mkdir(exist_ok=True)
        asset = base.with_suffix('.uasset')
        export = base.with_suffix('.uexp')
        new_asset = sources / asset.name
        new_export = sources / export.name
        if previous:
            asset.write_bytes(b'old asset')
            export.write_bytes(b'old export')
        new_asset.write_bytes(b'new asset')
        new_export.write_bytes(b'new export')
        container = 'pakchunkCharacter-Windows.utoc'
        entries = {self.gr.lower() + '.uasset': (self.gr + '.uasset', container, prefix)}
        with patch.multiple(asset_cache, _data={}, _names={}, _PATH=str(self.root / 'cache.json')), \
                patch.object(texture, 'WORK_IMPORT_ROOT', str(work)), \
                patch('atelier.index.index_lookup', return_value=entries), \
                patch('atelier.index.has_optional_mip', return_value=False):
            if recorded:
                asset_cache.record(self.gr, str(base), container, prefix)
            yield base, asset, export, [new_asset, new_export]

    @contextmanager
    def interrupted_mesh_publication(self, work, **kwargs):
        class ProcessInterrupted(BaseException):
            pass

        replace = os.replace
        with self.mesh_publication_fixture(work, **kwargs) as (base, asset, export, sources):
            def interrupt_after_asset(source, destination):
                if Path(source).parent.name == 'new' and Path(destination).name == export.name:
                    raise ProcessInterrupted
                return replace(source, destination)

            with patch.object(storage.os, 'replace', side_effect=interrupt_after_asset), \
                    self.assertRaises(ProcessInterrupted):
                storage.publish_files(sources, asset.parent)
            journal, = asset.parent.glob('.atelier-publish-*/journal.json')
            self.assertEqual(json.loads(journal.read_text())['state'], 'publishing')
            self.assertEqual(asset.read_bytes(), b'new asset')
            yield base, asset, export, journal

    def test_mesh_cache_recovers_before_returning_or_prefetching_an_existing_asset(self):
        lookups = {
            'recorded': lambda: texture.ensure_work_base(self.gr, prefer_exact=True),
            'prefetch': lambda: texture.prefetch_exact([self.gr]),
            'fallback': lambda: texture.find_extracted(self.gr),
        }
        for name, lookup in lookups.items():
            with self.subTest(name=name), self.interrupted_mesh_publication(
                    self.root / name, recorded=name != 'fallback') as (base, asset, export, journal):
                self.assertEqual(lookup(), {} if name == 'prefetch' else str(base))
                self.assertEqual(asset.read_bytes(), b'old asset')
                self.assertEqual(export.read_bytes(), b'old export')
                self.assertFalse(journal.exists())

    def test_implicit_mesh_preflight_recovers_an_unrecorded_workspace_asset(self):
        def probe(base):
            return Path(base + '.uasset').read_bytes(), Path(base + '.uexp').read_bytes()

        with self.interrupted_mesh_publication(self.root / 'work', recorded=False) as (
                _base, _asset, _export, journal), patch.object(meshsurvey, 'probe', side_effect=probe):
            self.assertEqual(meshsurvey.preflight(self.gr), (b'old asset', b'old export'))
            self.assertFalse(journal.exists())

    def test_mesh_cache_waits_for_an_active_publication(self):
        publishing = threading.Event()
        looking_up = threading.Event()
        finish = threading.Event()
        replace = os.replace
        with self.mesh_publication_fixture(self.root / 'work') as (base, asset, export, sources):
            def pause_after_asset(source, destination):
                if Path(source).parent.name == 'new' and Path(destination).name == export.name:
                    publishing.set()
                    if not finish.wait(3):
                        raise TimeoutError('publication was never released')
                return replace(source, destination)

            def read_cache():
                looking_up.set()
                return texture.ensure_work_base(self.gr, prefer_exact=True)

            with ThreadPoolExecutor(max_workers=2) as pool, \
                    patch.object(storage.os, 'replace', side_effect=pause_after_asset):
                writer = pool.submit(storage.publish_files, sources, asset.parent)
                try:
                    self.assertTrue(publishing.wait(2))
                    reader = pool.submit(read_cache)
                    self.assertTrue(looking_up.wait(2))
                    with self.assertRaises(TimeoutError):
                        reader.result(timeout=0.1)
                finally:
                    finish.set()
                writer.result(timeout=2)
                self.assertEqual(reader.result(timeout=2), str(base))
            self.assertEqual(asset.read_bytes(), b'new asset')
            self.assertEqual(export.read_bytes(), b'new export')

    def test_complete_mesh_source_keeps_its_probe_and_repair_serial(self):
        probing = threading.Event()
        retrying = threading.Event()
        publishing = threading.Event()
        finish_probe = threading.Event()
        finish_publication = threading.Event()
        replace = os.replace
        with self.mesh_publication_fixture(self.root / 'work') as (base, asset, export, sources):
            def probe(stem, **kwargs):
                first = not probing.is_set()
                if first:
                    probing.set()
                    if not finish_probe.wait(3):
                        raise TimeoutError('probe was never released')
                self.assertEqual(stem, str(base))
                contents = (asset.read_bytes(), export.read_bytes())
                if contents not in ((b'old asset', b'old export'), (b'new asset', b'new export')):
                    raise ValueError(f'mixed mesh files: {contents!r}')
                needs_retry = not first and contents == (b'old asset', b'old export')
                return {'status': 'ok', '_layout': [{'blob': 'missing' if needs_retry else 'uexp'}]}

            def pause_after_asset(source, destination):
                if Path(source).parent.name == 'new' and Path(destination).name == export.name:
                    publishing.set()
                    if not finish_publication.wait(3):
                        raise TimeoutError('publication was never released')
                return replace(source, destination)

            def extract(game_rels):
                storage.publish_files(sources, asset.parent)
                return {self.gr: (str(base), 'pakchunkCharacter-Windows.utoc', 'Marvel/Content/Marvel/')}

            def retry_source():
                retrying.set()
                return meshstudio.complete_mesh_source(self.gr)

            with ThreadPoolExecutor(max_workers=2) as pool, \
                    patch.object(meshsurvey, 'probe', side_effect=probe), \
                    patch.object(texture, 'extract_via_retoc', side_effect=extract), \
                    patch.object(storage.os, 'replace', side_effect=pause_after_asset):
                first = pool.submit(meshstudio.complete_mesh_source, self.gr)
                try:
                    self.assertTrue(probing.wait(2))
                    second = pool.submit(retry_source)
                    self.assertTrue(retrying.wait(2))
                    began_during_probe = publishing.wait(0.2)
                    finish_probe.set()
                    self.assertEqual(first.result(timeout=2), str(base))
                    self.assertFalse(began_during_probe)
                finally:
                    finish_probe.set()
                    finish_publication.set()
                self.assertEqual(second.result(timeout=2), str(base))
            self.assertEqual(asset.read_bytes(), b'new asset')
            self.assertEqual(export.read_bytes(), b'new export')

    def test_mesh_cache_does_not_return_unrecoverable_output(self):
        with self.interrupted_mesh_publication(self.root / 'work') as (base, asset, export, journal):
            with patch.object(storage.os, 'replace', side_effect=PermissionError('in use')), \
                    self.assertRaises(storage.PublicationRecoveryError):
                texture.ensure_work_base(self.gr, prefer_exact=True)
            self.assertTrue(journal.exists())
            self.assertEqual(texture.ensure_work_base(self.gr, prefer_exact=True), str(base))
            self.assertEqual(asset.read_bytes(), b'old asset')
            self.assertEqual(export.read_bytes(), b'old export')

    def test_first_mesh_publication_is_not_a_fallback_cache_hit(self):
        with self.interrupted_mesh_publication(self.root / 'work', previous=False, recorded=False) as (
                _base, asset, export, journal):
            self.assertIsNone(texture.find_extracted(self.gr))
            self.assertFalse(asset.exists())
            self.assertFalse(export.exists())
            self.assertFalse(journal.exists())

    def test_visibility_uses_the_lower_lod_material_map_instead_of_its_raw_section_index(self):
        source, target = self.root/'original/SK_Body', self.root/'stage/SK_Body'
        fixture(source); fixture(target)
        with patch.object(mesh, 'Mesh', side_effect=BufferMesh), \
                patch('atelier.handlers.texture.find_extracted', return_value=str(source)), \
                patch('atelier.handlers.mesh_lods.load_material_maps', return_value=[[], [], [1,0]]):
            meshvisibility.apply_to_staged(self.gr, str(target)+'.uasset',
                                          sections=[{'slot_index':0, 'slot_name':'MI_Body'}])
        before, after = BufferMesh(str(source)), BufferMesh(str(target))
        for index, lod in enumerate(after.lods):
            values = struct.unpack_from('<9H', after._blob(lod), lod['idx_off'])
            expected = (0,0,0,3,3,3,6,7,8) if index < 2 else (0,1,2,3,4,5,6,6,6)
            self.assertEqual(values, expected)
        self.assertEqual(before.uasset, after.uasset)

    def test_small_skeletal_name_table_requires_class_and_export_identity(self):
        names = ['lambert1', 'Root', 'SK_Tiny', '/Script/Engine', 'Class',
                 'SkeletalMesh', 'Default__SkeletalMesh', 'Skeleton']
        data = b'header\xff' + b''.join(struct.pack('<i', len(name) + 1) + name.encode() + b'\0' + bytes(4)
                                      for name in names) + b'\xfftrailer'
        self.assertEqual(mesh.skeletal_name_table(data, 'SK_Tiny'), (7, names))
        with self.assertRaisesRegex(ValueError, 'identify this skeletal mesh'):
            mesh.skeletal_name_table(data, 'SK_Other')
        with self.assertRaisesRegex(ValueError, 'identify this skeletal mesh'):
            mesh.skeletal_name_table(data.replace(b'SkeletalMesh', b'StaticObject'), 'SK_Tiny')

    def test_discovery_separates_held_weapons_from_bodies_and_props(self):
        paths = ['Meshes/SK_Body', 'Weapons/Sword/Meshes/SK_Sword', 'Weapons/Guns/Meshes/SK_Gun_L',
                 'Weapons/Guns/Meshes/SK_Gun_R', 'Weapons/MVP/Bullet/Meshes/SK_Bullet',
                 'Weapons/Emote/Meshes/SK_Flag', 'Weapons/Demon/Meshes/SK_Summon', 'Slots/Accessories/Meshes/SK_Badge',
                 'Weapons/Sword/Meshes/SK_Sword_Skeleton',
                 'Weapons/Sword/Meshes/SK_Sword_PhysicsAsset', 'Meshes/SK_Body_Lobby',
                 'Meshes/SK_Body_PA', 'Meshes/SK_Body_FPP', 'Weapons/FPPhands/Meshes/SK_Hands',
                 'Weapons/Guns/Meshes/SK_Gun_FPP', 'Weapons/Guns/Meshes/SK_Gun_1P']
        entries = [('Characters/1029/1029001/'+p+'.uasset', '') for p in paths]
        with patch('atelier.paths.skin_entries', return_value=entries):
            result = meshstudio.skin_meshes('1029001')
        self.assertEqual([r['kind'] for r in result], ['body', 'weapon', 'weapon', 'weapon'])
        self.assertTrue(any(r['name']=='SK_Gun_L' for r in result))
        self.assertEqual(meshstudio.skin_meshes('../skin'), [])

    def test_squirrel_girl_equips_tippy_toe_and_keeps_the_team_up_arm_optional(self):
        body = 'Characters/1032/1032001/Meshes/SK_1032_1032001'
        arm = 'Characters/1032/1032001/Weapons/Arm/Meshes/SK_WP_1032001_Arm'
        companion = 'Characters/1032/1032001/Weapons/Squirrel/Meshes/SK_WP_1032001_Squirrel'
        entries = [(rel + '.uasset', '') for rel in (body, arm, companion, companion + '_Lobby')]
        with patch('atelier.paths.skin_entries', return_value=entries):
            meshes = {row['game_rel']: row for row in meshstudio.skin_meshes('1032001')}
            lobby_pet = meshstudio.squirrel_companion('1032001', lobby=True)
        self.assertFalse(meshes[arm]['auto_equip'])
        self.assertTrue(meshes[companion]['auto_equip'])
        self.assertEqual(meshes[companion]['attachment'], {'socket': 'root', 'anchor': 'root'})
        self.assertEqual(lobby_pet['game_rel'], companion + '_Lobby')
        nut_rocker = 'Characters/1032/1032300/Weapons/TippyToe/Meshes/SK_1032_1032300_Squirrel'
        with patch('atelier.paths.skin_entries', return_value=[(nut_rocker + '.uasset', '')]):
            self.assertEqual(meshstudio.squirrel_companion('1032300', lobby=True)['game_rel'], nut_rocker)

    def test_hood_forearm_material_uses_costume_paint_and_skips_demon_body(self):
        source = 'Characters/1066/1066300/Materials/MI_WP_1066300_LongGun_04'
        slot = 'MI_WP_1066001_LongGun_Mesh_02'
        lobby = 'Characters/1066/1066300/Meshes/SK_1066_1066300_Lobby'
        demon = 'Characters/1066/1066300/Weapons/FirearmsDevil/Meshes/SK_WP_1066300_FirearmsDevil'
        self.assertEqual(meshstudio._hood_forearm_material('1066300', lobby, slot), source)
        self.assertIsNone(meshstudio._hood_forearm_material('1066300', demon, slot))

    def test_binary_fist_opens_on_the_costume_body(self):
        root = 'Characters/1052/1052301/Meshes'
        body = f'{root}/SK_1052_1052301'
        effects = [f'{root}/SK_1052301_11_{index:03}' for index in range(1, 4)]
        with patch('atelier.paths.skin_entries', return_value=[(path + '.uasset', '') for path in (*effects, body)]):
            primary, *parts = meshstudio.skin_meshes('1052301')
        self.assertEqual((primary['kind'], primary['game_rel']), ('body', body))
        self.assertEqual([part['game_rel'] for part in parts], effects)
        self.assertTrue(all(part['kind'] == 'weapon' and not part['auto_equip'] for part in parts))

    def test_bluebell_breeze_equips_its_pistol_on_the_shared_body(self):
        skin = '1023304'
        body = 'Characters/1023/1023302/Meshes/SK_1023_1023302'
        pistol = 'Characters/1023/1023304/Weapon/Pistol/Meshes/SK_WP_1023304_Pistol'
        with (patch('atelier.paths.skin_entries', return_value=[(pistol + '.uasset', '')]),
              patch('atelier.handlers.costume_components.installed_components',
                    return_value=[{'kind': 'body', 'game_rel': body}])):
            rows = meshstudio.skin_meshes(skin)
        self.assertEqual([(row['kind'], row['game_rel']) for row in rows], [('body', body), ('weapon', pistol)])
        self.assertTrue(rows[1]['auto_equip'])

    def test_hawkeyes_entrance_pole_stays_available_for_manual_inspection(self):
        root = 'Characters/1021/1021302'
        body = f'{root}/Meshes/SK_1021_1021302'
        pole = f'{root}/Weapons/HoverToFull/UtilityPole/Meshes/SK_WP_1021302_UtilityPole001'
        with patch('atelier.paths.skin_entries', return_value=[(path + '.uasset', '') for path in (body, pole)]):
            rows = meshstudio.skin_meshes('1021302')
        self.assertEqual([row['game_rel'] for row in rows], [body, pole])
        self.assertFalse(rows[1]['auto_equip'])

    def test_banner_equips_the_inherited_handgun_for_shared_and_unique_bodies(self):
        handgun = 'Characters/1011/1011001/Weapons/10110/HandGun/Meshes/SK_WP_1011001_HandGun'
        grenade = 'Characters/1011/1011001/Weapons/10110/Grenade/Meshes/SK_WP_1011001_Grenade'
        for skin, owner in (('1011100', '1011001'), ('1011801', '1011801')):
            with self.subTest(skin=skin):
                bodies = [f'Characters/1011/{owner}/Meshes/{rig}/SK_{rig}_{owner}' for rig in ('10110', '10111', '10112')]
                actor = [{'game_rel': path, 'kind': 'body', 'shape': str(i)} for i, path in enumerate(bodies)]
                own = [(path + '.uasset', '') for path in bodies] if skin == owner else []
                entries = {skin: own, '1011001': [(path + '.uasset', '') for path in (handgun, grenade)]}
                with (patch('atelier.paths.skin_entries', side_effect=entries.get),
                      patch('atelier.handlers.costume_components.installed_components', return_value=actor)):
                    rows = meshstudio.skin_meshes(skin)
                self.assertEqual([row['game_rel'] for row in rows], [*bodies, handgun])
                self.assertTrue(rows[-1]['auto_equip'])

    def test_green_scar_props_stay_available_without_equipping_and_legacy_gun_has_a_body_form(self):
        root = 'Characters/1011/1011501'
        body = f'{root}/Meshes/10110/SK_1011_1011501'
        gun = f'{root}/Weapons/10110/HandGun/SK_1011501_HandGun'
        props = [f'{root}/Weapons/10111/{name}/Meshes/SK_WP_1011501_{name}' for name in ('Axe', 'Hammer', 'Shield', 'Sword01')]
        parts = [(path + '.uasset', '') for path in (body, gun, *props)]
        with patch('atelier.paths.skin_entries', return_value=parts):
            rows = meshstudio.skin_meshes('1011501')
        self.assertEqual([row['game_rel'] for row in rows], [body, gun, *props])
        self.assertEqual([row['game_rel'] for row in rows if row.get('auto_equip')], [gun])

        root = 'Characters/1011/1011500'
        body = f'{root}/Meshes/1011/SK_1011_1011500'
        gun = f'{root}/Weapons/HandGun/Meshes/SK_1011500_HandGun'
        with patch('atelier.paths.skin_entries', return_value=[(path + '.uasset', '') for path in (body, gun, gun + '_01')]):
            _, handgun, alternate = meshstudio.skin_meshes('1011500')
        self.assertEqual(handgun.get('body_form'), '1011')
        self.assertTrue(handgun['auto_equip'])
        self.assertFalse(alternate['auto_equip'])

    def test_mecha_flora_opens_without_its_wall_ability_meshes(self):
        root = 'Characters/1027/1027303'
        body = f'{root}/Meshes/SK_1027_1027303'
        walls = [
            f'{root}/Weapons/IronWoodenWall/Meshes/SK_EQPT_1027303_IronWoodenWall_Weapon',
            f'{root}/Weapons/WoodeWall/Meshes/SK_EQPT_1027303_WoodeWall_Weapon_02',
        ]
        entries = [(path + '.uasset', '') for path in (body, *walls)]
        with patch('atelier.paths.skin_entries', return_value=entries):
            rows = meshstudio.skin_meshes('1027303')
        self.assertEqual([row['game_rel'] for row in rows], [body, *walls])
        self.assertFalse(any(row.get('auto_equip') for row in rows))

    def test_gorr_keeps_ability_weapons_selectable_without_equipping_in_the_idle(self):
        for skin in ('1067001', '1067300'):
            with self.subTest(skin=skin):
                root = f'Characters/1067/{skin}'
                body = f'{root}/Meshes/SK_1067_{skin}'
                sword = f'{root}/Weapons/Necrosword02/Meshes/SK_WP_{skin}_Sword'
                sickle = f'{root}/Weapons/Sickle/Meshes/SK_WP_{skin}_Sickle'
                parts = [(path + '.uasset', '') for path in (body, sword, sickle)]
                with patch('atelier.paths.skin_entries', return_value=parts):
                    result = meshstudio.skin_meshes(skin)
                self.assertEqual([row['game_rel'] for row in result], [body, sword, sickle])
                self.assertFalse(any(row.get('auto_equip') for row in result))

    def test_thor_defaults_to_the_embedded_hammer_and_keeps_the_standalone_weapons_available(self):
        root = 'Characters/1039/1039001'
        body = f'{root}/Meshes/SK_1039_1039001'
        hammer = f'{root}/Weapons/Hammer/Meshes/SK_WP_1039001_Hammer'
        spear = f'{root}/Weapons/Spear/Meshes/SK_WP_1039001_Spear'
        parts = [(path + '.uasset', '') for path in (body, hammer, spear)]
        with patch('atelier.paths.skin_entries', return_value=parts):
            rows = meshstudio.skin_meshes('1039001')
        self.assertEqual([row['game_rel'] for row in rows], [body, hammer, spear])
        self.assertFalse(any(row.get('auto_equip') for row in rows))

    def test_fear_itself_keeps_the_entrance_hammer_selectable(self):
        root = 'Characters/1051/1051504'
        body = f'{root}/Meshes/SK_1051_1051504'
        hammer = f'{root}/Weapons/Weapon/Meshes/SK_WP_1051504_Weapon'
        parts = [(path + '.uasset', '') for path in (body, hammer)]
        with patch('atelier.paths.skin_entries', return_value=parts):
            rows = meshstudio.skin_meshes('1051504')
        self.assertEqual([row['game_rel'] for row in rows], [body, hammer])
        self.assertFalse(rows[1]['auto_equip'])

    def test_glittering_goddess_and_recolours_open_with_the_full_body(self):
        root = 'Characters/1053/1053303'
        body = f'{root}/Meshes/SK_1053_1053303'
        effects = [
            f'{root}/Meshes/Body_VFX/SK_WP_1053303_Hand2',
            f'{root}/Weapons/Lobby/Weapon/Meshes/SK_WP_1053303_Weapon',
            f'{root}/Weapons/Lobby/Weapon/Meshes/SK_WP_1053303_Weapon2',
        ]
        entries = [(path + '.uasset', None) for path in [*effects, body]]
        with patch('atelier.paths.skin_entries', side_effect=lambda skin: entries if skin == '1053303' else []), \
             patch('atelier.handlers.costume_components.installed_components', return_value=[{'kind': 'body', 'game_rel': body}]):
            for skin in ('1053303', '1053307', '1053308'):
                with self.subTest(skin=skin):
                    rows = meshstudio.skin_meshes(skin)
                    self.assertEqual(rows[0]['game_rel'], body)
                    self.assertEqual(rows[0]['kind'], 'body')
                    self.assertEqual({row['game_rel'] for row in rows[1:]}, set(effects))
                    self.assertTrue(all(row['kind'] == 'weapon' and row['auto_equip'] is False for row in rows[1:]))

    def test_skin_with_no_weapon_is_valid(self):
        with patch('atelier.paths.skin_entries', return_value=[('Characters/1029/1029001/Meshes/SK_Body.uasset','')]):
            self.assertEqual([r['kind'] for r in meshstudio.skin_meshes('1029001')], ['body'])

    def test_black_panther_spear_stays_selectable_without_equipping_it_in_the_idle(self):
        body = 'Characters/1026/1026001/Meshes/SK_1026_1026001'
        spear = 'Characters/1026/1026001/Weapons/SK_WP_1026001_Weapon/Meshes/SK_WP_1026001_Weapon'
        with patch('atelier.paths.skin_entries', return_value=[(body + '.uasset', 'pak'), (spear + '.uasset', 'pak')]):
            parts = meshstudio.skin_meshes('1026001')
        self.assertEqual([part['game_rel'] for part in parts], [body, spear])
        self.assertFalse(parts[1]['auto_equip'])

    def test_spider_oni_discovers_mask_eyes_as_a_body_attachment(self):
        prefix = 'Characters/1036/1036300/'
        paths = ['Meshes/SK_1036_1036300', 'Weapons/Eye/Meshes/SK_WP_1036300_Eye',
                 'Weapons/Totem/Meshes/SK_WP_1036300_Totem']
        with patch('atelier.paths.skin_entries', return_value=[(prefix + path + '.uasset', '') for path in paths]):
            rows = {row['name']: row for row in meshstudio.skin_meshes('1036300')}
        eyes = rows['SK_WP_1036300_Eye']
        self.assertTrue(eyes['auto_equip'])
        self.assertEqual(eyes['attachment'], {'socket': 'head', 'anchor': 'Mask'})
        self.assertFalse(rows['SK_WP_1036300_Totem']['auto_equip'])

    def test_spider_man_web_glove_is_available_without_automatically_equipping(self):
        prefix = 'Characters/1036/1036800/'
        paths = ['Meshes/SK_1036_1036800', 'Weapons/Arm/Meshes/SK_WP_1036800_Arm',
                 'Weapons/Blade/Meshes/SK_WP_1036800_Blade']
        with patch('atelier.paths.skin_entries', return_value=[(prefix + path + '.uasset', '') for path in paths]):
            rows = {row['name']: row for row in meshstudio.skin_meshes('1036800')}
        glove = rows['SK_WP_1036800_Arm']
        self.assertEqual(glove['kind'], 'weapon')
        self.assertFalse(glove['auto_equip'])
        self.assertTrue(rows['SK_WP_1036800_Blade']['auto_equip'])

    def test_sorcerer_supreme_spell_arms_are_selectable_without_automatic_equipping(self):
        root = 'Characters/1018/1018501'
        body = f'{root}/Meshes/SK_1018_1018501'
        arms = f'{root}/Weapons/Arm/Meshes/SK_WP_1018501_Arm'
        with patch('atelier.paths.skin_entries', return_value=[(body + '.uasset', ''), (arms + '.uasset', '')]):
            rows = meshstudio.skin_meshes('1018501')
        self.assertEqual([row['game_rel'] for row in rows], [body, arms])
        self.assertFalse(rows[1]['auto_equip'])

    def test_helpers_outside_weapons_do_not_replace_the_body(self):
        base = 'Characters/1042/1042001/'
        paths = ['Cues/104251/SM_SplineCables_RopeM2', 'Emote/Horn/Meshes/SK_Horn',
                 'Animations/HeroDetails/Weapon/SK_Dragon', 'Slot/Accessories/Meshes/SK_Badge',
                 '1042_Girl/Meshes/SK_1042_Girl_1042001', 'Meshes/SK_1042_1042001']
        with patch('atelier.paths.skin_entries', return_value=[(base + p + '.uasset', '') for p in paths]):
            rows = meshstudio.skin_meshes('1042001')
        self.assertEqual([row['name'] for row in rows], ['SK_1042_1042001', 'SK_1042_Girl_1042001'])

    def test_loki_dagger_remains_selectable_for_stock_and_recoloured_bodies(self):
        stock = 'Characters/1016/1016001'
        envious = 'Characters/1016/1016002'
        entries = {
            '1016001': [f'{stock}/Meshes/SK_1016_1016001', f'{stock}/Weapons/Dagger/Meshes/SK_1016001_Dagger'],
            '1016002': [f'{envious}/Meshes/SK_1016_1016002', f'{envious}/Weapons/Dagger/Meshes/SK_WP_1016002_Dagger'],
        }
        envious_body = {'kind': 'body', 'game_rel': entries['1016002'][0]}
        with patch('atelier.paths.skin_entries', side_effect=lambda skin: [
                (path + '.uasset', '') for path in entries.get(skin, [])]), patch(
                'atelier.handlers.costume_components.installed_components', return_value=[envious_body]):
            for skin, owner in (('1016001', '1016001'), ('1016002', '1016002'), ('1016003', '1016002'), ('1016004', '1016002')):
                with self.subTest(skin=skin):
                    body, dagger = meshstudio.skin_meshes(skin)
                    self.assertEqual([body['game_rel'], dagger['game_rel']], entries[owner])
                    self.assertEqual(dagger['kind'], 'weapon')
                    self.assertFalse(dagger['auto_equip'])

    def test_presidential_attire_excludes_death_cloth_from_body_discovery(self):
        body = 'Characters/1016/1016500/Meshes/SK_1016_1016500'
        entries = [(path + '.uasset', '') for path in (body, body + '_DeathCloth')]
        with patch('atelier.paths.skin_entries', return_value=entries):
            rows = meshstudio.skin_meshes('1016500')
        self.assertEqual([row['game_rel'] for row in rows], [body])

    def test_frozen_demon_saw_chain_mounts_to_the_embedded_sword_on_both_forms(self):
        skin = '1029301'
        root = f'Characters/1029/{skin}'
        body = f'{root}/Meshes/10290/SK_10290_{skin}'
        chains = {f'{root}/Weapons/SwordChain/Meshes/{rig}/SK_WP_{rig}_{skin}_SwordChain': character
                  for rig, character in (('10290', 'Magik'), ('10291', 'Darkchylde'))}
        entries = [(f'{path}.uasset', '') for path in (body, *chains)]
        with patch('atelier.paths.skin_entries', return_value=entries):
            rows = meshstudio.skin_meshes(skin)
        self.assertEqual({row['game_rel']: row['attachment'] for row in rows if row.get('auto_equip')},
                         {path: {'socket': 'Sword_WeaponHandle', 'anchor': character + '_WP_301_Root'}
                          for path, character in chains.items()})

    def test_amethyst_abyss_keeps_the_reveal_props_available_without_auto_equipping(self):
        root = 'Characters/1029/1029002'
        bodies = [f'{root}/Meshes/{rig}/SK_{rig}_1029002' for rig in ('10290', '10291')]
        sword = root + '/Weapons/Weapon/Meshes/SK_WP_1029002_Weapon'
        shield = root + '/Weapons/HoverToFull/Shield/Meshes/SK_WP_1029002_Shield'
        entries = [(path + '.uasset', '') for path in (*bodies, sword, shield)]
        with patch('atelier.paths.skin_entries', return_value=entries):
            parts = meshstudio.skin_meshes('1029002')
        self.assertEqual({row['game_rel']: row['auto_equip'] for row in parts if row['kind'] == 'weapon'},
                         {sword: False, shield: False})

    def test_magneto_defaults_to_the_sword_and_keeps_the_cannon_selectable(self):
        for skin, attachment, equipped in (
            ('1037001', 'PowerfulIronCcannon/Meshes/SK_WP_1037001_PowerfulIronCcannon', False),
            ('1037303', 'Sword/Meshes/SK_1037303_Weapon', True),
        ):
            root = f'Characters/1037/{skin}'
            weapon = f'{root}/Weapons/{attachment}'
            entries = [(path + '.uasset', '') for path in (f'{root}/Meshes/SK_1037_{skin}', weapon)]
            with self.subTest(skin=skin), patch('atelier.paths.skin_entries', return_value=entries):
                body, part = meshstudio.skin_meshes(skin)
                self.assertEqual(body['kind'], 'body')
                self.assertEqual((part['game_rel'], part['kind'], part['auto_equip']), (weapon, 'weapon', equipped))

    def test_master_of_magnetism_equips_the_actor_halo_on_its_shared_body(self):
        from atelier.handlers import meshport

        body = 'Characters/1037/1037500/Meshes/SK_1037_1037500'
        ring = 'Characters/1037/1037001/Weapons/Ring/Meshes/SK_WP_1037001_Ring'
        meteor = 'Characters/1037/1037001/Weapons/SkyfallMeteorites/Meshes/SK_WP_1037001_SkyfallMeteorites'
        parts = [{'kind': kind, 'game_rel': path, 'shape': '0'} for kind, path in (
            ('body', body), ('weapon', ring), ('weapon', meteor))]
        attachment = {'socket': 'WP_Ring', 'anchor': 'Magneto_Ring_root'}
        with (patch('atelier.paths.skin_entries', side_effect=lambda skin: [
                (body + '.uasset', '')] if skin == '1037500' else []),
              patch('atelier.handlers.costume_components.installed_components', return_value=parts)):
            rows = meshstudio.skin_meshes('1037005')
            selected = meshport._selection(body, [{'game_rel': ring}], unique=True)
        self.assertEqual([row['game_rel'] for row in rows], [body, ring])
        self.assertTrue(rows[1]['auto_equip'])
        self.assertEqual(rows[1]['attachment'], attachment)
        self.assertEqual(selected, [{'game_rel': ring, 'hand': 'auto', 'attachment': attachment}])

    def test_ability_props_static_duplicates_and_control_rigs_do_not_auto_equip(self):
        prefix='Characters/1027/1027001/'
        props=['SK_WP_IronWoodenWall','SK_WP_GiantArm_L','SK_WP_SporeBomb',
               'SK_WP_HandGun_Container','SK_WP_FloatingGun','SK_WP_SpiderTentacles',
               'SK_WP_Phoenix','SK_WP_Monster','SK_WP_SpearTie','SM_WP_Pistol']
        held=['SK_WP_CannonL','SK_WP_CannonR','SK_WP_DesertEagle_L','SK_WP_Trident','SK_WP_Wand','SK_WP_Nunchaku_R']
        paths=[prefix+'Weapons/Parts/'+name+'.uasset' for name in props+held]
        paths += [prefix+'Meshes/SK_Body.uasset',prefix+'Meshes/SK_Body_OnGroot_CtrlRig.uasset',prefix+'Meshes/SK_Body_FA.uasset']
        with patch('atelier.paths.skin_entries',return_value=[(path,'') for path in paths]):
            rows=meshstudio.skin_meshes('1027001')
        self.assertEqual({row['name'] for row in rows if row.get('auto_equip')},set(held))
        self.assertTrue(set(props).issubset({row['name'] for row in rows}))
        self.assertFalse(any('CtrlRig' in row['name'] for row in rows))
        self.assertFalse(any(row['name'].endswith('_FA') for row in rows))

    def test_capwolf_human_transformation_is_a_body_form_not_held_equipment(self):
        base='Characters/1022/1022504/'
        paths=['Meshes/SK_1022_1022504', 'Weapons/Caption/Meshes/SK_WP_1022504_Caption',
               'Weapons/Shield/Meshes/SK_WP_1022504_Shield']
        with patch('atelier.paths.skin_entries',return_value=[(base+p+'.uasset','') for p in paths]):
            rows=meshstudio.skin_meshes('1022504')
        by_name={row['name']:row for row in rows}
        human=by_name['SK_WP_1022504_Caption']
        self.assertEqual(human['kind'],'body')
        self.assertNotIn('auto_equip',human)
        self.assertEqual([row['name'] for row in rows if row['kind']=='weapon'],['SK_WP_1022504_Shield'])
        self.assertTrue(by_name['SK_WP_1022504_Shield']['auto_equip'])

    def test_ability_meshes_remain_selectable_without_automatic_equipping(self):
        names = ['SK_WP_1035001_DevouringSymbiote', 'SK_WP_1035001_DevouringSymbiote_Hand',
                 'SK_WP_1035001_Head', 'SK_EQPT_1035001_Plane', 'SK_WP_1036001_Plane02',
                 'SK_WP_1035001_SpikedTentacles', 'SK_WP_1035001_Sword', 'SK_WP_1035001_Gun_L']
        entries = [('Characters/1035/1035001/Weapons/Parts/' + name + '.uasset', '') for name in names]
        with patch('atelier.paths.skin_entries', return_value=entries):
            rows = meshstudio.skin_meshes('1035001')
        self.assertEqual({row['name'] for row in rows}, set(names))
        self.assertEqual({row['name'] for row in rows if row['auto_equip']}, set(names[-2:]))

    def test_black_cat_grapple_is_manual_but_ordinary_claws_remain_held(self):
        paths = ['Characters/1061/1061001/Weapons/Claw/Meshes/SK_WP_1061001_Claw.uasset',
                 'Characters/1061/1061001/Weapons/Claw01/Meshes/SK_WP_1061001_Claw01.uasset',
                 'Characters/1061/1061001/Weapons/Parts/Meshes/SK_WP_1061001_Claw_L.uasset',
                 'Characters/1061/1061001/Weapons/Imported/Meshes/SK_WP_1058001_Claw.uasset']
        with patch('atelier.paths.skin_entries', return_value=[(path, '') for path in paths]):
            rows = meshstudio.skin_meshes('1061001')
        self.assertEqual({row['name']: row['auto_equip'] for row in rows}, {
            'SK_WP_1061001_Claw': False, 'SK_WP_1061001_Claw01': False,
            'SK_WP_1061001_Claw_L': False, 'SK_WP_1058001_Claw': True})

    def test_import_reference_beats_a_real_but_wrong_same_named_material(self):
        model=type('Model', (), {'materials':[{'slot_name':'MI_Body_01','pkg_idx':-1}]})()
        document={'Imports':[{'OuterIndex':-2,'ObjectName':'MI_Body'}, {'ObjectName':'/Game/Marvel/Characters/1029/1029001/Materials/MI_Body'}]}
        with patch.object(meshmat,'_mesh_json',return_value=document), patch.object(meshmat,'_index_candidates',return_value=['wrong/Lobby/MI_Body_01']):
            result=meshmat.resolve_mesh_materials(self.gr,model,'fixture')
        self.assertEqual(result[0]['mi'],'Characters/1029/1029001/Materials/MI_Body')
        self.assertEqual(result[0]['via'],'imports')

    def test_cooked_null_material_skips_lookup_by_slot_name(self):
        model = type('Model', (), {'materials': [{'slot_name': 'MI_Facial_BS', 'pkg_idx': 0}]})()
        with patch.object(meshmat, '_index_candidates', return_value=['Characters/Other/MI_Facial_BS']) as lookup:
            binding = meshmat.resolve_mesh_materials(self.gr, model)[0]
        self.assertIsNone(binding['mi'])
        self.assertEqual(binding['via'], 'empty')
        lookup.assert_not_called()

    def test_preview_maps_actual_material_name_back_to_different_slot_label(self):
        slots=[{**self.slots[0],'slot':'MI_Body_01'}]
        with patch.object(meshstudio,'cooked_slots',return_value=slots):
            out=meshstudio.preview_bindings(self.gr,[{'key':'body::0','name':'MI_Body','material_index':0}])
        self.assertEqual(out[0]['slot_name'],'MI_Body_01');self.assertEqual(out[0]['slot_index'],0)

    def test_costume_component_overrides_use_cooked_slot_order_and_selected_form(self):
        skin = '1029100'
        root = f'Characters/1029/{skin}/Materials'
        base = 'Characters/1029/1029001/Materials'
        names = ['Eye', 'Body', 'Hair']
        request = [{'key': part, 'name': part} for part in names]
        bindings = [{'key': part, 'slot_name': part, 'slot_index': index, 'mapping_via': 'imports',
                     'game_rel': f'{base}/MI_1029001_{part}'} for index, part in enumerate(names)]
        entries = [(f'{root}{folder}/MI_{skin}_{part}.uasset', '') for part in names for folder in ('', '/Lobby')]
        # The same attachment mesh can serve several lobby shapes with different assignments.
        def components(selected, lobby):
            self.assertEqual(selected, skin)
            if lobby:
                return [{'game_rel': self.gr, 'shape': shape, 'materials': [None, f'{root}/Lobby/Outfit_{shape}']}
                        for shape in ('0', '1')]
            return [{'game_rel': self.gr, 'shape': '0', 'materials': [None, f'{root}/Outfit']}]
        with (patch('atelier.handlers.costume_components.installed_components', side_effect=components),
              patch('atelier.paths.skin_entries', return_value=entries),
              patch('atelier.import_server.available', return_value=True),
              patch.object(meshstudio, 'preview_bindings', side_effect=lambda *_: [b.copy() for b in reversed(bindings)])):
            for extra, expected in (({}, f'{root}/Outfit'), ({'lobby_shape':'1'}, f'{root}/Lobby/Outfit_1')):
                rows = list(meshstudio.material_bindings(skin, [{'game_rel':self.gr, 'slots':request, **extra}]))
                result = {r['key']: r for r in rows}
                self.assertEqual(result['Body']['game_rel'], expected)
                self.assertEqual(result['Body']['mapping_via'], 'component')
                self.assertTrue(result['Body']['material_set_override'])
                for part in ('Eye', 'Hair'):
                    self.assertEqual(result[part]['game_rel'], f'{base}/MI_1029001_{part}')
                    self.assertNotIn('material_set_override', result[part])

    def test_costume_with_own_geometry_can_override_local_and_inherited_materials(self):
        selected = '1029001'
        material = 'Characters/1029/1029002/Materials/MI_Other'
        target = 'Characters/1029/1029001/Materials/MI_Body'
        own_material = 'Characters/1029/1029001/Materials/MI_Equip_02'
        binding = {'key': 'a', 'slot_name':'A', 'slot_index':0, 'mapping_via':'imports'}
        with (patch('atelier.paths.skin_entries', return_value=[]),
              patch('atelier.import_server.available', return_value=True),
              patch.object(meshstudio, 'preview_bindings') as resolve,
              patch('atelier.handlers.costume_components.installed_components',
                    return_value=[{'game_rel':self.gr, 'materials':[target]}])):
            for original in (own_material, material):
                resolve.return_value = [{**binding, 'game_rel':original}]
                result, = meshstudio.material_bindings(selected, [{'game_rel':self.gr, 'slots':[]}])
                self.assertEqual((result['game_rel'], result['mapping_via']), (target, 'component'))

    def test_wolverine_forearm_hair_uses_its_own_preview_material_on_the_shared_body(self):
        root = 'Characters/1049/1049001'
        body = f'{root}/Meshes/SK_1049_1049001'
        scalp = f'{root}/Materials/MI_1049001_Hair_1'
        forearm = f'{root}/Materials/MI_1049001_Equip_05'
        slots = [
            {'key': 'arms', 'slot_index': 9, 'slot_name': 'MI_1049001_Equip_05', 'game_rel': scalp},
            {'key': 'hair', 'slot_index': 8, 'slot_name': 'MI_1049001_Hair_01_AngerHair', 'game_rel': scalp},
        ]
        with (patch('atelier.index.index_lookup', return_value={forearm.casefold() + '.uasset': (forearm, '', '')}),
              patch('atelier.paths.skin_entries', return_value=[]),
              patch('atelier.import_server.available', return_value=True),
              patch('atelier.handlers.costume_components.installed_components', return_value=[]),
              patch.object(meshstudio, 'preview_bindings', side_effect=lambda *_: [slot.copy() for slot in slots])):
            for skin in ('1049001', '1049100', '1049101'):
                arms, hair = meshstudio.material_bindings(skin, [{'game_rel': body}])
                self.assertEqual(arms['preview_game_rel'], forearm)
                self.assertEqual(arms['game_rel'], scalp)
                self.assertNotIn('preview_game_rel', hair)

    def test_adam_inherited_lobby_wand_uses_the_costume_material_in_preview(self):
        root = 'Characters/1046/1046001/Weapons/Wand'
        wand = f'{root}/Meshes/SK_WP_1046001_Wand_1046001'
        stock = f'{root}/Materials/MI_1046001_Weapon'
        slot = {'key': 'wand', 'slot_index': 0, 'slot_name': 'MI_1046001_Weapon', 'game_rel': stock}
        with (patch('atelier.paths.skin_entries') as entries,
              patch('atelier.import_server.available', return_value=True),
              patch('atelier.handlers.costume_components.installed_components',
                    return_value=[{'game_rel': wand, 'materials': [], 'shape': '0'}]) as components,
              patch.object(meshstudio, 'preview_bindings', side_effect=lambda *_: [slot.copy()])):
            for skin in ('1046100', '1046102'):
                with self.subTest(skin=skin):
                    colour = f'Characters/1046/{skin}/Weapons/Materials/MI_{skin}_Weapon'
                    entries.return_value = [(colour + '.uasset', '')]
                    components.return_value[0]['materials'] = []
                    resolved, = meshstudio.material_bindings(skin, [{'game_rel': wand, 'lobby_shape': '0'}])
                    self.assertEqual(resolved['preview_game_rel'], colour)
                    self.assertEqual(resolved['game_rel'], stock)
                    selected = 'Characters/1046/1046001/Weapons/Wand/Materials/MI_Another'
                    components.return_value[0]['materials'] = [selected]
                    override, = meshstudio.material_bindings(skin, [{'game_rel': wand, 'lobby_shape': '0'}])
                    self.assertEqual(override['game_rel'], selected)
                    self.assertNotIn('preview_game_rel', override)

    def test_future_foundation_black_colour_ids_use_their_own_materials(self):
        variants = (('1017503', '1017501', '', 'Textures'), ('1036506', '1036504', '', 'Texture'),
                    ('1040502', '1040501', '10400_', 'Textures'), ('1050503', '1050501', '', 'Textures'),
                    ('1051503', '1051501', '', 'Texture'))
        for skin, base, rig, texture_dir in variants:
            root = f'Characters/{skin[:4]}/{base}'
            for lobby in (False, True):
                with self.subTest(skin=skin, lobby=lobby):
                    form = {'lobby_shape': '0'} if lobby else {}
                    body = f'{root}/Meshes/SK_{skin[:4]}_{base}' + ('_Lobby' if lobby else '')
                    stock = f'{root}/Materials/MI_{base}_{rig}Equip_01'
                    black = f'{root}/Materials/Black/' + ('Lobby/' if lobby else '') + f'MI_{base}_{rig}Equip_01'
                    mask = f'{root}/{texture_dir}/Black/T_{skin}_{rig}Equip_01_ColorID.uasset'
                    proof = f'{root}/Materials/Black/MI_{base}_{rig}Equip_01.uasset'
                    packages = {path.casefold(): (path, '', 'Marvel/Content/Marvel/')
                                for path in (mask, proof, black + '.uasset')}
                    slot = {'key': 'a', 'slot_index': 0, 'slot_name': 'Suit', 'game_rel': stock}
                    with (patch('atelier.index.index_lookup', return_value=packages),
                          patch('atelier.paths.skin_entries',
                                side_effect=lambda selected: [(body + '.uasset', '')] if selected == base else []),
                          patch('atelier.import_server.available', return_value=True),
                          patch('atelier.handlers.costume_components.installed_components', return_value=[]),
                          patch.object(meshstudio, 'preview_bindings', side_effect=lambda *_: [slot.copy()])):
                        rows, = meshstudio.material_bindings(skin, [{'game_rel': body, **form}])
                        self.assertEqual(rows['game_rel'], black)
                        rows, = meshstudio.material_bindings(base, [{'game_rel': body, **form}])
                        self.assertEqual(rows['game_rel'], stock)
                        if not lobby:
                            self.assertEqual(meshstudio.skin_meshes(skin)[0]['game_rel'], body)

    def test_reed_black_variant_keeps_every_body_and_maps_the_transformed_lobby_slot(self):
        root = 'Characters/1040/1040501'
        alternate_mask = f'{root}/Textures/Black/T_1040502_10400_Equip_01_ColorID.uasset'
        proof = f'{root}/Materials/Black/MI_1040501_10400_Equip_01.uasset'
        black = f'{root}/Materials/Black/10401/MI_1040501_10401_Equip_01'
        packages = {path.casefold(): (path, '', 'Marvel/Content/Marvel/')
                    for path in (alternate_mask, proof, black + '.uasset')}
        base_meshes = [(f'{root}/Meshes/{rig}/SK_{rig}_1040501.uasset', '')
                       for rig in ('10400', '10401', '10403')]
        with (patch('atelier.index.index_lookup', return_value=packages),
              patch('atelier.paths.skin_entries', side_effect=lambda skin: base_meshes if skin == '1040501' else [])):
            self.assertEqual(meshstudio.skin_meshes('1040502'), meshstudio.skin_meshes('1040501'))
            self.assertEqual(len(meshstudio.skin_meshes('1040502')), 3)
            lobby_material = f'{root}/Materials/10401/Lobby/MI_1040501_10401_Equip_01'
            self.assertEqual(meshstudio._preview_material_override('1040501', {'lobby_shape': '1'}, lobby_material), black)

    def test_lobby_pods_alias_only_verified_iron_man_placeholder_slots(self):
        stock = 'Characters/1034/1034001/Meshes/SK_1034_1034001_Lobby'
        steam = 'Characters/1034/1034500/Meshes/SK_1034_1034500_Lobby'
        endgame = 'Characters/1034/1034800/Meshes/SK_1034_1034800_Lobby'
        for skin, mesh, slot, name, weapon in (
            ('1034001', stock, 14, 'M_Hide_01', 'EnergyBeamEmitter'),
            ('1034001', stock, 15, 'M_Hide_02', 'FloatingGun'),
            ('1034100', stock, 14, 'M_Hide_01', 'EnergyBeamEmitter'),
            ('1034100', stock, 15, 'M_Hide_02', 'FloatingGun'),
            ('1034500', steam, 8, 'MI_WP_1034500_EnergyBeamEmitter', 'EnergyBeamEmitter'),
            ('1034800', endgame, 8, 'MI_WP_1034800_EnergyBeamEmitter_02', None),
        ):
            with self.subTest(skin=skin, slot=slot):
                placeholder = 'Characters/Common/Materials/' + ('M_Hide' if mesh == stock else 'MI_Hide')
                binding = {'key': 'pod', 'mesh_game_rel': mesh, 'slot_index': slot, 'slot_name': name, 'game_rel': placeholder}
                hair = {**binding, 'key': 'hair', 'slot_index': 0, 'slot_name': 'MI_1034001_Hair_01',
                        'game_rel': 'Characters/Common/Materials/MI_Hide'}
                wrong = {**binding, 'key': 'wrong', 'slot_name': 'Unexpected'}
                shared = {**binding, 'key': 'shared', 'shared_slots': [binding, hair]}
                suffix = '_02' if weapon == 'FloatingGun' else ''
                source = f'Characters/1034/{skin}/Weapons/{weapon}/Materials/MI_{skin}_{weapon}_Weapon{suffix}'
                entry = source + '.uasset'
                index = {entry.casefold(): (entry, '', 'Marvel/Content/Marvel/')} if weapon else {}
                with (patch('atelier.index.index_lookup', return_value=index), patch('atelier.paths.skin_entries', return_value=[]),
                      patch('atelier.import_server.available', return_value=True),
                      patch('atelier.handlers.costume_components.installed_components', return_value=[]),
                      patch.object(meshstudio, 'preview_bindings', return_value=[binding, hair, wrong, shared])):
                    results = list(meshstudio.material_bindings(skin, [{'game_rel': mesh, 'lobby_shape': '0'}]))
                self.assertEqual(results[0].get('preview_game_rel'), source if weapon else None)
                self.assertEqual(results[0]['game_rel'], placeholder)
                self.assertTrue(all('preview_game_rel' not in row for row in results[1:]))

    def test_classic_contrast_uses_installed_glass_when_gameplay_override_is_missing(self):
        body = 'Characters/1050/1050310/Meshes/SK_1050_1050310'
        stock = 'Characters/1050/1050310/Materials/MI_1050310_Equip_06'
        missing = 'Characters/1050/1050312/Materials/MI_1050312_Equip_06'
        glass = 'Characters/1050/1050312/Materials/Lobby/MI_1050312_Equip_06'
        packages = {(glass + '.uasset').casefold(): (glass + '.uasset', '', 'Marvel/Content/Marvel/')}
        slot = {'key': 'a', 'slot_index': 0, 'slot_name': 'Glass', 'game_rel': stock}
        with (patch('atelier.index.index_lookup', return_value=packages),
              patch('atelier.paths.skin_entries', return_value=[]),
              patch('atelier.import_server.available', return_value=True),
              patch('atelier.handlers.costume_components.installed_components',
                    return_value=[{'game_rel': body, 'materials': [missing]}]),
              patch.object(meshstudio, 'preview_bindings', side_effect=lambda *_: [slot.copy()])):
            rows, = meshstudio.material_bindings('1050312', [{'game_rel': body}])
            self.assertEqual(rows['game_rel'], glass)
            packages[(missing + '.uasset').casefold()] = (missing + '.uasset', '', 'Marvel/Content/Marvel/')
            rows, = meshstudio.material_bindings('1050312', [{'game_rel': body}])
            self.assertEqual(rows['game_rel'], missing)

    def test_unreadable_component_assignments_require_retry_and_cancellation_propagates(self):
        from atelier import jobs
        meshes = [{'game_rel': self.gr, 'slots':[{'key':'body', 'name':'Body'}]}]
        original = self.slots[0]['mi']
        binding = {'key':'body', 'slot_index':0, 'slot_name':'Body', 'mapping_via':'imports', 'game_rel':original}
        failure = OSError('Costume actor could not be decoded')
        with (patch('atelier.paths.skin_entries', return_value=[]),
              patch('atelier.import_server.available', return_value=True),
              patch.object(meshstudio, 'preview_bindings', side_effect=lambda *_: [binding.copy()]),
              patch('atelier.handlers.costume_components.installed_components', side_effect=[failure, jobs.Cancelled(), []])):
            with self.assertRaisesRegex(RuntimeError, r'1029001.*Reopen the preview to retry') as failed:
                next(meshstudio.material_bindings('1029001', meshes))
            self.assertIs(failed.exception.__cause__, failure)
            with self.assertRaises(jobs.Cancelled):
                next(meshstudio.material_bindings('1029001', meshes))
            # A successful lookup with no authored override can now use the verified mesh default.
            result, = meshstudio.material_bindings('1029001', meshes)
            self.assertEqual((result['game_rel'], result['mapping_via']), (original, 'imports'))

    def test_afterglow_wrap_uses_its_own_fringe_and_cloth_in_both_forms(self):
        for lobby in (False, True):
            mesh = 'Characters/1015/1015802/Meshes/SK_1015_1015802' + ('_Lobby' if lobby else '')
            folder = 'Materials/Lobby' if lobby else 'Materials'
            equip = f'Characters/1015/1015803/{folder}/MI_1015803_Equip'
            row = [None] * 20
            row[11:13] = [equip + '_02_02', equip + '_02_03']
            row[15] = equip
            for index, suffix in ((11, '02_02'), (12, '02_03'), (15, '05_01')):
                binding = dict(slot_index=index, slot_name='MI_1015802_Equip_' + suffix, game_rel=row[index])
                result = binding.copy()
                meshstudio._afterglow_wrap(mesh, result, [row])
                self.assertEqual(result, dict(binding, preview_ability_weapon=True, preview_optional_wrap=True)
                                 if index != 15 else binding)
                for changes in ({'mapping_via': 'ambiguous'}, {'mapping_error': 'invalid'},
                                {'shared_slots': [binding]}, {'slot_name': 'Another section'}):
                    result = dict(binding, **changes)
                    meshstudio._afterglow_wrap(mesh, result, [row])
                    self.assertEqual(result, dict(binding, **changes))
            skirt = dict(slot_index=17, slot_name='MI_1015802_Equip_05_03',
                         game_rel=f'Characters/1015/1015802/{folder}/MI_1015802_Equip_05')
            result = skirt.copy()
            meshstudio._afterglow_wrap(mesh, result, [row])
            self.assertEqual(result, dict(skirt, preview_hidden=True))
            for other in ([], [row[:16]], [row, [None] * 20], [row[:17] + ['New'] + row[18:]]):
                result = skirt.copy()
                meshstudio._afterglow_wrap(mesh, result, other)
                self.assertEqual(result, skirt)

    def test_shared_glb_material_does_not_choose_between_different_component_slots(self):
        b = {'game_rel':'Base', 'shared_slots':[{'slot_index':2}, {'slot_index':5}]}
        meshstudio._apply_component_material(b, [[None, None, 'Second']])
        self.assertEqual(b['game_rel'], 'Base')
        self.assertIn('material_warning', b)
        self.assertEqual(b['mapping_via'], 'ambiguous')
        self.assertNotIn('mapping_error', b)
        self.assertEqual(b['shared_slots'], [{'slot_index':2}, {'slot_index':5}])
        self.assertNotIn('material_set_override', b)

    def test_conflicting_component_shapes_preserve_visibility_without_verifying_the_material(self):
        binding = {'game_rel':'Original', 'slot_index':0, 'mapping_via':'imports'}
        meshstudio._apply_component_material(binding, [['ShapeOne'], ['ShapeTwo']])
        self.assertEqual(binding['game_rel'], 'Original')
        self.assertEqual(binding['slot_index'], 0)
        self.assertEqual(binding['mapping_via'], 'ambiguous')
        self.assertNotIn('mapping_error', binding)


    def test_jingle_belle_intro_slingshot_stays_available_outside_the_idle(self):
        root = 'Characters/1065/1065002'
        body = root + '/Meshes/SK_1065_1065002'
        prop = root + '/Weapons/HoverToFull/Slingshot/Meshes/SK_1065002_Slingshot001'
        with patch('atelier.paths.skin_entries', return_value=[(path + '.uasset', '') for path in (body, prop)]):
            rows = meshstudio.skin_meshes('1065002')
        self.assertEqual([(row['game_rel'], row.get('auto_equip')) for row in rows], [(body, None), (prop, False)])

    def test_lord_of_the_damned_equips_only_the_authored_shared_sword(self):
        skin = '1071002'
        body = f'Characters/1071/{skin}/Meshes/SK_1071_{skin}'
        sword = 'Characters/1071/1071001/Weapons/Sword/Meshes/SK_WP_1071001_Sword'
        bat = 'Characters/1071/1071001/Weapons/Bat/Meshes/SK_WP_1071001_Bat'
        minion = f'Characters/1071/{skin}/Weapons/MVP/Minion/Meshes/SK_WP_{skin}_Minion'
        authored = [{'kind': 'weapon', 'game_rel': path, 'shape': '0'} for path in (bat, sword, sword)]
        with (patch('atelier.paths.skin_entries', return_value=[(body + '.uasset', ''), (minion + '.uasset', '')]),
              patch('atelier.handlers.costume_components.installed_components', return_value=authored) as resolve):
            rows = meshstudio.skin_meshes(skin)
        self.assertEqual([(row['game_rel'], row.get('auto_equip')) for row in rows],
                         [(body, None), (sword, True)])
        resolve.assert_called_once_with(skin, lobby=True)

    def test_holiday_horror_offers_necrosword_as_a_manual_selection(self):
        skin = '1067002'
        body = f'Characters/1067/{skin}/Meshes/SK_1067_{skin}'
        sword = 'Characters/1067/1067001/Weapons/Necrosword02/Meshes/SK_WP_1067001_Sword'
        with (patch('atelier.paths.skin_entries', return_value=[(body + '.uasset', '')]),
              patch('atelier.handlers.costume_components.installed_components',
                    return_value=[{'kind': 'weapon', 'game_rel': sword, 'shape': '0'}])):
            rows = meshstudio.skin_meshes(skin)
        self.assertEqual([(row['game_rel'], row.get('auto_equip')) for row in rows],
                         [(body, None), (sword, False)])

    def test_shared_s115_gear_requires_the_exact_shape_zero_actor_reference(self):
        skin = '1071002'
        body = f'Characters/1071/{skin}/Meshes/SK_1071_{skin}'
        sword = 'Characters/1071/1071001/Weapons/Sword/Meshes/SK_WP_1071001_Sword'
        local = f'Characters/1071/{skin}/Weapons/Sword/Meshes/SK_WP_{skin}_Sword'
        authored = [{'kind': 'weapon', 'game_rel': sword, 'shape': '1'},
                    {'kind': 'weapon', 'game_rel': local, 'shape': '0'}]
        with (patch('atelier.paths.skin_entries', return_value=[(body + '.uasset', '')]),
              patch('atelier.handlers.costume_components.installed_components', return_value=authored)):
            self.assertEqual([row['game_rel'] for row in meshstudio.skin_meshes(skin)], [body])

    def test_shared_s115_gear_does_not_duplicate_an_indexed_weapon(self):
        skin = '1071002'
        body = f'Characters/1071/{skin}/Meshes/SK_1071_{skin}'
        sword = 'Characters/1071/1071001/Weapons/Sword/Meshes/SK_WP_1071001_Sword'
        rows = [(path + '.uasset', '') for path in (body, sword)]
        with (patch('atelier.paths.skin_entries', return_value=rows),
              patch('atelier.handlers.costume_components.installed_components',
                    return_value=[{'kind': 'weapon', 'game_rel': sword, 'shape': '0'}]) as resolve):
            self.assertEqual([row['game_rel'] for row in meshstudio.skin_meshes(skin)], [body, sword])
        resolve.assert_not_called()

    def test_shared_s115_gear_does_not_block_body_if_show_actor_is_unreadable(self):
        skin = '1067002'
        body = f'Characters/1067/{skin}/Meshes/SK_1067_{skin}'
        with (patch('atelier.paths.skin_entries', return_value=[(body + '.uasset', '')]),
              patch('atelier.handlers.costume_components.installed_components', side_effect=RuntimeError('missing show actor'))):
            self.assertEqual([row['game_rel'] for row in meshstudio.skin_meshes(skin)], [body])

    def test_namor_inherits_the_lobby_trident_in_gameplay(self):
        skin = '1045502'
        body = f'Characters/1045/{skin}/Meshes/SK_1045_{skin}'
        trident = 'Characters/1045/1045001/Weapons/Trident/Meshes/SK_WP_1045001_Trident'
        entries = [{'kind': 'weapon', 'game_rel': trident, 'shape': '0'}]
        with (patch('atelier.paths.skin_entries', return_value=[(body + '.uasset', '')]),
              patch('atelier.handlers.costume_components.installed_components', return_value=entries)):
            rows = meshstudio.skin_meshes(skin)
        self.assertEqual([row['game_rel'] for row in rows], [body, trident])
        self.assertTrue(rows[1]['auto_equip'])

    def test_olives_peni_preview_restores_both_models_and_shoulder_launchers(self):
        source = 'Characters/1042/1042001/'
        base_mech = source + 'Meshes/SK_1042_1042001'
        left = source + 'Weapons/Launcher_L/Meshes/SK_WP_1042001_Launcher_L'
        pilot = 'Characters/1042/1042100/1042_Girl/Meshes/SK_1042_Girl_1042100'
        def indexed(skin):
            assets = [base_mech, left] if skin == '1042001' else [pilot]
            return [(asset + '.uasset', '') for asset in assets]
        def actor(skin, lobby=False):
            return [{'kind': 'body', 'game_rel': pilot + '_Lobby' if lobby else base_mech, 'shape': '0'}]
        with (patch('atelier.paths.skin_entries', side_effect=indexed),
              patch('atelier.handlers.costume_components.installed_components', side_effect=actor),
              patch('atelier.handlers.peni_deployables.installed_deployables', return_value=[])):
            rows = meshstudio.skin_meshes('1042100')
        self.assertEqual([row['game_rel'] for row in rows if row['kind'] == 'body'], [base_mech, pilot, pilot + '_Lobby'])
        launch, = [row for row in rows if row['kind'] == 'weapon']
        self.assertEqual(launch['attachment'], {'socket': 'L_Armor_C_pos', 'anchor': 'L_Sot_Armor_Root'})
        self.assertTrue(launch['auto_equip'])

    def test_peni_mech_loads_if_deployable_cues_are_unavailable(self):
        body = 'Characters/1042/1042001/Meshes/SK_1042_1042001'
        with (patch('atelier.paths.skin_entries', return_value=[(body + '.uasset', '')]),
              patch('atelier.handlers.costume_components.installed_components', return_value=[]),
              patch('atelier.handlers.peni_deployables.installed_deployables',
                    side_effect=RuntimeError('Fixture cue decode failed'))):
            rows = meshstudio.skin_meshes('1042001')
        self.assertEqual([row['game_rel'] for row in rows], [body])

    def test_moon_knight_keeps_the_emote_sceptre_and_ability_blade_optional(self):
        base = 'Characters/1030/1030001/Weapons/'
        props = [base + 'Emotes/Scepter/Meshes/SK_WP_10305032100_Scepter',
                 base + 'MoonBlade/Meshes/SK_WP_1030001_MoonBlade']
        rows = meshstudio._indexed_meshes('1030001', [(path + '.uasset', '') for path in props])
        self.assertEqual([row['game_rel'] for row in rows], props)
        self.assertFalse(any(row['auto_equip'] for row in rows))

    def test_gambit_equips_the_costume_pole_stored_under_the_base_skin(self):
        skin = '1058304'
        body = 'Characters/1058/1058304/Meshes/SK_1058_1058304'
        pole = 'Characters/1058/1058001/Weapons/Pole/Meshes/SK_WP_1058304_Pole'
        cards = 'Characters/1058/1058304/Weapons/Cards/Meshes/SK_WP_1058304_Cards'
        rows = [
            {'kind': 'body', 'game_rel': body + '_Lobby', 'shape': '0'},
            {'kind': 'weapon', 'game_rel': pole, 'shape': '0'},
            {'kind': 'weapon', 'game_rel': cards, 'shape': '0'},
        ]
        with (patch('atelier.paths.skin_entries', return_value=[(body + '.uasset', '')]),
              patch('atelier.handlers.costume_components.installed_components', return_value=rows)):
            parts = meshstudio.skin_meshes(skin)
        self.assertEqual([part['game_rel'] for part in parts], [body, pole])
        self.assertTrue(parts[1]['auto_equip'])

    def test_game_lord_equips_the_inherited_show_actor_blaster_pair(self):
        body = 'Characters/1043/1043002/Meshes/SK_1043_1043002'
        stock = 'Characters/1043/1043001/Weapons'
        right = stock + '/Gun/Meshes/SK_WP_1043_1043001_Gun_R'
        left = stock + '/Gun_L/Meshes/SK_WP_1043001_Gun_L'
        prop = stock + '/Grenade/Meshes/SK_WP_1043001_Grenade'
        rows = [{'kind': 'weapon', 'game_rel': path, 'shape': '0'} for path in (right, left, prop)]
        with (patch('atelier.paths.skin_entries', return_value=[(body + '.uasset', '')]),
              patch('atelier.handlers.costume_components.installed_components', return_value=rows) as resolve):
            parts = meshstudio.skin_meshes('1043002')
        resolve.assert_called_once_with('1043002', lobby=True)
        self.assertEqual([part['game_rel'] for part in parts], [body, right, left])
        self.assertEqual({part['game_rel']: part['attachment'] for part in parts if part.get('auto_equip')}, {
            right: {'socket': 'weapon_r', 'anchor': 'Weapon_Root'},
            left: {'socket': 'weapon_l', 'anchor': 'Weapon_Root'},
        })

    def test_game_lord_blaster_uses_gameplay_paint_when_lobby_paint_also_exists(self):
        gun = 'Characters/1043/1043001/Weapons/Gun_L/Meshes/SK_WP_1043001_Gun_L'
        material = 'Characters/1043/1043001/Weapons/Gun/Materials/MI_1043001_Gun_Weapon'
        materials = 'Characters/1043/1043002/Weapons/Gun/Materials'
        gameplay = materials + '/MI_1043002_Gun_Weapon'
        lobby = materials + '/Lobby/MI_1043002_Gun_Weapon'
        slot = {'key': 'gun', 'slot_name': 'MI_1043001_Gun_Weapon', 'slot_index': 0, 'game_rel': material}
        with (patch('atelier.paths.skin_entries', return_value=[(path + '.uasset', '') for path in (lobby, gameplay)]),
              patch('atelier.handlers.costume_components.installed_components', return_value=[]),
              patch('atelier.import_server.available', return_value=True),
              patch.object(meshstudio, 'preview_bindings', return_value=[slot])):
            resolved, = meshstudio.material_bindings('1043002', [{'game_rel': gun}])
        self.assertEqual(resolved['game_rel'], gameplay)
        self.assertTrue(resolved['material_set_override'])

    def test_sublime_sovereign_uses_its_gameplay_material_on_the_thrice_cursed_king_mesh(self):
        body = 'Characters/1026/1026301/Meshes/SK_1026_1026301'
        original = 'Characters/1026/1026301/Materials/MI_1026301_Equip_03'
        root = 'Characters/1026/1026005/Materials'
        gameplay = root + '/MI_1026005_Equip_03'
        lobby = root + '/Lobby/MI_1026005_Equip_03'
        slot = {'key': 'armour', 'slot_name': 'MI_1026301_Equip_03', 'slot_index': 13, 'game_rel': original}
        with (patch('atelier.paths.skin_entries', return_value=[(path + '.uasset', '') for path in (lobby, gameplay)]),
              patch('atelier.handlers.costume_components.installed_components', return_value=[]),
              patch('atelier.import_server.available', return_value=True),
              patch.object(meshstudio, 'preview_bindings', return_value=[slot])):
            resolved, = meshstudio.material_bindings('1026005', [{'game_rel': body}])
        self.assertEqual(resolved['game_rel'], gameplay)
        self.assertTrue(resolved['material_set_override'])

    def test_blade_keeps_the_gameplay_dagger_from_the_costume_actor(self):
        body = 'Characters/1044/1044302/Meshes/SK_1044_1044302'
        dagger = 'Characters/1044/1044001/Weapons/Dagger/Meshes/SK_WP_1044001_Dagger'
        shotgun = 'Characters/1044/1044001/Weapons/Shotgun/Meshes/SK_WP_1044001_Shotgun'
        parts = [{'kind': 'body', 'game_rel': body, 'shape': '0'},
                 {'kind': 'weapon', 'game_rel': dagger, 'shape': '0'},
                 {'kind': 'weapon', 'game_rel': shotgun, 'shape': '0'}]
        with (patch('atelier.paths.skin_entries', return_value=[(body + '.uasset', '')]),
              patch('atelier.handlers.costume_components.installed_components', return_value=parts) as resolve):
            rows = meshstudio.skin_meshes('1044302')
            resolve.assert_called_once_with('1044302')
            self.assertEqual([row['game_rel'] for row in rows], [body, dagger])
            self.assertTrue(rows[1]['auto_equip'])
            self.assertEqual(rows[1]['hand'], 'both')
            resolve.return_value = parts[:1]
            self.assertEqual([row['game_rel'] for row in meshstudio.skin_meshes('1044302')], [body])

    def test_blade_knight_equips_the_gameplay_sword_in_both_hands(self):
        root = 'Characters/1044/1044800/'
        body = root + 'Meshes/SK_1044_1044800'
        lobby_sword = root + 'Weapons/Dagger/Meshes/SK_WP_1044800_Dagger'
        gameplay_sword = lobby_sword + '1'
        entries = [(path + '.uasset', '') for path in (body, lobby_sword, gameplay_sword)]
        with patch('atelier.paths.skin_entries', return_value=entries):
            rows = meshstudio.skin_meshes('1044800')
        self.assertEqual([(row['game_rel'], row.get('hand')) for row in rows if row.get('auto_equip')],
                         [(gameplay_sword, 'both')])
        self.assertIn(lobby_sword, [row['game_rel'] for row in rows])

    def test_mrs_barnes_loads_the_inherited_show_actor_baton_pair(self):
        body = 'Characters/1033/1033501/Meshes/SK_1033_1033501'
        batons = [f'Characters/1033/1033001/Weapons/Stick_{side}/Meshes/SK_WP_1033001_Stick_{side}' for side in 'LR']
        rifle = 'Characters/1033/1033001/Weapons/ElectricRifle/Meshes/SK_WP_1033001_ElectricRifle'
        parts = [{'kind': 'weapon', 'game_rel': path, 'shape': '0'} for path in (*batons, rifle)]
        with (patch('atelier.paths.skin_entries', return_value=[(body + '.uasset', '')]),
              patch('atelier.handlers.costume_components.installed_components', return_value=parts) as resolve):
            rows = meshstudio.skin_meshes('1033501')
        resolve.assert_called_once_with('1033501', lobby=True)
        self.assertEqual([row['game_rel'] for row in rows], [body, *batons])
        self.assertTrue(all(row['auto_equip'] for row in rows[1:]))

    def test_white_suit_equips_both_batons_and_keeps_the_rifle_selectable(self):
        root = 'Characters/1033/1033800/'
        body = root + 'Meshes/SK_1033_1033800'
        rifle = root + 'Weapons/ElectricRifle/Meshes/SK_WP_1033800_ElectricRifle'
        batons = [root + f'Weapons/Stick_{side}/Meshes/SK_WP_1033800_Stick_{side}_Anim' for side in 'LR']
        entries = [(path + '.uasset', '') for path in (body, rifle, *batons)]
        with patch('atelier.paths.skin_entries', return_value=entries):
            self.assertEqual({row['game_rel']: row['auto_equip'] for row in meshstudio.skin_meshes('1033800')[1:]},
                             {rifle: False, **dict.fromkeys(batons, True)})
            entries.pop()
            self.assertTrue(meshstudio.skin_meshes('1033800')[1]['auto_equip'])

    def test_deadpool_costumes_with_stock_weapon_rigs_inherit_both_pistols(self):
        bodies = {skin: f'Characters/1057/{skin}/Meshes/SK_1057_{skin}'
                  for skin in ('1057102', '1057301', '1057800')}
        stock = 'Characters/1057/1057001/Weapons'
        pistols = [f'{stock}/DesertEagle_{side}/Meshes/SK_WP_1057001_DesertEagle_{side}' for side in 'LR']
        sword = f'{stock}/Katana_L/Meshes/SK_WP_1057001_Katana_L'
        entries = {skin: [(body + '.uasset', '')] for skin, body in bodies.items()}
        entries.update({'1057103': [], '1057001': [(p + '.uasset', '') for p in (*pistols, sword)]})
        bodies['1057103'] = bodies['1057102']
        components = [{'game_rel': bodies['1057102'], 'kind': 'body', 'materials': []}]
        with (patch('atelier.paths.skin_entries', side_effect=entries.__getitem__),
              patch('atelier.handlers.costume_components.installed_components', return_value=components)):
            for skin, body in bodies.items():
                with self.subTest(skin=skin):
                    parts = meshstudio.skin_meshes(skin)
                    self.assertEqual([p['game_rel'] for p in parts], [body, *pistols])
                    self.assertTrue(all(p['auto_equip'] for p in parts[1:]))

    def test_elsa_equips_both_guns_at_the_show_actor_sockets(self):
        root = 'Characters/1059/1059001'
        body = f'{root}/Meshes/SK_1059_1059001'
        weapons = {name: f'{root}/Weapons/{name}/Meshes/SK_WP_1059001_{name}'
                   for name in ('BreathGun', 'ElephantGun', 'ShotGun')}
        entries = [(p + '.uasset', '') for p in (body, *weapons.values())]
        with patch('atelier.paths.skin_entries', return_value=entries):
            rows = meshstudio.skin_meshes('1059001')
        self.assertEqual({row['game_rel']: row['attachment'] for row in rows if row.get('auto_equip')}, {
            weapons['ElephantGun']: {'socket': 'weapon_root_l', 'anchor': 'Root'},
            weapons['ShotGun']: {'socket': 'weapon_root_r', 'anchor': 'Root'},
        })
        self.assertFalse(next(row for row in rows if row['name'].endswith('BreathGun'))['auto_equip'])

    def test_ignite_daredevil_defaults_to_the_inherited_short_club_pair(self):
        body = 'Characters/1055/1055104/Meshes/SK_1055_1055104'
        stock = 'Characters/1055/1055001/Weapons'
        nunchaku = [f'{stock}/Nunchaku_{side}/Meshes/SK_WP_1055001_Nunchaku_{side}' for side in 'LR']
        clubs = [f'{stock}/ShortStick_{side}/Meshes/SK_WP_1055001_ShortStick_{side}' for side in 'LR']
        entries = {'1055104': [(body + '.uasset', '')],
                   '1055001': [(p + '.uasset', '') for p in (*nunchaku, *clubs)]}
        with patch('atelier.paths.skin_entries', side_effect=entries.__getitem__):
            parts = meshstudio.skin_meshes('1055104')
            entries['1055001'].pop()
            incomplete = meshstudio.skin_meshes('1055104')
        self.assertEqual([part['game_rel'] for part in parts], [body, *nunchaku, *clubs])
        self.assertEqual([part['game_rel'] for part in parts if part.get('auto_equip')], clubs)
        self.assertEqual([part['game_rel'] for part in incomplete], [body, *nunchaku])
        self.assertFalse(any(part.get('auto_equip') for part in incomplete))

    def test_daredevil_weapon_recolour_uses_the_matching_form_for_the_shared_club(self):
        stock = 'Characters/1055/1055001/Weapons'
        target = 'Characters/1055/1055102'
        materials = [f'{target}/Weapons/Materials/MI_1055102_Weapons_01',
                     f'{target}/Materials/Lobby/MI_1055102_Weapons_01']
        entries = [(path + '.uasset', '') for path in materials]
        cases = [('', None, materials[0]), ('', '0', materials[1]), ('_Lobby', '0', materials[1]),
                 ('_Lobby', None, materials[1])]
        for lobby, shape, replacement in cases:
            with self.subTest(lobby=lobby, shape=shape):
                club = f'{stock}/ShortStick_L{lobby}/Meshes/SK_WP_1055001_ShortStick_L{lobby}'
                original = f'{stock}/Nunchaku_L/Materials/MI_WP_1055001_Nunchaku_L_Weapons_01'
                metal = original[:-2] + '02'
                binding = {'key': 'grip', 'slot_index': 0, 'slot_name': 'Grip', 'game_rel': original}
                untreated = {'key': 'metal', 'slot_index': 1, 'slot_name': 'Metal', 'game_rel': metal}
                actor_parts = [{'game_rel': club, 'materials': [], 'shape': '0'}] if lobby else []
                with (patch('atelier.paths.skin_entries', return_value=entries),
                      patch('atelier.import_server.available', return_value=True),
                      patch.object(meshstudio, 'preview_bindings', return_value=[binding, untreated]),
                      patch('atelier.handlers.costume_components.installed_components', return_value=actor_parts)):
                    grip, other = meshstudio.material_bindings('1055102', [{'game_rel': club, 'slots': [],
                                                                           'lobby_shape': shape}])
                self.assertEqual(grip['game_rel'], replacement)
                self.assertTrue(grip['material_set_override'])
                self.assertEqual(other['game_rel'], metal)

    def test_manually_selected_material_set_keeps_unique_name_match_for_unrelated_mesh(self):
        target = 'Characters/1029/1029100/Materials/MI_1029100_Body'
        original = 'Characters/1029/1029001/Materials/MI_1029001_Body'
        binding = {'key':'body', 'slot_index':0, 'slot_name':'Body', 'game_rel':original, 'mapping_via':'imports'}
        with (patch('atelier.paths.skin_entries', return_value=[(target+'.uasset','')]) as entries,
              patch('atelier.import_server.available', return_value=True),
              patch.object(meshstudio, 'preview_bindings', side_effect=lambda *_: [binding.copy()]),
              patch('atelier.handlers.costume_components.installed_components',
                    return_value=[{'game_rel':self.gr+'_Other','materials':[target]}])):
            result, = meshstudio.material_bindings('1029100', [{'game_rel':self.gr, 'slots':[]}])
            entries.return_value.append((target.replace('/Materials/', '/Materials/Lobby/')+'.uasset', ''))
            ambiguous, = meshstudio.material_bindings('1029100', [{'game_rel':self.gr, 'slots':[]}])
        self.assertEqual(result['game_rel'], target)
        self.assertTrue(result['material_set_override'])
        self.assertEqual(result['mapping_via'], 'imports')
        self.assertEqual(ambiguous['game_rel'], original)
        self.assertEqual(ambiguous['mapping_via'], 'ambiguous')
        self.assertEqual(ambiguous['slot_index'], 0)
        self.assertNotIn('mapping_error', ambiguous)

    def test_shared_weapon_recolour_uses_the_weapon_material_when_lobby_name_collides(self):
        weapon = 'Characters/1033/1033504/Weapons/Stick_L/Meshes/SK_1033504_Stick_L'
        original = 'Characters/1033/1033504/Weapons/Stick_L/Materials/MI_1033504_Weapon_01'
        target = 'Characters/1033/1033506/Weapons/Stick/Materials/MI_1033506_Weapon_01'
        lobby = 'Characters/1033/1033506/Materials/Lobby/MI_1033506_Weapon_01'
        binding = {'key': 'stick', 'slot_index': 0, 'slot_name': 'Weapon', 'game_rel': original, 'mapping_via': 'imports'}
        with (patch('atelier.paths.skin_entries', return_value=[(p + '.uasset', '') for p in (target, lobby)]),
              patch('atelier.import_server.available', return_value=True),
              patch.object(meshstudio, 'preview_bindings', return_value=[binding]),
              patch('atelier.handlers.costume_components.installed_components', return_value=[])):
            result, = meshstudio.material_bindings('1033506', [{'game_rel': weapon, 'slots': []}])
        self.assertEqual(result['game_rel'], target)
        self.assertTrue(result['material_set_override'])

    def test_preview_batches_validated_mesh_sources_before_resolving_slots(self):
        from atelier.handlers import texture
        calls=[]
        meshes=[{'game_rel':self.gr,'slots':[{'key':'body::0','name':'MI_Body'}]},
                {'game_rel':self.gr+'_Other','slots':[{'key':'other::0','name':'MI_Body'}]}]
        def resolve(gr, requested):
            calls.append(('slots',gr))
            return [{'key':requested[0]['key'],'slot_name':'MI_Body','game_rel':self.slots[0]['mi']}]
        with patch.object(texture,'prefetch_exact',side_effect=lambda paths:calls.append(('prefetch',paths))), \
             patch('atelier.paths.skin_entries',return_value=[]), patch.object(meshstudio,'preview_bindings',side_effect=resolve):
            result=list(meshstudio.material_bindings('1029001',meshes))
        self.assertEqual(calls[0],('prefetch',[self.gr,self.gr+'_Other']))
        self.assertEqual(len(result),2)

    def test_preview_rejects_invalid_batch_before_extraction(self):
        from atelier.handlers import texture
        for meshes in ([{'game_rel':'../outside'}], ['invalid'],
                       [{'game_rel':self.gr,'slots':[{'key':'body::0','name':None}]}]):
            with self.subTest(meshes=meshes), patch.object(texture,'prefetch_exact') as extract:
                with self.assertRaises(ValueError):
                    list(meshstudio.material_bindings('1029001',meshes))
                extract.assert_not_called()

    def test_ambiguous_slot_is_never_guessed_from_a_partial_gltf(self):
        slots=[self.slots[0],{**self.slots[0],'index':1}]
        with patch.object(meshstudio,'cooked_slots',return_value=slots):
            out=meshstudio.preview_bindings(self.gr,[{'key':'body::0','name':'MI_Body','material_index':0}])
        self.assertNotIn('slot_index',out[0])
        self.assertEqual(out[0]['game_rel'],self.slots[0]['mi'])
        self.assertEqual(len(out[0]['shared_slots']),2)

    def test_shared_hair_material_resolves_without_guessing_an_outline_section(self):
        material='Characters/1029/1029001/Materials/MI_Hair'
        slots=[{'index':3,'slot':'MI_HairCards','mi':material,'via':'imports'},
               {'index':11,'slot':'MI_Outlines','mi':material,'via':'imports'}]
        with patch.object(meshstudio,'cooked_slots',return_value=slots):
            out=meshstudio.preview_bindings(self.gr,[{'key':'body::3','name':'MI_Hair','material_index':3}])
        self.assertEqual(out[0]['game_rel'],material)
        self.assertNotIn('mapping_error',out[0]);self.assertNotIn('slot_index',out[0])
        self.assertEqual(out[0]['shared_slots'],[{'slot_index':3,'slot_name':'MI_HairCards'},
                                              {'slot_index':11,'slot_name':'MI_Outlines'}])

    def test_same_material_basename_in_different_packages_stays_ambiguous(self):
        slots=[self.slots[0],{**self.slots[0],'index':1,'mi':'Characters/Other/Materials/MI_Body'}]
        with patch.object(meshstudio,'cooked_slots',return_value=slots):
            out=meshstudio.preview_bindings(self.gr,[{'key':'body::0','name':'MI_Body','material_index':0}])
        self.assertIn('mapping_error',out[0]);self.assertNotIn('game_rel',out[0])

    def test_native_duplicate_label_resolves_when_other_slot_emits_its_asset_name(self):
        from atelier import import_server
        slots = [self.slots[0], {**self.slots[0], 'index': 1, 'mi': 'Characters/Test/MI_Cape'},
                 {'index': 2, 'slot': 'MI_Trim', 'mi': 'Characters/Test/MI_Trim', 'via': 'imports'}]
        requested = [{'key': 'cape', 'name': 'MI_Cape', 'material_index': 0},
                     {'key': 'body', 'name': 'MI_Body', 'material_index': 1}]
        with patch.object(import_server, 'mesh_material_layout', return_value=(slots, None)):
            bindings = meshstudio.preview_bindings(self.gr, requested)
            ambiguous = meshstudio.preview_bindings(self.gr, requested[1:])
        self.assertEqual([binding.get('slot_index') for binding in bindings], [1, 0])
        self.assertEqual([binding.get('game_rel') for binding in bindings], [slots[1]['mi'], slots[0]['mi']])
        self.assertIn('mapping_error', ambiguous[0])

    def test_native_duplicate_label_stays_ambiguous_if_a_material_name_is_also_an_alias(self):
        from atelier import import_server
        slots = [{**self.slots[0], 'mi': 'Characters/Test/MI_Kit'},
                 {**self.slots[0], 'index': 1, 'mi': 'Characters/Test/MI_Cape'},
                 {**self.slots[0], 'index': 2, 'slot': 'MI_Kit'}]
        requested = [{'key': n, 'name': n} for n in ('MI_Body', 'MI_Kit', 'MI_Cape')]
        with patch.object(import_server, 'mesh_material_layout', return_value=(slots, None)):
            bindings = meshstudio.preview_bindings(self.gr, requested)
        self.assertIn('mapping_error', bindings[0])

    def test_native_glb_identity_resolves_duplicate_names_without_using_request_order(self):
        from atelier import import_server
        slots = [self.slots[0], {**self.slots[0], 'index': 1, 'mi': 'Characters/Other/Materials/MI_Body'}]
        emitted = [None] * 8
        emitted[7] = {'name': 'MI_Body', 'slot_index': 0}
        emitted[3] = {'name': 'MI_Body', 'slot_index': 1}
        requested = [{'key': 'right', 'name': 'MI_Body', 'material_index': 3, 'cooked_slot_index': 1},
                     {'key': 'left', 'name': 'MI_Body', 'material_index': 7, 'cooked_slot_index': 0}]
        with patch.object(import_server, 'mesh_material_layout', return_value=(slots, emitted)):
            bindings = meshstudio.preview_bindings(self.gr, requested)
        self.assertEqual([binding['slot_index'] for binding in bindings], [1, 0])
        self.assertEqual([binding['game_rel'] for binding in bindings], [slots[1]['mi'], slots[0]['mi']])

    def test_invalid_native_identity_does_not_fall_back_to_an_unrelated_name_match(self):
        from atelier import import_server
        slots = [self.slots[0]]
        emitted = [None] * 7 + [{'name': 'MI_Body', 'slot_index': 0}]
        request = {'key': 'body', 'name': 'MI_Body', 'material_index': 7, 'cooked_slot_index': 1}
        with patch.object(import_server, 'mesh_material_layout', return_value=(slots, emitted)):
            invalid = meshstudio.preview_bindings(self.gr, [request])[0]
            legacy = meshstudio.preview_bindings(self.gr, [{k: v for k, v in request.items() if k != 'cooked_slot_index'}])[0]
        self.assertIn('mapping_error', invalid)
        self.assertNotIn('game_rel', invalid)
        self.assertEqual(legacy['game_rel'], slots[0]['mi'])

    def test_certified_empty_native_slot_does_not_bind_by_name(self):
        from atelier import import_server
        empty = {'index': 1, 'slot': 'MI_Body', 'mi': None, 'via': 'empty'}
        emitted = [None] * 3 + [{'name': 'MI_Body', 'slot_index': 1}]
        request = {'key': 'empty', 'name': 'MI_Body', 'material_index': 3, 'cooked_slot_index': 1}
        with patch.object(import_server, 'mesh_material_layout', return_value=([self.slots[0], empty], emitted)):
            result = meshstudio.preview_bindings(self.gr, [request])[0]
        self.assertEqual(result['slot_index'], 1)
        self.assertIsNone(result['game_rel'])
        self.assertEqual(result['mapping_via'], 'empty')

    def test_native_no_slot_marker_requires_a_matching_empty_sidecar_entry(self):
        from atelier import import_server
        req = {'key': 'empty', 'name': 'MI_Body', 'material_index': 0, 'cooked_slot_index': -1}
        with patch.object(import_server, 'mesh_material_layout', return_value=(self.slots, [None])):
            empty = meshstudio.preview_bindings(self.gr, [req])[0]
        self.assertIsNone(empty['game_rel'])
        self.assertNotIn('slot_index', empty)
        self.assertEqual(empty['mapping_via'], 'empty')
        with patch.object(import_server, 'mesh_material_layout', return_value=(self.slots, None)):
            legacy = meshstudio.preview_bindings(self.gr, [req])[0]
        self.assertIn('mapping_error', legacy)

    def test_complete_ordered_duplicate_slots_keep_individual_visibility_targets(self):
        slots=[self.slots[0],{**self.slots[0],'index':1}]
        requested=[{'key':f'body::{i}','name':'MI_Body','material_index':i} for i in range(2)]
        with patch.object(meshstudio,'cooked_slots',return_value=slots):
            out=meshstudio.preview_bindings(self.gr,requested)
        self.assertEqual([row['slot_index'] for row in out],[0,1])

    def test_texture_aliases_are_canonical_and_masks_are_not_albedo(self):
        for name in ('DiffuseMap','Base Color Map','albedo','DiffuseTex'):
            self.assertEqual(meshmat.texture_role(name),'basecolor')
        self.assertEqual(meshmat.texture_role('OpacityMask'),'opacity')
        self.assertEqual(meshmat.texture_role('DyeingTexture'),'dye')

    def test_unnamed_diffuse_and_normal_maps_follow_the_game_texture_suffix(self):
        snapshots={
            'MI_Gem':{'textures':{'DiffuseTex':'Textures/T_Gem_D','Normal':'Textures/T_Gem_N','Roughness':'Textures/T_Gem_ORM'}},
            'MI_Stone':{'textures':{'BaseColorMap_b':'Textures/T_Stone_D','NormalMap_b':'Textures/T_Stone_N',
                                    'CombinedMask_b':'Textures/T_Stone_MRO'}},
            'MI_Cloak':{'textures':{'BaseColor':'Textures/T_Cloak_D','BackBaseColor':'Textures/T_CloakBack_D',
                                    'BaseNormal':'Textures/T_Cloak_N','Blend_Normal':'Textures/T_Detail_N'}}}
        slots=[{'slot':name,'mi':name} for name in snapshots]
        with patch.object(meshmat,'material_snapshot',side_effect=snapshots.get),patch.object(meshmat.jobs,'progress'):
            meshmat.resolve_mesh_textures(slots)
        roles={row['mi']:{mp['param']:mp['role'] for mp in row['maps']} for row in slots}
        self.assertEqual(roles['MI_Gem'],{'DiffuseTex':'basecolor','Normal':'normal','Roughness':None})
        self.assertEqual(roles['MI_Stone'],{'BaseColorMap_b':'basecolor','NormalMap_b':'normal','CombinedMask_b':None})
        # A role the material already has is never taken over; one unnamed map fills a missing role.
        self.assertEqual(roles['MI_Cloak'],{'BaseColor':'basecolor','BackBaseColor':None,'BaseNormal':'normal','Blend_Normal':None})

    def test_translucent_surface_preserves_opacity_sidedness_and_parent(self):
        doc={'Exports':[{'Data':[{'Name':'Parent','Value':-1},
            {'Name':'BasePropertyOverrides','Value':[{'Name':'BlendMode','Value':'BLEND_TranslucentGreyTransmittance'},
              {'Name':'TwoSided','Value':True},{'Name':'OpacityMaskClipValue','Value':'+0'}]}]}],
             'Imports':[{'ObjectName':'M_Common_Translucent'}]}
        with patch.object(material,'_mat_params',return_value=([],[{'name':'OpacityMultiplier','value':.8}])):
            surface=material._mat_surface(doc)
        self.assertEqual(surface['opacity'],.8);self.assertTrue(surface['two_sided'])
        self.assertEqual(surface['mask_clip'],0);self.assertIn('Translucent',surface['blend_mode'])

    def toggle(self, hidden):
        with patch.object(meshstudio,'cooked_slots',return_value=self.slots), patch.object(meshstudio,'complete_mesh_source',return_value='fixture'):
            return meshvisibility.set_hidden(self.gr,0,'MI_Body',hidden)

    def test_visibility_persists_and_is_an_ordinary_reversible_project_asset(self):
        self.toggle(True);self.toggle(True)
        self.assertEqual(len(meshvisibility.hidden_sections(self.gr)),1)
        rows=browse.all_imported();self.assertEqual(len(rows),1);self.assertEqual(rows[0]['file_type'],'mesh')
        self.assertTrue(meshreplace.is_original(self.gr))
        root=config.get_import_root();removed=project_trash.remove(root,[self.gr])
        self.assertEqual(meshvisibility.hidden_sections(self.gr),[])
        project_trash.restore(root,removed['entry'])
        self.assertEqual(len(meshvisibility.hidden_sections(self.gr)),1)
        self.toggle(False)
        self.assertNotIn('hidden_sections',project_meta.get_asset_opts(root,self.gr))
        self.assertEqual(browse.all_imported(),[])

    def test_unhide_preserves_an_existing_mesh_edit_entry_and_other_options(self):
        meshreplace.add(self.gr)
        project_meta.set_asset_opts(config.get_import_root(),self.gr,{'test_option':True})
        self.toggle(True);self.toggle(False)
        self.assertEqual(len(browse.all_imported()),1)
        self.assertTrue(project_meta.get_asset_opts(config.get_import_root(),self.gr)['test_option'])

    def test_changed_slot_or_missing_bulk_cannot_be_saved_as_export_ready(self):
        with patch.object(meshstudio,'cooked_slots',return_value=self.slots):
            with self.assertRaises(ValueError):meshvisibility.set_hidden(self.gr,0,'MI_Old',False)
        with patch.object(meshstudio,'complete_mesh_source',side_effect=ValueError('missing streamed LODs')):
            with self.assertRaises(ValueError):meshvisibility.set_hidden(self.gr,0,'MI_Body',True)
        self.assertEqual(browse.all_imported(),[])

    def test_stage_hides_every_matching_section_in_every_lod_and_keeps_other_bytes(self):
        source=self.root/'original/SK_Body';fixture(source)
        before={ext:Path(str(source)+ext).read_bytes() for ext in ('.uasset','.uexp','.ubulk')}
        self.toggle(True)
        stage=self.root/'export'
        with patch.object(meshedit,'_resolve_base',return_value=str(source)), \
             patch('atelier.paths.pak_game_path',return_value='Marvel/Content/Marvel/'+self.gr), \
             patch.object(mesh,'Mesh',BufferMesh),patch('atelier.handlers.texture.find_extracted',return_value=str(source)):
            info=meshedit.stage_mesh(self.gr,str(stage))
        self.assertEqual(info['visibility'],[{'lod':i,'sections':2} for i in range(3)])
        result=BufferMesh(info['uasset'][:-7])
        for lod in result.lods:
            data=result._blob(lod)
            indices=struct.unpack_from('<9H',data,lod['idx_off'])
            self.assertEqual(indices,(0,0,0,3,3,3,6,7,8))
            self.assertEqual(bytes(data[lod['idx_off']+18:lod['idx_off']+64]),before['.uexp'][18:64])
        self.assertEqual(bytes(result.uasset),before['.uasset'])
        for ext,data in before.items():self.assertEqual(Path(str(source)+ext).read_bytes(),data)
        # Unhide and restage from pristine input, proving no accumulated destructive edit.
        self.toggle(False);meshreplace.add(self.gr)
        with patch.object(meshedit,'_resolve_base',return_value=str(source)), \
             patch('atelier.paths.pak_game_path',return_value='Marvel/Content/Marvel/'+self.gr):
            restored=meshedit.stage_mesh(self.gr,str(self.root/'restored'))
        for ext,data in before.items():self.assertEqual(Path(restored['uasset'][:-7]+ext).read_bytes(),data)

    def test_numbered_slot_hides_by_its_full_name_and_exports_only_that_slot(self):
        # Spider-Man's lobby mesh spells slot 6 MI_1036803_Equip_03_1: slot 2's name with
        # FName number 2. The viewport sends that full name, but Atelier's own slot list
        # dropped the number, so hiding the part failed with "The model slots changed".
        numbered = [{'slot_name': 'MI_Body', 'slot_name_number': 0}, {'slot_name': 'MI_Body', 'slot_name_number': 2}]
        source = self.root/'original/SK_Body'; fixture(source, numbered)
        mi = 'Characters/1029/1029001/Materials/MI_Body'
        extras = {'materials': [{'pkg_idx': -1, 'slot_name_idx': 0, 'slot_name_number': number, 'imported_slot_name_idx': 0}
                                for number in (0, 2)]}
        resolved = lambda game_rel, model, base: [{'slot': m['slot_name'], 'mi': mi, 'via': 'imports'} for m in model.materials]
        with patch('atelier.handlers.texture.ensure_work_base', return_value=str(source)), \
             patch.object(mesh, 'skeletal_name_table', return_value=(0, ['MI_Body'])), \
             patch('atelier.handlers.meshsurvey.find_extras', return_value=extras), \
             patch.object(meshmat, 'resolve_mesh_materials', side_effect=resolved), \
             patch.object(meshstudio, 'complete_mesh_source', return_value='fixture'):
            self.assertEqual([s['slot'] for s in meshstudio.cooked_slots(self.gr)], ['MI_Body', 'MI_Body_1'])
            meshvisibility.set_hidden(self.gr, 1, 'MI_Body_1', True)
        self.assertEqual(meshvisibility.hidden_sections(self.gr), [{'slot_index': 1, 'slot_name': 'MI_Body_1', 'material': mi}])

        def staged(name, sections=None):
            target = self.root/name/'SK_Body'; fixture(target, numbered)
            with patch.object(mesh, 'Mesh', side_effect=BufferMesh), \
                 patch('atelier.handlers.texture.find_extracted', return_value=str(source)):
                meshvisibility.apply_to_staged(self.gr, str(target)+'.uasset', sections)
            return [struct.unpack_from('<9H', model._blob(lod), lod['idx_off']) for model in [BufferMesh(str(target))] for lod in model.lods]
        self.assertEqual(staged('stage'), [(0, 1, 2, 3, 4, 5, 6, 6, 6)]*3)
        # Saved before Atelier read FName numbers: the bare name, at the same index.
        self.assertEqual(staged('older', [{'slot_index': 1, 'slot_name': 'MI_Body'}]), [(0, 1, 2, 3, 4, 5, 6, 6, 6)]*3)
        with self.assertRaisesRegex(ValueError, 'do not match'):
            staged('other', [{'slot_index': 1, 'slot_name': 'MI_Hair'}])
        self.assertFalse(meshvisibility.is_saved({'slot_index': 2, 'slot_name': 'MI_Body'}, 2, 'MI_Body_03'))

        # Blender gets the same section at Alpha 0.
        rows = [{'slot': 'MI_Body', 'mi': mi, 'via': 'imports', 'maps': [], 'parameters': {}} for _ in numbered]
        with patch.object(meshmat, 'resolve_mesh_materials', return_value=rows), \
             patch.object(meshmat, 'resolve_mesh_textures', side_effect=lambda value: value), \
             patch.object(meshmat, 'extract_textures_to_project', return_value={}), \
             patch('atelier.handlers.meshtextures.source_maps', return_value=[]):
            manifest = meshmat.build_manifest(self.gr, BufferMesh(str(source)))
        self.assertEqual({name: slot['hidden'] for name, slot in manifest['slots'].items()},
                         {'MI_Body': False, 'MI_Body__slot_1': True})

    def test_stage_rejects_partial_lods_without_mutating_files(self):
        source=self.root/'original/SK_Body';fixture(source)
        before=Path(str(source)+'.uexp').read_bytes()
        class Missing(BufferMesh):
            def __init__(self,base):
                super().__init__(base);self._layout.append({'blob':'missing'})
        with patch.object(mesh,'Mesh',Missing),patch('atelier.handlers.texture.find_extracted',return_value='other'):
            with self.assertRaisesRegex(ValueError,'every cooked LOD'):
                meshvisibility.apply_to_staged(self.gr,str(source)+'.uasset',[{'slot_index':0,'slot_name':'MI_Body'}])
        self.assertEqual(Path(str(source)+'.uexp').read_bytes(),before)

    def test_legacy_helper_handles_multiple_sections_for_the_same_slot(self):
        base=self.root/'fixture/SK_Body';fixture(base);model=BufferMesh(str(base))
        self.assertEqual(mesh.set_material_triangles(model,0,0),[0]*6)


if __name__=='__main__':
    unittest.main()
