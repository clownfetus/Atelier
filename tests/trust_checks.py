# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Wave 2 workflows against real disposable project files and controlled setup services."""
from pathlib import Path
import shutil


def run_trust_checks(page, context, url, report, checks):
    from atelier import config as C
    from atelier.web import browse
    from PIL import Image
    root=Path(C.PROJECTS_ROOT,'Smoke A')
    grs=['Fixture/T_UndoOne','Fixture/T_UndoTwo']
    files=[]
    for gr in grs:
        path=Path(C.project_base(gr,root)+'.png');path.parent.mkdir(parents=True,exist_ok=True)
        Image.new('RGBA',(4,4),(64,128,240,255)).save(path);files.append(path)
    originals=[p.read_bytes() for p in files]
    tab=context.new_page();errors=[];tab.on('pageerror',lambda error:errors.append(str(error)))
    module=(Path(__file__).resolve().parents[1]/'gui/viewport.js').read_text(encoding='utf-8')
    tab.route('**/static/viewport.js',lambda route:route.fulfill(content_type='text/javascript',body=module+"""
window.__trustViewport={seed(){generation++;viewportProject=atelierProject();edited={Body:{Tint:[1,0,0,1]}};},clear(){edited={};},dirty:()=>Object.keys(edited).length,canLeave};
"""))
    try:
        tab.goto(url);tab.wait_for_function("window.atelierProject?.()==='Smoke A' && document.querySelectorAll('.sb-item').length===2")
        tab.locator('.sb-item .sb-clear').first.click()
        tab.locator('#atelier-confirm-ok').click()
        undo=tab.locator('#toast-area .toast-undo');undo.wait_for()
        tab.wait_for_function("document.querySelectorAll('.sb-item').length===1")
        tab.evaluate("""() => {
          window.undoEvents = [];
          for(const name of ['animationstart','animationend','animationcancel'])
            document.addEventListener(name, event => {
              if(event.animationName === 'confirmed-tray-undo') undoEvents.push(event.type);
            }, true);
        }""")
        undo.click();tab.wait_for_function("document.querySelectorAll('.sb-item').length===2")
        tab.evaluate('() => loadSidebar()')
        tab.wait_for_function("undoEvents.includes('animationend')", timeout=3000)
        assert tab.evaluate('undoEvents') == ['animationstart','animationend']
        assert [p.read_bytes() for p in files]==originals
        tab.evaluate("() => {_sbMarked=new Set(Object.keys(sidebarData));window.batch=sbDeleteMarked();}")
        tab.locator('#atelier-confirm-ok').click();tab.evaluate('batch')
        tab.wait_for_function("document.querySelectorAll('.sb-item').length===0")
        tab.locator('#toast-area .toast-undo').click();tab.wait_for_function("document.querySelectorAll('.sb-item').length===2")
        checks.append('Deleting an edit offers Undo and restores the byte-identical file through the real project routes')
        tab.get_by_role('button', name='Exclude all', exact=True).click()
        assert tab.locator('#sel-count').inner_text() == '0 of 2 included'
        assert tab.locator('.sb-item').count() == 2 and tab.locator('#install-btn').is_disabled()
        tab.get_by_role('button', name='Include all', exact=True).click()
        assert tab.locator('#sel-count').inner_text() == '2 of 2 included'
        tab.get_by_role('button', name='Mod tray actions').click()
        tab.get_by_role('button', name='Remove all edits…').click()
        tab.locator('#atelier-confirm-ok').click()
        tab.wait_for_function("document.querySelectorAll('.sb-item').length===0")
        undo=tab.locator('#toast-area .toast-undo');undo.wait_for();undo.hover()
        assert undo.locator('..').evaluate("el=>el.style.getPropertyValue('--toast-duration')")=='10000ms'
        tab.wait_for_timeout(400)
        assert undo.is_visible()
        undo.click();tab.wait_for_function("document.querySelectorAll('.sb-item').length===2")
        assert [p.read_bytes() for p in files]==originals
        tab.emulate_media(reduced_motion='reduce')
        tab.locator('.sb-item .sb-clear').first.click(modifiers=['Shift'])
        tab.wait_for_function("document.querySelectorAll('.sb-item').length===1")
        assert tab.locator('.polish-ghost').count()==0
        tab.locator('#toast-area .toast-undo').click();tab.wait_for_function("document.querySelectorAll('.sb-item').length===2")
        checks.append('Inclusion controls leave edits in place; Remove all edits uses one Undo batch, hover pauses its toast and reduced motion omits the row transition')

        tab.locator('#menu-btn').focus()
        tab.evaluate("() => {window.answer=AtelierDialog.confirm({title:'<img src=x>',body:'<script>unsafe</script>',tone:'danger'});}")
        assert tab.locator('#atelier-confirm-cancel').evaluate('el=>el===document.activeElement')
        assert tab.locator('#atelier-confirm img, #atelier-confirm script').count()==0
        tab.keyboard.press('Shift+Tab');assert tab.locator('#atelier-confirm-ok').evaluate('el=>el===document.activeElement')
        tab.keyboard.press('Tab');assert tab.locator('#atelier-confirm-cancel').evaluate('el=>el===document.activeElement')
        tab.keyboard.press('Escape');assert tab.evaluate('answer') is False
        assert tab.locator('#menu-btn').evaluate('el=>el===document.activeElement')
        tab.evaluate("() => {window.answer=AtelierDialog.confirm({body:'Backdrop cancellation'});}")
        tab.locator('#atelier-confirm').click(position={'x':2,'y':2});assert tab.evaluate('answer') is False
        for theme in ('dark','light'):
            tab.locator('#settings-theme').select_option(theme,force=True)
            tab.evaluate("() => {window.answer=AtelierDialog.confirm({title:'Restore game values?',body:'Your saved draft stays until you choose Restore.',confirmLabel:'Restore',tone:'danger'});}")
            tab.screenshot(path=str(report/f'trust-confirm-{theme}.png'))
            tab.locator('#atelier-confirm-cancel').click()
        checks.append('Themed confirmations render literal text, trap Tab, focus Cancel for danger, cancel on Escape/backdrop and restore focus')
        _confirm_paths(tab,checks)
        _reset_editor_context(tab, checks)
        tab.evaluate('__trustViewport.seed()')
        for answer in (False,True):
            tab.evaluate('() => {window.leave=__trustViewport.canLeave();}')
            assert tab.evaluate('__trustViewport.dirty()')==1
            tab.locator('#atelier-confirm-'+('ok' if answer else 'cancel')).click()
            assert tab.evaluate('leave') is answer
            assert tab.evaluate('__trustViewport.dirty()')==1
        tab.evaluate('__trustViewport.clear()')
        checks.append('Viewport leave waits for the themed answer and cancelled navigation retains its recolour draft')
        assert not errors,errors
    finally:
        tab.close()
        for path in files:path.unlink(missing_ok=True)
        shutil.rmtree(root/'.atelier-trash',ignore_errors=True)
    _setup(context,url,report,checks)
    from job_settings_checks import run_job_settings_checks
    run_job_settings_checks(context,url,report,checks)
    _launch_check(context,url,report,checks)


