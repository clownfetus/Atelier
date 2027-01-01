# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Synthetic controls for the optional native VFX runner. No application or installation access."""
from copy import deepcopy
import json
import unittest

import native_vfx_channels as runner


def native():
    rgba = [[.25, .5, -.0 if i == 16 else .125, int(i == 16)] for i in range(33)]
    scalar = [[2], [3]]
    return {'totalExports': 18, 'colorExports': 1, 'exports': [
        dict(exportIndex=7, name='Light', classType='NiagaraDataInterfaceColorCurve', channels=4,
             shaderLut=dict(sampleCount=33, floatCount=132, minTime=.25, maxTime=2, samples=rgba)),
        dict(exportIndex=4, name='Bound', classType='NiagaraDataInterfaceCurve', channels=1,
             shaderLut=dict(sampleCount=2, floatCount=2, minTime=0, maxTime=1, samples=scalar)),
        dict(exportIndex=9, name='Unsupported', classType='NoCurve', channels=1)]}


def controls(source):
    rows = source.samples[7]
    stops = [[.25, .5, .125, 0] for _ in range(16)]
    binding = dict(export_index=7, names=['Glow.Input'], source='binding')
    group = dict(export_indices=[7], channels=4, sample_count=33, time_range=[.25, 2],
                 bindings=[binding], original_samples=rows, stops=stops, original_stops=stops,
                 exports=[{'index': 7, 'class': 'NiagaraDataInterfaceColorCurve', 'name': 'Light'}])
    proof = dict(export_indices=[7], bindings=[
        dict(**binding, uses=[{'name': 'Glow.Input'}], codes=['purpose', 'preview_loss'])])
    return group, proof


