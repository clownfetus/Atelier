# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Shared guards and package readback for opt-in checks. Nothing is installed."""
from collections import Counter
from contextlib import contextmanager
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import sys
import time
from urllib.parse import quote, urlencode
from uuid import uuid4
from wsgiref.util import setup_testing_defaults

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
MOUNT = 'Marvel/Content/Marvel/'


def checked(path):
    path = Path(path).absolute()
    if '..' in path.parts or any(p.is_symlink() or getattr(p, 'is_junction', lambda: False)()
                                 for p in (path, *path.parents)):
        raise ValueError('Choose a scratch path without links or junctions.')
    return path.resolve()


def scratch(data, report, repo, game):
    data, report = checked(data), checked(report)
    forbidden = [Path(p).resolve() for p in (repo, game,
                 *(os.getenv(name) for name in ('OneDrive', 'OneDriveCommercial', 'APPDATA', 'LOCALAPPDATA'))) if p]
    if (report.exists() or report.is_relative_to(data) or data.is_relative_to(report)
            or any(p.is_relative_to(b) or b.is_relative_to(p) for b in forbidden for p in (data, report))):
        raise ValueError('Use separate disposable data and a fresh report outside the app and game.')
    settings = checked(data / 'mr_config.json')
    mods = checked(data / 'test-mods')
    if (not settings.is_file() or not mods.is_dir() or
            checked(json.loads(settings.read_text('utf-8-sig')).get('mods_folder') or '.') != mods):
        raise ValueError('Set up isolated application data with a test-mods destination first.')
    for child in ('Tools', 'assets', 'assets/projects', 'assets/exported', '_cache', '_state'):
        checked(data / child)
    return report


def sha(file):
    with Path(file).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def digest(record):
    return hashlib.sha256(json.dumps(record, sort_keys=True, ensure_ascii=False, separators=(',', ':'),
                                     allow_nan=False).encode('utf-8')).hexdigest()


def exact_packages(rows, selected):
    actual = Counter(rows)
    if not selected or actual != Counter((path + '.uasset', MOUNT) for path in selected):
        raise AssertionError('The export contains a missing, duplicate or unselected package or mount.')
    return sorted(selected)


def exact_directory(rows, ids, selected, sidecars):
    """Check package names, every owned data chunk, and the one container header."""
    assert set(sidecars) <= set(selected) and len(set(selected)) == len(selected)
    expected = {(path + '.uasset', MOUNT): (path, 1) for path in selected}
    for path, suffixes in sidecars.items():
        for ext in suffixes:
            assert ext in {'.ubulk', '.uptnl'} and (path + ext, MOUNT) not in expected
            expected[path + ext, MOUNT] = path, 2 if ext == '.ubulk' else 3
    assert Counter(name for name, _ in rows) == Counter(expected.keys())
    assert all(len(chunk) == 12 for chunk in ids)
    assert len([chunk for chunk in ids if chunk[-1] == 6]) == 1
    assert Counter(i for _, i in rows) == Counter(i for i, chunk in enumerate(ids) if chunk[-1] != 6)
    owners = {expected[name][0]: ids[i][:8] for name, i in rows if expected[name][1] == 1}
    assert len(set(owners.values())) == len(selected)
    for name, index in rows:
        path, kind = expected[name]
        assert ids[index][:8] == owners[path] and ids[index][-1] == kind
    return sorted(owners)


def installation():
    from atelier import config, index
    files = sorted((p.name, p.stat().st_size, p.stat().st_mtime_ns) for p in Path(config.PAKS).iterdir()
                   if p.is_file() and p.suffix.lower() in ('.ucas', '.utoc', '.pak'))
    sources = [Path(path).name for path in index._index_utocs()]
    if not sources or not files:
        raise ValueError('No stock containers could be checked.')
    return dict(mapping=Path(config.USMAP).name, mapping_sha256=sha(config.USMAP),
                order=sources, file_count=len(files), files_sha256=digest(files))


@contextmanager
def isolated(report):
    if not __debug__ or not os.getenv('ATELIER_DATA_DIR'):
        raise ValueError('Enable assertions and configure disposable ATELIER_DATA_DIR first.')
    data = checked(os.environ['ATELIER_DATA_DIR'])
    from atelier import config
    root = scratch(data, report, REPO, Path(config.PAKS).resolve())
    if (Path(config.DATA_ROOT).resolve() != data or checked(config.get_mods_folder()) != data / 'test-mods'
            or checked(config.PROJECTS_ROOT) != data / 'assets' / 'projects'
            or checked(config.ASSETS_MODS) != data / 'assets' / 'exported'):
        raise ValueError('The active configuration is outside the disposable data root.')
    root.mkdir(parents=True, exist_ok=False)
    from atelier import storage
    from atelier.web import routes
    result = dict(ok=False, in_game_verified=False, cases={})
    try:
        result['installed'] = installation()
        result['source_sha'] = os.environ.get('ATELIER_SOURCE_SHA', '')
        yield root, result
        result['ok'] = True
    finally:
        routes.shutdown(15)
        result['manifest_unchanged'] = installation() == result['installed']
        result['ok'] &= result['manifest_unchanged']
        storage.atomic_json(root / 'results.json', result)
        if not result['manifest_unchanged']:
            raise AssertionError('Stock inputs changed during the run.')


