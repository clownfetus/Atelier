"""Review mod end-to-end checks in a disposable project with the real frontend and APIs."""
import os
from pathlib import Path
import re
import unittest
from unittest.mock import patch

from playwright.sync_api import expect

from studio_continuity_checks import png, studio


class ReviewWorkflows(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        session = studio()
        cls.context, cls.url = session.__enter__()
        cls.addClassCleanup(session.__exit__, None, None, None)
        from atelier.web import routes
        cls.addClassCleanup(routes.shutdown, 5)
        cls.root = Path(routes.PROJECTS_ROOT, 'Smoke A')

    def open_page(self, hook=''):
        page = self.context.new_page()
        self.addCleanup(page.close)
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        self.addCleanup(self.assertEqual, errors, [])
        if hook:
            source = Path(__file__).resolve().parents[1] / 'gui' / 'viewport.js'
            page.route('**/static/viewport.js', lambda r: r.fulfill(
                body=source.read_text(encoding='utf-8') + hook, content_type='text/javascript'))
        page.goto(self.url)
        page.wait_for_function('window.atelierProject?.() === "Smoke A" && window.AtelierExportReview')
        return page

    def save_proof(self, page, name):
        if os.environ.get('ATELIER_REVIEW_REPORT'):
            folder = Path(os.environ['ATELIER_REVIEW_REPORT'])
            folder.mkdir(exist_ok=True, parents=True)
            page.screenshot(path=str(folder / (name + '.png')))

    def test_compare_returns_to_the_same_pending_install_and_keeps_the_export(self):
        from atelier import conflict_compare
        from atelier.web import routes
        from PIL import Image, ImageDraw
        file = self.root/'T_Suit_D.png'
        file.write_bytes(png())
        self.addCleanup(file.unlink, missing_ok=True)
        key = routes._install_path_key(self.root)
        folder = self.root.parent.parent / 'mods'
        folder.mkdir(exist_ok=True)
        for side, colour in [('Other', '#275384'), ('New', '#724c78')]:
            image = Image.new('RGBA',(256,256),'#303944')
            drawing = ImageDraw.Draw(image)
            drawing.ellipse((24,24,232,232), fill=colour)
            drawing.rectangle((112,96,144,160),fill=(33,55,89,0))
            image.save(folder/(side+'.png'))
        images = conflict_compare.compare_pngs(folder/'Other.png', folder/'New.png')
        review = {'result':{'ok':True,'pak_path':'New.pak'},'destination':routes._install_path_key(folder),
                  'warning':{'conflicts':[dict(mod='Other.pak',paths=['Marvel/Content/Marvel/T_Suit_D.uasset'])]}}
        routes._pending_installs[key] = review
        self.addCleanup(routes._pending_installs.pop, key, None)
        payload = routes._wait_for_install(review)
        page = self.open_page()
        page.wait_for_function('_captureExportReview().included.length === 1')
        page.evaluate("""payload => {
          const snapshot = _captureExportReview();
          window.AtelierExportReview.open(snapshot, {refresh(){}, reveal(){},
            decideInstall:(token,install) => api('/api/install_mod/confirm', {
              method:'POST',body:JSON.stringify({token,install})})});
          window.AtelierExportReview.finish(snapshot, payload);
        }""",payload)
        button = page.get_by_role('button', name='Compare texture', exact=False)
        with patch.object(routes,'get_mods_folder',return_value=str(folder)), \
                patch.object(conflict_compare,'selection',return_value=()), \
                patch.object(conflict_compare,'compare',return_value=images):
            button.click()
            pair = page.locator('#conflict-compare')
            expect(pair.get_by_role('status')).to_contain_text('pixels differ')
            expect(pair.locator('img')).to_have_count(3)
            page.wait_for_function("Array.from(document.querySelectorAll('#conflict-compare img')).every(i=>i.naturalWidth)")
            self.save_proof(page,'compare')
            src = pair.locator('img').first.get_attribute('src')
            pair.get_by_role('checkbox').check()
            self.assertNotEqual(src,pair.locator('img').first.get_attribute('src'))
            page.set_viewport_size({'width':640,'height':480})
            self.assertLessEqual(pair.locator('.ar-body').evaluate('n => n.scrollWidth - n.clientWidth'), 1)
            self.save_proof(page,'compare-compact')
            page.keyboard.press('Escape')
            expect(pair).not_to_be_visible()
            expect(button).to_be_focused()
            self.assertIn(key,routes._pending_installs)
            page.get_by_role('button',name='Keep export only').click()
            expect(button).to_have_count(0)
            self.assertNotIn(key,routes._pending_installs)

    def test_coverage_opens_exact_untouched_lobby_texture_without_importing(self):
        from test_form_coverage import BODY, TEX, ALT, MI, form
        from assembly_browser_checks import HOOK
        from atelier.web import routes
        file = self.root/(TEX+'.png')
        file.parent.mkdir(exist_ok=True, parents=True)
        file.write_bytes(png())
        self.addCleanup(file.unlink, missing_ok=True)
        page = self.open_page(HOOK)
        page.route('**/api/skin_lobby_forms?*', lambda r: r.fulfill(json={'ok':True,'forms':[
            {'shape':'1','meshes':[dict(game_rel=BODY+'_Lobby',name='Lobby',kind='body')]}]}))
        def materials(route):
            items = {}
            for mesh in route.request.post_data_json['meshes']:
                for slot in mesh['slots']:
                    if slot['material_index'] != 0:
                        continue
                    items[slot['key']] = dict(game_rel=MI, mesh_game_rel=mesh['game_rel'],
                        slot_name=slot['name'], slot_index=0, mapping_via='imports', colors=[], scalars=[],
                        surface={'parent':'M_Character'}, textures={'BaseColor':ALT},
                        texture_sources=[dict(slot='BaseColor',game_rel=ALT,role='basecolor',
                                              url='/api/texture_png?game_rel='+ALT,texture_class='Texture2D')],
                        texture_roles={'basecolor':ALT}, tex_ver={ALT:'0'})
            route.fulfill(json={'ok':True,'materials':items})
        page.route('**/api/skin_materials', materials)
        page.route('**/api/texture_png?*', lambda r: r.fulfill(body=png(),content_type='image/png'))
        page.route('**/api/assembly_thumbnail?*', lambda r: r.fulfill(body=png(),content_type='image/png'))
        page.wait_for_function('_captureExportReview().included.length === 1')
        with patch('atelier.handlers.costume_textures.find', side_effect=[form(),form(ALT, True, slotIndex=0)]):
            page.evaluate('doInstallMod()')
            page.locator('#export-review-coverage summary').first.click()
            grid = page.get_by_role('table',name='Costume coverage')
            expect(grid).to_contain_text('Separate')
            expect(grid).to_contain_text('Untouched')
            grid.scroll_into_view_if_needed()
            self.save_proof(page, 'coverage-table')
            grid.get_by_role('button',name='Open Lobby',exact=False).click()
            page.wait_for_function('key => window.__assembly.state().selected === key',
                                   arg=BODY+'_Lobby::0', timeout=15000)
            state = page.evaluate('window.__assembly.state()')
            self.assertEqual((state['mesh'], state['form']), (BODY+'_Lobby', '1'))
            expect(page.locator('.assembly-texture-path')).to_have_text(ALT)
            self.save_proof(page, 'coverage-open')
            self.assertEqual([item['game_rel'] for item in routes.all_imported()], [TEX])

    def test_profile_matrix_uses_effective_exact_paths_and_preserves_review(self):
        from atelier import project_meta
        paths = ['Body/Textures/T_Suit_D', 'Head/Textures/T_Suit_D', 'Gear/Textures/T_Boots_D']
        for path in paths:
            file = self.root / (path + '.png')
            file.parent.mkdir(exist_ok=True, parents=True)
            file.write_bytes(png())
            self.addCleanup(file.unlink, missing_ok=True)
        project_meta.save_profile(self.root, 'Body only', [paths[1]], paths_at_save=paths[:2])
        project_meta.save_profile(self.root, 'Full', [], 'Solar_Full')
        for name in ('Body only', 'Full'):
            self.addCleanup(project_meta.delete_profile, self.root, name)
        page = self.open_page()
        page.wait_for_function('AtelierTrayFilters.profileCount("Smoke A") === 2 && _captureExportReview().included.length === 3')
        page.evaluate("""async () => {
          const snapshot = _captureExportReview();
          await loadSidebar();
          if (!_exportReviewCurrent(snapshot)) throw Error('An identical tray refresh invalidated the review');
        }""")
        page.evaluate('doInstallMod()')
        page.locator('#export-review-kit').check()
        summary = page.locator('#export-review-profiles summary')
        summary.click()
        grid = page.get_by_role('table', name='Effective profile selections')
        expect(grid.get_by_role('columnheader').nth(2)).to_contain_text('No history')
        expect(grid.get_by_role('row').filter(has_text=paths[1])).to_contain_text('Excluded')
        expect(grid.get_by_role('row').filter(has_text=paths[2])).to_contain_text('2 of 2 variants')
        expect(grid.locator('.review-table-new')).to_have_count(1)
        page.locator('#export-review-filename').fill('Sun')
        expect(grid).to_contain_text('Sun_Body_only.zip')
        expect(grid).to_contain_text('Solar_Full.zip')
        expect(page.locator('#export-review-kit')).to_be_checked()
        self.assertEqual(page.evaluate('_captureExportReview().included.length'), 3)
        grid.scroll_into_view_if_needed()
        self.save_proof(page, 'profile-matrix')
        page.set_viewport_size({'width': 640, 'height': 480})
        expect(grid).to_be_visible()
        grid.scroll_into_view_if_needed()
        expect(grid.get_by_role('row').nth(1)).to_be_in_viewport()
        self.assertLessEqual(page.locator('.export-review-body').evaluate('n => n.scrollWidth - n.clientWidth'), 1)
        self.save_proof(page, 'profile-matrix-compact')
        project_meta.save_profile(self.root, 'Body only', [], paths_at_save=paths)
        page.locator('#export-review-batch').click()
        expect(page.locator('.export-review-modal')).to_contain_text('profiles or edits changed', timeout=15000)

    def test_tutorial_resumes_and_opens_next_exact_surface(self):
        from test_first_recolour import BODY, HEAD, MESH, installed
        from assembly_browser_checks import HOOK
        from atelier import project_meta, first_recolour
        from atelier.handlers import texture_recolour
        file = self.root/(BODY+'.png')
        file.parent.mkdir(exist_ok=True, parents=True)
        file.write_bytes(png())
        project_meta.set_recolour(self.root, BODY, {'stamp':texture_recolour.stamp(file)})
        self.addCleanup(project_meta.set_recolour, self.root, BODY, None)
        self.addCleanup(file.unlink, missing_ok=True)
        hook = HOOK.replace("'MI_Body','MI_Trim','MI_Same','MI_Unknown'",
                            "'MI_1036001_Body','MI_1036001_Head','MI_1036001_Equip_02','MI_1036001_Equip'")
        page = self.open_page(hook)
        page.route('**/api/skin_meshes?*', lambda r: r.fulfill(json=[dict(name='Suit',game_rel=MESH,kind='body')]))
        slots = installed()['slots']
        def materials(route):
            result = {}
            for item in route.request.post_data_json['meshes'][0]['slots']:
                slot = slots[item['material_index']]
                tex = slot['textures']['BaseColor']
                result[item['key']] = dict(game_rel=slot['material'], slot_name=slot['slot'],
                    slot_index=slot['slotIndex'], mesh_game_rel=MESH, mapping_via='imports',
                    colors=[], scalars=[], surface={'parent':'M_Character'},
                    texture_sources=[dict(slot='BaseColor',game_rel=tex,role='basecolor',
                                          url='/api/texture_png?game_rel='+tex,texture_class='Texture2D')],
                    textures={'BaseColor':tex},texture_roles={'basecolor':tex},tex_ver={tex:'0'})
            route.fulfill(json={'ok':True,'materials':result})
        page.route('**/api/skin_materials', materials)
        page.route('**/api/texture_png?*', lambda r: r.fulfill(body=png(),content_type='image/png'))
        page.route('**/api/assembly_thumbnail?*', lambda r: r.fulfill(body=png(),content_type='image/png'))
        with patch.object(first_recolour.costume_textures,'find',return_value={'slots':slots}):
            page.evaluate('AtelierFirstRecolour.open()')
            guide = page.locator('#first-recolour')
            expect(guide).to_contain_text('1 of 4 saved')
            self.save_proof(page,'first-step')
            guide.get_by_role('button',name='Continue with Head').click()
            page.wait_for_function('key => __assembly.state().selected === key',arg=MESH+'::1')
            expect(page.locator('#viewport-box')).to_have_class(re.compile('is-guided'))
            self.assertFalse((self.root/(HEAD+'.png')).exists())
            self.save_proof(page,'first-jump')
            page.evaluate('AtelierFirstRecolour.open()')
            expect(guide).to_contain_text('1 of 4 saved')
            guide.get_by_role('button',name='Stop tracking').click()
            expect(guide).not_to_be_visible()
            self.assertNotIn(first_recolour.KEY,project_meta.load(self.root))
            self.assertTrue(file.exists())


if __name__ == '__main__':
    unittest.main()
