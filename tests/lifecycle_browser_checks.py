"""Lifecycle actions against the real UI; the host, network and game remain fixtures."""


def review_update(tab):
    """Open the already discovered version, not a second network check."""
    # Wait for real startup separately; a busy test host can still be serving
    # the project list when the page's load event fires.
    tab.wait_for_selector('#grid-area .folder-card, #grid-area .card')
    tab.wait_for_selector('#menu-btn[data-update]', timeout=5000)
    assert not tab.locator('#update-overlay.active').count()
    tab.locator('#menu-btn').click()
    tab.get_by_role('button', name='Review update 9.9.9', exact=True).click()
    tab.wait_for_selector('#update-overlay.active')
    assert tab.evaluate("['update-later', 'update-restart-later'].includes(document.activeElement.id)")


def review_notes(tab):
    tab.wait_for_selector('#grid-area .folder-card, #grid-area .card')
    tab.wait_for_selector('#menu-btn[data-notes]', timeout=5000)
    assert not tab.locator('#changelog-overlay.active').count()
    tab.locator('#menu-btn').click()
    tab.get_by_text('What’s new…', exact=True).click()
    tab.wait_for_selector('#changelog-overlay.active')


def check_draft_notice(context, url, checks):
    tab = context.new_page()
    held = []
    tab.route('**/api/update_check', lambda route: held.append(route))
    try:
        tab.goto(url)
        tab.wait_for_selector('#grid-area .folder-card, #grid-area .card')
        before = tab.locator('#menu-btn').bounding_box()
        tab.locator('#project-chip').click()
        tab.locator('#proj-new-btn').click()
        draft = tab.locator('#proj-name-input')
        draft.fill('Work in progress')
        held.pop().fulfill(json={'available': True, 'ready': True, 'tag': '9.9.9'})
        tab.wait_for_selector('#menu-btn[data-update]', state='attached')
        assert draft.evaluate('el => el === document.activeElement && el.value === "Work in progress"')
        assert not tab.locator('#update-overlay.active').count()
        tab.keyboard.press('Escape')
        tab.keyboard.press('Escape')
        tab.wait_for_selector('#project-overlay', state='hidden')
        assert not tab.locator('#update-overlay.active').count()
        assert tab.locator('#menu-btn').bounding_box() == before
        review_update(tab)
        tab.keyboard.press('Escape')
        tab.wait_for_selector('#update-overlay', state='hidden')
        assert tab.locator('#menu-btn').evaluate('el => document.activeElement === el')
        checks.append('A ready update preserves the active name draft, toolbar geometry and Escape return')
    finally:
        for route in held:
            route.abort()
        tab.close()


def check_first_run(context, url, report, checks):
    from playwright.sync_api import expect

    tab = context.new_page()
    tab.set_viewport_size({'width': 900, 'height': 600})
    tab.emulate_media(reduced_motion='reduce')
    held, prerequisites, writes, projects, errors = [], [], [], [], []
    tab.on('pageerror', lambda error: errors.append(str(error)))
    tab.add_init_script("""const nativeFetch = window.fetch;
      window.fetch = (url, opts) => String(url).startsWith('https://')
        ? Promise.reject(Error('Offline fixture')) : nativeFetch(url, opts);""")
    tab.route('**/api/setup_status', lambda route: route.fulfill(json={
        'configured': False, 'paks_prefill': 'D:/Fixture/MarvelRivals', 'aes_prefill': '0x' + 'b' * 64}))
    tab.route('**/api/validate_paks?*', lambda route: route.fulfill(json={'status': 'ok'}))
    tab.route('**/api/validate_usmap?*', lambda route: route.fulfill(json={'status': 'ok'}))
    tab.route('**/api/download_usmap', lambda route: held.append(route))
    tab.route('**/api/prereqs', lambda route: prerequisites.append(route))
    tab.route('**/api/catalogue/library*', lambda route: route.abort())
    tab.route('**/api/projects', lambda route: route.fulfill(json={'projects': [], 'active': ''}))
    tab.route('**/api/imported*', lambda route: route.fulfill(json=[]))

    def save(route):
        writes.append(route.request.post_data_json)
        route.fulfill(json={'ok': True} if len(writes) > 1 else {'ok': False, 'error': 'The selected mapping changed.'})

    def project(route):
        projects.append((route.request.url.split('/')[-1], route.request.post_data_json))
        route.fulfill(json={'ok': True})

    tab.route('**/api/save_paks', save)
    tab.route('**/api/project/create', project)
    tab.route('**/api/project/select', project)
    try:
        tab.goto(url)
        page = tab.locator('#setup-overlay.active')
        expect(page).to_have_attribute('data-setup-phase', 'checking')
        tab.get_by_role('button', name='Choose mapping file now').press('Enter')
        mapping = tab.locator('#setup-usmap')
        expect(mapping).to_be_focused()
        expect(page).to_have_attribute('data-setup-phase', 'input')
        mapping.fill('Local.usmap')
        expect(page).to_have_attribute('data-setup-phase', 'ready')
        held.pop().fulfill(json={'ok': True, 'path': 'Remote.usmap'})
        tab.locator('#setup-save').click()
        error = tab.locator('#setup-submit-error')
        expect(error).to_be_visible()
        expect(error).to_contain_text('The selected mapping changed.')
        expect(error).to_be_in_viewport()
        expect(page).to_have_attribute('data-setup-phase', 'failed')
        expect(mapping).to_have_value('Local.usmap')
        expect(tab.locator('#setup-save')).to_be_enabled()
        tab.wait_for_timeout(180)  # Allow the reduced-motion glyph to settle for the capture.
        tab.screenshot(path=str(report / 'lifecycle-first-run-retry.png'))
        tab.locator('#setup-save').press('Enter')
        tab.locator('#proj-new-btn').click()
        tab.locator('#proj-name-input').fill('New fixture')
        tab.locator('#proj-name-input').press('Enter')
        expect(tab.locator('#grid-area .folder-card, #grid-area .card').first).to_be_visible()
        expect(tab.locator('#project-chip-name')).to_have_text('New fixture')
        assert len(writes) == 2 and writes[0] == writes[1] and writes[0]['usmap_path'] == 'Local.usmap'
        assert writes[0]['aes_key'] == 'b' * 64
        assert projects == [('create', {'name': 'New fixture'}), ('select', {'name': 'New fixture'})]
        assert len(prerequisites) == 1 and not page.count()
        prerequisites.pop().fulfill(json={'issues': [
            {'level': 'error', 'message': 'Mapping file missing.'},
            {'level': 'error', 'message': 'Tool missing.'},
        ]})
        issue = tab.locator('#setup-issues')
        expect(issue).to_contain_text('Mapping file missing.')
        expect(issue).to_contain_text('Tool missing.')
        expect(issue).to_be_in_viewport()
        issue.get_by_role('button', name='Dismiss').click()
        expect(issue).to_be_hidden()
        assert not errors, errors
        checks.append('First-run manual mapping beats slow discovery; a visible retry preserves it and one new project reaches Library before optional checks')
    finally:
        for route in held + prerequisites:
            route.abort()
        tab.close()


