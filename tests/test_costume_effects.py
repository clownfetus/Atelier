# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Opt-in costume effects. Synthetic stock reader, real form, import and grouping logic."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

_data = TemporaryDirectory(prefix='atelier-costume-effects-')
os.environ['ATELIER_DATA_DIR'] = _data.name
unittest.addModuleCleanup(_data.cleanup)

from atelier import asset_evidence as evidence, config, index, jobs, material_owners
from atelier.asset_records import Asset, Issue, References
from atelier.handlers import assembly, costume_components as costumes, gallery_scene, vfx


MOUNT = 'Marvel/Content/Marvel/'
SKIN = '1234001'
ROOT = 'Characters/1234/1234001/'
ACTOR, SHOW = ROOT+'ActorA', ROOT+'ActorB'
MOVIE = ROOT+'Animations/Intro'
OTHER = ROOT+'Animations/LS_Misleading'
PARTICLES = 'VFX/Particles/Characters/1234/'
GLOW = PARTICLES+'1234001/NS_Glow'
SNOW = PARTICLES+'Movie/1234001/NS_Glow'
UNSEEN = PARTICLES+'Emote/1234001/NS_Glow'
REMOTE = 'VFX/Common/Effect'
GAME_TABLE, LOBBY_TABLE = 'Data/DataTable/MarvelHeroSkinTable', 'Data/DataTable/HeroGallery/UISkinTable'


def field(name, value):
    return {'Name': name, 'Value': value}


def soft(path):
    return {'AssetPath': {'PackageName': '/Game/Marvel/'+path}}


def source(path, *systems, kind='BlueprintGeneratedClass'):
    name = path.rsplit('/', 1)[1] + ('_C' if kind == 'BlueprintGeneratedClass' else '')
    imports = [{'ClassName': 'Class', 'ObjectName': kind}]
    for system in systems:
        imports.extend([{'ObjectName': system.rsplit('/', 1)[1], 'ClassName': 'NiagaraSystem',
                         'OuterIndex': -len(imports)-2},
                        {'ObjectName': '/Game/Marvel/'+system, 'ClassName': 'Package'}])
    exports = [{'ObjectName': name, 'ClassIndex': -1}]
    if kind == 'BlueprintGeneratedClass':
        exports.append({'ObjectName': 'Default__' + name, 'ClassIndex': 1})
    return {'Imports': imports, 'Exports': exports}


