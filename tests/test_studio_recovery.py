"""Inspector transitions and delayed replies on the Assembly mannequin."""
import unittest

from playwright.sync_api import expect

from assembly_browser_checks import HOOK, MESH, ROOT
from recovery_browser import BrowserRecovery


class StudioRecovery(BrowserRecovery):
    def open_studio(self, workspace=False):
        page = self.page
        page.set_viewport_size({'width':1460,'height':890})
        page.emulate_media(reduced_motion='reduce')
        module = (ROOT/'gui/viewport.js').read_text(encoding='utf-8')
        page.route('**/static/viewport.js', lambda r: r.fulfill(content_type='text/javascript',
            body=module + HOOK.replace('MI_Trim','MI_Equip_01')))
        page.route('**/api/skin_meshes?*', lambda r: r.fulfill(json=[
            dict(game_rel=MESH, name='Mannequin', kind='body'),
            dict(game_rel=MESH+'_Prop', name='Staff', kind='weapon', auto_equip=False)]))
        page.route('**/api/project/workspace', lambda r:r.fulfill(json={'ok':True,'workspace':{}}))

        def materials(route):
            result = {}
            for mesh in route.request.post_data_json['meshes']:
                for slot in mesh['slots']:
                    result[slot['key']] = dict(game_rel='Materials/'+slot['name'],
                        mesh_game_rel=mesh['game_rel'], slot_name=slot['name'], slot_index=slot['material_index'],
                        mapping_via='imports', colors=[{'name':'BaseTint', 'rgba':[.12,.25,.46,1]}],
                        scalars=[], textures={}, texture_roles={}, texture_sources=[])
            route.fulfill(json={'ok':True,'materials':result})

        page.route('**/api/skin_materials',materials)
        page.route('**/api/material_original?*',lambda r:r.fulfill(json=dict(
            ok=True, colors=[], scalars=[], textures={}, texture_roles={})))
        self.open_library()
        if workspace:
            page.locator('#page-workspace').click()
            page.locator('.workspace-costume').first.click()
        else:
            page.evaluate("AtelierViewport.open('1029001','Mannequin')")
        page.wait_for_function("document.querySelector('#viewport-canvas').getAttribute('aria-busy') === 'false'"
                               " && !document.getElementById('viewport-original').disabled", timeout=18000)
        return page

    def test_edit_status_cannot_describe_an_old_or_pending_original(self):
        page = self.open_studio()
        status = page.locator('#viewport-status')
        original = page.locator('#viewport-original')
        edited = page.locator('#viewport-edited')
        held = []
        page.route('**/api/material_original?*',lambda r:held.append(r),times=1)
        with page.expect_request('**/api/material_original?*'):
            original.click()
        expect(status).to_contain_text('Loading original')
        edited.click()
        held.pop().fulfill(json=dict(ok=True,colors=[],scalars=[],textures={},texture_roles={}))
        expect(edited).to_have_attribute('aria-pressed','true')
        expect(status).not_to_contain_text('Loading original', timeout=900)
        original.click()
        expect(original).to_have_attribute('aria-pressed','true')
        expect(status).to_contain_text('Original game')
        edited.click()
        expect(status).not_to_contain_text('Original game',timeout=900)
        expect(status).to_contain_text('Edited')

    def test_surface_query_matches_readable_words_and_escape_clears_first(self):
        page = self.open_studio()
        query = page.locator('#assembly-search')
        query.fill('Equip 01')
        rows = page.locator('.assembly-section')
        expect(rows).to_have_count(1,timeout=1200)
        expect(page.locator('#assembly-section-count')).to_have_text('1 of 7')
        query.press('Escape')
        expect(query).to_be_focused()
        expect(query).to_have_value('')
        expect(rows).to_have_count(7)
        expect(page.locator('#viewport-overlay')).to_be_visible()
        query.press('Escape')
        expect(page.locator('#viewport-overlay')).to_be_hidden()

    def test_mounted_studio_shortcuts_reach_the_current_inspector(self):
        page = self.open_studio(workspace=True)
        switch = page.locator('#viewport-inspector-mode')
        if not page.locator('#assembly-search').is_visible():
            switch.click()
        query = page.locator('#assembly-search')
        expect(query).to_be_visible()
        page.keyboard.press('Control+f')
        expect(query).to_be_focused(timeout=1000)
        page.keyboard.press('Control+k')
        page.locator('#cmd-input').fill('Focus search')
        page.keyboard.press('Enter')
        expect(query).to_be_focused()

    def test_model_part_focus_survives_rebuilding_the_list(self):
        page = self.open_studio()
        page.locator('#viewport-model-menu > summary').click()
        parts = page.locator('#viewport-obj-section')
        if not parts.evaluate('el => el.open'):
            parts.locator('summary').click()
        toggle = page.locator('#viewport-obj-list input').first
        expect(toggle).to_be_visible()
        toggle.press('Space')
        expect(toggle).not_to_be_checked()
        expect(toggle).to_be_focused(timeout=1400)
        toggle.press('Space')
        expect(toggle).to_be_checked()
        solo = page.locator('#viewport-obj-list .vp-solo').first
        solo.press('Enter')
        expect(solo).to_have_attribute('aria-pressed','true')
        expect(solo).to_be_focused()
        expect(page.locator('#viewport-mesh-edit')).to_contain_text('Replace model')

    def test_framing_waits_for_the_selected_showcase_backdrop(self):
        page = self.open_studio()
        held = []
        page.route('**/brand/backdrops/blueprint.webp*',lambda route:held.append(route), times=1)
        page.locator('#viewport-showcase').click()
        with page.expect_request('**/brand/backdrops/blueprint.webp*'):
            page.evaluate("""() => {
                const select = document.getElementById('viewport-backdrop');
                select.value='blueprint'; select.dispatchEvent(new Event('change'));
            }""")
        page.locator('#viewport-capture-menu > summary').click()
        page.locator('#viewport-crop-preview').click()
        held.pop().fulfill(status=404)
        panel = page.locator('#viewport-capture-proof')
        expect(panel.locator('[role=status]')).to_contain_text('backdrop could not load', timeout=3000)
        expect(panel.locator('canvas')).to_be_hidden()
        expect(panel.locator('.vp-proof-accept')).to_be_disabled()
        with page.expect_request('**/brand/backdrops/blueprint.webp*', timeout=3000):
            panel.locator('select').select_option('use')
        expect(panel.locator('canvas')).to_be_visible()
        expect(panel.locator('.vp-proof-accept')).to_be_enabled()


if __name__ == '__main__':
    unittest.main()
