# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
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
        expect(tab.locator('#menu-btn')).to_be_focused()
        tab.locator('#menu-btn').press('Enter')
        rows.clear()
        tab.evaluate('loadSidebar()')
        resume.press('Enter')
        assert tab.evaluate('continued') == ['Characters/1029/1029001/Curve_393']
        assert not errors, errors
        checks.append('Menu groups setup, guide and repair, works without catalogue data and resumes only the exact current edit among 394')
    finally:
        tab.close()


def check_intakes(context, url, report, checks):
    from io import BytesIO
    from pathlib import Path
    import tempfile
    import zipfile
    from PIL import Image
    from playwright.sync_api import expect

    tab = context.new_page()
    tab.set_viewport_size({'width': 1024, 'height': 768})
    tab.emulate_media(reduced_motion='reduce')
    errors, writes = [], []
    tab.on('pageerror', lambda error: errors.append(str(error)))
    target = 'Fixture/Blue/T_Matching'
    rows = [{'token': 'f', 'game_rel': target, 'file_type': 'texture', 'name': 'T_Matching', 'selected': True}]
    tab.route('**/api/imported*', lambda route: route.fulfill(json=rows))
    image = BytesIO()
    Image.new('RGB', (32, 16), '#185f99').save(image, 'PNG')

    def write(route):
        writes.append((route.request.url.split('/')[-1], route.request.headers, route.request.post_data_buffer))
        route.fulfill(json={'ok': True, 'game_rel': target, 'token': 'f'})

    for action in ('replace_texture', 'assets/add', 'mesh_replace', 'mod_open/add'):
        tab.route('**/api/' + action, write)
    try:
        tab.goto(url)
        tab.wait_for_function("window.AtelierViewport && window.AtelierAssetEditors?.projectAssets().length === 1")
        current_project = tab.evaluate('encodeURIComponent(atelierProject())')
        tab.locator('#tray-menu-btn').click()
        tab.locator('#ctx-menu').get_by_text('Add custom asset…', exact=True).click()
        custom = tab.locator('#add-asset-files')
        custom.set_input_files({'name': 'Missing.uexp', 'mimeType': '', 'buffer': b'x'})
        expect(tab.locator('#add-asset-intake')).to_have_attribute('data-phase', 'unsupported')
        expect(tab.locator('#add-asset-status')).to_contain_text('.uasset')
        expect(tab.locator('#add-asset-submit')).to_be_disabled()
        custom.set_input_files({'name': 'Blue.png', 'mimeType': 'image/png', 'buffer': image.getvalue()})
        expect(tab.locator('#add-asset-intake')).to_have_attribute('data-phase', 'select')
        tab.locator('#add-asset-source').fill(target)
        expect(tab.locator('#add-asset-intake')).to_have_attribute('data-phase', 'ready')
        tab.keyboard.press('Escape')
        expect(tab.locator('#tray-menu-btn')).to_be_focused()
        tab.evaluate("AtelierMeshEdit.open({game_rel:'Fixture/Body', name:'Body'})")
        model = tab.locator('#mesh-edit-overlay input[type=file]')
        model.set_input_files({'name': 'wrong.txt', 'mimeType': 'text/plain', 'buffer': b'x'})
        expect(tab.locator('#mesh-intake')).to_have_attribute('data-phase', 'unsupported')
        model.set_input_files({'name': 'Blue.uasset', 'mimeType': '', 'buffer': b'x'})
        expect(tab.locator('#mesh-edit-status')).to_contain_text('.uexp')
        tab.keyboard.press('Escape')
        assert not writes, writes
        checks.append('A wrong model or missing companion stays local; custom asset requires its template and Cancel preserves focus')

        with tempfile.TemporaryDirectory(prefix='atelier-archive-preview-') as folder:
            archive = Path(folder, 'Project.zip')
            with zipfile.ZipFile(archive, 'w') as source:
                source.writestr('.atelier/project.json', b'not parsed or published')
                source.writestr('Character/Original.png', image.getvalue())
            tab.route('**/api/mod_open/pick', lambda route: route.fulfill(json={'ok': True, 'path': str(archive)}))
            tab.locator('#menu-btn').click()
            tab.get_by_role('button', name='Open a mod…', exact=True).click()
            tab.locator('#mod-open-pick').click()
            expect(tab.locator('#mod-open-intake')).to_have_attribute('data-phase', 'inspection')
            expect(tab.locator('#mod-open-add')).to_be_hidden()
            tab.locator('#mod-archive-list summary').press('Enter')
            expect(tab.locator('#mod-archive-list')).to_contain_text('Character/Original.png')
            expect(tab.locator('#mod-archive-list')).not_to_contain_text('not parsed or published')
            tab.screenshot(path=str(report / 'lifecycle-archive-inspection.png'))
            tab.keyboard.press('Escape')
            expect(tab.locator('#menu-btn')).to_be_focused()
            assert [p.name for p in Path(folder).iterdir()] == ['Project.zip']
            assert not writes
            checks.append('Real ZIP directory inspection lists names only, without unpacking the files or offering to merge the project')

        tab.evaluate("""() => {
            const decode = HTMLImageElement.prototype.decode;
            HTMLImageElement.prototype.decode = function() {
              if (!this.matches('[data-intake-preview]') || window.resumeDecode) return decode.call(this);
              return new Promise(resolve => {window.resumeDecode = () => resolve(decode.call(this))});
            };
        }""")
        def choose(name, data):
            tab.locator('#menu-btn').focus()
            with tab.expect_file_chooser() as picker:
                tab.evaluate('target => AtelierAssetEditors.replaceTexture(target)', target)
            picker.value.set_files({'name': name, 'mimeType': 'image/png', 'buffer': data})

        choose('Slow.png', image.getvalue())
        expect(tab.locator('#texture-intake')).to_have_attribute('data-phase', 'checking')
        expect(tab.locator('#atelier-confirm-ok')).to_be_disabled()
        tab.keyboard.press('Escape')
        expect(tab.locator('#menu-btn')).to_be_focused()
        tab.evaluate('resumeDecode()')
        choose('NotAnImage.png', b'not an image')
        expect(tab.locator('#texture-intake')).to_have_attribute('data-phase', 'unsupported')
        expect(tab.locator('#atelier-confirm-ok')).to_be_disabled()
        tab.keyboard.press('Escape')
        choose('Original.png', image.getvalue())
        expect(tab.locator('#texture-intake')).to_have_attribute('data-phase', 'ready')
        expect(tab.locator('#atelier-confirm')).to_contain_text(target)
        assert not writes
        tab.screenshot(path=str(report / 'lifecycle-texture-review.png'))
        tab.locator('#atelier-confirm-ok').press('Enter')
        tab.wait_for_function("document.body.innerText.includes('Texture replaced')")
        assert len(writes) == 1 and writes[0][0] == 'replace_texture'
        assert current_project and writes[0][1]['x-atelier-project'] == current_project
        assert image.getvalue() in writes[0][2] and target.encode() in writes[0][2]
        assert not errors, errors
        checks.append('Slow and failed decode cannot write; only explicit confirmation uploads the original bytes for the captured project and mounted path')
    finally:
        tab.close()


