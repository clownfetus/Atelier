// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import * as THREE from 'three';
import { applyEyeShadowShader, applyHairShadowShader, hairShadowShaderKey } from './viewport-materials.js';
import { createGalleryShading } from './viewport-gallery.js';
import { createTranslucentShading } from './viewport-translucency.js';

// Display effects own their GPU resources and never modify project assets.
// A load-only treatment on the rendered preview. These uniforms are never
// copied to authored materials, texture maps or export payloads.
const northScan = {gain:{value:0}, phase:{value:0}, pixelRatio:{value:1}};
export function paintNorthScan(gain, phase = 0, pixelRatio = 1) {
  northScan.gain.value = gain;
  northScan.phase.value = phase;
  northScan.pixelRatio.value = pixelRatio;
}

function compileNorthScan(shader) {
  Object.assign(shader.uniforms, {northScanGain:northScan.gain, northScanPhase:northScan.phase, northScanPixelRatio:northScan.pixelRatio});
  shader.fragmentShader = 'uniform float northScanGain, northScanPhase, northScanPixelRatio;\n' +
    shader.fragmentShader.replace('#include <colorspace_fragment>', `#include <colorspace_fragment>
      if (northScanGain > .001) {
        vec2 p = gl_FragCoord.xy / northScanPixelRatio;
        vec2 cell = mat2(.898794,-.438371,.438371,.898794) * p / 7.5;
        float surface = vAtelierWipe + .035 * sin(p.x * .013);
        float edge = abs(surface - northScanPhase);
        float crest = 1.0 - smoothstep(.02,.23,edge);
        float dots = 1.0 - smoothstep(.13 * crest,.13 * crest + .075,length(fract(cell)-.5));
        vec3 cool = mix(vec3(.41,.79,1.),vec3(.85,.36,1.),smoothstep(.18,.82,fract(p.x*.0018)));
        vec3 ink = mix(cool,vec3(.22,.89,.84),smoothstep(.42,.87,surface));
        vec3 seam = mix(vec3(1.,.78,.36),vec3(1.,.37,.56),smoothstep(.0,.13,edge));
        gl_FragColor.rgb = mix(gl_FragColor.rgb,ink,northScanGain*crest*(.13+.45*dots));
        gl_FragColor.rgb += northScanGain*.16*seam*(1.0-smoothstep(.003,.025,edge));
      }`);
}