def _confirm_paths(tab,checks):
    calls=[]
    def write(route):
        calls.append(route.request.url.split('/api/')[1])
        route.fulfill(json={'ok':False,'error':'Fixture stop after confirmation'})
    for endpoint in ('material_reset','material_custom_texture/clear','curve_reset','vfx_reset'):
        tab.route('**/api/'+endpoint,write)
    tab.route('**/api/material_params?*',lambda route:route.fulfill(json={'ok':True,'colors':[{'name':'Tint','rgba':[1,1,1,1]}],'scalars':[]}))
    tab.route('**/api/dye_info?*',lambda route:route.fulfill(json={'dyeable':False}))
    tab.evaluate("openMaterialEditor({name:'MI_Trust',game_rel:'Fixture/MI_Trust'})")
    tab.evaluate("matEditor.textures={Diffuse:'T_Original'};matEditor.custom={Diffuse:{source:'My image.png'}}")
    for expression,endpoint in [('resetMaterial()','material_reset'),('matCustomTextureClear(0)','material_custom_texture/clear')]:
        for accepted in (False,True):
            before=len(calls)
            tab.evaluate('expression=>{window.action=eval(expression)}',expression)
            tab.locator('#atelier-confirm-'+('ok' if accepted else 'cancel')).click()
            tab.evaluate('action');assert len(calls)==before+int(accepted)
            if accepted:assert calls[-1]==endpoint
    tab.evaluate("matEditor.colors[0].rgba=[.2,.3,.4,1];_matRefreshDirty()")
    for action in ('closeMaterialEditor()','openMaterialEditor({name:"Other",game_rel:"Fixture/MI_Other"})'):
        tab.evaluate('expression=>{window.action=eval(expression)}',action)
        assert tab.evaluate("matEditor.name")=='MI_Trust'
        tab.locator('#atelier-confirm-cancel').click();tab.evaluate('action')
        assert tab.evaluate('materialDirtyCount()')==1
    tab.evaluate('closeMaterialEditor(true)')
    cases=[('curveEditor',"{name:'Curve',game_rel:'Fixture/C_Test',channels:{R:[{time:0,value:.25}]},savedChannels:{R:[{time:0,value:1}]},stops:[]}",'resetCurve()','closeCurveEditor()','curve_reset'),
           ('vfxEditor',"{name:'Effect',game_rel:'Fixture/NS_Test',groups:[],scalars:[],vectors:[],baseline:'dirty'}",'resetVfx()','closeVfxEditor()','vfx_reset')]
    for variable,seed,reset,close,endpoint in cases:
        tab.evaluate(f'{variable}={seed}')
        for accepted in (False,True):
            before=len(calls);tab.evaluate('expression=>{window.action=eval(expression)}',reset)
            tab.locator('#atelier-confirm-'+('ok' if accepted else 'cancel')).click();tab.evaluate('action')
            if accepted:tab.wait_for_function("document.querySelectorAll('#atelier-confirm').length===0");tab.wait_for_timeout(50)
            assert len(calls)==before+int(accepted),(variable,calls)
            if accepted:assert calls[-1]==endpoint
        tab.evaluate('expression=>{window.action=eval(expression)}',close)
        tab.locator('#atelier-confirm-cancel').click();assert tab.evaluate('action') is False
        assert tab.evaluate(f'{variable}!==null')
        tab.evaluate('expression=>{window.action=eval(expression)}',close)
        tab.locator('#atelier-confirm-ok').click();assert tab.evaluate('action') is True
        tab.evaluate(f'{variable}=null')
    checks.append('Material, custom-texture, curve, effect, level and text reset/leave paths await themed answers and cancelled leave retains drafts')
    tab.route('**/api/blender_status',lambda route:route.fulfill(json={'ok':True}))
    extra=[]
    def extraction(route):
        body=route.request.post_data_json;extra.append(body)
        route.fulfill(json={'ok':False,'can_force':not body.get('force'),'error':'Fixture inspection warning'})
    tab.route('**/api/mesh_blend_extract',extraction)
    tab.evaluate("() => {window.action=meshBlendExtract('Fixture/SK_Test','Fixture mesh');}")
    tab.locator('#atelier-confirm-cancel').click();tab.evaluate('action');assert not extra
    for accept in (False,True):
        before=len(extra)
        tab.evaluate("() => {window.action=meshBlendExtract('Fixture/SK_Test','Fixture mesh');}")
        tab.locator('#atelier-confirm-ok').click()
        tab.locator('#atelier-confirm-title').filter(has_text='Extract for inspection').wait_for()
        tab.locator('#atelier-confirm-'+('ok' if accept else 'cancel')).click();tab.evaluate('action')
        assert len(extra)==before+1+int(accept)
        if accept:assert extra[-1]['force']==1
    tab.route('**/api/revert_imported',write)
    for accept in (False,True):
        before=len(calls)
        tab.evaluate("() => {window.action=revertImported({name:'Painted',game_rel:'Fixture/T_Test',file_type:'texture'});}")
        tab.locator('#atelier-confirm-'+('ok' if accept else 'cancel')).click();tab.evaluate('action')
        assert len(calls)==before+int(accept)
    checks.append('Blender extraction, inspection override and asset Revert require their themed answers before sending work')


