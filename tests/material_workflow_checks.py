# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Material grouping, comparison and draft safety; all writes are intercepted."""
from pathlib import Path

from viewer_navigation import open_editor_tool
from time import monotonic
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[1]
VIEWPORT_HOOK = r"""
window.__materialWorkflowViewport = {
  seed() {
    generation++; materialGeneration++; saving=false; viewportProject=window.atelierProject();
    matsByName={}; edited={}; matData={Body:{game_rel:'Fixture/MI_Body', baseIdx:0, emiIdx:-1,
      colors:[{name:'Tint',rgba:[.2,.3,.4,1]}],scalars:[]}}; selectedMaterial='Body'; buildPanel();
  }, edit:()=>onColorInput('Body','Tint','#ff0000'),
  state:()=>({edited,colors:matData.Body.colors,hex:linToHex(matData.Body.colors[0].rgba)}), save:saveEdits
};
"""


def run_material_workflow_checks(page, context, url, report, checks):
    _check_colour_id_links(context, url, report, checks)
    _check_pair_actions(context, url, report, checks)
    tab = context.new_page()
    errors, writes, delayed_params, delayed_original, delayed_saves = [], [], [], [], []
    tab.on('pageerror', lambda error: errors.append(str(error)))
    fixture = {'ok': True, 'colors': [
        {'name': 'Tint', 'rgba': [.25, .5, .75, 1]},
        {'name': 'Region 2 - ColorA', 'rgba': [.8, .2, .1, 1]},
        {'name': 'Region 2 - ColorB', 'rgba': [.4, .2, .1, 1]},
        {'name': 'ExtraSpecularTint', 'rgba': [1, 1, 1, 1]},
        {'name': 'RimLightDirection', 'rgba': [-2, 0, 0, 1]}],
        'scalars': [{'name': 'Roughness', 'value': .35}]}
    original = {'ok': True, 'colors': [
        {'name': 'Tint', 'rgba': [1, 1, 1, 1]},
        {'name': 'Region 2 - ColorA', 'rgba': [.2, .8, .1, 1]},
        {'name': 'Region 2 - ColorB', 'rgba': [.1, .8, .4, 1]},
        {'name': 'ExtraSpecularTint', 'rgba': [1, 1, 1, 1]},
        {'name': 'RimLightDirection', 'rgba': [-2, 0, 0, 1]}],
        'scalars': [{'name': 'Roughness', 'value': .8}]}
    behavior = {'original': 'ok', 'save': 'ok'}
    tab.route('**/static/viewport.js', lambda route: route.fulfill(
        body=(ROOT / 'gui/viewport.js').read_text(encoding='utf-8') + VIEWPORT_HOOK,
        content_type='text/javascript'))

    def params(route):
        if 'Delayed' in route.request.url:
            delayed_params.append(route)
        else:
            route.fulfill(json=fixture)

    def comparison(route):
        if behavior['original'] == 'delay':
            delayed_original.append(route)
        else:
            route.fulfill(json=original if behavior['original'] == 'ok' else {'ok': False, 'error': 'Fixture source unavailable'})

    def save(route):
        writes.append(route.request.post_data_json)
        if behavior['save'] == 'delay':
            delayed_saves.append(route)
        else:
            route.fulfill(json={'ok': True, 'inten_saved': True})

    tab.route('**/api/material_params?*', params)
    tab.route('**/api/material_original?*', comparison)
    tab.route('**/api/material_save', save)
    tab.route('**/api/dye_info?*', lambda route: route.fulfill(json={'dyeable': False}))
    tab.route('**/api/imported', lambda route: route.fulfill(json=[]))

    def open_editor(name='MI_Workflow'):
        tab.evaluate("name=>openMaterialEditor({name,game_rel:'Fixture/'+name})", name)
        tab.wait_for_selector('#mathx0')

    def pending(routes):
        deadline = monotonic() + 5
        while not routes and monotonic() < deadline:
            tab.wait_for_timeout(10)
        assert routes, 'Expected intercepted request'
        return routes.pop(0)

    try:
        tab.goto(url)
        tab.wait_for_function('window.atelierProject?.() && window.__materialWorkflowViewport')
        open_editor()
        open_editor_tool(tab, 'colours')
        assert tab.get_by_label('Material tint', exact=True).is_visible()
        assert tab.get_by_label('Specular tint', exact=True).is_visible()
        assert tab.locator('#matalpha0').is_hidden()
        tab.locator('#matrow0').get_by_text('Intensity and alpha', exact=True).click()
        tab.locator('#matalpha0').fill('.6')
        assert tab.evaluate('materialDirtyCount()') == 1
        tab.locator('#matrow0 .mat-restore').click()
        assert tab.locator('#matalpha0').input_value() == '1'
        open_editor_tool(tab, 'regions')
        assert tab.locator('#mathx1').is_visible(), 'Dye region parameters remain available'
        open_editor_tool(tab, 'colours')
        assert tab.locator('#mathx4').is_hidden()
        tab.locator('summary').filter(has_text='Shading and lighting').click()
        assert tab.locator('#mathx4').is_visible()
        assert tab.locator('#msn0').is_hidden()
        open_editor_tool(tab, 'values')
        assert tab.evaluate('materialDirtyCount()') == 0
        assert 'Saved:' in tab.locator('#matrow0 .mat-reference').inner_text()
        tab.locator('#msn0').fill('.6')
        tab.locator('#msn0').dispatch_event('input')
        assert tab.evaluate('materialDirtyCount()') == 1
        assert tab.locator('#matscalar0').evaluate("el=>el.classList.contains('is-modified')")
        assert 'Unsaved changes' in tab.locator('#mat-dirty').inner_text()
        tab.locator('#matscalar0 .mat-restore').click()
        assert tab.evaluate('materialDirtyCount()') == 0
        assert tab.evaluate('matEditor.scalars[0].value') == .35
        tab.evaluate("matColor(0, '#ff0000')")
        before = tab.evaluate('JSON.stringify(materialSaveSnapshot(matEditor))')
        open_editor_tool(tab, 'find')
        tab.get_by_role('button', name='Game original', exact=True).click()
        tab.wait_for_function("matEditor.compareMode==='original'")
        assert before == tab.evaluate('JSON.stringify(materialSaveSnapshot(matEditor))')
        assert not writes, 'Comparison modified the project'
        assert 'Game original:' in tab.locator('#matrow0 .mat-reference').inner_text()
        tab.locator('#matrow0 .mat-restore').click()
        assert tab.evaluate('matEditor.colors[0].rgba') == [1, 1, 1, 1]
        assert tab.evaluate('materialDirtyCount()') == 1
        tab.locator('#mat-revert').click()
        assert tab.evaluate('matEditor.colors[0].rgba') == [.25, .5, .75, 1]
        assert tab.evaluate('materialDirtyCount()') == 0
        checks.append('Material colors, dye regions and scalars are grouped; saved/game-original comparisons are read-only and per-row restore changes only the draft')

        mask_label = tab.locator('[data-dye-mask-name]')
        assert mask_label.count() == 0
        label = "T_Paint &amp; Trim's Mask"
        tab.evaluate("name => {matEditor.dyeable = true; matEditor.dyeMask = 'Fixture/Masks/' + name; renderMatEditor();}", label)
        assert mask_label.text_content() == label
        assert mask_label.evaluate('el => el.childNodes.length === 1 && el.firstChild.nodeType === Node.TEXT_NODE')
        tab.evaluate("() => {matEditor.dyeable = false; matEditor.dyeMask = ''; renderMatEditor();}")
        assert mask_label.count() == 0
        checks.append('The optional material mask filename is rendered as literal text, without changing the project')

        tab.evaluate("matScalar(0, '.6', false)")
        tab.locator('#mat-close').click()
        tab.locator('#atelier-confirm-cancel').click()
        assert tab.locator('#material-overlay').evaluate("el=>el.classList.contains('active')")
        assert tab.evaluate("() => {const e=new Event('beforeunload',{cancelable:true}); window.dispatchEvent(e); return e.defaultPrevented;}")
        tab.locator('#mat-close').click()
        tab.locator('#atelier-confirm-ok').click()
        assert tab.evaluate('matEditor') is None
        open_editor('MI_Unavailable')
        behavior['original'] = 'fail'
        open_editor_tool(tab, 'find')
        tab.get_by_role('button', name='Game original', exact=True).click()
        tab.wait_for_function("document.getElementById('mat-status').textContent.includes('unavailable')")
        assert tab.evaluate('matEditor.compareMode') == 'saved'
        assert not writes
        behavior['original'] = 'delay'
        tab.evaluate("() => {window.pendingOriginal=matCompare('original');}")
        old = pending(delayed_original)
        tab.evaluate('closeMaterialEditor()')
        open_editor('MI_New')
        old.fulfill(json=original)
        tab.evaluate('pendingOriginal')
        assert tab.evaluate('matEditor.name') == 'MI_New'
        assert tab.evaluate('matEditor.compareMode') == 'saved'
        tab.evaluate('closeMaterialEditor()')
        tab.evaluate("() => {window.pendingOpen=openMaterialEditor({name:'Delayed',game_rel:'Fixture/Delayed'});}")
        old = pending(delayed_params)
        tab.evaluate('closeMaterialEditor()')
        open_editor('MI_Replacement')
        old.fulfill(json=fixture)
        tab.evaluate('pendingOpen')
        assert tab.evaluate('matEditor.name') == 'MI_Replacement'
        checks.append('Material dirty drafts guard close/reload; original-read errors stay explicit and stale comparison/open responses cannot replace a newer editor')

        behavior['save'] = 'delay'
        tab.evaluate("() => {matScalar(0,'.5',false); window.workflowSave=saveMaterial();}")
        old = pending(delayed_saves)
        assert writes[-1]['colors'] == {} and writes[-1]['scalars'] == {'Roughness': .5}
        tab.evaluate("matScalar(0,'.7',false)")
        old.fulfill(json={'ok': True, 'inten_saved': True})
        tab.evaluate('workflowSave')
        assert tab.evaluate('matEditor.scalars[0].value') == .7
        assert tab.evaluate("_matReference('scalars',0,'saved').value") == .5
        assert tab.evaluate('materialDirtyCount()') == 1
        assert 'Unsaved changes' in tab.locator('#mat-dirty').inner_text()
        for theme in ('light', 'dark'):
            tab.locator('#settings-theme').evaluate('(el,value)=>{el.value=value;el.dispatchEvent(new Event("change"));}', theme)
            tab.wait_for_timeout(250)
            tab.screenshot(path=str(report / f'material-workflow-{theme}.png'))
            assert tab.locator('#material-overlay .mat-modal').evaluate('el=>el.scrollWidth<=el.clientWidth')
        tab.evaluate('closeMaterialEditor(true); __materialWorkflowViewport.seed()')
        tab.evaluate('__materialWorkflowViewport.edit()')
        assert tab.evaluate('Object.keys(__materialWorkflowViewport.state().edited).length') == 1
        tab.locator('.vp-saved-swatch').evaluate('el=>el.click()')
        assert tab.evaluate('Object.keys(__materialWorkflowViewport.state().edited).length') == 0
        assert tab.locator('#viewport-mat-reset').is_disabled()
        tab.evaluate('() => {__materialWorkflowViewport.edit(); window.workflowViewportSave=__materialWorkflowViewport.save();}')
        old = pending(delayed_saves)
        old.fulfill(json={'ok': True})
        tab.evaluate('workflowViewportSave')
        saved=tab.evaluate('__materialWorkflowViewport.state()')
        assert saved['colors'][0]['rgba']==writes[-1]['colors']['Tint']
        assert saved['hex']=='#ff0000' and saved['colors'][0]['rgba'][0]>1
        assert saved['colors'][0]['rgba'][1:]==[0,0,1]
        assert tab.evaluate('Object.keys(__materialWorkflowViewport.state().edited).length') == 0
        checks.append('Save completion advances only the submitted baseline; newer drafts remain dirty and viewport saved swatches revert exactly to the last successful save')
        assert not errors, errors
    finally:
        tab.close()


