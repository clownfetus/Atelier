// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { emittedSlot, prepareHairFit } from './mesh-fit-hair.js';
import { hasShadowUV } from './viewport-materials.js';
import { authoredMeshClip } from './viewport-animation.js';
import { fitRigAnchors, mountFitEvidence } from './mesh-fit-evidence.js';

export async function showMeshFit({ host, evidenceHost, scrub, readout, motion, rest, project, path, token, signal, preserved, materials = [], focusHair = false, hairMaterials, rigProof }) {
  const loader = new GLTFLoader();
  loader.setRequestHeader({'X-Atelier-Project':encodeURIComponent(project)});
  const renderer = new THREE.WebGLRenderer({antialias:true});
  renderer.setPixelRatio(Math.min(devicePixelRatio || 1, 1.5));
  renderer.setScissorTest(true);
  renderer.domElement.setAttribute('aria-label','Original and fitted replacement at the same camera angle');
  renderer.domElement.setAttribute('role','img');
  host.append(renderer.domElement);
  const camera = new THREE.PerspectiveCamera(34, 1, .001, 200);
  const controls = new OrbitControls(camera,renderer.domElement);
  if (!focusHair) renderer.domElement.title='Drag to orbit both views; scroll to zoom.';
  controls.enablePan = false;
  const clay = new THREE.MeshStandardMaterial({color:0xb5bec9,roughness:.85,side:THREE.DoubleSide});
  const retained = new THREE.MeshStandardMaterial({color:0x73b7a6,roughness:.85,side:THREE.DoubleSide});
  const kept = new Set(preserved.map(name=>name.toLowerCase()));
  const donorSurfaces = new Map();
  for (const row of materials) {
    donorSurfaces.set(row.slot,new THREE.MeshStandardMaterial({color:0x98adeb,roughness:.85,side:THREE.DoubleSide}));
  }
  let disposed = false, roots = [], scenes = [], mixers = [], observer, duration = 0, proofPose = null, clips = [], evidence;
  let colours;
  const previews = [];
  const rimShell = new THREE.MeshBasicMaterial({visible:false});
  const suffix = '?original=1&game_rel='+encodeURIComponent(path);
  let lastWidth=0,lastHeight=0, automaticFrame=true, frameBounds;
  controls.addEventListener('start',()=>{automaticFrame=false;});
  // Fit both projections into a half-width viewport. Keep a hand-adjusted
  // camera unchanged if the tool panel later opens, closes or resizes.
  function frameComparison() {
    if (!frameBounds || !automaticFrame || focusHair) return;
    const {x,y,z}=frameBounds.getSize(new THREE.Vector3());
    const halfHeight=Math.max((x+.13*z)/camera.aspect,y+.055*z)*.5;
    const distance=(halfHeight*1.12)/Math.tan(THREE.MathUtils.degToRad(camera.fov/2)) + (z+.13*x+.055*y)*.5;
    frameBounds.getCenter(controls.target);
    camera.position.copy(controls.target).addScaledVector(new THREE.Vector3(.13,.055,1),Math.max(.001,distance));
    controls.update();
  }
  const draw = () => {
    if (disposed || scenes.length !== 2) return;
    const width = host.clientWidth, height = host.clientHeight, half=Math.floor(width/2);
    if (!half || !height) return;
    if(width!==lastWidth||height!==lastHeight){
      lastWidth=width;lastHeight=height;renderer.setSize(width,height,false);
      camera.aspect = half/height;camera.updateProjectionMatrix();
      frameComparison();
    }
    for(let i=0;i<2;i++){
      renderer.setViewport(i*half,0,half,height);renderer.setScissor(i*half,0,half,height);
      renderer.render(scenes[i],camera);
    }
    evidence?.draw(width,height);
  };
  function free(root){
    const seen=new Set();
    root.traverse(node=>{
      for(const resource of [node.geometry,node.skeleton,...[].concat(node.material || [])]){
        if(!resource || seen.has(resource))continue;
        if(resource===clay || resource===retained || resource===rimShell || Array.from(donorSurfaces.values()).includes(resource))continue;
        seen.add(resource);
        if(resource.isMaterial)for(const value of Object.values(resource)){if(value?.isTexture && !seen.has(value)){seen.add(value);value.dispose();}}
        resource.dispose?.();
      }
    });
  }
  function dispose(){
    if(disposed)return;
    disposed=true;observer?.disconnect();evidence?.dispose();controls.dispose();renderer.dispose();renderer.forceContextLoss();
    for(const mixer of mixers){mixer.stopAllAction();mixer.uncacheRoot(mixer.getRoot());}
    roots.forEach(free);clay.dispose();retained.dispose();
    colours?.dispose();
    rimShell.dispose();
    for(const surface of donorSurfaces.values()){
      if (!focusHair) surface.map?.dispose();
      surface.dispose();
    }
    renderer.domElement.remove();
    scrub.oninput=null;rest.onclick=null;
  }
  signal.addEventListener('abort',dispose,{once:true});
  function setTime(value){
    if(disposed || !duration)return;
    value=Math.max(0,Math.min(duration,Number(value)||0));
    if(proofPose===null)mixers.forEach((m,i)=>m.clipAction(clips[i]).reset().play());
    proofPose=value;rest.disabled=false;
    for(const mixer of mixers)mixer.setTime(value);
    scrub.value=String(value);
    readout.textContent=value.toFixed(2)+'s / '+duration.toFixed(2)+'s';
    evidence?.poseChanged();draw();
  }
  function setRest(restoreFocus=false){
    if(disposed || !duration)return;
    for(const mixer of mixers)mixer.stopAllAction();
    proofPose=null;
    scrub.value='0';
    if(focusHair){rest.disabled=true;if(restoreFocus)scrub.focus();}
    readout.textContent='Rest pose';
    evidence?.poseChanged();draw();
  }
  try{
    if (!focusHair) for(const row of materials){
      if(!row.texture)continue;
      const url='/api/texture_png?original=1&max_dim=512&game_rel='+encodeURIComponent(row.texture);
      new THREE.TextureLoader().loadAsync(url).then(texture=>{
        if(disposed){texture.dispose();return;}
        texture.colorSpace=THREE.SRGBColorSpace; texture.flipY=false;
        const surface=donorSurfaces.get(row.slot);
        surface.map=texture;surface.color.setHex(0xffffff);surface.needsUpdate=true;draw();
      }).catch(()=>{}); // The section highlight still shows the binding if a texture is unavailable.
    }
    await Promise.all(['/api/model_gltf'+suffix,'/api/mesh_fit_preview/'+encodeURIComponent(token)].map(async(url,index)=>{
      const result=await loader.loadAsync(url);
      if(disposed){free(result.scene);return;}
      roots[index]=result.scene;previews[index]=result;
    }));
    if(disposed)return;
    const bounds=new THREE.Box3();
    scenes=roots.map((root,index)=>{
      const sourceMaterials=new Set();
      const surface = (material, geometry) => {
        if (!material) return clay;
        sourceMaterials.add(material);
        const name = focusHair ? emittedSlot(previews[index], material) : material.name;
        const donor = index === 1 && donorSurfaces.get(name);
        if (donor) {
          if (focusHair) donor.userData.hasShadowUV = donor.userData.hasShadowUV !== false && hasShadowUV(geometry);
          return donor;
        }
        // Leave the Unreal outline shell off the face, as in Model Studio.
        if (focusHair && /^(?:SK_\w+_Lobby_Rim_)?MI_Rim1?$/i.test(name)) return rimShell;
        return index === 1 && kept.has(name?.toLowerCase()) ? retained : clay;
      };
      root.traverse(node => {
        if (!node.isMesh) return;
        const mapped = material => surface(material, node.geometry);
        node.material = Array.isArray(node.material) ? node.material.map(mapped) : mapped(node.material);
      });
      const textures=new Set();
      for(const material of sourceMaterials){
        for(const value of Object.values(material))if(value?.isTexture)textures.add(value);
        material.dispose();
      }
      textures.forEach(texture=>texture.dispose());
      root.updateMatrixWorld(true);
      bounds.union(new THREE.Box3().setFromObject(root,true));
      const scene=new THREE.Scene();scene.background=new THREE.Color(0x141d29);
      scene.add(root,new THREE.HemisphereLight(0xecf5ff,0x516079,2.2));
      const key=new THREE.DirectionalLight(0xffe5cc,2.5);key.position.set(2,3,4);scene.add(key);
      return scene;
    });
    if(bounds.isEmpty())throw Error('No visible geometry was found for comparison.');
    if (focusHair) {
      const hair = new THREE.Box3(), surfaces = new Set(donorSurfaces.values());
      roots[1].traverse(node=>{
        if (node.isMesh && surfaces.has(node.material)) hair.expandByObject(node,true);
      });
      if (!hair.isEmpty() && hair.getSize(new THREE.Vector3()).length()>0) bounds.copy(hair).expandByScalar(.075);
      if ([...surfaces].some(material => material.userData.hasShadowUV === undefined)) {
        throw Error('A selected hair layer is missing from the fitted model.');
      }
      colours = await prepareHairFit({surfaces:donorSurfaces, materials:hairMaterials, path, project, signal, renderer});
      if (disposed) { colours.dispose(); return; }
    }
    frameBounds=bounds;
    bounds.getCenter(controls.target);
    const size=bounds.getSize(new THREE.Vector3()).length();
    camera.near=Math.max(.0001,size/1000);camera.far=Math.max(10,size*100);
    camera.position.copy(controls.target).addScaledVector(new THREE.Vector3(.13,.055,1),size*1.4);
    controls.update();controls.addEventListener('change',draw);
    evidence=mountFitEvidence({host,evidenceHost,anchors:fitRigAnchors(previews,rigProof),camera,controls,
      getTime:()=>proofPose,setTime,setRest,draw});
    observer=new ResizeObserver(draw);observer.observe(host);draw();
    motion.textContent='Motion: looking for the lobby idle…';
    const fetchJson=(url,options={})=>atelierFetch(url,{...options,signal},project).then(r=>r.json());
    const bound=await fetchJson('/api/idle_animations?game_rel='+encodeURIComponent(path))
      .then(async list=>{
        if(!list.ok)return false;
        // Use the same rig-aware Lobby order as the main viewer.
        for(const entry of (list.animations || []).slice(0,4)){
          const data=await fetchJson('/api/idle_animation',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({game_rel:path,animation_rel:entry.game_rel})});
          if(disposed)return false;
          if(!data.ok || !(data.duration>0))continue;
          const compatible=roots.map(root=>authoredMeshClip(data,root,path,entry.game_rel));
          if(compatible.some(clip=>!clip))continue;
          clips=compatible;
          duration=data.duration;
          mixers=roots.map((root,index)=>{
            const mixer=new THREE.AnimationMixer(root);
            const action=mixer.clipAction(clips[index]);action.setLoop(THREE.LoopOnce,1);action.clampWhenFinished=true;action.play();
            return mixer;
          });
          scrub.max=String(duration);scrub.disabled=false;scrub.oninput=()=>setTime(Number(scrub.value));
          rest.hidden=false;rest.disabled=focusHair;
          rest.onclick=()=>setRest(true);
          evidence.available(true);
          if (!focusHair) {
            setTime(Math.min(1.6,duration*.5));
            if(automaticFrame){
              // An idle can lean well outside the rest pose, so include both.
              for (const root of roots) {
                root.updateMatrixWorld(true);
                frameBounds.union(new THREE.Box3().setFromObject(root,true));
              }
              frameComparison();draw();
            }
          } else scrub.value='0';
          motion.textContent='Motion: '+(entry.label || 'game idle')+' loaded. Scrub to check for stretching or detached parts.';
          return true;
        }
        return false;
      }).catch(error=>{if(disposed)return false;return false;});
    if(!bound && !disposed){
      evidence.available(false);
      motion.textContent='Motion: no compatible idle found. Only the rest pose is available.';
    }
    // WebGL's drawing buffer is not preserved. Take the verified right-hand
    // view immediately after one normal draw, before the editor retires it.
    const snapshot = () => {
      const source = renderer.domElement, handoff = window.AtelierAssetHandoff;
      if (disposed || scenes.length !== 2 || !handoff?.enabled()) return null;
      const r = source.getBoundingClientRect(), half = Math.floor(source.width/2);
      if (!half || !r.height) return null;
      draw();
      return handoff.samplePixels(source,{rect:{left:r.left+r.width/2,top:r.top,width:r.width/2,height:r.height},
        crop:[half,0,half,source.height]});
    };
    return {dispose, motionAvailable:bound, snapshot, colours};
  }catch(error){
    dispose();
    if(signal.aborted)return;
    throw error;
  }
}
