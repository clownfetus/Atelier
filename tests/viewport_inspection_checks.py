# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Real renderer and HTTP capture checks; synthetic geometry is labelled explicitly."""
from io import BytesIO
import base64
import json
from viewer_navigation import open_model_tool
from pathlib import Path
import struct
from urllib.parse import parse_qs, urlsplit
from PIL import Image
from playwright.sync_api import expect

ROOT = Path(__file__).resolve().parents[1]
HOOK = r"""
// WebView2 can yield for shader linking or uploads even after the material
// requests finish. Animated scenes keep moving, so require a draw for readback
// and wait for all passes to settle only when comparing complete static frames.
async function drawInspectionFrame(still = false) {
  const deadline = performance.now() + 10000;
  for (;;) {
    if (renderer.getContext().isContextLost()) throw Error('WebGL context lost during inspection');
    const before = renderer.info.render.frame;
    const more = inspection.render();
    if (before !== renderer.info.render.frame && (!still || !more)) return;
    if (performance.now() >= deadline) throw Error('The inspection frame did not finish rendering');
    await new Promise(requestAnimationFrame);
  }
}
window.__inspection = {
  decoded:[],
  frame:frameCamera, pick:pickMaterial,
  presentation:()=>inspection.presentationState(),
  studioRig() {
    return {lighting:document.querySelector('#viewport-lighting').value,
      exposure:renderer.toneMappingExposure, environment:scene.environmentIntensity,
      directions:scene.children.filter(o=>o.isDirectionalLight).map(o=>[o.visible,o.intensity,...o.position.toArray()]),
      bloom:inspection.presentationState().targets};
  },
  viewLights() {
    const start=this.studioRig(), draw=renderer.render;
    let dut;
    renderer.render = function(world,view) {
      if (world===scene) dut=world.children.filter(o=>o.isDirectionalLight)
        .map(o=>o.position.clone().applyQuaternion(view.quaternion.clone().invert()).toArray());
      return draw.call(this,world,view);
    };
    try {
      inspection.render(true,false,false);
      const rig=this.studioRig();
      return {start, rig, dut, fixed:this.studioRig().directions.map(row=>row.slice(2)),
        angle:camera.quaternion.angleTo(new THREE.Quaternion())};
    } finally { renderer.render=draw; }
  },
  clothFixture(on) {
    if (on) {
      this.previousBody = matData.MI_Body;
      matData.MI_Body = {...this.previousBody, surface:{parent:'M_Cloth', blend_mode:'BLEND_Opaque'},
        textures:{Normal:'FixtureHairNormal', ORM:'FixtureHairSpecular'},
        scalars:[{name:'NormalIntensity',value:.46},{name:'Metallic',value:0}]};
    } else matData.MI_Body = this.previousBody;
  },
  async clothDetail() {
    const draw = renderer.render, source = matsByName.MI_Body[0];
    let frame;
    renderer.render = function(world,view) {
      const body=modelRoot.children[0]?.children.find(part=>part.material?.name==='MI_Body')?.material;
      if (world===scene && body) frame = {
        packed:body.normalMap?.format===THREE.RGFormat,
        rg:Array.from(body.normalMap?.image.data?.slice(0,2) || []),
        scale:body.normalMap ? body.normalScale.toArray() : [],
        orm:!!body.roughnessMap && body.roughnessMap===body.aoMap && body.roughnessMap===body.metalnessMap,
        metal:body.roughnessMap ? body.metalness : null,
      };
      return draw.call(this,world,view);
    };
    try {
      await drawInspectionFrame();
      if (source.normalMap || source.roughnessMap || source.aoMap) throw Error('Optional map reached the editable material');
      return frame;
    } finally { renderer.render=draw; }
  },
  async hairSurface() {
    const draw=renderer.render;
    let surface;
    renderer.render = function(world,view) {
      const hair=modelRoot.children[0]?.children.find(part=>part.material?.name==='MI_Hair_01')?.material;
      if (hair) surface={mask:!!hair.alphaMap, clip:hair.alphaTest, packed:hair.normalMap?.format === THREE.RGFormat,
        normalScale:hair.normalMap ? hair.normalScale.toArray() : null, shadowUV:hair.aoMap?.channel};
      return draw.call(this,world,view);
    };
    try { await drawInspectionFrame(); return surface; } finally { renderer.render=draw; }
  },
  async hairPixels() {
    await drawInspectionFrame();
    const gl = renderer.getContext();
    return ['MI_Hair_01','MI_Hair_02'].map(name => {
      const part = modelRoot.children[0].children.find(node=>node.material?.name===name);
      const point = part.getWorldPosition(new THREE.Vector3()).project(camera);
      const pixel = new Uint8Array(4);
      gl.readPixels(Math.floor((point.x+1)*gl.drawingBufferWidth/2), Math.floor((point.y+1)*gl.drawingBufferHeight/2),
        1,1,gl.RGBA,gl.UNSIGNED_BYTE,pixel);
      return Array.from(pixel.slice(0,3));
    });
  },
  async hairOutline() {
    const hair=matsByName.MI_Hair_01[0], previous=hair.alphaMap;
    const mask=new THREE.DataTexture(new Uint8Array([0,0,0,255]),1,1); mask.needsUpdate=true;
    hair.alphaMap=mask;
    const frame=async()=>{
      await drawInspectionFrame(true);
      return renderer.domElement.toDataURL();
    };
    try {
      const unselected=await frame();
      inspection.setRelated(new Set([hair.name]));
      const transparent = (await frame()) !== unselected;
      hair.alphaMap = previous;
      const selected = await frame();
      inspection.setRelated(null);
      return {transparent, visible:selected !== (await frame())};
    } finally { inspection.setRelated(null); hair.alphaMap=previous; mask.dispose(); }
  },
  async galleryHairContour() {
    const hair = matsByName.MI_Hair_01[0];
    let mesh, slot;
    modelRoot.traverse(part => {
      const index = [].concat(part.material).indexOf(hair);
      if (index >= 0) { mesh = part; slot = index; }
    });
    const visible = [];
    const render = renderer.render;
    renderer.render = function (...args) {
      if (args[0] === scene) visible.push([].concat(mesh.material)[slot].visible);
      return render.apply(this, args);
    };
    try { await drawInspectionFrame(); return visible.slice(0, 2); }
    finally { renderer.render = render; }
  },
  async stagePixel() {
    await drawInspectionFrame();
    const gl=renderer.getContext(), pixel=new Uint8Array(4);
    gl.readPixels(Math.floor(gl.drawingBufferWidth*.08), Math.floor(gl.drawingBufferHeight*.08),
      1, 1, gl.RGBA, gl.UNSIGNED_BYTE, pixel);
    return [...pixel];
  },
  cosmicInputs() {
    const textures = {BaseTex:'Fabric', XKTex2:'Universe', XKTexMask:'Stars'};
    const info = {textures, surface:{blend_mode:'BLEND_TranslucentGreyTransmittance', opacity:.95, two_sided:true},
      scalars:[{name:'Overall Alpha',value:.85},{name:'Star Lght Power',value:2}]};
    const material = new THREE.MeshStandardMaterial();
    applySurface(material, info);
    material.emissiveMap = new THREE.Texture();
    applyEmissive(material, info);
    const result = {roles:textureRoles(info), opacity:material.opacity, depthWrite:material.depthWrite,
      glow:material.emissiveIntensity, unrelated:textureRoles({textures:{BaseTex:'Fabric'}}).basecolor || null,
      jewels:textureRoles({textures:{BGTex:'OrbStars', XKTex2:'Universe', XKTexMask:'Stars'}})};
    material.emissiveMap.dispose();
    material.dispose();
    return result;
  },
  tint:rgb=>matsByName.MI_Body[0].color.setRGB(...rgb),
  proofScalar:value=>{
    matData.MI_Body.scalars.find(parameter=>parameter.name==='ExtraSpecularRoughness').value=value;
    inspection.refreshProof();
  },
  glow:value=>{for(const m of Object.values(matsByName).flat()){m.emissive.setRGB(value,value*.3,value*.05);m.emissiveIntensity=1;}},
  swapMap:color=>{const m=matsByName.MI_Body[0],t=new THREE.DataTexture(new Uint8Array([...color,255]),1,1);t.needsUpdate=true;
    (window.__fixtureTextures||=[]).push(t);m.map=t;m.needsUpdate=true;},
  async hoverBurst(point) {
    // Poll in the renderer's document so all events really fall in one frame.
    const draw = renderer.render, setRay = THREE.Raycaster.prototype.setFromCamera;
    let picks = 0, draws = 0, synchronous = 0, lastNdc = null;
    const canvas = renderer.domElement, rect = canvas.getBoundingClientRect();
    const move = x => canvas.dispatchEvent(new PointerEvent('pointermove', {clientX:x, clientY:point.y, pointerType:'mouse'}));
    renderer.render = function (...args) { draws++; return draw.apply(this, args); };
    THREE.Raycaster.prototype.setFromCamera = function (coords, view) {
      picks++; lastNdc = coords.x; return setRay.call(this, coords, view);
    };
    try {
      for (let i = 0; i < 255; i++) move(rect.left + 1 + i % 5);
      move(point.x);
      synchronous = picks;
      // WebView2 can miss a 125 ms window while drawing the previous frame.
      // Wait for the actual sample, then observe a full quiet interval so a
      // duplicate pick or an extra draw still fails the check.
      const deadline = performance.now() + 3000;
      while (!picks && performance.now() < deadline) {
        await new Promise(resolve => setTimeout(resolve, 16));
      }
      await new Promise(resolve => setTimeout(resolve, 125));
      const result = {picks, draws, synchronous, lastNdc, expectedNdc:(point.x - rect.left) / rect.width * 2 - 1};
      move(point.x);
      canvas.dispatchEvent(new PointerEvent('pointerleave'));
      await new Promise(resolve => setTimeout(resolve, 75));
      return {...result, picksAfterLeave:picks, hintHidden:document.getElementById('viewport-hover').hidden};
    } finally {
      renderer.render = draw;
      THREE.Raycaster.prototype.setFromCamera = setRay;
    }
  },
  async posedPicking() {
    const { createViewportPicking } = await import('./viewport-picking.js');
    const root = new THREE.Group(), geo = new THREE.BufferGeometry(), material = new THREE.MeshBasicMaterial();
    geo.setAttribute('position', new THREE.Float32BufferAttribute([-1,-1,0, 1,-1,0, 0,1,0],3));
    geo.setAttribute('uv', new THREE.Float32BufferAttribute([0,0, 1,0, .5,1],2));
    geo.setAttribute('skinIndex', new THREE.Uint16BufferAttribute(new Uint16Array(12),4));
    geo.setAttribute('skinWeight', new THREE.Float32BufferAttribute([1,0,0,0, 1,0,0,0, 1,0,0,0],4));
    geo.morphAttributes.position = [new THREE.Float32BufferAttribute([2,0,0, 2,0,0, 2,0,0],3)];
    geo.morphTargetsRelative = true;
    material.name = 'Posed material';
    const mesh = new THREE.SkinnedMesh(geo, material), bone = new THREE.Bone();
    mesh.add(bone); root.add(mesh); root.updateMatrixWorld(true);
    mesh.bind(new THREE.Skeleton([bone]));
    let vertices = 0;
    const original = mesh.getVertexPosition;
    mesh.getVertexPosition = function (...args) { vertices++; return original.apply(this,args); };
    const ray = new THREE.Raycaster(new THREE.Vector3(0,0,2), new THREE.Vector3(0,0,-1));
    const pick = createViewportPicking(ray, root);
    try {
      const first = pick(), initialCost = vertices;
      for (let i = 0; i < 24; i++) { ray.ray.origin.x = i / 100; pick(); }
      const stationaryCost = vertices - initialCost, originalBounds = mesh.boundingSphere === null;
      bone.position.x = 5;
      const oldLocationEmpty = !pick();
      ray.ray.origin.x = 5;
      const moved = pick();
      mesh.morphTargetInfluences[0] = 1;
      const morphOldEmpty = !pick();
      ray.ray.origin.x = 7;
      const morphed = pick();
      mesh.visible = false;
      const invisible = !pick();
      return {realHit:first?.object === mesh && first?.name === material.name && first?.uv?.distanceTo(new THREE.Vector2(.5,.5)) < 1e-5,
        initialCost, stationaryCost, originalBounds, oldLocationEmpty, moved:!!moved, morphOldEmpty, morphed:!!morphed, invisible};
    } finally { geo.dispose(); material.dispose(); mesh.skeleton.dispose(); }
  },
  withFrameClock(callback) {
    const realNow = performance.now;
    let now = performance.now();
    performance.now = () => now;
    try {
      return callback((elapsed = 0) => {
        now += elapsed;
        inspection.render();
        return this.presentation().colors;
      });
    } finally { performance.now = realNow; }
  },
  clearMaps:()=>{for(const m of Object.values(matsByName).flat()){m.map=null;m.needsUpdate=true;}for(const t of window.__fixtureTextures||[])t.dispose();},
  chips:()=>{
    const previous=matData.MI_Cape;
    matData.MI_Cape={...previous,colors:[{name:'Region 1 - ColorA',rgba:[.2,.3,.4,1]}],baseIdx:-1,emiIdx:-1};buildPanel();
    const chip=()=>document.querySelector('.vp-mat[data-material="MI_Cape"] .vp-material-chip').style.background;
    const initial=chip();onColorInput('MI_Cape','Region 1 - ColorA','#00ff00');const changed=chip();
    delete edited.MI_Cape;matData.MI_Cape=previous;buildPanel();return {initial,changed};
  },
  state:()=>({position:camera.position.toArray(), target:controls.target.toArray(), aspect:camera.aspect,
    loaded:objects.map(o=>!!o.loaded), drafts:structuredClone(edited),
    unmappedMap:!!matsByName.MI_Unmapped?.[0]?.map,
    visible:objects.map(o=>o.root.visible), materials:Object.values(matsByName).flat().map(m=>({name:m.name,color:m.color.toArray(),wireframe:m.wireframe})),
    geometries:renderer.info.memory.geometries, animating:!!raf}),
  fits:()=>{
    camera.updateMatrixWorld(); const boxes=[];
    modelRoot.traverseVisible(mesh=>{if(!mesh.isMesh)return;if(mesh.isSkinnedMesh)mesh.computeBoundingBox();else mesh.geometry.computeBoundingBox();
      boxes.push((mesh.isSkinnedMesh?mesh.boundingBox:mesh.geometry.boundingBox).clone().applyMatrix4(mesh.matrixWorld));});
    const corners=[];
    for(const box of boxes) for(const x of [box.min.x,box.max.x]) for(const y of [box.min.y,box.max.y]) for(const z of [box.min.z,box.max.z])
      corners.push(new THREE.Vector3(x,y,z).project(camera).toArray());
    return corners.every(p=>p.every(Number.isFinite) && Math.abs(p[0])<1 && Math.abs(p[1])<1 && Math.abs(p[2])<1);
  },
  native:loader.loadAsync.bind(loader),
  async skinWeightFixture(url) {
    const {scene: fixture} = await this.native(url);
    const parts = ['Mixed', 'Secondary', 'Primary'].map(name => fixture.getObjectByName(name));
    const material = parts[0].material;
    parts.forEach(part => { part.material = material; });
    for (let joint = 4; joint < 8; joint++) fixture.getObjectByName(`Joint${joint}`).position.x = 1.5;
    fixture.updateMatrixWorld(true);
    const vertices = parts.map(part => part.getVertexPosition(0, new THREE.Vector3()).x);
    const view = new THREE.OrthographicCamera(-1, 1, 1, -1, .01, 3);
    view.position.z = 1;
    fixture.background = new THREE.Color(0);
    const size = 128, target = new THREE.WebGLRenderTarget(size, size);
    const previousTarget = renderer.getRenderTarget();
    const pixels = new Uint8Array(size * size * 4);
    try {
      renderer.setRenderTarget(target);
      renderer.render(fixture, view);
      renderer.readRenderTargetPixels(target, 0, 0, size, size, pixels);
    } finally {
      renderer.setRenderTarget(previousTarget);
      target.dispose();
      parts.forEach(part => { part.geometry.dispose(); part.skeleton.dispose(); });
      material.dispose();
    }
    const counts = [0, 0, 0], sums = [0, 0, 0];
    for (let y = 0; y < size; y++) {
      const row = y > 80 ? 0 : y > 48 ? 1 : 2;
      for (let x = 0; x < size; x++) {
        if (pixels[(y * size + x) * 4] < 128) continue;
        counts[row]++;
        sums[row] += x;
      }
    }
    return {vertices, counts, centres: sums.map((total, i) => total / counts[i])};
  },
  idle:()=>animation.discover(meshMeta[0].game_rel),
  point:()=>{const p=new THREE.Vector3(0,1.5,.5).project(camera),r=document.getElementById('viewport-canvas').getBoundingClientRect();return {x:r.x+(p.x+1)*r.width/2,y:r.y+(1-p.y)*r.height/2};},
  bones:()=>{modelRoot.updateMatrixWorld(true); const out=[]; modelRoot.traverse(o=>{if(o.isBone) out.push(...o.getWorldPosition(new THREE.Vector3()).toArray());}); return out;},
  height:()=>{modelRoot.updateMatrixWorld(true); const box=new THREE.Box3();modelRoot.traverse(o=>{if(o.isSkinnedMesh) o.computeBoundingBox();});box.setFromObject(modelRoot);return box.getSize(new THREE.Vector3()).y;},
  useNative(){loader.loadAsync=this.native;},
  canon:_canonName,
};
loader.loadAsync = async url=>{
  window.__inspection.decoded.push(url);
  const cape=url.includes('Cape'); const group=new THREE.Group(); group.name=cape?'Cape fixture':'Body fixture';
  const material=new THREE.MeshStandardMaterial({color:0x85aedd}); material.name=cape?'MI_Cape':'MI_Body';
  const geometry=new THREE.BoxGeometry(cape?8:1.3,cape?.2:3,cape?.2:1);
  const mesh=new THREE.Mesh(geometry,material); mesh.position.y=cape?1:1.5; group.add(mesh);
  if(!cape) for(const index of [1,2]) {
    const hair=new THREE.MeshStandardMaterial({color:0x444444});hair.name='MI_Hair_0'+index;
    const part=new THREE.Mesh(new THREE.BoxGeometry(.1,.1,.1),hair);part.position.set(index*.1,2.8,.57);group.add(part);
    const uv=part.geometry.getAttribute('uv').clone();
    if(index===2)uv.array.fill(0);
    part.geometry.setAttribute('uv1',uv);
  }
  if(!cape) {
    const map=new THREE.DataTexture(new Uint8Array([20,80,160,255]),1,1);map.needsUpdate=true;
    (window.__fixtureTextures||=[]).push(map);
    const unknown=new THREE.MeshStandardMaterial({map});unknown.name='MI_Unmapped';
    const part=new THREE.Mesh(new THREE.BoxGeometry(.05,.05,.05),unknown);part.position.set(.7,.5,0);group.add(part);
  }
  return {scene:group,animations:[]};
};
"""


