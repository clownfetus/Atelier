# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Real VFX readers/sidecars/export operations; native decoding is an explicit fixture."""
import atexit
import copy
from contextlib import ExitStack
import json
import os
from pathlib import Path
import sys
import struct
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
_data = tempfile.TemporaryDirectory(prefix='atelier-motionboard-')
os.environ['ATELIER_DATA_DIR'] = _data.name
from atelier import config as C
from atelier.handlers import vfx as V
from motionboard_fixtures import ASSET, details, bindings
atexit.register(_data.cleanup)


class MotionboardTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='atelier-motionboard-case-')
        self.root = Path(self.temp.name).resolve()
        self.project = self.root/'project'; self.project.mkdir()
        self.cache = self.root/'cache'; self.cache.mkdir()
        self.base = self.root/'original'/Path(ASSET).name
        self.base.parent.mkdir(); self.base.with_suffix('.uasset').write_bytes(b'original cooked package')
        self.base.with_suffix('.uexp').write_bytes(b'original untouched payload')
        self.native = details(); self.payload = None; self.written = None
        self.stack = ExitStack()
        self.stack.enter_context(C.project_context(str(self.project)))
        self.stack.enter_context(patch.object(V, '_CACHE', str(self.cache)))
        self.stack.enter_context(patch.object(V, '_ensure_extracted', return_value=str(self.base)))
        self.label_reader = V._vfx_labels
        self.stack.enter_context(patch.object(V, '_vfx_labels', return_value=bindings()))
        self.stack.enter_context(patch.object(V, 'pak_game_path', side_effect=lambda gr:'Marvel/Content/Marvel/'+gr))
        self.tool = self.stack.enter_context(patch.object(V, 'uat', side_effect=self.uat))

    def tearDown(self):
        self.stack.close(); self.temp.cleanup()

    def uat(self, args):
        if args[0] == 'niagara_details':
            data = self.native if Path(args[1]) == self.base.with_suffix('.uasset') else self.written
            return SimpleNamespace(returncode=0, stdout=json.dumps(data), stderr='')
        if args[0] == 'niagara_edit':
            self.payload = json.loads(Path(args[args.index('--edits-file')+1]).read_text())
            self.written = copy.deepcopy(self.native)
            payload = {e['exportIndex']: e['flatLut'] for e in self.payload}
            for export in self.written['exports']:
                if export['exportIndex'] in payload:
                    flat, n = payload[export['exportIndex']], export['channels']
                    export['shaderLut']['samples'] = [flat[i:i+n] for i in range(0, len(flat), n)]
            Path(args[args.index('--output')+1]).write_bytes(b'edited package')
            return SimpleNamespace(returncode=0, stdout='', stderr='')
        self.fail('Unexpected native command: '+args[0])

    def path(self):
        return Path(V.vfx_sidecar(ASSET))

    def group(self, index=0):
        group = V.read_vfx(ASSET)['groups'][index]
        return {key: copy.deepcopy(group[key]) for key in ('export_indices','stops','sample_count','channels')}

    def test_reader_retains_pristine_lut_bindings_dimensions_and_unsupported_exports(self):
        result = V.read_vfx(ASSET)
        self.assertEqual(len(result['groups']), 6)
        color = result['groups'][0]
        self.assertEqual(color['export_indices'], [1,2])
        self.assertEqual(color['original_samples'], self.native['exports'][0]['shaderLut']['samples'])
        self.assertEqual(color['time_range'], [0,1])
        self.assertEqual(color['bindings'][0]['names'], ['Sparks.ScaleColor.ColorScale'])
        self.assertEqual(color['bindings'][1]['source'], 'owner')
        self.assertEqual(color['classification_source'], 'samples')
        self.assertFalse(color['has_saved_edit'])
        self.assertEqual(result['unsupported_exports'][0]['export_index'], 8)
        self.assertFalse(self.path().exists())

    def test_grouping_never_merges_differences_outside_preview_stops(self):
        samples = [[i/39] for i in range(40)]
        a = {'exportIndex':20,'channels':1,'shaderLut':{'sampleCount':40,'floatCount':40,'samples':samples}}
        b = copy.deepcopy(a); b['exportIndex']=21; b['shaderLut']['samples'][1][0]=.123456789
        self.native['exports']=[a,b]
        self.assertEqual(V._downsample(a['shaderLut']['samples'],16), V._downsample(b['shaderLut']['samples'],16))
        self.assertEqual(len(V.read_vfx(ASSET)['groups']),2)

    def test_editing_handles_sample_exact_uniform_lut_positions(self):
        stops=V._downsample([[0],[0],[1],[0]],3)
        self.assertEqual(stops,[[0],[.5],[0]])

    def test_bindings_preserve_all_named_uses_and_cache_matches_source(self):
        def entry(name):
            return {'Value':[{'Name':'Name','Value':name},{'Name':'ResolvedDataInterface','Value':1}]}
        document={'Exports':[{'ObjectName':'Curve','OuterIndex':2},
                            {'ObjectName':'UpdateScript','OuterIndex':3,'Data':[{'Name':'ResolvedDataInterfaces','Value':[
                                entry('Emitter.ScaleColor.ColorScale'),entry('Emitter.ScaleColor.AlphaScale')]}]},
                            {'ObjectName':'Emitter','OuterIndex':0}]}
        def to_json(args):
            Path(args[3],Path(ASSET).name+'.json').write_text(json.dumps(document))
            return SimpleNamespace(returncode=0,stdout='',stderr='')
        with patch.object(V,'uat',side_effect=to_json) as tool:
            first=self.label_reader(ASSET,str(self.base),metadata=True)
            self.assertEqual(first[0]['source'],'binding')
            self.assertEqual(first[0]['names'],['Emitter.ScaleColor.ColorScale','Emitter.ScaleColor.AlphaScale'])
            self.assertEqual(first[1]['source'],'owner')
            self.assertEqual(self.label_reader(ASSET,str(self.base))[0],'Emitter · ScaleColor · ColorScale')
            self.assertEqual(tool.call_count,1)
            self.base.with_suffix('.uasset').write_bytes(b'updated source package')
            self.label_reader(ASSET,str(self.base),metadata=True)
            self.assertEqual(tool.call_count,2)

    def test_timeline_math_and_preview_binding_contract(self):
        test=Path(__file__).with_name('motionboard_data_checks.js')
        result=subprocess.run(['node',str(test)],capture_output=True,text=True,timeout=15)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)

    def test_save_reads_stock_once_per_request_and_export_reopens_staged_file(self):
        self.spike()
        group = self.group()
        for red in (4, 6):
            group['stops'][0][0] = red
            self.tool.reset_mock()
            saved = V.save_vfx(ASSET, [group])
            self.assertEqual([c.args[0][0] for c in self.tool.call_args_list], ['niagara_details'])
            self.assertEqual(saved, V.read_vfx(ASSET))
            self.assertTrue(saved['groups'][0]['has_saved_edit'])
        self.tool.reset_mock()
        V.stage_vfx(str(self.root/'stage'), ASSET)
        commands = [c.args[0] for c in self.tool.call_args_list]
        self.assertEqual([cmd[0] for cmd in commands], ['niagara_details', 'niagara_edit', 'niagara_details'])
        self.assertNotEqual(commands[0][1], commands[2][1])
        self.assertEqual(V.save_vfx(ASSET, []), V.read_vfx(ASSET, original=True))

    def test_save_refuses_source_or_mapping_changes_during_decode(self):
        group = self.group()
        group['stops'][0][0] = 4
        mapping = self.root/'test.usmap'
        mapping.write_bytes(b'mapping')
        with patch.object(V, 'USMAP', str(mapping)):
            for file in (self.base.with_suffix('.uexp'), self.base.with_suffix('.ubulk'), mapping):
                def replace(args):
                    result = self.uat(args)
                    file.write_bytes(b'changed')
                    return result
                with self.subTest(file=file), patch.object(V, 'uat', side_effect=replace):
                    with self.assertRaisesRegex(ValueError, 'changed'):
                        V.save_vfx(ASSET, [group])
                    self.assertFalse(self.path().exists())

    def test_saved_edits_overlay_without_replacing_game_reference_or_losing_precision(self):
        group=self.group(); group['stops'][2][0]=.123456789
        V.save_vfx(ASSET,[group])
        result=V.read_vfx(ASSET)['groups'][0]
        self.assertEqual(result['stops'][2][0],.123456789)
        self.assertEqual(result['original_stops'][2][0],.5)
        self.assertTrue(result['has_saved_edit'])
        self.assertEqual(V.read_vfx(ASSET,original=True)['groups'][0]['stops'][2][0],.5)
        self.assertEqual(set(json.loads(self.path().read_text())['vfx_edits'][0]), {'export_indices','stops','sample_count','channels'})

    def test_timeline_edits_use_existing_lut_rebuilder_and_only_changed_exports(self):
        group=self.group(); group['stops'][1]=[4,.3,.2,.15]
        V.save_vfx(ASSET,[group])
        V.stage_vfx(str(self.root/'stage'),ASSET)
        expected=V._rebuild_lut(group['stops'],group['sample_count'],group['channels'])
        self.assertEqual([p['exportIndex'] for p in self.payload],[1,2])
        self.assertTrue(all(p['flatLut']==expected for p in self.payload))
        self.assertEqual(len(expected),group['sample_count']*4)

    def spike(self):
        self.native['exports'] = self.native['exports'][:1]
        lut = self.native['exports'][0]['shaderLut']
        samples = [[2, -0.0 if i == 16 else 1, .25, int(i == 16)] for i in range(33)]
        lut.update(sampleCount=33, floatCount=132, samples=samples)
        return samples

    def test_only_changed_channels_are_resampled_in_the_native_payload(self):
        original = self.spike()
        group = self.group()
        group['stops'][0][0] = 4
        group['mask'] = [1, 2, 3]  # Client masks must not select columns.
        V.save_vfx(ASSET, [group])
        before = self.path().read_bytes()
        V.stage_vfx(str(self.root/'stage'), ASSET)
        edit, = self.payload
        self.assertEqual(edit['exportIndex'], 1)
        values = edit['flatLut']
        self.assertEqual(len(values), 132)
        for i, row in enumerate(original):
            self.assertEqual(struct.pack('<3f', *values[4*i+1:4*i+4]), struct.pack('<3f', *row[1:]))
            self.assertEqual(values[4*i], 2 + max(0, 2 - i*30/32))
        self.assertEqual(self.path().read_bytes(), before)
        self.assertNotIn('mask', json.loads(before)['vfx_edits'][0])
        self.assertEqual(V.read_vfx(ASSET)['groups'][0]['stops'][0][0], 4)
        group['stops'][0][3] = .5
        V.save_vfx(ASSET, [group])
        V.stage_vfx(str(self.root/'second'), ASSET)
        self.assertEqual(self.payload[0]['flatLut'][3], .5, 'An intentional alpha edit must still be applied')
        group['stops'][0][3] = 0
        V.save_vfx(ASSET, [group])
        V.stage_vfx(str(self.root/'restored'), ASSET)
        self.assertEqual(self.payload[0]['flatLut'][4*16+3], 1)
        V.save_vfx(ASSET, [])
        self.assertNotIn('_atelier_vfx_luts', json.loads(self.path().read_text()))
        self.payload = None
        V.stage_vfx(str(self.root/'all'), ASSET)
        self.assertIsNone(self.payload)

    def test_stale_or_forged_protection_never_rebuilds_a_lossy_curve(self):
        self.spike()
        group = self.group()
        group['stops'][0][0] = 4
        V.save_vfx(ASSET, [group])
        before = self.path().read_bytes()
        source = self.native['exports'][0]
        changed = copy.deepcopy(source['shaderLut']['samples'])
        changed[16][3] = .5
        for where, value in ((source['shaderLut'], dict(samples=changed)), (source['shaderLut'], dict(maxTime=3)),
                             (source, dict(name='Replaced')), (source, dict(classType='AnotherClass'))):
            with self.subTest(changed=list(value)), patch.dict(where, value):
                with self.assertRaises(ValueError):
                    V.stage_vfx(str(self.root/'stage'), ASSET)
                with self.assertRaises(ValueError):
                    V.save_vfx(ASSET, [group])
                self.assertEqual(self.path().read_bytes(), before)
        for case in ('missing', 'malformed', 'stops', 'unknown'):
            document = json.loads(before)
            if case == 'missing':
                document.pop('_atelier_vfx_luts', None)
            elif case == 'malformed':
                document['_atelier_vfx_luts'] = {'version': True, 'groups': []}
            elif case == 'stops':
                document['vfx_edits'][0]['stops'][0][0] = 1.25
            else:
                document.setdefault('_atelier_vfx_luts', {})['extra'] = 'ignore me'
            self.path().write_text(json.dumps(document))
            with self.subTest(case=case), self.assertRaises(ValueError):
                V.stage_vfx(str(self.root/'stage'), ASSET)
        self.assertIsNone(self.payload)

    def test_ambiguous_clones_timing_and_controls_fail_before_saving(self):
        self.spike()
        group = self.group()
        group['stops'][1][0] = 3
        lut = self.native['exports'][0]['shaderLut']
        for bad in (dict(minTime=1), dict(minTime=None), dict(maxTime=float('nan')), dict(floatCount=133),
                    dict(samples=[[1e45, 1, 1, 1]]*33)):
            with self.subTest(bad=list(bad)), patch.dict(lut, bad), self.assertRaises(ValueError):
                V.save_vfx(ASSET, [group])
        for stops in (group['stops'][:-1], group['stops']*257):
            with self.subTest(stops=len(stops)), self.assertRaises(ValueError):
                V.save_vfx(ASSET, [dict(group, stops=stops)])
        extra = copy.deepcopy(self.native['exports'][0])
        self.native['exports'].append(extra)
        with self.assertRaises(ValueError):
            V.save_vfx(ASSET, [group])
        extra.update(exportIndex=2, name='AnotherClone')
        for indices in ([1], [1, 2]):
            with self.subTest(indices=indices), self.assertRaises(ValueError):
                V.save_vfx(ASSET, [dict(group, export_indices=indices)])
        self.assertFalse(self.path().exists())

    def test_manual_numbered_clones_preserve_untouched_channels_without_inferred_bindings(self):
        samples = self.spike()
        first = self.native['exports'][0]
        first.update(name='Colour', outerIndex=4)
        second = copy.deepcopy(first)
        second.update(exportIndex=2)
        self.native['exports'].append(second)
        for i, row in enumerate(samples):
            row[2] = second['shaderLut']['samples'][i][2] = float(i == 16)
        kind = first['classType']
        document = {'Imports': [{'ObjectName': kind}], 'Exports': [
            {}, {'ObjectName': 'Colour_0', 'OuterIndex': 4, 'ClassIndex': -1},
            {'ObjectName': 'Colour_1', 'OuterIndex': 4, 'ClassIndex': -1},
            {'ObjectName': 'UpdateScript', 'OuterIndex': 0}]}

        def tool(args):
            if args[0] != 'to_json':
                return self.uat(args)
            Path(args[3], Path(ASSET).name+'.json').write_text(json.dumps(document))
            return SimpleNamespace(returncode=0)

        with patch.object(V, 'uat', side_effect=tool), patch.object(V, '_vfx_labels', self.label_reader):
            group = self.group()
            group['stops'][8][0] = 3
            group['stops'][8][3] = .25
            with self.assertRaises(ValueError):
                V.save_vfx(ASSET, [dict(group, export_indices=[1])])
            with self.assertRaises(ValueError):
                V.protect_vfx_luts(ASSET, {'vfx_edits': [group]}, V.read_vfx(ASSET)['groups'])
            V.save_vfx(ASSET, [group])
            prior = self.path().read_bytes()
            self.assertEqual(json.loads(prior)['_atelier_vfx_luts']['groups'][0]['changed'], [0, 3])
            detail = V.inspect_sidecar(V.inspect_bindings(ASSET, document, str(self.base)))
            self.assertEqual((detail['sidecar'], detail['eligible'], detail['action']), ('saved', 0, 'block'))
            V.stage_vfx(str(self.root/'stage'), ASSET)
            self.assertEqual([p['exportIndex'] for p in self.payload], [1, 2])
            for entry in self.payload:
                flat = entry['flatLut']
                for i, row in enumerate(samples):
                    self.assertEqual(struct.pack('<2f', *flat[4*i+1:4*i+3]), struct.pack('<2f', *row[1:3]))
                self.assertGreater(flat[4*17], 2)
                self.assertGreater(flat[4*17+3], 0)
            for key, value in [('ObjectName', 'Colour_0'), ('ObjectName', 'Colour_9'),
                               ('OuterIndex', 3), ('ClassIndex', -2)]:
                with self.subTest(key=key, value=value), patch.dict(document['Exports'][2], {key: value}):
                    with patch.object(V, '_CACHE', str(self.cache/(key+str(value)))):
                        with self.assertRaises(ValueError):
                            V.stage_vfx(str(self.root/'changed'), ASSET)
                        with self.assertRaises(ValueError):
                            V.save_vfx(ASSET, [group])
                        self.assertEqual(self.path().read_bytes(), prior)

    def test_legacy_lossy_edit_is_preserved_and_requires_an_explicit_restore(self):
        self.spike()
        group = self.group()
        group['stops'][1][0] = 3
        legacy = Path(C.project_base_legacy(ASSET)+'.json')
        old = json.dumps({'vfx_edits': [group], 'comment': 'keep this'}).encode()
        legacy.write_bytes(old)
        with self.assertRaises(ValueError):
            V.stage_vfx(str(self.root/'stage'), ASSET)
        with self.assertRaises(ValueError):
            V.save_vfx(ASSET, [group])
        self.assertEqual(legacy.read_bytes(), old)
        self.assertFalse(self.path().exists())
        self.assertIsNone(self.payload)
        V.reset_vfx(ASSET)
        self.assertFalse(legacy.exists())
        V.save_vfx(ASSET, [group])
        V.stage_vfx(str(self.root/'stage'), ASSET)
        self.assertEqual(self.payload[0]['flatLut'][4*16+3], 1)

    def test_bulk_rgb_retains_the_protected_sample_and_rechecks_its_source_before_publish(self):
        from atelier import bulk
        original = self.spike()
        spec = dict(operation='multiply', scope='rgb', factor=1.5)
        plan = bulk.preview([ASSET], spec)
        self.assertEqual(plan['changed_assets'], 1)
        self.assertFalse(self.path().exists())
        original[16][3] = .1
        with self.assertRaises(ValueError):
            bulk.apply(plan['preview_id'])
        self.assertFalse(self.path().exists())
        original[16][3] = 1
        plan = bulk.preview([ASSET], spec)
        bulk.apply(plan['preview_id'])
        with self.assertRaises(ValueError):
            bulk.apply(plan['preview_id'])
        V.stage_vfx(str(self.root/'stage'), ASSET)
        values = self.payload[0]['flatLut']
        self.assertEqual((values[0], values[1], values[2], values[4*16+3]), (3, 1.5, .375, 1))
        prior = self.path().read_bytes()
        original[16][3] = .4
        with self.assertRaises(ValueError):
            bulk.preview([ASSET], spec)
        self.assertEqual(self.path().read_bytes(), prior)

    def test_linked_recolour_refreshes_the_exact_controls_and_cannot_replace_a_stale_curve(self):
        from atelier import linked_colours as linked
        samples = self.spike()
        edit = self.group()
        edit['stops'][0][0] = 4
        V.save_vfx(ASSET, [edit])
        prior = self.path().read_bytes()
        state = linked.catalogue()
        self.assertTrue(state['targets'])
        req = dict(id='', name='Mint', colour='#00ff00', revision=state['revision'], targets=state['targets'][:1])
        proof = linked.review(req)
        samples[16][3] = .25
        with self.assertRaises(ValueError):
            linked.review(dict(req, review=proof['review']), apply=True)
        self.assertEqual(self.path().read_bytes(), prior)
        samples[16][3] = 1
        linked.review(dict(req, review=proof['review']), apply=True)
        V.stage_vfx(str(self.root/'stage'), ASSET)
        values = self.payload[0]['flatLut']
        self.assertEqual((values[:4], values[4*16+3]), ([0, 4, 0, 0], 1))
        with self.assertRaises(ValueError):
            linked.review(dict(req, review=proof['review']), apply=True)

    def test_a_legacy_group_cannot_span_different_original_curves_or_hidden_columns(self):
        self.spike()
        second = copy.deepcopy(self.native['exports'][0])
        second.update(exportIndex=2, name='Another')
        second['shaderLut']['samples'] = [[.5, .3, .2, 0]]*33
        self.native['exports'].append(second)
        edit = self.group(1)
        edit['stops'][0][1] = .625
        edit['export_indices'] = [2, 1]
        with self.assertRaises(ValueError):
            V.save_vfx(ASSET, [edit])
        with self.assertRaises(ValueError):
            V.stage_vfx(str(self.root/'stage'), ASSET, [edit])
        self.assertFalse(self.path().exists())
        self.assertIsNone(self.payload)

    def test_lossy_controls_recheck_both_sidecar_paths_after_reading_the_game(self):
        self.spike()
        group = self.group()
        group['stops'][0][0] = 4
        legacy = Path(C.project_base_legacy(ASSET)+'.json')
        old = b'{"vfx_edits":[]}'
        legacy.write_bytes(old)
        def replace(args):
            legacy.write_bytes(old + b' ')
            return self.uat(args)
        with patch.object(V, 'uat', side_effect=replace), self.assertRaises((RuntimeError, ValueError)):
            V.save_vfx(ASSET, [group])
        self.assertEqual(legacy.read_bytes(), old + b' ')
        self.assertFalse(self.path().exists())

    def test_a_successful_writer_cannot_hide_a_changed_native_sample_or_timing(self):
        self.spike()
        self.native['exports'].append(details()['exports'][2])
        group = self.group()
        group['stops'][0][0] = 4
        V.save_vfx(ASSET, [group])
        before = self.path().read_bytes()
        for fault in ('alpha', 'time', 'edited', 'unselected', 'missing', 'shape', 'writer'):
            def write(args):
                result = self.uat(args)
                if args[0] == 'niagara_edit':
                    rows = self.written['exports']
                    lut = rows[0]['shaderLut']
                    if fault == 'alpha':
                        lut['samples'][16][3] = 0
                    if fault == 'time':
                        lut['maxTime'] = 2
                    if fault == 'edited':
                        lut['samples'][0][0] = 2
                    if fault == 'unselected':
                        rows[1]['shaderLut']['samples'][0][0] = .5
                    if fault == 'missing':
                        rows.pop()
                    if fault == 'shape':
                        lut['floatCount'] = 97
                    if fault == 'writer':
                        result.returncode = 1
                return result
            with self.subTest(fault=fault), patch.object(V, 'uat', side_effect=write), self.assertRaises(RuntimeError):
                V.stage_vfx(str(self.root/fault), ASSET)
            self.assertEqual(self.path().read_bytes(), before)

    def test_unrelated_metadata_and_sub_float_control_noise_do_not_drop_the_original_column(self):
        original = self.spike()
        for i, row in enumerate(original):
            row[3] = 2 if i == 16 else 1
        group = self.group()
        group['stops'][0][0] = 4
        group['stops'][1][3] += 1e-14
        self.path().parent.mkdir(parents=True, exist_ok=True)
        self.path().write_text(json.dumps({'metadata': 'preserve'}))
        self.assertTrue(V.read_vfx(ASSET)['ok'])
        V.save_vfx(ASSET, [group])
        V.stage_vfx(str(self.root/'stage'), ASSET)
        self.assertEqual(self.payload[0]['flatLut'][4*16+3], 2)
        self.assertEqual(json.loads(self.path().read_text())['metadata'], 'preserve')

    def test_unreadable_edits_remain_visible_for_recovery_and_cannot_stage_as_stock(self):
        group = self.group()
        self.path().parent.mkdir(parents=True, exist_ok=True)
        for data in ('{', '{"vfx_edits": true}', '{"vfx_edits": [null]}'):
            self.path().write_text(data)
            with self.subTest(data=data):
                result = V.read_vfx(ASSET)
                self.assertTrue(result['unmatched_edits'])
                self.assertTrue(result['groups'])
                with self.assertRaises(ValueError):
                    V.save_vfx(ASSET, [group])
                with self.assertRaises(ValueError):
                    V.stage_vfx(str(self.root/'stage'), ASSET)
                self.assertEqual(self.path().read_text(), data)
        V.reset_vfx(ASSET)
        self.assertFalse(self.path().exists())
        self.assertIsNone(self.payload)

    def test_stage_and_restore_refuse_an_edit_changed_during_readback(self):
        self.spike()
        group = self.group()
        group['stops'][0][0] = 5
        V.save_vfx(ASSET, [group])
        before = self.path().read_bytes()
        def write(args):
            if args[0] == 'niagara_details':
                self.path().write_bytes(before+b' ')
            return self.uat(args)
        for operation in (lambda: V.stage_vfx(str(self.root/'stage'), ASSET), lambda: V.reset_vfx(ASSET)):
            self.path().write_bytes(before)
            with self.subTest(operation=operation), patch.object(V, 'uat', side_effect=write):
                with self.assertRaises((RuntimeError, ValueError)):
                    operation()
                self.assertEqual(self.path().read_bytes(), before+b' ')

    def test_compatible_clones_keep_the_same_protected_bytes(self):
        self.spike()
        extra = copy.deepcopy(self.native['exports'][0])
        extra.update(exportIndex=2, name='Second')
        self.native['exports'].append(extra)
        bound = bindings()
        bound[2] = copy.deepcopy(bound[1])
        with patch.object(V, '_vfx_labels', return_value=bound):
            group = self.group()
            group['stops'][0][0] = 3
            V.save_vfx(ASSET, [group])
            V.stage_vfx(str(self.root/'stage'), ASSET)
        self.assertEqual([e['exportIndex'] for e in self.payload], [1, 2])
        for edit in self.payload:
            self.assertEqual(edit['flatLut'][4*16+3], 1)
            self.assertEqual(edit['flatLut'][0], 3)

    def test_restoring_all_tracks_exports_the_unchanged_cooked_asset(self):
        V.save_vfx(ASSET,[])
        stage=self.root/'stage'; V.stage_vfx(str(stage),ASSET)
        self.assertIsNone(self.payload)
        self.assertEqual(next(stage.rglob('NS_Motionboard.uasset')).read_bytes(),self.base.with_suffix('.uasset').read_bytes())
        self.assertEqual(next(stage.rglob('NS_Motionboard.uexp')).read_bytes(),self.base.with_suffix('.uexp').read_bytes())

    def test_legacy_sidecar_and_unavailable_edits_and_metadata_survive_save(self):
        group=self.group(); group['stops'][0][0]=.75
        unavailable={**self.group(1),'export_indices':[999]}
        legacy=Path(C.project_base_legacy(ASSET)+'.json')
        legacy.write_text(json.dumps({'vfx_edits':[group,unavailable],'custom_metadata':'keep'}))
        self.assertEqual(V.read_vfx(ASSET)['groups'][0]['stops'][0][0],.75)
        V.save_vfx(ASSET,[group])
        saved=json.loads(self.path().read_text())
        self.assertEqual(saved['custom_metadata'],'keep')
        self.assertEqual(saved['vfx_edits'][1],unavailable)
        self.assertEqual(V.read_vfx(ASSET)['unmatched_edits'],1)
        with self.assertRaisesRegex(ValueError,'no longer'):
            V.stage_vfx(str(self.root/'stage'),ASSET)
        self.assertIsNone(self.payload)

    def test_partly_unavailable_saved_clone_group_is_reported(self):
        group=self.group(); group['export_indices'].append(999)
        self.path().parent.mkdir(parents=True,exist_ok=True)
        self.path().write_text(json.dumps({'vfx_edits':[group]}))
        result=V.read_vfx(ASSET)
        self.assertTrue(result['groups'][0]['has_saved_edit'])
        self.assertEqual(result['unmatched_edits'],1)

    def test_invalid_edits_fail_before_publication_and_cannot_rewrite_other_exports(self):
        valid=self.group(); V.save_vfx(ASSET,[valid]); before=self.path().read_bytes()
        for field,value in [('channels',3),('sample_count',1024),('export_indices',[1,999]),('stops',[[float('nan')]*4]),
                            ('stops',[[1e100]*4]),('stops',[[True]*4]),('stops',[[1,2]])]:
            group=copy.deepcopy(valid); group[field]=value
            with self.subTest(field=field), self.assertRaises(ValueError): V.save_vfx(ASSET,[group])
            self.assertEqual(self.path().read_bytes(),before)
        with self.assertRaises(ValueError): V.save_vfx(ASSET,[valid,valid])
        for invalid in ({},False,'',1):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError): V.save_vfx(ASSET,invalid)
            self.assertEqual(self.path().read_bytes(),before)

    def test_reset_reads_pristine_before_removing_existing_edits(self):
        group=self.group(); group['stops'][0][0]=.3; V.save_vfx(ASSET,[group]); before=self.path().read_bytes()
        with patch.object(V,'uat',side_effect=RuntimeError('native read failed')), self.assertRaises(RuntimeError):
            V.reset_vfx(ASSET)
        self.assertEqual(self.path().read_bytes(),before)
        result=V.reset_vfx(ASSET)
        self.assertFalse(self.path().exists())
        self.assertEqual(result['groups'][0]['stops'],result['groups'][0]['original_stops'])

    def test_transport_and_stop_spring_pop_behavior(self):
        root = Path(__file__).resolve().parents[1]
        script = (
            "const fs=require('fs'),vm=require('vm'),assert=require('assert');"
            "const state={mode:'full',palette:'studio',hidden:false,reduced:false,forced:false};"
            "const w={AtelierMotion:{},"
            "AtelierMotionPolicy:{mode:()=>state.mode,query:()=>({get matches(){return state.reduced||state.forced;},addEventListener(){}})},"
            "matchMedia:q=>({get matches(){return q.includes('forced')?state.forced:state.reduced;},addEventListener(){}}),"
            "document:{get hidden(){return state.hidden;},documentElement:{dataset:{get palette(){return state.palette;},get motionMode(){return state.mode;}}},addEventListener(){},querySelectorAll:()=>[],createElement:tag=>({tag,className:'',style:{cssText:''},attrs:{},children:[],isConnected:true,setAttribute(k,v){this.attrs[k]=v;},remove(){this.removed=true;},animate(kf,opts){this.kf=kf;this.opts=opts;return {finished:Promise.resolve(),cancel(){}};}}),},"
            "addEventListener(){},MutationObserver:class{observe(){}}};"
            "w.window=w;vm.createContext(w);"
            f"vm.runInContext(fs.readFileSync({json.dumps(str(root / 'gui/motion/springs.js'))},'utf8'),w);"
            f"const mb=fs.readFileSync({json.dumps(str(root / 'gui/vfx-motionboard.js'))},'utf8');"
            f"const aud=fs.readFileSync({json.dumps(str(root / 'gui/audio-studio.js'))},'utf8');"
            # Extract real functions from vfx-motionboard.js and audio-studio.js.
            "const mbFn=mb.slice(mb.indexOf('function popTransportButton('),mb.indexOf('function setPlaying('));"
            "const audFn=aud.slice(aud.indexOf('function popPlayButton('),aud.indexOf('async function togglePlay('));"
            "const ring={isConnected:true,animate(kf,opts){calls.push({name:'ring',kf,opts});return {finished:Promise.resolve(),cancel(){}};}};"
            "const core={isConnected:true,animate(kf,opts){calls.push({name:'core',kf,opts});return {finished:Promise.resolve(),cancel(){}};}};"
            "const selStop={isConnected:true,transform:'translate(50 50)',querySelector:s=>s==='.mb-key-ring'?ring:s==='.mb-key-core'?core:null};"
            "const calls=[];"
            "const playBtn={isConnected:true,animate(kf,opts){calls.push({name:'btn',kf,opts});return {finished:Promise.resolve(),cancel(){}};}};"
            "w.rows=new Map([['k1',{svg:{querySelector:s=>s==='.mb-key-selected'?selStop:null}}]]);"
            "w.WAVE_INSET=10;"
            "const stops=[[[1,2,3,4]]];w.stops=stops;"
            "vm.runInContext(mbFn+audFn,w);"
            # Motionboard transport bounce: 0.84 -> 1.12 -> 1, pure ease-out easing, curve untouched.
            "const aMb=w.popTransportButton(playBtn);"
            "assert(aMb && calls[0].kf[0].transform==='scale(0.84)' && calls[0].kf[1].transform==='scale(1.12)' && calls[0].kf.at(-1).transform==='scale(1)');"
            "assert(!String(calls[0].opts.easing).includes('linear('),'must not double-apply linear() spring token');"
            # Selected stop pops strokeWidth ONLY (never CSS transform), curve data untouched.
            "calls.length=0;const popped=w.popSelectedStop('k1');"
            "assert.strictEqual(popped,selStop);assert.strictEqual(calls.length,2);"
            "for(const c of calls){for(const f of c.kf){assert('strokeWidth' in f);assert(!('transform' in f));}}"
            "assert.strictEqual(selStop.transform,'translate(50 50)');"
            "assert.deepStrictEqual(stops,[[[1,2,3,4]]]);"
            # Audio Studio Play button bounce leaves playback state untouched.
            "calls.length=0;const aAud=w.popPlayButton(playBtn);"
            "assert(aAud && calls[0].kf[0].transform==='scale(0.84)' && calls[0].kf[1].transform==='scale(1.12)' && calls[0].kf.at(-1).transform==='scale(1)');"
            # Audio Studio seek-point ring clamps Y inside [14, height-14] and defaults to 50%.
            "const appended=[];"
            "const wrap={isConnected:true,clientWidth:300,clientHeight:108,querySelectorAll:()=>[],appendChild(n){appended.push(n);}};"
            "w.popSeekPoint(wrap,0.5,4);"
            "assert(appended[0].style.cssText.includes('top:14.0px') && appended[0].style.cssText.includes('box-sizing:border-box'));"
            "w.popSeekPoint(wrap,0.5,106);"
            "assert(appended[1].style.cssText.includes('top:94.0px'));"
            "w.popSeekPoint(wrap,0.5);"
            "assert(appended[2].style.cssText.includes('top:50%'));"
            "w.popSeekPoint(wrap,0.5,54);"
            "assert(appended[3].style.cssText.includes('top:54.0px'));"
            # Calm and High Contrast suppress all 4 pops with zero DOM insertions.
            "for(const patch of [{mode:'calm'},{mode:'full',palette:'contrast'}]){"
            "  Object.assign(state,patch);"
            "  const before=appended.length;"
            "  assert.strictEqual(w.popTransportButton(playBtn),null);"
            "  assert.strictEqual(w.popSelectedStop('k1'),null);"
            "  assert.strictEqual(w.popPlayButton(playBtn),null);"
            "  assert.strictEqual(w.popSeekPoint(wrap,0.5,54),null);"
            "  assert.strictEqual(appended.length,before);"
            "}"
        )
        result = subprocess.run(['node', '-e', script], capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__=='__main__':
    unittest.main()
