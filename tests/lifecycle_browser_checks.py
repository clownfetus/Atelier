"""Lifecycle actions against the real UI; the host, network and game remain fixtures."""


def review_update(tab):
    """Open the already discovered version, not a second network check."""
    tab.wait_for_selector('#menu-btn[data-update]', timeout=5000)
    assert not tab.locator('#update-overlay.active').count()
    tab.locator('#menu-btn').click()
    tab.get_by_role('button', name='Review update 9.9.9', exact=True).click()
    tab.wait_for_selector('#update-overlay.active')
    assert tab.evaluate("['update-later', 'update-restart-later'].includes(document.activeElement.id)")


def review_notes(tab):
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