def skin_weight_fixture():
    # Three triangles share a material and the same skeleton. The middle one has
    # no primary weights, with its entire weight on the final secondary joint.
    data = dict(asset={'version': '2.0'}, scene=0, scenes=[{'nodes': list(range(11))}],
                extensionsUsed=['KHR_materials_unlit'],
                materials=[{'extensions': {'KHR_materials_unlit': {}}}],
                nodes=[{'name': f'Joint{i}'} for i in range(8)],
                skins=[{'joints': list(range(8))}], meshes=[], buffers=[], bufferViews=[], accessors=[])

    def accessor(values, kind, component, shape, **metadata):
        index = len(data['accessors'])
        payload = struct.pack('<' + kind * len(values), *values)
        uri = 'data:application/octet-stream;base64,' + base64.b64encode(payload).decode('ascii')
        data['buffers'].append(dict(byteLength=len(payload), uri=uri))
        data['bufferViews'].append(dict(buffer=index, byteLength=len(payload)))
        data['accessors'].append(dict(bufferView=index, componentType=component, type=shape, count=3, **metadata))
        return index

    primary = accessor([0, 1, 2, 3] * 3, 'B', 5121, 'VEC4')
    secondary = accessor([4, 5, 6, 7] * 3, 'B', 5121, 'VEC4')
    for index, (name, y, weights) in enumerate((
        ('Mixed', .55, ((31, 31, 31, 32), (31, 32, 33, 34))),
        ('Secondary', 0, ((0, 0, 0, 0), (0, 0, 0, 255))),
        ('Primary', -.55, ((255, 0, 0, 0),)),
    )):
        position = accessor((-.9, y-.16, 0, -.6, y-.16, 0, -.75, y+.16, 0), 'f', 5126, 'VEC3',
                            min=[-.9, y-.16, 0], max=[-.6, y+.16, 0])
        attributes = dict(POSITION=position, JOINTS_0=primary)
        for group, weights_group in enumerate(weights):
            attributes[f'WEIGHTS_{group}'] = accessor(weights_group * 3, 'B', 5121, 'VEC4', normalized=True)
        if len(weights) == 2:
            attributes['JOINTS_1'] = secondary
        data['meshes'].append(dict(name=name, primitives=[dict(attributes=attributes, material=0)]))
        data['nodes'].append(dict(mesh=index, skin=0))
    return 'data:model/gltf+json;base64,' + base64.b64encode(json.dumps(data).encode()).decode('ascii')


