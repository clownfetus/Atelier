# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""UI integration for folder art, contextual batch controls and model replacements."""
from io import BytesIO

from PIL import Image
from gltf_fixture import triangle_glb
from viewer_navigation import open_editor_tool


def check_hair_layers(tab, report, checks):
    from urllib.parse import parse_qs, quote, urlsplit
    from gltf_fixture import hair_glb

    target = 'Characters/1000/1000001/Meshes/SK_Example'
    donor = 'Characters/1000/1000002/Meshes/SK_Example'
    cut, fringe = 'MI_Hair_01', 'MI_Hair_02_0'
    def source(name, colour, clip):
        path = 'Characters/1000/1000002/Materials/' + name
        paths = {'BaseColor':'Fixture/Paint', 'OpacityMask':'Fixture/'+clip}
        roles = {'BaseColor':'basecolor', 'OpacityMask':'opacity'}
        if name == cut:
            paths.update({'ShadowColor(UV1)':'Fixture/Shadow', 'AnisotropyBrightness':'Fixture/Gloss'})
            roles.update({'ShadowColor(UV1)':'ao','AnisotropyBrightness':'anisotropy'})
        return dict(game_rel=path,mesh_game_rel=target,slot_name=name,hair_swap=True,textures=paths,
                    texture_roles={roles[key]:asset for key,asset in paths.items()},
                    texture_sources=[dict(slot=key,role=roles[key],preview_role=roles[key],game_rel=asset,
                                          texture_class='Texture2D') for key,asset in paths.items()],
                    colors=[dict(name='BaseTint',rgba=colour)],
                    surface=dict(shader_master='M_Test_Hair' if name==cut else 'M_Common_Translucent_Lobby',
                                 blend_mode='BLEND_Masked' if name==cut else 'BLEND_TranslucentGreyTransmittance',
                                 two_sided=True, mask_clip=.5))
    colours = {cut:source(cut,[1,.01,.01,0],'Solid'),fringe:source(fringe,[.01,.01,1,0],'Lace')}
    proof = dict(ok=True,state='fit-preview',fit_token='colour-fixture',donor=donor,game_rel=target,
                 validation=dict(hair_swap=True,lods=1,preserved_parts=['MI_Hair_02'],
                                 material_previews=[{'slot':slot} for slot in colours],
                                 parts=[dict(id='hair-1',label='Main hair',selected=True),
                                        dict(id='strands',label='Fine strands',selected=True)]),
                 hair_materials=colours)
    received, accepted, discarded = [], [], []
    expected = quote(tab.evaluate('atelierProject()'),safe="~()*!.'-")
    def texture(route):
        query = parse_qs(urlsplit(route.request.url).query)
        name = query['game_rel'][0]
        if not name.startswith('Fixture/'):
            return route.fallback()
        received.append((name,route.request.headers.get('x-atelier-project'),query.get('max_dim'),query.get('original')))
        image = Image.new('RGB',(32,32),'white')
        if name == 'Fixture/Lace':
            image.paste('black',(0,0,16,32))
        raw = BytesIO()
        image.save(raw,'PNG')
        route.fulfill(body=raw.getvalue(),content_type='image/png')
    def show(route):
        assert route.request.post_data_json['parts']==['hair-1','strands']
        route.fulfill(json=proof)
    def capture(slot):
        def receive(route):
            slot.append(route.request.post_data_json)
            route.fulfill(json={'ok':True})
        return receive
    data = hair_glb()
    def model(route):
        route.fulfill(body=data,content_type='model/gltf-binary')
    routes = {
        '**/api/hair_swap/choices':lambda route: route.fulfill(json={'ok':True,'form':'Gameplay',
            'candidates':[{'label':'Test style','game_rel':donor,'parts':['hair-1','strands']}]}),
        '**/api/hair_swap/preview':show, '**/api/mesh_fit_accept':capture(accepted),
        '**/api/mesh_fit_discard':capture(discarded), '**/api/texture_png?*':texture,
        '**/api/mesh_fit_preview/colour-fixture':model, '**/api/model_gltf?*':model,
        '**/api/idle_animations?*':lambda route:route.fulfill(json={'ok':True,'animations':[]}),
    }
    for pattern,handler in routes.items():
        tab.route(pattern,handler)
    size = tab.viewport_size
    tab.set_viewport_size({'width':1024,'height':768})
    tab.evaluate('''() => {
        window.restoreHairFetch = window.atelierFetch;
        window.atelierFetch = async (...args) => {
          if (String(args[0]).includes('Fixture%2FLace')) await new Promise(resolve => window.finishMask=resolve);
          return window.restoreHairFetch(...args);
        };
    }''')
    try:
        tab.evaluate('path => { AtelierMeshEdit.open({game_rel:path},{preserveViewport:true,hairSwap:true}); }', target)
        dialog = tab.locator('#mesh-edit-overlay.active')
        dialog.get_by_role('button',name='Preview hair').click()
        tab.wait_for_function("typeof finishMask==='function'")
        assert 'Main hair + Fine strands' in dialog.locator('.mesh-fit-labels span').last.text_content()
        assert dialog.get_by_role('button',name='Use hair swap').is_disabled()
        assert dialog.locator('.mesh-fit-confirm input').last.is_disabled()
        tab.evaluate('window.finishMask()')
        open_editor_tool(tab, 'checks', 'mesh-edit')
        dialog.get_by_text('Colour shown on 2 of 2 layers.',exact=False).wait_for()
        confirm = dialog.get_by_role('checkbox', name='I checked the fit against the face and shoulders.')
        assert confirm.is_enabled() and not confirm.is_checked()
        preview = dialog.locator('.mesh-fit-canvas canvas').first.screenshot()
        (report/'hair-colours.png').write_bytes(preview)
        with Image.open(BytesIO(preview)) as im:
            w,h = im.size
            assert w>120 and h>60
            right = im.crop((w//2,0,w,h)).convert('RGB')
            pixels = right.getcolors(right.width*right.height)
            for i in (0,2):
                assert sum(n for n,c in pixels if c[i]>90 and c[i]>2*max(c[1],c[2-i])) > w*h*.001, i
            # Part of the face must be visible through the fine strands.
            assert sum(n for n,(r,g,b) in pixels if g>90 and g>1.25*r and g>b)>w*h*.001
        assert sorted(name for name,*_ in received)==['Fixture/Gloss','Fixture/Lace','Fixture/Paint','Fixture/Shadow','Fixture/Solid']
        assert all(header==expected and size_limit==['1024'] and original is None for _,header,size_limit,original in received)
        tab.keyboard.press('Escape')
        assert dialog.is_visible() and not discarded
        with tab.expect_response('**/api/mesh_fit_discard'):
            tab.keyboard.press('Escape')
        dialog.wait_for(state='hidden')
        assert not accepted and discarded==[{'fit_token':'colour-fixture'}]
        assert not dialog.locator('.mesh-fit-canvas canvas').count()
        checks.append('Hair swap waits for strand transparency and shows separate cut and strand tints over the retained face. Escape discards the fit.')
    finally:
        tab.evaluate('''() => {
          window.finishMask?.(); window.atelierFetch = window.restoreHairFetch;
          delete window.restoreHairFetch; delete window.finishMask;
        }''')
        tab.set_viewport_size(size)
        for pattern,handler in routes.items():
            tab.unroute(pattern,handler)


def check_hair_forms(tab, report, checks):
    target = 'Characters/1015/1015502/Meshes/SK_1015_1015502'
    donor = 'Characters/1015/1015800/Meshes/SK_1015_1015800'
    cut = donor.replace('1015800','1015001')
    joined = donor.replace('1015800','1015300')
    previews, accepted = [], []
    reason = 'The donor is missing hair geometry at LOD 2.'

    def choices(route):
        body = route.request.post_data_json
        path = body['game_rel']
        suffix = '_Lobby' if path == target+'_Lobby' else ''
        if path == cut:
            return route.fulfill(json={'ok':True, 'form':'Gameplay', 'target_label':'1015001', 'checked':3, 'candidates':[]})
        if suffix and len(accepted) == 4 and body['preferred'] == donor+suffix:
            return route.fulfill(json={'ok':False, 'error':'This Lobby body already has a model edit.'})
        if suffix and len(accepted) == 5 and body['preferred'] == donor+suffix:
            return route.fulfill(json={'ok':True, 'form':'Lobby', 'target_label':'1015502',
                'checked':2, 'reason':reason, 'candidates':[{'label':'1015001', 'game_rel':cut+suffix}]})
        assert body['match_first'] is bool(body['preferred'])
        if suffix and body['preferred']:
            assert body['preferred'] == previews[-1][1]+suffix
            assert body['parts'] == (previews[-1][2] or ['hair-1','strands'])
            return route.fulfill(json={'ok':True, 'form':'Lobby', 'target_label':'1015502',
                'checked':1, 'more_styles':True, 'candidates':[{'label':'Matching style',
                'game_rel':body['preferred'], 'parts':body['parts'], 'layers':body['parts']}]})
        route.fulfill(json={'ok':True, 'form':'Lobby' if suffix else 'Gameplay', 'target_label':'1015502',
                            'checked':5, 'candidates':[{'label':'1015001','game_rel':cut+suffix, 'parts':['hair-1']},
                                          {'label':'1015800','game_rel':donor+suffix,'parts':body.get('parts'),
                                           'layers':body.get('parts') or ['hair-1','strands']},
                                          {'label':'1015300','game_rel':joined+suffix,'parts':['hair-1']}]})

    def preview(route):
        body = route.request.post_data_json
        previews.append((body['game_rel'], body['donor'], body.get('parts')))
        lobby = body['game_rel'] == target+'_Lobby'
        other = {'game_rel':target,'donor':donor,'form':'Gameplay'} if lobby else {
            'game_rel':target+'_Lobby','donor':body['donor']+'_Lobby','form':'Lobby'}
        cut_only = body['donor'].removesuffix('_Lobby') == joined
        parts = [{'id':'hair-1','label':'Main hair','selected':True}]
        if not cut_only:
            parts.append({'id':'strands','label':'Fine strands','selected':not body.get('parts') or 'strands' in body['parts']})
        route.fulfill(json={'ok':True, 'state':'fit-preview', 'fit_token':'trial-'+str(len(previews)),
                            'donor':body['donor'], 'game_rel':body['game_rel'],
                            'validation':{'hair_swap':True, 'lods':1 if lobby else 4,
                                          'parts':parts, 'cut_only':cut_only},
                            'other_form':None if body['donor'] == cut else other})

    def accept(route):
        accepted.append(route.request.post_data_json['fit_token'])
        route.fulfill(json={'ok':True,'state':'hair-swap','game_rel':previews[-1][0]})

    tab.route('**/api/hair_swap/choices', choices)
    tab.route('**/api/hair_swap/preview', preview)
    tab.route('**/api/mesh_fit_accept', accept)
    tab.route('**/api/mesh_fit_discard', lambda route:route.fulfill(json={'ok':True}))
    original = tab.viewport_size
    tab.set_viewport_size({'width':1024, 'height':768})
    dialog = tab.locator('#mesh-edit-overlay.active')
    confirm = dialog.get_by_role('checkbox', name='I checked the fit against the face and shoulders.')
    use = dialog.get_by_role('button', name='Use hair swap')
    for action in ('cancel', 'save', 'blocked', 'other-donors'):
        tab.evaluate("""path => {
            window.hairChanges = [];
            AtelierMeshEdit.open({game_rel:path},{preserveViewport:true,hairSwap:true,
                onChanged: saved => window.hairChanges.push(saved)});
        }""",target)
        dialog.locator('#mesh-hair-donor').select_option(donor)
        dialog.get_by_role('button',name='Preview hair').click()
        confirm.wait_for()
        follow = dialog.get_by_role('checkbox', name='Preview Lobby after saving Gameplay')
        assert not follow.is_checked(timeout=3000)
        follow.check()
        if action == 'save':
            dialog.get_by_role('checkbox',name='Fine strands').uncheck()
            dialog.get_by_role('button',name='Update preview').click()
            dialog.locator('.mesh-fit-confirm:last-of-type input:enabled').wait_for()
            assert follow.is_checked()
        assert use.is_disabled()
        confirm.check()
        if action == 'cancel':
            assert 'Main hair + Fine strands' in dialog.locator('.mesh-fit-labels span').last.inner_text()
            tab.screenshot(path=str(report/'hair-gameplay-review.png'))
        use.click()
        if action in ('blocked', 'other-donors'):
            text = 'This Lobby body already has a model edit.' if action == 'blocked' else reason
            dialog.get_by_text(text, exact=True).wait_for(timeout=5000)
            assert 'Gameplay' in dialog.locator('#mesh-edit-status').inner_text()
            assert 'saved' in dialog.locator('#mesh-edit-status').inner_text()
            assert previews[-1] == (target,donor,None) and accepted[-1] == ('trial-6' if action == 'blocked' else 'trial-7')
            assert tab.evaluate('window.hairChanges') == [target]
            assert use.is_hidden()
            tab.keyboard.press('Escape')
            dialog.wait_for(state='hidden')
            continue
        tab.wait_for_function("document.querySelector('#mesh-edit-overlay .mesh-edit-path').textContent.includes('Lobby')")
        confirm.wait_for()
        parts = ['hair-1'] if action == 'save' else None
        assert previews[-2:] == [(target,donor,parts),(target+'_Lobby',donor+'_Lobby',parts or ['hair-1','strands'])]
        assert dialog.locator('#mesh-hair-donor option').count()==1
        assert accepted[-1] == 'trial-'+str(len(previews)-1)
        assert not confirm.is_checked() and use.is_disabled()
        assert not dialog.get_by_role('checkbox',name='Preview Gameplay after saving Lobby').count()
        if action == 'cancel':
            main = dialog.get_by_role('checkbox', name='Main hair')
            main.uncheck()
            assert 'matching cut' in dialog.locator('.mesh-hair-parts:visible small').inner_text()
            assert use.is_disabled()
            main.check()
            strands = dialog.get_by_role('checkbox', name='Fine strands')
            strands.uncheck()
            strands.check()
            assert 'Gameplay saved to the mod tray' in dialog.locator('#mesh-edit-status').inner_text()
            tab.keyboard.press('Escape')
            assert dialog.is_visible()
            tab.keyboard.press('Escape')
            dialog.wait_for(state='hidden')
            assert accepted == ['trial-1']
            assert tab.evaluate('window.hairChanges') == [target]
        else:
            confirm.check()
            use.click()
            dialog.wait_for(state='hidden')
            assert accepted == ['trial-1','trial-4','trial-5']
            assert tab.evaluate('window.hairChanges') == [target, target+'_Lobby']
    tab.evaluate('path => AtelierMeshEdit.open({game_rel:path},{preserveViewport:true,hairSwap:true})', target)
    select = dialog.locator('#mesh-hair-donor')
    select.select_option(cut)
    assert 'Main hair only' in select.locator('option:checked').inner_text()
    dialog.get_by_role('button',name='Preview hair').click()
    confirm.wait_for()
    assert previews[-1] == (target,cut,['hair-1'])
    assert not dialog.get_by_role('checkbox', name='Preview Lobby after saving Gameplay').count()
    assert not dialog.get_by_role('checkbox',name='Fine strands').is_checked()
    tab.keyboard.press('Escape')
    assert dialog.is_visible()
    tab.keyboard.press('Escape')
    dialog.wait_for(state='hidden')
    tab.evaluate('path => AtelierMeshEdit.open({game_rel:path},{preserveViewport:true,hairSwap:true})', target)
    select.select_option(joined)
    dialog.get_by_role('button',name='Preview hair').click()
    confirm.wait_for()
    assert not dialog.get_by_role('checkbox',name='Fine strands').count()
    dialog.get_by_role('checkbox',name='Preview Lobby after saving Gameplay').check()
    confirm.check()
    use.click()
    tab.wait_for_function("document.querySelector('#mesh-edit-overlay .mesh-edit-path').textContent.includes('Lobby')")
    confirm.wait_for()
    assert previews[-2:] == [(target,joined,['hair-1']),(target+'_Lobby',joined+'_Lobby',['hair-1'])]
    assert not confirm.is_checked() and use.is_disabled()
    count = len(previews)
    with tab.expect_response('**/api/hair_swap/choices') as full:
        dialog.get_by_role('button', name='Try another style').click()
    assert not full.value.request.post_data_json['match_first']
    select.locator('option').nth(3).wait_for(state='attached')
    assert select.is_enabled() and select.evaluate('el => el===document.activeElement')
    assert len(previews)==count and use.is_hidden()
    tab.keyboard.press('Escape')
    dialog.wait_for(state='hidden')
    checks.append('Lobby checks only the chosen layers first. Trying a different style restores all options without starting a preview.')
    checks.append('A donor with joined facial detail keeps the main cut selection through the separate Lobby review.')
    tab.evaluate('path => AtelierMeshEdit.open({game_rel:path},{preserveViewport:true,hairSwap:true})', cut)
    dialog.get_by_text('No compatible hairstyles found for Gameplay.', exact=True).wait_for()
    assert select.is_hidden() and select.is_disabled() and not select.locator('option').count()
    preview = dialog.locator('#mesh-hair-preview')
    assert preview.is_hidden() and preview.is_disabled()
    assert dialog.locator('#mesh-hair-retry').is_hidden()
    assert 'another costume' in dialog.locator('#mesh-edit-status').inner_text()
    tab.keyboard.press('Escape')
    dialog.wait_for(state='hidden')
    tab.set_viewport_size(original)
    checks.append('The picker labels main cuts, submits their checked parts and clears old options on an empty form.')
    checks.append('Lobby uses the same donor and a separate review. Cancelling or blocking Lobby keeps the Gameplay save.')
    checks.append('When a preferred style fails and alternatives exist, the chooser retains the exact LOD constraint.')


def has_border_of_at_least(locator, px):
    """Whether an element's top border is at least `px` CSS px wide, judged against a reference
    border of exactly `px` drawn on the same page: WebView2 at fractional display scaling snaps
    and scales computed border widths (a 3px border reads 2.4px at 125%), so absolute numbers lie."""
    width, reference = locator.evaluate('''(el,px)=>{const p=document.createElement('div');
        p.style.border=px+'px solid red';document.body.append(p);
        const r=parseFloat(getComputedStyle(p).borderTopWidth);p.remove();
        return [parseFloat(getComputedStyle(el).borderTopWidth),r]}''', px)
    return width >= reference


def run_viewer_followup_checks(page,context,url,report,checks,*,reuse_page=False):
    tab=page if reuse_page else context.new_page()
    art=BytesIO();Image.new('RGBA',(64,64),(210,40,50,128)).save(art,'PNG')
    errors=[];tab.on('pageerror',lambda error:errors.append(str(error)))
    tab.route('**/api/catalogue/hero/**',lambda route:route.fulfill(body=art.getvalue(),content_type='image/png'))
    tab.route('**/api/catalogue/thumbnail/*',lambda route:route.fulfill(body=art.getvalue(),content_type='image/png'))
    tab.route('**/api/browse?*',lambda route:route.fulfill(json=[{'type':'folder','name':'1057001','label':'Default costume',
        'rel_path':'Characters/1057/1057001','thumbnail':'/api/catalogue/thumbnail/1057001'}]))
    tab.route('**/api/curve_params?*',lambda route:route.fulfill(json={'ok':True,'channels':{'R':[{'time':0,'value':1}]},'stops':[]}))
    tab.route('**/api/vfx_params?*',lambda route:route.fulfill(json={'ok':True,'groups':[],'scalars':[],'vectors':[]}))
    added=[];replaced=[];reverted=[];refreshed=[]
    tab.route('**/api/revert_imported',lambda route:(reverted.append(route.request.post_data_json),route.fulfill(json={'ok':True}))[-1])
    tab.route('**/api/stale_mips',lambda route:route.fulfill(json={'ok':True,'count':0,'items':[]}))
    tab.route('**/api/refresh_texture_mips',lambda route:(refreshed.append(route.request.post_data_json),route.fulfill(json={'ok':True,'repaired':[{'game_rel':'Fixture/T_Painted'}],'skipped':[]}))[-1])
    tab.route('**/api/mesh_add',lambda route:(added.append(route.request.post_data_json),route.fulfill(json={'ok':True}))[-1])
    warnings = ["Variable bone weights: vertices with more than 8 influences may deform differently.",
                "Review the imported model size in 3D."]
    def replacement(route):
        replaced.append(route.request.post_data_buffer)
        if len(replaced) == 2:
            return route.fulfill(json={'ok':False,'error':'Could not preview these materials.'})
        materials = ['Face', 'Hair', 'Sleeve']
        revised = len(replaced) == 3
        route.fulfill(json={'ok':True,'state':'fit-preview','fit_token':'fixture-proof-'+str(len(replaced)),
            'validation':{'lods':2,'retained_weight_vertices':20,'transferred_weight_vertices':10,
            'preserved_parts':['Sleeve'], 'warnings':warnings, 'materials':materials,
            'imported_slots':[{'source':'Donor hair','targets':['Hair' if revised else 'Face'],'matched':False}],
            'material_donors':{'Hair':'Characters/Test/Materials/MI_Donor_Hair'} if revised else {}}})
    tab.route('**/api/mesh_replace',replacement)
    tab.route('**/api/material_sources?*',lambda route:route.fulfill(json={
        'ok':True,'materials':['Characters/Test/Materials/MI_Donor_Hair'],
        'labels':{'Characters/Test/Materials/MI_Donor_Hair':'Donor hair'},'more':False}))
    tab.route('**/api/mesh_fit_discard',lambda route:route.fulfill(json={'ok':True}))
    try:
        tab.goto(url);tab.wait_for_function('window.AtelierMeshEdit && window.atelierProject?.()')
        assert tab.locator('html').get_attribute('lang') == 'en-GB'
        reset_requests = []
        tab.route('**/api/reset_data', lambda route: (reset_requests.append(route.request.method), route.abort())[-1])
        tab.locator('#menu-btn').click()
        tab.locator('#ctx-menu button').filter(has_text='Reset data').click()
        assert tab.locator('#reset-ok').evaluate("el => el.classList.contains('danger')")
        assert tab.locator('#reset-cancel').evaluate('el => el === document.activeElement')
        tab.keyboard.press('Tab')
        assert tab.locator('#reset-ok').evaluate('el => el === document.activeElement')
        tab.keyboard.press('Shift+Tab')
        assert tab.locator('#reset-cancel').evaluate('el => el === document.activeElement')
        tab.keyboard.press('Escape')
        tab.locator('#reset-overlay').wait_for(state='hidden', timeout=2500)
        assert tab.locator('#reset-overlay.active').count() == 0
        assert tab.locator('#menu-btn').evaluate('el => el === document.activeElement')
        assert not reset_requests, reset_requests
        checks.append('Reset has a danger action and defaults to Cancel; Escape restores Menu focus without submitting')
        tab.wait_for_selector('.hero-portrait.loaded')
        assert tab.locator('.card-thumb').first.evaluate('el=>getComputedStyle(el).backgroundImage')=='none'
        assert tab.locator('.card-thumb').first.evaluate('el=>getComputedStyle(el).backgroundColor')=='rgba(0, 0, 0, 0)'
        tab.evaluate("pushNav({path:'Characters/1057/1057001'})")
        tab.wait_for_selector('#library-hero.has-art')
        assert tab.locator('.library-hero-art').get_attribute('src')=='/api/catalogue/hero/1057/story'
        checks.append('Character folder portraits stay transparent; hero and costume banners request story art by the exact character code')
        labels=tab.evaluate("_ctxItemsCard({type:'asset',file_type:'mesh',game_rel:'Characters/1057/1057001/Meshes/SK_Test',label:'Mesh',imported:false}).filter(x=>typeof x==='object').map(x=>x.label)")
        assert labels.count('View in 3D')==1 and 'Preview in 3D' not in labels and 'Add to edit list' in labels
        assert tab.locator('#bulk-edit-open').is_hidden()
        tab.evaluate("openCurveEditor({game_rel:'Fixture/C_Test',name:'Curve'})")
        tab.wait_for_selector('#curve-overlay #bulk-edit-open:not([hidden])', state='attached')
        tab.evaluate('closeCurveEditor()');assert tab.locator('#bulk-edit-open').is_hidden()
        tab.evaluate("openVfxEditor({game_rel:'Fixture/NS_Empty',name:'Empty VFX'})")
        tab.wait_for_function("document.getElementById('vfx-body').textContent.includes('no') || !!vfxEditor")
        assert tab.locator('#vfx-save').is_disabled()
        tab.locator('#vfx-close').press('Control+s')
        assert tab.evaluate("!!vfxEditor && !_vfxSaving.has(vfxEditor) && !document.getElementById('vfx-status').textContent")
        assert tab.locator('#bulk-edit-open').is_hidden();tab.evaluate('closeVfxEditor()')
        checks.append('Meshes have one 3D menu action. Empty effects cannot save with Ctrl+S. Bulk controls require a compatible editor.')
        tab.route('**/static/mesh-fit-preview.js', lambda route:route.fulfill(content_type='application/javascript',body='''
            export async function showMeshFit(options) {
              if (options.hairMaterials) {
                const real = await import('/static/mesh-fit-preview.js?hair-test=1');
                return real.showMeshFit(options);
              }
              return {motionAvailable:true};
            }'''))
        tab.evaluate("AtelierMeshEdit.add({game_rel:'Characters/1057/1057001/Meshes/SK_Test',name:'Test model'})")
        tab.wait_for_selector('#mesh-edit-overlay.active')
        assert added==[{'game_rel':'Characters/1057/1057001/Meshes/SK_Test'}]
        assert set(tab.locator('#mesh-edit-overlay input[type=file]').get_attribute('accept').split(','))>=set(('.blend','.fbx','.glb','.psk','.uasset','.uexp','.ubulk'))
        assert tab.locator('.mesh-import-options input[type=checkbox]:checked').count()==3
        tab.screenshot(path=str(report/'model-import-defaults.png'))
        open_editor_tool(tab, 'rig', 'mesh-edit')
        tab.locator('#mesh-import-keep_morphs').uncheck()
        tab.locator('#mesh-edit-overlay input[type=file]').set_input_files({'name':'model.psk','mimeType':'application/octet-stream','buffer':b'PSK fixture - backend validation tested separately'})
        tab.wait_for_function("document.getElementById('mesh-edit-status').textContent.includes('Preview only')")
        assert len(replaced)==1 and b'model.psk' in replaced[0] and b'game_rel' in replaced[0]
        assert b'"keep_morphs":false' in replaced[0] and b'"keep_skeleton":true' in replaced[0] and b'"keep_weights":true' in replaced[0]
        assert tab.locator('#mesh-edit-status .mesh-edit-notes li').all_text_contents()==warnings
        open_editor_tool(tab, 'fit', 'mesh-edit')
        assert 'original parts' in tab.locator('#mesh-settings').inner_text()
        assert tab.locator('#mesh-edit-status').evaluate('el=>getComputedStyle(el).whiteSpace')=='pre-wrap'
        tab.screenshot(path=str(report/'model-replacement-dialog.png'))
        open_editor_tool(tab, 'materials', 'mesh-edit')
        tab.get_by_role('combobox',name='Donor hair').select_option('Hair')
        tab.get_by_role('combobox',name='Find a donor').fill('donor hair')
        tab.get_by_role('button',name='Find materials').click()
        tab.get_by_role('listbox',name='Matching donor materials').get_by_role(
            'option',name='Donor hair Characters/Test/Materials/MI_Donor_Hair', exact=True).click()
        tab.get_by_role('button',name='Use donor').click()
        assert tab.get_by_role('checkbox',name='I checked the replacement in motion.').is_disabled()
        assert tab.get_by_role('button',name='Use replacement').is_disabled()
        tab.get_by_role('button',name='Update preview').click()
        tab.get_by_text('Could not preview these materials.',exact=True).wait_for()
        assert tab.get_by_role('button',name='Use replacement').is_disabled()
        tab.get_by_role('button',name='Update preview').click()
        tab.get_by_text('Donor links checked.',exact=False).wait_for()
        assert b'"material_slot_map":{"Donor hair":"Hair"}' in replaced[2]
        assert b'"material_donors":{"Hair":"Characters/Test/Materials/MI_Donor_Hair"}' in replaced[2]
        tab.get_by_role('checkbox',name='I checked the replacement in motion.').check()
        assert tab.get_by_role('button',name='Use replacement').is_enabled()
        checks.append('Material slot choices use names and a searched donor; a failed refit retains choices and only the refreshed proof can be accepted')
        tab.screenshot(path=str(report/'model-material-slots.png'))
        tab.get_by_role('button',name='Discard fit').click()
        # A real Khronos structural error must be reported before any upload.
        tab.locator('#mesh-edit-overlay input[type=file]').set_input_files({
            'name':'broken.glb','mimeType':'model/gltf-binary','buffer':triangle_glb(invalid_positions=True)})
        tab.wait_for_function("document.getElementById('mesh-edit-status').textContent.includes('GLB structure check failed')")
        assert '/accessors/0' in tab.locator('#mesh-edit-status').inner_text()
        assert tab.locator('#mesh-replace-choose').is_enabled()
        assert len(replaced)==3
        checks.append('Malformed GLB accessor rejected locally before upload; retry stays available')
        # A failed preflight arrives as plain multiline text. Keep every line,
        # keyboard scrolling and the retry/close buttons reachable on a small screen.
        tab.unroute('**/api/mesh_replace')
        error_report='SK_Test: NOT SUPPORTED\n  - cloth: sections carry cloth mapping data\n\n'+'\n'.join(f'LOD{i}: fixture format details' for i in range(12))
        tab.route('**/api/mesh_replace',lambda route:route.fulfill(json={'ok':False,'error':error_report}))
        original_viewport=tab.viewport_size
        tab.set_viewport_size({'width':420,'height':700})
        tab.locator('#mesh-edit-overlay input[type=file]').set_input_files({'name':'unsupported.glb','mimeType':'model/gltf-binary','buffer':triangle_glb()})
        tab.wait_for_function("document.getElementById('mesh-edit-status').textContent.includes('NOT SUPPORTED')")
        status=tab.locator('#mesh-edit-status')
        assert status.text_content()==error_report
        assert status.evaluate('el=>el.scrollHeight>el.clientHeight')
        status.focus();tab.keyboard.press('End')
        tab.wait_for_function("document.getElementById('mesh-edit-status').scrollTop>0")
        button=tab.locator('#mesh-replace-choose').bounding_box()
        assert button and button['y']+button['height']<=700,button
        assert tab.evaluate('document.documentElement.scrollWidth<=innerWidth')
        tab.screenshot(path=str(report/'model-replacement-readable-error.png'))
        tab.set_viewport_size(original_viewport)
        checks.append('Replacement warnings use separate list items; multiline preflight errors wrap and scroll by keyboard without hiding retry or Close')
        tab.get_by_role('button',name='Close',exact=True).last.click()
        check_hair_forms(tab, report, checks)
        check_hair_layers(tab, report, checks)
        imported=[];browse_requests=[]
        textures=[{'type':'asset','file_type':'texture','name':name,'game_rel':'Fixture/'+name,'imported':False} for name in ('T_One','T_Two')]
        tab.unroute('**/api/browse?*')
        tab.route('**/api/browse?*',lambda route:(browse_requests.append(route.request.url),route.fulfill(json=textures))[-1])
        tab.route('**/api/imported',lambda route:route.fulfill(json=imported))
        tab.route('**/api/thumb?*',lambda route:route.fulfill(body=art.getvalue(),content_type='image/png'))
        tab.route('**/api/preview?*',lambda route:route.fulfill(body=art.getvalue(),content_type='image/png'))
        tab.route('**/api/prefetch_thumbs',lambda route:route.fulfill(json={'ok':True,'cached':[row['game_rel'] for row in textures]}))
        def import_texture(route):
            gr=route.request.post_data_json['game_rel']
            imported.append({'game_rel':gr,'name':gr.split('/')[-1],'file_type':'texture','token':gr.split('/')[-1],'selected':True})
            route.fulfill(json={'ok':True})
        tab.route('**/api/import_texture',import_texture)
        tab.evaluate("async()=>{await renderGrid();window.__steadyGrid=document.querySelector('#grid-area .grid');window.__steadyImages=[...__steadyGrid.querySelectorAll('img')];window.__steadyBanner=document.getElementById('library-hero').firstChild;}")
        for index,name in enumerate(('T_One','T_Two')):
            tab.locator(f'.card[data-library-path="Fixture/{name}"]').click()   # one click edits; no confirmation
            tab.wait_for_function('count=>document.querySelectorAll("#grid-area .card.imported").length===count',arg=index+1)
            if index==0:tab.evaluate("window.__steadySidebarRow=document.querySelector('.sb-item');window.__steadySidebarImage=__steadySidebarRow.querySelector('img')")
        assert len(browse_requests)==1,browse_requests
        assert tab.evaluate("document.querySelector('#grid-area .grid')===__steadyGrid && __steadyImages.every((img,i)=>img===__steadyGrid.querySelectorAll('img')[i]) && document.getElementById('library-hero').firstChild===__steadyBanner")
        assert tab.evaluate("document.querySelector('.sb-item')===__steadySidebarRow && __steadySidebarRow.querySelector('img')===__steadySidebarImage")
        tab.screenshot(path=str(report/'texture-import-stable-grid.png'))
        checks.append('Consecutive texture imports preserve grid, thumbnail, banner and existing sidebar nodes without reloading the library')
        for kind in ('texture','mesh','material','curve','vfx','world','text'):
            labels=tab.evaluate("kind=>_ctxItemsCard({type:'asset',file_type:kind,imported:true,token:'kept',game_rel:'Fixture/T_Painted'}).filter(x=>typeof x==='object').map(x=>x.label)",kind)
            assert 'Revert to original' in labels,kind
            labels=tab.evaluate("kind=>_ctxItemsSidebar({file_type:kind,token:'kept',game_rel:'Fixture/T_Painted'}).filter(x=>typeof x==='object').map(x=>x.label)",kind)
            assert 'Revert to original' in labels,kind
        tab.evaluate("() => {window.revertPending=revertImported({file_type:'texture',game_rel:'Fixture/T_Painted',token:'kept'});}")
        tab.locator('#atelier-confirm-ok').click()
        tab.evaluate('revertPending')
        tab.wait_for_function("[...document.querySelectorAll('.toast')].some(el=>el.textContent.includes('Original restored'))")
        assert reverted[0]['game_rel']=='Fixture/T_Painted'
        checks.append('Asset and edit-list menus restore originals for every editable asset type through the preserve-entry endpoint')
        tab.unroute('**/api/stale_mips')
        tab.route('**/api/stale_mips',lambda route:route.fulfill(json={'ok':True,'count':1,'items':[{'game_rel':'Fixture/T_Painted'}]}))
        tab.evaluate('_staleMipChecked.clear();checkStaleMips()')
        tab.wait_for_function("[...document.querySelectorAll('.toast')].some(el=>el.textContent.includes('Painted areas preserved'))")
        assert len(refreshed)==1
        checks.append('Available high-resolution mips trigger automatic tracked repair and explain paint preservation and backups')
        tab.evaluate("buildGrid([_makeCard({type:'asset',file_type:'texture',name:'T_Painted',label:'Painted texture',game_rel:'Fixture/T_Painted',imported:true,token:'kept'})])")
        assert tab.locator('.card.imported .card-editing-badge').inner_text()=='Edited'
        assert has_border_of_at_least(tab.locator('.card.imported'),3)
        tab.screenshot(path=str(report/'editing-card-border.png'))
        checks.append('Edited grid assets have a three-pixel contrasting border and an explicit Edited marker')
        tab.evaluate("""() => {
          window.followupExport={project:atelierProject(),modName:'Completed build',copyToMods:true,modsPath:'D:/Test/mods',included:[],excluded:[],skipped:0};
          AtelierExportReview.open(followupExport,{refresh(){},confirm(){},settings(){}});
          AtelierExportReview.finish(followupExport,{ok:true,installed_dir:'D:/Test/mods',applied:['tex T_Painted'],skipped:[]});
        }""")
        for theme in ('light','dark'):
            tab.locator('#settings-theme').select_option(theme,force=True)
            tab.wait_for_function("theme=>document.documentElement.dataset.theme===theme && getComputedStyle(document.querySelector('.export-review-modal .btn')).color===getComputedStyle(document.querySelector('.export-review-modal h2')).color",arg=theme)
            assert tab.locator('.export-review-modal').get_attribute('data-state')=='success'
            assert has_border_of_at_least(tab.locator('.export-review-modal'),2)
            # Preserve the status edge, but allow a separate readable ink colour
            # for the heading and secondary actions on the tinted surface.
            assert tab.locator('.export-review-modal').evaluate("""el => {
                const probe = document.createElement('span');
                el.append(probe);
                try {
                    probe.style.color = 'var(--studio-success)';
                    const edge = getComputedStyle(probe).color;
                    probe.style.color = 'var(--export-success-ink, var(--studio-success))';
                    const ink = getComputedStyle(probe).color;
                    return getComputedStyle(el).borderTopColor === edge &&
                        getComputedStyle(el.querySelector('h2')).color === ink;
                } finally { probe.remove(); }
            }""")
            tab.screenshot(path=str(report/f'completed-build-green-{theme}.png'))
        tab.keyboard.press('Escape')
        checks.append('Completed builds use a green surface, strong status border, heading and controls in both themes')
        assert not errors,errors
        checks.append('Model import defaults skeleton, weights and morph preservation on; explicit checkbox choices upload with the target and supported model formats')
        from catalogue_identity_checks import run_catalogue_identity_checks
        run_catalogue_identity_checks(context, url, report, checks)
    finally:
        if not reuse_page:tab.close()
