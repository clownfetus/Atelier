# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Inspector transitions and delayed replies on the Assembly mannequin."""
from io import BytesIO
import unittest

from PIL import Image
from playwright.sync_api import expect

from assembly_browser_checks import HOOK, MESH, ROOT
from recovery_browser import BrowserRecovery


class StudioRecovery(BrowserRecovery):
    def open_studio(self, workspace=False, texture=''):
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
        if texture:
            pixels = BytesIO()
            Image.new('RGB', (16, 16), 'teal').save(pixels, 'PNG')
            page.route('**/api/texture_recolour/preview', lambda r: r.fulfill(
                body=pixels.getvalue(), content_type='image/png', headers={'X-Atelier-Recolour': 'a'*64}))
            for path in ('texture_png?*', 'assembly_thumbnail?*'):
                page.route('**/api/'+path, lambda r: r.fulfill(body=pixels.getvalue(), content_type='image/png'))
            page.route('**/api/texture_recolour?*', lambda r: r.fulfill(json={
                'ok':True, 'recipe':None, 'edited':True, 'token':'saved-edit'}))
            page.route('**/api/texture_recolour/detect', lambda r: r.fulfill(json={'ok':True, 'colours':[]}))

        def materials(route):
            result = {}
            for mesh in route.request.post_data_json['meshes']:
                for slot in mesh['slots']:
                    result[slot['key']] = dict(game_rel='Materials/'+slot['name'],
                        mesh_game_rel=mesh['game_rel'], slot_name=slot['name'], slot_index=slot['material_index'],
                        mapping_via='imports', colors=[{'name':'BaseTint', 'rgba':[.12,.25,.46,1]}],
                        scalars=[], textures={'BaseColor':texture} if texture else {},
                        texture_roles={'basecolor':texture} if texture else {}, texture_sources=[])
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

    def test_viewer_starts_with_the_model_and_reveals_one_task_at_a_time(self):
        page = self.open_studio(texture='Characters/Fixture/T_Authored')
        box = page.locator('#viewport-box')
        rail = box.locator('#viewport-tools.viewer-rail')
        expect(rail.locator(':scope > button, :scope > details > summary')).to_have_text(
            ['Parts', 'Colours', 'Textures', 'View', 'Pose', 'Capture', 'Model'])
        canvas = page.locator('#viewport-canvas')
        width = canvas.bounding_box()['width']
        self.assertGreaterEqual(rail.bounding_box()['x'], canvas.bounding_box()['x'] + width - 1)
        for control in ('#assembly-geometry', '#viewport-materials', '#assembly-textures',
                        '#viewport-inspect-tools', '#viewport-playback', '#viewport-mat-save', '#viewport-fit'):
            expect(page.locator(control)).to_be_hidden()
        parts = rail.locator('[data-studio-open="parts"]')
        parts.click()
        expect(page.locator('#assembly-geometry')).to_be_visible()
        panel = page.locator('#assembly-geometry').bounding_box()
        self.assertAlmostEqual(rail.bounding_box()['x'], panel['x'] + panel['width'], delta=1)
        self.assertGreaterEqual(panel['x'], canvas.bounding_box()['x'] + canvas.bounding_box()['width'] - 1)
        expect(page.locator('#viewport-materials')).to_be_hidden()
        page.get_by_role('button', name='Body 01', exact=True).click()
        expect(page.locator('#viewport-material-editor')).to_be_visible()
        expect(page.locator('#assembly-geometry')).to_be_hidden()
        textures = rail.locator('[data-studio-open="textures"]')
        textures.click()
        expect(page.locator('#assembly-textures')).to_be_visible()
        expect(page.locator('#viewport-materials')).to_be_hidden()
        page.keyboard.press('Escape')
        expect(page.locator('#assembly-textures')).to_be_hidden()
        expect(textures).to_be_focused()
        self.assertAlmostEqual(canvas.bounding_box()['width'], width, delta=1)
        page.locator('#viewport-settings-menu > summary').click()
        expect(page.locator('#viewport-inspect-tools')).to_be_visible()
        self.assertLess(canvas.bounding_box()['width'], width)
        self.assertGreaterEqual(page.locator('#viewport-fit').bounding_box()['x'],
                                canvas.bounding_box()['x'] + canvas.bounding_box()['width'] - 1)
        page.locator('#viewport-pose-menu > summary').click()
        expect(page.locator('#viewport-inspect-tools')).to_be_hidden()
        expect(page.locator('#viewport-playback')).to_be_visible()
        page.keyboard.press('Escape')
        expect(page.locator('#viewport-pose-menu > summary')).to_be_focused()
        expect(page.locator('#viewport-canvas')).to_be_visible()
        parts.click()
        parts.click()
        expect(page.locator('#assembly-geometry')).to_be_hidden()
        self.assertAlmostEqual(canvas.bounding_box()['width'], width, delta=1)

    def test_texture_tools_keep_the_image_and_comparison_in_place(self):
        self.open_library()
        page = self.page
        pixels = BytesIO()
        Image.new('RGB', (48, 48), 'teal').save(pixels, 'PNG')
        page.route('**/rail-*.png', lambda r: r.fulfill(body=pixels.getvalue(), content_type='image/png'))
        page.route('**/rail-*.png?rgba=1', lambda r: r.fulfill(
            body=bytes((0, 128, 128, 255))*48*48, content_type='application/octet-stream'))
        open_preview = """original=>AtelierLibraryTools.previewImage({label:'Body texture', path:'Fixture/Body',
            src:'/rail-edit.png', originalSrc:original, isTexture:true}, document.querySelector('#search-input'))"""
        page.evaluate(open_preview, '/rail-original.png')
        rail = page.locator('#library-preview-toolbar.viewer-rail')
        expect(rail.locator(':scope > details > summary')).to_have_text(['Channels', 'Compare', 'View', 'File'])
        frame = page.locator('#library-preview-frame')
        expect(frame).to_be_visible()
        expect(rail.locator('[data-channel="r"]')).to_be_hidden()
        compare = page.locator('#library-preview-compare-group > summary')
        compare.click()
        rail.locator('[data-compare="wipe"]').click()
        wipe = page.locator('#library-preview-wipe')
        expect(wipe).to_be_visible()
        column = rail.locator('details[open] > .viewer-tool').bounding_box()
        self.assertAlmostEqual(rail.bounding_box()['x'], column['x'] + column['width'], delta=1)
        self.assertGreaterEqual(column['x'], frame.bounding_box()['x'] + frame.bounding_box()['width'] - 1)
        wipe.press('ArrowRight')
        rail.get_by_text('Channels', exact=True).first.click()
        expect(rail.locator('[data-compare="wipe"]')).to_be_hidden()
        expect(rail.locator('[data-channel="r"]')).to_be_visible()
        expect(wipe).to_have_value('51')
        page.keyboard.press('Escape')
        expect(frame).to_be_visible()
        expect(rail.locator('[data-channel="r"]')).to_be_hidden()
        wipe.press('c')
        expect(wipe).to_be_hidden()
        expect(compare).to_be_focused()
        page.keyboard.press('Escape')
        expect(page.locator('#library-preview')).to_be_hidden()
        page.evaluate(open_preview, '')
        expect(compare).to_be_hidden()
        expect(rail.locator('[open]')).to_have_count(0)

    def test_material_preview_does_not_reuse_a_hit_after_reopening(self):
        page = self.open_studio(texture='Characters/Fixture/T_Authored')
        page.locator('[data-studio-open=parts]').click()
        torso = page.get_by_role('button', name='Body 01', exact=True)
        torso.click()
        before = page.evaluate('__assembly.state().instance')
        preview = page.get_by_role('button', name='Isolate material preview', exact=True)
        expect(preview).to_be_visible()
        preview.click()
        expect(page.get_by_role('button', name='Restore view', exact=True)).to_be_visible()
        page.locator('#viewport-close').click()
        expect(page.locator('#viewport-overlay')).to_be_hidden()
        page.evaluate("AtelierViewport.open('1029001','Mannequin')")
        page.wait_for_function("document.querySelector('#viewport-canvas').getAttribute('aria-busy') === 'false'"
                               " && !document.getElementById('viewport-original').disabled")
        page.locator('[data-studio-open=material]').click()
        browse = page.locator('#assembly-material-browse')
        browse.click()
        page.locator('#viewport-mat-list .vp-mat').filter(has_text='Body').locator('.vp-material-select').first.click()
        expect(preview).to_have_count(0)
        expect(page.get_by_role('button', name='Restore view', exact=True)).to_be_hidden()
        page.locator('[data-studio-open=parts]').click()
        torso.click()
        expect(preview).to_be_visible()
        self.assertNotEqual(page.evaluate('__assembly.state().instance'), before)

    def test_edit_status_cannot_describe_an_old_or_pending_original(self):
        page = self.open_studio()
        page.locator('#viewport-settings-menu > summary').click()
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
        page.locator('[data-studio-open=parts]').click()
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
        expect(page.locator('#assembly-geometry')).to_be_hidden()
        expect(page.locator('[data-studio-open=parts]')).to_be_focused()
        page.keyboard.press('Escape')
        expect(page.locator('#viewport-overlay')).to_be_hidden()

    def test_mounted_studio_shortcuts_reach_the_current_inspector(self):
        page = self.open_studio(workspace=True)
        page.keyboard.press('Control+f')
        expect(page.locator('#viewport-material-search')).to_be_focused()
        page.locator('[data-studio-open=parts]').click()
        query = page.locator('#assembly-search')
        expect(query).to_be_visible()
        page.locator('#viewport-pose-menu > summary').click()
        expect(query).to_be_hidden()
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

    def test_closing_studio_keeps_unsaved_texture_on_cancel(self):
        page = self.open_studio(texture='Characters/1029/1029001/Textures/T_Shared')
        page.locator('[data-studio-open=parts]').click()
        page.locator('.assembly-section').first.click()
        page.get_by_role('tab', name='Whole texture').click()
        strength = page.get_by_role('slider', name='Strength', exact=True)
        strength.fill('67')
        expect(page.locator('#viewport-unsaved')).to_have_text('Texture preview')
        self.assertTrue(page.evaluate('AtelierViewport.hasPendingEdits()'))
        self.assertFalse(page.evaluate('AtelierViewport.reloadMaterials()'))
        page.evaluate('AtelierViewport.focusPendingEdits()')
        expect(page.locator('.vp-recolour-apply')).to_be_focused()
        page.locator('#viewport-close').click()
        expect(page.locator('#atelier-confirm-title')).to_be_visible(timeout=1500)
        page.locator('#atelier-confirm-cancel').click()
        expect(strength).to_have_value('67')
        page.get_by_role('tab', name='Colour regions').click()
        expect(page.locator('#viewport-unsaved')).to_have_text('Preview paused')
        expect(page.locator('.vp-recolour-restore')).to_be_hidden(timeout=1200)
        inspector = page.locator('#viewport-material-editor')
        selected = inspector.get_attribute('data-material')
        page.locator('[data-studio-open=parts]').click()
        page.locator('.assembly-section').nth(1).click()
        expect(inspector).to_have_attribute('data-material', selected, timeout=1200)
        if not inspector.is_visible():
            page.locator('[data-studio-open=material]').click()
        page.get_by_role('button', name='Deselect material').click()
        expect(inspector).to_have_attribute('data-material', selected, timeout=1200)
        page.get_by_role('tab', name='Whole texture').click()
        expect(strength).to_have_value('67')
        page.get_by_role('tab', name='Colour regions').click()
        page.locator('#viewport-close').click()
        page.locator('#atelier-confirm-ok').click()
        expect(page.locator('#viewport-overlay')).to_be_hidden()

    def test_intervening_material_edit_leaves_studio_draft_and_requires_review(self):
        page = self.open_studio(workspace=True)
        page.route('**/api/material_save', lambda route: route.fulfill(json={
            'ok': True, 'partial': True, 'inten_saved': False, 'edit_revision': None,
            'warning': 'Reopen the material before editing again.'}))
        page.locator('[data-studio-open=parts]').click()
        page.locator('.assembly-section').first.click()
        tint = page.get_by_label('Hex colour for BaseTint')
        tint.fill('#0088CC')
        tint.press('Tab')
        button = page.locator('#viewport-mat-save')
        button.click()
        note = page.locator('#viewport-save-feedback')
        expect(note).to_have_attribute('data-kind', 'warning')
        expect(note).to_contain_text('Reopen the material')
        expect(note).not_to_contain_text('Select Save changes to retry')
        expect(button).to_be_enabled()
        self.assertEqual(tint.input_value().lower(), '#0088cc')

    def test_studio_save_replaces_an_open_saved_sphere(self):
        page = self.open_studio()
        saved = []

        def recipe(route):
            from urllib.parse import parse_qs, urlsplit
            path = parse_qs(urlsplit(route.request.url).query)['game_rel'][0]
            route.fulfill(json=dict(ok=True, game_rel=path, revision=str(len(saved)),
                maps={'basecolour':'/api/texture_png?game_rel=Fixture'},
                options=dict(tint=[1,1,1], roughness=1, metallic=0, normalStrength=1)))

        def save(route):
            saved.append(route.request.post_data_json)
            route.fulfill(json={'ok':True})

        page.route('**/api/material_ball?*', recipe)
        page.route('**/api/material_save', save)
        # Keep the real revision cache, panel and save. Renderer coverage
        # lives in test_material_ball_browser.
        page.route('**/static/material-ball-render.js', lambda route: route.fulfill(
            content_type='text/javascript', body="""export function paint(spec) {
                const c = document.createElement('canvas');
                c.width = 1 + Number(spec.revision);
                return c.toDataURL();
            }"""))
        page.locator('[data-studio-open=parts]').click()
        page.locator('.assembly-section').first.click()
        page.locator('.material-ball-panel > summary').click()
        still = page.locator('.material-ball-panel img')
        expect(still).to_be_visible()
        original = still.get_attribute('src')
        tint = page.get_by_label('Hex colour for BaseTint')
        tint.fill('#0088CC')
        tint.press('Tab')
        expect(still).to_have_attribute('src', original)
        page.locator('#viewport-mat-save').click()
        expect(page.locator('#viewport-mat-save')).to_be_disabled()
        self.assertEqual(len(saved), 1)
        page.wait_for_function("""old => {
            const img = document.querySelector('.material-ball-panel img');
            return img && !img.hidden && img.src !== old && img.naturalWidth === 2;
        }""", arg=original, timeout=2500)

    def test_framing_waits_for_the_selected_showcase_backdrop(self):
        page = self.open_studio()
        held = []
        page.route('**/brand/backdrops/blueprint.webp*',lambda route:held.append(route), times=1)
        page.locator('#viewport-settings-menu > summary').click()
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
