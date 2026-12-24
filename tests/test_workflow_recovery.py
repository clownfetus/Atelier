"""Real-window interactions against isolated projects and controlled replies."""
import unittest
from unittest.mock import patch

from playwright.sync_api import expect

from studio_continuity_checks import COSTUMES, studio


class WorkflowRecovery(unittest.TestCase):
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

    def material(self):
        page = self.page
        page.route('**/api/dye_info?*',lambda route:route.fulfill(json={'dyeable':False}))
        page.route('**/api/asset_refs?*',lambda route:route.fulfill(json={
            'ok':True, 'is_shared':True, 'summary':'Shared across costumes.', 'fork':{'forkable':True}}))
        page.route('**/api/material_params?*',lambda route:route.fulfill(json={
            'ok':True, 'lobby_material':'Characters/1029/1029001/Materials/Lobby/MI_Body',
            'colors':[{'name':'UV_Tile_Base01','rgba':[1,1,0,0]}, {'name':'BaseTint','rgba':[1,1,1,1]}],
            'scalars':[{'name':'Roughness','value':.3}]}))
        self.open_library()
        page.evaluate("""() => {
            // Only the layout and controller are under test. The driver has its own GPU tests.
            window.AtelierMaterialBall = {...AtelierMaterialBall,live:async()=>({
              ok:true, note:'Base surface only. Cut-outs and shader effects are omitted.', draw(){},dispose(){}
            })};
        }""")

    def open_material(self):
        self.page.evaluate("""openMaterialEditor({name:'MI_Body',
            game_rel:'Characters/1029/1029001/Materials/MI_Body'})""")

    def test_shared_sphere_fits_native_client_and_targets_the_visible_tint(self):
        self.material()
        page = self.page
        page.set_viewport_size({'width':1008,'height':729})
        self.open_material()
        page.locator('#mat-shared-banner').wait_for()
        sphere = page.locator('#mat-stage canvas[role=img]')
        sphere.wait_for()
        for mode in ('reduce','no-preference'):
            page.emulate_media(reduced_motion=mode)
            box = sphere.bounding_box()
            self.assertAlmostEqual(box['height'],box['width'],delta=1)
            self.assertGreater(box['width'],180)
            head = page.locator('.material-hero-head').bounding_box()
            self.assertGreaterEqual(box['y'],head['y']+head['height'])
            self.assertLessEqual(box['y']+box['height'],page.locator('#mat-stage [role=status]').bounding_box()['y'])
        expect(page.locator('#mat-project-palette')).to_contain_text('BaseTint')
        page.locator('#mathx1').press('Control+a')
        page.locator('#mathx1').press_sequentially('#428c80')
        expect(page.locator('#matsw1')).to_have_value('#428c80', timeout=1000)
        expect(page.locator('#mat-undo')).to_have_attribute('data-steps', '1')
        page.locator('#mat-revert').press('Enter')
        expect(page.locator('#mat-undo')).to_be_focused()
        expect(page.locator('#mathx1')).to_have_value('#ffffff')
        page.locator('#mat-undo').press('Enter')
        expect(page.locator('#mathx1')).to_have_value('#428c80')

    def test_invalid_colour_preserves_input_and_prevents_a_stale_save(self):
        self.material()
        page = self.page
        saves = []
        page.route('**/api/material_save', lambda route: (saves.append(route.request.post_data_json),
                   route.fulfill(json={'ok':False,'error':'Unexpected save'})))
        self.open_material()
        field = page.locator('#mathx1')
        field.fill('#d4a122')
        field.fill('#d4ax')
        page.locator('#mat-save').click()
        expect(field).to_have_attribute('aria-invalid', 'true',timeout=1000)
        expect(field).to_be_focused()
        expect(field).to_have_value('#d4ax')
        expect(page.locator('#mat-status')).to_contain_text('colour')
        self.assertEqual(saves, [])
        field.fill('#d4a12f')
        expect(field).not_to_have_attribute('aria-invalid', 'true')
        expect(page.locator('#mat-status')).not_to_contain_text('colour')
        expect(page.locator('#matsw1')).to_have_value('#d4a12f')

    def test_material_read_can_retry_without_editing_the_previous_asset(self):
        self.material()
        page = self.page
        page.route('**/api/material_params?*',lambda route:route.fulfill(json={
            'ok':False,'error':'Could not read MI_Body'}),times=1)
        self.open_material()
        expect(page.locator('#mat-save')).to_be_disabled()
        expect(page.locator('#mat-stage')).to_be_hidden()
        page.get_by_role('button',name='Retry material').press('Enter',timeout=1500)
        expect(page.locator('#mat-sub')).to_contain_text('1029001/Materials/MI_Body')
        expect(page.locator('#mat-stage canvas')).to_be_visible()

    def test_comparison_keeps_latest_choice_and_focus(self):
        self.material()
        page = self.page
        held = []
        page.route('**/api/material_original?*',lambda route:held.append(route))
        self.open_material()
        panel = page.locator('#mat-body')
        saved = panel.get_by_role('button',name='Saved values',exact=True)
        original = panel.get_by_role('button',name='Game original',exact=True)
        with page.expect_request('**/api/material_original?*'):
            original.click()
        saved.press('Enter')
        held.pop().fulfill(json={'ok':True,'colors':[],'scalars':[]})
        page.wait_for_function("!document.getElementById('mat-status').textContent.startsWith('Loading')")
        expect(saved).to_have_attribute('aria-pressed','true',timeout=1500)
        expect(saved).to_be_focused()


if __name__ == '__main__':
    unittest.main()