def _check_pair_actions(context, url, report, checks):
    """A delayed proof cannot vote for another editor, draft or project."""
    from playwright.sync_api import expect
    from interface_roles_checks import CONTROL, check_focus_ring
    from scoped_a11y_checks import wait_for_theme
    tab = context.new_page()
    errors, visits, held, saves, cancelled, undone = [], [], [], [], [], []
    tab.on('pageerror', lambda error: errors.append(str(error)))
    source = 'Characters/1000/1000001/Materials/MI_Fabric_B'
    target = 'Characters/1000/1000001/Materials/Lobby/MI_Fabric_A'
    selection = {'skin_id': '1000001', 'mesh': 'Characters/1000/1000001/Meshes/SK_Test', 'slot_index': 3}
    normal = dict(ok=True, action='allow', preselect=True, reason='Both forms use the Fabric slot.',
                  target=target, review_id='initial', conflicts=[],
                  texture_impact={'path': 'Characters/Common/T_Test', 'outcome': 'complete',
                                  'importers': [source, target, 'Characters/1000/1000002/Material/MI_Fabric']})
    fixture = dict(ok=True, pair_available=True, inspect=True, edit_revision='pair-v1',
                   colors=[{'name': 'BaseTint', 'rgba': [1, 1, 1, 0]}],
                   scalars=[{'name': 'Roughness', 'value': .5}], textures={})
    behavior = {'answer': 'hold', 'save': 'stale'}
    def review(route):
        body = route.request.post_data_json
        visits.append(body)
        assert body['game_rel'] == source and 'target' not in body
        if behavior['answer'] == 'hold':
            held.append(route)
            return
        reply = dict(normal, review_id='r-' + str(len(visits)))
        if behavior['answer'] == 'conflict' and body['colors']:
            reply.update(action='review', preselect=False,
                         conflicts=[{'field': 'BaseTint.R', 'current': .1, 'proposed': body['colors']['BaseTint'][0]}])
        if behavior['answer'] == 'shared':
            reply.update(action='block', code='shared', target=None, preselect=False, review_id=None,
                         reason='Both forms use one material.')
        if behavior['answer'] == 'unsupported':
            reply.update(action='block', preselect=False, reason='Diffuse inputs differ.',
                         recovery='Compare the Lobby material.', inspectable=True, review_id=None)
        route.fulfill(json=reply)

    def save(route):
        body = route.request.post_data_json
        saves.append(body)
        if behavior['save'] == 'stale':
            return route.fulfill(json={'ok': False, 'refresh_pair': True, 'error': 'The Lobby material changed.'})
        if behavior['save'] == 'partial':
            return route.fulfill(json={'ok': True, 'partial': True, 'inten_saved': False, 'lobby_saved': target})
        if behavior['save'] == 'paired':
            return route.fulfill(json={'ok': True, 'partial': False, 'inten_saved': True, 'lobby_saved': target,
                                       'undo_id': 'restore-one'})
        route.fulfill(json={'ok': True, 'inten_saved': True, 'lobby_saved': target if body.get('sync_lobby') else None})

    def start():
        tab.evaluate('''([item, data])=>{
            window.sectionStillCurrent = true;
            return openMaterialEditor({...item, pairCurrent:()=>window.sectionStillCurrent},data);
        }''',
                     [{'game_rel': source, 'name': 'Fabric', 'pairSelection': selection}, fixture])
        tab.wait_for_selector('#mathx0')

    def awaiting():
        deadline = monotonic() + 6
        while not held and monotonic() < deadline:
            tab.wait_for_timeout(20)
        assert held
        return held.pop(0)

    tab.route('**/api/material_pair', review)
    tab.route('**/api/material_save', save)
    def restore(route):
        undone.append(route.request.post_data_json)
        route.fulfill(json={'ok': True, 'game_rel': source, 'lobby': target})
    tab.route('**/api/material_pair_undo', restore)
    tab.route('**/api/material_params?*', lambda route: route.fulfill(json=dict(fixture, pair_available=False)))
    tab.route('**/api/viewport_cancel', lambda r: (cancelled.append(r.request.post_data_json), r.fulfill(json={'ok': True})))
    tab.route('**/api/dye_info?*', lambda r: r.fulfill(json={'dyeable': False}))
    tab.route('**/api/imported', lambda r: r.fulfill(json=[]))
    sync = tab.locator('#mat-sync-lobby')
    button = tab.locator('#mat-save')
    panel = tab.locator('#mat-pair-review')
    try:
        tab.goto(url)
        tab.wait_for_function("window.atelierProject?.() && _gridStatus==='ready'")
        project = tab.evaluate('window.atelierProject()')
        start()
        pending = awaiting()
        assert visits[-1]['selection'] == selection
        tab.evaluate("matColor(0,'#5588cc')")
        tab.keyboard.press('Control+s')
        expect(button).to_be_disabled()
        assert not saves
        behavior['answer'] = 'conflict'
        pending.fulfill(json=normal)
        expect(panel).to_contain_text('BaseTint.R')
        expect(panel).to_contain_text('0.1')
        expect(sync).not_to_be_checked()
        expect(sync).to_be_disabled()
        expect(button).to_be_disabled()
        tab.locator('#mat-pair-details summary').click()
        expect(panel).to_contain_text('1000002/Material/MI_Fabric')
        tab.locator('#mat-pair-details summary').click()
        appearance = tab.locator('#settings-theme')
        activity = tab.locator('#settings-motion')
        initial_theme, initial_motion = appearance.input_value(), activity.input_value()
        for width, height, theme, motion, forced in [(1440,900,'light','full',False), (1024,768,'dark','calm',False),
                                                    (900,600,'dark','off',True)]:
            tab.set_viewport_size({'width': width, 'height': height})
            tab.emulate_media(forced_colors='active' if forced else 'none',
                              reduced_motion='reduce' if forced else 'no-preference')
            activity.select_option(motion, force=True)
            appearance.select_option(theme, force=True)
            tab.wait_for_function("""([theme, motion, forced]) =>
              document.documentElement.dataset.theme === theme && AtelierMotionPolicy.mode() === motion &&
              matchMedia('(forced-colors: active)').matches === forced &&
              matchMedia('(prefers-reduced-motion: reduce)').matches === forced""",
                                  arg=[theme, motion, forced])
            expect(button).to_be_in_viewport()
            assert panel.evaluate("el=>el.scrollWidth<=el.clientWidth+1")
            wait_for_theme(tab, '#material-overlay', theme)
            tab.locator('#mat-pair-details summary').focus()
            for action in ('cancel', 'replace', 'single'):
                tab.keyboard.press('Shift+Tab')
                check_focus_ring(tab.locator('#mat-pair-' + action))
            if not forced:
                open_editor_tool(tab, 'find')
                search = tab.locator('#mat-param-search:placeholder-shown')
                expect(search).to_be_visible()
                assert search.get_attribute('placeholder').strip()
                hint = search.evaluate(CONTROL, '::placeholder')
                assert hint['ratio'] >= 4.5, (width, hint)
            tab.screenshot(path=str(report / f'pair-conflict-{width}.png'), animations='disabled')
        tab.emulate_media(forced_colors='none', reduced_motion='no-preference')
        activity.select_option(initial_motion, force=True)
        appearance.select_option(initial_theme, force=True)
        tab.locator('#mat-pair-replace').press('Enter')
        expect(sync).to_be_checked()
        expect(button).to_be_enabled()
        tab.evaluate("matColor(0,'#4080bf')")
        expect(button).to_be_disabled()
        expect(sync).not_to_be_checked()
        expect(tab.locator('#mat-pair-replace')).to_be_visible()
        assert all(req.get('previous') == 'initial' for req in visits[1:])
        tab.locator('#mat-pair-cancel').press('Enter')
        assert not saves and tab.evaluate('materialDirtyCount()') == 1
        tab.locator('#mat-pair-replace').click()
        button.click()
        expect(panel).to_contain_text('The Lobby material changed.')
        expect(button).to_be_disabled()
        assert len(saves) == 1 and saves[0]['replace_lobby'] and saves[0]['review_id'] == 'r-' + str(len(visits))
        assert saves[0]['colors']['BaseTint'][3] == 0 and not saves[0]['scalars']
        assert tab.evaluate('materialDirtyCount()') == 1
        tab.locator('#mat-pair-retry').click()
        expect(tab.locator('#mat-pair-single')).to_have_text('Keep Lobby')
        assert not visits[-2]['colors'] and 'previous' not in visits[-2]
        assert visits[-1]['previous'] == 'r-' + str(len(visits) - 1)
        tab.locator('#mat-pair-single').click()
        behavior['save'] = 'ok'
        tab.keyboard.press('Control+s')
        expect(tab.locator('#material-overlay')).to_be_hidden()
        assert len(saves) == 2 and not saves[1].get('sync_lobby') and 'review_id' not in saves[1]
        checks.append('A conflicting field needs a fresh decision after every change. Failed approval keeps the draft and Keep Lobby sends Gameplay only')
        behavior['answer'] = 'hold'
        start()
        old = awaiting()
        tab.evaluate("_applyActiveProject('Other fixture')")
        tab.evaluate("name=>_applyActiveProject(name)", project)
        old.fulfill(json=normal)
        expect(sync).not_to_be_checked()
        expect(button).to_be_disabled()
        expect(panel).to_contain_text('project')
        tab.evaluate('closeMaterialEditor(true)')
        start()
        changed = awaiting()
        tab.evaluate('window.sectionStillCurrent = false')
        changed.fulfill(json=normal)
        expect(panel).to_contain_text('model section')
        expect(sync).not_to_be_checked()
        expect(button).to_be_disabled()
        expect(tab.locator('#mat-pair-retry')).to_be_hidden()
        tab.evaluate('closeMaterialEditor(true)')
        start()
        late = awaiting()
        single = tab.locator('#mat-pair-single')
        expect(single).to_have_text('Edit this file')
        expect(panel).to_contain_text('Other forms or costumes may use this file.')
        tab.locator('#mat-pair-cancel').click()
        expect(tab.locator('#mat-pair-retry')).to_be_visible()
        expect(single).to_have_text('Edit this file')
        expect(panel).to_contain_text('Other forms or costumes may use this file.')
        if tab.locator('#material-overlay .viewer-rail [aria-expanded=true]').count():
            tab.keyboard.press('Escape')
            expect(tab.locator('#material-overlay .editor-controls')).to_be_hidden()
        tab.keyboard.press('Escape')
        expect(tab.locator('#material-overlay')).to_be_hidden()
        behavior['answer'] = 'unsupported'
        start()
        expect(panel).to_contain_text('Diffuse inputs differ')
        late.fulfill(json=normal)
        expect(sync).not_to_be_checked()
        expect(button).to_be_disabled()
        tab.locator('#mat-pair-inspect').press('Enter')
        expect(tab.locator('#mat-sub')).to_have_text(target)
        expect(panel).to_be_hidden()
        assert len(cancelled) >= 2 and len(saves) == 2 and not errors, errors
        checks.append('Project changes and cancelled checks reject late approvals. A verified surface with incompatible inputs opens its exact partner without a write')
        tab.evaluate('closeMaterialEditor(true)')
        behavior['answer'] = 'allow'
        start()
        expect(sync).to_be_checked()
        expect(button).to_be_disabled()
        tab.keyboard.press('Control+s')
        assert len(saves) == 2, 'A discovery handle cannot save a clean model'
        tab.evaluate("matColor(0,'#4080bf')")
        expect(button).to_be_enabled()
        tab.evaluate('window.sectionStillCurrent = false')
        tab.keyboard.press('Control+s')
        expect(panel).to_contain_text('model section')
        expect(sync).not_to_be_checked()
        expect(button).to_be_disabled()
        assert len(saves) == 2
        checks.append('Both a late reply and a keyboard save reject a changed model section')
        tab.evaluate('closeMaterialEditor(true)')
        behavior['save'] = 'partial'
        start()
        tab.evaluate("matColor(0,'#4080bf')")
        expect(sync).to_be_checked()
        button.click()
        expect(tab.locator('#material-overlay')).to_be_hidden()
        expect(tab.locator('.toast.warning').filter(has_text='intensity settings')).to_be_visible()
        expect(tab.locator('.toast.success').filter(has_text='intensity settings')).to_have_count(0)
        behavior['save'] = 'paired'
        start()
        tab.evaluate("matColor(0,'#588cee')")
        expect(sync).to_be_checked()
        button.click()
        expect(tab.locator('#material-overlay')).to_be_hidden()
        undo = tab.get_by_role('button', name='Undo paired save')
        expect(undo).to_be_visible()
        undo.press('Enter')
        expect(tab.locator('.toast.success').filter(has_text='Paired material save undone.')).to_be_visible()
        assert undone == [{'undo_id': 'restore-one'}] and len(saves) == 4 and not errors, errors
        checks.append('Partial intensity storage gives a warning and a confirmed paired save has one keyboard undo')

        # Start this control in a fresh page so earlier test notifications
        # cannot obscure the shared material decision at 125% scaling.
        tab.reload()
        tab.wait_for_function("window.atelierProject?.() && _gridStatus==='ready'")
        behavior.update(answer='shared', save='ok')
        start()
        tab.evaluate("matColor(0,'#5283c6')")
        expect(single).to_have_text('Edit shared file')
        expect(sync).not_to_be_checked()
        expect(button).to_be_disabled()
        tab.keyboard.press('Control+s')
        assert len(saves) == 4
        expect(panel).to_contain_text('Both forms use one material.')
        expect(panel).not_to_contain_text('Gameplay only')
        single.press('Enter')
        expect(button).to_be_focused()
        expect(panel).to_contain_text('Changes apply everywhere this file is used.')
        expect(panel).not_to_contain_text('Gameplay only')
        tab.screenshot(path=str(report / 'pair-shared-file.png'))
        button.click()
        expect(tab.locator('#material-overlay')).to_be_hidden()
        assert len(saves) == 5 and saves[-1]['game_rel'] == source
        assert all(body['edit_revision'] == 'pair-v1' for body in saves)
        assert not saves[-1].get('sync_lobby') and 'review_id' not in saves[-1]
        expect(tab.locator('.toast').filter(has_text='Lobby left unchanged')).to_have_count(0)
        assert not errors, errors
        checks.append('Shared and unchecked files explain their wider impact before the explicit single-file choice')
    finally:
        tab.close()


