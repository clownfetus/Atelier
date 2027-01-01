# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Opt-in installed benchmark. Run the same driver from each checkout being measured.

Use a fresh disposable ATELIER_DATA_DIR per trial, configured with explicit Paks,
Tools, mapping and a local test-mods folder as for native_material_pairing.py.
Run with --trial 1 --report-dir <new-folder>, repeating for trials 2 and 3.
Use --compare <base1> <base2> <base3> <candidate1> <candidate2> <candidate3>.
"""
import argparse
from contextlib import ExitStack, contextmanager
from dataclasses import asdict
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from unittest.mock import patch

# Only the test helpers come from the driver's checkout. native_asset_case
# normally puts its own source first, which would silently benchmark HEAD twice.
_paths = sys.path[:]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import benchmark_asset_evidence as bench
import native_asset_case as native
from native_material_pairing import EMMA
sys.path[:] = [str(Path.cwd()), *_paths]
native.REPO = Path.cwd().resolve()

_BASELINE = '06b9dfea01402263f8b6c2449649a5d55ef43720'
_POLL = .01
_READS = ('headers', 'packages', 'builds', 'native_requests', 'unpack_calls')
_PROFILE = {
    'atelier.handlers.material_pairing': ('_inspect', '_original', '_authority', '_revision', '_inputs'),
    'atelier.handlers.costume_components': ('stock_evidence', 'project_issues'),
    'atelier.handlers.costume_textures': ('find',),
    'atelier.asset_evidence': ('snapshot', 'generation', 'review_current', 'revalidate'),
    'atelier.material_owners': ('stock', '_reverse'),
}


def preflight(report):
    """Run before importing any Atelier module, including the config loader."""
    if not __debug__ or not os.environ.get('ATELIER_DATA_DIR'):
        raise ValueError('Use assertions and a disposable ATELIER_DATA_DIR.')
    data = native.checked(os.environ['ATELIER_DATA_DIR'])
    settings = native.checked(data / 'mr_config.json')
    options = json.loads(settings.read_text('utf-8'))
    if not options.get('paks') or not Path(options['paks']).is_absolute():
        raise ValueError('Specify an absolute Paks path to avoid automatic discovery.')
    native.scratch(data, report, native.REPO, options['paks'])
    for child in ('_cache', 'assets/projects', 'assets/exported', 'test-mods'):
        path = native.checked(data / child)
        if path.exists() and any(path.iterdir()):
            raise ValueError('Each cold trial needs a fresh data directory.')


def elapsed(start):
    return round((time.perf_counter_ns() - start) / 1e6, 4)


@contextmanager
def profile(calls):
    """Inclusive times for the loaded backend modules, including job threads."""
    lock = threading.Lock()

    def timed(name, function):
        def invoke(*args, **kwargs):
            start = time.perf_counter_ns()
            try:
                return function(*args, **kwargs)
            finally:
                duration = elapsed(start)
                with lock:
                    row = calls.setdefault(name, dict(n=0, total_ms=0))
                    row['n'] += 1
                    row['total_ms'] += duration
        return invoke

    with ExitStack() as stack:
        for name, attrs in _PROFILE.items():
            module = sys.modules.get(name)
            for attr in attrs:
                if hasattr(module, attr):
                    function = timed(name.split('.')[-1] + '.' + attr, getattr(module, attr))
                    stack.enter_context(patch.object(module, attr, function))
        yield


def measure(report, name, function, n=1, *, launch=None):
    row = report['phases'][name] = dict(ms=[], calls={})
    with profile(row['calls']), bench.read_counts() as counts:
        row['counts'] = counts
        for _ in range(n):
            start = time.perf_counter_ns()
            result = function()
            row['ms'].append(elapsed(start))
            if launch is not None:
                report['process_to_' + name + '_ms'] = elapsed(launch)
    row['summary'] = bench.summary(row['ms'])
    print(name, row['summary'], dict(+counts), flush=True)
    return result


def coverage(case, *, cancel=False):
    """Time completed work. Hold the first real progress checkpoint for cancellation."""
    from atelier import jobs
    started, release = threading.Event(), threading.Event()
    progress = jobs.progress

    def hold(*args, **kwargs):
        started.set()
        if not release.wait(15):
            raise TimeoutError('The cancellation request did not arrive.')
        progress(*args, **kwargs)

    with ExitStack() as stack:
        if cancel:
            stack.enter_context(patch.object(jobs, 'progress', hold))
        reply = case.request('project/coverage', dict(skin_id=EMMA.skin))
        assert reply['ok']
        path = 'jobs/' + reply['job_id']
        if cancel:
            try:
                assert started.wait(15)
                assert case.request(path + '/cancel', {})['ok']
            finally:
                release.set()
        deadline = time.monotonic() + 600
        while (job := case.request(path)['job'])['state'] in jobs.ACTIVE:
            if time.monotonic() > deadline:
                raise TimeoutError('The coverage job did not finish.')
            time.sleep(_POLL)
    # Terminal state is visible before the worker releases its project
    # reservation and removes its workspace. This in-process benchmark must
    # measure the finished job, not race the next POST against that cleanup.
    manager = jobs.manager()
    with manager.lock:
        worker = manager.live.get(reply['job_id'])
    if worker is not None:
        worker.thread.join(max(0, deadline - time.monotonic()))
        if worker.thread.is_alive():
            raise TimeoutError('The coverage worker did not finish cleanup.')
    result = job['result']
    if cancel:
        assert job['state'] == 'cancelled' and result['cancelled'] and not result['ok']
        return job['state']
    assert job['state'] == 'succeeded' and result['ok'] and result['covered'] == [EMMA.source]
    [row] = [row for row in result['rows'] if any(c['gameRel'] == EMMA.source for c in row['gameplay'])]
    assert [c['gameRel'] for c in row['lobby']] == [EMMA.target]
    return result


def paired(case, report, warm, edit_revision=None):
    """Keep candidate-only review work separate from the matched GET requests."""
    from atelier import asset_evidence as reader

    def review(previous=None):
        body = dict(EMMA.edit, previous=previous) if previous else dict(game_rel=EMMA.source)
        if edit_revision is not None:
            body['edit_revision'] = edit_revision
        result = case.request('material_pair', body)
        assert result['ok'] and result['action'] == 'allow' and result['target'] == EMMA.target, result.get('code')
        assert result.get('review_id')
        return result['review_id']

    handle = measure(report, 'pair', review)
    measure(report, 'draft_warm', lambda: review(handle), warm)

    def lookup():
        item = reader.snapshot(EMMA.skin, ('gameplay', 'lobby'), generation=reader.generation())
        assert item.outcome == 'complete'
        return item

    repeated = measure(report, 'evidence_second', lookup)
    report['evidence_digest'] = native.digest(asdict(repeated))

    def unchanged():
        assert lookup() == repeated

    measure(report, 'evidence_warm', unchanged, warm)
    report['reuse'] = {key: not any(report['phases'][key]['counts'][k] for k in _READS)
                       for key in ('draft_warm', 'evidence_second', 'evidence_warm')}


def workload(case, report, warm, launch):
    from atelier import config, index
    from atelier.handlers import asset_labels
    phases = report['phases']
    cache = Path(config._CACHE)

    def size(stage):
        report['cache_bytes'][stage] = dict(total=bench.cache_bytes(cache),
                                           evidence=bench.cache_bytes(cache / 'asset-evidence'))

    def library():
        data = case.request('catalogue/library')
        assert isinstance(data['heroes'], list)
        return len(data['heroes'])

    def browse():
        rows = case.request('browse', query=dict(path=EMMA.source.rsplit('/', 1)[0]))
        assert any(row.get('game_rel') == EMMA.source for row in rows)
        return len(rows)

    def search():
        data = case.request('search', query=dict(q=Path(EMMA.source).name))
        assert not data['building'] and any(row['game_rel'] == EMMA.source for row in data['assets'])

    edit_revision = None

    def editor(inspect):
        nonlocal edit_revision
        query = dict(game_rel=EMMA.source)
        if inspect:
            query['inspect'] = '1'
        reply = case.request('material_params', query=query)
        assert reply['ok'] and reply['game_rel'] == EMMA.source
        edit_revision = reply.get('edit_revision')
        assert any(c['name'] == 'BaseTint' for c in reply['colors'])
        assert bool(reply.get('inspect')) == (report['candidate'] and inspect)

    report['library_heroes'] = measure(report, 'library', library, launch=launch)
    report['folder_entries'] = measure(report, 'browse', browse, launch=launch)
    measure(report, 'search', search, launch=launch)
    measure(report, 'labels_settled', lambda: asset_labels.get_labels(wait=True))
    report['entries'] = len(index.ensure_index())
    assert report['entries'] and not index.index_warnings()
    size('list')
    for name, function in [('library', library), ('browse', browse), ('search', search)]:
        measure(report, name + '_warm', function, warm)

    for name, inspect in [('inspect', True), ('editor', False)]:
        measure(report, name, lambda: editor(inspect))
        measure(report, name + '_warm', lambda: editor(inspect), warm)
        report[name + '_imported'] = case.imported()
        assert report[name + '_imported'] == ([] if inspect and report['candidate'] else [EMMA.source])

    saved = case.project / (EMMA.source + '.json')
    before = native.sha(saved)
    size('editor')
    if report['candidate']:
        paired(case, report, warm, edit_revision)
        size('paired')

    first = measure(report, 'coverage', lambda: coverage(case))
    size('coverage')

    def repeat_coverage():
        assert coverage(case) == first, 'Coverage changed during an unchanged request.'

    measure(report, 'coverage_warm', repeat_coverage, warm)
    report['coverage'] = dict(partial=first['partial'], unmatched=first['unmatched'],
                              rows=len(first['rows']), stable=True)
    report['cancel_state'] = measure(report, 'cancel', lambda: coverage(case, cancel=True))
    size('warm')

    def refresh():
        config.invalidate_index()
        assert len(index.ensure_index()) == report['entries'] and not index.index_warnings()

    measure(report, 'index_refresh', refresh)
    report['project_unchanged'] = case.imported() == [EMMA.source] and native.sha(saved) == before
    assert report['project_unchanged']
    assert not any(Path(config.get_mods_folder()).iterdir())
    initial = ('startup', 'library', 'browse', 'search', 'labels_settled', 'library_warm', 'browse_warm', 'search_warm')
    report['startup_or_search_scan'] = any(phases[name]['counts'][field]
                                           for name in initial for field in ('builds', 'headers'))


def trial(report_dir, number, warm, launch):
    """Only this child imports the measured application. The index must start empty."""
    with ExitStack() as app, bench.working_set() as memory:
        with bench.read_counts() as startup:
            root, report = app.enter_context(native.isolated(report_dir))
        from atelier import config, index
        import io_lib
        assert Path(config.__file__).resolve() == native.REPO / 'atelier/config.py'
        assert Path(io_lib.__file__).resolve() == native.REPO / 'io_lib.py'
        assert index._INDEX is None, 'The index was already warm before the first request.'
        report.update(trial=number, candidate=(native.REPO / 'atelier/handlers/material_pairing.py').is_file(),
                      diagnostic=warm != 20, warm=warm, cache_bytes={}, memory=memory,
                      phases={'startup': dict(ms=[elapsed(launch)], counts=startup)},
                      runtime=sys.version, driver=native.sha(__file__), application_starts=1,
                      scope='WSGI backend with a fresh application cache. OS cache uncontrolled. '
                            'Startup includes the Python launcher and input checks. Coverage polls every 10 ms.')
        case = native.Case(root, EMMA.skin)
        workload(case, report, warm, launch)
        report['tools'] = {name: native.sha(path) for name in ('AtelierNative/AtelierNative.exe', 'UAssetTool.exe')
                           if (path := native.checked(Path(config.TOOLS) / name)).is_file()}


def compare(records):
    """Pool individual requests across matched trials. Keep n, range and tail visible."""
    inputs = ('installed', 'tools', 'runtime', 'driver')
    if len(records) != 6 or any(not row['ok'] or row['diagnostic'] or
                                any(row[key] != records[0][key] for key in inputs) for row in records):
        raise ValueError('Supply six complete matched trials with identical stock, mappings and tools.')
    result = dict(budgets={}, counts={}, checks={}, source={},
                  scope='Backend milliseconds. Fresh application cache per trial. OS cache uncontrolled.')
    for label, group in [('baseline', records[:3]), ('candidate', records[3:])]:
        first = group[0]
        if ({row['trial'] for row in group} != {1, 2, 3}
                or any(row['candidate'] != (label == 'candidate') or row['source_sha'] != first['source_sha']
                       or row['phases'].keys() != first['phases'].keys() for row in group)
                or label == 'baseline' and first['source_sha'] != _BASELINE
                or any(len(phase['ms']) != (20 if name.endswith('_warm') else 1)
                       for row in group for name, phase in row['phases'].items())):
            raise ValueError('Expected trials 1, 2 and 3 for the baseline then the same candidate.')
        result[label] = {name: bench.summary(t for row in group for t in row['phases'][name]['ms'])
                         for name in first['phases']}
        result[label].update({key[:-3]: bench.summary(row[key] for row in group)
                              for key in first if key.startswith('process_to_') and key.endswith('_ms')})
        peaks = [row['memory']['peak_tree_bytes'] for row in group if row['memory']['peak_tree_bytes']]
        result[label]['peak_tree_bytes'] = bench.summary(peaks) if peaks else None
        for key in ('total', 'evidence'):
            result[label]['warm_' + key + '_bytes'] = bench.summary(row['cache_bytes']['warm'][key] for row in group)
        result['source'][label] = first['source_sha']
        result['counts'][label] = {name: {key: sum(row['phases'][name]['counts'][key] for row in group)
                                           for key in phase['counts']} for name, phase in first['phases'].items()}
        result['checks'][label] = dict(
            project_unchanged=all(row['project_unchanged'] for row in group),
            cancellation=all(row['cancel_state'] == 'cancelled' for row in group),
            scan_free=not any(row['startup_or_search_scan'] for row in group))
        if label == 'candidate':
            result['checks'][label]['reuse'] = all(row.get('reuse') and all(row['reuse'].values()) for row in group)
    for name in ('process_to_library', 'library', 'inspect_warm', 'editor_warm'):
        before = result['baseline'][name]['median']
        added = result['candidate'][name]['median'] - before
        limit = max(100, before * .1)
        result['budgets'][name] = dict(added_ms=added, limit_ms=limit, within=added <= limit)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compare', nargs=6, type=Path)
    parser.add_argument('--trial', type=int, choices=(1, 2, 3))
    parser.add_argument('--report-dir', type=Path)
    parser.add_argument('--warm', type=int, default=20)
    parser.add_argument('--launch', type=int, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.compare:
        rows = [json.loads((folder / 'results.json').read_text('utf-8')) for folder in args.compare]
        print(json.dumps(compare(rows), indent=2, allow_nan=False))
        return
    if not args.trial or not args.report_dir or not 1 <= args.warm <= 20:
        parser.error('Choose a trial, a fresh --report-dir and 1 to 20 warm requests.')
    preflight(args.report_dir)
    if not (native.REPO / 'atelier/config.py').is_file():
        parser.error('Run from the root of the checkout under test.')
    if args.launch is not None:
        trial(args.report_dir, args.trial, args.warm, args.launch)
        return
    rev = subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip()
    env = dict(os.environ, ATELIER_SOURCE_SHA=rev, PYTHONDONTWRITEBYTECODE='1')
    command = [sys.executable, '-B', str(Path(__file__).resolve()), *sys.argv[1:], '--launch']
    subprocess.run([*command, str(time.perf_counter_ns())], env=env, check=True)


if __name__ == '__main__':
    main()
