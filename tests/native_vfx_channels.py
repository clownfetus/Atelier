# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Opt-in manual Luna Motionboard export and readback. Export only.

Use disposable application data and supply --report-dir with a
fresh scratch path. A refusal or incomplete readback exits non-zero. This
does not establish cosmetic purpose or authorise any automatic edit.
"""
import argparse
from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import struct

ASSET = 'VFX/Particles/Characters/1031/1031001/103101/NS_103101_Buff_01'
COLOUR = 'NiagaraDataInterfaceColorCurve'
RECEIPT = '_atelier_vfx_luts'


class Blocked(AssertionError):
    """A public failure code. Never include native output, route errors or local paths."""


def require(condition, reason):
    if not condition:
        raise Blocked(reason)


def decode(text):
    return json.loads(text, parse_int=lambda token: -0.0 if token == '-0' else int(token))


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def f32(value):
    require(type(value) in (float, int) and abs(value) <= 3.4028234663852886e38,
            'non-finite or unsupported native value')
    return struct.pack('<f', value)


def packed(rows):
    return b''.join(f32(x) for row in rows for x in row)


@dataclass
class Inventory:
    total: int
    metadata: dict
    samples: dict
    opaque: dict

    def summary(self):
        return dict(total=self.total, layout_sha256=sha256(canonical(self.metadata)).hexdigest(),
                    unsupported=self.opaque,
                    luts={i: dict(samples=len(rows), channels=len(rows[0]),
                                  sha256=sha256(packed(rows)).hexdigest()) for i, rows in self.samples.items()})


def inventory(document):
    """Consume native output directly. Do not use the editor's grouping or filters."""
    total, entries = document['totalExports'], document['exports']
    require(type(total) is int and isinstance(entries, list) and 0 < len(entries) <= min(total, 4096),
            'invalid native export inventory')
    result = Inventory(total, {}, {}, {})
    budget = 1 << 20
    for entry in entries:
        i = entry['exportIndex']
        require(type(i) is int and i >= 0 and i not in result.metadata and i not in result.opaque,
                'missing or duplicate export identity')
        lut = entry.get('shaderLut') or {}
        rows = lut.get('samples')
        if not rows:
            require(not lut.get('sampleCount') and not lut.get('floatCount'), f'missing samples at export {i}')
            result.opaque[i] = sha256(canonical(entry)).hexdigest()
            continue
        n, c = lut['sampleCount'], entry['channels']
        require(type(n) is int and type(c) is int and 0 < n <= 65536 and 1 <= c <= 4
                and type(lut.get('floatCount')) is int and lut['floatCount'] == n*c
                and n*c <= budget and isinstance(rows, list) and len(rows) == n
                and all(isinstance(row, list) and len(row) == c for row in rows),
                f'unsupported dimensions at export {i}')
        packed(rows)
        budget -= n*c
        timing = {key: value for key, value in lut.items() if 'time' in key.lower()}
        for value in timing.values():
            if value is not None:
                f32(value)
        result.metadata[i] = dict(name=entry['name'], kind=entry['classType'], outer=entry.get('outerIndex'),
                                  count=n, channels=c, timing=timing)
        result.samples[i] = rows
    return result


def uniform(rows, size):
    """Independent uniform interpolation using integer positions and barycentric weights."""
    if len(rows) == size:
        return rows
    width = size - 1
    output = []
    for pos in range(size):
        start, offset = divmod(pos * (len(rows) - 1), width)
        a, b = rows[start], rows[min(start + 1, len(rows) - 1)]
        output.append([(x * (width - offset) + y * offset) / width for x, y in zip(a, b)])
    return output


def compare(source, actual, edit=None, channel=None):
    """Compare every native sample, including signed zero, with an independent one-column oracle."""
    require(source.total == actual.total and source.opaque == actual.opaque
            and canonical(source.metadata) == canonical(actual.metadata),
            'export set, identity, timing, dimensions or unsupported export changed')
    edited = set(edit['export_indices']) if edit else set()
    require(edited <= source.samples.keys(), 'edited export was absent')
    changed = protected = 0
    if edit:
        projected = uniform([[s[channel]] for s in edit['stops']], edit['sample_count'])
    for i, original in source.samples.items():
        for j, row in enumerate(original):
            for k, val in enumerate(row):
                expected = val
                if i in edited:
                    if channel == k:
                        expected = projected[j][0]
                        changed += f32(val) != f32(expected)
                    else:
                        protected += 1
                require(f32(actual.samples[i][j][k]) == f32(expected), f'export {i} sample {j} channel {k} changed')
    require(not edit or changed and protected, 'no observable manual edit or protected channels')
    return dict(changed_floats=changed, protected_floats=protected,
                unedited_exports=sorted(source.samples.keys() - edited), **actual.summary())


