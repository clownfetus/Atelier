# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Use the bundled Three.js rig and camera primitives for mesh fit evidence."""

from pathlib import Path
import shutil
import subprocess
import unittest


@unittest.skipUnless(shutil.which('node'), 'Node is unavailable')
class MeshFitEvidenceTests(unittest.TestCase):
    def test_matches_only_proven_anchors_and_scopes_temporary_review(self):
        fixture = Path(__file__).with_suffix('.mjs').resolve()
        result = subprocess.run([shutil.which('node'), str(fixture)],
                                cwd=fixture.parents[1], capture_output=True,
                                text=True, encoding='utf-8', timeout=30)
        if 'registerHooks' in result.stderr and 'does not provide an export' in result.stderr:
            self.skipTest('Bundled Three.js fixture requires Node module hooks')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
