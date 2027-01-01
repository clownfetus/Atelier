# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Skin Swapper export review: read-only IDs, live rule checks and the build request.

Status, plan, conflict and build routes are intercepted; nothing is built or written."""

MESH = 'Characters/1024/1024503/Meshes/SK_1024_1024503'
CLOAK = 'Characters/1025/1025001/Meshes/10251/SK_10251_1025001'
DAGGER = 'Characters/1025/1025001/Meshes/10250/SK_10250_1025001'
FORMS = {MESH: 0, CLOAK: 1, DAGGER: 0}


def run_skin_swapper_review_checks(page, context, url, report, checks):
    tab = context.new_page()
    errors, builds, plans, late_plans = [], [], [], []
    status = {'available': True, 'template': True, 'enabled': True, 'reasons': []}
    tab.on('pageerror', lambda error: errors.append(str(error)))

    def plan(route):
        body = route.request.post_data_json
        plans.append(body)
        problems = [] if (body.get('author') or '').strip() else ['Author is required.']
        entries = [{'game_rel': item['game_rel'], 'sculpt': FORMS[item['game_rel']]} for item in body['meshes']]
        result = {'ok': True, 'entries': entries, 'problems': problems, 'status': status}
        if body.get('author') == 'Pending author':
            late_plans.append((route, result))
        else:
            route.fulfill(json=result)

    def build(route):
        body = route.request.post_data_json
        builds.append(body)
        name = body['mod_name']
        folder = f'/Game/Marvel/ProjectGalacta/Meshes/1024/1024503/{name}'
        route.fulfill(json={'ok': True, 'pak_path': f'D:/Fixture/{name}_9999999_P.pak', 'skipped': [],
                            'applied': [f'mesh SK_1024_1024503 -> {folder}/',
                                        f'config GAL_{name} (hero 1024, skin 1024503, form 0)'],
                            'artifacts': [], 'galacta_folder': folder,
                            'galacta_meshes': [{'form': 0, 'path': f'{folder}/SK_1024_1024503.SK_1024_1024503'}]})

    tab.route('**/api/skin_swapper/status', lambda route: route.fulfill(json=status))
    tab.route('**/api/skin_swapper/plan', plan)
    tab.route('**/api/skin_swapper/build', build)
    tab.route('**/api/check_mod_conflict?**', lambda route: route.fulfill(json={'default': False, 'mods': False}))
    try:
        tab.goto(url)
        tab.wait_for_function('window.AtelierExportReview && window.atelierProject?.()')
        tab.wait_for_selector('#grid-area .card')
        tab.evaluate("""mesh => {
          try { localStorage.removeItem('atelier.skinSwapper.author'); } catch (_) {}
          _pathLabels['Characters/1024'] = 'Hela'; _pathLabels['Characters/1024/1024503'] = 'The Redeemed';
          _modsFolderSet = false;
          sidebarData = {
            mesh: {name: 'SK_1024_1024503', game_rel: mesh, file_type: 'mesh', selected: true},
            tex: {name: 'T_Body_D', game_rel: 'Characters/1024/1024503/Textures/T_Body_D', file_type: 'texture', selected: true},
          };
          document.getElementById('mod-name-input').value = 'RedeemedRedux';
          updateInstallBtn(); doInstallMod();
        }""", MESH)
        tab.wait_for_selector('#export-review-overlay.active input[name="export-format"]')
        destination = tab.get_by_role('combobox', name='Destination')
        assert destination.input_value() == 'export'
        assert destination.locator('option[value="install"]').is_disabled()
        assert tab.locator('input[name="export-format"][value="standard"]').is_checked()
        tab.locator('input[name="export-format"][value="skin-swapper"]').check()
        tab.wait_for_selector('#skin-swapper-author')
        text = tab.locator('#export-review-overlay').inner_text()
        assert 'Hela · 1024' in text and 'The Redeemed · 1024503' in text, text
        assert '/Game/Marvel/ProjectGalacta/Meshes/1024/1024503/RedeemedRedux/' in text
        assert 'Left out of this Skin Swapper mod · 1' in text
        # Hero and skin are shown, never offered as inputs.
        assert tab.evaluate("[...document.querySelectorAll('#export-review-overlay input')].every(i => !/^\\d{4,7}$/.test(i.value))")
        tab.wait_for_function("document.querySelector('.skin-swapper-problems')?.textContent.includes('Author is required.')")
        assert tab.locator('#export-review-confirm').is_disabled()

        viewport = tab.viewport_size
        tab.set_viewport_size({'width': 960, 'height': 540})
        heading = tab.locator('#export-review-title')
        actions = tab.locator('.export-review-actions')
        title_box, actions_box = heading.bounding_box(), actions.bounding_box()
        assert title_box['y'] >= 0 and actions_box['y'] + actions_box['height'] <= 540
        warning = tab.get_by_text('Author is required.', exact=True)
        warning.scroll_into_view_if_needed()
        assert tab.locator('.export-review-scroll').evaluate('panel => panel.scrollTop') > 0, 'Export review panel did not scroll'
        warning_box = warning.bounding_box()
        assert title_box['y'] + title_box['height'] < warning_box['y']
        assert warning_box['y'] + warning_box['height'] < actions_box['y']
        assert heading.bounding_box() == title_box and actions.bounding_box() == actions_box
        tab.set_viewport_size(viewport)
        checks.append('The Skin Swapper review scrolls to its validation messages in a short window with the heading and export actions in view')

        tab.clock.install(time='2026-01-01T00:00:00Z')
        tab.clock.pause_at('2026-01-01T00:00:02Z')
        author = tab.locator('#skin-swapper-author')
        author.fill('Pending author')
        with tab.expect_request('**/api/skin_swapper/plan'):
            tab.clock.run_for(250)
        author.fill('')
        pending_route, pending_plan = late_plans.pop()
        with tab.expect_response('**/api/skin_swapper/plan') as response:
            pending_route.fulfill(json=pending_plan)
        assert response.value.json()['problems'] == []
        tab.clock.run_for(100)
        assert tab.locator('#export-review-confirm').is_disabled(), 'An old plan accepted the unvalidated author.'
        assert plans[-1]['author'] == 'Pending author', 'The new plan had already left the debounce.'
        tab.clock.resume()
        checks.append('A superseded Skin Swapper plan cannot enable Build while new input waits for validation')

        tab.locator('#skin-swapper-author').fill('Tendo')
        tab.wait_for_function("!document.getElementById('export-review-confirm').disabled")
        assert tab.locator('.skin-swapper-mesh select').count() == 0
        assert tab.locator('.skin-swapper-form').inner_text() == 'Form 0 (default)'
        assert plans[-1]['meshes'] == [{'game_rel': MESH}], plans[-1]
        dialog = tab.get_by_role('dialog', name='Review Skin Swapper mod')
        assert dialog.get_by_label('Skin name in Galacta').input_value() == 'RedeemedRedux'
        dialog.get_by_label('Skin name in Galacta').fill('Redeemed Redux')
        with tab.expect_response('**/api/skin_swapper/status'):
            dialog.get_by_role('button', name='Refresh review').click()
        tab.wait_for_function("document.querySelector('#skin-swapper-name')?.value === 'Redeemed Redux' && !document.querySelector('#export-review-confirm').disabled")
        assert dialog.get_by_label('Author', exact=True).input_value() == 'Tendo'
        filename = dialog.get_by_role('textbox', name='Mod filename')
        filename.wait_for(timeout=5000)
        with tab.expect_request('**/api/skin_swapper/plan') as renamed_plan:
            filename.fill('RedeemedReduxFinal')
        assert renamed_plan.value.post_data_json['mod_name'] == 'RedeemedReduxFinal'
        tab.get_by_text('/Game/Marvel/ProjectGalacta/Meshes/1024/1024503/RedeemedReduxFinal/', exact=True).wait_for()
        tab.route('**/api/check_mod_conflict?**', lambda route: route.fulfill(json={
            'default': True, 'mods': False, 'suggested_name': 'RedeemedReduxFinal_2'}), times=1)
        with tab.expect_request('**/api/check_mod_conflict?**') as collision:
            tab.locator('#export-review-confirm').click()
        assert 'skin_swapper=1' in collision.value.url
        tab.locator('#confirm-overwrite-both').click()
        tab.get_by_text('/Game/Marvel/ProjectGalacta/Meshes/1024/1024503/RedeemedReduxFinal_2/', exact=True).wait_for()
        tab.wait_for_function("!document.getElementById('export-review-confirm').disabled")
        assert plans[-1]['mod_name'] == 'RedeemedReduxFinal_2' and not builds
        tab.locator('#export-review-confirm').click()
        tab.wait_for_function("document.getElementById('export-review-title').textContent.startsWith('Mod exported')")
        body = builds[0]
        assert (body['mod_name'], body['author'], body['skin_name']) == ('RedeemedReduxFinal_2', 'Tendo', 'Redeemed Redux'), body
        assert body['copy_to_mods'] is False
        assert body['meshes'] == [{'game_rel': MESH}] and 'hero_id' not in body and 'skin_id' not in body
        result = tab.locator('#export-review-overlay').inner_text()
        assert 'Galacta folder: /Game/Marvel/ProjectGalacta/Meshes/1024/1024503/RedeemedReduxFinal_2' in result
        assert 'Copy the exported .pak, .utoc and .ucas' in result and 'Write to game' in result and 'Equip The Redeemed' in result
        tab.get_by_text('Mesh paths for Skin VFX', exact=False).click()
        assert '1 texture' not in tab.locator('.export-review-comp').inner_text()
        tab.evaluate("Object.defineProperty(navigator, 'clipboard', {configurable:true, value:{writeText: async v => window.copiedPath = v}})")
        tab.get_by_role('button', name='Copy mesh path for form 0').click()
        assert tab.evaluate('window.copiedPath').endswith('/RedeemedReduxFinal_2/SK_1024_1024503.SK_1024_1024503')
        assert tab.evaluate("localStorage.getItem('atelier.skinSwapper.author')") == 'Tendo'
        tab.screenshot(path=str(report / 'skin-swapper-result.png'))

        tab.evaluate("""meshes => {
          document.getElementById('export-review-overlay').classList.remove('active');
          sidebarData = Object.fromEntries(meshes.map((game_rel, i) => [i, {
            game_rel, name: game_rel.split('/').pop(), file_type:'mesh', selected:true,
          }]));
          _pathLabels['Characters/1025'] = 'Cloak & Dagger';
          _pathLabels['Characters/1025/1025001'] = 'Default';
          document.getElementById('mod-name-input').value = 'CloakEdit';
          updateInstallBtn(); doInstallMod();
        }""", [CLOAK, DAGGER])
        tab.wait_for_function("document.querySelector('.skin-swapper-form')?.textContent === 'Form 1'")
        assert tab.locator('.skin-swapper-form').all_text_contents() == ['Form 1', 'Form 0 (default)']
        assert tab.locator('.skin-swapper-mesh select').count() == 0
        assert plans[-1]['meshes'] == [{'game_rel': CLOAK}, {'game_rel': DAGGER}]
        assert 'Cloak & Dagger · 1025' in tab.locator('#export-review-overlay').inner_text()
        tab.screenshot(path=str(report / 'skin-swapper-detected-forms.png'))

        status.update(available=False, enabled=False, reasons=['Project Galacta has switched Skin Swapper export off.'])
        tab.evaluate("document.getElementById('export-review-overlay').classList.remove('active'); doInstallMod()")
        tab.wait_for_selector('#export-review-overlay.active input[name="export-format"][value="skin-swapper"]:disabled')
        assert 'switched Skin Swapper export off' in tab.locator('.export-format').inner_text()
        assert tab.locator('input[name="export-format"][value="standard"]').is_checked()
        tab.screenshot(path=str(report / 'skin-swapper-unavailable.png'))
        tab.route('**/api/skin_swapper/status', lambda route: route.fulfill(status=503, json={'error': 'Offline'}))
        tab.locator('#export-review-refresh').click()
        tab.get_by_text('Could not check Galacta availability.', exact=False).wait_for()
        assert tab.locator('input[name="export-format"][value="skin-swapper"]').is_disabled()
        assert len(builds) == 1 and not errors, (builds, errors)
        checks.append('Skin Swapper review shows hero/skin read-only from the mesh, gates Build on live rule checks, '
                      'reads Cloak form 1 and Dagger form 0 from the server without a dropdown or caller-supplied IDs/forms, and explains a revoked switch')

        def icon_export(paths, **result):
            return tab.evaluate("""([paths, result]) => {
              const included = paths.map(game_rel => ({game_rel, file_type:'texture', name:game_rel.split('/').pop()}));
              const snapshot = {project:atelierProject(), modName:'Icons', included, items:included,
                excluded:[], groups:[], profiles:[], skipped:0, copyToMods:false};
              AtelierExportReview.open(snapshot, {});
              const panel = document.getElementById('export-review-overlay');
              const offered = panel.innerText.includes('Hero UI');
              AtelierExportReview.start(snapshot);
              AtelierExportReview.attachJob(snapshot, {id:paths.join('|'), project:snapshot.project, kind:'export', state:'running'});
              AtelierExportReview.finish(snapshot, {ok:true, pak_path:'D:/Fixture/Icons_P.pak', applied_paths:paths, ...result});
              return [offered, panel.innerText.includes('Hero UI')];
            }""", [paths, result])

        square = 'UI/Textures/HeroPortrait/SquareHeroHead/img_squarehead_10160010_avatar'
        wide = 'UI/Textures/HeroPortrait/TransverseHeroHead/Proficiency/img_commontransverse_21016020_avatar'
        assert icon_export([square, wide]) == [True, True]
        tab.get_by_role('button', name='Copy hero icon mod path').click()
        assert tab.evaluate('window.copiedPath') == 'D:/Fixture/Icons_P.pak'
        tab.screenshot(path=str(report / 'galacta-hero-ui.png'))
        assert icon_export([square, 'Characters/1016/1016001/Textures/T_Body_D']) == [False, False]
        tab.evaluate("""id => AtelierExportReview.openResult({
          id, project:atelierProject(), kind:'export', state:'succeeded'
        }, () => {})""", '|'.join([square, wide]))
        assert 'D:/Fixture/Icons_P.pak' in tab.locator('#export-review-overlay').inner_text()
        assert not tab.get_by_role('button', name='Copy hero icon mod path').count()
        assert icon_export(['UI/Other/img_squarehead_10160010_avatar']) == [False, False]
        assert icon_export([wide], skipped=['missing icon']) == [True, False]
        assert icon_export([square, wide], applied_paths=[wide]) == [True, False]
        assert icon_export([square], installed_dir='D:/Fixture/Mods') == [True, False]
        assert icon_export([square], ok=False, error='Fixture failure') == [True, False]
        assert not errors, errors
        checks.append('Galacta Hero UI handoff copies only a clean, export-only icon mod path and leaves mixed or incomplete results alone')
    finally:
        tab.close()
