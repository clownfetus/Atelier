# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Run Linux packaging scripts in isolated directories, without a compiler or network."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(os.environ.get('ATELIER_CHECK_SOURCE_ROOT', Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(ROOT / 'scripts'))
import prepare_release


class LinuxRelease(unittest.TestCase):
    def test_ooz_recipe_change_invalidates_previous_native_tools(self):
        self.assertFalse(prepare_release.can_reuse_native(['packaging/linux/build_ooz.sh']))

    def test_linux_packaging_does_not_inherit_a_github_token(self):
        workflow = (ROOT / '.github/workflows/release.yml').read_text(encoding='utf-8')
        linux = workflow.split('\n  linux:\n', 1)[1].split('\n  bundle:\n', 1)[0]
        self.assertNotRegex(linux, r'(?m)^\s*(?:GH_TOKEN|GITHUB_TOKEN):')
        self.assertNotIn('contents: write', linux)


def bash_path():
    # Never launch WSL for these shell tests.
    if os.name == 'nt':
        git = shutil.which('git')
        if git:
            bash = Path(git).parents[1] / 'bin/bash.exe'
            if bash.is_file():
                return str(bash)
        return None
    return shutil.which('bash')


@unittest.skipUnless(bash_path(), 'Requires bash or Git for Windows')
class LinuxScripts(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.scripts = self.root / 'packaging/linux'
        self.scripts.mkdir(parents=True)
        (self.root / 'build').mkdir()
        (self.root / 'bin').mkdir()
        (self.root / 'toolchain').mkdir()
        shutil.copyfile(ROOT / 'toolchain/ooz.sha256', self.root / 'toolchain/ooz.sha256')

    def executable(self, name, content):
        file = self.root / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text('#!/usr/bin/env bash\n' + content + '\n', encoding='utf-8', newline='\n')
        file.chmod(0o755)

    def run_script(self, name):
        shutil.copyfile(ROOT / 'packaging/linux' / name, self.scripts / name)
        return subprocess.run([bash_path(), '-c',
                               'export PATH="$PWD/bin:$PATH" OOZ_SRC="$PWD/source" PYTHON=true; '
                               'bash "packaging/linux/$1" 1.0.0', 'test', name],
                              cwd=self.root, text=True, capture_output=True, timeout=20)

    def test_cached_appimagetool_must_be_verified_before_execution(self):
        script = (ROOT / 'packaging/linux/build_appimage.sh').read_text(encoding='utf-8')
        version = re.search(r'^APPIMAGETOOL_VERSION=([\d.]+)', script, re.M)[1]
        self.executable('dist/Atelier/Atelier', 'exit 0')
        self.executable('build/appimagetool-' + version, 'touch executed')
        self.executable('bin/curl', 'exit 1')
        result = self.run_script('build_appimage.sh')
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn('sha256', result.stderr.lower())
        self.assertFalse((self.root / 'executed').exists())

    def test_failed_appimagetool_download_is_not_cached(self):
        self.executable('dist/Atelier/Atelier', 'exit 0')
        self.executable('bin/curl', 'printf invalid > "$3"')
        result = self.run_script('build_appimage.sh')
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn('sha256', result.stderr.lower())
        self.assertFalse(list((self.root / 'build').glob('appimagetool-*')))

    def test_unverified_decoder_inputs_do_not_reach_compiler(self):
        source = self.root / 'source'
        source.mkdir()
        (source / 'kraken.cpp').write_text('// changed\n\ntypedef int WINAPI OodLZ_CompressFunc\n')
        (source / 'stdafx.cpp').write_text('// changed')
        self.executable('bin/g++', 'touch "$OOZ_SRC/compiled"')
        result = self.run_script('build_ooz.sh')
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn('sha256', result.stderr.lower())
        self.assertFalse((source / 'compiled').exists())
        self.assertFalse((source / 'stdafx.h').exists())


if __name__ == '__main__':
    unittest.main(verbosity=2)
