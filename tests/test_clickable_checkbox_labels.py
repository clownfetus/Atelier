# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Browser regressions for clickable checkbox labels in Atelier's lists."""
from pathlib import Path
import unittest

from playwright.sync_api import expect, sync_playwright

GUI = Path(__file__).resolve().parents[1] / 'gui'
URL = 'http://127.0.0.1:8767/'


class ClickableCheckboxLabelsTest(unittest.TestCase):
    def setUp(self):
        playwright = sync_playwright().start()
        self.addCleanup(playwright.stop)
        browser = playwright.chromium.launch()
        self.addCleanup(browser.close)
        self.page = browser.new_page()
        self.page.set_default_timeout(2000)

    def test_installed_mod_name_toggles_only_its_switch(self):
        page = self.page
        page.route(URL, lambda route: route.fulfill(
            content_type='text/html', body='<button id="mods-drawer-btn">Mods</button>'))
        filename = 'Sapphire_Storm_' + 'Sparkle_' * 10 + 'final-v2.pak'
        mods = [
            {'id': 'same/a test', 'name': filename, 'folder': 'First', 'enabled': True},
            {'id': 'same/a other', 'name': filename, 'folder': 'Second', 'enabled': False},
        ]
        state = {'ok': True, 'mods': mods, 'configured': True, 'exists': True, 'game_running': False}
        page.route('**/api/mods/installed*', lambda route: route.fulfill(json=state))
        writes = []

        def toggle(route):
            data = route.request.post_data_json
            writes.append(data)
            next(mod for mod in mods if mod['id'] == data['id'])['enabled'] = data['enabled']
            route.fulfill(json={'ok': True})

        page.route('**/api/mods/toggle', toggle)
        page.goto(URL)
        for stylesheet in ('style.css', 'mods-drawer.css'):
            page.add_style_tag(path=str(GUI / stylesheet))
        page.add_script_tag(path=str(GUI / 'file-label.js'))
        page.add_script_tag(path=str(GUI / 'mods-drawer.js'))
        page.locator('#mods-drawer-btn').click()
        first = page.get_by_role('switch', name=f'{filename} in First')
        second = page.get_by_role('switch', name=f'{filename} in Second')
        expect(first).to_be_checked(timeout=2000)
        expect(second).not_to_be_checked()
        label = second.locator('xpath=../..').locator('.md-name')
        expect(label).to_have_attribute('title', filename)
        expect(label.locator('.file-label-end')).to_contain_text('final-v2.pak')
        self.assertTrue(label.evaluate('''el => {
            const [start, end] = el.children;
            return start.scrollWidth > start.clientWidth && end.lastChild.getBoundingClientRect().right <= el.getBoundingClientRect().right + 1;
        }'''))
        label.click()
        expect(second).to_be_checked(timeout=2000)
        expect(first).to_be_checked()
        expect(second).to_be_focused()
        self.assertEqual(writes, [{'id': 'same/a other', 'enabled': True}])
        second.press('Space')
        expect(second).not_to_be_checked()
        self.assertEqual(writes[-1], {'id': 'same/a other', 'enabled': False})
        state['game_running'] = True
        page.evaluate('AtelierModsDrawer.refresh()')
        expect(second).to_be_disabled()
        second.locator('xpath=../..').locator('.md-name').click(force=True)
        self.assertEqual(len(writes), 2)

    def test_workspace_asset_label_toggles_inclusion_but_restore_does_not(self):
        page = self.page
        page.set_content('''
            <main id="workspace"><section id="workspace-dock">
            <p id="workspace-dock-status"></p><b id="workspace-dock-count"></b>
            <ul id="workspace-dock-list"></ul><button id="workspace-review">Review</button>
            </section></main>''')
        page.evaluate('''() => {
          window.atelierProject = () => 'Scratch';
          const edits = [{token:'asset', file_type:'texture', name:'Body_S', selected:true}];
          window.checkWrites = [];
          window.AtelierModTray = {
            items: () => edits.slice(),
            preview: () => '',
            toggleSelected: token => {
              checkWrites.push(['select', token]);
              edits[0].selected = !edits[0].selected;
              dispatchEvent(new Event('atelier:project-assets'));
            },
            restore: token => { checkWrites.push(['restore', token]); return false; },
          };
        }''')
        page.add_script_tag(path=str(GUI / 'workspace-dock.js'))
        checkbox = page.get_by_role('checkbox', name='Include Body_S in mod')
        expect(checkbox).to_be_checked()
        page.get_by_text('Body_S', exact=True).click()
        expect(checkbox).not_to_be_checked(timeout=2000)
        expect(checkbox).to_be_focused()
        checkbox.press('Space')
        expect(checkbox).to_be_checked()
        page.get_by_role('button', name='Restore Body_S to the original').click()
        expect(checkbox).to_be_checked()
        self.assertEqual(page.evaluate('checkWrites'),
                         [['select', 'asset'], ['select', 'asset'], ['restore', 'asset']])


if __name__ == '__main__':
    unittest.main()
