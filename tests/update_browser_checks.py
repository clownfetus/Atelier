# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Exercise the actual update UI using explicit network/process fixtures."""
from lifecycle_browser_checks import review_update


def expect_startup_update(tab, *, ready=False):
    tab.wait_for_selector('#grid-area .folder-card, #grid-area .card')
    tab.wait_for_selector('#update-overlay.active', timeout=5000)
    assert tab.locator('#menu-btn').get_attribute('data-update') == '9.9.9'
    assert tab.locator('#update-tag').text_content() == '9.9.9'
    later = '#update-restart-later' if ready else '#update-later'
    assert tab.locator(later).evaluate('el => document.activeElement === el')


def run_manual_update_checks(context, url, checks):
    tab = context.new_page()
    held, downloads = [], []
    next_result = {'available': True, 'tag': '9.9.9'}

    def serve(route):
        route.fulfill(json=next_result)

    def menu_check():
        tab.get_by_role('button', name='Menu', exact=True).click()
        tab.get_by_role('button', name='Check for Atelier updates', exact=True).click(timeout=3000)

    tab.route('**/api/update_check', serve)
    tab.route('**/api/update_download', lambda route: (downloads.append(True), route.fulfill(json={'ok': True})))
    try:
        tab.goto(url)
        expect_startup_update(tab)
        tab.locator('#update-later').click()
        tab.wait_for_selector('#update-overlay', state='hidden')
        review_update(tab)
        tab.keyboard.press('Escape')
        tab.wait_for_selector('#update-overlay', state='hidden')
        tab.reload()
        expect_startup_update(tab)
        assert tab.locator('#update-tag').inner_text() == '9.9.9'
        tab.locator('#update-later').click()
        tab.wait_for_selector('#update-overlay', state='hidden')

        tab.unroute('**/api/update_check', serve)
        tab.route('**/api/update_check', lambda route: held.append(route))
        with tab.expect_request('**/api/update_check'):
            menu_check()
        menu_check()
        assert len(held) == 1
        held.pop().fulfill(json=next_result)
        tab.wait_for_selector('#update-overlay.active')
        assert not tab.get_by_role('button', name='Atelier update available', exact=True).count()
        assert not downloads
        tab.locator('#update-later').click()
        assert tab.locator('#menu-btn').evaluate('el => document.activeElement === el')
        checks.append('Later keeps the offer in Menu and the next launch offers it again without downloading')

        tab.unroute('**/api/update_check')
        tab.route('**/api/update_check', serve)
        next_result = {'available': False}
        menu_check()
        tab.get_by_text('Atelier is up to date.', exact=True).wait_for()
        assert not tab.locator('#update-overlay').is_visible()
        next_result = {'available': False, 'check_failed': True}
        menu_check()
        tab.get_by_text('Could not check for Atelier updates. Try again.', exact=True).wait_for()
        assert not tab.locator('#update-overlay').is_visible()
        checks.append('A manual update check distinguishes up-to-date from an unavailable check')
    finally:
        for route in held:
            route.abort()
        tab.close()


