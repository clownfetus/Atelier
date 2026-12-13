"""Check persisted folder job outcomes in the Activity dialog."""
from pathlib import Path
import unittest

from playwright.sync_api import expect, sync_playwright

GUI = Path(__file__).resolve().parents[1] / 'gui'


class FolderActivityTest(unittest.TestCase):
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
            copies = page.locator('[data-job-id="copies"]')
            expect(copies).to_contain_text('2 scanned · 1 saved · 0 to review · 1 skipped')
            copies.locator('summary').click()
            expect(copies.locator('li')).to_contain_text(['Ready.utoc · Copy saved', 'VFX-only mod'])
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


if __name__ == '__main__':
    unittest.main()
