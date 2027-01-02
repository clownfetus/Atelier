# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Assembly interactions in Chromium, using clearly labelled synthetic geometry."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit
from unittest.mock import patch

from playwright.sync_api import expect
from interface_roles_checks import check_focus_ring
from viewer_navigation import open_model_tool, open_edit_menu
import json
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
MESH = 'Characters/1029/1029001/Meshes/SK_AssemblyFixture'
HOOK = r'''
window.__assembly = {
 meshes:()=>meshMeta.map(meta=>meta.game_rel),
 refresh:()=>refreshAssemblyMeshes(new Set(meshMeta.map(meta=>meta.game_rel))),
 orbitAndOpen:()=>{controls.rotateLeft(.12);const before=window.__assembly.state();document.querySelector('#assembly-material-context .assembly-primary').click();return before;},
 // A cold open awaits the studio environment before constructing the camera.
 // Selection predicates should keep polling until the viewport is initialised.
 state:()=>!inited ? {selected:null} : ({camera:camera.position.toArray(),target:controls.target.toArray(),selected:selectedMaterial,raf,
   draft:JSON.stringify(edited), visible:modelRoot.children.map(child=>child.visible),
   form:lobbyShape, handoffPending:!!libraryHandoff?.busy, mesh:matData[selectedMaterial]?.mesh_game_rel, instance:assembly.selectedSurface()?.object?.uuid,
   canvas:[renderer.domElement.width,renderer.domElement.height,renderer.domElement.clientWidth,renderer.domElement.clientHeight],
   surface:assembly.selectedSurface()?.object?.name,project:viewportProject,decodes:window.__assemblyDecodes||0}),
 point:(name)=>{const world=name ? modelRoot.getObjectByName(name).getWorldPosition(new THREE.Vector3()) : new THREE.Vector3(0,1.5,.3);
   const p=world.project(camera),r=renderer.domElement.getBoundingClientRect();
   return {x:r.x+(p.x+1)*r.width/2,y:r.y+(1-p.y)*r.height/2};},
};
window.__assembly.watchDraw = () => {
  if (window.__assembly.restoreDraw) return;
  const render = renderer.render;
  renderer.render = function(...args) {
    const names = [], geometry = {};
    modelRoot.traverseVisible(node => {
      if (node.isMesh && node.layers.test(camera.layers)) {
        names.push(node.name);
        const material = Array.isArray(node.material) ? node.material : [node.material];
        geometry[node.name] = {mesh:node.uuid, geometry:node.geometry.uuid,
          pose:node.matrixWorld.toArray(), groups:node.geometry.groups.map(g=>[g.start,g.count,g.materialIndex]),
          bindings:material.map(m=>[m.uuid,m.map?.uuid,m.normalMap?.uuid,m.visible]),
          uv:Array.from(node.geometry.attributes.uv?.array || [])};
      }
    });
    window.__assembly.drawn = names;
    window.__assembly.geometry = geometry;
    return render.apply(this, args);
  };
  window.__assembly.restoreDraw = () => { renderer.render = render; window.__assembly.restoreDraw = null; };
};
loader.loadAsync = async url=>{
 window.__assemblyDecodes=(window.__assemblyDecodes||0)+1;
 const root=new THREE.Group(),materials=[0,1,2,3].map(i=>{const m=new THREE.MeshStandardMaterial();m.name=['MI_Body','MI_Trim','MI_Same','MI_Unknown'][i];return m;});
 const add=(name,geometry,xyz,material)=>{const mesh=new THREE.Mesh(geometry,materials[material]);mesh.name=name;mesh.position.set(...xyz);root.add(mesh);return mesh;};
 add('Torso fixture',new THREE.BoxGeometry(.75,1.15,.45),[0,1.55,0],0);
 add('Head fixture',new THREE.SphereGeometry(.29,24,16),[0,2.43,0],1);
 for(const side of [-1,1]){
   add('Arm fixture '+side,new THREE.CapsuleGeometry(.13,.7,6,12),[side*.59,1.58,0],0);
   add('Leg fixture '+side,new THREE.CapsuleGeometry(.16,.72,6,12),[side*.23,.48,0],2);
 }
 add('Unverified fixture',new THREE.SphereGeometry(.1,12,8),[.5,2.3,0],3);
 if (url.includes('SK_StandaloneFixture')) return {scene:root,animations:[]};
 const associations=new Map(materials.map((m,i)=>[m,{materials:i}]));
 return {scene:root,animations:[],parser:{associations,json:{materials:materials.map(m=>({name:m.name}))}}};
};
'''


def check_surface_isolation(tab, report, checks, material_saves):
    tab.evaluate('__assembly.watchDraw()')
    writes = len(material_saves)
    dismiss = tab.get_by_role('button', name='Deselect material', exact=True)
    if dismiss.is_visible():
        dismiss.click()
    browse = tab.locator('#assembly-material-browse')
    if browse.get_attribute('aria-expanded') != 'true':
        browse.click()
    # Body, both arm pieces and the torso use one material. Choosing the
    # material itself must not choose a geometry group on the user's behalf.
    body = tab.locator('#viewport-mat-list .vp-mat').filter(has_text='Body').locator('.vp-material-select').first
    body.click()
    expect(tab.get_by_role('button', name='Isolate material preview', exact=True)).to_have_count(0)
    tab.wait_for_function("__assembly.drawn?.includes('Torso fixture') && __assembly.drawn?.includes('Arm fixture 1')")
    geometry = tab.evaluate("__assembly.geometry['Torso fixture']")
    assert len(geometry['uv']) > 0
    if browse.get_attribute('aria-expanded') == 'true':
        browse.click()
    torso = tab.get_by_role('button', name='Body 01', exact=True)
    torso.focus()
    tab.keyboard.press('Enter')
    tab.wait_for_function("__assembly.state().surface === 'Torso fixture'")
    before = tab.evaluate('__assembly.state()')
    expect(tab.get_by_role('button', name='Isolate material preview', exact=True)).to_be_visible()
    if browse.get_attribute('aria-expanded') != 'true':
        browse.click()
    body.click()
    expect(tab.get_by_role('button', name='Isolate material preview', exact=True)).to_have_count(0)
    if browse.get_attribute('aria-expanded') == 'true':
        browse.click()
    torso.press('Enter')
    expect(tab.get_by_role('button', name='Isolate material preview', exact=True)).to_be_visible()
    toggle = tab.get_by_role('button', name='Isolate surface in preview', exact=True)
    expect(toggle).to_be_enabled(timeout=4000)
    toggle.focus()
    tab.keyboard.press('Enter')
    restore = tab.get_by_role('button', name='Restore view', exact=True)
    expect(restore).to_be_focused()
    expect(tab.locator('#assembly-isolation-status')).to_contain_text('Preview only')
    tab.wait_for_function("JSON.stringify(__assembly.drawn) === JSON.stringify(['Torso fixture'])")
    during = tab.evaluate('__assembly.state()')
    assert all(before[key] == during[key] for key in ('camera', 'target', 'draft', 'visible'))
    assert len(material_saves) == writes
    tab.screenshot(path=str(report/'assembly-isolated-surface.png'))
    tab.keyboard.press('Escape')
    expect(restore).to_be_hidden()
    expect(torso).to_be_focused()
    tab.wait_for_function("__assembly.drawn?.includes('Arm fixture 1')")
    assert tab.evaluate("__assembly.geometry['Torso fixture']") == geometry
    assert tab.locator('#viewport-overlay').evaluate("node => node.classList.contains('active')")
    tab.emulate_media(reduced_motion='reduce')
    material_preview = tab.get_by_role('button', name='Isolate material preview', exact=True)
    expect(material_preview).to_be_visible()
    expect(tab.locator('#viewport-overlay .material-ball-panel')).to_have_count(0)
    material_preview.click()
    expect(restore).to_be_focused()
    tab.wait_for_function("JSON.stringify(__assembly.drawn) === JSON.stringify(['Torso fixture'])")
    assert tab.evaluate("__assembly.geometry['Torso fixture']") == geometry, 'Isolation must preserve authored mesh and UVs'
    restore.click()
    tab.wait_for_function("__assembly.drawn?.includes('Arm fixture 1')")
    assert len(material_saves) == writes
    assert tab.evaluate('__assembly.state()').get('camera') == before['camera']
    tab.emulate_media(reduced_motion='no-preference')
    tab.evaluate('__assembly.restoreDraw()')
    checks.append('Exact preview-only surface isolation leaves camera, draft, model visibility and saved data unchanged; keyboard and reduced motion can restore it')


def check_costume_effects(tab, report, checks):
    requests, held = [], []
    path = 'VFX/Particles/Characters/1029/1029001/NS_Cosmetic'
    name = 'NS_Cosmetic'
    source = 'Characters/1029/1029001/1029001_ChildBP'
    system = dict(game_rel=path, name=name, action='block', confidence='verified', outcome='complete',
                  proof=[dict(source=source, source_class='BlueprintGeneratedClass',
                              imports=[dict(index=7, name='Export_0', **{'class':'Object'})])])
    groups = [dict(context='actor', sources=[source], forms=['gameplay', 'lobby'], effects=[system],
                   reason='Actor link only. Cosmetic purpose is unverified.'),
              dict(context='sequence', sources=['Animations/LS_Show'], forms=[],
                   reason='Sequence use is separate.', effects=[dict(system, name='NS_Sequence', game_rel=path+'S')]),
              dict(context='unobserved', sources=[], forms=[], reason='No direct imports observed.',
                   effects=[dict(system, name='NS_Other', game_rel=path+'E', confidence='candidate')])]
    result = dict(ok=True, skin_id='1029001', total=3, eligible=0, groups=groups, generation='b'*64,
                  scope='Direct package imports only.', outcome='complete', issues=[])
    detail = dict(game_rel=path, outcome='partial', eligible=0, sidecar='incompatible', action='block',
                  total_exports=3, reason='Cosmetic RGB is unverified.',
                  unsupported_exports=[dict(export_index=19, reason='Unsupported channel count.')],
                  groups=[dict(channels=4, sample_count=33, time_range=[0, 1], lossy_channels=[3],
                               export_indices=[5, 9], bindings=[
                                   dict(export_index=5, label='Colour', source='binding', reasons=['Mixed clone group.']),
                                   dict(export_index=9, label='Unused', source='owner', reasons=['Unbound input.'])])])

    def costume(route):
        body = route.request.post_data_json
        requests.append(body)
        if len(requests) == 1:
            held.append(route)
        elif len(requests) == 2:
            route.fulfill(json=dict(ok=False, error='Actor reader unavailable.'))
        elif 'inspect' in body:
            route.fulfill(json=dict(result, inspection=detail, outcome='partial'))
        else:
            route.fulfill(json=result)

    tab.route('**/api/assembly/costume_effects', costume)
    panel = tab.locator('#assembly-costume-effects')
    expect(panel.get_by_role('button', name='Check costume effects')).to_be_visible(timeout=4000)
    assert not requests
    panel.get_by_role('button', name='Check costume effects').click()
    tab.wait_for_timeout(150)
    panel.get_by_role('button', name='Cancel check').press('Enter')
    expect(panel).to_contain_text('Check cancelled')
    panel.get_by_role('button', name='Check costume effects').click()
    expect(panel).to_contain_text('Actor reader unavailable')
    held.pop().fulfill(json=result)
    expect(panel).not_to_contain_text('NS_Cosmetic')
    panel.get_by_role('button', name='Check costume effects').press('Enter')
    expect(panel).to_contain_text('Gameplay and Lobby')
    expect(panel).to_contain_text('Sequence use is separate')
    expect(panel).to_contain_text('No direct imports observed')
    expect(panel).to_contain_text(source)
    expect(panel).to_contain_text('NS_Sequence')
    expect(panel.get_by_role('button', name='Inspect curves', exact=False)).to_have_count(1)
    panel.get_by_role('button', name='Inspect curves', exact=False).press('Enter')
    expect(panel).to_contain_text('Mixed clone group')
    expect(panel).to_contain_text('Unbound input')
    expect(panel).to_contain_text('Unsupported channel count')
    expect(panel).to_contain_text('incompatible')
    expect(panel).to_contain_text('Partial')
    assert not tab.locator('#vfx-overlay.active').count()
    assert requests == [dict(skin_id='1029001', background=True)]*3 + [
        dict(skin_id='1029001', background=True, inspect=path)]
    assert panel.evaluate('e=>e.scrollWidth<=e.clientWidth+1')
    tab.locator('#assembly-geometry').screenshot(path=str(report/'assembly-costume-effects.png'))
    checks.append('Costume effects separate actors, sequences and unobserved systems, reject stale checks and explain mixed or unsupported curves without editing')


