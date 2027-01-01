# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Plan serialized releases from the latest verified main commit."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from atelier.update_protocol import version
from sync_release_changelog import matches_published_changelog

REPOSITORY = 'clownfetus/Atelier'
CHECKS_PATH = '.github/workflows/checks.yml'


def api(path):
    return json.loads(subprocess.check_output(
        ['gh', 'api', f'repos/{REPOSITORY}/{path}'], text=True, encoding='utf-8'))


def trusted_checks(run, commit):
    return (run.get('event') == 'push' and run.get('head_branch') == 'main'
            and run.get('head_sha') == commit and run.get('path') == CHECKS_PATH
            and (run.get('repository') or {}).get('full_name') == REPOSITORY
            and (run.get('head_repository') or {}).get('full_name') == REPOSITORY
            and run.get('status') == 'completed' and run.get('conclusion') == 'success')


def latest_checks(commit):
    # Check the latest attempt, not an earlier green run followed by a failed rerun.
    runs = api(f'actions/workflows/checks.yml/runs?branch=main&event=push&head_sha={commit}&per_page=100')['workflow_runs']
    runs = [run for run in runs if run.get('head_sha') == commit]
    if not runs:
        return None
    run = max(runs, key=lambda row: (row['id'], row.get('run_attempt', 1)))
    return run if trusted_checks(run, commit) else None


def next_patch(previous, tags=()):
    major, minor, patch = version(previous.removeprefix('v'))
    # A deliberately retained draft/tag must never be overwritten by automation.
    occupied = {tag.removeprefix('v') for tag in tags}
    while patch < 99:
        patch += 1
        candidate = f'{major}.{minor}.{patch}'
        if candidate not in occupied:
            return candidate
    raise ValueError('Patch numbers exhausted; choose the next minor release explicitly.')


def event_checks(event):
    trigger = event.get('workflow_run', {})
    return trigger | {'repository': event.get('repository', trigger.get('repository', {}))}


def automatic_plan(event, main_commit, checks, previous, previous_commit, tags=(),
                   *, requested_version=None, changelog=None):
    trigger = event_checks(event)
    if not trusted_checks(trigger, trigger.get('head_sha')):
        return {'release': False, 'reason': 'Only successful main push checks may release.'}
    if not re.fullmatch(r'[0-9a-f]{40}', main_commit) or not trusted_checks(checks or {}, main_commit):
        return {'release': False, 'reason': 'Latest main has not passed Checks yet.'}
    if previous.get('draft') or previous.get('prerelease'):
        raise ValueError('Automatic releases require a stable published baseline.')
    if main_commit == previous_commit:
        return {'release': False, 'reason': 'Latest main is already published.'}
    if requested_version is not None and version(requested_version) > version(previous['tag_name'].removeprefix('v')):
        if not re.search(r'^## ' + re.escape(requested_version) + r' - [0-9]{4}-[0-9]{2}-[0-9]{2}$',
                         changelog or '', re.MULTILINE):
            raise ValueError('Explicit release version requires authored dated changelog notes.')
        if requested_version in {tag.removeprefix('v') for tag in tags}:
            raise ValueError('Explicit release version is already reserved.')
        selected = requested_version
    else:
        selected = next_patch(previous['tag_name'], tags)
    return {'release': True, 'source_commit': main_commit, 'checks_run': str(checks['id']),
            'version': selected, 'reason': 'Release latest verified main.'}


def only_published_metadata(changed, commit, previous):
    changed = set(changed)
    # Keep the existing no-op for a changelog-only edit. Extending it to the
    # version stamp requires exact matching metadata from the latest release.
    if not changed - {'CHANGELOG.md'}:
        return True
    if changed - {'CHANGELOG.md', 'version'}:
        return False
    tag = previous.get('tag_name', '')
    if not re.fullmatch(r'v[0-9]{1,2}\.[0-9]{1,2}\.[0-9]{1,2}', tag):
        return False
    for path in ('CHANGELOG.md', 'version'):
        obj = subprocess.check_output(['git', 'ls-tree', commit, '--', path], cwd=ROOT, text=True)
        if not re.fullmatch(r'100644 blob [0-9a-f]{40}\t' + re.escape(path) + r'\n', obj):
            return False
    stamp = subprocess.check_output(['git', 'show', commit + ':version'], cwd=ROOT)
    if stamp != (tag[1:] + '\n').encode('ascii'):
        return False
    changelog = subprocess.check_output(['git', 'show', commit + ':CHANGELOG.md'], cwd=ROOT)
    return matches_published_changelog(previous, changelog)


