# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Export review/recovery contracts; all builds and file-manager actions are intercepted."""
import json
from urllib.parse import quote
from playwright.sync_api import expect


def synthetic_dependencies(page, handle=None):
    """Use only in fixtures that replace Mod tray entries with invented paths."""
    def answer(route):
        body = route.request.post_data_json
        assert set(body) == {'items'} and body['items']
        assert route.request.headers.get('x-atelier-project')
        data = dict(ok=True, selected=sorted(body['items']), required=[], dependencies=[], issues=[],
                    action='allow', outcome='complete', dependency_check='d'*64)
        if not handle or not handle(route, data):
            route.fulfill(json=data)
    page.route('**/api/project/export_dependencies', answer)


def run_export_review_checks(page, context, url, report, checks, *, audit_only=False):
    review = context.new_page()
    errors, installs, pending, conflicts, reveals, decisions = [], [], [], [], [], []
    held_checks = []
    hold_check = {'value': False}
    conflict_response = {'default': False, 'mods': False}
    review.on('pageerror', lambda error: errors.append(str(error)))
    wait_links, held_links = [], []

    def show_options():
        options = review.locator('#export-review-options')
        if not options.evaluate('node => node.open'):
            options.locator(':scope > summary').click()

    def dependencies(route, data):
        if wait_links:
            wait_links.pop()
            held_links.append((route, data))
            return True
    synthetic_dependencies(review, dependencies)

    def conflict(route):
        conflicts.append(route.request.headers)
        if hold_check['value']:
            held_checks.append(route)
        else:
            route.fulfill(json=conflict_response)

    def install(route):
        installs.append({'body': route.request.post_data_json, 'headers': route.request.headers})
        pending.append(route)

    def decide(route):
        payload = route.request.post_data_json
        decisions.append((payload, route.request.headers['x-atelier-project']))
        result = {'ok': True, 'pak_path': 'D:/Fixture/exported/Review.pak'}
        if payload['install']:
            result['installed_dir'] = 'D:/Fixture/mods'
        route.fulfill(json=result)

    def wait_for_request(routes, name):
        # The working glyph can appear before the request reaches its route handler.
        for _ in range(100):
            if routes:
                break
            review.wait_for_timeout(50)
        assert len(routes) == 1, f'Expected one pending {name} request, got {len(routes)}'

    review.route('**/api/check_mod_conflict?**', conflict)
    review.route('**/api/install_mod', install)
    review.route('**/api/install_mod/confirm', decide)
    review.route('**/api/open_export_folder', lambda route: (reveals.append(route.request.url), route.fulfill(json={'ok': True})))
    try:
        review.goto(url)
        review.wait_for_function('window.AtelierExportReview && window.atelierProject?.()')
        review.wait_for_selector('#grid-area .card')
        review.evaluate("""() => {
          _activeProjectName = 'Review Ω';
          _modsFolderSet = true; _modsFolderPath = 'D:/Fixture/mods';
          sidebarData = {
            material: {name:'MI_Body', display_name:'Body material', game_rel:'Characters/Fixture/MI_Body', file_type:'material', selected:true},
            texture: {name:'Body texture <img src=x>', game_rel:'Characters/Fixture/T_Body', file_type:'texture', selected:true},
            audio: {name:'Voice line', game_rel:'Audio/Banks/bank-fixture/42', file_type:'audio', selected:true},
            blueprint: {name:'Fixture blueprint', game_rel:'Blueprints/BP_Fixture', file_type:'blueprint', selected:true},
            mesh: {name:'Mesh', game_rel:'Characters/Fixture/SK_Body', file_type:'mesh', selected:false}
          };
          document.getElementById('mod-name-input').value = 'Review fixture';
          updateInstallBtn();
        }""")
        overlay = review.locator('#export-review-overlay')
        primary = overlay.locator('button.primary:visible')
        review.evaluate("""() => {
          window.seedExportDraft = () => {
            matEditor = {name:'Review material', game_rel:'Characters/Fixture/MI_Body', project:'Review Ω',
              colors:[], scalars:[{name:'Roughness', value:0.4}], compareMode:'saved'};
            _matRemember(matEditor); matEditor.scalars[0].value = 0.8;
            _matRefreshDirty();
          };
          window.clearExportDraft = () => {
            _materialSaving.delete(matEditor); matEditor = null;
            document.getElementById('material-overlay').classList.remove('active');
          };
          seedExportDraft(); doInstallMod();
        }""")
        assert not installs and not conflicts
        assert 'Save or discard' in review.locator('#mat-status').inner_text()
        assert review.locator('#mat-save').evaluate('el => el === document.activeElement')
        assert review.evaluate('matEditor.scalars[0].value') == 0.8
        review.evaluate("matEditor.scalars[0].value = 0.4; _materialSaving.add(matEditor); _matRefreshDirty(); doInstallMod()")
        assert 'save in progress' in review.locator('#mat-status').inner_text()
        assert review.locator('#mat-status').evaluate('el => el === document.activeElement')
        assert not installs and not conflicts
        review.evaluate('clearExportDraft()')
        review.wait_for_function("typeof window.AtelierViewport?.hasPendingEdits === 'function'")
        review.evaluate("""() => {
          window.savedExportViewport = AtelierViewport;
          window.AtelierViewport = {...AtelierViewport, hasPendingEdits: () => true,
            focusPendingEdits: () => {
              window.exportViewportFocused = true;
              document.getElementById('viewport-overlay').classList.add('active');
              document.getElementById('viewport-materials').classList.remove('empty');
              const save = document.getElementById('viewport-mat-save'); save.disabled = false; save.focus();
            }};
          doInstallMod();
        }""")
        assert not installs and not conflicts
        assert review.evaluate('exportViewportFocused')
        assert review.locator('#viewport-mat-save').evaluate('el => el === document.activeElement')
        review.evaluate("window.AtelierViewport = savedExportViewport; document.getElementById('viewport-overlay').classList.remove('active')")
        review.locator('#install-btn').click()
        assert overlay.is_visible()
        destination = overlay.get_by_role('combobox', name='Destination')
        confirm = overlay.locator('#export-review-confirm')
        assert destination.input_value() == 'export' and confirm.inner_text() == 'Export mod'
        destination.select_option('install')
        assert confirm.inner_text() == 'Export and install'
        assert 'D:/Fixture/mods' in overlay.inner_text()
        assert 'Included changes · 3' in overlay.inner_text()
        assert 'Excluded changes · 2' in overlay.inner_text()
        slip = overlay.get_by_role('region', name='Package contents')
        expect(slip).to_be_visible()
        expect(overlay.get_by_role('group', name='Mod composition:', exact=False)).to_be_visible()
        expect(overlay.locator('#export-review-dependencies')).to_have_attribute('data-outcome', 'complete', timeout=3000)
        expect(confirm).to_be_enabled()
        if audit_only:
            from scoped_a11y_checks import run_scoped_a11y_audit
            for theme in ('dark', 'light'):
                review.locator('#settings-theme').select_option(theme, force=True)
                run_scoped_a11y_audit(review, report, checks, 'review-mod', theme)
            review.evaluate("""() => {
              sidebarData.material.export_links = [sidebarData.texture.game_rel];
              sidebarData.texture.selected = false;
              sidebarData.blueprint.selected = false;  // allow a clean receipt
              return doInstallMod();
            }""")
            for theme in ('dark', 'light'):
                review.locator('#settings-theme').select_option(theme, force=True)
                run_scoped_a11y_audit(review, report, checks, 'review-mod', 'links-' + theme)
            overlay.get_by_role('button', name='Include linked textures').click()
            expect(confirm).to_be_enabled()
            confirm.click()
            wait_for_request(pending, 'receipt contrast')
            pending.pop().fulfill(json={'ok': True, 'pak_path': 'D:/Fixture/Review.pak', 'installed_dir': 'D:/Fixture/mods'})
            expect(overlay.get_by_role('heading', name='Mod installed', exact=True)).to_be_visible()
            for theme in ('dark', 'light'):
                review.locator('#settings-theme').select_option(theme, force=True)
                run_scoped_a11y_audit(review, report, checks, 'review-mod', 'receipt-' + theme)
            assert not errors, errors
            return
        expected_included = ['Characters/Fixture/MI_Body', 'Characters/Fixture/T_Body', 'Audio/Banks/bank-fixture/42']
        rows = slip.get_by_role('listitem')
        expect(rows.filter(has=review.get_by_text('Included', exact=True))).to_have_count(3)
        assert rows.filter(has=review.get_by_text('Included', exact=True)).locator('code').all_text_contents() == expected_included
        blocked = rows.filter(has=review.get_by_text('Cannot export', exact=True))
        expect(overlay.locator('.export-review-notice')).to_contain_text('Unsupported export type: blueprint')
        expect(blocked.locator('code')).to_have_text('Blueprints/BP_Fixture')
        expect(blocked.get_by_text('Unsupported export type: blueprint')).to_be_visible()
        unselected = rows.filter(has=review.get_by_text('Not selected', exact=True))
        expect(unselected.locator('code')).to_have_text('Characters/Fixture/SK_Body')
        assert overlay.get_by_text('3 of 5 included', exact=True).is_visible()
        assert overlay.get_by_text('Body material', exact=True).is_visible()
        assert overlay.get_by_text('Voice line', exact=True).is_visible()
        assert 'Characters/Fixture/MI_Body' in overlay.inner_text()
        assert 'Password' not in overlay.inner_text()  # exports can no longer be locked
        assert overlay.locator('img').count() == 0
        assert not installs and not conflicts
        review.keyboard.press('Shift+Tab')
        assert review.locator('#export-review-confirm').evaluate('el => el === document.activeElement')
        review.keyboard.press('Escape')
        overlay.wait_for(state='hidden')
        assert not overlay.is_visible()
        assert review.locator('#install-btn').evaluate('el => el === document.activeElement')
        checks.append('Export review lists included/excluded types and paths, keeps credentials private and supports keyboard cancellation')

        wait_links.append(True)
        review.evaluate('doInstallMod()')
        expect(confirm).to_be_disabled()
        wait_for_request(held_links, 'selected dependencies')
        delayed, before = held_links.pop()
        assert before['selected'] == sorted(expected_included)
        assert delayed.request.headers['x-atelier-project'] == quote('Review Ω')
        show_options()
        review.locator('#export-review-kit').check()
        destination.select_option('export')
        wait_links.append(True)
        review.locator('#export-review-refresh').click()
        wait_for_request(held_links, 'new dependencies')
        current, data = held_links.pop()
        issue = dict(code='missing_texture', owner=expected_included[0], path='Fixture/T_Gone',
                     reason='A required package is missing.', recovery='Restore the texture and review again.')
        current.fulfill(json=dict(data, action='block', issues=[issue]))
        notice = overlay.locator('#export-review-dependencies')
        expect(notice).to_contain_text('Fixture/T_Gone')
        expect(notice).to_contain_text(issue['owner'])
        expect(notice).to_contain_text(issue['recovery'])
        delayed.fulfill(json=before)
        review.wait_for_timeout(80)
        expect(confirm).to_be_disabled()
        expect(notice).to_contain_text('Fixture/T_Gone')
        assert review.locator('#export-review-kit').is_checked() and destination.input_value() == 'export'
        for malformed in (dict(outcome='partial'), dict(dependency_check=''), dict(selected=['Other/Asset']),
                          dict(hair_edits=[{'owner': 'Other/Asset'}])):
            wait_links.append(True)
            review.locator('#export-review-refresh').click()
            wait_for_request(held_links, 'incomplete dependencies')
            current, data = held_links.pop()
            current.fulfill(json=dict(data, **malformed))
            expect(notice).to_contain_text('Refresh review')
            expect(confirm).to_be_disabled()
        review.locator('#export-review-refresh').click()
        expect(confirm).to_be_enabled()
        show_options()
        review.locator('#export-review-kit').uncheck()
        destination.select_option('install')
        review.keyboard.press('Escape')
        assert not installs and not conflicts and not errors, errors
        checks.append('Review checks the exact selection, explains missing links and rejects incomplete or superseded replies')

        # Folder search only changes which rows are visible. Package review
        # and dispatch must still use the project-wide inclusion selection.
        review.set_viewport_size({'width': 1024, 'height': 768})
        review.route('**/api/project/asset_selection', lambda route: route.fulfill(json={'ok': True}))
        review.evaluate("""() => {
          for (const [token, item] of Object.entries(sidebarData)) item.token = token;
          renderSidebar();
        }""")
        review.locator('#search-scope').click()
        search = review.locator('#search-input')
        search.fill('MI_Body')
        expect(review.locator('#sidebar-list .sb-item')).to_have_count(1)
        expect(review.locator('#tray-hidden-included')).to_have_text('4 included · 3 hidden by Library search')
        expect(review.locator('#sel-count')).to_be_hidden()
        expect(review.locator('#sel-count')).to_have_text('4 of 5 included')
        override = review.get_by_role('button', name='Show all tray assets')
        override.focus()
        review.keyboard.press('Enter')
        expect(review.locator('#sidebar-list .sb-item')).to_have_count(5)
        expect(review.locator('#sel-count')).to_have_text('4 of 5 included')
        expect(search).to_have_value('MI_Body')
        expect(review.locator('#search-scope')).to_have_text('This folder')
        expect(review.get_by_role('button', name='Return to filtered tray')).to_be_focused()
        review.keyboard.press('Enter')
        expect(review.locator('#sidebar-list .sb-item')).to_have_count(1)
        expect(override).to_be_focused()
        review.screenshot(path=str(report / 'tray-hidden-included-1024.png'), animations='disabled')
        review.locator('#install-btn').click()
        destination.select_option('export')
        expect(overlay.get_by_text('Included changes · 3', exact=True)).to_be_visible()
        review.emulate_media(reduced_motion='reduce')
        for theme in ('dark', 'light'):
            review.locator('#settings-theme').select_option(theme, force=True)
            expect(slip).to_be_visible()
            expect(unselected).to_be_in_viewport(ratio=1)
            expect(confirm).to_be_in_viewport(ratio=1)
            overlay.locator('.export-review-modal').screenshot(path=str(report / f'packing-slip-{theme}.png'), animations='disabled')
        review.emulate_media(reduced_motion='no-preference')
        confirm.click()
        wait_for_request(pending, 'export with hidden tray rows')
        expected = expected_included
        request = installs.pop()
        assert request['body']['items'] == expected
        assert request['body']['copy_to_mods'] is False
        assert request['headers']['x-atelier-project'] == quote('Review Ω', safe='')
        pending.pop().fulfill(json={'ok': True, 'pak_path': 'D:/Fixture/exported/Filtered.pak', 'applied': expected})
        expect(overlay.get_by_role('heading', name='Mod exported with warnings')).to_be_visible()
        (report / 'filtered-tray-export.json').write_text(json.dumps(request['body'], indent=2))
        review.keyboard.press('Escape')
        overlay.wait_for(state='hidden')
        search.fill('')
        expect(review.locator('#sidebar-list .sb-item')).to_have_count(5)
        review.set_viewport_size({'width': 1400, 'height': 900})
        conflicts.clear()
        checks.append('Review mod distinguishes included, unchecked and blocked edits by exact path in both themes; the filtered export sends exactly the three reviewed paths')

        # A draft created after reviewing, or while the conflict request is in flight,
        # must not silently export the last saved material values.
        review.locator('#install-btn').click()
        assert destination.input_value() == 'export'
        destination.select_option('install')
        review.evaluate('seedExportDraft()')
        review.locator('#export-review-confirm').click()
        assert not installs and not conflicts
        assert review.evaluate('matEditor.scalars[0].value') == 0.8
        assert review.locator('#mat-save').evaluate('el => el === document.activeElement')
        review.evaluate('clearExportDraft()')
        review.locator('#install-btn').click()
        hold_check['value'] = True
        review.locator('#export-review-confirm').click()
        review.wait_for_function("document.getElementById('export-review-title').textContent.startsWith('Checking')")
        review.evaluate('seedExportDraft()')
        wait_for_request(held_checks, 'conflict check')
        held_checks.pop(0).fulfill(json={'default': False, 'mods': False})
        review.wait_for_function("document.activeElement.id === 'mat-save'")
        assert not installs
        assert review.evaluate('materialDirtyCount()') == 1
        hold_check['value'] = False
        conflicts.clear()
        review.evaluate('clearExportDraft()')
        checks.append('Material/viewport drafts and saves block export; material guards recheck confirmation/dispatch, retaining drafts and editor focus')

        review.locator('#install-btn').click()
        # Finish the initial dependency review before testing the project switch.
        expect(confirm).to_be_enabled()
        review.evaluate("_activeProjectName = 'Other project'")
        confirm.click()
        assert 'changed. Refresh the review' in overlay.inner_text()
        assert not installs and not conflicts
        review.evaluate("_activeProjectName = 'Review Ω'; sidebarData.texture.selected = false; sidebarData.audio.selected = false")
        filename = overlay.get_by_role('textbox', name='Mod filename')
        expect(filename).to_have_value('Review fixture')
        filename.fill('Review: renamed')
        expect(filename).to_have_value('Review renamed')
        review.locator('#export-review-confirm').click()
        assert not installs and not conflicts
        review.locator('#export-review-refresh').click()
        assert 'Included changes · 1' in overlay.inner_text()
        expect(filename).to_have_value('Review renamed')
        review.locator('#export-review-confirm').click()
        review.wait_for_function("document.querySelector('.export-review-modal').dataset.state === 'busy' && document.querySelector('.export-review-stage[data-glyph-state=busy]')")
        wait_for_request(pending, 'install')
        assert review.locator('#install-btn').is_disabled()
        assert overlay.locator('progress').count() == 0  # A build can't be counted, so there's no bar.
        # The build runs in the glyph, at the Stage tier.
        stage = overlay.locator('.export-review-stage')
        assert stage.get_attribute('data-atelier-motion') == 'glyph'
        assert stage.get_attribute('data-glyph-state') == 'busy' and stage.get_attribute('data-glyph-tier') == 'stage'
        assert stage.get_attribute('data-glyph-asset') is None, 'A build handles several asset types, so it shows Working'
        desktop_stage = stage.bounding_box()
        assert abs(desktop_stage['height'] - desktop_stage['width'] * 310 / 440) < 1
        review.wait_for_timeout(900)
        review.screenshot(path=str(report / 'working-export-busy.png'))
        review.set_viewport_size({'width': 1024, 'height': 640})
        compact_stage = stage.bounding_box()
        assert 96 <= compact_stage['width'] < desktop_stage['width']
        assert abs(compact_stage['height'] - compact_stage['width'] * 310 / 440) < 1
        assert abs(stage.locator('svg').bounding_box()['height'] - compact_stage['height']) < 1
        action_box = overlay.locator('.export-review-actions').bounding_box()
        assert action_box['y'] >= 0 and action_box['y'] + action_box['height'] <= 640
        review.screenshot(path=str(report / 'working-export-compact.png'))
        review.set_viewport_size({'width': 429, 'height': 225})
        expect(overlay.get_by_role('button', name='Hide', exact=True)).to_be_in_viewport(ratio=1)
        overlay.get_by_role('button', name='Hide', exact=True).click()
        expect(review.locator('#install-btn')).to_be_in_viewport(ratio=1)
        expect(review.locator('#export-last-result')).to_be_in_viewport(ratio=1)
        review.locator('#export-last-result').click()
        expect(overlay.locator('.export-review-stage')).to_be_in_viewport()
        checks.append('The export dialog and Mod tray keep Hide, Review mod and View export progress reachable in short windows')
        review.set_viewport_size({'width': 1400, 'height': 900})
        review.keyboard.press('Escape')
        overlay.wait_for(state='hidden')
        assert not overlay.is_visible()
        review.locator('#export-last-result').click()
        assert overlay.locator('.export-review-stage[data-glyph-state=busy]').is_visible()
        review.evaluate('doInstallMod()')
        assert len(installs) == 1
        request = installs[-1]
        assert request['headers']['x-atelier-project'] == quote('Review Ω', safe='')
        assert conflicts[-1]['x-atelier-project'] == quote('Review Ω', safe='')
        assert request['body'] == {
            'mod_name': 'Review renamed', 'items': ['Characters/Fixture/MI_Body'],
            'copy_to_mods': True, 'background': True, 'dependency_check': 'd'*64,
        }
        pending.pop(0).fulfill(json={'ok': True, 'pak_path': 'D:/Fixture/exported/Review.pak',
                                   'installed_dir': 'D:/Fixture/mods', 'applied': ['mat MI_Body'],
                                   'skipped': ['Missing optional texture']})
        review.wait_for_function("document.querySelector('.export-review-modal').dataset.state === 'warning'")
        # Wait for the reopened modal's unfold spring to settle before comparing its stage height.
        review.wait_for_function("document.querySelector('.export-review-modal')?.getAnimations().length === 0", timeout=4000)
        warning = overlay.get_by_role('status').filter(has_text='Missing optional texture')
        assert warning.is_visible()
        report_toggle = overlay.locator('summary', has_text='Build report')
        assert report_toggle.is_visible() and not report_toggle.locator('..').evaluate('details => details.open')
        assert 'mat MI_Body' not in overlay.inner_text()
        warning_box = warning.bounding_box()
        glyph_box = overlay.locator('.export-review-stage').bounding_box()
        assert abs(glyph_box['height'] - desktop_stage['height']) < 1
        assert glyph_box['x'] > warning_box['x'] + warning_box['width']
        assert 'D:/Fixture/exported/Review.pak' in overlay.inner_text()
        review.evaluate("""Object.defineProperty(navigator, 'clipboard', {configurable:true, value:{
          writeText: async text => { window.copiedDiagnostics = text; }
        }})""")
        copy = overlay.get_by_role('button', name='Copy diagnostics')
        copy.click()
        review.get_by_text('Diagnostics copied.', exact=True).wait_for(state='visible')
        assert copy.evaluate('el => document.activeElement === el')
        diagnostics = review.evaluate('window.copiedDiagnostics')
        for detail in ('Mod installed with warnings', 'Review Ω', 'D:/Fixture/exported/Review.pak',
                       'Missing optional texture', 'mat MI_Body', 'Not selected'):
            assert detail in diagnostics
        review.evaluate("""() => {
          navigator.clipboard.writeText = async () => { throw Error('Clipboard permission denied'); };
          document.execCommand = command => {
            window.copiedFallback = document.activeElement.value;
            return command === 'copy';
          };
        }""")
        copy.click()
        review.wait_for_function('window.copiedFallback === window.copiedDiagnostics')
        assert copy.evaluate('el => document.activeElement === el')
        report_toggle.click()
        assert 'mat MI_Body' in overlay.inner_text()
        review.keyboard.press('Escape')
        review.locator('#export-last-result').click()
        assert 'Missing optional texture' in overlay.inner_text()
        review.locator('#export-review-reveal').click()
        review.wait_for_timeout(30)
        assert len(reveals) == 1
        checks.append('Export uses reviewed project headers/payload, blocks stale reviews and duplicate clicks, and retains full warning results')

        # A successful build with failed installation must remain distinguishable and recoverable.
        review.locator('#export-review-refresh').click()
        review.locator('#export-review-confirm').click()
        review.wait_for_function("document.querySelector('.export-review-stage[data-glyph-state=busy]') !== null")
        wait_for_request(pending, 'install')
        overlay.get_by_role('button', name='Hide', exact=True).click()
        mod_name = review.locator('#mod-name-input')
        mod_name.focus()
        pending.pop(0).fulfill(json={'ok': False, 'built': True, 'pak_path': 'D:/Fixture/exported/Review.pak',
                                   'applied': ['mat MI_Body'], 'error': 'Fixture copy denied'})
        receipt = review.locator('#export-last-result')
        expect(receipt).to_have_text('Review export issue')
        expect(overlay).to_be_hidden()
        expect(mod_name).to_be_focused()
        receipt.press('Enter')
        review.wait_for_selector('#export-review-retry')
        assert 'Export built; copy failed' in overlay.inner_text()
        assert 'Fixture copy denied' in overlay.inner_text()
        expect(overlay).to_contain_text('The mod was exported but not installed.')
        expect(overlay).to_contain_text('D:/Fixture/exported/Review.pak')
        expect(primary).to_have_text('Check mods folder')
        overlay.locator('.export-review-modal').screenshot(path=str(report / 'export-copy-failed.png'), animations='disabled')
        assert review.locator('#export-review-reveal').is_visible()
        assert overlay.evaluate("""el => Number(getComputedStyle(el).zIndex) >
          Number(getComputedStyle(document.getElementById('toast-area')).zIndex)"""), 'A toast can cover the retry controls'
        # Cancelling a retry returns to an editable review. The earlier receipt
        # must still track its own attempt if the user opens and retries it.
        previous = installs[-1]
        before = len(installs)
        retry = review.locator('#export-review-retry')
        # A draft can stop Retry before the destination request even starts.
        conflict_count = len(conflicts)
        review.evaluate('seedExportDraft()')
        retry.click()
        expect(overlay).to_be_hidden()
        expect(review.locator('#mat-save')).to_be_focused()
        assert len(installs) == before and len(conflicts) == conflict_count
        assert review.evaluate('materialDirtyCount()') == 1
        review.evaluate('clearExportDraft()')
        receipt.click()
        expect(overlay).to_contain_text('Fixture copy denied')
        conflict_response.update(default=True)
        retry.click()
        review.wait_for_selector('#confirm-overwrite-overlay.active')
        wait_links.append(True)
        review.locator('#confirm-overwrite-cancel').click()
        wait_for_request(held_links, 'retry dependencies')
        expect(confirm).to_be_disabled()
        assert len(installs) == before
        route, links = held_links.pop()
        route.fulfill(json=dict(links, dependency_check='e'*64))
        expect(confirm).to_be_enabled()
        review.keyboard.press('Escape')
        receipt.click()
        expect(overlay).to_contain_text('Fixture copy denied')
        conflict_response.update(default=False)
        retry.click()
        wait_for_request(pending, 'retry from the prior receipt')
        tracking = review.evaluate('AtelierExportReview.isBusy()')
        pending.pop().fulfill(json={'ok': False, 'built': True, 'pak_path': 'D:/Fixture/exported/Review.pak',
                                    'applied': ['mat MI_Body'], 'error': 'Retry copy denied'})
        assert len(installs) == before + 1 and installs[-1]['body'] == previous['body']
        assert tracking, 'Reopened receipt submitted a build without tracking its result'
        expect(overlay).to_contain_text('Retry copy denied')
        # Keep both changes only the editable filename. The prior receipt
        # continues to describe the file that was actually built.
        conflict_response.update(default=True, suggested_name='Review copy')
        retry.click()
        review.locator('#confirm-overwrite-both').click()
        expect(filename).to_have_value('Review copy')
        expect(confirm).to_be_enabled()
        review.keyboard.press('Escape')
        receipt.click()
        expect(overlay).to_contain_text('Retry copy denied')
        expect(overlay.locator('.export-review-meta')).to_contain_text('Review renamed')
        expect(overlay.locator('.export-review-meta')).not_to_contain_text('Review copy')
        retry.click()
        expect(overlay).to_contain_text('changed. Refresh the review')
        assert len(installs) == before + 1
        review.evaluate("document.getElementById('mod-name-input').value = 'Review renamed'")
        conflict_response.pop('suggested_name')
        checks.append('Cancelling a retry preserves the original filename and tracks the next reviewed attempt')

        before = len(installs)
        review.evaluate("_activeProjectName = 'Other project'")
        review.locator('#export-review-retry').click()
        assert len(installs) == before
        assert 'changed. Refresh the review' in overlay.inner_text()
        review.evaluate("_activeProjectName = 'Review Ω'")
        conflict_response.update(default=True)
        review.locator('#export-review-retry').click()
        review.wait_for_selector('#confirm-overwrite-overlay.active')
        review.evaluate("document.getElementById('mod-name-input').value = 'Changed after review'")
        review.locator('#confirm-overwrite-ok').click()
        assert len(installs) == before
        assert 'changed. Refresh the review' in overlay.inner_text()
        review.locator('#export-review-refresh').click()
        review.locator('#export-review-confirm').click()
        review.wait_for_selector('#confirm-overwrite-overlay.active')
        conflict_count = len(conflicts)
        wait_links.append(True)
        review.locator('#confirm-overwrite-cancel').click()
        expect(overlay).to_be_visible()
        wait_for_request(held_links, 'rechecked dependencies after cancelling overwrite')
        expect(confirm).to_be_disabled()
        assert len(installs) == before and len(conflicts) == conflict_count
        route, links = held_links.pop()
        route.fulfill(json=links)
        expect(notice).to_have_attribute('data-outcome', 'complete')
        expect(confirm).to_be_enabled()
        checks.append('Partial installation exposes built files; retry and overwrite revalidate the original project/settings and cancellation restores review')

        hold_check['value'] = True
        review.locator('#export-review-confirm').click()
        wait_for_request(held_checks, 'conflict check')
        overlay.get_by_role('button', name='Hide', exact=True).click()
        mod_name.focus()
        held_checks.pop(0).fulfill(json={'default': True, 'mods': False})
        overwrite = review.locator('#confirm-overwrite-overlay')
        expect(receipt).to_have_text('Review overwrite')
        expect(overwrite).to_be_hidden()
        expect(mod_name).to_be_focused()
        receipt.press('Enter')
        expect(overwrite).to_be_visible()
        expect(overwrite.locator('button.primary:visible')).to_have_text('Cancel')
        expect(review.locator('#confirm-overwrite-cancel')).to_be_focused()
        review.locator('#confirm-overwrite-cancel').click()
        hold_check['value'] = False
        checks.append('A hidden export preserves keyboard focus and makes delayed overwrite confirmation and build results available on demand')

        # Failing destination checks never silently overwrite existing output.
        conflict_response.clear()
        conflict_response.update(ok=False, error='Fixture destination check failed')
        review.locator('#export-review-confirm').click()
        review.wait_for_selector('#export-review-retry')
        assert 'Fixture destination check failed' in overlay.inner_text()
        expect(primary).to_have_text('Retry export')
        expect(overlay).to_contain_text('Your project edits are preserved')
        expect(overlay.locator('#export-review-reveal')).to_have_count(0)
        overlay.locator('.export-review-modal').screenshot(path=str(report / 'export-check-failed.png'), animations='disabled')
        assert len(installs) == before
        conflict_response.clear()
        conflict_response.update(default=False, mods=False)
        review.locator('#export-review-retry').click()
        review.wait_for_function("document.querySelector('.export-review-stage[data-glyph-state=busy]') !== null")
        wait_for_request(pending, 'install')
        pending.pop(0).abort('failed')
        review.wait_for_selector('#export-review-retry')
        assert 'Your project edits are preserved' in overlay.inner_text()
        assert review.locator('#install-btn').is_enabled()
        assert set(review.evaluate('Object.keys(sidebarData)')) == {'material', 'texture', 'audio', 'blueprint', 'mesh'}
        assert not errors, errors
        checks.append('Destination/network failures preserve edits and a persistent manual retry without submitting unreviewed or automatic builds')

        for install_anyway in (False, True):
            review.locator('#export-review-refresh').click()
            if install_anyway:
                conflict_response.update(mods=True, replacement_check='reviewed-filenames')
            review.locator('#export-review-confirm').click()
            if install_anyway:
                review.wait_for_selector('#confirm-overwrite-overlay.active')
                review.locator('#confirm-overwrite-ok').click()
            wait_for_request(pending, 'install')
            if install_anyway:
                assert installs[-1]['body']['replacement_check'] == 'reviewed-filenames'
            pending.pop(0).fulfill(json={
                'ok': True, 'pak_path': 'D:/Fixture/exported/Review.pak', 'install_token': 'fixture-token',
                'install_warning': {
                    'conflicts': [{'mod': 'Nested/Other.pak', 'paths': ['Marvel/Content/MI_Body<img>.uasset']}],
                    'unreadable': [{'file': 'Broken.utoc', 'reason': 'Unreadable directory index'}],
                    'replacements': [],
                },
            })
            review.wait_for_selector('#export-review-title:text-is("Review install warnings")', timeout=4000)
            expect(overlay).to_contain_text('The mod was exported. Installation is waiting for your decision.')
            expect(primary).to_have_text('Keep export only')
            review.keyboard.press('Shift+Tab')
            expect(primary).to_be_focused()
            overlay.locator('.export-review-modal').screenshot(path=str(report / 'export-install-decision.png'), animations='disabled')
            assert 'Nested/Other.pak' in overlay.inner_text()
            assert 'Marvel/Content/MI_Body<img>.uasset' in overlay.inner_text()
            assert 'The conflict scan is incomplete' in overlay.inner_text()
            assert overlay.locator('img').count() == 0
            assert review.locator('#export-review-reveal').is_visible()
            before = len(installs)
            # View another project while the built export is waiting; the decision still belongs to its project.
            review.evaluate("_activeProjectName = 'Other project'")
            overlay.get_by_role('button', name='Install anyway' if install_anyway else 'Keep export only').click()
            heading = 'Mod installed' if install_anyway else 'Mod exported'
            overlay.get_by_role('heading', name=heading, exact=False).wait_for()
            assert decisions[-1] == ({'token': 'fixture-token', 'install': install_anyway}, quote('Review Ω', safe=''))
            assert len(installs) == before
            review.evaluate("_activeProjectName = 'Review Ω'")
        checks.append('Install warnings expose matching package paths and incomplete scans and can install or keep the built files without rebuilding')

        review.evaluate("document.querySelectorAll('#toast-area .toast').forEach(el => el.remove())")
        for theme in ('light', 'dark'):
            review.locator('#settings-theme').select_option(theme, force=True)
            review.locator('#export-review-refresh').click()
            review.screenshot(path=str(report / f'export-review-{theme}.png'), animations='disabled')

        # The model brings its material even with the material unticked. Its
        # repaired texture, however, must be explicitly included by exact path.
        review.set_viewport_size({'width': 1024, 'height': 768})
        review.evaluate("""() => {
          sidebarData = {
            mesh: {token:'mesh', name:'SK_Body', game_rel:'Characters/Fixture/SK_Body', file_type:'mesh',
                   selected:true, export_links:['Characters/Fixture/MI_Body']},
            material: {token:'material', name:'MI_Body', game_rel:'Characters/Fixture/MI_Body', file_type:'material',
                       selected:false, export_links:['Characters/Fixture/T_Body']},
            texture: {token:'texture', name:'T_Body', game_rel:'Characters/Fixture/T_Body', file_type:'texture', selected:false},
            other: {token:'other', name:'T_Body', game_rel:'Characters/Other/T_Body', file_type:'texture', selected:false}
          };
          renderSidebar(); doInstallMod();
        }""")
        warning = overlay.locator('#export-review-links')
        include = overlay.get_by_role('button', name='Include linked textures')
        expect(confirm).to_be_disabled()
        expect(confirm).to_be_hidden()
        expect(primary).to_have_text('Include linked textures')
        expect(include).to_have_accessible_description('1 linked texture needed for export.')
        review.keyboard.press('Shift+Tab')
        expect(include).to_be_focused()
        expect(warning).to_contain_text('Characters/Fixture/MI_Body needs Characters/Fixture/T_Body')
        expect(slip.get_by_text('Included with model', exact=True)).to_have_count(1)
        expect(overlay.get_by_text('2 of 4 included', exact=True)).to_be_visible()
        for theme in ('dark', 'light'):
            review.locator('#settings-theme').select_option(theme, force=True)
            expect(include).to_be_in_viewport()
            overlay.locator('.export-review-modal').screenshot(path=str(report / f'linked-textures-{theme}.png'), animations='disabled')
        destination.select_option('export')
        filename.fill('Linked fixture')
        review.evaluate("_activeProjectName = 'Other project'")
        include.click()
        assert not review.evaluate('sidebarData.texture.selected')
        expect(primary).to_have_text('Refresh review')
        expect(primary).to_be_focused()
        review.evaluate("_activeProjectName = 'Review Ω'")
        primary.press('Enter')
        include.press('Enter')
        expect(warning).to_have_count(0)
        expect(primary).to_have_text('Export mod')
        expect(include).to_have_count(0)
        expect(confirm).to_be_enabled()
        review.keyboard.press('Shift+Tab')
        expect(confirm).to_be_focused()
        expect(filename).to_have_value('Linked fixture')
        expect(overlay.get_by_text('3 of 4 included', exact=True)).to_be_visible()
        linked_row = slip.get_by_role('listitem').filter(has_text='Texture included')
        expect(linked_row).to_have_count(1)
        expect(linked_row.locator('code')).to_have_text('Characters/Fixture/T_Body')
        expect(linked_row.locator('.export-review-stitch')).to_have_attribute('aria-hidden', 'true')
        expect(overlay.locator('.export-review-stage svg')).to_have_count(0)
        overlay.locator('.export-review-modal').screenshot(path=str(report / 'linked-texture-included.png'), animations='disabled')
        assert review.evaluate('Object.values(sidebarData).map(i => i.selected)') == [True, False, True, False]
        # A stock external donor is a valid dependency even if its edited
        # colours were left out. An advisory must never tick those edits.
        wait_links.append(True)
        review.locator('#export-review-refresh').click()
        wait_for_request(held_links, 'donor scope')
        current, data = held_links.pop()
        owner, colour = 'Characters/Fixture/SK_Body', 'Characters/Fixture/MI_Hair'
        rows = [dict(owner=owner, donor=colour, path=colour, kind='material', selected=False),
                dict(owner=owner, donor=colour, path='Characters/Fixture/T_Body', kind='texture', selected=True),
                dict(owner=owner, donor=colour, path='Characters/Fixture/MI_Parent', kind='unknown', selected=False),
                dict(owner=owner, donor='Characters/Fixture/MI_Body', path='Characters/Fixture/T_Custom',
                     kind='texture', selected=True, bundled=True)]
        current.fulfill(json=dict(data, hair_edits=rows))
        hair = overlay.locator('#export-review-hair')
        expect(hair).to_contain_text('Some hair colours could not be checked')
        expect(hair).to_contain_text('Unticked edits use the installed colours')
        expect(hair).to_contain_text('donor costume')
        hair.locator('summary').click()
        expect(hair).to_contain_text('Included with material')
        expect(hair).to_contain_text('Characters/Fixture/T_Custom')
        expect(hair).to_contain_text('Characters/Fixture/MI_Parent')
        expect(hair).to_contain_text(colour)
        expect(confirm).to_be_enabled()
        assert review.evaluate('Object.values(sidebarData).map(i => i.selected)') == [True, False, True, False]
        expect(filename).to_have_value('Linked fixture')
        assert destination.input_value() == 'export'
        checks.append('Review mod shows shared, included, omitted and unverified hair edits without changing selection.')
        conflict_response.update(default=False, mods=False)
        confirm.click()
        wait_for_request(pending, 'linked texture export')
        assert installs[-1]['body']['items'] == ['Characters/Fixture/SK_Body', 'Characters/Fixture/T_Body']
        assert not installs[-1]['body']['copy_to_mods']
        pending.pop().fulfill(json={'ok': True, 'pak_path': 'D:/Fixture/Linked.pak', 'applied': ['mesh SK_Body', 'mat MI_Body', 'tex T_Body']})
        expect(overlay.get_by_role('heading', name='Mod exported', exact=True)).to_be_visible()
        review.evaluate("""() => {
          sidebarData.mesh.selected = false; sidebarData.material.selected = true;
          sidebarData.material.export_links = ['Characters/Fixture/T_Absent'];
          renderSidebar(); doInstallMod();
        }""")
        expect(confirm).to_be_disabled()
        expect(warning).to_contain_text('Characters/Fixture/T_Absent (missing from the Mod tray)')
        expect(primary).to_have_text('Back to Mod tray')
        expect(confirm).to_be_hidden()
        expect(include).to_have_count(0)
        assert not errors, errors
        checks.append('Review mod shows bundled materials, checks exact texture paths and only includes available links on request')

        review.evaluate("""() => {
          sidebarData.material.selected = false;
          renderSidebar(); doInstallMod();
        }""")
        filename.fill('MyRecolour')
        destination.select_option('install')
        show_options()
        kit = overlay.locator('#export-review-kit')
        kit.check()
        before = len(installs)
        conflict_response.update(default=True, mods=True, export_check='existing',
                                 replacement_check='old approval', suggested_name='MyRecolour_2')
        confirm.click()
        keep = overwrite.get_by_role('button', name='Keep both')
        expect(keep).to_be_visible()
        expect(overwrite.locator('button.primary:visible')).to_have_text('Keep both')
        expect(review.locator('#confirm-overwrite-cancel')).to_be_focused()
        expect(overwrite).to_contain_text('MyRecolour_2')
        expect(overwrite).to_contain_text('same assets')
        overwrite.locator('.modal').screenshot(path=str(report / 'keep-both.png'), animations='disabled')
        keep.press('Enter')
        expect(filename).to_be_focused()
        expect(filename).to_have_value('MyRecolour_2')
        expect(destination).to_have_value('install')
        expect(kit).to_be_checked()
        assert len(installs) == before
        # Another writer took the suggested name before the user confirmed it.
        conflict_response.update(default=False, mods=True, suggested_name='MyRecolour_3')
        confirm.click()
        expect(overwrite).to_contain_text('MyRecolour_3')
        keep.click()
        expect(filename).to_have_value('MyRecolour_3')
        assert len(installs) == before
        conflict_response.clear()
        conflict_response.update(default=False, mods=False, export_check='new')
        with review.expect_request('**/api/check_mod_conflict?**') as rechecked:
            confirm.click()
        assert 'mod_name=MyRecolour_3&copy_to_mods=1&release_kit=1' in rechecked.value.url
        wait_for_request(pending, 'keep both')
        request_body = installs[-1]['body']
        assert request_body['mod_name'] == 'MyRecolour_3'
        assert request_body['items'] == ['Characters/Fixture/T_Body']
        assert request_body['copy_to_mods'] and request_body['release_kit']
        assert request_body['export_check'] == 'new' and 'replacement_check' not in request_body
        pending.pop().fulfill(json={'ok': True, 'pak_path': 'D:/Fixture/MyRecolour_3.pak', 'applied':['tex T_Body']})
        expect(overlay.get_by_role('heading', name='Mod exported', exact=True)).to_be_visible()
        assert not errors, errors
        checks.append('Keep both preserves the destination, selected edits and release kit, rechecks each name and drops old approvals')
        for target in ('export', 'install'):
            review.locator('#export-review-refresh').click()
            destination.select_option(target)
            show_options()
            kit.check()
            confirm.click()
            wait_for_request(pending, 'release kit')
            pending.pop().fulfill(json={'ok': False, 'built': True, 'kit_failed': True,
                                        'pak_path': 'D:/Fixture/MyRecolour_3.pak',
                                        'error': 'The release kit changed during export.'})
            expect(overlay.get_by_role('heading', name='Mod exported, release kit failed')).to_be_visible()
            expect(overlay).to_contain_text('The release kit changed during export.')
            expect(overlay).not_to_contain_text('Installation failed')
            expect(primary).to_have_text('Retry export')
            assert ('The mod was not installed.' in overlay.inner_text()) == (target == 'install')
            expect(overlay.locator('#export-review-reveal')).to_be_visible()
        assert not errors, errors
        checks.append('A release kit failure keeps the built mod visible and distinguishes a skipped installation')
    finally:
        for route in pending + held_checks:
            try:
                route.abort('failed')
            except Exception:
                pass
        review.close()
    run_linked_texture_feedback_checks(context, url, report, checks)
    run_export_in_place_checks(context, url, report, checks)
    run_export_review_glyph_checks(context, url, report, checks)
    run_import_dialog_glyph_checks(context, url, report, checks)


