# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Recoverable project forms, keyboard selection and interruptible Workspace loading."""

from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image
from playwright.sync_api import expect


def _check_project_card_artwork(page, checks):
    png = BytesIO()
    Image.new('RGB', (32, 32), '#785ca0').save(png, 'PNG')
    page.route('**/api/catalogue/thumbnail/1029001', lambda route: route.fulfill(
        body=png.getvalue(), content_type='image/png'))
    page.evaluate('''() => {
        const name = 'Costume cover fixture';
        const meta = _readAllProjectCardMeta();
        meta[name] = {targets: [{hero: '1029', skin: '1029001'}]};
        localStorage.setItem(_PROJ_CARD_META_KEY, JSON.stringify(meta));
        _renderProjectPicker([..._projAll, {name, asset_count: 1, mtime: 1762041600}]);
    }''')
    card = page.locator('.proj-card[data-name="Costume cover fixture"]')
    card.hover()
    cover = card.locator('.proj-cover-layer img')
    expect(cover).to_have_js_property('complete', True)
    assert cover.evaluate('img => img.naturalWidth') > 0
    for action, dialog in [('rename', 'Rename project'), ('duplicate', 'Duplicate project'), ('delete', 'Delete project?')]:
        card.hover()
        card.locator(f'[data-action={action}]').click(timeout=3000)
        confirmation = page.get_by_role('alertdialog' if action == 'delete' else 'dialog', name=dialog)
        confirmation.get_by_role('button', name='Cancel').click()
    page.evaluate('_projRefresh()')
    checks.append('Rename, Duplicate and Delete can be clicked over loaded costume artwork in the project grid')


def _check_damaged_project_startup(context, url, checks):
    from atelier.web import routes
    healthy = routes.get_active_project()
    assert healthy
    with TemporaryDirectory(dir=routes.PROJECTS_ROOT, prefix='Damaged metadata ') as project:
        folder = Path(project)
        metadata = folder / '.atelier' / 'project.json'
        metadata.parent.mkdir()
        original = b'{"asset_opts":'
        metadata.write_bytes(original)
        routes.set_active_project(folder.name)
        page = context.new_page()
        try:
            page.goto(url)
            cards = page.locator('#project-overlay.active #proj-grid [data-name]')
            expect(cards.filter(has=page.get_by_text(folder.name, exact=True))).to_be_visible()
            expect(page.locator('#proj-status')).to_contain_text('Atelier will not replace it with defaults.')
            cards.filter(has=page.get_by_text(healthy, exact=True)).click()
            page.wait_for_function('name => atelierProject() === name && !_projectOpening', arg=healthy)
            expect(page.locator('#project-overlay')).to_be_hidden()
            assert metadata.read_bytes() == original
        finally:
            page.close()
            routes.set_active_project(healthy)
    checks.append('Damaged metadata at startup opens the project picker, where a healthy project can still open')