def check_handoffs(context, url, report, checks):
    from pathlib import Path
    from playwright.sync_api import expect
    from viewport_inspection_checks import HOOK

    tab = context.new_page()
    root = Path(__file__).resolve().parents[1]
    errors, opens, writes = [], [], []
    tab.set_viewport_size({'width': 1100, 'height': 760})
    tab.emulate_media(reduced_motion='reduce')
    tab.on('pageerror', lambda error: errors.append(str(error)))
    tab.route('**/static/viewport.js', lambda route: route.fulfill(
        body=(root / 'gui/viewport.js').read_text(encoding='utf-8') + HOOK,
        content_type='text/javascript'))
    mounted = 'Characters/1029/1029001/Meshes/Body'
    tab.route('**/api/skin_meshes?*', lambda route: route.fulfill(json=[
        {'name': 'Body fixture', 'kind': 'body', 'game_rel': mounted}]))
    tab.route('**/api/skin_materials', lambda route: route.fulfill(json={'ok': True, 'materials': {}}))
    tab.route('**/api/idle_animations?*', lambda route: route.fulfill(json={'ok': True, 'animations': []}))
    tab.route('**/api/browse_material_dirs?*', lambda route: route.fulfill(json={'dirs': []}))

    def launch(route):
        opens.append(route)
        if len(opens) > 1:
            route.fulfill(json={'ok': True})

    tab.route('**/api/model_blender_open', launch)
    tab.on('request', lambda request: writes.append(request.url) if request.method == 'POST' and any(
        endpoint in request.url for endpoint in ('/api/replace_texture', '/api/asset_opts', '/api/material_save')) else None)
    try:
        tab.goto(url)
        tab.wait_for_function("window.__inspection && window.atelierProject?.() && !document.querySelector('.overlay.active')")
        # This page must have no native bridge. No Steam URI or real Blender process is ever used.
        assert not tab.evaluate('!!window.pywebview')
        tab.evaluate("""() => {
          window.mockGame = {state:'ready', launches:0};
          window.pywebview = {api:{
            game_status: async () => ({state:mockGame.state}),
            launch_game: () => new Promise(resolve => {mockGame.launches++;mockGame.reply = resolve;}),
          }};
          window.dispatchEvent(new Event('pywebviewready'));
        }""")
        game = tab.locator('#launch-game')
        expect(game).to_have_attribute('data-state', 'ready')
        game.press('Enter')
        game.press('Enter')
        expect(game).to_have_attribute('data-state', 'starting')
        assert tab.evaluate('mockGame.launches') == 1
        tab.evaluate("mockGame.reply({state:'ready', error:'Fixture: Steam unavailable'})")
        expect(game).to_have_attribute('data-state', 'failed')
        expect(game).to_have_attribute('title', 'Fixture: Steam unavailable')
        expect(game).to_be_focused()
        game.press('Enter')
        tab.evaluate("mockGame.state = 'starting'; mockGame.reply({state:'starting'})")
        expect(game).to_have_attribute('aria-disabled', 'true')
        tab.evaluate("mockGame.state='ready'")
        expect(game).to_have_attribute('data-state', 'failed', timeout=7000)
        expect(game).to_have_attribute('aria-disabled', 'false')
        game.press('Enter')
        tab.evaluate("mockGame.state='running'; mockGame.reply({state:'starting'})")
        expect(game).to_have_attribute('data-state', 'running', timeout=7000)
        assert tab.evaluate('mockGame.launches') == 3
        checks.append('Mock desktop bridge: one launch request, recoverable failure and unconfirmed timeout; only a running process reports Game running')
        tab.evaluate("""() => {
          window.receipts = [];
          const jobs = window.AtelierJobs;
          window.AtelierJobs = {...jobs,
            run(endpoint, opts, ...args) {
              if (endpoint.endsWith('model_blender_export')) return Promise.resolve({
                ok:true, meshes:1, materials:3, textures:4, blend:'Fixture/Body.blend',
              });
              return jobs.run(endpoint, opts, ...args);
            },
            beginLocal(kind,label,project) {
              const local = jobs.beginLocal?.(kind, label, project);
              return {update: stage => local?.update(stage), finish(state, stage, result) {
                receipts.push({kind,label,project,state,stage,result});
                local?.finish(state, stage, result);
              }};
            },
          };
          AtelierViewport.open('1029001', 'Synthetic handoff');
        }""")
        tab.wait_for_function("document.getElementById('viewport-loading').style.display==='none'")
        title = tab.locator('#viewport-title').text_content()
        assert title
        tab.locator('#viewport-model-menu > summary').click()
        with tab.expect_request('**/api/model_blender_open'):
            tab.locator('#viewport-blender-btn').click()
        status = tab.locator('#viewport-status')
        expect(status).to_contain_text('Opening')
        expect(status).to_contain_text(title)
        expect(status).not_to_contain_text('launched')
        opens[0].fulfill(json={'ok': False, 'error': 'Fixture: Blender unavailable'})
        expect(status).to_contain_text('Fixture: Blender unavailable')
        expect(status).to_contain_text('Fixture/Body.blend')
        reveal = status.get_by_role('button', name='View output', exact=True)
        reveal.press('Enter')
        expect(status).to_contain_text('File location requested')
        expect(reveal).to_be_focused()
        assert opens[-1].request.post_data_json == {'game_rel': mounted, 'reveal': True}
        status.get_by_role('button', name='Open in Blender', exact=True).press('Enter')
        expect(status).to_contain_text('Open requested')
        assert len(opens) == 3 and opens[-1].request.post_data_json == {'game_rel': mounted}
        checks.append('A saved scene survives a rejected Blender open, retains exact target and path, and offers keyboard reveal and retry without claiming the file loaded')

        trigger = tab.locator('#viewport-capture-menu > summary')
        trigger.press('Enter')
        with tab.expect_download() as download:
            tab.locator('#viewport-poster').press('Enter')
        assert download.value.suggested_filename.endswith('.png')
        expect(status).to_contain_text(title)
        expect(status).to_contain_text('Download requested')
        expect(trigger).to_be_focused()
        output = status.get_by_role('button', name='View output')
        output.press('Enter')
        preview = tab.locator('#capture-output')
        expect(preview).to_be_visible()
        expect(preview).to_contain_text(title)
        assert tab.locator('#capture-output img').evaluate('img=>img.decode().then(()=>img.naturalWidth)') > 0
        tab.screenshot(path=str(report / 'lifecycle-capture-output.png'))
        tab.keyboard.press('Escape')
        expect(output).to_be_focused()
        trigger.press('Enter')
        tab.locator('#viewport-turntable').press('Enter')
        tab.locator('#viewport-capture-cancel').press('Enter')
        expect(status).to_contain_text('Capture cancelled')
        expect(trigger).to_be_focused()
        tab.evaluate("() => { HTMLCanvasElement.prototype.toBlob = callback => callback(null); }")
        trigger.press('Enter')
        tab.locator('#viewport-poster').press('Enter')
        expect(status).to_contain_text('Image encoding failed')
        receipts = tab.evaluate('receipts')
        project = tab.evaluate('atelierProject()')
        assert [r['kind'] for r in receipts] == ['preview', 'capture', 'capture', 'capture'], receipts
        preview, *captures = receipts
        assert (preview['label'], preview['project'], preview['state'], preview['stage']) == (
            title, project, 'succeeded', 'Geometry ready'), preview
        assert [r['state'] for r in captures] == ['succeeded', 'cancelled', 'failed'], captures
        assert all(title in r['label'] and r['project'] == project for r in captures), captures
        assert not writes and not errors, (writes, errors)
        checks.append('Real synthetic PNG capture: exact costume, view output, Escape to opener, cancellation and encoder failure each produce one local Activity receipt and no project edit')
    finally:
        tab.close()