def control(source, group, proofs, row):
    ids = group['export_indices']
    require(ids and len(set(ids)) == len(ids) and set(ids) <= source.samples.keys(), 'invalid clone set')
    require(source.samples.keys() - set(ids), 'no independent untouched LUT')
    matches = [p for p in proofs if p['export_indices'] == ids]
    require(len(matches) == 1, 'unverified clone set')
    proof = matches[0]
    samples = source.samples[ids[0]]
    n = len(samples)
    require(n > 16 and group['sample_count'] == n, 'no hidden samples')
    require(packed(group['original_samples']) == packed(samples), 'editor original changed')
    require(len(group['exports']) == len(group['bindings']) == len(proof['bindings']) == len(ids),
            'partial clone evidence')
    preview = uniform(samples, 16)
    require(len(group['stops']) == 16 and all(len(s) == 4 for s in group['stops'])
            and packed(group['stops']) == packed(group['original_stops']) == packed(preview),
            'ambiguous preview projection')
    projection = uniform(preview, n)
    losses = [c for c in range(4) if any(f32(a[c]) != f32(b[c]) for a, b in zip(samples, projection))]
    row['lossy_columns'] = losses
    excluded = {b['export_index']: sorted(set(b['codes']) - {'purpose', 'preview_loss', 'hdr'})
                for b in proof['bindings']}
    row['excluded_exports'] = {i: codes for i, codes in excluded.items() if codes}
    require(not row['excluded_exports'], 'excluded binding')
    names = set()
    for i, descriptor, label, binding in zip(ids, group['exports'], group['bindings'], proof['bindings']):
        meta = source.metadata[i]
        require(meta['kind'] == COLOUR and meta['name'] and meta['channels'] == 4 and meta['count'] == n
                and descriptor['index'] == i and descriptor['name'] == meta['name'] and descriptor['class'] == COLOUR
                and packed(samples) == packed(source.samples[i]), 'unverified class, clone or sample identity')
        domain = [meta['timing'].get(k) for k in ('minTime', 'maxTime')]
        require(None not in domain and domain[0] < domain[1] and domain == group['time_range'],
                'missing or invalid timing')
        require(binding['export_index'] == label['export_index'] == i
                and binding['source'] == label['source'] == 'binding'
                and len(binding['uses']) == 1 and len(binding['names']) == 1
                and binding['names'] == label['names'] == [binding['uses'][0]['name']]
                and binding['names'][0].strip(), 'incomplete or repeated script binding')
        names.add(binding['names'][0])
    require(len(names) == 1, 'mixed script inputs')
    for channel in range(3):
        if set(losses) - {channel} and all(0 <= s[channel] <= 1 for s in samples):
            return channel
    raise Blocked('no protected loss outside a bounded RGB column')


def select(source, groups, proofs, record):
    # Both editor views could omit the same clone. Reconstruct membership
    # independently from native values, class, dimensionality and authored time.
    clones = {}
    membership = {}
    for i, samples in source.samples.items():
        meta = source.metadata[i]
        timing = meta['timing']
        key = (meta['kind'], meta['channels'], meta['count'], timing.get('minTime'), timing.get('maxTime'),
               sha256(packed(samples)).digest())
        membership[i] = clones.setdefault(key, set())
        membership[i].add(i)
    candidates = record['controls'] = []
    selected = []
    for group in groups:
        if group['channels'] != 4:
            continue
        row = dict(exports=group['export_indices'], samples=group['sample_count'], timing=group['time_range'])
        candidates.append(row)
        try:
            ids = row['exports']
            require(ids and membership.get(ids[0]) == set(ids), 'native clone set differs from the editor')
            channel = control(source, group, proofs, row)
        except Blocked as reason:
            row['blocker'] = str(reason)
        else:
            selected.append((group, channel))
    require(selected, 'no protected Luna control passed the binding and projection checks')
    return selected[0]


