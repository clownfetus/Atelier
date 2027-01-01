# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Exercise the proposal with a local Git remote and no GitHub writes."""
import contextlib
import copy
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


ROOT = Path(os.environ.get('ATELIER_CHECK_SOURCE_ROOT', Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(ROOT / 'scripts'))
import propose_tool_update as update


class ToolUpdateWorkflow(unittest.TestCase):
    def test_isolated_native_checks_and_no_shell_interpolation(self):
        workflow = (ROOT / '.github/workflows/tool-updates.yml').read_text(encoding='utf-8')
        commands = re.findall(r'^\s*(?:- )?run: (.*)$', workflow, re.MULTILINE)
        self.assertEqual(commands, [f'python scripts/propose_tool_update.py {step}'
                                    for step in ('plan', 'verify', 'publish')])
        checks, writer = workflow.split('\n  propose:\n')
        self.assertNotIn(': write', checks)
        self.assertIn('os: [windows-2022, ubuntu-24.04]', checks)
        self.assertIn('needs: verify', writer)
        self.assertNotIn('tool_update.py verify', writer)

    def test_proposal_cannot_alter_a_probe_or_the_shader_reader(self):
        lock = update.tc.load_lock()
        entry = update.tc.tool(lock, 'retoc')
        entry['version'] = '99.0'
        for platform, asset in entry['assets'].items():
            asset['url'] = re.sub(r'/download/[^/]+/', '/download/v99.0/', asset['url'])
        self.assertEqual(set(update.changes_in(lock)), {'retoc'})
        for name, key, value in [('retoc', 'probe', None), ('retoc-shaders', 'version', 'x'),
                                 ('retoc', 'version', '5.0$(echo untrusted)')]:
            bad = copy.deepcopy(lock)
            update.tc.tool(bad, name)[key] = value
            with self.assertRaises(ValueError):
                update.changes_in(bad)

    @contextlib.contextmanager
    def proposal(self, responses):
        with tempfile.TemporaryDirectory() as directory, contextlib.chdir(directory):
            stage = Path(directory)
            self.calls = []
            original = update.run
            def dispatch(*args):
                self.calls.append(args)
                if args[0] == 'git':
                    return original(*args)
                self.assertEqual(args[:2], ('gh', 'pr'))
                response = responses.pop(0)
                if isinstance(response, Exception):
                    raise response
                return response.replace('LOCAL_HEAD', original('git', 'rev-parse', 'HEAD'))
            original('git', 'init', '-q', '-b', 'main')
            original('git', 'init', '-q', '--bare', 'local-remote.git')
            original('git', 'remote', 'add', 'origin', str(stage / 'local-remote.git'))
            Path('toolchain').mkdir()
            for name in ('channel.json', 'tools.lock.json'):
                (Path('toolchain') / name).write_text('{}\n')
            original('git', 'add', 'toolchain')
            original('git', '-c', 'user.name=test', '-c', 'user.email=test@example.org', 'commit', '-qm', 'Initial')
            Path('toolchain/channel.json').write_text('{"tools":[]}\n')
            Path('toolchain/tools.lock.json').write_text('{"tools":[]}\n')
            summary = stage / 'summary.md'
            # Restoring all of os.environ can lose empty Git settings on Windows.
            environment = {
                    'GITHUB_SERVER_URL': 'https://github.example', 'GITHUB_REPOSITORY': 'a/fixture',
                'GITHUB_STEP_SUMMARY': str(summary)}
            with patch.object(update, 'run', dispatch), patch.object(update, 'os', SimpleNamespace(environ=environment)):
                yield summary

    def test_branch_reused_and_only_matching_open_pr_counts(self):
        row = json.dumps([dict(isCrossRepository=False, headRefOid='LOCAL_HEAD', url='matching')])
        with self.proposal(['[]', 'created', row]) as summary:
            update.publish('retoc: 1 -> 2')
            update.publish('retoc: 1 -> 2')
            self.assertEqual(sum(call[:2] == ('git', 'push') for call in self.calls), 1)
            self.assertEqual(sum(call[:3] == ('gh', 'pr', 'create') for call in self.calls), 1)
            self.assertIn('matching', summary.read_text(encoding='utf-8'))
            listing = next(c for c in self.calls if c[:3] == ('gh', 'pr', 'list'))
            self.assertEqual(listing[listing.index('--state') + 1], 'open')
            self.assertIn('--head', listing)
            self.assertFalse(any('--force' in c for c in self.calls))

    def test_denied_creation_fails_with_maintainer_link(self):
        other = json.dumps([dict(isCrossRepository=True, headRefOid='LOCAL_HEAD', url='fork'),
                            dict(isCrossRepository=False, headRefOid='old', url='stale')])
        with self.proposal([other, subprocess.CalledProcessError(1, 'gh pr create'), other]) as summary:
            with self.assertRaises(subprocess.CalledProcessError):
                update.publish('retoc: 1 -> 2')
            self.assertIn('https://github.example/a/fixture/compare/main...tool-updates/',
                          summary.read_text(encoding='utf-8'))

    def test_race_with_a_real_pr_is_not_a_failure(self):
        row = json.dumps([dict(isCrossRepository=False, headRefOid='LOCAL_HEAD', url='other-creator')])
        with self.proposal(['[]', subprocess.CalledProcessError(1, 'gh pr create'), row]) as summary:
            update.publish('retoc: 1 -> 2')
            self.assertIn('other-creator', summary.read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main(verbosity=2)