def run_assembly_checks(context, url, report, checks, *, audit_only=False, isolation_only=False):
    tab = context.new_page()
    tab.set_viewport_size({'width':1600, 'height':1000})
    errors, thumbnails, effects_reads, material_saves = [], [], [], []
    tab.on('pageerror', lambda error: errors.append(str(error)))
    tab.on('console', lambda message: errors.append(message.text) if message.type == 'error' and 'Shader Error' in message.text else None)
    tab.route('**/static/viewport.js', lambda route: route.fulfill(body=(ROOT/'gui/viewport.js').read_text(encoding='utf-8') + HOOK, content_type='text/javascript'))
    tab.route('**/api/skin_meshes?*', lambda route: route.fulfill(json=[{'game_rel': MESH, 'name': 'Synthetic Assembly mannequin', 'kind': 'body'}]))
    tab.route('**/api/browse_material_dirs?*', lambda route: route.fulfill(json={'dirs': []}))
    tab.route('**/api/idle_animations?*', lambda route: route.fulfill(json={'ok': True, 'animations': []}))
    texture = 'Characters/1029/1029001/Textures/T_Shared'
    maps = [dict(slot=slot, game_rel=path, role=role, url='/api/texture_png?game_rel='+path,
                 texture_class='Texture2D', custom=False) for slot, path, role in [
        ('BaseColor', texture, 'basecolor'), ('SpecularTexture', 'Textures/T_Specular', 'specular'),
        ('Normal', 'MyMod/T_PaintedNormal', 'normal'), ('DyeingTexture', 'Textures/T_ColorID', 'dye')]]
    maps[2].update(custom=True, url='/api/material_custom_texture/preview?game_rel=Materials/MI_Body&slot=Normal&v=custom')
    binding = {'path': texture, 'held': [], 'hold': False, 'fail': False}
    def materials(route):
        if binding['hold']:
            binding['held'].append(route)
            return
        if binding['fail']:
            route.fulfill(json={'ok':False, 'error':'Fixture material read failed'})
            return
        result = {}
        for model in route.request.post_data_json['meshes']:
            for slot in model['slots']:
                index = slot['material_index']
                result[slot['key']] = dict(game_rel=('Weapon/Materials/MI_Same' if index == 2 else 'Materials/'+slot['name']),
                    mesh_game_rel=model['game_rel'], slot_name=slot['name'], slot_index=index,
                    mapping_via='name' if index == 3 or model['game_rel'].endswith('_Lobby_Unverified') else 'imports', colors=[{'name':'BaseTint','rgba':[.1,.3,.65,1]}],
                    scalars=[], surface={'parent':'M_Character','blend':'BLEND_Opaque'},
                    textures={'BaseColor':binding['path']}, texture_sources=[dict(maps[0],game_rel=binding['path']), *maps[1:]] if index == 0 else [dict(maps[0],game_rel='Other/Textures/T_Shared')] if index == 2 else [],
                    texture_roles={'basecolor':texture}, tex_ver={texture:'0'})
        route.fulfill(json={'ok':True,'materials':result})
    tab.route('**/api/skin_materials', materials)
    image_actions = []
    def import_texture(route):
        path = route.request.post_data_json['game_rel']
        image_actions.append(('prepare', path))
        route.fulfill(json={'ok':True, 'imported':{'game_rel':path, 'token':'assembly-texture',
                      'name':'T_Shared', 'file_type':'texture', 'selected':True}})
    def open_texture(route):
        path = route.request.post_data_json['game_rel']
        image_actions.append(('open', path))
        route.fulfill(json={'ok':True})
    tab.route('**/api/import_texture', import_texture)
    tab.route('**/api/open_with', open_texture)
    def save_material(route):
        material_saves.append(route.request.post_data_json)
        route.fulfill(json={'ok':True})
    tab.route('**/api/material_save', save_material)
    tab.route('**/api/material_params?*', lambda route: route.fulfill(json={'ok':True,'inspect':True,'colors':[{'name':'BaseTint','rgba':[.1,.3,.65,1]}],'scalars':[],'textures':{'Normal':'Textures/T_Normal'},'texture_classes':{'Normal':'Texture2D'}}))
    tab.route('**/api/texture_recolour?*', lambda route: route.fulfill(json={'ok':True,'recipe':None,'edited':False}))
    tab.route('**/api/texture_recolour/detect', lambda route: route.fulfill(json={'ok':True,'colours':['#2D67A3']}))
    tab.route('**/api/dye_info?*', lambda route: route.fulfill(json={'dyeable':False}))
    tab.route('**/api/mesh_add', lambda route: route.fulfill(json={'ok':True,'game_rel':MESH,'state':'original'}))
    def png(color):
        output = BytesIO(); Image.new('RGBA', (80,80),color).save(output,'PNG'); return output.getvalue()
    diffuse = png((45,103,163,255))
    tab.route('**/api/texture_png?*', lambda route: route.fulfill(body=diffuse,content_type='image/png'))
    tab.route('**/api/assembly_thumbnail?*', lambda route: (thumbnails.append(route.request.url),route.fulfill(body=png((132,115,207,255)) if 'slot=Normal' in route.request.url else diffuse,content_type='image/png')))
    tab.route('**/api/assembly_references', lambda route: (effects_reads.append(route.request.post_data_json),route.fulfill(json={'ok':True,'effects':[],'warnings':[],'scope':'Direct outgoing package references only; reverse VFX references are not indexed.'})))

    def click_surface(name=None):
        point = tab.wait_for_function('''name=>{
          const point = __assembly.point(name);
          return document.elementFromPoint(point.x, point.y)?.id === 'viewport-canvas' && point;
        }''', arg=name).json_value()
        tab.mouse.click(point['x'], point['y'])
        return point

    try:
        tab.goto(url,wait_until='domcontentloaded'); tab.wait_for_function('window.__assembly && window.atelierProject?.()')
        tab.wait_for_selector('#grid-area .card')
        if not audit_only and not isolation_only:
            check_target_discovery(tab, report, checks)
        tab.evaluate("localStorage.setItem('atelier.assembly','0')")
        open_mesh = "mesh=>AtelierViewport.openMesh(mesh,'Assembly verification · synthetic mannequin')"
        if not isolation_only:
            tab.evaluate(open_mesh, 'Meshes/SK_StandaloneFixture')
            open_model_tool(tab, 'parts')
            tab.wait_for_selector('.assembly-section')
            assert tab.locator('#viewport-workspace-label').text_content() == 'Assembly View'
            tab.locator('#viewport-close').click()
        else:
            tab.evaluate("document.querySelectorAll('#project-overlay,#setup-overlay').forEach(n=>n.classList.remove('active'))")
        tab.evaluate(open_mesh, MESH)
        open_model_tool(tab, 'all')
        tab.wait_for_selector('.assembly-section')
        tab.wait_for_function("document.getElementById('viewport-canvas').getAttribute('aria-busy')==='false'")
        if audit_only:
            from scoped_a11y_checks import run_scoped_a11y_audit
            click_surface()
            expect(tab.locator('[data-colour-regions-target]')).to_be_visible()
            card = tab.locator('.assembly-material-card')
            label = ' '.join(card.locator('.assembly-material-description').inner_text().split())
            expect(card).to_have_accessible_name(label + ' Highlight sections using this material')
            for theme in ('dark', 'light'):
                tab.locator('#settings-theme').select_option(theme, force=True)
                run_scoped_a11y_audit(tab, report, checks, 'assembly-inspector', theme)
            assert not errors, errors
            return
        if isolation_only:
            check_surface_isolation(tab, report, checks, material_saves)
            return
        summon = 'Characters/1029/1029001/Weapons/Demon/Meshes/SK_WP_1029001_Demon'
        tab.locator('#viewport-close').click()
        tab.evaluate(open_mesh, summon)
        tab.wait_for_function("document.getElementById('viewport-canvas').getAttribute('aria-busy')==='false'")
        assert tab.evaluate('window.__assembly.meshes()') == [summon], 'A direct summon preview must not include Magik or her sword'
        tab.locator('#viewport-close').click()
        tab.evaluate(open_mesh, MESH)
        tab.wait_for_function("document.getElementById('viewport-canvas').getAttribute('aria-busy')==='false'")
        assert tab.evaluate('window.__assembly.meshes()') == [MESH]
        assert not thumbnails and not effects_reads, 'Opening Assembly must not extract every texture or effect'
        open_model_tool(tab, 'all')
        search = tab.get_by_role('searchbox', name='Find a surface or material')
        search.fill('Torso fixture')
        assert tab.locator('.assembly-section').count() == 1
        search.fill('')
        browse = tab.get_by_role('button', name='Browse materials')
        browse.click()
        tab.locator('#viewport-material-search').fill('Trim')
        assert tab.locator('.vp-material-select:visible').count() == 1
        tab.locator('#viewport-material-search').fill('')
        browse.click()
        checks.append('Standalone and costume meshes open directly in Assembly, with surface search and the grouped material browser')
        # Keyboard section selection can start thumbnail decoding before model clicks.
        tab.evaluate("""() => {
          window.__thumbOpenings=[];
          const animate=Element.prototype.animate;
          Element.prototype.animate=function(...args){
            const result=animate.apply(this,args);
            if(this.matches('.assembly-texture-preview img'))__thumbOpenings.push(result.effect.getKeyframes());
            return result;
          };
        }""")
        tab.evaluate("""() => {
          window.__meshFlights = 0;
          window.__watchMeshFlight = new MutationObserver(records => {
            for (const record of records) for (const node of record.addedNodes) {
              if (node.matches?.('[data-asset-flight][data-piece="mesh"]')) {
                window.__meshFlights++;
                node.getAnimations({subtree:true}).forEach(a => {a.pause(); a.currentTime = 80;});
              }
            }
          });
          __watchMeshFlight.observe(document.body, {subtree:true, childList:true});
        }""")
        head_row = tab.get_by_role('button', name='Trim 02', exact=True)
        torso_row = tab.get_by_role('button', name='Body 01', exact=True)
        head_id, torso_id = head_row.get_attribute('data-section'), torso_row.get_attribute('data-section')
        focused = "id => document.activeElement?.dataset.section === id"
        before = tab.evaluate('__assembly.state()')
        head_row.focus()
        tab.wait_for_function(focused, arg=head_id)
        tab.keyboard.press('Enter')
        flight = tab.locator('[data-asset-flight][data-piece="mesh"]')
        expect(flight).to_be_attached()
        tab.wait_for_function(focused, arg=head_id)
        assert tab.evaluate('__assembly.state().surface') == 'Head fixture'
        assert tab.evaluate('__assembly.state().camera') == before['camera']
        assert flight.get_attribute('aria-hidden') == 'true'
        # Gesture interruption drops the decoration, not the selected mesh or its outline.
        tab.locator('#viewport-canvas').dispatch_event('wheel', {'deltaY': 0})
        expect(flight).to_have_count(0)
        assert tab.evaluate('__assembly.state().surface') == 'Head fixture'
        tab.wait_for_function(focused, arg=head_id)
        tab.emulate_media(reduced_motion='reduce')
        torso_row.focus()
        tab.wait_for_function(focused, arg=torso_id)
        tab.keyboard.press('Enter')
        tab.wait_for_function("id => document.activeElement?.dataset.section === id && document.activeElement.ariaPressed === 'true'", arg=torso_id)
        expect(flight).to_have_count(0)
        assert tab.evaluate('__meshFlights') == 1
        tab.emulate_media(reduced_motion='no-preference')
        tab.evaluate('window.__watchMeshFlight.disconnect()')
        checks.append('A keyboard-selected mesh sends one exact teal piece to the visible section without moving camera or focus; interruption and reduced motion keep selection still')
        check_surface_isolation(tab, report, checks, material_saves)

        tab.evaluate("""() => {
          window.__bindingPulses = [];
          // Pause at insertion, before a slow software-rendered frame can exhaust the whole stitch.
          window.__holdCue = new MutationObserver(records => {
            for (const record of records) for (const node of record.addedNodes) {
              if (node.matches?.('.assembly-worklight')) {
                node.getAnimations({subtree:true}).forEach(animation => {
                  animation.pause(); animation.currentTime = 1;
                });
              }
            }
          });
          __holdCue.observe(document.body, {subtree:true, childList:true});
          document.addEventListener('animationstart', event => {
            const cue = event.target;
            if (event.animationName !== 'assembly-worklight') return;
            const route = cue.querySelector('.assembly-worklight-route');
            const flight = cue.querySelector('.assembly-worklight-flight');
            const flightStyle = flight && getComputedStyle(flight);
            const travel = flight?.getAnimations().find(animation => animation.animationName === 'assembly-worklight-travel');
            const rect = cue.getBoundingClientRect();
            const card = document.querySelector('.assembly-material-card');
            const target = (cue.dataset.destination === 'colour-regions'
              ? document.querySelector('[data-colour-regions-target]')
              : card?.querySelector('.assembly-material-swatch'))?.getBoundingClientRect();
            const end = route?.getPointAtLength(route.getTotalLength());
            const start = route?.getPointAtLength(0);
            window.__bindingPulses.push({destination:cue.dataset.destination, piece:cue.dataset.piece, count:getComputedStyle(cue).animationIterationCount,
              routes:cue.querySelectorAll('.assembly-worklight-route').length, cellSize:cue.querySelector('.assembly-worklight-cells circle').r.baseVal.value,
              material:card?.dataset.asset, travel:travel?.animationName, travelDuration:travel?.effect.getTiming().duration,
              duration:parseFloat(getComputedStyle(cue).animationDuration) * 1000, rounded:route?.getAttribute('d').includes(' A'),
              packet:flight && flight.getAttribute('stroke-dasharray').split(' ').map(Number),
              sharesRoute:flight?.getAttribute('d') === route?.getAttribute('d'),
              width:flightStyle && parseFloat(flightStyle.strokeWidth),
              matchesPiece:flightStyle && flightStyle.stroke === getComputedStyle(cue).color,
              source:start && {x:rect.left + start.x, y:rect.top + start.y},
              targetError:end ? Math.hypot(rect.left + end.x - target.left - 1, rect.top + end.y - target.top - target.height / 2) : null});
          });
        }""")
        click_surface()
        tab.wait_for_function('__bindingPulses.length === 1', timeout=5000)
        pulse = tab.evaluate('__bindingPulses[0]')
        assert (pulse['piece'], pulse['count'], pulse['routes']) == ('material','1',1), pulse
        assert pulse['destination'] == 'colour-regions' and pulse['material'] == 'Materials/MI_Body'
        assert pulse['travel'] == 'assembly-worklight-travel', pulse
        assert tab.locator('[data-colour-regions-target]').evaluate('''target => {
          const wrapper = target.closest('#viewport-material-editor');
          const browser = document.querySelector('#assembly-material-browse');
          const material = document.querySelector('#assembly-material-context');
          return wrapper.compareDocumentPosition(browser) & Node.DOCUMENT_POSITION_FOLLOWING
            && wrapper.compareDocumentPosition(material) & Node.DOCUMENT_POSITION_FOLLOWING;
        }''')
        assert pulse['cellSize'] >= 3 and pulse['targetError'] < 1, pulse
        cells, gaps = pulse['packet'][:-1:2], pulse['packet'][1::2]
        assert pulse['sharesRoute'] and pulse['matchesPiece'] and 2 <= len(cells) <= 7, pulse
        assert pulse['rounded'] and 180 <= pulse['travelDuration'] == pulse['duration'] <= 240, pulse
        assert all(0 < cell < 1 for cell in cells) and pulse['width'] >= 7, pulse
        assert all(gap > pulse['width'] for gap in gaps), pulse
        cue = tab.locator('.assembly-worklight')
        cue.evaluate("el => el.getAnimations({subtree:true}).forEach(a => {a.pause(); a.currentTime=80;})")
        tab.screenshot(path=str(report / 'assembly-contact-trace-peak.png'))
        cue.evaluate("el => el.getAnimations({subtree:true}).forEach(a => a.play())")
        cue.wait_for(state='detached')
        assert len(tab.evaluate('__bindingPulses')) == 1
        checks.append('The actual model click draws one SVG path to the verified Colour Regions heading and settles without replay')
        checks.append('A single 200 ms binding stitch carries discrete cells in the destination colour without joining into a dash')
        tab.wait_for_selector('.assembly-texture-card')
        # Open existing controls if this entry reveals them on demand; the following
        # actual click should route to the now-visible verified diffuse region panel.
        toggle_colours = tab.get_by_role('button', name='Show colour controls')
        if toggle_colours.is_visible():
            toggle_colours.click()
        expect(tab.locator('[data-colour-regions-target]')).to_be_visible()
        arm = click_surface('Arm fixture 1')
        tab.wait_for_function('__bindingPulses.length === 2')
        assert tab.evaluate('__assembly.state().surface') == 'Arm fixture 1'
        region_pulse = tab.evaluate('__bindingPulses.at(-1)')
        assert region_pulse['destination'] == 'colour-regions' and region_pulse['targetError'] < 1, region_pulse
        cue.evaluate("el => el.getAnimations({subtree:true}).forEach(a => {a.pause(); a.currentTime=95;})")
        tab.screenshot(path=str(report / 'assembly-colour-regions-contact-trace.png'))
        source = tab.evaluate('__bindingPulses.at(-1).source')
        assert abs(source['x'] - arm['x']) < 2 and abs(source['y'] - arm['y']) < 2, (source, arm)
        tab.evaluate("""() => {
          const cue = document.querySelector('.assembly-worklight');
          if (cue) cue.getAnimations().forEach(animation => animation.cancel());
        }""")
        tab.locator('.assembly-worklight').wait_for(state='detached')
        assert len(tab.evaluate('__bindingPulses')) == 2
        click_surface()
        tab.wait_for_function('__bindingPulses.length === 3')
        tab.emulate_media(reduced_motion='reduce')
        tab.locator('.assembly-worklight').wait_for(state='detached')
        tab.emulate_media(reduced_motion='no-preference')
        tab.wait_for_function("__assembly.state().surface === 'Torso fixture'")
        assert len(tab.evaluate('__bindingPulses')) == 3 and not tab.locator('.assembly-worklight').count()
        motion = tab.locator('#settings-motion')
        set_motion = '(control, mode)=>{control.value=mode;control.dispatchEvent(new Event("change"));}'
        motion.evaluate(set_motion, 'calm')
        tab.wait_for_function("document.documentElement.dataset.motionMode === 'calm'")
        click_surface()
        tab.wait_for_function('__bindingPulses.length === 4')
        pulse = tab.evaluate('__bindingPulses.at(-1)')
        assert pulse['routes'] == 1 and pulse['packet'] is None and pulse['destination'] == 'colour-regions', pulse
        motion.evaluate(set_motion, 'off')
        tab.locator('.assembly-worklight').wait_for(state='detached')
        label = tab.locator('#assembly-surface-label')
        pin = tab.get_by_role('button', name='Surface label')
        expect(label).to_be_hidden()
        point = click_surface()
        marker = tab.locator('[data-binding-current]')
        expect(marker).to_have_count(1)
        assert marker.evaluate("el => el.hasAttribute('data-colour-regions-target') && !el.getAnimations().length")
        expect(pin).to_be_visible()
        pin.focus()
        tab.keyboard.press('Space')
        expect(pin).to_have_attribute('aria-pressed', 'true')
        expect(label).to_have_text('Torso fixtureMI_BodyBaseColor')
        b = label.bounding_box()
        assert abs(b['x'] - point['x']) < 2 and abs(b['y'] - point['y']) < 2, (b, point)
        assert not label.evaluate('el => el.getAnimations({subtree:true}).length')
        tab.screenshot(path=str(report / 'assembly-surface-label-motion-off.png'))
        tab.keyboard.press('Escape')
        expect(label).to_be_hidden()
        expect(pin).to_be_focused()
        pin.click()
        tab.evaluate('''() => {
          const canvas = document.getElementById('viewport-canvas');
          canvas.focus();
          canvas.dispatchEvent(new KeyboardEvent('keydown', {key:'1',bubbles:true}));
        }''')
        expect(label).to_be_hidden()
        expect(pin).to_be_hidden()
        checks.append('A verified stationary hit offers one optional label, anchored at the picked point; keyboard and motion-off work and a viewpoint change clears it')
        motion.evaluate(set_motion, 'full')
        tab.evaluate('__holdCue.disconnect()')
        assert len(tab.evaluate('__bindingPulses')) == 4 and not tab.locator('.assembly-worklight').count()
        checks.append('Shared material anchors follow the clicked primitive, and cancelling or changing OS motion does not replay the cue')
        checks.append('Calm shows the same one-shot route without travel, and Motion Off removes it immediately')
        assert tab.locator('.assembly-texture-card').count() == 4
        tab.wait_for_function('__thumbOpenings.length>0')
        opening = tab.evaluate('__thumbOpenings[0]')
        assert opening[0]['clipPath'] == 'inset(0px 0px 100%)' and not any('opacity' in frame for frame in opening), opening
        checks.append('Assembly View texture thumbnails open downwards from their top edge once loaded, without a fade')
        assert tab.evaluate('__assembly.state().surface') == 'Torso fixture'
        inspector = tab.locator('#assembly-material-context')
        assert inspector.get_by_role('heading', name='Body', exact=True).is_visible()
        assert tab.get_by_text('Material tint', exact=True).is_visible()
        expect(tab.get_by_role('tab', name='Colour regions')).to_have_attribute('aria-selected', 'true')
        expect(tab.get_by_label('Region 1 target colour')).to_have_value('#2d67a3')
        assert 'Affects 3 visible sections' in inspector.inner_text()
        assert inspector.get_by_role('button', name='Edit material', exact=True).is_visible()
        material_path = inspector.get_by_text('Materials/MI_Body', exact=True)
        assert material_path.is_hidden()
        inspector.get_by_text('Material details', exact=True).click()
        assert material_path.is_visible()
        inspector.get_by_text('Material details', exact=True).click()
        before = tab.evaluate('__assembly.state()')
        tab.keyboard.press('Escape')
        assert tab.locator('#assembly-geometry').is_hidden() and tab.locator('#viewport-materials').is_hidden()
        assert tab.locator('#assembly-textures').is_hidden()
        tab.wait_for_function('width=>__assembly.state().canvas[2]>width',arg=before['canvas'][2])
        open_model_tool(tab, 'all')
        tab.wait_for_selector('.assembly-texture-card')
        after = tab.evaluate('__assembly.state()')
        assert before['surface'] == after['surface'] and before['decodes'] == after['decodes']
        assert all(abs(a-b)<1e-9 for a,b in zip(before['camera'],after['camera']))
        checks.append('Hiding and restoring panels gives the model more room and preserves the selected surface and camera')
        tab.evaluate(r'''() => {
          window.__linkedSlotEcho = [];
          const animate = Element.prototype.animate;
          Element.prototype.animate = function(frames,...args) {
            if (this.matches('.assembly-section') && frames?.some(frame => frame.outline?.includes('var(--acc)'))) {
              __linkedSlotEcho.push({section:this.dataset.section, label:this.textContent});
            }
            return animate.call(this,frames,...args);
          };
        }''')
        tab.locator('.assembly-texture-card').first.click()
        assert not image_actions
        tab.wait_for_function("__bindingPulses.at(-1)?.piece === 'texture'")
        echoed = tab.evaluate('__linkedSlotEcho')
        assert len(echoed) >= 2 and len({row['section'] for row in echoed}) == len(echoed), echoed
        assert all('Body' in row['label'] for row in echoed), echoed
        tab.emulate_media(reduced_motion='reduce')
        tab.evaluate('__linkedSlotEcho=[]')
        tab.locator('.assembly-texture-card').first.click()
        assert not tab.evaluate('__linkedSlotEcho')
        assert tab.locator('.assembly-section.is-related').count() == 3
        tab.emulate_media(reduced_motion='no-preference')
        tab.locator('.assembly-texture-card').first.click()
        assert tab.evaluate("__bindingPulses.at(-1).routes") == 0
        assert tab.locator('.assembly-section.is-related').count() == 3, 'Torso and two arms share the exact material texture'
        assert not tab.locator('.assembly-section.is-related').filter(has_text='Same').count(), 'Same texture filename in another folder is unrelated'
        tab.wait_for_function("[...document.querySelectorAll('.assembly-texture-preview img')].some(img=>img.complete&&img.naturalWidth)")
        checks.append('Assembly raycasting selects the actual surface, exact material and four bound texture slots; same-named assets stay separate')
        assert not effects_reads
        geometry_tab = tab.get_by_role('tab', name='Geometry', exact=True)
        effects_tab = tab.get_by_role('tab', name='Effects', exact=True)
        assert effects_tab.is_visible(), 'Effects must be reachable from the sidebar header'
        geometry_tab.press('ArrowRight')
        assert effects_tab.get_attribute('aria-selected') == 'true'
        assert search.is_hidden()
        assert not effects_reads, 'Switching tabs must not read package references'
        tab.get_by_role('button', name='Inspect references', exact=True).click()
        tab.wait_for_selector('#assembly-effect-content p',state='visible')
        assert len(effects_reads) == 1
        tab.wait_for_function("document.getElementById('assembly-effect-content').textContent.includes('No direct VFX')")
        effects_tab.press('ArrowLeft')
        assert geometry_tab.get_attribute('aria-selected') == 'true'
        assert search.is_visible()
        checks.append('Effects inspect references on demand and explain missing reverse references')
        before = tab.evaluate('__assembly.orbitAndOpen()')
        tab.wait_for_selector('#material-overlay.active')
        assert tab.locator('#mat-title').inner_text() == 'Body'
        assert tab.locator('#mat-sub').inner_text() == 'Materials/MI_Body'
        material_editor = tab.locator('#material-overlay .mat-modal')
        gradients = []
        tab.mouse.move(0, 0)
        for theme in ('light', 'dark'):
            tab.locator('#settings-theme').evaluate(
                '(control, theme)=>{control.value=theme;control.dispatchEvent(new Event("change"));}', theme)
            assert tab.locator('html').get_attribute('data-theme') == theme
            gradient, size = material_editor.evaluate(
                'editor=>{const style=getComputedStyle(editor);return [style.backgroundImage,style.backgroundSize]}')
            assert gradient.startswith('linear-gradient(') and size == '100% 3px', (gradient, size)
            gradients.append(gradient)
            material_editor.screenshot(path=str(report/f'assembly-material-edge-{theme}.png'), animations='disabled')
        assert gradients[0] != gradients[1]
        checks.append('The material editor renders a different three-pixel copper-to-peach edge in light and dark')
        inspect_saved = material_editor.get_by_role('button', name='Inspect saved surface', exact=True)
        expect(inspect_saved).to_be_visible()
        colour = material_editor.locator('.mat-hex').first
        colour.fill('#996655')
        colour.press('Tab')
        expect(inspect_saved).to_be_disabled()
        expect(material_editor.locator('.material-ball-caption')).to_contain_text('Unsaved colour edits')
        expect(colour).to_have_value('#996655')
        open_edit_menu(tab).get_by_role('button', name='Undo', exact=True).click()
        expect(inspect_saved).to_be_enabled()
        inspect_saved.press('Enter')
        tab.wait_for_selector('#viewport-overlay.active')
        tab.wait_for_function("document.getElementById('viewport-canvas').getAttribute('aria-busy')==='false'")
        restore = tab.get_by_role('button', name='Restore view', exact=True)
        expect(restore).to_be_visible()
        expect(tab.locator('#assembly-isolation-status')).to_contain_text('Saved')
        restore.press('Enter')
        after = tab.evaluate('__assembly.state()')
        assert before['selected'] == after['selected'] and before['surface'] == after['surface']
        assert before['decodes'] == after['decodes']
        assert all(abs(a-b)<1e-9 for a,b in zip(before['camera'],after['camera'])), (before,after)
        checks.append('Full material editor round trip clears orbit inertia and preserves the selected mesh, camera and loaded geometry')
        # Custom resources route to their owning material slot in the same editor.
        tab.locator('.assembly-texture-card[data-slot="Normal"]').click()
        expect(tab.locator('#assembly-texture-actions').get_by_role('button', name='Edit material slot', exact=True)).to_have_count(0)
        tab.get_by_role('button', name='Edit texture slot',exact=True).click()
        tab.wait_for_selector('#material-overlay.active'); tab.wait_for_selector('#mattex0')
        expect(tab.locator('#material-overlay [data-tool="textures"]')).to_have_attribute('aria-expanded', 'true')
        expect(tab.locator('#mattex0 button:enabled').first).to_be_focused()
        maps[2]['game_rel'] = 'MyMod/T_UpdatedNormal'
        tab.locator('#mat-close').click(); tab.wait_for_selector('#viewport-overlay.active')
        tab.wait_for_function("document.getElementById('viewport-canvas').getAttribute('aria-busy')==='false'")
        selected_normal = tab.locator('.assembly-texture-card[data-slot="Normal"][aria-pressed="true"]')
        expect(selected_normal).to_have_attribute('data-asset', maps[2]['game_rel'])
        count = tab.evaluate('__bindingPulses.length')
        click_surface('Unverified fixture')
        tab.wait_for_function("document.getElementById('assembly-material-context').textContent.includes('Reference unverified')")
        assert tab.evaluate('__bindingPulses.length') == count
        assert 'Reference unverified' in tab.locator('#assembly-material-context').inner_text()
        assert tab.locator('#assembly-stage-selection [data-piece]').count() == 1
        assert not tab.locator('#assembly-material-context h3[data-piece], #assembly-textures h3[data-piece]').count()
        assert not tab.locator('.assembly-worklight').count()
        assert not tab.locator('.assembly-texture-card').count()
        assert tab.locator('#viewport-material-editor').is_hidden()
        assert 'Materials/MI_Unknown' in tab.locator('#assembly-material-context').inner_text()
        tab.get_by_role('button', name='Show colour controls').click()
        assert not tab.locator('#viewport-material-editor .vp-recolour').count()
        hex_colour = tab.locator('#viewport-material-editor .vp-quick-colour .vp-hex').first
        hex_colour.fill('#2E69A4')
        hex_colour.press('Tab')
        tab.locator('#viewport-mat-save').click()
        tab.wait_for_function("document.getElementById('viewport-mat-save').disabled")
        assert [save['game_rel'] for save in material_saves] == ['Materials/MI_Unknown']
        assert not tab.locator('.assembly-texture-card').count()
        checks.append('Unverified references show the save target before exposing colour controls. Connected texture slots still require verified references')
        tab.locator('.assembly-section').filter(has_text='Body').first.click()
        tab.wait_for_selector('.assembly-texture-card')
        uv_opener = tab.get_by_role('button', name='Inspect UVs', exact=True)
        uv_before = tab.evaluate('__assembly.state()')
        held_uv = []
        uv_module = '**/static/viewport-uv.js'
        tab.route(uv_module, lambda route: held_uv.append(route))
        try:
            with tab.expect_request(uv_module):
                uv_opener.press('Enter')
            expect(tab.locator('.vp-uv-module-status')).to_have_text('Loading UV X-Ray…')
            tab.locator('#viewport-uv-toggle').press('Escape')
            expect(uv_opener).to_be_focused()
            assert tab.locator('#viewport-uv-panel').is_hidden()
            held_uv.pop().continue_()
        finally:
            for route in held_uv:
                route.abort()
            tab.unroute(uv_module)
        uv_opener.press('Enter')
        tab.wait_for_selector('#viewport-uv-content:not([hidden])')
        assert 'Torso fixture' in tab.locator('#viewport-uv-mesh').inner_text()
        assert tab.locator('#viewport-uv-toggle').evaluate('el => el === document.activeElement')
        tab.locator('#viewport-uv-scroll').press('Escape')
        assert tab.locator('#viewport-uv-panel').is_hidden()
        assert uv_opener.evaluate('el => el === document.activeElement')
        before = tab.evaluate('__assembly.state()')
        assert before['selected'] == uv_before['selected'] and before['camera'] == uv_before['camera']
        checks.append('Escape dismisses UV X-Ray in place and returns focus to Inspect UVs without changing the selected section or camera')
        model_actions = tab.locator('.assembly-model-actions')
        assert tab.get_by_role('button', name='Replace model', exact=True).is_hidden()
        model_actions.get_by_text('Model actions', exact=True).click()
        assert model_actions.get_by_role('button', name='Edit in Blender', exact=True).is_visible()
        tab.get_by_role('button',name='Replace model',exact=True).click()
        tab.wait_for_selector('#mesh-edit-overlay.active')
        tab.locator('#mesh-edit-overlay').get_by_role('button',name='Close',exact=True).click()
        tab.wait_for_selector('#viewport-overlay.active')
        after = tab.evaluate('__assembly.state()')
        assert before['camera'] == after['camera'] and before['decodes'] == after['decodes']
        tab.evaluate('__assembly.refresh()')
        tab.wait_for_function("document.getElementById('viewport-canvas').getAttribute('aria-busy')==='false'")
        after = tab.evaluate('__assembly.state()')
        assert before['selected'] == after['selected'] and after['decodes'] == before['decodes']+1
        assert all(abs(a-b)<1e-9 for a,b in zip(before['camera'],after['camera']))
        checks.append('UV inspection uses the selected primitive; replacement handoff retains the scene and changed geometry refreshes without moving the camera')
        tab.locator('#assembly-geometry-collapse').click()
        tab.set_viewport_size({'width':800,'height':768})
        tab.wait_for_function("document.getElementById('viewport-canvas').clientWidth > 300")
        reopen = tab.get_by_role('button', name='Geometry & Effects', exact=True)
        assert tab.locator('#assembly-geometry').is_hidden()
        reopen.click()
        effects_tab.click()
        assert tab.get_by_role('tabpanel', name='Effects', exact=True).is_visible()
        geometry_tab.click()
        tab.locator('#assembly-geometry-collapse').click()
        assert reopen.get_attribute('aria-expanded') == 'false'
        assert reopen.evaluate('el=>el===document.activeElement')
        tab.set_viewport_size({'width':1600,'height':1000})
        reopen.click()
        tab.locator('#assembly-textures-collapse').click(); assert tab.locator('#assembly-texture-cards').is_hidden()
        tab.locator('#assembly-textures-collapse').click()
        handle = tab.get_by_role('separator',name='Resize material panel'); handle.focus(); handle.press('ArrowLeft')
        assert int(handle.get_attribute('aria-valuenow')) > 292
        check_focus_ring(handle)
        checks.append('Geometry and Effects open over the model at narrow widths, and panels resize from the keyboard at desktop widths')
        texture_card = tab.locator('.assembly-texture-card[data-slot="BaseColor"]')
        texture_card.click(button='right')
        with tab.expect_response('**/api/open_with'):
            tab.get_by_role('button',name='Open in default image app').click()
            tab.locator('#atelier-confirm-ok').click()
        assert image_actions == [('prepare',texture), ('open',texture)]
        tab.wait_for_function("document.querySelector('.assembly-texture-card[data-slot=BaseColor]').textContent.includes('In project')")
        checks.append('Assembly texture clicks select a slot. The context menu prepares the project image before opening it')
        tab.emulate_media(reduced_motion='reduce'); tab.locator('.assembly-section').first.click()
        assert not tab.locator('.assembly-worklight').count()
        for theme in ('dark','light'):
            tab.evaluate('(theme)=>{localStorage.setItem("atelier.theme",theme);location.reload()}',theme)
            tab.wait_for_function('window.__assembly && window.atelierProject?.()')
            tab.evaluate("AtelierViewport.open('1029001','Assembly verification · synthetic mannequin')")
            open_model_tool(tab, 'all')
            tab.wait_for_selector('.assembly-section')
            tab.wait_for_function("document.getElementById('viewport-canvas').getAttribute('aria-busy')==='false'")
            assert tab.locator('#viewport-workspace-label').text_content() == 'Assembly View'
            tab.locator('.assembly-section').first.click(); tab.wait_for_selector('.assembly-texture-card')
            tab.screenshot(path=str(report/f'assembly-{theme}-1600.png'))
        assert_brand_presentation(tab)
        check_texture_shelf(tab, report, checks)
        checks.append('Assembly uses the approved mesh band, typography and contrast across all seven presets in light and dark')
        tab.set_viewport_size({'width':1024,'height':768})
        tab.mouse.move(0, 0)
        tab.screenshot(path=str(report/'assembly-light-1024.png'))
        markers = tab.evaluate('''() => {
          const signature = element => {
            const {content, backgroundColor, clipPath, borderRadius} = getComputedStyle(element, '::before');
            return content === 'none' ? null : [backgroundColor, clipPath, borderRadius];
          };
          return ['.assembly-section[aria-pressed="true"] small', '#assembly-material-context h3', '#assembly-textures h3']
            .map((selector, index) => {
              const piece = ['mesh', 'material', 'texture'][index];
              return [signature(document.querySelector(selector)),
                signature(document.querySelector('#assembly-stage-selection [data-piece="' + piece + '"]'))];
            });
        }''')
        assert all(panel and panel == trail for panel, trail in markers), markers
        assert len({tuple(panel[1:]) for panel, _ in markers}) == 3, markers
        assert not tab.locator('.assembly-worklight').count()
        checks.append('In a 1024×768 reduced-motion window, the chosen row, inspector and texture shelf match the trail by shape and colour')
        assert tab.locator('#viewport-box').evaluate('el=>el.scrollWidth<=el.clientWidth+2')
        assert tab.locator('#viewport-body').evaluate('el=>el.scrollWidth<=el.clientWidth+2')
        assert tab.locator('.assembly-geometry-actions > button, .assembly-model-actions > summary').evaluate_all('controls=>controls.every(control=>{const r=control.getBoundingClientRect(),panel=control.closest(".assembly-sidebar-content").getBoundingClientRect();return r.top>=panel.top&&r.bottom<=panel.bottom;})'), 'Compact geometry actions must remain visible'
        assert tab.locator('#assembly-geometry').evaluate('el=>el.getBoundingClientRect().width<190'), 'Compact panel widths must override theme defaults'
        open_model_tool(tab, 'settings')
        tab.locator('#viewport-showcase').click()
        assert tab.locator('#viewport-stage').evaluate('el=>el.classList.contains("vp-showcase")')
        assert tab.locator('#viewport-uv-toggle').is_disabled()
        tab.locator('#viewport-showcase').click()
        open_model_tool(tab, 'all')
        assert tab.locator('#viewport-uv-toggle').is_enabled() and tab.locator('.assembly-section').first.is_visible()
        checks.append('Assembly supports light/dark and reduced motion, fits 1024px, and keeps the editing layout when toggling Showcase')

        tab.emulate_media(reduced_motion='no-preference')
        motion = tab.locator('#settings-motion')
        previous_motion = motion.input_value()
        motion.select_option('off', force=True)
        tab.locator('.assembly-section').filter(has_text='Trim').click()
        tab.wait_for_function("document.querySelector('#assembly-texture-cards').textContent.includes('No texture slots')")
        assert tab.locator('#assembly-material-context h3[data-piece="material"]').is_visible()
        assert not tab.locator('#assembly-textures h3[data-piece]').count()
        assert not tab.locator('.assembly-worklight').count()
        motion.select_option(previous_motion, force=True)
        checks.append('Motion Off keeps the verified material marker and omits the texture marker when there are no slots')

        tab.evaluate("""() => {
          window.__compactWorklight = [];
          document.addEventListener('animationstart', event => {
            if (event.animationName !== 'assembly-worklight') return;
            const cue = event.target;
            window.__compactWorklight.push({theme:document.documentElement.dataset.theme,
              flight:cue.querySelectorAll('.assembly-worklight-flight').length,
              route:cue.querySelectorAll('.assembly-worklight-route').length,
              clipped:getComputedStyle(cue.querySelector('.assembly-worklight-cells')).clipPath.startsWith('inset(')});
          });
        }""")
        for theme in ('dark', 'light'):
            tab.locator('#settings-theme').evaluate(set_motion, theme)
            click_surface()
            tab.wait_for_function("theme=>__compactWorklight.some(cue=>cue.theme===theme)", arg=theme)
            pulse = tab.evaluate('__compactWorklight.at(-1)')
            assert pulse == {'theme':theme, 'flight':1, 'route':1, 'clipped':True}, pulse
            tab.locator('.assembly-worklight').wait_for(state='detached')
        checks.append('At 1024×768 the travelling cells and clipped swatch handoff work in light and dark')

        tab.set_viewport_size({'width':700,'height':1000})
        box = tab.locator('#viewport-box')
        expect(box).to_have_attribute('data-studio-pane', 'material')
        tab.keyboard.press('Escape')
        expect(tab.locator('#viewport-canvas')).to_be_visible()
        tab.wait_for_function('''() => {
          const [width, height, clientWidth, clientHeight] = __assembly.state().canvas;
          const rail = document.getElementById('viewport-tools');
          return clientWidth + rail.clientWidth > 680 && Math.abs(width - clientWidth * devicePixelRatio) < 2
            && Math.abs(height - clientHeight * devicePixelRatio) < 2;
        }''')
        click_surface()
        expect(box).to_have_attribute('data-studio-pane', 'material')
        expect(tab.locator('#viewport-material-editor')).to_be_visible()
        expect(tab.locator('#assembly-textures')).to_be_hidden()
        assert tab.evaluate('__compactWorklight.length') == 2
        tab.set_viewport_size({'width':1024,'height':768})
        open_model_tool(tab, 'all')
        checks.append('At 700px one panel opens for the surface, with no animated route to a hidden texture shelf')

        effects = [{'name':f'NS_AssemblyFixture_LongEffectName_{i:02d}',
                    'game_rel':f'VFX/NS_AssemblyFixture_{i:02d}', 'sources':[MESH]} for i in range(1, 31)]
        tab.route('**/api/assembly_references', lambda route: route.fulfill(json={'ok':True,'effects':effects,
            'warnings':[],'scope':'Direct package references.'}))
        tab.route('**/api/vfx_params?*', lambda route: route.fulfill(json={'ok':True,'kind':'mpc'}))
        tab.set_viewport_size({'width':1024,'height':510})
        before = tab.evaluate('__assembly.state()')
        effects_tab.click()
        effect_panel = tab.get_by_role('tabpanel', name='Effects', exact=True)
        check_costume_effects(tab, report, checks)
        effect_panel.get_by_role('button', name='Inspect references', exact=True).click()
        last_effect = effect_panel.get_by_role('button', name=effects[-1]['name'], exact=True)
        last_effect.wait_for()
        assert effect_panel.evaluate('el=>el.scrollHeight>el.clientHeight && el.scrollWidth<=el.clientWidth')
        last_effect.focus()
        tab.keyboard.press('Shift+Tab')
        expect(last_effect).not_to_be_focused()
        tab.keyboard.press('Tab')
        expect(last_effect).to_be_focused()
        assert last_effect.evaluate("el => el.matches(':focus-visible')")
        assert last_effect.evaluate('''el=>{
          const button=el.getBoundingClientRect(),panel=el.closest('[role="tabpanel"]').getBoundingClientRect();
          return button.top>=panel.top && button.bottom<=panel.bottom && panel.bottom<=innerHeight;
        }'''), 'Keyboard focus must bring even the last effect fully into view'
        tab.locator('#assembly-geometry').screenshot(path=str(report/'assembly-effects-short.png'))
        last_effect.press('Enter')
        tab.wait_for_selector('#vfx-overlay.active')
        assert tab.locator('#vfx-sub').inner_text() == effects[-1]['game_rel']
        tab.locator('#vfx-close').click()
        tab.wait_for_selector('#viewport-overlay.active')
        assert effects_tab.get_attribute('aria-selected') == 'true'
        geometry_tab.click()
        assert tab.evaluate('__assembly.state().surface') == before['surface']
        checks.append('A long Effects list wraps, scrolls and opens its last VFX from the keyboard in a 1024×510 window')
        run_library_roundtrip_checks(tab, report, checks, texture, binding, materials, png)
        assert not errors,errors
    except Exception:
        (report/'assembly-failure.json').write_text(json.dumps({'state':tab.evaluate('__assembly.state()'),'errors':errors,
            'focus':tab.evaluate('document.activeElement?.outerHTML?.slice(0,300)')},indent=2))
        tab.screenshot(path=str(report/'assembly-failure.png')); raise
    finally:
        tab.close()


