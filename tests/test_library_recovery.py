"""Library and project actions, including replies arriving after dismissal."""
import unittest

from playwright.sync_api import expect

from recovery_browser import BrowserRecovery


def usage(path):
    return dict(ok=True, game_rel=path, file_type='material', summary='Used by ' + path,
                fork=dict(forkable=True, folder='Test', name='Copy_' + path.split('/')[-1]))


class LibraryRecovery(BrowserRecovery):
    def menu(self, name):
        self.page.locator('#menu-btn').click()
        self.page.locator('#ctx-menu .ctx-item').filter(has_text=name).first.click()

    def test_refresh_error_offers_a_keyboard_retry_without_a_success_toast(self):
        self.open_library()
        page = self.page
        page.route('**/api/browse?*', lambda r: r.fulfill(json={'error':'Index busy'}), times=1)
        self.menu('Refresh view')
        expect(page.locator('#empty-state')).to_contain_text('Index busy')
        expect(page.locator('#toast-area')).not_to_contain_text('Refreshed view', timeout=800)
        retry = page.locator('#empty-state').get_by_role('button', name='Try again')
        retry.press('Enter', timeout=1600)
        expect(page.locator('#grid-area .card').first).to_be_focused()
        expect(page.locator('#grid-area')).to_have_attribute('aria-busy', 'false')

    def test_superseded_refresh_cannot_announce_success_or_steal_focus(self):
        self.open_library()
        page, delayed = self.page, []
        page.route('**/api/browse?*', lambda r: delayed.append(r), times=1)
        with page.expect_request('**/api/browse?*'):
            self.menu('Refresh view')
        page.locator('#search-input').focus()
        page.evaluate('renderGrid()')
        delayed.pop().fulfill(json={'error':'Late failure'})
        page.evaluate('new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))')
        expect(page.locator('#search-input')).to_be_focused()
        expect(page.locator('#toast-area')).not_to_contain_text('Refreshed view', timeout=800)
        expect(page.locator('#grid-area')).not_to_contain_text('Late failure')

    def test_folder_failure_is_reported_from_menu_and_palette(self):
        self.open_library()
        page, calls = self.page, []

        def fail(route):
            calls.append(route.request.headers.get('x-atelier-project'))
            route.fulfill(status=503, json={'ok': False, 'error': 'Folder unavailable ' + str(len(calls))})

        page.route('**/api/open_projects_folder', fail)
        self.menu('Show in Explorer')
        messages = page.locator('#toast-area')
        expect(messages).to_contain_text('Folder unavailable 1', timeout=1700)
        expect(messages).not_to_contain_text('Explorer opened')
        page.keyboard.press('Control+k')
        page.locator('#cmd-input').fill('project folder')
        page.locator('.cmd-item').filter(has_text='project folder').first.press('Enter')
        expect(messages).to_contain_text('Folder unavailable 2', timeout=1700)
        self.assertEqual(calls, ['Smoke%20A', 'Smoke%20A'])

    def test_everywhere_reopens_a_dismissed_query_and_recovers_without_retyping(self):
        self.open_library()
        page, queries = self.page, []

        def search(route):
            queries.append(route.request.url)
            if len(queries) == 2:
                return route.fulfill(status=503)
            route.fulfill(json=dict(totals={'folders':1}, folders=[dict(name='Cape',path='Characters/Cape')]))

        page.route('**/api/search?*', search)
        query = page.locator('#search-input')
        query.fill('Cape')
        option = page.locator('#search-results [role=option]')
        expect(option).to_be_visible()
        query.press('Escape')
        expect(query).to_have_value('Cape')
        expect(query).to_have_attribute('aria-expanded', 'false')
        query.press('ArrowDown')
        expect(page.locator('#search-results')).to_contain_text('Enter', timeout=1800)
        query.press('Enter')
        expect(option).to_be_visible()
        expect(query).to_be_focused()
        self.assertEqual(queries, [queries[0]] * 3)

    def test_small_grid_repairs_focus_and_edit_all_when_an_edited_card_leaves(self):
        page = self.page
        cards = [dict(name=name, file_type=kind, game_rel='Test/' + name, type='asset')
                 for name, kind in [('A', 'texture'), ('B', 'material')]]
        page.route('**/api/browse?*', lambda r: r.fulfill(json=cards))
        self.open_library()
        page.locator('#library-status').select_option('unedited')
        first = page.locator('.card[data-library-path="Test/A"]')
        first.focus()
        page.evaluate("updateImportedCard('Test/A',{token:'new'})")
        expect(first).to_have_count(0)
        survivor = page.locator('.card[data-library-path="Test/B"]')
        expect(survivor).to_be_focused(timeout=1200)
        expect(survivor).to_have_attribute('tabindex', '0')
        expect(page.locator('#import-all-btn')).to_be_disabled()

    def test_late_asset_usage_cannot_offer_a_private_copy_for_the_wrong_asset(self):
        self.open_library()
        page, held = self.page, []
        page.route('**/api/asset_refs?*', lambda r: held.append(r) if 'MI_A' in r.request.url
                   else r.fulfill(json=usage('Test/MI_B')))
        with page.expect_request('**/api/asset_refs?*'):
            page.evaluate("window.oldUsage=AtelierAssetRefs.openUsage('Test/MI_A');void 0")
        page.locator('#ar-done').click()
        page.evaluate("AtelierAssetRefs.openUsage('Test/MI_B')")
        held.pop().fulfill(json=usage('Test/MI_A'))
        page.evaluate('window.oldUsage')
        expect(page.locator('#ar-path')).to_have_text('Test/MI_B')
        expect(page.locator('#ar-body')).to_contain_text('Used by Test/MI_B', timeout=900)
        expect(page.locator('.ar-fork-input')).to_have_value('Copy_MI_B')
        page.keyboard.press('Escape')
        expect(page.locator('#asset-refs-dialog')).to_be_hidden()

    def test_project_change_dismisses_the_usage_target(self):
        self.open_library()
        page = self.page
        page.route('**/api/asset_refs?*', lambda r: r.fulfill(json=usage('Test/MI_A')))
        page.evaluate("AtelierAssetRefs.openUsage('Test/MI_A')")
        button = page.locator('.ar-fork-fields button')
        expect(button).to_be_visible()
        page.evaluate("_applyActiveProject('Smoke B')")
        expect(button).to_be_hidden()

    def test_usage_can_retry_and_a_late_copy_does_not_close_a_new_dialog(self):
        self.open_library()
        page, copies = self.page, []
        page.route('**/api/asset_refs?*', lambda r: r.fulfill(json=usage('Test/MI_A' if 'MI_A' in r.request.url else 'Test/MI_B')))
        page.route('**/api/asset_refs?*', lambda r: r.fulfill(json={'ok':False,'error':'Unavailable'}),times=1)
        page.route('**/api/asset_refs/fork', lambda r: copies.append(r))
        page.evaluate("AtelierAssetRefs.openUsage('Test/MI_A',document.getElementById('menu-btn'))")
        page.locator('#ar-body button').press('Enter',timeout=1600)
        expect(page.locator('#ar-body')).to_contain_text('Used by Test/MI_A')
        with page.expect_request('**/api/asset_refs/fork'):
            page.locator('#ar-body .ar-fork-fields button').click()
        page.locator('#ar-done').click()
        expect(page.locator('#menu-btn')).to_be_focused()
        page.evaluate("AtelierAssetRefs.openUsage('Test/MI_B')")
        request = copies.pop()
        self.assertEqual(request.request.post_data_json['game_rel'],'Test/MI_A')
        request.fulfill(json={'ok':True,'hint':'Copy created','asset':{}})
        expect(page.locator('#toast-area')).to_contain_text('Copy created')
        expect(page.locator('#asset-refs-dialog')).to_be_visible()
        expect(page.locator('#ar-body')).to_contain_text('Used by Test/MI_B')


if __name__ == '__main__':
    unittest.main()