export function createViewportFloor() {
  const floor = new THREE.Group();
  const vertexShader = `varying vec2 vUv;void main(){vUv=uv;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}`;
  const isLightTheme = () => document.documentElement.dataset.theme === 'light';
  const gridUniforms = {
    uFloorMode: { value: 0 }, // 0 = grid, 1 = polar drafting plinth, 2 = cyclorama studio cove
    uLight: { value: isLightTheme() ? 1.0 : 0.0 },
  };
  const grid = new THREE.Mesh(new THREE.PlaneGeometry(1200,1200), new THREE.ShaderMaterial({
    transparent:true, depthWrite:false, toneMapped:false, uniforms: gridUniforms, vertexShader,
    fragmentShader:`
      varying vec2 vUv;
      uniform float uFloorMode;
      uniform float uLight;
      void main(){
        vec2 c = (vUv - 0.5) * 2.0;
        float r = length(c);
        if (uFloorMode < 0.5) {
          vec2 p = vUv * 60.0;
          vec2 edge = abs(fract(p - 0.5) - 0.5) / max(fwidth(p), vec2(0.001));
          float line = 1.0 - min(min(edge.x, edge.y), 1.0);
          float fade = 1.0 - smoothstep(0.24, 0.98, r);
          vec3 col = mix(vec3(0.27, 0.36, 0.46), vec3(0.32, 0.38, 0.48), uLight);
          gl_FragColor = vec4(col, line * fade * mix(0.35, 0.28, uLight));
        } else if (uFloorMode < 1.5) {
          // Polar Drafting Plinth: concentric compass rings + 15°/45° azimuth ticks + copper calibration rim.
          float radialScale = r * 7.5;
          float ringEdge = abs(fract(radialScale) - 0.5) / max(fwidth(radialScale), 0.002);
          float rings = 1.0 - clamp(ringEdge * 1.4, 0.0, 1.0);
          float outerRim = 1.0 - smoothstep(0.0, max(fwidth(r) * 2.4, 0.006), abs(r - 0.48));
          float angle = atan(c.y, c.x);
          float deg45 = abs(fract(angle / (3.14159265 * 0.25) + 0.5) - 0.5) / max(fwidth(angle / (3.14159265 * 0.25)), 0.002);
          float spokes45 = (1.0 - clamp(deg45 * 1.5, 0.0, 1.0)) * smoothstep(0.08, 0.14, r) * (1.0 - smoothstep(0.47, 0.50, r));
          float deg15 = abs(fract(angle / (3.14159265 / 12.0) + 0.5) - 0.5) / max(fwidth(angle / (3.14159265 / 12.0)), 0.002);
          float ticks15 = (1.0 - clamp(deg15 * 1.6, 0.0, 1.0)) * smoothstep(0.41, 0.43, r) * (1.0 - smoothstep(0.47, 0.49, r));
          float discFill = (1.0 - smoothstep(0.475, 0.495, r)) * mix(0.16, 0.08, uLight);
          float fade = 1.0 - smoothstep(0.46, 0.85, r);
          vec3 guide = mix(vec3(0.42, 0.49, 0.60), vec3(0.32, 0.36, 0.44), uLight);
          vec3 copper = mix(vec3(0.92, 0.60, 0.45), vec3(0.84, 0.36, 0.12), uLight);
          vec3 base = mix(vec3(0.11, 0.12, 0.14), vec3(0.86, 0.87, 0.90), uLight);
          float lineMask = clamp(rings * fade * 0.42 + spokes45 * 0.48 + ticks15 * 0.6, 0.0, 1.0);
          vec3 col = mix(base, guide, lineMask);
          col = mix(col, copper, outerRim * 0.9);
          float alpha = clamp(discFill + lineMask * 0.62 + outerRim * 0.78, 0.0, 0.92);
          gl_FragColor = vec4(col, alpha);
        } else {
          // Seamless Studio Cyclorama Cove: clean infinity floor matte with crisp perimeter hairline.
          float cove = 1.0 - smoothstep(0.05, 0.92, r);
          float rim = 1.0 - smoothstep(0.0, max(fwidth(r) * 2.2, 0.005), abs(r - 0.56));
          vec3 centerCol = mix(vec3(0.20, 0.22, 0.27), vec3(0.93, 0.94, 0.96), uLight);
          vec3 edgeCol = mix(vec3(0.10, 0.11, 0.14), vec3(0.84, 0.85, 0.89), uLight);
          vec3 col = mix(edgeCol, centerCol, cove);
          col = mix(col, mix(vec3(0.42, 0.48, 0.58), vec3(0.55, 0.58, 0.65), uLight), rim * 0.45);
          float alpha = clamp(cove * mix(0.68, 0.58, uLight) + rim * 0.35, 0.0, 0.85);
          gl_FragColor = vec4(col, alpha);
        }
        #include <colorspace_fragment>
      }`,
  }));
  grid.rotation.x=-Math.PI/2; floor.add(grid);
  const shadow = new THREE.Mesh(new THREE.PlaneGeometry(150,100), new THREE.ShaderMaterial({
    transparent:true,depthWrite:false,toneMapped:false,vertexShader,
    fragmentShader:`varying vec2 vUv;void main(){float a=1.-smoothstep(.03,.5,length(vUv-.5));gl_FragColor=vec4(0.,0.,0.,a*a*.36);}`,
  }));
  shadow.rotation.x=-Math.PI/2; shadow.position.y=.05; floor.add(shadow);
  let modeName = 'grid';
  const modeMap = { grid: 0, polar: 1, cyc: 2 };
  floor.userData.setMode = mode => {
    modeName = mode in modeMap ? mode : 'grid';
    gridUniforms.uFloorMode.value = modeMap[modeName];
  };
  floor.userData.getMode = () => modeName;
  floor.userData.syncTheme = () => { gridUniforms.uLight.value = isLightTheme() ? 1.0 : 0.0; };
  floor.userData.dispose=()=>floor.traverse(o=>{o.geometry?.dispose();o.material?.dispose();});
  return floor;
}

