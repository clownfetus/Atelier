"""Startup never waits for the GitHub release check, and its offer still appears once answered."""


def run_startup_update_checks(context, url, report, checks):
    tab = context.new_page()
    held, errors = [], []
    tab.on('pageerror', lambda error: errors.append(str(error)))
    # Hold the release check open: the library must not wait for it.
    tab.route('**/api/update_check', lambda route: held.append(route))
    try:
        tab.goto(url)
        tab.wait_for_selector('#grid-area .folder-card, #grid-area .card')
        assert held, 'the release check was never requested'
        assert tab.locator('#update-overlay.active').count() == 0
        held[0].fulfill(json={'available': True, 'tag': '9.9.9', 'manual': True})
        tab.wait_for_selector('#update-overlay.active')
        assert '9.9.9' in tab.locator('#update-tag').inner_text()
        assert tab.evaluate("getComputedStyle(document.getElementById('update-overlay')).zIndex") == '250'
        tab.screenshot(path=str(report / 'startup-update-offer.png'))
        tab.locator('#update-later').click()
        tab.wait_for_function("!document.getElementById('update-overlay').classList.contains('active')")
        assert not errors, errors
        checks.append('Startup shows the library while the release check is pending; the update offer appears once it answers')
    finally:
        tab.close()

    picker = context.new_page()
    picker.route('**/api/projects', lambda route: route.fulfill(json={'active': '', 'projects': []}))
    picker.route('**/api/update_check', lambda route: route.fulfill(json={
        'available': True, 'tag': '9.9.9', 'manual': True}))
    try:
        picker.goto(url)
        picker.wait_for_selector('#project-overlay.active')
        picker.wait_for_selector('#update-overlay.active')
        picker.locator('#update-later').click()
        assert picker.locator('#project-overlay.active').count() == 1
        checks.append('Update offer appears above an empty project picker without requiring project creation')
    finally:
        picker.close()


