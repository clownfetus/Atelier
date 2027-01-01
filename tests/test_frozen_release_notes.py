# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import unittest

from frozen_smoke import verify_release_notes


class FrozenReleaseNotesTests(unittest.TestCase):
    version = '1.2.21'
    history = "## 1.2.20 – Previous\n- Existing entry\n"
    current = "## 1.2.21 – Current\n- Current entry\n" + history
    fallback = [{'type': 'paragraph',
                 'text': 'Release notes for this version are available in the full changelog.'}]
    bullets = [{'type': 'list', 'items': ['Current entry']}]

    def payload(self, blocks, available=False):
        return {'ok': True, 'version': self.version, 'previous_version': self.version,
                'available': available, 'releases': [
                    {'version': self.version, 'date': '', 'blocks': blocks}]}

    def test_no_changelog_accepts_exact_acknowledged_fallback(self):
        verify_release_notes(self.payload(self.fallback), self.version, self.history, omitted=True)

    def test_no_changelog_rejects_an_entry_or_an_upgrade_offer(self):
        for source, payload in [(self.current, self.payload(self.fallback)),
                                (self.history, self.payload(self.bullets)),
                                (self.history, self.payload(self.fallback, available=True)),
                                (self.history, self.payload([]))]:
            with self.subTest(source=source, payload=payload), self.assertRaises(AssertionError):
                verify_release_notes(payload, self.version, source, omitted=True)

    def test_normal_release_still_requires_list_notes(self):
        verify_release_notes(self.payload(self.bullets), self.version, self.current, omitted=False)
        with self.assertRaises(AssertionError):
            verify_release_notes(self.payload(self.fallback), self.version, self.history, omitted=False)


if __name__ == '__main__':
    unittest.main()