def check_target_discovery(tab, report, checks):
    """An outstanding discovery must not remove a focused target or shift the footer."""
    pending = []
    body = {'name': 'SK_AssemblyFixture', 'game_rel': MESH}
    extra = [{'name': f'SK_AssemblyFixture_{i}_Companion',
              'game_rel': f'Characters/1029/1029001/Weapons/Fixture_{i}'} for i in range(3)]
    pattern = '**/api/skin_meshes?*'
    def defer(route):
        pending.append(route)

    # A visible Library card can still be under the launch overlay. Capture
    # the actual target and footer while discovery is pending and after it resolves.
    tab.locator('#atelier-boot-stage').wait_for(state='detached')
    tab.route(pattern, defer)
    try:
        for width, height in [(900, 600), (1024, 768), (1600, 1000)]:
            tab.set_viewport_size({'width':width, 'height':height})
            tab.locator('#project-chip').focus()
            with tab.expect_request(pattern):
                tab.evaluate('item=>AtelierMeshEdit.open(item)', body)
            target = tab.locator('.mesh-edit-target[aria-pressed=true]')
            target.focus()
            choose = tab.locator('#mesh-replace-choose')
            tab.screenshot(path=str(report / f'assembly-replace-pending-{width}.png'), animations='disabled')
            before = choose.bounding_box()
            pending.pop().fulfill(json=[body, *extra, extra[0]])
            expect(tab.locator('#mesh-edit-weapons button')).to_have_count(3)
            after = choose.bounding_box()
            assert abs(after['y'] - before['y']) <= 1, (width, before, after)
            expect(target).to_be_focused()
            tab.keyboard.press('Tab')
            check_focus_ring(tab.locator('#mesh-edit-weapons button').first)
            tab.keyboard.press('Shift+Tab')
            check_focus_ring(target)
            expect(choose).to_be_in_viewport(ratio=1)
            tab.screenshot(path=str(report / f'assembly-replace-ready-{width}.png'), animations='disabled')
            # Move off the asset path tooltip before testing the dialog's Escape handler.
            choose.press('Escape')
            expect(tab.locator('#mesh-edit-overlay')).to_be_hidden()
            expect(tab.locator('#project-chip')).to_be_focused()
    finally:
        tab.unroute(pattern, defer)
    checks.append('Replace model keeps the focused target and footer in place during delayed discovery at three sizes')


