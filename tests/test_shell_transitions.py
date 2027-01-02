# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Browser regressions for transitions across Atelier's shell surfaces."""
from pathlib import Path
import re
import sys
import unittest

from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from atelier.web.app import request_rejection


class ShellTransitionsTest(unittest.TestCase):
    def setUp(self):
        playwright = sync_playwright().start()
        self.addCleanup(playwright.stop)
        browser = playwright.chromium.launch()
        self.addCleanup(browser.close)
        self.page = browser.new_page()

    def load_script(self, name):
        self.page.add_script_tag(path=str(ROOT / 'gui' / name))

    def test_mods_drawer_opens_folder_through_local_api_guard(self):
        page = self.page
        page.route('http://127.0.0.1:8767/', lambda route: route.fulfill(
            content_type='text/html', body='<button id="mods-drawer-btn">Mods</button>'))
        page.route('**/api/mods/installed*', lambda route: route.fulfill(json={
            'ok': True, 'mods': [], 'mods_folder': 'Fixture',
        }))
        opened = []

        def open_folder(route):
            request = route.request
            headers = request.all_headers()
            rejection = request_rejection({
                'PATH_INFO': '/api/mods/open_folder', 'REQUEST_METHOD': request.method,
                'HTTP_HOST': '127.0.0.1:8767', 'HTTP_SEC_FETCH_SITE': headers.get('sec-fetch-site'),
                'HTTP_ORIGIN': headers.get('origin'), 'CONTENT_TYPE': headers.get('content-type', ''),
            })
            if rejection:
                status, message = rejection
                route.fulfill(status=status, json={'ok': False, 'error': message})
                return
            opened.append(True)
            route.fulfill(json={'ok': True})

        page.route('**/api/mods/open_folder', open_folder)
        page.goto('http://127.0.0.1:8767/')
        self.load_script('mods-drawer.js')
        page.locator('#mods-drawer-btn').click()
        with page.expect_response('**/api/mods/open_folder') as response:
            page.get_by_role('button', name='Open mods folder').click()
        self.assertEqual(response.value.status, 200)
        self.assertEqual(opened, [True])
        expect(page.locator('#md-error')).to_be_hidden()

    def test_drawer_opens_folder_check_and_keeps_the_installed_actions_separate(self):
        self.load_panel('repatch', 'repatcher.js', 'Open a mod: a page on the identity ground')
        page = self.page
        page.evaluate("""() => {
            document.body.insertAdjacentHTML('afterbegin', '<button id="mods-drawer-btn"></button>');
            window.fetch = async () => ({ok: true, json: async () => ({
                ok: true, configured: true, exists: true, enabled_count: 1, total_count: 1,
                mods: [{id:'one', name:'Fixture', enabled:true}], clean_test: {active:true, paused_ids:[]}
            })});
            window.AtelierJobs = {run: api};
        }""")
        self.load_script('mods-drawer.js')
        page.locator('#mods-drawer-btn').click()
        panel = page.locator('#mods-drawer-panel')
        expect(panel.locator('#md-repair-run')).to_be_hidden()
        panel.get_by_text('Check or replace installed mods').click()
        expect(panel.locator('#md-repair-run')).to_be_disabled()
        panel.get_by_role('button', name='Check texture paths').click()
        self.assertEqual(page.evaluate('JSON.parse(pending[0].options.body)'), {'replace': False})
        page.evaluate('reply(0, {ok:true, checked:1, mods:[{status:"unchanged"}]})')
        panel.get_by_role('button', name='Repair mods folder').click()
        expect(panel).to_be_hidden()
        expect(page.locator('#repatch-overlay')).to_be_visible()
        expect(page.get_by_role('button', name='Check folder')).to_be_enabled()
        expect(page.get_by_role('button', name='Save copies')).to_be_disabled()
        expect(page.get_by_role('checkbox', name='Replace original mods after fixing')).not_to_be_checked()
        self.assertEqual(page.evaluate('pending.map(x => x.url)'), ['/api/mod_repair/texture_paths'])
        page.get_by_role('button', name='Check folder').click()
        self.assertEqual(page.evaluate('JSON.parse(pending[1].options.body)'),
                         {'folder_repair': True, 'folder_action': 'check'})


    def test_long_mod_list_does_not_squeeze_repair_controls(self):
        page = self.page
        page.set_viewport_size({'width': 1024, 'height': 768})
        page.set_content('<button id="mods-drawer-btn">Mods</button>')
        for name in ('tokens.css', 'style.css', 'mods-drawer.css'):
            page.add_style_tag(path=str(ROOT / 'gui' / name))
        page.add_style_tag(content='#mods-drawer-btn {position: fixed; top: 64vh; right: 16px}')
        page.evaluate("""() => {
            const mods = Array.from({length: 394}, (_, i) => ({
                id: String(i), name: 'Fixture ' + (i + 1), enabled: true
            }));
            window.fetch = async () => ({ok: true, json: async () => ({
                ok: true, configured: true, exists: true, enabled_count: mods.length,
                total_count: mods.length, mods
            })});
        }""")
        self.load_script('mods-drawer.js')
        page.locator('#mods-drawer-btn').click()
        expect(page.locator('#md-count')).to_have_text('394 of 394 active')
        expect(page.locator('#md-repair-copies')).to_be_in_viewport(ratio=1)
        self.assertTrue(page.locator('#md-repair').evaluate(
            'el => el.scrollHeight <= el.clientHeight + 1'), 'Repair actions must not have their own scroll strip')
        page.get_by_text('Check or replace installed mods').click()
        expect(page.get_by_role('button', name='Check texture paths')).to_be_enabled()
        page.set_viewport_size({'width': 1024, 'height': 500})
        last = page.get_by_role('switch', name='Fixture 394', exact=True)
        last.scroll_into_view_if_needed()
        expect(last).to_be_in_viewport(ratio=1)

    def test_folder_repair_progress_follows_real_package_counts(self):
        self.load_panel('repatch', 'repatcher.js', 'Open a mod: a page on the identity ground')
        page = self.page
        page.add_style_tag(path=str(ROOT / 'gui' / 'style.css'))
        page.emulate_media(reduced_motion='reduce')
        self.load_script('job-tools.js')
        page.evaluate('window.atelierProject = () => "Fixture"; window.AtelierJobs.run = api; openRepatcher()')
        batch = page.get_by_role('button', name='Check folder')
        result = page.locator('#repatch-result')
        progress = result.get_by_role('progressbar', name='Mod packages checked')
        batch.click()
        expect(result.locator('.spinner')).to_be_visible()
        expect(result.locator('.spinner')).to_have_css('animation-name', 'none')
        expect(progress).to_have_count(0)
        page.evaluate("pending[0].options.onUpdate({state:'running', stage:'Checking only.utoc', current:1, total:1})")
        expect(result).to_contain_text('Checking only.utoc')
        expect(progress).to_have_count(0)
        page.evaluate("pending[0].options.onUpdate({state:'running', stage:'Checking coat.utoc', current:3, total:10})")
        expect(result).to_contain_text('Mod 3 of 10')
        expect(progress).to_have_attribute('value', '2')
        expect(progress).to_have_attribute('max', '10')
        expect(result.locator('.spinner')).to_be_hidden()
        page.evaluate("pending[0].options.onUpdate({state:'running', stage:'Saving verified copies', current:10, total:10, can_cancel:false})")
        expect(progress).to_have_count(0)
        expect(result.locator('.spinner')).to_be_visible()
        expect(result).to_contain_text('Saving verified copies')
        page.evaluate("reply(0, {ok:true, checked:10, fixable:0, packages:[]})")
        expect(result).to_have_attribute('data-state', 'success')
        expect(progress).to_have_count(0)
        expect(batch).to_be_enabled()

    def test_activity_can_skip_only_the_current_folder_repair_candidate(self):
        page = self.page
        page.set_content('<div id="topbar"><button id="menu-btn">Menu</button></div>')
        page.evaluate("""() => {
            window.atelierProject = () => 'Fixture';
            window.job = {id:'folder', kind:'repatch', label:'Folder repair', state:'running',
              project:'Fixture', current:2, total:3, can_cancel:true, stage:'Checking B',
              skip_mod:{name:'B.utoc', token:'only-b', pending:false}};
            window.sent = [];
            window.atelierFetch = async (path, options, project) => {
                if (path.endsWith('/skip_mod')) {
                    window.sent.push([path, JSON.parse(options.body), project]);
                    window.job = {...window.job, skip_mod:{...window.job.skip_mod,pending:true}};
                    return {ok:true,json:async()=>({ok:true,job:window.job})};
                }
                return {ok:true,json:async()=>({ok:true,jobs:[window.job]})};
            };
        }""")
        self.load_script('job-tools.js')
        page.evaluate("document.dispatchEvent(new Event('DOMContentLoaded'))")
        page.locator('#job-activity').click()
        skip = page.get_by_role('button', name='Skip this mod')
        expect(skip).to_have_attribute('title', 'Skip B.utoc and continue')
        skip.click()
        self.assertEqual(page.evaluate('sent'), [['/api/jobs/folder/skip_mod', {'token': 'only-b'}, 'Fixture']])
        expect(page.get_by_role('button', name='Skipping this mod…')).to_be_disabled()
        expect(page.get_by_role('button', name='Cancel', exact=True)).to_be_enabled()
        page.evaluate("window.job = {...job, skip_mod:undefined, can_cancel:false}; AtelierJobs.refresh()")
        expect(skip).to_have_count(0)

    def test_open_export_review_updates_when_profiles_arrive(self):
        page = self.page
        page.set_content('<button id="install-btn">Export</button>')
        self.load_script('tray-filters.js')
        self.load_script('review-tables.js')
        self.load_script('export-review.js')
        self.load_script('costume-textures.js')
        page.evaluate('''() => {
            window.atelierProject = () => 'Costume';
            window.atelierFetch = () => new Promise(resolve => {
                window.finishProfileRequest = data => resolve({json: async () => data});
            });
            window.dispatchEvent(new CustomEvent('atelier:project-assets', {detail: {project: 'Costume'}}));
            const snapshot = {
                project: 'Costume', modName: 'Recolour',
                included: [{name: 'Colour', game_rel: 'Costume/Colour', file_type: 'material'}],
                excluded: [],
                profileCount: AtelierTrayFilters.profileCount('Costume'),
            };
            window.batches = [];
            AtelierExportReview.open(snapshot, {batchExport: reviewed => batches.push(reviewed)});
        }''')
        batch = page.get_by_role('button', name='Build all profiles (2)')
        expect(batch).to_be_hidden()
        page.locator('#export-review-options > summary').click()
        kit = page.locator('#export-review-kit')
        kit.check()
        kit.focus()
        page.evaluate("finishProfileRequest({ok: true, profiles: {Blue: {}, Gold: {}}})")
        page.wait_for_function("AtelierTrayFilters.profileCount('Costume') === 2")
        expect(batch).to_be_visible(timeout=1500)
        expect(kit).to_be_focused()
        expect(kit).to_be_checked()
        batch.click()
        self.assertEqual(page.evaluate('batches.map(({project, releaseKit}) => [project, releaseKit])'),
                         [['Costume', True]])

    def test_update_notices_share_space_with_the_library_and_keep_actions_reachable(self):
        page = self.page
        gui = ROOT / 'gui'
        html = (gui / 'index.html').read_text(encoding='utf-8')
        # Keep the real shell and stylesheet order, including the late decorative rules.
        page.set_content(html)
        for stylesheet in re.findall(r'<link rel="stylesheet" href="/static/([^"]+)"', html):
            page.add_style_tag(path=str(gui / stylesheet))
        page.evaluate("""() => {
            window.atelierProject = () => 'Costume';
            window.atelierFetch = async () => ({json: async () => ({
                ok: true, needs_attention: true, changed: [{name:'Fixture'}]
            })});
            document.querySelector('#usmap-update-name').textContent = 'a'.repeat(180) + '.usmap';
        }""")
        self.load_script('patch-radar.js')
        for width, height, theme in [(1384, 886, 'dark'), (1024, 768, 'light')]:
            page.set_viewport_size(dict(width=width, height=height))
            page.evaluate("theme => document.documentElement.dataset.theme = theme", theme)
            page.evaluate('AtelierPatchRadar.checkQuiet()')
            for both in (False, True):
                page.evaluate("both => document.querySelector('#usmap-update-banner').hidden = !both", both)
                previous = page.locator('#topbar').bounding_box()
                notices = page.locator('.notice-banner:visible')
                self.assertEqual(notices.count(), 2 if both else 1)
                for banner in notices.all():
                    bounds = banner.bounding_box()
                    self.assertGreaterEqual(bounds['y'], previous['y'] + previous['height'])
                    self.assertTrue(banner.evaluate("el => el.scrollWidth <= el.clientWidth"))
                    for action in banner.get_by_role('button').all():
                        action.click(trial=True, timeout=1500)
                    previous = bounds
                library = page.locator('#body').bounding_box()
                self.assertGreaterEqual(library['y'], previous['y'] + previous['height'])
                self.assertEqual(library['y'] + library['height'], height)
                self.assertGreater(library['height'], height / 2)
            page.evaluate("document.querySelector('#usmap-update-banner').hidden = true")
        inspect = page.locator('#patch-radar-inspect')
        inspect.press('Enter')
        expect(page.locator('#patch-radar-dialog')).to_be_visible()
        page.keyboard.press('Escape')
        expect(inspect).to_be_focused()
        page.keyboard.press('Tab')
        expect(page.locator('#patch-radar-dismiss')).to_be_focused()
        page.keyboard.press('Enter')
        expect(page.locator('.notice-banner:visible')).to_have_count(0)
        self.assertEqual(page.locator('#body').bounding_box()['y'], page.locator('#topbar').bounding_box()['height'])

    def test_late_patch_scan_cannot_replace_current_projects_banner(self):
        page = self.page
        page.set_content('''
            <div id="patch-radar-banner" hidden><span id="patch-radar-banner-summary"></span></div>
        ''')
        self.load_script('patch-radar.js')
        result = {'ok': True, 'needs_attention': True, 'changed': [{'name': 'Fixture'}]}
        page.evaluate('''result => {
            window.project = 'A';
            window.atelierProject = () => project;
            const pending = [];
            window.atelierFetch = () => new Promise(resolve => pending.push(resolve));
            window.startScans = () => {
                const first = AtelierPatchRadar.checkQuiet();
                window.project = 'B';
                const second = AtelierPatchRadar.checkQuiet();
                pending[1]({json: async () => ({ok: true, needs_attention: false})});
                return second.then(() => {
                    pending[0]({json: async () => result});
                    return first;
                });
            };
        }''', result)
        page.evaluate('startScans()')
        expect(page.locator('#patch-radar-banner')).to_be_hidden(timeout=1500)
        self.assertFalse(page.evaluate('AtelierPatchRadar.lastScan().needs_attention'))

    def test_patch_radar_banner_distinguishes_a_quick_check_from_a_changed_asset(self):
        page = self.page
        page.set_content('<div id="patch-radar-banner" hidden><span id="patch-radar-banner-summary"></span></div>')
        self.load_script('patch-radar.js')
        for status, summary in [('unverified', 'File details changed. Check the affected links.'),
                                ('partial', 'A required package could not be checked.')]:
            page.evaluate("""data => {
                window.atelierProject = () => 'Fixture';
                window.atelierFetch = async () => ({json: async () => data});
                return AtelierPatchRadar.checkQuiet();
            }""", dict(ok=True, needs_attention=True, changed=[{'name': 'Fixture'}],
                       outcome=status, summary=summary))
            expect(page.locator('#patch-radar-banner-summary')).to_have_text(summary, timeout=1500)

    def test_patch_radar_banner_uses_banner_toggle_when_available(self):
        page = self.page
        page.set_content('<div id="patch-radar-banner" hidden><span id="patch-radar-banner-summary"></span></div>')
        page.evaluate("""() => {
            window.toggles = [];
            window.AtelierPolish = {
                bannerToggle(el, show) { window.toggles.push([el.id, show]); el.hidden = !show; }
            };
            window.atelierProject = () => 'Costume';
            window.atelierFetch = async () => ({json: async () => ({
                ok: true, needs_attention: true, changed: [{name: 'Fixture'}]
            })});
        }""")
        self.load_script('patch-radar.js')
        page.evaluate('AtelierPatchRadar.checkQuiet()')
        expect(page.locator('#patch-radar-banner')).to_be_visible()
        page.evaluate('AtelierPatchRadar.hideBanner()')
        self.assertEqual(page.evaluate('window.toggles'), [
            ['patch-radar-banner', True],
            ['patch-radar-banner', False],
        ])



    def load_panel(self, panel, script, end_marker):
        html = (ROOT / 'gui' / 'index.html').read_text(encoding='utf-8')
        start = html.index(f'<div class="overlay" id="{panel}-overlay">')
        end = html.index(end_marker, start)
        self.page.set_content('<style>.overlay:not(.active){display:none}</style>' + html[start:end])
        self.page.evaluate("""() => {
            window.lucide = {createIcons() {}};
            window.toast = () => {};
            window._esc = value => value;
            window.pending = [];
            window.api = (url, options) => new Promise(resolve => pending.push({url, options, resolve}));
            window.reply = async (index, data) => {
                pending[index].resolve(data);
                await new Promise(requestAnimationFrame);
            };
        }""")
        self.load_script(script)

    def test_repatch_results_belong_to_the_selected_mod_and_open_dialog(self):
        self.load_panel('repatch', 'repatcher.js', 'Open a mod: a page on the identity ground')
        page = self.page
        page.evaluate('openRepatcher()')
        page.get_by_role('button', name='One package').click()
        pick = page.locator('#repatch-pick')
        run = page.locator('#repatch-run')
        result = page.locator('#repatch-result')
        pick.click()
        page.evaluate("reply(0, {ok:true, path:'old.pak'})")
        run.click()
        page.locator('#repatch-close').click()
        page.evaluate('openRepatcher()')
        page.get_by_role('button', name='One package').click()
        pick.click()
        page.evaluate("reply(2, {ok:true, path:'current.pak'})")
        run.click()
        page.evaluate("reply(1, {ok:true, mod:'old', manifest:{}})")
        self.assertEqual(result.inner_text(), 'Repatching…')
        self.assertTrue(run.is_disabled())
        page.evaluate("reply(3, {ok:true, mod:'current', manifest:{}})")
        expect(result).to_contain_text('Repatched current')

    def test_repatch_sends_selected_package_and_default_repairs_together(self):
        self.load_panel('repatch', 'repatcher.js', 'Open a mod: a page on the identity ground')
        page = self.page
        page.evaluate('openRepatcher()')
        page.get_by_role('button', name='One package').click()
        page.get_by_role('button', name='Choose folder…').click()
        self.assertEqual(page.evaluate('JSON.parse(pending[0].options.body)'), {'folder': True})
        page.evaluate("""reply(0, {ok: true, path: 'Mixed', packages: [
            {id: 'first', name: 'mesh.utoc'}, {id: 'chosen', name: 'download.rar / cloth.utoc'},
        ]})""")
        packages = page.get_by_role('combobox', name='Mod package')
        expect(packages).to_be_visible()
        packages.select_option('chosen')
        page.get_by_role('button', name='Repatch', exact=True).click()
        self.assertEqual(page.evaluate('pending.map(request => request.url)'),
                         ['/api/pick_mod_file', '/api/repatch'])
        self.assertEqual(page.evaluate('JSON.parse(pending[1].options.body)'), {
            'path': 'Mixed', 'unlock': '', 'package_id': 'chosen', 'stage_as_project': False,
            'cooked_repair': {'kawaii': True, 'visibility': 'auto', 'rebuild_chains': False, 'relink_textures': True},
        })
        page.evaluate("""reply(1, {ok: true, mod: 'Cloth', manifest: {materials: 1,
            ported_anim_nodes: 2, skipped_existing_chains: 3, patched_hidden_material_lods: 4,
            restored_pak_entries: 5, texture_links: [{material:'Characters/Costume/MI_Head', slot:'BaseColor',
              before:'Characters/Common/Textures/T_Shared', after:'Characters/Costume/T_Head'}]}})""")
        result = page.locator('#repatch-result')
        for text in ('2 physics nodes repaired', '3 existing physics chains kept',
                     '4 LOD visibility masks written', '5 PAK file names restored', '1 texture link restored'):
            expect(result).to_contain_text(text)
        expect(result).to_have_attribute('data-state', 'success')
        page.get_by_text('Review restored texture links').click()
        expect(result).to_contain_text('Characters/Costume/MI_Head · BaseColor')
        expect(result).to_contain_text('Characters/Common/Textures/T_Shared → Characters/Costume/T_Head')
        page.get_by_text('Cooked asset options').click()
        page.get_by_label('Reconnect moved textures').uncheck()
        page.get_by_role('button', name='Repatch', exact=True).click()
        self.assertFalse(page.evaluate('JSON.parse(pending[2].options.body).cooked_repair.relink_textures'))

    def test_remembered_batch_repairs_are_visible_but_cannot_be_selected_again(self):
        self.load_panel('repatch', 'repatcher.js', 'Open a mod: a page on the identity ground')
        page = self.page
        page.evaluate('openRepatcher({repairFolder:true})')
        page.get_by_role('button', name='Check folder').click()
        page.evaluate("""reply(0, {ok:true,checked:1,already_fixed:1,copyable:0,fixable:0,
          packages:[{name:'outfit.utoc',already_fixed:true,issues:[]}]})""")
        result = page.locator('#repatch-result')
        expect(result).to_contain_text('1 already fixed')
        expect(result).to_contain_text('outfit.utoc')
        expect(result).to_have_attribute('data-state', 'success')
        expect(result.get_by_role('checkbox')).to_have_count(0)
        expect(page.get_by_role('button', name='Save copies')).to_be_disabled()

    def test_folder_copies_are_the_default_and_consume_only_the_checked_review(self):
        self.load_panel('repatch', 'repatcher.js', 'Open a mod: a page on the identity ground')
        page = self.page
        page.evaluate('openRepatcher({repairFolder:true})')
        check = page.get_by_role('button', name='Check folder')
        replace = page.get_by_role('checkbox', name='Replace original mods after fixing')
        save = page.get_by_role('button', name='Save copies')
        expect(check).to_be_focused()
        expect(replace).not_to_be_checked()
        expect(save).to_be_disabled()
        check.click()
        expect(replace).to_be_disabled()
        page.evaluate("""reply(0, {ok:true,checked:1,copyable:1,fixable:1,folder_token:'review',
          packages:[{id:'outfit',name:'outfit.utoc',ready:true,issues:[]}]})""")
        replace.focus()
        page.keyboard.press('Space')
        expect(page.get_by_role('button', name='Back up and replace 1 mod', exact=True)).to_be_enabled()
        page.keyboard.press('Space')
        save.click()
        self.assertEqual(page.evaluate('JSON.parse(pending[1].options.body)'),
                         {'folder_repair': True, 'folder_action': 'copy',
                          'folder_token': 'review', 'package_ids': ['outfit']})
        expect(replace).to_be_disabled()
        page.evaluate("""reply(1, {ok:true,batch:{checked:1,saved:1,review:0},report:'repairs.json',
           packages:[{name:'outfit.utoc',files:['Repaired/outfit.utoc'],issues:[]}]})""")
        expect(save).to_be_disabled()
        expect(page.locator('#repatch-result')).to_contain_text('1 copy saved')
        page.get_by_role('link', name='Show report and copies').click()
        self.assertEqual(page.evaluate('JSON.parse(pending[2].options.body)'), {'select': 'repairs.json'})
        replace.check()
        page.locator('#repatch-close').click()
        page.evaluate('openRepatcher()')
        expect(replace).not_to_be_checked()
        expect(save).to_be_disabled()

    def test_blocked_folder_replacement_preserves_checked_subset_for_retry(self):
        self.load_panel('repatch', 'repatcher.js', 'Open a mod: a page on the identity ground')
        page = self.page
        page.evaluate('openRepatcher()')
        page.locator('#repatch-batch').click()
        page.evaluate("""reply(0, {ok:true,checked:2,fixable:2,folder_token:'review',
            packages:[{id:'one',name:'A/Cape.utoc',ready:true},{id:'two',name:'B/Cape.utoc',ready:true}]})""")
        page.locator('#repatch-replace-folder').check()
        first = page.get_by_role('checkbox', name='A/Cape.utoc')
        first.uncheck()
        fix = page.get_by_role('button', name='Back up and replace 1 mod', exact=True)
        fix.click()
        page.evaluate("""reply(1, {ok:false,error:'Close Marvel Rivals before fixing mods.'})""")
        expect(page.locator('#repatch-result')).to_contain_text('Close Marvel Rivals')
        expect(first).not_to_be_checked()
        expect(page.get_by_role('checkbox', name='B/Cape.utoc')).to_be_checked()
        fix.click()
        self.assertEqual(page.evaluate('JSON.parse(pending[2].options.body).package_ids'), ['two'])

    def test_copy_only_review_and_failed_save_return_to_check_folder(self):
        self.load_panel('repatch', 'repatcher.js', 'Open a mod: a page on the identity ground')
        page = self.page
        page.evaluate('openRepatcher()')
        check = page.get_by_role('button', name='Check folder')
        replace = page.locator('#repatch-replace-folder')
        save = page.get_by_role('button', name='Save copies')
        for n, error in enumerate(('{ok:false,needs_check:true,error:"Disk full. Check the folder again."}',
                                   '{ok:false,cancelled:true,error:"Cancelled"}')):
            replace.check()
            check.click()
            page.evaluate(f"""reply({2*n}, {{ok:true,checked:1,fixable:0,copyable:1,folder_token:'copies',
                packages:[{{id:'a',name:'a.7z',copy_only:'Extract first',issues:[]}}]}})""")
            expect(replace).not_to_be_checked()
            expect(replace).to_be_disabled()
            expect(save).to_be_enabled()
            save.click()
            self.assertEqual(page.evaluate('JSON.parse(pending.at(-1).options.body).folder_action'), 'copy')
            page.evaluate(f"reply({2*n+1}, {error})")
            expect(save).to_be_disabled()
            expect(check).to_be_focused()
            expect(replace).to_be_enabled()

    def test_folder_check_unlocks_fix_and_a_different_folder_invalidates_it(self):
        self.load_panel('repatch', 'repatcher.js', 'Open a mod: a page on the identity ground')
        page = self.page
        page.evaluate('openRepatcher()')
        check = page.get_by_role('button', name='Check folder')
        replace = page.get_by_role('checkbox', name='Replace original mods after fixing')
        fix = page.locator('#repatch-fix-folder')
        result = page.locator('#repatch-result')
        expect(fix).to_be_disabled()
        check.click()
        self.assertEqual(page.evaluate('JSON.parse(pending[0].options.body)'),
                         {'folder_repair': True, 'folder_action': 'check'})
        expect(fix).to_be_disabled()
        page.evaluate("""reply(0, {ok:true,checked:2,fixable:1,folder_token:'first-review',
          packages:[{id:'fixed',name:'fixed.utoc',ready:true,issues:[]}, {name:'review.utoc',issues:['Conflict']}]})""")
        expect(fix).to_be_enabled()
        expect(result).to_contain_text('1 ready to fix')
        expect(page.locator('#repatch-run')).to_be_disabled()
        replace.check()
        page.locator('#repatch-pick-folder').click()
        page.evaluate("""reply(1, {ok:true,path:'Chosen',packages:[{id:'first',name:'Test',can_replace:true}]})""")
        expect(fix).to_be_disabled()
        expect(fix).to_have_accessible_description('Folder changed. Check the folder again.')
        expect(replace).not_to_be_checked()
        page.get_by_role('button', name='One package').click()
        page.locator('#repatch-replace').check()
        page.locator('#repatch-stage').check()
        page.get_by_role('button', name='Installed mods').click()
        expect(page.locator('#repatch-replace')).not_to_be_checked()
        check.click()
        self.assertEqual(page.evaluate('JSON.parse(pending[2].options.body)'),
                         {'folder_repair': True, 'folder_action': 'check', 'path': 'Chosen'})
        page.evaluate("""reply(2, {ok:true,checked:1,fixable:1,folder_token:'second-review',
          packages:[{id:'fixed',name:'fixed.utoc',ready:true,issues:[]}]})""")
        expect(fix).to_have_text('Save copies')
        replace.check()
        expect(fix).to_have_text('Back up and replace 1 mod')
        fix.click()
        self.assertEqual(page.evaluate('JSON.parse(pending[3].options.body)'),
                         {'folder_repair': True, 'folder_action': 'fix', 'path': 'Chosen',
                          'folder_token': 'second-review', 'package_ids': ['fixed']})
        page.evaluate("""reply(3,{ok:true,fixed:1,packages:[{name:'fixed.utoc',fixed:true,backup:'backup.zip'}]})""")
        expect(result).to_contain_text('1 mod replaced')
        expect(fix).to_be_disabled()
        expect(replace).not_to_be_checked()

    def test_invalid_single_mod_run_clears_the_previous_folder_selection(self):
        self.load_panel('repatch', 'repatcher.js', 'Open a mod: a page on the identity ground')
        page = self.page
        page.evaluate('openRepatcher()')
        page.locator('#repatch-pick-folder').click()
        page.evaluate("""reply(0, {ok:true,path:'Chosen',packages:[{id:'one',name:'Cape.utoc'}]})""")
        page.locator('#repatch-batch').click()
        page.evaluate("""reply(1, {ok:true,checked:1,fixable:1,folder_token:'review',
            packages:[{id:'one',name:'Cape.utoc',ready:true}]})""")
        replace = page.locator('#repatch-replace-folder')
        replace.check()
        expect(page.locator('#repatch-fix-folder')).to_be_enabled()
        page.get_by_role('button', name='One package').click()
        page.locator('.repatch-repair-options summary').click()
        page.locator('#repatch-kawaii-json').fill('invalid')
        page.locator('#repatch-run').click()
        expect(page.locator('#repatch-result')).to_contain_text('Enter valid JSON')
        expect(page.locator('#repatch-fix-folder')).to_be_disabled()
        expect(replace).not_to_be_checked()
        self.assertEqual(page.evaluate('pending.length'), 2)

    def test_repatch_manual_texture_links_are_local_to_the_selected_package(self):
        self.load_panel('repatch', 'repatcher.js', 'Open a mod: a page on the identity ground')
        page = self.page
        page.evaluate('openRepatcher()')
        page.get_by_role('button', name='One package').click()
        page.locator('#repatch-pick').click()
        page.evaluate("""reply(0, {ok:true, path:'Mod.zip', packages:[
            {id:'first', name:'Outfit'}, {id:'other', name:'Cape'}]})""")
        run = page.locator('#repatch-run')
        run.click()
        page.evaluate("""reply(1, {ok:false, error:'No changes', manifest:{
            unlinked_textures:['Characters/1000/T_Head_D']}})""")
        page.get_by_role('button', name='Link a missing texture…').click()
        expect(page.get_by_label('Mod texture')).to_be_focused()
        page.get_by_label('Current material path').fill('Characters/1000/MI_Head')
        page.get_by_label('Texture slot', exact=True).fill('BaseColor')
        run.click()
        self.assertEqual(page.evaluate('JSON.parse(pending[2].options.body).cooked_repair.extra_links'),
                         [{'texture': 'Characters/1000/T_Head_D', 'material': 'Characters/1000/MI_Head',
                           'slot': 'BaseColor'}])
        page.evaluate("reply(2, {ok:false, error:'Try again'})")
        expect(page.get_by_label('Current material path')).to_have_value('Characters/1000/MI_Head')
        page.locator('#repatch-package').select_option('other')
        expect(page.locator('#repatch-extra-links')).to_be_empty()

    def test_repatch_replacement_requires_opt_in_for_the_current_package(self):
        self.load_panel('repatch', 'repatcher.js', 'Open a mod: a page on the identity ground')
        page = self.page
        page.set_viewport_size({'width': 1024, 'height': 768})
        page.evaluate('openRepatcher()')
        page.get_by_role('button', name='One package').click()
        page.get_by_role('button', name='Choose folder…').click()
        page.evaluate("""reply(0, {ok: true, path: 'Mixed', packages: [
            {id: 'first', name: 'outfit.utoc', can_replace: true, replace_token: 'original-outfit'},
            {id: 'other', name: 'cape.zip / Cape.pak', can_replace: true, replace_token: 'original-cape'},
            {id: 'sibling', name: 'cape.zip / Skirt.pak', can_replace: true, replace_token: 'original-cape'},
            {id: 'rar', name: 'old.rar / Old.pak', can_replace: false,
                replacement_reason: 'Extract the 7z or RAR and choose the loose mod files to replace them.'},
        ]})""")
        replacement = page.get_by_role('checkbox', name='Replace original mod', exact=True)
        packages = page.get_by_role('combobox', name='Mod package')
        expect(replacement).not_to_be_checked()
        replacement.check()
        packages.select_option('rar')
        expect(replacement).not_to_be_visible()
        expect(page.get_by_text('Extract the 7z or RAR', exact=False)).to_be_visible()
        packages.select_option('other')
        expect(replacement).not_to_be_checked()
        replacement.check()
        page.get_by_role('button', name='Repatch and replace').click()
        body = page.evaluate('JSON.parse(pending[1].options.body)')
        self.assertEqual(body['package_id'], 'other')
        self.assertIs(body['replace_original'], True)
        self.assertEqual(body['replace_token'], 'original-cape')
        page.evaluate("""reply(1, {ok: true, mod: 'Cape', manifest: {}, replacement: {
            path: 'Mixed/cape.zip', backup: 'assets/repatch-backups/cape-123.zip',
            selection: {can_replace: true, replace_token: 'updated-cape'},
        }})""")
        result = page.locator('#repatch-result')
        expect(result).to_contain_text('Replaced Cape')
        expect(result.get_by_role('link', name='Show replaced mod')).to_be_visible()
        expect(result.get_by_role('link', name='Show backup')).to_be_visible()
        expect(replacement).not_to_be_checked()
        packages.select_option('sibling')
        replacement.check()
        page.get_by_role('button', name='Repatch and replace').click()
        second = page.evaluate('JSON.parse(pending[2].options.body)')
        self.assertEqual((second['package_id'], second['replace_token']), ('sibling', 'updated-cape'))


if __name__ == '__main__':
    unittest.main()
