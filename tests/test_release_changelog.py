# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Release notes move out of Unreleased and survive concurrent edits on main."""
import base64
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import prepare_release as P
import sync_release_changelog as S

INTRO = '# Changelog\n\nFull release numbers identify Atelier updates.'
OLD = '## 1.1.7 — 2026-11-02\n\n- Previous fix.'


def document(pending='', releases=OLD):
    return f'{INTRO}\n\n## Unreleased\n\n{pending}\n\n{releases}\n'


class Preparation(unittest.TestCase):
    def test_no_changelog_marker_applies_only_to_the_exact_release(self):
        subject = 'Folder repairs\n\nAtelier-No-Changelog: v1.2.21\n'
        self.assertTrue(P.omit_changelog(subject, '1.2.21'))
        self.assertFalse(P.omit_changelog(subject, '1.2.22'))
        self.assertFalse(P.omit_changelog('Quote: Atelier-No-Changelog: v1.2.21', '1.2.21'))
        original = document('- Keep pending changes.')
        self.assertEqual(P.prepare_changelog(original, '1.2.21', '2026-12-12',
                                             ['Add mods fix'], omitted=True), original)

    def test_authored_notes_move_to_numbered_release_and_keep_intro_separate(self):
        notes = '### Fixes\n\n- Read the newest game patch.\n  Keep texture references consistent.\n\n- Another fix.'
        result = P.prepare_changelog(document(notes), '1.1.8', '2026-11-05', ['Commit title'])
        intro, sections = P.split_changelog(result)
        self.assertEqual(intro, INTRO)
        self.assertEqual(sections['Unreleased'], '## Unreleased')
        self.assertEqual(sections['1.1.8'], '## 1.1.8 — 2026-11-05\n\n' + notes)
        self.assertEqual(sections['1.1.7'], OLD)
        self.assertNotIn('Commit title', result)

    def test_commit_titles_fill_empty_pending_notes(self):
        result = P.prepare_changelog(document(), '1.1.8', '2026-11-05', ['Fix preview', 'Fix export'])
        self.assertIn('## 1.1.8 — 2026-11-05\n\n- Fix preview\n- Fix export', result)
        self.assertNotIn(INTRO, P.split_changelog(result)[1]['1.1.8'])

    def test_plain_branch_merge_uses_the_merged_commit_titles(self):
        with tempfile.TemporaryDirectory(prefix='atelier-changelog-merge-') as directory:
            root = Path(directory)

            def git(*args):
                subprocess.run(['git', '-c', 'user.name=Release tests', '-c', 'user.email=tests@example.invalid', *args],
                               cwd=root, check=True, capture_output=True)

            git('init', '-q', '--initial-branch=main')
            change = root / 'preview.txt'
            change.write_text('original', encoding='utf-8')
            git('add', 'preview.txt')
            git('commit', '-qm', 'Previous release')
            git('tag', 'v1.1.7')
            git('switch', '-qc', 'preview')
            change.write_text('updated', encoding='utf-8')
            git('commit', '-qam', 'Fix preview')
            git('switch', '-q', 'main')
            git('merge', '--no-ff', '-qm', 'Merge branch preview', 'preview')
            with patch.object(P, 'ROOT', root):
                summaries = P.release_commit_summaries('v1.1.7')

        result = P.prepare_changelog(document(), '1.1.8', '2026-11-05', summaries)
        self.assertEqual(P.split_changelog(result)[1]['1.1.8'], '## 1.1.8 — 2026-11-05\n\n- Fix preview')

    def test_empty_release_notes_stop_preparation(self):
        with self.assertRaisesRegex(ValueError, 'No release notes'):
            P.prepare_changelog(document(), '1.1.8', '2026-11-05', [])

    def test_existing_authored_release_keeps_notes_for_next_version(self):
        original = document('- Next version.', '## 1.1.8\n\n- Ready to ship.\n\n' + OLD)
        result = P.prepare_changelog(original, '1.1.8', '2026-11-05', ['Fallback'])
        self.assertEqual(P.split_changelog(result)[1], P.split_changelog(original)[1])
        self.assertEqual(P.prepare_changelog(result, '1.1.8', '2026-11-06', []), result)

    def test_history_merges_numerically_and_preserves_current_corrections(self):
        current = document('- Pending.', '## 1.1.7\n\n- Corrected notes.')
        historical = document('- Stale pending.', '## 1.1.10\n\n- Newer.\n\n' + OLD)
        result = P.merge_changelog_history(current, historical)
        self.assertIn('- Pending.', result)
        self.assertIn('- Corrected notes.', result)
        self.assertNotIn('Stale pending', result)
        self.assertNotIn('Previous fix', result)
        self.assertLess(result.index('## 1.1.10'), result.index('## 1.1.7'))

    def test_history_skips_repeated_unreleased_in_published_changelog(self):
        # The published 1.1.8 changelog repeats Unreleased after every version.
        current = document('- Pending.', '## 1.1.7\n\n- Corrected notes.')
        historical = ('# Changelog\n\n## 1.1.8 — 2026-11-05\n\n- Shipped.\n\n'
                      '## Unreleased\n\n- Stale one.\n\n## 1.1.7 — 2026-11-02\n\n- Old notes.\n\n'
                      '## Unreleased\n\n- Stale two.\n')
        result = P.merge_changelog_history(current, historical)
        self.assertEqual(result.count('## Unreleased'), 1)
        self.assertIn('- Pending.', result)
        self.assertIn('- Shipped.', result)
        self.assertIn('- Corrected notes.', result)
        self.assertNotIn('Stale', result)
        with self.assertRaises(ValueError):
            P.split_changelog(historical)