def check_optional_discovery(context, url, checks):
    from unittest.mock import patch

    with patch('atelier.handlers.meshedit.blender_path_suggestion',
               side_effect=OSError('Optional installation unavailable')) as discover, \
            patch('atelier.config.paks_suggestion', return_value=''):
        result = context.request.get(url + '/api/setup_status', headers={'X-Atelier-Setup': 'launch'})
        assert result.ok and 'configured' in result.json(), result.status
        discover.assert_not_called()
    checks.append('Actual Bottle launch status does not scan optional Blender installations')


def check_task_menu(context, url, report, checks):
    import time
    from playwright.sync_api import expect

    tab = context.new_page()
    tab.set_viewport_size({'width': 900, 'height': 600})
    tab.emulate_media(reduced_motion='reduce')
    rows, errors = [], []
    tab.on('pageerror', lambda error: errors.append(str(error)))
    tab.route('**/api/catalogue/library*', lambda route: route.abort())
    tab.route('**/api/imported*', lambda route: route.fulfill(json=rows))
    try:
        tab.goto(url)
        tab.wait_for_selector('#grid-area .folder-card, #grid-area .card')
        menu = tab.locator('#ctx-menu.active')
        tab.locator('#menu-btn').press('Enter')
        expect(menu.get_by_role('button', name='Browse characters')).to_be_visible()
        for label in ('Game setup…', 'First recolour guide', 'Repatch a mod…', 'Settings…'):
            expect(menu.get_by_role('button', name=label, exact=True)).to_be_enabled()
        tab.screenshot(path=str(report / 'lifecycle-menu-empty.png'))
        menu.get_by_role('button', name='Browse characters').press('Enter')
        tab.wait_for_function("nav.path === 'Characters'")
        tab.evaluate("pushNav({path:''})")
        tab.wait_for_function("nav.path === '' && _gridStatus === 'ready'")
        now = int(time.time())
        rows.extend({'token': f'curve-{i}', 'game_rel': f'Characters/1029/1029001/Curve_{i}',
                     'name': f'Curve_{i}', 'file_type': 'curve', 'selected': True,
                     'char_name': 'Fixture hero', 'modified': now - 395 + i} for i in range(394))
        tab.evaluate('''async () => {
          window.continued = [];
          openCurveEditor = item => continued.push(item.game_rel);
          await loadSidebar();
        }''')
        tab.locator('#menu-btn').press('Enter')
        resume = menu.get_by_role('button', name='Continue editing', exact=False)
        expect(resume).to_contain_text('Curve_393')
        expect(resume).to_be_in_viewport()
        tab.screenshot(path=str(report / 'lifecycle-menu-resume.png'))
        resume.press('Enter')
        assert tab.evaluate('continued') == [rows[-1]['game_rel']]
        tab.locator('#menu-btn').press('Enter')
        rows.clear()
        tab.evaluate('loadSidebar()')
        resume.press('Enter')
        assert tab.evaluate('continued') == ['Characters/1029/1029001/Curve_393']
        assert not errors, errors
        checks.append('Menu groups setup, guide and repair, works without catalogue data and resumes only the exact current edit among 394')
    finally:
        tab.close()
