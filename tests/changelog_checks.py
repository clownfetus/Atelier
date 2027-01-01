# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Automatic and on-demand upgrade notes with real config persistence."""
from pathlib import Path
from playwright.sync_api import expect
from atelier import config as C
from lifecycle_browser_checks import review_notes, review_update


def run_changelog_checks(context, url, report, checks):
    original = C._load_config()
    current = Path(C.VERSION_FILE).read_text(encoding='utf-8').strip()
    tab = context.new_page()
    errors = []
    tab.on('pageerror', lambda error: errors.append(str(error)))

    def upgraded(previous='0.4.0'):
        C._save_config(paks='fixture/Paks', changelog_version=previous)

    def expect_upgrade_notes():
        tab.wait_for_selector('#changelog-overlay.active', timeout=5000)
        expect(tab.locator('#changelog-done')).to_be_focused()
        assert not tab.locator('#update-overlay.active').count()

    def dismiss(action):
        with tab.expect_response('**/api/changelog/acknowledge') as response:
            action()
        assert response.value.ok
        tab.wait_for_function("!document.getElementById('changelog-overlay').classList.contains('active')")

    try:
        upgraded()
        held = []
        tab.route('**/api/changelog', lambda route: held.append(route))
        tab.goto(url)
        tab.wait_for_selector('#grid-area .folder-card, #grid-area .card')
        assert held, 'Local release notes were not requested'
        assert tab.locator('#changelog-overlay.active').count() == 0
        with tab.expect_response('**/api/changelog') as loaded:
            held[0].continue_()
        installed = loaded.value.json()['releases'][0]
        expect_upgrade_notes()
        tab.unroute('**/api/changelog')
        assert tab.locator('#changelog-version').inner_text() == 'Atelier ' + current
        body = tab.locator('#changelog-body')
        overview = tab.locator('#changelog-highlights')
        details = tab.locator('#changelog-details > summary')
        link = tab.locator('.changelog-link')
        done = tab.locator('#changelog-done')
        expect(overview).to_be_visible()
        expect(details).to_be_visible()
        expect(link).to_have_attribute('href', 'https://github.com/clownfetus/Atelier/blob/main/CHANGELOG.md')
        assert tab.locator('.changelog-release:visible').count() == 0
        # The installer checks the bundled version even before disclosure.
        tab.wait_for_selector('#changelog-highlights li, .changelog-release h3')
        assert tab.locator('.changelog-release h3').first.text_content() == current
        assert 1 <= overview.locator('li').count() <= 3
        assert current not in body.inner_text()
        if installed['date']:
            assert installed['date'] not in body.inner_text()
        if current == '1.2.23':
            assert overview.locator('h3').all_text_contents() == [
                'Audio & Voice Studio', 'Repatch', 'Artwork and controls']
            expect(overview).to_contain_text('Find a recording without opening every SoundBank.')
            expect(overview).to_contain_text('Repair older mods without losing their colours.')
            expect(overview).not_to_contain_text('the first 150 clips')
        assert len(overview.inner_text()) <= 600
        assert tab.locator('#changelog-done').evaluate('el => el === document.activeElement')
        tab.keyboard.press('Tab')
        assert tab.locator('#changelog-close').evaluate('el => el === document.activeElement')
        tab.keyboard.press('Shift+Tab')
        assert tab.locator('#changelog-done').evaluate('el => el === document.activeElement')
        tab.locator('#menu-btn').evaluate('el => el.focus()')
        assert tab.locator('#changelog-done').evaluate('el => el === document.activeElement')
        checks.append('Local notes do not delay the Library; the first page shows a short workflow list, one version and no repeated date')

        for theme in ('light', 'dark'):
            tab.locator('#settings-theme').select_option(theme, force=True)
            for width, height in ((1400, 900), (1024, 768), (540, 600)):
                tab.set_viewport_size({'width': width, 'height': height})
                # The unfold can still clip the button after the dialog becomes visible.
                tab.wait_for_function("""() => {
                    const button = document.getElementById('changelog-done');
                    const {x, y, width, height} = button.getBoundingClientRect();
                    return width > 0 && height > 0 &&
                        button.contains(document.elementFromPoint(x + width / 2, y + height / 2));
                }""")
                assert tab.locator('.changelog-modal').evaluate('el => {const r=el.getBoundingClientRect(); return r.top>=0 && r.bottom<=innerHeight && r.left>=0 && r.right<=innerWidth;}')
                for target in (link, done, details):
                    expect(target).to_be_in_viewport(ratio=1)
                assert body.evaluate('el => el.scrollWidth <= el.clientWidth')
                if current == '1.2.23':
                    assert body.evaluate('el => el.scrollHeight <= el.clientHeight')
                tab.screenshot(path=str(report / f'changelog-{theme}-{width}x{height}.png'))
        checks.append('Workflow highlights, full changelog and dismissal fit both themes at desktop, small-window and narrow-window sizes')

        # From Got it, reach the local details and scroll the real skipped releases
        # with keys only. No wheel, forced focus or direct scroll assignment.
        for target in (tab.locator('#changelog-close'), body, details):
            tab.keyboard.press('Tab')
            expect(target).to_be_focused()
        tab.keyboard.press('Enter')
        expect(overview).to_be_hidden()
        expect(tab.locator('.changelog-release h3').first).to_be_visible()
        versions = tab.locator('.changelog-release h3').all_text_contents()
        assert versions[0] == current and versions[-1] == '0.4.1'
        assert '0.4.0' not in versions and 'Unreleased' not in versions
        expect(tab.locator('#changelog-body strong').first).to_be_visible()
        assert body.evaluate('el => el.scrollHeight > el.clientHeight')
        tab.keyboard.press('Shift+Tab')
        expect(body).to_be_focused()
        footer = done.bounding_box()
        tab.keyboard.press('PageDown')
        tab.wait_for_function("document.getElementById('changelog-body').scrollTop > 0")
        tab.keyboard.press('End')
        tab.wait_for_function('''() => {
            const el = document.getElementById('changelog-body');
            return el.scrollHeight - el.clientHeight - el.scrollTop < 2;
        }''')
        expect(tab.locator('.changelog-release:last-child > :last-child')).to_be_in_viewport(ratio=1)
        expect(link).to_be_in_viewport(ratio=1)
        expect(done).to_be_in_viewport(ratio=1)
        assert done.bounding_box() == footer
        tab.screenshot(path=str(report / 'changelog-details-end-540x600.png'))
        tab.keyboard.press('Home')
        tab.wait_for_function("document.getElementById('changelog-body').scrollTop === 0")
        tab.keyboard.press('Tab')
        expect(details).to_be_focused()
        tab.keyboard.press('Enter')
        expect(overview).to_be_visible()
        tab.keyboard.press('Tab')
        expect(link).to_be_focused()
        tab.keyboard.press('Tab')
        expect(done).to_be_focused()
        assert C._load_config()['changelog_version'] == '0.4.0'
        checks.append('Keyboard-only detail disclosure, PageDown, End and Home reach formatted skipped releases without moving the pinned footer or acknowledging early')
        dismiss(lambda: tab.locator('#changelog-done').click())
        tab.locator('#changelog-overlay').wait_for(state='hidden')
        assert tab.evaluate("""() => ['changelog-overlay', 'grid-area'].every(id =>
            !document.getElementById(id).getAnimations({subtree:id === 'changelog-overlay'})
              .some(animation => animation.playState === 'running'))""")
        checks.append('Acknowledgement settles locally without replaying the Library entrance')
        assert C._load_config()['changelog_version'] == current
        with tab.expect_response('**/api/changelog') as response:
            tab.reload()
        assert response.value.json()['available'] is False
        tab.wait_for_selector('#grid-area .folder-card, #grid-area .card')
        assert tab.locator('#changelog-overlay.active').count() == 0
        tab.set_viewport_size({'width': 1400, 'height': 900})
        tab.locator('#menu-btn').click()
        tab.get_by_text('What’s new…', exact=True).click()
        tab.wait_for_selector('#changelog-overlay.active')
        dismiss(lambda: tab.keyboard.press('Escape'))
        assert tab.locator('#menu-btn').evaluate('el => el === document.activeElement')
        checks.append('Dismissal is saved to app settings, survives reload, and the app menu reopens the changelog with Escape restoring focus')

        # The update service can answer while the user is reading the installed release.
        upgraded('0.4.1')
        offers = []
        tab.route('**/api/update_check', lambda route: offers.append(route))
        tab.reload()
        expect_upgrade_notes()
        offers[0].fulfill(json={'available': True, 'tag': '9.9.9', 'manual': True})
        tab.wait_for_selector('#menu-btn[data-update]', state='attached')
        assert tab.locator('#update-overlay.active').count() == 0
        dismiss(lambda: tab.locator('#changelog-close').click())
        review_update(tab)
        tab.locator('#update-later').click()
        tab.unroute('**/api/update_check')
        checks.append('An update discovered while reading the release notes stays in Menu until requested')

        upgraded('0.4.1')
        tab.route('**/api/update_check', lambda route: route.fulfill(json={
            'available': True, 'tag': '9.9.9', 'manual': True}))
        tab.reload()
        expect_upgrade_notes()
        tab.wait_for_selector('#menu-btn[data-update]', state='attached')
        dismiss(lambda: tab.locator('#changelog-overlay').click(position={'x': 2, 'y': 2}))
        review_update(tab)
        tab.locator('#update-later').click()
        tab.unroute('**/api/update_check')
        checks.append('Installed release notes take priority over a new update and dismiss without stacking dialogs')

        upgraded('0.4.1')
        tab.route('**/api/setup_status', lambda route: route.fulfill(json={'configured': False}))
        tab.reload()
        tab.wait_for_selector('#setup-overlay.active[data-setup-page=first-run]')
        assert tab.locator('#changelog-overlay.active').count() == 0
        assert C._load_config()['changelog_version'] == '0.4.1'
        checks.append('First-run setup keeps priority and does not acknowledge notes the user has not seen')
        tab.unroute('**/api/setup_status')

        tab.route('**/api/changelog', lambda route: route.abort())
        tab.reload()
        tab.wait_for_selector('#grid-area .folder-card, #grid-area .card')
        assert tab.locator('#changelog-overlay.active').count() == 0
        checks.append('A failed local notes request leaves the library usable without an unhandled error')
        tab.unroute('**/api/changelog')

        pending = []
        tab.route('**/api/changelog', lambda route: pending.append(route))
        tab.reload()
        tab.wait_for_selector('#grid-area .folder-card, #grid-area .card')
        search = tab.locator('#search-input')
        search.press_sequentially('UI')
        pending.pop().continue_()
        tab.wait_for_selector('#menu-btn[data-notes]', state='attached')
        expect(search).to_be_focused()
        expect(search).to_have_value('UI')
        tab.unroute('**/api/changelog')
        review_notes(tab)
        dismiss(lambda: tab.keyboard.press('Escape'))
        checks.append('Late notes leave the current search intact and remain available from Menu')

        def fixture_notes(block):
            upgraded()
            tab.route('**/api/changelog', lambda route: route.fulfill(json={
                'available': True, 'version': current,
                'releases': [{'version': current, 'blocks': [block]}]}))
            tab.reload()
            expect_upgrade_notes()
            tab.unroute('**/api/changelog')

        fixture_notes({'type': 'list', 'items': [
            '**Pick a clip.** Additional detail.', '[View](https://example.invalid) <img> and `code`.',
            'Long text ' * 20, 'Only in expanded notes.']})
        summaries = overview.locator('li').all_text_contents()
        assert summaries[:2] == ['Pick a clip.', 'View <img> and code.']
        assert len(summaries) == 3 and len(summaries[2]) <= 128 and summaries[2].endswith('…')
        details.click()
        expect(body).to_contain_text('Only in expanded notes.')
        expect(body.locator('code')).to_have_text('code')
        assert not body.locator('img, a, script').count()
        dismiss(lambda: tab.keyboard.press('Escape'))
        checks.append('Unheaded notes have bounded highlights; full notes keep formatting without activating links or markup')

        fixture_notes({'type': 'paragraph',
                       'text': 'Release notes for this version are available in the full changelog.'})
        expect(overview).to_be_visible()
        expect(details).to_be_hidden()
        for target in (tab.locator('#changelog-close'), body, link, done):
            tab.keyboard.press('Tab')
            expect(target).to_be_focused()
        dismiss(lambda: tab.keyboard.press('Enter'))
        checks.append('A changelog-only fallback omits the redundant disclosure and keeps the keyboard route intact')
        assert not errors, errors
    finally:
        tab.close()
        C._save_config(paks=original.get('paks'), changelog_version=original.get('changelog_version'))
