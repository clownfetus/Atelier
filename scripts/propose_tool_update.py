# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Check a tool proposal on both platforms before offering the exact lock for review."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

import toolchain as tc


def plan(folder):
    lock = tc.load_lock()
    changes = tc.cmd_outdated(lock)
    if changes:
        folder.mkdir(parents=True, exist_ok=True)
        for name, old, version in changes:
            if not re.fullmatch(r'[0-9][0-9A-Za-z.+_-]*', version):
                raise ValueError(f'Unexpected release version for {name}')
            print(f'{name}: {old} -> {version}')
            tc.cmd_bump(lock, name, version, folder / 'tools.lock.json')
    with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as out:
        print('changed=' + str(bool(changes)).lower(), file=out)


def changes_in(lock):
    before = tc.load_lock()
    updates = {}
    for candidate in lock['tools']:
        old = tc.tool(before, candidate['name'])
        if candidate == old:
            continue
        if not old.get('updatable') or not old.get('upstream'):
            raise ValueError(f"Unexpected change to {old['name']}")
        # The proposal can only change versions and the corresponding release file hashes/URLs.
        name, version = old['name'], candidate['version']
        if not re.fullmatch(r'[0-9][0-9A-Za-z.+_-]*', version) or old['version'] == version:
            raise ValueError(f'Invalid proposal for {name}')
        updates[name] = f"{name}: {old['version']} -> {version}"
        old['version'] = version
        upstream = old['upstream']
        for platform, asset in old['assets'].items():
            new = candidate['assets'][platform]
            asset['url'] = (f"https://github.com/{upstream['github']}/releases/download/"
                            f"{upstream.get('tag_prefix', '')}{version}/{upstream['asset_pattern'][platform]}")
            asset['sha256'] = new['sha256']
            for member, spec in asset['extract'].items():
                spec['sha256'] = new['extract'][member]['sha256']
    if not updates or before != lock:
        raise ValueError('Expected only new upstream releases in the proposed lock')
    return updates


def run(*args):
    return subprocess.check_output(args, text=True, encoding='utf-8').strip()


def open_pr(branch, sha):
    rows = json.loads(run('gh', 'pr', 'list', '--head', branch, '--base', 'main',
                          '--state', 'open', '--json', 'url,headRefOid,isCrossRepository'))
    return next((row['url'] for row in rows if not row['isCrossRepository'] and row['headRefOid'] == sha), None)


def publish(summary):
    files = ('toolchain/tools.lock.json', 'toolchain/channel.json')
    # The same proposal gets one branch across daily runs. Never overwrite a maintainer's work.
    branch = 'tool-updates/' + run('git', 'hash-object', files[1])[:16]
    repo = f"{os.environ['GITHUB_SERVER_URL']}/{os.environ['GITHUB_REPOSITORY']}"
    compare = f'{repo}/compare/main...{branch}?expand=1'
    with open(os.environ['GITHUB_STEP_SUMMARY'], 'a', encoding='utf-8') as out:
        print(f'[Update branch]({repo}/tree/{branch}) · [Open a maintainer PR]({compare})', file=out)
    print(f'Proposed branch: {repo}/tree/{branch}', flush=True)
    ref = 'refs/heads/' + branch
    if run('git', 'ls-remote', '--heads', 'origin', ref):
        run('git', 'fetch', '--no-tags', 'origin', ref)
        run('git', 'diff', '--quiet', 'FETCH_HEAD', '--', *files)
        sha = run('git', 'rev-parse', 'FETCH_HEAD')
    else:
        run('git', 'add', '--', *files)
        run('git', '-c', 'user.name=atelier-bot', '-c', 'user.email=atelier-bot@users.noreply.github.com',
            'commit', '-m', 'Update pinned tools', '-m', summary)
        run('git', 'push', 'origin', 'HEAD:' + ref)
        sha = run('git', 'rev-parse', 'HEAD')
    url = open_pr(branch, sha)
    if not url:
        body = (summary + '\n\nRelease hashes and command probes passed on Windows and Linux. '
                'Before merging, run the native suites with a real installation. Merging updates '
                'the channel in Settings → Export & tools → Tools.')
        try:
            url = run('gh', 'pr', 'create', '--head', branch, '--base', 'main',
                      '--title', 'Update pinned tools', '--body', body)
        except subprocess.CalledProcessError:
            # Another maintainer can open a PR between the list and create calls.
            url = open_pr(branch, sha)
            if not url:
                print(f'::error::Could not open the PR. A maintainer can review and create it at {compare}')
                raise
    if not url:
        raise RuntimeError(f'Missing pull request URL. Review {compare}')
    print(url)
    with open(os.environ['GITHUB_STEP_SUMMARY'], 'a', encoding='utf-8') as out:
        print(f'\n[Review tool updates]({url})', file=out)


def main(action, folder):
    if action == 'plan':
        return plan(folder)
    proposed = folder / 'tools.lock.json'
    lock = tc.load_lock(proposed)
    changes = changes_in(lock)
    if action == 'verify':
        dest = folder / 'tools'
        tc.cmd_fetch(lock, tc.HOST, dest, list(changes))
        issues = tc.cmd_verify(lock, tc.HOST, dest, only=list(changes))
        if issues:
            raise RuntimeError('\n'.join(issues))
        print(f'Checked {", ".join(changes)} on {tc.HOST}')
    elif action == 'publish':
        shutil.copyfile(proposed, tc.LOCK)
        tc.cmd_channel(lock, tc.LOCK.with_name('channel.json'))
        publish('\n'.join(changes.values()))
    else:
        raise ValueError(action)


if __name__ == '__main__':
    main(sys.argv[1], Path(os.environ['RUNNER_TEMP']) / 'tool-proposal')
