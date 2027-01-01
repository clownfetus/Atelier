# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import json
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from atelier import config, jobs, project_meta
from atelier.asset_records import Asset, Snapshot
from atelier.handlers import costume_components as costumes, meshstudio


BASE = 'Characters/1046/1046001'
JADE = 'Characters/1046/1046100'
BODY = BASE + '/Meshes/SK_1046_1046001'
STAFF = BASE + '/Weapons/Wand/Meshes/SK_WP_Wand'


def soft(path):
    return {'AssetPath': {'PackageName': '/Game/Marvel/' + path if path else 'None'}}


def field(name, value):
    return {'Name': name, 'Value': value}


def actor_document(actor, parent=None, mesh=None, materials=None, lobby=False):
    name = actor.split('/')[-1] + '_C'
    body = 'Mesh1' if lobby else 'Mesh'
    component_class = 'SkeletalMeshComponent' if lobby else 'MarvelSkeletalMeshComponent'
    imports = [{'ObjectName': component_class}]
    if parent:
        imports += [{'ObjectName': parent.split('/')[-1] + '_C', 'ClassName': 'BlueprintGeneratedClass',
                     'OuterIndex': -3}, {'ObjectName': '/Game/Marvel/' + parent},
                    {'ObjectName': body, 'OuterIndex': -3}]
    data = [field('SkeletalMeshAsset_SoftPtr', soft(mesh))] if mesh is not None else []
    if materials is not None:
        data.append(field('Materials_SoftPtr', [field(str(i), soft(path)) for i, path in enumerate(materials)]))
    return {'Imports': imports, 'Exports': [
        {'ObjectName': 'Default__' + name, 'ClassIndex': 2, 'Data': [field(body, 3)]},
        {'ObjectName': name, 'SuperStruct': -2 if parent else 0},
        {'ObjectName': body, 'ClassIndex': -1, 'OuterIndex': 1, 'TemplateIndex': -4 if parent else 0,
         'Data': data}]}