def run_linked_texture_feedback_checks(context, url, report, checks):
    tab = context.new_page()
    synthetic_dependencies(tab)
    errors, held = [], []
    tab.on('pageerror', lambda error: errors.append(str(error)))
    tab.route('**/api/skin_swapper/status*', lambda route: held.append(route))
    try:
        tab.set_viewport_size({'width': 1024, 'height': 540})
        tab.goto(url)
        tab.wait_for_function('window.AtelierExportReview && window.atelierProject?.()')
        tab.wait_for_selector('#grid-area .card')
        tab.evaluate("""() => {
          window.recheckLinks = (hold = false) => {
            sidebarData = {
              material: {token:'m', name:'M', game_rel:'Fixture/M', file_type:'material',
                selected:true, export_links:['Fixture/T', 'Fixture/T', 'Fixture/Other']},
              ...Object.fromEntries(Array.from({length:10}, (_, i) => [i, {
                token:String(i), name:'Edit ' + i, game_rel:'Fixture/' + i, file_type:'texture', selected:true
              }])),
              first: {token:'t', name:'T', game_rel:'Fixture/T', file_type:'texture', selected:false},
              second: {token:'u', name:'Other', game_rel:'Fixture/Other', file_type:'texture', selected:false},
            };
            if (hold) sidebarData.mesh = {token:'mesh', file_type:'mesh', name:'Mesh',
              game_rel:'Characters/1015/1015101/Mesh', selected:true};
            renderSidebar(); return doInstallMod();
          };
          window.joins = [];
          window.inclusions = [];
          new MutationObserver(records => {
            for (const record of records) for (const node of record.addedNodes) {
              if (node.dataset?.trace === 'inclusion') inclusions.push([
                node.closest('li').querySelector('code').textContent,
                node.firstChild.getAnimations()[0]?.effect.getTiming().duration,
              ]);
            }
          }).observe(document.body, {childList:true, subtree:true});
          // Preferences can refresh while the row appears (e.g. density changes).
          // An unchanged effective Full policy must not consume the new cue.
          new MutationObserver(records => {
            if (records.some(record => record.target.matches('.export-review-stitch[data-joining]'))) {
              window.dispatchEvent(new Event('atelier:preferences'));
            }
          }).observe(document.body, {subtree:true, attributes:true, attributeFilter:['data-joining']});
          window.ends = []; window.firstEndKeptCue = null;
          document.addEventListener('animationstart', e => {
            if (e.animationName !== 'export-link-stitch') return;
            joins.push([e.target.closest('li').querySelector('code').textContent, e.pseudoElement]);
            if (joins.length === 1) {
              // One pseudo-element may finish before the browser delivers
              // all events for its peer. It must not cancel both halves.
              e.target.dispatchEvent(new AnimationEvent('animationend', {
                animationName: e.animationName, pseudoElement: e.pseudoElement, elapsedTime: .18,
              }));
              firstEndKeptCue = e.target.hasAttribute('data-joining');
            }
          });
          document.addEventListener('animationend', e => {
            if (e.animationName === 'export-link-stitch' && e.isTrusted) {
              ends.push([e.pseudoElement, Math.round(e.elapsedTime * 1000)]);
            }
          });
        }""")
        panel = tab.locator('.export-review-modal')
        include = panel.locator('#export-review-include-links')
        labels = panel.get_by_text('Texture included', exact=True)
        for mode, reduced, forced in (('full', False, False), ('calm', False, False), ('off', False, False),
                                      ('full', True, False), ('full', False, True)):
            tab.emulate_media(reduced_motion='reduce' if reduced else 'no-preference',
                              forced_colors='active' if forced else 'none')
            tab.locator('#settings-motion').select_option(mode, force=True)
            tab.evaluate('inclusions.length = 0; joins.length = 0; ends.length = 0; firstEndKeptCue = null; recheckLinks()')
            expect(include).to_have_accessible_description('2 linked textures needed for export.')
            panel.get_by_role('button', name='Find the fix', exact=True).click()
            expect(include).to_be_focused()
            assert include.evaluate("el => el.classList.contains('is-export-fix-target')") == (
                mode == 'full' and not reduced and not forced), (mode, reduced, forced)
            expect(labels).to_have_count(0)
            include.click()
            expect(labels).to_have_count(2)
            expect(labels.first).to_be_in_viewport()
            expect(panel.locator('#export-review-confirm')).to_be_enabled()
            expect(panel).to_have_accessible_description('T Texture included Fixture/T')
            # Wait through the entire one-shot, including in modes where nothing should move.
            tab.wait_for_function("!document.querySelector('.export-review-stitch[data-joining]')")
            animated = mode == 'full' and not reduced and not forced
            expected = [['Fixture/T', side] for side in ('::after', '::before')]
            actual, ended, early = tab.evaluate('[joins, ends, firstEndKeptCue]')
            assert sorted(actual) == (expected if animated else []), (mode, reduced, forced, actual)
            assert tab.evaluate('inclusions') == ([['Fixture/T', 320]] if animated else [])
            expect(panel.locator('.north-trace')).to_have_count(0)
            assert early is (True if animated else None), (mode, reduced, forced, early)
            assert sorted(ended) == ([['::after', 180], ['::before', 180]] if animated else []), ended
            panel.screenshot(path=str(report / ('linked-row-' + ('forced' if forced else 'reduced' if reduced else mode) + '.png')))
            panel.locator('#export-review-refresh').click()
            expect(labels).to_have_count(0)
            tab.keyboard.press('Escape')
            tab.evaluate('doInstallMod()')
            expect(labels).to_have_count(0)
            expect(panel).not_to_have_attribute('aria-describedby', 'export-review-linked-row')

        tab.emulate_media(reduced_motion='no-preference', forced_colors='none')
        # Missing files still take priority over feedback on the rows that were fixed.
        tab.evaluate("""async () => {
          await recheckLinks();
          sidebarData.material.export_links.push('Fixture/Missing');
          return doInstallMod();
        }""")
        include.click()
        expect(labels).to_have_count(2)
        expect(panel.locator('#export-review-links')).to_be_in_viewport()
        expect(panel.locator('button.primary:visible')).to_have_text('Back to Mod tray')
        expect(panel.locator('#export-review-confirm')).to_be_disabled()
        expect(panel.locator('[data-joining]')).to_have_count(0)
        assert not tab.evaluate('joins.length || inclusions.length')
        # Real refresh, held at its asynchronous skin availability check. No receipt or
        # export action until it returns; a changed selection cannot earn a cue.
        def release_status():
            for _ in range(80):
                if held:
                    break
                tab.wait_for_timeout(25)
            assert len(held) == 1
            held.pop().fulfill(json={'available': False, 'reasons':['Fixture']})

        tab.evaluate('joins.length = 0; void recheckLinks(true)')
        release_status()
        include.click()
        expect(labels).to_have_count(0)
        expect(panel.locator('#export-review-confirm')).to_be_disabled()
        tab.evaluate('sidebarData.first.selected = false')
        release_status()
        expect(panel.get_by_role('alert')).to_contain_text('Refresh the review')
        expect(panel.get_by_role('alert')).to_be_in_viewport(ratio=1)
        expect(panel.locator('#export-review-title')).to_be_in_viewport(ratio=1)
        expect(panel.locator('button.primary:visible')).to_have_text('Refresh review')
        expect(labels).to_have_count(0)
        panel.locator('#export-review-refresh').click()
        release_status()
        include.click()
        tab.keyboard.press('Escape')
        release_status()
        tab.wait_for_timeout(200)
        expect(panel).to_be_hidden()
        assert not tab.evaluate('joins')
        assert not errors, errors
        checks.append('A verified link joins once on the exact row in Full only; no replay, stale feedback or reopen after dismissal')
    finally:
        tab.close()