def check_texture_shelf(tab, report, checks):
    """Selection changes content, not the camera's working area."""
    canvas = tab.locator('#viewport-canvas')
    expect(tab.locator('#assembly-textures-collapse svg')).to_be_visible()
    for width, height in [(900, 600), (1024, 768), (1600, 1000)]:
        tab.set_viewport_size({'width':width, 'height':height})
        reopen = tab.get_by_role('button', name='Geometry & Effects', exact=True)
        if width == 900:
            expect(tab.locator('#assembly-geometry')).to_be_hidden()
            shelf = tab.locator('#assembly-textures-collapse')
            # CSS can hide Geometry before the short-height listener runs.
            expect(shelf).to_have_attribute('aria-expanded', 'false')
            shelf.click()
            expect(shelf).to_have_attribute('aria-expanded', 'true')
            reopen.click()
        tab.locator('.assembly-section').filter(has_text='Trim').click()
        expect(tab.locator('#assembly-texture-cards')).to_contain_text('No texture slots')
        sizes = [canvas.bounding_box()['height']]
        if width == 900:
            expect(tab.locator('#assembly-geometry')).to_be_hidden()
            reopen.click()
        tab.locator('.assembly-section').first.click()
        expect(tab.locator('.assembly-texture-card')).to_have_count(4)
        sizes.append(canvas.bounding_box()['height'])
        for slot in ('BaseColor', 'Normal'):
            card = tab.locator(f'.assembly-texture-card[data-slot="{slot}"]')
            card.press('Enter')
            expect(card).to_have_attribute('aria-pressed','true')
            expect(card).to_be_focused()
            sizes.append(canvas.bounding_box()['height'])
            tab.screenshot(path=str(report / f'assembly-{slot}-{width}.png'), animations='disabled')
            assert tab.locator('#assembly-texture-actions').evaluate(
                'el=>el.scrollWidth<=el.clientWidth+1 && el.scrollHeight<=el.clientHeight+1')
        assert max(sizes)-min(sizes) <= 1 and min(sizes) >= 200, (width, sizes)
    tab.locator('.assembly-section').first.click()
    checks.append('Empty, linked and custom texture selections preserve the Assembly canvas from 900 to 1600px')


