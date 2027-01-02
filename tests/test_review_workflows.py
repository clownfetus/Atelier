# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Review mod end-to-end checks in a disposable project with the real frontend and APIs."""
import os
from pathlib import Path
import re
import unittest
from unittest.mock import patch

from playwright.sync_api import expect

from export_review_checks import synthetic_dependencies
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

    def test_compact_review_keeps_files_and_destination_in_view(self):
        page = self.open_page()
        page.set_viewport_size({'width': 1024, 'height': 600})
        synthetic_dependencies(page)
        page.route('**/api/skin_swapper/status*', lambda r: r.fulfill(json={'available': True, 'reasons': []}))
        assets = [dict(token=str(i), name=f'Edit {i}', game_rel=f'Fixture/Folder/Asset{i}',
                       file_type='mesh' if i == 0 else 'texture', selected=i < 12) for i in range(16)]
        page.route('**/api/imported*', lambda r: r.fulfill(json=assets))
        page.evaluate("""async () => {
          _modsFolderSet = true; _modsFolderPath = 'D:/Fixture/mods'; _copyToMods = false;
          await loadSidebar();
        }""")
        page.locator('#mod-name-input').fill('Test_outfit')
        page.locator('#install-btn').click()
        review = page.locator('#export-review-overlay')
        confirm = review.locator('#export-review-confirm')
        expect(confirm).to_be_enabled()
        rows = review.locator('.export-review-packing-slip li')
        expect(rows.nth(2)).to_be_in_viewport(ratio=1, timeout=1500)
        expect(review.locator('#export-review-filename')).to_have_value('Test_outfit')
        destination = review.get_by_role('combobox', name='Destination')
        expect(destination).to_be_in_viewport(ratio=1)
        destination.select_option('install')
        scope = review.locator('.export-review-action-scope')
        expect(scope).to_contain_text('D:/Fixture/mods')
        expect(scope).to_be_in_viewport(ratio=1)
        self.assertEqual(review.inner_text().count('D:/Fixture/mods'), 1)
        expect(confirm).to_have_text('Export and install')
        expect(review.get_by_text('12 of 16 included', exact=True)).to_be_visible()
        expect(review.get_by_text('Excluded changes · 4', exact=True)).to_be_visible()
        expect(rows.last).to_be_hidden()
        review.get_by_text('Excluded changes · 4', exact=True).click()
        expect(rows.last).to_contain_text('Fixture/Folder/Asset15')
        expect(rows.last).to_be_visible()
        options = review.locator('#export-review-options > summary')
        kit = review.locator('#export-review-kit')
        expect(kit).to_be_hidden()
        options.press('Enter')
        kit.check()
        options.press('Enter')
        expect(options).to_contain_text('Release kit on')
        expect(kit).to_be_hidden()
        page.set_viewport_size({'width': 390, 'height': 655})
        scroll = review.locator('.export-review-scroll')
        self.assertTrue(scroll.evaluate('el => el.scrollWidth === el.clientWidth'))
        expect(scope).to_be_in_viewport(ratio=1)
        expect(confirm).to_be_in_viewport(ratio=1)
        page.keyboard.press('Escape')
        expect(page.locator('#install-btn')).to_be_focused()

    def test_export_blocker_precedes_long_list_and_keeps_recovery_in_view(self):
        page = self.open_page()
        page.set_viewport_size({'width': 820, 'height': 420})

        def blocked(route, data):
            route.fulfill(json={**data, 'action': 'block', 'issues': [{
                'owner': data['selected'][0], 'path': 'Fixture/T_Missing', 'reason': 'Missing texture',
                'recovery': 'Restore the texture and review again.'}]})
            return True

        synthetic_dependencies(page, blocked)
        assets = [dict(token=str(i), name=f'T_Test_{i}', game_rel=f'Fixture/Texture{i}',
                       file_type='texture', selected=True) for i in range(36)]
        page.route('**/api/imported*', lambda r: r.fulfill(json=assets))
        page.evaluate('loadSidebar()')
        page.locator('#install-btn').click()
        review = page.locator('#export-review-overlay')
        warning = review.locator('#export-review-dependencies')
        expect(warning).to_have_attribute('data-outcome', 'blocked')
        expect(warning.get_by_text('Missing texture', exact=False).first).to_be_in_viewport(timeout=1500)
        expect(review.locator('#export-review-refresh')).to_be_in_viewport(ratio=1)
        expect(review.locator('#export-review-confirm')).to_be_disabled()

    def test_model_studio_material_details_reveal_locally_and_close_on_keyboard(self):
        page = self.open_page("""
        window.__materialDetailsTest = {
          open() {
            const host = $('workspace-stage');
            $('workspace').hidden = host.hidden = false;
            AtelierViewport.mount(host);
            $('viewport-overlay').classList.add('active');
            const name = 'MI_Cape';
            matData = {[name]: {game_rel:'Characters/Fixture/Materials/MI_Cape',
              slot_name:'Cape', slot_index:2, colors:[], scalars:[]}};
            selectedMaterial = name;
            buildMaterialInspector();
            $('viewport-guided-advanced').open = true;
          },
          rebuild: () => buildMaterialInspector(),
        };
        """)
        page.set_viewport_size({'width': 900, 'height': 600})
        page.emulate_media(reduced_motion='no-preference', forced_colors='none')
        page.wait_for_function('!!window.__materialDetailsTest')
        page.evaluate("""() => {
          document.querySelectorAll('#project-overlay,#setup-overlay,#update-overlay').forEach(node=>node.classList.remove('active'));
          document.documentElement.dataset.motionMode='full';
          __materialDetailsTest.open();
        }""")
        details = page.locator('.vp-target-details')
        summary = details.locator('summary')
        stage = page.locator('#viewport-stage')
        expect(details.locator('code')).to_be_hidden()
        proof = summary.evaluate("""summary => {
          const details=summary.parentElement, stage=document.getElementById('viewport-stage');
          summary.focus({preventScroll:true});
          const bounds=stage.getBoundingClientRect().toJSON();
          summary.click();
          const names=details.getAnimations({subtree:true}).map(animation=>animation.animationName);
          const opened=stage.getBoundingClientRect().toJSON();
          summary.click();
          return {names,bounds,opened,closed:!details.open,hasFocus:document.activeElement===summary};
        }""")
        self.assertIn('vp-material-details-reveal', proof['names'])
        self.assertEqual(proof['bounds'],proof['opened'])
        self.assertTrue(proof['closed'] and proof['hasFocus'])
        expect(details.locator('code')).to_be_hidden()
        page.wait_for_function("document.querySelector('.vp-target-details').getAnimations({subtree:true}).length === 0")
        summary.press('Enter')
        expect(details.locator('code')).to_have_text('Characters/Fixture/Materials/MI_Cape')
        expect(details.locator('code')).to_be_visible()
        page.evaluate('__materialDetailsTest.rebuild()')
        expect(details.locator('code')).to_be_visible()
        self.assertEqual(details.evaluate('d=>d.getAnimations({subtree:true}).length'),0)
        expect(stage).to_be_visible()
        for motion, colours in [('reduce','none'),('no-preference','active')]:
            page.emulate_media(reduced_motion=motion,forced_colors=colours)
            summary.press('Enter')
            expect(details.locator('code')).to_be_hidden()
            summary.press('Enter')
            expect(details.locator('code')).to_be_visible()
            expect(summary).to_be_focused()
            self.assertEqual(details.evaluate('d=>d.getAnimations({subtree:true}).length'),0)
        self.save_proof(page,'model-studio-material-details-compact')

    def test_saved_looks_compare_then_restore_framing_without_changing_a_draft(self):
        from assembly_browser_checks import HOOK, MESH
        from atelier import view_references
        hook = HOOK + """
        window.__lookTest = {
          ready:()=>objects.length && !modelLoading && !materialTask && !animation.loading() && Object.keys(matData).length,
          change:()=>{
            const key=Object.keys(matData)[0]; edited[key]={BaseTint:[.9,.25,.35,.45]};retint(key);
            controls.rotateLeft(.15);controls.update();invalidateFrame();return key;
          },
          value:key=>edited[key].BaseTint,
          settleOrbit:()=>{const old=controls.enableDamping;controls.enableDamping=false;controls.update();controls.enableDamping=old;},
          shape:()=>{modelRoot.getObjectByName('Torso fixture').geometry.attributes.position.array[0]+=.02;},
        };
        """
        page = self.open_page(hook)
        page.set_viewport_size({'width':1400, 'height':900})
        page.route('**/api/skin_meshes?*', lambda r: r.fulfill(json=[dict(name='Suit',game_rel=MESH,kind='body')]))
        page.route('**/api/idle_animations?*', lambda r: r.fulfill(json={'ok':True,'animations':[]}))
        page.route('**/api/skin_lobby_forms?*', lambda r: r.fulfill(json={'ok':True,'forms':[]}))
        page.route('**/api/browse_material_dirs?*', lambda r: r.fulfill(json={'dirs':[]}))
        def materials(route):
            result = {}
            for obj in route.request.post_data_json['meshes']:
                for slot in obj['slots']:
                    result[slot['key']] = dict(game_rel='Materials/'+slot['name'],mesh_game_rel=MESH,
                        slot_name=slot['name'],slot_index=slot['material_index'],mapping_via='imports',
                        colors=[dict(name='BaseTint',rgba=[.25,.4,.85,1])],scalars=[],textures={},texture_roles={},
                        surface={'parent':'M_Character','blend':'BLEND_Opaque'},texture_sources=[],tex_ver={})
            route.fulfill(json={'ok':True,'materials':result})
        page.route('**/api/skin_materials',materials)
        def load():
            page.evaluate("AtelierViewport.open('1029001','Test mannequin')")
            page.wait_for_function('__lookTest.ready()')
        def open_looks():
            page.locator('#viewport-capture-menu summary').click()
            page.locator('#viewport-saved-looks').click()
            expect(dialog).to_be_visible()
            expect(dialog.get_by_role('button',name='Save look')).to_be_enabled(timeout=8000)
        def save(name):
            dialog.get_by_placeholder('Name this look').fill(name)
            dialog.get_by_role('button',name='Save look').click()
            expect(dialog.get_by_role('button',name='Restore left view')).to_be_enabled(timeout=8000)
            expect(dialog.locator('img').first).to_have_attribute('alt',name)
        load()
        dialog = page.locator('#saved-looks')
        open_looks()
        save('First fitting')
        before = page.evaluate('__assembly.state().camera')
        page.keyboard.press('Escape')
        expect(dialog).not_to_be_visible()
        page.reload()
        page.wait_for_function('window.atelierProject?.() === "Smoke A" && window.__lookTest')
        load()
        page.locator('#viewport-lighting').evaluate("s=>{s.value='flat';s.dispatchEvent(new Event('change'))}")
        key = page.evaluate('__lookTest.change()')
        open_looks()
        expect(dialog).to_contain_text('material or texture recipe')
        expect(dialog.locator('details:not(.look-exact-links) > summary').first).to_contain_text('changed material value')
        dialog.get_by_text('Matched materials and maps',exact=True).click()
        expect(dialog.get_by_text('Material slots aren’t linked: camera, pose or visible geometry differ.')).to_be_visible()
        save('New trim')
        saved = view_references.list_saved(self.root,MESH,'gameplay')['looks']
        self.assertEqual([s['name'] for s in saved], ['New trim','First fitting'])
        left = dialog.get_by_label('Left look',exact=True)
        right = dialog.get_by_label('Right look',exact=True)
        left.select_option(label='First fitting')
        expect(dialog.locator('img').first).to_have_attribute('alt','First fitting')
        right.select_option(label='New trim')
        expect(dialog.locator('img').last).to_have_attribute('alt','New trim')
        page.wait_for_function("Array.from(document.querySelectorAll('#saved-looks img')).every(i=>i.naturalWidth)")
        page.evaluate('__lookTest.settleOrbit()')
        preview_camera = page.evaluate('__assembly.state().camera')
        proof_button = dialog.get_by_role('button',name='Preview camera beats')
        expect(proof_button).to_be_enabled()
        proof_button.click()
        expect(dialog.get_by_role('status')).to_contain_text('exact saved end angle', timeout=6000)
        expect(dialog.locator('.look-beat-preview canvas')).to_be_visible()
        for actual, expected in zip(page.evaluate('__assembly.state().camera'), preview_camera):
            self.assertAlmostEqual(actual, expected, places=10)
        # Stop on the first rendered frame. Two separate Playwright actions can
        # span the entire 1.05 s preview on a busy software-rendered runner.
        stop = dialog.get_by_role('button', name='Stop preview')
        expect(stop).to_be_disabled()
        proof_button.evaluate('''play => play.addEventListener('click', () => {
            requestAnimationFrame(() => document.querySelector('#saved-looks [data-beat-stop]').click());
        }, {once:true})''')
        proof_button.click()
        expect(dialog.get_by_role('status')).to_have_text('Camera preview stopped.')
        expect(proof_button).to_be_focused()
        expect(stop).to_be_disabled()
        expect(dialog.locator('.look-beat-preview')).to_be_hidden()
        for actual, expected in zip(page.evaluate('__assembly.state().camera'), preview_camera):
            self.assertAlmostEqual(actual, expected, places=10)
        self.assertEqual(view_references.list_saved(self.root,MESH,'gameplay')['looks'],saved)
        self.save_proof(page,'looks')
        dialog.get_by_role('checkbox').check()
        divider = dialog.get_by_role('slider', name='Compare looks divider')
        divider.fill('65')
        stills = dialog.locator('.look-stills img')
        bounds = stills.evaluate_all('nodes=>nodes.map(node=>node.getBoundingClientRect().toJSON())')
        divider.press('ArrowRight')
        expect(divider).to_have_value('66')
        self.assertEqual(stills.evaluate_all('nodes=>nodes.map(node=>node.getBoundingClientRect().toJSON())'),bounds)
        expect(stills.first).to_have_attribute('alt','First fitting')
        expect(stills.last).to_have_attribute('alt','New trim')
        self.save_proof(page,'looks-wipe')
        dialog.get_by_role('button',name='Restore left view').click()
        expect(dialog).not_to_be_visible()
        expect(page.locator('#viewport-lighting')).to_have_value('studio')
        after = page.evaluate('__assembly.state().camera')
        for first,last in zip(before,after):
            self.assertAlmostEqual(first,last,places=4)
        self.assertEqual(page.evaluate('key=>__lookTest.value(key)',key), [.9,.25,.35,.45])
        page.evaluate('__lookTest.shape()')
        open_looks()
        expect(dialog).to_contain_text('geometry')
        page.set_viewport_size({'width':640,'height':480})
        dialog.get_by_role('checkbox').check()
        divider.press('End')
        expect(divider).to_have_value('100')
        self.assertLessEqual(dialog.locator('.ar-body').evaluate('n=>n.scrollWidth-n.clientWidth'),1)
        self.save_proof(page,'looks-compact')
        dialog.get_by_role('button',name='Remove left look').click()
        dialog.get_by_role('button',name='Cancel').click()
        expect(dialog).to_contain_text('Saved look kept')
        dialog.get_by_role('button',name='Remove left look').click()
        dialog.get_by_role('button',name='Confirm removal').click()
        expect(dialog).to_contain_text('1 of 24')
        expect(dialog.locator('img').first).to_have_attribute('alt','First fitting')
        page.keyboard.press('Escape')
        view_references.delete(self.root,dict(mesh=MESH,form='gameplay',id=saved[1]['id']))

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
        issue = dict(code='mesh_layout', path='Weapons/SK_Other_Lobby', reason='Unknown weapon links.',
                     recovery='Review the weapon in Model Studio.')
        second = dict(form(ALT, True, slotIndex=0), partial=True, issues=[issue])
        with patch('atelier.handlers.costume_textures.find', side_effect=[form(), second]):
            # A watcher refresh can overlap opening Review mod. Hold the real
            # response until coverage has read the bindings for both forms.
            page.evaluate("""async () => {
              const fetchData = api;
              const gate = new Promise(resolve => { window.releaseTray = resolve; });
              api = async (...args) => {
                const result = await fetchData(...args);
                if (args[0] === '/api/imported') await gate;
                return result;
              };
              window.trayRead = loadSidebar();
              await doInstallMod();
              window.openedReview = _captureExportReview();
              const run = AtelierJobs.run;
              AtelierJobs.run = async function (url, ...args) {
                const result = await run.call(this, url, ...args);
                if (url === '/api/project/coverage') window.formsReady = true;
                return result;
              };
            }""")
            page.locator('#export-review-options > summary').click()
            page.locator('#export-review-coverage summary').first.click()
            page.wait_for_function('window.formsReady')
            self.assertFalse(page.evaluate('_exportReviewCurrent(openedReview)'))
            page.evaluate('releaseTray(); trayRead')
            self.assertTrue(page.evaluate('_exportReviewCurrent(openedReview)'))
            grid = page.get_by_role('table',name='Costume coverage')
            expect(grid).to_contain_text('Separate')
            expect(grid).to_contain_text('Untouched')
            why = page.locator('#export-review-coverage .coverage-issues')
            why.locator('summary').click()
            expect(why).to_contain_text('Lobby')
            expect(why).to_contain_text(issue['path'])
            expect(why).to_contain_text(issue['recovery'])
            why.locator('summary').click()
            grid.scroll_into_view_if_needed()
            self.save_proof(page, 'coverage-table')
            grid.get_by_role('button',name='Open Lobby',exact=False).click()
            # Torso and two arms share the exact cooked slot. It takes a new hit to choose one.
            choices = page.locator('#assembly-sections')
            expect(choices).to_contain_text('Choose a section')
            expect(choices.locator('.assembly-section')).to_have_count(3)
            self.assertFalse(page.evaluate('window.__assembly.state().selected'))
            self.save_proof(page, 'coverage-choose')
            arm = choices.locator('.assembly-section').nth(2)
            expect(arm).to_have_attribute('title', re.compile('Arm fixture 1'))
            section = arm.get_attribute('data-section')
            arm.press('Enter')
            page.wait_for_function('key => window.__assembly.state().selected === key',
                                   arg=BODY+'_Lobby::0', timeout=15000)
            state = page.evaluate('window.__assembly.state()')
            self.assertEqual((state['mesh'], state['form']), (BODY+'_Lobby', '1'))
            expect(choices.locator('[aria-pressed=true]')).to_have_attribute('data-section', section)
            expect(page.locator('.assembly-texture-path')).to_have_text(ALT)
            self.save_proof(page, 'coverage-open')
            self.assertEqual([item['game_rel'] for item in routes.all_imported()], [TEX])
        # Only an identical, successful read may preserve the review.
        page.route('**/api/imported', lambda r: r.fulfill(status=503, json={'ok':False}), times=1)
        page.evaluate('loadSidebar()')
        self.assertFalse(page.evaluate('_exportReviewCurrent(openedReview)'))
        page.evaluate('loadSidebar()')
        self.assertTrue(page.evaluate('_exportReviewCurrent(openedReview)'))
        file.write_bytes(png(width=64))
        page.evaluate('loadSidebar()')
        self.assertFalse(page.evaluate('_exportReviewCurrent(openedReview)'))

    def test_open_profile_cannot_tick_a_later_blender_copy(self):
        from atelier import project_meta
        from atelier.handlers import meshmat
        from atelier import config
        gr = 'Environment/MaterialLibrary/Textures/Matcap/T_Matcap_002'
        existing = 'Textures/T_Existing'
        file = self.root / (existing + '.png')
        file.parent.mkdir(exist_ok=True, parents=True)
        file.write_bytes(png())
        self.addCleanup(file.unlink, missing_ok=True)
        project_meta.set_deselected(self.root, [existing])
        self.addCleanup(project_meta.set_deselected, self.root, [])
        project_meta.save_profile(self.root, 'Existing only', [])
        self.addCleanup(project_meta.delete_profile, self.root, 'Existing only')
        page = self.open_page()
        page.wait_for_function('_captureExportReview().excluded.length === 1')
        page.evaluate('AtelierTrayFilters.openProfiles()')
        apply = page.locator('#profiles-list').get_by_role('button', name='Apply')
        expect(apply).to_be_visible()
        cached = Path(meshmat.CACHE_3DVIEW) / (gr + '.png')
        cached.parent.mkdir(exist_ok=True, parents=True)
        cached.write_bytes(png())
        self.addCleanup(cached.unlink, missing_ok=True)
        self.addCleanup((self.root / (gr + '.png')).unlink, missing_ok=True)
        with config.project_context(str(self.root)):
            meshmat.extract_textures_to_project([gr])
        page.evaluate('loadSidebar()')
        with page.expect_response('**/api/project/asset_selection'):
            apply.click()
        self.assertEqual(page.evaluate('_captureExportReview().included.map(row=>row.game_rel)'), [existing])
        self.assertEqual(project_meta.get_deselected(self.root), {gr})

    def test_shared_texture_notice_follows_included_paths_and_profile_contents(self):
        from atelier import project_meta
        shared = 'Characters/Common/Textures/T_Common_Head_D'
        environment = 'Environment/MaterialLibrary/Textures/Matcap/T_Matcap_002'
        local = 'Characters/1054/1054504/Textures/T_Common_Head_D'
        other = 'Characters/Common/Materials/MI_Suit'
        for path in (shared, environment, local, other):
            file = self.root / (path + ('.json' if path == other else '.png'))
            file.parent.mkdir(exist_ok=True, parents=True)
            file.write_bytes(b'{}' if path == other else png())
            self.addCleanup(file.unlink, missing_ok=True)
        project_meta.set_deselected(self.root, [shared, environment])
        self.addCleanup(project_meta.set_deselected, self.root, [])
        project_meta.save_profile(self.root, 'Local', [shared, environment])
        project_meta.save_profile(self.root, 'Head', [environment])
        for name in ('Local', 'Head'):
            self.addCleanup(project_meta.delete_profile, self.root, name)
        page = self.open_page()
        page.wait_for_function('AtelierTrayFilters.profileCount("Smoke A") === 2 && _captureExportReview().included.length === 2')
        page.evaluate('doInstallMod()')
        notice = page.locator('#export-review-shared')
        expect(notice).to_have_count(0)
        profile = page.locator('#export-review-profile-shared')
        expect(profile).to_be_visible()
        expect(page.locator('#export-review-profiles')).not_to_have_attribute('open', '')
        expect(profile.locator('code')).to_have_text(shared)
        expect(profile).to_contain_text('Head')
        # A path warning must coexist with the stricter dependency gate:
        # this synthetic material has no verified installed original.
        expect(page.locator('#export-review-dependencies')).to_have_attribute('data-outcome', 'blocked')
        expect(page.locator('#export-review-confirm')).to_be_disabled()
        page.keyboard.press('Escape')
        page.evaluate("""() => {
          for (const row of Object.values(sidebarData)) row.selected = row.file_type === 'texture';
          doInstallMod();
        }""")
        expect(notice).to_contain_text('costumes')
        expect(notice).to_contain_text('mods')
        expect(page.locator('#export-review-confirm')).to_be_enabled()
        notice.locator('summary').press('Enter')
        self.assertCountEqual(notice.locator('code').all_text_contents(), [shared, environment])
        self.save_proof(page, 'shared-texture-notice')
        page.set_viewport_size({'width': 640, 'height': 480})
        self.assertLessEqual(page.locator('.export-review-body').evaluate('n => n.scrollWidth - n.clientWidth'), 1)
        expect(page.locator('#export-review-confirm')).to_be_in_viewport()
        page.evaluate("Object.values(sidebarData).forEach(row=>row.selected=row.file_type === 'texture' && !row.game_rel.includes('Environment/'))")
        page.locator('#export-review-refresh').click()
        expect(notice.locator('code')).to_have_text(shared)
        self.save_proof(page, 'shared-texture-notice-compact')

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
        # The file watcher can supersede our read. A review stays blocked until
        # the newest tray request settles, even when the files haven't changed.
        snapshot = page.evaluate('_captureExportReview()')
        page.evaluate('loadSidebar()')
        page.wait_for_function('snapshot => _exportReviewCurrent(snapshot)', arg=snapshot)
        page.evaluate('doInstallMod()')
        page.locator('#export-review-options > summary').click()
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
