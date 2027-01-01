# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Startup never waits for the release check or interrupts the current task."""
from lifecycle_browser_checks import (check_draft_notice, check_first_run, check_optional_discovery,
                                      check_task_menu, review_update)


def run_startup_update_checks(context, url, report, checks):
    check_optional_discovery(context, url, checks)
    check_first_run(context, url, report, checks)
    check_draft_notice(context, url, checks)
    check_task_menu(context, url, report, checks)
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
        tab.locator('#menu-btn').focus()
        held[0].fulfill(json={'available': True, 'tag': '9.9.9', 'manual': True})
        tab.wait_for_selector('#menu-btn[data-update]', timeout=5000)
        assert tab.locator('#menu-btn').evaluate("el => el === document.activeElement")
        review_update(tab)
        assert '9.9.9' in tab.locator('#update-tag').inner_text()
        assert tab.evaluate("getComputedStyle(document.getElementById('update-overlay')).zIndex") == '250'
        tab.screenshot(path=str(report / 'startup-update-offer.png'))
        tab.locator('#update-later').click()
        tab.wait_for_function("!document.getElementById('update-overlay').classList.contains('active')")
        assert not errors, errors
        checks.append('A slow update check leaves the Library usable and preserves focus after the user moves to Menu')
    finally:
        tab.close()

    picker = context.new_page()
    picker.route('**/api/projects', lambda route: route.fulfill(json={'active': '', 'projects': []}))
    picker.route('**/api/update_check', lambda route: route.fulfill(json={
        'available': True, 'tag': '9.9.9', 'manual': True}))
    try:
        picker.goto(url)
        picker.wait_for_selector('#project-overlay.active')
        picker.wait_for_selector('#menu-btn[data-update]', state='attached')
        assert not picker.locator('#update-overlay.active').count()
        assert picker.locator('#project-overlay.active').count() == 1
        checks.append('A pending update leaves the first project picker in charge')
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
        assert '1 texture link' in result.locator('label').filter(has_text='Outfit.utoc').inner_text()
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
        assert fix.inner_text() == 'Back up and replace 1 mod'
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
        _check_live_repatch(page, report, checks)
    finally:
        page.close()


