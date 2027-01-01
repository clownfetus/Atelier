# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Keep destructive actions and export reviews within the user's visible intent."""
import unittest

from playwright.sync_api import expect

from recovery_browser import BrowserRecovery


class TrayRecovery(BrowserRecovery):
    def setUp(self):
        super().setUp()
        self.page.set_viewport_size({'width': 1366, 'height': 850})
        stem = 'Characters/1029/1029001/'
        self.assets = [
            dict(token='model', name='Mannequin', game_rel=stem + 'Meshes/SK_Body', file_type='mesh', selected=True),
            dict(token='hat', name='Top Hat', game_rel=stem + 'Textures/T_Hat', file_type='texture', selected=True),
            dict(token='belt', name='Belt', game_rel=stem + 'Textures/T_Belt', file_type='texture', selected=False),
        ]
        self.page.route('**/api/imported*', lambda route: route.fulfill(json=self.assets))
        self.open_library()
        self.rows = self.page.locator('#sidebar-list .sb-item')
        expect(self.rows).to_have_count(3)

    def mark(self, token):
        self.page.locator(f'.sb-item[data-token="{token}"] .sb-name').click(modifiers=['Control'])

    def watch_previews(self):
        self.page.evaluate("""() => {
            window.invalidated = [];
            addEventListener('atelier:material-ball-invalidated', e=>invalidated.push(e.detail.project));
        }""")

    def test_delete_marked_invalidates_stills_only_for_the_changed_project(self):
        page = self.page
        page.route('**/api/delete_imported*', lambda r: r.fulfill(json={'ok':True, 'deleted':2}))
        self.watch_previews()
        self.mark('hat')
        self.mark('belt')
        page.locator('.sb-bulk .danger').click()
        page.keyboard.press('Escape')
        self.assertEqual(page.evaluate('invalidated'), [])
        page.locator('.sb-bulk .danger').click()
        page.locator('#atelier-confirm-ok').click()
        expect(self.rows).to_have_count(1)
        self.assertEqual(page.evaluate('invalidated'), ['Smoke A'])

    def test_trash_restore_invalidates_cached_material_stills(self):
        page = self.page
        self.watch_previews()
        entry = dict(state='ready', entry='sample', count=1, assets=[self.assets[1]])
        page.route('**/api/trash', lambda r: r.fulfill(json={'ok':True, 'entries':[entry]}))
        page.route('**/api/restore_imported', lambda r: r.fulfill(json={
            'ok':True, 'game_rels':[self.assets[1]['game_rel']]}))
        page.evaluate('AtelierTrash.open()')
        page.locator('#trash-body').get_by_role('button', name='Restore').click()
        expect(page.locator('#toast-area')).to_contain_text('Restored 1')
        self.assertEqual(page.evaluate('invalidated'), ['Smoke A'])

    def test_filter_clears_only_hidden_delete_marks_not_export_choices(self):
        page = self.page
        self.mark('belt')
        self.mark('hat')
        expect(page.locator('.sb-item.marked')).to_have_count(2)
        page.locator('#tray-search').fill('Belt')
        expect(self.rows).to_have_count(1)
        expect(page.locator('.sb-bulk')).to_contain_text('1 marked', timeout=800)
        page.locator('.sb-bulk .danger').click()
        expect(page.locator('#atelier-confirm-body')).to_contain_text('Belt')
        page.keyboard.press('Escape')
        page.locator('#tray-search').fill('No match')
        expect(self.rows).to_have_count(0)
        page.locator('#tray-search').fill('')
        expect(self.rows).to_have_count(3)
        expect(page.locator('.sb-item.marked')).to_have_count(0)
        self.assertEqual(page.evaluate('Object.values(sidebarData).filter(t=>t.selected).map(t=>t.token).sort()'),
                         ['hat', 'model'])

    def test_same_paths_do_not_carry_delete_marks_or_range_anchor_between_projects(self):
        page = self.page
        self.mark('hat')
        expect(page.locator('.sb-bulk')).to_be_visible()
        page.route('**/api/project/select*', lambda route: route.fulfill(json={'ok':True}))
        page.evaluate("_selectProject('Copy')")
        self.assertEqual(page.evaluate('atelierProject()'), 'Copy')
        expect(self.rows).to_have_count(3)
        expect(page.locator('.sb-bulk')).to_have_count(0, timeout=800)
        self.assertIsNone(page.evaluate('_sbLastTok'))

    def test_confirm_cannot_remove_assets_from_another_project(self):
        page = self.page
        sent = []
        def delete(route):
            sent.append(route.request.post_data_json)
            route.fulfill(json={'ok': True, 'deleted': 1})
        page.route('**/api/delete_imported*', delete)
        self.mark('hat')
        page.evaluate("() => {window.confirming=sbDeleteMarked()}")
        expect(page.locator('#atelier-confirm-ok')).to_be_visible()
        page.evaluate("_applyActiveProject('Copy')")
        page.locator('#atelier-confirm-ok').click()
        page.evaluate('confirming')
        self.assertEqual(sent, [])

    def test_deleting_only_match_does_not_strand_the_remaining_project(self):
        page = self.page
        projects = [{'name':'Smoke A', 'asset_count':3}, {'name':'Copy', 'asset_count':1}]
        page.route('**/api/projects',lambda r:r.fulfill(json={'projects':projects,'active':'Smoke A'}))
        def delete(route):
            self.assertEqual(route.request.post_data_json, {'name':'Copy'})
            projects.pop()
            route.fulfill(json={'ok':True})
        page.route('**/api/project/delete',delete)
        page.locator('#project-chip').click()
        page.locator('#proj-search').fill('Copy')
        copy = page.locator('#proj-grid [data-name="Copy"]')
        copy.focus()
        copy.locator('[data-action=delete]').click()
        page.locator('#proj-delete-ok').click()
        expect(page.locator('#proj-status')).to_contain_text('deleted')
        survivor = page.locator('#proj-grid [data-name="Smoke A"]')
        expect(survivor).to_be_visible(timeout=1000)
        expect(page.locator('#proj-search')).to_have_value('')
        expect(survivor).to_be_focused()

    def test_late_skin_swapper_check_cannot_open_on_a_newer_selection(self):
        page = self.page
        held = []
        page.route('**/api/skin_swapper/status*', lambda r:held.append(r))
        with page.expect_request('**/api/skin_swapper/status*',timeout=3000):
            page.evaluate('() => {window.openingReview=doInstallMod()}')
        page.locator('.sb-item[data-token="hat"] .sb-check').click()
        held.pop().fulfill(json={'available':True,'reasons':[]})
        page.evaluate('openingReview')
        expect(page.locator('#export-review-overlay')).to_be_hidden(timeout=1000)
        expect(page.locator('#install-btn')).to_be_enabled()

    def test_a_new_dialog_keeps_focus_during_a_delayed_mesh_status(self):
        page = self.page
        held = []
        page.route('**/api/skin_swapper/status*', lambda r:held.append(r))
        with page.expect_request('**/api/skin_swapper/status*',timeout=3000):
            page.evaluate('() => {window.openingReview=doInstallMod()}')
        page.locator('#project-chip').click()
        expect(page.locator('#project-overlay')).to_be_visible()
        held.pop().fulfill(json={'available':True,'reasons':[]})
        page.evaluate('openingReview')
        expect(page.locator('#export-review-overlay')).to_be_hidden(timeout=1000)
        self.assertTrue(page.evaluate("document.activeElement.closest('#project-overlay') !== null"))

    def test_reopened_mesh_only_receipt_keeps_mixed_selection_exclusions(self):
        page = self.page
        page.evaluate("""() => {
            const api = AtelierExportReview, selection = _captureExportReview();
            const callbacks = {confirm(){}, refresh(){}, reveal(){}, settings(){}, skinSwapper:{
                meshes:selection.included.filter(row => row.file_type==='mesh'),
                status:{available:true, reasons:[]}, defaults:{skinName:'Example', author:'Example'}
            }};
            const job = window.completedJob = {id:'mesh-only', project:selection.project, kind:'export',
                state:'running', updated:1, can_cancel:false, stage:'Building…', total:1, current:0};
            api.open(selection, callbacks);
            api.start(selection);
            api.attachJob(selection, job);
            job.state = 'succeeded';
            job.result = {ok:true, galacta_folder:'Fixture/Galacta', pak_path:'Fixture/Example.pak',
                          applied:['Mannequin'], skipped:[]};
            api.finish(selection, job.result);
        }""")
        report = page.locator('.export-review-report-details')
        expect(report).to_contain_text('Outside the Skin Swapper mesh export')
        page.keyboard.press('Escape')
        expect(page.locator('#export-review-overlay')).to_be_hidden()
        page.evaluate('AtelierExportReview.openResult(completedJob)')
        expect(report).to_contain_text('Outside the Skin Swapper mesh export', timeout=1000)
        expect(report).to_contain_text('T_Hat')
        expect(report).to_contain_text('T_Belt')


if __name__ == '__main__':
    unittest.main()