class Case:
    """A new project pinned on every request. Call only the normal Bottle handlers."""

    def __init__(self, root, name):
        from atelier import config
        self.name = 'AssetCheck-' + uuid4().hex[:12]
        self.project = checked(Path(config.PROJECTS_ROOT) / self.name)
        self.project.mkdir(parents=True, exist_ok=False)
        self.report = checked(root / name)
        self.report.mkdir(exist_ok=False)
        self.timings = []

    def request(self, endpoint, body=None, *, query=None):
        from atelier.web import routes
        assert body is None or isinstance(body, dict)
        if endpoint == 'install_mod':
            assert body['copy_to_mods'] is False and body.get('export_check') == 'new'
        env = {}
        setup_testing_defaults(env)
        payload = b'' if body is None else json.dumps(body, allow_nan=False).encode()
        env.update(REQUEST_METHOD='GET' if body is None else 'POST', PATH_INFO='/api/' + endpoint,
                   QUERY_STRING=urlencode(query or {}), HTTP_X_ATELIER_PROJECT=quote(self.name),
                   CONTENT_TYPE='application/json', CONTENT_LENGTH=str(len(payload)),
                   **{'wsgi.input': io.BytesIO(payload)})
        status = []
        start = time.perf_counter()
        response = routes.app(env, lambda line, headers, exc_info=None: status.append(line))
        try:
            raw = b''.join(response)
            assert status and status[0].startswith('200 '), (endpoint, status)
            return json.loads(raw)
        finally:
            if hasattr(response, 'close'):
                response.close()
            if not endpoint.startswith('jobs/'):
                self.timings.append(dict(endpoint=endpoint, seconds=time.perf_counter() - start))

    def job(self, endpoint, body):
        from atelier import jobs
        start = time.perf_counter()
        reply = self.request(endpoint, body)
        assert reply['ok'] and reply.get('job_id'), endpoint
        while True:
            job = self.request('jobs/' + reply['job_id'])['job']
            if job['state'] not in jobs.ACTIVE:
                break
            time.sleep(.1)
        self.timings.append(dict(endpoint=endpoint + ' (completed)', seconds=time.perf_counter() - start))
        assert job['state'] == 'succeeded' and job['result']['ok'], (endpoint, job['state'])
        return job['result']

    def imported(self):
        from atelier import config
        from atelier.web.browse import all_imported
        with config.project_context(str(self.project)):
            return sorted(row['game_rel'] for row in all_imported())

    def export(self, selected, label, *, refuse=False, sidecars=None):
        from atelier import config
        from atelier.web import routes
        from unittest.mock import patch
        review = self.request('project/export_dependencies', {'items': selected})
        assert review['ok'] and sorted(review['selected']) == sorted(selected)
        assert (review['action'] == 'block') is refuse
        mod = 'AssetCheck' + uuid4().hex[:12]
        payload = dict(mod_name=mod, items=selected, copy_to_mods=False, export_check='new',
                       dependency_check=review.get('dependency_check'))
        # Trip immediately if a change ever tries to invoke the install path.
        with patch.object(routes, '_install_to_mods', side_effect=AssertionError('Export only')) as installer:
            receipt = self.request('install_mod', payload)
            installer.assert_not_called()
        if refuse:
            assert not receipt['ok'] and not receipt.get('artifacts')
            assert not list(Path(config.ASSETS_MODS).glob(mod + '*'))
            return dict(selected=selected, blocked=True, required=review['required'],
                        issues=[{k: row.get(k) for k in ('code', 'path', 'owner')} for row in review['issues']])
        assert receipt['ok'] and not receipt['skipped']
        assert sorted(receipt['applied_paths']) == sorted(selected)
        files = [checked(path) for path in receipt['artifacts']]
        assert files and all(p.parent == checked(config.ASSETS_MODS) and p.name.startswith(mod) for p in files)
        folder = self.report / label
        folder.mkdir()
        reopened = reopen(files, folder, selected, sidecars=sidecars)
        results = dict(selected=selected, applied=receipt['applied_paths'], skipped=receipt['skipped'],
                       files={p.name: sha(p) for p in files}, packages=sorted(reopened), sidecars=sidecars or {},
                       dependency_outcome=review['outcome'], collisions=collision(files, mod))
        return results, reopened


def reopen(files, folder, selected, *, sidecars=None):
    import io_lib
    from atelier import config, index, tools
    [utoc] = [p for p in files if p.suffix == '.utoc']
    toc = io_lib.parse_toc(str(utoc))
    rows = [(index._virtual_path(path), i) for path, i in io_lib.parse_dir_index(toc)]
    exact_directory(rows, toc.chunk_ids, selected, sidecars or {})
    assert all(toc.offlen[i][1] > 0 for _, i in rows)
    containers = folder / 'containers'
    containers.mkdir()
    for source in [*files, *(Path(config.PAKS) / name for name in ('global.utoc', 'global.ucas'))]:
        shutil.copy2(source, containers / source.name)
    out = folder / 'reopened'
    result = tools.uat(['extract_iostore_legacy', str(containers), str(out),
                        '--filter', *[Path(p).name for p in selected]], timeout=180)
    assert result.returncode == 0
    exact_packages([index._virtual_path(p.relative_to(out).as_posix()) for p in out.rglob('*.uasset')], selected)
    assets = {name: checked(out / MOUNT / (name + '.uasset')) for name in selected}
    assert all(p.is_file() and p.stat().st_size for p in assets.values())
    return assets


def collision(files, mod):
    from atelier import config, install_conflicts
    destination = checked(Path(config.DATA_ROOT) / 'test-mods' / mod)
    destination.mkdir()
    assert install_conflicts.scan(files, destination) == {'conflicts': [], 'unreadable': []}
    for source in files:
        shutil.copy2(source, destination / source.name.replace(mod, 'Other', 1))
    actual = install_conflicts.scan(files, destination)
    assert not actual['unreadable'] and actual['conflicts']
    return [row['paths'] for row in actual['conflicts']]