def manual_luna(source, groups, proofs, record):
    """A known, explicitly selected track. Never infer a colour role from it."""
    ids = [0, 1, 2, 3]
    matches = [g for g in groups if g['export_indices'] == ids]
    proof = [g for g in proofs if g['export_indices'] == ids]
    require(len(matches) == len(proof) == 1, 'missing exact Luna track')
    group = matches[0]
    # A mixed track must still fail selection by script input.
    try:
        select(source, matches, proof, record)
    except Blocked:
        require(record['controls'][0].get('blocker') == 'excluded binding'
                and all('mixed' in codes and 'class' not in codes
                        for codes in record['controls'][0]['excluded_exports'].values()),
                'unexpected binding restriction')
    else:
        raise Blocked('mixed track was inferred as a bound input')
    record['selection'] = 'explicit whole track'
    rows = source.samples[ids[0]]
    domain = group['time_range']
    require(len(rows) == group['sample_count'] == 79 and group['channels'] == 4
            and domain and domain[0] < domain[1] and packed(group['original_samples']) == packed(rows)
            and packed(group['stops']) == packed(group['original_stops']) == packed(uniform(rows, 16))
            and len(group['exports']) == len(ids), 'unexpected Luna sample layout')
    require(record['controls'][0]['lossy_columns'] == [0, 1, 2], 'missing green or blue loss')
    for i, descriptor in zip(ids, group['exports']):
        meta = source.metadata[i]
        require(meta['name'] == meta['kind'] == COLOUR and meta['channels'] == 4
                and meta['outer'] == 161 + i // 2
                and [meta['timing'][k] for k in ('minTime', 'maxTime')] == domain
                and packed(source.samples[i]) == packed(rows)
                and descriptor == dict(index=i, name=COLOUR, object_name=COLOUR + '_' + str(i % 2),
                                       outer_index=meta['outer'], **{'class': COLOUR}),
                'wrong numbered object, owner, class or original curve')
    return group, 0


def edits(group, channel):
    before = group['stops'][8][channel]
    values = [v for v in (.25, .5, .75) if f32(v) != f32(before)]
    for value in values[:2]:
        edit = {k: deepcopy(group[k]) for k in ('export_indices', 'channels', 'sample_count', 'stops')}
        edit['stops'][8][channel] = value
        yield edit


def witness(source, files):
    """Also require contiguous binary32 storage, including duplicate native clones."""
    payloads = {}
    for i, rows in source.samples.items():
        payloads.setdefault(packed(rows), []).append(i)
    for raw, ids in payloads.items():
        require(sum(data.count(raw) for data in files) >= len(ids),
                f'native bytes missing or rounded at export {ids[0]} or a clone')


def saved(document, group, edit, channel):
    """Recompute the sidecar receipt. Never use a stored channel mask as the oracle."""
    source = [ASSET, group['exports'], 4, group['sample_count'], group['time_range'],
              sha256(packed(group['original_samples'])).hexdigest()]
    expected = dict(exports=group['export_indices'], changed=[channel],
                    source=sha256(canonical(source)).hexdigest(), controls=sha256(canonical(edit['stops'])).hexdigest())
    require(canonical(document) == canonical({'vfx_edits': [edit], RECEIPT: dict(version=1, groups=[expected])}),
            'saved controls or channel receipt changed')


def package(path):
    from native_asset_case import checked, sha

    return {suffix: sha(checked(path.with_suffix(suffix)))
            for suffix in ('.uasset', '.uexp', '.ubulk', '.uptnl') if path.with_suffix(suffix).is_file()}


def native(path):
    from atelier import config, tools
    from native_asset_case import checked

    proc = tools.uat(['niagara_details', str(checked(path)), '--usmap', config.USMAP])
    require(proc.returncode == 0, 'native Niagara reader failed')
    source = inventory(decode(proc.stdout))
    files = [checked(p) for p in (path, path.with_suffix('.uexp')) if p.is_file()]
    size = sum(p.stat().st_size for p in files)
    require(0 < size <= 128 << 20 and size * len(source.samples) <= 2 << 30, 'storage witness limit')
    witness(source, [p.read_bytes() for p in files])
    return source