class NativeChannels(unittest.TestCase):
    def setUp(self):
        self.original = native()
        self.source = runner.inventory(self.original)
        self.group, self.proof = controls(self.source)

    def select(self):
        return runner.select(self.source, [self.group], [self.proof], {})

    def test_protected_alpha_and_signed_zero_survive_independent_reconstruction(self):
        chosen, channel = self.select()
        self.assertEqual(channel, 0)
        first, second = runner.edits(chosen, channel)
        self.assertNotEqual(first['stops'], second['stops'])
        self.assertEqual(self.group['stops'][8][0], .25)
        for edit in first, second:
            changed = deepcopy(self.original)
            samples = changed['exports'][0]['shaderLut']['samples']
            for i in (15, 16, 17, 18, 19):
                weight = max(0, 1 - abs(i * 15 / 32 - 8))
                samples[i][0] += (edit['stops'][8][0] - .25) * weight
            got = runner.compare(self.source, runner.inventory(changed), edit, channel)
            self.assertEqual(got['protected_floats'], 99)
            self.assertEqual(got['unedited_exports'], [4])
            self.assertGreater(got['changed_floats'], 0)
            for i, c in ((16, 3), (16, 2), (17, 0)):
                broken = deepcopy(changed)
                broken['exports'][0]['shaderLut']['samples'][i][c] = 0.
                with self.assertRaisesRegex(runner.Blocked, f'export 7 sample {i} channel {c}'):
                    runner.compare(self.source, runner.inventory(broken), edit, channel)

    def test_no_false_success_on_omitted_manual_change(self):
        edit, _ = runner.edits(self.group, 0)
        with self.assertRaises(runner.Blocked):
            runner.compare(self.source, self.source, edit, 0)

    def test_native_shape_timing_exclusions_and_unedited_exports_are_exact(self):
        runner.compare(self.source, self.source)
        for change in ('missing', 'duplicate', 'extra', 'name', 'classType', 'time', 'shape',
                       'nonfinite', 'unknown', 'scalar', 'missing_samples', 'scalar_time', 'bad_count'):
            altered = deepcopy(self.original)
            records = altered['exports']
            lut = records[0]['shaderLut']
            if change == 'missing':
                records.pop()
            elif change == 'duplicate':
                records.append(records[0])
            elif change == 'extra':
                records.append(dict(records[0], exportIndex=0))
            elif change in ('name', 'classType'):
                records[0][change] += '2'
            elif change == 'time':
                lut['maxTime'] += .125
            elif change == 'shape':
                lut['floatCount'] = 130
            elif change == 'nonfinite':
                lut['samples'][2][3] = float('nan')
            elif change == 'unknown':
                records[2]['channels'] = 2
            elif change == 'scalar':
                records[1]['shaderLut']['samples'][0][0] = 2.00000025
            elif change == 'missing_samples':
                lut['samples'] = []
            elif change == 'scalar_time':
                records[1]['shaderLut']['minTime'] = -.0
            elif change == 'bad_count':
                records[1]['shaderLut']['sampleCount'] = 2.
            with self.subTest(change=change), self.assertRaises(runner.Blocked):
                runner.compare(self.source, runner.inventory(altered))

    def test_retains_native_negative_zero_even_when_written_as_an_integer(self):
        text = json.dumps(self.original).replace('-0.0', '-0')
        runner.compare(self.source, runner.inventory(runner.decode(text)))

    def test_refusal_records_unbound_clone_and_timing_without_labels(self):
        self.proof['bindings'][0]['codes'].append('unbound')
        report = {}
        with self.assertRaises(runner.Blocked):
            runner.select(self.source, [self.group], [self.proof], report)
        evidence = report['controls'][0]
        self.assertEqual(evidence['timing'], [.25, 2])
        self.assertEqual(evidence['lossy_columns'], [2, 3])
        self.assertEqual(evidence['excluded_exports'], {7: ['unbound']})
        self.assertNotIn('Glow.Input', json.dumps(report))

    def test_lack_of_real_loss_is_a_blocker(self):
        for row in self.source.samples[7]:
            row[2:] = [.125, 0]
        with self.assertRaisesRegex(runner.Blocked, 'no protected'):
            self.select()

    def test_rejects_incomplete_or_unproven_controls(self):
        for problem in ('unbound', 'mixed', 'time', 'uncovered', 'ambiguous', 'stale', 'wrong_class',
                        'partial', 'purpose_conflict', 'bad_preview', 'stale_export', 'incomplete_names'):
            self.group, self.proof = controls(self.source)
            binding = self.proof['bindings'][0]
            if problem == 'unbound':
                binding['source'] = 'owner'
            elif problem == 'mixed':
                binding['codes'].append('mixed')
            elif problem == 'time':
                self.group['time_range'] = None
            elif problem == 'uncovered':
                self.proof['export_indices'].append(8)
            elif problem == 'ambiguous':
                binding['uses'].append(binding['uses'][0])
            elif problem == 'stale':
                self.group['bindings'][0]['names'] = ['Other.Input']
            elif problem == 'wrong_class':
                self.group['exports'][0]['class'] = 'NiagaraDataInterfaceVectorCurve'
            elif problem == 'partial':
                self.group['export_indices'].append(8)
            elif problem == 'purpose_conflict':
                binding['codes'].append('team')
            elif problem == 'bad_preview':
                self.group['stops'][8][0] = .125
            elif problem == 'stale_export':
                self.group['exports'][0]['name'] = 'Other'
            elif problem == 'incomplete_names':
                binding['uses'][0] = {'name': ''}
            with self.subTest(problem=problem), self.assertRaises(runner.Blocked):
                self.select()

    def test_detects_clone_omitted_by_both_editor_views(self):
        self.original['exports'].append(dict(self.original['exports'][0], exportIndex=8, name='Omitted'))
        self.source = runner.inventory(self.original)
        with self.assertRaises(runner.Blocked):
            self.select()
        # Identical values with different authored timing form separate groups.
        timing = self.original['exports'][-1]['shaderLut']
        self.original['exports'][-1]['shaderLut'] = dict(timing, maxTime=5)
        self.source = runner.inventory(self.original)
        self.select()

    def test_rejects_mixed_clone_even_if_cached_labels_look_consistent(self):
        self.original['exports'].append(dict(self.original['exports'][0], exportIndex=8, name='Copy'))
        self.source = runner.inventory(self.original)
        self.group['export_indices'].append(8)
        self.group['exports'].append(dict(self.group['exports'][0], index=8, name='Copy'))
        self.group['bindings'].append(dict(self.group['bindings'][0], export_index=8))
        self.proof['export_indices'].append(8)
        clone = dict(self.proof['bindings'][0], export_index=8)
        self.proof['bindings'].append(clone)
        self.select()
        clone.update(names=['Other.Input'], uses=[{'name': 'Other.Input'}])
        with self.assertRaises(runner.Blocked):
            self.select()

    def test_storage_witness_catches_rounded_or_absent_native_payload(self):
        raw = b''.join(runner.packed(rows) for rows in self.source.samples.values())
        runner.witness(self.source, [raw])
        with self.assertRaisesRegex(runner.Blocked, 'native bytes'):
            runner.witness(self.source, [raw[1:]])
        self.source.samples[8] = self.source.samples[7]
        with self.assertRaisesRegex(runner.Blocked, 'native bytes'):
            runner.witness(self.source, [raw])

    def test_saved_metadata_is_independently_verified(self):
        import hashlib
        edit, _ = runner.edits(self.group, 0)

        def digest(data):
            return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(',', ':')).encode()).hexdigest()

        source = [runner.ASSET, self.group['exports'], 4, 33, [.25, 2],
                  hashlib.sha256(runner.packed(self.source.samples[7])).hexdigest()]
        receipt = dict(exports=[7], changed=[0], source=digest(source), controls=digest(edit['stops']))
        saved = {'vfx_edits': [edit], runner.RECEIPT: dict(version=1, groups=[receipt])}
        runner.saved(saved, self.group, edit, 0)
        for key, bad in (('exports', [4]), ('changed', [3]), ('source', 'wrong'), ('controls', 'wrong')):
            changed = deepcopy(saved)
            changed[runner.RECEIPT]['groups'][0][key] = bad
            with self.subTest(key=key), self.assertRaises(runner.Blocked):
                runner.saved(changed, self.group, edit, 0)
        with self.assertRaises(runner.Blocked):
            runner.saved({'vfx_edits': [edit]}, self.group, edit, 0)


