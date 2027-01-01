# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Exercise installed texture repair results without touching an actual mods folder."""
from pathlib import Path
import unittest

from playwright.sync_api import expect, sync_playwright

GUI = Path(__file__).resolve().parents[1] / 'gui'


class InstalledRepairDrawerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        playwright = sync_playwright().start()
        cls.addClassCleanup(playwright.stop)
        cls.browser = playwright.chromium.launch()
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        page = self.page = self.browser.new_page(viewport={'width': 1024, 'height': 768})
        self.addCleanup(page.close)
        page.set_content('<button id="mods-drawer-btn">Mods</button>')
        for sheet in ('tokens.css', 'style.css', 'job-tools.css', 'mods-drawer.css'):
            page.add_style_tag(path=GUI / sheet)
        page.add_script_tag(path=GUI / 'job-tools.js')
        page.evaluate("""() => {
            const mods = ['Blue', 'Red', 'Green', 'Gold', 'Light', 'Dark'].map(folder => ({
                id: folder + '/Outfit', name: 'Outfit', folder, enabled: true, kind: 'IoStore',
                files: ['Outfit.utoc', 'Outfit.ucas'],
            }));
            window.state = {ok:true, mods_folder:'D:/Mods', configured:true, exists:true,
                            enabled_count:6, total_count:6, mods};
            window.calls = [];
            window.atelierProject = () => 'Costume';
            window.fetch = async url => {
                if (!url.startsWith('/api/mods/installed')) calls.push(url);
                return {ok:true, json:async()=>state};
            };
            window.api = async (path, opts) => {
                calls.push([path, opts.project, opts.method, JSON.parse(opts.body)]);
                return {ok:true};
            };
            Object.defineProperty(navigator, 'clipboard', {value: {
                writeText: async text => {window.copied = text;},
            }});
            window.AtelierJobs.run = async (path, opts) => {
                const {replace} = JSON.parse(opts.body);
                calls.push([path, replace]);
                const material = 'Characters/1028/1028500/Materials/MI_1028500_Body';
                const texture = 'Characters/1028/1028500/Textures/T_1028500_Body_D';
                return {ok:true, checked:6, replace, atelier_version:'1.2.21', mapping_version:'4190311', mods: [
                    {name:'Blue/Outfit.utoc', status:'review', reason:'Overlap', conflicts:[
                        {name:'Green/Outfit.utoc', paths:[material,texture], planned_paths:[material]},
                    ]},
                    replace ? {name:'Gold/Outfit.utoc', status:'repaired', reason:'Verified and replaced.',
                               backup:'Outfit-123.zip', backup_path:'D:/private/backups/Outfit-123.zip',
                               original_folder:'D:/Mods/Gold'}
                            : {name:'Gold/Outfit.utoc', status:'repairable', reason:'One move.'},
                    {name:'Red/Outfit.utoc', status:'unchanged', already_fixed:true,
                     reason:'Already fixed. The mod files are unchanged.'},
                    ...['Green','Light','Dark'].map(folder => ({
                        name:folder + '/Outfit.utoc', status:'unchanged', reason:'Nothing missing.',
                    })),
                ]};
            };
        }""")
        page.add_script_tag(path=GUI / 'mods-drawer.js')
        page.locator('#mods-drawer-btn').click()
        page.get_by_text('Check or replace installed mods').click()

    def test_long_scan_preserves_installed_search_and_focused_row_across_refresh(self):
        page = self.page
        for width, height in ((819, 614), (1024, 768)):  # 1024 x 768 at 125% and 100%
            with self.subTest(width=width):
                page.set_viewport_size({'width': width, 'height': height})
                page.evaluate("""() => {
                    state.mods = Array.from({length:394}, (_, i) => ({
                        id:'Jacket '+i, name:'Jacket '+i, enabled:true, kind:'IoStore',
                    }));
                    state.enabled_count = state.total_count = state.mods.length;
                    AtelierJobs.run = async () => ({ok:true, checked:394, mods:state.mods.map(mod=>({
                        name:mod.name+'.utoc', status:'unchanged', reason:'Nothing missing.',
                    }))});
                    return AtelierModsDrawer.refresh();
                }""")
                scan = page.get_by_role('button', name='Check texture paths')
                scan.click()
                expect(scan).to_be_in_viewport(ratio=1)
                expect(page.locator('#md-repair-status')).to_be_in_viewport(ratio=1)
                expect(page.get_by_text('Repair details', exact=True)).to_be_in_viewport(ratio=1)
                page.get_by_text('Repair details', exact=True).click()
                expect(page.locator('#md-repair-results li').first).to_be_in_viewport(ratio=1)
                search = page.locator('#md-search')
                expect(search).to_be_in_viewport(ratio=1)
                expect(page.locator('#md-list .md-row').first).to_be_in_viewport(ratio=1)
                last = page.get_by_role('switch', name='Jacket 393', exact=True)
                last.scroll_into_view_if_needed()
                last.focus()
                offset = page.locator('#md-list').evaluate('el=>el.scrollTop')
                last.evaluate('el => window.previousInstalledSwitch = el')
                page.evaluate('AtelierModsDrawer.refresh()')
                expect(last).to_be_focused()
                self.assertTrue(last.evaluate('el => el === window.previousInstalledSwitch'))
                expect(last).to_be_in_viewport(ratio=1)
                self.assertEqual(page.locator('#md-list').evaluate('el=>el.scrollTop'), offset)
                expect(search).to_be_in_viewport(ratio=1)
                search.fill('Jacket 393')
                expect(last).to_be_in_viewport(ratio=1)
                expect(last).to_be_checked()
                search.clear()
        self.assertEqual(page.evaluate('calls'), [])

    def test_clean_test_acknowledges_only_the_confirmed_persistent_action(self):
        page = self.page
        page.evaluate("""() => {
            window.cleanMotion = 0;
            window.motionLevel = 'full';
            window.AtelierMotionPolicy = {mode: () => motionLevel};
            const animate = Element.prototype.animate;
            Element.prototype.animate = function(...args) {
                if (this.matches('#md-sandbox button')) cleanMotion++;
                return animate.apply(this,args);
            };
            window.fetch = async (url, opts) => {
                if (url.startsWith('/api/mods/installed')) return {ok:true,json:async()=>structuredClone(state)};
                if (url !== '/api/mods/clean_test') throw Error('Unexpected route '+url);
                const {enable}=JSON.parse(opts.body);
                return new Promise(resolve => window.finishClean = success => {
                    if (success) {
                        state.mods.forEach(mod => mod.enabled = !enable);
                        state.clean_test = {active:enable, paused_ids:enable ? state.mods.map(mod => mod.id) : []};
                    }
                    finishClean = null;
                    resolve({ok:success,json:async()=>({ok:success,paused:6,error:'Cannot change the mods.'})});
                });
            };
            return AtelierModsDrawer.refresh();
        }""")
        pause = page.get_by_role('button', name='Pause mods', exact=True)
        pause.evaluate('el => window.previousCleanAction = el')
        page.locator('#md-list .md-row input').first.evaluate('el => window.previousCleanRow = el')
        pause.press('Enter')
        page.wait_for_function('typeof window.finishClean === "function"')
        expect(pause).to_have_attribute('aria-disabled', 'true')
        expect(page.locator('#md-sandbox strong')).to_have_text('Test with mods paused')
        self.assertEqual(page.evaluate('cleanMotion'), 0)
        page.evaluate('finishClean(true)')
        restore = page.get_by_role('button', name='Restore setup')
        expect(restore).to_be_focused()
        expect(restore).to_have_attribute('aria-disabled', 'false')
        self.assertTrue(restore.evaluate('el => el === previousCleanAction'))
        self.assertTrue(page.locator('#md-list .md-row input').first.evaluate('el => el === previousCleanRow'))
        self.assertEqual(page.evaluate('cleanMotion'), 1)
        expect(page.locator('#md-list .md-toggle-confirmed')).to_have_count(0)
        restore.press('Enter')
        page.wait_for_function('typeof window.finishClean === "function"')
        page.evaluate('finishClean(false)')
        expect(page.get_by_text('Cannot change the mods.')).to_be_visible()
        expect(restore).to_be_focused()
        self.assertEqual(page.evaluate('cleanMotion'), 1)
        page.evaluate("motionLevel = 'off'; dispatchEvent(new Event('atelier:preferences'))")
        restore.press('Enter')
        page.wait_for_function('typeof window.finishClean === "function"')
        page.evaluate('finishClean(true)')
        expect(pause).to_be_focused()
        self.assertTrue(pause.evaluate('el => el === previousCleanAction'))
        self.assertEqual(page.evaluate('cleanMotion'), 1)

    def test_find_conflicting_namesake_checks_full_relative_file_and_keeps_mod_enabled(self):
        page = self.page
        page.locator('#md-search').fill('Blue')
        page.get_by_role('button', name='Check texture paths').click()
        expect(page.locator('#md-repair-status')).to_contain_text('1 mod has conflicts')
        page.get_by_text('Repair details').click()
        results = page.locator('#md-repair-results')
        expect(page.locator('#md-repair-status')).to_contain_text('1 already fixed')
        results.get_by_role('combobox', name='Filter repair results').select_option('Already fixed')
        expect(results.locator('li')).to_have_count(1)
        expect(results.locator('li')).to_contain_text('Red/Outfit.utoc')
        results.get_by_role('combobox', name='Filter repair results').select_option('Needs review')
        expect(results.locator('li')).to_have_count(1)
        search = results.get_by_role('searchbox', name='Search mods by filename')
        search.fill('missing')
        expect(results.get_by_text('No mods match these filters.')).to_be_visible()
        search.fill('blue')
        expect(results).to_contain_text('Characters/1028/1028500/Materials/MI_1028500_Body')
        expect(results).to_contain_text('Characters/1028/1028500/Textures/T_1028500_Body_D')
        expect(results).to_contain_text('Planned repair')
        self.assertTrue(page.locator('#mods-drawer-panel').evaluate('p=>p.scrollWidth<=p.clientWidth'))
        page.get_by_role('button', name='Find Green/Outfit.utoc').press('Enter')
        expect(page.locator('#md-list .md-row')).to_have_count(1)
        expect(page.locator('#md-list .md-row')).to_be_focused()
        expect(page.get_by_role('switch', name='Outfit in Green')).to_be_checked()
        page.evaluate('AtelierModsDrawer.refresh()')
        expect(page.locator('#md-list .md-row')).to_be_focused()
        self.assertEqual(page.evaluate('calls'), [['/api/mod_repair/texture_paths', False]])
        page.keyboard.press('Escape')
        expect(page.locator('#mods-drawer-btn')).to_be_focused()

    def test_indexed_conflicts_use_the_original_catalogue_after_filtering(self):
        page = self.page
        page.evaluate("""() => {
            window.AtelierJobs.run = async () => ({
                ok:true, checked:3, replace:false,
                mods:[
                    {name:'Blue/Outfit.utoc', status:'unchanged', reason:'No missing assets.'},
                    {name:'Gold/Outfit.utoc', status:'review', reason:'Overlap', conflict_refs:[0, 1]},
                    {name:'Green/Outfit.utoc', status:'review', reason:'Overlap',
                     conflict_refs:[0, [1,'T_Kept']]},
                ],
                conflict_assets:[
                    {path:'MI_Body', installed:[], planned:[1,2]},
                    {path:'T_KEPT', installed:[1,2], planned:[]},
                ],
            });
        }""")
        page.get_by_role('button', name='Check texture paths').click()
        expect(page.locator('#md-repair-status')).to_contain_text('2 mods have conflicts')
        page.get_by_text('Repair details').click()
        results = page.locator('#md-repair-results')
        expect(results.locator('code')).to_have_count(0)
        results.get_by_role('searchbox').fill('green')
        expect(results.locator('li')).to_have_count(1)
        summary = results.get_by_label('Conflicts · Green/Outfit.utoc')
        summary.press('Enter')
        expect(results.locator('code')).to_have_text(['T_Kept', 'MI_Body'])
        expect(results).to_contain_text('Planned repair')
        results.get_by_role('button', name='Find Gold/Outfit.utoc').press('Enter')
        expect(page.get_by_role('switch', name='Outfit in Gold')).to_be_checked()
        summary.press('Enter')
        expect(results.locator('code')).to_have_count(0)

    def test_check_during_game_keeps_switch_locked_and_avoids_a_stale_folder(self):
        page = self.page
        page.evaluate("""() => {
            state.game_running = true;
            const run = window.AtelierJobs.run;
            window.AtelierJobs.run = async (...args) => {
                const result = await run(...args);
                return {...result, checked:2, mods:result.mods.slice(0,2)};
            };
            return AtelierModsDrawer.refresh();
        }""")
        page.get_by_role('button', name='Check texture paths').click()
        page.get_by_text('Repair details').click()
        page.get_by_role('combobox', name='Filter repair results').select_option('Needs review')
        page.get_by_role('button', name='Find this mod · Blue/Outfit.utoc').click()
        expect(page.get_by_role('switch', name='Outfit in Blue')).to_be_disabled()
        expect(page.locator('#md-list .md-row')).to_be_focused()
        find = page.get_by_role('button', name='Find Green/Outfit.utoc')
        find.click()
        expect(page.get_by_role('switch', name='Outfit in Green')).to_be_disabled()
        expect(page.get_by_role('button', name='Fix and replace')).to_be_disabled()
        page.evaluate("state.mods_folder = 'D:/Other'; AtelierModsDrawer.refresh()")
        find.click()
        expect(page.locator('#md-error')).to_contain_text('Check texture paths again')
        self.assertEqual(page.evaluate('calls'), [['/api/mod_repair/texture_paths', False]])

    def test_reveal_uses_recorded_backup_and_job_project_in_a_short_window(self):
        page = self.page
        page.set_viewport_size({'width': 440, 'height': 530})
        page.evaluate("document.documentElement.dataset.theme='dark'")
        page.get_by_role('button', name='Fix and replace').click()
        page.get_by_text('Repair details').click()
        page.evaluate("window.atelierProject = () => 'Other'")
        page.get_by_role('button', name='Show backup for Gold/Outfit.utoc').click()
        expect(page.locator('#md-repair-results')).not_to_contain_text('D:/private')
        page.get_by_role('button', name='Copy repair diagnostics').click()
        report = page.evaluate('copied')
        self.assertIn('Backup saved', report)
        self.assertIn('4190311', report)
        self.assertNotIn('D:/', report)
        self.assertNotIn('Outfit-123.zip', report)
        self.assertEqual(page.evaluate('calls'), [
            ['/api/mod_repair/texture_paths', True],
            ['/api/open_export_folder', 'Costume', 'POST', {'select': 'D:/private/backups/Outfit-123.zip'}],
        ])
        self.assertTrue(page.locator('#mods-drawer-panel').evaluate('p=>p.scrollWidth<=p.clientWidth'))


if __name__ == '__main__':
    unittest.main()
