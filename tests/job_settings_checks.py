# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Settings, their opener and the next export review in a disposable browser."""
from playwright.sync_api import expect


def run_job_settings_checks(context, url, report, checks):
    for width, height in ((1280, 800), (819, 614)):
        page = context.new_page()
        page.set_viewport_size({'width': width, 'height': height})
        errors, saves, picks = [], [], []
        previous = None
        page.on('pageerror', lambda error: errors.append(str(error)))
        setup = {'configured': True, 'paks_prefill': 'D:/Fixture/Paks',
                 'mods_prefill': 'D:/Fixture/Paks/~mods', 'usmap_prefill': 'Fixture.usmap',
                 'aes_prefill': '0x' + '1' * 64}
        page.route('**/api/setup_status', lambda route: route.fulfill(json=setup))
        page.route('**/api/validate_*?*', lambda route: route.fulfill(
            json={'status':'missing' if 'absent' in route.request.url else 'ok'}))
        page.route('**/api/save_paks', lambda route: (
            saves.append(route.request.post_data_json), route.fulfill(json={'ok':True,'mods_folder':setup['mods_prefill']})))
        page.route('**/api/download_usmap', lambda route: route.fulfill(json={'ok':False}))
        page.route('**/api/pick_usmap_file', lambda route: picks.append(route))
        page.add_init_script("""const previousFetch=window.fetch;
            window.fetch=(url,opts)=>String(url).startsWith('https://')
                ? new Promise(done=>{window.releaseKey=()=>done({ok:true,json:async()=>({mainKey:'7'.repeat(64)})})})
                : previousFetch(url,opts);""")
        try:
            page.goto(url)
            page.wait_for_selector('#grid-area .card')
            project = page.evaluate('atelierProject()')
            key = 'atelier.exportOnly.' + project
            previous = page.evaluate('k=>_store.get(k,"0")', key)
            page.evaluate('k=>_store.set(k,"0")', key)
            menu = page.locator('#menu-btn')
            def visit():
                menu.click()
                page.locator('#ctx-menu').get_by_role('button', name='Settings…').click()
                expect(page.locator('#setup-loading')).to_have_attribute('aria-busy','false',timeout=1900)

            visit()
            save = page.locator('#setup-save')
            expect(save).to_be_enabled()
            expect(page.locator('#setup-aes')).to_have_value(setup['aes_prefill'])
            tabs = page.locator('#settings-tabs')
            tabs.get_by_role('tab',name='All',exact=True).focus()
            page.keyboard.press('ArrowRight')
            page.keyboard.press('ArrowRight')
            expect(page.locator('#settings-tab-paths')).to_have_attribute('aria-selected','true')
            page.evaluate("handleSSE({usmap_updated:true,name:'Fixture-next.usmap'})")
            mapping_note = page.locator('#settings-usmap-restart')
            expect(mapping_note).to_contain_text('Fixture-next.usmap',timeout=800)
            expect(mapping_note).to_contain_text('Restart Atelier')
            expect(page.locator('#setup-usmap')).to_have_value('Fixture.usmap')
            expect(page.locator('#settings-tab-paths')).to_be_focused()
            blender = page.locator('#setup-blender')
            blender.fill('D:/absent/blender.exe')
            blender.press('Enter')
            expect(blender).to_have_attribute('aria-invalid','true')
            expect(save).to_be_disabled()
            expect(page.locator('#setup-status')).to_contain_text('Blender')
            panel = page.locator('#settings-panel')
            offset = panel.evaluate('el=>{el.scrollTop=el.scrollHeight;return el.scrollTop}')
            page.locator('#settings-tab-paths').focus()
            page.keyboard.press('ArrowRight')
            page.keyboard.press('ArrowLeft')
            assert abs(panel.evaluate('el=>el.scrollTop') - offset) < 2
            if width == 819:
                assert offset > 0
            with page.expect_request('**/api/pick_usmap_file'):
                page.locator('#setup-usmap-browse').click()
            page.locator('#settings-tab-paths').focus()
            page.keyboard.press('Escape')
            expect(menu).to_be_focused()
            assert not saves
            page.locator('#usmap-update-dismiss').click()
            visit()
            expect(blender).to_have_value('')
            with page.expect_response('**/api/pick_usmap_file'):
                picks.pop().fulfill(json={'ok':True,'path':'Old-session.usmap'})
            page.wait_for_function('!document.getElementById("setup-usmap-browse").disabled')
            expect(page.locator('#setup-usmap')).to_have_value('Fixture.usmap',timeout=800)
            page.locator('#settings-tab-export').click()
            default = page.locator('#settings-project-export-only')
            default.focus()
            default.press('Space')
            expect(default).to_be_checked()
            expect(page.locator('#settings-project-name')).to_have_text(project)
            expect(page.locator('#setup-save')).to_be_in_viewport(ratio=1)
            page.screenshot(path=str(report/f'settings-default-{width}.png'),animations='disabled')
            mods = page.locator('#setup-mods')
            mods.fill('D:/Fixture/Paks/Outfits')
            expect(save).to_be_enabled()
            expect(page.locator('#setup-status')).to_contain_text('Unsaved')
            save.click()
            expect(page.locator('#setup-overlay')).to_be_hidden()
            expect(menu).to_be_focused()
            assert len(saves)==1 and saves[0]['mods_folder']=='D:/Fixture/Paks/Outfits'
            assert 'usmap_path' not in saves[0], 'Saving an unrelated path must not undo a pending mapping update'
            assert not set(saves[0]) - {'mods_folder','path','aes_key','usmap_path','blender_path','image_editor'}
            assert page.evaluate("""() => {
                _modsFolderSet=true; _copyToMods=true;
                const before = atelierProject(), guarded = !_captureExportReview().copyToMods;
                _applyActiveProject('Different project');
                const isolated = _captureExportReview().copyToMods;
                _applyActiveProject(before);
                return guarded && isolated && !_captureExportReview().copyToMods;
            }""")
            # Missing optional discovery must not block the editor or clobber a manual value.
            setup['aes_prefill'] = ''
            visit()
            aes = page.locator('#setup-aes')
            manual = '0x' + '4' * 64
            aes.fill(manual)
            page.evaluate('releaseKey()')
            expect(save).to_be_enabled()
            expect(aes).to_have_value(manual)
            page.keyboard.press('Escape')
            assert len(saves)==1
            # Do not allow a previous visit's path snapshot to be saved on load failure.
            setup['error'] = 'Fixture could not read the configuration'
            visit()
            expect(page.locator('#setup-status')).to_contain_text(setup['error'])
            expect(save).to_be_disabled()
            expect(page.locator('#setup-aes')).not_to_have_value(manual)
            expect(page.locator('#setup-aes')).not_to_be_editable(timeout=700)
            page.keyboard.press('Escape')
            expect(menu).to_be_focused()
            assert len(saves)==1 and not errors, errors
            checks.append(f'Settings at {width}: keyboard tab scroll, invalid draft, Cancel and Save return, project default, late key and failed load')
        finally:
            if previous is not None:
                page.evaluate('([key, value])=>_store.set(key,value)', [key, previous])
            page.close()