def stock(record):
    from atelier.handlers import assembly, vfx
    from atelier.handlers.costume_components import _Stock

    def parse(path, document, base):
        system = assembly._main_export(document, Path(ASSET).name, 'NiagaraSystem')
        require(system is not None, 'missing or ambiguous Luna system export')
        record['system_export'] = system
        source = native(Path(base + '.uasset'))
        for i, owner in enumerate((161, 161, 162, 162)):
            item = document['Exports'][i]
            require(item['ObjectName'] == COLOUR + '_' + str(i % 2) and item['OuterIndex'] == owner,
                    'indexed Luna object identity changed')
        detail = vfx.inspect_bindings(path, document, base)
        require(detail['eligible'] == 0 and detail['action'] == 'block', 'unexpected automatic eligibility')
        return source, detail['groups']

    reader = _Stock()
    result = reader.batch([ASSET], 'unavailable', parse)
    require(ASSET in result and not reader.issues, 'cannot prove the exact indexed stock system')
    record['container'] = reader.indexed(ASSET)
    return result[ASSET]


def exercise(case, record, source, group, channel, stage, original_files):
    sidecar = case.project / (ASSET + '.json')
    legacy = case.project / (Path(ASSET).name + '.json')

    def save(edit):
        answer = case.request('vfx_save', dict(game_rel=ASSET, groups=[edit]))
        require(answer.get('ok') and answer.get('inten_saved') and answer.get('unmatched_edits') == 0,
                'manual save failed or has unmatched edits')
        require(case.imported() == [ASSET] and sidecar.is_file() and not legacy.exists(),
                'unexpected sidecar or Mod tray selection')
        before = sidecar.read_bytes()
        saved(decode(before), group, edit, channel)
        reopened = case.request('vfx_params', query=dict(game_rel=ASSET))
        overrides = [g for g in reopened.get('groups', []) if g.get('has_saved_edit')]
        require(reopened.get('ok') and reopened['game_rel'] == ASSET and reopened['unmatched_edits'] == 0
                and len(overrides) == 1 and all(overrides[0][k] == v for k, v in edit.items())
                and sidecar.read_bytes() == before, 'reopening the saved project changed a curve')
        return before

    require(not sidecar.exists() and not legacy.exists() and not case.imported(), 'project is not pristine')
    prior, changed = edits(group, channel)
    record.update(phase='seed prior edit', exports=group['export_indices'], column=channel, stop=8,
                  control_f32=[f32(s['stops'][8][channel]).hex() for s in (group, prior, changed)])
    previous = save(prior)
    record['prior_sidecar_sha256'] = sha256(previous).hexdigest()
    for label, edit in (('edited', changed), ('restored', prior)):
        record['phase'] = label + ' save'
        before = save(edit)
        require((before == previous) == (label == 'restored'), 'prior sidecar was not restored byte for byte')
        row = record[label] = dict(sidecar_sha256=sha256(before).hexdigest())
        record['phase'] = label + ' stage'
        staged = stage(label)
        row['stage_files'] = package(staged)
        row['stage'] = compare(source, native(staged), edit, channel)
        require(sidecar.read_bytes() == before, 'staging changed the sidecar')
        record['phase'] = label + ' Export only and package verification'
        bulk = sorted({'.ubulk', '.uptnl'} & row['stage_files'].keys())
        # Case.export checks review, calls POST /api/install_mod with copy_to_mods=False,
        # rejects any installation call and reopens the new IoStore output in isolation.
        receipt, reopened = case.export([ASSET], label, sidecars={ASSET: bulk} if bulk else {})
        row['export'] = receipt
        require(receipt['selected'] == receipt['applied'] == receipt['packages'] == [ASSET]
                and not receipt['skipped'] and set(reopened) == {ASSET}, 'wrong exported selection')
        record['phase'] = label + ' reopened LUTs'
        actual = reopened[ASSET]
        row['reopened_files'] = package(actual)
        row['reopened'] = compare(source, native(actual), edit, channel)
        require(row['stage'] == row['reopened'], 'reopened readback differs from staging')
        require(sidecar.read_bytes() == before and not legacy.exists() and case.imported() == [ASSET],
                'export changed the saved project')

    record['phase'] = 'reset and pristine stage'
    reset = case.request('vfx_reset', dict(game_rel=ASSET))
    require(reset.get('ok') and reset['unmatched_edits'] == 0 and not case.imported()
            and not sidecar.exists() and not legacy.exists(), 'reset left a saved edit')
    clean = stage('reset')
    record['reset_files'] = package(clean)
    require(record['reset_files'] == original_files, 'reset package differs from stock')
    record['reset'] = compare(source, native(clean))