def _check_live_repatch(page, report, checks):
    """Drive the real job pollers, with only the server snapshots and chosen folder controlled."""
    from playwright.sync_api import expect

    folder = 'D:/Workshop/Outfits'
    posts, actions, polls, errors = [], [], [], []
    page.on('pageerror', lambda error: errors.append(str(error)))
    job = dict(id='folder-check', kind='repatch', label='Check mods folder',
               project=page.evaluate('atelierProject()'), state='running', can_cancel=True,
               current=2, total=4, stage='Checking Gloves.utoc…',
               skip_mod={'name': 'Gloves.utoc', 'token': 'gloves', 'pending': False})

    def submit(route):
        payload = route.request.post_data_json
        posts.append(payload)
        if payload.get('folder_action') == 'fix':
            route.fulfill(json={'ok': True, 'fixed': 1, 'packages': [
                {'name': 'Outfit.utoc', 'fixed': True, 'backup': 'backup.zip'}]})
        else:
            route.fulfill(json={'ok': True, 'job_id': job['id'], 'job': job})

    def poll(route):
        polls.append(route.request.url.rsplit('/', 1)[-1])
        route.fulfill(json={'job': job})

    def control(route):
        _, job_id, action = route.request.url.rsplit('/', 2)
        actions.append((job_id, action, route.request.post_data_json))
        if action == 'skip_mod':
            job.update(current=3, stage='Checking Boots.utoc…')
            job.pop('skip_mod')
        else:
            job.update(state='cancelling', stage='Stopping…')
        route.fulfill(json={'ok': True, 'job': job})

    page.route('**/api/pick_mod_file', lambda route: route.fulfill(json={'ok': True, 'path': folder}))
    page.route('**/api/repatch', submit)
    page.route('**/api/jobs', lambda route: route.fulfill(json={'jobs': [job] if posts else []}))
    page.route('**/api/jobs/*', poll)
    page.route('**/api/jobs/*/skip_mod', control)
    page.route('**/api/jobs/*/cancel', control)
    activity = page.locator('#job-activity')
    row = page.locator('#job-overlay .job-row')
    panel = page.locator('#repatch-overlay')
    result = panel.locator('#repatch-result')
    check = panel.locator('#repatch-batch')
    fix = panel.locator('#repatch-fix-folder')

    def open_menu():
        page.locator('#menu-btn').click()
        page.get_by_text('Repatch a mod…', exact=True).click()

    def progress():
        expect(page.locator('#job-overlay')).to_be_hidden()
        expect(result).to_be_visible()
        expect(result).to_contain_text(f"Mod {job['current']} of 4 · {job['stage']}")
        # The current package is still in progress.
        bar = result.get_by_role('progressbar')
        expect(bar).to_be_visible()
        assert bar.evaluate('el => [el.value, el.max]') == [job['current'] - 1, 4]
        assert check.is_disabled() and fix.is_disabled() and panel.locator('#repatch-pick-folder').is_disabled()

    page.set_viewport_size({'width': 1024, 'height': 768})
    page.emulate_media(reduced_motion='reduce')
    open_menu()
    panel.locator('#repatch-pick-folder').click()
    expect(panel.locator('#repatch-file')).to_have_text(folder)
    chrome = panel.locator('.repatch-head')
    before = [node.bounding_box()['y'] for node in (chrome, check, fix)]
    check.click()
    progress()
    scanning = [node.bounding_box()['y'] for node in (chrome, check, fix)]
    assert all(abs(x - y) <= 1 for x, y in zip(before, scanning)), (before, scanning)
    panel.locator('#repatch-close').click()
    open_menu()
    progress()
    panel.locator('#repatch-close').click()
    activity.click()
    row.get_by_role('button', name='Skip this mod').click()
    expect(row.locator('.job-count')).to_have_text('2 of 4 processed')
    assert activity.locator('.activity-ring').evaluate("el=>el.style.getPropertyValue('--job-progress')") == '50%'
    expect(panel).to_be_hidden()
    assert actions == [('folder-check', 'skip_mod', {'token': 'gloves'})]
    page.screenshot(path=str(report / 'repatch-activity.png'), animations='disabled')
    row.locator('.job-stage').click()
    progress()
    job.update(stage='Scanning material imports (32/64).')
    progress()
    page.keyboard.press('Escape')
    expect(row.get_by_role('button', name='Open Repatch')).to_be_focused()
    job.update(current=4, stage='Checking Outfit.utoc…')
    expect(row.locator('.job-count')).to_have_text('3 of 4 processed')
    assert activity.locator('.activity-ring').evaluate("el=>el.style.getPropertyValue('--job-progress')") == '75%'
    page.emulate_media(reduced_motion='no-preference')
    page.evaluate("""() => {
        const original = AtelierNorthContinuity.destination;
        window.repatchHandoffs = [];
        window.AtelierNorthContinuity = {...AtelierNorthContinuity, destination(node, focus) {
            original(node, focus);
            const animation = node.getAnimations().find(a => a.id === 'atelier-destination');
            if (animation && node.classList.contains('repatch-bookmark')) {
                repatchHandoffs.push([node.textContent, focus.textContent]);
                animation.pause();
            }
        }};
    }""")
    row.get_by_role('button', name='Open Repatch').press('Enter')
    progress()
    assert page.evaluate('repatchHandoffs') == [['Check mods folder', 'Back to Activity']]
    expect(panel.get_by_role('button', name='Back to Activity')).to_be_focused()
    job.update(stage='Verifying Outfit.utoc…')
    progress()
    assert page.evaluate('repatchHandoffs.length') == 1
    page.emulate_media(reduced_motion='reduce')
    page.wait_for_function("""!document.querySelector('.repatch-bookmark').getAnimations()
      .some(a => a.id === 'atelier-destination')""")
    page.screenshot(path=str(report / 'repatch-resumed.png'), animations='disabled')
    panel.locator('#repatch-close').click()
    job.update(state='succeeded', stage='Finished', can_cancel=False, result={
        'ok': True, 'checked': 4, 'fixable': 1, 'folder_token': 'outfit-review',
        'packages': [{'name': 'Cape.utoc', 'issues': []},
                     {'name': 'Gloves.utoc', 'skipped': 'Skipped by request', 'issues': []},
                     {'name': 'Boots.utoc', 'issues': []},
                     {'name': 'Outfit.utoc', 'id': 'outfit', 'ready': True, 'link_count': 2, 'issues': []}]})
    expect(result).to_contain_text('4 checked · 1 ready to fix')
    expect(panel).to_be_hidden()
    open_menu()
    expect(panel.locator('#repatch-file')).to_have_text(folder)
    expect(result.locator('label').filter(has_text='Outfit.utoc')).to_contain_text('2 texture links')
    ready = [node.bounding_box()['y'] for node in (chrome, check, fix)]
    assert all(abs(x - y) <= 1 for x, y in zip(before, ready)), (before, ready)
    assert panel.locator('.repatch-body').evaluate('el => el.scrollHeight >= el.clientHeight && el.getBoundingClientRect().bottom <= innerHeight')
    filters = result.get_by_role('combobox', name='Filter repair results')
    filters.select_option('Unchanged')
    unchanged = result.locator('.repatch-mod-list > div > span')
    expect(unchanged).to_have_text(['Cape.utocUnchanged', 'Boots.utocUnchanged'])
    expect(result).to_contain_text('1 selected outside this filter')
    filters.select_option('All')
    expect(fix).to_have_text('Save copies')
    panel.locator('#repatch-replace-folder').check()
    expect(fix).to_have_text('Back up and replace 1 mod')
    expect(fix).to_be_enabled()
    fix.click()
    result.get_by_text('1 mod replaced').wait_for()
    request = {'path': folder, 'background': True, 'folder_repair': True}
    assert posts == [dict(request, folder_action='check'),
                     dict(request, folder_action='fix', folder_token='outfit-review', package_ids=['outfit'])], posts
    checks.append('Menu and Activity restore live progress. Skip stays separate and Fix uses the chosen folder')

    # After a reload, Activity can still follow a running job without the original form.
    job.update(id='other-check', state='running', current=2, stage='Checking Mask.utoc…', can_cancel=True, result=None)
    page.route('**/api/mod_repair/installed', lambda route: route.fulfill(json={'ok': True, 'repairs': []}))
    page.reload()
    page.wait_for_selector('#grid-area .folder-card, #grid-area .card')
    activity.click()
    row.locator('.job-stage').click()
    progress()
    panel.locator('#repatch-close').click()
    activity.click()
    row.get_by_role('button', name='Cancel', exact=True).click()
    expect(row.locator('.job-stage')).to_have_text('Stopping…')
    expect(panel).to_be_hidden()
    row.get_by_role('button', name='Open Repatch').click()
    job.update(state='cancelled', can_cancel=False, result={
        'ok': False, 'cancelled': True, 'error': 'Operation cancelled.'})
    expect(result).to_have_text('Operation cancelled. Check Activity before starting again.')
    assert check.is_enabled() and fix.is_disabled()
    assert len(posts) == 2 and actions[1:] == [('other-check', 'cancel', {})]
    assert set(polls) == {'folder-check', 'other-check'}, polls
    assert not errors, errors
    checks.append('A reloaded page follows the existing Repatch job and Cancel leaves the Activity row open')

    # Activity knows the job ID after a reload, but not which folder the user picked.
    # Never offer to save these results against the configured mods folder.
    panel.locator('#repatch-close').click()
    job.update(id='external-check', state='running', current=2, can_cancel=True,
               stage='Checking Mask.utoc…', result=None)
    activity.click()
    expect(row.locator('.job-stage')).to_have_text(job['stage'])
    row.get_by_role('button', name='Open Repatch').click()
    progress()
    job.update(state='succeeded', can_cancel=False, result={
        'ok': True, 'checked': 1, 'fixable': 1, 'copyable': 1, 'folder_token': 'unknown-folder',
        'packages': [{'name': 'Mask.utoc', 'id': 'mask', 'ready': True, 'link_count': 1, 'issues': []}]})
    expect(result).to_contain_text('Check the original folder again')
    expect(result).to_contain_text('1 texture link')
    expect(result.get_by_role('checkbox')).to_have_count(0)
    expect(fix).to_be_disabled()
    panel.locator('#repatch-replace-folder').check()
    expect(fix).to_be_disabled()
    assert len(posts) == 2 and not errors, (posts, errors)
    checks.append('A reconnected review cannot save copies or replace originals in an unknown folder')

    panel.locator('#repatch-close').click()
    job.update(id='single', label='Repatch mod', state='running', current=3, total=5,
               stage='Rebuilding MI_Jacket.uasset', can_cancel=True, result=None)
    activity.click()
    expect(row.locator('.job-stage')).to_have_text(job['stage'])
    row.get_by_role('button', name='Open Repatch').click()
    expect(result).to_contain_text('Asset 3 of 5')
    panel.locator('#repatch-close').click()
    open_menu()
    expect(result.get_by_role('progressbar', name='Assets processed')).to_be_visible()
    job.update(state='succeeded', can_cancel=False, result={'ok': True, 'mod': 'Jacket', 'manifest': {'materials': 1}})
    expect(result).to_contain_text('Repatched Jacket')
    panel.locator('#repatch-close').click()
    job.update(id='copies', label='Repair moved textures in mods folder', state='running', current=2,
               total=4, stage='Checking Cape.utoc…', can_cancel=True, result=None)
    activity.click()
    expect(row.locator('.job-stage')).to_have_text(job['stage'])
    row.get_by_role('button', name='Open Repatch').click()
    progress()
    job.update(state='succeeded', can_cancel=False, result={
        'ok': True, 'batch': {'checked': 4, 'saved': 2, 'review': 1}, 'report': 'report.json'})
    expect(result).to_contain_text('2 copies saved')
    expect(result.get_by_role('link', name='Show report and copies')).to_be_visible()
    assert result.get_attribute('data-state') == 'warning'
    assert len(posts) == 2 and not errors, (posts, errors)
    checks.append('Single repatches and separate-copy jobs reconnect to the right progress and results')
