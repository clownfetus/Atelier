# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Material save feedback and originating-draft safety, with intercepted save requests only."""
from pathlib import Path
import re
from time import monotonic
from urllib.parse import quote


ROOT = Path(__file__).resolve().parents[1]
VIEWPORT_HOOK = r"""
window.__materialSaveViewport = {
  seed(names=['Body','Hair'], project=window.atelierProject()) {
    generation++; materialGeneration++; saving=false; viewportProject=project;
    matsByName={}; edited=Object.fromEntries(names.map(name=>[name,{Tint:[1,0,0,1]}]));
    matData=Object.fromEntries(names.map(name=>[name,{
      game_rel:'Fixture/MI_'+name, mapping_via:'component', colors:[{name:'Tint',rgba:[1,1,1,1]}]
    }]));
    document.getElementById('viewport-status').textContent=''; refreshFoot();
  },
  select:name=>{selectedMaterial=name; buildPanel();},
  state:()=>({edited,saving,project:viewportProject}),
  edit:(name,rgba)=>{(edited[name] ||= {}).Tint=rgba;},
  save:saveEdits,
  replace() {
    generation++; materialGeneration++; edited={New:{Tint:[0,0,1,1]}};
    viewportProject='Other project';
    document.getElementById('viewport-status').textContent='New viewport status';
  }
};
"""