class Synchronization(unittest.TestCase):
    def setUp(self):
        self.source = document('- Ship this fix.\n  With detail.\n\n- Ship another fix.')
        self.released = P.prepare_changelog(self.source, '1.1.8', '2026-11-05', [])

    def test_main_receives_published_notes_and_clears_shipped_pending_notes(self):
        result = S.synchronize(self.source, self.source, self.released)
        self.assertEqual(result, self.released)
        self.assertEqual(S.synchronize(result, self.source, self.released), result)

    def test_new_and_revised_pending_notes_and_history_corrections_survive(self):
        current = document('- New fix.\n\n- Ship this fix.\n  With revised detail.\n\n- Ship another fix.',
                           '## 1.1.7\n\n- Corrected previous notes.')
        result = S.synchronize(current, self.source, self.released)
        sections = P.split_changelog(result)[1]
        self.assertIn('- New fix.', sections['Unreleased'])
        self.assertIn('With revised detail.', sections['Unreleased'])
        self.assertNotIn('Ship another fix', sections['Unreleased'])
        self.assertIn('With detail.', sections['1.1.8'])
        self.assertIn('Corrected previous notes', sections['1.1.7'])
        self.assertEqual(S.synchronize(result, self.source, self.released), result)

    def test_pending_notes_beside_an_authored_release_are_not_consumed(self):
        source = document('- For the next release.', '## 1.1.8\n\n- Ship this.\n\n' + OLD)
        released = P.prepare_changelog(source, '1.1.8', '2026-11-05', [])
        self.assertIn('- For the next release.', S.synchronize(source, source, released))

    def test_concurrent_notes_keep_their_heading_and_empty_headings_disappear(self):
        source = document('### Added\n\n- Shipped feature.\n\n### Fixed\n\n- Shipped fix.')
        released = P.prepare_changelog(source, '1.1.8', '2026-11-05', [])
        current = source.replace('- Shipped fix.', '- New fix.\n\n- Shipped fix.')
        result = S.synchronize(current, source, released)
        self.assertEqual(P.split_changelog(result)[1]['Unreleased'], '## Unreleased\n\n### Fixed\n\n- New fix.')

    def test_sync_does_not_remove_newer_releases(self):
        current = document('- Later fix.', '## 1.1.9\n\n- Already recorded.\n\n' + OLD)
        result = S.synchronize(current, self.source, self.released)
        self.assertIn('## 1.1.9', result)
        self.assertLess(result.index('## 1.1.9'), result.index('## 1.1.8'))

    def setUp_metadata(self):
        self.source_commit = 'a' * 40
        self.head = 'b' * 40
        self.latest = 'v1.1.8'
        self.current = self.source
        self.stamp = '1.1.4\n'
        self.release = dict(
            tag_name='v1.1.8', draft=False, prerelease=False, published_at='2026-11-05T22:40:06Z',
            assets=[{'name': 'CHANGELOG.md', 'size': len(self.released.encode()),
                     'digest': 'sha256:' + hashlib.sha256(self.released.encode()).hexdigest()}],
        )
        self.tag_object = {'type': 'commit', 'sha': self.source_commit}
        self.ancestry = True
        self.concurrent_heads = 0
        self.on_update = None
        self.calls = []
        self.commits = []

    def fake_api(self, path, payload=None):
        self.calls.append((path, payload))
        if path == 'releases/tags/v1.1.8':
            return self.release
        if path == 'releases/latest':
            return {'tag_name': self.latest}
        if path == 'git/ref/tags/v1.1.8':
            return {'object': self.tag_object}
        if path == 'git/tags/' + 'f' * 40:
            return {'object': {'type': 'commit', 'sha': self.source_commit}}
        if path == S.MAIN:
            return {'object': {'sha': self.head}}
        if path == f'compare/{self.source_commit}...{self.head}':
            return {'status': 'ahead' if self.ancestry else 'diverged',
                    'merge_base_commit': {'sha': self.source_commit}}
        if path == 'contents/CHANGELOG.md?ref=' + self.head or path == 'contents/version?ref=' + self.head:
            value = self.current if path.startswith('contents/CHANGELOG') else self.stamp
            return {'type': 'file', 'encoding': 'base64', 'content': base64.b64encode(value.encode()).decode()}
        if path == 'graphql':
            if 'CreateCommitOnBranchInput!' not in payload['query']:
                raise AssertionError('Unexpected commit mutation.')
            self.commits.append(payload['variables']['input'])
            if self.on_update:
                self.on_update()
            return {'data': {'createCommitOnBranch': {'commit': {'oid': 'e' * 40}}}}
        raise AssertionError(f'Unexpected GitHub request: {path}')

    def sync(self, changelog=None):
        with patch.object(S, 'api', self.fake_api), patch.object(S, 'git', return_value=self.source) as git:
            S.sync_main('1.1.8', self.source_commit, self.released.encode() if changelog is None else changelog)
        return git

    def test_atomically_updates_both_files_at_the_same_pinned_main(self):
        self.setUp_metadata()
        self.tag_object = {'type': 'tag', 'sha': 'f' * 40}
        git = self.sync()
        git.assert_called_once_with('show', self.source_commit + ':CHANGELOG.md')
        self.assertEqual(len(self.commits), 1)
        commit = self.commits[0]
        self.assertEqual(commit['branch'], {'repositoryNameWithOwner': P.REPOSITORY, 'branchName': 'main'})
        self.assertEqual(commit['expectedHeadOid'], self.head)
        self.assertIn('[skip ci]', commit['message']['headline'])
        self.assertEqual(self.committed_files(), {'CHANGELOG.md': self.released, 'version': '1.1.8\n'})

    def test_no_changelog_sync_records_only_version(self):
        self.setUp_metadata()
        raw = self.source.encode()
        self.release['assets'] = [{'name': 'CHANGELOG.md', 'size': len(raw),
                                   'digest': 'sha256:' + hashlib.sha256(raw).hexdigest()}]
        self.current = self.source + '\n- New concurrent change.\n'
        with patch.object(S, 'api', self.fake_api), patch.object(S.subprocess, 'check_output', return_value=raw):
            S.sync_main('1.1.8', self.source_commit, raw, no_changelog=True)
        self.assertEqual(self.committed_files(), {'version': '1.1.8\n'})

    def committed_files(self):
        return {file['path']: base64.b64decode(file['contents']).decode()
                for file in self.commits[-1]['fileChanges']['additions']}

    @staticmethod
    def stale_error():
        return subprocess.CalledProcessError(
            1, 'gh', output=json.dumps({'data': {'createCommitOnBranch': None},
                                        'errors': [{'type': 'STALE_DATA'}]}), stderr='gh: The head changed.'
        )

    def test_ref_conflict_refetches_main_and_preserves_the_concurrent_note(self):
        self.setUp_metadata()
        original = self.head

        def change_main_once():
            if self.head == original:
                self.head = 'c' * 40
                self.current = self.source.replace('## Unreleased', '## Unreleased\n\n- Merged during publication.')
                raise self.stale_error()

        self.on_update = change_main_once
        self.sync()
        self.assertEqual([commit['expectedHeadOid'] for commit in self.commits], [original, self.head])
        result = self.committed_files()['CHANGELOG.md']
        pending = P.split_changelog(result)[1]['Unreleased']
        self.assertEqual(pending, '## Unreleased\n\n- Merged during publication.')

    def test_repairs_a_stale_stamp_even_if_notes_already_match(self):
        self.setUp_metadata()
        self.current = self.released
        self.sync()
        self.assertEqual(self.committed_files()['version'], '1.1.8\n')

    def test_repeated_sync_does_not_create_another_commit(self):
        self.setUp_metadata()
        self.current = self.released
        self.stamp = '1.1.8\n'
        self.sync()
        self.assertEqual(self.commits, [])

    def test_non_published_or_tampered_release_metadata_never_writes(self):
        for field, value in [('draft', True), ('prerelease', True), ('published_at', None), ('tag_name', 'v1.1.7')]:
            with self.subTest(field=field):
                self.setUp_metadata()
                self.release[field] = value
                with self.assertRaises(ValueError):
                    self.sync()
                self.assertEqual(self.commits, [])
        self.setUp_metadata()
        with self.assertRaisesRegex(ValueError, 'exact changelog'):
            self.sync(b'Tampered.')
        self.assertEqual(self.commits, [])

    def test_wrong_tag_target_and_non_ancestor_cannot_write(self):
        self.setUp_metadata()
        self.tag_object['sha'] = '4' * 40
        with self.assertRaisesRegex(ValueError, 'does not match'):
            self.sync()
        self.assertEqual(self.commits, [])
        self.setUp_metadata()
        self.ancestry = False
        with self.assertRaisesRegex(ValueError, 'not an ancestor'):
            self.sync()
        self.assertEqual(self.commits, [])

    def test_a_stale_release_cannot_change_newer_metadata(self):
        self.setUp_metadata()
        self.latest = 'v1.1.9'
        self.sync()
        self.assertEqual(self.commits, [])
        self.assertFalse(any(path == S.MAIN for path, _ in self.calls))
        self.setUp_metadata()
        self.stamp = '1.1.9\n'
        with self.assertRaisesRegex(ValueError, 'Refusing to lower'):
            self.sync()
        self.assertEqual(self.commits, [])

    def test_permissions_or_validation_errors_with_unchanged_head_do_not_retry(self):
        for status in [403, 409, 422]:
            with self.subTest(status=status):
                self.setUp_metadata()

                def fail_update():
                    raise subprocess.CalledProcessError(1, 'gh', stderr=f'gh: Ref update failed (HTTP {status})')

                self.on_update = fail_update
                with self.assertRaises(subprocess.CalledProcessError):
                    self.sync()
                self.assertEqual(len(self.commits), 1)

    def test_continuing_conflicts_fail_after_three_attempts(self):
        self.setUp_metadata()

        def advance():
            self.concurrent_heads += 1
            self.head = str(self.concurrent_heads) * 40
            raise self.stale_error()

        self.on_update = advance
        with self.assertRaises(subprocess.CalledProcessError):
            self.sync()
        self.assertEqual(len(self.commits), 3)


if __name__ == '__main__':
    unittest.main()
