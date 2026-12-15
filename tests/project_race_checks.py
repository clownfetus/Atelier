"""Queued project reads and debounced build selections retain their originating project."""
from urllib.parse import parse_qs, unquote, urlparse


def run_project_race_checks(context, url, report, checks):
    _dock_project_switch(context, url, checks)
    _selection_rename(context, url, checks)
    _tray_read_failure(context, url, checks)
    _theme_review_lifecycle(context, url, checks)


def _dock_project_switch(context, url, checks):
    page = context.new_page()
    errors, reads, held_read, held_delete = [], [], [], []
    page.on('pageerror', lambda error: errors.append(str(error)))
    items = {
        name: [dict(token=f'{name}-{i}', name=f'MI_Part{i}', game_rel=f'Fixture/Materials/MI_Part{i}',
                    file_type='material', selected=True, mtime=1) for i in numbers]
        for name, numbers in [('Smoke A', range(1, 51)), ('Smoke B', (3,))]
    }
    page.route('**/api/imported', lambda route: route.fulfill(json=items.get(
        unquote(route.request.headers.get('x-atelier-project', '')), [])))

    def changes(route):
        project = unquote(route.request.headers.get('x-atelier-project', ''))
        path = parse_qs(urlparse(route.request.url).query)['game_rel'][0]
        reads.append((project, path))
        if len(reads) == 1:
            held_read.append(route)
        else:
            route.fulfill(json={'ok': True, 'changes': [{'name': 'Tint', 'before': '#000000', 'after': '#ffffff'}]})

    page.route('**/api/material_changes?*', changes)
    page.route('**/api/delete_imported', lambda route: held_delete.append(route))
    try:
        page.goto(url)
        page.wait_for_selector('#grid-area .card')
        original = page.evaluate('atelierProject()')
        if original != 'Smoke A':
            page.evaluate("_selectProject('Smoke A')")
        page.wait_for_selector('.workspace-slot[data-token="Smoke A-2"]', state='attached')
        page.wait_for_function('document.querySelectorAll(".sb-item").length===50')
        page.evaluate('new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))')
        assert not reads, 'A hidden Workspace must not ask the game reader for swatches'
        # The actual stage reveals the dock. A model is unnecessary for this read/Restore race.
        with page.expect_request('**/api/material_changes?*'):
            page.evaluate('AtelierWorkspace.present()')
        page.locator('#workspace-dock').wait_for()
        assert len(reads) == 1 and reads[0][0] == 'Smoke A', reads
        page.evaluate("AtelierViewport.reloadMaterials=()=>{(window.__raceReloads||=[]).push(atelierProject());};window.__raceReloads=[]")
        page.locator('.workspace-slot[data-token="Smoke A-2"] .workspace-restore').evaluate('button=>button.click()')
        page.locator('#atelier-confirm-ok').click()
        page.locator('#project-chip').click()
        page.locator('#proj-grid [data-name="Smoke B"]').click()
        page.wait_for_function('atelierProject()==="Smoke B" && !_projectOpening')
        assert len(held_read) == len(held_delete) == 1
        page.evaluate('AtelierWorkspace.present()')
        page.locator('.workspace-slot[data-token="Smoke B-3"]').wait_for()
        held_read.pop().fulfill(json={'ok': True, 'changes': [{'name': 'Tint', 'before': '#000000', 'after': '#ff0000'}]})
        with page.expect_response('**/api/delete_imported'):
            held_delete.pop().fulfill(json={'ok': True, 'deleted': 1})
        page.wait_for_selector('.workspace-slot[data-token="Smoke B-3"][data-changes="1"]', state='attached')
        assert page.locator('.workspace-swatch').last.get_attribute('title') == 'Tint: #ffffff'
        page.evaluate('renderSidebar()')
        page.evaluate('new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))')
        assert len(reads) == 2 and reads[1] == ('Smoke B', 'Fixture/Materials/MI_Part3'), reads
        assert not page.evaluate('__raceReloads'), page.evaluate('__raceReloads')
        page.evaluate('name=>_selectProject(name)', original)
        assert not errors, errors
        checks.append('A hidden dock starts no reads. B follows the one running A comparison, without 49 stale reads, '
                      'duplicate swatches or an old Restore reloading B')
    finally:
        page.close()