class SyntheticFlow(unittest.TestCase):
    def check_flow(self, error=None):
        from hashlib import sha256
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch

        source = runner.inventory(native())
        group, _ = controls(source)
        trial = self

        class Fixture:
            edit = None
            exports = []

            def imported(self):
                return [runner.ASSET] if self.edit else []

            def request(self, endpoint, body=None, *, query=None):
                if endpoint == 'vfx_save':
                    self.edit, = body['groups']
                    descriptor = [runner.ASSET, group['exports'], 4, 33, [.25, 2],
                                  sha256(runner.packed(source.samples[7])).hexdigest()]
                    receipt = dict(exports=[7], changed=[0], source=sha256(runner.canonical(descriptor)).hexdigest(),
                                   controls=sha256(runner.canonical(self.edit['stops'])).hexdigest())
                    path.write_text(json.dumps({'vfx_edits': [self.edit],
                                               runner.RECEIPT: dict(version=1, groups=[receipt])}), 'utf8')
                elif endpoint == 'vfx_reset':
                    path.unlink()
                    self.edit = None
                else:
                    trial.assertEqual(endpoint, 'vfx_params')
                return dict(ok=True, game_rel=runner.ASSET, unmatched_edits=0, inten_saved=True,
                            groups=[dict(self.edit, has_saved_edit=True)] if self.edit else [])

            def export(self, selected, label, **kwargs):
                trial.assertEqual(selected, [runner.ASSET])
                self.exports.append(label)
                if error == 'sidecar':
                    path.write_bytes(b'unexpected')
                return ({'selected': selected, 'applied': selected, 'skipped': [], 'packages': selected},
                        {runner.ASSET: 'reopened'})

        case = Fixture()

        def read(where):
            result = deepcopy(source)
            if case.edit:
                for i, sample in enumerate(result.samples[7]):
                    weight = max(0, 1 - abs(i * 15 / 32 - 8))
                    sample[0] += (case.edit['stops'][8][0] - .25) * weight
            if where == 'reopened' and error == case.exports[-1]:
                result.samples[7][16][3] = 0.
            return result

        def package(where):
            return {'.uasset': 'changed' if case.edit or error == 'reset' else 'original'}

        with TemporaryDirectory() as folder, patch.object(runner, 'native', read), patch.object(runner, 'package', package):
            case.project = Path(folder)
            path = case.project / (runner.ASSET + '.json')
            path.parent.mkdir(parents=True)
            record = {}
            runner.exercise(case, record, source, group, 0, lambda label: 'stage', {'.uasset': 'original'})
            self.assertEqual(case.exports, ['edited', 'restored'])
            self.assertFalse(path.exists())
            self.assertEqual(record['prior_sidecar_sha256'], record['restored']['sidecar_sha256'])

    def test_simulated_export_and_restore(self):
        self.check_flow()

    def test_clean_stage_is_insufficient_for_either_export(self):
        for error in ('edited', 'restored', 'sidecar', 'reset'):
            with self.subTest(error=error), self.assertRaises(runner.Blocked):
                self.check_flow(error)


    def test_raw_failure_and_framework_output_do_not_reach_report_or_terminal(self):
        import io
        import sys
        from contextlib import contextmanager, redirect_stderr, redirect_stdout
        from types import SimpleNamespace
        from unittest.mock import patch

        result = dict(cases={})

        @contextmanager
        def isolated(path):
            yield path, result

        def fail(root, record):
            print('synthetic-sensitive-text', file=sys.stderr)
            raise RuntimeError('synthetic-sensitive-text')

        out = io.StringIO()
        with (patch.dict(sys.modules, {'native_asset_case': SimpleNamespace(isolated=isolated)}),
              patch.object(runner, 'check', fail), patch.object(sys, 'argv', ['runner', '--report-dir', 'fixture']),
              patch.dict(runner.os.environ, ATELIER_SOURCE_SHA='a' * 40), redirect_stdout(out), redirect_stderr(out)):
            self.assertEqual(runner.main(), 1)
        self.assertIn('BLOCKED', out.getvalue())
        self.assertNotIn('synthetic-sensitive-text', json.dumps(result) + out.getvalue())


if __name__ == '__main__':
    unittest.main()
