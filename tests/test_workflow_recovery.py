"""Real-window interactions against isolated projects and controlled replies."""
import unittest

from playwright.sync_api import expect

from studio_continuity_checks import COSTUMES, studio


class WorkflowRecovery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.context, cls.url = cls.enterClassContext(studio())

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

    def test_late_installed_costumes_reach_both_choosers_and_keep_focus(self):
        page = self.page
        ready = False

        def catalogue(route):
            skins = COSTUMES[:2] if ready else COSTUMES[:1]
            route.fulfill(json={'heroes':[dict(name='Magik', path='Characters/1029', skins=skins)],
                                'identities_pending':not ready})

        page.route('**/api/catalogue/library', catalogue)
        self.open_library()
        page.locator('#page-workspace').click()
        tiles = page.locator('#workspace-costumes button')
        expect(tiles).to_have_count(1)
        tiles.first.focus()
        ready = True
        expect(tiles).to_have_count(2)
        expect(tiles.first).to_be_focused()
        expect(tiles.last).to_have_text(COSTUMES[1]['name'])
        page.locator('#workspace-advanced').click()
        expect(page.locator('.roster-skin')).to_have_count(2)

    def test_failed_costume_list_can_retry_in_place(self):
        self.open_library()
        page = self.page
        page.route('**/api/catalogue/library', lambda route: route.fulfill(status=503), times=1)
        page.locator('#page-workspace').click()
        expect(page.locator('#workspace-choice-status')).to_contain_text('could not')
        retry = page.locator('#workspace-choice-status button')
        expect(retry).to_be_focused()
        retry.press('Enter')
        expect(page.locator('#workspace-search')).to_be_focused()
        expect(page.locator('#workspace-costumes button')).to_have_count(len(COSTUMES))


if __name__ == '__main__':
    unittest.main()
