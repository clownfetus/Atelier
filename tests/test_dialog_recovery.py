# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Recovery and focus inside nested tools, using only fixture projects."""
import unittest

from playwright.sync_api import expect

from recovery_browser import BrowserRecovery


class DialogRecovery(BrowserRecovery):
    def test_open_mod_group_tracks_individual_and_filtered_checks_without_losing_focus(self):
        self.open_library()
        page = self.page
        page.route('**/api/mod_open/pick', lambda r: r.fulfill(json={'ok': True, 'path': 'Winter.zip'}))
        page.evaluate("""() => {
          const assets = Array.from({length:9}, (_, i) => ({
            id:'cloth'+i, name:(i < 2 ? 'Scarf' : 'Coat')+i, kind:'texture',
            editable:true, path:'Fixtures/T_'+i
          }));
          window.AtelierJobs.run = async () => ({ok:true, mod:{assets, containers:[]}});
          AtelierModOpen.open();
        }""")
        page.locator('#mod-open-pick').click()
        group = page.locator('.at-modopen-group[data-kind=texture]')
        toggle = group.locator('header button')
        checks = group.locator('input[type=checkbox]')
        expect(toggle).to_have_text('Select none')
        checks.first.uncheck()
        expect(toggle).to_have_text('Select all', timeout=1000)
        expect(checks.first).to_be_focused()
        page.locator('.at-modopen-summary input').fill('Scarf')
        expect(checks).to_have_count(2)
        toggle.press('Enter')
        expect(toggle).to_be_focused()
        expect(toggle).to_have_text('Select none')
        expect(page.locator('#mod-open-add')).to_have_text('Add 9 to Mod tray')
        toggle.press('Space')
        expect(toggle).to_be_focused()
        expect(page.locator('#mod-open-add')).to_have_text('Add 7 to Mod tray')

    def test_empty_installed_mods_goes_to_the_mods_folder(self):
        self.open_library()
        page = self.page
        page.route('**/api/mods/installed**', lambda r: r.fulfill(json={
            'ok': True, 'configured': False, 'exists': False, 'mods_folder': '', 'mods': []}))
        page.evaluate("AtelierSettingsTabs.select('appearance')")
        page.locator('#mods-drawer-btn').click()
        page.locator('.md-empty button').filter(has_text='Open Settings').click()
        expect(page.locator('#setup-mods')).to_be_focused(timeout=3000)
        expect(page.locator('#setup-mods')).to_be_in_viewport()
        expect(page.locator('#settings-tab-export')).to_have_attribute('aria-selected', 'true')

    def test_manual_update_link_failure_is_readable_and_dismissible(self):
        self.open_library()
        page = self.page
        page.route('**/api/update_open_release', lambda r: r.fulfill(json={
            'ok': False, 'error': 'The release page could not open.'}))
        page.evaluate("""() => {
          document.getElementById('menu-btn').focus();
          void openAppUpdate({available:true, manual:true, tag:'preview'});
        }""")
        page.locator('#update-now').click()
        expect(page.locator('#update-error-message')).to_have_text('The release page could not open.', timeout=1200)
        expect(page.locator('#update-error-ok')).to_be_focused()
        page.keyboard.press('Enter')
        expect(page.locator('#update-overlay')).to_be_hidden()
        expect(page.locator('#menu-btn')).to_be_focused()

    def test_dismissed_offer_ignores_a_late_manual_link_error(self):
        self.open_library()
        page = self.page
        page.evaluate("""() => {
          const request = window.api;
          window.api = (url, options) => url === '/api/update_open_release'
            ? new Promise(resolve => { window.finishOpening = resolve; })
            : request(url, options);
          document.getElementById('menu-btn').focus();
          void openAppUpdate({available:true, manual:true, tag:'first'});
        }""")
        page.locator('#update-now').click()
        expect(page.locator('#update-now')).to_be_disabled()
        page.locator('#update-later').click()
        page.evaluate("() => { void openAppUpdate({available:true, manual:true, tag:'second'}); }")
        expect(page.locator('#update-tag')).to_have_text('second')
        page.evaluate("finishOpening({ok:false, error:'Late failure'})")
        expect(page.locator('#update-later')).to_be_focused()
        expect(page.locator('#update-now')).to_be_enabled()
        expect(page.locator('#update-error')).to_be_hidden()

    def open_add(self):
        self.open_library()
        self.page.locator('#tray-menu-btn').click()
        self.page.locator('#ctx-menu').get_by_text('Add custom asset…', exact=True).click()
        self.page.locator('#add-asset-name').fill('SpareCloth')
        self.page.locator('#add-asset-mode').select_option('game')
        self.page.locator('#add-asset-source').fill('Fixtures/T_Fabric')

    def test_escape_leaves_the_picker_before_closing_the_custom_asset_draft(self):
        page = self.page
        page.route('**/api/assets/browse?*', lambda route: route.fulfill(json={
            'ok': True, 'path': 'Fixtures', 'items': [{'name': 'Fabric', 'type': 'texture', 'game_rel': 'Fixtures/T_Fabric'}]}))
        self.open_add()
        source = page.locator('#add-asset-source + button')
        source.click()
        item = page.locator('.add-asset-browser-items button').first
        item.wait_for()
        item.press('Escape')
        expect(page.locator('#add-asset-overlay')).to_be_visible(timeout=1000)
        expect(page.locator('.add-asset-browser')).to_be_hidden()
        expect(page.locator('#add-asset-name')).to_have_value('SpareCloth')
        expect(source).to_be_focused()
        page.keyboard.press('Enter')
        expect(item).to_be_focused()
        page.keyboard.press('Enter')
        expect(page.locator('#add-asset-source')).to_be_focused()
        page.keyboard.press('Escape')
        expect(page.locator('#tray-menu-btn')).to_be_focused()

    def test_close_folder_picker_returns_focus_to_the_correct_browse_button(self):
        self.page.route('**/api/assets/browse?*', lambda route: route.fulfill(json={
            'ok': True, 'path': '', 'items': [{'name': 'Fixtures', 'type': 'folder', 'rel_path': 'Fixtures'}]}))
        self.open_add()
        folder = self.page.locator('#add-asset-folder + button')
        folder.click()
        self.page.locator('.add-asset-browser-items button').first.wait_for()
        self.page.get_by_role('button', name='Close browser').click()
        expect(folder).to_be_focused(timeout=1000)

    def test_failed_folder_does_not_keep_previous_destination_or_strand_focus(self):
        def browse(route):
            if 'Fixtures' in route.request.url:
                route.fulfill(json={'ok': False, 'error': 'Folder unavailable'})
            else:
                route.fulfill(json={'ok': True, 'path': '', 'items': [
                    {'name': 'Fixtures', 'type': 'folder', 'rel_path': 'Fixtures'}]})

        page = self.page
        page.route('**/api/assets/browse?*', browse)
        self.open_add()
        page.locator('#add-asset-folder').fill('')
        page.locator('#add-asset-folder + button').click()
        page.locator('.add-asset-browser-items button').first.click()
        expect(page.locator('.add-asset-browser-items')).to_contain_text('Folder unavailable')
        expect(page.locator('#add-asset-use-folder')).to_be_disabled()
        retry = page.locator('.add-asset-browser').get_by_role('button', name='Retry')
        expect(retry).to_be_focused(timeout=1000)
        expect(page.locator('.add-asset-browser-path')).to_contain_text('Fixtures')
        self.assertTrue(page.locator('.add-asset-browser').get_by_role('button', name='Up').is_enabled())
        page.locator('.add-asset-browser').get_by_role('button', name='Up').click()
        expect(page.locator('.add-asset-browser-items button').first).to_be_focused()


if __name__ == '__main__':
    unittest.main()