def check_uv_keyboard(tab):
    """Run inside the real UV X-Ray section fixture, not a copied range control."""
    from playwright.sync_api import expect

    opacity = tab.locator('#viewport-uv-opacity')
    zoom = tab.locator('#viewport-uv-zoom')
    source = tab.locator('#viewport-uv-source').input_value()
    channel = tab.locator('#viewport-uv-channel').input_value()
    opacity.press('ArrowLeft')
    expect(opacity).to_have_value('79')
    zoom.select_option('2')
    expect(zoom).to_have_value('2')
    tab.locator('#viewport-uv-reset-view').press('Enter')
    expect(zoom).to_have_value('1')
    expect(opacity).to_have_value('80')
    expect(tab.locator('#viewport-uv-wire')).to_have_css('opacity', '0.8')
    expect(tab.locator('#viewport-uv-source')).to_have_value(source)
    expect(tab.locator('#viewport-uv-channel')).to_have_value(channel)
    expect(tab.locator('#viewport-uv-export')).to_be_enabled()


def check_technical_editors(context, url, checks):
    from io import BytesIO
    from PIL import Image
    from playwright.sync_api import expect

    tab = context.new_page()
    tab.emulate_media(reduced_motion='reduce')
    tab.set_viewport_size({'width': 1024, 'height': 768})
    errors, writes, requests = [], [], []
    tab.on('pageerror', lambda error: errors.append(str(error)))

    def reject(route):
        writes.append(route.request.url)
        route.fulfill(json={'ok': False, 'error': 'Unexpected write'})

    for endpoint in ('material_save', 'curve_save', 'vfx_save', 'replace_texture',
                     'material_reset', 'curve_reset', 'vfx_reset'):
        tab.route('**/api/' + endpoint, reject)
    tab.route('**/api/dye_info?*', lambda route: route.fulfill(json={'dyeable': False}))
    tab.route('**/api/material_params?*', lambda route: route.fulfill(json={
        'ok': True, 'colors': [], 'scalars': [{'name': 'Roughness', 'value': .25}],
    }))
    tab.route('**/api/curve_params?*', lambda route: requests.append(route))
    tab.route('**/api/vfx_params?*', lambda route: route.fulfill(json={
        'ok': True, 'kind': 'mpc', 'vectors': [], 'scalars': [{'name': 'Intensity', 'value': .25}],
    }))
    try:
        tab.goto(url)
        tab.wait_for_function("window.atelierProject?.() && !document.querySelector('.overlay.active')")
        for prefix, editor, selector in (
                ('mat', 'Material', '#msn0'),
                ('curve', 'Curve', '#curve-body input[data-curve-field="value"]'),
                ('vfx', 'Vfx', '#mpcsn0')):
            save, undo = (tab.locator('#' + prefix + '-' + name) for name in ('save', 'undo'))
            shell = tab.locator('#' + ('material' if prefix == 'mat' else prefix) + '-overlay')
            tab.evaluate("() => { window.opening = open" + editor + "Editor({name:'Fixture',game_rel:'Fixture/Scope'}); }")
            if prefix == 'curve':
                tab.wait_for_function("document.getElementById('curve-overlay').classList.contains('active')")
                expect(save).to_be_disabled()
                expect(undo).to_be_disabled()
                expect(tab.locator('#curve-reset')).to_be_disabled()
                assert requests
                requests.pop().fulfill(json={'ok': True, 'channels': {
                    'R': [{'time': 0, 'value': .25, 'interp': 'RCIM_Linear'}],
                }})
            tab.evaluate('opening')
            expect(shell.locator('.mat-status')).to_have_attribute('role', 'status')
            expect(shell.locator('.mat-foot')).to_have_attribute('aria-label', 'Edit actions')
            expect(undo).to_have_attribute('aria-keyshortcuts', 'Control+Z Meta+Z')
            expect(save).to_be_enabled()
            value = tab.locator(selector).first
            expect(value).to_have_value('0.25')
            value.fill('.75')
            expect(undo).to_be_enabled()
            expect(shell.locator('.technical-state')).to_contain_text('Unsaved')
            value.press('Control+z')
            expect(value).to_have_value('0.25')
            expect(value).to_be_focused()
            expect(shell.locator('.technical-state')).to_have_text('All changes saved' if prefix == 'mat' else 'No unsaved edits')
            tab.keyboard.press('Control+Shift+z')
            expect(value).to_have_value('0.75')
            expect(value).to_be_focused()
            tab.keyboard.press('Control+z')
            expect(value).to_have_value('0.25')
            if prefix == 'curve':
                tab.locator('.curve-stop-handle').first.press('Enter')
                expect(tab.locator('.curve-key.is-stop-selected input[data-curve-field="time"]')).to_have_value('0')
            summary = shell.locator('.editor-history summary')
            expect(undo).to_be_hidden()
            assert summary.bounding_box()['x'] < save.bounding_box()['x']
            summary.press('Enter')
            expect(undo).to_be_visible()
            summary.press('Escape')
            expect(summary).to_be_focused()
            expect(undo).to_be_hidden()
            assert not writes, writes
            tab.locator('#' + prefix + '-close').press('Enter')
            expect(shell).to_be_hidden()
        checks.append('Material, curve and VFX/MPC share live status, loading guard and footer roles; keyboard undo/redo retains the exact field without publishing edits')

        frame = BytesIO()
        Image.new('RGBA', (180, 60), '#2790a2').save(frame, 'PNG')
        tab.route('**/api/texture_png?*', lambda route: route.fulfill(body=frame.getvalue(), content_type='image/png'))
        tab.route('**/api/nameplates/animated_textures?*', lambda route: route.fulfill(json={'textures': []}))
        tab.evaluate("""() => {
          const card = {type:'asset', file_type:'texture', label:'Banner', game_rel:'UI/NameplateFrame/T_Banner',
            nameplateRole:'static_fallback', hasAnimatedAtlas:true};
          const opener = document.getElementById('menu-btn');
          opener.focus(); showLibrarySpecimen(card); previewLibraryCard(card, opener);
        }""")
        preview = tab.locator('#library-preview')
        caption = preview.locator('#library-preview-caption')
        expect(caption).to_contain_text('Static fallback')
        preview.locator('#library-preview-view > summary').press('Enter')
        hud = preview.get_by_role('button', name='HUD frame', exact=True)
        hud.press('Enter')
        preset = preview.get_by_label('HUD frame preset')
        expect(preset).to_have_value('nameplate')
        preset.select_option('crosshair')
        expect(preset).not_to_have_value('nameplate')
        expect(caption).to_contain_text('Static fallback')
        preset.select_option('nameplate')
        expect(preset).to_have_value('nameplate')
        expect(caption).to_contain_text('Preview only')
        hud.press('Enter')
        expect(caption).to_contain_text('Static fallback')
        expect(caption).not_to_contain_text('Preview only')
        preview.locator('#library-preview-file > summary').press('Enter')
        with tab.expect_response('**/api/nameplates/animated_textures?*'):
            preview.get_by_role('button', name='Find animated texture').press('Enter')
        expect(preview).to_be_hidden()
        expect(tab.locator('#menu-btn')).to_be_focused()
        with tab.expect_file_chooser() as choose:
            tab.evaluate("""() => {
              const card = {type:'asset', file_type:'texture', imported:true, label:'Banner',
                game_rel:'UI/NameplateFrame/T_Banner', nameplateRole:'static_fallback', hasAnimatedAtlas:true};
              _ctxItemsCard(card).find(row => row.label === 'Replace with Image').action();
            }""")
        choose.value.set_files({'name': 'Replacement.png', 'mimeType': 'image/png', 'buffer': frame.getvalue()})
        expect(tab.locator('#texture-intake')).to_have_attribute('data-phase', 'ready')
        expect(tab.locator('#atelier-confirm-body')).to_contain_text('Only the static fallback changes')
        tab.keyboard.press('Escape')
        assert not writes and not errors, (writes, errors)
        checks.append('Keyboard HUD frame and preset choices are reversible; the static fallback warning and verified atlas action survive without touching the project')
    finally:
        tab.close()
