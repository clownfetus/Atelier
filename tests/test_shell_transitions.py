"""Browser regressions for transitions across Atelier's shell surfaces."""
from pathlib import Path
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

    def test_open_export_review_updates_when_profiles_arrive(self):
        page = self.page
        page.set_content('<button id="install-btn">Export</button>')
        self.load_script('tray-filters.js')
        self.load_script('export-review.js')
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
        pick = page.locator('#repatch-pick')
        run = page.locator('#repatch-run')
        result = page.locator('#repatch-result')
        pick.click()
        page.evaluate("reply(0, {ok:true, path:'old.pak'})")
        run.click()
        page.locator('#repatch-close').click()
        page.evaluate('openRepatcher()')
        pick.click()
        page.evaluate("reply(2, {ok:true, path:'current.pak'})")
        run.click()
        page.evaluate("reply(1, {ok:true, mod:'old', manifest:{}})")
        self.assertEqual(result.inner_text(), 'Repatching…')
        self.assertTrue(run.is_disabled())
        page.evaluate("reply(3, {ok:true, mod:'current', manifest:{}})")
        expect(result).to_contain_text('Repatched current')

    def test_shader_list_and_disassembly_keep_the_latest_selection(self):
        self.load_panel('shader', 'shader-studio.js', 'World / level editor')
        page = self.page
        page.evaluate('void openShaderStudio()')

        def reply(index, data):
            page.evaluate('([index, data]) => reply(index, data)', [index, data])

        lib = 'fixture'
        rows = [{'lib': lib, 'idx': idx, 'freq': 3, 'freq_name': 'Pixel',
                 'hash': str(idx), 'size': 128} for idx in (1, 2)]
        reply(0, {'ok': True, 'tools_ok': True, 'db_ready': True,
                  'libraries': [{'name': lib, 'short': 'Fixture', 'total': 2}]})
        query = page.locator('#shader-q')
        query.fill('latest')
        page.wait_for_function("pending.some(r => r.url.includes('q=latest'))")
        reply(2, {'ok': True, 'rows': rows, 'total': 2})
        reply(1, {'ok': True, 'rows': [], 'total': 0})
        self.assertEqual(page.locator('.shader-row').count(), 2)

        page.locator('.shader-row').first.click()
        page.locator('.shader-row').last.click()
        reply(4, {'ok': True, 'disasm': 'new disassembly', 'meta': {'stage': 'New'}})
        reply(3, {'ok': True, 'disasm': 'old disassembly', 'meta': {'stage': 'Old'}})
        self.assertEqual(page.locator('#shader-disasm .dxil-code').text_content(), 'new disassembly')
        self.assertIn('New', page.locator('#shader-meta').inner_text())

    def test_shader_build_reopens_progress_and_reports_rejected_start(self):
        self.load_panel('shader', 'shader-studio.js', 'World / level editor')
        page = self.page
        page.evaluate('void openShaderStudio()')
        page.evaluate("reply(0, {ok:true, tools_ok:true, build:{running:true, pct:33, phase:'Indexing'}})")
        progress = page.locator('#shader-build-prog')
        self.assertTrue(progress.is_visible())
        self.assertEqual(page.locator('#shader-build-msg').inner_text(), 'Indexing')
        page.locator('#shader-close').click()
        page.evaluate('void openShaderStudio()')
        page.evaluate("reply(1, {ok:true, tools_ok:true, build:{}})")
        page.locator('#shader-build-btn').click()
        page.evaluate("reply(2, {ok:false, error:'Tool unavailable'})")
        expect(page.locator('#shader-build-err')).to_have_text('Build failed: Tool unavailable')


if __name__ == '__main__':
    unittest.main()