def run_material_save_motion_checks(page, context, url, report, checks):
    material_page = context.new_page()
    errors, requests, pending = [], [], []
    material_page.on('pageerror', lambda error: errors.append(error.stack or str(error)))
    material_page.route('**/static/viewport.js', lambda route: route.fulfill(
        body=(ROOT / 'gui/viewport.js').read_text(encoding='utf-8') + VIEWPORT_HOOK,
        content_type='text/javascript'))
    material_page.route('**/api/material_params?*', lambda route: route.fulfill(json={
        'ok': True, 'edit_revision': 'fixture-v1', 'inspect': 'MI_Inspect' in route.request.url,
        'colors': [{'name': 'Tint', 'rgba': [.25, .5, .75, 1]}],
        'scalars': [{'name': 'Roughness', 'value': .35}]}))
    material_page.route('**/api/dye_info?*', lambda route: route.fulfill(json={'dyeable': False}))
    imports = []
    material_page.route('**/api/imported', lambda route: route.fulfill(json=imports))
    response = {'payload': {'ok': True, 'inten_saved': True}, 'defer': False, 'abort': False}

    def save_fixture(route):
        requests.append({'body': route.request.post_data_json,
                         'project': route.request.headers.get('x-atelier-project')})
        if response['defer']:
            pending.append(route)
        elif response['abort']:
            route.abort('failed')
        else:
            route.fulfill(json=response['payload'])

    material_page.route('**/api/material_save', save_fixture)

    def clear_toasts():
        material_page.evaluate("document.querySelectorAll('#toast-area .toast').forEach(el=>el.remove())")

    def open_editor(name='MI_Fixture'):
        material_page.evaluate("name=>openMaterialEditor({name,game_rel:'Fixture/'+name})", name)
        material_page.wait_for_selector('#mathx0')

    def wait_editor_closed():
        # Editor transitions may commit their class change after saveMaterial resolves.
        material_page.locator('#material-overlay.active').wait_for(state='detached')

    def wait_for_stationary_editor():
        # A rendered sphere can still be moving with the opening panel. The handoff
        # correctly cancels if its captured position shifts by more than two pixels.
        material_page.wait_for_function(
            "document.querySelector('#material-overlay.active .mat-modal')?.getAnimations().length === 0",
            timeout=4000)

    def state_toasts(state):
        return material_page.locator(f'#toast-area [data-atelier-motion="glyph"][data-glyph-state="{state}"]')

    def wait_pending(count):
        deadline = monotonic() + 5
        while len(pending) < count and monotonic() < deadline:
            material_page.wait_for_timeout(10)
        assert len(pending) >= count, (len(pending), count)

    def start_save(expression='saveMaterial()', promise='materialSavePending'):
        count = len(pending)
        material_page.evaluate(f'() => {{ window.{promise}={expression}; }}')
        wait_pending(count + 1)
        return pending[count]

    try:
        material_page.goto(url)
        material_page.wait_for_function('window.__materialSaveViewport && window.AtelierMotion?.glyph && window.AtelierMaterialSaveFeedback && window.atelierProject?.()')
        material_page.wait_for_selector('#grid-area .card')
        material_page.emulate_media(reduced_motion='no-preference')
        material_page.evaluate("() => { window.materialOriginalProject=_activeProjectName; _activeProjectName='Save Ω'; }")

        clear_toasts()
        open_editor()
        material_page.evaluate('saveMaterial()')
        wait_editor_closed()
        assert state_toasts('success').count() == 1
        assert requests[-1] == {'project': quote('Save Ω', safe=''), 'body': {
            'game_rel': 'Fixture/MI_Fixture', 'edit_revision': 'fixture-v1',
            'colors': {}, 'scalars': {}, 'inten': {}}}, requests[-1]

        # Sending the complete opening snapshot would round unedited values.
        # Exercise both controls before checking the actual changed-field payload.
        clear_toasts()
        open_editor('MI_Changed')
        material_page.evaluate("matColor(0, '#4080bf'); matScalar(0, '.625', false)")
        assert material_page.evaluate('materialDirtyCount()') == 2
        material_page.locator('#mat-save').click()
        wait_editor_closed()
        assert state_toasts('success').count() == 1
        assert requests[-1] == {'project': quote('Save Ω', safe=''), 'body': {
            'game_rel': 'Fixture/MI_Changed', 'edit_revision': 'fixture-v1',
            'colors': {'Tint': [64/255, 128/255, 191/255, 1]},
            'scalars': {'Roughness': .625}, 'inten': {}}}, requests[-1]
        clear_toasts()
        open_editor('MI_Inspect')
        field = material_page.locator('#mathx0')
        before = len(requests)
        assert material_page.locator('#mat-save').is_disabled()
        field.press('Control+s')
        assert material_page.evaluate('matEditor.previewOnly && !_materialSaving.has(matEditor)')
        assert len(requests) == before
        retired = field.element_handle()
        field.fill('#804020')
        field.press('Control+s')
        wait_editor_closed()
        assert len(requests) == before + 1
        assert requests[-1]['body'] == {
            'game_rel': 'Fixture/MI_Inspect', 'edit_revision': 'fixture-v1',
            'colors': {'Tint': [128/255, 64/255, 32/255, 1]}, 'scalars': {}, 'inten': {}}
        assert not errors, errors
        checks.append('Ctrl+S leaves a clean material inspection alone and saves only a newly typed tint before blur')

        clear_toasts()
        open_editor('MI_Intensity')
        retired.evaluate("el=>el.dispatchEvent(new Event('change'))")
        retired.dispose()
        assert material_page.evaluate('materialDirtyCount()') == 0
        assert material_page.evaluate('matEditor.colors[0].rgba') == [.25, .5, .75, 1]
        material_page.evaluate('matEditor.colors[0].inten=4')
        response['payload'] = {'ok': True, 'inten_saved': False}
        material_page.evaluate('saveMaterial()')
        assert requests[-1]['body']['inten'] == {'Tint': 4}
        assert state_toasts('warning').count() >= 1 and state_toasts('success').count() == 0
        assert 'intensit' in material_page.locator('#toast-area').inner_text().lower()
        checks.append('Dialog saves preserve project header and material payload; failed intensity persistence reports warning instead of full success')

        for abort in (False, True):
            clear_toasts()
            open_editor('MI_Retry')
            material_page.evaluate('matEditor.colors[0].rgba=[.8,.2,.1,1]')
            submitted = material_page.evaluate('JSON.stringify(matEditor)')
            response.update(payload={'ok': False, 'error': 'Fixture save failure'}, abort=abort)
            material_page.evaluate('saveMaterial()')
            assert material_page.locator('#material-overlay').evaluate('el=>el.classList.contains("active")')
            assert material_page.evaluate('JSON.stringify(matEditor)') == submitted
            assert state_toasts('error').count() >= 1
            response.update(payload={'ok': True, 'inten_saved': True}, abort=False)
            material_page.evaluate('saveMaterial()')
            assert requests[-1] == requests[-2]
            assert requests[-1]['body']['colors'] == {'Tint': [.8, .2, .1, 1]}
            assert requests[-1]['body']['scalars'] == {}
            assert requests[-1]['body']['edit_revision'] == 'fixture-v1'
            wait_editor_closed()
        checks.append('Failed and rejected saves retain dialog drafts and allow retry without replaying stale outcome state')

        clear_toasts()
        response['defer'] = True
        open_editor('MI_Changing')
        material_page.evaluate("matScalar(0, '.6', false)")
        first = start_save()
        assert requests[-1]['body'] == {
            'game_rel': 'Fixture/MI_Changing', 'edit_revision': 'fixture-v1',
            'colors': {}, 'scalars': {'Roughness': .6}, 'inten': {}}
        before = len(requests)
        material_page.evaluate('() => { window.duplicateMaterialDone=false; saveMaterial().then(()=>duplicateMaterialDone=true); }')
        material_page.wait_for_function('duplicateMaterialDone', timeout=2000)
        assert len(requests) == before, 'Duplicate click issued a second request for the same draft'
        material_page.evaluate('matEditor.colors[0].rgba=[0,0,1,1]')
        first.fulfill(json={'ok': True, 'inten_saved': True, 'edit_revision': 'fixture-v2'})
        material_page.evaluate('materialSavePending')
        assert material_page.evaluate('matEditor.colors[0].rgba') == [0, 0, 1, 1]
        assert material_page.locator('#material-overlay').evaluate('el=>el.classList.contains("active")')
        assert state_toasts('warning').count() >= 1
        second = start_save()
        assert requests[-1]['body'] == {
            'game_rel': 'Fixture/MI_Changing', 'edit_revision': 'fixture-v2',
            'colors': {'Tint': [0, 0, 1, 1]}, 'scalars': {}, 'inten': {}}
        second.fulfill(json={'ok': True, 'inten_saved': True})
        material_page.evaluate('materialSavePending')
        wait_editor_closed()
        for stale_case in ('closed', 'reopened', 'project'):
            open_editor('MI_Origin')
            old = start_save()
            if stale_case in ('closed', 'reopened'):
                material_page.evaluate('closeMaterialEditor(true)')
            if stale_case == 'reopened':
                open_editor('MI_Newer')
                material_page.locator('#mat-status').evaluate("el=>el.textContent='New draft status'")
            if stale_case == 'project':
                material_page.evaluate("_activeProjectName='Other project'; document.getElementById('mat-status').textContent='Other project status'")
            old.fulfill(json={'ok': True, 'inten_saved': True})
            material_page.evaluate('materialSavePending')
            assert requests[-1]['project'] == quote('Save Ω', safe='')
            if stale_case == 'closed':
                assert material_page.evaluate('matEditor') is None
            elif stale_case == 'reopened':
                assert material_page.evaluate('matEditor.name') == 'MI_Newer'
                assert material_page.locator('#mat-status').inner_text() == 'New draft status'
            else:
                assert material_page.locator('#mat-status').inner_text() == 'Other project status'
            material_page.evaluate("closeMaterialEditor(true); _activeProjectName='Save Ω'")
        checks.append('In-flight dialog saves deduplicate, retain newer edits and cannot close or overwrite a later dialog/project')

        clear_toasts()
        material_page.evaluate('__materialSaveViewport.seed()')
        body = start_save('__materialSaveViewport.save()', 'viewportSavePending')
        count = len(pending)
        body.fulfill(json={'ok': True})
        wait_pending(count + 1)
        pending[count].fulfill(json={'ok': False, 'error': 'Fixture Hair failure'})
        material_page.evaluate('viewportSavePending')
        state = material_page.evaluate('__materialSaveViewport.state()')
        assert list(state['edited']) == ['Hair'] and not state['saving'], state
        assert state_toasts('warning').count() >= 1 and state_toasts('success').count() == 0
        response['defer'] = False
        response['payload'] = {'ok': True}
        material_page.evaluate('__materialSaveViewport.save()')
        assert not material_page.evaluate('__materialSaveViewport.state().edited')
        assert requests[-1]['body'] == {'game_rel': 'Fixture/MI_Hair', 'colors': {'Tint': [1, 0, 0, 1]}, 'scalars': {}}
        assert requests[-1]['project'] == quote('Save Ω', safe='')
        clear_toasts()
        response['defer'] = True
        material_page.evaluate("__materialSaveViewport.seed(['Body'])")
        old = start_save('__materialSaveViewport.save()', 'viewportSavePending')
        material_page.evaluate("__materialSaveViewport.edit('Body',[0,0,1,1])")
        old.fulfill(json={'ok': True})
        material_page.evaluate('viewportSavePending')
        assert material_page.evaluate('__materialSaveViewport.state().edited.Body.Tint') == [0, 0, 1, 1]
        assert state_toasts('warning').count() >= 1 and state_toasts('success').count() == 0
        material_page.evaluate("__materialSaveViewport.seed(['Body'])")
        old = start_save('__materialSaveViewport.save()', 'viewportSavePending')
        material_page.evaluate('__materialSaveViewport.replace()')
        old.fulfill(json={'ok': True})
        material_page.evaluate('viewportSavePending')
        assert material_page.locator('#viewport-status').inner_text() == 'New viewport status'
        assert material_page.evaluate('__materialSaveViewport.state().edited.New.Tint') == [0, 0, 1, 1]
        assert not material_page.evaluate('__materialSaveViewport.state().saving')
        clear_toasts()
        material_page.evaluate("__materialSaveViewport.seed(['Body'])")
        old = start_save('__materialSaveViewport.save()', 'viewportSavePending')
        material_page.evaluate("_activeProjectName='Other project'; document.getElementById('viewport-status').textContent='Other project status'")
        old.fulfill(json={'ok': True})
        material_page.evaluate('viewportSavePending')
        assert not material_page.evaluate('__materialSaveViewport.state().saving')
        assert material_page.locator('#viewport-status').inner_text() == 'Other project status'
        assert 'Save Ω:' in material_page.locator('#toast-area').inner_text()
        material_page.evaluate("_activeProjectName='Save Ω'")
        checks.append('Viewport saves retain failed/newer recolors, retry the correct payload and leave replacement viewport status untouched')

        response.update(defer=False, payload={'ok': True, 'inten_saved': True})
        material_page.evaluate('window.originalMaterialPresentation=AtelierMaterialSaveFeedback')
        for failure in ('missing', 'throwing'):
            clear_toasts()
            material_page.evaluate("failure=>{window.AtelierMaterialSaveFeedback=failure==='missing' ? undefined : {toast:()=>{throw Error('Fixture presentation failure')}}; window.materialInjected=false;}", failure)
            name = f'MI_{failure} <img src=x onerror="window.materialInjected=true"> & Ω'
            open_editor(name)
            before = len(requests)
            material_page.evaluate('saveMaterial()')
            assert len(requests) == before + 1
            assert name in material_page.locator('#toast-area').inner_text()
            assert material_page.locator('#toast-area img').count() == 0
            assert not material_page.evaluate('materialInjected')
            wait_editor_closed()
            open_editor(name)
            message = '<img src=x onerror="window.materialInjected=true"> fixture error & Ω'
            response['payload'] = {'ok': False, 'error': message}
            material_page.evaluate('saveMaterial()')
            assert message in material_page.locator('#toast-area').inner_text()
            assert material_page.locator('#toast-area img').count() == 0
            assert not material_page.evaluate('materialInjected')
            material_page.evaluate('closeMaterialEditor(true)')
            response['payload'] = {'ok': True, 'inten_saved': True}
        material_page.evaluate('window.AtelierMaterialSaveFeedback=originalMaterialPresentation')
        clear_toasts()
        material_page.evaluate(r"""() => {
          const original=AtelierMotion.glyph;
          try {
            for (const failure of ['missing','mount']) {
              AtelierMotion.glyph=failure==='missing' ? undefined : {mount:()=>{throw Error('Fixture mount failure')}};
              const el=toastMaterialSave('Static save fallback','error',5000);
              if (!el?.isConnected || !el.textContent.includes('Static save fallback')) throw Error('Lost static save message');
              el.remove();
            }
          } finally { AtelierMotion.glyph=original; }
        }""")
        checks.append('Missing or throwing save presentation preserves successful requests and renders filenames/errors as text with static fallback')

        material_page.evaluate(r"""() => {
          window.materialToast=AtelierMaterialSaveFeedback.toast('Saving fixture','saving',0);
          window.materialToastHost=materialToast.querySelector('[data-atelier-motion=glyph]');
          if (materialToastHost?.dataset.glyphState!=='busy') throw Error('Saving toast is not working');
          materialToast.remove(); materialToast.remove();
          window.clickedMaterialToast=AtelierMaterialSaveFeedback.toast('Saved fixture','success',5000);
          clickedMaterialToast.click();
          window.timedMaterialToast=AtelierMaterialSaveFeedback.toast('Saved fixture','success',60);
        }""")
        material_page.wait_for_function('!materialToast.isConnected && !clickedMaterialToast.isConnected && !timedMaterialToast.isConnected')
        assert material_page.evaluate("!materialToastHost.querySelector('svg')"), 'Toast removal left its glyph'
        clear_toasts()
        response['defer'] = True
        open_editor('MI_Save_feedback')
        wait_for_stationary_editor()
        save = start_save()
        for theme in ('light', 'dark'):
            material_page.locator('#settings-theme').evaluate('(el,value)=>{el.value=value;el.dispatchEvent(new Event("change"));}', theme)
            # The material loader stays in the existing footer, beside the authoritative text.
            assert material_page.locator('#mat-status').inner_text() == 'Saving…'
            badge = material_page.locator('#material-overlay .material-save-badge[data-glyph-state="busy"][data-glyph-asset="material"][data-glyph-tier="inline"]')
            badge.wait_for()
            box = badge.bounding_box()
            assert box['width'] == 90 and box['height'] == 44, box
            assert material_page.locator('#material-overlay').evaluate('el=>el.classList.contains("active")')
            material_page.screenshot(path=str(report / f'material-save-saving-{theme}.png'), animations='disabled')
        save.fulfill(json={'ok': True, 'inten_saved': True})
        material_page.evaluate('materialSavePending')
        # Wait for the toast's own entrance spring so we measure the settled 59 × 40 CSS slot.
        material_page.wait_for_function("""() => {
          const toast = document.querySelector('#toast-area [data-atelier-motion="glyph"][data-glyph-state="success"]')?.closest('.toast');
          return !!toast && toast.getAnimations().every(a => a.animationName !== 'toast-spring-scale' && a.animationName !== 'toast-unfold');
        }""", timeout=4000)
        for theme in ('light', 'dark'):
            material_page.locator('#settings-theme').evaluate('(el,value)=>{el.value=value;el.dispatchEvent(new Event("change"));}', theme)
            box = state_toasts('success').bounding_box()
            # At fractional DPI, Chrome's rendered box can differ by a
            # layout unit even though the CSS slot is still 59 × 40.
            assert abs(box['width'] - 59) <= 1 / 64 and abs(box['height'] - 40) <= 1 / 64, box
            material_page.screenshot(path=str(report / f'material-save-success-{theme}.png'), animations='disabled')
        assert material_page.locator('#material-overlay .material-save-badge').count() == 0
        checks.append('Save toasts clean up on removal/click/timeout and use 40px results beside the 44px material loader in both themes')
        clear_toasts()
        imports.extend([
            {'token': 'receipt-body', 'name': 'Body', 'game_rel': 'Fixture/MI_Body',
             'file_type': 'material', 'selected': True},
            {'token': 'receipt-other', 'name': 'Body', 'game_rel': 'Other/MI_Body',
             'file_type': 'material', 'selected': True},
        ])
        material_page.evaluate(r"""() => {
          document.body.dataset.page='workspace';
          const workspace=document.getElementById('workspace'), stage=document.getElementById('workspace-stage');
          workspace.hidden=false; stage.hidden=false;
          // The fixture stands in for the desktop model renderer; the save and dock are real.
          const source=document.getElementById('viewport-overlay');
          stage.append(source); source.classList.add('active','mounted');
          const dock=document.getElementById('workspace-dock');
          dock.scrollIntoView();
          const focus=document.getElementById('workspace-choose');
          focus.hidden=false; focus.focus({preventScroll:true});
          const observer=new MutationObserver(records => {
            for (const record of records) for (const el of record.addedNodes) {
              if (el.nodeType===1 && el.hasAttribute('data-asset-flight'))
                window.assetReceipts.push([el.dataset.destination, el.dataset.piece, el.getAttribute('aria-hidden')]);
            }
          });
          window.assetReceipts=[];
          observer.observe(document.body,{subtree:true,childList:true});
        }""")
        material_page.route('**/api/material_changes?*', lambda route: route.fulfill(json={'ok': True, 'changes': []}))
        material_page.evaluate('loadSidebar()')
        material_page.locator('#workspace-dock').scroll_into_view_if_needed()
        material_page.wait_for_function("""document.querySelector('[data-token=receipt-body] .workspace-slot-art')?.textContent === 'Settings'""")

        def save_body(result):
            material_page.evaluate("__materialSaveViewport.seed(['Body'])")
            save = start_save('__materialSaveViewport.save()', 'viewportSavePending')
            assert material_page.evaluate('assetReceipts.length') == 0
            save.fulfill(json=result)
            material_page.evaluate('viewportSavePending')

        save_body({'ok': False, 'error': 'fixture failure'})
        assert material_page.evaluate('assetReceipts.length') == 0
        material_page.emulate_media(reduced_motion='reduce')
        save_body({'ok': True})
        assert material_page.evaluate('assetReceipts.length') == 0
        material_page.emulate_media(reduced_motion='no-preference')
        for dial in ('off', 'calm'):
            material_page.locator('#settings-motion').evaluate(
                '(el,value)=>{el.value=value;el.dispatchEvent(new Event("change"));}', dial)
            save_body({'ok': True})
            assert material_page.evaluate('assetReceipts.length') == 0
        material_page.locator('#settings-motion').evaluate(
            'el=>{el.value="full";el.dispatchEvent(new Event("change"));}')
        for interruption in (
            'document.getElementById("workspace-stage").hidden=true; document.getElementById("workspace-stage").hidden=false;',
            'const s=document.getElementById("viewport-overlay"); s.classList.remove("active"); s.classList.add("active");',
            'document.getElementById("workspace-dock").style.visibility="hidden";',
        ):
            material_page.evaluate("__materialSaveViewport.seed(['Body'])")
            save = start_save('__materialSaveViewport.save()', 'viewportSavePending')
            material_page.evaluate('() => { ' + interruption + ' }')
            save.fulfill(json={'ok': True})
            material_page.evaluate('viewportSavePending')
            assert material_page.evaluate('assetReceipts.length') == 0
        material_page.locator('#workspace-dock').evaluate('el => el.style.removeProperty("visibility")')
        material_page.locator('#workspace-dock').scroll_into_view_if_needed()
        save_body({'ok': True})
        assert material_page.evaluate('assetReceipts') == [['Fixture/MI_Body', 'material', 'true']], material_page.evaluate('assetReceipts')
        assert material_page.evaluate('document.activeElement.id') == 'workspace-choose'
        assert 'Saved recolours to 1 material' in material_page.locator('#viewport-status').inner_text()
        material_page.evaluate('AtelierAssetHandoff.stop()')
        material_page.evaluate('loadSidebar()')
        assert material_page.evaluate('assetReceipts.length') == 1
        material_page.set_viewport_size({'width': 1400, 'height': 1400})
        clear_toasts()
        material_page.evaluate(r"""() => {
          document.getElementById('body').hidden=true;
          document.getElementById('workspace-choice').hidden=true;
          document.getElementById('workspace').classList.add('is-editing');
          window.assetFlights=[];
          new MutationObserver(records => {
            for (const record of records) for (const el of record.addedNodes) {
              if (el.nodeType===1 && el.hasAttribute('data-asset-flight')) {
                const cp=el.getAnimations()[0]?.effect.getKeyframes();
                window.assetFlights.push({kind:el.dataset.piece, frames:cp?.map(frame=>frame.transform)});
              }
            }
          }).observe(document.body,{childList:true});
          __materialSaveViewport.seed(['Body']);
          __materialSaveViewport.select('Body');
        }""")
        material_page.locator('#workspace-dock').scroll_into_view_if_needed()
        save = start_save('__materialSaveViewport.save()', 'viewportSavePending')
        assert material_page.evaluate('assetFlights.length') == 0
        save.fulfill(json={'ok': True})
        material_page.evaluate('viewportSavePending')
        assert material_page.evaluate('assetFlights.length') == 1
        assert material_page.evaluate('assetFlights[0].kind') == 'material'
        assert material_page.evaluate('assetReceipts')[-1] == ['Fixture/MI_Body', 'material', 'true']
        assert material_page.evaluate('assetReceipts.length') == 2
        material_page.evaluate('AtelierAssetHandoff.stop()')
        checks.append('Confirmed single inline material save pops a copper disc flight to the matching visible Workspace tray row; failure, non-Full modes, reduced motion, hidden/reopened surfaces and refresh never replay it')
        # Exercise the actual UI and routing with a deterministic renderer contract.
        # The renderer has separate coverage for real texture/raster output.
        material_page.evaluate(r"""() => {
          const src = 'data:image/svg+xml,' + encodeURIComponent(
            '<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32"><circle cx="16" cy="16" r="14" fill="peru"/></svg>');
          const cache = new Map(), key = (path, project) => JSON.stringify([path, project]);
          window.ballCalls = []; window.ballDraws = [];
          const paint = (canvas,draft) => {
            const context=canvas.getContext('2d'), r=canvas.width/2;
            const shade=context.createRadialGradient(r*.8,r*.55,0,r,r,.9*r);
            shade.addColorStop(0,'#feeedc');
            shade.addColorStop(.55,draft?.colors?.[0]?.rgba?.[0] === .25 ? 'peru' : 'teal');
            shade.addColorStop(1,'#342433');
            context.clearRect(0,0,canvas.width,canvas.height);
            context.fillStyle=shade; context.beginPath(); context.arc(r,r,.88*r,0,Math.PI*2); context.fill();
            ballDraws.push(structuredClone(draft));
          };
          window.AtelierMaterialBall = {
            cached:(path,project)=>cache.get(key(path,project)),
            async open(path,project,{signal}) {
              ballCalls.push([path,project]);
              if (path.endsWith('MI_Missing')) return {ok:false,reason:'This material is not supported.'};
              if (path.endsWith('MI_Slow')) {
                await new Promise(resolve => { window.lateBall = resolve; });
                if (signal.aborted) throw new DOMException('Cancelled','AbortError');
              }
              const value={ok:true,src,label:path,hasColourId:path.endsWith('MI_Masked')};
              cache.set(key(path,project),value); return value;
            },
            async live(path,project,{signal,canvas}) {
              const value = await this.open(path,project,{signal});
              return value.ok ? {ok:true,draw:draft=>paint(canvas,draft),dispose(){}} : value;
            },
            invalidate(project) {
              for (const ident of cache.keys()) if (JSON.parse(ident)[1]===project) cache.delete(ident);
              dispatchEvent(new CustomEvent('atelier:material-ball-invalidated',{detail:{project}}));
            },
          };
        }""")
        studio_ball = material_page.locator('#viewport-overlay .material-ball-panel')
        assert studio_ball.count() == 1
        assert material_page.evaluate('ballCalls.length') == 0
        studio_ball.locator('summary').click()
        studio_ball.locator('img').wait_for()
        assert not studio_ball.locator('.material-ball-fallback').is_visible()
        assert material_page.evaluate('ballCalls') == [['Fixture/MI_Body', 'Save Ω']]
        assert 'Unsaved edits are not included' in studio_ball.locator('[role=status]').inner_text()
        studio_ball.locator('summary').focus()
        material_page.evaluate('__materialSaveViewport.select("Body")')
        assert studio_ball.locator('summary').evaluate('el => document.activeElement === el')
        assert material_page.evaluate('ballCalls.length') == 1, 'A same-material render reopened the raster'
        material_page.evaluate("AtelierMaterialBall.invalidate('Save Ω')")
        studio_ball.locator('img').wait_for()
        assert material_page.evaluate('ballCalls.length') == 2, 'An open exact panel did not refresh'
        assert studio_ball.locator('summary').evaluate('el => document.activeElement === el')
        material_page.set_viewport_size({'width': 1024, 'height': 768})
        material_page.emulate_media(reduced_motion='reduce')
        for theme in ('light', 'dark'):
            material_page.locator('#settings-theme').evaluate(
                '(el,value)=>{el.value=value;el.dispatchEvent(new Event("change"));}', theme)
            studio_ball.locator('img').scroll_into_view_if_needed()
            assert studio_ball.locator('img').evaluate(r"""el => {
              const r=el.getBoundingClientRect();
              return r.width===76 && r.height===76 && r.left>=0 && r.right<=innerWidth &&
                el.getAnimations().length===0;
            }""")
            material_page.screenshot(path=str(report / f'material-sphere-{theme}.png'), animations='disabled')
        material_page.emulate_media(reduced_motion='no-preference')

        assets = [
            {'type': 'folder', 'name': 'MI_Body folder', 'rel_path': 'Fixture/Folder', 'count': 1},
            {'type': 'asset', 'name': 'Body', 'file_type': 'material', 'game_rel': 'Fixture/MI_Body'},
            {'type': 'asset', 'name': 'Masked', 'file_type': 'material', 'game_rel': 'Fixture/MI_Masked'},
            {'type': 'asset', 'name': 'Another Body', 'file_type': 'material', 'game_rel': 'Other/MI_Body'},
        ]
        material_page.route('**/api/browse?*', lambda route: route.fulfill(json=assets))
        material_page.evaluate(r"""() => {
          document.body.dataset.page='library';
          document.getElementById('body').hidden=false;
          document.getElementById('workspace').hidden=true;
          document.getElementById('viewport-overlay').classList.remove('active');
          return renderGrid();
        }""")
        card_stills = material_page.locator('#grid-area .material-ball-still')
        card_stills.wait_for(timeout=3000)
        assert card_stills.count() == 1
        assert card_stills.evaluate("el=>el.closest('.card')._libraryCard.game_rel") == 'Fixture/MI_Body'
        assert material_page.evaluate('ballCalls.length') == 2

        # With keyboard focus on Close, a delayed tooltip must not consume Escape.
        card = material_page.locator('#grid-area .card[data-library-path="Fixture/MI_Body"]')
        card.press('Enter')
        material_page.locator('#material-overlay.active #mat-close:focus').wait_for(timeout=3000)
        material_page.wait_for_timeout(550)
        material_page.keyboard.press('Escape')
        assert not material_page.locator('#material-overlay.active').count(), 'First Escape left the clean editor open'
        assert card.evaluate('el=>el===document.activeElement')
        # Revisit without re-rendering any material. Hidden lazy images may
        # never intersect the grid in the native WebView.
        calls = material_page.evaluate('ballCalls.length')
        material_page.evaluate('renderGrid()')
        card_stills.wait_for(timeout=3000)
        assert card_stills.evaluate('el=>el.naturalWidth > 0 && el.loading !== "lazy"')
        assert material_page.evaluate('ballCalls.length') == calls
        card.press('Enter')
        material_page.locator('#material-overlay.active #mathx0').wait_for()
        material_page.evaluate('matEditor.colors[0].rgba[0]=.7; _matRefreshDirty()')
        material_page.keyboard.press('Escape')
        material_page.locator('#atelier-confirm-cancel').wait_for()
        material_page.keyboard.press('Escape')
        assert material_page.evaluate("matEditor.colors[0].rgba[0] === .7 && !document.querySelector('.north-question')")
        material_page.evaluate('closeMaterialEditor(true)')
        checks.append('At compact width a single Escape closes the clean material editor after keyboard focus settles')
        editor_ball = material_page.locator('#material-overlay .material-ball-hero')
        open_editor('MI_Masked')
        canvas = editor_ball.locator('canvas')
        canvas.wait_for()
        assert canvas.evaluate('el => el.getBoundingClientRect().width >= 230')
        assert card_stills.count() == 1, 'A cached masked still replaced its Library Colour ID'
        edits = len(requests)
        material_page.evaluate("""() => {
          window.beforeDraftBall=ballDraws.length; matEditor.colors[0].rgba[0]=.8; _matRefreshDirty();
        }""")
        material_page.wait_for_function('ballDraws.length > beforeDraftBall && ballDraws.at(-1).colors[0].rgba[0] === .8')
        assert len(requests) == edits, 'A live preview must not save changes'
        material_page.evaluate('matRevertDraft()')
        material_page.wait_for_function('ballDraws.at(-1).colors[0].rgba[0] === .25')
        material_page.screenshot(path=str(report / 'material-sphere-centre.png'), animations='disabled')
        material_page.set_viewport_size({'width': 640, 'height': 680})
        assert canvas.evaluate('el => el.getBoundingClientRect().width >= 150 && el.getBoundingClientRect().right <= innerWidth')
        assert canvas.evaluate('''el => {
          const image = el.getBoundingClientRect();
          const status = el.closest('section').querySelector('[role=status]').getBoundingClientRect();
          return status.top >= image.bottom;
        }''')
        assert material_page.locator('#mat-save').is_visible()
        material_page.evaluate('closeMaterialEditor(true)')
        open_editor('MI_Missing')
        editor_ball.get_by_text('This material is not supported.').wait_for()
        assert editor_ball.locator('.material-ball-fallback').is_visible()
        material_page.evaluate('closeMaterialEditor(true)')
        open_editor('MI_Slow')
        material_page.wait_for_function('typeof lateBall === "function"')
        material_page.evaluate('closeMaterialEditor(true)')
        open_editor('MI_Replacement')
        material_page.evaluate('lateBall()')
        canvas.wait_for()
        assert material_page.evaluate("!AtelierMaterialBall.cached('Fixture/MI_Slow','Save Ω')")
        material_page.evaluate('closeMaterialEditor(true)')
        material_page.evaluate("AtelierMaterialBall.invalidate('Save Ω')")
        assert card_stills.count() == 0
        assert material_page.locator('#grid-area .card').count() == 4
        checks.append('Editor centres the live sphere, updates draft and revert before saving, keeps compact actions and isolates safe Library stills, Colour ID, fallback and stale requests')
        # A persisted sample becomes a copper disc and lands at the exact tray row.
        material_page.set_viewport_size({'width': 1400, 'height': 900})
        response.update(payload={'ok':True,'inten_saved':True}, defer=False, abort=False)
        imports[:] = [
            {'token':'sphere-one','game_rel':'Fixture/MI_SavedSphere','name':'Saved sample','file_type':'material','selected':True},
            {'token':'sphere-decoy','game_rel':'Other/MI_SavedSphere','name':'Same name','file_type':'material','selected':True},
        ]
        clear_toasts()
        await_mode = """() => {
          document.documentElement.dataset.motionMode='full';
          window.sphereFlights=[];
          const animate=Element.prototype.animate;
          Element.prototype.animate=function(frames, options){
            const a=animate.call(this,frames,options);
            if(this.matches('[data-asset-flight="sphere"]')) {
              const path=this.dataset.destination;
              const thumb=[...document.querySelectorAll('#sidebar-list .sb-item')].find(el=>el.dataset.gameRel===path)?.querySelector('.sb-thumb');
              sphereFlights.push({path, frames, tray:thumb?.getBoundingClientRect().toJSON(),
                sample:!!(this.querySelector('canvas')||document.querySelector('[data-asset-contour] canvas')), disk:!!this.querySelector('svg[data-piece="material"]')});
              a.updatePlaybackRate(.15);
            }
            return a;
          };
        }"""
        material_page.evaluate(await_mode)
        open_editor('MI_SavedSphere')
        canvas.wait_for()
        material_page.evaluate("""() => {
          matEditor.colors[0].rgba[0]=.75; _matRefreshDirty();
        }""")
        material_page.wait_for_function('ballDraws.at(-1)?.colors[0]?.rgba[0] === .75')
        material_page.evaluate('loadSidebar()')
        wait_for_stationary_editor()
        source = canvas.bounding_box()
        material_page.evaluate("window.savedPaint = document.querySelector('#mat-stage canvas').toDataURL()")
        controls = material_page.locator('#mat-body')
        original = controls.bounding_box()
        # Hold the confirmed refresh. The closed editor must keep its exact
        # composed paint while the destination is being verified.
        deferred_tray = []
        material_page.route('**/api/imported', lambda route: deferred_tray.append(route), times=1)
        material_page.evaluate('saveMaterial()')
        wait_editor_closed()
        material_page.wait_for_timeout(185)
        assert len(deferred_tray) == 1
        assert controls.bounding_box() == original and canvas.bounding_box() == source, 'The editor lost its composition while waiting for the tray'
        assert material_page.evaluate("""()=>{const o=document.querySelector('#material-overlay');
          return o.inert && !matEditor && !o.contains(document.activeElement) && !document.querySelector('[data-asset-flight]') &&
            document.querySelector('#mat-status').textContent === 'Saved'}""")
        deferred_tray[0].fulfill(json=imports)
        material_page.wait_for_function('sphereFlights.length === 1',timeout=4000)
        launched = material_page.evaluate('sphereFlights[0]')
        assert launched['sample'] and launched['disk'] and launched['path'] == 'Fixture/MI_SavedSphere'
        retired = material_page.locator('#material-overlay')
        assert retired.get_attribute('data-asset-package-retired') == ''
        assert retired.evaluate("""node=>node.inert && !node.classList.contains('active') &&
            getComputedStyle(node).pointerEvents==='none' && !node.contains(document.elementFromPoint(innerWidth/2,innerHeight/2))""")
        for label, progress in (('start',0),('early',.13),('mid',.33),('sealed',.595),('flight',.86),('arrival',.975)):
            material_page.evaluate(r'''progress => {
              for (const animation of document.getAnimations()) {
                if (!animation.effect.target?.closest('[data-asset-flight],[data-asset-package]')) continue;
                animation.pause(); animation.currentTime=progress*animation.effect.getTiming().duration;
              }
            }''',progress)
            if label == 'start':
                assert controls.bounding_box() == original and canvas.bounding_box() == source
            if label in ('start', 'early', 'mid'):
                assert canvas.evaluate("""node=>node.closest('[data-asset-contour]')?.contains(document.querySelector('#mat-body')) &&
                    getComputedStyle(node).visibility==='visible' && getComputedStyle(node).opacity==='1' &&
                    node.toDataURL()===savedPaint"""), 'The original frame must seal without a fade or blank panel'
            material_page.screenshot(path=str(report/f'asset-material-retired-editor-contour-{label}.png'))
        positions = launched['frames']
        def anchored(frame, x, y):
            transform = frame['transform']
            actual = [float(v) for v in re.findall(r'(-?[\d.]+)px', transform)[:2]]
            assert len(actual) == 2 and abs(actual[0] - x) < 2 and abs(actual[1] - y) < 2, (actual, x, y, launched)
        anchored(positions[0], source['x'] + source['width']/2 - 8, source['y'] + source['height']/2 - 8)
        exact = launched['tray']
        anchored(positions[-1], exact['left'] + exact['width']/2 - 8, exact['top'] + exact['height']/2 - 8)
        anchored(positions[1], source['x'] + source['width']/2 - 8, source['y'] + source['height']/2 - 8)
        assert positions[0]['transform'] == positions[1]['transform'], 'The canonical disc waits at the source until the contour seals'
        assert 'scale(2.625' in positions[1]['transform'] and re.search(r'rotate\(0(?:\.0+)?deg\)', positions[1]['transform']), 'The face-on sealed disc holds at the morph endpoint before seal pop'
        material_page.keyboard.press('Tab')
        assert material_page.locator('[data-asset-flight="sphere"]').count() == 0
        assert retired.get_attribute('data-asset-package-retired') is None
        assert not material_page.locator('[data-asset-package]').count()

        assert retired.evaluate('node=>!node.inert && !node.getClientRects().length')
        # A quick refresh uses the same fold, and a programme-driven reopen
        # must recover the real editor without a pending cleanup clearing it.
        clear_toasts()
        open_editor('MI_SavedSphere')
        canvas.wait_for()
        material_page.evaluate("matEditor.colors[0].rgba[0]=.72; _matRefreshDirty()")
        material_page.wait_for_function('ballDraws.at(-1)?.colors[0]?.rgba[0] === .72')
        material_page.evaluate('loadSidebar()')
        wait_for_stationary_editor()
        material_page.evaluate('saveMaterial()')
        material_page.wait_for_function('sphereFlights.length === 2',timeout=4000)
        open_editor('MI_Replacement')
        canvas.wait_for()
        assert retired.evaluate("node=>!node.inert && !node.hasAttribute('data-asset-composed')")
        assert not material_page.locator('[data-asset-flight],[data-asset-contour]').count()
        material_page.evaluate('closeMaterialEditor(true)')
        # Reduced motion and rejected writes must not create a flying copy.
        for reduced in (True, False):
            clear_toasts()
            material_page.emulate_media(reduced_motion='reduce' if reduced else 'no-preference')
            response['payload'] = {'ok':True,'inten_saved':True} if reduced else {'ok':False,'error':'Fixture rejected'}
            open_editor('MI_SavedSphere')
            canvas.wait_for()
            material_page.evaluate("matEditor.colors[0].rgba[0]=.85; _matRefreshDirty()")
            material_page.evaluate('saveMaterial()')
            if reduced: wait_editor_closed()
            else:
                material_page.get_by_text('Error: Fixture rejected',exact=True).first.wait_for()
                material_page.evaluate('closeMaterialEditor(true)')
            assert material_page.evaluate('sphereFlights.length') == 2
        clear_toasts()
        open_editor('MI_SavedSphere')
        canvas.wait_for()
        material_page.keyboard.press('Escape')
        wait_editor_closed()
        assert material_page.evaluate('sphereFlights.length') == 2
        assert not material_page.locator('[data-asset-contour]').count()
        checks.append('A confirmed material save reforms the retiring editor and its live sphere into the exact copper disc; failure, reduced motion and Escape-only never morph')
        assert not errors, errors
    finally:
        material_page.unroute_all(behavior='ignoreErrors')
        material_page.close()
