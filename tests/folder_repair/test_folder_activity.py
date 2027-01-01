# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Check persisted folder job outcomes in the Activity dialog."""
from pathlib import Path
import unittest

from playwright.sync_api import expect, sync_playwright

GUI = Path(__file__).resolve().parents[2] / 'gui'


class FolderActivityTest(unittest.TestCase):
    def test_failed_export_review_keeps_a_real_focus_target_with_or_without_edits(self):
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            for included in (False, True):
                with self.subTest(included=included):
                    page = browser.new_page(viewport={'width': 1024, 'height': 768})
                    page.set_content('<div id="topbar"><button id="menu-btn">Menu</button></div>'
                                     '<button id="install-btn">Review mod</button>')
                    for sheet in ('tokens.css', 'style.css', 'job-tools.css', 'export-review.css'):
                        page.add_style_tag(path=GUI / sheet)
                    page.evaluate("""included => {
                        window.atelierProject = () => 'Costume';
                        window.atelierFetch = async () => ({ok:true,json:async()=>({jobs:[{
                            id:'failed', project:'Costume', kind:'export', label:'Outfit', state:'failed',
                            stage:'Build failed', error:'Fixture error',
                        }]})});
                        const install = document.getElementById('install-btn');
                        install.disabled = !included;
                        window.AtelierModTray = {items: () => [{selected:!install.disabled}]};
                        window.reviewOpens = 0;
                        install.addEventListener('click', async () => {
                            reviewOpens++;
                            await Promise.resolve();
                            AtelierExportReview.open({
                                project:'Costume', modName:'Outfit', included:[], excluded:[], profileCount:0,
                            }, {refresh:()=>{}});
                        });
                    }""", included)
                    for script in ('review-tables.js', 'export-review.js', 'job-tools.js', 'costume-textures.js'):
                        page.add_script_tag(path=GUI / script)
                    page.evaluate("document.dispatchEvent(new Event('DOMContentLoaded'))")
                    activity = page.locator('#job-activity')
                    activity.press('Enter')
                    review = page.get_by_role('button', name='Review current export')
                    review.press('Enter')
                    if not included:
                        expect(page.locator('#job-overlay')).to_be_visible()
                        note = page.get_by_text('Include an edit in the Mod tray', exact=False)
                        expect(note).to_be_focused()
                        expect(page.locator('.job-row')).to_contain_text('Fixture error')
                        page.keyboard.press('Enter')
                        self.assertEqual(page.evaluate('reviewOpens'), 0)
                        page.keyboard.press('Escape')
                        expect(activity).to_be_focused()
                        page.evaluate("document.getElementById('install-btn').disabled = false")
                        activity.press('Enter')
                        expect(note).to_be_hidden()
                        review.press('Enter')
                    expect(page.locator('#job-overlay')).to_be_hidden()
                    expect(page.locator('#export-review-overlay')).to_be_visible()
                    page.keyboard.press('Escape')
                    expect(activity).to_be_focused()
                    self.assertEqual(page.evaluate('reviewOpens'), 1)
                    page.close()
            browser.close()

    def test_unchanged_history_keeps_full_results_and_refreshes_on_project_change(self):
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.clock.install(time="2026-08-01T00:00:00Z")
            page.clock.pause_at("2026-08-01T00:00:10Z")
            page.set_content('<div id="topbar"><button id="menu-btn">Menu</button></div>')
            page.evaluate("""() => {
                window.project = 'A';
                window.atelierProject = () => project;
                window.revisions = [];
                window.atelierFetch = async (_, options) => {
                    const known = options.headers?.['X-Atelier-Jobs-Revision'] || '';
                    revisions.push(known);
                    const revision = project + '-history';
                    const result = known === revision ? {unchanged:true, revision} : {revision, jobs:[{
                        id:project, project, state:'succeeded', label:'Check folder', kind:'repatch',
                        result:{ok:true, checked:1, fixable:0, packages:[
                            {name:project + '.utoc', issues:['Shared material']},
                        ]},
                    }]};
                    return {ok:true, json:async () => result};
                };
            }""")
            page.add_script_tag(path=GUI / 'job-tools.js')
            page.evaluate("document.dispatchEvent(new Event('DOMContentLoaded'))")
            page.locator('#job-activity').click()
            page.locator('.job-row summary').click()
            expect(page.locator('.job-row li')).to_contain_text('A.utoc')
            page.evaluate('AtelierJobs.refresh()')
            expect(page.locator('.job-row li')).to_contain_text('Shared material')
            page.evaluate("project = 'B'; AtelierJobs.refresh()")
            expect(page.locator('.job-row')).to_have_attribute('data-job-id', 'B')
            self.assertEqual(page.evaluate('revisions'), ['', 'A-history', ''])
            # An older, delayed snapshot cannot undo the latest unchanged response.
            page.evaluate("""async () => {
                const fetchNow = window.atelierFetch;
                let release;
                window.atelierFetch = () => new Promise(resolve => {
                    release = () => resolve({ok:true, json:async () => ({jobs:[], revision:'stale'})});
                });
                const delayed = AtelierJobs.refresh();
                window.atelierFetch = fetchNow;
                await AtelierJobs.refresh();
                release();
                await delayed;
            }""")
            expect(page.locator('.job-row')).to_have_attribute('data-job-id', 'B')
            browser.close()

    def test_check_copies_and_replacements_show_their_own_results(self):
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page(viewport={'width': 1024, 'height': 768})
            page.set_content('<div id="topbar"><button id="menu-btn">Menu</button></div>')
            for sheet in ('tokens.css', 'style.css', 'job-tools.css'):
                page.add_style_tag(path=GUI / sheet)
            page.evaluate("""() => {
                window.atelierProject = () => 'Costume';
                window.reveals = [];
                const folder = (id, result) => ({id, label: id, state: 'succeeded',
                    project: 'Costume', kind: 'repatch', result: {ok: true, ...result}});
                window.jobs = [
                    folder('check', {checked: 4, fixable: 1, copyable: 2, packages: [
                        {name: 'Ready.utoc', ready: true, issues: []},
                        {name: 'Pack.zip', copy_only: 'Extract the packages to replace them.', issues: []},
                        {name: 'Skipped.utoc', skipped: 'Skipped by request', issues: []},
                        {name: 'Conflict.utoc', issues: ['Shared material', 'Missing texture']},
                    ]}),
                    folder('copies', {batch: {checked: 2, saved: 1, review: 0, vfx_skipped: 1},
                        report: 'exports/Texture repairs.json', packages: [
                            {name: 'Ready.utoc', ready: true, files: ['Repaired/Ready.utoc'], issues: []},
                            {name: 'Effects.utoc', files: [], skipped: 'VFX-only mod', issues: []},
                        ]}),
                    folder('fix', {fixed: 2, packages: [
                        {name: 'First.utoc', fixed: true, backup: 'backups/First.zip'},
                        {name: 'Second.utoc', fixed: true, backup: 'backups/Second.zip'},
                        {name: 'Third.utoc', fixed: false, issue: 'Folder changed'},
                    ]}),
                ];
                window.atelierFetch = async (path, options, project) => {
                    if (path === '/api/jobs') return {ok: true, json: async () => ({jobs})};
                    reveals.push([path, options.method, JSON.parse(options.body), project]);
                    return {ok: true, json: async () => ({ok: true})};
                };
            }""")
            page.add_script_tag(path=GUI / 'job-tools.js')
            page.evaluate("document.dispatchEvent(new Event('DOMContentLoaded'))")
            page.locator('#job-activity').click()
            expect(page.locator('.job-state[data-outcome="warning"]')).to_have_count(3)
            expect(page.get_by_role('button', name='Show exported files')).to_have_count(0)
            check = page.locator('[data-job-id="check"]')
            expect(check).to_contain_text('4 checked · 1 ready to fix · 1 copy only')
            check.locator('summary').press('Enter')
            expect(check.locator('li')).to_contain_text([
                'Ready.utoc', 'Extract the packages to replace them.', 'Skipped by request', 'Missing texture',
            ])
            expect(check.get_by_text('Shared material', exact=False)).to_be_visible()
            search = check.get_by_role('searchbox', name='Search mods by filename')
            category = check.get_by_role('combobox', name='Filter repair results')
            category.select_option('Copies only')
            expect(check.locator('li')).to_have_count(1)
            expect(check.locator('li')).to_contain_text('Pack.zip')
            category.select_option('Ready to fix')
            expect(check.locator('li')).to_contain_text('Ready.utoc')
            category.select_option('Needs review')
            search.fill('READY')
            expect(check.get_by_text('No mods match these filters.')).to_be_visible()
            search.fill('cONfl')
            expect(check.locator('li')).to_contain_text('Conflict.utoc')
            search.focus()
            page.evaluate("""() => {
                jobs.push({id:'another', state:'running', label:'Import', kind:'import', project:'Costume'});
                return AtelierJobs.refresh();
            }""")
            expect(search).to_be_focused()
            expect(search).to_have_value('cONfl')
            expect(category).to_have_value('Needs review')
            expect(check.locator('li')).to_have_count(1)
            copies = page.locator('[data-job-id="copies"]')
            expect(copies).to_contain_text('2 scanned · 1 saved · 0 to review · 1 skipped')
            copies.locator('summary').click()
            expect(copies.locator('li')).to_contain_text(['Ready.utoc · Copy saved', 'VFX-only mod'])
            copies.locator('select').select_option('Skipped')
            expect(copies.locator('li')).to_have_count(1)
            expect(copies.locator('li')).to_contain_text('Effects.utoc')
            copies.get_by_role('button', name='Show report and copies').click()
            fix = page.locator('[data-job-id="fix"]')
            expect(fix).to_contain_text('2 mods replaced')
            fix.locator('summary').click()
            expect(fix.get_by_text('Folder changed', exact=False)).to_be_visible()
            fix.get_by_role('button', name='Show backup for First.utoc').click()
            second = fix.get_by_role('button', name='Show backup for Second.utoc')
            second.focus()
            page.evaluate("""() => {
                jobs.unshift({id: 'new', label: 'Import', state: 'running', kind: 'import', project: 'Costume'});
                return AtelierJobs.refresh();
            }""")
            expect(second).to_be_focused()
            page.keyboard.press('Enter')
            self.assertEqual(page.evaluate('reveals'), [
                ['/api/open_export_folder', 'POST', {'select': target}, 'Costume'] for target in
                ['exports/Texture repairs.json', 'backups/First.zip', 'backups/Second.zip']
            ])
            page.keyboard.press('Escape')
            expect(page.locator('#job-activity')).to_be_focused()
            browser.close()

    def test_installed_backups_and_private_repair_diagnostics(self):
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page(viewport={'width': 1024, 'height': 768}, reduced_motion='reduce')
            page.set_content('<div id="topbar"><button id="menu-btn">Menu</button></div>')
            for sheet in ('tokens.css', 'style.css', 'job-tools.css'):
                page.add_style_tag(path=GUI / sheet)
            page.evaluate(r"""() => {
                window.atelierProject = () => 'Costume';
                Object.defineProperty(navigator, 'clipboard', {value: {
                    writeText: async text => {window.copied = text;},
                }});
                const job = (id, result, kind='installed-texture-repair') => ({
                    id, kind, label:id, state:'succeeded', project:'Costume',
                    result:{ok:true, atelier_version:'1.2.21', mapping_version:'4190311', ...result},
                });
                window.jobs = [
                    job('installed', {checked:3, replace:true, mods:[
                        {name:'Hair.utoc', status:'repaired', reason:'Repaired links',
                         backup:'Hair.zip', backup_path:'C:/Users/PrivateName/backups/Hair.zip',
                         original_folder:'/home/PrivateName/Mods'},
                        {name:'HAT.utoc', status:'review', reason:'Overlapping materials',
                         conflicts:[{name:'Hat colours.utoc', paths:['Characters/123/M_Hat'],
                                     planned_paths:['Characters/123/M_Hat']}]},
                        {name:'Hands.utoc', status:'unchanged', reason:'No changes needed'},
                    ]}),
                    job('indexed', {checked:2, mods:[
                        {name:'Gold/Hat.utoc', status:'review', conflict_refs:[0,1]},
                        {name:'Green/Hat colours.utoc', status:'review', conflict_refs:[0,1]},
                    ], conflict_assets:[
                        {path:'Characters/123/M_Hat', installed:[], planned:[0,1]},
                        {path:'Characters/123/T_Kept', installed:[0,1], planned:[]},
                    ]}),
                    job('legacy', {checked:1, mods:[{name:'Cape.utoc', status:'repaired', backup:'Cape.zip'}]}),
                    {...job('failed', {ok:false, error:'Access denied /home/PrivateName/Games'}), state:'failed'},
                    job('folder', {fixed:1, not_selected:1, folder_token:'DoNotShare',
                        packages:[
                            {name:'C:\\Users\\PrivateName\\Hair.utoc', fixed:true, backup:'/home/PrivateName/backup.zip'},
                            {name:'Hawkeye_9999999_P.utoc', fixed:false, skipped:'Not selected'},
                            {name:'/home/PrivateName/Trouble.utoc', fixed:false, issue:'Missing texture',
                             issues:['Access denied C:\\Users\\PrivateName\\Mods\\Broken.utoc',
                                     'Cannot open /home/PrivateName/My files/Failed.utoc',
                                     'Network \\\\PrivateHost\\PrivateName\\File.zip',
                                     'Tool failed for account PrivateName', 'Custom key DoNotShare',
                                     'token=DoNotShare', 'a19e5eb03bfabb85365eb45621ddc94a']},
                        ]}, 'repatch'),
                ];
                window.atelierFetch = async (path, options, project) => {
                    if (path === '/api/jobs') return {ok:true, json:async () => ({jobs})};
                    window.reveal = [path, project, JSON.parse(options.body)];
                    return {ok:true, json:async () => ({ok:true})};
                };
            }""")
            page.add_script_tag(path=GUI / 'job-tools.js')
            page.evaluate("document.dispatchEvent(new Event('DOMContentLoaded'))")
            page.locator('#job-activity').click()
            installed = page.locator('[data-job-id="installed"]')
            expect(installed.locator('.job-state')).to_have_text('Succeeded with warnings')
            expect(installed).to_contain_text('3 checked · 1 replaced · 1 to review · 1 unchanged')
            installed.locator('summary').click()
            installed.locator('select').select_option('Unchanged')
            expect(installed.locator('li')).to_contain_text('Hands.utoc')
            installed.locator('select').select_option('Repaired')
            expect(installed.locator('li')).to_contain_text('Original folder · /home/PrivateName/Mods')
            installed.get_by_role('button', name='Show backup for Hair.utoc').click()
            self.assertEqual(page.evaluate('reveal'), ['/api/open_export_folder', 'Costume',
                                                       {'select': 'C:/Users/PrivateName/backups/Hair.zip'}])
            installed.locator('select').select_option('Needs review')
            expect(installed.locator('li')).to_contain_text('Hat colours.utoc')
            expect(installed.locator('li')).to_contain_text('Planned repair · Characters/123/M_Hat')
            installed.get_by_role('button', name='Copy repair diagnostics').click()
            expect(installed.get_by_text('Repair diagnostics copied.')).to_be_visible()
            report = page.evaluate('copied')
            for detail in ('Atelier 1.2.21', '4190311', 'Fix and replace', 'Hair.utoc', 'Backup saved',
                           'Overlap', 'Hat colours.utoc', 'Hands.utoc'):
                self.assertIn(detail, report)
            self.assertNotIn('PrivateName', report)
            indexed = page.locator('[data-job-id="indexed"]')
            indexed.get_by_role('button', name='Copy repair diagnostics').click()
            indexed_report = page.evaluate('copied')
            self.assertIn('Conflict with Hat colours.utoc', indexed_report)
            self.assertNotIn('Characters/', indexed_report)
            self.assertNotIn('Green/', indexed_report)
            indexed.locator('summary').first.click()
            expect(indexed.locator('.job-path')).to_have_count(0)
            indexed.get_by_role('searchbox').fill('gold')
            summary = indexed.get_by_label('Conflicts · Gold/Hat.utoc')
            summary.press('Enter')
            expect(indexed.locator('.job-path')).to_have_text([
                'Planned repair · Characters/123/M_Hat', 'Characters/123/T_Kept'])
            page.evaluate("() => { jobs[0].label = 'Updated'; return AtelierJobs.refresh(); }")
            expect(summary).to_be_focused()
            expect(indexed.locator('li')).to_have_count(1)
            expect(indexed.locator('.job-path')).to_have_count(2)
            legacy = page.locator('[data-job-id="legacy"]')
            legacy.locator('summary').click()
            expect(legacy.locator('li')).to_contain_text('Backup · Cape.zip')
            expect(legacy.get_by_role('button', name='Show backup for Cape.utoc')).to_have_count(0)
            failed = page.locator('[data-job-id="failed"]')
            failed.get_by_role('button', name='Copy repair diagnostics').click()
            self.assertEqual(page.evaluate('copied'), 'Atelier 1.2.21 · Mapping 4190311\nRepair failed\nAccess denied')
            folder = page.locator('[data-job-id="folder"]')
            expect(folder).to_contain_text('1 mod replaced · 1 not replaced · 1 skipped')
            folder.locator('summary').click()
            folder.locator('select').select_option('Skipped')
            expect(folder.locator('li')).to_contain_text('Not selected')
            copy = folder.get_by_role('button', name='Copy repair diagnostics')
            copy.click()
            report = page.evaluate('copied')
            for detail in ('Replace originals', 'Hair.utoc', 'Hawkeye_9999999_P.utoc', 'Not selected',
                           'Trouble.utoc', 'Missing texture'):
                self.assertIn(detail, report)
            for private in ('C:', 'PrivateName', 'PrivateHost', '/home/', 'DoNotShare', 'a19e5eb03bf'):
                self.assertNotIn(private, report)
            page.evaluate("() => { navigator.clipboard.writeText = async () => {throw Error('denied')} }")
            copy.click()
            expect(folder.get_by_text('Could not copy.', exact=False)).to_be_visible()
            expect(folder.get_by_text('Repair diagnostics copied.')).to_have_count(0)
            browser.close()


if __name__ == '__main__':
    unittest.main()