def _selection_rename(context, url, checks):
    from pathlib import Path
    from atelier import config as C, project_meta

    page = context.new_page()
    errors, writes = [], []
    page.on('pageerror', lambda error: errors.append(str(error)))
    # Keep the debounce pending long enough to rename through the real UI. Flushing
    # before rename must not depend on the timer firing or on network request order.
    page.add_init_script("""(() => {const schedule=window.setTimeout;
      window.setTimeout=(callback,delay,...args)=>schedule(callback,delay===400?10000:delay,...args);
    })();""")
    page.on('request', lambda request: writes.append((urlparse(request.url).path,
        unquote(request.headers.get('x-atelier-project', ''))))
        if request.method == 'POST' and urlparse(request.url).path in
        ('/api/project/asset_selection', '/api/project/rename') else None)
    try:
        page.goto(url)
        page.wait_for_selector('#grid-area .card')
        original = page.evaluate('atelierProject()')
        page.evaluate("""() => {sidebarData={pending:{token:'pending',name:'T_Pending',file_type:'texture',
          game_rel:'Fixture/T_Pending',selected:false}};saveSelection();}""")
        page.locator('#project-chip').click()
        target = page.locator('#proj-grid [data-name]').filter(has=page.get_by_title(original, exact=True))
        target.hover()
        target.locator('[data-action=rename]').click()
        page.locator('#proj-name-input').fill('Selection rename fixture')
        page.route('**/api/project/asset_selection', lambda route: route.fulfill(json={'ok': False, 'error': 'Fixture write failure'}))
        page.locator('#proj-name-ok').click()
        page.wait_for_selector('#proj-name-error:not([hidden])')
        assert page.locator('#proj-name-input').input_value() == 'Selection rename fixture'
        assert not any(path=='/api/project/rename' for path, _ in writes), writes
        page.unroute('**/api/project/asset_selection')
        page.locator('#proj-name-ok').click()
        page.wait_for_function("!_projNameBusy")
        assert not page.locator('#proj-name-error').is_visible(), (page.locator('#proj-name-error').inner_text(), writes)
        page.locator('#proj-name-overlay').wait_for(state='hidden')
        page.wait_for_function('atelierProject()==="Selection rename fixture"')
        assert writes[:3] == [('/api/project/asset_selection', original),
                              ('/api/project/asset_selection', original), ('/api/project/rename', original)], writes
        assert project_meta.get_deselected(str(Path(C.PROJECTS_ROOT, 'Selection rename fixture'))) == {'Fixture/T_Pending'}
        target = page.locator('#proj-grid [data-name="Selection rename fixture"]')
        target.hover()
        target.locator('[data-action=rename]').click()
        page.locator('#proj-name-input').fill(original)
        page.locator('#proj-name-ok').click()
        page.locator('#proj-name-overlay').wait_for(state='hidden')
        page.wait_for_function('name=>atelierProject()===name', arg=original)
        page.evaluate("""() => {sidebarData={pending:{token:'pending',name:'T_Copy',file_type:'texture',
          game_rel:'Fixture/T_Copy',selected:false}};saveSelection();}""")
        target = page.locator('#proj-grid [data-name]').filter(has=page.get_by_title(original, exact=True))
        target.hover()
        target.locator('[data-action=duplicate]').click()
        page.locator('#proj-name-input').fill('Selection copy fixture')
        page.locator('#proj-name-ok').click()
        page.locator('#proj-name-overlay').wait_for(state='hidden')
        assert project_meta.get_deselected(str(Path(C.PROJECTS_ROOT, 'Selection copy fixture'))) == {'Fixture/T_Copy'}
        assert not errors, errors
        checks.append('Rename and Duplicate flush pending build selections first; failed saves keep the form retryable and copied/renamed projects retain inclusion state')
    finally:
        page.close()


def _tray_read_failure(context, url, checks):
    page = context.new_page()
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    asset = dict(token='tray-fixture', name='T_Existing', game_rel='Fixture/T_Existing', file_type='texture',
                 selected=True, mtime=1)
    try:
        page.route('**/api/imported', lambda route: route.fulfill(json=[asset]))
        page.goto(url)
        row = page.locator('#sidebar-list [data-token=tray-fixture]')
        row.wait_for()
        page.unroute('**/api/imported')
        page.route('**/api/imported', lambda route: route.fulfill(status=400, json={
            'ok': False, 'error': 'Project not found.'}))
        page.evaluate('() => loadSidebar()')
        assert row.is_visible() and not errors, errors
        page.unroute('**/api/imported')
        page.route('**/api/imported', lambda route: route.fulfill(json=[]))
        page.evaluate('() => loadSidebar()')
        assert row.count() == 0
        checks.append('A failed Mod tray read preserves the last successful list and allows the next read to recover')
    finally:
        page.close()