def run_navigation_checks(context, url, report, checks):
    from navigation_motion_checks import run_navigation_motion_checks
    run_navigation_motion_checks(context, url, checks)
    _check_damaged_project_startup(context, url, checks)
    run_settings_navigation_checks(context, url, report, checks)
    from project_race_checks import run_project_race_checks
    run_project_race_checks(context, url, report, checks)
    run_home_folder_checks(context, url, report, checks)
    page = context.new_page()
    errors, workspace_writes = [], []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.on('request', lambda request: workspace_writes.append(request.url)
            if request.method == 'POST' and request.url.endswith('/api/project/workspace') else None)
    heroes = [
        {'name': 'Magik', 'path': 'Characters/1029', 'skins': [
            {'name': 'Original costume', 'path': 'Characters/1029/1029001'}]},
        {'name': 'Storm', 'path': 'Characters/1015', 'skins': [
            {'name': 'Ivory Breeze', 'path': 'Characters/1015/1015500'}]},
    ]
    page.route('**/api/catalogue/library', lambda route: route.fulfill(json={'heroes': heroes}))
    page.route('**/api/catalogue/hero/**', lambda route: route.fulfill(status=404, body='No artwork in this fixture'))

    def picker():
        page.locator('#project-chip').click()
        page.wait_for_selector('#project-overlay.active .proj-card')

    def card(name):
        # The themed tooltip temporarily removes title on hover. The visible
        # project name stays in the card while we move to its action buttons.
        return page.locator('#proj-grid [data-name]').filter(has=page.get_by_text(name, exact=True))

    def action(name, action):
        target = card(name)
        target.scroll_into_view_if_needed()
        target.locator('.proj-name').hover()
        # Scrolling an action into view can move the pointer outside its
        # card on small Windows viewports. Normal keyboard focus keeps the
        # real actions exposed without bypassing Playwright's hit testing.
        target.focus()
        target.locator(f'[data-action={action}]').click()
        page.wait_for_selector('#proj-name-overlay.active')

    try:
        page.goto(url)
        page.wait_for_selector('#grid-area .card')
        original = page.evaluate('atelierProject()')
        page.screenshot(path=str(report / '01-library-after.png'), animations='disabled')
        picker()
        _check_project_card_artwork(page, checks)
        page.locator('#proj-new-btn').click()
        page.locator('#proj-name-input').press('Enter')
        assert page.locator('#proj-name-error').inner_text() == 'Enter a project name.'
        assert page.locator('#proj-name-input').get_attribute('aria-invalid') == 'true'

        held = []
        page.route('**/api/project/create', lambda route: held.append(route))
        page.locator('#proj-name-input').fill('Retry UI project')
        page.locator('#proj-name-ok').click()
        assert page.locator('#proj-name-ok').is_disabled()
        assert page.locator('#proj-name-cancel').is_disabled()
        assert page.locator('#proj-name-input').get_attribute('readonly') is not None
        assert page.locator('.at-proj-name').get_attribute('aria-busy') == 'true'
        page.locator('#proj-name-input').press('Enter')
        assert len(held) == 1
        held.pop().fulfill(json={'ok': False, 'error': 'A project with this name already exists.'})
        page.wait_for_selector('#proj-name-error:not([hidden])')
        assert page.locator('#proj-name-overlay').is_visible()
        assert page.locator('#proj-name-input').input_value() == 'Retry UI project'
        assert page.locator('#proj-name-ok').is_enabled()
        page.locator('#proj-name-input').focus()
        page.keyboard.press('Shift+Tab')
        assert page.locator('#proj-name-ok').evaluate('el=>el===document.activeElement')
        page.keyboard.press('Tab')
        assert page.locator('#proj-name-input').evaluate('el=>el===document.activeElement')
        page.screenshot(path=str(report / '02-project-error-after.png'), animations='disabled')
        page.unroute('**/api/project/create')
        page.locator('#proj-name-ok').click()
        page.wait_for_function('atelierProject()==="Retry UI project" && !_projectOpening')
        page.locator('#proj-name-overlay').wait_for(state='hidden')
        page.locator('#project-overlay').wait_for(state='hidden')
        assert page.locator('#page-library').get_attribute('aria-current') == 'page'
        checks.append('Project naming keeps errors and typed names in the form, blocks duplicate submissions, traps Tab and retries without reopening')

        picker()
        action('Retry UI project', 'rename')
        page.locator('#proj-name-input').fill(original)
        page.locator('#proj-name-ok').click()
        page.wait_for_selector('#proj-name-error:not([hidden])')
        assert page.locator('#proj-name-input').input_value() == original
        page.locator('#proj-name-input').fill('UI renamed project')
        page.locator('#proj-name-ok').click()
        page.wait_for_function('atelierProject()==="UI renamed project"')
        page.locator('#proj-name-overlay').wait_for(state='hidden')
        assert page.locator('#project-chip-name').inner_text() == 'UI renamed project'
        assert page.locator('#mod-name-input').input_value() == 'UI renamed project'
        assert page.locator('#proj-close').is_visible()
        assert card('UI renamed project').evaluate('el=>el===document.activeElement')
        page.screenshot(path=str(report / '03-active-rename-after.png'), animations='disabled')
        page.locator('#proj-close').click()
        page.locator('#project-overlay').wait_for(state='hidden')
        page.locator('#mod-name-input').fill('MyCustomMod')
        picker()
        action('UI renamed project', 'rename')
        page.locator('#proj-name-input').fill('UI temporary name')
        page.locator('#proj-name-ok').click()
        page.locator('#proj-name-overlay').wait_for(state='hidden')
        assert page.evaluate('atelierProject()') == 'UI temporary name'
        assert page.locator('#mod-name-input').input_value() == 'MyCustomMod'
        action('UI temporary name', 'rename')
        page.locator('#proj-name-input').fill('UI renamed project')
        page.locator('#proj-name-ok').click()
        page.locator('#proj-name-overlay').wait_for(state='hidden')
        assert page.locator('#mod-name-input').input_value() == 'MyCustomMod'
        checks.append('Renaming updates the active project and default mod filename, preserves custom filenames, and keeps the picker closable with focus on the renamed card')

        action('UI renamed project', 'duplicate')
        page.route('**/api/project/duplicate', lambda route: route.abort())
        page.locator('#proj-name-input').fill('Network retry copy')
        page.locator('#proj-name-ok').click()
        page.wait_for_selector('#proj-name-error:not([hidden])')
        assert page.locator('#proj-name-input').input_value() == 'Network retry copy'
        assert page.locator('#proj-name-ok').is_enabled()
        page.unroute('**/api/project/duplicate')
        page.keyboard.press('Escape')
        page.locator('#proj-name-overlay').wait_for(state='hidden')
        assert card('UI renamed project').evaluate('el=>el===document.activeElement')
        checks.append('Rename validation and duplicate network failures retain the form; Escape cancels and restores focus to the original project')

        target = card('UI renamed project')
        target.hover()
        target.locator('.proj-check input').focus()
        page.keyboard.press('Space')
        assert target.locator('.proj-check input').is_checked()
        assert target.locator('.proj-check input').evaluate('el=>el===document.activeElement'), page.evaluate('({tag:document.activeElement.tagName,id:document.activeElement.id})')
        page.keyboard.press('Space')
        assert not target.locator('.proj-check input').is_checked()
        assert target.locator('.proj-check input').evaluate('el=>el===document.activeElement'), page.evaluate('({tag:document.activeElement.tagName,id:document.activeElement.id})')
        page.screenshot(path=str(report / '04-project-keyboard-after.png'), animations='disabled')
        target.hover()
        delete = target.locator('[data-action=delete]')
        delete.focus()
        delete.press('Enter')
        assert page.locator('#proj-delete-cancel').evaluate('el=>el===document.activeElement')
        page.keyboard.press('Shift+Tab')
        assert page.locator('#proj-delete-ok').evaluate('el=>el===document.activeElement')
        page.keyboard.press('Tab')
        assert page.locator('#proj-delete-cancel').evaluate('el=>el===document.activeElement')
        page.keyboard.press('Escape')
        page.locator('#proj-delete-overlay').wait_for(state='hidden')
        assert delete.evaluate('el=>el===document.activeElement')
        checks.append('Project deletion starts on Cancel, keeps Tab inside the confirmation and restores focus on Escape')
        page.locator('#proj-search').fill('renamed')
        assert page.locator('#proj-search').evaluate('el=>el===document.activeElement')
        page.locator('#proj-search').fill('')
        page.keyboard.press('Escape')
        page.locator('#project-overlay').wait_for(state='hidden')
        checks.append('Project checkbox selection keeps keyboard focus after redraws; repeated Space and search work without falling into the background')
        page.set_viewport_size({'width': 1050, 'height': 720})
        page.locator('#project-chip').hover()
        page.get_by_role('tooltip').filter(has_text='UI renamed project').wait_for()
        checks.append('The project tooltip shows the full name after renaming at a compact width')
        page.set_viewport_size({'width': 1400, 'height': 900})

        held = []
        page.route('**/api/project/workspace', lambda route: held.append(route))
        page.locator('#page-workspace').click()
        page.wait_for_selector('#workspace-opening:not([hidden])')
        assert page.locator('#page-workspace').get_attribute('aria-current') == 'page'
        assert page.locator('#workspace').get_attribute('aria-busy') == 'true'
        assert 'Opening' in page.locator('#workspace-opening-status').inner_text()
        page.screenshot(path=str(report / '05-workspace-loading-after.png'), animations='disabled')
        picker()
        held.pop().fulfill(json={'ok': True, 'workspace': {}})
        page.wait_for_function('document.body.dataset.page==="library"')
        # Let the delayed response finish its continuation before checking the modal.
        page.evaluate('new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))')
        assert page.locator('#project-overlay').is_visible()
        assert page.locator('#workspace').is_hidden()
        page.screenshot(path=str(report / '06-late-workspace-after.png'), animations='disabled')
        page.unroute('**/api/project/workspace')
        page.locator('#proj-close').click()
        page.locator('#project-overlay').wait_for(state='hidden')
        checks.append('Workspace shows immediate loading feedback; leaving during a delayed request keeps Library and the project picker in control')

        page.route('**/api/project/workspace', lambda route: route.fulfill(status=503, json={'error': 'fixture unavailable'}))
        page.locator('#page-workspace').click()
        page.wait_for_selector('#workspace-retry:not([hidden])')
        assert 'Could not open your saved workspace' in page.locator('#workspace-opening-status').inner_text()
        assert page.locator('#workspace-choice').is_hidden()
        assert page.locator('#workspace').get_attribute('aria-busy') is None
        for width, height in [(1400, 900), (900, 600)]:
            page.set_viewport_size({'width': width, 'height': height})
            for theme in ('light', 'dark'):
                page.evaluate('theme=>document.documentElement.dataset.theme=theme', theme)
                page.screenshot(path=str(report / f'07-workspace-error-{theme}-{width}.png'), animations='disabled')
                assert page.locator('#workspace-retry').is_visible()
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        page.unroute('**/api/project/workspace')
        page.route('**/api/project/workspace', lambda route: route.fulfill(json={'ok': True, 'workspace': {}}))
        page.locator('#workspace-retry').click()
        page.wait_for_selector('.workspace-costume')
        page.wait_for_function('document.querySelector(".workspace-hero img")?.hidden')
        assert page.locator('.workspace-hero img').first.is_hidden()
        assert page.locator('#workspace-opening').is_hidden()
        storm = page.locator('#workspace-heroes').get_by_role('button', name='Storm', exact=True)
        storm.focus()
        storm.press('Enter')
        assert storm.evaluate('el=>el===document.activeElement && el.getAttribute("aria-pressed")==="true"')
        expect(page.locator('.workspace-choice-trail')).to_have_text('Hero: Storm')
        search = page.locator('#workspace-search')
        search.fill('Storm')
        storm.focus()
        heroes[1]['skins'].append({'name': 'Mohawk Rock', 'path': 'Characters/1015/1015501'})
        page.evaluate("window.dispatchEvent(new CustomEvent('atelier:catalogue-updated'))")
        page.get_by_role('button', name='Mohawk Rock', exact=True).wait_for()
        assert search.input_value() == 'Storm'
        assert storm.evaluate('el=>el===document.activeElement')
        assert page.locator('#workspace-heroes button').count() == 1
        page.set_viewport_size({'width': 1100, 'height': 720})
        title = page.get_by_role('heading', name='Choose a costume', exact=True)
        assert title.bounding_box()['x'] < search.bounding_box()['x']
        assert abs(title.bounding_box()['y'] - search.bounding_box()['y']) < 20
        page.set_viewport_size({'width': 560, 'height': 720})
        assert search.bounding_box()['y'] >= title.bounding_box()['y'] + title.bounding_box()['height']
        checks.append('The costume chooser preserves focus, selection and search during catalogue updates and fits desktop and narrow windows')
        page.set_viewport_size({'width': 1400, 'height': 900})
        page.evaluate('document.documentElement.dataset.theme="light"')
        page.screenshot(path=str(report / '08-workspace-recovered-after.png'), animations='disabled')
        assert not workspace_writes, workspace_writes
        checks.append('Failed Workspace loads explain the error and offer Retry or Library; successful retry recovers without overwriting saved costume state')
        page.unroute('**/api/project/workspace')
        page.locator('#page-library').click()
        picker()
        card(original).click()
        page.wait_for_function('name=>atelierProject()===name && !_projectOpening', arg=original)
        assert not errors, errors
    finally:
        page.close()


