# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Record published release metadata on main without losing concurrent notes."""
import argparse
import base64
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

from prepare_release import REPOSITORY, ROOT, git, merge_changelog_history, render_changelog, split_changelog
from atelier.update_protocol import version


def pending_blocks(sections):
    body = sections.get('Unreleased', '').partition('\n')[2].strip()
    return [block.strip() for block in re.split(r'\n(?=- |### )', body) if block.strip()]


def synchronize(current, source, released):
    intro, sections = split_changelog(merge_changelog_history(current, released))
    # Remove only unchanged notes that this release consumed. New and revised
    # notes on main survive, as do pending notes alongside an authored release.
    consumed = Counter(pending_blocks(split_changelog(source)[1]))
    consumed.subtract(pending_blocks(split_changelog(released)[1]))
    remaining = []
    heading = None
    heading_kept = False
    for block in pending_blocks(sections):
        if block.startswith('### '):
            heading, heading_kept = block, False
            continue
        if consumed[block] > 0:
            consumed[block] -= 1
        else:
            if heading and not heading_kept:
                remaining.append(heading)
                heading_kept = True
            remaining.append(block)
    sections['Unreleased'] = ('## Unreleased\n\n' + '\n\n'.join(remaining)).strip()
    return render_changelog(intro, sections)


def api(path, payload=None):
    command = ['gh', 'api', path if path == 'graphql' else f'repos/{REPOSITORY}/{path}']
    if payload is not None:
        command += ['--method', 'POST', '--input', '-']
    return json.loads(subprocess.check_output(command, text=True, encoding='utf-8',
                      input=json.dumps(payload) if payload is not None else None, stderr=subprocess.PIPE))


def matches_published_changelog(release, data):
    if release.get('draft') is not False or release.get('prerelease') is not False or not release.get('published_at'):
        return False
    assets = [asset for asset in release.get('assets', []) if asset.get('name') == 'CHANGELOG.md']
    return (len(assets) == 1 and assets[0].get('size') == len(data)
            and assets[0].get('digest') == 'sha256:' + hashlib.sha256(data).hexdigest())


def release_source(tag):
    obj = api('git/ref/tags/' + tag)['object']
    for _ in range(5):
        sha = obj['sha']
        if not re.fullmatch(r'[0-9a-f]{40}', sha):
            break
        if obj['type'] == 'commit':
            return sha
        if obj['type'] != 'tag':
            break
        obj = api('git/tags/' + sha)['object']
    raise ValueError('Expected a published tag resolving to an exact commit.')


MAIN = 'git/ref/heads/main'


def read_main_file(name, head):
    file = api(f'contents/{name}?ref={head}')
    if file['type'] != 'file' or file['encoding'] != 'base64':
        raise ValueError('Unexpected release metadata file: ' + name)
    return base64.b64decode(file['content']).decode('utf-8')


def sync_main(release_version, source_commit, published_changelog, *, no_changelog=False):
    version(release_version)
    if not re.fullmatch(r'[0-9a-f]{40}', source_commit):
        raise ValueError('Expected the exact release source commit.')
    tag = 'v' + release_version
    release = api('releases/tags/' + tag)
    if release.get('tag_name') != tag or not matches_published_changelog(release, published_changelog):
        raise ValueError('Expected the exact changelog asset from the published stable release.')
    if release_source(tag) != source_commit:
        raise ValueError('The published tag does not match this release source.')
    released = published_changelog.decode('utf-8')
    if no_changelog:
        source_bytes = subprocess.check_output(['git', 'show', source_commit + ':CHANGELOG.md'], cwd=ROOT)
        if published_changelog != source_bytes:
            raise ValueError('A release without notes must carry the unchanged source changelog.')
        source = released
    else:
        if release_version not in split_changelog(released)[1]:
            raise ValueError('Published changelog is missing this release.')
        source = git('show', source_commit + ':CHANGELOG.md')
    for attempt in range(3):
        if api('releases/latest')['tag_name'] != tag:
            print('Not recording Atelier ' + release_version + ': a different stable release is latest.')
            return
        head = api(MAIN)['object']['sha']
        if head != source_commit:
            comparison = api(f'compare/{source_commit}...{head}')
            if comparison.get('status') != 'ahead' or comparison.get('merge_base_commit', {}).get('sha') != source_commit:
                raise ValueError('The released source is not an ancestor of main.')
        current = read_main_file('CHANGELOG.md', head)
        current_version = read_main_file('version', head)
        updated = current if no_changelog else synchronize(current, source, released)
        stamp = release_version + '\n'
        if updated == current and current_version == stamp:
            print('Main already records Atelier ' + release_version)
            return
        if version(current_version.strip()) > version(release_version):
            raise ValueError('Refusing to lower the version recorded on main.')
        # Only append to the main snapshot we inspected. GitHub rejects the
        # whole commit if the head moved, including a forced ref rewind.
        try:
            record_metadata(head, release_version, None if no_changelog else updated, stamp)
        except subprocess.CalledProcessError as error:
            if attempt == 2 or not stale_head(error):
                raise
        else:
            print('Recorded Atelier ' + release_version + ' metadata on main')
            return


def stale_head(error):
    try:
        errors = json.loads(error.stdout)['errors']
        return bool(errors) and all(item['type'] == 'STALE_DATA' for item in errors)
    except (TypeError, ValueError, KeyError):
        return False


def record_metadata(head, release_version, changelog, stamp):
    request = {
        'query': 'mutation($input: CreateCommitOnBranchInput!) '
                 '{ createCommitOnBranch(input: $input) { commit { oid } } }',
        'variables': {'input': {
            'branch': {'repositoryNameWithOwner': REPOSITORY, 'branchName': 'main'},
            'expectedHeadOid': head,
            'message': {'headline': f'docs: record Atelier {release_version} release in changelog [skip ci]'},
            'fileChanges': {'additions': [
                {'path': name, 'contents': base64.b64encode(content.encode('utf-8')).decode('ascii')}
                for name, content in [('CHANGELOG.md', changelog), ('version', stamp)] if content is not None
            ]},
        }},
    }
    result = api('graphql', request)
    oid = ((result.get('data') or {}).get('createCommitOnBranch') or {}).get('commit', {}).get('oid', '')
    if result.get('errors') or not re.fullmatch(r'[0-9a-f]{40}', oid):
        raise ValueError('GitHub did not confirm the release metadata commit.')



def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version', required=True)
    parser.add_argument('--source', required=True)
    parser.add_argument('--changelog', type=Path, required=True)
    args = parser.parse_args()
    if os.environ.get('GITHUB_REPOSITORY', REPOSITORY) != REPOSITORY:
        raise ValueError('Release changelog updates only run in ' + REPOSITORY)
    sync_main(args.version, args.source, args.changelog.read_bytes(),
              no_changelog=os.environ.get('ATELIER_NO_CHANGELOG') == 'true')


if __name__ == '__main__':
    main()