class CostumeEffects(unittest.TestCase):
    def setUp(self):
        self.enterContext(config.project_context(self.enterContext(TemporaryDirectory())))
        spec = [field('SkinItemID', 'ps'+SKIN),
                field('SculptSpecs', [{'Value': [field('ChildActor', soft(ACTOR))]}])]
        lobby = [field('SkinItemID', SKIN), field('ShowActorClass', soft(SHOW)),
                 field('SkinLevel', soft('Maps/Lobby/Synthetic'))]
        self.docs = {
            GAME_TABLE: {'Exports': [{'Table': {'Data': [{'Value': [field('SkinSpecs', [{'Value': spec}])]}]}}]},
            LOBBY_TABLE: {'Exports': [{'Table': {'Data': [{'Value': lobby}]}}]},
            ACTOR: source(ACTOR, GLOW, REMOTE, 'Materials/NS_Crystal'),
            SHOW: source(SHOW, GLOW),
            MOVIE: source(MOVIE, SNOW, kind='LevelSequence'),
            OTHER: source(OTHER, SNOW, kind='Material'),
        }
        self.docs[ACTOR]['Imports'][-2]['ClassName'] = 'MaterialInstanceConstant'
        self.generation = 'a' * 64
        self.users = {GLOW: (SHOW, ACTOR), REMOTE: (ACTOR,), SNOW: (MOVIE,), UNSEEN: ()}
        self.references = {}
        self.lookup, self.reads, self.batches = {}, Counter(), []
        self.mount(*self.docs, *self.users, PARTICLES+'12340010/NS_Glow', 'Materials/NS_Crystal')
        self.enterContext(patch.object(index, 'index_lookup', return_value=self.lookup))
        self.enterContext(patch.object(index, 'prefix_entries', side_effect=lambda p: [
            row for key, row in self.lookup.items() if key.startswith(p.lower())]))
        self.enterContext(patch.object(material_owners, 'installation',
                                       return_value=('', (), (('Test.utoc', 1, 1, (1, 2, 3)),))))
        self.enterContext(patch.object(material_owners, 'stock', return_value=None))
        self.enterContext(patch.object(evidence, '_manifest', side_effect=lambda *_: self.generation))
        self.enterContext(patch.object(evidence, '_read_assets', side_effect=self.assets))
        self.enterContext(patch.object(evidence, 'references_many', side_effect=self.reverse))
        self.enterContext(patch.object(costumes, '_unpack_stock', side_effect=self.unpack))
        self.enterContext(patch.object(gallery_scene, '_decode_package',
                                       side_effect=lambda path, _: self.docs[path.read_text()]))
        evidence.invalidate()
        self.addCleanup(evidence.invalidate)

    def mount(self, *paths):
        for path in paths:
            self.lookup[path.lower()+'.uasset'] = (path+'.uasset', 'Test.utoc', MOUNT)

    def reverse(self, paths, generation):
        self.batches.append(tuple(paths))
        return {path: self.references.get(path, References(path, generation, self.users.get(path, ()), 'complete'))
                for path in paths}

    def assets(self, store, paths):
        return tuple(Asset(path, MOUNT, 'Test.utoc', f'{i:016x}', 'd'*64)
                     for i, path in enumerate(sorted(paths))), []

    def unpack(self, container, paths, output):
        for path in paths:
            self.reads[path] += 1
            file = output / MOUNT / (path + '.uasset')
            file.parent.mkdir(exist_ok=True, parents=True)
            file.write_text(path)

    def scan(self, **kwargs):
        result = assembly.costume_effects(SKIN, **kwargs)
        json.dumps(result, allow_nan=False)
        return result

    def test_actor_and_sequence_proof_comes_from_tables_and_exact_classed_imports(self):
        result = self.scan()
        self.assertEqual((result['total'], result['eligible'], result['outcome']), (4, 0, 'complete'))
        groups = {(g['context'], tuple(g['sources'])): g for g in result['groups']}
        self.assertEqual(set(groups), {('actor', (ACTOR, SHOW)), ('actor', (ACTOR,)),
                                       ('sequence', (MOVIE,)), ('unobserved', ())})
        actor = groups['actor', (ACTOR, SHOW)]
        self.assertEqual(actor['forms'], ['gameplay', 'lobby'])
        item, = actor['effects']
        self.assertEqual((item['class'], item['game_rel'], item['confidence']), ('NiagaraSystem', GLOW, 'verified'))
        self.assertIn('SculptSpecs', json.dumps(item['proof']))
        self.assertIn('ShowActorClass', json.dumps(item['proof']))
        self.assertIn('Imports[1]', json.dumps(item['proof']))
        self.assertEqual(groups['actor', (ACTOR,)]['effects'][0]['game_rel'], REMOTE)
        self.assertEqual(groups['sequence', (MOVIE,)]['effects'][0]['game_rel'], SNOW)
        self.assertEqual(groups['sequence', (MOVIE,)]['forms'], [])
        unknown, = groups['unobserved', ()]['effects']
        self.assertEqual((unknown['game_rel'], unknown['confidence']), (UNSEEN, 'candidate'))
        self.assertEqual(len(self.batches), 1)
        self.assertTrue(set(self.users) <= set(self.batches[0]))
        self.assertEqual(self.reads, Counter([GAME_TABLE, LOBBY_TABLE, ACTOR, SHOW, MOVIE]))
        for group in result['groups']:
            self.assertTrue(group['reason'])
            for effect in group['effects']:
                self.assertEqual(effect['action'], 'block')
                self.assertTrue(effect['reason'])

    def test_mixed_importers_stay_in_separate_contexts_without_inflating_total(self):
        self.users[SNOW] = (ACTOR, MOVIE, OTHER)
        self.docs[ACTOR] = source(ACTOR, GLOW, REMOTE, SNOW)
        result = self.scan()
        self.assertEqual(result['total'], 4)
        self.assertEqual({(g['context'], tuple(g['sources'])) for g in result['groups']
                          if SNOW in {e['game_rel'] for e in g['effects']}},
                         {('actor', (ACTOR,)), ('sequence', (MOVIE,)), ('other', (OTHER,))})

    def test_partial_users_and_shadowed_or_wrong_class_imports_cannot_prove_an_actor(self):
        issue = Issue('unavailable', UNSEEN, 'Unreadable package.', 'Refresh.')
        gen = evidence.generation()
        self.references[UNSEEN] = References(UNSEEN, gen, (), 'partial', (issue,))
        self.docs[ACTOR]['Imports'][1]['ObjectName'] = 'Other'
        self.docs[SHOW]['Imports'][1]['ClassName'] = 'Texture2D'
        self.docs[MOVIE]['Imports'][2]['ObjectName'] = '/Game/Marvel/'+SNOW.lower()
        result = self.scan()
        self.assertEqual(result['outcome'], 'partial')
        self.assertEqual({effect['game_rel'] for g in result['groups'] if g['context'] == 'unknown'
                          for effect in g['effects']}, {GLOW, SNOW, UNSEEN})
        self.assertTrue(all(i['path'] and i['reason'] and i['recovery'] for i in result['issues']))
        for path in (GLOW, UNSEEN, SNOW):
            with self.assertRaises(ValueError):
                self.scan(inspect=path)
        self.assertFalse(set(self.reads) & set(self.users))

    def test_no_caller_selected_probe_or_galacta_scope(self):
        forbidden = 'ProjectGalacta/VFX/NS_Custom'
        self.docs[SHOW] = source(SHOW, GLOW, forbidden)
        self.mount(forbidden)
        for path in (SNOW, GLOW.lower(), GLOW+'.uasset', '../NS_Wrong', forbidden, {}, ''):
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.scan(inspect=path)
        self.assertNotIn(forbidden, json.dumps(self.scan()))
        self.assertNotIn(forbidden, self.reads)
        for skin in ('../1234001','１２３４００１',1234001):
            with self.assertRaises(ValueError):
                assembly.costume_effects(skin)

    def test_one_builder_ordered_output_and_no_project_or_generation_leak(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: self.scan(), range(8)))
        self.assertTrue(all(result == results[0] for result in results))
        self.assertEqual(len(self.batches), 1)
        self.assertEqual(max(self.reads.values()), 1)
        results[0]['groups'].clear()
        self.assertEqual(self.scan(), results[-1])
        self.generation = 'b' * 64
        self.users[UNSEEN] = (OTHER,)
        self.docs[OTHER] = source(OTHER, UNSEEN, kind='LevelSequence')
        updated = self.scan()
        self.assertEqual(len(self.batches), 2)
        self.assertNotEqual(updated['generation'], results[-1]['generation'])
        self.assertNotIn('unobserved', {g['context'] for g in updated['groups']})
        evidence.invalidate()
        self.assertEqual(updated, self.scan())
        self.assertEqual(len(self.batches), 3)

    def test_cancelled_or_stale_build_is_never_reused(self):
        cancelled = threading.Event()
        def cancel(*args):
            cancelled.set()
            return self.reverse(*args)
        with patch.object(evidence, 'references_many', side_effect=cancel), jobs.cancellation_scope(cancelled):
            with self.assertRaises(jobs.Cancelled):
                self.scan()
        self.references[GLOW] = References(GLOW, 'old generation', (ACTOR,), 'complete')
        stale = self.scan()
        self.assertEqual((stale['outcome'], stale['groups']), ('stale', []))
        self.references.clear()
        self.assertEqual(self.scan()['outcome'], 'complete')
        self.assertEqual(len(self.batches), 3)

    def test_actor_import_disagrees_with_header(self):
        self.users[GLOW] = (SHOW,)
        result = self.scan()
        self.assertEqual(result['outcome'], 'partial')
        self.assertIn('effect_mismatch', {i['code'] for i in result['issues']})
        with self.assertRaises(ValueError):
            self.scan(inspect=GLOW)

    def test_actor_table_row_without_the_declared_actor_class_and_false_sequence(self):
        self.docs[ACTOR] = source(ACTOR, GLOW, REMOTE, kind='Material')
        self.docs[MOVIE]['Imports'][0]['ClassName'] = 'Texture2D'
        result = self.scan()
        self.assertEqual(result['outcome'], 'partial')
        self.assertNotIn('sequence', {group['context'] for group in result['groups']})
        self.assertEqual([g['forms'] for g in result['groups'] if g['context'] == 'actor'], [['lobby']])
        with self.assertRaises(ValueError):
            self.scan(inspect=GLOW)

    def test_no_foreign_mount_or_unverified_subobject_inspection(self):
        self.lookup[GLOW.lower()+'.uasset'] = (GLOW+'.uasset', 'Test.utoc', 'Marvel/Content/Marvel_LQ/')
        self.docs[ACTOR]['Imports'][3]['OuterIndex'] = -8
        self.docs[ACTOR]['Imports'].append({'ObjectName': 'Outer', 'OuterIndex': -5})
        self.users[REMOTE] = (ACTOR,)
        result = self.scan()
        self.assertEqual(result['outcome'], 'partial')
        self.assertFalse([g for g in result['groups'] if g['context'] == 'actor'])
        self.assertNotIn(REMOTE, json.dumps(result))
        with self.assertRaises(ValueError):
            self.scan(inspect=GLOW)

    def test_forbidden_reverse_source_is_never_extracted(self):
        custom = 'ProjectGalacta/VFX/NS_Custom'
        self.mount(custom)
        self.users[SNOW] = (MOVIE, custom)
        result = self.scan()
        self.assertNotIn(custom, self.reads)
        self.assertEqual(result['outcome'], 'partial')

    def test_selected_surface_keeps_distinct_package_spellings(self):
        case = source(ACTOR, GLOW, GLOW.lower())
        result = assembly.effect_references(case, ACTOR)
        self.assertEqual([effect['game_rel'] for effect in result], [GLOW, GLOW.lower()])
        self.assertFalse(self.batches or self.reads)

    def test_generic_object_imports_verify_only_the_package_until_the_target_is_read(self):
        for actor in (ACTOR, SHOW):
            self.docs[actor]['Imports'][1].update(ClassName='Object', ObjectName='Export_31')
        self.docs[ACTOR]['Imports'][3].update(ClassName='Object', ObjectName='Export_99')
        result = self.scan()
        self.assertEqual(result['total'], 3, 'Generic imports outside the candidate search include unrelated assets')
        actors = [g for g in result['groups'] if g['context'] == 'actor']
        self.assertEqual(len(actors), 1, 'One exact actor package context must survive generic object imports')
        actor, = actors
        effect, = actor['effects']
        self.assertEqual(actor['forms'], ['gameplay', 'lobby'])
        self.assertEqual((effect['confidence'], effect['class'], effect['object_confidence']),
                         ('verified', None, 'unknown'))
        self.assertEqual({p['source_class'] for p in effect['proof']}, {'BlueprintGeneratedClass'})
        self.assertIn('Export_31', json.dumps(effect['proof']))
        self.assertIn('Imports[2]', json.dumps(effect['proof']))
        self.assertNotIn(GLOW, self.reads)
        self.fixture([[1, .5, 0, 1]], [['A.Glow']])
        self.assertEqual(self.inspect()['class'], 'NiagaraSystem')
        self.assertEqual(self.reads[GLOW], 1)

    def test_inspection_rejects_duplicate_or_wrong_class_targets_before_curve_reads(self):
        self.fixture([[1, .5, 0, 1]], [['A.Glow']])
        target = self.docs[GLOW]
        target['Exports'].append(target['Exports'][-1])
        self.assertFalse(self.scan(inspect=GLOW)['ok'])
        target['Exports'].pop()
        target['Imports'][-1]['ClassName'] = 'Texture2D'
        self.assertFalse(self.scan(inspect=GLOW)['ok'])
        self.assertFalse(vfx.uat.called)

    def test_limits_and_failures_are_explicit_and_retryable(self):
        with patch.object(assembly, '_MAX_SYSTEMS', 2):
            result = self.scan()
            self.assertEqual(result['outcome'], 'failed')
            self.assertEqual(result['issues'][0]['code'], 'limit')
            self.assertTrue(result.get('error'))
            self.assertFalse(self.batches)
        self.assertEqual(self.scan()['outcome'], 'complete')

    def fixture(self, samples, names, channels=4):
        # Mirror UAssetTool's zero-based export indices and Unreal's 1-based references.
        self.native = {'exports': [], 'totalExports': len(names)+2}
        entries, exports = [], []
        kind = 'NiagaraDataInterfaceColorCurve' if channels == 4 else 'NiagaraDataInterfaceCurve'
        for i, labels in enumerate(names):
            name = f'Curve_{i}'
            self.native['exports'].append({'exportIndex': i, 'channels': channels, 'classType': kind, 'name': name,
                                           'shaderLut': {'samples': samples, 'sampleCount': len(samples),
                                                         'floatCount': len(samples)*channels, 'minTime': 0, 'maxTime': 2}})
            exports.append({'ObjectName': name, 'ClassIndex': -1, 'OuterIndex': len(names)+1})
            entries.extend({'Value': [field('Name', label), field('ResolvedDataInterface', i+1)]}
                           for label in labels)
        exports.append({'ObjectName': 'Update', 'OuterIndex': len(names)+2,
                        'Data': [field('ResolvedDataInterfaces', entries)]})
        exports.append({'ObjectName': 'Sparks', 'OuterIndex': 0})
        exports.append({'ObjectName': 'NS_Glow', 'ClassIndex': -2, 'OuterIndex': 0})
        self.docs[GLOW] = {'Exports': exports, 'Imports': [{'ObjectName': kind, 'ClassName': 'Class'},
                                                          {'ObjectName': 'NiagaraSystem', 'ClassName': 'Class'}]}
        def reader(args):
            self.assertEqual(args[0], 'niagara_details')
            self.assertEqual(Path(args[1]).read_text(), GLOW)
            return SimpleNamespace(returncode=0, stdout=json.dumps(self.native), stderr='')
        self.enterContext(patch.object(vfx, 'uat', side_effect=reader))

    def inspect(self):
        result = self.scan(inspect=GLOW)
        self.assertIn('inspection', result, 'Missing per-binding exclusion evidence')
        detail = result['inspection']
        self.assertEqual((detail['game_rel'], detail['eligible']), (GLOW, 0))
        for group in detail['groups']:
            for binding in group['bindings']:
                self.assertEqual(binding['action'], 'block')
                self.assertTrue(binding['reasons'])
                self.assertEqual(len(binding['codes']), len(binding['reasons']))
        return detail

    def test_preview_loses_middle_alpha_and_cannot_authorise_mixed_clones(self):
        samples = [[2, 1, .25, int(i == 16)] for i in range(33)]
        rebuilt = vfx._rebuild_lut(vfx._downsample(samples, 16), 33, 4)
        self.assertEqual((samples[16][3], rebuilt[16*4+3]), (1, 0))
        self.fixture(samples, [['Glow.ColorScale', 'Glow.TeamColor'], []])
        group, = self.inspect()['groups']
        self.assertEqual((group['channels'], group['time_range'], group['sample_count']), (4, [0, 2], 33))
        self.assertEqual(group['lossy_channels'], [3])
        self.assertEqual(len(group['samples_sha256']), 64)
        named, unbound = group['bindings']
        self.assertEqual((named['export_index'], unbound['export_index']), (0, 1))
        self.assertEqual(named['names'], ['Glow.ColorScale', 'Glow.TeamColor'])
        self.assertEqual(named['class'], 'NiagaraDataInterfaceColorCurve')
        self.assertIn('ResolvedDataInterfaces', json.dumps(named['uses']))
        self.assertEqual(named['owner'], ['Update', 'Sparks'])
        self.assertTrue({'team', 'mixed', 'preview_loss', 'hdr'} <= set(named['codes']))
        self.assertTrue({'unbound', 'mixed', 'preview_loss'} <= set(unbound['codes']))
        self.assertFalse(Path(vfx.vfx_sidecar(GLOW)).exists())
        self.assertEqual(self.reads[GLOW], 1)

    def test_hdr_grey_classified_as_colour_is_still_excluded(self):
        grey = [[2, 2, 2, 1]]
        self.assertEqual(vfx._classify(4, grey)[0], 'color')
        self.fixture(grey, [['Emitter.FriendlyCosmeticRGB']])
        group, = self.inspect()['groups']
        member, = group['bindings']
        self.assertTrue({'neutral', 'hdr', 'purpose'} <= set(member['codes']))

    def test_vector_and_protected_uses_are_reported_for_every_clone(self):
        self.fixture([[1, .3, 0], [2, .25, .2]], [['Ice.Intensity'], ['Ice.EnemyTint', 'Ice.Opacity', 'Ice.Scale']], 3)
        first, second = self.inspect()['groups'][0]['bindings']
        self.assertTrue({'intensity', 'vector', 'mixed'} <= set(first['codes']))
        self.assertTrue({'team', 'opacity', 'scale', 'vector', 'mixed'} <= set(second['codes']))

    def test_sidecars_are_read_fresh_without_entering_the_stock_cache(self):
        self.fixture([[1, 0, 0, 1]], [['Emitter.Color']])
        self.assertEqual(self.inspect()['sidecar'], 'absent')
        file = Path(vfx.vfx_sidecar(GLOW))
        file.parent.mkdir(parents=True, exist_ok=True)
        edit = dict(export_indices=[0], channels=4, sample_count=1, stops=[[2, 1, 0, .3]])
        file.write_text(json.dumps({'vfx_edits': [edit]}))
        self.assertEqual(self.inspect()['sidecar'], 'saved')
        for value in (dict(edit, export_indices=[0, 99]), dict(edit, channels=3),
                      dict(edit, stops=[[2, 0, 1, .5]]*4097), dict(edit, sample_count=999)):
            file.write_text(json.dumps({'vfx_edits': [value]}))
            before = file.read_bytes()
            inspection = self.inspect()
            self.assertEqual((inspection['sidecar'], inspection['outcome']), ('incompatible', 'partial'))
            self.assertIn('sidecar', inspection['groups'][0]['bindings'][0]['codes'])
            self.assertEqual(file.read_bytes(), before)
        file.write_text('{')
        self.assertEqual(self.inspect()['sidecar'], 'incompatible')
        with config.project_context(self.enterContext(TemporaryDirectory())):
            self.assertEqual(self.inspect()['sidecar'], 'absent')
        self.assertEqual(self.reads[GLOW], 1)

    def test_unsupported_and_ambiguous_native_data_are_never_silently_merged(self):
        self.fixture([[1, .2, .5, 1]], [['A.Color'], ['A.Color'], ['A.Color']])
        a, b, c = self.native['exports']
        b['shaderLut']['maxTime'] = 0
        c['shaderLut']['samples'] = [[1e80, .2, .5, 1]]
        inspection = self.inspect()
        self.assertEqual(inspection['outcome'], 'partial')
        self.assertEqual(inspection['unsupported_exports'][0]['export_index'], 2)
        self.assertEqual([g['export_indices'] for g in inspection['groups']], [[0], [1]])
        self.assertIn('timing', inspection['groups'][1]['bindings'][0]['codes'])
        a['shaderLut']['samples'] = [[float('nan'), 1, 1, 1]]
        b['shaderLut']['floatCount'] = 5
        self.assertEqual(len(self.inspect()['unsupported_exports']), 3)

    def test_mismatched_export_and_duplicate_script_uses_never_claim_a_complete_match(self):
        self.fixture([[1, .5, .25, 1]], [['A.Glow', 'A.Glow']])
        self.native['exports'][0]['name'] = 'AnotherCurve'
        inspection = self.inspect()
        self.assertEqual(inspection['outcome'], 'partial')
        binding, = inspection['groups'][0]['bindings']
        self.assertEqual(len(binding['uses']), 2)
        self.assertTrue({'mixed', 'class'} <= set(binding['codes']))

    def test_generation_change_during_a_full_lut_read_never_returns_stale_evidence(self):
        self.fixture([[1, 0, 0, 1]], [['A.Glow']])
        def invalidate(_args):
            evidence.invalidate()
            return SimpleNamespace(returncode=0, stdout=json.dumps(self.native))
        with patch.object(vfx, 'uat', side_effect=invalidate):
            stale = self.scan(inspect=GLOW)
        self.assertEqual((stale['outcome'], stale['total']), ('stale', 0))
        self.assertNotIn('inspection', stale)
        self.assertEqual(self.inspect()['outcome'], 'complete')
        self.assertEqual(self.reads[GLOW], 2)


if __name__ == '__main__':
    unittest.main()
