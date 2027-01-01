# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Protect the SDK pin and both external native dependency checks."""
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

ROOT = Path(os.environ.get('ATELIER_CHECK_SOURCE_ROOT', Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(ROOT / 'scripts'))
import check_native_index as native
import prepare_release as release


class NativeAuditTests(unittest.TestCase):
    def test_sdk_and_release_cache_agree(self):
        sdk = json.loads((ROOT/'scripts/release_config.json').read_bytes())['dotnet_sdk']
        pin = json.loads((ROOT/'global.json').read_bytes())['sdk']
        self.assertEqual(pin['version'], sdk)
        self.assertEqual(pin['rollForward'], 'disable')
        for file in ('release.yml', 'release-candidate.yml'):
            workflow = (ROOT/'.github/workflows'/file).read_text(encoding='utf-8')
            self.assertIn(f"DOTNET_VERSION: '{sdk}'", workflow)
            if file == 'release.yml':
                self.assertEqual(workflow.count('windows-2022-dotnet-${{ env.DOTNET_VERSION }}-native-'), 2)
        self.assertTrue(release.needs_full_checks(['global.json']))
        self.assertFalse(release.can_reuse_native(['global.json']))

    def test_native_audits_cover_both_release_builds_and_fail_closed(self):
        with patch.object(native, 'checkout', return_value=ROOT/'uat'), patch.object(subprocess, 'run') as run:
            native.audit_dependencies(ROOT/'cue')
            self.assertEqual(len(run.call_args_list), 2)
            projects = set()
            for call in run.call_args_list:
                cmd = call.args[0]
                projects.add(Path(cmd[2]).stem)
                self.assertEqual(cmd[:2], ['dotnet', 'build'])
                self.assertIn('Release', cmd)
                self.assertIn('-p:NuGetAuditMode=all', cmd)
                self.assertIn('-p:NuGetAudit=true', cmd)
                self.assertIn('-p:NuGetAuditLevel=low', cmd)
                for code in range(1900, 1906):
                    self.assertIn('NU' + str(code), ' '.join(map(str, cmd)))
                self.assertTrue(call.kwargs['check'])
                self.assertEqual(call.kwargs['env']['CUE4PARSE_SKIP_NATIVE'], 'true')
            self.assertEqual(projects, {'UAssetTool', 'AtelierNative'})
            run.side_effect = subprocess.CalledProcessError(1, 'dotnet')
            with self.assertRaises(subprocess.CalledProcessError):
                native.audit_dependencies(ROOT/'cue')

    def test_workflow_checks_both_sources_and_runs_on_a_schedule(self):
        workflow = (ROOT/'.github/workflows/native-index.yml').read_text(encoding='utf-8')
        for folder in ('CUE4Parse', 'UAssetToolRivals'):
            self.assertEqual(workflow.count(f"toolchain/patches/{folder}/**"), 2)
        self.assertIn('global-json-file: global.json', workflow)
        self.assertIn('schedule:', workflow)
        self.assertIn('check_native_index.py --audit', workflow)


if __name__ == '__main__':
    unittest.main()