def run_viewport_inspection_checks(page, context, url, report, checks, real_mesh=None, real_idle=None, reuse_page=False):
    # OrbitControls reconstructs spherical coordinates; a last-bit rounding change is not camera movement.
    def same_vector(left,right):
        return len(left)==len(right) and all(abs(a-b)<1e-10 for a,b in zip(left,right))
    # WebView2 owns one page; creating a browser tab there closes its unsupported target.
    tab = page if reuse_page else context.new_page()
    if reuse_page:
        tab.add_init_script("""(() => {
          const original=HTMLAnchorElement.prototype.click;
          HTMLAnchorElement.prototype.click=function(){
            if(!this.download||!this.href.startsWith('blob:'))return original.call(this);
            fetch(this.href).then(r=>r.arrayBuffer()).then(buffer=>{
              const bytes=new Uint8Array(buffer);let text='';
              for(let i=0;i<bytes.length;i+=8192)text+=String.fromCharCode(...bytes.subarray(i,i+8192));
              window.__capturedDownload=btoa(text);
            });
          };
        })();""")
    def save_download(action, target, timeout=60000):
        if reuse_page:
            tab.evaluate('window.__capturedDownload=null');action()
            tab.wait_for_function('!!window.__capturedDownload',timeout=timeout)
            target.write_bytes(base64.b64decode(tab.evaluate('window.__capturedDownload')))
        else:
            with tab.expect_download(timeout=timeout) as download: action()
            download.value.save_as(target)
    errors = []
    tab.on('pageerror', lambda error: errors.append(str(error)))
    tab.on('console', lambda message: errors.append(message.text) if message.type=='error' and ('Shader Error' in message.text or 'VALIDATE_STATUS' in message.text) else None)
    tab.route('**/static/viewport.js', lambda route: route.fulfill(
        body=(ROOT / 'gui/viewport.js').read_text(encoding='utf-8') + HOOK, content_type='text/javascript'))
    tab.route('**/api/skin_meshes?*', lambda route: route.fulfill(json=[
        {'name':name+' fixture','game_rel':'Characters/1029/1029001/Meshes/'+name} for name in ('Body','Cape')]))
    materials = {name:dict(game_rel='Characters/1029/1029001/Materials/'+name,
        mapping_via='imports', colors=[dict(name='Tint',rgba=[.6,.2,.15,1])],scalars=[],textures={},dyeable=name=='MI_Body') for name in ('MI_Body','MI_Cape','MI_Hair_01','MI_Hair_02')}
    materials['MI_Unmapped']={'game_rel':None,'colors':[],'scalars':[],'textures':{},'mapping_error':'Fixture unknown slot'}
    hair = dict(surface={'parent':'M_Common_Hair','blend_mode':'BLEND_Masked','mask_clip':.25,'two_sided':True},
                textures={'BaseColor':'FixtureHairBase','Normal':'FixtureHairNormal','ShadowColor(UV1)':'FixtureHairShadow','OpacityMask':'FixtureHairMask'},
                scalars=[{'name':'NormalIntensity','value':.4},{'name':'SpecularLimit','value':.06},
                         {'name':'Anisotropy Direction','value':-.87}],
                inherited_colors=[{'name':f'MC_Shade_{i}','rgba':rgba} for i,rgba in enumerate([
                    [.85,.8,.7,.8], [.5,.4,.4,.6], [.2,.2,.3,.2]])])
    edge = dict(surface={'parent':'M_Common_Translucent_Lobby','blend_mode':'BLEND_TranslucentGreyTransmittance'},
                textures={'BaseColor':'FixtureHairBase','OpacityMask':'FixtureHairMask'})
    # Match meshstudio's explicit slot bindings. Original and Edited may
    # share a UV1 shadow only when both hair sections belong to this mesh.
    for slot in ('MI_Hair_01', 'MI_Hair_02'):
        materials[slot].update(mesh_game_rel='Characters/1029/1029001/Meshes/Body', slot_name=slot)
    materials['MI_Hair_01'].update(hair)
    hair['textures'].update(AnisotropyBrightness='FixtureHairShine', AnisotropyNoise='FixtureHairNoise', SpecularShift='FixtureHairShift')
    materials['MI_Hair_02'].update(edge)
    body_material = materials['MI_Body']
    body_material.update(surface={'parent':'M_Common_Skin','blend_mode':'BLEND_Opaque'},
                           textures={'SpecularTexture':'FixtureHairSpecular'},
                           scalars=[{'name':'ExtraSpecularRoughness','value':.25}])
    body_material['colors'].append({'name':'ExtraSpecularTint','rgba':[1,.85,0,1]})
    tab.route('**/api/skin_materials', lambda route: route.fulfill(json={'ok':True,'materials':materials}))
    gallery_loads = {}
    def record_gallery_load(request):
        url = urlsplit(request.url)
        texture = parse_qs(url.query).get('game_rel', [''])[0]
        if url.path in ('/api/gallery_stage', '/api/gallery_scene') or texture == 'FixtureHairSceneMotion':
            gallery_loads[url.path] = request.headers.get('x-atelier-preview')
    tab.on('request', record_gallery_load)
    stage_requests = []
    def game_stage(route):
        stage_requests.append(parse_qs(urlsplit(route.request.url).query)['skin_id'][0])
        route.fulfill(json={'ok': True, 'stage': {'top': '#49462e', 'bottom': '#121f32',
            'emblem': {'texture': 'FixtureHairMask', 'channel': 'red', 'color': '#e2a500'}}})
    tab.route('**/api/gallery_stage?*', game_stage)
    scene_requests = []
    def game_scene(route):
        query = parse_qs(urlsplit(route.request.url).query)
        scene_requests.append((query['skin_id'][0], query['shape'][0]))
        route.fulfill(json={'ok': True, 'bundle': {
            'schema': 1, 'level': 'Maps/Lobby/TestStage',
            'world': {
                'nodes': {
                    '1': {'mesh': '/Engine/BasicShapes/Plane', 'visible': True, 'materials': ['Plate'],
                          'location': [0, -300, 0], 'rotation': [0, 0, 90], 'scale': [20, 20, 1]},
                    '2': {'location': [0, 500, 0], 'rotation': [0, -90, 0]},
                },
                'cameras': [{'node': '2', 'fov': 60, 'aspect': 1.6}],
            },
            'materials': {'Plate': {'texture': 'FixtureHairSceneMotion', 'two_sided': True,
                                    'uv_tile': [1, 1], 'uv_motion': [.4, 0, 0, 0]}},
        }})
    tab.route('**/api/gallery_scene?*', game_scene)
    unmapped_reads=[]
    def original_material(route):
        if 'game_rel=null' in route.request.url:
            unmapped_reads.append(route.request.url)
            return route.fulfill(json={'ok':False,'error':'Unknown slots have no material asset'})
        original_hair = {**hair, 'textures':{**hair['textures'], 'ShadowColor(UV1)':'FixtureHairShadowOriginal'}}
        if 'MI_Body' in route.request.url:
            return route.fulfill(json={'ok':True,'colors':[{'name':'Tint','rgba':[.05,.4,.8,1]},
                {'name':'ExtraSpecularTint','rgba':[.85,.65,0,1]}],
                'scalars':[{'name':'ExtraSpecularRoughness','value':.75},{'name':'NormalIntensity','value':.63}],
                'game_rel':body_material['game_rel'],'surface':{'parent':'M_Cloth','blend_mode':'BLEND_Opaque'},
                'textures':{'Normal':'FixtureHairNormal','ORM':'FixtureHairSpecular'}})
        return route.fulfill(json={'ok':True,'colors':[{'name':'Tint','rgba':[.05,.4,.8,1]}],'scalars':[],'textures':{},
                                   **(original_hair if 'MI_Hair_01' in route.request.url else edge if 'MI_Hair_02' in route.request.url else {})})
    tab.route('**/api/material_original?*', original_material)
    tab.route('**/api/material_params?*', lambda route: route.fulfill(json={'ok':True,
        'colors':[{'name':'Tint','rgba':[.6,.2,.15,1]}],'scalars':[]}))
    tab.route('**/api/dye_info?*', lambda route: route.fulfill(json={'dyeable':False}))
    tab.route('**/api/browse_material_dirs?*', lambda route: route.fulfill(json={'dirs':[]}))
    overlay = BytesIO(); Image.new('RGB',(64,64),(50,173,230)).save(overlay,'PNG')
    tab.route('**/api/dye_overlay?*', lambda route: route.fulfill(body=overlay.getvalue(),content_type='image/png'))
    tab.route('**/api/dye_texture?*', lambda route: route.fulfill(body=overlay.getvalue(),content_type='image/png'))
    hair_images = {}
    for name, colour in [('Normal',(164,100,0)),('OriginalNormal',(83,172,0)),('Shadow',(32,130,230)),('ShadowOriginal',(230,60,24)),('Base',(255,255,255)),('Mask',(255,255,255)),('Specular',(60,80,110)),('Shine',(180,180,180)),('Noise',(150,150,150)),('Shift',(125,125,125))]:
        data = BytesIO(); Image.new('RGB',(16,16),colour).save(data,'PNG')
        hair_images['FixtureHair'+name] = data.getvalue()
    motion_image = Image.new('RGB', (32, 16), (230, 60, 24))
    motion_image.paste((30, 50, 220), (16, 0, 32, 16))
    motion_png = BytesIO()
    motion_image.save(motion_png, 'PNG')
    hair_images['FixtureHairSceneMotion'] = motion_png.getvalue()
    def hair_texture(route):
        params = parse_qs(urlsplit(route.request.url).query)
        path = params['game_rel'][0]
        if path == 'FixtureHairNormal' and params.get('original') == ['1']:
            path = 'FixtureHairOriginalNormal'
        body = hair_images[path]
        route.fulfill(body=body,content_type='image/png')
    tab.route('**/api/texture_png?*FixtureHair*', hair_texture)
    try:
        tab.emulate_media(reduced_motion='no-preference')
        tab.goto(url); tab.wait_for_function('window.__inspection && window.atelierProject?.()')
        tab.evaluate("document.getElementById('settings-motion').value='full';document.getElementById('settings-motion').dispatchEvent(new Event('change'))")
        tab.wait_for_selector('#grid-area .card')
        tab.evaluate("AtelierViewport.open('1029001','Inspection fixtures — synthetic geometry')")
        open_model_tool(tab, 'material')
        tab.locator('#assembly-material-browse').click()
        tab.wait_for_selector('.vp-mat'); tab.wait_for_function("document.getElementById('viewport-loading').style.display==='none'")
        skin = tab.evaluate('url => __inspection.skinWeightFixture(url)', skin_weight_fixture())
        shifts = (1.5 * 130 / 255, 1.5, 0)
        assert all(abs(x - (-.9 + shift)) < 1e-6 for x, shift in zip(skin['vertices'], shifts)), skin
        assert all(count > 100 for count in skin['counts']), skin
        assert all(abs(x - (64 * (.25 + shift) - .5)) < 1 for x, shift in zip(skin['centres'], shifts)), skin
        checks.append('CPU positions and WebGL pixels use both glTF skin weight sets alongside a primary-only mesh sharing the material')
        def settings():
            if not tab.locator('#viewport-settings-menu').evaluate('el=>el.open'):
                tab.locator('#viewport-settings-menu > summary').click()
        def models():
            if not tab.locator('#viewport-model-menu').evaluate('el=>el.open'):
                tab.locator('#viewport-model-menu > summary').click()
        assert tab.evaluate('__inspection.state().visible') == [True,False]
        assert tab.evaluate('__inspection.state().loaded') == [True,False]
        assert len(tab.evaluate('__inspection.decoded'))==1,'Hidden forms must not delay the first material batch'
        assert tab.evaluate('__inspection.state().unmappedMap'),'An unmapped section must retain its decoded texture'
        expect(tab.locator('#viewport-status')).to_have_text('Materials ready',timeout=15000)
        studio_rig = tab.evaluate('__inspection.studioRig()')
        assert studio_rig == {
            'lighting':'studio','exposure':1,'environment':.43,'bloom':0,
            'directions':[[True,1.7,1.32,1.55,2.36],[True,.45,-1.6,.72,.56],[True,.85,1.2,.55,-1.45]]
        }, studio_rig
        def rig_difference(row):
            return max(abs(a-b) for abc,xyz in zip(row['dut'], row['fixed']) for a,b in zip(abc,xyz))
        sample = tab.evaluate('__inspection.viewLights()')
        assert sample['angle'] > .1 and sample['start'] == sample['rig'] and rig_difference(sample) < 1e-6, sample
        tab.locator('#viewport-lighting').select_option('studio-fixed',force=True)
        fixed = tab.evaluate('__inspection.viewLights()')
        assert fixed['rig'] == {
            'lighting':'studio-fixed','exposure':1,'environment':.45,'bloom':0,
            'directions':[[True,1.58,.9,1.65,2.25],[True,.80,-1.45,.65,-1.85],[True,.42,1.35,.8,-1.7]]
        } and rig_difference(fixed) > .1, fixed
        tab.locator('#viewport-lighting').select_option('studio',force=True)
        assert tab.evaluate('__inspection.viewLights()').get('rig') == studio_rig
        expect(tab.locator('#viewport-face')).to_have_attribute('hidden','')
        checks.append('Studio follows the camera during the draw only. Fixed Studio keeps the prior world lights. A body without eyes has no face shortcut.')
        cosmic = tab.evaluate('__inspection.cosmicInputs()')
        assert cosmic['roles'] == {'basecolor':'Fabric', 'emissive':'Universe'}, cosmic
        assert abs(cosmic['opacity'] - .8075) < 1e-6 and not cosmic['depthWrite'] and cosmic['glow'] > 0, cosmic
        assert cosmic['unrelated'] is None, cosmic
        assert cosmic['jewels'] == {'basecolor':'OrbStars', 'emissive':'Universe'}, cosmic
        checks.append('Cosmic materials read the authored nebula and fabric, with independent cape opacity')
        assert tab.evaluate('__inspection.hairOutline()') == {'transparent':False, 'visible':True}, 'The outline must follow visible strands and skip masked pixels'
        expected_hair = {'mask':True,'clip':.25,'packed':True,'normalScale':[.4,-.4],'shadowUV':1}
        assert tab.evaluate('__inspection.hairSurface()') == expected_hair, 'Studio must use the hair normal strength and its second-UV shadow texture by default'
        def surface_detail(enabled):
            button = tab.locator('#viewport-pbr')
            button.evaluate('el => el.click()')
            expect(button).to_have_attribute('aria-pressed', str(enabled).lower())
            if enabled:
                expect(button).to_have_attribute('aria-description', 'Surface detail active', timeout=15000)

        edited_detail = dict(packed=True, rg=[164, 100], scale=[.46, -.46], orm=True, metal=0)
        stock_detail = dict(packed=True, rg=[83, 172], scale=[.63, -.63], orm=True, metal=1)
        no_detail = dict(packed=False, rg=[], scale=[], orm=False, metal=None)
        tab.evaluate('__inspection.clothFixture(true)')
        surface_detail(True)
        assert tab.evaluate('__inspection.clothDetail()') == edited_detail
        tab.evaluate("document.getElementById('viewport-original').click()")
        expect(tab.locator('#viewport-original')).to_have_attribute('aria-pressed','true')
        assert tab.evaluate('__inspection.clothDetail()') == stock_detail
        surface_detail(False)
        assert tab.evaluate('__inspection.clothDetail()') == no_detail
        surface_detail(True)
        assert tab.evaluate('__inspection.clothDetail()') == stock_detail
        tab.evaluate("document.getElementById('viewport-edited').click()")
        assert tab.evaluate('__inspection.clothDetail()') == edited_detail
        surface_detail(False)
        assert tab.evaluate('__inspection.clothDetail()') == no_detail
        tab.evaluate('__inspection.clothFixture(false)')
        tab.evaluate("document.getElementById('viewport-original').click()")
        expect(tab.locator('#viewport-original')).to_have_attribute('aria-pressed','true')
        checks.append('Optional surface detail keeps Original and Edited normals and ORM independent in both toggle orders')
        assert tab.evaluate('__inspection.hairSurface()') == expected_hair, 'Original hair must get the same surface treatment'
        tab.locator('#viewport-lighting').select_option('flat',force=True)
        pixels = tab.evaluate('__inspection.hairPixels()')
        assert all(r > b+12 for r,g,b in pixels), f'Original hair must use the original shadow colour on both sections: {pixels}'
        tab.evaluate("document.getElementById('viewport-edited').click()")
        pixels = tab.evaluate('__inspection.hairPixels()')
        assert all(b > r+14 for r,g,b in pixels), f'Both mapped hair and companion cards must retain the RGB shadow colour: {pixels}'
        tab.locator('#viewport-lighting').select_option('hero-gallery',force=True)
        expect(tab.locator('#viewport-backdrop')).to_have_value('game')
        expect(tab.locator('.vp-game-backdrop')).to_be_visible()
        assert stage_requests == ['1029001']
        assert tab.locator('.vp-game-backdrop').evaluate('el => el.getContext("2d").getImageData(el.width/2, el.height/2, 1, 1).data[0]') > 200
        expect(tab.locator('#viewport-stage')).to_have_attribute('data-game-scene', 'Maps/Lobby/TestStage')
        expect(tab.locator('#viewport-stage')).to_have_attribute('data-game-scene-meshes', '1')
        expect(tab.locator('#viewport-stage')).to_have_attribute('data-game-scene-motion', '1')
        assert scene_requests == [('1029001', '0')]
        stage_pixel = tab.evaluate('__inspection.stagePixel()')
        assert max(stage_pixel[0], stage_pixel[2]) >= 120 and stage_pixel[3] == 255, stage_pixel
        tab.wait_for_function('async r => Math.abs((await __inspection.stagePixel())[0] - r) > 60', arg=stage_pixel[0], timeout=5000)
        tab.evaluate('__inspection.hairPixels()')
        assert tab.evaluate('__inspection.galleryHairContour()') == [True,False], 'The ink pass must leave hair cutouts clear'
        assert not errors, errors
        preview_id = gallery_loads.get('/api/gallery_scene')
        assert preview_id and gallery_loads == {
            '/api/gallery_scene': preview_id, '/api/gallery_stage': preview_id, '/api/texture_png': preview_id,
        }, gallery_loads
        with tab.expect_request(lambda request: urlsplit(request.url).path == '/api/viewport_cancel'
                                and request.post_data_json == {'id': preview_id}):
            tab.locator('#viewport-lighting').select_option('studio',force=True)
        expect(tab.locator('.vp-game-backdrop')).to_have_count(0)
        assert tab.locator('#viewport-stage').get_attribute('data-game-scene') is None
        checks.append('Hero Gallery loads the selected scene and cancels its archive requests when leaving')
        checks.append('Edited and Original render authored hair masks, DirectX normal strength and the second UV shadow texture')
        assert tab.evaluate("__inspection.canon('MI_1029001_10290_Body')===__inspection.canon('MI_1029100_10290_Body') && __inspection.canon('MI_1029001_10290_Body')!==__inspection.canon('MI_1029001_10291_Body')")
        open_model_tool(tab, 'material')
        assert tab.locator('#viewport-material-editor').is_hidden()
        assert not tab.locator('#viewport-box input[type=color]:visible').count()
        tab.locator('.vp-material-select').first.click()
        assert tab.locator('#viewport-material-editor').is_visible()
        assert not tab.locator('.vp-advanced').evaluate('el=>el.open')
        hex_input=tab.locator('#viewport-material-editor .vp-hex').first
        hex_input.fill('#70459B'); hex_input.press('Tab')
        assert not tab.locator('#viewport-mat-save').is_disabled()
        assert tab.locator('.vp-saved-hex').first.inner_text() != hex_input.input_value()
        tab.locator('.vp-revert-material').click()
        assert tab.locator('#viewport-mat-save').is_disabled()
        tab.locator('.vp-editor-dismiss').click()
        assert tab.locator('#viewport-material-editor').is_hidden()
        tab.locator('.vp-material-select').filter(has_text='Hair').click()
        parts=tab.get_by_label('Material part',exact=True)
        assert parts.locator('option').count()==2
        first_part=parts.input_value()
        tab.locator('#viewport-material-editor input[type=color]').first.fill('#00FF00')
        parts.select_option(index=1)
        assert not tab.locator('#viewport-mat-save').is_disabled() and tab.locator('.vp-revert-material').is_disabled()
        tab.get_by_label('Material part',exact=True).select_option(first_part)
        assert tab.locator('#viewport-material-editor .vp-hex').first.input_value()=='#00FF00'
        tab.locator('.vp-revert-material').click();tab.locator('.vp-editor-dismiss').click()
        assert tab.locator('#viewport-mat-save').is_disabled()
        checks.append('Related material parts share one clean group; the part picker preserves per-part drafts and restores the correct saved values')
        tab.locator('#viewport-material-search').fill('no such material')
        assert tab.locator('#viewport-material-no-results').is_visible()
        tab.locator('#viewport-material-search').fill('')
        tab.locator('.vp-material-select').filter(has_text='Body').click()
        tab.locator('#viewport-material-editor input[type=color]').first.fill('#70459B')
        drafts=tab.evaluate('__inspection.state().drafts')
        models(); tab.locator('#viewport-model-choice').select_option('1')
        tab.wait_for_function('__inspection.state().visible[1] && !document.getElementById("viewport-model-choice").disabled')
        assert tab.evaluate('__inspection.state().visible') == [False,True]
        assert len(tab.evaluate('__inspection.decoded'))==2
        assert tab.evaluate('__inspection.state().drafts')==drafts,'Loading a second form must preserve unsaved recolours'
        models(); tab.locator('#viewport-model-choice').select_option('0')
        tab.wait_for_function('__inspection.state().visible[0] && !document.getElementById("viewport-model-choice").disabled')
        open_model_tool(tab, 'material')
        tab.locator('.vp-material-select').filter(has_text='Body').click()
        assert tab.locator('#viewport-material-editor .vp-hex').first.input_value()=='#70459B'
        tab.locator('.vp-revert-material').click()
        checks.append('Hidden forms decode only when selected; their materials append without losing recolour drafts, and switching back reuses decoded geometry')
        models(); tab.locator('#viewport-model-choice').select_option('all')
        tab.wait_for_function('__inspection.state().visible.every(Boolean) && !document.getElementById("viewport-model-choice").disabled')
        assert tab.evaluate('__inspection.state().visible') == [True,True]
        settings(); tab.keyboard.press('Escape')
        assert tab.locator('#viewport-overlay').is_visible() and not tab.locator('#viewport-settings-menu').evaluate('el=>el.open')
        checks.append('Studio opens with one mesh and no editing controls; selection, hex colour, saved/current swatches, material revert, search, model switching and menu Escape work')
        for theme in ('dark','light'):
            tab.evaluate('(theme)=>document.documentElement.dataset.theme=theme', theme)
            for width,height in ((1024,768),(1400,900),(1920,1080)):
                tab.set_viewport_size({'width':width,'height':height}); tab.wait_for_timeout(150)
                settings()
                for view in ('front','right','top','perspective'):
                    tab.locator('#viewport-view').select_option(view)
                    assert tab.evaluate('__inspection.fits()'), (theme,width,view)
                assert tab.locator('#viewport-box').evaluate('(el)=>el.scrollWidth===el.clientWidth')
                tab.keyboard.press('Escape')
                assert tab.evaluate("""() => {
                  const a=document.getElementById('viewport-tools').getBoundingClientRect(),b=document.getElementById('viewport-canvas').getBoundingClientRect();
                  return b.right<=a.left+1 && !document.getElementById('viewport-inspect-tools').getClientRects().length;
                }"""), (theme,width,'overlapping stage controls')
                tab.screenshot(path=str(report/f'viewer-{theme}-{width}.png'))
        checks.append('Inspection toolbar fits both themes at three sizes; wide geometry stays framed in all camera presets')
        for width,height in ((800,700),(680,900)):
            tab.set_viewport_size({'width':width,'height':height});tab.wait_for_timeout(120)
            assert tab.locator('#viewport-box').evaluate('el=>el.scrollWidth===el.clientWidth')
            settings()
            assert tab.locator('#viewport-settings-menu .vp-popover').evaluate('el=>{const r=el.getBoundingClientRect();return r.left>=0&&r.right<=innerWidth&&r.bottom<=innerHeight;}')
            grid = tab.locator('#viewport-grid')
            pressed = grid.get_attribute('aria-pressed')
            grid.click()
            assert grid.get_attribute('aria-pressed') != pressed
            grid.click()
            tab.keyboard.press('Escape')
            tab.screenshot(path=str(report/f'viewer-compact-{width}.png'))
        checks.append('Studio adapts to narrow and short windows with reachable settings and no horizontal overflow')
        for width, height in ((536, 281), (429, 225)):
            tab.set_viewport_size({'width': width, 'height': height})
            # Fractional device pixels can clip a small fraction of a button's border.
            expect(tab.locator('#viewport-close')).to_be_in_viewport(ratio=.99)
            tab.locator('#viewport-close').click(trial=True)
            expect(tab.locator('#viewport-fit')).to_be_hidden()
            expect(tab.locator('#viewport-canvas')).to_be_in_viewport()
            for selector in ('#viewport-settings-menu', '#viewport-model-menu'):
                menu = tab.locator(selector)
                menu.locator('summary').first.click()
                expect(menu.locator('.vp-popover')).to_be_in_viewport(ratio=.99)
                tab.keyboard.press('Escape')
                expect(menu.locator('summary').first).to_be_focused()
        # At high zoom, the last rail item scrolls into sight. Its column
        # stays anchored to the work area independently of that scroll.
        model_menu = tab.locator('#viewport-model-menu')
        model_trigger = model_menu.locator('summary').first
        model_panel = model_menu.locator('.vp-popover')
        model_trigger.press('Enter')
        expect(model_panel).to_be_in_viewport(ratio=.99)
        assert model_panel.evaluate("""panel => {
          const rail = document.getElementById('viewport-tools').getBoundingClientRect();
          const r = panel.getBoundingClientRect();
          return Math.abs(rail.left - r.right) < 1 && Math.abs(rail.top - r.top) < 1;
        }""")
        tab.keyboard.press('Tab')
        expect(model_menu.locator('#viewport-model-choice')).to_be_focused()
        tab.keyboard.press('Escape')
        expect(model_trigger).to_be_focused()
        expect(model_panel).to_be_hidden()
        fallback = tab.add_style_tag(
            content='#viewport-box #viewport-tools :is(summary,button) { font-family:monospace; letter-spacing:.75px; }')
        try:
            for selector in ('[data-studio-open="material"]', '#viewport-settings-menu > summary',
                             '#viewport-capture-menu > summary', '#viewport-model-menu > summary', '#viewport-close'):
                control = tab.locator(selector)
                control.scroll_into_view_if_needed()
                expect(control).to_be_in_viewport(ratio=.99)
                assert control.evaluate('el => el.scrollWidth <= el.clientWidth + 1')
        finally:
            fallback.evaluate('el => el.remove()')
        checks.append('At high zoom the rail scrolls without moving the panel, retains focus and fits fallback fonts')
        tab.set_viewport_size({'width':1400,'height':900})
        models(); tab.locator('#viewport-obj-section > summary').click()
        tab.locator('.vp-solo').first.click()
        assert tab.evaluate('__inspection.state().visible') == [True,False]
        tab.locator('.vp-solo').first.click()
        assert tab.evaluate('__inspection.state().visible') == [True,True]
        for cb in tab.locator('.vp-obj input').all(): cb.uncheck()
        assert tab.locator('#viewport-hidden').is_visible()
        tab.locator('#viewport-show-hidden').click()
        assert tab.evaluate('__inspection.state().visible') == [True,True]
        checks.append('Solo restores prior visibility; all-hidden state offers recovery and updates triangle counts')
        baseline = tab.evaluate('__inspection.state().materials')
        settings()
        for lighting in ('flat','emissive','studio'):
            tab.locator('#viewport-lighting').select_option(lighting)
            tab.wait_for_timeout(60)
        assert tab.evaluate('__inspection.studioRig()') == studio_rig, 'Studio must restore its initial rig'
        checks.append('Studio uses the same lobby-inspired rig on open and mode reset without enabling bloom')
        tab.locator('#viewport-canvas').focus(); tab.keyboard.press('w'); tab.keyboard.press('g'); tab.keyboard.press('1')
        assert tab.locator('#viewport-wireframe').get_attribute('aria-pressed') == 'true'
        assert tab.locator('#viewport-view').input_value() == 'front'
        tab.keyboard.press('w'); tab.keyboard.press('g')
        tab.wait_for_function('!__inspection.presentation().moving')
        start_target=tab.evaluate('__inspection.state().target')
        tab.keyboard.press('ArrowRight')
        tab.wait_for_function('start => JSON.stringify(__inspection.state().target) !== JSON.stringify(start)',arg=start_target)
        start_position=tab.evaluate('__inspection.state().position')
        tab.keyboard.press('Shift+ArrowRight')
        tab.wait_for_function('start => JSON.stringify(__inspection.state().position) !== JSON.stringify(start)',arg=start_position)
        tab.evaluate("__inspection.pick('MI_Body',false)")
        from editor_improvements_browser_checks import hold_choice_motion, assert_choice_motion
        hold_choice_motion(tab)
        for mode in ('original','wipe','edited'):
            settings()
            tab.locator('#viewport-'+mode).click()
            tab.wait_for_function('(mode)=>document.getElementById("viewport-"+mode).getAttribute("aria-pressed")==="true"',arg=mode)
            if mode=='wipe':
                proof=tab.locator('#viewport-proof')
                expect(proof).to_contain_text('Material values · Body')
                expect(proof).to_contain_text('Tint RGBA 0.05, 0.4, 0.8, 1 → RGBA 0.6, 0.2, 0.15, 1')
                assert proof.evaluate("el => !el.closest('#viewport-stage')")
                extra = proof.get_by_role('list', name='Additional changed values, original to edited', include_hidden=True)
                more = proof.get_by_role('button', name='Show 1 more changed value', exact=True)
                expect(more).to_have_attribute('aria-expanded', 'false')
                expect(extra).to_be_hidden()
                assert_choice_motion(tab, '#viewport-wipe-line')
                tab.locator('#viewport-wipe-range').fill('25')
                assert tab.evaluate("__choices[0].playState === 'idle'")
                tab.evaluate('__resumeChoices()')
                more.focus()
                tab.keyboard.press('Enter')
                fewer = proof.get_by_role('button', name='Show fewer changed values')
                expect(fewer).to_be_focused()
                expect(fewer).to_have_attribute('aria-expanded', 'true')
                expect(extra).to_contain_text('ExtraSpecularRoughness 0.75 → 0.25')
                assert tab.locator('#viewport-wipe-range').input_value() == '25'
                tab.evaluate('__inspection.proofScalar(.125)')
                expect(extra).to_contain_text('ExtraSpecularRoughness 0.75 → 0.125')
                expect(fewer).to_be_focused()
                expect(fewer).to_have_attribute('aria-expanded', 'true')
                tab.evaluate('__inspection.proofScalar(.25)')
                tab.set_viewport_size({'width':700, 'height':510})
                expect(fewer).to_be_in_viewport()
                expect(extra).to_be_in_viewport()
                assert proof.evaluate('el=>el.scrollWidth===el.clientWidth')
                tab.screenshot(path=str(report/'viewer-comparison-expanded-compact.png'))
                assert tab.locator('#viewport-box').evaluate('el=>el.scrollWidth===el.clientWidth')
                tab.set_viewport_size({'width':1400, 'height':900})
                tab.keyboard.press('Space')
                expect(more).to_be_focused()
                expect(extra).to_be_hidden()
                tab.keyboard.press('Space')
                expect(extra).to_be_visible()
                tab.evaluate("__inspection.pick('MI_Cape',false)")
                expect(proof).to_contain_text('Material values · Cape')
                expect(fewer).to_have_count(0)
                tab.evaluate("__inspection.pick('MI_Body',false)")
                expect(more).to_have_attribute('aria-expanded', 'false')
                expect(extra).to_be_hidden()
                checks.append('Compare reveals real additional values by keyboard, preserves focus and wipe across a same-part refresh, resets on changed part, and fits compact')
                tab.locator('#viewport-wipe-range').fill('25')
                tab.locator('#viewport-wipe-range').focus()
                tab.keyboard.press('ArrowRight')
                assert int(tab.locator('#viewport-wipe-range').input_value()) > 25
                line=tab.locator('#viewport-wipe-line').bounding_box(); stage=tab.locator('#viewport-stage').bounding_box()
                tab.mouse.move(line['x']+10,line['y']+80); tab.mouse.down()
                tab.mouse.move(stage['x']+stage['width']*.65,line['y']+80); tab.mouse.up()
                assert 63 <= int(tab.locator('#viewport-wipe-range').input_value()) <= 67
                tab.screenshot(path=str(report/'viewer-comparison.png'))
        expect(tab.locator('#viewport-proof')).to_be_hidden()
        assert baseline == tab.evaluate('__inspection.state().materials')
        assert not unmapped_reads,'Original comparison must preserve unknown slots without requesting a null asset'
        settings()
        tab.locator('#viewport-regions').click()
        tab.wait_for_function("document.getElementById('viewport-regions').getAttribute('aria-pressed')==='true'")
        tab.screenshot(path=str(report/'viewer-regions.png'))
        tab.locator('#viewport-regions').click()
        assert baseline == tab.evaluate('__inspection.state().materials')
        checks.append('Lighting, keyboard controls, wireframe, Original/Edited, wipe and dye overlays leave editable materials intact')
        point=tab.evaluate('__inspection.point()'); tab.mouse.move(point['x'],point['y'])
        tab.keyboard.press('Escape'); point=tab.evaluate('__inspection.point()'); tab.mouse.move(point['x'],point['y'])
        tab.wait_for_selector('#viewport-hover:not([hidden])')
        assert 'Body' in tab.locator('#viewport-hover').inner_text()
        tab.wait_for_function('!__inspection.state().animating')
        burst = tab.evaluate('__inspection.hoverBurst', point)
        assert burst['synchronous'] == 0 and burst['picks'] == burst['picksAfterLeave'] == 1, burst
        assert burst['hintHidden'] and abs(burst['lastNdc'] - burst['expectedNdc']) < .0001, burst
        assert burst['draws'] == 0, burst
        posed = tab.evaluate('__inspection.posedPicking()')
        assert posed.pop('initialCost') == 3 and posed.pop('stationaryCost') == 0, posed
        assert all(posed.values()), posed
        (report / 'viewer-hover-metrics.json').write_text(json.dumps(burst, indent=2), encoding='utf-8')
        checks.append('256 same-frame mouse moves become one latest-position raycast, unchanged hover causes no draws, and stationary rig vertices are reused without stale pose/UV hits')
        tab.mouse.click(point['x'],point['y'])
        assert tab.locator('.vp-mat.is-picked').get_attribute('data-material') == 'MI_Body'
        assert not tab.locator('#material-overlay.active').count()
        # Opening Colours moves the canvas. Double-click the visible body
        # in its new position after the panel has taken its share of the width.
        tab.wait_for_function("!__inspection.state().animating && Math.abs(__inspection.state().aspect - document.querySelector('#viewport-canvas').clientWidth / document.querySelector('#viewport-canvas').clientHeight) < 1e-6")
        point = tab.evaluate('__inspection.point()')
        before_focus=tab.evaluate('__inspection.state().position')
        tab.mouse.dblclick(point['x'],point['y'])
        tab.wait_for_function('!__inspection.presentation().moving')
        assert before_focus != tab.evaluate('__inspection.state().position')
        orbit_before = tab.evaluate('__inspection.state().position')
        point = tab.evaluate('__inspection.point()')
        tab.mouse.move(point['x'], point['y'])
        tab.mouse.down()
        tab.mouse.move(point['x'] + 35, point['y'] + 20, steps=5)
        tab.mouse.up()
        assert orbit_before != tab.evaluate('__inspection.state().position')
        assert tab.locator('.vp-mat.is-picked').get_attribute('data-material') == 'MI_Body'
        tab.locator('.vp-advanced > summary').click()
        tab.locator('.vp-material-edit').click()
        tab.wait_for_selector('#material-overlay.active')
        assert tab.locator('#mat-title').inner_text() == 'Body'
        assert tab.locator('#mat-sub').inner_text().endswith('/MI_Body')
        tab.locator('#mat-close').click()
        tab.wait_for_selector('#viewport-overlay.active')
        checks.append('Hover outlines the material; click selects it immediately, double-click frames the part, and Edit opens its existing editor')
        tab.wait_for_timeout(250)
        tab.mouse.move(0,0)
        assert tab.locator('#viewport-axes line').count()==3
        axes=tab.locator('#viewport-axes').inner_html()
        settings()
        tab.locator('#viewport-view').select_option('right')
        tab.wait_for_function("before => document.getElementById('viewport-axes').innerHTML !== before", arg=axes)
        tab.locator('#viewport-view').select_option('perspective')
        # Software rendering can skip the brief intermediate states between Playwright polls.
        transition = tab.evaluate("""() => __inspection.withFrameClock(frame => {
          __inspection.tint([.1,.8,.2]);
          frame();
          const tintMiddle = frame(75);
          const tintEnd = frame(75);
          __inspection.swapMap([255,0,0]);
          frame();
          __inspection.swapMap([0,0,255]);
          frame();
          const mapMiddle = frame(110);
          const mapEnd = frame(110);
          return {tintMiddle, tintEnd, mapMiddle, mapEnd};
        })""")
        tint = [.1,.8,.2]
        assert any(c['name'] == 'MI_Body' and c['target'] == tint and .2 < c['shown'][1] < .8
                   for c in transition['tintMiddle']), transition['tintMiddle']
        assert any(c['name'] == 'MI_Body' and c['target'] == tint and c['shown'] == tint
                   for c in transition['tintEnd']), transition['tintEnd']
        assert any(c['name'] == 'MI_Body' and 0 < c['mapMix'] < 1
                   for c in transition['mapMiddle']), transition['mapMiddle']
        assert all(c['mapMix'] == 1 for c in transition['mapEnd']), transition['mapEnd']
        tab.evaluate('__inspection.clearMaps();__inspection.tint([.6,.2,.15])');tab.wait_for_timeout(180)
        checks.append('Linear color and replacement-texture blends settle at exact target values; orientation axes follow camera presets')
        chips=tab.evaluate('__inspection.chips()')
        assert chips['initial']!='rgb(184, 184, 192)' and chips['initial']!=chips['changed'],chips
        checks.append('Material chips show dye-region colours when no base tint exists and follow live edits')
        assert tab.locator('#viewport-bloom').get_attribute('aria-pressed')=='false'
        tab.evaluate('__inspection.glow(3)');tab.wait_for_timeout(180)
        before_bloom=tab.locator('#viewport-canvas').screenshot()
        bloom_toggle = tab.locator('#viewport-bloom')
        # The targets are allocated by the next rendered frame, not by the click.
        # Under packaged WebView rendering that frame need not arrive within 100 ms.
        expect(tab.locator('#viewport-regions')).to_have_attribute('aria-pressed', 'false')
        expect(tab.locator('#viewport-lighting')).to_have_value('studio')
        bloom_toggle.click()
        expect(bloom_toggle).to_have_attribute('aria-pressed', 'true')
        tab.wait_for_function('__inspection.presentation().targets === 3')
        with_bloom=tab.locator('#viewport-canvas').screenshot()
        assert before_bloom != with_bloom
        tab.screenshot(path=str(report/'viewer-bloom.png'))
        tab.locator('#viewport-bloom').click()
        assert tab.evaluate('__inspection.presentation().targets')==0
        tab.evaluate('__inspection.glow(0)')
        tab.locator('#viewport-backdrop').select_option('solid')
        tab.locator('#viewport-backdrop-color').fill('#304050')
        assert tab.locator('#viewport-stage').evaluate('el=>getComputedStyle(el).backgroundColor')=='rgb(48, 64, 80)'
        assert tab.locator('#viewport-canvas').evaluate('el=>getComputedStyle(el).backgroundColor')=='rgba(0, 0, 0, 0)'
        tab.locator('#viewport-backdrop').select_option('checker')
        tab.locator('#viewport-grid').click()
        tab.locator('#viewport-capture-menu summary').click()
        save_download(lambda:tab.locator('#viewport-poster').click(),report/'viewer-transparent.png')
        tab.wait_for_function('document.getElementById("viewport-capture-cancel").hidden')
        with Image.open(report/'viewer-transparent.png') as image:
            assert image.mode=='RGBA' and image.getpixel((0,0))[3]==0
        settings();tab.locator('#viewport-grid').click();tab.locator('#viewport-backdrop').select_option('gradient')
        checks.append('Optional bloom changes real rendered pixels and releases all targets when disabled; solid and transparent backdrops export correctly')
        tab.evaluate("document.getElementById('settings-motion').value='off';document.getElementById('settings-motion').dispatchEvent(new Event('change'));__inspection.tint([.2,.3,.4])")
        tab.locator('#viewport-fit').click();tab.wait_for_timeout(50)
        assert not tab.evaluate('__inspection.presentation().moving')
        state=tab.evaluate('__inspection.presentation().colors.find(c=>c.name==="MI_Body")')
        assert state['shown']==[.2,.3,.4],state
        tab.evaluate("document.getElementById('settings-motion').value='full';document.getElementById('settings-motion').dispatchEvent(new Event('change'));__inspection.tint([.6,.2,.15])")
        tab.wait_for_timeout(180)
        checks.append('Forced reduced motion settles camera, color and texture presentation immediately without altering editable parameter data')
        tab.locator('#viewport-expand').click()
        tab.wait_for_timeout(150)
        assert tab.locator('#viewport-box').evaluate('(el)=>el.clientWidth>innerWidth-30')
        tab.locator('#viewport-expand').click()
        settings()
        tab.locator('#viewport-view').select_option('perspective')
        tab.locator('#viewport-capture-menu summary').click()
        tab.locator('#viewport-capture-name').fill('Inspection showcase')
        saved = tab.evaluate('__inspection.state()')
        save_download(lambda:tab.locator('#viewport-poster').click(),report/'viewer-poster.png')
        tab.wait_for_function("document.getElementById('viewport-capture-cancel').hidden")
        with Image.open(report/'viewer-poster.png') as image: assert image.size == (1400,1520)
        after = tab.evaluate('__inspection.state()')
        (report/'capture-camera-restore.json').write_text(json.dumps({'before':saved,'after':after},indent=2),encoding='utf-8')
        assert same_vector(after['position'],saved['position']) and same_vector(after['target'],saved['target']), (saved['position'],after['position'],saved['target'],after['target'])
        tab.locator('#viewport-capture-menu summary').click()
        save_download(lambda:tab.locator('#viewport-turntable').click(),report/'viewer-turntable.webp')
        tab.wait_for_function("document.getElementById('viewport-capture-cancel').hidden")
        with Image.open(report/'viewer-turntable.webp') as image:
            assert image.size == (720,800) and image.n_frames > 1, (image.size,image.n_frames)
        assert same_vector(tab.evaluate('__inspection.state().position'),saved['position'])
        checks.append('Poster PNG and animated WebP download through the real encoder and restore camera position and controls')
        tab.locator('#viewport-capture-menu summary').click(); tab.locator('#viewport-turntable').click()
        tab.locator('#viewport-capture-cancel').click()
        tab.wait_for_function("document.getElementById('viewport-capture-cancel').hidden")
        assert same_vector(tab.evaluate('__inspection.state().position'),saved['position'])
        checks.append('Capture cancellation restores the camera and exits turntable rotation')
        tab.evaluate('()=>{window.originalPosterEncoder=HTMLCanvasElement.prototype.toBlob;HTMLCanvasElement.prototype.toBlob=callback=>callback(null);}')
        try:
            tab.locator('#viewport-capture-menu summary').click()
            tab.locator('#viewport-poster').click()
            tab.wait_for_selector('#viewport-status[data-kind="error"]')
            assert tab.locator('#viewport-status').text_content() == 'Poster could not be created. Image encoding failed'
            assert tab.locator('#viewport-foot .vp-status-icon[data-outcome="error"]').is_visible()
            assert tab.locator('#viewport-save-feedback').is_hidden()
            assert same_vector(tab.evaluate('__inspection.state().position'),saved['position'])
        finally:
            tab.evaluate('HTMLCanvasElement.prototype.toBlob=window.originalPosterEncoder;delete window.originalPosterEncoder')
        checks.append('A failed capture keeps its error message and icon and restores the camera')
        if real_mesh:
            tab.route('**/api/model_gltf?*',lambda route:route.fulfill(body=real_mesh.read_bytes(),content_type='model/gltf-binary'))
            tab.evaluate('__inspection.useNative()')
            for index in range(3):
                tab.evaluate("AtelierViewport.openMesh('Characters/1029/1029100/Meshes/10291/SK_10291_1029100','Decoded game model')")
                tab.wait_for_function("document.getElementById('viewport-loading').style.display==='none'")
                if index==0: tab.screenshot(path=str(report/'viewer-real-model.png'))
                if index==0 and real_idle:
                    idle=json.loads(real_idle.read_text(encoding='utf-8'))
                    rest_height=tab.evaluate('__inspection.height()')
                    tab.route('**/api/idle_animations?*',lambda route:route.fulfill(json={'ok':True,'animations':[{'label':'Standing idle (real game clip)','game_rel':'Characters/1029/Idle'}]}))
                    tab.route('**/api/idle_animation',lambda route:route.fulfill(json={'ok':True,**idle}))
                    tab.evaluate('__inspection.idle()')
                    tab.wait_for_function("document.getElementById('viewport-play').getAttribute('aria-pressed')==='true'")
                    first=tab.evaluate('__inspection.bones()')
                    tab.wait_for_timeout(400)
                    second=tab.evaluate('__inspection.bones()')
                    assert max(abs(a-b) for a,b in zip(first,second))>1e-5
                    assert .65 < tab.evaluate('__inspection.height()')/rest_height < 1.35
                    open_model_tool(tab, 'pose')
                    tab.locator('#viewport-play').click()
                    paused=tab.evaluate('__inspection.bones()'); tab.wait_for_timeout(200)
                    assert paused==tab.evaluate('__inspection.bones()')
                    tab.screenshot(path=str(report/'viewer-standing-idle.png'))
                    tab.locator('#viewport-animation').select_option('')
                    assert paused!=tab.evaluate('__inspection.bones()')
                    assert not tab.locator('#viewport-play').is_disabled()
                    tab.locator('#viewport-play').click()
                    # Rest clears the loaded clip. Play fetches it again before playback resumes.
                    tab.locator('#viewport-play[aria-pressed="true"]').wait_for(state='attached')
                    resumed=tab.evaluate('__inspection.bones()')
                    tab.wait_for_function('bones => __inspection.bones().some((v,i) => Math.abs(v-bones[i])>1e-5)', arg=resumed)
                    checks.append('Real standing idle moves the game skeleton; Pause freezes it and Rest pose restores it')
                tab.evaluate('AtelierViewport.close()')
                assert not tab.evaluate('__inspection.state().animating')
            checks.append('A real decoded game GLB renders and three close cycles stop the renderer')
        else: tab.evaluate('AtelierViewport.close()')
        assert not errors,errors
    finally:
        if not reuse_page: tab.close()