def outputs(values):
    print(json.dumps(values, indent=2))
    if os.environ.get('GITHUB_OUTPUT'):
        with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as handle:
            for key, value in values.items():
                handle.write(f'{key}={str(value).lower() if isinstance(value, bool) else value}\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--publishable', help='Recheck automatic publication against the current main head')
    args = parser.parse_args()
    if os.environ.get('GITHUB_REPOSITORY', REPOSITORY) != REPOSITORY:
        raise ValueError('Release automation only runs in ' + REPOSITORY)
    automatic = os.environ.get('GITHUB_EVENT_NAME') == 'workflow_run'
    if args.publishable:
        allowed = True
        if automatic:
            current = api('git/ref/heads/main')['object']['sha']
            allowed = current == args.publishable and latest_checks(current) is not None
        outputs({'publishable': allowed})
        return
    if not automatic:
        commit = os.environ['GITHUB_SHA']
        release_version = os.environ['RELEASE_VERSION'].removeprefix('v')
        version(release_version)
        outputs({'release': True, 'source_commit': commit, 'checks_run': '',
                 'version': release_version})
        return
    event = json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_bytes())
    trigger = event_checks(event)
    if not trusted_checks(trigger, trigger.get('head_sha')):
        outputs({'release': False, 'reason': 'Not a successful main push.'})
        return
    # Resolve main AFTER acquiring the release lock. Even a late, older completion
    # event can release the latest green head instead of displacing its pending run.
    commit = api('git/ref/heads/main')['object']['sha']
    previous = api('releases/latest')
    previous_commit = subprocess.check_output(
        ['git', 'rev-parse', previous['tag_name'] + '^{commit}'], cwd=ROOT, text=True).strip()
    tags = subprocess.check_output(['git', 'tag', '--list'], cwd=ROOT, text=True).splitlines()
    # Draft releases can reserve a version before GitHub creates its git tag.
    tags.extend(release['tag_name'] for release in api('releases?per_page=100'))
    checks = latest_checks(commit)
    if (not re.fullmatch(r'[0-9a-f]{40}', commit) or not trusted_checks(checks or {}, commit)
            or previous.get('draft') or previous.get('prerelease') or commit == previous_commit):
        outputs(automatic_plan(event, commit, checks, previous, previous_commit, tags))
        return
    requested_version = changelog = None
    # Do not automatically downgrade to an unrelated or force-rewound history.
    subprocess.run(['git', 'fetch', '--no-tags', 'origin', commit], cwd=ROOT, check=True)
    subprocess.run(['git', 'merge-base', '--is-ancestor', previous_commit, commit], cwd=ROOT, check=True)
    changed = subprocess.check_output(['git', 'diff', '--name-only', previous_commit, commit],
                                      cwd=ROOT, text=True).splitlines()
    if only_published_metadata(changed, commit, previous):
        outputs({'release': False, 'reason': 'Only release metadata changed.'})
        return
    elif 'version' in changed and not set(changed) - {'CHANGELOG.md', 'version'}:
        # An unexpected stamp or changelog is neither a proven sync nor
        # user-facing app work. Stop for review instead of making a patch.
        raise ValueError('Source-only release metadata does not match the published release.')
    if 'version' in changed:
        requested_version = subprocess.check_output(
            ['git', 'show', commit + ':version'], cwd=ROOT, text=True, encoding='utf-8').strip()
        if version(requested_version) > version(previous['tag_name'].removeprefix('v')):
            changelog = subprocess.check_output(
                ['git', 'show', commit + ':CHANGELOG.md'], cwd=ROOT, text=True, encoding='utf-8')
    outputs(automatic_plan(event, commit, checks, previous, previous_commit, tags,
                           requested_version=requested_version, changelog=changelog))


if __name__ == '__main__':
    main()