def run_settings_navigation_checks(context, url, report, checks):
    page = context.new_page()
    mods = 'D:/Fixture/Paks/~mods'
    setup = {'configured': True, 'paks_prefill': 'D:/Fixture/Paks',
             'usmap_prefill': 'D:/Fixture/game.usmap', 'aes_prefill': '0x' + '0' * 64}
    page.route('**/api/setup_status', lambda route: route.fulfill(json=setup))
    page.route('**/api/validate_*?*', lambda route: route.fulfill(json={'status': 'ok'}))
    page.route('**/api/imported', lambda route: route.fulfill(json=[
        {'name': 'Body', 'token': 'settings-body', 'game_rel': 'Characters/Fixture/MI_Body',
         'file_type': 'material', 'selected': True}
    ]))
    saves = []
    ready = {'source': False}
    page.route('**/api/agent_setup_info', lambda route: route.fulfill(json=ready))

    def save(route):
        saves.append(route.request.post_data_json)
        route.fulfill(json={'ok': True, 'mods_folder': mods})

    page.route('**/api/save_paks', save)
    try:
        page.set_viewport_size({'width': 1050, 'height': 720})
        page.goto(url)
        menu = page.locator('#menu-btn')
        menu.click()
        page.locator('#ctx-menu').get_by_role('button', name='Settings…').click()
        settings = page.locator('#setup-overlay .setup-modal')
        settings.wait_for()
        assert page.get_by_role('dialog', name='Settings').count() == 1
        assert settings.evaluate('el=>el.contains(document.activeElement)')
        page.wait_for_function("!document.getElementById('setup-save').disabled")
        settings.get_by_role('tab', name='Export & tools').click()
        agent = settings.get_by_role('region', name='Agent connection (MCP)')
        setup_agent = agent.get_by_text('Set up agent connection', exact=True)
        expect(setup_agent).to_be_visible()
        expect(agent.locator('input:visible')).to_have_count(0)
        prior_theme = page.locator('html').get_attribute('data-theme')
        for theme in ('light', 'dark'):
            page.evaluate('theme => { document.documentElement.dataset.theme = theme; }', theme)
            setup_agent.scroll_into_view_if_needed()
            settings.screenshot(path=str(report / f'agent-connection-{theme}.png'), animations='disabled')
        page.evaluate("(theme) => { if (theme) document.documentElement.dataset.theme = theme; else delete document.documentElement.dataset.theme; }", prior_theme)
        settings.get_by_role('tab', name='Appearance').click()
        expect(agent).to_be_hidden()
        settings.locator('.setup-help-btn').focus()
        page.keyboard.press('Shift+Tab')
        assert page.locator('#setup-save').evaluate('el=>el===document.activeElement')
        page.keyboard.press('Escape')
        settings.wait_for(state='hidden')
        assert menu.evaluate('el=>el===document.activeElement')

        page.emulate_media(reduced_motion='no-preference')
        page.evaluate("""() => {
            const original = AtelierNorthContinuity.destination;
            window.settingsDestinationRuns = [];
            window.AtelierNorthContinuity = {...AtelierNorthContinuity, destination(node, focus) {
                original(node, focus);
                if (node.getAnimations().some(a => a.id === 'atelier-destination'))
                    settingsDestinationRuns.push([node.id, document.activeElement === node]);
            }};
        }""")
        page.keyboard.press('Control+k')
        command = page.get_by_role('combobox', name='Search commands')
        command.fill('MCP')
        expect(page.get_by_role('option', name='Set up agent connection (MCP)')).to_be_visible()
        command.press('Enter')
        expect(setup_agent).to_be_focused()
        assert page.evaluate('settingsDestinationRuns') == [['agent-setup-open', True]]
        assert setup_agent.evaluate("""el=>{
            const link=el.getBoundingClientRect(), body=el.closest('.setup-body').getBoundingClientRect();
            return link.top >= body.top && link.bottom <= body.bottom;
        }""")
        setup_agent.press('Enter')
        guide = agent.get_by_role('link', name='Open MCP setup guide')
        expect(guide).to_have_attribute('href',
            'https://github.com/clownfetus/Atelier/blob/main/docs/ATELIER_MCP.md#set-up-an-isolated-instance')
        expect(agent.get_by_text('This build does not include MCP.', exact=False)).to_be_visible()
        expect(agent.locator('input:visible')).to_have_count(0)
        ready.update(source=True, sdk_ready=False, platform='windows',
                     checkout="C:/Atelier's source", python='C:/Env with spaces/python.exe')
        agent.get_by_role('button', name='Check again').click()
        expect(agent.get_by_label('Install command', exact=True)).to_have_value(
            "& 'C:/Env with spaces/python.exe' '-m' 'pip' 'install' '-r' 'C:/Atelier''s source/requirements-mcp.txt'")
        ready['sdk_ready'] = True
        agent.get_by_role('button', name='Check again').click()
        expect(agent.get_by_text('Source checkout and MCP package found.', exact=False)).to_be_visible()
        expect(agent.get_by_label('Install command', exact=True)).to_be_hidden()
        agent.get_by_label('New working folder').fill('D:/Game/Content/Paks/Nested scratch')
        agent.get_by_label('Source Paks folder (read-only)').fill('D:/Game/Content/Paks')
        expect(agent.get_by_text('Use a new working folder outside', exact=False)).to_be_visible()
        agent.get_by_label('New working folder').fill("D:/Agent scratch's data")
        textures = agent.get_by_label('Approved texture paths', exact=False)
        materials = agent.get_by_label('Approved material paths', exact=False)
        textures.fill('UI/Textures/T_One\nUI/Textures/T_One')
        expect(agent.get_by_label('Setup command', exact=True)).to_be_hidden()
        materials.fill('UI/Materials/MI_One')
        textures.fill('UI/Textures/T_One')
        command_value = agent.get_by_label('Setup command', exact=True).input_value()
        assert "'D:/Agent scratch''s data'" in command_value
        assert "'--asset' 'UI/Textures/T_One'" in command_value
        assert "'--material' 'UI/Materials/MI_One'" in command_value
        from tomllib import loads
        raw_config = agent.get_by_label('Codex config (TOML)', exact=True).input_value()
        config = loads(raw_config)['mcp_servers']['atelier_textures']
        assert config['args'] == ['-m', 'atelier.mcp_stdio', 'serve']
        assert config['command'] == ready['python'] and config['cwd'] == ready['checkout']
        assert config['env'] == {'ATELIER_DATA_DIR': "D:/Agent scratch's data"}
        # Exercise the copy interaction even when the browser host denies clipboard access.
        page.evaluate("""() => Object.defineProperty(navigator, 'clipboard', {
            configurable: true, value: {writeText: async text => {window.__copiedAgentConfig = text;}}
        })""")
        agent.get_by_role('button', name='Copy Codex config').click()
        expect(agent.get_by_text('Codex config copied.', exact=True)).to_be_visible()
        assert page.evaluate('window.__copiedAgentConfig') == raw_config
        import os
        import shutil
        import subprocess
        import sys
        from pathlib import Path
        from tempfile import TemporaryDirectory

        shell = shutil.which('pwsh' if os.name == 'nt' else 'bash')
        if shell:
            with TemporaryDirectory(prefix="atelier agent's test ") as temp:
                root = Path(temp)
                paks_dir = root / 'synthetic Paks'
                paks_dir.mkdir()
                scratch_dir = root / 'new workspace'
                ready.update(checkout=Path(__file__).resolve().parents[1].as_posix(),
                             python=Path(sys.executable).as_posix(),
                             platform='windows' if os.name == 'nt' else 'posix')
                agent.get_by_role('button', name='Check again').click()
                agent.get_by_label('New working folder').fill(scratch_dir.as_posix())
                agent.get_by_label('Source Paks folder (read-only)').fill(paks_dir.as_posix())
                command_value = agent.get_by_label('Setup command', exact=True).input_value()
                assert not scratch_dir.exists()
                options = ['-NoProfile', '-NonInteractive', '-Command'] if os.name == 'nt' else ['-c']
                subprocess.run([shell, *options, command_value], check=True, capture_output=True, timeout=30)
                import json
                manifest = json.loads((scratch_dir / '.atelier-mcp.json').read_text(encoding='utf-8'))
                assert manifest['assets'] == ['UI/Textures/T_One']
                assert manifest['materials'] == ['UI/Materials/MI_One']
                # Windows runners can expose the same temporary directory under
                # a short (8.3) path while the CLI records its canonical path.
                assert Path(manifest['paks']).samefile(paks_dir), (manifest['paks'], paks_dir)
                assert not tuple(paks_dir.iterdir())
                checks.append('The copied setup command creates only the selected scratch project with exact approved assets')
        page.keyboard.press('Escape')
        settings.wait_for(state='hidden')
        expect(menu).to_be_focused()
        assert not saves
        checks.append('MCP setup checks source and SDK, respects exact scope and copies valid opt-in config without changing Settings')

        review_button = page.locator('#install-btn')
        review_button.click()
        folder_button = page.get_by_role('button', name='Set mods folder…')
        folder_button.click()
        folder = page.get_by_role('textbox', name='Mods folder', exact=True)
        page.wait_for_function("document.activeElement.id === 'setup-mods'")
        assert folder.evaluate("""el=>{
            const row=el.getBoundingClientRect(), body=el.closest('.setup-body').getBoundingClientRect();
            return row.top>=body.top && row.bottom<=body.bottom;
        }""")
        folder.fill(mods)
        page.locator('#setup-save').click()
        review = page.get_by_role('dialog', name='Review mod', exact=True)
        review.wait_for()
        assert len(saves) == 1 and saves[0]['mods_folder'] == mods
        assert review.get_by_role('combobox', name='Destination').input_value() == 'install'
        assert mods in review.inner_text()
        page.keyboard.press('Escape')
        assert review_button.evaluate('el=>el===document.activeElement')
        checks.append('Settings traps keyboard focus and returns it to the opener; Export Review opens the Mods folder field and resumes with its saved destination')

        held = []
        page.route('**/api/setup_status', lambda route: held.append(route))
        previous_arrivals = page.evaluate('settingsDestinationRuns.length')
        page.keyboard.press('Control+k')
        command.fill('MCP')
        with page.expect_request('**/api/setup_status'):
            command.press('Enter')
        page.wait_for_function("document.querySelector('#setup-loading').classList.contains('active')")
        settings.locator('#setup-close').focus()
        start_scroll = settings.locator('.setup-body').evaluate('el => el.scrollTop')
        held.pop().fulfill(json=setup)
        page.wait_for_function("!document.querySelector('#setup-loading').classList.contains('active')")
        expect(settings.locator('#setup-close')).to_be_focused()
        assert settings.locator('.setup-body').evaluate('el => el.scrollTop') == start_scroll
        assert page.evaluate('settingsDestinationRuns.length') == previous_arrivals
        page.keyboard.press('Escape')
        settings.wait_for(state='hidden')
        checks.append('An explicit Settings deep link marks the focused field once; a late settings response cannot redirect focus or scroll')
    finally:
        page.close()