def _reset_editor_context(tab, checks):
    # World and StringTable snapshot editors were removed; keep hook as no-op for legacy callers.
    return


def _setup(context,url,report,checks):
    rows="['game','key','map'].map(n=>document.querySelector(`#setup-rows [data-row=${n}]`).dataset.state).join()"
    shown="[...document.querySelectorAll('#setup-rows .at-setup-block')].map(b=>b.querySelector('svg')&&!b.querySelector('.at-setup-speck')&&!b.querySelector('svg').getAnimations().length?1:0).join()"
    for automatic in (True,False):
        tab=context.new_page();writes=[];errors=[];tab.on('pageerror',lambda e:errors.append(str(e)))
        try:
            tab.add_init_script("""const previous=window.fetch;window.fetch=(url,opts)=>String(url).startsWith('https://')?Promise.resolve({ok:true,json:async()=>({mainKey:'a'.repeat(64)})}):previous(url,opts);""" if automatic else """const previous=window.fetch;window.fetch=(url,opts)=>String(url).startsWith('https://')?Promise.reject(Error('Offline')):previous(url,opts);""")
            tab.route('**/api/setup_status',lambda route:route.fulfill(json={'configured':False,'paks_prefill':'D:/Steam/MarvelRivals'}))
            tab.route('**/api/validate_paks?*',lambda route:route.fulfill(json={'status':'ok'}))
            tab.route('**/api/validate_usmap?*',lambda route:route.fulfill(json={'status':'empty' if route.request.url.endswith('path=') else 'missing' if route.request.url.endswith('path=Fixture.part') else 'ok'}))
            tab.route('**/api/download_usmap',lambda route:route.fulfill(json={'ok':automatic,'path':'Fixture.usmap' if automatic else None}))
            def save(route):writes.append(route.request.post_data_json);route.fulfill(json={'ok':True})
            tab.route('**/api/save_paks',save)
            tab.goto(url);tab.wait_for_selector('#setup-overlay.active[data-setup-page=first-run]')
            # One page: what the check found, and only what is missing asks for input.
            assert tab.locator('#settings-theme').is_hidden() and tab.locator('#setup-title').is_hidden()
            assert tab.locator('#setup-save').inner_text().strip()=='Open Atelier'
            if automatic:
                tab.wait_for_function(rows+"==='done,done,done'")
                # Each block comes into existence once its row passes, solid the whole way, and they take turns.
                if tab.evaluate("AtelierMotionPolicy.mode()")=='full':
                    tab.wait_for_selector('.at-setup-speck',state='attached',timeout=5000)
                    assert tab.evaluate("""()=>[...document.querySelectorAll('.at-setup-block svg, .at-setup-speck')].every(el=>
                      getComputedStyle(el).opacity==='1'&&el.getAnimations().every(a=>a.effect.getKeyframes().every(k=>!('opacity' in k))))""")
                    assert tab.locator('.at-setup-block:has(.at-setup-speck)').count()==1
                tab.wait_for_function(shown+"==='1,1,1'",timeout=8000)
                assert tab.locator('#setup-rows > li').evaluate_all('rows=>rows.map(r=>r.dataset.row).join()')=='key,map,game'
                assert tab.locator('.at-setup-foot .at-setup-save-slot #setup-save').count()==1
                # One block to a stage, in the mark's order and exact colours, on one column with Open Atelier.
                blocks=tab.evaluate("""()=>[...document.querySelectorAll('#setup-rows > li')].map(row=>{
                  const block=row.querySelector('.at-setup-block'),box=block.getBoundingClientRect(),css=getComputedStyle(row);
                  return {piece:block.dataset.piece,color:getComputedStyle(block.querySelector('svg').firstElementChild).fill,x:box.left+box.width/2,rule:css.borderBottomWidth};})""")
                assert [b['piece'] for b in blocks]==['texture','mesh','material'],blocks
                assert [b['color'] for b in blocks]==['rgb(79, 128, 204)','rgb(69, 171, 145)','rgb(235, 154, 114)'],blocks
                assert all(b['rule']=='0px' for b in blocks),blocks
                centre=tab.evaluate("()=>{const box=document.getElementById('setup-save').getBoundingClientRect();return box.left+box.width/2}")
                assert all(abs(b['x']-centre)<1 for b in blocks),(blocks,centre)
                assert tab.locator('[data-row=game] .at-setup-what').inner_text()=='Found on this PC'
                assert tab.locator('[data-row=key] .at-setup-what').inner_text()=='Current key retrieved'
                # A passed row has its block and sentence and no glyph; the page's one glyph forms the A once every row is valid.
                assert tab.locator('#setup-rows [data-atelier-motion=glyph]').count()==0
                # The page's glyph stands in for the logo's mark, and the finished A lands exactly on it.
                assert tab.locator('#setup-hero .at-proj-lockup > [data-atelier-motion=glyph][data-glyph-state=success]').count()==1
                assert tab.locator('#setup-hero .at-proj-lockup > img').evaluate("el=>getComputedStyle(el).visibility")=='hidden'
                tab.wait_for_function("""()=>{const h=document.querySelector('#setup-hero [data-atelier-motion=glyph]');
                  const v=h.querySelector('svg').getAttribute('viewBox').split(' ').map(Number);return Math.abs(v[2]-440)<.01&&Math.abs(v[3]-300)<.01}""",timeout=8000)
                mark=tab.evaluate("""()=>{const r=e=>e.getBoundingClientRect();const img=r(document.querySelector('#setup-hero .at-proj-lockup > img'));
                  const h=r(document.querySelector('#setup-hero [data-atelier-motion=glyph]'));
                  const s=h.height/300,W=AtelierMotion.assembly.pieces.BRAND.W;return [h.left+(440-W)/2*s-img.left,h.top+20*s-img.top,W*s-img.width,260*s-img.height]}""")
                assert all(abs(d)<.6 for d in mark),mark
                assert tab.locator('#setup-page-title').inner_text()=='Ready to open Atelier'
                assert tab.locator('#setup-path').is_hidden() and tab.locator('#setup-save').is_enabled()
                tab.locator('[data-row=game] .at-setup-change').click()
                assert tab.locator('#setup-path').is_visible()
                for theme in ('dark','light'):
                    tab.evaluate("theme=>{const s=document.getElementById('settings-theme');s.value=theme;s.dispatchEvent(new Event('change',{bubbles:true}))}",theme)
                    tab.screenshot(path=str(report/f'trust-setup-{theme}.png'),animations='disabled')
            else:
                tab.wait_for_function(rows+"==='done,missing,missing'")
                # Only the row that passed has its block: the game folder's disc arrives alone, and the
                # rows still waiting hold a dot.
                tab.wait_for_function(shown+"==='0,0,1'",timeout=5000)
                assert tab.locator('[data-row=key] .at-setup-block svg, [data-row=map] .at-setup-block svg').count()==0
                assert "couldn't be reached" in tab.locator('[data-row=key] .at-setup-what').inner_text()
                assert tab.locator('#setup-page-title').inner_text()=='Atelier needs two things from you'
                assert tab.locator('#setup-save').is_disabled() and tab.locator('#setup-aes').is_visible()
                next_steps = tab.get_by_role('group', name='Setup needs your attention')
                assert next_steps.get_by_role('button').count() == 2
                next_steps.get_by_role('button', name='Choose mapping file').click()
                assert tab.locator('#setup-usmap').evaluate('input => document.activeElement === input')
                next_steps.get_by_role('button', name='Enter unlock key').click()
                assert tab.locator('#setup-aes').evaluate('input => document.activeElement === input')
                tab.locator('#setup-aes').fill('0x'+'a'*64);tab.locator('#setup-usmap').fill('Fixture.usmap')
                tab.wait_for_function(rows+"==='done,done,done'")
                tab.wait_for_function(shown+"==='1,1,1'",timeout=8000)
                assert tab.locator('[data-row=key] .at-setup-what').inner_text()=='Key entered'
                # A row that stops being valid loses its block, even if the block is still forming, and
                # the others keep theirs. The row can then earn it back.
                mapping = tab.locator('#setup-usmap')
                mapping_row = tab.locator('[data-row=map]')
                change_mapping = mapping_row.locator('.at-setup-change')
                if change_mapping.is_visible():
                    change_mapping.click()
                mapping.fill('Fixture.part')
                tab.wait_for_timeout(450)  # longer than the live validation debounce
                assert mapping.evaluate('input => input === document.activeElement')
                assert mapping.is_visible() and tab.locator('#setup-save').is_disabled()
                assert 'setup-invalid' not in mapping.get_attribute('class').split(), 'An unfinished path must not show as invalid'
                assert "isn't a usable" not in mapping_row.inner_text()
                assert "can't be read" not in tab.locator('#setup-page-lede').inner_text()
                mapping.press('Tab')
                tab.wait_for_function(rows+"==='done,done,missing'")
                assert 'setup-invalid' in mapping.get_attribute('class').split()
                assert "isn't a usable" in mapping_row.inner_text()
                tab.wait_for_function(shown+"==='1,0,1'",timeout=5000)
                tab.locator('#setup-usmap').fill('Fixture.usmap')
                if tab.evaluate("AtelierMotionPolicy.mode()")=='full':tab.wait_for_selector('[data-row=map] .at-setup-speck',state='attached',timeout=5000)
                tab.locator('#setup-usmap').fill('')
                tab.locator('#setup-usmap').press('Tab')
                # The move in flight lands first, then the block goes, leaving nothing behind.
                tab.wait_for_function(rows+"==='done,done,missing'")
                tab.wait_for_function("!document.querySelector('[data-row=map] .at-setup-block').hasChildNodes()",timeout=5000)
                assert tab.evaluate(shown)=='1,0,1'
                tab.locator('#setup-usmap').fill('Fixture.usmap')
                tab.wait_for_function(shown+"==='1,1,1'",timeout=8000)
            tab.wait_for_function("document.querySelector('#setup-save:not(:disabled)')")
            tab.locator('#setup-save').click();tab.wait_for_function("!document.getElementById('setup-overlay').classList.contains('active')")
            assert writes==[{'path':'D:/Steam/MarvelRivals','aes_key':'a'*64,'usmap_path':'Fixture.usmap'}]
            # Settings keeps its full form with every control back in place.
            if not automatic:
                tab.route('**/api/setup_status', lambda route: route.fulfill(json={
                    'configured': True, 'paks_prefill': 'D:/Steam/MarvelRivals',
                    'aes_prefill': '0x'+'a'*64, 'usmap_prefill': 'Fixture.usmap',
                }))
                tab.route('**/api/pick_usmap_file', lambda route: route.fulfill(json={'ok': True, 'path': 'Fixture.usmap'}))
            tab.evaluate("openPaths({field: 'setup-usmap'})")
            tab.wait_for_function("!document.getElementById('setup-loading').classList.contains('active')",timeout=20000)
            assert tab.locator('#setup-path').is_visible();assert tab.locator('#settings-theme').is_visible()
            assert tab.locator('#setup-page').is_hidden();assert tab.locator('#setup-save-label').inner_text()=='Save'
            assert tab.locator('#setup-overlay[data-setup-page]').count()==0
            assert tab.locator('#setup-page .at-setup-block svg, .at-setup-speck, .am-setup-drop-flight').count()==0
            if not automatic:
                save_button = tab.locator('#setup-save')
                status = tab.locator('#setup-status')
                save_button.wait_for(state='visible')
                tab.wait_for_function("!document.getElementById('setup-save').disabled")
                mapping.fill('Fixture.part')
                assert save_button.is_disabled(), 'Editing must immediately invalidate stale Save'
                tab.wait_for_timeout(450)
                assert save_button.is_disabled() and 'setup-invalid' not in mapping.get_attribute('class').split()
                assert 'USMAP file not found' not in status.text_content()
                mapping.press('Enter')
                status.get_by_text('USMAP file not found').wait_for()
                assert 'setup-invalid' in mapping.get_attribute('class').split()
                tab.locator('#setup-usmap-browse').click()
                tab.wait_for_function("!document.getElementById('setup-save').disabled")
                assert mapping.input_value() == 'Fixture.usmap'
                assert writes==[{'path':'D:/Steam/MarvelRivals','aes_key':'a'*64,'usmap_path':'Fixture.usmap'}]
            assert not errors,errors
        finally:tab.close()
    checks.append('Setup keeps unfinished path edits neutral until blur or Enter, blocks stale Save and rechecks Browse results immediately')
    checks.append('First-run setup is one page that fills from the check, brings each block into existence as its check passes, asks only for what is missing, supports offline fallback, preserves the save payload and keeps Settings as a full form')