def assert_brand_presentation(tab):
    for preset in ('darcula','repak','contrast','blueprint','comic','atmospheric','studio'):
        for mode in ('dark','light'):
            tab.evaluate('''([preset,mode])=>{
              const select=document.getElementById('settings-theme');
              select.value=mode;select.dispatchEvent(new Event('change'));
              document.querySelector('[data-theme-preset="'+preset+'"]').click();
            }''', [preset,mode])
            tab.wait_for_function('([preset,mode])=>document.documentElement.dataset.palette===preset&&document.documentElement.dataset.theme===mode', arg=[preset,mode])
            styles = tab.evaluate('''() => {
              const css = (selector,pseudo) => getComputedStyle(document.querySelector(selector),pseudo);
              const sample = document.createElement('canvas').getContext('2d',{willReadFrequently:true});
              const rgb = value => { sample.fillStyle=value;sample.fillRect(0,0,1,1);
                return 'rgb('+[...sample.getImageData(0,0,1,1).data].slice(0,3).join(',')+')'; };
              const contrast = (a,b) => AtelierColourFit.contrast(rgb(a),rgb(b));
              const head=css('#viewport-head').backgroundColor, title=css('#viewport-title');
              const control=css('#viewport-tools [data-studio-open="parts"]'), box=css('#viewport-box');
              // Compare is an active accent; a disabled Save is intentionally neutral.
              const ink=document.createElement('span'); ink.style.color='var(--acc)';
              document.getElementById('viewport-box').append(ink);
              const accent=getComputedStyle(ink).color; ink.remove();
              const path=css('.assembly-path'), divider=css('#viewport-wipe-line','::after');
              return { edge:box.borderTopWidth, teal:box.borderTopColor==='rgb(69, 171, 145)',
                header:contrast(title.color,head), label:contrast(css('.vp-workspace-label').color,head),
                control:contrast(control.color,css('#viewport-tools').backgroundColor), size:control.fontSize, height:control.minHeight,
                title:title.fontSize, path:path.fontFamily, divider:divider.backgroundColor===accent,
                previewRadius:css('.assembly-texture-preview').borderTopLeftRadius,
                swatchRadius:css('.assembly-material-swatch').borderTopLeftRadius,
                handle:contrast(divider.backgroundColor,divider.borderTopColor),
                complete:contrast(css('#viewport-status').color,css('#viewport-foot').backgroundColor) };
            }''')
            assert styles['edge'] == '3px' and styles['teal'], (preset,mode,styles)
            assert styles['header'] >= 5 and styles['label'] >= 5, (preset,mode,styles)
            assert styles['control'] >= 4.5 and styles['complete'] >= 4.5, (preset,mode,styles)
            assert styles['size'] == '12px' and styles['title'] == '20px', styles
            assert float(styles['height'].removesuffix('px')) >= 52, styles
            assert (styles['previewRadius'],styles['swatchRadius']) == ('8px','4px'), styles
            assert 'Fragment Mono' in styles['path'] and styles['divider'] and styles['handle'] >= 3, styles


