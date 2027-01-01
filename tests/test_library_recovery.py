# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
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

    def test_find_in_atelier_reveals_the_exact_asset_from_both_menus(self):
        self.open_library()
        page = self.page
        items = [dict(type='asset', file_type='material', game_rel='Test/' + key, name=key,
                      imported=True, token=key) for key in ('MI_First','MI_Last')]
        page.route('**/api/browse?*', lambda r: r.fulfill(json=items))
        for menu in ('_ctxItemsSidebar', '_ctxItemsCard'):
            page.locator('#menu-btn').focus()
            page.evaluate("""([menu,item])=>window[menu](item).find(
                entry=>entry.label==='Find in Atelier').action()""", [menu,items[-1]])
            expect(page.locator('.card[data-library-path="Test/MI_Last"]')).to_be_focused(timeout=2400)
            expect(page.locator('#grid-area .card').first).not_to_be_focused()

    def texture_options(self):
        self.open_library()
        page = self.page
        page.route('**/api/asset_opts?*',lambda r:r.fulfill(json=dict(
            ok=True, opts={'no_mips':True}, groups=['TEXTUREGROUP_UI'], blank_alpha=True, has_lq=False)))
        return "openTexOpts({name:'T_Cape',game_rel:'Test/T_Cape'})"

    def test_options_load_failure_cannot_save_and_recovers_in_place(self):
        read = self.texture_options()
        page, loading = self.page, []
        page.route('**/api/asset_opts?*', lambda r:loading.append(r), times=1)
        with page.expect_request('**/api/asset_opts?*'):
            page.evaluate(read+';void 0')
        save = page.locator('#texopt-save')
        expect(save).to_be_disabled(timeout=800)
        loading.pop().fulfill(json={'ok':False,'error':'Missing options'})
        expect(page.locator('#texopt-body')).to_contain_text('Missing options')
        expect(save).to_be_disabled()
        page.locator('#texopt-body button').press('Enter')
        expect(page.locator('#opt-nomips')).to_be_checked()
        expect(save).to_be_enabled()
        expect(page.locator('#opt-blank')).to_be_focused()

    def test_texture_settings_keep_focus_and_cannot_change_while_saving(self):
        page = self.page
        read = self.texture_options()
        pending = []
        page.route('**/api/asset_opts', lambda r:pending.append(r))
        page.evaluate(read)
        group = page.locator('#texopt-body select')
        group.focus()
        group.select_option('TEXTUREGROUP_UI')
        expect(group).to_be_focused(timeout=800)
        expect(group).to_have_accessible_name('Texture group')
        toggle = page.locator('#opt-nomips')
        toggle.press('Space')
        expect(toggle).to_be_focused()
        expect(toggle).not_to_be_checked()
        with page.expect_request('**/api/asset_opts'):
            page.locator('#texopt-save').press('Enter')
        self.assertTrue(group.evaluate("el=>el.disabled || !!el.closest('[inert]')"))
        save = pending.pop()
        self.assertEqual(save.request.post_data_json['opts'],
                         dict(blank=False,no_mips=False,lq_twin=False,lod_group='TEXTUREGROUP_UI'))
        save.fulfill(json={'ok':False,'error':'No space left'})
        expect(page.locator('#texopt-status')).to_contain_text('No space left')
        expect(page.locator('#texopt-save')).to_be_enabled()
        expect(group).to_have_value('TEXTUREGROUP_UI')
        self.assertFalse(group.evaluate("el=>el.disabled || !!el.closest('[inert]')"))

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

    def test_shared_image_review_keeps_choices_reachable_and_preserves_global_replace(self):
        self.open_library()
        page = self.page
        page.set_viewport_size({'width': 900, 'height': 600})
        path = 'Characters/Common/Textures/T_Common_Costume_Equipment_Body_D_1234'
        users = [f'Characters/1234/123400{i}/Materials/Lobby/MI_123400{i}_Equipment_Main' for i in range(8)]
        impact = dict(ok=True, path=path, ownership='shared', importer_count=len(users), importers=users,
                      reason='This texture is shared by 8 installed packages.', outcome='complete',
                      recovery='Review the affected packages or check Make private in Assembly.')
        page.route('**/api/texture_impact', lambda route: route.fulfill(json=impact))
        page.evaluate("""async path => {
            const image = document.createElement('canvas');
            const blob = await new Promise(resolve => image.toBlob(resolve));
            const file = new File([blob], 'Equipment Body Recolour 01.png', {type:'image/png'});
            window.decision = AtelierIntake.confirmTexture(file, path, atelierProject(), {adding:true});
        }""", path)
        prompt = page.locator('#atelier-confirm')
        button = prompt.get_by_role('button', name='Make private', exact=True)
        expect(button).to_be_in_viewport(ratio=1, timeout=1500)
        accept = prompt.get_by_role('button', name='Add and replace')
        expect(accept).to_be_in_viewport(ratio=1, timeout=1500)
        accept.click()
        self.assertIs(page.evaluate('window.decision'), True)

    def test_private_replacement_chooses_skin_and_keeps_original_out_of_the_write(self):
        self.open_library()
        page = self.page
        page.set_viewport_size({'width': 900, 'height': 600})
        path = 'Characters/Common/Textures/T_Coat_D'
        mesh = 'Characters/1234/1234001/Meshes/SK_Coat'
        owner = 'Characters/1234/1234001/Materials/MI_Coat'
        other = owner.replace('/Materials/', '/Materials/Lobby/')
        source = dict(gameRel=path, material=owner, form='gameplay', mesh=mesh, slot='Coat',
                      slotIndex=2, textureSlot='BaseColor', fileType='texture')
        peer = dict(source, form='lobby', material=other, mesh=mesh + '_Lobby')
        reviews, creates, shared = [], [], []
        target = 'Atelier/Private/1234001/T_Coat_D_Private'
        page.route('**/api/texture_impact', lambda r: r.fulfill(json=dict(ok=True, path=path, ownership='shared',
            importer_count=2, importers=[owner, other], outcome='complete', reason='Shared by 2 installed packages.')))
        page.route('**/api/replace_texture', lambda r: (shared.append(True), r.fulfill(json={'ok':True})))

        def slots(route):
            payload = route.request.post_data_json
            if payload.get('skin'):
                self.assertEqual(payload['skin'], '1234001')
                route.fulfill(json=dict(ok=True, slots=[source, peer]))
            else:
                route.fulfill(json=dict(ok=True, costumes=[dict(id='1234001', name='Blue'), dict(id='1234002', name='Red')]))

        def review(route):
            data = route.request.post_data_json
            reviews.append(data)
            route.fulfill(json=dict(ok=True, review=dict(data, target=target, counterpart=peer,
                               version='paired' if data['bothForms'] else 'single', copy_source='Selected image')))

        page.route('**/api/private_texture/slots', slots)
        page.route('**/api/private_texture/review', review)
        page.route('**/api/private_texture/create', lambda r: (creates.append(r.request.post_data_buffer),
                   r.fulfill(json=dict(ok=True, asset=dict(game_rel=target), materials=[owner, other]))))
        page.evaluate("""path => {
            window.choosePrivate = () => {
              const file = new File(['test-bytes'], 'my-image.tga');
              window.finished = AtelierIntake.confirmTexture(file, path, atelierProject()).then(yes => {
                if (yes) return replaceTextureFromFile(file, path);
              });
            };
            choosePrivate();
        }""", path)
        prompt = page.locator('#atelier-confirm')
        button = prompt.get_by_role('button', name='Make private', exact=True)
        expect(button).to_be_in_viewport(ratio=1, timeout=1700)
        page.keyboard.press('Tab')
        page.keyboard.press('Tab')
        expect(button).to_be_focused()
        button.press('Enter')
        picker = page.locator('#private-texture-dialog')
        expect(picker).to_be_visible()
        page.keyboard.press('Escape')
        page.evaluate('window.finished')
        self.assertFalse(creates or shared or reviews)
        page.evaluate('choosePrivate()')
        button.click()
        picker.get_by_role('combobox', name='Costume', exact=True).select_option('1234001')
        picker.get_by_role('combobox', name='Surface', exact=True).select_option(index=1)
        picker.get_by_role('checkbox').check()
        expect(picker).to_contain_text(other)
        save = picker.get_by_role('button', name='Create and link')
        expect(save).to_be_in_viewport(ratio=1)
        save.click()
        page.evaluate('window.finished')
        self.assertEqual([r['bothForms'] for r in reviews], [False, True])
        self.assertTrue(all(r['material'] == owner and r['gameRel'] == path and r['replacement'] for r in reviews))
        self.assertFalse(shared)
        self.assertEqual(len(creates), 1)
        for value in [b'my-image.tga', b'test-bytes', b'"version":"paired"']:
            self.assertIn(value, creates[0])

    def test_assembly_pair_failure_keeps_single_form_available_and_drops_late_review(self):
        self.open_library()
        page = self.page
        path = 'Characters/Common/Textures/T_Coat_D'
        source = dict(gameRel=path, material='Characters/1234/1234001/Materials/MI_Coat', form='gameplay',
                      mesh='Characters/1234/1234001/Meshes/SK_Coat', slot='Coat', slotIndex=2,
                      textureSlot='BaseColor', fileType='texture')
        peer = dict(source, form='lobby', material=source['material'].replace('/Materials/', '/Materials/Lobby/'))
        writes, held = [], []

        def review(route):
            if route.request.post_data_json['bothForms']:
                route.fulfill(json=dict(ok=False, error='Lobby uses another texture.'))
            else:
                route.fulfill(json=dict(ok=True, review=dict(source, target='Atelier/Private/1234001/T_Private',
                              counterpart=peer, version='single', bothForms=False, copy_source='Saved PNG')))

        page.route('**/api/private_texture/review', review)
        page.route('**/api/private_texture/create', lambda r: (writes.append(r.request.post_data_json),
                   r.fulfill(json=dict(ok=True))))
        page.evaluate("""target => {
          window.startPrivate = () => {
            const project = atelierProject();
            window.priv = AtelierAssetRefs.privateCopy(target, project, () => project === atelierProject());
          };
          startPrivate();
        }""", source)
        picker = page.locator('#private-texture-dialog')
        both = picker.get_by_role('checkbox')
        save = picker.get_by_role('button', name='Create and link')
        both.check()
        expect(picker).to_contain_text('Lobby uses another texture.')
        expect(save).to_be_disabled()
        both.uncheck()
        expect(save).to_be_enabled()
        save.click()
        page.evaluate('window.priv')
        self.assertEqual([(r['bothForms'], r['version']) for r in writes], [(False, 'single')])
        page.route('**/api/private_texture/review', lambda r: held.append(r), times=1)
        with page.expect_request('**/api/private_texture/review'):
            page.evaluate('startPrivate()')
        page.evaluate("_applyActiveProject('Smoke B')")
        expect(picker).to_have_count(0)
        review(held.pop())
        self.assertEqual(len(writes), 1)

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