def run_import_dialog_glyph_checks(context, url, report, checks):
    """Edit All: the glyph reports the real job, and the count stays in the text."""
    tab = context.new_page()
    errors = []
    tab.on('pageerror', lambda error: errors.append(str(error)))
    host = '#import-stage > [data-atelier-motion="glyph"]'
    items = "[{game_rel:'A'},{game_rel:'B'}]"
    try:
        tab.goto(url)
        tab.wait_for_function('window.AtelierImportDialog && window.AtelierMotion?.glyph && window.atelierProject?.()')
        tab.evaluate(f"document.getElementById('prog-overlay').classList.add('active'); AtelierImportDialog.begin({items})")
        glyph = tab.locator(host)
        assert glyph.count() == 1 and glyph.get_attribute('data-glyph-state') == 'busy' and glyph.get_attribute('data-glyph-tier') == 'stage'
        assert glyph.get_attribute('data-glyph-asset') in (None, ''), 'A batch names no one asset'
        # Wait for #prog-box's modal unfold spring so we measure the settled 211 × 176 Stage slot.
        tab.wait_for_function("document.getElementById('prog-box')?.getAnimations().length === 0", timeout=4000)
        box = glyph.bounding_box()
        assert box['width'] == 211 and box['height'] == 176, box
        assert glyph.locator('.glyph-piece').first.evaluate('el=>getComputedStyle(el).stroke') != 'none', 'The halo has no colour'
        tab.evaluate("AtelierImportDialog.progress({game_rel:'A', ok:true, name:'A'})")
        assert glyph.get_attribute('data-glyph-state') == 'busy', 'An item finishing is not a result'
        assert tab.locator('.am-import-ink-flight').count() == 0
        cases = (({'results': [1, 2], 'total': 2}, 'success', 'Imported 2 textures'),
                 ({'results': [1], 'total': 2, 'error': 'Fixture failure'}, 'warning', 'Imported with warnings'),
                 ({'results': [], 'total': 2, 'error': 'Fixture failure'}, 'error', 'Import failed'),
                 ({'results': [], 'total': 2, 'error': 'Cancelled'}, 'info', 'Import cancelled'))
        for data, state, title in cases:
            tab.evaluate(f"AtelierImportDialog.begin({items})")
            assert glyph.get_attribute('data-glyph-state') == 'busy'
            tab.evaluate('data=>AtelierImportDialog.finish(data)', data)
            assert glyph.get_attribute('data-glyph-state') == state, state
            assert tab.locator('#import-status-title').inner_text() == title
            assert tab.locator(host).count() == 1
            tab.wait_for_timeout(1900)
            tab.screenshot(path=str(report / f'import-glyph-{state}.png'))
        tab.evaluate('AtelierImportDialog.abandon()')
        assert tab.locator('#import-stage').evaluate('el=>el.childElementCount') == 0
        tab.evaluate("""items => {
          const original = AtelierMotion.glyph;
          try {
            for (const failure of ['missing', 'mount']) {
              AtelierMotion.glyph = failure === 'missing' ? undefined : {mount: () => { throw Error('Fixture mount failure'); }};
              AtelierImportDialog.begin(items);
              if (document.getElementById('import-stage').childElementCount) throw Error('Failed glyph left its host');
              AtelierImportDialog.finish({results: [1, 2], total: 2});
              if (document.getElementById('import-status-title').textContent !== 'Imported 2 textures') throw Error('Lost the result text');
            }
          } finally { AtelierMotion.glyph = original; }
        }""", [{'game_rel': 'A'}, {'game_rel': 'B'}])
        assert not errors, errors
        checks.append('Edit All import shows the glyph at Stage size, forms each real result with the count in text, and works without the glyph')
    finally:
        tab.close()