def _theme_review_lifecycle(context, url, checks):
    from playwright.sync_api import expect
    from workspace_checks import HOOK, ROOT

    page = context.new_page()
    original = None
    applied = []
    material = 'Characters/1064/1064300/Materials/MI_Body'
    target = {'game_rel': material, 'name': 'MI_Body', 'file_type': 'material', 'group': 'Costume materials',
              'checked': True, 'shared': False}
    proposal = {'ok': True, 'targets': [target]}
    page.route('**/static/viewport.js', lambda route: route.fulfill(
        body=(ROOT / 'gui/viewport.js').read_text(encoding='utf-8') + HOOK, content_type='text/javascript'))
    page.route('**/api/project/workspace', lambda route: route.fulfill(json={'ok': True, 'workspace': {
        'skin_id': '1064300', 'title': 'Jubilee / Vampy Jammies'}}))
    page.route('**/api/skin_meshes?*', lambda route: route.fulfill(json=[
        {'name': 'Body', 'game_rel': 'Characters/1064/1064300/Meshes/SK_1064_1064300'}]))
    page.route('**/api/idle_animations?*', lambda route: route.fulfill(json={'ok': True, 'animations': []}))
    page.route('**/api/skin_materials', lambda route: route.fulfill(json={'ok': True, 'materials': {}}))
    page.route('**/api/themes/propose', lambda route: route.fulfill(json=proposal))

    def capture_apply(route):
        applied.append(route.request.post_data_json)
        route.fulfill(json={'ok': True, 'applied_count': 1})

    page.route('**/api/themes/apply', capture_apply)
    try:
        page.goto(url)
        page.wait_for_selector('#grid-area .card')
        original = page.evaluate('atelierProject()')
        other = 'Smoke B' if original != 'Smoke B' else 'Smoke A'
        page.locator('#page-workspace').click()
        page.wait_for_function("window.__workspace?.state().skin === '1064300'")
        with page.expect_response('**/api/themes/propose') as opened:
            page.locator('#workspace-themes').click()
        assert opened.value.request.post_data_json['skin_id'] == '1064300'
        apply = page.locator('#ht-apply')
        expect(apply).to_be_enabled()
        page.locator('#ht-cancel').click()
        page.locator('#hero-theme-dialog').wait_for(state='hidden')

        page.evaluate("""() => {
          const fetch = window.atelierFetch;
          window.pendingThemeProposals = [];
          window.atelierFetch = (path, options, project) => path === '/api/themes/propose'
            ? new Promise(resolve => window.pendingThemeProposals.push({project, resolve}))
            : fetch(path, options, project);
        }""")
        page.locator('#workspace-themes').click()
        page.wait_for_function('window.pendingThemeProposals.length === 1')
        expect(apply).to_be_disabled()
        page.locator('#ht-cancel').click()
        page.locator('#hero-theme-dialog').wait_for(state='hidden')
        page.locator('#workspace-advanced').click()
        page.wait_for_function("document.body.dataset.page === 'library'")
        page.evaluate('name => _selectProject(name)', other)
        page.evaluate('() => { window.AtelierHeroThemes.open(); }')
        page.wait_for_function('window.pendingThemeProposals.length === 2')
        assert page.evaluate('window.pendingThemeProposals.map(p => p.project)') == [original, other]
        expect(apply).to_be_disabled()
        assert not applied

        page.evaluate("""async proposal => {
          window.pendingThemeProposals[0].resolve(new Response(JSON.stringify(proposal)));
          await new Promise(requestAnimationFrame);
        }""", proposal)
        assert page.locator('#ht-targets input').count() == 0
        expect(apply).to_be_disabled()

        page.evaluate("""() => {
          const error = {ok: false, error: 'The proposal could not be loaded.'};
          window.pendingThemeProposals[1].resolve(new Response(JSON.stringify(error), {status: 400}));
        }""")
        expect(page.locator('#ht-status')).to_have_text('The proposal could not be loaded.')
        expect(apply).to_be_disabled()
        assert not applied
        checks.append('Looks and themes uses the open costume and rejects old targets while a new project is loading')
    finally:
        if original and page.evaluate('atelierProject()') != original:
            page.evaluate('name => _selectProject(name)', original)
        page.close()
