# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Browser interactions against isolated projects and controlled replies."""
import unittest
from unittest.mock import patch

from studio_continuity_checks import studio


class BrowserRecovery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.context, cls.url = cls.enterClassContext(studio())
        # A page closing during a pending artwork request can bypass the
        # browser fixture. Never start a real download or upscale on teardown.
        from atelier.catalogue import catalogue
        cls.enterClassContext(patch.object(catalogue, '_cached', return_value=None))

    def setUp(self):
        self.page = self.context.new_page()
        self.page.set_default_timeout(6000)
        self.errors = []
        self.page.on('pageerror', lambda error: self.errors.append(str(error)))
        self.addCleanup(self.page.close)

    def open_library(self):
        self.page.goto(self.url)
        self.page.wait_for_function('window.atelierProject?.() === "Smoke A" && window.AtelierViewport')
        self.page.locator('.roster-skin').first.wait_for()

    def tearDown(self):
        self.assertEqual(self.errors, [])
