"""Real Atelier controls and styles, isolated synthetic jobs. Never touch installed mods."""
from pathlib import Path
import re
import unittest

from playwright.sync_api import expect, sync_playwright

GUI = Path(__file__).resolve().parents[1] / 'gui'


class JobRoutesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pw = sync_playwright().start()
        cls.addClassCleanup(pw.stop)
        cls.browser = pw.chromium.launch()
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        page = self.page = self.browser.new_page(viewport={'width': 819, 'height': 614})
        self.addCleanup(page.close)
        page.set_default_timeout(2500)
        html = (GUI / 'index.html').read_text(encoding='utf-8')
        toolbar = html[html.index('<div id="topbar">'):html.index('<div class="notice-banner"')]
        panel = html[html.index('<div class="overlay" id="repatch-overlay">'):html.index('Open a mod: a page on the identity ground')]
        page.set_content(toolbar + '<button id="install-btn">Review mod</button>' + panel)
        for sheet in re.findall(r'<link rel="stylesheet" href="/static/([^"]+)"', html):
            page.add_style_tag(path=GUI / sheet)
        page.evaluate("""() => {
            window.project = 'Outfit';
            window.atelierProject = () => project;
            window.jobs = [];
            window.posts = [];
            window.atelierFetch = async (url, opts) => {
                if (opts.method === 'POST') posts.push([url, JSON.parse(opts.body)]);
                if (url === '/api/repatch') return new Promise(resolve => {
                    window.reply = answer => resolve({ok:true,json:async()=>answer});
                });
                const data = url === '/api/jobs' ? {jobs:jobs.filter(job=>job.project===project)}
                    : {ok:true,job:jobs.find(job => url.endsWith('/'+job.id) && job.project===project)};
                return {ok:true, json:async()=>structuredClone(data)};
            };
        }""")
        for script in ('preferences.js', 'motion/timing.js', 'job-tools.js', 'repatcher.js', 'export-review.js', 'dialog.js'):
            page.add_script_tag(path=GUI / script)
        page.evaluate("document.dispatchEvent(new Event('DOMContentLoaded'))")
        self.check = page.locator('#repatch-batch')
        self.save = page.locator('#repatch-fix-folder')
        self.replace = page.locator('#repatch-replace-folder')
        self.result = page.locator('#repatch-result')
        self.activity = page.locator('#job-activity')

    def test_next_action_only_promotes_verified_eligible_copies(self):
        page = self.page
        page.evaluate('openRepatcher({repairFolder:true})')
        expect(self.check).to_be_focused()
        for invoke in ('keyboard', 'mouse'):
            self.check.press('Enter') if invoke == 'keyboard' else self.check.click()
            expect(self.save).to_be_disabled()
            self.assertFalse(self.save.evaluate("b=>b.classList.contains('primary')"))
            page.evaluate("""reply({ok:true, checked:394, fixable:393, folder_token:'exact',
                packages:Array.from({length:394}, (_,i) => i===0
                    ? {name:'Needs attention.pak',issues:['Unknown material']}
                    : {name:'Coat '+i+'.pak',id:'coat'+i,ready:true})})""")
            expect(self.save).to_be_focused()
            expect(self.save).to_have_class(re.compile(r'\bprimary\b'))
            self.assertFalse(self.check.evaluate("b=>b.classList.contains('primary')"))
            expect(self.check).to_have_text('Check again')
            expect(self.result.locator('.repatch-mod-list > *')).to_have_count(394)
            expect(self.result.locator('.repatch-row-warning')).to_have_count(1)
            expect(self.result.locator('.repatch-row-warning')).to_contain_text('Needs review')
            pane = self.result.locator('.repatch-mod-list')
            self.assertTrue(pane.evaluate('el=>el.scrollHeight>el.clientHeight && el.clientHeight>60'))
            pane.evaluate('el=>el.scrollTop=el.scrollHeight')
            for node in (self.check, self.save, self.result.locator('.repatch-selection'),
                         self.result.get_by_role('button', name='Copy repair diagnostics')):
                expect(node).to_be_in_viewport(ratio=1)
            self.replace.check()
            self.assertFalse(self.save.evaluate("b=>b.classList.contains('primary')"))
            self.replace.uncheck()
            self.result.get_by_label('Select all').uncheck()
            expect(self.save).to_be_disabled()
            self.assertFalse(self.save.evaluate("b=>b.classList.contains('primary')"))
        self.check.click()
        page.evaluate("""reply({ok:true, checked:1, fixable:0, copyable:1, folder_token:'archive',
            packages:[{name:'Archive.rar',id:'rar',copy_only:'Extract first.'}]})""")
        expect(self.save).to_be_enabled()
        self.assertFalse(self.save.evaluate("b=>b.classList.contains('primary')"))
        expect(self.replace).to_be_disabled()
        self.check.click()
        page.evaluate("""reply({ok:true,checked:1,fixable:0,packages:[{name:'Clean.pak'}]})""")
        expect(self.save).to_be_disabled()
        expect(self.result).to_contain_text('No repairs needed')
        self.assertTrue(page.evaluate("posts.every(([,p])=>p.folder_action==='check')"))

    def test_package_mode_hides_folder_and_retains_safe_checked_subset(self):
        page = self.page
        page.evaluate('openRepatcher({repairFolder:true})')
        expect(page.locator('#repatch-run')).to_be_hidden()
        self.check.click()
        page.evaluate("""reply({ok:true,checked:2,fixable:2,folder_token:'exact',
            packages:[{name:'Cape',id:'a',ready:true},{name:'Boot',id:'b',ready:true}]})""")
        self.result.get_by_label('Boot').uncheck()
        self.replace.check()
        page.get_by_role('button', name='One package', exact=True).click()
        expect(self.check).to_be_hidden()
        expect(self.result).to_be_hidden()
        expect(page.locator('#repatch-run')).to_be_visible()
        page.get_by_role('button', name='Installed mods', exact=True).click()
        expect(self.replace).not_to_be_checked()
        expect(self.result.get_by_label('Boot')).not_to_be_checked()
        expect(self.result).to_contain_text('1 of 2 selected')
        self.save.click()
        self.assertEqual(page.evaluate('posts.at(-1)[1]'), {
            'folder_repair': True, 'folder_action': 'copy', 'folder_token': 'exact',
            'package_ids': ['a'], 'background': True,
        })


if __name__ == '__main__':
    unittest.main()