def run_library_roundtrip_checks(tab, report, checks, texture, binding, reply_materials, png):
    from atelier import config, legacy_pak, project_meta
    from atelier.handlers.wwise_pak import PakReader, write_loose_pak
    from atelier.web import routes

    project = tab.evaluate('atelierProject()')
    # The fixture writes baseline PNGs out of band. Keep those writes from
    # racing the browser's in-app replacement and material revalidation.
    tab.evaluate('_eventSource?.close()')
    project_root = config.project_dir(project)
    other = 'Other/Textures/T_Shared'
    material = 'Materials/MI_Body'
    base = texture.rsplit('/', 1)[0]
    game_prefix = 'Marvel/Content/Marvel/'
    before_pixels = png((45, 103, 163, 255))
    authored_pixels = png((178, 74, 109, 201))
    texture_path = Path(config.project_base(texture, project_root) + '.png')
    for asset in (texture, other):
        path = Path(config.project_base(asset, project_root) + '.png')
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(before_pixels)
    project_meta.set_deselected(project_root, [texture, other])
    exports, requests = [], []

    def browse(route):
        path = parse_qs(urlsplit(route.request.url).query).get('path', [''])[0]
        assets = {base: (texture, 'texture'), 'Other/Textures': (other, 'texture'),
                  'Materials': (material, 'material')}
        if path not in assets:
            return route.fallback()
        asset, file_type = assets[path]
        route.fulfill(json=[{'name': asset.split('/')[-1], 'game_rel': asset, 'rel_path': asset,
                             'type': 'asset', 'file_type': file_type, 'imported': file_type == 'texture',
                             'token': routes.token(asset), 'asset_path': '../../../' + game_prefix + asset + '.uasset'}])

    def find(route):
        query = parse_qs(urlsplit(route.request.url).query)['q'][0]
        assets = [{'game_rel': path, 'name': 'T_Shared', 'parent': path.rsplit('/', 1)[0],
                   'file_type': 'texture'} for path in (texture, other) if query.casefold() in path.casefold()]
        route.fulfill(json={'heroes':[], 'skins':[], 'folders':[], 'assets':assets, 'totals':{'assets':len(assets)}})

    def dispatch(route):
        body = route.request.post_data_json
        assert body['items'] == [texture] and body['copy_to_mods'] is False
        requests.append({'project': route.request.headers['x-atelier-project'], 'body': body})
        route.continue_()

    def pack_fixture(mod_name, textures, materials, out_dir, **options):
        # The app's real HTTP export dispatch runs through this replacement at the cooker boundary.
        # This container uses Atelier's real loose-PAK format and holds the authored PNG bytes.
        assert textures == [texture] and not materials and not any(options.get(key) for key in
            ('curve_items', 'vfx_items', 'mesh_items', 'audio_items'))
        assert Path(config.get_import_root()).resolve() == Path(project_root).resolve()
        pak = report / f'entry-{len(exports)+1}-png-fixture.pak'
        entry = game_prefix + texture + '.png'
        authored = texture_path.read_bytes()
        write_loose_pak(pak, {entry: authored})
        names, problem = legacy_pak.check(str(pak))
        assert problem is None and names == [entry], (names, problem)
        assert PakReader(pak).read_file(entry) == authored
        with Image.open(BytesIO(authored)) as image:
            assert image.getpixel((0,0)) == (178, 74, 109, 201)
        exports.append({'entry': entry, 'png_sha256': sha256(authored).hexdigest(),
                        'pak_sha256': sha256(pak.read_bytes()).hexdigest()})
        return {'ok':True, 'pak':str(pak), 'artifacts':[str(pak)], 'applied':['Fixture PNG · ' + texture]}

    tab.route('**/api/browse?*', browse)
    tab.route('**/api/search?*', find)
    tab.route('**/api/check_mod_conflict?*', lambda route: route.fulfill(json={'default':False,'mods':False}))
    tab.route('**/api/install_mod', dispatch)
    tab.route('**/api/texture_recolour?*', lambda route: route.fulfill(json={'ok': True, 'recipe':None}))
    tab.route('**/api/texture_recolour/preview', lambda route: route.fulfill(
        body=authored_pixels, content_type='image/png', headers={'X-Atelier-Recolour': 'a'*64}))
    tab.set_viewport_size({'width': 1024, 'height': 768})
    tab.emulate_media(reduced_motion='reduce')
    tab.evaluate('loadSidebar()')
    tray = tab.locator(f'#sidebar-list .sb-item[data-game-rel="{texture}"]')
    expect(tray).to_be_visible()
    slots = tab.locator('#assembly-texture-actions')
    diffuse = tab.locator('.assembly-texture-card[data-slot="BaseColor"]')
    reveal = slots.get_by_role('button',name='Reveal in Library',exact=True)
    exact_card = tab.locator(f'#grid-area .card[data-library-path="{texture}"]')
    show = tab.get_by_role('button', name='Show on model', exact=True)
    view = tab.locator('#viewport-overlay')
    review = tab.locator('#export-review-overlay')

    def after_two_frames(event=None):
        tab.evaluate('''event => new Promise((resolve, reject) => {
          const timer = setTimeout(() => reject(new Error('Assembly did not paint two frames')), 6000);
          if (event) window.dispatchEvent(new Event(event));
          requestAnimationFrame(() => requestAnimationFrame(() => { clearTimeout(timer); resolve(); }));
        })''', event)

    def model_point():
        after_two_frames()
        return tab.evaluate('__assembly.point()')

    def pick_visual_diffuse():
        point = model_point()
        tab.mouse.click(point['x'],point['y'])
        tab.wait_for_function("__assembly.state().surface === 'Torso fixture'")
        if tab.locator('#viewport-box').get_attribute('data-studio-pane') != 'all':
            open_model_tool(tab, 'textures')
        diffuse.click()
        expect(reveal).to_be_visible()

    def find_exact_path():
        field = tab.locator('#search-input')
        field.fill(texture)
        expect(tab.locator('#search-results').get_by_role('option')).to_have_count(1)
        field.press('ArrowDown')
        field.press('Enter')
        expect(exact_card).to_be_focused()

    def use_file_chooser(action):
        with tab.expect_response('**/api/replace_texture') as response:
            with tab.expect_file_chooser() as chooser:
                action()
            chooser.value.set_files({'name':'authored-diffuse.png','mimeType':'image/png','buffer':authored_pixels})
            expect(tab.locator('#texture-intake')).to_have_attribute('data-phase', 'ready')
            expect(tab.locator('#atelier-confirm-body')).to_contain_text(texture)
            tab.locator('#atelier-confirm-ok').click()
        result = response.value.json()
        assert result['ok'] and result['game_rel'] == texture
        assert response.value.request.headers['x-atelier-project'] == quote(project, safe='')

    def export():
        tab.locator('#install-btn').click()
        expect(review.get_by_text(texture, exact=True)).to_have_count(1)
        expect(review.get_by_text(other, exact=True)).to_have_count(1)
        expect(review.get_by_text('Included changes · 1', exact=True)).to_be_visible()
        expect(review.get_by_text('Excluded changes · 1', exact=True)).to_be_visible()
        review.get_by_role('button', name='Export mod', exact=True).click()
        # The real Radar sees an empty synthetic game index. The PNG was
        # exported but this fixture cannot establish a patch baseline.
        expect(review.get_by_role('heading', name='Mod exported with warnings', exact=True)).to_be_visible(timeout=15000)
        expect(review.locator('.export-review-notice')).to_contain_text('Could not update Game Patch Radar.')
        tab.keyboard.press('Escape')
        expect(review).to_be_hidden()

    pick_visual_diffuse()
    details = tab.locator('.assembly-material-details')
    details.locator('summary').press('Enter')
    reveal_material = details.get_by_role('button', name='Reveal in Library', exact=True)
    reveal_material.press('Enter')
    material_card = tab.locator(f'#grid-area .card[data-library-path="{material}"]')
    expect(material_card).to_be_focused()
    parked = tab.evaluate('__assembly.state()')
    material_card.press('Enter')
    model = tab.locator('#material-overlay.active').get_by_role('button', name='Inspect saved surface', exact=True)
    expect(model).to_be_enabled()
    model.press('Enter')
    restore = tab.get_by_role('button', name='Restore view', exact=True)
    expect(restore).to_be_visible()
    tab.evaluate('() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))')
    expect(restore).to_be_focused()
    resumed = tab.evaluate('__assembly.state()')
    for key in ('instance', 'surface', 'mesh', 'form', 'selected', 'camera', 'target', 'draft', 'visible'):
        assert parked[key] == resumed[key], (key, parked[key], resumed[key])
    restore.press('Enter')
    # Restoration queues an Assembly paint that replaces the details control.
    after_two_frames()
    expect(restore).to_be_hidden()
    details = tab.locator('.assembly-material-details')
    if not details.evaluate('el=>el.open'):
        details.locator('summary').press('Enter')
    expect(reveal_material).to_be_visible()
    reveal_material.press('Enter')
    expect(material_card).to_be_focused()
    checks.append('Library opens the saved material on the parked draw group and preserves the exact instance, draft and camera')
    material_card.press('Shift+F10')
    tab.emulate_media(reduced_motion='no-preference')
    show.press('Enter')
    expect(reveal_material).to_be_focused()
    after_two_frames('atelier:project-assets')
    expect(reveal_material).to_be_focused()
    expect(tab.locator('#assembly-material-context')).to_contain_text(material)
    returned = tab.locator('[data-library-returned]')
    expect(returned).to_have_count(1)
    expect(returned).to_have_class('assembly-material-card')
    expect(returned).to_have_attribute('data-asset', material)
    expect(returned).to_have_css('outline-style', 'dashed')
    expect(tab.locator('.assembly-worklight')).to_have_count(0)
    tab.emulate_media(reduced_motion='reduce')
    checks.append('The selected material reveals its exact folder and returns keyboard focus to the same material details')

    pick_visual_diffuse()
    before = tab.evaluate('__assembly.state()')
    viewport_size = tab.viewport_size
    tab.set_viewport_size({'width': 1024, 'height': 768})
    footer = tab.locator('#viewport-recolour-footer')
    expect(footer.get_by_role('button')).to_have_count(0)
    tab.get_by_role('tab', name='Whole texture').click()
    tab.get_by_label('Target hex colour', exact=True).fill('#BB4466')
    tab.get_by_label('Target hex colour', exact=True).press('Tab')
    expect(tab.locator('#viewport-task-rail').get_by_role('button', name='Apply recolour', exact=True)).to_be_in_viewport(ratio=1)
    expect(footer.get_by_role('button', name='Cancel preview', exact=True)).to_be_in_viewport(ratio=1)
    expect(tab.get_by_role('button', name='Apply recolour', exact=True)).to_have_count(1)
    tab.screenshot(path=str(report / 'assembly-apply-1024.png'), animations='disabled')
    tab.set_viewport_size(viewport_size)
    reveal.press('Enter')
    expect(view).to_be_visible()
    expect(tab.locator('#viewport-status')).to_contain_text('Save or cancel')
    footer.get_by_role('button', name='Cancel preview', exact=True).click()
    expect(footer.get_by_role('button')).to_have_count(0)
    checks.append('Standalone Assembly docks the only Apply and Cancel controls while a recolour is pending and releases them on cancel')
    diffuse.click()
    tab.locator('.assembly-texture-card[data-slot="Normal"]').click()
    expect(reveal).to_have_count(0)
    expect(slots).to_contain_text('This image belongs to the material slot.')
    diffuse.click()
    reveal.press('Enter')
    expect(exact_card).to_be_focused()
    expect(tab.locator('#sel-count')).to_have_text('0 of 2 included')
    expect(tab.locator('#install-btn')).to_be_disabled()
    tab.evaluate("""() => Object.defineProperty(navigator,'clipboard',{configurable:true,
        value:{writeText:async value=>window.copiedLibraryPath=value}})""")
    exact_card.press('Shift+F10')
    tab.get_by_role('button', name='Copy asset path', exact=True).click()
    assert tab.evaluate('window.copiedLibraryPath') == '../../../' + game_prefix + texture + '.uasset'

    # Enter through full-path search in Library, then restore the explicitly chosen target
    # even though Torso and two arms share it.
    find_exact_path()
    exact_card.press('Shift+F10')
    show.press('Enter')
    expect(view).to_be_visible()
    expect(reveal).to_be_focused()
    after_two_frames('atelier:project-assets')
    expect(reveal).to_be_focused()
    after = tab.evaluate('__assembly.state()')
    assert all(before[key] == after[key] for key in ('surface','instance','mesh','form','selected','project','decodes'))
    assert all(abs(a-b) < 1e-9 for a,b in zip(before['camera'],after['camera']))
    expect(diffuse).to_have_attribute('aria-pressed','true')
    expect(returned).to_have_count(1)
    expect(returned).to_have_attribute('data-asset', texture)
    expect(returned).to_have_attribute('data-slot', diffuse.get_attribute('data-slot'))
    expect(returned).to_have_css('outline-style', 'dashed')
    expect(returned).to_have_css('animation-name', 'none')
    expect(tab.locator('.assembly-worklight')).to_have_count(0)
    tab.screenshot(path=str(report / 'assembly-library-return-1024.png'), animations='disabled')
    tab.emulate_media(forced_colors='active')
    expect(returned).to_have_css('outline-style', 'dashed')
    expect(returned).to_have_css('outline-width', '2px')
    expect(reveal).to_be_focused()
    tab.screenshot(path=str(report / 'assembly-library-return-forced-colors-1024.png'), animations='disabled')
    tab.emulate_media(forced_colors='none')
    tab.locator('.assembly-texture-card[data-slot="Normal"]').click()
    expect(returned).to_have_count(0)
    checks.append('The stationary Library return marker survives a reference refresh and forced colours, then clears on a different slot')
    checks.append('The keyboard Library round-trip preserves the explicitly clicked instance, form, slot and clipboard path, with shared surfaces and excluded edits')

    with patch.object(routes, 'build_mod', side_effect=pack_fixture):
        pick_visual_diffuse()
        use_file_chooser(lambda: slots.get_by_role('button', name='Replace texture', exact=True).click())
        tab.locator('#viewport-close').click()
        expect(exact_card).to_be_focused()
        expect(tab.locator('#sel-count')).to_have_text('0 of 2 included')
        tray.locator('.sb-check').click()
        export()

        # Start again with original project pixels and enter directly from the full Library path.
        texture_path.write_bytes(before_pixels)
        tab.set_viewport_size({'width':1400,'height':900})
        find_exact_path()
        exact_card.press('Shift+F10')
        expect(show).to_have_count(0)
        use_file_chooser(lambda: tab.get_by_role('button',name='Replace with Image',exact=True).click())
        export()
    assert requests[0] == requests[1] and requests[0]['project'] == quote(project, safe='')
    assert exports[0] == exports[1], exports
    (report/'same-asset-exports.json').write_text(json.dumps({
        'project':project, 'routes': ['visual surface and slot', 'Library path and texture menu'],
        'asset':texture, 'omitted_asset':other, 'requests':requests, 'archives':exports,
        'actions_to_file_chooser': {'visual': ['click surface', 'click Diffuse', 'click Replace texture'],
            'library': ['fill full path', 'ArrowDown', 'Enter', 'Shift+F10', 'activate Replace with Image']},
        'archive_kind':'native UE5 v11 loose PAK containing project PNG bytes; cooked IoStore build not exercised',
    }, indent=2))
    checks.append('Visual and cold file-first replacement send the same reviewed project and exact asset list, with byte-identical native PNG fixture PAKs')

    tab.evaluate(f"AtelierViewport.openMesh('{MESH}', 'Assembly verification')")
    tab.wait_for_function("document.getElementById('viewport-canvas').getAttribute('aria-busy')==='false'")
    pick_visual_diffuse()
    reveal.click()
    expect(exact_card).to_be_focused()
    binding['hold'] = True
    exact_card.press('Shift+F10')
    show.press('Enter')
    for _ in range(40):
        if binding['held']:
            break
        tab.wait_for_timeout(50)
    assert len(binding['held']) == 1
    tab.locator('#btn-back').click()
    binding['hold'] = False
    reply_materials(binding['held'].pop())
    tab.wait_for_function('!__assembly.state().handoffPending')
    expect(view).to_be_hidden()
    find_exact_path()
    exact_card.press('Shift+F10')
    binding['fail'] = True
    show.press('Enter')
    expect(tab.locator('#toast-area')).to_contain_text('Materials could not be loaded')
    tab.wait_for_function('!__assembly.state().handoffPending')
    expect(view).to_be_hidden()
    expect(returned).to_have_count(0)
    binding['fail'] = False
    exact_card.press('Shift+F10')
    expect(show).to_be_visible()
    binding['path'] = other
    show.press('Enter')
    expect(tab.locator('#toast-area')).to_contain_text('The file no longer matches the verified model slot.')
    expect(view).to_be_hidden()
    exact_card.press('Shift+F10')
    expect(show).to_have_count(0)
    tab.keyboard.press('Escape')
    binding['path'] = texture
    checks.append('A stale or failed read keeps Library active; a failed read permits retry and a changed binding never selects a same-named file')

    tab.route('**/api/skin_lobby_forms?*', lambda route: route.fulfill(json={'ok':True, 'forms':[
        {'shape':'1', 'meshes':[{'game_rel':MESH+'_Lobby','kind':'body','name':'Verified lobby'}]},
        {'shape':'2', 'meshes':[{'game_rel':MESH+'_Lobby_Unverified','kind':'body','name':'Unverified lobby'}]},
    ]}))
    tab.evaluate(f"AtelierViewport.openMesh('{MESH}', 'Assembly verification')")
    tab.wait_for_function("document.getElementById('viewport-canvas').getAttribute('aria-busy')==='false'")
    models = tab.locator('#viewport-model-menu')
    models.locator('summary').first.click()
    tab.get_by_role('button', name='Load lobby forms', exact=True).click()
    tab.locator('#viewport-lobby-form').select_option('2')
    tab.wait_for_function("__assembly.state().form === '2' && document.getElementById('viewport-canvas').getAttribute('aria-busy') === 'false'")
    assert not tab.locator('#viewport-canvas.is-variant-carried').count()
    point = model_point()
    tab.mouse.click(point['x'], point['y'])
    expect(tab.locator('#assembly-material-context')).to_contain_text('Reference unverified')
    expect(tab.get_by_role('button', name='Reveal in Library',exact=True)).to_have_count(0)
    models.locator('summary').first.click()
    tab.emulate_media(reduced_motion='no-preference')
    tab.locator('#settings-motion').select_option('full', force=True)
    tab.evaluate('''() => {
      // Simulate a slow first frame beyond the old 240 ms cleanup timer.
      const canvas = document.querySelector('#viewport-canvas');
      canvas.style.animationDelay = '320ms';
      window.__variantCarryEvents = [];
      for (const type of ['animationstart', 'animationend', 'animationcancel']) {
        canvas.addEventListener(type, event => {
          if (event.animationName === 'lp-variant-carry')
            __variantCarryEvents.push([type, __assembly.state().form, canvas.getAttribute('aria-busy')]);
        });
      }
    }''')
    tab.locator('#viewport-lobby-form').select_option('1')
    tab.wait_for_function("__assembly.state().form === '1' && document.getElementById('viewport-canvas').getAttribute('aria-busy') === 'false'")
    tab.wait_for_function("__variantCarryEvents.some(([type]) => type !== 'animationstart')")
    carry_events = tab.evaluate('__variantCarryEvents')
    assert carry_events == [['animationstart', '1', 'false'], ['animationend', '1', 'false']], carry_events
    expect(tab.locator('#viewport-canvas.is-variant-carried')).to_have_count(0)
    tab.locator('#viewport-canvas').evaluate("canvas => canvas.style.removeProperty('animation-delay')")
    checks.append('The ready Lobby form animates once even with a delayed start and stays still with reduced motion')
    tab.emulate_media(reduced_motion='reduce')
    pick_visual_diffuse()
    expected_lobby = tab.evaluate('__assembly.state()')
    assert expected_lobby['mesh'] == MESH + '_Lobby'
    reveal.click()
    expect(exact_card).to_be_focused()
    tab.wait_for_function('!__assembly.state().handoffPending')
    exact_card.press('Space')
    tab.locator('#library-preview-file > summary').press('Enter')
    tab.locator('#library-preview').get_by_role('button', name='Show on model', exact=True).press('Enter')
    expect(reveal).to_be_focused()
    restored_lobby = tab.evaluate('__assembly.state()')
    assert [expected_lobby[key] for key in ('mesh','form','instance')] == [
        restored_lobby[key] for key in ('mesh','form','instance')]
    reveal.click()
    expect(exact_card).to_be_focused()
    # The full suite may enter with Smoke B already active. A reselect
    # must not be mistaken for crossing a project boundary.
    other_project = 'Smoke B' if project == 'Smoke A' else 'Smoke A'
    assert tab.evaluate('atelierProject()') == project
    tab.evaluate("name => _selectProject(name)", other_project)
    tab.wait_for_function("name => atelierProject() === name && !_projectOpening", arg=other_project)
    find_exact_path()
    exact_card.press('Shift+F10')
    expect(tab.locator('#ctx-menu')).to_be_visible()
    expect(show).to_have_count(0)
    tab.keyboard.press('Escape')
    expect(view).to_be_hidden()
    checks.append('A verified Lobby form round-trips its own instance; unverified forms and other projects offer no model link')
