// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import * as THREE from 'three';
import { stockHairRows } from './viewport-hair.js';
import { createViewportPreparation } from './viewport-preparation.js';
import { createSurfaceDetail } from './viewport-detail.js';
import { createViewLights, portraitSubject, portraitBox } from './viewport-studio.js';
import { createCaptureHandoff } from './viewport-capture-handoff.js';
import { createSurfaceAnchorProbe, createViewportPicking } from './viewport-picking.js';
import { createViewportEffects } from './viewport-effects.js';
import { createGalleryStage } from './viewport-gallery-stage.js';
import { drawShareCardTrim } from './viewport-share-card.js';
import { verifiedBinding } from './assembly-data.js';
import { materialProofRows, materialProofSnapshot } from './viewport-proof.js';
import { createSavedLooks } from './viewport-saved-looks.js';
import { createCaptureProof } from './viewport-capture-preview.js';
import { createReviewTween, reviewMotionAllowed } from './viewport-review-motion.js';
import { isHairSlot, hasShadowUV, characterSurfaceDetails, eyePreviewSize, applyPreviewOrm, eyeShadowLayer, previewOpacityMap, previewEffects, translucentTextureSlot, loadYggrootRuneAtlas, hairShadowSources, preparePreviewTexture, repairCollapsedPreviewNormals, addLunaEyeAtlasUV } from './viewport-materials.js';

const $ = id => document.getElementById(id);
const directions = {perspective:[.32,.10,1], front:[0,0,1], back:[0,0,-1], left:[-1,0,0], right:[1,0,0], top:[0,1,0]};