class CostumeComponentTests(unittest.TestCase):
    def test_gameplay_actor_comes_from_each_sculpt_not_the_shared_base_skin_id(self):
        first, second = JADE + '/FirstActor', JADE + '/SecondActor'
        spec = {'Value': [field('SkinItemID', '1046100'), field('BaseSkinId', 1), field('SculptSpecs', [
            {'Value': [field('ChildActor', soft(first))]}, {'Value': [field('ChildActor', soft(second))]}])]}
        table = {'Exports': [{'Table': {'Data': [{'Value': [field('SkinSpecs', [spec])]}]}}]}
        self.assertEqual(costumes.gameplay_actors(table)['1046100'], [
            {'actor': first, 'shape': '0'}, {'actor': second, 'shape': '1'}])

    def test_gameplay_actor_recognises_prefixed_colour_ids_without_using_the_base_skin(self):
        first, second = JADE + '/FirstActor', JADE + '/SecondActor'
        spec = {'Value': [field('SkinItemID', 'ps1046100'), field('BaseSkinId', 1), field('SculptSpecs', [
            {'Value': [field('ChildActor', soft(first))]}, {'Value': [field('ChildActor', soft(second))]}])]}
        table = {'Exports': [{'Table': {'Data': [{'Value': [field('SkinSpecs', [spec])]}]}}]}
        self.assertEqual(costumes.gameplay_actors(table)['1046100'], [
            {'actor': first, 'shape': '0'}, {'actor': second, 'shape': '1'}])

    def test_aurora_twilight_borrows_lobby_only_from_the_same_installed_gameplay_actor(self):
        root = 'Characters/1068/1068005'
        child = root + '/1068005_ChildBP'
        show = root + '/1068005_ShowBP'
        body = root + '/Meshes/SK_1068_1068005_Lobby'
        mounts = {path.casefold(): (path, 'fixture', 'Marvel/Content/Marvel/') for path in (
            costumes._GAMEPLAY_TABLE, costumes.gallery_scene._SKIN_TABLE,
            child + '.uasset', show + '.uasset', body + '.uasset')}
        for alias_child in (child, child.replace('1068005', '1068003')):
            with self.subTest(alias_child=alias_child), TemporaryDirectory() as directory:
                cache = Path(directory)
                costumes.gallery_scene._cached(cache, 'costume-components-v3:lobby:1068003', lambda: [])
                gameplay = {'1068003': [{'actor': alias_child, 'shape': '0'}],
                            '1068005': [{'actor': child, 'shape': '0'}]}
                with (patch('atelier.index.index_lookup', return_value=mounts),
                      patch.object(costumes.gallery_scene, '_cache_root', return_value=cache),
                      patch.object(costumes.gallery_scene, 'installed_skin_index',
                                   return_value={'1068005:0': {'actor': show}}),
                      patch.object(costumes, '_installed_gameplay_actors', return_value=gameplay),
                      patch.object(costumes, '_costume_document',
                                   return_value=actor_document(show, mesh=body, lobby=True, materials=[BODY]))):
                    rows = costumes.installed_components('1068003', lobby=True)
                    expected = costumes.installed_components('1068005', lobby=True)
                    self.assertEqual(expected, [{'game_rel': body, 'kind': 'body', 'materials': [BODY],
                                                'shape': '0', 'actor': show}])
                    self.assertEqual(rows, expected if alias_child == child else [])

    def test_gameplay_and_lobby_retain_own_mesh_and_ordered_overrides(self):
        for lobby in (False, True):
            with self.subTest(lobby=lobby):
                suffix = '_ShowBP' if lobby else '_ChildBP'
                root, child = BASE + '/1046001' + suffix, JADE + '/1046100' + suffix
                mesh = BODY + ('_Lobby' if lobby else '')
                materials = [JADE + '/Materials/MI_Typo_Boby', None, BASE + '/Materials/MI_Eyes']
                docs = {root: actor_document(root, mesh=mesh, lobby=lobby),
                        child: actor_document(child, root, materials=materials, lobby=lobby)}

                def read(path):
                    return costumes.actor_record(docs[path], path, lobby)

                rows = costumes._effective_components(child, read, lambda path: path, '1046')
                self.assertEqual(rows, [{'game_rel': mesh, 'kind': 'body', 'materials': materials}])
                docs[child]['Exports'][2]['TemplateIndex'] = 0
                self.assertFalse(costumes._effective_components(child, read, lambda path: path, '1046'))

    def test_cycle_and_missing_mesh_are_not_candidates(self):
        actor = JADE + '/Child'
        cyclic = {'parent': actor, 'components': {'Mesh': {'kind': 'body', 'mesh': BODY}}}
        self.assertEqual(costumes._effective_components(actor, lambda _: cyclic, lambda path: path, '1046'), [])
        cyclic['parent'] = None
        self.assertEqual(costumes._effective_components(actor, lambda _: cyclic, lambda _: None, '1046'), [])

    def test_magneto_gameplay_ring_inherits_its_mesh_and_takes_the_costume_material(self):
        base = 'Characters/1037/1037001'
        colour = 'Characters/1037/1037005'
        root, child = base + '/1037001_ChildBP', colour + '/1037005_ChildBP'
        body = base + '/Meshes/SK_1037_1037001'
        ring = base + '/Weapons/Ring/Meshes/SK_WP_1037001_Ring'
        paint = colour + '/Weapons/Ring/Materials/MI_1037005_Ring_Weapon'
        docs = {root: actor_document(root, mesh=body), child: actor_document(child, root)}
        docs[root]['Exports'][0]['Data'].append(field('RingMesh', 4))
        docs[root]['Exports'].append({'ObjectName': 'RingMesh', 'ClassIndex': -1, 'OuterIndex': 1,
                                      'Data': [field('AttachParent', 3), field('SkeletalMeshAsset_SoftPtr', soft(ring))]})
        docs[child]['Exports'][0]['Data'].append(field('RingMesh', 4))
        docs[child]['Imports'].append({'ObjectName': 'RingMesh', 'OuterIndex': -3})
        docs[child]['Exports'].append({'ObjectName': 'RingMesh', 'ClassIndex': -1, 'OuterIndex': 1,
                                       'TemplateIndex': -5, 'Data': [field('AttachParent', 3),
                                       field('Materials_SoftPtr', [field('0', soft(paint))])]})

        def resolve(actor):
            return costumes.actor_record(docs[actor], actor)

        rows = costumes._effective_components(child, resolve, lambda path: path, '1037')
        self.assertIn({'kind': 'weapon', 'game_rel': ring, 'materials': [paint]}, rows)
        docs[root]['Exports'][3]['Data'][0] = field('AttachParent', 2)
        self.assertNotIn('RingMesh', resolve(root)['components'])
        self.assertFalse(any(row['kind'] == 'weapon' for row in
                             costumes._effective_components(child, resolve, lambda path: path, '1037')))

    def test_doomsday_ring_uses_a_singular_costume_weapon_directory(self):
        root = 'Characters/1037/1037003'
        actor = root + '/1037003_ChildBP'
        ring = root + '/Weapon/Ring/Meshes/SK_WP_1037003_Ring'
        doc = actor_document(actor, mesh=root + '/Meshes/SK_1037_1037003')
        doc['Exports'][0]['Data'].append(field('RingMesh', 4))
        doc['Exports'].append({'ObjectName': 'RingMesh', 'ClassIndex': -1, 'OuterIndex': 1,
                               'Data': [field('AttachParent', 3), field('SkeletalMeshAsset_SoftPtr', soft(ring))]})
        def weapons():
            rows = costumes._effective_components(actor, lambda a: costumes.actor_record(doc, a), lambda p: p, '1037')
            return [row['game_rel'] for row in rows if row['kind'] == 'weapon']
        self.assertEqual(weapons(), [ring])
        for folder in ('/VFX/Weapon/', '/Mesh/', '/Events/Weapon/'):
            doc['Exports'][3]['Data'][1] = field('SkeletalMeshAsset_SoftPtr', soft(ring.replace('/Weapon/', folder)))
            self.assertEqual(weapons(), [])

    def test_doomsday_equips_the_declared_halo_and_leaves_the_sword_selectable(self):
        from atelier.handlers import lobby_forms

        root = 'Characters/1037/1037003'
        body = root + '/Meshes/SK_1037_1037003'
        ring = root + '/Weapon/Ring/Meshes/SK_WP_1037003_Ring'
        lobby_ring = 'Characters/1037/1037001/Weapons/Ring/Meshes/SK_WP_1037001_Ring_Lobby'
        sword = root + '/Weapon/Sword/Meshes/SK_WP_1037003_Sword'
        parts = [{'kind': 'body', 'shape': '0', 'game_rel': body},
                 {'kind': 'weapon', 'shape': '0', 'game_rel': ring}]
        with (patch('atelier.paths.skin_entries', return_value=[(x + '.uasset', '') for x in (body, ring, sword)]),
              patch.object(costumes, 'installed_components', return_value=parts)):
            rows = meshstudio.skin_meshes('1037003')
            self.assertEqual([r['game_rel'] for r in rows if r.get('auto_equip')], [ring])
            self.assertIn(sword, [r['game_rel'] for r in rows])
            parts[0]['game_rel'] = body + '_Lobby'
            parts[1]['game_rel'] = lobby_ring
            form, = lobby_forms.installed_forms('1037003')
            self.assertEqual([r['game_rel'] for r in form['meshes']], [body + '_Lobby', lobby_ring])
            for gear in (rows[-1], form['meshes'][-1]):
                self.assertEqual(gear['attachment'], {'socket': 'WP_Ring', 'anchor': 'Magneto_Ring_root'})

    def test_galacta_shield_uses_the_costume_paint_on_the_inherited_mesh(self):
        base, skin = 'Characters/1022/1022001', 'Characters/1022/1022102'
        root, child = base + '/1022001_ChildBP', skin + '/1022102_ChildBP'
        body = base + '/Meshes/SK_1022_1022001'
        shield = base + '/Weapons/Shield/Meshes/WP_1022001_Shield'
        paint = skin + '/Materials/MI_1022102_VibraniumShield_Weapon'
        docs = {root: actor_document(root, mesh=body), child: actor_document(child, root)}
        for record in docs.values():
            record['Exports'][0]['Data'].append(field('Shield', 4))
        docs[root]['Exports'].append({'ObjectName':'Shield', 'ClassIndex':-1, 'OuterIndex':1,
            'Data':[field('AttachParent', 3), field('SkeletalMeshAsset_SoftPtr', soft(shield))]})
        docs[child]['Imports'].append({'ObjectName':'Shield', 'OuterIndex':-3})
        docs[child]['Exports'].append({'ObjectName':'Shield', 'ClassIndex':-1, 'OuterIndex':1, 'TemplateIndex':-5,
            'Data':[field('AttachParent', 3), field('Materials_SoftPtr', [field('0', soft(paint))])]})
        def resolve():
            return costumes._effective_components(child, lambda actor: costumes.actor_record(docs[actor], actor),
                                                   lambda path: path, '1022')
        self.assertIn({'kind':'weapon', 'game_rel':shield, 'materials':[paint]}, resolve())
        docs[root]['Exports'][3]['Data'][0] = field('AttachParent', 2)
        self.assertFalse(any(r['kind'] == 'weapon' for r in resolve()))

    def test_a_scaled_replacement_shield_supersedes_the_parent_mesh(self):
        base, skin = 'Characters/1022/1022001', 'Characters/1022/1022002'
        root, child = base + '/1022001_ChildBP', skin + '/1022002_ChildBP'
        stock = base + '/Weapons/Shield/Meshes/WP_1022001_Shield'
        replacement = skin + '/Weapons/Weapons/Shield/Meshes/SK_WP_1022002_Shield'
        docs = {root: actor_document(root, mesh=base + '/Meshes/SK_1022_1022001'),
                child: actor_document(child, root)}
        for actor, mesh in ((root, stock), (child, replacement)):
            record = docs[actor]
            record['Exports'][0]['Data'].append(field('Shield', 4))
            props = [field('AttachParent', 3), field('SkeletalMeshAsset_SoftPtr', soft(mesh))]
            if actor == child:
                props.append(field('RelativeScale3D', [{'Value': {'X': 1.1, 'Y': 1.1, 'Z': 1.1}}]))
            record['Exports'].append({'ObjectName':'Shield', 'ClassIndex':-1, 'OuterIndex':1, 'Data':props})
        rows = costumes._effective_components(child, lambda actor: costumes.actor_record(docs[actor], actor),
                                              lambda path: path, '1022')
        self.assertEqual([r['game_rel'] for r in rows if r['kind'] == 'weapon'], [replacement])

    def test_captain_america_stock_shield_only_follows_a_declared_visible_component(self):
        from atelier.handlers import lobby_forms
        base = 'Characters/1022/1022001'
        body = base + '/Meshes/SK_1022_1022001'
        shield = base + '/Weapons/Shield/Meshes/WP_1022001_Shield'
        gear = {'kind':'weapon', 'shape':'0', 'game_rel':shield}
        def parts(skin, lobby=False):
            return [{'kind':'body', 'game_rel':body + ('_Lobby' if lobby else ''), 'shape':'0'}, gear]
        fallback = [{'shape':'0', 'meshes':[{'kind':'body', 'game_rel':body + '_Lobby'}]}]
        with patch.object(costumes, 'installed_components', side_effect=parts), \
                patch('atelier.paths.skin_entries', return_value=[]), \
                patch.object(lobby_forms.gallery_scene, '_cached', return_value=fallback):
            for rows in [meshstudio.skin_meshes('1022102'), lobby_forms.installed_forms('1022102')[0]['meshes']]:
                self.assertEqual([r['game_rel'] for r in rows[1:]], [shield])
                self.assertTrue(rows[1]['auto_equip'])
                self.assertEqual(rows[1]['attachment'], {'socket':'wp_con_l_pos', 'anchor':'Shield_Root'})
            gear['game_rel'] = shield.replace('/Shield/', '/Effects/')
            self.assertEqual(len(meshstudio.skin_meshes('1022102')), 1)
            self.assertEqual(len(lobby_forms.installed_forms('1022102')[0]['meshes']), 1)
            gear['game_rel'] = shield
            gear['shape'] = '1'
            self.assertEqual(len(meshstudio.skin_meshes('1022102')), 1)
            self.assertEqual(len(lobby_forms.installed_forms('1022102')[0]['meshes']), 1)

    def test_own_body_wins_without_decoding_costume_actors(self):
        with patch('atelier.paths.skin_entries', return_value=[(BODY + '.uasset', '')]), \
                patch.object(costumes, 'installed_components') as lookup:
            self.assertEqual(meshstudio.skin_meshes('1046001')[0]['game_rel'], BODY)
            lookup.assert_not_called()

    def test_sublime_sovereign_uses_the_installed_thrice_cursed_king_body(self):
        stock = 'Characters/1026/1026001/Meshes/SK_1026_1026001'
        king = 'Characters/1026/1026301/Meshes/SK_1026_1026301'
        king_package = king + '.uasset'
        parts = [{'kind': 'body', 'game_rel': stock, 'shape': '0'}]
        with (patch('atelier.paths.skin_entries', return_value=[]),
              patch.object(costumes, 'installed_components', return_value=parts) as components,
              patch('atelier.index.index_lookup') as index):
            index.return_value = {king_package.casefold(): (king_package, 'fixture', 'Marvel/Content/Marvel/')}
            self.assertEqual([row['game_rel'] for row in meshstudio.skin_meshes('1026005')], [king])
            components.return_value = [{'kind': 'body', 'game_rel': king + '_Alternative', 'shape': '0'}]
            self.assertEqual([row['game_rel'] for row in meshstudio.skin_meshes('1026005')], [king + '_Alternative'])
            components.return_value = parts
            index.return_value = {}
            self.assertEqual([row['game_rel'] for row in meshstudio.skin_meshes('1026005')], [stock])

    def test_shared_body_preserves_own_weapon_or_discovers_single_sources_allowed_equipment(self):
        own_staff = JADE + '/Weapons/Wand/Meshes/SK_WP_1046100_Wand'
        for target_entries, weapon in (([(own_staff + '.uasset', '')], own_staff), ([], STAFF)):
            with self.subTest(weapon=weapon), patch.object(costumes, 'installed_components', return_value=[
                    {'kind': 'body', 'game_rel': BODY}]), patch('atelier.paths.skin_entries',
                    side_effect=lambda sid: target_entries if sid == '1046100' else [(STAFF + '.uasset', '')]):
                rows = meshstudio.skin_meshes('1046100')
                self.assertEqual([row['game_rel'] for row in rows], [BODY, weapon])
                self.assertTrue(rows[1]['auto_equip'])

    def test_devil_dinosaur_cannons_are_optional_on_stock_and_shared_bodies(self):
        base = 'Characters/1062/1062001'
        body = base + '/Meshes/SK_1062_1062001'
        cannons = [f'{base}/Weapons/Gun_{side}/Meshes/SK_WP_1062001_Gun_{side}' for side in ('L', 'R')]
        with patch.object(costumes, 'installed_components', return_value=[{'kind': 'body', 'game_rel': body}]), \
                patch('atelier.paths.skin_entries', side_effect=lambda sid: [
                    (path + '.uasset', '') for path in (body, *cannons)] if sid == '1062001' else []):
            for skin in ('1062001', '1062100'):
                with self.subTest(skin=skin):
                    weapons = [row for row in meshstudio.skin_meshes(skin) if row['kind'] == 'weapon']
                    self.assertEqual([row['game_rel'] for row in weapons], cannons)
                    self.assertFalse(any(row['auto_equip'] for row in weapons))

    def test_iron_samurai_mvp_polearm_remains_available_as_an_optional_prop(self):
        costume = 'Characters/1034/1034505'
        body = costume + '/Meshes/SK_1034_1034505'
        polearm = costume + '/Weapons/Weapon/Meshes/SK_WP_1034505_Weapon'
        with patch('atelier.paths.skin_entries', return_value=[(path + '.uasset', '') for path in (body, polearm)]):
            weapons = [row for row in meshstudio.skin_meshes('1034505') if row['kind'] == 'weapon']
        self.assertEqual([row['game_rel'] for row in weapons], [polearm])
        self.assertFalse(weapons[0]['auto_equip'])

    def test_adam_selects_the_costume_staff_or_inherits_the_stock_wand(self):
        blood = 'Characters/1046/1046301/Weapons/Wand/Meshes/SK_WP_AdamWarlock_1046301'
        for skin, local, expected in (('1046301', [blood], blood), ('1046002', [], STAFF)):
            with self.subTest(skin=skin), patch('atelier.paths.skin_entries', side_effect=lambda sid: [
                    (path + '.uasset', '') for path in ([STAFF] if sid == '1046001' else [
                        f'Characters/1046/{skin}/Meshes/SK_Adam',
                        f'Characters/1046/{skin}/Weapons/Mvp/Meshes/SK_WP_Distraction',
                        *local])]):
                weapons = [row for row in meshstudio.skin_meshes(skin) if row['kind'] == 'weapon']
                self.assertEqual([row['game_rel'] for row in weapons], [expected])
                self.assertTrue(weapons[0]['auto_equip'])

    def test_distinct_source_forms_dont_borrow_unqualified_equipment(self):
        form = 'Characters/1046/1046300/Meshes/SK_Other'
        with patch('atelier.paths.skin_entries', return_value=[]) as entries, patch.object(
                costumes, 'installed_components', return_value=[{'kind': 'body', 'game_rel': path}
                    for path in (BODY, form, BODY)]):
            self.assertEqual([row['game_rel'] for row in meshstudio.skin_meshes('1046100')], [BODY, form])
            entries.assert_called_once_with('1046100')

    def test_cancelled_shared_body_lookup_propagates(self):
        with patch('atelier.paths.skin_entries', return_value=[]), \
                patch.object(costumes, 'installed_components', side_effect=jobs.Cancelled()), \
                self.assertRaises(jobs.Cancelled):
            meshstudio.skin_meshes('1046100')

    def test_failed_authored_read_is_distinct_from_a_costume_with_no_mesh(self):
        with patch('atelier.paths.skin_entries', return_value=[]), patch.object(
                costumes, 'installed_components', side_effect=RuntimeError('decode failed')), \
                self.assertRaisesRegex(RuntimeError, 'decode failed'):
            meshstudio.skin_meshes('1046100')

    def test_one_character_batch_serves_a_requested_child_and_its_parent(self):
        child = JADE + '/1046100_ChildBP.uasset'
        parent = BASE + '/1046001_ChildBP.uasset'
        paths = [(p, 'characters', 'Marvel/Content/Marvel/') for p in (child, parent)]

        def extract(selected, stage):
            for path in selected:
                package = stage / 'Marvel/Content/Marvel' / path
                package.parent.mkdir(parents=True, exist_ok=True)
                package.write_text(path)

        with TemporaryDirectory() as directory, patch('atelier.index.prefix_entries', return_value=paths), \
                patch.object(costumes.gallery_scene, '_extract_packages', side_effect=extract) as unpack, \
                patch.object(costumes.gallery_scene, '_decode_package',
                             side_effect=lambda package, _: package.read_text()) as decode:
            root = Path(directory)
            self.assertEqual(costumes._costume_document(root, '1046100', child), child)
            self.assertEqual(costumes._costume_document(root, '1046100', parent), parent)
            unpack.assert_called_once()
            self.assertEqual(decode.call_count, 2)

    def test_unreadable_cached_actor_retries_from_the_installed_package(self):
        path = JADE + '/1046100_ChildBP.uasset'
        with TemporaryDirectory() as directory, patch('atelier.index.prefix_entries', return_value=[]), \
                patch.object(costumes.gallery_scene, '_decode_package', side_effect=ValueError('bad JSON')), \
                patch.object(costumes.gallery_scene, '_installed_documents', return_value={path: {'Exports': []}}) as read:
            root = Path(directory)
            cached = root / 'actor-packages-1046' / path
            cached.parent.mkdir(parents=True)
            cached.touch()
            self.assertEqual(costumes._costume_document(root, '1046100', path), {'Exports': []})
            read.assert_called_once_with([path])