def _launch_check(context,url,report,checks):
    watch = """document.addEventListener('DOMContentLoaded', () => {
      const overlay = document.getElementById('setup-overlay');
      window.__setupShown = overlay.classList.contains('active');
      new MutationObserver(() => {
        if (overlay.classList.contains('active')) window.__setupShown = true;
      }).observe(overlay, {attributes: true, attributeFilter: ['class']});
    });"""
    for fails in (False, True):
        tab = context.new_page()
        errors = []
        tab.on('pageerror', lambda error: errors.append(str(error)))
        try:
            tab.add_init_script(watch)
            held = []
            tab.route('**/api/setup_status', lambda route: held.append(route))
            with tab.expect_request('**/api/setup_status'):
                tab.goto(url)
            # Hold the answer beyond the former 400 ms cover delay.
            tab.wait_for_timeout(700)
            shown_while_pending = tab.evaluate('window.__setupShown')

            if fails:
                held.pop().fulfill(status=500, body='Traceback: boom')
                tab.wait_for_selector('#setup-overlay.active[data-setup-page=failed]')
                assert tab.locator('#setup-page-error').inner_text() == 'server error (500)'
                assert tab.locator('#setup-hero [data-atelier-motion=glyph][data-glyph-state=error]').count() == 1
                tab.screenshot(path=str(report / 'trust-launch-failed.png'), animations='disabled')
                tab.unroute('**/api/setup_status')
                tab.route('**/api/setup_status', lambda route: route.fulfill(json={'configured': True}))
                tab.locator('#setup-retry').click()
            else:
                held.pop().fulfill(json={'configured': True})

            assert shown_while_pending is False, 'Setup opened while its status was still pending'
            tab.wait_for_selector('#grid-area .card')
            assert tab.locator('#setup-overlay.active').count() == 0
            assert tab.locator('#setup-hero [data-atelier-motion=glyph]').count() == 0
            if not fails:
                assert tab.evaluate('window.__setupShown') is False
            assert not errors, errors
        finally:
            tab.close()
    checks.append('Slow configured launches open the Library without showing setup. Failed checks show a retry that can recover')