def run_update_browser_checks(context, url, report, checks):
    run_manual_update_checks(context, url, checks)
    tab = context.new_page()
    downloads, restarts = [], []
    tab.route('**/api/update_check', lambda route: route.fulfill(json={'available': True, 'tag': '9.9.9', 'patch': True}))
    tab.route('**/api/update_download', lambda route: (downloads.append(True), route.fulfill(json={'ok': True})))
    tab.route('**/api/update_status', lambda route: route.fulfill(json={'state': 'ready'}))
    tab.route('**/api/update_progress', lambda route: route.fulfill(json={'pct': 100, 'bytes': 1024, 'total': 1024}))
    tab.route('**/api/update_apply', lambda route: (restarts.append(True), route.fulfill(json={'ok': False, 'error': 'The update could not restart. Try again.'})))
    try:
        tab.goto(url)
        expect_startup_update(tab)
        tab.locator('#update-now').click()
        tab.wait_for_selector('#update-ready', state='visible')
        assert downloads == [True] and not restarts, 'Downloading must not restart the application.'
        tab.screenshot(path=str(report / 'update-ready.png'))
        tab.locator('#update-restart-later').click()
        tab.wait_for_function("!document.getElementById('update-overlay').classList.contains('active')")
        checks.append('Downloaded update waits for explicit restart; Restart Later keeps the workspace open')
        review_update(tab)
        tab.locator('#update-restart').click()
        tab.wait_for_selector('#update-error', state='visible')
        assert restarts == [True]
        assert tab.locator('#update-error-message').inner_text() == 'The update could not restart. Try again.'
        assert not tab.locator('#update-restart').is_disabled()
        tab.locator('#update-error-ok').click()
        checks.append('A failed restart displays its error and returns control to the workspace')
    finally:
        tab.close()

    saved = context.new_page()
    # WebView2 can finish startup while its host window is still hidden.
    saved.add_init_script("Object.defineProperty(document, 'hidden', {configurable:true, value:true})")
    saved.route('**/api/update_check', lambda route: route.fulfill(json={'available': True, 'tag': '9.9.9', 'ready': True}))
    saved.route('**/api/update_download', lambda route: (_ for _ in ()).throw(AssertionError('A ready update must not download again.')))
    try:
        with saved.expect_request('**/api/update_ready'):
            saved.goto(url)
        saved.wait_for_selector('#menu-btn[data-update]', state='attached')
        assert not saved.locator('#update-overlay.active').count()
        saved.evaluate("""() => {
            delete document.hidden;
            document.dispatchEvent(new Event('visibilitychange'));
        }""")
        expect_startup_update(saved, ready=True)
        saved.wait_for_selector('#update-ready', state='visible')
        saved.locator('#update-restart-later').click()
        checks.append('A hidden launch offers the verified download when shown without downloading again')
    finally:
        saved.close()

    failed = context.new_page()
    failed.route('**/api/update_check', lambda route: route.fulfill(json={'available': True, 'tag': '9.9.9'}))
    failed.route('**/api/update_download', lambda route: route.fulfill(json={'ok': False, 'error': 'Could not verify this download.'}))
    try:
        failed.goto(url)
        expect_startup_update(failed)
        failed.locator('#update-now').click()
        failed.wait_for_selector('#update-error', state='visible')
        assert failed.locator('#update-error-message').inner_text() == 'Could not verify this download.'
        failed.locator('#update-error-ok').click()
        checks.append('Rejected downloads show a recoverable error without starting an update')
    finally:
        failed.close()

    slow = context.new_page()
    status_requests, progress_requests = [], []

    def update_status(route):
        status_requests.append(route.request)
        if len(status_requests) == 1:
            route.fulfill(json={'state': 'ready'})
        else:
            route.abort()

    slow.route('**/api/update_check', lambda route: route.fulfill(json={'available': True, 'tag': '9.9.9'}))
    slow.route('**/api/update_download', lambda route: route.fulfill(json={'ok': True}))
    slow.route('**/api/update_status', update_status)
    slow.route('**/api/update_progress', lambda route: progress_requests.append(route))
    try:
        slow.goto(url)
        expect_startup_update(slow)
        slow.clock.install()
        with slow.expect_response('**/api/update_status'):
            slow.locator('#update-now').click()
        # A verified state has arrived, but the associated progress reply is held.
        # Crossing several polling intervals must leave that first request in charge.
        slow.clock.run_for(900)
        assert len(status_requests) == 1, 'The updater started overlapping status requests.'
        assert slow.locator('#update-downloading').is_visible()
        assert len(progress_requests) == 1
        progress_requests.pop().fulfill(json={'pct': 100, 'bytes': 1024, 'total': 1024})
        slow.wait_for_selector('#update-ready', state='visible')
        assert not slow.locator('#update-error').is_visible()
        checks.append('A delayed progress reply cannot overlap another download status poll or overwrite its outcome')
    finally:
        for pending in progress_requests:
            pending.abort()
        slow.close()