def run_mod_repair_checks(context, url, report, checks):
    page = context.new_page()
    held, saves = [], []
    page.route('**/api/mod_repair/installed', lambda route: held.append(route))
    row = {
        'status': 'repairable', 'name': 'Older outfit.utoc',
        'fixed': 1, 'token': 'scan-1', 'suggested_name': 'Older outfit-repaired.zip',
    }

    def save(route):
        saves.append(route.request.post_data_json)
        route.fulfill(json={'ok': True, 'status': 'repaired', 'name': row['suggested_name']})

    page.route('**/api/mod_repair/save', save)
    page.route('**/api/mod_repair/scan', lambda route: route.fulfill(json={
        'ok': True, 'status': 'review', 'name': 'Uncertain.zip', 'reason': 'Needs a closer look.',
    }))
    page.route('**/api/pick_mod_file', lambda route: route.fulfill(json={
        'ok': True, 'path': 'Uncertain.zip', 'locked': False,
    }))
    try:
        page.goto(url)
        page.wait_for_selector('#grid-area .folder-card, #grid-area .card')
        page.wait_for_function("Boolean(window.AtelierModRepair)", timeout=5000)
        assert len(held) == 1, held
        assert held[0].request.method == 'GET'
        assert page.locator('#mod-repair-notice').count() == 0
        held[0].fulfill(json={'ok': True, 'repairs': [
            row, {'status': 'review', 'name': 'Uncertain.zip'},
        ]})
        notice = page.locator('#mod-repair-notice')
        notice.wait_for()
        assert '1 mod needs repair' in notice.inner_text()
        notice.get_by_role('button', name='Review mods').click()
        panel = page.locator('#repatch-overlay')
        assert 'Older outfit.utoc' in panel.inner_text()
        assert 'Uncertain.zip' not in panel.inner_text()
        panel.get_by_role('button', name='Save repaired copy').click()
        panel.get_by_text('Saved Older outfit-repaired.zip', exact=True).wait_for()
        assert [r['token'] for r in saves] == ['scan-1']
        page.screenshot(path=str(report / 'installed-mod-repair.png'))
        panel.locator('#repatch-pick').click()
        panel.get_by_role('button', name='Check for repairable issues').click()
        panel.get_by_text('Needs review', exact=True).wait_for()
        assert panel.get_by_role('button', name='Save repaired copy').count() == 0
        checks.append('The startup scan runs in the background and offers only confirmed repairs')
        checks.append('Repatch shows uncertain material checks without offering repair')

        old = 'Characters/1000/1000001/Textures/T_1000001_Head_D'
        owner = 'Characters/1000/1000001/Materials/Lobby/MI_1000001_Head'
        link = {'material': owner, 'slot': 'BaseColor', 'before': 'Characters/Common/Textures/T_Shared',
                'after': old}

        def repatch(route):
            if route.request.post_data_json.get('folder_repair'):
                payload = route.request.post_data_json
                if payload.get("folder_action") == "check":
                    assert payload == {'folder_repair': True, 'folder_action': 'check', 'background': True}
                    route.fulfill(json={'ok': True, 'checked': 4, 'fixable': 2, 'copyable': 3,
                                        'atelier_version': '1.2.21', 'mapping_version': '4190311',
                                        'folder_token': 'review-fixture',
                                        'packages': [{'name': 'Outfit.utoc', 'id': 'one', 'ready': True, 'link_count': 1},
                                                     {'name': 'Cape.utoc', 'id': 'two', 'ready': True},
                                                     {'name': 'Hat.7z', 'id': 'three', 'copy_only': 'Extract first.'},
                                                     {'name': 'Gloves.utoc', 'issues': ['No confirmed current texture.']}]})
                elif payload["folder_action"] == "copy":
                    assert payload == {'folder_repair': True, 'folder_action': 'copy',
                                       'folder_token': 'review-fixture', 'package_ids': ['one'], 'background': True}
                    route.fulfill(json={'ok': True, 'batch': {'checked': 4, 'saved': 1, 'review': 1, 'not_selected': 2},
                                        'report': 'Texture repairs.json',
                                        'packages': [{'name': 'Outfit.utoc', 'files': ['Repaired/Outfit.utoc']},
                                                     {'name': 'Cape.utoc', 'skipped': 'Not selected'},
                                                     {'name': 'Hat.7z', 'skipped': 'Not selected'},
                                                     {'name': 'Gloves.utoc', 'issues': ['No confirmed current texture.']}]})
                else:
                    assert payload == {'folder_repair': True, 'folder_action': 'fix',
                                       'folder_token': 'review-fixture', 'package_ids': ['one'], 'background': True}
                    route.fulfill(json={'ok': True, 'fixed': 1,
                                        'packages': [{'name': 'Outfit.utoc', 'fixed': True, 'backup': 'backup.zip'}]})
                return
            options = route.request.post_data_json['cooked_repair']
            assert options['relink_textures']
            if 'extra_links' not in options:
                route.fulfill(json={'ok': False, 'error': 'No applicable changes were found.',
                                    'manifest': {'unlinked_textures': [old]}})
                return
            assert options['extra_links'] == [{'texture': old, 'material': owner, 'slot': 'BaseColor'}]
            route.fulfill(json={'ok': True, 'mod': 'Outfit', 'manifest': {'texture_links': [link]}})

        page.route('**/api/repatch', repatch)
        page.set_viewport_size({'width': 1024, 'height': 768})
        page.emulate_media(color_scheme='dark', reduced_motion='reduce')
        panel.locator('#repatch-run').click()
        panel.get_by_role('button', name='Link a missing texture…').click()
        panel.get_by_label('Current material path').fill(owner)
        panel.get_by_label('Texture slot', exact=True).fill('BaseColor')
        body = panel.locator('.repatch-body')
        assert body.evaluate('node => node.scrollWidth <= node.clientWidth')
        panel.locator('#repatch-extra-links').evaluate('node => node.scrollIntoView({block:"center"})')
        page.screenshot(path=str(report / 'repatch-manual-link.png'), animations='disabled')
        panel.locator('#repatch-run').click()
        panel.get_by_text('Review restored texture links').click()
        panel.get_by_text(owner, exact=False).last.scroll_into_view_if_needed()
        result = panel.locator('#repatch-result')
        assert '1 texture link restored' in result.inner_text()
        assert old in result.inner_text() and owner in result.inner_text()
        assert body.evaluate('node => node.scrollWidth <= node.clientWidth')
        page.emulate_media(color_scheme='light', reduced_motion='no-preference')
        body.evaluate('node => node.scrollTop = node.scrollHeight')
        page.screenshot(path=str(report / 'repatch-restored-links.png'), animations='disabled')
        page.evaluate('openRepatcher()')
        page.screenshot(path=str(report / 'repatch-folder-start.png'), animations='disabled')
        fix = panel.locator('#repatch-fix-folder')
        replace = panel.get_by_role('checkbox', name='Replace original mods after fixing')
        assert fix.is_disabled() and not replace.is_checked() and fix.inner_text() == 'Save copies'
        panel.get_by_role('button', name='Check folder').click()
        search = result.get_by_role('searchbox', name='Search mods by filename')
        filters = result.get_by_role('combobox', name='Filter repair results')
        select = result.get_by_role('checkbox', name='Select all')
        select.wait_for()
        assert 'Gloves.utoc' in result.inner_text()
        assert '4 checked · 2 ready to fix' in result.inner_text()
        assert '3 of 3 selected' in result.inner_text()
        assert body.evaluate('node => node.scrollWidth <= node.clientWidth')
        body.evaluate('node => node.scrollTop = 0')
        page.screenshot(path=str(report / 'repatch-folder.png'), animations='disabled')
        select.uncheck()
        assert fix.is_disabled()
        search.fill('oUTfit')
        result.get_by_role('checkbox', name='Select all shown').check()
        filters.select_option('Needs review')
        assert 'No mods match' in result.inner_text() and '1 selected outside this filter' in result.inner_text()
        search.clear()
        assert 'Gloves.utoc' in result.inner_text() and 'Outfit.utoc' not in result.inner_text()
        assert select.is_disabled()
        filters.select_option('All')
        assert select.evaluate('node => node.indeterminate')
        page.evaluate("""Object.defineProperty(navigator, 'clipboard', {configurable: true,
                      value: {writeText: async text => window.repairText = text}})""")
        result.get_by_role('button', name='Copy repair diagnostics').click()
        assert '4190311' in page.evaluate('window.repairText') and 'Gloves.utoc' in page.evaluate('window.repairText')
        fix.click()
        result.get_by_role('link', name='Show report and copies').wait_for()
        assert '1 copy saved' in result.inner_text() and fix.is_disabled()
        filters.select_option('Skipped')
        assert 'Cape.utoc' in result.inner_text() and 'Outfit.utoc' not in result.inner_text()
        panel.get_by_role('button', name='Check folder').click()
        result.get_by_role('checkbox', name='Cape.utoc').uncheck()
        replace.check()
        assert result.get_by_role('checkbox', name='Hat.7z').is_disabled()
        assert '1 of 2 selected' in result.inner_text()
        replace.uncheck()
        assert result.get_by_role('checkbox', name='Hat.7z').is_checked()
        replace.check()
        assert fix.inner_text() == 'Replace originals'
        assert body.evaluate('node => node.scrollWidth <= node.clientWidth')
        page.screenshot(path=str(report / 'repatch-replace-originals.png'), animations='disabled')
        fix.click()
        result.get_by_text('1 mod replaced').wait_for()
        result.get_by_role('link', name='Show backup for Outfit.utoc').wait_for()
        assert fix.is_disabled() and not replace.is_checked()
        checks.append('Folder repair selects only checked mods across filters, copies diagnostics and links backups')
        page.keyboard.press('Escape')
        panel.wait_for(state='hidden')
        checks.append('Repatch accepts an exact missing texture slot and shows both verified paths in a narrow window')
    finally:
        page.close()