export function createViewportEffects({renderer,scene,camera,modelRoot,grid,reduced}) {
  const gallery = createGalleryShading();
  const translucent = createTranslucentShading();
  const colors=new Map(), configured=new WeakSet(), cosmicUVs=new WeakMap(), retired=new Map();
  const eyeShadows = new WeakMap();
  let bloom=null, bloomEnabled=false;
  const outlines = new Map();
  const outlineResolution = {value: new THREE.Vector2(1, 1)};
  const outlineWidth = {value: 3.5};
  const outlineColour = new THREE.Color();

  function outlineFor(source) {
    let outline = outlines.get(source);
    if (!outline) {
      // Use the standard map and alpha-map chunks so hair cards, lashes and
      // other cutouts keep the same UVs and opacity when highlighted.
      outline = new THREE.MeshBasicMaterial({side: THREE.BackSide, depthWrite: false, toneMapped: false, fog: false});
      outline.onBeforeCompile = shader => {
        shader.uniforms.atelierOutlineSize = outlineResolution;
        shader.uniforms.atelierOutlineWidth = outlineWidth;
        shader.vertexShader = 'uniform vec2 atelierOutlineSize;\nuniform float atelierOutlineWidth;\n' + shader.vertexShader
          .replace('#if defined ( USE_ENVMAP ) || defined ( USE_SKINNING )', '#if 1')
          .replace('#include <project_vertex>', `#include <project_vertex>
            vec2 outward = (projectionMatrix * vec4(normalize(normalMatrix * objectNormal), 0.0)).xy;
            if (length(outward) > .0001) gl_Position.xy += normalize(outward) * atelierOutlineWidth / atelierOutlineSize * gl_Position.w;`);
        shader.fragmentShader = shader.fragmentShader.replace('#include <map_fragment>', THREE.ShaderChunk.map_fragment
          .replace('diffuseColor *= sampledDiffuseColor;', 'diffuseColor.a *= sampledDiffuseColor.a;'));
      };
      outlines.set(source, outline);
    }
    const hasCutout = source.alphaTest > 0 || source.transparent || source.alphaHash;
    const map = hasCutout ? source.map : null;
    const alphaMap = hasCutout ? source.alphaMap : null;
    if (outline.map !== map || outline.alphaMap !== alphaMap) outline.needsUpdate = true;
    outline.map = map;
    outline.alphaMap = alphaMap;
    outline.alphaTest = hasCutout ? source.alphaTest || .06 : 0;
    outline.opacity = source.opacity;
    outline.color.copy(outlineColour);
    return outline;
  }
  const invisible=new THREE.MeshBasicMaterial({visible:false});
  const _zeroColor=new THREE.Color(0), _bloomSize=new THREE.Vector2(), _bloomScissor=new THREE.Vector4(), _bloomClearColor=new THREE.Color();
  let cachedAccent = '';
  const syncAccent = () => {
    cachedAccent = getComputedStyle(document.documentElement).getPropertyValue('--acc').trim() || '#98b7e2';
  };
  syncAccent();
  const themeObserver = new MutationObserver(syncAccent);
  themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme', 'class', 'style'] });
  let moving = false;
  function visibleInStage(object) {
    for (; object; object = object.parent) if (!object.visible) return false;
    return true;
  }
  function tint(display, source, instant=false, emissiveOnly=false, shade=null, mesh) {
    gallery.update(display, shade);
    const eyelid = source.userData.eyeShadowHeight;
    let shadowUniforms = eyeShadows.get(display);
    if (eyelid) {
      if (!shadowUniforms) {
        shadowUniforms = {
          atelierEyeShadowGradient:{value:new THREE.Vector4()}, atelierEyeShadowReverse:{value:1}, atelierEyeShadowActive:{value:0},
        };
        eyeShadows.set(display, shadowUniforms);
        display.needsUpdate = true;
      }
      shadowUniforms.atelierEyeShadowGradient.value.fromArray(eyelid);
      shadowUniforms.atelierEyeShadowReverse.value = eyelid[4];
    }
    // Keep the uniform objects registered when the material switches to a mask and back.
    if (shadowUniforms) shadowUniforms.atelierEyeShadowActive.value = eyelid ? 1 : 0;
    const cosmicUV = display.isMeshStandardMaterial && source.userData.cosmicUV;
    if (cosmicUV) {
      if (!cosmicUVs.has(display)) {
        cosmicUVs.set(display, {uv:{value:new THREE.Vector4()}, luma:{value:0}});
        display.needsUpdate = true;
      }
      const nebula = cosmicUVs.get(display);
      nebula.uv.value.fromArray(cosmicUV);
      nebula.luma.value = source.userData.cosmicLuma ? 1 : 0;
    } else if (cosmicUVs.delete(display)) {
      display.needsUpdate = true;
    }
    const now=performance.now(), emissive=source.emissive||_zeroColor;
    translucent.update(display, source, reduced.matches || instant ? 0 : now / 1000);
    let state=colors.get(source);
    if(!state) {
      state={color:source.color.clone(),emissive:emissive.clone(),fromColor:source.color.clone(),fromEmissive:emissive.clone(),
        targetColor:source.color.clone(),targetEmissive:emissive.clone(),start:now-150,map:source.map,mapStart:now-150,
        uniforms:{atelierPreviousMap:{value:source.map},atelierMapMix:{value:1}}};
      colors.set(source,state);
    }
    if(!state.targetColor.equals(source.color)||!state.targetEmissive.equals(emissive)) {
      state.fromColor.copy(state.color);state.fromEmissive.copy(state.emissive);
      state.targetColor.copy(source.color);state.targetEmissive.copy(emissive);state.start=now;
    }
    const amount=instant||reduced.matches||document.hidden?1:Math.min(1,(now-state.start)/150);
    if(amount===1){state.color.copy(state.targetColor);state.emissive.copy(state.targetEmissive);}
    else{state.color.lerpColors(state.fromColor,state.targetColor,amount);state.emissive.lerpColors(state.fromEmissive,state.targetEmissive,amount);}
    display.color.copy(emissiveOnly?state.emissive:state.color);display.emissive?.copy(state.emissive);
    if(emissiveOnly)display.color.multiplyScalar(source.emissiveIntensity||0);
    if(state.map!==source.map) {
      state.uniforms.atelierPreviousMap.value=state.map||source.map;
      state.mapStart=state.map&&source.map?now:now-220;state.map=source.map;
    }
    const wipeRaw = instant||reduced.matches||document.hidden||display.map!==source.map?1:Math.min(1,(now-state.mapStart)/220);
    const fx = source.translucency, maps = source.translucentMaps;
    // View-dependent glass reacts to camera invalidations, not to elapsed time.
    const timeDependent = !instant && !reduced.matches && display.isMeshStandardMaterial && fx &&
      (fx.kind || (maps?.flow && (fx.flowUV?.[2] || fx.flowUV?.[3])) ||
        (maps?.flipbook && fx.sequence?.[2] > 0));
    moving ||= (amount < 1 || wipeRaw < 1 || timeDependent) && visibleInStage(mesh);
    // Register ease-out for the zero-blend drafting wipe.
    state.uniforms.atelierMapMix.value = wipeRaw >= 1 ? 1 : 1 - Math.pow(1 - wipeRaw, 3);
    if(state.uniforms.atelierMapMix.value===1)state.uniforms.atelierPreviousMap.value=source.map;
    if(!configured.has(display)) {
      configured.add(display);
      display.customProgramCacheKey=()=> ['atelier-color-wipe-v3', hairShadowShaderKey(display), gallery.flags(display),
        cosmicUVs.has(display), translucent.flags(display), eyeShadows.has(display)].join(':');
      display.onBeforeCompile=shader=>{
        Object.assign(shader.uniforms,state.uniforms);
        applyHairShadowShader(shader, display);
        gallery.compile(shader, display);
        translucent.compile(shader, display);
        const eyeShadow = eyeShadows.get(display);
        if (eyeShadow) applyEyeShadowShader(shader, eyeShadow);
        const nebula = cosmicUVs.get(display);
        if (nebula) {
          shader.uniforms.atelierCosmicUV = nebula.uv;
          shader.uniforms.atelierCosmicLuma = nebula.luma;
          shader.fragmentShader = 'uniform vec4 atelierCosmicUV;\nuniform float atelierCosmicLuma;\n' + shader.fragmentShader.replace(
            '#include <emissivemap_fragment>', THREE.ShaderChunk.emissivemap_fragment.replace(
              'vEmissiveMapUv', 'vEmissiveMapUv * atelierCosmicUV.xy + atelierCosmicUV.zw + normalize(vViewPosition).xy * .12')
              .replace('emissiveColor.rgb;', 'mix(emissiveColor.rgb, vec3(dot(emissiveColor.rgb, vec3(.2126, .7152, .0722))), atelierCosmicLuma);'));
        }
        shader.vertexShader = 'varying float vAtelierWipe;\n' + shader.vertexShader.replace(
          '#include <project_vertex>',
          '#include <project_vertex>\nvAtelierWipe = clamp(1.0 - (gl_Position.y / max(gl_Position.w, 0.0001) * 0.5 + 0.5), 0.0, 1.0);',
        );
        shader.fragmentShader='uniform sampler2D atelierPreviousMap;\nuniform float atelierMapMix;\nvarying float vAtelierWipe;\n'+shader.fragmentShader;
        compileNorthScan(shader);
        shader.fragmentShader=shader.fragmentShader.replace('#include <map_fragment>',THREE.ShaderChunk.map_fragment.replace(
          'diffuseColor *= sampledDiffuseColor;',
          'vec4 atelierPrev = texture2D(atelierPreviousMap, vMapUv);\n' +
          'float atelierEdge = step(vAtelierWipe, atelierMapMix);\n' +
          'vec4 atelierChosen = mix(atelierPrev, sampledDiffuseColor, atelierEdge);\n' +
          'float atelierCrest = (atelierMapMix > 0.005 && atelierMapMix < 0.995) ? step(abs(vAtelierWipe - atelierMapMix), 0.008) : 0.0;\n' +
          'atelierChosen.rgb = mix(atelierChosen.rgb, vec3(0.92, 0.60, 0.45), atelierCrest * 0.85);\n' +
          'diffuseColor *= atelierChosen;'));
      };
    }
  }
  function retireTexture(texture) {
    if(!texture)return;clearTimeout(retired.get(texture));
    retired.set(texture,setTimeout(()=>{texture.dispose();retired.delete(texture);},300));
  }
  function withMaterials(convert,draw) {
    const restore=[],floorVisible=grid.visible;grid.visible=false;
    const shown=(m,mesh)=>m.userData?.heldDuplicate?invisible:m.visible?convert(m,mesh):m;
    modelRoot.traverse(mesh=>{if(mesh.isMesh){restore.push([mesh,mesh.material]);mesh.material=Array.isArray(mesh.material)?mesh.material.map(m=>shown(m,mesh)):shown(mesh.material,mesh);}});
    try{draw();}finally{for(const [mesh,material]of restore)mesh.material=material;grid.visible=floorVisible;}
  }
  function drawOutline(selection, originalFor = null, contour = false, preparation = null) {
    if(!selection && !contour)return;
    let pending = false;
    const names = selection?.names || (selection instanceof Set ? selection : new Set([selection]));
    const section=selection?.section, geometry=section?.object?.geometry;
    const range=geometry ? {...geometry.drawRange} : null;
    if (!cachedAccent) syncAccent();
    outlineColour.set(contour ? '#14121d' : cachedAccent);
    outlineWidth.value = contour ? 2.05 : 3.5;
    renderer.getSize(outlineResolution.value);
    const clear=renderer.autoClear;renderer.autoClear=false;
    try {
      if(geometry)geometry.setDrawRange(section.start,section.end-section.start);
      withMaterials((m,mesh)=>{
        const source = originalFor?.(m) || m;
        // Expanding masked hair cards inks their interior cutouts as well as the visible edge.
        const outlined = contour ? !source.transparent && !source.userData.skipGalleryContour
          && !(source.userData.hairSurface && source.alphaTest > 0)
          : names.has(m.name) && (!section || mesh === section.object);
        if (!outlined) return invisible;
        const material = outlineFor(source);
        preparation?.observe(mesh, material);
        return material;
      },()=>{
        if (preparation && !preparation.ready()) { pending = true; return; }
        renderer.render(scene, camera);
      });
      return pending;
    } finally {
      preparation?.finish();
      renderer.autoClear=clear;
      if(geometry)geometry.setDrawRange(range.start,range.count);
    }
  }
  function renderGallery(drawScene, reticle) {
    const opaque = new Set(), translucent = new Set();
    modelRoot.traverseVisible(mesh => {
      if (!mesh.isMesh) return;
      for (const material of Array.isArray(mesh.material) ? mesh.material : [mesh.material]) {
        if (material.visible) (material.transparent ? translucent : opaque).add(material);
      }
    });
    if (!translucent.size || !opaque.size) {
      drawScene();
      if (opaque.size) drawOutline(null, null, true);
      return;
    }
    const clear = renderer.autoClear, floorVisible = grid.visible, background = scene.background;
    const reticleVisible = reticle?.visible;
    try {
      for (const material of translucent) material.visible = false;
      drawScene();
      scene.background = null;
      if (reticle) reticle.visible = false;
      drawOutline(null, null, true);
      for (const material of translucent) material.visible = true;
      for (const material of opaque) material.visible = false;
      // Composite translucent sections against the same opaque depth and ink.
      renderer.autoClear = false;
      grid.visible = false;
      renderer.render(scene, camera);
    } finally {
      for (const material of opaque) material.visible = true;
      for (const material of translucent) material.visible = true;
      if (reticle) reticle.visible = reticleVisible;
      renderer.autoClear = clear;
      scene.background = background;
      grid.visible = floorVisible;
    }
  }
  const quadVertex=`varying vec2 vUv;void main(){vUv=uv;gl_Position=vec4(position.xy,0.,1.);}`;
  function makeBloom() {
    const targets=Array.from({length:3},()=>new THREE.WebGLRenderTarget(1,1,{type:THREE.HalfFloatType,depthBuffer:false}));targets[0].depthBuffer=true;
    const blur=new THREE.ShaderMaterial({depthTest:false,depthWrite:false,toneMapped:false,
      uniforms:{image:{value:null},stepSize:{value:new THREE.Vector2()}},vertexShader:quadVertex,
      fragmentShader:`varying vec2 vUv;uniform sampler2D image;uniform vec2 stepSize;
        void main(){vec4 c=texture2D(image,vUv)*.227027;
          c+=(texture2D(image,vUv+stepSize*1.384615)+texture2D(image,vUv-stepSize*1.384615))*.316216;
          c+=(texture2D(image,vUv+stepSize*3.230769)+texture2D(image,vUv-stepSize*3.230769))*.070270;gl_FragColor=c;}`});
    const composite=new THREE.ShaderMaterial({depthTest:false,depthWrite:false,toneMapped:false,transparent:true,
      blending:THREE.CustomBlending,blendSrc:THREE.OneFactor,blendDst:THREE.OneFactor,blendSrcAlpha:THREE.OneFactor,blendDstAlpha:THREE.OneFactor,
      uniforms:{image:{value:targets[2].texture}},vertexShader:quadVertex,
      fragmentShader:`varying vec2 vUv;uniform sampler2D image;void main(){vec3 glow=vec3(1.)-exp(-texture2D(image,vUv).rgb*.45);
        gl_FragColor=vec4(glow,max(max(glow.r,glow.g),glow.b));
        #include <colorspace_fragment>
      }`});
    const quad=new THREE.Mesh(new THREE.PlaneGeometry(2,2),blur),quadScene=new THREE.Scene();quadScene.add(quad);
    return {targets,blur,composite,quad,quadScene,camera:new THREE.OrthographicCamera(),materials:new Map()};
  }
  function releaseBloom() {
    if(!bloom)return;bloom.targets.forEach(t=>t.dispose());bloom.blur.dispose();bloom.composite.dispose();bloom.quad.geometry.dispose();
    for(const m of bloom.materials.values())m.dispose();bloom=null;
  }
  function drawBloom() {
    if(!bloomEnabled)return;bloom ||= makeBloom();
    const {targets,blur,composite,quad,quadScene}=bloom;
    const size=renderer.getSize(_bloomSize),scale=Math.min(.5,512/size.x,512/size.y);
    const width=Math.max(1,Math.round(size.x*scale)),height=Math.max(1,Math.round(size.y*scale));
    for(const target of targets)if(target.width!==width||target.height!==height)target.setSize(width,height);
    const saved={target:renderer.getRenderTarget(),scissor:renderer.getScissor(_bloomScissor),test:renderer.getScissorTest(),
      clear:renderer.autoClear,color:renderer.getClearColor(_bloomClearColor),alpha:renderer.getClearAlpha()};
    try {
      renderer.setScissorTest(false);renderer.autoClear=true;renderer.setClearColor(0x000000,0);renderer.setRenderTarget(targets[0]);
      withMaterials(source=>{
        let material=bloom.materials.get(source);if(!material){material=new THREE.MeshBasicMaterial();bloom.materials.set(source,material);}
        material.color.copy(source.emissive||_zeroColor).multiplyScalar(source.emissiveIntensity||0);
        if(material.map!==source.emissiveMap){material.map=source.emissiveMap||null;material.needsUpdate=true;}
        material.side=source.side;material.transparent=source.transparent;material.opacity=source.opacity;
        material.alphaMap=source.alphaMap;material.alphaTest=source.alphaTest;material.clippingPlanes=source.clippingPlanes;
        return material;
      },()=>renderer.render(scene,camera));
      quad.material=blur;blur.uniforms.image.value=targets[0].texture;blur.uniforms.stepSize.value.set(2/width,0);
      renderer.setRenderTarget(targets[1]);renderer.render(quadScene,bloom.camera);
      blur.uniforms.image.value=targets[1].texture;blur.uniforms.stepSize.value.set(0,2/height);
      renderer.setRenderTarget(targets[2]);renderer.render(quadScene,bloom.camera);
      renderer.setRenderTarget(saved.target);renderer.setScissor(saved.scissor);renderer.setScissorTest(saved.test);
      renderer.autoClear=false;quad.material=composite;renderer.render(quadScene,bloom.camera);
    }finally{renderer.setRenderTarget(saved.target);renderer.setScissor(saved.scissor);renderer.setScissorTest(saved.test);
      renderer.setClearColor(saved.color,saved.alpha);renderer.autoClear=saved.clear;}
  }
  function clear(){colors.clear();for(const outline of outlines.values())outline.dispose();outlines.clear();for(const [texture,timer]of retired){clearTimeout(timer);texture.dispose();}retired.clear();releaseBloom();}
  function destroy(){themeObserver.disconnect();clear();invisible.dispose();grid.userData.dispose?.();}
  window.addEventListener('pagehide',destroy,{once:true});
  return {tint,beginFrame:()=>{moving=false;},moving:()=>moving,retireTexture,drawOutline,renderGallery,drawBloom,clear,setBloom:value=>{bloomEnabled=value;if(!value)releaseBloom();},
    configureHairColour:material=>{
      material.onBeforeCompile = shader => applyHairShadowShader(shader, material);
      material.customProgramCacheKey = () => hairShadowShaderKey(material);
    },
    state:()=>({bloom:bloomEnabled,targets:bloom?.targets.length||0,tweens:colors.size,
      colors:[...colors].map(([source,state])=>({name:source.name,target:source.color.toArray(),shown:state.color.toArray(),mapMix:state.uniforms.atelierMapMix.value}))})};
}