// Presentation owns disposable variants, never the model's editable materials or project files.
export function createViewportInspection(api) {
  const {renderer, scene, camera, controls, grid, modelRoot, lights, invalidate} = api;
  const withViewLights = createViewLights(lights, camera);
  let followCamera = 0;
  const handoffs = createCaptureHandoff(api);
  const preparation = createViewportPreparation(renderer, scene, camera);
  renderer.domElement.addEventListener('webglcontextrestored', preparation.reset);
  let view = 'perspective', fitOnResize = true, wireframe = false, showGrid = true;
  let gameGrid = false;
  const gameStage = createGalleryStage($('viewport-stage'), refresh, () => reducedMotion.matches, api.beginGalleryLoad);
  const gameBackdrop = () => $('viewport-backdrop').value === 'game';
  const syncGameStage = () => {
    if (!gameBackdrop()) return gameStage.use('');
    const mesh = api.primaryMeshRel?.() || '';
    const shape = /(?:^|\/)SK_\d{4}(\d)_\d{7}(?:_|$)/i.exec(mesh)?.[1] || '0';
    gameStage.use(api.context?.()?.skin || '', shape);
  };
  let lighting = 'studio', comparison = 'edited', regions = false, hovered = null;
  let revision = 0, requestedMode = 0, originalPromise = null, regionPromise = null, capture = null;
  const originals = new Map(), overlays = new Map(), variants = new Map(), textures = new Set();
  const replacedCopy=new THREE.MeshBasicMaterial({visible:false});
  const originalTextures = new Set();
  const stockHair = new Map();
  const originalProof = new Map();
  const originalDetail = createSurfaceDetail({texture: url => api.texture(url), renderer: () => renderer});
  renderer.domElement.addEventListener('webglcontextrestored', originalDetail.restore);
  let originalEntries = null, originalDetailMissing = false;
  function clearOriginalDetail() {
    originalDetail.clear();
    originalDetailMissing = false;
  }
  async function syncOriginalDetail() {
    if (!originalEntries || !api.detailEnabled()) return null;
    const result = await originalDetail.load(originalEntries, true);
    if (result) {
      originalDetailMissing = result.loaded < result.total;
      invalidate();
    }
    return result;
  }
  const proof = document.createElement('div');
  proof.id = 'viewport-proof';
  proof.hidden = true;
  proof.setAttribute('role', 'group');
  proof.setAttribute('aria-label', 'Material comparison evidence');
  $('viewport-workarea').before(proof);
  const proofLabel = document.createElement('strong');
  proofLabel.tabIndex = -1;
  const proofNote = document.createElement('span');
  const proofSummary = document.createElement('ul');
  proofSummary.setAttribute('aria-label', 'Changed values, original to edited');
  const proofToggle = document.createElement('button');
  proofToggle.type = 'button';
  proofToggle.setAttribute('aria-controls', 'viewport-proof-extra');
  const proofExtra = document.createElement('ul');
  proofExtra.id = 'viewport-proof-extra';
  proofExtra.tabIndex = 0;
  proofExtra.setAttribute('aria-label', 'Additional changed values, original to edited');
  const proofPin = document.createElement('button');
  proofPin.type = 'button';
  const proofScope = document.createElement('span');
  proofScope.className = 'viewport-proof-scope';
  proofScope.id = 'viewport-proof-scope';
  proofScope.setAttribute('role', 'status');
  proof.append(proofLabel, proofPin, proofScope, proofNote, proofSummary, proofToggle, proofExtra);
  let pinnedProof = null;
  proofPin.addEventListener('click', () => {
    const current = api.materials().data[api.selectedPart?.()];
    if (pinnedProof) pinnedProof = null;
    else if (verifiedBinding(current) && !current.preview_game_rel && api.savedMaterial?.(current) && api.ready()) {
      pinnedProof = materialProofSnapshot(current);
    }
    syncComparisonChrome();
  });
  let proofTarget = '', proofSignature = '', proofExpanded = false, proofExtraCount = 0;
  function syncProofDisclosure() {
    proofToggle.hidden = proofExtraCount === 0;
    proofExtra.hidden = !proofExpanded || !proofExtraCount;
    proofToggle.setAttribute('aria-expanded', String(!proofExtra.hidden));
    const title = proofExtraCount === 1 ? 'changed value' : 'changed values';
    proofToggle.textContent = proofExtra.hidden ? `+${proofExtraCount} more` : 'Show fewer';
    proofToggle.setAttribute('aria-label', proofExtra.hidden ? `Show ${proofExtraCount} more ${title}` : 'Show fewer changed values');
  }
  proofToggle.addEventListener('click', () => {
    proofExpanded = !proofExpanded;
    if (!proofExpanded) proofExtra.scrollTop = 0;
    syncProofDisclosure();
  });
  const raycaster = new THREE.Raycaster(), pointer = new THREE.Vector2();
  const pickSurfaceAtRay = createViewportPicking(raycaster, modelRoot);
  const surfaceAtRay = () => api.withSurfaceIsolation ? api.withSurfaceIsolation(pickSurfaceAtRay) : pickSurfaceAtRay();
  let hoverFrame = 0, hoverTimer = 0, pendingHover = null, lastHover = -Infinity;
  let down = null, opener = null, assetsLoading = false, firstPick = null;
  let related = null;
  // The inspector module, CPU wireframe and source image are requested only on opening UV X-Ray.
  let uvInspector = null, uvSurface = null, uvOpen = false, uvRequest = 0;
  let uvOpener = null;
  const uvPanel = $('viewport-uv-panel'), uvToggle = $('viewport-uv-toggle'), matSection = $('viewport-mat-section');
  function uvMessage(text, kind = 'info') {
    const status = document.createElement('p');
    status.className = 'vp-uv-module-status';
    status.dataset.kind = kind;
    status.setAttribute('role', 'status');
    uvPanel.replaceChildren(status);
    status.textContent = text;
  }
  function returnUVFocus() {
    const target = uvOpener?.isConnected && uvOpener.getClientRects().length && !uvOpener.matches(':disabled')
      ? uvOpener : uvToggle;
    target.focus({preventScroll:true});
  }
  // Lightweight 3D surface reticle for live 2D UV → 3D mesh registration loupe.
  const uvMarker = new THREE.Mesh(
    new THREE.RingGeometry(0.65, 1.0, 24),
    new THREE.MeshBasicMaterial({ color: 0xeb9a72, side: THREE.DoubleSide, depthTest: true, depthWrite: false, transparent: true, toneMapped: false }),
  );
  uvMarker.name = 'UV surface reticle';
  uvMarker.visible = false;
  uvMarker.renderOrder = 999;
  scene.add(uvMarker);
  const uvMotion = createReviewTween();
  let uvTracked = false, uvEcho = false, uvScale = 1, uvAnchor = null, uvTouched = 0;
  const uvWorld = new THREE.Vector3();
  const probeUvAnchor = createSurfaceAnchorProbe(camera,raycaster,modelRoot,surfaceAtRay);
  function clearUvMarker() {
    uvAnchor = null;
    uvMotion.cancel(); uvTracked = uvEcho = false;
    if (uvMarker.visible) { uvMarker.visible = false; invalidate(); }
  }
  function resolveUvAnchor(anchor) {
    if (!anchor || showcaseMode || capture || regions || wireframe || comparison !== 'edited' ||
        cameraMove || weightedMotion) return false;
    return probeUvAnchor(anchor, uvWorld);
  }
  function positionUvMarker() {
    const dist = camera.position.distanceTo(uvWorld);
    uvScale = Math.max(0.004, dist * 0.012);
    uvMarker.position.copy(uvWorld).lerp(camera.position,0.0002);
    uvMarker.quaternion.copy(camera.quaternion);
  }
  function showUvMarker(anchor, confirm = false) {
    if (!uvOpen || !resolveUvAnchor(anchor)) { clearUvMarker(); return false; }
    uvAnchor = anchor; uvTouched = performance.now();
    const point = uvWorld;
    const entering = !uvTracked;
    if (uvEcho && uvMarker.position.distanceToSquared(point) > uvScale * uvScale) {
      uvMotion.cancel(); uvEcho = false; uvMarker.material.opacity = 1;
    }
    uvTracked = uvMarker.visible = true;
    positionUvMarker();
    if (confirm && reviewMotionAllowed(3)) {
      uvEcho = true;
      uvMotion.run(260, t => {
        const kick = Math.sin(Math.PI*t) * (1-t);
        uvMarker.scale.setScalar(uvScale * (1 + .62*kick));
        uvMarker.material.opacity = 1;
        if (t === 1) uvEcho = false;
        invalidate();
      }, 3);
      return true;
    }
    if (uvEcho) { invalidate(); return true; }
    uvMarker.scale.setScalar(uvScale);
    if (entering) uvMotion.run(110, t => { uvMarker.material.opacity = t; invalidate(); });
    else invalidate();
    return true;
  }
  async function openUV({restoreFocus = false} = {}) {
    invalidate();
    if (showcaseMode && !uvOpen) return;
    const request = ++uvRequest;
    if (!uvOpen) {
      const focused = document.activeElement;
      uvOpener = matSection.contains(focused) || focused?.closest('.assembly-geometry-actions') ? focused : uvToggle;
    }
    uvOpen = !uvOpen;
    if (uvOpen) api.cancelPickColour?.();
    uvToggle.setAttribute('aria-expanded', String(uvOpen));
    uvPanel.hidden = !uvOpen; matSection.hidden = uvOpen;
    if (!uvOpen) {
      clearUvMarker();
      uvInspector?.clear();
      if (restoreFocus) returnUVFocus();
      uvOpener = null;
      return;
    }
    if (uvOpener !== uvToggle && document.activeElement !== uvToggle) uvToggle.focus({preventScroll:true});
    try {
      if (!uvInspector) {
        uvMessage('Loading UV X-Ray…');
        const {createUVInspector} = await import('./viewport-uv.js');
        if (request !== uvRequest || !uvOpen) return;
        uvInspector = createUVInspector({host:uvPanel, fetch:api.fetch, materials:api.materials, label:api.label, onUvHover:showUvMarker,
          onUvConfirm:point=>showUvMarker(point,true), onUvReset:clearUvMarker});
      }
      uvInspector.select(uvSurface);
    } catch {
      if (request !== uvRequest) return;
      const text = 'UV X-Ray could not load. Close UV X-Ray to return to the material controls.';
      const status = $('viewport-uv-status');
      if (uvInspector && status && !status.closest('[hidden]')) {
        status.textContent = text; status.dataset.kind = 'warning';
      } else if (!uvInspector) uvMessage(text, 'warning');
    }
  }
  function clearUV() { clearHover(); firstPick = null; uvSurface = null; clearUvMarker(); uvInspector?.clear(); }
  uvToggle.addEventListener('click', () => openUV());
  function dismissUV(event) {
    if (!uvOpen || event.defaultPrevented || event.key !== 'Escape' ||
        !(uvPanel.contains(event.target) || event.target === uvToggle || event.target === renderer.domElement)) return;
    event.preventDefault(); event.stopPropagation();
    void openUV({restoreFocus:true});
  }
  $('viewport-box').addEventListener('keydown', dismissUV);
  window.addEventListener('pagehide', () => { clearUV(); uvMarker.geometry.dispose(); uvMarker.material.dispose(); }, {once:true});
  const reducedMotion = (window.AtelierMotionPolicy?.query() || matchMedia('(prefers-reduced-motion: reduce)'));
  const forcedColorsMq = matchMedia('(forced-colors: active)');
  const cameraMotionAllowed = () => !document.hidden && !reducedMotion.matches && !forcedColorsMq.matches &&
    window.AtelierMotionPolicy?.mode?.() !== 'off' &&
    document.documentElement?.dataset?.palette !== 'contrast';
  const effects = createViewportEffects({renderer,scene,camera,modelRoot,grid,reduced:reducedMotion});
  let cameraMove = null, weightedMotion = null, lightingMove = null;
  // Showcase keeps its own floor toggle so its default look stays floorless.
  let showcaseMode=false,showcaseBackdrop=null,showcaseGrid=false;
  let showcasePresented = false;
  // Inspection overlays would leak into Showcase captures, so Showcase disables them with a reason.
  const editingControls=new Map(['viewport-wireframe','viewport-regions','viewport-edited','viewport-original','viewport-wipe','viewport-qa-ghost','viewport-qa-backfaces','viewport-qa-stress'].map(id=>[id,$(id)?.title || '']));
  let meshQa = null, meshQaPromise = null;
  async function ensureMeshQa() {
    if (meshQa) return meshQa;
    if (!meshQaPromise) {
      meshQaPromise = import('./viewport-mesh-qa.js').then(async mod => {
        const { GLTFLoader } = await import('three/addons/loaders/GLTFLoader.js');
        meshQa = await mod.createMeshQa({
          THREE,
          GLTFLoader,
          modelRoot,
          objects: () => api.objects(),
          primaryMeshRel: () => api.primaryMeshRel?.() || '',
          meshPath: api.meshPath,
          notify: (msg, kind) => api.notify?.(msg, kind),
          onChanged: syncMeshQaUI, invalidate,
        });
        return meshQa;
      });
    }
    return meshQaPromise;
  }
  function syncMeshQaUI() {
    invalidate();
    const summary = $('viewport-qa-summary');
    const ghostBtn = $('viewport-qa-ghost');
    const backBtn = $('viewport-qa-backfaces');
    const stressBtn = $('viewport-qa-stress');
    if (!summary || !ghostBtn || !backBtn || !stressBtn) return;
    if (!meshQa) {
      ghostBtn.setAttribute('aria-pressed', 'false');
      backBtn.setAttribute('aria-pressed', 'false');
      stressBtn.setAttribute('aria-pressed', 'false');
      return;
    }
    const st = meshQa.state();
    ghostBtn.setAttribute('aria-pressed', String(st.ghost));
    ghostBtn.textContent = st.ghostLoading ? 'Loading silhouette…' : 'Original silhouette';
    backBtn.setAttribute('aria-pressed', String(st.backfaces));
    stressBtn.setAttribute('aria-pressed', String(st.stress));
    stressBtn.textContent = st.stress ? 'Stop stress test' : 'Pose stress test';
    const report = meshQa.analyse();
    if (!report.sections) {
      summary.dataset.state = '';
      summary.textContent = 'No visible mesh geometry loaded.';
    } else if (report.healthy) {
      summary.dataset.state = 'ok';
      summary.textContent = `Healthy · ${report.triangles.toLocaleString()} tris · ${report.sections} sections${report.bones ? ` · ${report.bones} bones` : ''}`;
    } else {
      summary.dataset.state = 'warn';
      summary.textContent = `${report.warnings.join(' · ')} (${report.triangles.toLocaleString()} tris)`;
    }
  }
  $('viewport-qa-section')?.addEventListener('toggle', async event => {
    if (!event.target.open) return;
    await ensureMeshQa();
    syncMeshQaUI();
  });
  $('viewport-qa-ghost')?.addEventListener('click', async () => {
    if (showcaseMode) return;
    const qa = await ensureMeshQa();
    await qa.setGhost(!qa.state().ghost);
  });
  $('viewport-qa-backfaces')?.addEventListener('click', async () => {
    if (showcaseMode) return;
    const qa = await ensureMeshQa();
    qa.setBackfaces(!qa.state().backfaces);
  });
  $('viewport-qa-stress')?.addEventListener('click', async () => {
    if (showcaseMode) return;
    const qa = await ensureMeshQa();
    qa.toggleStress($('viewport-animation'), $('viewport-scrub'));
  });
  let showcaseDuo = null, showcaseDuoPromise = null, showcaseDuoRequest = 0;
  async function ensureShowcaseDuo() {
    if (showcaseDuo) return showcaseDuo;
    if (!showcaseDuoPromise) {
      showcaseDuoPromise = import('./viewport-showcase-compare.js').then(async mod => {
        const { GLTFLoader } = await import('three/addons/loaders/GLTFLoader.js');
        showcaseDuo = mod.createShowcaseDuo({
          THREE,
          GLTFLoader,
          modelRoot,
          objects: () => api.objects(),
          primaryMeshRel: () => api.primaryMeshRel?.() || '',
          meshPath: api.meshPath,
          materials: () => api.materials(),
          textureRoles: api.textureRoles,
          applySurface: api.applySurface,
          repairPreviewNormals: repairCollapsedPreviewNormals,
          addLunaEyeAtlasUV,
          hasShadowUV,
          originalSurfaces: async rel => {
            const {data, byName} = api.materials();
            const stamp = revision, stock = stockHairRows(data, byName, rel);
            const shadows = hairShadowSources(data);
            const surfaces = Object.entries(data).filter(([name, info]) => {
              if (info.mesh_game_rel && info.mesh_game_rel !== rel) return false;
              if (info.hair_added) return false;
              if (stock?.data[name] || info.preview_ability_weapon) return true;
              if (info.mesh_game_rel === rel && /^Characters\/1046\//i.test(rel)) return true;
              const detail = characterSurfaceDetails(info);
              return detail.hair || detail.normal || detail.orm || info.eye_preview || eyeShadowLayer(info) ||
                previewOpacityMap(info).role === 'highlight' || isHairSlot(info) || shadows.has(name);
            });
            if (!surfaces.length && !stock) return null;
            await loadOriginals();
            if (stamp !== revision) throw new DOMException('Preview changed', 'AbortError');
            const hair = stock && await loadStockHair(rel, stock);
            if (stamp !== revision) throw new DOMException('Preview changed', 'AbortError');
            return new Map(surfaces.flatMap(([name, info]) => {
              const source = byName[name]?.[0];
              const material = (stock?.data[name] ? hair : originals).get(source);
              if (stock?.data[name] && !material) throw Error('Missing original hair material.');
              if (!material) return [];
              const slots = [[(info.slot_name || name).toLowerCase(), material]];
              if (Number.isInteger(info.slot_index)) slots.push([info.slot_index, material]);
              return slots;
            }));
          },
          loadTexture: url => api.texture(url),
          renderer,
          fetchTexture: api.fetch,
          frame: (instant, preserve) => frame(instant, preserve),
          invalidate,
          notify: (msg, kind) => api.notify?.(msg, kind),
          onChanged: syncShowcaseDuoUI,
        });
        return showcaseDuo;
      });
    }
    return showcaseDuoPromise;
  }
  function syncShowcaseDuoUI() {
    invalidate();
    const btn = $('viewport-showcase-duo');
    if (!btn) return;
    btn.hidden = !showcaseMode;
    const st = showcaseDuo?.state() || { active: false, loading: false };
    btn.setAttribute('aria-pressed', String(st.active));
    btn.textContent = st.loading ? 'Loading original…' : st.active ? 'Single model' : 'Compare side by side';
  }
  $('viewport-showcase-duo')?.addEventListener('click', async () => {
    if (!showcaseMode) return;
    const request = ++showcaseDuoRequest, stamp = revision;
    const duo = await ensureShowcaseDuo();
    if (!showcaseMode || request !== showcaseDuoRequest || stamp !== revision) return;
    await duo.toggle();
  });
  const toonGradient=new THREE.DataTexture(new Uint8Array([0,90,180,255]),4,1,THREE.RedFormat);
  toonGradient.minFilter=toonGradient.magFilter=THREE.NearestFilter;toonGradient.needsUpdate=true;
  const STUDIO_SHOWCASE_MODES=['cyclorama','atelier-dark','blueprint','halftone','gallery-plinth','paper-studio'];
  // The default backdrop is the mode's own; plain colour and transparent replace the art.
  const showcaseArt=()=>showcaseMode&&['gradient','emblem','story',...STUDIO_SHOWCASE_MODES].includes($('viewport-backdrop').value);
  let showcaseAssets={hero:'',emblem:null,art:null,signature:null,token:0};
  function activeHeroId(){
    const ctx=api.context?.()||{};
    const skin=ctx.skin||'';
    if(/^\d{7}$/.test(skin))return skin.slice(0,4);
    const logoSrc=$('viewport-hero-logo')?.getAttribute('src')||'';
    const match=/\/hero\/(\d{4})\/logo/.exec(logoSrc);
    return match?match[1]:'';
  }
  function loadOptionalArt(sources,done){
    const urls=[...new Set(sources.filter(Boolean))];
    const img=new Image();img.decoding='async';
    const next=()=>{if(!urls.length){done(null);return;}img.src=urls.shift();};
    img.onload=()=>done(img.naturalWidth?img:null);
    img.onerror=next;
    next();
  }
  function ensureShowcaseAssets(){
    const hero=activeHeroId(),skin=api.context?.()?.skin||'';
    if(!hero||(showcaseAssets.hero===hero && showcaseAssets.skin===skin))return;
    const token=++showcaseAssets.token;
    showcaseAssets={hero,skin,emblem:null,art:null,signature:null,token};
    const enc=encodeURIComponent;
    const redeem=(key,img)=>{if(showcaseAssets.token===token){showcaseAssets[key]=img;if(showcaseMode)drawShowcase();}};
    loadOptionalArt(['/api/catalogue/hero/'+enc(hero)+'/logo'],img=>redeem('emblem',img));
    loadOptionalArt([
      '/api/catalogue/hero/'+enc(hero)+'/story',
      /^\d{7}$/.test(skin)&&window.AtelierCatalogueArt?.bannerUrl('/api/catalogue/banner/'+enc(skin)),
      window.AtelierCatalogueArt?.bannerUrl('/api/catalogue/banner/'+enc(hero)),
    ],img=>redeem('art',img));
    loadOptionalArt(['/api/catalogue/hero/'+enc(hero)+'/signature'],img=>redeem('signature',img));
  }
  const studioImages=new Map();
  function studioBackdrop(mode, retry=false){
    if (retry && studioImages.get(mode)?.failed) studioImages.delete(mode);
    if(!studioImages.has(mode)){
      const entry={image:null};
      studioImages.set(mode,entry);
      entry.loaded=new Promise(resolve=>loadOptionalArt(['/static/brand/backdrops/'+mode+'.webp'],image=>{
        entry.image=image;
        entry.failed=!image;
        resolve(image);
        if(image && showcaseMode && $('viewport-backdrop').value===mode) drawShowcase();
      }));
    }
    return studioImages.get(mode);
  }
  // All outputs that draw the Studio backdrop must use the same loaded
  // image. Cancelling one capture must not cancel the live view's request.
  async function prepareCaptureBackdrop(signal) {
    signal?.throwIfAborted();
    const mode = $('viewport-backdrop').value;
    if (!showcaseMode || !STUDIO_SHOWCASE_MODES.includes(mode)) return;
    const {loaded} = studioBackdrop(mode, true);
    let onAbort;
    try {
      const image = signal ? await new Promise((resolve, reject) => {
        onAbort = () => reject(signal.reason);
        signal.addEventListener('abort', onAbort, {once:true});
        loaded.then(resolve, reject);
      }) : await loaded;
      if (!image) throw Error('The selected backdrop could not load. Try again or choose another backdrop.');
      if (!showcaseMode || $('viewport-backdrop').value !== mode)
        throw Error('The backdrop changed. Try again with the current view.');
    } finally {
      if (onAbort) signal.removeEventListener('abort', onAbort);
    }
  }
  function showcaseDrawOptions(){
    const mode=$('viewport-backdrop').value;
    if(STUDIO_SHOWCASE_MODES.includes(mode))return {mode,studioImage:studioBackdrop(mode).image};
    if(mode!=='emblem'&&mode!=='story')return undefined;
    ensureShowcaseAssets();
    return {mode,emblem:showcaseAssets.emblem,art:showcaseAssets.art,signature:showcaseAssets.signature};
  }
  function drawShowcase(){
    if(!showcaseArt()){showcaseBackdrop?.remove();showcaseBackdrop=null;return;}
    if(!showcaseBackdrop){showcaseBackdrop=document.createElement('canvas');showcaseBackdrop.className='vp-showcase-backdrop';showcaseBackdrop.setAttribute('aria-hidden','true');$('viewport-stage').prepend(showcaseBackdrop);}
    // A cold toon pass may still be linking. Keep the old floor and its
    // background together until the model can change in the same paint.
    showcaseBackdrop.hidden = !showcasePresented && modelRoot.children.length > 0;
    const width=Math.max(1,$('viewport-stage').clientWidth),height=Math.max(1,$('viewport-stage').clientHeight-58);
    showcaseBackdrop.width=width;showcaseBackdrop.height=height;
    const context=showcaseBackdrop.getContext('2d');if(context)window.AtelierShowcaseArt.draw(context,width,height,showcaseDrawOptions());
  }
  function setShowcase(value){
    finishLighting();
    if (!value) showcasePresented = false;
    showcaseMode=!!value;$('viewport-showcase').setAttribute('aria-pressed',String(showcaseMode));
    $('viewport-stage').classList.toggle('vp-showcase',showcaseMode);showcaseBackdrop?.remove();showcaseBackdrop=null;
    const select=$('viewport-backdrop');
    select.options[0].textContent=showcaseMode?'Showcase art':'Studio';
    const showcaseOnly=new Set(['emblem','story',...STUDIO_SHOWCASE_MODES]);
    for(const opt of select.options){if(showcaseOnly.has(opt.value))opt.hidden=!showcaseMode;}
    if(!showcaseMode&&showcaseOnly.has(select.value)){select.value='gradient';backdrop();}
    const lightSelect=$('viewport-lighting');
    for(const opt of lightSelect.options){if(opt.value==='dramatic'||opt.value==='warm')opt.hidden=!showcaseMode;}
    if(!showcaseMode&&(lighting==='dramatic'||lighting==='warm')){lightSelect.value='studio';applyLighting('studio');}
    $('viewport-showcase-note').hidden=!showcaseMode;
    if (showcaseMode && uvOpen) openUV();
    $('viewport-uv-toggle').disabled = showcaseMode;
    $('viewport-uv-toggle').title = showcaseMode ? 'Turn off Showcase to use UV X-Ray' : 'Inspect a surface\'s texture and mesh UV layout';
    if(showcaseMode){
      meshQa?.clearAll();
      ensureShowcaseAssets();
      clearHover();drawShowcase();
    } else {
      showcaseDuoRequest++;
      showcaseDuo?.clear();
    }
    syncShowcaseDuoUI();
    updateRegions();refresh();
    syncComparisonChrome();
  }
  // The loaded appearance simply replaces the old one; Showcase rebuilds its toon variants from it.
  function materialize() { if(showcaseMode)setShowcase(true); }
  const settleDirectMotion = () => {
    if (!cameraMotionAllowed()) finishCamera();
    if (!window.AtelierMotion?.isExpressive?.()) api.resetModelArrival?.();
    if (reviewMotionAllowed(3)) return;
    if (cameraMove?.arc) finishCamera();
    finishLighting();
    invalidate();
  };
  reducedMotion.addEventListener('change', () => { if (reducedMotion.matches) finishCamera(); settleDirectMotion(); invalidate(); });
  window.addEventListener('atelier:preferences', settleDirectMotion);
  document.addEventListener('visibilitychange', settleDirectMotion);
  forcedColorsMq.addEventListener('change', settleDirectMotion);
  new MutationObserver(settleDirectMotion).observe(document.documentElement, {
    attributes: true,
    attributeFilter: ['data-palette', 'data-motion-mode'],
  });
  window.addEventListener('pagehide', () => {toonGradient.dispose();replacedCopy.dispose();}, {once:true});

  function worldBoxes() {
    const boxes = [];
    meshQa?.syncPose();
    showcaseDuo?.syncPose();
    modelRoot.updateMatrixWorld(true);
    modelRoot.traverseVisible(mesh => {
      if (!mesh.isMesh) return;
      const materials = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
      if (!materials.some(material => material?.visible)) return;
      if (mesh.isSkinnedMesh) mesh.computeBoundingBox();
      else if (!mesh.geometry.boundingBox) mesh.geometry.computeBoundingBox();
      const box = mesh.isSkinnedMesh ? mesh.boundingBox : mesh.geometry.boundingBox;
      if (box && !box.isEmpty()) boxes.push(box.clone().applyMatrix4(mesh.matrixWorld));
    });
    return boxes;
  }
  const bounds = () => worldBoxes().reduce((box,part)=>box.union(part),new THREE.Box3());

  function worklightGeometry(hit) {
    const canvas = renderer.domElement.getBoundingClientRect();
    const projected = new THREE.Vector3();
    camera.updateMatrixWorld();
    const screenPoint = point => ({x:canvas.left + (point.x + 1) * canvas.width / 2,
      y:canvas.top + (1 - point.y) * canvas.height / 2});
    const point = screenPoint(projected.copy(hit.point).project(camera));
    const parts = worldBoxes().map(box => {
      const corners = [];
      for (const x of [box.min.x, box.max.x]) for (const y of [box.min.y, box.max.y]) for (const z of [box.min.z, box.max.z]) {
        projected.set(x,y,z).project(camera);
        if (projected.z < -1 || projected.z > 1) return canvas;
        corners.push(screenPoint(projected));
      }
      return {left:Math.min(...corners.map(corner => corner.x)), right:Math.max(...corners.map(corner => corner.x)),
        top:Math.min(...corners.map(corner => corner.y)), bottom:Math.max(...corners.map(corner => corner.y))};
    });
    return {point, canvas, bounds:parts};
  }

  const handoffPoints = [new THREE.Vector3(), new THREE.Vector3(), new THREE.Vector3()];
  const handoffCentre = new THREE.Vector3();

  // Find a point on this exact triangle group in the current still pose.
  // Project only a bounded sample and raycast once to reject occluded groups.
  function sectionHandoffPoint(section) {
    if (!section?.material?.visible || !section.mesh_game_rel || !section.triangles ||
        wireframe || comparison === 'wipe' || regions || cameraMove || weightedMotion || capture || showcaseMode) return null;
    const mesh = section.object, geometry = mesh.geometry, canvas = renderer.domElement;
    const rect = canvas.getBoundingClientRect();
    if (!rect.width || !rect.height || !geometry.attributes.position) return null;
    mesh.updateWorldMatrix(true, false);
    camera.updateMatrixWorld();
    const candidates = [];
    const count = Math.min(section.triangles, 18);
    for (let i = 0; i < count; i++) {
      const face = section.start + 3 * Math.floor((i + .5) * section.triangles / count);
      if (face + 2 >= section.end) continue;
      for (let j = 0; j < 3; j++) {
        const index = geometry.index ? geometry.index.getX(face + j) : face + j;
        mesh.getVertexPosition(index, handoffPoints[j]).applyMatrix4(mesh.matrixWorld);
      }
      handoffCentre.copy(handoffPoints[0]).add(handoffPoints[1]).add(handoffPoints[2]).divideScalar(3).project(camera);
      if (!Number.isFinite(handoffCentre.x + handoffCentre.y + handoffCentre.z) ||
          Math.max(Math.abs(handoffCentre.x), Math.abs(handoffCentre.y)) >= .97 || Math.abs(handoffCentre.z) >= 1) continue;
      for (const vertex of handoffPoints) vertex.project(camera);
      const [a,b,c] = handoffPoints;
      const signedArea = (b.x-a.x)*(c.y-a.y)-(b.y-a.y)*(c.x-a.x);
      if ((section.material.side === THREE.FrontSide && signedArea <= 0) ||
          (section.material.side === THREE.BackSide && signedArea >= 0)) continue;
      const area = Math.abs(signedArea);
      const x = rect.left + (handoffCentre.x + 1) * rect.width / 2;
      const y = rect.top + (1 - handoffCentre.y) * rect.height / 2;
      candidates.push({x, y, area});
    }
    if (!candidates.length) return null;
    candidates.sort((first, second) => second.area - first.area);
    let best = null;
    for (const candidate of candidates) {
      if (document.elementFromPoint(candidate.x, candidate.y) === canvas) { best = candidate; break; }
    }
    if (!best) return null;
    const hit = pick({clientX:best.x, clientY:best.y});
    const start = (hit?.faceIndex ?? -1) * 3;
    return hit?.object === mesh && hit.material === section.material && start >= section.start && start < section.end
      ? {x:best.x, y:best.y} : null;
  }

  function frame(keepDirection = false, smooth = false, focusBox = null, keepArrival = false) {
    // Fit/ground always use the authored arrangement, including a manual
    // request while the optional separation is partway through.
    if (!keepArrival) api.resetModelArrival?.();
    if (showcaseDuo?.state().separating) showcaseDuo.settle();
    const measureParts = () => focusBox ? [focusBox] : worldBoxes();
    const parts = api.withUnscaledModel ? api.withUnscaledModel(measureParts) : measureParts();
    const box = parts.reduce((box,part)=>box.union(part),new THREE.Box3());
    if (box.isEmpty()) return;
    const center = box.getCenter(new THREE.Vector3());
    const size = box.getSize(new THREE.Vector3());
    const scale = Math.max(size.x, size.y, size.z) || 1;
    const direction = keepDirection || view === 'custom'
      ? camera.position.clone().sub(controls.target).normalize()
      : new THREE.Vector3(...directions[view]).normalize();
    if (!direction.lengthSq()) direction.set(0,0,1);
    const up = view === 'top' ? new THREE.Vector3(0,0,-1) : new THREE.Vector3(0,1,0);
    const right = new THREE.Vector3().crossVectors(up, direction).normalize();
    // A free orbit can approach the pole. Preserve a valid basis for both framing and lookAt.
    if (right.lengthSq() < 1e-8) { up.set(0,0,-1); right.crossVectors(up, direction).normalize(); }
    const vertical = new THREE.Vector3().crossVectors(direction, right).normalize();
    const tanV = Math.tan(THREE.MathUtils.degToRad(camera.fov / 2));
    const tanH = tanV * camera.aspect;
    let distance = scale * .1;
    // Frame each part's bounds, avoiding empty corners of the combined box around tails/weapons.
    for (const part of parts) for (const x of [part.min.x, part.max.x]) for (const y of [part.min.y, part.max.y]) for (const z of [part.min.z, part.max.z]) {
      const corner = new THREE.Vector3(x,y,z).sub(center);
      distance = Math.max(distance, corner.dot(direction) + Math.max(Math.abs(corner.dot(right)) / tanH, Math.abs(corner.dot(vertical)) / tanV) * 1.08);
    }
    finishCamera(false);
    const damping = controls.enableDamping;
    controls.enableDamping = false; controls.update();
    const position = center.clone().addScaledVector(direction, distance);
    if (smooth && !capture && cameraMotionAllowed()) {
      cameraMove = {start:performance.now(),from:camera.position.clone(),to:position,
        fromTarget:controls.target.clone(),target:center,fromUp:camera.up.clone(),up,damping,
        spring:!!window.AtelierMotion?.isExpressive?.()};
    } else {
      camera.up.copy(up); controls.target.copy(center); camera.position.copy(position);
      controls.update(); controls.enableDamping = damping;
    }
    camera.near = Math.max(scale / 1000, .00001); camera.far = distance + scale * 100;
    controls.minDistance = scale * .01; controls.maxDistance = distance + scale * 50;
    camera.updateProjectionMatrix();
    if (!focusBox) { grid.position.set(center.x, box.min.y - scale * .001, center.z); grid.scale.setScalar(scale / 200); }
    fitOnResize = true;
    invalidate();
  }

  function finishCamera(complete = true) {
    weightedMotion = null;
    if (!cameraMove) return;
    if (complete) { camera.position.copy(cameraMove.to); camera.up.copy(cameraMove.up); controls.target.copy(cameraMove.target); controls.update(); }
    controls.enableDamping = cameraMove.damping; cameraMove = null;
  }
  // Mesh · Weighted settle: subtle damped angular momentum when switching forms or reloading meshes,
  // immediately yielding to pointer or camera input.
  function weightedSettle(deltaDeg = 3.2) {
    if (reducedMotion.matches || document.hidden || capture || cameraMove) return;
    if (window.AtelierMotionPolicy?.allows(3) === false) return;
    window.AtelierFoley?.mesh?.();
    const baseOffset = camera.position.clone().sub(controls.target);
    if (!baseOffset.lengthSq()) return;
    weightedMotion = { start: performance.now(), dur: 380, baseOffset, rad: THREE.MathUtils.degToRad(deltaDeg) };
    invalidate();
  }
  const _yAxis = new THREE.Vector3(0, 1, 0), _weightedOff = new THREE.Vector3();
  const _axisInv = new THREE.Quaternion(), _axisVec = new THREE.Vector3(), _axisLastQ = new THREE.Quaternion(NaN, NaN, NaN, NaN);
  const _axisSpecs = [['x', 1, 0, 0], ['y', 0, 1, 0], ['z', 0, 0, 1]];
  const _arcOrientation = new THREE.Quaternion();
  const _arcOffset = new THREE.Vector3();
  const _arcBack = new THREE.Vector3(0,0,1);
  function updateCamera() {
    const solve = window.AtelierMotion?.springs?.solve;
    if (cameraMove?.arc) {
      const arc = cameraMove.arc;
      if (capture || !reviewMotionAllowed(3) || document.documentElement?.dataset?.palette === 'contrast') { finishCamera(); return; }
      const useSpring = !!cameraMove.spring && typeof solve === 'function';
      const t = Math.min(1, (performance.now() - cameraMove.start) / (useSpring ? 340 : 220));
      if (t >= 1) { finishCamera(); return; }
      const eased = useSpring ? solve(t, 0.82, 7.5) : t*t*(3-2*t);
      _arcOrientation.slerpQuaternions(arc.from, arc.to, eased);
      // Orbit around the current subject target, never chord through it.
      camera.position.copy(cameraMove.target).add(_arcOffset.copy(_arcBack)
        .applyQuaternion(_arcOrientation).multiplyScalar(arc.distance));
      camera.quaternion.copy(_arcOrientation);
      return;
    }
    if (cameraMove) {
      if (capture || !cameraMotionAllowed()) { finishCamera(); return; }
      const useSpring = !!cameraMove.spring && typeof solve === 'function';
      const t = Math.min(1,(performance.now()-cameraMove.start)/(useSpring ? 340 : 260));
      const eased = t >= 1 ? 1 : (useSpring ? solve(t, 0.82, 7.5) : 1-(1-t)**3);
      camera.position.lerpVectors(cameraMove.from,cameraMove.to,eased);
      controls.target.lerpVectors(cameraMove.fromTarget,cameraMove.target,eased);
      camera.up.lerpVectors(cameraMove.fromUp,cameraMove.up,eased).normalize(); controls.update();
      if (t===1) finishCamera();
      return;
    }
    if (weightedMotion) {
      const t = Math.min(1, (performance.now() - weightedMotion.start) / weightedMotion.dur);
      const angle = t >= 1 ? 0 : Math.sin(Math.PI * 1.45 * t) * Math.exp(-3.4 * t) * weightedMotion.rad;
      _weightedOff.copy(weightedMotion.baseOffset).applyAxisAngle(_yAxis, angle);
      camera.position.copy(controls.target).add(_weightedOff);
      camera.lookAt(controls.target);
      if (t >= 1) weightedMotion = null;
    }
  }
  function updateAxes() {
    const q = camera.quaternion;
    if (Math.abs(q.x - _axisLastQ.x) < 1e-6 && Math.abs(q.y - _axisLastQ.y) < 1e-6
        && Math.abs(q.z - _axisLastQ.z) < 1e-6 && Math.abs(q.w - _axisLastQ.w) < 1e-6) return;
    _axisLastQ.copy(q);
    _axisInv.copy(q).invert();
    for (const [name, ax, ay, az] of _axisSpecs) {
      _axisVec.set(ax, ay, az).applyQuaternion(_axisInv);
      const line = $('viewport-axis-'+name), text = $('viewport-axis-label-'+name);
      line.setAttribute('x2',String(36+_axisVec.x*23)); line.setAttribute('y2',String(36-_axisVec.y*23));
      text.setAttribute('x',String(36+_axisVec.x*29)); text.setAttribute('y',String(39-_axisVec.y*29));
      line.style.opacity = text.style.opacity = String(.6+(_axisVec.z+1)*.2);
    }
  }

  function portrait() {
    return showcaseMode || !api.ready() ? null : portraitSubject(api.objects(), api.materials().data, api.meshPath);
  }
  function refresh() {
    invalidate();
    syncGameStage();
    const objects = api.objects(), visible = objects.filter(o => o.root.visible);
    let triangles = 0;
    for (const object of visible) object.root.traverseVisible(mesh => {
      if (mesh.isMesh) triangles += Math.floor((mesh.geometry.index?.count || mesh.geometry.attributes.position?.count || 0) / 3);
    });
    $('viewport-stats').textContent = objects.length ? `${visible.length} / ${objects.length} objects · ${triangles.toLocaleString()} triangles` : 'No model loaded';
    $('viewport-hidden').hidden = !objects.length || !!visible.length;
    const floor = gameBackdrop() ? gameGrid : showcaseMode ? showcaseGrid : showGrid;
    grid.visible = floor && !!visible.length; $('viewport-grid').setAttribute('aria-pressed', String(floor));
    for (const id of ['viewport-fit','viewport-view','viewport-wireframe','viewport-poster','viewport-share-card','viewport-galacta-portrait','viewport-spec-sheet','viewport-turnaround','viewport-turntable','viewport-turntable-webm','viewport-qa-ghost','viewport-qa-backfaces','viewport-qa-stress']) if ($(id)) $(id).disabled = !visible.length;
    for (const id of ['viewport-poster','viewport-share-card','viewport-galacta-portrait','viewport-spec-sheet','viewport-turnaround','viewport-turntable','viewport-turntable-webm']) if ($(id)) $(id).disabled ||= !api.ready();
    for (const id of ['viewport-edited','viewport-original','viewport-wipe']) $(id).disabled = !Object.keys(api.materials().data).length;
    $('viewport-regions').disabled = !Object.values(api.materials().data).some(d => d.dyeable);
    for (const [id,title] of editingControls) {
      const control = $(id);
      if (!control) continue;
      control.disabled ||= showcaseMode;
      control.title = showcaseMode ? 'Turn off Showcase to use this control'
        : (id === 'viewport-original' || id === 'viewport-wipe') && hasHairSwap()
        ? 'Original materials on the current haircut. Use Showcase to compare the original model.' : title;
    }
    if (meshQa && $('viewport-qa-section')?.open) syncMeshQaUI();
    $('viewport-face').hidden = !portrait();
    $('viewport-show-all').disabled = objects.every(o => o.root.visible);
    syncComparisonChrome();
    api.comparisonChanged?.();
  }

  function syncComparisonChrome() {
    const visible = comparison === 'wipe' && !showcaseMode;
    $('viewport-comparison').hidden = !visible;
    if (!visible) clearComparisonPin();
    proof.hidden = !visible;
    const {data, edited} = api.materials();
    const part = api.selectedPart?.();
    const current = data[part];
    const {project, skin} = api.context?.() || {};
    const target = JSON.stringify([project, skin, part, current?.mesh_game_rel, current?.slot_index, current?.slot_name, current?.game_rel]);
    if (target !== proofTarget) {
      proofTarget = target;
      pinnedProof = null;
      proofSignature = '';
      proofExpanded = false;
      proofExtra.scrollTop = 0;
      if (visible && document.activeElement === proofExtra) proofToggle.focus({preventScroll: true});
    }
    if (!visible) return;
    const canPin = verifiedBinding(current) && !current.preview_game_rel && api.savedMaterial?.(current)
      && !!(current.colors?.length || current.scalars?.length);
    const pinLabel = pinnedProof ? 'Clear reference' : 'Pin saved values';
    if (proofPin.textContent !== pinLabel) proofPin.textContent = pinLabel;
    const hidePin = !pinnedProof && (!canPin || !api.ready());
    if (hidePin && document.activeElement === proofPin) proofLabel.focus({preventScroll: true});
    proofPin.hidden = hidePin;
    proofScope.hidden = !pinnedProof;
    const scope = pinnedProof
      ? 'Saved values pinned for this part. The model still shows game original versus current preview.' : '';
    if (proofScope.textContent !== scope) proofScope.textContent = scope;
    if (pinnedProof) proofPin.setAttribute('aria-describedby', proofScope.id);
    else proofPin.removeAttribute('aria-describedby');
    const baseline = pinnedProof || originalProof.get(part);
    const values = !current || !baseline ? [] : materialProofRows(baseline, current, edited[part]);
    const title = current ? `Material values · ${api.label(part)}` : 'Material values';
    const empty = !current ? 'Select a part to compare its known values.'
      : !baseline ? 'Original values unavailable for this part.'
      : pinnedProof ? 'No known values differ from the reference.'
      : 'No changed values shared by the original and edited material.';
    const signature = JSON.stringify([target, title, empty, values, !!pinnedProof]);
    if (signature === proofSignature) return;
    proofSignature = signature;
    proof.dataset.pinned = String(!!pinnedProof);
    const pair = pinnedProof ? 'pinned saved to current preview' : 'original to edited';
    proofSummary.setAttribute('aria-label', `Changed values, ${pair}`);
    proofExtra.setAttribute('aria-label', `Additional changed values, ${pair}`);
    proofLabel.textContent = title;
    proofNote.textContent = empty;
    proofNote.hidden = !!values.length;
    proofSummary.hidden = !values.length;
    const row = ({name, before, after}) => {
      const item = document.createElement('li');
      item.append(name + ' ');
      if (pinnedProof) {
        for (const [label, value] of [['Pinned saved', before], ['Current preview', after]]) {
          const cell = document.createElement('span');
          const header = document.createElement('span');
          header.textContent = label;
          const detail = document.createElement('code');
          detail.textContent = value;
          cell.append(header, detail);
          item.append(cell);
        }
      } else {
        const delta = document.createElement('code');
        delta.textContent = `${before} → ${after}`;
        item.append(delta);
      }
      return item;
    };
    proofSummary.replaceChildren(...values.slice(0, 2).map(row));
    proofExtra.replaceChildren(...values.slice(2).map(row));
    proofExtraCount = Math.max(0, values.length - 2);
    if (!proofExtraCount) {
      proofExpanded = false;
      if (document.activeElement === proofToggle || document.activeElement === proofExtra) proofLabel.focus({preventScroll: true});
    }
    syncProofDisclosure();
  }

  function clearComparisonPin() {
    window.AtelierMotion?.choiceDetent?.clear($('viewport-comparison'));
  }

  function setComparison(mode) {
    const entered = mode === 'wipe' && comparison !== mode;
    invalidate();
    comparison = mode;
    for (const value of ['edited','original','wipe']) $('viewport-' + value).setAttribute('aria-pressed', String(value === mode));
    syncComparisonChrome();
    if (mode !== 'wipe') clearComparisonPin();
    if (entered && !$('viewport-comparison').hidden) {
      window.AtelierMotion?.choiceDetent?.mark($('viewport-comparison'), $('viewport-wipe-line'));
    }
    api.comparisonChanged?.();
  }

  function hasHairSwap() {
    return Object.values(api.materials().data).some(info => info.hair_swap);
  }

  async function loadTexture(url, stamp, original = true, slot = 'map', owned = originalTextures) {
    if (stamp !== revision) throw new DOMException('Preview changed', 'AbortError');
    const decoded = slot === translucentTextureSlot('yggrootRuneAtlas')
      ? await loadYggrootRuneAtlas(path => api.texture(path))
      : await api.texture(url);
    if (stamp !== revision) { decoded.dispose(); throw Error('Preview changed'); }
    const texture = preparePreviewTexture(decoded, slot, renderer);
    textures.add(texture);
    if (original) owned.add(texture);
    return texture;
  }

  function loadOriginals() {
    if (originalPromise) return originalPromise;
    const stamp = revision;
    originalPromise = readOriginalSet(api.materials(), originals, originalTextures, false).catch(error => {
      if (stamp === revision) originalPromise = null;
      throw error;
    });
    return originalPromise;
  }

  // Wipe shows the current mesh with its unedited materials. Side-by-side
  // also needs stock hair for the separate, unmodified mesh on the left.
  async function loadStockHair(rel, stock) {
    let item = stockHair.get(rel);
    if (!item) {
      item = {materials:new Map()};
      item.pending = readOriginalSet(stock, item.materials, new Set(), true);
      stockHair.set(rel, item);
    }
    try {
      await item.pending;
      return item.materials;
    } catch (error) {
      if (stockHair.get(rel) === item) stockHair.delete(rel);
      throw error;
    }
  }

  async function readOriginalSet({data, byName}, destination, owned, stock) {
    const stamp = revision;
    const load = (url, slot) => loadTexture(url, stamp, true, slot, owned);
    // Stock rows also include retained face slots for shadow matching. Only
    // the replaced slots need a complete original hair surface.
    const current = stock ? api.materials().data : null;
    const reads = new Map(Object.keys(byName).filter(name => data[name]?.game_rel).map(name => {
      const {game_rel, preview_game_rel, mesh_game_rel, slot_name} = data[name];
      const materialPath = preview_game_rel || game_rel;
      const read = api.fetch(`/api/material_original?game_rel=${encodeURIComponent(materialPath)}`).then(r => r.json())
        .then(result => {
          if (!result.ok) throw Error(result.error || 'Original material unavailable');
          if (current?.[name]?.hair_swap && (result.game_rel !== materialPath || result.material_error ||
              result.preview_omitted || result.surface?.preview_omitted)) {
            throw Error('Cannot verify the original hair material.');
          }
          return {...result, mesh_game_rel, slot_name, slot_index:data[name].slot_index, hair_swap:!!data[name].hair_swap};
        });
      return [name, read];
    }));
    const entries = [];
    const originalShadows = Promise.allSettled(Array.from(reads, async ([name, read]) => [name, await read]))
      .then(results => hairShadowSources(Object.fromEntries(results.filter(read => read.status === 'fulfilled').map(read => read.value)), data));
    const textureReads = new Map();
    const originalMap = (rel, slot, limit = '') => {
      if (!rel) return null;
      const key = `${slot}:${rel}`;
      if (!textureReads.has(key)) textureReads.set(key,
        load(`/api/texture_png?game_rel=${encodeURIComponent(rel)}&original=1${limit}`, slot));
      return textureReads.get(key);
    };
    const jobs = Object.entries(byName).map(async ([name, materials]) => {
      const info = data[name];
      if (!info?.game_rel) {
        // Unmatched slots cannot be edited in this studio; retain their unmodified decoded form.
        for (const material of materials) destination.set(material,material.clone());
        return;
      }
      const [result, shadows] = await Promise.all([reads.get(name), originalShadows]);
      if (stamp !== revision) throw new DOMException('Preview changed', 'AbortError');
      if (!stock) originalProof.set(name, {colors: result.colors || [], scalars: result.scalars || []});
      const tex = result.textures || {}, roles=api.textureRoles(result);
      const opacity = previewOpacityMap(result, roles).path;
      if (current?.[name]?.hair_swap) {
        const masked = /^(?:BLEND_)?Masked$/i.test(result.surface?.blend_mode);
        if (typeof roles.basecolor !== 'string' || !roles.basecolor.trim() ||
            (masked && (typeof opacity !== 'string' || !opacity.trim() || opacity !== roles.opacity))) {
          throw Error('Missing original hair colour or mask.');
        }
      }
      const detail = characterSurfaceDetails(result, roles);
      const effectMaps = Object.entries(previewEffects(result)?.maps || {});
      const materialPath = encodeURIComponent(info.preview_game_rel || info.game_rel);
      const eyeUrl = `/api/eye_texture?size=${eyePreviewSize}&game_rel=${materialPath}&original=1`;
      const emissive = roles.emissive ? originalMap(roles.emissive, 'emissiveMap')
        : result.eye_emission ? load(eyeUrl + '&layer=emissive', 'eyeEmissiveMap') : null;
      const layers = await Promise.allSettled([
        result.eye_preview
        ? load(eyeUrl, result.eye_atlas ? 'eyeAtlasMap' : 'map')
        : tex.DyeingTexture && !result.inherited_textures?.DyeingTexture
        ? load(`/api/dye_texture?game_rel=${materialPath}&original=1`)
        : originalMap(roles.basecolor, 'map'),
        emissive, originalMap(opacity, 'alphaMap'),
        originalMap(detail.normal, 'normalMap', '&max_dim=1024'),
        originalMap(shadows.get(name)?.path, 'aoMap', '&max_dim=1024'),
        originalMap(detail.orm, 'roughnessMap', '&max_dim=1024'),
        originalMap(detail.specular, 'gallerySpecularMap', '&max_dim=1024'),
        originalMap(detail.anisotropy, 'galleryHairMap', '&max_dim=1024'),
        originalMap(detail.shift, 'galleryHairShift', '&max_dim=1024'),
        originalMap(detail.noise, 'galleryHairNoise', '&max_dim=1024'),
        ...effectMaps.map(([key, path]) => originalMap(path, translucentTextureSlot(key), key === 'flipbook' ? '&max_dim=2048' : '&max_dim=1024')),
      ]);
      if (stamp !== revision) return;
      const requiredFailure = layers.slice(0, 3).find(layer => layer.status === 'rejected');
      if (requiredFailure) throw requiredFailure.reason;
      if (layers[4].status === 'rejected' && (shadows.get(name)?.stockOnly ||
          (stock && hairShadowSources(current).get(name)?.stockOnly))) throw layers[4].reason;
      const [map, emissiveMap, alphaMap, normalMap, aoMap, orm, specular, hair, shift, noise, ...effectTextures] = layers.map(layer => layer.value ?? null);
      const translucentMaps = Object.fromEntries(effectMaps.map(([key], index) => [key, effectTextures[index]]));
      for (const material of materials) {
        const original = stock ? new THREE.MeshStandardMaterial({roughness:.85}) : material.clone();
        original.map = map; original.emissiveMap = emissiveMap;original.alphaMap=alphaMap;
        if (normalMap || material.normalMap?.userData.surfaceDetail) original.normalMap = normalMap;
        if (aoMap || material.aoMap?.userData.surfaceDetail) original.aoMap = aoMap;
        original.gallerySpecularMap = specular;
        original.galleryHairMap = hair;
        original.galleryHairShift = shift;
        original.galleryHairNoise = noise;
        original.translucentMaps = translucentMaps;
        if (orm) applyPreviewOrm(original, orm, result);
        else if (material.roughnessMap?.userData.surfaceDetail) {
          original.roughnessMap = original.metalnessMap = null;
          original.roughness = .85; original.metalness = 0;
        }
        api.applySurface(original,result);
        api.tintOriginal(original, result);
        destination.get(material)?.dispose(); destination.set(material, original);
      }
      if (!stock && !info.preview_hidden) entries.push({info: result, materials: materials.map(m => destination.get(m))});
    });
    const results = await Promise.allSettled(jobs);
    if (stamp !== revision) throw Error('Preview changed');
    const failure = results.find(r => r.status === 'rejected');
    if (failure) {
      for (const material of destination.values()) material.dispose();
      destination.clear();
      if (!stock) originalProof.clear();
      for (const texture of owned) { textures.delete(texture); texture.dispose(); }
      owned.clear();
      throw failure.reason;
    }
    if (!stock) {
      originalEntries = entries;
      return syncOriginalDetail();
    }
  }

  let preparingComparison = false;
  async function chooseComparison(mode) {
    const request = ++requestedMode, stamp = revision;
    if (mode === 'edited') {
      if (preparingComparison || comparison !== mode) api.notify('Edited textures and materials', 'info');
      preparingComparison = false;
      setComparison(mode);
      return;
    }
    preparingComparison = true;
    $('viewport-status').textContent = 'Loading original game materials…';
    $('viewport-status').dataset.kind = 'info';
    try {
      await loadOriginals();
      if (request !== requestedMode || stamp !== revision) return;
      setComparison(mode);
      if (originalDetailMissing) api.notify('Some extra surface maps are unavailable on Original.', 'warning');
      else if (hasHairSwap()) $('viewport-status').textContent = mode === 'wipe'
        ? 'Original ← drag → Edited · same haircut on both sides'
        : 'Original materials on this haircut. Use Showcase to compare the original model.';
      else $('viewport-status').textContent = mode === 'wipe' ? 'Original ← drag → Edited · 0 centres the split' : 'Original game textures and materials';
    } catch (error) {
      if (stamp === revision && request === requestedMode) api.notify(`Comparison unavailable: ${error.message}`, 'warning');
    } finally {
      if (request === requestedMode) preparingComparison = false;
    }
  }

  async function toggleRegions() {
    if (regions) { regions = false; updateRegions(); return; }
    const stamp = revision;
    $('viewport-regions').disabled = true;
    try {
      if (!regionPromise) regionPromise = Promise.all(Object.entries(api.materials().data).filter(([,d]) => d.dyeable).map(async ([name, info]) => {
        const texture = await loadTexture(`/api/dye_overlay?game_rel=${encodeURIComponent(info.game_rel)}&size=1024&v=${encodeURIComponent(info.dye_ver || '0')}`, stamp, false);
        if (stamp === revision) overlays.set(name, texture);
      }));
      await regionPromise;
      if (stamp !== revision) return;
      regions = true; updateRegions();
    } catch (error) {
      if (stamp === revision) { regionPromise = null; api.notify(`Dye regions unavailable: ${error.message}`, 'warning'); }
    } finally { if (stamp === revision) refresh(); }
  }

  function updateRegions() {
    invalidate();
    $('viewport-regions').setAttribute('aria-pressed', String(regions));
    $('viewport-region-legend').hidden = !regions || showcaseMode;
  }

  // three.js rebuilds a shader on its own for only a few changes. Texture slots, side and blending
  // also select the shader variant, so a display copy compiled before its source's maps arrived
  // must be rebuilt: otherwise a late black emissive mask leaves the whole part glowing white.
  const variantSlots=['map','alphaMap','emissiveMap','normalMap','bumpMap','aoMap','lightMap','roughnessMap','metalnessMap','displacementMap','specularMap','gradientMap'];
  const shaderVariant=m=>variantSlots.map(key=>m[key]?`${m[key].channel}:${m[key].format}`:'-').join('/')+[m.side,m.transparent,m.blending,m.vertexColors,m.flatShading,m.alphaHash,m.premultipliedAlpha,m.toneMapped,m.aoMap?.userData.hairDetail,m.userData.hasShadowUV].join();
  function displayMaterial(source, original, showcase, comic, mesh, detail) {
    if (!source.visible) return source;
    const base = original ? originals.get(source) || source : source;
    const overlay = !showcase && regions && overlays.get(source.name);
    const flat = lighting === 'flat' || lighting === 'emissive' || !!overlay;
    let pair = variants.get(base);
    if (!pair) {
      pair = {standard:base.clone(), flat:new THREE.MeshBasicMaterial(),toon:new THREE.MeshToonMaterial({gradientMap:toonGradient})}; variants.set(base, pair);
      effects.configureHairColour(pair.toon);
    }
    if(comic){
      const toon=pair.toon,oldMap=toon.map,oldAlpha=toon.alphaTest,variant=shaderVariant(toon);
      toon.color.copy(base.color||new THREE.Color(0xffffff));toon.emissive.copy(base.emissive||new THREE.Color(0));
      for(const key of ['map','alphaMap','emissiveMap','normalMap','bumpMap','aoMap','displacementMap'])toon[key]=base[key]||null;
      for(const key of ['side','transparent','opacity','alphaTest','depthWrite','depthTest','blending','emissiveIntensity','normalMapType','bumpScale','aoMapIntensity','displacementScale','displacementBias'])if(base[key]!==undefined)toon[key]=base[key];
      if(base.normalScale)toon.normalScale.copy(base.normalScale);toon.wireframe=false;toon.clippingPlanes=null;toon.visible=source.visible;
      detail?.apply(base, toon);
      toon.vertexColors = base.vertexColors;
      toon.userData.hasShadowUV = base.userData.hasShadowUV;
      if(oldMap!==toon.map||oldAlpha!==toon.alphaTest||variant!==shaderVariant(toon))toon.needsUpdate=true;
      if (base.translucency?.kind === 'warlockRing') effects.tint(toon, base, true);
      return toon;
    }
    const material = flat ? pair.flat : pair.standard;
    const highlights = lighting === 'studio' ? base.userData.studioHighlights : null;
    const shade = lighting === 'hero-gallery' ? base.userData.galleryShade :
      highlights?.hair && !base.galleryHairMap ? null : highlights;
    const oldMap = material.map, oldWireframe = material.wireframe, variant = shaderVariant(material);
    if (flat) {
      material.map = overlay || (lighting === 'emissive' ? base.emissiveMap : base.map);
      material.color.copy(lighting === 'emissive' && !overlay ? base.emissive : overlay ? new THREE.Color(0xffffff) : base.color);
      if (lighting === 'emissive' && !overlay) material.color.multiplyScalar(base.emissiveIntensity || 0);
      material.side = base.side; material.transparent = base.transparent; material.opacity = base.opacity;
      material.alphaTest = base.alphaTest; material.alphaMap = base.alphaMap; material.depthWrite = base.depthWrite;
      material.aoMap = !overlay && lighting === 'flat' && base.aoMap?.userData.hairDetail ? base.aoMap : null;
      material.userData.hasShadowUV = base.userData.hasShadowUV;
      material.vertexColors = !overlay && lighting !== 'emissive' && base.vertexColors;
      material.toneMapped = lighting === 'emissive' && !overlay;
    } else {
      material.copy(base);
      detail?.apply(base, material);
      material.gallerySpecularMap = shade?.specular ? base.gallerySpecularMap : null;
      material.galleryHairMap = shade?.hair ? base.galleryHairMap : null;
      material.galleryHairShift = shade?.hair ? base.galleryHairShift : null;
      material.galleryHairNoise = shade?.hair ? base.galleryHairNoise : null;
    }
    material.wireframe = !showcase && wireframe;material.visible=source.visible;
    // Tween disposable display colors in linear space, preserving exact saved values.
    if (!overlay) effects.tint(material, base, showcase, lighting === 'emissive', material.isMeshStandardMaterial ? shade : null, mesh);
    if (oldMap !== material.map || oldWireframe !== material.wireframe || variant !== shaderVariant(material)) material.needsUpdate = true;
    return material;
  }

  // Showcase honours View settings; the canonical mod-card poster ignores them.
  function renderPass(original = false, showcase = false, comic=false,canonical=false, interactive=false) {
    const restore = [];
    const gridVisible=grid.visible,toon=comic&&lighting!=='hero-gallery'&&(canonical||!['flat','emissive'].includes(lighting));
    const {showAbilityWeapons} = api.materials();
    // Side-by-side Showcase loads independent geometry. Avoid giving just
    // the editable figure additional relief, and keep mod-card art unchanged.
    const detail = canonical || showcaseDuo?.state().active ? null : original ? originalDetail : api.editedDetail;
    // Flat and Emissive also borrow Studio lights when a poster switches to toon shading.
    const liveRig = canonical && followCamera ? readLighting() : null;
    try {
    if (liveRig) writeLightPreset(LIGHT_PRESETS['studio-fixed']);
    if(canonical)grid.visible=false;
    const inspect = api.oracleLayer?.(interactive && !showcase && !original && comparison === 'edited' &&
      !regions && !wireframe && (lighting === 'flat' || lighting === 'studio'));
    modelRoot.traverse(mesh => {
      if (!mesh.isMesh) return;
      restore.push([mesh, mesh.material]);
      const shown = m => m.userData?.heldDuplicate || (m.userData?.previewAbilityWeapon && !showAbilityWeapons)
        ? replacedCopy : !m.visible ? m : (inspect?.(m) || displayMaterial(m, original, showcase, toon, mesh, detail));
      mesh.material = Array.isArray(mesh.material) ? mesh.material.map(shown) : shown(mesh.material);
      if (interactive) preparation.observe(mesh);
    });
      if (interactive && !preparation.ready()) return false;
      if (interactive && comic) showcaseDuo?.tick();
      if (interactive && !showcase) api.advanceTextureScan?.();
      const previousClear = renderer.autoClear;
      try {
        if (!canonical && gameBackdrop() && gameStage.render(renderer)) renderer.autoClear = false;
        if (lighting === 'hero-gallery' && !canonical && !(regions && !showcase)) {
          effects.renderGallery(() => renderer.render(scene, camera), uvMarker);
        } else withViewLights(followCamera, () => renderer.render(scene, camera));
      } finally { renderer.autoClear = previousClear; }
      if (inspect) api.checkOracle?.();
      if (!canonical && lighting !== 'flat' && !(regions && !showcase)) effects.drawBloom();
      if (interactive && comic && showcaseMode && !showcasePresented) {
        showcasePresented = true;
        if (showcaseBackdrop) showcaseBackdrop.hidden = false;
      }
    }
    finally {
      if (liveRig) drawLighting(liveRig, liveRig, 1);
      if (interactive) preparation.finish();
      for (const [mesh, material] of restore) mesh.material = material;
      grid.visible = gridVisible;
    }
  }

  function render(showcase = false,comic=showcaseMode,canonical=false) {
    const captured=showcase;
    if (captured || canonical || capture) api.resetModelArrival?.();
    if (captured || canonical) showcaseDuo?.settle();
    if (captured || canonical || capture || comic || comparison === 'wipe') api.stopTextureScan?.();
    const separating = !captured && !canonical && showcaseDuo?.state().separating;
    meshQa?.syncPose();
    showcaseDuo?.syncPose();
    const moving = () => separating || !!cameraMove || !!weightedMotion || !!lightingMove || effects.moving() || (gameBackdrop() && gameStage.moving());
    if (captured || capture) finishLighting(); else updateLighting();
    if (captured || canonical || capture || showcaseMode) api.settleArtwork?.();
    effects.beginFrame();
    showcase ||= comic;
    if (!captured) { updateCamera(); updateAxes(); }
    if (uvAnchor && !captured) {
      if ((api.deforming?.() && performance.now() - uvTouched > 250) ||
          !resolveUvAnchor(uvAnchor)) clearUvMarker();
      else positionUvMarker();
    }
    // Alternate render passes (capture/wipe) must not contain inspection ink.
    uvMarker.visible = !!uvAnchor && !showcase && !capture;
    const originalFor = material => originals.get(material);
    if (comparison !== 'wipe' || showcase) {
      if (renderPass(!showcase && comparison === 'original', showcase, comic, canonical, !captured && !capture && !canonical) === false) return true;
      if (!showcase && effects.drawOutline(related || hovered, comparison === 'original' ? originalFor : null,
        false, capture ? null : preparation)) return true;
      return moving();
    }
    const size = renderer.getSize(new THREE.Vector2());
    const divider = Math.round(size.x * Number($('viewport-wipe-range').value) / 100);
    renderer.setScissorTest(true);
    try {
      renderer.setScissor(0, 0, divider, size.y); renderPass(true); effects.drawOutline(related || hovered, originalFor);
      renderer.setScissor(divider, 0, size.x - divider, size.y); renderPass(false); effects.drawOutline(related || hovered);
    } finally { renderer.setScissorTest(false); }
    return moving();
  }

  function pick(event) {
    const rect = renderer.domElement.getBoundingClientRect();
    if (!rect.width || !rect.height) return null;
    pointer.set((event.clientX - rect.left) / rect.width * 2 - 1, -(event.clientY - rect.top) / rect.height * 2 + 1);
    raycaster.setFromCamera(pointer, camera);
    return surfaceAtRay();
  }

  const hoverHint = $('viewport-hover');
  function clearHover() {
    if (hoverFrame) cancelAnimationFrame(hoverFrame);
    if (hoverTimer) clearTimeout(hoverTimer);
    hoverFrame = hoverTimer = 0;
    pendingHover = null;
    if (hovered && !related) invalidate();
    hovered = null;
    hoverHint.hidden = true;
    if (uvOpen) uvInspector?.hover?.(null);
  }
  function queueHover() {
    if (hoverFrame || hoverTimer) return;
    hoverFrame = requestAnimationFrame(now => {
      hoverFrame = 0;
      if (!pendingHover || document.hidden || capture) return;
      // A heavy posed mesh shouldn't be raycast at the mouse's report rate or at a 144 Hz
      // display's refresh rate. Keep the most recent coordinates for the next sample.
      const delay = 1000 / 30 - (now - lastHover);
      if (delay > 2) {
        hoverTimer = setTimeout(() => { hoverTimer = 0; queueHover(); }, delay);
        return;
      }
      const hit = pick(pendingHover);
      pendingHover = null; lastHover = performance.now();
      const next = hit?.name || null;
      if (hovered !== next && !related) invalidate();
      hovered = next;
      if (uvOpen) uvInspector?.hover?.(hit);
      const text = !next ? '' : api.pickingArea?.()
        ? `${api.label(next)} · Click to pick area · Esc to cancel` : api.pickingColour?.()
        ? `${api.label(next)} · Click to pick colour · Esc to cancel`
        : `${api.label(next)} · ${uvOpen ? 'Click to inspect UVs' : 'Click to select'} · Double-click to frame`;
      if (hoverHint.textContent !== text) hoverHint.textContent = text;
      hoverHint.hidden = !next;
    });
  }
  renderer.domElement.addEventListener('pointermove', event => {
    if (event.buttons || capture || event.pointerType === 'touch') { clearHover(); return; }
    pendingHover = {clientX: event.clientX, clientY: event.clientY};
    queueHover();
  });
  renderer.domElement.addEventListener('pointerleave', clearHover);
  renderer.domElement.addEventListener('pointercancel', () => { down = null; clearHover(); });
  renderer.domElement.addEventListener('pointerdown', event => {
    clearHover();
    down = {x:event.clientX, y:event.clientY, button:event.button};
  });
  // The first click may open Colours and move the model. A native double
  // click still belongs to the surface under the first press.
  renderer.domElement.addEventListener('mousedown', event => {
    if (event.detail !== 2) firstPick = null;
    else if (down) down.repeat = true;
  });
  document.addEventListener('visibilitychange', () => { if (document.hidden) clearHover(); });
  renderer.domElement.addEventListener('pointerup', event => {
    if (!capture && down?.button === 0 && Math.hypot(event.clientX-down.x, event.clientY-down.y) < 5) {
      if (down.repeat && firstPick) { down = null; return; }
      const hit = pick(event);
      firstPick = null;
      if (api.pickingArea?.()) {
        if (hit) api.pickArea?.(hit);
      } else if (api.pickingColour?.()) {
        if (hit) api.pickColour?.(hit);
      } else if (hit && api.pickMaterial(hit.name, false, hit) !== false) {
        uvSurface = firstPick = hit;
        if (uvOpen) uvInspector?.select(hit);
      }
    }
    down = null;
  });
  renderer.domElement.addEventListener('dblclick', event => {
    if (capture || event.button !== 0 || api.pickingArea?.() || api.pickingColour?.()) return;
    const hit = firstPick || pick(event);
    firstPick = null;
    if (!hit) return;
    api.resize();
    hit.object.updateWorldMatrix(true,false);
    if (hit.object.isSkinnedMesh) hit.object.computeBoundingBox();
    frame(true,true,new THREE.Box3().setFromObject(hit.object));
    event.preventDefault();
  });
  controls.addEventListener('start', () => { api.resetModelArrival?.(); clearPoseGuide(); finishCamera(false); fitOnResize = false; view = 'custom'; $('viewport-view').value = view; clearHover(); });

  const orbitViews = new Set(['front','right','back','left']);
  function chooseView(value) {
    const select = $('viewport-view');
    if (capture || !Object.hasOwn(directions, value)) { select.value = view; return; }
    api.resetModelArrival?.();
    // A preset can be selected before the observer sees the View panel.
    // Fit against its new width before locking the chosen orbit distance.
    api.resize();
    view = value; select.value = value;
    if (!orbitViews.has(value) || bounds().isEmpty()) { frame(); return; }

    finishCamera(false);
    const target = controls.target.clone();
    const start = camera.position.clone(), fromQ = camera.quaternion.clone();
    const distance = start.distanceTo(target);
    if (distance < 1e-6) { frame(); return; }
    const up = new THREE.Vector3(0,1,0);
    const to = target.clone().addScaledVector(_arcOffset.fromArray(directions[value]), distance);
    const damping = controls.enableDamping;
    controls.enableDamping = false; controls.update();
    // Named view steps change direction, not the user's pan target or zoom.
    // Prevent late automatic framing from silently replacing that decision.
    fitOnResize = false;
    const toQ = new THREE.Quaternion().setFromRotationMatrix(new THREE.Matrix4().lookAt(to, target, up));
    controls.target.copy(target);
    if (reviewMotionAllowed(3) && document.documentElement?.dataset?.palette !== 'contrast' && fromQ.angleTo(toQ) > 1e-4) {
      camera.position.copy(start); camera.quaternion.copy(fromQ);
      cameraMove = {start:performance.now(),to,target,up,damping,
        spring:!!window.AtelierMotion?.isExpressive?.() && typeof window.AtelierMotion?.springs?.solve === 'function',
        arc:{from:fromQ,to:toQ,distance}};
    } else {
      camera.position.copy(to); camera.up.copy(up); controls.update(); controls.enableDamping = damping;
    }
    invalidate();
  }
  $('viewport-view').addEventListener('change', event => chooseView(event.target.value));
  $('viewport-fit').addEventListener('click', () => frame(true,true));
  $('viewport-face').addEventListener('click', () => {
    if (capture) return;
    api.resetModelArrival?.();
    const box = portraitBox(portrait());
    if (!box) {
      api.notify('Show one body with visible eyes to frame the face.', 'warning');
      return;
    }
    frame(true, true, box);
    fitOnResize = false;
  });
  $('viewport-wireframe').addEventListener('click', () => { wireframe = !wireframe; $('viewport-wireframe').setAttribute('aria-pressed', String(wireframe)); invalidate(); });
  $('viewport-grid').addEventListener('click', () => {
    if (gameBackdrop()) gameGrid = !gameGrid;
    else if (showcaseMode) showcaseGrid = !showcaseGrid;
    else showGrid = !showGrid;
    refresh();
  });
  $('viewport-floor-style')?.addEventListener('change', event => {
    grid.userData.setMode?.(event.target.value);
    invalidate();
    if (!showGrid && !showcaseMode) { showGrid = true; refresh(); }
  });
  new MutationObserver(() => { grid.userData.syncTheme?.(); invalidate(); }).observe(document.documentElement,
    { attributes: true, attributeFilter: ['data-theme', 'class', 'style'] });
  const LIGHT_PRESETS = {
    // Keep the neutral key, cool fill and warm edge in the same place as the view turns.
    studio: { camera:1, hemi:[0xffffff, 0x474a53, .47], key:[0xfff9f3, 1.70, 1.32, 1.55, 2.36],
      fill:[0xdcebff, .45, -1.6, .72, .56], rim:[0xffdab8, .85, 1.2, .55, -1.45], env:.43 },
    'studio-fixed': { hemi: [0xffffff, 0x474a53, .44], key: [0xfffbf6, 1.58, .9, 1.65, 2.25],
      fill: [0xd8ecff, .80, -1.45, .65, -1.85], rim: [0xffdfc2, .42, 1.35, .8, -1.7], env: .45 },
    'hero-gallery': { hemi: [0xfff4e6, 0x5d5669, .76], key: [0xffeedb, 2.05, -1, 1.8, 2.1], fill: [0xeaf0ff, .55, 1.4, .7, 1.0],
      rim: [0x90e9ff, 1.18, 1, .65, -1.6], env: .48, exposure: 1.14 },
    dramatic: { hemi: [0xb8c8e8, 0x1a1d28, .24], key: [0xfff4e4, 1.75, 1.6, 2.2, 1.0], fill: [0x66aaff, 1.35, -1.8, 1.1, -1.6], env: .28 },
    warm: { hemi: [0xfff0dc, 0x3b2d26, .52], key: [0xffe0b5, 1.65, 1.3, 1.8, 1.6], fill: [0x9ec5ff, .62, -1.4, .7, -1.2], env: .50 },
    tokyo2099: { hemi: [0x6c8cff, 0x1b0f30, .36], key: [0x82e8ff, 1.40, 1.4, 1.9, 1.3], fill: [0xff5ec4, 1.18, -1.7, .9, -1.3], env: .26 },
    klyntar: { hemi: [0x7c528e, 0x120814, .24], key: [0xffd8be, 1.25, 1.5, 2.3, .9], fill: [0xb33872, .95, -1.6, .6, -1.4], env: .18 },
    wakanda: { hemi: [0xfff6e5, 0x614934, .64], key: [0xfff1d2, 1.95, 1.1, 2.6, 1.4], fill: [0xffc98b, .68, -1.5, .8, -1.0], env: .62 },
    yggsgard: { hemi: [0xe0eeff, 0x4f3d22, .54], key: [0xffe19c, 1.78, 1.4, 2.2, 1.5], fill: [0x8cc8ff, .85, -1.6, 1.0, -1.2], env: .54 },
  };
  function writeLightPreset(preset) {
    const [hemi, key, fill, rim] = lights;
    if (hemi) { hemi.color.setHex(preset.hemi[0]); hemi.groundColor?.setHex(preset.hemi[1]); hemi.intensity = preset.hemi[2]; }
    if (key) { key.color.setHex(preset.key[0]); key.intensity = preset.key[1]; key.position.set(preset.key[2], preset.key[3], preset.key[4]); }
    if (fill) { fill.color.setHex(preset.fill[0]); fill.intensity = preset.fill[1]; fill.position.set(preset.fill[2], preset.fill[3], preset.fill[4]); }
    if (rim) {
      rim.visible = Boolean(preset.rim);
      rim.intensity = preset.rim?.[1] ?? 0;
      // Keep a disabled rim deterministic across captures and preset changes.
      const edge = preset.rim ?? LIGHT_PRESETS.studio.rim;
      rim.color.setHex(edge[0]);
      rim.position.set(edge[2], edge[3], edge[4]);
    }
    followCamera = preset.camera ?? 0;
    scene.environmentIntensity = preset.env;
    renderer.toneMappingExposure = preset.exposure ?? 1;
  }

  function readLighting() {
    return {
      rig:lights.map(light => light && ({
        colour:light.color.clone(), ground:light.groundColor?.clone(), position:light.position.clone(),
        intensity:light.intensity, visible:light.visible,
      })),
      camera:followCamera, env:scene.environmentIntensity, exposure:renderer.toneMappingExposure,
    };
  }
  const lerpLight = THREE.MathUtils.lerp;
  function drawLighting(from, to, t) {
    lights.forEach((light, index) => {
      if (!light) return;
      const a = from.rig[index], b = to.rig[index];
      light.color.lerpColors(a.colour, b.colour, t);
      if (a.ground && b.ground) light.groundColor.lerpColors(a.ground, b.ground, t);
      light.position.lerpVectors(a.position, b.position, t);
      light.intensity = lerpLight(a.intensity, b.intensity, t);
      // At the endpoints, honour the authored visibility bit (including an
      // invisible rim); only let it illuminate while its fade is nonzero.
      light.visible = t === 1 ? b.visible : a.visible || b.visible;
    });
    followCamera = lerpLight(from.camera, to.camera, t);
    scene.environmentIntensity = lerpLight(from.env, to.env, t);
    renderer.toneMappingExposure = lerpLight(from.exposure, to.exposure, t);
  }
  function finishLighting() {
    if (!lightingMove) return;
    const {to} = lightingMove;
    lightingMove = null;
    drawLighting(to, to, 1);
  }
  function updateLighting() {
    if (!lightingMove) return;
    if (!reviewMotionAllowed(3)) { finishLighting(); return; }
    const {start,from,to} = lightingMove;
    const t = Math.min(1, (performance.now() - start) / 210);
    if (t === 1) { finishLighting(); return; }
    drawLighting(from, to, t*t*(3-2*t));
  }
  function applyLighting(mode, direct = false) {
    const backdrops = $('viewport-backdrop');
    const compatible = direct && mode !== lighting && !capture && !regions && !wireframe && api.ready() && reviewMotionAllowed(3) &&
      backdrops.value !== 'game' && ![mode, lighting].includes('hero-gallery') &&
      Object.hasOwn(LIGHT_PRESETS, mode) && Object.hasOwn(LIGHT_PRESETS, lighting);
    const from = compatible ? readLighting() : null;
    finishLighting();
    if (mode === 'hero-gallery' && backdrops.value === 'gradient') backdrops.value = 'game';
    else if (lighting === 'hero-gallery' && mode !== 'hero-gallery' && backdrops.value === 'game') backdrops.value = 'gradient';
    lighting = mode;
    writeLightPreset(LIGHT_PRESETS[mode] || LIGHT_PRESETS.studio);
    if (from) {
      lightingMove = {from,to:readLighting(),start:performance.now()};
      drawLighting(from, from, 1);
    }
    backdrop();
  }
  $('viewport-lighting').addEventListener('change', event => applyLighting(event.target.value, true));
  $('viewport-bloom').addEventListener('click', event => {
    const enabled = event.currentTarget.getAttribute('aria-pressed') !== 'true';
    invalidate();
    try { effects.setBloom(enabled); event.currentTarget.setAttribute('aria-pressed',String(enabled)); }
    catch (error) { effects.setBloom(false); event.currentTarget.setAttribute('aria-pressed','false'); api.notify('Bloom unavailable on this renderer','warning'); }
  });
  function backdrop() {
    const mode = $('viewport-backdrop').value;
    $('viewport-stage').dataset.backdrop = mode;
    $('viewport-backdrop-color').hidden = mode !== 'solid';
    $('viewport-stage').style.setProperty('--viewport-backdrop', $('viewport-backdrop-color').value);
    drawShowcase();
    refresh();
  }
  $('viewport-backdrop').addEventListener('change', () => { finishLighting(); backdrop(); });
  $('viewport-backdrop-color').addEventListener('input',backdrop); applyLighting($('viewport-lighting').value);
  for (const mode of ['edited','original','wipe']) $('viewport-' + mode).addEventListener('click', () => chooseComparison(mode));
  $('viewport-regions').addEventListener('click', toggleRegions);
  $('viewport-wipe-range').addEventListener('pointerdown', clearComparisonPin);
  $('viewport-wipe-range').addEventListener('input', event => {
    clearComparisonPin();
    $('viewport-comparison').style.setProperty('--wipe', event.target.value + '%');
    invalidate();
  });
  const wipeLine = $('viewport-wipe-line');
  window.AtelierCompare?.bind({original:$('viewport-original'), edited:$('viewport-edited'),
    compare:$('viewport-wipe'), range:$('viewport-wipe-range'), handle:wipeLine, surfaces:[$('viewport-canvas')],
    menu:$('viewport-settings-menu')});
  const moveWipe = event => {
    const rect = $('viewport-stage').getBoundingClientRect();
    const percent = Math.round(Math.max(0,Math.min(100,(event.clientX-rect.left)/rect.width*100)));
    $('viewport-wipe-range').value = String(percent); $('viewport-comparison').style.setProperty('--wipe',percent+'%');
    invalidate();
  };
  wipeLine.addEventListener('pointerdown',event=>{clearComparisonPin();wipeLine.setPointerCapture(event.pointerId);moveWipe(event);event.preventDefault();});
  wipeLine.addEventListener('pointermove',event=>{if(wipeLine.hasPointerCapture(event.pointerId)) moveWipe(event);});
  function settleWipe() {
    if (comparison === 'wipe' && !$('viewport-comparison').hidden) {
      window.AtelierMotion?.choiceDetent?.mark($('viewport-comparison'), wipeLine, 'viewport-wipe-release');
    }
  }
  $('viewport-wipe-range').addEventListener('change', settleWipe);
  wipeLine.addEventListener('pointerup', event => {
    if (!wipeLine.hasPointerCapture(event.pointerId)) return;
    wipeLine.releasePointerCapture(event.pointerId);
    settleWipe();
  });
  wipeLine.addEventListener('pointercancel', clearComparisonPin);
  $('viewport-expand').addEventListener('click', () => {
    const expanded = $('viewport-box').classList.toggle('expanded');
    $('viewport-expand').setAttribute('aria-pressed', String(expanded));
    $('viewport-expand').setAttribute('aria-label', expanded ? 'Restore workspace size' : 'Expand workspace');
    $('viewport-expand').title = expanded ? 'Restore workspace size' : 'Expand workspace';
    $('viewport-expand').querySelector('span').textContent = $('viewport-expand').title;
  });

  function palette() {
    return [...new Set(Object.entries(api.materials().data).flatMap(([name,d]) => (d.colors || []).filter(c => !/emiss|glow/i.test(c.name)).map(c => api.hex(api.materials().edited[name]?.[c.name] || c.rgba))))].slice(0,8);
  }

  function drawCaptureBackdrop(context, width, height, art = showcaseArt(), canonical = false) {
    const mode = $('viewport-backdrop').value;
    if (!canonical && mode === 'game' && gameStage.draw(context, width, height)) return;
    if (art) {
      window.AtelierShowcaseArt.draw(context, width, height, canonical ? undefined : showcaseDrawOptions());
    } else if (mode !== 'checker') {
      const style = getComputedStyle($('viewport-stage'));
      const gradient = context.createLinearGradient(0, 0, width, height);
      gradient.addColorStop(0, style.getPropertyValue('--viewport-gradient-top').trim() || '#253142');
      gradient.addColorStop(1, style.getPropertyValue('--viewport-gradient-bottom').trim() || '#101217');
      context.fillStyle = mode === 'solid' ? $('viewport-backdrop-color').value : gradient;
      context.fillRect(0, 0, width, height);
    }
  }

  function posterCanvas(size, footer = 96,art=showcaseArt(),canonical=false,shareCard=false) {
    const output = document.createElement('canvas'); output.width = size; output.height = size + footer;
    const context = output.getContext('2d');
    context.fillStyle = '#101217'; context.fillRect(0,size,size,footer);
    drawCaptureBackdrop(context, size, size, art, canonical);
    context.drawImage(renderer.domElement, 0,0,size,size);
    if(footer<=0)return output;
    if(shareCard) drawShareCardTrim(context, size, footer);
    context.fillStyle = '#e5e2e4'; context.font = `500 ${Math.round(size*.025)}px Inter, sans-serif`;
    context.fillText(($('viewport-capture-name').value.trim() || $('viewport-title').textContent).slice(0,100), size*.035, size+footer*.38, size*(shareCard ? .68 : .85));
    palette().forEach((color,i) => { context.fillStyle = color; context.fillRect(size*.035 + i*size*.045, size+footer*.6, size*.032, footer*.18); });
    return output;
  }

  function withPreviewRenderer(width, height, draw) {
    const dimensions=renderer.getSize(new THREE.Vector2()), ratio=renderer.getPixelRatio();
    const saved={position:camera.position.clone(), quaternion:camera.quaternion.clone(),
      up:camera.up.clone(), target:controls.target.clone(), zoom:camera.zoom,
      aspect:camera.aspect, near:camera.near, far:camera.far, fitOnResize,
      gridPosition:grid.position.clone(), gridScale:grid.scale.clone(),
      min:controls.minDistance, max:controls.maxDistance};
    try {
      renderer.setPixelRatio(1); renderer.setSize(width,height,false);
      camera.aspect=width/height; camera.updateProjectionMatrix();
      return draw();
    } finally {
      camera.position.copy(saved.position); camera.quaternion.copy(saved.quaternion);
      camera.up.copy(saved.up); controls.target.copy(saved.target);
      camera.aspect=saved.aspect; camera.zoom=saved.zoom; camera.near=saved.near; camera.far=saved.far;
      controls.minDistance=saved.min; controls.maxDistance=saved.max; fitOnResize=saved.fitOnResize;
      grid.position.copy(saved.gridPosition); grid.scale.copy(saved.gridScale);
      camera.updateProjectionMatrix(); camera.updateMatrixWorld(true);
      renderer.setPixelRatio(ratio); renderer.setSize(dimensions.x,dimensions.y,false);
      invalidate();
    }
  }
  function framePoster(mode) { if (mode !== 'use') frame(true); }
  const captureProof = createCaptureProof({
    identity:() => api.references?.identity?.().generation ?? revision,
    async paint(mode) {
      if (capture || cameraMove || weightedMotion || !api.ready() || bounds().isEmpty())
        throw Error('Wait for the model or camera to settle, then open the framing preview again.');
      const owner=api.references?.identity?.().generation ?? revision;
      const backdropMode=$('viewport-backdrop').value;
      await prepareCaptureBackdrop();
      if ((api.references?.identity?.().generation ?? revision)!==owner || capture || cameraMove || weightedMotion ||
          $('viewport-backdrop').value !== backdropMode)
        throw Error('The model or camera changed. Open the framing preview again.');
      const width=420;
      return withPreviewRenderer(width,width,()=>{
        framePoster(mode); camera.lookAt(controls.target); render(true);
        // 420/1400 of the real poster's image and 120px footer.
        return posterCanvas(width,36);
      });
    },
  });
  function paintAngleBeat(canvas, saved) {
    if (capture || !api.ready() || comparison !== 'edited' || regions || showcaseMode || uvOpen)
      throw Error('Return to the ready Edited view to preview saved angles.');
    const size=420, width=Math.max(1,Math.round(Math.min(size,size*saved.aspect)));
    const height=Math.max(1,Math.round(Math.min(size,size/saved.aspect)));
    withPreviewRenderer(width,height,()=>{
      camera.position.fromArray(saved.position); camera.up.fromArray(saved.up);
      camera.aspect=saved.aspect; camera.zoom=saved.zoom;
      camera.updateProjectionMatrix();
      camera.lookAt(new THREE.Vector3().fromArray(saved.target)); render(true);
      if (canvas.width!==width || canvas.height!==height) { canvas.width=width; canvas.height=height; }
      const ctx=canvas.getContext('2d');
      ctx.clearRect(0,0,width,height); drawCaptureBackdrop(ctx,width,height);
      ctx.drawImage(renderer.domElement,0,0,width,height);
    });
  }
  let poseGuide = null;
  const poseMotion = createReviewTween();
  function clearPoseGuide() { poseMotion.cancel(); poseGuide?.remove(); poseGuide = null; }
  function showPoseGuide() {
    clearPoseGuide();
    if (!reviewMotionAllowed(3) || !$('viewport-overlay').classList.contains('active')) return;
    poseGuide = document.createElement('div');
    poseGuide.className = 'vp-pose-match-guide';
    poseGuide.setAttribute('aria-hidden', 'true');
    poseGuide.dataset.poseMatchGuide = '';
    poseGuide.innerHTML = '<svg width="100%" height="100%" viewBox="0 0 100 100" preserveAspectRatio="none" fill="none" aria-hidden="true"><path d="M1 9V1h8m82 0h8v8m0 82v8h-8m-82 0H1v-8" stroke="currentColor" stroke-width="1.5" vector-effect="non-scaling-stroke"/></svg>';
    $('viewport-stage').append(poseGuide);
    poseMotion.run(320, t => {
      if (t === 1) { clearPoseGuide(); return; }
      poseGuide.style.opacity = String(Math.sin(Math.PI*t)*.75);
    }, 3);
  }

  const savedLooks = api.references && createSavedLooks({
    ...api.references, objects:api.objects, meshPath:api.meshPath, materials:api.materials,
    notify:api.notify, acknowledgePose:showPoseGuide, paintAngleBeat,
    capture() {
      if (capture || !api.ready() || bounds().isEmpty()) throw Error('Wait for the model to finish loading.');
      if (comparison !== 'edited' || regions || showcaseMode || uvOpen) {
        throw Error('Open the Edited view and close Regions, UV X-Ray or Showcase to compare looks.');
      }
      api.resetModelArrival?.();
      finishCamera(); finishLighting();
      renderPass();
      const source = renderer.domElement, scale = Math.min(1, 1280/Math.max(source.width,source.height));
      const canvas = document.createElement('canvas');
      canvas.width = Math.round(source.width*scale); canvas.height = Math.round(source.height*scale);
      if (!canvas.width || !canvas.height) throw Error('Show the model before saving a look.');
      const ctx = canvas.getContext('2d');
      drawCaptureBackdrop(ctx, canvas.width, canvas.height);
      ctx.drawImage(source,0,0,canvas.width,canvas.height);
      invalidate();
      return {image:canvas.toDataURL('image/png'), state:{
        camera:{position:camera.position.toArray(), target:controls.target.toArray(), up:camera.up.toArray(),
          aspect:camera.aspect, zoom:camera.zoom, view},
        lighting, backdrop:$('viewport-backdrop').value, colour:$('viewport-backdrop-color').value,
        bloom:$('viewport-bloom').getAttribute('aria-pressed') === 'true', grid:grid.visible, wireframe,
        floor:$('viewport-floor-style')?.value,
      }};
    },
    restore(state) {
      const valid = (id,value) => [...$(id).options].some(option => option.value === value);
      if (!valid('viewport-lighting',state.lighting) || !valid('viewport-backdrop',state.backdrop)) {
        throw Error('This lighting or backdrop is no longer available.');
      }
      api.resetModelArrival?.();
      finishCamera(false);
      fitOnResize = false;
      const saved = state.camera;
      const damping = controls.enableDamping;
      controls.enableDamping = false; controls.update();
      camera.position.fromArray(saved.position); camera.up.fromArray(saved.up);
      controls.target.fromArray(saved.target);
      camera.zoom = saved.zoom; camera.updateProjectionMatrix(); controls.update();
      controls.enableDamping = damping;
      view = valid('viewport-view',saved.view) ? saved.view : 'custom';
      $('viewport-view').value = view;
      $('viewport-lighting').value = state.lighting;
      applyLighting(state.lighting);
      $('viewport-backdrop').value = state.backdrop;
      if (/^#[\da-f]{6}$/i.test(state.colour)) $('viewport-backdrop-color').value = state.colour;
      if (gameBackdrop()) gameGrid = !!state.grid;
      else showGrid = !!state.grid;
      if ($('viewport-floor-style') && valid('viewport-floor-style',state.floor)) {
        $('viewport-floor-style').value = state.floor;
        grid.userData.setMode?.(state.floor);
      }
      if (!!state.bloom !== ($('viewport-bloom').getAttribute('aria-pressed') === 'true')) $('viewport-bloom').click();
      wireframe = !!state.wireframe;
      $('viewport-wireframe').setAttribute('aria-pressed',String(wireframe));
      backdrop(); refresh(); invalidate();
    },
  });

  function frameDirection(vec) {
    const parts = worldBoxes();
    const box = parts.reduce((acc, part) => acc.union(part), new THREE.Box3());
    if (box.isEmpty()) return;
    const center = box.getCenter(new THREE.Vector3());
    const size = box.getSize(new THREE.Vector3());
    const scale = Math.max(size.x, size.y, size.z) || 1;
    const direction = new THREE.Vector3(...vec).normalize();
    const up = new THREE.Vector3(0, 1, 0);
    const right = new THREE.Vector3().crossVectors(up, direction).normalize();
    const vertical = new THREE.Vector3().crossVectors(direction, right).normalize();
    const tanV = Math.tan(THREE.MathUtils.degToRad(camera.fov / 2));
    const tanH = tanV * camera.aspect;
    let distance = scale * .1;
    for (const part of parts) for (const x of [part.min.x, part.max.x]) for (const y of [part.min.y, part.max.y]) for (const z of [part.min.z, part.max.z]) {
      const corner = new THREE.Vector3(x, y, z).sub(center);
      distance = Math.max(distance, corner.dot(direction) + Math.max(Math.abs(corner.dot(right)) / tanH, Math.abs(corner.dot(vertical)) / tanV) * 1.08);
    }
    camera.up.copy(up);
    controls.target.copy(center);
    camera.position.copy(center).addScaledVector(direction, distance);
    camera.near = Math.max(scale / 1000, .00001);
    camera.far = distance + scale * 100;
    camera.lookAt(center);
    camera.updateProjectionMatrix();
  }

  // Final status can add or remove the View output row. Measure that final
  // layout without auto-fitting over the orbit we just restored; a later
  // window resize must still honour the user's ordinary fit setting.
  function finishCapture(handoff) {
    const fit = fitOnResize;
    fitOnResize = false;
    try {
      handoff.finish();
      api.resize();
    } finally {
      fitOnResize = fit;
    }
  }

  async function captureTurnaroundSheet() {
    api.resetModelArrival?.();
    showcaseDuo?.settle();
    if (capture || bounds().isEmpty() || !api.ready()) return;
    finishCamera();
    const controller = new AbortController(); capture = controller;
    const handoff = handoffs.begin('Turnaround sheet', controller);
    $('viewport-capture-menu').open = false; $('viewport-capture-cancel').hidden = false;
    $('viewport-tools').inert = true; $('viewport-inspect-tools').inert = true;
    $('viewport-materials').inert = true;
    for (const id of ['assembly-geometry','assembly-geometry-reopen','assembly-textures','viewport-view-actions']) if ($(id)) $(id).inert = true;
    $('viewport-playback').inert = true; $('viewport-capture-menu').inert = true;
    $('viewport-fit').disabled = true; api.refreshEdits?.();
    const blenderDisabled = $('viewport-blender-btn').disabled;
    const liveDisabled = $('viewport-blender-send')?.disabled;
    $('viewport-blender-btn').disabled = true;
    if ($('viewport-blender-send')) $('viewport-blender-send').disabled = true;
    $('viewport-expand').disabled = true;
    const size = renderer.getSize(new THREE.Vector2()), ratio = renderer.getPixelRatio();
    const saved = {position:camera.position.clone(), up:camera.up.clone(), target:controls.target.clone(), aspect:camera.aspect,
      near:camera.near, far:camera.far, fitOnResize, enabled:controls.enabled, min:controls.minDistance, max:controls.maxDistance};
    const animationState = api.pauseAnimation?.();
    controls.enabled = false; clearHover();
    handoff.progress('Capturing turnaround sheet…');
    try {
      await prepareCaptureBackdrop(controller.signal);
      const tile = 720, pad = 24, gap = 16, footer = 108;
      const sheetW = pad * 2 + tile * 2 + gap;
      const sheetH = pad * 2 + tile * 2 + gap + footer;
      const sheet = document.createElement('canvas');
      sheet.width = sheetW; sheet.height = sheetH;
      const ctx = sheet.getContext('2d');
      ctx.fillStyle = '#0e1015';
      ctx.fillRect(0, 0, sheetW, sheetH);

      renderer.setPixelRatio(1);
      renderer.setSize(tile, tile, false);
      camera.aspect = 1;
      camera.updateProjectionMatrix();

      const views = [
        { label: 'FRONT', dir: [0, 0, 1], col: 0, row: 0 },
        { label: '3/4 VIEW', dir: [.58, .12, 1], col: 1, row: 0 },
        { label: 'BACK', dir: [0, 0, -1], col: 0, row: 1 },
        { label: 'SIDE', dir: [1, .06, 0], col: 1, row: 1 },
      ];
      for (let i = 0; i < views.length; i++) {
        if (controller.signal.aborted) throw new DOMException('Capture cancelled', 'AbortError');
        const v = views[i];
        frameDirection(v.dir);
        render(true);
        const x = pad + v.col * (tile + gap);
        const y = pad + v.row * (tile + gap);
        ctx.save();
        ctx.beginPath();
        ctx.rect(x, y, tile, tile);
        ctx.clip();
        ctx.translate(x, y);
        drawCaptureBackdrop(ctx, tile, tile);
        ctx.drawImage(renderer.domElement, 0, 0, tile, tile);
        ctx.fillStyle = 'rgba(14, 16, 21, 0.72)';
        ctx.fillRect(14, 14, 108, 28);
        ctx.strokeStyle = 'rgba(255, 255, 255, 0.14)';
        ctx.lineWidth = 1;
        ctx.strokeRect(14.5, 14.5, 107, 27);
        ctx.fillStyle = '#e5e2e4';
        ctx.font = '600 13px Inter, sans-serif';
        ctx.fillText(v.label, 24, 33);
        ctx.restore();
        ctx.strokeStyle = 'rgba(255, 255, 255, 0.08)';
        ctx.lineWidth = 1;
        ctx.strokeRect(x + .5, y + .5, tile - 1, tile - 1);
        await new Promise(requestAnimationFrame);
      }

      const footY = pad * 2 + tile * 2 + gap;
      ctx.fillStyle = '#12151c';
      ctx.fillRect(0, footY, sheetW, footer);
      ctx.fillStyle = 'rgba(255, 255, 255, 0.08)';
      ctx.fillRect(0, footY, sheetW, 1);

      const title = ($('viewport-capture-name').value.trim() || $('viewport-title').textContent).slice(0, 100);
      ctx.fillStyle = '#e5e2e4';
      ctx.font = '600 28px Inter, sans-serif';
      ctx.fillText(title, pad, footY + 46, sheetW * 0.56);
      ctx.fillStyle = '#9aa1ae';
      ctx.font = '500 15px Inter, sans-serif';
      ctx.fillText('Turnaround sheet · 4 angles', pad, footY + 76);

      const swatches = palette().slice(0, 6);
      if (swatches.length) {
        const chipW = 78, chipGap = 10;
        let sx = sheetW - pad - (swatches.length * chipW + (swatches.length - 1) * chipGap);
        for (const hex of swatches) {
          ctx.fillStyle = hex;
          ctx.fillRect(sx, footY + 26, chipW, 28);
          ctx.strokeStyle = 'rgba(255, 255, 255, 0.18)';
          ctx.strokeRect(sx + .5, footY + 26.5, chipW - 1, 27);
          ctx.fillStyle = '#c9ced8';
          ctx.font = '500 12px monospace';
          ctx.fillText(hex.toUpperCase(), sx + 6, footY + 72);
          sx += chipW + chipGap;
        }
      }

      const blob = await toBlob(sheet, 'image/png');
      handoff.deliver(blob, '-turnaround.png');
    } catch (error) {
      handoff.fail(error);
    }
    finally {
      const damping = controls.enableDamping; controls.enableDamping = false; controls.update();
      camera.position.copy(saved.position); camera.up.copy(saved.up); controls.target.copy(saved.target);
      camera.aspect = saved.aspect; camera.near = saved.near; camera.far = saved.far;
      controls.minDistance = saved.min; controls.maxDistance = saved.max; controls.update(); controls.enableDamping = damping;
      camera.updateProjectionMatrix(); controls.enabled = saved.enabled; fitOnResize = saved.fitOnResize;
      renderer.setPixelRatio(ratio); renderer.setSize(size.x, size.y, false);
      capture = null; api.resumeAnimation?.(animationState);
      $('viewport-tools').inert = false; $('viewport-inspect-tools').inert = false;
      $('viewport-materials').inert = false;
      $('viewport-playback').inert = false; $('viewport-capture-menu').inert = false;
      for (const id of ['assembly-geometry','assembly-geometry-reopen','assembly-textures','viewport-view-actions']) if ($(id)) $(id).inert = false;
      $('viewport-blender-btn').disabled = blenderDisabled;
      if ($('viewport-blender-send')) $('viewport-blender-send').disabled = liveDisabled;
      $('viewport-expand').disabled = false;
      $('viewport-capture-cancel').hidden = true; api.refreshEdits?.(); refresh();
      finishCapture(handoff);
    }
  }

  const toBlob = (canvas, type) => new Promise((resolve,reject) => canvas.toBlob(blob => blob ? resolve(blob) : reject(Error('Image encoding failed')), type, .88));
  function cardPoster(size=1000) {
    if(capture||bounds().isEmpty()||!api.ready())return null;
    finishCamera();
    const dimensions=renderer.getSize(new THREE.Vector2()),ratio=renderer.getPixelRatio();
    const saved={position:camera.position.clone(),up:camera.up.clone(),target:controls.target.clone(),aspect:camera.aspect,near:camera.near,far:camera.far,min:controls.minDistance,max:controls.maxDistance,fit:fitOnResize,damping:controls.enableDamping};
    const animationState=api.pauseAnimation?.();
    try{renderer.setPixelRatio(1);renderer.setSize(size,size,false);camera.aspect=1;camera.updateProjectionMatrix();frame(true);render(true,true,true);return posterCanvas(size,0,true,true);}
    finally{controls.enableDamping=false;camera.position.copy(saved.position);camera.up.copy(saved.up);controls.target.copy(saved.target);camera.aspect=saved.aspect;camera.near=saved.near;camera.far=saved.far;controls.minDistance=saved.min;controls.maxDistance=saved.max;controls.update();controls.enableDamping=saved.damping;fitOnResize=saved.fit;camera.updateProjectionMatrix();renderer.setPixelRatio(ratio);renderer.setSize(dimensions.x,dimensions.y,false);api.resumeAnimation?.(animationState);api.resize();}
  }
  async function captureGalactaPortrait() {
    api.resetModelArrival?.();
    const button = $('viewport-galacta-portrait');
    if (capture || button.disabled || button.dataset.saving || !api.ready() || bounds().isEmpty()) return;
    const duo = showcaseDuo?.state();
    if (duo?.active || duo?.loading) {
      api.notify('Switch to Single model before capturing a skin portrait.', 'warning');
      return;
    }
    button.dataset.saving = 'true';
    const controller = new AbortController();
    const handoff = handoffs.begin('Galacta portrait', controller);
    try {
      const portrait = cardPoster(684);
      if (!portrait) { controller.abort(); return; }
      capture = controller;
      const blob = await toBlob(portrait, 'image/png');
      handoff.deliver(blob, '-galacta-portrait.png');
    } catch (error) {
      handoff.fail(error);
    } finally {
      capture = null;
      delete button.dataset.saving;
      finishCapture(handoff);
    }
  }

  async function captureShowcase(turntable, shareCard = false) {
    api.resetModelArrival?.();
    showcaseDuo?.settle();
    if (capture || bounds().isEmpty() || !api.ready()) return;
    finishCamera();
    const controller = new AbortController(); capture = controller;
    const handoff = handoffs.begin(turntable ? 'Turntable' : shareCard ? 'Share card' : 'Poster', controller);
    $('viewport-capture-menu').open = false; $('viewport-capture-cancel').hidden = false;
    $('viewport-tools').inert = true; $('viewport-inspect-tools').inert = true;
    $('viewport-materials').inert = true;
    for (const id of ['assembly-geometry','assembly-geometry-reopen','assembly-textures','viewport-view-actions']) if ($(id)) $(id).inert = true;
    $('viewport-playback').inert = true; $('viewport-capture-menu').inert = true;
    $('viewport-fit').disabled = true; api.refreshEdits?.();
    const blenderDisabled = $('viewport-blender-btn').disabled;
    const liveDisabled = $('viewport-blender-send')?.disabled;
    $('viewport-blender-btn').disabled = true;
    if ($('viewport-blender-send')) $('viewport-blender-send').disabled = true;
    $('viewport-expand').disabled = true;
    const size = renderer.getSize(new THREE.Vector2()), ratio = renderer.getPixelRatio();
    const saved = {position:camera.position.clone(), up:camera.up.clone(), target:controls.target.clone(), aspect:camera.aspect,
      near:camera.near, far:camera.far, fitOnResize, enabled:controls.enabled, min:controls.minDistance, max:controls.maxDistance};
    const animationState = api.pauseAnimation?.();
    controls.enabled = false; clearHover();
    handoff.progress(`Capturing ${turntable ? 'turntable' : shareCard ? 'share card' : 'poster'}…`);
    try {
      await prepareCaptureBackdrop(controller.signal);
      const width = turntable ? 720 : 1400;
      renderer.setPixelRatio(1); renderer.setSize(width,width,false); camera.aspect = 1; camera.updateProjectionMatrix();
      framePoster(turntable ? 'fit' : captureProof.mode());
      const offset = camera.position.clone().sub(controls.target);
      if (turntable) {
        const radius = bounds().getBoundingSphere(new THREE.Sphere()).radius;
        offset.setLength(Math.max(offset.length(),radius / Math.sin(THREE.MathUtils.degToRad(camera.fov/2))*1.12));
      }
      const header = new Uint8Array(8); header.set([65,84,67,49]); new DataView(header.buffer).setUint32(4,48,true);
      const frames = [header];
      for (let i=0; i<(turntable ? 48 : 1); i++) {
        if (controller.signal.aborted) throw new DOMException('Capture cancelled', 'AbortError');
        if (turntable) camera.position.copy(controls.target).add(offset.clone().applyAxisAngle(new THREE.Vector3(0,1,0), i*Math.PI*2/48));
        camera.lookAt(controls.target); render(true);
        const blob = await toBlob(posterCanvas(width, turntable ? 80 : 120, showcaseArt(), false, shareCard), turntable ? 'image/webp' : 'image/png');
        if (turntable) {
          const length = new Uint8Array(4); new DataView(length.buffer).setUint32(0,blob.size,true);
          frames.push(length,blob);
          handoff.progress(`Capturing ${i+1} of 48 turntable frames…`);
        } else {
          handoff.deliver(blob, shareCard ? '-share-card.png' : '.png');
          window.AtelierPolish?.confirmAction?.($(shareCard ? 'viewport-share-card' : 'viewport-poster'));
        }
        await new Promise(requestAnimationFrame);
      }
      if (turntable) {
        handoff.progress('Encoding turntable…');
        const result = await api.fetch('/api/showcase_webp', {method:'POST', headers:{'Content-Type':'application/octet-stream'}, body:new Blob(frames), signal:controller.signal});
        if (!result.ok) throw Error((await result.json()).error || 'Turntable encoding failed');
        const blob = await result.blob();
        handoff.deliver(blob, '.webp');
      }
    } catch (error) {
      handoff.fail(error);
    }
    finally {
      const damping = controls.enableDamping; controls.enableDamping = false; controls.update();
      camera.position.copy(saved.position); camera.up.copy(saved.up); controls.target.copy(saved.target);
      camera.aspect = saved.aspect; camera.near = saved.near; camera.far = saved.far;
      controls.minDistance = saved.min; controls.maxDistance = saved.max; controls.update(); controls.enableDamping = damping;
      camera.updateProjectionMatrix(); controls.enabled = saved.enabled; fitOnResize = saved.fitOnResize;
      renderer.setPixelRatio(ratio); renderer.setSize(size.x,size.y,false);
      capture = null; api.resumeAnimation?.(animationState);
      $('viewport-tools').inert = false; $('viewport-inspect-tools').inert = false;
      $('viewport-materials').inert = false;
      $('viewport-playback').inert = false; $('viewport-capture-menu').inert = false;
      for (const id of ['assembly-geometry','assembly-geometry-reopen','assembly-textures','viewport-view-actions']) if ($(id)) $(id).inert = false;
      $('viewport-blender-btn').disabled = blenderDisabled;
      if ($('viewport-blender-send')) $('viewport-blender-send').disabled = liveDisabled;
      $('viewport-expand').disabled = false;
      $('viewport-capture-cancel').hidden = true; api.refreshEdits?.(); refresh();
      finishCapture(handoff);
    }
  }
  async function captureTurntableWebm() {
    api.resetModelArrival?.();
    showcaseDuo?.settle();
    if (capture || bounds().isEmpty() || !api.ready()) return;
    finishCamera();
    const controller = new AbortController(); capture = controller;
    const handoff = handoffs.begin('WebM turntable', controller);
    $('viewport-capture-menu').open = false; $('viewport-capture-cancel').hidden = false;
    $('viewport-tools').inert = true; $('viewport-inspect-tools').inert = true;
    $('viewport-materials').inert = true;
    for (const id of ['assembly-geometry','assembly-geometry-reopen','assembly-textures','viewport-view-actions']) if ($(id)) $(id).inert = true;
    $('viewport-playback').inert = true; $('viewport-capture-menu').inert = true;
    $('viewport-fit').disabled = true; api.refreshEdits?.();
    const blenderDisabled = $('viewport-blender-btn').disabled;
    const liveDisabled = $('viewport-blender-send')?.disabled;
    $('viewport-blender-btn').disabled = true;
    if ($('viewport-blender-send')) $('viewport-blender-send').disabled = true;
    $('viewport-expand').disabled = true;
    const size = renderer.getSize(new THREE.Vector2()), ratio = renderer.getPixelRatio();
    const saved = {position:camera.position.clone(), up:camera.up.clone(), target:controls.target.clone(), aspect:camera.aspect,
      near:camera.near, far:camera.far, fitOnResize, enabled:controls.enabled, min:controls.minDistance, max:controls.maxDistance};
    const animationState = api.pauseAnimation?.();
    controls.enabled = false; clearHover();
    handoff.progress('Recording WebM turntable…');
    try {
      await prepareCaptureBackdrop(controller.signal);
      const mod = await import('./viewport-showcase-compare.js');
      const width = 720;
      renderer.setPixelRatio(1); renderer.setSize(width, width, false); camera.aspect = 1; camera.updateProjectionMatrix(); frame(true);
      const offset = camera.position.clone().sub(controls.target);
      const radius = bounds().getBoundingSphere(new THREE.Sphere()).radius;
      offset.setLength(Math.max(offset.length(), radius / Math.sin(THREE.MathUtils.degToRad(camera.fov / 2)) * 1.12));
      const blob = await mod.recordTurntableWebm({
        width,
        totalFrames: 60,
        fps: 24,
        signal: controller.signal,
        drawFrame: (ctx, i, total) => {
          camera.position.copy(controls.target).add(offset.clone().applyAxisAngle(new THREE.Vector3(0, 1, 0), i * Math.PI * 2 / total));
          camera.lookAt(controls.target);
          render(true);
          const frameCanvas = posterCanvas(width, 80);
          ctx.clearRect(0, 0, width, width);
          ctx.drawImage(frameCanvas, 0, 0, width, width);
          if (i % 6 === 0) handoff.progress(`Recording ${i + 1} of ${total} video frames…`);
        },
      });
      handoff.deliver(blob, '-turntable.webm');
    } catch (error) {
      handoff.fail(error);
    } finally {
      const damping = controls.enableDamping; controls.enableDamping = false; controls.update();
      camera.position.copy(saved.position); camera.up.copy(saved.up); controls.target.copy(saved.target);
      camera.aspect = saved.aspect; camera.near = saved.near; camera.far = saved.far;
      controls.minDistance = saved.min; controls.maxDistance = saved.max; controls.update(); controls.enableDamping = damping;
      camera.updateProjectionMatrix(); controls.enabled = saved.enabled; fitOnResize = saved.fitOnResize;
      renderer.setPixelRatio(ratio); renderer.setSize(size.x, size.y, false);
      capture = null; api.resumeAnimation?.(animationState);
      $('viewport-tools').inert = false; $('viewport-inspect-tools').inert = false;
      $('viewport-materials').inert = false;
      $('viewport-playback').inert = false; $('viewport-capture-menu').inert = false;
      for (const id of ['assembly-geometry','assembly-geometry-reopen','assembly-textures','viewport-view-actions']) if ($(id)) $(id).inert = false;
      $('viewport-blender-btn').disabled = blenderDisabled;
      if ($('viewport-blender-send')) $('viewport-blender-send').disabled = liveDisabled;
      $('viewport-expand').disabled = false;
      $('viewport-capture-cancel').hidden = true; api.refreshEdits?.(); refresh();
      finishCapture(handoff);
    }
  }

  async function captureSpecSheet() {
    api.resetModelArrival?.();
    showcaseDuo?.settle();
    if (capture || bounds().isEmpty() || !api.ready() || !window.AtelierMotion?.composeSpecSheet) return;
    finishCamera();
    const controller = new AbortController(); capture = controller;
    const handoff = handoffs.begin('Spec sheet', controller);
    $('viewport-capture-menu').open = false; $('viewport-capture-cancel').hidden = false;
    const size = renderer.getSize(new THREE.Vector2()), ratio = renderer.getPixelRatio();
    const saved = {position:camera.position.clone(), up:camera.up.clone(), target:controls.target.clone(), aspect:camera.aspect,
      near:camera.near, far:camera.far, fitOnResize, enabled:controls.enabled, min:controls.minDistance, max:controls.maxDistance};
    const animationState = api.pauseAnimation?.();
    controls.enabled = false; clearHover();
    handoff.progress('Composing spec sheet…');
    try {
      const rw = 1000, rh = 810;
      renderer.setPixelRatio(1); renderer.setSize(rw, rh, false);
      camera.aspect = rw / rh; camera.updateProjectionMatrix();
      frame(true); render(true);
      const editor = window.AtelierAssetEditors;
      const project = api.context?.()?.project;
      const ready = editor?.projectAssetsReady?.(project) !== false;
      const assets = ready ? editor?.projectAssets?.() || [] : [];
      const included = assets.filter(i => i.selected !== false);
      // Preserve a whole-project sheet for an empty selection. Its scope must
      // be clear on the PNG even when it is viewed away from the Mod tray.
      const counts = ready ? window.AtelierMotion.countPieces(included.length ? included : assets) : null;
      const compositionLabel = included.length ? 'INCLUDED IN MOD'
        : assets.length ? 'PROJECT CONTENTS · NONE INCLUDED' : 'PROJECT CONTENTS';
      const title = ($('viewport-capture-name').value.trim() || $('viewport-title').textContent).slice(0, 80);
      const subtitle = project ? `Project · ${project}` : 'Model Studio capture';
      const sheet = window.AtelierMotion.composeSpecSheet({
        title,
        subtitle,
        heroCanvas: renderer.domElement,
        swatches: palette(),
        counts, compositionLabel,
      });
      const blob = await toBlob(sheet, 'image/png');
      handoff.deliver(blob, '-spec-sheet.png');
      window.AtelierPolish?.confirmAction?.($('viewport-spec-sheet'));
    } catch (error) {
      handoff.fail(error);
    } finally {
      const damping = controls.enableDamping; controls.enableDamping = false; controls.update();
      camera.position.copy(saved.position); camera.up.copy(saved.up); controls.target.copy(saved.target);
      camera.aspect = saved.aspect; camera.near = saved.near; camera.far = saved.far;
      controls.minDistance = saved.min; controls.maxDistance = saved.max; controls.update(); controls.enableDamping = damping;
      camera.updateProjectionMatrix(); controls.enabled = saved.enabled; fitOnResize = saved.fitOnResize;
      renderer.setPixelRatio(ratio); renderer.setSize(size.x, size.y, false);
      capture = null; api.resumeAnimation?.(animationState);
      $('viewport-capture-cancel').hidden = true; api.refreshEdits?.(); refresh();
      finishCapture(handoff);
    }
  }
  $('viewport-poster').addEventListener('click', () => captureShowcase(false));
  $('viewport-galacta-portrait')?.addEventListener('click', captureGalactaPortrait);
  $('viewport-share-card')?.addEventListener('click', () => captureShowcase(false, true));
  $('viewport-spec-sheet')?.addEventListener('click', () => captureSpecSheet());
  $('viewport-turnaround')?.addEventListener('click', () => captureTurnaroundSheet());
  $('viewport-turntable').addEventListener('click', () => captureShowcase(true));
  $('viewport-turntable-webm')?.addEventListener('click', () => captureTurntableWebm());
  $('viewport-capture-cancel').addEventListener('click', () => capture?.abort());

  function clearMaterials() {
    preparation.reset();
    clearPoseGuide();
    clearUV();
    showcaseDuo?.clear();
    effects.clear(); finishCamera(false); finishLighting();
    revision++; requestedMode++; preparingComparison = false;
    clearOriginalDetail(); originalEntries = null;
    for (const pair of variants.values()) { pair.standard.dispose(); pair.flat.dispose();pair.toon.dispose(); }
    for (const {materials} of stockHair.values()) for (const material of materials.values()) material.dispose();
    stockHair.clear();
    for (const material of originals.values()) material.dispose();
    for (const texture of textures) texture.dispose();
    variants.clear(); originals.clear(); originalProof.clear(); overlays.clear(); textures.clear(); originalTextures.clear();
    pinnedProof = null; proofSignature = ''; proofExpanded = false; proofExtra.scrollTop = 0;
    originalPromise = regionPromise = null; regions = false; updateRegions(); setComparison('edited'); clearHover();
  }
  function reset() {
    captureProof.clear();
    clearPoseGuide();
    savedLooks?.close();
    related = null;
    meshQa?.clearAll();
    showcaseDuo?.clear();
    const qaSec = $('viewport-qa-section');
    if (qaSec) qaSec.open = false;
    if ($('viewport-overlay').classList.contains('mounted')) {
      wireframe = false;
      $('viewport-wireframe').setAttribute('aria-pressed', 'false');
    }
    if (uvOpen) openUV();
    setShowcase(false);
    setLoading(false);
    capture?.abort(); handoffs.reset(); clearMaterials(); view = 'perspective'; $('viewport-view').value = view;
    fitOnResize = true; $('viewport-capture-name').value = $('mod-name-input')?.value.trim() || $('viewport-title').textContent;
    $('viewport-capture-menu').open = false; refresh();
  }
  function show({focusCanvas = true} = {}) {
    if (!$('viewport-overlay').classList.contains('active')) opener = document.activeElement;
    $('viewport-overlay').classList.add('active');
    if (focusCanvas) requestAnimationFrame(() => {
      if ($('viewport-overlay').classList.contains('active')) renderer.domElement.focus({preventScroll:true});
    });
  }
  function closed() { captureProof.clear(); clearPoseGuide(); savedLooks?.close(); pinnedProof = null; syncComparisonChrome(); gameStage.use(''); if (uvOpen) void openUV(); clearUV(); meshQa?.clearAll(); showcaseDuo?.clear(); capture?.abort(); handoffs.reset(); finishCamera(false); finishLighting(); if (opener?.isConnected) opener.focus({preventScroll:true}); }
  function keydown(event) {
    if (event.defaultPrevented || document.querySelector('#material-overlay.active')) return;
    if (event.key === 'Tab') {
      if ($('viewport-overlay').classList.contains('mounted')) return;
      const focusable = [...$('viewport-box').querySelectorAll('button:not(:disabled), select:not(:disabled), input:not(:disabled), summary, [tabindex="0"]')].filter(el => el.checkVisibility() && !el.closest('[inert]'));
      const first = focusable[0], last = focusable.at(-1);
      if (event.shiftKey && document.activeElement === first) { last?.focus(); event.preventDefault(); }
      else if (!event.shiftKey && document.activeElement === last) { first?.focus(); event.preventDefault(); }
      return;
    }
    if (capture) return;
    if (event.target !== renderer.domElement || event.ctrlKey || event.metaKey || event.altKey) return;
    const key = event.key.toLowerCase(), shortcuts = {f:'viewport-fit',w:'viewport-wireframe',g:'viewport-grid'};
    if (shortcuts[key]) { event.preventDefault(); $(shortcuts[key]).click(); }
    else if (['1','3','7'].includes(key) && !bounds().isEmpty()) { event.preventDefault(); chooseView({'1':'front','3':'right','7':'top'}[key]); }
  }
  // While the model's appearance loads, the texture loader works Inline in the stage's corner and the model stays in view.
  let appearanceGlyph = null;
  function setLoading(value) {
    invalidate();
    assetsLoading=!!value;
    renderer.domElement.setAttribute('aria-busy',String(assetsLoading));
    $('viewport-stage').classList.toggle('vp-assets-loading',assetsLoading);
    const notice=$('viewport-appearance'),host=notice?.querySelector('.viewport-appearance-glyph');
    if(!notice)return;
    notice.hidden=!assetsLoading;
    if(!assetsLoading){appearanceGlyph?.destroy();appearanceGlyph=null;return;}
    if(!appearanceGlyph&&host)try{appearanceGlyph=window.AtelierMotion?.glyph?.mount(host,{state:'busy',asset:'texture'})||null;}catch(_){appearanceGlyph=null;host.replaceChildren();}
  }
  return {frame, refresh, render, reset, clearMaterials, show, closed, keydown, materialize, setLoading,cardPoster,setShowcase,weightedSettle,
    refreshProof:syncComparisonChrome, worklightGeometry, sectionHandoffPoint, clearOriginalDetail, syncOriginalDetail,
    preserveFraming:()=>{fitOnResize=false;}, frameIfFit:()=>{if(fitOnResize)frame(true,false,null,true);}, setRelated:value=>{if(related!==value)invalidate();related=value;},
    selectSurface:surface=>{uvSurface=surface;if(uvOpen)uvInspector?.select(surface);},
    inspectSurface:surface=>{uvSurface=surface;if(!uvOpen)openUV();else uvInspector?.select(surface);},
    retireTexture:effects.retireTexture, presentationState:()=>({...effects.state(),moving:!!cameraMove,assetsLoading,showcase:showcaseMode,grid:grid.visible,floorMode:grid.userData.getMode?.()||'grid'}),
    resized:() => {
      // A previous capture can hide the output row. Opening Capture again
      // must leave the shot as framed, including after a cancellation.
      if (fitOnResize && !capture && !cameraMove && !$('viewport-capture-menu').open) frame(true);
      drawShowcase();
      gameStage.redraw();
    },
    capturing:() => !!capture, isShowcase:() => showcaseMode};
}
