# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Native Linux core tools satisfy the same prerequisite gate as Windows tools."""
import atexit
from contextlib import ExitStack
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
_bootstrap=tempfile.TemporaryDirectory(prefix='atelier-native-prereqs-')
os.environ['ATELIER_DATA_DIR']=_bootstrap.name
from atelier import config as C, hostos
atexit.register(_bootstrap.cleanup)

class NativePrerequisites(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='atelier-prereq-case-')
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name).resolve()
        self.tools=self.root/'Tools';self.tools.mkdir()
        key=self.tools/'AES_KEY.txt';key.write_text('11'*32)
        mapping=self.root/'fixture.usmap';mapping.write_bytes(b'fixture')
        (self.tools/'MarvelRivalsCharacterIDs.md').write_text('fixture')
        self.stack=ExitStack();self.addCleanup(self.stack.close)
        for name,value in [('TOOLS',str(self.tools)),('AES_KEY_FILE',str(key)),('USMAP',str(mapping))]:
            self.stack.enter_context(patch.object(C,name,value))
        self.stack.enter_context(patch.object(C,'has_pak_files',return_value=True))
        self.stack.enter_context(patch.dict(os.environ,MR_TOOLS=str(self.tools)))
        self.stack.enter_context(patch.object(hostos,'_wine',return_value=None))

    def binary(self,name):
        path=self.tools/name;path.write_bytes(b'fixture tool');path.chmod(0o755)

    def test_linux_native_tool_without_windows_executable_or_wine(self):
        self.binary('UAssetTool')
        with patch.object(hostos,'IS_WINDOWS',False):
            C.check_prereqs()

    def test_linux_resolved_native_retoc_does_not_require_wine(self):
        self.binary('retoc-rivals-cli')
        native = self.tools / 'retoc-rivals-cli'
        logical = native.with_suffix('.exe')
        with patch.object(hostos, 'IS_WINDOWS', False):
            self.assertEqual(hostos.installed_tool(logical), str(native))
            args = ['unpack', str(self.root / 'source.utoc')]
            self.assertEqual(hostos._resolve([str(native), *args]), ([str(native), *args], False))
            self.assertEqual(hostos._resolve([str(logical), *args]), ([str(native), *args], False))

    def test_linux_does_not_treat_unusable_or_relative_paths_as_resolved(self):
        self.binary('retoc-rivals-cli')
        native = self.tools / 'retoc-rivals-cli'
        with patch.object(hostos, 'IS_WINDOWS', False):
            with self.assertRaisesRegex(RuntimeError, 'Wine'):
                hostos._resolve([native.name, '--version'])
            if os.name != 'nt':
                native.chmod(0o644)
                with self.assertRaisesRegex(RuntimeError, 'Wine'):
                    hostos._resolve([str(native), '--version'])

    def test_existing_windows_binary_keeps_the_platform_dispatch(self):
        self.binary('retoc-rivals-cli.exe')
        binary = str(self.tools / 'retoc-rivals-cli.exe')
        with patch.object(hostos, 'IS_WINDOWS', True):
            self.assertEqual(hostos._resolve([binary, '--version']), ([binary, '--version'], False))
        with patch.object(hostos, 'IS_WINDOWS', False), patch.object(hostos, '_wine', return_value='wine-fixture'):
            self.assertEqual(hostos._resolve([binary, '--version']),
                             (['wine-fixture', hostos.to_host_path(binary), '--version'], True))

    def test_missing_core_binary_is_still_an_error(self):
        with patch.object(hostos,'IS_WINDOWS',False):
            with self.assertRaisesRegex(RuntimeError,'UAssetTool'):
                C.check_prereqs()

    def test_windows_requires_windows_binary(self):
        self.binary('UAssetTool')
        with patch.object(hostos,'IS_WINDOWS',True):
            with self.assertRaisesRegex(RuntimeError,'UAssetTool'):
                C.check_prereqs()
            self.binary('UAssetTool.exe');C.check_prereqs()

    def test_linux_windows_binary_requires_wine(self):
        self.binary('UAssetTool.exe')
        with patch.object(hostos,'IS_WINDOWS',False):
            with self.assertRaisesRegex(RuntimeError,'Wine'):
                C.check_prereqs()
            with patch.object(hostos,'_wine',return_value='fixture-wine'):
                C.check_prereqs()

class GalactaPrerequisites(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='atelier-galacta-prereqs-')
        self.addCleanup(temp.cleanup)
        game = Path(temp.name) / 'Marvel'
        self.paks = game / 'Content' / 'Paks'
        self.plugins = game / 'Binaries' / 'Win64' / 'Plugins'
        self.paks.mkdir(parents=True)
        self.plugins.mkdir(parents=True)
        (self.paks / 'global.utoc').write_bytes(b'fixture stock toc')
        (self.paks / 'pakchunkCharacter-Windows.sig').write_bytes(b'fixture stock signature')

    def warnings(self):
        with patch.object(C, 'PAKS', str(self.paks)), patch.object(C, '_prereq_issues', return_value=[]), \
                patch('atelier.index.index_warnings', return_value=[]):
            result = C.get_prereq_status()
        self.assertTrue(result['ok'])
        self.assertTrue(all(issue['level'] == 'warning' for issue in result['issues']))
        return [issue['message'] for issue in result['issues']]

    def install_galacta(self):
        for ext in ('.PAK', '.ucas', '.utoc'):
            (self.paks / ('!ProjectGalacta_9999999_P' + ext)).write_bytes(b'fixture')

    def test_stock_pak_files_do_not_count_as_either_prerequisite(self):
        warnings = self.warnings()
        self.assertEqual(len(warnings), 2)
        self.assertTrue(any('Project Galacta' in msg and 'Mods folder' in msg for msg in warnings))
        self.assertTrue(any('UTOC bypass' in msg for msg in warnings))

    def test_reports_missing_bypass_even_with_galacta_installed(self):
        self.install_galacta()
        (self.plugins / 'MarvelRivalsUTOCSignatureBypass.asi').write_bytes(b'fixture')
        warnings = self.warnings()
        self.assertEqual(len(warnings), 1)
        self.assertIn('UTOC bypass', warnings[0])

    def test_detects_both_and_rechecks_incomplete_galacta(self):
        self.install_galacta()
        (self.plugins / 'MarvelRivalsUTOCSignatureBypass.ASI').write_bytes(b'fixture')
        (self.plugins.parent / 'DSOUND.DLL').write_bytes(b'fixture')
        self.assertEqual(self.warnings(), [])
        missing = self.paks / '!ProjectGalacta_9999999_P.utoc'
        missing.unlink()
        warnings = self.warnings()
        self.assertEqual(len(warnings), 1)
        self.assertIn('Project Galacta', warnings[0])

    def test_only_warns_for_a_configured_paks_folder(self):
        self.paks = self.paks / 'not-configured'
        self.assertEqual(self.warnings(), [])


if __name__=='__main__':unittest.main()
