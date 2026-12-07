"""Keep tool-update release metadata out of GitHub's executable shell source."""
import os
from pathlib import Path
import re
import unittest


ROOT = Path(os.environ.get('ATELIER_CHECK_SOURCE_ROOT', Path(__file__).resolve().parents[1]))


class ToolUpdateWorkflow(unittest.TestCase):
    def setUp(self):
        self.workflow = (ROOT / '.github/workflows/tool-updates.yml').read_text(encoding='utf-8')

    def test_shell_blocks_do_not_use_workflow_expression_interpolation(self):
        blocks = re.findall(r'^ {8}run: \|\n((?: {10}[^\n]*\n)+)', self.workflow, re.MULTILINE)
        self.assertEqual(len(blocks), 2)
        for script in blocks:
            self.assertNotIn('${{', script)

    def test_summary_stays_data_for_the_commit_and_pull_request(self):
        self.assertIn('printf \'%s\\n\' "$changes" > "$RUNNER_TEMP/atelier-tool-update-summary.txt"', self.workflow)
        self.assertIn('summary=$(cat "$RUNNER_TEMP/atelier-tool-update-summary.txt")', self.workflow)
        self.assertNotIn('steps.bump.outputs.summary', self.workflow)
        commit = next(line for line in self.workflow.splitlines() if line.strip().startswith('git commit '))
        pull_request = next(line for line in self.workflow.splitlines() if line.strip().startswith('gh pr create '))
        self.assertIn('-m "$summary"', commit)
        self.assertIn(' "$summary")"', pull_request)


if __name__ == '__main__':
    unittest.main(verbosity=2)