def check(root, record):
    from native_asset_case import Case, MOUNT, checked
    from atelier import config
    from atelier.handlers import vfx
    from atelier.web import routes

    require(getattr(vfx, '_LUT_KEY', None) == RECEIPT, 'requires channel preservation support')
    require(hasattr(routes, 'api_export_dependencies'), 'requires the shared export review route')
    class ManualCase(Case):
        def request(self, endpoint, body=None, *, query=None):
            if endpoint == 'install_mod':
                require(body.get('copy_to_mods') is False and body['items'] == [ASSET], 'invalid export scope')
            reply = super().request(endpoint, body, query=query)
            if endpoint == 'project/export_dependencies':
                require(reply.get('ok') and reply.get('action') != 'block', 'Review mod refused the saved selection')
            if endpoint == 'install_mod':
                require(reply.get('ok') and not reply.get('skipped'), 'Export only failed or skipped the effect')
                record['phase'] += ' — package directory, reopening and conflict check'
            return reply

    case = ManualCase(root, 'manual-luna')
    record.update(phase='indexed Luna source', timings=case.timings)
    source, proof = stock(record)
    record['stock'] = source.summary()
    record['phase'] = 'Motionboard original'
    reply = case.request('import_vfx', dict(game_rel=ASSET))
    require(reply.get('ok') and reply['game_rel'] == ASSET, 'exact Luna import failed')
    with config.project_context(str(case.project)):
        path = checked(vfx._ensure_extracted(ASSET) + '.uasset')
        require(path.is_relative_to(checked(config.DATA_ROOT)), 'working extraction outside disposable data')
        original = vfx.read_vfx(ASSET, original=True)
    files = record['working_files'] = package(path)
    compare(source, native(path))
    require(original['ok'] and original['unmatched_edits'] == 0 and original['total_exports'] == source.total
            and Counter(i for g in original['groups'] for i in g['export_indices']) == Counter(source.samples.keys()),
            'Motionboard omitted, duplicated or changed a readable native export')
    record['phase'] = 'manual control selection'
    group, channel = manual_luna(source, original['groups'], proof, record)

    def stage(label):
        folder = checked(case.report / ('stage-' + label))
        folder.mkdir()
        with config.project_context(str(case.project)):
            vfx.stage_vfx(str(folder), ASSET)
        output = checked(folder / MOUNT / (ASSET + '.uasset'))
        require(output.is_file() and list(folder.rglob('*.uasset')) == [output], 'unexpected stage selection')
        return output

    exercise(case, record, source, group, channel, stage, files)
    require(package(path) == files, 'the source extraction changed')
    record.update(phase='complete', source_unchanged=True)


def run(report_dir):
    require(__debug__, 'enable Python assertions')
    require(re.fullmatch('[0-9a-fA-F]{40}|', os.getenv('ATELIER_SOURCE_SHA', '')),
            'set ATELIER_SOURCE_SHA to the full checked revision')
    try:
        from native_asset_case import isolated
    except ImportError:
        raise Blocked('requires shared tests/native_asset_case.py in the validation checkout') from None
    with isolated(report_dir) as (root, result):
        record = result['cases']['manual_luna'] = dict(asset=ASSET, automatic_eligibility=False,
                                                       copy_to_mods=False, phase='preconditions')
        record['runner_sha256'] = sha256(Path(__file__).read_bytes()).hexdigest()
        try:
            check(root, record)
        except Exception as exc:
            reason = str(exc) if isinstance(exc, Blocked) else 'verification failed'
            record['blocker'] = reason
            raise Blocked(record['phase'] + ' — ' + reason) from None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report-dir', type=Path, required=True)
    args = parser.parse_args()
    try:
        # Child tools capture their own output. Discard framework diagnostics and
        # only surface the bounded checks above, never route bodies or CLI details.
        with open(os.devnull, 'w') as sink, redirect_stdout(sink), redirect_stderr(sink):
            run(args.report_dir)
    except Blocked as exc:
        print('BLOCKED', exc)
        return 1
    except Exception:
        print('BLOCKED Check isolated data, report path, native dependencies and stock manifest.')
        return 1
    print('PASS Manual Luna control, two reopened exports and a byte-identical reset. No in-game verification.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
