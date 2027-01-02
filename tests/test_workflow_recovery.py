# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Browser interactions against isolated projects and controlled replies."""
import unittest
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect
from viewer_navigation import open_edit_menu, open_editor_tool

from studio_continuity_checks import COSTUMES
from recovery_browser import BrowserRecovery


class WorkflowRecovery(BrowserRecovery):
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
        open_editor_tool(page, 'file')
        page.locator('#mat-revert').press('Enter')
        expect(page.locator('#material-overlay .editor-history summary')).to_be_focused()
        expect(page.locator('#mathx1')).to_have_value('#ffffff')
        open_edit_menu(page).locator('#mat-undo').press('Enter')
        open_editor_tool(page, 'colours')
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
        # Start a Library import before choosing the material we want to edit.
        held = []
        first_request = '**/api/material_params?*MI_First*'
        page.route(first_request, lambda route: held.append(route))
        with page.expect_request(first_request) as first:
            page.evaluate("""handleAssetClick({name:'MI_First',file_type:'material',
                game_rel:'Characters/1029/1029001/Materials/MI_First'})""")
        query = parse_qs(urlsplit(first.value.url).query)
        self.assertEqual(query['game_rel'], ['Characters/1029/1029001/Materials/MI_First'])
        self.assertEqual(query['preview_dye'], ['1'])
        self.assertEqual(query['inspect'], ['1'])
        page.route('**/api/material_params?*MI_Body*',lambda route:route.fulfill(json={
            'ok':False,'error':'Could not read MI_Body'}),times=1)
        self.open_material()
        expect(page.locator('#mat-save')).to_be_disabled()
        expect(page.locator('#mat-stage')).to_be_hidden()
        page.get_by_role('button',name='Retry material').press('Enter',timeout=1500)
        held.pop().fulfill(json={'ok':True, 'preview_dye':True, 'colors':[], 'scalars':[]})
        page.wait_for_function('_editsInFlight.size === 0')
        expect(page.locator('#mat-sub')).to_contain_text('1029001/Materials/MI_Body')
        expect(page.locator('#mat-stage canvas')).to_be_visible()
        expect(page.locator('#mat-close')).to_be_focused()

    def test_partial_theme_keeps_review_open_and_confirms_only_completed_retry(self):
        self.open_library()
        page = self.page
        targets = [
            {'game_rel': f'Fixtures/MI_{name}', 'name': name, 'file_type': 'material',
             'group': 'Costume materials', 'checked': True, 'shared': False}
            for name in ('Coat', 'Gloves')]
        page.route('**/api/themes/looks', lambda route: route.fulfill(json={'ok': True, 'looks': []}))
        page.route('**/api/themes/propose', lambda route: route.fulfill(json={'ok': True, 'targets': targets}))
        sent = []

        def apply(route):
            paths = [target['game_rel'] for target in route.request.post_data_json['targets']]
            sent.append(paths)
            route.fulfill(json={'ok': True, 'applied_count': 1,
                                'applied': [{'game_rel': paths[0]}],
                                'skipped': ['Gloves could not be saved'] if len(sent) == 1 else []})

        page.route('**/api/themes/apply', apply)
        page.evaluate("""() => {
            const polish = window.AtelierPolish;
            window.themeConfirmations = [];
            window.AtelierPolish = {...polish, confirmAction(node) {
                themeConfirmations.push(node.id);
                polish.confirmAction(node);
            }};
            window.AtelierHeroThemes.open({}, document.getElementById('menu-btn'));
        }""")
        apply_button = page.locator('#ht-apply')
        expect(apply_button).to_have_text('Apply theme (2)')
        apply_button.click()
        expect(page.locator('#ht-status')).to_contain_text('Applied to 1 of 2 assets')
        expect(page.locator('#ht-skipped')).to_contain_text('Gloves could not be saved')
        expect(page.locator('#hero-theme-dialog')).to_be_visible()
        expect(apply_button).to_have_text('Apply theme (1)')
        self.assertEqual(page.evaluate('themeConfirmations'), [])
        apply_button.click()
        expect(page.locator('#hero-theme-dialog')).to_be_hidden()
        self.assertEqual(sent, [['Fixtures/MI_Coat', 'Fixtures/MI_Gloves'], ['Fixtures/MI_Gloves']])
        self.assertEqual(page.evaluate('themeConfirmations'), ['menu-btn'])
        expect(page.locator('#menu-btn')).to_be_focused()

    def test_comparison_keeps_latest_choice_and_focus(self):
        self.material()
        page = self.page
        held = []
        page.route('**/api/material_original?*',lambda route:held.append(route))
        self.open_material()
        open_editor_tool(page, 'file')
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
