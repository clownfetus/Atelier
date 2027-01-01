# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Guard the public benchmark audit ledger against silently dropping scope."""
import os
import re
import unittest
from pathlib import Path


ROOT = Path(os.environ.get('ATELIER_CHECK_SOURCE_ROOT', Path(__file__).resolve().parents[1]))
LEDGER = ROOT / 'docs' / 'INTERFACE_BENCHMARK.md'
COUNTS = {'F': 14, 'N': 6, 'S': 5, 'T': 5, 'W': 7,
          'J': 6, 'E': 6, 'P': 6, 'A': 5, 'R': 6}
EXPECTED = {f'{prefix}{number:02d}' for prefix, count in COUNTS.items()
            for number in range(1, count + 1)}
ROW = re.compile(r'^\| ([A-Z]\d{2}) \| (P[012]) \| (.+?) \| (.+?) \| (.+?) \|$', re.M)


class BenchmarkTraceabilityTests(unittest.TestCase):
    def test_all_66_changes_have_proof_and_an_honest_status(self):
        self.assertTrue(LEDGER.is_file(), 'The report needs a versioned acceptance ledger')
        rows = ROW.findall(LEDGER.read_text(encoding='utf-8'))
        ids = [row[0] for row in rows]
        self.assertEqual(set(ids), EXPECTED)
        self.assertEqual(len(ids), 66, 'Each ID must occur exactly once')
        for item_id, _priority, proposal, proof, status in rows:
            with self.subTest(item_id=item_id):
                self.assertGreater(len(proposal), 12)
                self.assertGreater(len(proof), 23)
                self.assertRegex(status, r'^(Queued|In progress|Partial: .+|Verified: .+|Blocked: .+)$')


if __name__ == '__main__':
    unittest.main()
