"""Material grouping, comparison and draft safety; all writes are intercepted."""
from pathlib import Path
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
        assert tab.get_by_label('Material tint', exact=True).is_visible()
        assert tab.get_by_label('Specular tint', exact=True).is_visible()
        assert tab.locator('#matalpha0').is_hidden()
        tab.locator('#matrow0').get_by_text('Intensity and alpha', exact=True).click()
        tab.locator('#matalpha0').fill('.6')
        assert tab.evaluate('materialDirtyCount()') == 1
        tab.locator('#matrow0 .mat-restore').click()
        assert tab.locator('#matalpha0').input_value() == '1'
        assert tab.locator('#mathx1').is_visible(), 'Dye region parameters remain available'
        assert tab.locator('#mathx4').is_hidden()
        tab.locator('summary').filter(has_text='Shading and lighting').click()
        assert tab.locator('#mathx4').is_visible()
        assert tab.locator('#msn0').is_hidden()
        tab.locator('summary').filter(has_text='Scalar parameters').click()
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


def _check_colour_id_links(context, url, report, checks):
    from playwright.sync_api import expect

    tab = context.new_page()
    errors, imports, writes = [], [], []
    tab.on('pageerror', lambda error: errors.append(str(error)))
    root = 'Characters/1038/1038806/'
    mask = root + 'Textures/T_1038806_Equip_01_ColorID'
    game = root + 'Materials/MI_1038806_Equip_01'
    lobby = root + 'Materials/Lobby/MI_1038806_Equip_01'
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
            'lobby_material': lobby if target == game else None,
            'textures': {'DyeingTexture': mask, 'BaseColor': 'Textures/T_Shared_D'},
            'colors': [colour, {'name': 'BaseTint', 'rgba': [.2, .2, .2, 1]}],
            'scalars': [{'name': 'UseDyeingGBChannel', 'value': 1}, {'name': 'Roughness', 'value': .5}]})

    def option(route):
        data = route.request.post_data_json
        writes.append(data)
        if len(writes) == 1:
            return route.fulfill(json={'ok': False, 'error': 'Fixture failed'})
        saved[data['game_rel']] = data['opts']['dye_off']
        route.fulfill(json={'ok': True})

    def picture(route):
        route.fulfill(content_type='image/svg+xml', body='<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32"/>')

    tab.route('**/api/colour_id_materials?*', lambda r: r.fulfill(json={'ok': True, 'materials': paths}))
    tab.route('**/api/material_params?*', params)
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
        expect(tab.locator('.dye-legend')).to_be_visible()
        tab.get_by_role('button', name='Region map').click()
        tab.evaluate("matColor(0, '#aaccee')")
        before = tab.evaluate('materialSaveSnapshot(matEditor)')
        toggle = tab.locator('#mat-dye-off')
        slots = tab.locator('.mat-textures')
        toggle.press('Space')
        expect(tab.locator('#mat-status')).to_contain_text('Fixture failed')
        expect(toggle).not_to_be_checked()
        expect(tab.locator('#mathx0')).to_be_visible()
        assert not slots.evaluate('el=>el.open')
        tab.locator('#mat-param-search').fill('Region 2')
        toggle.press('Space')
        expect(tab.locator('#mat-status')).to_contain_text('Dyeing off')
        expect(toggle).to_be_focused()
        expect(tab.locator('.opt-row + .mat-textures[open] #mattex0 button')).to_be_in_viewport()
        expect(tab.locator('.dye-legend, [data-mat-group^="Dye region"], #matrow0, #matscalar0')).to_have_count(0)
        expect(tab.locator('#mat-project-palette')).to_contain_text('BaseTint')
        assert tab.locator('#matrow1, #matscalar1').count() == 2
        assert tab.evaluate('materialSaveSnapshot(matEditor)') == before
        assert saved == {game: True} and not imports
        assert tab.locator('#material-overlay .mat-head').evaluate("el=>el.scrollHeight<=el.clientHeight+1")
        tab.screenshot(path=str(report / 'colour-id-direct.png'))
        tab.evaluate('closeMaterialEditor(true)')
        tab.locator('#material-overlay').wait_for(state='hidden')
        card.click()
        expect(tab.locator('#material-overlay.active')).to_be_visible()
        expect(tab.locator('.mat-textures[open]')).to_be_visible()
        expect(tab.locator('#dye-prev')).to_have_attribute('alt', 'Undyed texture')
        toggle.press('Space')
        expect(tab.locator('#mat-status')).to_contain_text('Dyeing on')
        expect(tab.locator('#mathx0')).to_be_visible()
        assert not slots.evaluate('el=>el.open')
        tab.locator('#mat-close').click()
        paths.clear()
        card.click()
        expect(tab.locator('#colour-id-dialog')).to_contain_text('No linked material')
        tab.keyboard.press('Escape')
        tab.locator('#grid-area .card[data-library-kind=material]').click()
        expect(tab.locator('#mat-sub')).to_have_text(game)
        expect(tab.locator('.dye-legend')).to_be_visible()
        assert len(writes) == 3 and tab.locator('#mat-save').is_disabled()
        expect(sync).to_be_checked()
        sync.press('Space')
        assert not tab.evaluate('materialSaveSnapshot(matEditor).sync_lobby')
        sync.press('Space')
        tab.set_viewport_size({'width': 1024, 'height': 768})
        tab.evaluate("matColor(0, '#aaccee')")
        expect(sync).to_be_checked()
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
        assert list(saves[0]['colors']) == [colour['name']] and saves[0]['scalars'] == {}
        labels = tab.evaluate('paths => paths.map(game_rel => sbSubLabel({file_type:"material",game_rel}))', [game, lobby])
        assert labels[0].startswith('Gameplay') and labels[1].startswith('Lobby'), labels
        checks.append('Material cards load previews at low priority. The gameplay save can opt out of Lobby and Lobby has no reverse switch')
        assert not imports and not errors, errors
        checks.append('Colour ID cards choose exact material paths without importing masks. Direct painting opens slots, preserves drafts and restores controls on failure or re-enable')
    finally:
        tab.close()