def run_home_folder_checks(context, url, report, checks):
    from contextlib import ExitStack
    from urllib.parse import parse_qs, urlparse
    from unittest.mock import patch
    from atelier.web import browse as B

    entries = [
        ('UI/Textures/T_Icon.uasset', 'fixture.utoc', 'Marvel/Content/Marvel/'),
        ('Audio/SC_Unlisted.uasset', 'fixture.utoc', 'Marvel/Content/Marvel/'),
        ('Helpers/BP_Unlisted.uasset', 'fixture.utoc', 'Marvel/Content/Marvel/'),
    ]
    page = context.new_page()
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    with ExitStack() as stack:
        stack.enter_context(patch.object(B, 'ensure_index', return_value=entries))
        stack.enter_context(patch('atelier.index.ensure_index', return_value=entries))
        stack.enter_context(patch('atelier.added_assets.library_items', side_effect=lambda path: [
            {'type': 'folder', 'name': 'My assets', 'label': 'My assets', 'rel_path': 'My assets'}] if not path else []))
        page.route('**/api/browse?*', lambda route: route.fulfill(json=B.browse_dispatch(
            parse_qs(urlparse(route.request.url).query).get('path', [''])[0])))
        try:
            page.goto(url)
            page.wait_for_selector('#grid-area .card')
            assert set(page.locator('#grid-area .card-name').all_text_contents()) == {'UI', 'My assets'}
            for theme in ('light', 'dark'):
                page.evaluate('theme=>document.documentElement.dataset.theme=theme', theme)
                page.screenshot(path=str(report / f'00-home-folders-{theme}.png'), animations='disabled')
            page.locator('#grid-area .card').filter(has=page.get_by_text('UI', exact=True)).click()
            page.wait_for_function('nav.path==="UI" && _gridStatus==="ready"')
            assert page.locator('#grid-area .card-name').all_text_contents() == ['Textures']
            # A pin made before its folder was hidden still opens, and can still be removed.
            page.evaluate("AtelierLibraryPins.toggle({type:'folder',rel_path:'Helpers',label:'Helpers'})")
            page.evaluate("pushNav({path:''})")
            page.wait_for_function('nav.path==="" && _gridStatus==="ready"')
            assert 'Helpers' not in page.locator('#grid-area .card-name').all_text_contents()
            page.locator('.library-pin-open[title="Helpers"]').click()
            page.wait_for_function('nav.path==="Helpers" && _gridStatus==="ready"')
            assert 'Empty folder' in page.locator('#empty-state').inner_text()
            page.evaluate("pushNav({path:''})")
            page.wait_for_function('nav.path==="" && _gridStatus==="ready"')
            page.locator('.library-pin-remove[aria-label*="Helpers"]').click()
            assert page.evaluate("!AtelierLibraryPins.isPinned('Helpers')")
            assert not errors, errors
            checks.append('Library Home hides empty and unsupported-only folders and absent curated sections; populated folders and project-added folders remain browsable, and a pin to a hidden folder still opens and can be removed')
        finally:
            page.close()