SNAPSHOT = """{project:'Smoke A', modName:'Glyph fixture', copyToMods:false, modsPath:'', skipped:0, excluded:[],
  included:[{name:'Body', game_rel:'Characters/1015/1015101/Materials/MI_1015101_Body', file_type:'material'},
            {name:'T_1015101_Cape_D', game_rel:'Characters/1015/1015101/Textures/T_1015101_Cape_D', file_type:'texture'}]}"""


def run_export_in_place_checks(context, url, report, checks):
    """Real progress and local recovery in the same compact Review pane."""
    tab = context.new_page()
    tab.set_viewport_size({'width': 900, 'height': 600})
    errors = []
    tab.on('pageerror', lambda error: errors.append(str(error)))
    try:
        tab.goto(url)
        tab.wait_for_function('window.AtelierExportReview && window.atelierProject?.()')
        tab.evaluate(f"""() => {{
          document.querySelectorAll('#project-overlay,#setup-overlay,#update-overlay').forEach(e=>e.classList.remove('active'));
          window.paneBatch = {{...{SNAPSHOT}, batch: true}};
          window.paneSingle = {{...{SNAPSHOT}}};
          window.paneCallbacks = {{confirm() {{}}, refresh() {{}}, reveal() {{}}, settings() {{}}}};
          window.paneJob = {{id:'batch-progress-fixture', project:'Smoke A', kind:'export',
            state:'running', stage:'Encoding texture…', can_cancel:true, current:1, total:3, updated:5}};
          window.openPane = snapshot => AtelierExportReview.open(snapshot, paneCallbacks);
          openPane(paneBatch);
          document.querySelector('.export-review-banner').hidden = false;
        }}""")
        # Wait for the modal's unfold spring to settle before snapshotting paneTitleY.
        tab.wait_for_function("document.querySelector('.export-review-modal')?.getAnimations().length === 0", timeout=4000)
        tab.evaluate("""() => {
          window.paneTitleY = document.querySelector('#export-review-title').getBoundingClientRect().top;
          AtelierExportReview.checking(paneBatch);
        }""")
        panel = tab.locator('.export-review-modal')
        title = panel.get_by_role('heading', name='Checking export destinations…')
        expect(title).to_be_visible()
        assert abs(title.bounding_box()['y'] - tab.evaluate('paneTitleY')) < 1, 'Review art must not move the heading'
        tab.evaluate('AtelierExportReview.start(paneBatch); AtelierExportReview.attachJob(paneBatch,paneJob)')
        status = panel.locator('#export-job-stage')
        progress = panel.locator('#export-job-count')
        expect(status).to_have_text('Encoding texture…')
        expect(progress).to_have_text('1 of 3 profile variants processed')
        assert status.evaluate("(node) => !node.closest('[aria-busy=true]')"), 'Do not mute the live phase'
        tab.evaluate("""() => {
          window.initialPhaseText = document.querySelector('#export-job-stage').firstChild;
          AtelierExportReview.jobProgress({...paneJob, updated:6, current:2});
          AtelierExportReview.jobProgress({...paneJob, updated:4, stage:'Stale phase…', current:0});
        }""")
        expect(progress).to_have_text('2 of 3 profile variants processed')
        expect(status).to_have_text('Encoding texture…')
        assert status.evaluate('(node) => node.firstChild === initialPhaseText'), 'Do not re-announce the same phase'
        panel.screenshot(path=str(report / 'export-measured-progress.png'), animations='disabled')
        tab.evaluate("AtelierExportReview.jobProgress({...paneJob, updated:7, current:2, total:0, stage:'Verifying…'})")
        expect(status).to_have_text('Verifying…')
        expect(progress).to_be_hidden()
        tab.evaluate("document.getElementById('menu-btn').focus(); AtelierExportReview.finish(paneBatch, {ok:false,error:'Fixture output could not be written.'})")
        expect(tab.locator('#menu-btn')).to_be_focused()
        retry = panel.get_by_role('button', name='Retry export')
        expect(retry).to_be_visible()
        expect(retry).to_have_accessible_description('Fixture output could not be written.')
        assert not panel.locator('.export-review-body').evaluate("""(node) => node.getAnimations().some(
          a => a.effect.getKeyframes().some(k => k.translate || k.transform))"""), 'Failure must not move the body'
        assert not panel.locator('canvas.north-star-stage').count()
        tab.set_viewport_size({'width': 429, 'height': 390})
        tab.emulate_media(reduced_motion='reduce', forced_colors='active')
        retry.scroll_into_view_if_needed()
        expect(retry).to_be_in_viewport()
        expect(retry).to_have_accessible_description('Fixture output could not be written.')
        tab.screenshot(path=str(report / 'export-local-recovery.png'), animations='disabled')
        panel.get_by_role('button', name='Close').click()
        tab.set_viewport_size({'width': 900, 'height': 600})
        tab.emulate_media(reduced_motion='no-preference', forced_colors='none')

        tab.evaluate("""() => {
          window.cancelRequests = [];
          AtelierJobs.cancelCurrent = () => new Promise(resolve => cancelRequests.push(resolve));
          openPane(paneSingle);
          AtelierExportReview.start(paneSingle);
          AtelierExportReview.attachJob(paneSingle, {...paneJob, id:'single-fixture'});
          const cancel = document.getElementById('export-job-cancel');
          cancel.focus(); cancel.click(); cancel.click();
        }""")
        expect(progress).to_be_hidden()
        cancel = panel.get_by_role('button', name='Cancel export')
        assert tab.evaluate('cancelRequests.length') == 1, 'One click while cancelling must not send another request'
        tab.evaluate("cancelRequests[0]({ok:false,error:'Cancel refused by the worker.'})")
        expect(cancel).to_be_focused()
        expect(cancel).to_have_accessible_description('Cancel refused by the worker.')
        expect(panel.get_by_role('alert')).to_have_text('Cancel refused by the worker.')
        tab.evaluate("""() => {
          document.getElementById('export-job-cancel').click();
          AtelierExportReview.finish(paneSingle, {ok:false,error:'Export ended while cancelling.'});
          cancelRequests[1]({ok:false,error:'Old cancellation result'});
        }""")
        expect(panel.get_by_role('heading',name='Export failed')).to_be_visible()
        expect(panel.get_by_role('button',name='Retry export')).to_have_accessible_description('Export ended while cancelling.')
        expect(panel.get_by_text('Old cancellation result')).to_have_count(0)
        assert not errors, errors
        checks.append('Review: stable heading, measured batch count, quiet updates, focus-safe still failure and same-job cancellation recovery')
    finally:
        tab.close()