def _check_colour_id_links(context, url, report, checks):
    from playwright.sync_api import expect

    tab = context.new_page()
    errors, imports, writes = [], [], []
    tab.on('pageerror', lambda error: errors.append(str(error)))
    root = 'Characters/1038/1038806/'
    mask = root + 'Textures/T_1038806_Equip_01_ColorID'
    game = root + 'Materials/MI_1038806_Equip_01'
    lobby = root + 'Materials/Lobby/MI_1038806_Equip_05'
    wrong = root + 'Materials/Lobby/MI_1038806_Equip_01'
    requests = []
    paired = False
    paths = [game, lobby]
    saved = {}
    colour = {'name': 'Region 2 - ColorA', 'rgba': [.25, .5, .75, 1]}
    texture = {'type': 'asset', 'name': mask.split('/')[-1], 'file_type': 'texture',
               'game_rel': mask, 'rel_path': mask + '.uasset'}
    material = {'type': 'asset', 'name': game.split('/')[-1], 'file_type': 'material', 'game_rel': game}

    def params(route):
        query = parse_qs(urlparse(route.request.url).query)
        target = query['game_rel'][0]
        assert query.get('colour_id') == [mask] or query.get('preview_dye') == ['1']
        route.fulfill(json={'ok': True, 'preview_dye': True, 'dye_off': saved.get(target, False),
            'pair_available': paired and target == game,
            'edit_revision': 'after-option' if target in saved else 'before-option',
            'textures': {'DyeingTexture': mask, 'BaseColor': 'Textures/T_Shared_D'},
            'colors': [colour, {'name': 'BaseTint', 'rgba': [.2, .2, .2, 1]}],
            'scalars': [{'name': 'UseDyeingGBChannel', 'value': 1}, {'name': 'Roughness', 'value': .5}]})

    def review(route):
        body = route.request.post_data_json
        assert body['game_rel'] == game and not {'target', 'lobby_material'} & body.keys()
        requests.append(body)
        route.fulfill(json={'ok': True, 'target': lobby, 'action': 'allow',
                            'review_id': 'review-' + str(len(requests)), 'preselect': True,
                            'reason': 'Both forms use the same named body slot.', 'conflicts': []})

    def option(route):
        data = route.request.post_data_json
        writes.append(data)
        if len(writes) == 1:
            return route.fulfill(json={'ok': False, 'error': 'Fixture failed'})
        saved[data['game_rel']] = data['opts']['dye_off']
        route.fulfill(json={'ok': True, 'edit_revision': 'after-option'})

    def picture(route):
        route.fulfill(content_type='image/svg+xml', body='<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32"/>')

    tab.route('**/api/colour_id_materials?*', lambda r: r.fulfill(json={'ok': True, 'materials': paths}))
    tab.route('**/api/material_params?*', params)
    tab.route('**/api/material_pair', review)
    tab.route('**/api/asset_opts', option)
    tab.route('**/api/imported', lambda r: r.fulfill(json=[]))
    tab.route('**/api/import_texture', lambda r: (imports.append(r.request.url), r.fulfill(json={'ok': False})))
    tab.route('**/api/dye_info?*', lambda r: r.fulfill(json={'dyeable': True, 'used': {'2': 1}, 'coverage': {'2': 100}}))
    for pattern in ('thumb?*', 'assembly_thumbnail?*', 'dye_preview', 'dye_overlay?*'):
        tab.route('**/api/' + pattern, picture)
    try:
        tab.goto(url)
        tab.wait_for_function("window.atelierProject?.() && _gridStatus==='ready'")
        tab.route('**/api/browse?*', lambda r: r.fulfill(json=[texture, material]))
        tab.evaluate("path=>pushNav({path})", root + 'Textures')
        card = tab.locator('#grid-area .card[data-library-kind=texture]')
        preview = tab.locator('.card-thumb img[src*="colour_id=1"][src*="palette=1"]')
        expect(preview).to_be_visible()
        expect(preview).to_have_attribute('fetchpriority', 'low')
        expect(card.locator('.texture-link-icon svg')).to_be_visible()
        card.click()
        choices = tab.locator('#colour-id-dialog .btn')
        expect(choices).to_have_count(2)
        expect(choices.first).to_contain_text('Gameplay')
        expect(choices.last).to_contain_text('Lobby')
        tab.keyboard.press('Escape')
        expect(card).to_be_focused()
        card.press('Enter')
        choices.last.click()
        expect(tab.locator('#mat-sub')).to_have_text(lobby)
        sync = tab.get_by_role('checkbox', name='Also save to Lobby')
        expect(tab.locator('#mat-sync-lobby')).to_be_hidden()
        tab.locator('.mat-dye-map summary').click()
        expect(tab.locator('.dye-legend')).to_be_visible()
        tab.emulate_media(reduced_motion='reduce')
        legend = tab.get_by_role('button',name='Region 2',exact=True)
        expect(legend).to_have_accessible_description('100%')
        before_nav = tab.evaluate('materialSaveSnapshot(matEditor)')
        tab.evaluate("""() => {
          window.__regionScroll = [];
          const scroll = Element.prototype.scrollIntoView;
          Element.prototype.scrollIntoView = function(options) {
            if (this.id === 'matrow0') window.__regionScroll.push(options.behavior);
            return scroll.call(this,options);
          };
        }""")
        legend.press('Enter')
        expect(tab.locator('#mathx0')).to_be_focused()
        expect(tab.locator('#matrow0')).to_have_class('mat-parameter is-palette-target')
        assert tab.evaluate('__regionScroll') == ['instant']
        assert tab.evaluate('materialSaveSnapshot(matEditor)') == before_nav
        tab.emulate_media(reduced_motion='no-preference')
        checks.append('The dye legend is keyboard reachable and identifies the exact colour parameter without moving the draft or scrolling with reduced motion')
        assert not writes and not imports and tab.locator('#mat-save').is_disabled()
        tab.locator('#mat-close').click()
        expect(card).to_be_focused()
        paths.pop()
        texture.update(imported=True, token='existing-mask')
        tab.evaluate("renderGrid()")
        card.click()
        expect(tab.locator('#mat-sub')).to_have_text(game)
        tab.locator('.mat-dye-map summary').click()
        expect(tab.locator('.dye-legend')).to_be_visible()
        tab.get_by_role('button', name='Region map').click()
        tab.evaluate("matColor(0, '#aaccee')")
        before = tab.evaluate('materialSaveSnapshot(matEditor)')
        open_editor_tool(tab, 'textures')
        toggle = tab.locator('#mat-dye-off')
        slots = tab.locator('.mat-textures')
        toggle.press('Space')
        expect(tab.locator('#mat-status')).to_contain_text('Fixture failed')
        expect(toggle).not_to_be_checked()
        expect(toggle).to_be_focused()
        open_editor_tool(tab, 'regions')
        expect(tab.locator('#mathx0')).to_be_visible()
        open_editor_tool(tab, 'find')
        tab.locator('#mat-param-search').fill('Region 2')
        open_editor_tool(tab, 'textures')
        toggle.press('Space')
        expect(tab.locator('#mat-status')).to_contain_text('Dyeing off')
        expect(toggle).to_be_focused()
        expect(tab.locator('.mat-textures[open] #mattex0 button')).to_be_in_viewport()
        expect(tab.locator('.dye-legend, [data-mat-group^="Dye region"], #matrow0, #matscalar0')).to_have_count(0)
        expect(tab.locator('#mat-project-palette')).to_contain_text('BaseTint')
        assert tab.locator('#matrow1, #matscalar1').count() == 2
        assert tab.evaluate('materialSaveSnapshot(matEditor)') == before
        assert saved == {game: True} and not imports
        assert [row.get('edit_revision') for row in writes] == ['before-option', 'before-option']
        assert tab.evaluate('matEditor.editRevision') == 'after-option'
        assert tab.locator('#material-overlay .mat-head').evaluate("el=>el.scrollHeight<=el.clientHeight+1")
        tab.screenshot(path=str(report / 'colour-id-direct.png'))
        uploads = []

        def upload(route):
            uploads.append(route.request.post_data_buffer)
            route.fulfill(json={'ok': True, 'custom_textures': {}, 'edit_revision': 'after-upload'})

        tab.route('**/api/material_custom_texture', upload)
        tab.evaluate("""matCustomTextureUpload({editor:matEditor,slot:'BaseColor',project:_activeProjectName},
                         new File(['x'],'fixture.png',{type:'image/png'}))""")
        assert len(uploads) == 1 and b'name="edit_revision"' in uploads[0] and b'after-option' in uploads[0]
        assert tab.evaluate('matEditor.editRevision') == 'after-upload'
        assert tab.evaluate('materialSaveSnapshot(matEditor)') == before
        checks.append('Dye and custom texture first edits preserve the open draft and advance its saved revision')
        tab.evaluate('closeMaterialEditor(true)')
        tab.locator('#material-overlay').wait_for(state='hidden')
        card.click()
        expect(tab.locator('#material-overlay.active')).to_be_visible()
        expect(tab.locator('.mat-textures[open]')).to_be_visible()
        expect(tab.locator('#dye-prev')).to_have_attribute('alt', 'Undyed texture')
        toggle.press('Space')
        expect(tab.locator('#mat-status')).to_contain_text('Dyeing on')
        expect(tab.locator('#mathx0')).to_be_visible()
        expect(slots).to_be_hidden()
        tab.locator('#mat-close').click()
        paths.clear()
        card.click()
        expect(tab.locator('#colour-id-dialog')).to_contain_text('No linked material')
        tab.keyboard.press('Escape')
        paired = True
        tab.locator('#grid-area .card[data-library-kind=material]').click()
        expect(tab.locator('#mat-sub')).to_have_text(game)
        tab.locator('.mat-dye-map summary').click()
        expect(tab.locator('.dye-legend')).to_be_visible()
        assert len(writes) == 3 and tab.locator('#mat-save').is_disabled()
        expect(sync).to_be_checked()
        expect(tab.locator('#mat-pair-review')).to_contain_text(lobby.split('/')[-1])
        expect(tab.locator('#mat-pair-review')).not_to_contain_text(wrong.split('/')[-1])
        sync.press('Space')
        assert not tab.evaluate('materialSaveSnapshot(matEditor).sync_lobby')
        sync.press('Space')
        tab.set_viewport_size({'width': 1024, 'height': 768})
        tab.evaluate("matColor(1, '#aaccee')")
        expect(sync).to_be_checked()
        expect(tab.locator('#mat-save')).to_be_enabled()
        expect(tab.locator('#mat-save')).to_be_in_viewport()
        tab.screenshot(path=str(report / 'material-lobby.png'))
        saves = []
        def save_pair(route):
            saves.append(route.request.post_data_json)
            route.fulfill(json={'ok': True, 'inten_saved': True, 'lobby_saved': lobby, 'lobby_swatches': [colour]})
        tab.route('**/api/material_save', save_pair)
        tab.locator('#mat-save').click()
        expect(tab.locator('#material-overlay')).to_be_hidden()
        assert len(saves) == 1 and saves[0]['sync_lobby'] and saves[0]['game_rel'] == game
        assert list(saves[0]['colors']) == ['BaseTint'] and saves[0]['scalars'] == {}
        assert requests[-1]['colors'] == saves[0]['colors'] and requests[-1].get('previous')
        assert saves[0]['review_id'] == 'review-' + str(len(requests)) and 'target' not in saves[0]
        checks.append('The editor proposes the named Lobby surface over a same-name sibling and submits only reviewed values')
        labels = tab.evaluate('paths => paths.map(game_rel => sbSubLabel({file_type:"material",game_rel}))', [game, lobby])
        assert labels[0].startswith('Gameplay') and labels[1].startswith('Lobby'), labels
        checks.append('Material cards load previews at low priority. The gameplay save can opt out of Lobby and Lobby has no reverse switch')
        assert not imports and not errors, errors
        checks.append('Colour ID cards choose exact material paths without importing masks. Direct painting opens slots, preserves drafts and restores controls on failure or re-enable')
    finally:
        tab.close()