class StockEvidence(unittest.TestCase):
    """Exercise the installed reader with synthetic extraction and decoded packages."""
    gameplay = 'Data/DataTable/MarvelHeroSkinTable'
    lobby = 'Data/DataTable/HeroGallery/UISkinTable'
    parent = BASE + '/Parent'
    child = JADE + '/Child'
    show = JADE + '/Show'
    first = BASE + '/Materials/MI_Silk'
    second = BASE + '/Materials/Lobby/MI_Satin'
    paint = JADE + '/Materials/MI_Blue'
    name_only = BASE + '/Materials/MI_Fabric'

    def setUp(self):
        self.sculpts = [{'Value': [field('ChildActor', soft(self.child))]}]
        self.gallery = [self.gallery_row(self.show)]
        self.docs = {
            self.gameplay: {'Exports': [{'Table': {'Data': [{'Value': [field('SkinSpecs', [
                {'Value': [field('SkinItemID', 'ps1046100'), field('BaseSkinId', 1),
                           field('SculptSpecs', self.sculpts)]}])]}]}}]},
            self.lobby: {'Exports': [{'Table': {'Data': self.gallery}}]},
            self.parent: actor_document(self.parent, mesh=BODY),
            self.child: actor_document(self.child, parent=self.parent),
            self.show: actor_document(self.show, mesh=BODY+'_Lobby', lobby=True),
        }
        self.slots, self.lods = {}, {}
        self.add_mesh(BODY, self.first)
        self.add_mesh(BODY+'_Lobby', self.second)
        self.lookup = {}
        self.mount(*self.docs, self.first, self.second, self.paint, self.name_only)
        self.reads = []
        self.enterContext(patch('atelier.index.index_lookup', return_value=self.lookup))
        self.enterContext(patch('atelier.handlers.texture.prefers_retoc', return_value=True))
        self.enterContext(patch('atelier.config.PAKS', self.enterContext(TemporaryDirectory())))
        self.enterContext(patch('atelier.config.get_aes_key', return_value=''))
        self.enterContext(patch('atelier.hostos.run_exe', side_effect=self.unpack))
        self.enterContext(patch.object(costumes.gallery_scene, '_decode_package',
                                       side_effect=lambda file, _: self.docs[file.read_text()]))
        self.enterContext(patch('atelier.handlers.mesh.skeletal_name_table',
                                return_value=(0, ['MI_Fabric', 'MI_Trim'])))
        self.enterContext(patch('atelier.handlers.meshsurvey.find_extras',
                                side_effect=lambda blob: {'materials': self.slots[blob.decode()]}))
        self.enterContext(patch('atelier.handlers.meshsurvey.probe',
                                side_effect=lambda base, **kw: self.lods[Path(base + '.uasset').read_text()]))
        self.enterContext(patch('atelier.import_server.mesh_material_layout', return_value=None))

    def mount(self, *paths):
        for path in paths:
            self.lookup[path.lower()+'.uasset'] = (path+'.uasset', 'hero.utoc', 'Marvel/Content/Marvel/')

    def unpack(self, command, **_):
        root = Path(command[command.index('-o')+1])
        for n, arg in enumerate(command):
            if arg != '--filter':
                continue
            path = command[n+1].removeprefix('../../../Marvel/Content/Marvel/').removesuffix('.uasset')
            self.reads.append(path)
            if path in self.docs:
                for ext in ('.uasset', '.uexp'):
                    file = root / 'Marvel/Content/Marvel' / (path + ext)
                    file.parent.mkdir(exist_ok=True, parents=True)
                    file.write_text(path)
        return SimpleNamespace(returncode=0, stdout='', stderr='')

    @staticmethod
    def gallery_row(actor, shape='0', item='1046100'):
        identity = [field('HeroID', item[:4]), field('SkinID', item[4:]), field('ShapeID', shape)]
        return {'Value': [field('Identifier', identity), field('ShowActorClass', soft(actor)),
                          field('SkinLevel', soft('Maps/Lobby/Synthetic'))]}

    @staticmethod
    def gameplay_spec(item, actor):
        return {'Value': [field('SkinItemID', item), field('BaseSkinId', 1),
                          field('SculptSpecs', [{'Value': [field('ChildActor', soft(actor))]}])]}

    def add_mesh(self, path, material):
        self.slots[path] = [dict(slot_name_idx=i, imported_slot_name_idx=i, slot_name_number=0,
                                 pkg_idx=ref, pkg_off=100+44*i) for i, ref in enumerate((-1, -99))]
        self.lods[path] = {
            'status': 'ok', 'n_materials': 2, 'lod_count': 2,
            'lods': [dict(index=level, cooked_out=False, blob='uexp', n_sections=len(indices),
                          sections=[dict(mat=raw, disabled=0, num_tris=2, num_verts=4) for raw in indices])
                     for level, indices in enumerate(((1, 0), (1,)))]
        }
        info = [{'Value': []}, {'Value': [field('LODMaterialMap', [{'Value': -1}, {'Value': 0}])]}]
        self.docs[path] = {
            'Imports': [{'ObjectName': material.split('/')[-1], 'ClassName': 'MaterialInstanceConstant',
                         'OuterIndex': -2}, {'ObjectName': '/Game/Marvel/'+material, 'ClassName': 'Package'},
                        {'ObjectName': 'SkeletalMesh', 'ClassName': 'Class'}],
            'Exports': [{'ObjectName': path.split('/')[-1], 'ClassIndex': -3, 'Data': [field('LODInfo', info)]}]}

    def read(self, forms=('gameplay', 'lobby')):
        return costumes.stock_evidence('1046100', forms)

    def test_actor_chain_and_binary_import_outweigh_names_and_retain_lod_remaps(self):
        result = self.read()
        self.assertEqual(set(result.dependencies), {self.first, self.second, *self.docs})
        self.assertEqual(len(result.bindings), 4)
        left, right = [row for row in result.bindings if row.confidence == 'verified']
        self.assertEqual((left.form, left.shape, left.actor, left.component, left.kind, left.mesh),
                         ('gameplay', '0', self.child, 'Mesh', 'body', BODY))
        self.assertEqual((right.form, right.actor, right.component, right.material),
                         ('lobby', self.show, 'Mesh1', self.second))
        self.assertEqual((left.slot, left.slot_index, left.default, left.material, left.via),
                         ('MI_Fabric', 0, self.first, self.first, 'imports'))
        self.assertEqual(left.sections, ((0, 1, 0, 0), (1, 0, 1, 0)))
        for evidence in ('SculptSpecs', self.parent, 'SkeletalMeshAsset_SoftPtr', 'Imports', 'LOD'):
            self.assertIn(evidence, ' '.join(left.proof))
        self.assertTrue(result.issues)
        self.assertTrue(all(issue.code.startswith('slot_') for issue in result.issues))
        self.assertTrue(all(issue.reason and issue.recovery for issue in result.issues))

    def test_form_selection_is_consumed_once_and_an_empty_selection_is_not_a_result(self):
        with self.assertRaises(ValueError):
            self.read(iter(()))
        self.assertEqual(self.read(iter(('gameplay',))), self.read(('gameplay',)))

    def test_foreign_soft_actor_usage_vetoes_an_otherwise_verified_body_pair(self):
        from test_asset_contract import _KEY, _WRONG, surface
        from atelier.handlers.material_pairing import resolve_pair

        stock, context = surface()
        left, right = stock.bindings
        specs = [self.gameplay_spec('ps' + stock.skin_id, left.actor)]
        self.docs[self.gameplay]['Exports'][0]['Table']['Data'] = [{'Value': [field('SkinSpecs', specs)]}]
        self.gallery[:] = [self.gallery_row(right.actor, item=stock.skin_id)]
        for row in stock.bindings:
            self.docs[row.actor] = actor_document(row.actor, mesh=row.mesh, lobby=row.form == 'lobby')
            self.add_mesh(row.mesh, row.material)
            self.docs[row.mesh]['Imports'] += [
                {'ObjectName': _WRONG.split('/')[-1], 'ClassName': 'MaterialInstanceConstant', 'OuterIndex': -5},
                {'ObjectName': '/Game/Marvel/' + _WRONG, 'ClassName': 'Package'}]
            self.slots[row.mesh][1]['pkg_idx'] = -4
        self.mount(*(asset.path for asset in stock.assets))

        def review():
            components = costumes.stock_evidence(stock.skin_id, stock.forms)
            snapshot = replace(stock, bindings=components.bindings, issues=components.issues)
            return resolve_pair(snapshot, left.material, context, (_KEY,)), components

        before, clean = review()
        self.assertEqual((before.action, before.target), ('allow', right.material))
        self.assertFalse(clean.issues)
        self.assertIn('ps' + stock.skin_id, clean.bindings[0].proof[0])
        for rows, foreign, affected, prop in (
                (specs, self.gameplay_spec('ps1001002', left.actor), left, 'ChildActor'),
                (self.gallery, self.gallery_row(right.actor, item='1001002'), right, 'ShowActorClass'),
                (self.gallery, self.gallery_row(left.actor, item='1001002'), left, 'ShowActorClass')):
            with self.subTest(actor=affected.actor, table=prop):
                self.reads.clear()
                rows.insert(0, foreign)
                try:
                    decision, result = review()
                finally:
                    rows.pop(0)
                self.assertEqual((decision.action, decision.target), ('block', None))
                shared, = [issue for issue in result.issues if issue.code == 'actor_shared']
                self.assertEqual(shared.path, affected.actor)
                self.assertIn('1001002', shared.reason)
                self.assertIn(prop, shared.reason)
                self.assertTrue(shared.recovery)
                self.assertEqual(result.dependencies, clean.dependencies)
                self.assertEqual(len(self.reads), len(set(self.reads)))
                self.assertFalse(any(r.confidence == 'verified' for r in result.bindings if r.actor == affected.actor))
                self.assertTrue(any(r.confidence == 'verified' for r in result.bindings if r.actor != affected.actor))

    def test_reverse_table_check_keeps_same_numeric_id_and_unrelated_colour_actors_distinct(self):
        other = 'Characters/1046/1046101/'
        specs = self.docs[self.gameplay]['Exports'][0]['Table']['Data'][0]['Value'][0]['Value']
        specs.append(self.gameplay_spec('ps1046101', other + 'Child'))
        self.gallery[0]['Value'].append(field('SkinItemID', '1046100'))
        self.gallery.append(self.gallery_row(other + 'Show', item='1046101'))
        result = self.read()
        self.assertEqual([r.material for r in result.bindings if r.confidence == 'verified'],
                         [self.first, self.second])
        self.assertFalse(any(i.code.startswith('actor_') for i in result.issues))
        self.assertFalse(any(path.startswith(other) for path in self.reads))

    def test_two_distinct_ids_on_one_lobby_row_cannot_hide_a_shared_actor(self):
        self.gallery[0]['Value'].append(field('SkinItemID', '1046101'))
        result = self.read(('lobby',))
        self.assertFalse(any(row.confidence == 'verified' for row in result.bindings))
        self.assertTrue(any(i.code == 'actor_shared' and i.path == self.show and '1046101' in i.reason
                            for i in result.issues))

    def test_prefixed_lobby_item_is_only_a_veto_when_it_disagrees_with_the_gallery_id(self):
        self.gallery[0]['Value'].append(field('SkinItemID', 'ps1046100'))
        self.assertEqual(self.read(('lobby',)).bindings[0].confidence, 'verified')
        self.gallery[0]['Value'][-1] = field('SkinItemID', 'ps1046101')
        result = self.read(('lobby',))
        self.assertFalse(any(row.confidence == 'verified' for row in result.bindings))
        self.assertTrue(any(i.code == 'actor_unverified' and i.path == self.show and '1046101' in i.reason
                            for i in result.issues))

    def test_uncertain_foreign_soft_references_do_not_prove_actor_exclusivity(self):
        for spelling, name in ((self.show.lower(), None), (self.show, 'OtherClass_C')):
            with self.subTest(spelling=spelling, name=name):
                row = self.gallery_row(spelling, item='1046101')
                if name:
                    row['Value'][1]['Value']['AssetPath']['AssetName'] = name
                self.gallery[1:] = [row]
                self.reads.clear()
                result = self.read(('lobby',))
                self.assertFalse(any(r.confidence == 'verified' for r in result.bindings))
                self.assertTrue(any(i.code == 'actor_unverified' and i.path == self.show for i in result.issues))
                self.assertEqual(self.reads.count(self.show), 1)
                if spelling != self.show:
                    self.assertNotIn(spelling, self.reads)

    def test_known_actor_use_in_an_unresolved_table_row_does_not_disappear(self):
        specs = self.docs[self.gameplay]['Exports'][0]['Table']['Data'][0]['Value'][0]['Value']
        specs.append(self.gameplay_spec(None, self.child))
        row = self.gallery_row(self.show, item='1046101')
        row['Value'][-1] = field('SkinLevel', soft(None))
        self.gallery.append(row)
        result = self.read()
        self.assertFalse(any(r.confidence == 'verified' for r in result.bindings))
        self.assertEqual({i.path for i in result.issues if i.code == 'actor_unverified'},
                         {self.child, self.show})
        self.assertTrue(any(i.path == self.show and '1046101' in i.reason for i in result.issues))

    def test_windows_batches_only_the_named_winner_with_metadata_and_no_game_sweep(self):
        for ext in ('utoc', 'ucas'):
            Path(config.PAKS, 'global.' + ext).touch()
        def unpack(command, **_):
            self.assertEqual(command[0], 'extract_iostore_legacy')
            self.assertEqual(list(Path(command[1]).iterdir()), [])
            self.assertEqual(Path(command[command.index('--mod')+1]), Path(config.PAKS, 'hero.utoc'))
            self.assertEqual(Path(command[command.index('--global')+1]), Path(config.PAKS, 'global.utoc'))
            filters = [arg if arg == '--filter' else '../../../'+arg
                       for arg in command[command.index('--filter'):]]
            return self.unpack(['-o', command[2], *filters])
        with (patch('atelier.handlers.texture.prefers_retoc', return_value=False),
              patch('io_lib.parse_toc', return_value=SimpleNamespace(chunk_ids=[])) as toc,
              patch('atelier.tools.uat', side_effect=unpack) as legacy):
            result = self.read()
            self.assertEqual(legacy.call_count, 4)
            self.assertEqual([r.material for r in result.bindings if r.confidence == 'verified'],
                             [self.first, self.second])
            toc.return_value.chunk_ids = [bytes(11)+b'\x01']
            self.assertFalse(self.read().bindings)

    def test_retoc_also_sees_only_the_indexed_container_and_checked_script_metadata(self):
        for ext in ('utoc', 'ucas'):
            Path(config.PAKS, 'global.' + ext).touch()

        def unpack(command, **_):
            self.assertEqual(Path(command[command.index('unpack')+1]), Path(config.PAKS, 'hero.utoc'))
            metadata = Path(command[command.index('--game-paks-dir')+1])
            self.assertNotEqual(metadata, Path(config.PAKS))
            self.assertCountEqual([f.name for f in metadata.iterdir()], ['global.utoc', 'global.ucas'])
            return self.unpack(command)

        with (patch('io_lib.parse_toc', return_value=SimpleNamespace(chunk_ids=[])) as toc,
              patch('atelier.hostos.run_exe', side_effect=unpack)):
            self.assertTrue(self.read().bindings)
            toc.return_value.chunk_ids = [bytes(11)+b'\x01']
            self.assertFalse(self.read().bindings)

    def test_untrusted_mount_entries_cannot_become_extractor_arguments(self):
        key = self.gameplay.lower()+'.uasset'
        for name in ('../fake.utoc', 'D:fake.utoc', '', None):
            with self.subTest(name=name):
                self.lookup[key] = (self.gameplay+'.uasset', name, 'Marvel/Content/Marvel/')
                self.assertFalse(self.read(('gameplay',)).bindings)
                self.assertFalse(self.reads)

    def test_each_shape_and_equipment_occurrence_survives_and_shared_mesh_is_read_once(self):
        self.gallery.append(self.gallery_row(self.show, '1'))
        doc = self.docs[self.show]
        doc['Exports'][0]['Data'].append(field('Weapon1', 4))
        doc['Exports'].append({'ObjectName': 'Weapon1', 'ClassIndex': -1, 'OuterIndex': 1,
                               'Data': [field('SkeletalMeshAsset_SoftPtr', soft(STAFF)),
                                        field('AttachParent', 3), field('AttachSocketName', 'weapon_l')]})
        self.add_mesh(STAFF, self.paint)
        self.mount(STAFF)
        result = self.read(('lobby',))
        self.assertCountEqual(self.reads, [self.lobby, self.show, BODY+'_Lobby', STAFF])
        self.assertEqual(len(result.bindings), 8)
        weapons = [row for row in result.bindings if row.kind == 'weapon' and row.material == self.paint]
        self.assertEqual([(row.shape, row.component) for row in weapons], [('0', 'Weapon1'), ('1', 'Weapon1')])
        self.assertIn('weapon_l', ' '.join(weapons[0].proof))

    def test_overrides_preserve_the_default_but_cannot_prove_a_pair(self):
        self.docs[self.child] = actor_document(self.child, self.parent, materials=[self.paint, None])
        result = self.read(('gameplay',))
        row, other = result.bindings
        self.assertEqual((row.default, row.material, row.via), (self.first, self.paint, 'component'))
        self.assertNotEqual(row.confidence, 'verified')
        self.assertIn('Materials_SoftPtr[0]', ' '.join(row.proof))
        self.assertIn(self.paint, result.dependencies)
        self.assertFalse(other.material)
        self.assertIn(self.first, result.dependencies)

    def test_only_an_explicit_null_clears_an_inherited_override(self):
        self.docs[self.parent] = actor_document(self.parent, mesh=BODY, materials=[self.paint])
        self.docs[self.child] = actor_document(self.child, self.parent, materials=[None])
        self.assertEqual(self.read(('gameplay',)).bindings[0].confidence, 'verified')
        self.docs[self.child]['Exports'][2]['Data'][0]['Value'][0]['Value'] = -999
        row = self.read(('gameplay',)).bindings[0]
        self.assertNotEqual(row.confidence, 'verified')
        self.assertFalse(row.material)

    def test_missing_override_array_and_duplicate_actor_fields_cannot_discard_evidence(self):
        self.docs[self.parent] = actor_document(self.parent, mesh=BODY, materials=[self.paint])
        self.docs[self.child]['Exports'][2]['Data'].append({'Name': 'Materials_SoftPtr'})
        self.assertFalse(any(r.confidence == 'verified' for r in self.read(('gameplay',)).bindings))
        self.docs[self.parent] = actor_document(self.parent, mesh=BODY)
        self.docs[self.child] = actor_document(self.child, self.parent)
        self.sculpts[0]['Value'].insert(0, field('ChildActor', soft(self.show)))
        self.gallery[0]['Value'].insert(0, field('ShowActorClass', soft(self.child)))
        self.assertFalse(any(r.confidence == 'verified' for r in self.read().bindings))

    def test_unproved_slot_cannot_use_a_matching_name_or_preview_material(self):
        for reason in ('hidden', 'disabled', 'shared', 'duplicate', 'empty', 'object', 'class', 'spelling', 'mount'):
            with self.subTest(reason=reason):
                self.add_mesh(BODY, self.first)
                self.mount(self.first)
                self.docs[self.child] = actor_document(self.child, self.parent)
                sections = self.lods[BODY]['lods'][0]['sections']
                if reason == 'hidden':
                    self.docs[self.child]['Exports'][2]['Data'].append(field('bHiddenInGame', True))
                elif reason == 'disabled':
                    sections[1]['disabled'] = 1
                elif reason == 'shared':
                    sections[0]['mat'] = 0
                elif reason == 'duplicate':
                    self.slots[BODY][1]['slot_name_idx'] = 0
                elif reason == 'empty':
                    self.slots[BODY][0]['pkg_idx'] = 0
                elif reason == 'object':
                    self.docs[BODY]['Imports'][0]['ObjectName'] = 'AnotherObject'
                elif reason == 'class':
                    self.docs[BODY]['Imports'][0]['ClassName'] = 'Texture2D'
                else:
                    key = self.first.lower()+'.uasset'
                    self.lookup[key] = ((key if reason == 'spelling' else self.first+'.uasset'), 'hero.utoc',
                                        'Marvel/Content/Marvel_LQ/' if reason == 'mount' else 'Marvel/Content/Marvel/')
                result = self.read(('gameplay',))
                self.assertFalse(any(row.confidence == 'verified' for row in result.bindings))
                self.assertNotIn(self.name_only, result.dependencies)
                self.assertTrue(result.issues)

    def test_disagreeing_actor_rows_are_not_resolved_by_table_order(self):
        other = JADE + '/Other'
        self.docs[other] = actor_document(other, mesh=BODY, lobby=True)
        self.mount(other)
        self.gallery.append(self.gallery_row(other))
        result = self.read(('lobby',))
        self.assertEqual({b.actor for b in result.bindings}, {other, self.show})
        self.assertFalse(any(b.confidence == 'verified' for b in result.bindings))
        self.assertTrue(any('ambiguous' in issue.code for issue in result.issues))

    def test_shared_instance_in_distinct_slots_preserves_both_occurrences_without_approval(self):
        self.slots[BODY][1]['pkg_idx'] = -1
        result = self.read(('gameplay',))
        self.assertEqual([row.material for row in result.bindings], [self.first, self.first])
        self.assertFalse(any(row.confidence == 'verified' for row in result.bindings))
        self.assertTrue(any(issue.code == 'slot_shared' and issue.path == self.first for issue in result.issues))

    def test_conflicting_shapes_cannot_verify_one_occurrence_from_a_shared_mesh(self):
        other = JADE + '/Second'
        self.sculpts.append({'Value': [field('ChildActor', soft(other))]})
        self.docs[other] = actor_document(other, self.parent, materials=[self.paint])
        self.mount(other)
        result = self.read(('gameplay',))
        cloth = [row for row in result.bindings if row.slot_index == 0]
        self.assertEqual([(row.shape, row.material) for row in cloth], [('0', self.first), ('1', self.paint)])
        self.assertFalse(any(row.confidence == 'verified' for row in cloth))

    def test_unrelated_object_in_the_right_actor_package_does_not_select_a_body(self):
        gameplay = self.sculpts[0]['Value'][0]['Value']['AssetPath']
        lobby = self.gallery[0]['Value'][1]['Value']['AssetPath']
        gameplay['AssetName'], lobby['AssetName'] = 'Child_C', 'Show_C'
        self.assertEqual(len([r for r in self.read().bindings if r.confidence == 'verified']), 2)
        gameplay['AssetName'], lobby['AssetName'] = 'Other_C', 'Other_C'
        result = self.read()
        self.assertFalse(result.bindings)
        self.assertTrue(result.issues)

    def test_unrelated_inherited_template_cannot_discard_parent_overrides(self):
        self.docs[self.child] = actor_document(self.child, self.parent, mesh=BODY)
        self.docs[self.parent] = actor_document(self.parent, mesh=BODY, materials=[self.paint])
        self.docs[self.child]['Imports'].append({'ObjectName': '/Game/Marvel/' + self.show})
        self.docs[self.child]['Imports'][3]['OuterIndex'] = -5
        result = self.read(('gameplay',))
        self.assertFalse(any(row.confidence == 'verified' for row in result.bindings))
        self.assertTrue(result.issues)

    def test_malformed_or_conflicting_decoded_fields_never_prove_the_body(self):
        for reason in ('wrong_asset', 'subpath', 'duplicate', 'raw', 'zero_visible', 'bad_visibility',
                       'wrong_class', 'duplicate_mapping', 'bad_template', 'unknown_component'):
            with self.subTest(reason=reason):
                self.add_mesh(BODY, self.first)
                self.docs[self.child] = actor_document(self.child, self.parent, mesh=BODY)
                component = self.docs[self.child]['Exports'][2]
                props = component['Data']
                if reason == 'wrong_asset':
                    props[0]['Value']['AssetPath']['AssetName'] = 'WrongObject'
                elif reason == 'subpath':
                    props[0]['Value']['SubPathString'] = 'ChildObject'
                elif reason == 'duplicate':
                    props.extend([field('bVisible', False), field('bVisible', True)])
                elif reason == 'raw':
                    component['$type'] = 'RawExport'
                elif reason == 'zero_visible':
                    props.append({'Name': 'bVisible', 'IsZero': True})
                elif reason == 'bad_visibility':
                    props.append(field('bVisible', 'false'))
                elif reason == 'wrong_class':
                    self.docs[BODY]['Imports'][2]['ObjectName'] = 'Material'
                elif reason == 'duplicate_mapping':
                    self.docs[BODY]['Exports'][0]['Data'].append(field('LODInfo', []))
                elif reason == 'bad_template':
                    self.docs[self.child]['Imports'][3]['OuterIndex'] = -99
                elif reason == 'unknown_component':
                    component['ClassIndex'] = -99
                result = self.read(('gameplay',))
                self.assertTrue(result.issues)
                self.assertFalse(any(row.confidence == 'verified' for row in result.bindings))

    def test_sockets_are_recorded_but_an_unsupported_attachment_never_proves_a_body_pair(self):
        doc = self.docs[self.show]
        doc['Exports'][0]['Data'].append(field('Weapon1', 4))
        doc['Exports'].append({'ObjectName': 'Weapon1', 'ClassIndex': -1, 'OuterIndex': 1,
                               'Data': [field('SkeletalMeshAsset_SoftPtr', soft(STAFF)),
                                        field('AttachParent', 2), field('AttachSocketName', 'weapon_l')]})
        self.add_mesh(STAFF, self.paint)
        self.mount(STAFF)
        result = self.read(('lobby',))
        self.assertEqual([row.material for row in result.bindings if row.confidence == 'verified'], [self.second])
        self.assertTrue(any(i.code == 'slot_attachment' and i.path == self.paint for i in result.issues))
        doc['Exports'][-1]['Data'][1]['Value'] = 3
        doc['Exports'][-1]['Data'][2]['Value'] = 'MissingWeaponPoint'
        result = self.read(('lobby',))
        self.assertEqual([row.material for row in result.bindings if row.confidence == 'verified'], [self.second])
        self.assertTrue(any(i.code == 'slot_socket' and 'MissingWeaponPoint' in i.reason for i in result.issues))

    def test_missing_form_and_cycle_are_global_and_cancellation_propagates(self):
        self.gallery.clear()
        self.docs[self.parent] = actor_document(self.parent, self.child, mesh=BODY)
        result = self.read()
        self.assertFalse(result.bindings)
        self.assertGreaterEqual(len([i for i in result.issues if not i.code.startswith(('slot_', 'mesh_'))]), 2)
        self.assertEqual(self.reads.count(self.child), 1)
        with patch.object(jobs, 'checkpoint', side_effect=jobs.Cancelled), self.assertRaises(jobs.Cancelled):
            self.read()

    def test_missing_or_invalid_lod_map_blocks_just_that_mesh(self):
        for problem in ('missing', 'wrong count', 'negative', 'range', 'truncated'):
            with self.subTest(problem=problem):
                self.add_mesh(BODY, self.first)
                lod = self.lods[BODY]['lods'][1]
                if problem == 'missing':
                    lod['blob'] = 'missing'
                elif problem == 'wrong count':
                    self.lods[BODY]['lod_count'] = 3
                elif problem == 'truncated':
                    self.docs[BODY]['Exports'][0]['Data'][0]['Value'].pop()
                else:
                    lod['sections'][0]['mat'] = -1 if problem == 'negative' else 3
                result = self.read()
                self.assertEqual([b.material for b in result.bindings if b.confidence == 'verified'], [self.second])
                self.assertTrue(any(i.code.startswith('mesh_') and i.path == BODY for i in result.issues))

    def selection(self):
        folder = self.enterContext(TemporaryDirectory())
        self.enterContext(config.project_context(folder))
        self.enterContext(patch('atelier.paths.skin_entries', return_value=[]))
        self.enterContext(patch('atelier.import_server.available', return_value=True))
        self.enterContext(patch.object(costumes, 'installed_components', return_value=[]))
        self.enterContext(patch('atelier.asset_cache.by_name', return_value=None))
        selected = tuple(row for row in self.read().bindings if row.confidence == 'verified')
        self.preview = {row.mesh: [{'slot_index': row.slot_index, 'slot_name': row.slot,
                                   'mapping_via': 'imports', 'game_rel': row.material, 'mesh_game_rel': row.mesh}]
                        for row in selected}
        self.enterContext(patch.object(meshstudio, '_stock_bindings', side_effect=self.preview.__getitem__))
        return selected

    def project_snapshot(self, *, read_components=False):
        self.enterContext(config.project_context(self.enterContext(TemporaryDirectory())))
        self.entries = self.enterContext(patch('atelier.paths.skin_entries', return_value=[]))
        self.enterContext(patch('atelier.import_server.available', return_value=True))
        if not read_components:
            self.components = self.enterContext(patch.object(costumes, 'installed_components', return_value=[]))
        self.enterContext(patch('atelier.asset_cache.by_name', return_value=None))
        self.native = self.enterContext(patch('atelier.import_server.mesh_slots', return_value=None))
        self.cached = self.enterContext(patch('atelier.handlers.texture.cached_work_base', return_value=None))
        self.cooked = self.enterContext(patch.object(meshstudio, 'cooked_slots', return_value=[]))
        for mesh in (BODY, BODY + '_Lobby'):
            self.docs[mesh]['Imports'] += [
                {'ObjectName': 'MI_Blue', 'ClassName': 'MaterialInstanceConstant', 'OuterIndex': -5},
                {'ObjectName': '/Game/Marvel/' + self.paint, 'ClassName': 'Package'}]
            self.slots[mesh][1]['pkg_idx'] = -4
        result = self.read()
        assets = tuple(Asset(path, 'Marvel/Content/Marvel/', 'hero.utoc', f'{i:016x}', 'a' * 64)
                       for i, path in enumerate(result.dependencies, 1))
        stock = Snapshot('b' * 64, '1046100', ('gameplay', 'lobby'), result.bindings, assets, (),
                         'complete', result.issues)
        self.fresh = self.enterContext(patch('atelier.asset_evidence.generation', return_value=stock.generation))
        pair = tuple(row for row in result.bindings if row.slot_index == 0)
        self.assertEqual(len(pair), 2)
        self.assertTrue(all(row.confidence == 'verified' for row in pair))
        return stock, pair

    def test_complete_slots_are_not_extracted_twice_on_a_cold_project_check(self):
        stock, pair = self.project_snapshot()
        issues = costumes.project_issues(stock.skin_id, pair, stock=stock)
        self.assertEqual([arg.args[0] for arg in self.native.call_args_list], [BODY, BODY + '_Lobby'])
        self.cooked.assert_not_called()
        self.assertFalse(issues)
        self.assertEqual(self.components.call_count, 2)

    def cold_gallery(self):
        self.gallery_root = Path(self.enterContext(TemporaryDirectory())) / 'gallery'
        self.revision = self.enterContext(patch('atelier.asset_evidence.reader_revision',
                                                return_value=(1, 'b' * 64, self.gallery_root.parent.name)))
        self.receipt = Mock(return_value=True)
        self.enterContext(patch.object(costumes.gallery_scene, '_cache_root', return_value=self.gallery_root))
        self.enterContext(patch('atelier.index.prefix_entries', return_value=list(self.lookup.values())))
        self.extract = self.enterContext(patch.object(costumes.gallery_scene, '_extract_packages',
                                                      side_effect=RuntimeError('second extraction failed')))
        stock, pair = self.project_snapshot(read_components=True)

        def recent(skin_id, forms, *, revision):
            if (self.receipt() and skin_id == stock.skin_id and forms == stock.forms
                    and revision == costumes._reader_identity()):
                return stock

        self.enterContext(patch('atelier.asset_evidence.recent_snapshot', recent))
        return stock, pair

    def test_exact_actor_documents_feed_the_independent_preview_on_a_cold_review(self):
        stock, pair = self.cold_gallery()
        self.assertFalse(costumes.project_issues(stock.skin_id, pair, stock=stock))
        self.extract.assert_not_called()
        self.assertEqual(self.reads.count(self.gameplay), 1)
        self.assertEqual(self.reads.count(self.lobby), 1)
        self.assertEqual(self.reads.count(self.parent), 1)
        self.assertFalse(self.gallery_root.exists())
        with self.assertRaises(RuntimeError):
            costumes.installed_components(stock.skin_id)
        self.extract.assert_called_once()

    def test_project_check_keeps_independently_parsed_preview_disagreements(self):
        read = costumes.actor_record

        def differing(doc, path, lobby=False, *, evidence=False):
            result = read(doc, path, lobby, evidence=evidence)
            if path == self.parent and not evidence:
                result['components']['Mesh']['materials'] = [self.paint]
            return result

        with patch.object(costumes, 'actor_record', differing):
            stock, pair = self.cold_gallery()
        issues = costumes.project_issues(stock.skin_id, pair, stock=stock)
        self.assertEqual([(i.code, i.path) for i in issues], [('project_slot', self.first)])
        self.extract.assert_not_called()

    def test_missing_receipt_or_new_tool_cannot_reuse_a_previous_actor_read(self):
        stock, (left, _) = self.cold_gallery()
        self.receipt.return_value = False
        self.assertTrue(costumes.project_issues(stock.skin_id, (left,), stock=stock))
        self.assertTrue(self.extract.called)
        self.enterContext(patch.object(costumes.gallery_scene, '_cache_root',
                                       return_value=self.gallery_root.with_name('other-gallery')))
        self.extract.reset_mock()
        self.receipt.return_value = True
        self.revision.return_value = (1, stock.generation, 'e' * 64)
        self.assertTrue(costumes.project_issues(stock.skin_id, (left,), stock=stock))
        self.assertTrue(self.extract.called)

    def test_missing_local_reader_id_forces_a_fresh_independent_read(self):
        stock, (left, _) = self.cold_gallery()
        self.revision.side_effect = ValueError('no local identity')
        self.assertTrue(costumes.project_issues(stock.skin_id, (left,), stock=stock))
        self.assertTrue(self.extract.called)

    def test_cancellation_does_not_expose_a_previous_preview_to_other_callers(self):
        stock, pair = self.cold_gallery()
        self.receipt.side_effect = jobs.Cancelled
        with self.assertRaises(jobs.Cancelled):
            costumes.project_issues(stock.skin_id, pair, stock=stock)
        self.receipt.side_effect = None
        with self.assertRaises(RuntimeError):
            costumes.installed_components(stock.skin_id)
        self.extract.assert_called_once()

    def test_existing_gallery_assignments_can_veto_a_cold_snapshot(self):
        stock, (left, _) = self.cold_gallery()
        costumes.gallery_scene._cached(self.gallery_root, 'costume-components-v3:gameplay:' + stock.skin_id,
                                       lambda: [dict(game_rel=BODY, materials=[self.paint])])
        self.assertTrue(costumes.project_issues(stock.skin_id, (left,), stock=stock))
        self.extract.assert_not_called()

    def test_empty_existing_gallery_result_cannot_confirm_stock_defaults(self):
        stock, (left, _) = self.cold_gallery()
        costumes.gallery_scene._cached(self.gallery_root, 'costume-components-v3:gameplay:' + stock.skin_id,
                                       lambda: [])
        self.assertTrue(costumes.project_issues(stock.skin_id, (left,), stock=stock))
        self.extract.assert_not_called()

    def test_only_clearly_unrelated_gallery_data_can_be_ignored(self):
        stock, (left, _) = self.cold_gallery()
        self.gallery_root.mkdir()
        self.assertFalse(costumes.project_issues(stock.skin_id, (left,), stock=stock))
        (self.gallery_root / 'actor-packages-1029').mkdir()
        self.assertFalse(costumes.project_issues(stock.skin_id, (left,), stock=stock))
        self.extract.assert_not_called()
        (self.gallery_root / 'actor-packages-1046').mkdir()
        self.assertTrue(costumes.project_issues(stock.skin_id, (left,), stock=stock))
        self.extract.assert_called_once()

    def test_reader_change_during_overlay_blocks_the_result(self):
        stock, (left, _) = self.cold_gallery()

        def replace_reader(_):
            self.revision.return_value = (1, stock.generation, 'other-tool')

        self.native.side_effect = replace_reader
        self.assertTrue(costumes.project_issues(stock.skin_id, (left,), stock=stock))
        self.extract.assert_not_called()

    def test_new_gallery_data_while_matching_requires_a_new_review(self):
        stock, (left, _) = self.cold_gallery()

        def new_result(*_):
            costumes.gallery_scene._cached(self.gallery_root, 'costume-components-v3:gameplay:' + stock.skin_id,
                                           lambda: [])

        with patch.object(meshstudio, '_preview_material_override', side_effect=new_result):
            self.assertTrue(costumes.project_issues(stock.skin_id, (left,), stock=stock))
        self.extract.assert_not_called()

    def test_even_a_matching_component_override_keeps_the_full_reader_in_coverage(self):
        from atelier.handlers import costume_textures
        self.docs[self.child] = actor_document(self.child, parent=self.parent, materials=[None, self.paint])
        stock, _ = self.cold_gallery()
        self.assertEqual(stock.bindings[1].via, 'component')
        self.assertEqual(stock.bindings[1].default, stock.bindings[1].material)
        with (patch('atelier.asset_evidence.recent_snapshot', create=True, return_value=stock),
              patch.object(meshstudio, 'skin_meshes', return_value=[]),
              patch.object(costume_textures, '_costume_layouts', return_value={})):
            with self.assertRaises(RuntimeError):
                costume_textures.find(stock.skin_id, 'gameplay', project_slots=True)
            self.extract.assert_called_once()

    def test_review_mod_uses_only_the_live_costume_receipt_and_keeps_project_guards(self):
        from atelier.handlers import costume_textures
        stock, pair = self.cold_gallery()
        layouts = {b.mesh: [dict(index=b.slot_index, slot=b.slot, via='imports', mi=b.material)] for b in pair}
        with (patch('atelier.asset_evidence.recent_snapshot', create=True, return_value=stock) as recent,
              patch.object(meshstudio, 'skin_meshes', return_value=[]),
              patch.object(costume_textures, '_costume_layouts', return_value=layouts),
              patch('atelier.handlers.hair_swap.preview_bindings', return_value=[]) as fitted,
              patch('atelier.handlers.material.read_material', return_value={'textures': {}}),
              patch('atelier.handlers.custom_texture.assignments', return_value={}),
              patch('atelier.handlers.material_preview.preview_inputs', side_effect=lambda params, *_: params)):
            for binding in pair:
                side = costume_textures.find(stock.skin_id, binding.form, project_slots=True)
                self.assertFalse(side['partial'], side)
                self.assertEqual([slot['material'] for slot in side['slots']], [binding.material])
                recent.assert_called_with(stock.skin_id, ('gameplay', 'lobby'), revision=self.revision.return_value)
                fitted.return_value = ['loose strands']
                swapped = costume_textures.find(stock.skin_id, binding.form, project_slots=True)
                self.assertTrue(swapped['partial'])
                self.assertEqual([(v['code'], v['path']) for v in swapped['issues']], [('project_hair', binding.mesh)])
                self.assertIn('loose strands', swapped['issues'][0]['reason'])
                self.assertEqual(swapped['slots'], side['slots'])
                fitted.return_value = []
            with patch.object(meshstudio, '_preview_material_override', return_value=self.paint):
                side = costume_textures.find(stock.skin_id, 'gameplay', project_slots=True)
                self.assertTrue(side['partial'])
                self.assertFalse(side['slots'])
            self.extract.assert_not_called()
            recent.return_value = None
            with self.assertRaises(RuntimeError):
                costume_textures.find(stock.skin_id, 'gameplay', project_slots=True)
            self.extract.assert_called_once()

    def test_preview_requires_the_original_receipt_and_rechecks_on_exit(self):
        stock, _ = self.cold_gallery()
        self.revision.reset_mock()
        with patch('atelier.asset_evidence.recent_snapshot', return_value=stock) as recent:
            with costumes.review_components(stock.skin_id, 'lobby', stock=stock):
                recent.assert_called_once_with(stock.skin_id, stock.forms, revision=self.revision.return_value)
                self.revision.assert_not_called()
            self.revision.assert_called_once_with()
            self.assertIsNone(costumes._checked_preview(stock.skin_id, 'lobby', replace(stock)))
            self.assertIsNotNone(costumes._checked_preview(stock.skin_id, 'lobby', stock))

    def test_distinct_live_binding_objects_require_an_independent_read(self):
        stock, _ = self.cold_gallery()
        copy = replace(stock, bindings=tuple(replace(b) for b in stock.bindings))
        self.assertTrue(costumes.project_issues(copy.skin_id, (copy.bindings[0],), stock=copy))
        self.extract.assert_called_once()

    def test_changed_or_missing_table_and_actor_winners_cannot_reuse_a_preview(self):
        stock, (left, _) = self.cold_gallery()
        for path in (self.gameplay, self.parent, self.child):
            key = path.lower() + '.uasset'
            with self.subTest(path=path), patch.dict(self.lookup):
                self.lookup.pop(key)
                self.assertTrue(costumes.project_issues(stock.skin_id, (left,), stock=stock))
                self.lookup[key] = (path + '.uasset', 'patch.utoc', 'Marvel/Content/Marvel/')
                self.assertTrue(costumes.project_issues(stock.skin_id, (left,), stock=stock))

    def test_saved_or_native_layout_conflicts_take_precedence_over_the_snapshot(self):
        stock, (left, _) = self.project_snapshot()
        self.native.return_value = [dict(index=0, slot=left.slot, mi=self.paint, via='imports')]
        self.assertTrue(costumes.project_issues(stock.skin_id, (left,), stock=stock))
        self.cooked.assert_not_called()
        self.native.return_value = None
        self.cached.return_value = 'existing-work'
        self.cooked.return_value = [dict(index=0, slot='MI_Other', mi=left.default, via='imports')]
        self.assertTrue(costumes.project_issues(stock.skin_id, (left,), stock=stock))
        self.cooked.assert_called_once_with(BODY)

    def test_snapshot_cannot_bypass_actor_preview_visibility_or_project_checks(self):
        stock, (left, _) = self.project_snapshot()
        def check():
            return costumes.project_issues(stock.skin_id, (left,), stock=stock)

        self.assertFalse(check())
        self.components.return_value = [dict(game_rel=BODY, materials=[self.paint])]
        self.assertTrue(check())
        self.components.return_value = []
        self.entries.return_value = [(JADE + '/Materials/MI_Silk.uasset', 'hero.utoc')]
        self.assertTrue(check())
        self.entries.return_value = []
        with patch.object(meshstudio, '_preview_material_override', return_value=self.paint):
            self.assertTrue(check())
        project_meta.set_asset_opts(config.get_import_root(), BODY,
                                    {'hidden_sections': [dict(slot_index=0, slot_name='MI_Previous')]})
        self.assertTrue(check())
        project_meta.set_asset_opts(config.get_import_root(), BODY, {'hidden_sections': None})
        self.assertFalse(check())
        project_meta.set_asset_opts(config.get_import_root(), left.default, {'custom_textures': {'B': 'test'}})
        self.assertTrue(check())
        self.cooked.assert_not_called()

    def test_unconfirmed_or_incomplete_defaults_keep_the_independent_reader(self):
        stock, (left, _) = self.project_snapshot()
        trim = stock.bindings[1]
        for rows in ((left,), (left, replace(trim, via='name')), (left, replace(trim, proof=())),
                     (left, replace(trim, slot_index=2)), (left, replace(trim, default='')),
                     (left, replace(trim, actor=self.parent)), (left, replace(trim, component='Weapon1'))):
            with self.subTest(rows=rows):
                self.cooked.reset_mock()
                result = costumes.project_issues(stock.skin_id, (left,), stock=replace(stock, bindings=rows))
                self.assertTrue(result)
                self.cooked.assert_called_once_with(BODY)

    def test_live_lookup_drift_and_stale_or_mixed_snapshots_do_not_prove_project_slots(self):
        stock, pair = self.project_snapshot()
        for stale in (replace(stock, skin_id='1046001'), replace(stock, outcome='partial'),
                      replace(stock, generation='c' * 64), replace(stock, forms=('gameplay',)),
                      replace(stock, bindings=stock.bindings[1:])):
            with self.subTest(stale=stale):
                self.assertTrue(costumes.project_issues(stock.skin_id, pair, stock=stale))
        key = self.first.lower() + '.uasset'
        for wrong in ((self.first.upper() + '.uasset', 'hero.utoc', 'Marvel/Content/Marvel/'),
                      (self.first + '.uasset', 'other.utoc', 'Marvel/Content/Marvel/'),
                      (self.first + '.uasset', 'hero.utoc', 'Marvel/Plugins/')):
            with self.subTest(wrong=wrong), patch.dict(self.lookup, {key: wrong}):
                self.assertTrue(costumes.project_issues(stock.skin_id, pair, stock=stock))
        with patch('atelier.import_server.mesh_slots', side_effect=jobs.Cancelled), self.assertRaises(jobs.Cancelled):
            costumes.project_issues(stock.skin_id, pair, stock=stock)
        self.cooked.assert_not_called()

    def test_project_hidden_and_stale_sections_are_scoped_to_the_selected_form_and_slot(self):
        left, right = self.selection()
        root = config.get_import_root()
        project_meta.set_asset_opts(root, BODY, {'hidden_sections': [{'slot_index': 1, 'slot_name': 'MI_Trim'}]})
        self.assertEqual(costumes.project_issues('1046100', (left, right)), ())
        for name in ('MI_Fabric', 'MI_Previous'):
            project_meta.set_asset_opts(root, BODY, {'hidden_sections': [{'slot_index': 0, 'slot_name': name}]})
            self.assertEqual(costumes.project_issues('1046100', (right,)), ())
            self.assertTrue(costumes.project_issues('1046100', (left,)))
        self.assertEqual(left.confidence, 'verified')

    def test_empty_stock_selection_and_malformed_visibility_cannot_clear_a_project_check(self):
        stock, (left, right) = self.project_snapshot()
        with self.subTest(selection='empty'):
            self.assertTrue(costumes.project_issues(stock.skin_id, (), stock=stock))
        for hidden in ([{'slot_index': '0', 'slot_name': left.slot}], [{}], [{'slot_index': -1}],
                       [{'slot_index': 1, 'slot_name': ''}]):
            with self.subTest(hidden=hidden):
                project_meta.set_asset_opts(config.get_import_root(), BODY, {'hidden_sections': hidden})
                self.assertTrue(costumes.project_issues(stock.skin_id, (left,), stock=stock))
                self.assertFalse(costumes.project_issues(stock.skin_id, (right,), stock=stock))

    def test_a_second_preview_slot_cannot_alias_the_selected_name_or_material(self):
        left, _ = self.selection()
        rows = self.preview[BODY]
        for name, material in ((left.slot.swapcase(), self.paint), ('MI_Other', self.first.upper()),
                               ('MI_Other', self.first.replace('/', '\\'))):
            with self.subTest(name=name, material=material):
                rows[1:] = [{**rows[0], 'slot_index': 1, 'slot_name': name, 'game_rel': material}]
                self.assertTrue(costumes.project_issues('1046100', (left,)))
        rows[1:] = [{**rows[0], 'slot_index': 1, 'slot_name': 'MI_Other', 'game_rel': self.paint}]
        self.assertFalse(costumes.project_issues('1046100', (left,)))

    def test_selected_project_mesh_cannot_be_replaced_grafted_or_added(self):
        left, right = self.selection()
        base = config.project_base(BODY)
        Path(base).parent.mkdir(parents=True)
        marker = Path(base + '.mesh.json')
        for state in ('hair-swap', 'replacement', 'unknown'):
            marker.write_text(json.dumps(dict(version=1, game_rel=BODY, state=state)))
            self.assertTrue(costumes.project_issues('1046100', (left,)))
            self.assertFalse(costumes.project_issues('1046100', (right,)))
        marker.write_text(json.dumps(dict(version=1, game_rel=BODY, state='original')))
        self.assertFalse(costumes.project_issues('1046100', (left,)))
        for ext in ('.asset.json', '.graft.json', '.blend.graft.json', '.blend'):
            file = Path(base + ext)
            file.touch()
            self.assertTrue(costumes.project_issues('1046100', (left,)))
            file.unlink()

    def test_visible_preview_must_match_the_single_indexed_import(self):
        left, _ = self.selection()
        rows = self.preview[BODY]
        for change in (dict(slot_index=False), dict(slot_name='MI_fabric'), dict(mapping_via='name'),
                       dict(preview_hidden=True), dict(preview_ability_weapon=True), dict(mapping_error='missing'),
                       dict(game_rel=self.name_only), dict(material_warning='ambiguous'), dict(hair_swap=True),
                       dict(preview_game_rel=self.paint), dict(material_set_override=True), dict(shared_slots=[{}])):
            with self.subTest(change=change), patch.dict(rows[0], change):
                self.assertTrue(costumes.project_issues('1046100', (left,)))
        rows.append({**rows[0], 'slot_index': 3})
        self.assertTrue(costumes.project_issues('1046100', (left,)))
        rows.clear()
        self.assertTrue(costumes.project_issues('1046100', (left,)))

    def test_saved_material_links_and_metadata_are_separate_from_ordinary_parameter_edits(self):
        left, right = self.selection()
        root = config.get_import_root()
        for base in (config.project_base(self.first), config.project_base_legacy(self.first)):
            file = Path(base+'.json')
            file.parent.mkdir(parents=True, exist_ok=True)
            for key in ('_atelier_material_source', '_atelier_material_parent', '_atelier_private_texture_owners',
                        '_atelier_mod_textures', '_atelier_mod_layout'):
                file.write_text(json.dumps({key: self.paint}))
                self.assertTrue(costumes.project_issues('1046100', (left,)))
            file.write_text(json.dumps({'Exports': [{'ObjectName': 'MI_Silk'}]}))
            self.assertFalse(costumes.project_issues('1046100', (left,)))
            file.unlink()
        project_meta.set_asset_opts(root, self.first, {'custom_textures': {'BaseColor': {'file': 'invalid'}}})
        self.assertTrue(costumes.project_issues('1046100', (left,)))
        self.assertFalse(costumes.project_issues('1046100', (right,)))
        Path(root, '.atelier', 'project.json').write_text('{')
        self.assertTrue(costumes.project_issues('1046100', (right,)))
        with patch.object(jobs, 'checkpoint', side_effect=jobs.Cancelled), self.assertRaises(jobs.Cancelled):
            costumes.project_issues('1046100', (left,))


if __name__ == '__main__':
    unittest.main()