def run_export_review_glyph_checks(context, url, report, checks):
    """The stage through a build: carries on, forms the real result, and a reopened result is still."""
    tab = context.new_page()
    errors = []
    tab.on('pageerror', lambda error: errors.append(str(error)))
    stage = "document.querySelector('.export-review-stage')"
    settled = """async () => {
      const svg = document.querySelector('.export-review-stage svg'), a = svg.innerHTML;
      await new Promise(r => setTimeout(r, 250));
      return svg.innerHTML === a;
    }"""
    try:
        tab.goto(url)
        tab.wait_for_function('window.AtelierExportReview && window.AtelierMotion?.glyph && window.atelierProject?.()')
        tab.emulate_media(reduced_motion='no-preference')
        tab.evaluate(f"""() => {{
          window.reviewSnapshot = Object.freeze({SNAPSHOT});
          document.getElementById('update-overlay')?.remove();
          AtelierExportReview.open(reviewSnapshot, {{confirm(){{}}, refresh(){{}}, settings(){{}}, reveal(){{}}, locateTexture(item){{ return () => window.openedWarningPath = item.game_rel; }}}});
        }}""")
        assert tab.evaluate(f"{stage}.childNodes.length") == 0, 'The review itself shows no glyph'

        # Busy after busy carries on in the same glyph, and only a real result changes it.
        tab.evaluate(f"AtelierExportReview.checking(reviewSnapshot); window.reviewSvg = {stage}.querySelector('svg')")
        tab.evaluate("AtelierExportReview.start(reviewSnapshot)")
        tab.wait_for_timeout(1500)
        busy = tab.evaluate(f"({{same: {stage}.querySelector('svg') === reviewSvg, state: {stage}.dataset.glyphState, tier: {stage}.dataset.glyphTier, staging: AtelierExportReview.staging('busy')}})")
        assert busy == {'same': True, 'state': 'busy', 'tier': 'stage', 'staging': True}, busy
        assert not tab.evaluate(settled), 'Working should keep moving'
        tab.evaluate("AtelierExportReview.finish(reviewSnapshot, {ok:true, pak_path:'D:/Fixture/Glyph.pak', applied:[], skipped:[]})")
        done = tab.evaluate(f"({{same: {stage}.querySelector('svg') === reviewSvg, state: {stage}.dataset.glyphState, staging: AtelierExportReview.staging('success')}})")
        assert done == {'same': False, 'state': 'success', 'staging': True}, done
        assert tab.locator('.export-review-stage canvas.north-star-stage').is_visible()
        assert tab.locator('.export-review-modal').get_attribute('data-worklight') is None
        tab.locator('.export-review-stage canvas.north-star-stage').wait_for(state='detached', timeout=4000)
        assert tab.get_by_role('heading', name='Mod exported', exact=True).is_visible()
        assert tab.get_by_role('button', name='Show exported files', exact=True).is_enabled()
        main_action = tab.locator('.export-review-modal button.primary:visible')
        expect(main_action).to_have_text('Show exported files')
        assert main_action.evaluate('b => getComputedStyle(b).color !== getComputedStyle(b).backgroundColor')
        # Complete has short holds of its own, so wait until nothing has changed for longer than any of them.
        for _ in range(12):
            if tab.evaluate(settled.replace('250', '800')):
                break
        else:
            raise AssertionError('The result never settled')
        halo = tab.evaluate(f"(()=>{{const p={stage}.querySelector('.glyph-piece'),m=document.querySelector('.export-review-modal');return [getComputedStyle(p).stroke,getComputedStyle(m).backgroundColor]}})()")
        probe = tab.evaluate("(c)=>{const d=document.createElement('div');d.style.color=c;document.body.append(d);const v=getComputedStyle(d).color;d.remove();return v}", halo[0])
        assert probe == tab.evaluate("(c)=>{const d=document.createElement('div');d.style.color=c;document.body.append(d);const v=getComputedStyle(d).color;d.remove();return v}", halo[1]), halo
        tab.locator('.export-review-modal').screenshot(path=str(report / 'export-review-glyph-success.png'))
        checks.append('Export review: busy carries on through checking and building, then a single North Star assembly hands off to the still finished glyph')

        # A reopened result is still.
        tab.keyboard.press('Escape')
        tab.locator('#export-review-overlay').wait_for(state='hidden')
        tab.locator('#export-last-result').click(force=True)
        assert tab.evaluate(f"{stage}.dataset.glyphState") == 'success'
        assert tab.evaluate(settled)
        assert tab.locator('.export-review-modal').get_attribute('data-worklight') is None
        # From the review, which has no glyph, the result mounts already finished.
        tab.evaluate("""() => {
          document.querySelector('#export-review-overlay').classList.remove('active');
          AtelierExportReview.open(reviewSnapshot, {confirm(){}, refresh(){}, settings(){}, reveal(){}, locateTexture(item){ return () => window.openedWarningPath = item.game_rel; }});
        }""")
        assert tab.evaluate(f"{stage}.childNodes.length") == 0
        tab.evaluate("document.getElementById('export-last-result').click()")
        assert tab.evaluate(f"{stage}.dataset.glyphState") == 'success'
        assert tab.evaluate(settled), 'A reopened result should not play again'

        for mode, reduced, colours in (('calm', 'no-preference', 'none'), ('off', 'no-preference', 'none'),
                                        ('full', 'reduce', 'none'), ('full', 'no-preference', 'active')):
            tab.emulate_media(reduced_motion=reduced, forced_colors=colours)
            tab.evaluate("(mode) => window.dispatchEvent(new StorageEvent('storage', {key: 'atelier.motion', newValue: mode}))", mode)
            tab.evaluate("AtelierExportReview.start(reviewSnapshot); AtelierExportReview.finish(reviewSnapshot, {ok:true, pak_path:'D:/Fixture/Glyph.pak'})")
            assert tab.evaluate(settled), f'Completion must stay still with {mode=}, {reduced=} and {colours=}'
        tab.emulate_media(reduced_motion='no-preference', forced_colors='none')
        tab.evaluate("window.dispatchEvent(new StorageEvent('storage', {key: 'atelier.motion', newValue: 'full'}))")
        tab.evaluate("AtelierExportReview.start(reviewSnapshot)")
        tab.keyboard.press('Escape')
        tab.locator('#export-review-overlay').wait_for(state='hidden')
        tab.evaluate("AtelierExportReview.finish(reviewSnapshot, {ok:true, pak_path:'D:/Fixture/Glyph.pak'})")
        assert not tab.locator('#export-review-overlay').is_visible(), 'A hidden export must not reopen itself'
        tab.locator('#export-last-result').click(force=True)
        assert tab.evaluate(settled), 'A result finished while hidden must not replay'

        # Each outcome maps as SPEC section 7 says.
        for result, want, title in (
            ("{ok:true, pak_path:'D:/F.pak', applied:[], skipped:['T_1015101_Cape_D: PNG missing and decode failed — re-import this texture']}", 'warning', 'Mod exported with warnings'),
            ("{ok:false, built:true, pak_path:'D:/F.pak', error:'Copy failed', applied:[], skipped:[]}", 'warning', 'Export built; copy failed'),
            ("{ok:false, error:'The build failed. Check the export folder is writable.', applied:[], skipped:[]}", 'error', 'Export failed'),
            ("{ok:false, cancelled:true, error:'Export cancelled.', applied:[], skipped:[]}", 'info', 'Export cancelled'),
        ):
            tab.evaluate("AtelierExportReview.start(reviewSnapshot)")
            assert tab.evaluate(f"{stage}.dataset.glyphState") == 'busy'
            tab.wait_for_function(f"""() => {{
              const svg={stage}.querySelector('svg');
              if (window.lastBusyGlyph !== svg) {{ window.lastBusyGlyph = svg; window.lastBusyMark = svg.innerHTML; }}
              return svg.innerHTML !== window.lastBusyMark;
            }}""", timeout=4500)
            tab.evaluate(f"AtelierExportReview.finish(reviewSnapshot, {result})")
            got = tab.evaluate(f"({{state: {stage}.dataset.glyphState, title: document.getElementById('export-review-title').textContent}})")
            assert got == {'state': want, 'title': title}, got
            expect(main_action).to_have_text({
                'Mod exported with warnings': 'Go to texture',
                'Export built; copy failed': 'Check mods folder',
                'Export failed': 'Retry export',
                'Export cancelled': 'Review current selection',
            }[title])
            if title == 'Mod exported with warnings':
                assert tab.get_by_text('1 texture skipped', exact=True).is_visible()
                assert tab.get_by_text('Cape texture could not be read.', exact=True).is_visible()
                assert tab.get_by_text('Re-import this texture and export again.', exact=True).is_visible()
                assert tab.locator('.export-review-modal').get_attribute('data-worklight') is None
                tab.get_by_role('button',name='Go to texture',exact=True).click()
                assert tab.evaluate('openedWarningPath') == 'Characters/1015/1015101/Textures/T_1015101_Cape_D'
                tab.locator('#export-last-result').click(force=True)
            tab.wait_for_timeout(1500)
            tab.locator('.export-review-modal').screenshot(path=str(report / f'export-review-glyph-{want}-{title.split()[1].strip(";")}.png'))
        checks.append('Export review: a reopened result is still; warnings, a failed copy, failure and cancelling each draw their own state, and a new build moves again')
        tab.evaluate("""() => {
          AtelierExportReview.start(reviewSnapshot);
          AtelierExportReview.finish(reviewSnapshot, {ok:true, kept_export:true, pak_path:'D:/F.pak',
            compatibility:{state:'incompatible', message:'Game checker found incompatible packages.',
              block_install:true, findings:[{code:'CORRUPT_CONTAINER',package_name:'/Game/Test',message:'Missing UCAS'}]}});
        }""")
        expect(tab.get_by_role('heading', name='Mod exported with warnings')).to_be_visible()
        assert tab.evaluate(f"{stage}.dataset.glyphState") == 'warning'
        expect(tab.get_by_text('Installation was withheld', exact=False)).to_be_visible()
        expect(tab.locator('p.export-review-notice', has_text='Game checker found incompatible packages.')).to_be_visible()
        tab.locator('summary', has_text='Build report').click()
        expect(tab.get_by_text('CORRUPT_CONTAINER', exact=False)).to_be_visible()
        expect(tab.get_by_role('button', name='Show exported files', exact=True)).to_be_visible()
        tab.locator('.export-review-modal').screenshot(path=str(report / 'export-review-game-checker.png'))
        tab.evaluate("""() => {
          AtelierExportReview.start(reviewSnapshot);
          AtelierExportReview.finish(reviewSnapshot, {ok:true, pak_path:'D:/F.pak',
            compatibility:{state:'unavailable', message:'Game checker unavailable.',findings:[]}});
        }""")
        expect(tab.get_by_role('heading', name='Mod exported', exact=True)).to_be_visible()
        expect(tab.locator('p.muted', has_text='Game checker unavailable.')).to_be_visible()
        checks.append('Game compatibility receipt: incompatible files remain export-only, warning glyph and findings; unavailable checker does not imply a pass')
        tab.evaluate("""() => {
          _activeProjectName = 'Smoke A';
          const item = {...reviewSnapshot.included[1], token:'verified'};
          sidebarData = {verified:item};
          const row = document.createElement('div');
          row.className = 'sb-item'; row.dataset.token = item.token;
          row.textContent = 'Verified texture row'; document.getElementById('sidebar-list').append(row);
          const open = locateExportTexture('Smoke A',item);
          window.warningFocus = {action:!!open, stale:!!locateExportTexture('Smoke B',item),
            wrongPath:!!locateExportTexture('Smoke A',{...item,game_rel:'Characters/Elsewhere/T_1015101_Cape_D'})};
          window.nextWarning = (dupe=false) => {
            const snapshot = Object.freeze({...reviewSnapshot, included:dupe
              ? [item,{...item,token:'other',game_rel:'Other/T_1015101_Cape_D'}] : [item]});
            AtelierExportReview.open(snapshot,
              {confirm(){}, refresh(){}, settings(){}, reveal(){}, locateTexture:i=>locateExportTexture('Smoke A',i)});
            AtelierExportReview.start(snapshot);
            AtelierExportReview.finish(snapshot, {ok:true, skipped:['T_1015101_Cape_D: PNG missing and decode failed']});
          };
        }""")
        assert tab.evaluate('warningFocus') == {'action': True, 'stale': False, 'wrongPath': False}
        tab.evaluate('nextWarning()')
        tab.get_by_role('button', name='Go to texture', exact=True).click()
        assert tab.evaluate('document.activeElement.dataset.token') == 'verified'
        tab.evaluate('nextWarning(true)')
        expect(main_action).to_have_text('Review current selection')
        assert not tab.get_by_role('button', name='Go to texture', exact=True).count()
        assert tab.get_by_text('Review the build report before testing this mod.', exact=True).is_visible()
        checks.append('A single exact skipped texture goes to the same-project Mod tray row with focus; duplicate paths and changed projects do not guess')
        assert not errors, errors
    finally:
        tab.close()
