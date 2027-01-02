// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// 3D viewport — loads a skin's meshes (decoded to glTF by AtelierNative/CUE4Parse), renders them
// in rest pose with three.js, and tints each part from its MI material params with live recolor.
// glTF labels are matched to cooked mesh slots through their import table. Body and weapon
// sections keep separate identities even when their labels or material assets are shared.
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { GLTFLoader }    from 'three/addons/loaders/GLTFLoader.js';
import { studioEnvironment, studioRoom } from './studio-environment.js';
import './viewport-skinning.js';
import { createPreviewGltfLoader } from './viewport-preview-gltf.js';
import { isRimShell, presentationClock } from './viewport-preparation.js';
import { confirmHairEdit, donorPaths, hairColourScope, loadStockHairCompanion, selectionAfterSwap } from './viewport-hair.js';
import { createViewportInspection } from './viewport-inspection.js';
import { createShaderOracle } from './viewport-oracle.js';
import { createSurfaceDetail, optionalSurfaceMaps } from './viewport-detail.js';
import { createViewportIsolation } from './viewport-isolation.js';
import { createViewportAnimation } from './viewport-animation.js';
import { staticAssetAngles } from './viewport-asset-angles.js';
import { createViewportFloor, paintNorthScan } from './viewport-effects.js';
import { galleryShade, studioHighlights } from './viewport-gallery.js';
import { textureRoles, previewBaseIdx, previewTextureUrl, dyeTextureUrl, capeLiningSlot, characterSurfaceDetails, eyePreviewSize, applyPreviewOrm, discardParallelTangents, addLunaEyeAtlasUV, repairCollapsedPreviewNormals, addArcanaForearmWeights, applyYggrootGemColours, loadYggrootRuneAtlas, previewPaintTint, previewOpacityMap, translucentPreview, previewEffects, translucentTextureSlot, applyEyeOverlay, hairShadowSources, isHairSlot, hasShadowUV, preparePreviewTexture, applySurface, emissiveColorIndex as pickEmissiveIdx, applyEmissive } from './viewport-materials.js';
import { loadWarlockStar } from './viewport-warlock.js';
import { loadStrangeWristRings } from './viewport-strange.js';
import { loadTorchFlames } from './viewport-torch.js';
import { attachmentRig, bindWeapon, updateWeapon, pairedWeapon, embeddedWeaponMaterials, weaponSide, showDaredevilShortClub, fitLokiStandingSceptre, fitMagikStandingSword, fitMoonKnightStandingCrescents, fitThorStandingHammer } from './viewport-attachments.js';
import { createAssemblyView } from './assembly.js';
import { createStudioTaskRail } from './viewport-task-rail.js';
import { createStudioNavigation } from './viewport-compact.js';
import { createStudioSelection } from './viewport-session.js';
import { createViewportRecolour } from './viewport-recolour.js';
import { createAreaRecolourProof } from './viewport-area-recolour.js';
import { createArtwork } from './viewport-artwork.js';
import { createNativeRegions } from './viewport-native-regions.js';
import { createSkinVfxEditor } from './skin-vfx.js';
import { skinVfxTarget } from './skin-vfx-data.js';
import { assetKey, boundTextures, libraryBinding, verifiedBinding } from './assembly-data.js';
import { ringPreviewNote, ringMaster } from './viewport-materials.js';

const $ = id => document.getElementById(id);
// The server says why a model is unavailable in the JSON body; three.js only reports the status
// line ("responded with 404: Not Found") and keeps the Response on the error, unread.
async function loadErrorText(e) {
  const response = e && e.response;
  if (response && typeof response.clone === 'function') {
    try {
      const body = await response.clone().json();
      if (body && body.error) return String(body.error);
    } catch (_) { /* not JSON: fall back to the loader's own message */ }
  }
  return String(e && e.message || e);
}
const loader    = new GLTFLoader();
const loadViewportGltf = createPreviewGltfLoader(loader);
const texLoader = new THREE.TextureLoader();
const texCache  = new Map();   // texGameRel -> THREE.Texture, shared/reused across opens (never re-uploaded)
const texPending = new Map();

let renderer, scene, camera, controls, grid, modelRoot;
let raf = 0, inited = false, contextLost = false;
let inspection, soloSnapshot = null, soloTarget = null, materialReturnObserver = null;
let animation, skinVfx, lastFrame = 0;
let materialTask = null;
let materialLoad = null;
const textureBacklightBatches = new Set();
let textureScan = null;
let modelArrival = null;
let variantCarry = null;
function clearVariantCarry() {
  variantCarry = null;
  $('viewport-canvas')?.classList.remove('is-variant-carried');
}
function triggerVariantCarry() {
  if (!canRender() || !window.AtelierMotion?.isExpressive?.()) return;
  const canvas = $('viewport-canvas');
  canvas.classList.add('is-variant-carried');
  // Chromium can still be preparing the first frame when a wall-clock timer expires.
  const carry = canvas.getAnimations?.().find(a => a.animationName === 'lp-variant-carry');
  if (!carry) return clearVariantCarry();
  variantCarry = carry;
  const settle = () => { if (variantCarry === carry) clearVariantCarry(); };
  carry.finished.then(settle, settle);
}
function resetModelArrival() {
  modelArrival = null;
  if (variantCarry) {
    clearVariantCarry();
    // Apply the removal before another form can start in the same frame.
    $('viewport-canvas').getAnimations();
  }
  if (modelRoot && (modelRoot.scale.x !== 1 || modelRoot.scale.y !== 1 || modelRoot.scale.z !== 1)) {
    modelRoot.scale.set(1, 1, 1);
  }
}
function advanceModelArrival(now) {
  if (!modelArrival) return false;
  if (!modelRoot || inspection?.capturing?.() || !window.AtelierMotion?.isExpressive?.()) {
    resetModelArrival();
    return false;
  }
  const p = Math.min(1, Math.max(0, (now - modelArrival.start) / modelArrival.dur));
  if (p >= 1) {
    resetModelArrival();
    return false;
  }
  const solve = window.AtelierMotion.springs?.solve;
  if (typeof solve !== 'function') {
    resetModelArrival();
    return false;
  }
  modelRoot.scale.setScalar(0.95 + 0.05 * solve(p, 0.68, 9.5));
  return true;
}
function triggerModelArrivalSpring() {
  resetModelArrival();
  if (!modelRoot || !inited || inspection?.capturing?.()) return;
  if (!window.AtelierMotion?.isExpressive?.() || typeof window.AtelierMotion?.springs?.solve !== 'function') return;
  modelArrival = { start: performance.now(), dur: 280 };
  invalidateFrame();
}
function withUnscaledModel(measure) {
  if (!modelRoot || (modelRoot.scale.x === 1 && modelRoot.scale.y === 1 && modelRoot.scale.z === 1)) {
    return measure();
  }
  const sx = modelRoot.scale.x, sy = modelRoot.scale.y, sz = modelRoot.scale.z;
  modelRoot.scale.set(1, 1, 1);
  try { return measure(); }
  finally { modelRoot.scale.set(sx, sy, sz); }
}
function cutModelArrivalIfDisallowed() {
  if ((!modelArrival && !variantCarry) || window.AtelierMotion?.isExpressive?.()) return;
  resetModelArrival();
  invalidateFrame();
}
window.addEventListener('atelier:preferences', cutModelArrivalIfDisallowed);
window.AtelierMotionPolicy?.query?.()?.addEventListener?.('change', cutModelArrivalIfDisallowed);
matchMedia('(prefers-reduced-motion: reduce)').addEventListener('change', cutModelArrivalIfDisallowed);
matchMedia('(forced-colors: active)').addEventListener('change', cutModelArrivalIfDisallowed);
new MutationObserver(cutModelArrivalIfDisallowed).observe(document.documentElement, {
  attributes: true,
  attributeFilter: ['data-palette', 'data-motion-mode'],
});
function stopTextureScan() {
  if (!textureScan) return;
  textureScan = null;
  paintNorthScan(0);
  delete $('viewport-stage').dataset.northTextures;
  invalidateFrame();
}
function advanceTextureScan() {
  if (!textureScan) return;
  const t = textureScan.progress();
  if (t >= 1 || window.AtelierNorthContinuity?.mode() !== 'full') return stopTextureScan();
  const gain = Math.min(1, t*12, (1-t)*7);
  paintNorthScan(gain, t*1.38-.17, renderer.getPixelRatio());
}
function clearTextureBacklight() {
  stopTextureScan();
  textureBacklightBatches.clear();
  $('viewport-texture-backlight').hidden = true;
}
let modelLoad = null, modelLoading = false;
let showAbilityWeapons = false;
const visibilityBusy = new Set();
let meshSlots = [];
let heroId = '';
let selectedMaterial = null;
let assembly, connectedEditorPending = false, assemblyRefreshTimer = 0;
let libraryHandoff = null;
const guidedInspector = () => $('viewport-box').classList.contains('is-guided');
// Do not turn a name match into a confirmed texture link by switching views.
// Older guided responses without a slot table remain usable in their original host.
const editableLink = info => verifiedBinding(info) || (!!info && !info.mapping_via && !info.mapping_error &&
  !info.material_set_override && guidedInspector() && $('viewport-overlay').classList.contains('mounted'));
const selection = createStudioSelection(() => ({
  project:viewportProject, skin:meshSkin, chroma:chromaSkin, form:lobbyShape,
  active:$('viewport-overlay').classList.contains('active') && viewportProject === window.atelierProject?.(),
  selected:selectedMaterial, materials:matData, objects, metadata:meshMeta, generation,
  loading:materialTask, pending:modelLoading || hasPendingEdits(),
}), section => { inspection.selectSurface(section); pickMaterial(section.name, false, section); });
const isolationExclusions = ['viewport-showcase', 'viewport-original', 'viewport-wipe',
  'viewport-regions', 'viewport-qa-ghost', 'viewport-qa-backfaces', 'viewport-qa-stress', 'viewport-skin-vfx-toggle'];
const surfaceIsolation = createViewportIsolation({
  root:() => modelRoot,
  scope:() => ({
    project:viewportProject, generation, form:lobbyShape, meshes:objects, metadata:meshMeta,
    enabled:!!assembly?.active() && $('viewport-overlay').classList.contains('active') &&
      viewportProject === window.atelierProject?.() && !modelLoading && !materialTask &&
      !inspection?.capturing() && !isolationExclusions.some(id => $(id)?.matches('[aria-pressed=true],[aria-expanded=true]')),
  }),
  changed:() => { assembly?.syncIsolation(); assembly?.sync(); invalidateFrame(); },
});
const taskRail = createStudioTaskRail();
const shaderOracle = createShaderOracle({
  label:materialLabel, colourHex:linToHex,
  renderer:() => renderer, fetch:materialFetch, invalidate:invalidateFrame, verified:verifiedBinding,
  stamp:() => generation + '/' + materialGeneration + '/' + viewportProject,
  current:(name, info) => selectedMaterial === name && matData[name] === info &&
    viewportProject === window.atelierProject?.() && $('viewport-overlay').classList.contains('active'),
  owns:(name, material) => matsByName[name]?.includes(material),
  hasUV1:name => matsByName[name]?.length && matsByName[name].every(m => m.userData.hasShadowUV !== false),
  edits:name => edited[name],
  jump(name, key, vector) {
    if (!vector) return pickMaterial(name, true, null, null, false, key);
    const row = [...$('viewport-mat-section').querySelectorAll('.vp-color-field')]
      .find(field => field.dataset.material === name && field.dataset.parameter === key);
    if (!row) return pickMaterial(name, true);
    for (let parent = row.parentElement; parent; parent = parent.parentElement) {
      if (parent.tagName === 'DETAILS') parent.open = true;
    }
    row.scrollIntoView({block:'nearest'});
    row.querySelector('.vp-hex')?.focus({preventScroll:true});
  },
});
let studioNavigation;
const recolour = createViewportRecolour({
  taskRail, label:name => materialLabel(name),
  confirmImpact:texture => window.AtelierCostumeTextures.confirmImpact(texture, viewportProject, true,
    Object.values(matData).some(info=>info.hair_swap && textureRoles(info).basecolor === texture)),
  texturePaths:() => Object.values(matData).map(info => info.texture_roles?.basecolor).filter(Boolean),
  materials:name => matsByName[name] || [], baseline:name => baselineMaps.get(name), loader:texLoader,
  modelScope:() => generation,
  guided:guidedInspector,
  sourceReady:(name, texture) => {
    const info = matData[name];
    return !!info?.game_rel && !info.preview_hidden && !info.preview_game_rel && !info.hidden
      && recolour.eligible(info) && info.texture_roles.basecolor === texture && !!baselineMaps.get(name)
      && editableLink(info);
  },
  fetch:(url, options) => projectFetch(url, options), retint:name => retint(name),
  pulseTarget:() => $('viewport-head'),
  confirmed:(name, texture) => {
    if (name === selectedMaterial) refreshSignalRail(texture);
  },
  project:() => viewportProject, retireTexture:tex => inspection?.retireTexture ? inspection.retireTexture(tex) : tex?.dispose?.(),
  rebuild:() => buildPanel(), reload:() => reloadMaterials(),
  previewChanged:() => { refreshViewportEditStatus(); invalidateFrame(); },
  // Preserve each recipient's custom map or dye composite during a shared recolour.
  applied:(texture, ver) => hotReloadTexture(texture, ver, viewportProject, true),
});
const areaTools = {
  ready:()=>!modelLoading && !materialTask && !hasPendingEdits() && !recolour.picking(),
  project:()=>viewportProject,
  source:hit=>{
    const info=matData[hit.name], base=baselineMaps.get(hit.name), rel=info?.texture_roles?.basecolor;
    if (!rel || !base || !verifiedBinding(info) || info.preview_hidden || info.preview_game_rel) return null;
    const materialSet=new Set(Object.entries(matData).filter(([, data])=>assetKey(data.texture_roles?.basecolor)===assetKey(rel))
      .flatMap(([name])=>matsByName[name] || []));
    return {base,root:modelRoot,materialSet};
  },
  invalidate:invalidateFrame,
  canContact:()=>!inspection?.capturing() && !(inspection?.isShowcase?.()),
  retireTexture:tex=>inspection?.retireTexture ? inspection.retireTexture(tex) : tex.dispose(),
  saved:()=>{ recolour.discard(); reloadMaterials(); void window.loadSidebar?.(); },
};
const artwork = createArtwork(areaTools);
// The original read-only area recolour experiment stays separate.
const areaProof = new URLSearchParams(location.search).get('uv-area-preview') === '1'
  ? createAreaRecolourProof(areaTools) : null;
const nativeRegions = createNativeRegions({
  scope:() => generation + ':' + materialGeneration,
  sourceReady:(name, info) => matData[name] === info && !!baselineMaps.get(name)
    && !info.hidden && !info.preview_hidden && !info.preview_game_rel
    && editableLink(info),
  fetch:(url, options) => projectFetch(url, options), rebuild:() => buildPanel(),
  selected:name => selectedMaterial === name,
});
let preserveAnimationCamera = false;

function updateHeroLogo(id = heroId) {
  heroId = id;
  const logo = $('viewport-hero-logo');
  logo.hidden = true;
  logo.onload = () => { logo.hidden = false; };
  logo.onerror = () => { logo.hidden = true; };
  if (id) logo.src = `/api/catalogue/hero/${encodeURIComponent(id)}/logo`;
  else logo.removeAttribute('src');
}
window.addEventListener('atelier:catalogue-updated', () => { if (heroId) updateHeroLogo(); });
let generation = 0;   // bumped on every clear/open; async texture loads bail if it changed under them
let sceneIntent = 0;
let materialGeneration = 0, saving = false, viewportProject = '';
const liveDyeTextures = new Map(), baselineMaps = new Map();
let pbrDetailOn = false, pbrRevision = 0;
const editedDetail = createSurfaceDetail({texture: materialTexture, renderer: () => renderer});

function loadEditedDetail() {
  const gen = generation, matGen = materialGeneration, project = viewportProject;
  const entries = Object.entries(matData).map(([name, info]) => ({info, materials: matsByName[name]}));
  return editedDetail.load(entries, false, () => pbrDetailOn && gen === generation &&
    matGen === materialGeneration && project === viewportProject);
}

function clearPbrDetail() {
  invalidateFrame();
  pbrRevision++;
  $('viewport-pbr')?.removeAttribute('aria-description');
  const status = $('viewport-status');
  if (status?.firstElementChild?.hasAttribute('data-surface-detail')) {
    status.replaceChildren();
    status.dataset.kind = 'info';
  }
  editedDetail.clear();
  inspection?.clearOriginalDetail();
}

async function applyPbrDetail(enabled) {
  pbrDetailOn = !!enabled;
  const btn = $('viewport-pbr');
  if (btn) btn.setAttribute('aria-pressed', String(pbrDetailOn));
  clearPbrDetail();
  if (!pbrDetailOn || !inited) return;
  const rev = ++pbrRevision;
  const authored = Object.values(matsByName).some(mats => mats.some(m =>
    m.normalMap?.userData.surfaceDetail || m.roughnessMap?.userData.surfaceDetail));
  // A texture retry or a later edit has priority over this optional layer.
  const status = $('viewport-status');
  const message = document.createElement('span');
  message.dataset.surfaceDetail = '';
  if ($('viewport-material-retry').hidden && !status.querySelector('button')) status.replaceChildren(message);
  function describe(text, kind) {
    btn?.setAttribute('aria-description', text);
    if (message.parentNode !== status) return;
    message.textContent = text;
    message.title = text;
    status.dataset.kind = kind;
  }
  describe('Loading surface detail…', 'info');
  const [live, stock] = await Promise.all([loadEditedDetail(), inspection.syncOriginalDetail()]);
  if (rev !== pbrRevision || !pbrDetailOn || !live) return;
  invalidateFrame();
  const total = live.total + (stock?.total || 0);
  const loaded = live.loaded + (stock?.loaded || 0);
  if (!total) describe(authored ? 'Authored surface detail is already active.' :
    'No extra maps with a recognised Normal or ORM layout.', 'info');
  else if (!loaded) describe('Extra surface maps unavailable.', 'warning');
  else if (loaded < total) describe('Surface detail · ' + loaded + ' of ' + total + ' extra maps loaded', 'warning');
  else describe('Surface detail active', 'success');
}

$('viewport-pbr')?.addEventListener('click', () => applyPbrDetail(!pbrDetailOn));
const projectUrl = url => url + (url.includes('?') ? '&' : '?') + '_project=' + encodeURIComponent(viewportProject);
const projectFetch = (url, opts = {}, project = viewportProject) =>
  window.atelierFetch ? window.atelierFetch(url, opts, project) : fetch(url, opts);

function cancelPreviewRequest(load) {
  projectFetch('/api/viewport_cancel', {method:'POST', keepalive:true,
    headers:{'Content-Type':'application/json'}, body:JSON.stringify({id:load.id})}, load.project).catch(() => {});
}

function beginGalleryLoad() {
  const load = {id:crypto.randomUUID(), project:viewportProject};
  const controller = new AbortController();
  return {
    signal:controller.signal,
    fetch: url => projectFetch(url, {signal:controller.signal, headers:{'X-Atelier-Preview':load.id}}, load.project),
    cancel() {
      controller.abort();
      cancelPreviewRequest(load);
    },
  };
}

function cancelMaterialLoad() {
  shaderOracle.clear();
  $('viewport-material-retry').hidden = true;
  $('viewport-material-retry').onclick = null;
  clearTextureBacklight();
  const load = materialLoad;
  materialLoad = null;
  materialTask = null;
  inspection?.setLoading(modelLoading);
  if (!load) return;
  materialGeneration++;
  for (const timer of Object.values(_dyeMeshTimer)) clearTimeout(timer);
  load.controller.abort();
  load.spinner?.remove();
  cancelPreviewRequest(load);
}

function materialFetch(url, options = {}, load = materialLoad) {
  return projectFetch(url, load ? {...options, signal:options.signal ? AbortSignal.any([options.signal, load.controller.signal]) : load.controller.signal,
    headers:{...options.headers, 'X-Atelier-Preview':load.id}} : options, load?.project ?? viewportProject);
}

function sceneFetch(url,options={}) {
  const load=modelLoad;
  return projectFetch(url,load?{...options,headers:{...options.headers,'X-Atelier-Preview':load.id}}:options,load?.project??viewportProject);
}

// Scene ownership starts with the request, not with its eventual confirmation
// or form discovery. A slow route must not reopen a scene the user has left.
function beginSceneIntent(external = () => true) {
  if (!external()) return () => false;
  const ticket = ++sceneIntent, project = window.atelierProject?.() || '';
  return () => ticket === sceneIntent && project === (window.atelierProject?.() || '') && external();
}

async function materialTexture(url, load = materialLoad) {
  const response = await materialFetch(url, {}, load);
  if (!response.ok) throw Error('Texture unavailable');
  const blob = await response.blob();
  load?.controller.signal.throwIfAborted();
  // Preview maps use the glTF UV orientation. Decode off the draw path.
  // Keeping straight alpha also preserves RGB in transparent mask pixels.
  if (typeof createImageBitmap === 'function' && blob.type === 'image/png') {
    const image = await createImageBitmap(blob, {premultiplyAlpha:'none', colorSpaceConversion:'none'}).catch(() => null);
    if (image) {
      if (load?.controller.signal.aborted) { image.close(); load.controller.signal.throwIfAborted(); }
      const texture = new THREE.Texture(image);
      texture.flipY = false;
      texture.needsUpdate = true;
      texture.addEventListener('dispose', () => image.close());
      return texture;
    }
  }
  const objectUrl = URL.createObjectURL(blob);
  let texture;
  try {
    texture = await texLoader.loadAsync(objectUrl);
    // The image load event may precede decoding. Do not make first paint
    // synchronously decode every map in the same frame as the pose change.
    await texture.image.decode?.();
    load?.controller.signal.throwIfAborted();
    return texture;
  } catch (error) { texture?.dispose(); throw error; }
  finally { URL.revokeObjectURL(objectUrl); }
}

async function canLeave() {
  if (inspection?.capturing()) { note('Cancel the capture or wait for it to finish before leaving.', 'warning'); return false; }
  if (saving || recolour.saving()) { note('Wait for the save to finish before leaving this preview.', 'warning'); return false; }
  if (visibilityBusy.size) { note('Wait for the section visibility change to finish.', 'warning'); return false; }
  if (!Object.keys(edited).length && !recolour.pending()) return true;
  const gen = generation, project = viewportProject;
  const modelMenu = $('viewport-model-menu');
  if (modelMenu.open) {
    const restore = modelMenu.contains(document.activeElement);
    modelMenu.open = false;
    if (restore) modelMenu.querySelector('summary').focus({preventScroll:true});
  }
  return await window.AtelierDialog.confirm({title:'Discard unsaved recolours?', body:'Saved edits stay in the Mod tray.', tone:'danger', confirmLabel:'Discard',
    owner:$('viewport-materials')})
    && gen === generation && project === viewportProject && !saving && !recolour.saving();
}

function clearLiveDyes({keepDetail = false} = {}) {
  if (!keepDetail) clearPbrDetail();
  for (const [name, tex] of liveDyeTextures) {
    for (const mat of matsByName[name] || []) {
      if (mat.map === tex) { mat.map = baselineMaps.get(name) || null; mat.needsUpdate = true; }
    }
    tex.dispose();
  }
  liveDyeTextures.clear();
}

function trimTextureCache(limit = 64) {
  const used = new Set(Object.values(matsByName).flatMap(ms => ms.flatMap(m => [m.map, m.emissiveMap, m.alphaMap, m.normalMap, m.aoMap, m.roughnessMap, m.metalnessMap,
    m.gallerySpecularMap, m.galleryHairMap, m.galleryHairShift, m.galleryHairNoise, ...Object.values(m.translucentMaps || {})])));
  for (const tex of baselineMaps.values()) used.add(tex);
  for (const [key, tex] of texCache) {
    if (texCache.size <= limit) break;
    if (!used.has(tex)) { texCache.delete(key); tex.dispose(); }
  }
}

// ── material state (per open) ─────────────────────────────────────────────────
let matsByName = {};   // "MI_..." -> [THREE.Material, ...]   (mesh materials sharing that slot)
let matData    = {};   // "MI_..." -> {game_rel, colors:[{name,rgba}], scalars, baseIdx}
let edited      = {};  // "MI_..." -> { paramName: [r,g,b,a] }  (unsaved session edits)
let currentSkin = null;
let objects     = [];  // [{ name, root: THREE.Object3D }] — one entry per top-level mesh added to modelRoot
let meshMeta    = [];  // [{ name, game_rel }] parallel to objects — source path for "Edit In Blender"

// ACES filmic tonemap (Narkowicz), per channel. UE material colours are LINEAR and often HDR (>1,
// up to ~10 for dye/emissive). Hard-clamping each channel to 1 renders them PURE WHITE and kills the
// hue; this rolls the highlights off smoothly into [0,1] instead. Matches the dye composite's tonemap
// so a colour reads the same on a swatch, as a mesh tint, and in the baked dye.
const aces = v => { v = Math.max(0, v); return Math.min(1, (v * (2.51 * v + 0.03)) / (v * (2.43 * v + 0.59) + 0.14)); };

// UE material colors are LINEAR floats; <input type=color> is sRGB. Convert via THREE.Color.
function linToHex(rgba) {
  const c = new THREE.Color();
  c.setRGB(aces(rgba[0]), aces(rgba[1]), aces(rgba[2]), THREE.LinearSRGBColorSpace);
  return '#' + c.getHexString(THREE.SRGBColorSpace);
}
function hexToLin(hex) {
  const c = new THREE.Color().setStyle(hex, THREE.SRGBColorSpace);
  // Reverse the display curve too: a chosen hex must survive selection and saving unchanged.
  // Saved Unreal parameters stay linear/HDR; opening or restoring never rewrites them.
  const inverseAces = value => {
    const a=2.51-value*2.43,b=.03-value*.59;
    return value<=0 ? 0 : (-b+Math.sqrt(b*b+4*a*value*.14))/(2*a);
  };
  return [c.r,c.g,c.b].map(inverseAces);
}

function translucentTextures(info) {
  const effect = previewEffects(info);
  return Object.entries(effect?.maps || {}).map(([name, path]) => [path, translucentTextureSlot(name),
    previewTextureUrl(info, null, path, effect.params[name])]);
}

// The emissive glow is Emissive-mask-texture × EmissiveColor param × EmissiveStrength scalar — a
// separate channel from base colour. Recolouring the glow means changing EmissiveColor, applied
// through the emissive map, NOT multiplying the whole part's albedo.
const EMISSIVE_RE = /emiss|glow/i;
function paramRgb(name, idx) {
  const d = matData[name];
  if (!d || idx < 0 || !d.colors[idx]) return null;
  const p = d.colors[idx];
  const rgba = (edited[name] && edited[name][p.name]) || p.rgba;
  return rgba.slice(0,3).map(value=>Math.max(0,value)); // The renderer applies filmic tone mapping once.
}

function init(roomPixels) {
  if (inited) return;
  const canvas = $('viewport-canvas');
  renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  // Read the driver limit once before submitting any scene work. The first
  // map must not synchronously drain the draw queue for this capability.
  renderer.capabilities.getMaxAnisotropy();
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;

  scene  = new THREE.Scene();
  let environment = null;
  function buildEnvironment() {
    environment?.dispose();
    environment = studioEnvironment(renderer, roomPixels);
    scene.environment = environment.texture;
  }
  buildEnvironment();
  window.addEventListener('pagehide', () => environment?.dispose(), {once:true});
  canvas.addEventListener('webglcontextlost', event => {
    stopTextureScan();
    event.preventDefault();
    contextLost = true;
    stopFrames();
    note('Graphics context paused — waiting for GPU recovery…', 'warning');
  });
  canvas.addEventListener('webglcontextrestored', () => {
    contextLost = false;
    buildEnvironment();
    for (const tex of texCache.values()) tex.needsUpdate = true;
    for (const tex of liveDyeTextures.values()) tex.needsUpdate = true;
    editedDetail.restore();
    onResize();
    invalidateFrame();
    note('3D graphics context restored.', 'info');
  });
  camera = new THREE.PerspectiveCamera(40, 1, 0.1, 1e6);

  controls = new OrbitControls(camera, canvas);
  // Only the focused canvas receives arrow keys; text fields and sliders keep theirs.
  controls.listenToKeyEvents(canvas);
  // OrbitControls emits "start" for a drag but only "change" for arrow keys.
  // A later panel resize must honour the camera chosen with either input.
  canvas.addEventListener('keydown', event => {
    if (event.defaultPrevented && Object.values(controls.keys).includes(event.code)) inspection?.preserveFraming();
  });
  controls.enableDamping = true;
  controls.dampingFactor = 0.08;
  controls.addEventListener('change', invalidateFrame);

  // Inspection applies the selected light recipe on first open and on changes.
  const hemisphere = new THREE.HemisphereLight();
  const key = new THREE.DirectionalLight(), fill = new THREE.DirectionalLight(), rim = new THREE.DirectionalLight();
  scene.add(hemisphere, key, fill, rim);

  grid = createViewportFloor();
  scene.add(grid);

  modelRoot = new THREE.Group();
  scene.add(modelRoot);
  animation = createViewportAnimation({
    objects:()=>objects.filter(object=>object.root.visible && object.kind !== 'weapon'),
    fetch:sceneFetch, frame:()=>{if(!preserveAnimationCamera)inspection?.frameIfFit();}, notify:note, changed:()=>inspection?.refresh(),
    companions:() => {
      const pair = peniForms();
      const pilot = pair && objects[pair.pilot];
      if (pilot?.root.visible && objects[pair.mech].root.visible) {
        return [{object:pilot, mesh:meshMeta[pair.pilot].game_rel}];
      }
      return objects.flatMap((object, index) => {
        if (!object.root.visible) return [];
        const mesh = meshMeta[index]?.game_rel;
        const paired = /^Characters\/(?:1014\/1014\d{3}\/Weapons\/ElectronGun|1041\/1041\d{3}\/Weapons\/BoltsGun|1032\/1032\d{3}\/Weapons\/(?:Squirrel|TippyToe)|1043\/1043\d{3}\/Weapons\/Gun(?:_[LR])?)\/Meshes\//i.test(mesh);
        const corsairHead = /^Characters\/1035\/1035303\/Weapons\/Head\/Meshes\/SK_WP_1035303_Head(?:_Inner)?$/i.test(mesh);
        const force = /^SK_WP_1054\d{3}_PhoenixVFX_Lobby$/i.test(object.name);
        return paired || corsairHead || force ? [{object, mesh, paired: paired || corsairHead}] : [];
      });
    },
    prepareStandingAdjustment:(object, clip) => {
      const mesh = meshMeta[objects.indexOf(object)]?.game_rel;
      const standingGrip = fitLokiStandingSceptre(object.rig, mesh, clip)
        || fitMoonKnightStandingCrescents(object.rig, mesh, clip)
        || fitThorStandingHammer(object.rig, mesh, clip);
      if (standingGrip) return standingGrip;
      const sword = fitMagikStandingSword(object.rig, mesh, clip);
      if (!sword) return null;
      const separateSword = objects.some(weapon => weapon.kind === 'weapon' && weapon.root.visible &&
        weapon.binding?.body === object && !weapon.attachment && weapon.rig?.nodes.has('Sword_WeaponHandle'));
      return separateSword ? null : sword;
    },
  });
  inspection = createViewportInspection({renderer, scene, camera, controls, grid, modelRoot,
    oracleLayer:enabled => shaderOracle.render(enabled && !recolour.pending() && !artwork.active()),
    checkOracle:() => shaderOracle.check(),
    lights:[hemisphere,key,fill,rim], objects:() => objects,
    primaryMeshRel:() => {
      const idx = objects.findIndex(o => o.loaded && o.root.visible && o.kind !== 'weapon');
      return meshMeta[idx >= 0 ? idx : 0]?.game_rel || '';
    },
    meshPath:object => meshMeta[objects.indexOf(object)]?.game_rel,
    materials:() => ({data:matData, byName:matsByName, edited, showAbilityWeapons}),
    selectedPart:() => selectedMaterial,
    savedMaterial:info => Boolean(savedProjectAsset('material', info.game_rel)),
    comparisonChanged:refreshSignalRail,
    editedDetail, detailEnabled: () => pbrDetailOn,
    context:()=>({project:viewportProject,skin:currentSkin||meshSkin}),
    references:{
      lookRow:target => assembly?.lookRow(target),
      fetch:projectFetch, identity:() => ({project:viewportProject, generation,
        mesh:meshMeta.find(row => row?.kind === 'body')?.game_rel || meshMeta[0]?.game_rel,
        form:lobbyShape == null ? 'gameplay' : 'lobby-'+lobbyShape, skin:meshSkin, chroma:chromaSkin}),
      pose:() => animation.snapshot(), restorePose:pose => animation.restorePose(pose),
      pause:() => animation.pause(), resume:value => animation.resume(value),
      pending:hasPendingEdits,
    },
    beginGalleryLoad,
    fetch:(url, options) => materialFetch(url, options), texture:materialTexture, url:projectUrl, hex:linToHex,
    tintOriginal, textureRoles, applySurface, pickMaterial, label:materialLabel, notify:note, resize:onResize,
    withSurfaceIsolation:surfaceIsolation.run,
    deforming:() => animation.playing() || animation.loading(),
    settleArtwork:artwork.settle,
    advanceTextureScan, stopTextureScan,
    pickingArea:() => artwork.active() || areaProof?.picking(),
    pickArea:hit => artwork.active() ? artwork.pick(hit) : areaProof?.pick(hit),
    pickingColour:() => recolour.picking(),
    pickColour:hit => recolour.handlePick({materialName: hit.name, u: hit.uv?.x, v: hit.uv?.y}),
    cancelPickColour:() => recolour.cancelPick(),
    ready:()=>!modelLoading && !materialTask && !animation.loading() && !saving && !visibilityBusy.size, refreshEdits:refreshFoot,
    pauseAnimation:()=>{
      if (inspection?.capturing()) skinVfx?.drawGuide(camera, false);
      return animation.pause();
    }, resumeAnimation:state=>animation.resume(state), resetModelArrival, withUnscaledModel, invalidate:invalidateFrame});
  skinVfx = createSkinVfxEditor(projectFetch, invalidateFrame);
  assembly = createAssemblyView({
    state:()=>({data:matData, edited, selected:selectedMaterial, objects, metadata:meshMeta,
      project:viewportProject, skin:chromaSkin || meshSkin, generation, loading:modelLoading || !!materialTask}),
    label:materialLabel, group:materialGroup, swatch:materialChipColor, fetch:projectFetch, url:projectUrl,
    worklightGeometry:hit=>{onResize();return inspection.worklightGeometry(hit);},
    sectionHandoffPoint:section=>{
      if (modelLoading || materialTask || animation.loading() || animation.playing() || inspection.capturing() ||
          !renderer.domElement.isConnected || !$('viewport-overlay').classList.contains('active')) return null;
      return inspection.sectionHandoffPoint(section);
    },
    anchorPoint:hit=>{
      // A CPU ray hit belongs to this exact still pose and camera, never to a later animation frame.
      if (animation.loading() || animation.playing() || inspection.capturing() || !$('viewport-overlay').classList.contains('active')) return null;
      const rect = renderer.domElement.getBoundingClientRect();
      const p = hit.point.clone().project(camera);
      if (!rect.width || !rect.height || !Number.isFinite(p.x + p.y + p.z) ||
          Math.abs(p.x) >= 1 || Math.abs(p.y) >= 1 || Math.abs(p.z) >= 1) return null;
      const x = rect.left + (p.x + 1) * rect.width / 2, y = rect.top + (1 - p.y) * rect.height / 2;
      return document.elementFromPoint(x, y) === renderer.domElement ? {x,y} : null;
    },
    pickingColour:() => recolour.picking(),
    pickDiffuseUV:(u, v) => recolour.handlePick({materialName: selectedMaterial, u, v}),
    sectionControl:name=>matData[name] ? sectionEye(name) : null,
    previewIsolation:surfaceIsolation,
    projectAssets:()=>window.AtelierAssetEditors?.projectAssets() || [],
    signalChanged:refreshSignalRail,
    canSelectMaterial,
    choose:(name,surface)=>{inspection.selectSurface(surface);pickMaterial(name,false,surface);},
    highlight:value=>inspection.setRelated(value),
    resize:()=>requestAnimationFrame(onResize),
    uv:surface=>{
      if ($('viewport-box').dataset.studioPane !== 'all') studioNavigation.show('material');
      inspection.inspectSurface(surface);
    },
    editMaterial:(name,slot)=>pickMaterial(name,true,null,slot),
    editTexture:source=>editAssemblyTexture(source),
    textureMenu:(event,source)=>{
      if (hasPendingEdits()) { event.preventDefault(); focusPendingEdits(); return; }
      window.AtelierAssetEditors?.textureMenu(event,source.game_rel);
    },
    replaceTexture:replaceAssemblyTexture,
    privateTexture:makePrivateTexture,
    revealAsset:revealAssemblyAsset,
    restoreSurface:surface=>{inspection.selectSurface(surface);pickMaterial(surface.name,false,null,null,true);},
    blender:gameRel=>{if(!hasPendingEdits())window.meshBlendExtract?.(gameRel,gameRel.split('/').pop());else focusPendingEdits();},
    replaceMesh:editAssemblyMesh, canSwapHair,
    effect:effect=>openConnectedEditor('vfx-overlay',()=>window.openVfxEditor?.(effect), false),
  });
  studioNavigation = createStudioNavigation(assembly, () => shaderOracle.dismiss(false));
  // Opening a rail changes the renderer width. Discard any residual orbit
  // inertia before the first resize redraw can nudge a stationary camera.
  $('viewport-tools').addEventListener('click', event => {
    if (event.target.closest('#viewport-tools > button, #viewport-tools > details > summary')) preserveOrbit(false);
  }, true);
  controls.addEventListener('change', assembly.clearWorklight);
  controls.addEventListener('change', assembly.clearSurfaceLabel);
  $('viewport-showcase').addEventListener('click', () => {
    if (inspection.capturing()) return;
    inspection.setShowcase($('viewport-showcase').getAttribute('aria-pressed') !== 'true');
    assembly.sync();
  });

  $('viewport-mat-save').addEventListener('click', saveEdits);
  $('viewport-mesh-edit').addEventListener('click',async()=>{
    const menu = $('viewport-model-menu');
    menu.open = false;
    menu.querySelector('summary').focus({preventScroll:true});
    const index=objects.findIndex(object=>object.root.visible);
    if(index>=0 && assembly?.active()){editAssemblyMesh(meshMeta[index].game_rel);return;}
    if (hasPendingEdits()) { focusPendingEdits(); return; }
    if(index>=0 && await canLeave())window.AtelierMeshEdit?.open(meshMeta[index]);
  });
  $('viewport-mat-reset').addEventListener('click', revertEdits);
  $('viewport-material-search').addEventListener('input', filterMaterials);
  $('viewport-recolour-part').addEventListener('change', event => {
    if (event.target.value) {
      if (pickMaterial(event.target.value, false) === false) {
        event.target.value = selectedMaterial || '';
        return;
      }
      $('viewport-mat-section').scrollTop = 0;
    }
  });
  $('viewport-peni-forms').addEventListener('click', event => {
    const view = event.target.closest('button')?.dataset.peniView;
    const pair = peniForms();
    if (!view || !pair || modelLoading) return;
    selectPreviewMesh(view === 'both' ? 'both' : String(pair[view]));
  });
  $('viewport-model-choice').addEventListener('change', event => selectPreviewMesh(event.target.value));
  $('viewport-blender-btn').addEventListener('click', editInBlender);
  $('viewport-blender-send').addEventListener('click', sendToBlenderLive);
  $('viewport-load-lobby-forms').addEventListener('click', loadLobbyForms);
  $('viewport-lobby-form').addEventListener('change', switchLobbyForm);
  $('viewport-animation')?.addEventListener('change', resetModelArrival);
  $('viewport-scrub')?.addEventListener('input', resetModelArrival);
  $('viewport-play')?.addEventListener('click', resetModelArrival);
  $('viewport-show-all').addEventListener('click', showAllObjects);
  $('viewport-show-hidden').addEventListener('click', showAllObjects);
  $('viewport-ability-weapons').addEventListener('click', toggleAbilityWeapons);

  window.addEventListener('resize', onResize);
  new ResizeObserver(onResize).observe($('viewport-stage'));
  inited = true;
}

function onResize() {
  if (!renderer) return;
  if (inspection?.capturing()) return;
  const c = $('viewport-canvas');
  const w = c.clientWidth, h = c.clientHeight;
  if (!w || !h) return;
  const size = renderer.getSize(new THREE.Vector2());
  if (size.x === w && size.y === h && camera.aspect === w / h) return;
  renderer.setSize(w, h, false);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
  inspection?.resized();
  invalidateFrame();
}



function canRender() {
  return inited && !document.hidden && !contextLost &&
    $('viewport-overlay')?.classList.contains('active') && !inspection?.capturing();
}

// A dormant scene uses no animation frame callbacks. Mutations coalesce into one frame,
// which keeps ticking only while orbit damping, playback or a presentation effect needs it.
function invalidateFrame() {
  if (!raf && canRender()) raf = requestAnimationFrame(animate);
}

function stopFrames() {
  if (raf) cancelAnimationFrame(raf);
  raf = 0;
  lastFrame = 0;
  resetModelArrival();
}

function animate(now) {
  raf = 0;
  if (!canRender()) { lastFrame = 0; resetModelArrival(); return; }
  if (modelLoading && !modelRoot.children.length) {
    // Keep the loading glyph responsive while geometry is still in flight.
    // Clear the old scene without linking grid and floor shaders in isolation.
    renderer.clear();
    lastFrame = 0;
    return;
  }
  animation.update(lastFrame ? Math.min((now-lastFrame)/1000,.05) : 0); lastFrame = now;
  const arriving = advanceModelArrival(now);
  for (const object of objects) if (object.kind === 'weapon') {
    if(object.paired)object.paired.root.visible=object.root.visible && object.hand==='both' && !!object.paired.binding;
    if(object.root.visible)updateWeapon(object, object.binding);
    if(object.paired?.root.visible)updateWeapon(object.paired,object.paired.binding);
  }
  controls.update();
  const moving = surfaceIsolation.run(() => inspection.render());
  skinVfx.drawGuide(camera, $('viewport-showcase').getAttribute('aria-pressed') !== 'true');
  if (moving || arriving || textureScan || animation.playing()) invalidateFrame();
  if (!raf) lastFrame = 0;
}
document.addEventListener('visibilitychange', () => {
  if (document.hidden) { stopTextureScan(); stopFrames(); }
  else invalidateFrame();
});

function disposeTree(obj) {
  // The glTF owns skeleton bone textures and may contain embedded maps of its own.
  // Retain shared cached maps, but release every resource allocated by this model load.
  const keep = new Set(texCache.values()), disposed = new Set();
  for (const tex of baselineMaps.values()) keep.add(tex);
  const dispose = resource => {
    if (resource && !disposed.has(resource)) { disposed.add(resource); resource.dispose(); }
  };
  obj.traverse(o => {
    dispose(o.geometry);
    dispose(o.skeleton);
    if (o.material) (Array.isArray(o.material) ? o.material : [o.material]).forEach(m => {
      for (const value of Object.values(m)) {
        if (value?.isTexture && !keep.has(value)) dispose(value);
      }
      if (o.userData.previewEffect) {
        for (const texture of Object.values(m.translucentMaps || {})) if (!keep.has(texture)) dispose(texture);
      }
      dispose(m);
    });
  });
}

// The loader is optional presentation. Its errors must never block model decoding.
let viewportLoaderMotion = null;

function showModelLoader(visible) {
  $('viewport-loading').style.display = visible ? 'flex' : 'none';
  // Reserve the column while decoding so the renderer keeps its final size.
  $('viewport-tools').style.visibility = visible ? 'hidden' : '';
}

function destroyViewportLoader() {
  const motion = viewportLoaderMotion;
  viewportLoaderMotion = null;
  try { motion?.destroy(); } catch (e) { console.warn('viewport: loader cleanup failed', e); }
  const host = $('viewport-loading-motion-host');
  host?.replaceChildren();
  $('viewport-loading-slot')?.removeAttribute('data-am-mounted');
}

function setViewportLoaderFallback(state) {
  const slot = $('viewport-loading-slot');
  if (!slot) return;
  slot.dataset.amState = state;
  const fallback = slot.querySelector('.viewport-loader-fallback');
  if (!fallback) return;
  const icon = state === 'error' ? 'x' : state === 'empty' ? 'alert-triangle' : 'box';
  if (fallback.dataset.icon === icon) return;
  fallback.dataset.icon = icon;
  fallback.innerHTML = `<i data-lucide="${icon}" size="72"></i>`;
  try { window.AtelierIcons?.createIcons({nodes: [fallback]}); } catch (_) {}
}

function startViewportLoader() {
  setViewportLoaderFallback('loading');
  const host = $('viewport-loading-motion-host');
  if (!host || !window.AtelierMotion?.glyph) return;
  try {
    viewportLoaderMotion = window.AtelierMotion.glyph.mount(host, {state: 'busy', asset: 'mesh'});
    $('viewport-loading-slot').dataset.amMounted = 'true';
  } catch (e) {
    destroyViewportLoader();
    console.warn('viewport: loader unavailable', e);
  }
}

// One local Activity per explicit geometry load. Appearance, animation,
// section selection and subsequent redraws are not separate jobs.
function offerMaterialRetry(label, current, retry) {
  if (!current()) return;
  note(label, 'warning');
  const button = $('viewport-material-retry');
  button.hidden = false;
  button.disabled = false;
  button.textContent = label.startsWith('Geometry ready') ? 'Retry textures' : 'Retry materials';
  const attempt = async () => {
    if (!current() || materialTask || button.disabled) return;
    button.disabled = true;
    try { await retry(); }
    finally {
      if (button.onclick === attempt) button.disabled = false;
    }
  };
  button.onclick = attempt;
}

function beginModelPreview() {
  const stages = $('viewport-appearance')?.lastElementChild;
  if (stages) stages.textContent = 'Loading model geometry…';
  modelLoading = true;
  modelLoad = {id:crypto.randomUUID(), project:viewportProject};
  loader.setRequestHeader({'X-Atelier-Project':encodeURIComponent(viewportProject),'X-Atelier-Preview':modelLoad.id});
  inspection.setLoading(true);
  try {
    const label = $('viewport-title').title || 'Model';
    modelLoad.job = window.AtelierJobs?.beginLocal?.('preview', label, viewportProject);
    modelLoad.job?.update('Decoding geometry');
  } catch (error) { console.warn('Preview activity unavailable', error); }
}

function finishModelPreview(load, state, message) {
  const job = load?.job;
  if (!job) return;
  load.job = null;
  try {
    job.finish(state, message, {ok:state === 'succeeded', error:state === 'failed' ? message : ''});
  } catch (error) { console.warn('Preview activity could not update', error); }
}

function setViewportLoaderState(state) {
  if (state === 'ready') finishModelPreview(modelLoad, 'succeeded', 'Geometry ready');
  else if (state === 'empty') finishModelPreview(modelLoad, 'failed', 'No model found for this costume');
  else if (state === 'error') finishModelPreview(modelLoad, 'failed', 'Could not load model geometry');
  window.AtelierMotion?.viewportPoster?.end();
  setViewportLoaderFallback(state);
  // The loader carries the wait and nothing else: a model that arrives is its own result, so it never forms the A.
  try { if (state === 'empty' || state === 'error') viewportLoaderMotion?.set(state === 'empty' ? 'warning' : 'error'); }
  catch (e) {
    destroyViewportLoader();
    console.warn('viewport: loader unavailable', e);
  }
}

function clearModel() {
  resetModelArrival();
  surfaceIsolation.clear();
  artwork.unmount();
  areaProof?.unmount();
  selection.clear();
  window.AtelierMotion?.viewportPoster?.end();
  libraryHandoff = null;
  skinVfx?.setModel(null);
  connectedEditorPending = false; clearTimeout(assemblyRefreshTimer);
  preserveAnimationCamera = false;
  modelLoading=false;
  if (modelLoad) {
    const load=modelLoad;modelLoad=null;
    finishModelPreview(load, 'cancelled', 'Preview closed or replaced');
    cancelPreviewRequest(load);
  }
  cancelMaterialLoad();
  animation?.reset(); lastFrame = 0;
  materialReturnObserver?.disconnect(); materialReturnObserver = null;
  inspection?.clearMaterials();
  destroyViewportLoader();
  generation++;   // invalidate any in-flight texture loads from the previous model
  materialGeneration++;
  for (const timer of Object.values(_dyeMeshTimer)) clearTimeout(timer);
  recolour.discard();
  nativeRegions.clear();
  clearLiveDyes();
  baselineMaps.clear();
  for (const ch of [...modelRoot.children]) { modelRoot.remove(ch); disposeTree(ch); }
  matsByName = {}; matData = {}; edited = {}; currentSkin = null; objects = []; meshMeta = []; meshSlots=[];
  showAbilityWeapons = false;
  lobbyForms = []; lobbyShape = null; lobbyFormsLoading = false;
  selectedMaterial = null;
  $('viewport-material-search').value = '';
  window.AtelierMaterialBallUI?.unmount($('viewport-mat-section').querySelector('.material-ball-panel'));
  $('viewport-material-editor').replaceChildren(); $('viewport-material-editor').hidden = true;
  $('viewport-guided-shaders').replaceChildren(); $('viewport-guided-shaders').hidden = true;
  refreshGuidedChooser([], 'Loading the costume.');
  $('viewport-material-empty').hidden = guidedInspector();
  $('viewport-mat-count').textContent = '';
  $('viewport-model-choice').replaceChildren(); $('viewport-model-label').textContent = 'Model';
  $('viewport-peni-forms').hidden = true;
  for (const menu of document.querySelectorAll('#viewport-box details:not(#viewport-guided-advanced)')) menu.open = false;
  soloSnapshot = soloTarget = null;
  const list = $('viewport-mat-list'); if (list) list.innerHTML = '';
  const objList = $('viewport-obj-list'); if (objList) objList.innerHTML = '';
  updateSidebarVisibility();
  refreshBlenderBtn();
  trimTextureCache();
  inspection?.reset();
  refreshFoot();
  studioNavigation?.dismissMenu();
  assembly?.reset();
  const guided = guidedInspector();
  assembly?.setActive(!guided);
  refreshSignalRail();
  $('viewport-workspace-label').textContent = guided ? 'Model Studio' : 'Assembly View';
}

// The studio exports the selected body and visible held weapons as one portable
// Blender scene. The mesh card's editing route keeps its per-mesh round trip.

let blenderExportPending = false;
function blenderCount(value, noun) {
  const plural = noun === 'mesh' ? 'meshes' : noun + 's';
  return value + ' ' + (value === 1 ? noun : plural);
}
function refreshBlenderBtn() {
  for (const id of ['viewport-blender-btn','viewport-blender-send']) {
    const btn = $(id);
    if (btn) btn.disabled = blenderExportPending || modelLoading || !objects.some(object=>object.loaded!==false && object.kind!=='weapon');
  }
}
async function blenderSelection() {
  const bodies = objects.filter(object=>object.loaded!==false && object.root.visible && object.kind !== 'weapon');
  if (bodies.length !== 1) {
    note(bodies.length?'Choose one body form from Model before sending or exporting to Blender.':'Show one body form from Model before sending or exporting to Blender.','info');
    return null;
  }
  const gen = generation, project = viewportProject;
  const target = meshMeta[objects.indexOf(bodies[0])];
  if (!target || !(await canLeave()) || blenderExportPending ||
      gen !== generation || project !== viewportProject) return null;
  const weapons = objects.flatMap((object,index) => object.loaded!==false && object.kind === 'weapon' && object.root.visible
    ? [{game_rel:meshMeta[index].game_rel,hand:object.hand || 'auto'}] : []);
  return {target,weapons,gen,project,lobbyShape:target.lobbyShape ?? null};
}
async function sendToBlenderLive() {
  if (blenderExportPending) return;
  const selection = await blenderSelection();
  if (!selection || blenderExportPending) return;
  const {target,weapons,gen,project,lobbyShape}=selection;
  const current=()=>gen===generation && project===viewportProject;
  blenderExportPending=true;refreshBlenderBtn();
  const identity = $('viewport-title').textContent;
  note('Sending ' + identity + ' · Waiting for Blender…','info');
  try {
    const result=await window.AtelierJobs.run('/api/model_blender_send',{
      method:'POST',project,headers:{'Content-Type':'application/json'},
      body:JSON.stringify({game_rel:target.game_rel,weapons,...(lobbyShape===null ? {} : {lobby_shape:lobbyShape})})
    });
    if(!result.ok)throw Error(result.error || 'Blender live import failed');
    if(!current())return;
    note(identity + ' · Sent ' + blenderCount(result.meshes, 'mesh') + ' to Blender. Save the Blender project to keep the edits.' +
      (result.warnings?.length ? ' ' + blenderCount(result.warnings.length, 'warning') + '; see Activity.' : ''),
      result.warnings?.length?'warning':'success');
    if (!result.warnings?.length) window.AtelierPolish?.confirmAction?.($('viewport-blender-send'));
  } catch(error) {if(current())note(identity + ' · ' + error.message,'warning');}
  finally {blenderExportPending=false;refreshBlenderBtn();}
}
async function editInBlender() {
  if (blenderExportPending) return;
  const selection=await blenderSelection();
  if(!selection || blenderExportPending)return;
  const {target,weapons,gen,project,lobbyShape}=selection;
  const current=()=>gen===generation && project===viewportProject;
  blenderExportPending=true;refreshBlenderBtn();
  const identity = $('viewport-title').textContent;
  note('Preparing model, materials and textures · ' + identity,'info');
  async function openSaved(reveal = false) {
    const response=await projectFetch('/api/model_blender_open',{
      method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({game_rel:target.game_rel, ...(reveal ? {reveal:true} : {})})
    },project);
    const payload=await response.json();
    if(!response.ok || !payload.ok)throw Error(payload.error || (reveal ? 'Folder unavailable' : 'Blender could not be opened'));
  }
  try {
    const result=await window.AtelierJobs.run('/api/model_blender_export',{
      method:'POST',project,headers:{'Content-Type':'application/json'},
      body:JSON.stringify({game_rel:target.game_rel,weapons,...(lobbyShape===null ? {} : {lobby_shape:lobbyShape})})
    });
    if(!result.ok)throw Error(result.error||'Export failed; existing edits remain intact');
    if(!current())return;
    const status = $('viewport-status');
    const counts = [blenderCount(result.meshes, 'mesh'), blenderCount(result.materials, 'material'),
      blenderCount(result.textures, 'packed texture')].join(' · ');
    note('', 'info');
    const label = document.createElement('span');
    label.className = 'handoff-summary';
    const open = document.createElement('button'), reveal = document.createElement('button');
    open.type = reveal.type = 'button';
    open.textContent = 'Open in Blender';
    reveal.textContent = 'View output';
    status.append(label, reveal, open);
    function outcome(message, problem = false) {
      status.dataset.kind = problem || result.warnings?.length ? 'warning' : 'info';
      label.textContent = identity + ' · Scene saved · ' + message + ' · ' + counts +
        (result.blend ? ' · ' + result.blend : '');
    }
    let pending = false;
    async function handoff(showFile) {
      if (pending || !current() || !label.isConnected) return;
      pending = true;
      // Keep focus on the invoked action while the desktop bridge replies.
      for (const action of [reveal, open]) action.setAttribute('aria-disabled', 'true');
      outcome(showFile ? 'Locating file…' : 'Opening in Blender…');
      try {
        await openSaved(showFile);
        if (current() && label.isConnected)
          outcome(showFile ? 'File location requested' : 'Open requested in Blender');
      } catch (error) {
        if (current() && label.isConnected) outcome(error.message, true);
      } finally {
        pending = false;
        for (const action of [reveal, open]) action.removeAttribute('aria-disabled');
      }
    }
    reveal.addEventListener('click', () => handoff(true));
    open.addEventListener('click', () => handoff(false));
    if(result.material_issues?.length){
      const details=document.createElement('details');
      const heading=document.createElement('summary');
      heading.textContent='Unresolved material/texture inputs';
      const body=document.createElement('pre');
      body.textContent=result.material_issues.join('\n');
      details.append(heading,body);$('viewport-status').append(details);
    }
    await handoff(false);
  }catch(error){if(current())note(identity + ' · ' + error.message,'warning');}
  finally{blenderExportPending=false;refreshBlenderBtn();}
}

// Sidebar shows the Objects panel and/or Materials panel independently, and hides itself entirely
// (full canvas width) only when there's nothing to show in either.
function updateSidebarVisibility() {
  const hasObjects = objects.length > 0;
  const hasMats    = Object.keys(matData).length > 0;
  $('viewport-obj-section').style.display = hasObjects ? 'block' : 'none';
  $('viewport-model-menu').querySelector('summary').setAttribute('aria-disabled', String(!hasObjects));
  $('viewport-material-search').disabled = !hasMats;
  syncLobbyForms();
  const abilityToggle = $('viewport-ability-weapons');
  const visibleBodies = new Set(objects.flatMap((object, index) => object.kind === 'body' && object.root.visible
    ? [meshMeta[index]?.game_rel] : []));
  const optional = Object.values(matData).filter(info =>
    info.preview_ability_weapon && visibleBodies.has(info.mesh_game_rel));
  const wrap = optional.length && optional.every(info => info.preview_optional_wrap);
  abilityToggle.hidden = !optional.length;
  abilityToggle.textContent = wrap ? 'Waist wrap' : 'Ability weapons';
  abilityToggle.title = wrap ? 'Show or hide the inherited waist wrap in the preview' :
    'Show or hide integrated ability weapons in the preview';
  abilityToggle.setAttribute('aria-pressed', String(showAbilityWeapons));
  inspection?.refresh();
}

function applySectionVisibility(name, info) {
  const visible = !info.hidden && !info.preview_hidden && (!info.preview_ability_weapon || showAbilityWeapons);
  for (const material of matsByName[name] || []) material.visible = visible;
}

function toggleAbilityWeapons() {
  const button = $('viewport-ability-weapons');
  if (button.hidden || inspection?.capturing()) return;
  showAbilityWeapons = !showAbilityWeapons;
  button.setAttribute('aria-pressed', String(showAbilityWeapons));
  for (const [name, info] of Object.entries(matData)) {
    if (info.preview_ability_weapon) applySectionVisibility(name, info);
  }
  syncAttachments();
  buildObjectPanel();
  inspection?.refresh();
}

function showAllObjects() {
  return changeObjects(objects,()=>{
    for (const object of objects) { object.root.visible = !!object.loaded; if (object.kind==='weapon') object.enabled=true; }
    soloSnapshot = soloTarget = null;
  });
}

async function preparePreviewRig(gltf, gameRel) {
  const rig = attachmentRig(gltf);
  showDaredevilShortClub(gltf.scene, gameRel, rig);
  const mesh = path => loadViewportGltf('/api/model_gltf?original=1&game_rel='+encodeURIComponent(path));
  const texture = path => texLoader.loadAsync(projectUrl('/api/texture_png?original=1&game_rel='+encodeURIComponent(path)));
  await Promise.all([
    loadWarlockStar(gameRel, gltf.scene, rig, mesh, texture, disposeTree),
    loadStrangeWristRings(gameRel, rig, texture),
    loadTorchFlames(gameRel, rig, mesh, texture, disposeTree),
  ]);
  return rig;
}

// Keep alternate forms and unused attachments in the picker without decoding them.
// Their empty roots give every object a stable identity until it is selected.
async function loadObject(object, gen=generation) {
  if(object.loaded)return true;
  if(object.loading)return object.loading;
  const meta=meshMeta[objects.indexOf(object)];
  if(!meta)return false;
  object.loading=(async()=>{
    try {
      const gltf=await loadViewportGltf(`/api/model_gltf?game_rel=${encodeURIComponent(meta.game_rel)}`);
      if(gen!==generation){disposeTree(gltf.scene);return false;}
      const rig=await preparePreviewRig(gltf, meta.game_rel);
      if(gen!==generation){disposeTree(gltf.scene);return false;}
      collectMats(gltf.scene,meta,gltf.parser);
      gltf.scene.visible=object.root.visible;
      modelRoot.remove(object.root);
      object.root=gltf.scene;object.animations=gltf.animations;object.rig=rig;
      object.loaded=true;object.loadError=null;modelRoot.add(object.root);
      invalidateFrame();
      return true;
    } catch(error) {
      if(gen!==generation)return false;
      object.loadError=await loadErrorText(error);
      console.warn('viewport: mesh load failed',object.name,object.loadError);
      return false;
    } finally {object.loading=null;}
  })();
  return object.loading;
}

function weaponMatchesBody(weapon, body) {
  const meta=meshMeta[objects.indexOf(weapon)];
  const form=meta?.body_form || /\/Weapons\/(\d{4,5})\//i.exec(meta?.game_rel || '')?.[1];
  if(!form)return true;
  const bodyPath=meshMeta[objects.indexOf(body)]?.game_rel || '';
  if (form === '1042') return /^Characters\/1042\/(1042\d{3})\/Meshes\/SK_1042_\1(?:_Lobby)?$/i.test(bodyPath);
  const bodyForm=/\/Meshes\/(\d{4,5})\//i.exec(bodyPath)?.[1] || /\/SK_(\d{4,5})_/i.exec(bodyPath)?.[1];
  return bodyForm===form;
}

async function loadAutomaticWeapons(gen=generation) {
  syncAttachments();
  const held=objects.filter(object=>object.kind==='weapon').sort((a,b)=>Number(b.enabled===true)-Number(a.enabled===true));
  for(const weapon of held) {
    if(gen!==generation)return;
    if(weapon.enabled===false || weapon.autoEquip===false && weapon.enabled!==true)continue;
    if(weapon.enabled!==true && !objects.some(body=>body.kind!=='weapon' && body.root.visible && weaponMatchesBody(weapon,body)))continue;
    const side=weapon.attachment ? null : weaponSide(weapon.name,weapon.hand || 'auto');
    if(side && weapon.enabled!==true && held.some(other=>other.root.visible && other.binding?.side===side))continue;
    await loadObject(weapon,gen);
    if(gen!==generation)return;
    syncAttachments();
  }
}

function peniForms() {
  const mech = meshMeta.findIndex(meta => /^Characters\/1042\/(1042\d{3})\/Meshes\/SK_1042_\1(?:_Lobby)?$/i.test(meta.game_rel));
  const pilotMesh = /^Characters\/1042\/1042\d{3}\/1042_Girl\/Meshes\//i;
  const lobbyPilot = meshMeta.findIndex(meta => pilotMesh.test(meta.game_rel) && /_Lobby$/i.test(meta.game_rel));
  const pilot = lobbyPilot >= 0 ? lobbyPilot : meshMeta.findIndex(meta => pilotMesh.test(meta.game_rel));
  return mech >= 0 && pilot >= 0 ? {mech,pilot} : null;
}

function layoutPeniForms() {
  const pair = peniForms();
  if (!pair) return;
  const pilot = objects[pair.pilot].root, mech = objects[pair.mech].root;
  for (const body of [pilot, mech]) {
    body.position.x -= body.userData.peniPreviewOffset || 0;
    body.userData.peniPreviewOffset = 0;
  }
  if (!pilot.visible || !mech.visible) return;
  const left = new THREE.Box3().setFromObject(pilot);
  const right = new THREE.Box3().setFromObject(mech);
  if (left.isEmpty() || right.isEmpty()) return;
  const gap = .42;
  const width = left.max.x - left.min.x + gap + right.max.x - right.min.x;
  pilot.userData.peniPreviewOffset = -width / 2 - left.min.x;
  mech.userData.peniPreviewOffset = width / 2 - right.max.x;
  for (const body of [pilot, mech]) body.position.x += body.userData.peniPreviewOffset;
}

function selectPreviewMesh(value) {
  resetModelArrival();
  const pair = peniForms();
  if (value === 'both' && !pair) return;
  const selected = value === 'both' ? [pair.mech,pair.pilot] : [Number(value)];
  const targets = objects.filter((object,index) => value === 'all' || selected.includes(index) && object.kind !== 'weapon');
  const gen = generation;
  changeObjects(targets, () => {
    for (const [index, object] of objects.entries()) {
      if (object.kind === 'weapon') { if (value === 'all') object.enabled = true; }
      else object.root.visible = object.loaded && (value === 'all' || selected.includes(index));
    }
    soloSnapshot = soloTarget = null;
    selection.clear();
    selectedMaterial = null;
  }, {automatic:true, requireAll:value === 'both'}).then(changed => {
    if (!changed || gen !== generation) return;
    rememberWorkspace();
    if ($('viewport-view').value !== 'custom') inspection?.weightedSettle?.();
  });
  $('viewport-model-menu').open = false;
}

async function changeObjects(targets, apply, {automatic=false, attachments=true, requireAll=false}={}) {
  if(modelLoading || saving || visibilityBusy.size || inspection?.capturing()){buildObjectPanel();return;}
  if (recolour.pending()) {
    $('viewport-model-menu').open = false;
    buildObjectPanel();
    focusPendingEdits();
    return;
  }
  // The list is rebuilt while a part loads and again once controls can be used.
  const list = $('viewport-obj-list'), control = document.activeElement;
  const row = control.closest('#viewport-obj-list .vp-obj');
  const part = row && objects[Array.from(list.children).indexOf(row)];
  surfaceIsolation.clear();
  const gen=generation;
  const pending=targets.filter(object=>!object.loaded);
  const before=new Set(Object.keys(matsByName));
  modelLoading=true;inspection?.setLoading(true);refreshBlenderBtn();
  if(pending.length) {
    note(`Loading ${pending.length===1?pending[0].name:'selected mesh parts'}…`,'info');
  }
  buildObjectPanel();
  try {
    // Finish the current batch before adding materials. Existing recolour drafts,
    // dye maps and texture requests stay valid while another part is decoded.
    if(materialTask)await materialTask;
    if(gen!==generation)return;
    for(const object of pending) {
      await loadObject(object,gen);
      if(gen!==generation)return;
    }
    const available = targets.filter(object => object.loaded).length;
    if (targets.length && (!available || requireAll && available !== targets.length)) {
      note(requireAll ? 'Could not load both models. Select Both to retry.' :
        'The selected mesh could not load. Select it again to retry.', 'warning');
      return;
    }
    apply();
    layoutPeniForms();
    if(automatic)await loadAutomaticWeapons(gen);
    if(gen!==generation)return;
    if(attachments)syncAttachments();
    inspection?.clearMaterials();
    buildObjectPanel();buildPanel();inspection?.frameIfFit();syncPreviewAnimation();
    const names=Object.keys(matsByName).filter(name=>!before.has(name));
    if(names.length)await loadMaterials(currentSkin || meshSkin,{names,meshes:meshSlots.filter(mesh=>mesh.slots.some(slot=>names.includes(slot.key)))});
    return gen === generation;
  } catch(error) {
    if(gen===generation)note('The selected part could not load: '+error.message,'warning');
  } finally {
    if (gen === generation) {
      modelLoading=false; inspection?.setLoading(!!materialTask); refreshBlenderBtn(); buildObjectPanel();
      if (part && document.activeElement === document.body && $('viewport-model-menu').open && $('viewport-obj-section').open) {
        list.children[objects.indexOf(part)]?.querySelector(control.localName)?.focus({preventScroll:true});
      }
    }
  }
}

function syncPreviewAnimation() {
  animation.reset();
  for (const object of objects) if (object.root.visible && object.kind !== 'weapon') animation.register({scene:object.root, animations:object.animations || []});
  const pair = peniForms();
  const index = pair && objects[pair.mech].root.visible ? pair.mech :
    objects.findIndex(object=>object.root.visible && object.kind !== 'weapon');
  if (index >= 0) animation.discover(meshMeta[index].game_rel);
}

function syncAttachments() {
  const held=objects.filter(object=>object.kind==='weapon' && object.loaded);
  for(const materials of Object.values(matsByName))for(const material of materials)material.userData.heldDuplicate=false;
  const bodies=objects.filter(object=>object.kind!=='weapon' && object.loaded && object.root.visible);
  const occupied=new Set();
  for (const weapon of held.sort((a,b)=>Number(b.enabled===true)-Number(a.enabled===true))) {
    const choices=bodies.filter(body=>weapon.enabled===true || weaponMatchesBody(weapon,body))
      .map(body=>bindWeapon(weapon,body,weapon.hand==='both'?'right':weapon.hand || 'auto')).filter(Boolean)
      .sort((a,b)=>(b.joints?.length || 0)-(a.joints?.length || 0));
    weapon.binding=choices[0] || null;
    const side=weapon.binding?.side,automatic=weapon.autoEquip!==false && (!side || !occupied.has(side));
    const hoodForearms = /^SK_WP_1066\d{3}_Gun_[LR]$/i.test(weapon.name) && showAbilityWeapons;
    weapon.root.visible=!!weapon.binding && (weapon.enabled ?? (automatic && !hoodForearms));
    if(weapon.root.visible && side)occupied.add(side);
    if (weapon.root.visible) updateWeapon(weapon,weapon.binding);
    if(!weapon.attachment && weapon.hand==='both' && weapon.binding) {
      if(!weapon.paired){weapon.paired=pairedWeapon(weapon);modelRoot.add(weapon.paired.root);}
      weapon.paired.binding=bindWeapon(weapon.paired,weapon.binding.body,'left');
      weapon.paired.root.visible=weapon.root.visible && !!weapon.paired.binding;
      if(weapon.paired.root.visible){updateWeapon(weapon.paired,weapon.paired.binding);occupied.add('l');}
    } else if(weapon.paired)weapon.paired.root.visible=false;
  }
  for(const body of objects.filter(object=>object.kind!=='weapon' && object.loaded)){
    for(const material of embeddedWeaponMaterials(body,held.filter(weapon=>weapon.root.visible)))material.userData.heldDuplicate=true;
  }
}

function refreshSkinVfxModel() {
  const options = objects.flatMap((object, i) => {
    if (object.kind === 'weapon') return [];
    const target = skinVfxTarget(meshMeta[i]?.game_rel);
    return target && target.skin === Number(meshSkin) ? [{target, object}] : [];
  });
  const rigs = options.filter(({object}) => object.loaded && object.rig?.nodes.size);
  const active = rigs.find(({object}) => object.root.visible) || rigs[0];
  skinVfx.setModel(active ? {
    ...active.target, rig: active.object.rig, project: viewportProject,
    forms: options.map(({target}) => target.form),
  } : null);
}

function costumeFormLabel(gameRel) {
  if (/^Characters\/1060\/1060\d{3}\/Meshes\/10601\//i.test(gameRel)) return 'Nine-tailed fox';
  if (/^Characters\/1042\/1042\d{3}\/1042_Girl\/Meshes\//i.test(gameRel)) return 'Peni Parker';
  if (/^Characters\/1042\/(1042\d{3})\/Meshes\/SK_1042_\1(?:_Lobby)?$/i.test(gameRel)) return 'SP//dr';
  if (/^Characters\/1066\/(1066\d{3})\/Weapons\/FirearmsDevil\/Meshes\/SK_WP_\1_FirearmsDevil$/i.test(gameRel)) return 'Demon of the End';
  const form = /^Characters\/1040\/1040\d{3}\/Meshes\/(10400|10401|10403)\//i.exec(gameRel)?.[1];
  if (form === '10400') return 'Normal form';
  if (form === '10401') return 'Big form';
  if (form === '10403' || /^Characters\/1040\/1040303\/Meshes\/10402\//i.test(gameRel)) return 'Square form';
  return '';
}

// One row per top-level mesh loaded into modelRoot. Toggling hides/shows that mesh and re-frames
// the camera — some skins carry extra objects (unused attachments, effects meshes, etc.) that are
// wildly oversized or offset, which blows up the auto-framed scale and makes orbit/pan feel broken.
function buildObjectPanel() {
  refreshSkinVfxModel();
  const list = $('viewport-obj-list');
  list.innerHTML = '';
  for (const [index, o] of objects.entries()) {
    const row = document.createElement('div');
    row.className = 'vp-obj' + (o.root.visible ? '' : ' hidden-obj');
    const cb = document.createElement('input');
    cb.type = 'checkbox';
    cb.checked = o.root.visible;
    cb.disabled = modelLoading;
    cb.addEventListener('change', () => {
      const checked=cb.checked;
      changeObjects(checked?[o]:[],()=>{
        soloSnapshot = soloTarget = null;
        o.root.visible = checked;
        if (o.kind==='weapon') o.enabled=checked;
      });
    });
    const lbl = document.createElement('span');
    const maskEyes = o.attachment?.socket === 'head';
    lbl.textContent = meshMeta[index]?.previewLabel ||
      (maskEyes ? 'Mask eyes' : (o.kind==='weapon' ? 'Weapon · ' : '') + (o.name || 'Object'));
    lbl.title = o.name || '';
    const label = document.createElement('label'); label.append(cb, lbl); row.appendChild(label);
    if (o.attachment) {
      if (!o.loaded) cb.title='Loads when selected.';
      else if (!o.binding) cb.title='No compatible attachment was found on the visible body.';
    } else if (o.kind==='weapon') {
      const hand=document.createElement('select');hand.className='vp-weapon-hand';hand.setAttribute('aria-label','Attach '+o.name);
      hand.replaceChildren(...[['auto','Match weapon rig'],['right','Right hand'],['left','Left hand'],['both','Both hands']].map(([value,label])=>new Option(label,value)));
      hand.disabled=modelLoading;
      hand.value=o.hand || 'auto';hand.addEventListener('change',()=>{const value=hand.value;changeObjects([o],()=>{o.hand=value;o.enabled=true;});});
      row.append(hand);
      if (!o.loaded) cb.title='Loads when selected.';
      else if (!o.binding) cb.title='No compatible hand socket was found on the visible body.';
    }
    const solo = document.createElement('button'); solo.className = 'vp-solo'; solo.textContent = 'Solo';
    solo.setAttribute('aria-label', `Isolate ${o.name || 'object'}`);
    solo.setAttribute('aria-pressed', String(soloTarget === o));
    solo.disabled = modelLoading || objects.length < 2;
    solo.addEventListener('click', () => {
      changeObjects([o],()=>{
      if (soloTarget === o) {
        for (const object of objects) object.root.visible = soloSnapshot.get(object) ?? true;
        soloSnapshot = soloTarget = null;
      } else {
        if (!soloSnapshot) soloSnapshot = new Map(objects.map(object => [object,object.root.visible]));
        soloTarget = o; for (const object of objects) object.root.visible = object === o;
      }
      },{attachments:false});
    });
    row.appendChild(solo);
    list.appendChild(row);
  }
  $('viewport-obj-count').textContent = objects.length + (objects.length === 1 ? ' object' : ' objects');
  const bodies=objects.flatMap((object,index)=>object.kind==='weapon'?[]:[index]);
  const visible = bodies.filter(index=>objects[index].root.visible);
  if (!objects.length && !modelLoading) $('viewport-model-menu').open=false;
  const editable = objects.find(o => o.root.visible);
  const replace = $('viewport-mesh-edit');
  replace.disabled = modelLoading || !editable;
  replace.title = modelLoading ? 'Wait for the model to load.' : editable
    ? 'Choose a replacement for ' + editable.name : 'Show a part to choose a replacement.';
  const select = $('viewport-model-choice');
  select.disabled=modelLoading;
  $('viewport-chroma').disabled=modelLoading;
  const pair = peniForms();
  const formLabel = index => {
    if (bodies.length <= 1) return '';
    const label = meshMeta[index]?.previewLabel || costumeFormLabel(meshMeta[index]?.game_rel);
    return pair && label === 'Peni Parker' && index !== pair.pilot ? 'Peni Parker (gameplay mesh)' : label;
  };
  const both = pair && visible.includes(pair.pilot) && visible.includes(pair.mech);
  const peniControl = $('viewport-peni-forms');
  peniControl.hidden = !pair;
  if (pair) {
    for (const button of peniControl.querySelectorAll('button')) {
      const view = button.dataset.peniView;
      button.setAttribute('aria-pressed', String(view === 'both' ? both : !both && visible.includes(pair[view])));
      button.disabled = modelLoading;
    }
  }
  select.replaceChildren(...bodies.map(index => new Option(formLabel(index) || `Mesh ${index + 1} · ${objects[index].name}`, String(index))),
    ...(pair ? [new Option('Peni Parker and SP//dr', 'both')] : []),
    new Option('All mesh parts', 'all'), new Option('Custom visibility', 'custom'));
  select.querySelector('[value="custom"]').hidden = true;
  select.value = visible.length === 1 ? String(visible[0]) : both ? 'both' : visible.length === bodies.length ? 'all' : 'custom';
  $('viewport-model-label').textContent = bodies.length > 1
    ? visible.length === 1 ? formLabel(visible[0]) || `Model ${bodies.indexOf(visible[0]) + 1} of ${bodies.length}`
      : `${visible.length} body forms` : 'Model';
  $('viewport-model-hint').textContent = objects.length > 1
    ? 'Choose a body form. Compatible weapons follow its rig; use the controls below for other parts.' : 'This preview contains one mesh.';
  updateSidebarVisibility();
}

// Make a mesh material matte (glTF's default is fully metallic → renders black w/o env map) and
// register it under its MI slot name so we can tint it from material params later.
function prepMaterial(m, meta, parser) {
  if (!m || !m.isMeshStandardMaterial) return;
  if (isRimShell(m.name)) { m.visible=false; return; }
  m.metalness = 0.0;
  m.roughness = 0.85;
  m.color.setHex(0xb8b8c0);
  // MR meshes carry COLOR_0 vertex colors that are mostly (0,0,0) mask/data channels — NOT display
  // colors. GLTFLoader auto-enables vertexColors, so the shader multiplies texture × tint × black =
  // pure black. Ignore them so the albedo map and tint actually show.
  m.vertexColors = false;
  m.needsUpdate = true;
  const index=parser?.associations?.get(m)?.materials;
  const definition=parser?.json?.materials?.[index];
  const sourceName=definition?.name ?? m.name ?? '';
  m.userData.slotName=sourceName;
  const nm=meta?.game_rel && Number.isInteger(index) ? `${meta.game_rel}::${index}` : sourceName;
  m.name=nm;
  if (meta?.game_rel && Number.isInteger(index)) {
    let binding=meshSlots.find(item=>item.game_rel===meta.game_rel);
    if (!binding) {
      binding={game_rel:meta.game_rel,slots:[]};
      if (meta.lobbyShape != null) binding.lobby_shape=meta.lobbyShape;
      meshSlots.push(binding);
    }
    if (!binding.slots.some(slot=>slot.key===nm)) {
      const slot = {key:nm,name:sourceName,material_index:index};
      const cooked = definition?.extras?.atelier_slot_index;
      if (Number.isInteger(cooked) && cooked >= -1) slot.cooked_slot_index = cooked;
      binding.slots.push(slot);
    }
  }
  if (nm) (matsByName[nm] || (matsByName[nm] = [])).push(m);
}

function collectMats(root, meta, parser) {
  root.traverse(o => {
    if (!o.isMesh || o.userData.previewEffect) return;
    o.frustumCulled = false;
    if (!repairCollapsedPreviewNormals(o.geometry, meta.game_rel)) discardParallelTangents(o.geometry);
    addArcanaForearmWeights(o, meta.game_rel);
    const shadowUV = hasShadowUV(o.geometry);
    for (const m of (Array.isArray(o.material) ? o.material : [o.material])) {
      if (!Object.values(matsByName).some(ms=>ms.includes(m))) prepMaterial(m,meta,parser);
      addLunaEyeAtlasUV(o.geometry, meta.game_rel, m.userData.slotName);
      if (applyYggrootGemColours(o.geometry, meta.game_rel, m.userData.slotName)) {
        m.vertexColors = m.userData.yggrootVertexColours = true;
        m.color.setHex(0xffffff);
      }
      if (!shadowUV) m.userData.hasShadowUV = false;
    }
  });
}

// Set each part's color: the base/tint param if there is one (multiplies over the map), else white
// when a texture map is present, else the matte grey placeholder.
function retint(name) {
  const d = matData[name]; if (!d) return;
  const chip = [...document.querySelectorAll('.vp-mat')].find(row=>row.dataset.material===name)?.querySelector('.vp-material-chip');
  if (chip) chip.style.background=materialChipColor(name,d);
  const baseRgb = d.eye_preview ? null : previewPaintTint(d,
    paramRgb(name, d.baseIdx) || d.inherited_colors?.[previewBaseIdx(d, d.inherited_colors || [])]?.rgba);
  const emiRgb  = paramRgb(name, d.emiIdx);
  const shade = galleryShade(d, edited[name]);
  const highlights = studioHighlights(d, shade);
  const warlock = ringMaster(d);
  const effect = warlock && previewEffects(d, edited[name]);
  for (const m of (matsByName[name] || [])) {
    // albedo tint (base colour param, else white over the map / grey placeholder)
    if (baseRgb) m.color.setRGB(baseRgb[0], baseRgb[1], baseRgb[2], THREE.LinearSRGBColorSpace);
    else m.color.setHex(m.map || m.vertexColors ? 0xffffff : 0xb8b8c0);
    applyEmissive(m, d, emiRgb);
    applyEyeOverlay(m, d);
    m.userData ||= {};
    m.userData.galleryShade = shade;
    m.userData.studioHighlights = highlights;
    if (warlock) m.translucency = effect;
  }
  invalidateFrame();
}

async function applyMatTexture(name, texGameRel, slot = 'map', ver = '0', url = null) {
  // Textures are big (2048²) and expensive to upload — load each once, cache, and reuse across opens.
  // Both the model and material-set generation must still match before applying a texture.
  // The cache key + URL include `ver` (edited-PNG mtime): unedited textures stay cached across opens,
  // but once the user edits one its stamp changes → we refetch and show the edit.
  ver = ver || '0';
  const gen = generation, matGen = materialGeneration;
  const effectKey = slot.startsWith('translucent:') ? slot.split(':')[1] : null;
  const materialSlot = slot === 'eyeEmissiveMap' ? 'emissiveMap' : slot === 'eyeAtlasMap' ? 'map' : slot;
  const textureKind = slot === 'emissiveMap' ? 'map' : slot;
  const key = viewportProject + ':' + textureKind + ':' + (url || texGameRel) + '@' + ver;
  let tex = texCache.get(key);
  if (!tex) {
    const pendingKey=gen+':'+matGen+':'+key;
    let pending=texPending.get(pendingKey);
    if(!pending) {
      const load=materialLoad;
      pending=(async()=>{
        const limit = effectKey === 'flipbook' ? '&max_dim=2048'
          : effectKey || ['normalMap', 'aoMap', 'roughnessMap', 'gallerySpecularMap', 'galleryHairMap', 'galleryHairShift', 'galleryHairNoise'].includes(slot) ? '&max_dim=1024' : '';
        const decoded=effectKey === 'yggrootRuneAtlas'
          ? await loadYggrootRuneAtlas(path => materialTexture(path, load))
          : await materialTexture(url || `/api/texture_png?game_rel=${encodeURIComponent(texGameRel)}&v=${encodeURIComponent(ver)}${limit}`,load);
        if(gen!==generation || matGen!==materialGeneration){decoded.dispose();return null;}
        const prepared = preparePreviewTexture(decoded, slot, renderer);
        texCache.set(key,prepared);
        return prepared;
      })().finally(()=>texPending.delete(pendingKey));
      texPending.set(pendingKey,pending);
    }
    try {
      tex = await pending;
    } catch (e) { if (e.name !== 'AbortError') console.warn('viewport: texture load failed', name, slot, texGameRel, e); return false; }
    if(!tex)return;
  }
  if (gen !== generation || matGen !== materialGeneration) { trimTextureCache(); return; }
  const mats = matsByName[name] || [];
  if (!mats.length) return;   // the current model has no slot of this name (user switched meshes)
  const live = materialSlot === 'map' ? liveDyeTextures.get(name) : null;
  for (const m of mats) {
    if (slot === 'roughnessMap') applyPreviewOrm(m, tex, matData[name]);
    else if (effectKey) m.translucentMaps = {...m.translucentMaps, [effectKey]: tex};
    else m[materialSlot] = live || tex;
    if (!effectKey) m.needsUpdate = true;
  }
  if (materialSlot === 'map') baselineMaps.set(name, tex);
  retint(name);   // re-derive colour/emissive now that the map exists
  trimTextureCache();
  return true;
}

function frameCamera() {
  inspection?.frame();
}

function tintOriginal(material, data) {
  const base = data.eye_preview ? null : data.colors?.[previewBaseIdx(data)] || data.inherited_colors?.[previewBaseIdx(data, data.inherited_colors || [])];
  const tint = previewPaintTint(data, base?.rgba);
  if (tint) material.color.setRGB(...tint.slice(0,3).map(v=>Math.max(0,v)), THREE.LinearSRGBColorSpace);
  else material.color.setHex(material.map || material.vertexColors ? 0xffffff : 0xb8b8c0);
  applyEmissive(material, data);
  applyEyeOverlay(material, data);
  material.userData.galleryShade = galleryShade(data);
  material.userData.studioHighlights = studioHighlights(data, material.userData.galleryShade);
}

// The texture editor owns one part at a time. Rebuilding it for a different
// material would also clear the paused tab and its undo history.
function canSelectMaterial(name) {
  if (name === selectedMaterial || !recolour.pending()) return true;
  focusPendingEdits();
  return false;
}

function pickMaterial(name, openEditor = true, surface = null, textureSlot = null, restoring = false, shaderScalar = null) {
  if (matData[name]?.preview_game_rel || !canSelectMaterial(name)) return false;
  const isolated = surfaceIsolation.active();
  if (!surface && !openEditor && !restoring) {
    surfaceIsolation.clear();
    assembly?.clearPickedSurface();
  }
  if (isolated && (isolated.name !== name || surface && (isolated.object !== surface.object ||
      (surface.faceIndex ?? -1) * 3 < isolated.start || (surface.faceIndex ?? -1) * 3 >= isolated.end))) surfaceIsolation.clear();
  if (surface) assembly?.surfacePicked(surface);
  else { assembly?.clearWorklight(); assembly?.clearSurfaceLabel(); }
  if (!openEditor && !restoring) studioNavigation?.select();
  if (!matData[name]) {
    selection.clear();
    selectedMaterial=assembly?.active() && matsByName[name] ? name : null;
    buildPanel();note('This part has no editable material parameters.', 'warning');return;
  }
  selectedMaterial = name;
  selection.selected(surface);
  $('viewport-material-search').value = '';
  buildPanel();
  if (surface?.uv) shaderOracle.pick(surface.uv, surface.uv1);
  if (surface && $('viewport-material-editor').dataset.colourRegionsLead === 'true') $('viewport-mat-section').scrollTop = 0;
  const row = [...document.querySelectorAll('#viewport-mat-list .vp-mat')].find(row => row.dataset.material === name);
  row?.scrollIntoView({block:'nearest', inline:'nearest'});
  if (!openEditor) {
    if (!assembly?.active() && !matchMedia('(max-width:720px)').matches) {
      const section=$('viewport-mat-section'), editor=$('viewport-material-editor');
      section.scrollTop += editor.getBoundingClientRect().top-section.getBoundingClientRect().top;
    }
    return;
  }
  const info = matData[name];
  if (!info?.game_rel) { note('Material parameters are unavailable for this section.', 'warning'); return; }
  if (assembly?.active() && !verifiedBinding(info) && !assembly.canEditCandidate(info)) {
    note('Show the colour controls to edit the matched material.', 'warning'); return;
  }
  if (hasPendingEdits()) { focusPendingEdits(); return; }
  if (typeof window.openMaterialEditor !== 'function') { $('viewport-material-editor').querySelector('input')?.focus(); return; }
  const partLabel = textureSlot && textureSlot === capeLiningSlot(info) ? 'Cape lining' : materialLabel(name);
  const item = {name:info.game_rel.split('/').pop(), game_rel:info.game_rel, partLabel};
  if (shaderScalar) item.shaderScalar = shaderScalar;
  const skin = currentSkin || meshSkin;
  item.hairSwap = donorPaths(matData, [info]).length > 0;
  if (!item.hairSwap && lobbyShape === null && verifiedBinding(info) && info.mapping_via === 'imports' &&
      !info.preview_game_rel && !info.preview_hidden && !info.hidden && !info.shared_slots && !info.material_warning &&
      info.mesh_game_rel && Number.isInteger(info.slot_index) && skin) {
    item.pairSelection = {skin_id:skin, mesh:info.mesh_game_rel, slot_index:info.slot_index};
    const stamp = generation, sameSelection = selection.checkpoint();
    item.pairCurrent = () => sameSelection() && stamp === generation && selectedMaterial === name &&
      lobbyShape === null && matData[name] === info && (currentSkin || meshSkin) === skin &&
      viewportProject === window.atelierProject();
  } else item.pairUnverified = true;
  const target = libraryBinding(assembly?.materialPreviewSection(name, info), info);
  const scene = generation, project = viewportProject;
  let isolate = false, stamp;
  if (target) {
    const current = () => scene === generation && stamp === materialGeneration &&
      project === viewportProject && project === window.atelierProject?.() &&
      matData[name] === info && selectedMaterial === name && assembly.active() &&
      assembly.materialPreviewSection(name, info)?.id === target.sectionId;
    item.savedSurface = {current, open:close => {
      if (!current()) return;
      isolate = true;
      return close();
    }};
  }
  openConnectedEditor('material-overlay', () => {
    // Pausing the viewer cancels outstanding map loads and advances the
    // material generation. Bind the action to the now suspended scene.
    stamp = materialGeneration;
    return window.AtelierAssetEditors?.material(item, textureSlot) || window.openMaterialEditor(item);
  }, async () => {
      assembly?.invalidateReferences();
      const loaded = await loadMaterials(chromaSkin || meshSkin);
      if (!isolate || scene !== generation || project !== viewportProject ||
          project !== window.atelierProject?.() || selectedMaterial !== name) return;
      if (loaded === false || !isolateSavedSurface(target)) {
        note('The saved surface could not be verified. Select the visible part on the model again.', 'warning');
      }
    });
}

function isolateSavedSurface(target) {
  const binding = assembly?.resolveLibraryBinding(target);
  if (!binding || !assembly.active() || !surfaceIsolation.canSet(binding.section)) return false;
  const name = binding.section.name;
  if (selectedMaterial !== name || assembly.materialPreviewSection(name, matData[name])?.id !== target.sectionId) return false;
  return assembly.isolateMaterialPreview(name, matData[name]);
}

function preserveOrbit(lockFraming = true) {
  // Discard residual orbit inertia at the exact pose handed to the editor.
  // Otherwise the first resumed frames continue a drag made before the handoff.
  const position = camera.position.clone(), target = controls.target.clone(), damping = controls.enableDamping;
  controls.enableDamping = false; controls.update();
  camera.position.copy(position); controls.target.copy(target); controls.update();
  controls.enableDamping = damping;
  if (lockFraming) inspection.preserveFraming();
}

function pausePreview() {
  assembly?.clearWorklight(); assembly?.clearSurfaceLabel();
  const playing = animation.pause();
  preserveOrbit();
  cancelMaterialLoad();
  $('viewport-overlay').classList.remove('active');
  stopFrames();
  return playing;
}

function currentLibraryHandoff(handoff) {
  return !!handoff && libraryHandoff === handoff && generation === handoff.generation
    && lobbyShape === handoff.form && viewportProject === handoff.project
    && handoff.project === window.atelierProject?.();
}

async function revealAssemblyAsset(target) {
  if (!assembly.active() || !$('viewport-overlay').classList.contains('active') ||
      viewportProject !== window.atelierProject?.() || !assembly.resolveLibraryBinding(target)) return;
  if (hasPendingEdits() || skinVfx?.dirty()) {
    note('Save or cancel the pending model edits before revealing this file.', 'warning'); return;
  }
  if (connectedEditorPending || modelLoading || materialTask || inspection.capturing()) {
    note('Wait for the model preview to finish before revealing this file.', 'info'); return;
  }

  recolour.cancelPick();
  const handoff = {target, generation, form:lobbyShape, project:viewportProject, playing:pausePreview(), busy:true};
  libraryHandoff = handoff;
  // Revealing a file from embedded Assembly needs the Library route without
  // closing the parked scene or writing any preview to the project.
  if ($('viewport-overlay').classList.contains('mounted')) {
    await window.AtelierWorkspace.library({closed:true});
    if (!currentLibraryHandoff(handoff)) return;
  }
  let result;
  try { result = await window.AtelierAssetEditors.revealLibraryAsset(target, handoff.project); }
  catch { result = 'unavailable'; }
  if (!currentLibraryHandoff(handoff)) return;
  handoff.busy = false;
  if (result === 'unavailable') {
    const binding = assembly.resolveLibraryBinding(target);
    if (binding) {
      resumeLibraryHandoff(handoff, binding);
      note('This exact asset could not be located in Library.', 'warning');
    }
  }
}

function canShowOnModel(item) {
  const handoff = libraryHandoff;
  return currentLibraryHandoff(handoff) && !handoff.busy
    && handoff.target.gameRel === item.game_rel && handoff.target.fileType === item.file_type;
}

function resumeLibraryHandoff(handoff, binding, returnedFromLibrary = false) {
  libraryHandoff = null;
  inspection.show({focusCanvas:false});
  const focus = assembly.restoreLibraryBinding(binding, returnedFromLibrary);
  requestAnimationFrame(() => {
    if (generation !== handoff.generation || lobbyShape !== handoff.form
        || viewportProject !== handoff.project || window.atelierProject?.() !== handoff.project
        || !$('viewport-overlay').classList.contains('active')) return;
    onResize();
    if (!surfaceIsolation.active()) focus().focus({preventScroll:true});
  });
  invalidateFrame();
  animation.resume(handoff.playing);
}

function libraryMaterialSurface(item, currentVisit) {
  if (item.file_type !== 'material' || !canShowOnModel(item)) return null;
  const handoff = libraryHandoff;
  const current = () => currentLibraryHandoff(handoff) && !handoff.busy &&
    !!assembly.resolveLibraryBinding(handoff.target);
  if (!current()) return null;
  return {current, open:async close => {
    if (!current() || !await close() || !current()) return;
    if (!currentVisit()) {
      window.toast?.('Return to the exact Library material to inspect this surface.', 'warning');
      return;
    }
    await showLibraryAsset(item, currentVisit, true);
  }};
}

async function showLibraryAsset(item, currentVisit, isolate = false) {
  if (!canShowOnModel(item) || !currentVisit()) return;
  const handoff = libraryHandoff;
  handoff.busy = true;
  try {
    // File-first edits may have changed the material links while the scene was paused.
    // Re-read the live project's bindings and restore the same primitive and form.
    assembly.invalidateReferences();
    const loaded = await loadMaterials(chromaSkin || meshSkin);
    if (!currentLibraryHandoff(handoff) || !currentVisit()) return;
    // A failed material read leaves the suspended scene available for retry.
    // A readable material set that no longer matches invalidates the link.
    if (loaded === false && !Object.keys(matData).length) return;
    const binding = assembly.resolveLibraryBinding(handoff.target);
    if (binding) {
      resumeLibraryHandoff(handoff, binding, true);
      if (isolate && !isolateSavedSurface(handoff.target)) {
        note('Select a visible surface to isolate this material.', 'warning');
      }
      return;
    }
    throw Error('The file no longer matches the verified model slot. Reopen the model to inspect it.');
  } catch (error) {
    if (currentLibraryHandoff(handoff) && currentVisit()) {
      clearModel();
      window.toast?.(error.message || 'Could not verify this file on the model.', 'warning');
    }
  } finally {
    handoff.busy = false;
  }
}

window.addEventListener('atelier:project-assets', event => {
  if (libraryHandoff && event.detail?.project === window.atelierProject?.() &&
      event.detail.project !== libraryHandoff.project) clearModel();
  if (event.detail?.project === viewportProject) {
    refreshSignalRail();
    inspection?.refreshProof();
  }
});

// Keep one scene alive while the established editor owns its ordinary modal.
// Returning refreshes material metadata while retaining camera, part and rig pose.
async function openConnectedEditor(overlayId, openEditor, refresh = true) {
  if (connectedEditorPending) return;
  if (modelLoading) {note('Wait for the model to finish loading before opening an editor.','info');return;}
  if (inspection?.capturing()) {note('Wait for the capture to finish before opening an editor.','info');return;}
  if (hasPendingEdits()) { focusPendingEdits(); return; }
  const gen = generation, project = viewportProject;
  connectedEditorPending = true;
  const playing = pausePreview();
  let returned = false, opened = false;
  materialReturnObserver?.disconnect();
  const resume = async () => {
    const overlay = $(overlayId);
    if (returned || overlay?.classList.contains('active') || !opened) return;
    returned = true; connectedEditorPending = false;
    materialReturnObserver?.disconnect(); materialReturnObserver = null;
    if (gen !== generation || project !== (window.atelierProject?.() || '')) return;
    $('viewport-overlay').classList.add('active'); requestAnimationFrame(onResize);
    // Return focus as soon as Studio is available, not after the network
    // refresh, when the user may already have moved to another control.
    if (document.activeElement === document.body || overlay?.contains(document.activeElement)) {
      $('viewport-canvas').focus({preventScroll:true});
    }
    invalidateFrame();
    try {
      if (typeof refresh === 'function') await refresh();
      else if (refresh) {assembly?.invalidateReferences();await loadMaterials(chromaSkin || meshSkin);}
    } catch(error) {if(gen===generation)note(error.message || 'The preview could not refresh.','warning');}
    finally {
      if (gen === generation) {animation.resume(playing);inspection.selectSurface(assembly?.selectedSurface());assembly?.sync();}
    }
  };
  materialReturnObserver = new MutationObserver(resume);
  materialReturnObserver.observe(document.body, {subtree:true,attributes:true,attributeFilter:['class']});
  try { await openEditor(); }
  catch (error) { note(error.message || 'The editor could not be opened.','warning'); }
  finally { opened = true; resume(); }
}

function canSwapHair(info) {
  const hair = info && (isHairSlot(info) ||
    (/^MI_\d+_Highpoly$/i.test(info.slot_name) && isHairSlot({game_rel:info.game_rel})));
  return !!(hair && verifiedBinding(info) &&
    /^Characters\/\d{4}\/\d{7}\/Meshes\/(?:\d+\/)?SK_\d+_\d+(?:_Lobby)?$/.test(info.mesh_game_rel));
}

function editAssemblyMesh(gameRel, hairSwap = false) {
  const changed = new Set();
  let handoff;
  return openConnectedEditor('mesh-edit-overlay',()=>window.AtelierMeshEdit?.open(
    {game_rel:gameRel,name:gameRel.split('/').pop()}, {preserveViewport:true,hairSwap,
      onChanged(path, finished) { changed.add(path); handoff = finished; }}),
    ()=>changed.size ? refreshAssemblyMeshes(changed, handoff, hairSwap) : undefined);
}

async function refreshAssemblyMeshes(changed, handoff, hairSwap) {
  resetModelArrival();
  surfaceIsolation.clear();
  const gen = generation;
  const replacements = [];
  modelLoading = true;inspection.setLoading(true);refreshBlenderBtn();
  preserveAnimationCamera = true;
  try {
    // Decode first so a failed replacement leaves the current scene inspectable.
    for (const [index, object] of objects.entries()) if (object.loaded && changed.has(meshMeta[index]?.game_rel)) {
      const meta = meshMeta[index];
      const gltf = await loadViewportGltf('/api/model_gltf?game_rel='+encodeURIComponent(meta.game_rel));
      if(gen!==generation){disposeTree(gltf.scene);return;}
      const rig = await preparePreviewRig(gltf, meta.game_rel);
      if(gen!==generation){disposeTree(gltf.scene);return;}
      replacements.push({object,meta,gltf,rig});
    }
    if(!replacements.length)return;
    // Decode in parallel. Keep the current scene painted until the dock flight
    // finishes or is interrupted, before the first expensive replacement draw.
    if (handoff) {
      await handoff;
      // Let the last contact paint before replacing the rig. A promise
      // continuation alone runs inside the final animation frame.
      if (gen === generation && !document.hidden) await new Promise(resolve => setTimeout(resolve, 0));
    }
    if (gen !== generation) return;
    if (hasPendingEdits()) {
      note('The replacement was saved. Finish your current edits, then reopen the preview to see it.', 'warning');
      return;
    }
    const selectedSlot = matData[selectedMaterial], selectionCurrent = selection.checkpoint();
    animation.reset();inspection.clearMaterials();clearLiveDyes();
    for(const {object,meta,gltf,rig} of replacements) {
      const old=object.root, materials=new Set();
      old.traverse(mesh=>{if(mesh.isMesh)for(const material of Array.isArray(mesh.material)?mesh.material:[mesh.material])materials.add(material);});
      for(const [key,list] of Object.entries(matsByName)) {
        matsByName[key]=list.filter(material=>!materials.has(material));
        if(!matsByName[key].length){delete matsByName[key];delete matData[key];baselineMaps.delete(key);}
      }
      meshSlots=meshSlots.filter(record=>record.game_rel!==meta.game_rel);
      collectMats(gltf.scene,meta,gltf.parser);
      gltf.scene.visible=old.visible;modelRoot.remove(old);
      if(object.paired){modelRoot.remove(object.paired.root);disposeTree(object.paired.root);object.paired=null;}
      object.root=gltf.scene;object.animations=gltf.animations;object.rig=rig;object.binding=null;
      modelRoot.add(gltf.scene);disposeTree(old);
      replacements.find(record=>record.gltf===gltf).installed=true;
    }
    replacements.length=0;
    for(const object of objects) if(object.loaded)animation.register({scene:object.root,animations:object.animations});
    syncAttachments();assembly?.invalidateReferences();await loadMaterials(chromaSkin || meshSkin);
    if(gen!==generation)return;
    if (selectionCurrent() && selectedSlot && hairSwap && changed.has(selectedSlot.mesh_game_rel)) {
      selectedMaterial = selectionAfterSwap(matData, selectedSlot);
    } else if(selectionCurrent() && selectedSlot && Number.isInteger(selectedSlot.slot_index)) {
      const match=Object.keys(matData).find(key=>matData[key].mesh_game_rel===selectedSlot.mesh_game_rel && matData[key].slot_index===selectedSlot.slot_index);
      selectedMaterial=match || null;
    }
    const body=objects.findIndex(object=>object.root.visible && object.kind!=='weapon');
    if(body>=0)await animation.discover(meshMeta[body].game_rel);
    if(gen===generation){buildObjectPanel();buildPanel();note('Replacement loaded · camera preserved','success');}
  } finally {
    for(const {gltf,installed} of replacements)if(!installed)disposeTree(gltf.scene);
    if(gen===generation){preserveAnimationCamera=false;modelLoading=false;inspection.setLoading(!!materialTask);refreshBlenderBtn();buildObjectPanel();assembly?.sync();}
  }
}

async function editAssemblyTexture(source) {
  if (hasPendingEdits()) { focusPendingEdits();return; }
  const gen = generation, project = viewportProject;
  await window.AtelierAssetEditors?.texture(source.game_rel);
  if (gen === generation && project === viewportProject) assembly?.sync();
}

function replaceAssemblyTexture(source, makePrivate) {
  if (hasPendingEdits()) { focusPendingEdits();return; }
  window.AtelierAssetEditors?.replaceTexture(source.game_rel, null, makePrivate);
}

async function makePrivateTexture(link, file) {
  if (hasPendingEdits()) { focusPendingEdits(); return; }
  if (!link.mesh.startsWith('Characters/'+(chromaSkin || meshSkin)?.slice(0,4)+'/'+(chromaSkin || meshSkin)+'/')) {
    note('This costume is using a borrowed mesh. Choose a directly linked material.','warning');
    return;
  }
  const gen = generation, project = viewportProject, part = selectedMaterial;
  const valid = () => gen === generation && part === selectedMaterial && project === viewportProject &&
    project === window.atelierProject?.() && assembly?.active() && !hasPendingEdits();
  const playing = animation.pause();
  try {
    const result = await window.AtelierAssetRefs.privateCopy(link, project, valid, file);
    if (!valid() || !result?.ok) return;
    await window.loadSidebar?.();
    if (!valid()) return;
    assembly?.invalidateReferences();
    await loadMaterials(chromaSkin || meshSkin);
    if (valid()) note(result.materials?.length === 2
      ? 'One private texture and both materials added to the Mod tray.'
      : 'Private texture and material added to the Mod tray.', 'success');
  } catch(error) { if(valid()) note(error.message,'warning'); }
  finally { if(gen===generation) animation.resume(playing); }
}

window.addEventListener('atelier:asset-updated', event => {
  if (!assembly?.active() || !inited || event.detail?.project !== viewportProject || connectedEditorPending) return;
  const path = event.detail.game_rel;
  if (!Object.values(matData).some(info=>Object.values(info.textures || {}).some(texture=>texture.toLowerCase() === path?.toLowerCase()))) return;
  clearTimeout(assemblyRefreshTimer);
  assemblyRefreshTimer = setTimeout(()=>{
    if (!$('viewport-overlay').classList.contains('active')) return;
    if (hasPendingEdits()) {note('A connected texture changed. Save or revert studio colours before refreshing.','info');return;}
    loadMaterials(chromaSkin || meshSkin);
  },300);
});

// ── materials: fetch params, tint mesh parts, build the recolor panel ─────────
// Runs fully in the background: the mesh is already up and orbitable (viewport-loading is long
// gone by the time this is called), so we surface progress with a toast spinner — same as every
// other long-running job in the app — instead of the blocking mesh-load overlay. The sidebar
// (#viewport-materials) appears as soon as params are back; textures fill in live on whatever
// model is current, no reopen needed — this just keeps the user informed while that happens.
// ── "materials from" picker ───────────────────────────────────────────────────
// The selected costume may use another skin's body. Keep its identity when
// opening, restoring the workspace or choosing a different material set.
let chromaSkin = null;      // optional material set selected in the picker
let meshSkin   = null;      // costume opened in Studio; geometry paths live in meshMeta
let lobbyForms = [], lobbyShape = null, lobbyFormsLoading = false, renderedLobbyForms = null;

function syncLobbyForms() {
  const controls = $('viewport-lobby-form-controls');
  controls.hidden = !meshSkin || !objects.length;
  const button = $('viewport-load-lobby-forms');
  button.hidden = lobbyForms.length > 0;
  button.disabled = modelLoading || lobbyFormsLoading;
  button.textContent = lobbyFormsLoading ? 'Finding lobby forms…' : 'Load lobby forms';
  const select = $('viewport-lobby-form');
  $('viewport-lobby-form-row').hidden = !lobbyForms.length;
  select.disabled = modelLoading;
  if (renderedLobbyForms !== lobbyForms) {
    renderedLobbyForms = lobbyForms;
    select.replaceChildren(new Option('Gameplay', ''), ...lobbyForms.map(form =>
      new Option(`Lobby · ${costumeFormLabel(form.meshes[0].game_rel) || form.meshes[0].name}`, form.shape)));
  }
  const nextValue = lobbyShape ?? '';
  if (select.value !== nextValue) select.value = nextValue;
}

async function loadLobbyForms() {
  if (!meshSkin || modelLoading || lobbyFormsLoading) return;
  const gen = generation;
  lobbyFormsLoading = true;
  syncLobbyForms();
  try {
    const response = await sceneFetch(`/api/skin_lobby_forms?skin_id=${encodeURIComponent(meshSkin)}`).then(r => r.json());
    if (gen !== generation) return;
    if (!response.ok) throw Error(response.error || 'Lobby forms are unavailable');
    lobbyForms = response.forms;
    if (!lobbyForms.length) note('No authored lobby forms were found for this costume.','info');
  } catch (error) {
    if (gen === generation) note(error.message,'warning');
  } finally {
    if (gen === generation) {
      lobbyFormsLoading = false;
      syncLobbyForms();
    }
  }
}

async function switchLobbyForm(event) {
  const shape = event.target.value || null;
  if (shape === lobbyShape || modelLoading) return;
  await open(meshSkin, $('viewport-title').textContent, null, chromaSkin, {forms:lobbyForms, shape}, {variantCarry:true});
  syncLobbyForms();
}

async function buildChromaPicker(skinId, meshGameRel) {
  const gen = generation;
  const row = $('viewport-chroma-row'), sel = $('viewport-chroma');
  if (!row || !sel) return;
  // Walk up from the LOADED MESH's real path to the folder holding the skin folders, rather than
  // deriving it from the id — the folder schema isn't reliably a skin id (e.g. 1060CommonMaterial).
  const parts = String(meshGameRel || '').split('/');    // Characters/<char>/<skin>/.../SK_x
  if (parts.length < 3) { row.style.display = 'none'; return; }
  const parent = parts.slice(0, 2).join('/');            // Characters/<char>
  let list = [];
  try {
    const d = await projectFetch(`/api/browse_material_dirs?path=${encodeURIComponent(parent)}`).then(r => r.json());
    if (gen !== generation) return;
    list = (d && d.dirs) || [];
  } catch (e) { if (gen === generation) row.style.display = 'none'; return; }
  list = list.filter(s => s.materials > 0);
  if (list.length < 2) { row.style.display = 'none'; return; }
  sel.replaceChildren(...list.map(s => {
    const label = s.label ? `${s.label} (${s.name})` : s.name;   // "COASTAL KUMIHO (1060501)"
    const option = document.createElement('option'); option.value = s.name;
    option.selected = s.name === (chromaSkin || skinId);
    option.textContent = label + `${s.name === skinId ? ' — this skin' : ''} · ${s.materials} mat`
      + `${s.meshes ? `, ${s.meshes} mesh` : ', no mesh'}`;
    return option;
  }));
  let change = 0;
  sel.onchange = async () => {
    const value = sel.value, ticket = ++change;
    const allowed = await canLeave();
    // This select is reused across scenes. A closed prompt may belong to
    // another costume, or to an option the user has since changed.
    if (gen !== generation || ticket !== change || sel.value !== value) return;
    if (!allowed) { sel.value = chromaSkin || skinId; return; }
    chromaSkin = value;
    showStudioIdentity(chromaSkin, sel.selectedOptions[0]?.textContent);
    $('viewport-status').textContent = `Materials: ${sel.selectedOptions[0]?.textContent || chromaSkin}`;
    loadMaterials(chromaSkin);
    rememberWorkspace();
  };
  row.style.display = '';
}

// Chroma MI names carry their OWN skin id: the base mesh's slot is MI_10600_1060300_Equip_01 but
// the chroma ships MI_10600_1060301_Equip_01 — same material, different digits. So slot matching
// ignores the six/seven-digit skin identifier, preserving the five-digit rig identifier.
// Transformed forms such as 10290 and 10291 have separate slots and must never share a key.
const _canonName = n => String(n || '').toLowerCase().replace(/\d{6,}/g, '#');

function loadMaterials(skinId, additions=null) {
  if(!additions) {
    cancelMaterialLoad();
    for (const timer of Object.values(_dyeMeshTimer)) clearTimeout(timer);
  }
  const load = additions && materialLoad && !materialLoad.controller.signal.aborted ? materialLoad
    : {id:crypto.randomUUID(), controller:new AbortController(), project:viewportProject, spinner:null};
  materialLoad = load;
  $('viewport-material-retry').hidden = true;
  inspection?.setLoading(true);
  const task = loadMaterialSet(skinId, load, additions).finally(() => load.spinner?.remove()); materialTask = task; inspection?.refresh();
  const settled = result => {
    if (materialTask !== task) return;
    materialTask = null;
    inspection?.setLoading(modelLoading);
    if (result !== false) inspection?.materialize();
    if (!Object.keys(matData).length) refreshGuidedChooser([]);
    inspection?.refresh();
  };
  task.then(settled,()=>settled(false)); return task;
}

async function loadMaterialSet(skinId, load, additions=null) {
  if (!skinId && !meshSlots.length) return;
  const firstSurface = currentSkin === null && !Object.keys(matData).length;
  currentSkin = skinId;
  window.AtelierViewportIdentity?.show(skinId,heroId);
  const gen = generation;
  const matGen = additions ? materialGeneration : ++materialGeneration;
  const current = () => gen === generation && matGen === materialGeneration && load === materialLoad
    && !load.controller.signal.aborted && load.project === viewportProject && currentSkin === skinId;
  const retryMetadata = () => {
    if (hasPendingEdits()) {
      note('Save or revert edits before retrying materials.', 'warning');
      return;
    }
    return loadMaterials(skinId, additions);
  };
  if(!additions) {
    // clearModel already cleared the previous scene. The new body can be
    // orbitable while its accessories load. Reuse its display copies so
    // ANGLE can finish linking their shaders before Three releases them.
    if (!firstSurface) inspection?.clearMaterials();
    recolour.discard();
    nativeRegions.clear();
    clearLiveDyes(); baselineMaps.clear();
    matData = {}; edited = {};
  }
  const pendingSelection = selectedMaterial, selectionCurrent = selection.checkpoint();
  buildPanel();
  const slots = additions?.names || Object.keys(matsByName);
  const bindings = additions?.meshes || meshSlots;
  const foreign = !!(meshSkin && skinId !== meshSkin);   // applying another skin's materials
  const spinner = document.createElement('span'); spinner.className = 'vp-load-status';
  const stages = $('viewport-appearance')?.lastElementChild;
  if (stages && !modelLoading) stages.textContent = 'Geometry ready · Loading appearance…';
  spinner.innerHTML = '<span>Loading materials…</span>';
  $('viewport-status').replaceChildren(spinner);
  $('viewport-status').dataset.kind = 'info';
  load.spinner = spinner;
  const spinnerMsg = spinner ? spinner.querySelector('span') : null;

  let res;
  try {
    const readSet = names => materialFetch('/api/skin_materials', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      // a foreign skin's MI names won't equal the slot names, so the server-side name filter would
      // drop everything — fetch all of them and match canonically here instead
      body: JSON.stringify({ skin_id: skinId, names, ...(bindings.length ? {meshes:bindings} : {}) }),
    }, load).then(r => r.json());
    res = await readSet(foreign ? [] : slots);
    // Recolour meshes can retain the base skin's MI slot names. Let the canonical matching
    // below pair the selected skin's materials when the exact-name filter finds none.
    if (!foreign && slots.length && res?.ok && res.materials && Object.keys(res.materials).length < slots.length) {
      res = await readSet([]);
    }
  } catch (e) {
    if (e.name !== 'AbortError') console.warn('viewport: skin_materials request failed', e);
    if (spinner) spinner.remove();
    if (e.name !== 'AbortError') offerMaterialRetry('Materials could not be loaded.', current, retryMetadata);
    return false;
  }
  if (gen !== generation || matGen !== materialGeneration) { if (spinner) spinner.remove(); return; }
  if (!res || !res.ok || !res.materials) {
    console.warn('viewport: skin_materials bad response', res);
    if (spinner) spinner.remove();
    offerMaterialRetry('Materials could not be loaded.', current, retryMetadata);
    return false;
  }

  // Keep only materials that appear as slots on the loaded mesh; wire each part. `matName` is the
  // material's own name, `name` is the MESH SLOT it drives — identical for the skin's own materials,
  // but for a foreign chroma they differ by embedded skin id (resolved canonically).
  const slotCanon = {};                                  // canonical slot name -> real slot name
  for (const s of Object.keys(matsByName)) slotCanon[_canonName(s)] = s;
  const resolveSlot = mn => (matsByName[mn] ? mn : slotCanon[_canonName(mn)] || null);
  const matched = {};
  for (const [matName, info] of Object.entries(res.materials)) {
    const name = resolveSlot(matName);
    if (name && slots.includes(name)) matched[name] = info;
  }
  let missingStockHair = false;
  if (Object.values(matched).some(info => info.hair_swap)) {
    const read = path => materialFetch('/api/material_original?game_rel=' + encodeURIComponent(path), {}, load)
      .then(response => response.ok ? response.json() : null);
    for (const [index, object] of objects.entries()) {
      if (object.kind !== 'body' || !object.loaded || object.attachment) continue;
      const loaded = await loadStockHairCompanion(matched, matsByName, meshMeta[index].game_rel, read, current);
      if (loaded === false) missingStockHair = true;
      if (!current()) return;
    }
  }
  const hairShadows = hairShadowSources({...matData, ...matched});
  // With no part selected, only warm an unambiguous diffuse. Never select a part
  // for the user or scan every file on a multi-material model.
  const regionTargets = Object.values(matched).filter(info => info.game_rel
    && !info.preview_game_rel && !info.preview_hidden && !info.hidden
    && editableLink(info));
  const editableDiffuse = new Set(regionTargets.filter(recolour.eligible).map(info => info.texture_roles.basecolor));
  const editableNative = new Set(regionTargets.filter(nativeRegions.owns).map(info => info.game_rel));
  const warm = !additions && editableDiffuse.size + editableNative.size === 1;
  const warmDiffuse = warm && [...editableDiffuse][0], warmNative = warm && [...editableNative][0];
  const texJobs = [];
  // Keep exact slot/map descriptors so retries only request failed textures.
  function queueTexture(name, path, slot, version, url, applied) {
    const run = () => applyMatTexture(name, path, slot, version, url).then(result => {
      if (result && current()) applied?.();
      return result;
    });
    texJobs.push({name, run, pending:run()});
  }
  let hiddenSection = false;
  for (const [name, info] of Object.entries(matched)) {
    info.baseIdx = info.eye_preview ? -1 : previewBaseIdx(info);
    info.emiIdx  = pickEmissiveIdx(info.colors);
    matData[name] = info;
    // Unknown cooked slots keep their decoded appearance and remain read-only.
    if(!info.game_rel)continue;
    hiddenSection ||= !!info.preview_hidden && matsByName[name]?.some(material => material.visible);
    applySectionVisibility(name, info);
    if (info.preview_hidden) continue;
    for (const material of matsByName[name] || []) {
      applySurface(material,info);
      material.map=null;material.emissiveMap=null;material.alphaMap=null;
      material.translucentMaps = null;
      if (material.normalMap?.userData.surfaceDetail) material.normalMap = null;
      if (material.aoMap?.userData.surfaceDetail) material.aoMap = null;
      material.gallerySpecularMap = null;
      material.galleryHairMap = material.galleryHairShift = material.galleryHairNoise = null;
      if (material.roughnessMap?.userData.surfaceDetail) {
        material.roughnessMap = material.metalnessMap = null;
        material.roughness = .85; material.metalness = 0;
      }
    }
    retint(name);
    const tex = info.textures || {};
    const roles=textureRoles(info);
    const detail = characterSurfaceDetails(info, roles);
    const ver = info.tex_ver || {};
    const urls = info.texture_urls || {};
    // Dyeing materials (CHROMAS): the skin's colour lives in the MI's "Region N" params applied
    // through the ColorID mask, NOT in the diffuse — every chroma of a skin shares one diffuse, so
    // loading BaseColor renders them all identically. Ask for the server-side composite instead.
    if (info.eye_preview) {
      const eyeUrl = `/api/eye_texture?size=${eyePreviewSize}&game_rel=${encodeURIComponent(info.game_rel)}&v=${info.eye_ver}`;
      queueTexture(name, tex.ScleraBaseColor, info.eye_atlas ? 'eyeAtlasMap' : 'map', info.eye_ver, eyeUrl);
      if (info.eye_emission && !roles.emissive) queueTexture(name, tex.IrisBaseColor,
        'eyeEmissiveMap', info.eye_ver, eyeUrl + '&layer=emissive');
    } else if (info.dyeable) {
      const materialSource = info.preview_game_rel || info.game_rel;
      queueTexture(name, tex.BaseColor || materialSource, 'map', info.dye_ver || '0',
        dyeTextureUrl(info, materialSource),
        () => {
          if (selectedMaterial === name || !selectedMaterial && info.game_rel === warmNative) nativeRegions.sourceLoaded(name, info, !selectedMaterial);
        });
    } else if (roles.basecolor) {
      const diffuse = roles.basecolor;
      queueTexture(name, diffuse, 'map', ver[diffuse], previewTextureUrl(info, 'basecolor', diffuse),
        () => recolour.sourceLoaded(name, diffuse, !selectedMaterial && diffuse === warmDiffuse));
    }
    if (roles.emissive) queueTexture(name, roles.emissive, 'emissiveMap', ver[roles.emissive], previewTextureUrl(info, 'emissive', roles.emissive));
    const mask = previewOpacityMap(info, roles);
    if (mask.path) queueTexture(name, mask.path, 'alphaMap', ver[mask.path], previewTextureUrl(info, mask.role, mask.path, mask.param));
    if (detail.normal) queueTexture(name, detail.normal, 'normalMap', ver[detail.normal],
      previewTextureUrl(info, 'normal', detail.normal, translucentPreview(info)?.normal === detail.normal ? 'nmtex02' : null));
    for (const [path, slot, url] of translucentTextures(info)) queueTexture(name, path, slot, ver[path], url);
    if (detail.orm) queueTexture(name, detail.orm, 'roughnessMap', ver[detail.orm], urls.orm);
    if (detail.specular) queueTexture(name, detail.specular, 'gallerySpecularMap', ver[detail.specular], urls.specular);
    if (detail.anisotropy) queueTexture(name, detail.anisotropy, 'galleryHairMap', ver[detail.anisotropy], urls.anisotropy);
    if (detail.shift) queueTexture(name, detail.shift, 'galleryHairShift', ver[detail.shift], urls.anisotropy_rotation);
    if (detail.noise) queueTexture(name, detail.noise, 'galleryHairNoise', ver[detail.noise], urls.anisotropy_noise);
    const shadow = hairShadows.get(name);
    if (shadow) queueTexture(name, shadow.path, 'aoMap', shadow.version, shadow.url);
  }
  if (hiddenSection) inspection?.frameIfFit();
  if (!additions && selectionCurrent()) selectedMaterial = pendingSelection;
  buildPanel();   // parameters are ready; textures may still be in flight

  const showReadiness = () => missingStockHair
    ? offerMaterialRetry('Original hair shading could not be loaded.', current, retryMetadata)
    : showMaterialReadiness();
  if (!texJobs.length) {
    if (spinner) spinner.remove();
    // Materials are matched to the mesh by NAME (glTF slot == MI name). A chroma authored with
    // different MI names matches nothing — say so instead of failing silently, since the picker
    // makes that a normal thing for the user to hit.
    if (gen === generation && matGen === materialGeneration && !Object.keys(matched).length) {
      $('viewport-status').textContent = (chromaSkin && chromaSkin !== meshSkin)
        ? `${chromaSkin}: no materials match this mesh's slot names`
        : 'no materials matched';
    } else if (gen === generation && matGen === materialGeneration) {
      showReadiness();
      if (pbrDetailOn) applyPbrDetail(true);
    }
    return;
  }

  // All texture fetches are already in flight together (fired above, not awaited one at a time) —
  // the spinner just reports on that single batch as it lands, part-by-part, until every texture
  // for this model has been decoded and applied.
  const total = texJobs.length;
  let done = 0;
  const tick = () => { if (spinnerMsg && gen === generation && matGen === materialGeneration) spinnerMsg.textContent = `Loading textures… ${done}/${total}`; };
  tick();
  // A cancelled batch can settle after the next skin starts. It must only
  // remove its own token, including when several additions share one load.
  const backlightBatch = Symbol();
  textureBacklightBatches.add(backlightBatch);
  const backlight = $('viewport-texture-backlight');
  backlight.hidden = false;
  if (!textureScan && canRender() && modelRoot?.children.length &&
      textureBacklightBatches.size === 1 && window.AtelierNorthContinuity?.mode() === 'full') {
    textureScan = {start:performance.now(), token:backlightBatch, progress:presentationClock(1120)};
    $('viewport-stage').dataset.northTextures = '';
    invalidateFrame();
  }
  const results = await Promise.allSettled(texJobs.map(job => job.pending.finally(() => { done++; tick(); }))).finally(() => {
    textureBacklightBatches.delete(backlightBatch);
    // The loading indicator ends with the real requests. The light belongs
    // to the first drawable model, which can arrive after the final upload.
    // A cache hit too brief to reveal the backlight needs no scan.
    if (textureScan?.token === backlightBatch && performance.now() - textureScan.start < 160) stopTextureScan();
    backlight.hidden = !textureBacklightBatches.size;
  });
  if (spinner) spinner.remove();
  if (gen === generation && matGen === materialGeneration) {
    const listFailures = (jobs, outcomes) => jobs.filter((job, i) => outcomes[i].status !== 'fulfilled' || outcomes[i].value !== true);
    const showFailures = failed => {
      const names = [...new Set(failed.map(job => materialLabel(job.name)))];
      const label = `Geometry ready · Textures missing: ${names.slice(0, 2).join(', ')}${names.length > 2 ? ` +${names.length - 2} more` : ''}`;
      offerMaterialRetry(label, current, async () => {
        // Do not clear materials, move the camera, or replay the texture scan.
        note('Geometry ready · Retrying missing textures…', 'info');
        const outcomes = await Promise.allSettled(failed.map(job => job.run()));
        if (!current()) return;
        const remaining = listFailures(failed, outcomes);
        if (remaining.length) showFailures(remaining);
        else {
          $('viewport-material-retry').hidden = true;
          showReadiness();
          if (!missingStockHair) inspection?.materialize();
        }
      });
    };
    const failed = listFailures(texJobs, results);
    if (failed.length) showFailures(failed);
    else showReadiness();
    if (pbrDetailOn) applyPbrDetail(true);
    return !failed.length && !missingStockHair;
  }
}

function showMaterialReadiness() {
  const ready = document.createElement('span');
  ready.className = 'vp-material-ready';
  ready.textContent = 'Materials ready';
  $('viewport-status').replaceChildren(ready);
  $('viewport-status').dataset.kind = 'success';
}

function materialChipColor(name, data) {
  const color = data.colors?.[data.baseIdx] || data.colors?.find(c=>!EMISSIVE_RE.test(c.name)) || data.colors?.[0];
  return color ? linToHex(edited[name]?.[color.name] || color.rgba) : '#b8b8c0';
}

function buildPanel() {
  artwork.unmount();
  areaProof?.unmount();
  const list = $('viewport-mat-list');
  list.replaceChildren();
  const visible = new Set();
  for (const object of objects) if (object.root.visible) object.root.traverseVisible(mesh => {
    if (mesh.isMesh) for (const material of Array.isArray(mesh.material) ? mesh.material : [mesh.material]) visible.add(material.name);
  });
  const names = Object.keys(matData).filter(name => !matData[name].preview_game_rel && !matData[name].preview_hidden
    && (!objects.length || visible.has(name))).sort((a,b)=>materialGroup(a).localeCompare(materialGroup(b)) || materialLabel(a).localeCompare(materialLabel(b)));
  if (!names.includes(selectedMaterial) && !(assembly?.active() && visible.has(selectedMaterial))) selectedMaterial = null;
  const groups = new Map();
  for (const name of names) {const group=materialGroup(name);if(!groups.has(group))groups.set(group,[]);groups.get(group).push(name);}
  for (const [label,group] of groups) {
    const name = group.includes(selectedMaterial) ? selectedMaterial : group[0];
    const wrap = document.createElement('div'); wrap.className = 'vp-mat'; wrap.dataset.material = name;
    wrap.dataset.search = `${label} ${group.map(materialLabel).join(' ')} ${group.join(' ')}`;
    wrap.classList.toggle('is-picked', name === selectedMaterial);
    const button = document.createElement('button'); button.type = 'button'; button.className = 'vp-material-select';
    button.setAttribute('aria-pressed', String(name === selectedMaterial)); button.setAttribute('aria-controls','viewport-material-editor');
    button.title = name;
    const chip = document.createElement('span'); chip.className = 'vp-material-chip'; chip.setAttribute('aria-hidden','true');
    chip.style.background = materialChipColor(name,matData[name]);
    const text = document.createElement('span'); text.className = 'vp-material-name'; text.textContent = label;
    const marker = document.createElement('span'); marker.className = 'vp-draft-marker'; marker.textContent = 'Edited'; marker.hidden = !group.some(name=>edited[name]);
    wrap.dataset.group = label;
    button.append(chip,text,marker); button.addEventListener('click',()=>{
      const query=$('viewport-material-search').value.trim().toLowerCase();
      pickMaterial(query ? group.find(name=>(name+' '+materialLabel(name)).toLowerCase().includes(query)) || name : name,false);
    });
    wrap.append(button);
    if (group.length===1) wrap.append(sectionEye(name));
    else {
      const sections=document.createElement('div');sections.className='vp-material-sections';
      for (const part of group) {
        const row=document.createElement('div');row.className='vp-section-row';row.dataset.section=part;
        const choose=document.createElement('button');choose.className='vp-section-select';choose.textContent=materialLabel(part);
        choose.addEventListener('click',()=>pickMaterial(part,false));
        row.append(choose,sectionEye(part));sections.append(row);
      }
      wrap.append(sections);
    }
    wrap.classList.toggle('has-hidden-section',group.some(part=>matData[part].hidden));
    list.append(wrap);
    for (const part of group) {
      const slot = capeLiningSlot(matData[part]);
      if (!slot) continue;
      const lining = document.createElement('div'); lining.className = 'vp-mat';
      lining.dataset.search = `Cape lining ${slot}`;
      const open = document.createElement('button'); open.type = 'button'; open.className = 'vp-material-select';
      open.textContent = 'Cape lining';
      open.addEventListener('click',()=>{
        surfaceIsolation.clear();
        assembly?.clearPickedSurface();
        pickMaterial(part,true,null,slot);
      });
      lining.append(open); list.append(lining);
    }
  }
  $('viewport-mat-count').textContent = names.length ? String(names.length) : '';
  refreshGuidedChooser(names, !names.length && (materialTask || modelLoading) ? 'Loading the costume.' : '');
  buildMaterialInspector(names); filterMaterials();
  updateSidebarVisibility();
  refreshFoot();
  window.AtelierIcons?.createIcons({nodes:[list]});
  assembly?.sync();
}

function sectionEye(name) {
  const info=matData[name],button=document.createElement('button');
  button.type='button';button.className='vp-section-eye';button.dataset.section=name;
  const label=materialLabel(name),hidden=!!info.hidden;
  button.setAttribute('aria-label',`${hidden?'Show':'Hide'} ${label}`);
  button.setAttribute('aria-pressed',String(hidden));
  button.disabled=visibilityBusy.has(name) || !Number.isInteger(info.slot_index) || !!info.mapping_error;
  button.title=info.mapping_error || info.visibility_warning || (!Number.isInteger(info.slot_index) ? 'Section export mapping is unavailable for this model.' : hidden ? 'Show this section in the preview and exported mod' : 'Hide this section in the preview and exported mod');
  if(matsByName[name]?.some(material=>material.userData.heldDuplicate))button.title+=' · Its built-in copy is represented by the held weapon in this preview.';
  const icon=document.createElement('i');icon.dataset.lucide=hidden?'eye-off':'eye';button.append(icon);
  button.addEventListener('click',()=>toggleSection(name));
  return button;
}

async function toggleSection(name) {
  const info=matData[name],gen=generation,project=viewportProject;
  if (!info || visibilityBusy.size || saving || modelLoading) return;
  const hidden=!info.hidden;
  if (hidden && !(await window.AtelierDialog.confirm({title:`Hide ${materialLabel(name)}?`,
    body:'This part will be invisible in-game after you export the mod. You can restore it later with the eye button. Other sections using this material stay visible.',
    confirmLabel:'Hide part'}))) return;
  if (gen!==generation || project!==viewportProject) return;
  const setPreview=value=>{
    for(const [key,data] of Object.entries(matData))if(data.mesh_game_rel===info.mesh_game_rel && data.slot_index===info.slot_index){data.hidden=value;applySectionVisibility(key, data);}
  };
  setPreview(hidden);
  visibilityBusy.add(name);buildPanel();inspection.refresh();
  note(`Saving ${materialLabel(name)} visibility…`,'info');
  try {
    const result=await projectFetch('/api/mesh_visibility',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({game_rel:info.mesh_game_rel,slot_index:info.slot_index,slot_name:info.slot_name,hidden})},project).then(r=>r.json());
    if (!result.ok) throw Error(result.error || 'Could not save section visibility');
    if (gen!==generation || project!==viewportProject) return;
    await window.loadSidebar?.();
    note(`${materialLabel(name)} ${hidden?'hidden':'shown'} · saved for export`,'success');
  } catch(error) { if(gen===generation){setPreview(!hidden);note(error.message,'warning');} }
  finally {visibilityBusy.delete(name);if(gen===generation){buildPanel();inspection.refresh();}}
}

function materialLabel(name) {
  const info = matData[name];
  if (info?.hair_part === 'outline') return 'Hair outline';
  if (info?.hair_part === 'strands' || info?.hair_strands) return 'Hair strands';
  if (info?.hair_swap) return info.hair_part === 'cut' ? 'Hair · donor cut' : 'Hair · donor';
  if (capeLiningSlot(matData[name])) return 'Cape exterior';
  name=matData[name]?.slot_name || matsByName[name]?.[0]?.userData?.slotName || name;
  const words = String(name).replace(/^(?:MI|M|Mat)[_-]/i,'').split(/[_-]+/).filter(word=>word && !/^\d{4,}$/.test(word));
  return (words.join(' ').replace(/([a-z])([A-Z])/g,'$1 $2') || 'Material').replace(/\b\w/g,letter=>letter.toUpperCase());
}

function materialGroup(name) {
  const label = materialLabel(name);
  const mesh = matData[name]?.mesh_game_rel;
  const object = mesh && objects[meshMeta.findIndex(meta=>meta.game_rel===mesh)];
  if (object?.attachment?.socket === 'head') return 'Face';
  if (object?.kind === 'weapon') return 'Weapon · '+label;
  if (/^Equip\b/i.test(label)) return 'Equipment';
  if (/^Hair\b/i.test(label)) return 'Hair';
  if (/^(Head|Face|Eyes?|Tooth|Teeth|Mouth)\b/i.test(label)) return 'Face';
  if (/^Weapons?\b/i.test(label)) return 'Weapons';
  return label;
}

function filterMaterials() {
  const search = $('viewport-material-search').value.trim().toLowerCase();
  for (const row of $('viewport-mat-list').querySelectorAll('.vp-mat')) row.hidden = !row.dataset.search.toLowerCase().includes(search);
  let empty = $('viewport-material-no-results');
  if (!empty) { empty = document.createElement('p'); empty.id = 'viewport-material-no-results'; empty.textContent = 'No matching materials'; $('viewport-mat-list').append(empty); }
  empty.hidden = !search || [...$('viewport-mat-list').querySelectorAll('.vp-mat')].some(row=>!row.hidden);
}

function refreshGuidedChooser(names, pending = '') {
  if (!guidedInspector()) return;
  const picker = $('viewport-recolour-part');
  const available = names.filter(name => editableLink(matData[name]) && !matData[name].hidden
    && (recolour.eligible(matData[name]) || nativeRegions.owns(matData[name])));
  const guide = $('viewport-recolour-guide');
  const existing = [...picker.options].slice(1).map(option => option.value);
  const labels = available.map(materialLabel);
  if (!picker.options.length || JSON.stringify(existing) !== JSON.stringify(available)
    || JSON.stringify([...picker.options].slice(1).map(option=>option.textContent)) !== JSON.stringify(labels)) {
    picker.replaceChildren(new Option('Choose a part…',''), ...available.map((name, index) => new Option(labels[index],name)));
    picker.options[0].disabled = true;
  }
  picker.value = available.includes(selectedMaterial) ? selectedMaterial : '';
  picker.disabled = !available.length;
  guide.textContent = pending || (!available.length
    ? 'No editable colour textures found. Other controls are under Advanced.'
    : selectedMaterial && !available.includes(selectedMaterial)
      ? 'This part has no editable colour texture. Check its shader controls under Advanced.'
      : selectedMaterial ? '' : 'Click a part on the model, or choose one here.');
  guide.hidden = !guide.textContent;
}

function buildMaterialInspector(names = Object.keys(matData)) {
  const editor = $('viewport-material-editor'), info = matData[selectedMaterial];
  const guided = guidedInspector();
  const contextual = guided || assembly?.active();
  let advancedHost = guided ? $('viewport-guided-shaders') : editor;
  const advancedOpen = advancedHost.querySelector('.vp-advanced')?.open && editor.dataset.material === selectedMaterial;
  const detailsOpen = advancedHost.querySelector('.vp-target-details')?.open && editor.dataset.material === selectedMaterial;
  const hadMaterial = !!editor.dataset.material;
  const oldHelp = editor.dataset.material === selectedMaterial ? editor.querySelector('.vp-colour-help-button') : null;
  const helpWasOpen = oldHelp?.getAttribute('aria-expanded') === 'true';
  const helpHadFocus = oldHelp && document.activeElement === oldHelp;
  const setLead = lead => {
    editor.dataset.colourRegionsLead = String(lead);
    if (lead) {
      const browser = $('assembly-material-browse');
      if (editor.nextElementSibling !== browser) browser.before(editor);
    } else {
      const anchor = $('assembly-material-context') || $('viewport-material-empty');
      if (anchor.nextElementSibling !== editor) anchor.after(editor);
    }
  };
  const oldBall = $('viewport-mat-section').querySelector('.material-ball-panel');
  const activeBallControl = oldBall?.firstElementChild === document.activeElement ? document.activeElement : null;
  editor.replaceChildren(); editor.hidden = !info; $('viewport-material-empty').hidden = guided || !!info;
  if (guided) { advancedHost.replaceChildren(); advancedHost.hidden = !info; }
  editor.dataset.material = selectedMaterial || '';
  if (!info) { shaderOracle.clear(); window.AtelierMaterialBallUI?.unmount(oldBall); setLead(false); recolour.discard(null, !hadMaterial); nativeRegions.clear(!hadMaterial); return; }
  const name = selectedMaterial;
  const heading = document.createElement('div'); heading.className = 'vp-editor-title';
  const title = document.createElement('h3');
  if (assembly?.active()) {
    title.textContent = materialLabel(name);
    heading.append(title);
  } else {
    heading.classList.add('vp-selection-summary');
    const identity = document.createElement('div'); identity.className = 'vp-selection-identity';
    const label = document.createElement('span'); label.className = 'vp-selection-label'; label.textContent = 'Selected part';
    title.textContent = materialLabel(name);
    identity.append(label, title);
    if (guided && info.game_rel) {
      const details = document.createElement('details');
      details.className = 'vp-target-details';
      details.open = !!detailsOpen;
      const summary = document.createElement('summary');
      summary.textContent = 'Material details';
      const content = document.createElement('div');
      content.className = 'vp-target-content';
      // Native disclosure owns visibility and focus. Only a deliberate open
      // gets the reveal; restoring a still-open material after a refresh does not.
      summary.addEventListener('click', () => {
        details.toggleAttribute('data-revealing', !details.open && !document.hidden &&
          window.AtelierMotionPolicy?.mode() === 'full');
      });
      const settleReveal = event => {
        if (event.animationName === 'vp-material-details-reveal') details.removeAttribute('data-revealing');
      };
      content.addEventListener('animationend', settleReveal);
      content.addEventListener('animationcancel', settleReveal);
      const path = document.createElement('code');
      path.textContent = info.game_rel;
      content.append(path);
      if (info.slot_name || Number.isInteger(info.slot_index)) {
        const slot = document.createElement('p');
        slot.textContent = ['Slot', Number.isInteger(info.slot_index) ? info.slot_index : '', info.slot_name].filter(value => value !== '' && value != null).join(' ');
        content.append(slot);
      }
      details.append(summary, content);
      advancedHost.append(details);
    }
    const state = document.createElement('span'); state.className = 'vp-selection-state vp-draft-state';
    state.textContent = 'Unsaved changes'; state.hidden = !edited[name];
    heading.append(identity, state);
  }
  const dismiss = document.createElement('button'); dismiss.type = 'button'; dismiss.className = 'vp-editor-dismiss';
  dismiss.setAttribute('aria-label','Deselect material'); dismiss.title = 'Deselect material'; dismiss.innerHTML = '<i data-lucide="x" size="17"></i>';
  dismiss.addEventListener('click',()=>{
    if (!canSelectMaterial(null)) return;
    selection.clear();
    selectedMaterial=null;
    buildPanel();
    $('viewport-mat-section').scrollTop=0;
    $('viewport-canvas').focus();
  });
  heading.append(dismiss); editor.append(heading);
  const oracle = shaderOracle.attach(editor, name, info);
  const stamp = generation, project = viewportProject, gameRel = info.game_rel;
  const textureDriven = Object.values(info.textures || {}).some(Boolean) || !!info.texture_sources?.length;
  const modelPreview = textureDriven && assembly?.active() && assembly.materialPreviewSection(name, info);
  if (textureDriven && assembly?.active()) {
    const hint = document.createElement('p');
    hint.className = 'vp-inspector-hint';
    const canIsolate = modelPreview && surfaceIsolation.canSet(modelPreview);
    const limit = canIsolate && ringPreviewNote(info, modelPreview.material, edited[name]);
    if (limit || !canIsolate) {
      hint.textContent = limit || 'Select a verified model surface to isolate this material.';
      editor.append(hint);
    }
    if (canIsolate) {
      const isolate = document.createElement('button');
      isolate.type = 'button'; isolate.className = 'btn btn-small vp-isolate-material';
      isolate.textContent = 'Isolate material preview';
      isolate.addEventListener('click', () => {
        if (generation !== stamp || selectedMaterial !== name || viewportProject !== project ||
            project !== window.atelierProject?.() || matData[name] !== info ||
            assembly.materialPreviewSection(name, info)?.id !== modelPreview.id) return;
        assembly.isolateMaterialPreview(name, info);
      });
      editor.append(isolate);
    }
  }
  const ball = !textureDriven && editableLink(info) && window.AtelierMaterialBallUI?.panel(oldBall, {gameRel, project,
    current:() => stamp === generation && selectedMaterial === name && matData[name]?.game_rel === gameRel &&
      $('viewport-overlay').classList.contains('active')});
  if (!ball) window.AtelierMaterialBallUI?.unmount(oldBall);

  if (donorPaths(matData, [info]).length) {
    const hint = document.createElement('p');
    hint.className = 'vp-inspector-hint vp-hair-source';
    const scope = hairColourScope(info, Object.values(matData));
    const reach = scope === 'material' ? 'Several hair layers use this material. Their colours change together. '
      : scope === 'texture' ? 'Other hair layers use the same image. For a separate tint, use a material colour if available. ' : '';
    hint.textContent = reach + 'Edits also affect the donor costume and other swaps that use these files. ';
    const path = document.createElement('code');
    path.textContent = gameRel;
    hint.append(path);
    editor.append(hint);
  }
  if (canSwapHair(info)) {
    const swap = document.createElement('button');
    swap.type = 'button'; swap.className = 'btn vp-swap-hair';
    swap.innerHTML = '<i data-lucide="refresh-cw" size="16"></i>Swap hair';
    swap.title = 'Preview scalp hair from another costume on this body';
    swap.addEventListener('click', () => editAssemblyMesh(info.mesh_game_rel, true));
    editor.append(swap);
  }
  if (info.surface?.preview_omitted) {
    const hint=document.createElement('p');hint.className='vp-inspector-hint';
    hint.textContent=info.surface.preview_omitted==='Animated game effect'
      ? 'This animated effect is omitted from the preview. Its material edits still apply in-game.'
      : 'This effect is disabled by its material settings.';
    editor.append(hint);
  }
  const siblings=names.filter(other=>materialGroup(other)===materialGroup(name));
  if (siblings.length>1) {
    const field=document.createElement('label');field.className='vp-part-picker';field.textContent='Material part';
    const select=document.createElement('select');select.setAttribute('aria-label','Material part');
    select.replaceChildren(...siblings.map(other=>new Option(materialLabel(other),other)));select.value=name;
    select.addEventListener('change',()=>pickMaterial(select.value,false));field.append(select);(guided ? advancedHost : editor).append(field);
  }
  if (guided && !editableLink(info)) {
    const warning = document.createElement('p');
    warning.className = 'vp-inspector-hint';
    warning.textContent = 'Unverified material link. Use Assembly to inspect this match before editing it.';
    editor.append(warning);
    advancedHost.hidden = true;
    setLead(false);
    recolour.discard(); nativeRegions.clear();
    window.AtelierIcons?.createIcons({nodes:[editor]});
    return;
  }
  const colors = info.colors || [];
  const recolourFooter = contextual ? $('viewport-recolour-footer') : null;
  // An unverified Assembly match can explicitly edit the named material,
  // but must not be presented as a verified texture link.
  const textureTarget = editableLink(info) ? info : null;
  const idRegions = nativeRegions.section(name, textureTarget, (colour, label) => colorField(name, colour, label, true));
  nativeRegions.sourceLoaded(name, textureTarget);
  const recolourSection = recolour.section(name, textureTarget, recolourFooter);
  if (guided && recolourSection && !idRegions) {
    const path = recolourSection.querySelector('.vp-recolour-path');
    if (path) heading.querySelector('.vp-selection-identity').replaceChildren(path);
  }
  setLead(!!assembly?.active() && !!(idRegions || recolourSection));
  let fields = editor;
  if (idRegions && oracle) {
    // Keep the live controls mounted. A result opens the matching field, so
    // the sampled colour can still update as the user adjusts a dye.
    fields = document.createElement('details');
    fields.className = 'vp-colour-controls';
    const summary = document.createElement('summary');
    summary.textContent = 'All colour controls';
    fields.append(summary);
    const sync = () => {
      fields.open = !oracle.open;
      summary.hidden = !oracle.open;
    };
    oracle.ontoggle = sync;
    sync();
    editor.append(fields);
    if (!guided) advancedHost = fields;
  }
  if (idRegions) fields.append(idRegions.node);
  else if (recolourSection) editor.append(recolourSection);
  if (helpWasOpen || helpHadFocus) {
    const help = editor.querySelector('.vp-colour-help-button');
    if (helpWasOpen) help?.click();
    if (helpHadFocus) help?.focus({preventScroll:true});
  }
  if (areaProof && textureTarget?.texture_roles?.basecolor && verifiedBinding(textureTarget) && baselineMaps.get(name))
    editor.append(areaProof.section(name, !idRegions ? recolourSection : idRegions.node, recolourFooter));
  if (!areaProof && recolour.eligible(textureTarget) && verifiedBinding(textureTarget)
      && !textureTarget.preview_game_rel && !textureTarget.preview_hidden && !textureTarget.hidden
      && !textureTarget.shared_slots?.length
      && boundTextures(textureTarget).some(t => !t.custom && t.game_rel === textureTarget.texture_roles.basecolor)) {
    editor.append(artwork.section(name, textureTarget.texture_roles.basecolor, idRegions?.node || recolourSection, recolourFooter));
  }
  const primary = info.baseIdx >= 0 ? info.baseIdx : info.dye_off ? -1 : colors.findIndex(color=>/^Region\s+\d+\s*-\s*ColorA$/i.test(color.name));
  const common = new Set([primary,info.emiIdx].filter(index=>index >= 0 && !idRegions?.indices.has(index)));
  const extra = colors.filter((_, index) => !common.has(index) && !idRegions?.indices.has(index));
  if (!common.size && !idRegions && (!contextual || extra.length)) {
    const hint = document.createElement('p'); hint.className = 'vp-inspector-hint';
    hint.textContent = contextual ? 'This material uses shader-specific colours. Open Shader colours below to edit them.'
      : 'This material uses shader-specific colours. Open Advanced parameters to edit them.';
    advancedHost.append(hint);
  }
  let colourHost = advancedHost;
  if (contextual && common.size) {
    colourHost = document.createElement('section'); colourHost.className = 'vp-material-colours';
    const label = document.createElement('h4'); label.textContent = 'Material colours';
    colourHost.append(label); advancedHost.append(colourHost);
  }
  for (const index of common) {
    const label = index === info.emiIdx ? 'Glow colour' : index === info.baseIdx ? 'Material tint' : colors[index].name.replace(/\s*-\s*ColorA$/i,' colour');
    colourHost.append(colorField(name,colors[index],label,true));
  }
  const advanced = document.createElement('details'); advanced.className = guided ? 'vp-advanced inspector-section' : 'vp-advanced'; advanced.open = !!advancedOpen;
  const summary = document.createElement('summary');
  const advancedLabel = contextual ? (extra.length ? `Shader colours · ${extra.length}` : 'Material file details') : 'Advanced parameters';
  summary.innerHTML = `${advancedLabel} <i data-lucide="chevron-right" size="18" aria-hidden="true"></i>`; advanced.append(summary);
  if (!contextual || extra.length) {
    const hint = document.createElement('p');
    hint.textContent = 'Exact shader parameters. Some colours are saved for the game and may not have a faithful live preview.';
    advanced.append(hint);
  }
  for (const [index,color] of colors.entries()) if (!common.has(index) && !idRegions?.indices.has(index)) advanced.append(colorField(name,color,color.name,false));
  const source = document.createElement('p'); source.className = 'vp-source-name';
  source.textContent = contextual && info.game_rel ? info.game_rel : name; source.title = info.game_rel;
  advanced.append(source);
  const full = document.createElement('button'); full.type = 'button'; full.className = 'vp-material-edit'; full.textContent = 'Open full material editor';
  full.addEventListener('click',()=>pickMaterial(name,true));
  const canOpenFull = info.game_rel && !info.preview_game_rel &&
    (!assembly?.active() || verifiedBinding(info) || assembly.canEditCandidate(info));
  if (!contextual || canOpenFull) (contextual ? advancedHost : advanced).append(full);
  if (info.dyeable) {
    const download = document.createElement('button'); download.type = 'button'; download.className = 'vp-mat-dl';
    download.textContent = info.dye_off ? 'Download undyed texture' : 'Download dyed texture';
    download.addEventListener('click',()=>dyeDownloadMesh(name));
    (contextual ? advancedHost : advanced).append(download);
  }
  advancedHost.append(advanced);
  if (ball) {
    advancedHost.append(ball);
    if (ball === oldBall) activeBallControl?.focus({preventScroll:true});
  }
  const reset = document.createElement('button'); reset.type = 'button'; reset.className = 'vp-revert-material'; reset.textContent = 'Revert material';
  reset.disabled = saving || !edited[name]; reset.addEventListener('click',()=>revertMaterial(name)); advancedHost.append(reset);
  window.AtelierIcons?.createIcons({nodes:[editor, ...(guided ? [advancedHost] : []), ...(recolourFooter ? [recolourFooter] : [])]});
}

function colorField(name, color, label, quick) {
  const row = document.createElement('div'); row.className = 'vp-color-field'; row.dataset.material = name; row.dataset.parameter = color.name;
  const caption = document.createElement('label'); caption.className = 'vp-color-label'; caption.textContent = label; caption.title = color.name;
  const controls = document.createElement('div'); controls.className = 'vp-color-controls';
  const picker = document.createElement('input'); picker.type = 'color'; picker.value = linToHex(edited[name]?.[color.name] || color.rgba);
  picker.setAttribute('aria-label',`${name}: ${color.name}`);
  const hex = document.createElement('input'); hex.type = 'text'; hex.className = 'vp-hex'; hex.value = picker.value.toUpperCase(); hex.maxLength = 7;
  hex.setAttribute('aria-label',`Hex colour for ${color.name}`); hex.pattern = '#[0-9a-fA-F]{6}'; hex.spellcheck = false;
  picker.id = `vp-color-${[...$('viewport-material-editor').querySelectorAll('input[type=color]')].length}-${Math.random().toString(36).slice(2,8)}`;
  caption.htmlFor = picker.id;
  picker.addEventListener('input',()=>{hex.value=picker.value.toUpperCase();onColorInput(name,color.name,picker.value);});
  hex.addEventListener('change',()=>{
    const value = hex.value.startsWith('#') ? hex.value : '#'+hex.value;
    if (/^#[0-9a-f]{6}$/i.test(value)) { hex.setCustomValidity('');picker.value=value;onColorInput(name,color.name,value,{immediate:true});hex.value=value.toUpperCase(); }
    else {hex.setCustomValidity('Enter a six-digit hex colour, such as #70459B.');hex.reportValidity();}
  });
  hex.addEventListener('input',()=>hex.setCustomValidity(''));
  controls.append(picker,hex); row.append(caption,controls);
  if (quick) {
    row.classList.add('vp-quick-colour');
    const ref = document.createElement('div'); ref.className = 'vp-color-reference';
    const text = document.createElement('span'); text.textContent = 'Saved';
    const swatch = document.createElement('button'); swatch.className = 'vp-saved-swatch'; swatch.type = 'button';
    swatch.title = `Restore saved ${color.name}`; swatch.setAttribute('aria-label', swatch.title);
    const code = document.createElement('code'); code.className = 'vp-saved-hex'; code.textContent = linToHex(color.rgba);
    swatch.style.setProperty('--vp-saved-color',code.textContent);
    swatch.addEventListener('click',()=>{
      if (saving) return;
      for(const peer of materialPeers(name)) {
        if (edited[peer]) {delete edited[peer][color.name];if(!Object.keys(edited[peer]).length) delete edited[peer];}
        retint(peer);if(matData[peer].dyeable || matData[peer].eye_preview)dyeRebakeMesh(peer,{immediate:true});
      }
      picker.value=linToHex(color.rgba);hex.value=picker.value.toUpperCase();refreshFoot();
    });
    ref.append(text,swatch,code); row.append(ref);
  }
  return row;
}

function revertMaterial(name) {
  if (saving || !edited[name]) return;
  for(const peer of materialPeers(name)) {
    clearTimeout(_dyeMeshTimer[peer]); _dyeMeshRevision[peer] = (_dyeMeshRevision[peer] || 0) + 1;
    delete edited[peer]; retint(peer);
    if (matData[peer].dyeable || matData[peer].eye_preview) dyeRebakeMesh(peer,{immediate:true});
  }
  buildPanel(); note('Material restored to saved colours','success');
}

function materialPeers(name) {
  const path=matData[name]?.game_rel;
  return path ? Object.keys(matData).filter(key=>matData[key].game_rel===path) : [name];
}

function onColorInput(matName, paramName, hex, options) {
  const [r, g, b] = hexToLin(hex);
  const d = matData[matName];
  const orig = (d.colors.find(c => c.name === paramName) || {}).rgba || [r, g, b, 1];
  for(const peer of materialPeers(matName)) {
    (edited[peer] ||= {})[paramName] = [r,g,b,orig[3] ?? 1];retint(peer);
    if(matData[peer].eye_preview || matData[peer].dyeable && /^Region\s+\d+\s*-/.test(paramName))dyeRebakeMesh(peer,options);
  }
  // retint re-derives the mesh from the params, routing each to its real channel: EmissiveColor →
  // the emissive glow (through the emissive mask), a base/albedo tint → material.color. Editing the
  // emissive swatch recolours the glow; other params are saved but don't have a faithful preview.
  retint(matName);
  // Dyeing materials: the colour lives in the ColorID composite, not a flat tint. A "Region N" edit
  // must re-BAKE the albedo (server-side) and swap it onto the mesh — that's the faithful preview.
  refreshFoot();
}

// Live dye: re-bake this material's ColorID composite with the panel's current Region colours and
// swap it onto the mesh. Reuses /api/dye_preview (the same compositor the material editor uses).
const _dyeMeshTimer = {};
const _dyeMeshRevision = {};
function _dyeOverridesFor(matName) {
  const ov = {};
  for (const [pname, rgba] of Object.entries(edited[matName] || {})) {
    const m = /^Region\s+(\d+)\s*-\s*(.+)$/.exec(pname);
    if (m) (ov[m[1]] = ov[m[1]] || {})[m[2].trim()] = rgba;
  }
  return ov;
}
function dyeRebakeMesh(matName, {immediate=false}={}) {
  const d = matData[matName];
  if (!d || (!d.dyeable && !d.eye_preview) || !d.game_rel) return;
  clearTimeout(_dyeMeshTimer[matName]);
  const gen = generation, matGen = materialGeneration, load = materialLoad;
  const revision = (_dyeMeshRevision[matName] || 0) + 1;
  _dyeMeshRevision[matName] = revision;
  const bake = async () => {
    let blobUrl;
    try {
      const r = await materialFetch(d.eye_preview ? '/api/eye_preview' : '/api/dye_preview', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ game_rel: d.game_rel, size: d.eye_preview ? eyePreviewSize : 1024,
          ...(!d.eye_preview && d.dye_off ? {dye_off:true} : {}), overrides: d.eye_preview ? edited[matName] || {} : _dyeOverridesFor(matName) }),
      }, load);
      if (!r.ok) return;
      blobUrl = URL.createObjectURL(await r.blob());
      const tex = await texLoader.loadAsync(blobUrl);
      if (gen !== generation || matGen !== materialGeneration || revision !== _dyeMeshRevision[matName]) {
        tex.dispose(); return;
      }
      preparePreviewTexture(tex, d.eye_atlas ? 'eyeAtlasMap' : 'map', renderer);
      for (const mm of (matsByName[matName] || [])) {
        mm.map = tex; mm.color.setHex(0xffffff); mm.needsUpdate = true;
      }
      inspection.retireTexture(liveDyeTextures.get(matName));
      liveDyeTextures.set(matName, tex);
      invalidateFrame();
    } catch (e) { /* keep the last good bake */ }
    finally { if (blobUrl) URL.revokeObjectURL(blobUrl); }
  };
  if (immediate) bake();
  else _dyeMeshTimer[matName] = setTimeout(bake, 160);
}

async function dyeDownloadMesh(matName) {
  const d = matData[matName];
  if (!d || !d.dyeable || !d.game_rel) return;
  const dyeOff = !!d.dye_off;
  try {
    const r = await projectFetch('/api/dye_download', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ game_rel: d.game_rel, size: 2048, dye_off:dyeOff, overrides: _dyeOverridesFor(matName) }),
    });
    if (!r.ok) return;
    const u = URL.createObjectURL(await r.blob());
    const a = document.createElement('a');
    a.href = u; a.download = materialLabel(matName).replace(/[^a-z0-9_-]/gi,'_') + (dyeOff ? '_undyed.png' : '_dyed.png');
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(u), 8000);
  } catch (e) { /* ignore */ }
}

function pendingColourCount() {
  // Shared geometry slots mirror one write per material and parameter (materialPeers).
  const byAsset = new Map();
  for (const [name, params] of Object.entries(edited)) {
    const id = matData[name]?.game_rel || name;
    if (!byAsset.has(id)) byAsset.set(id, new Set());
    for (const parameter of Object.keys(params)) byAsset.get(id).add(parameter);
  }
  return [...byAsset.values()].reduce((total, parameters) => total + parameters.size, 0);
}

function readProjectAssets() {
  const editors = window.AtelierAssetEditors;
  return editors?.projectAssetsReady?.(viewportProject) ? editors.projectAssets() : null;
}
function savedProjectAsset(type, path, assets = readProjectAssets()) {
  const key = assetKey(path);
  return key && assets?.find(item => item.file_type === type && assetKey(item.game_rel) === key);
}
const editLabels = {
  saving:'Saving…', failed:'Not saved', preview:'Preview only', paused:'Preview paused', draft:'Unsaved',
  saved:'Applied to project', custom:'Material image', unverified:'Unverified',
  unchanged:'No edits', unchecked:'Not checked',
};
function refreshSignalRail(confirmedTexture = '') {
  const rail = $('viewport-signal');
  const info = matData[selectedMaterial];
  const box = $('viewport-box');
  const editingView = $('viewport-original').getAttribute('aria-pressed') !== 'true';
  rail.hidden = !selectedMaterial || !box.classList.contains('is-assembly') ||
    $('viewport-stage').classList.contains('vp-showcase') || !editingView;
  if (rail.hidden) return;
  const verified = verifiedBinding(info) && !info.preview_game_rel;
  const assets = readProjectAssets();
  const diffuse = info?.texture_roles?.basecolor || '';
  const sources = boundTextures(info);
  const selected = assembly?.selectedTexture();
  const matches = selected
    ? sources.filter(source => source.slot === selected.slot && source.game_rel === selected.game_rel)
    : sources.filter(source => source.preview_role === 'basecolor' && source.game_rel === diffuse);
  const source = matches.length === 1 ? matches[0] : null;
  const texture = source?.game_rel || '';
  const hasDraft = !!Object.keys(edited[selectedMaterial] || {}).length;
  const textureState = diffuse && (!selected || texture === diffuse) ? recolour.signalStatus(selectedMaterial, diffuse) : '';
  const slots = {
    texture: source?.custom ? 'custom' : textureState === 'saved' && !texture ? 'unverified' : textureState,
    material: hasDraft ? 'preview' : '',
    mesh: '',
  };
  const paths = {texture, mesh:info?.mesh_game_rel, material:verified ? info.game_rel : ''};
  rail.setAttribute('aria-label', `Edit state for ${materialLabel(selectedMaterial)}`);
  let visibleStates = 0;
  for (const row of rail.children) {
    const type = row.dataset.assetType, path = paths[type];
    const saved = savedProjectAsset(type, path, assets);
    const state = slots[type] || (!path ? 'unverified' :
      saved ? 'saved' : (assets ? 'unchanged' : 'unchecked'));
    const useful = !['unchanged', 'unverified', 'unchecked'].includes(state);
    const label = editLabels[state];
    const changed = row.dataset.editState !== state;
    if (changed) row.dataset.editState = state;
    row.hidden = !useful;
    if (useful) visibleStates++;
    const field = row.querySelector('span');
    if (field.textContent !== label) field.textContent = label;
    const title = path ? `${path} · ${label}` : label;
    if (row.title !== title) row.title = title;
    // A saved recipe also appears on reopen, undo and selection changes. Only
    // a completed write to this exact texture can earn the confirmation cue.
    if (type === 'texture') {
      const confirmed = state === 'saved' && verified && path && path === confirmedTexture;
      if (confirmed || (changed && (state === 'preview' || state === 'custom'))) {
        window.AtelierAIMotion?.pulseClass?.(row, 'is-signal-glint', 520);
      } else if (changed) row.classList.remove('is-signal-glint');
    }
  }
  rail.hidden = visibleStates === 0;
}
function refreshViewportEditStatus(count = pendingColourCount()) {
  const hint = $('viewport-unsaved');
  const textureState = selectedMaterial && recolour.draftStatus();
  const texturePreview = textureState === 'preview';
  hint.classList.toggle('is-dirty', count > 0 || !!textureState);
  const message = count ? `${count} unsaved change${count === 1 ? '' : 's'}`
    : texturePreview && !guidedInspector() ? 'Texture preview' : editLabels[textureState] || 'All changes saved';
  hint.title = texturePreview && !count
    ? 'Texture recolour is preview-only — click Apply recolour (or press Ctrl+S) to apply it to the project.'
    : '';
  if (hint.textContent !== message) hint.textContent = message;
  const error = $('viewport-recolour-error');
  const cause = selectedMaterial && guidedInspector() ? recolour.failure() : '';
  if (error.textContent !== cause) error.textContent = cause;
  refreshSignalRail();
}

function refreshFoot() {
  shaderOracle.refresh();
  const n = pendingColourCount();
  const save = $('viewport-mat-save');
  save.disabled = saving || n === 0 || !!inspection?.capturing();
  save.textContent = saving ? 'Saving…' : 'Save changes';
  save.toggleAttribute('data-saving', saving);
  taskRail.sync();
  const reset = $('viewport-mat-reset');
  reset.textContent = 'Revert all unsaved changes'; reset.title = 'Restore saved colours, preserving existing project edits';
  reset.disabled = saving || n === 0;
  document.querySelectorAll('#viewport-material-editor .vp-color-field').forEach(row => {
    const changed = !!edited[row.dataset.material]?.[row.dataset.parameter];
    row.classList.toggle('is-modified', changed);
    const ref = row.querySelector('.vp-color-reference');
    if (ref) {
      ref.hidden = !changed;
      ref.querySelector('.vp-saved-swatch').disabled = saving || !changed;
    }
    const color = matData[row.dataset.material]?.colors.find(color=>color.name === row.dataset.parameter);
    if (!color) return;
    const value = linToHex(edited[row.dataset.material]?.[color.name] || color.rgba);
    row.querySelector('input[type=color]').value = value;
    const hex = row.querySelector('.vp-hex'); if (document.activeElement !== hex) hex.value = value.toUpperCase();
  });
  for (const row of $('viewport-mat-list').querySelectorAll('.vp-mat')) {
    const marker = row.querySelector('.vp-draft-marker'); if (marker) marker.hidden = !Object.keys(edited).some(name=>materialGroup(name)===row.dataset.group);
  }
  const revert = $('viewport-mat-section').querySelector('.vp-revert-material'); if (revert) revert.disabled = saving || !edited[selectedMaterial];
  const selectionState = $('viewport-material-editor').querySelector('.vp-selection-state');
  if (selectionState) selectionState.hidden = !edited[selectedMaterial];
  refreshViewportEditStatus(n);
  inspection?.refreshProof();
  if (!n) $('viewport-save-message').textContent = '';
  assembly?.sync();
}

async function saveEdits() {
  if (saving || inspection?.capturing()) return;
  const names = Object.keys(edited).filter(n => Object.keys(edited[n]).length);
  if (!names.length) return;
  const draft = edited, gen = generation, project = viewportProject;
  const submitted = JSON.parse(JSON.stringify(edited));
  const targets = Object.fromEntries(names.map(name => [name, matData[name]]));
  if (Object.values(targets).some(target => !target?.game_rel)) {
    note('Could not verify the material to save. Your unsaved edits are retained.', 'warning');
    return;
  }
  const labels = Object.fromEntries(names.map(name => [name, materialLabel(name)]));
  const attemptedPaths = new Set();
  const saveMessage = $('viewport-save-message');
  saveMessage.textContent = '';
  saving = true; refreshFoot();
  let stopBadge;
  const stillCurrent = () => gen === generation && edited === draft && project === viewportProject;
  const source = $('viewport-overlay'), materialStamp = materialGeneration, selection = selectedMaterial;
  const savedMaterial = names.length === 1 ? names[0] : null;
  const trayPath = savedMaterial ? targets[savedMaterial]?.game_rel : null;
  const receiptCurrent = () => stillCurrent() && materialStamp === materialGeneration && selection === selectedMaterial &&
    source.classList.contains('active') && source.classList.contains('mounted');
  const donors = donorPaths(matData, Object.values(targets));
  if (donors.length) {
    let approved = false;
    try {
      approved = await confirmHairEdit(donors, $('viewport-materials'));
    } catch (_) { /* A closed or unavailable review cannot authorise this write. */ }
    if (!approved || !stillCurrent() || project !== window.atelierProject?.() ||
        !source.classList.contains('active') || materialStamp !== materialGeneration || names.some(name => targets[name] !== matData[name]) ||
        JSON.stringify(edited) !== JSON.stringify(submitted)) {
      saving = false;
      refreshFoot();
      if (approved && stillCurrent()) note('The material changed. Review your edits and save again.', 'warning');
      return;
    }
  }
  let receipt;
  try {
    if (receiptCurrent()) receipt = window.AtelierMaterialSaveFeedback?.beginTrayReceipt(project, trayPath, receiptCurrent, $('viewport-mat-save'));
    stopBadge = window.AtelierMaterialSaveFeedback?.saving($('viewport-mat-save'), stillCurrent, 'material');
  } catch (_) { /* Optional presentation never blocks saving. */ }
  let ok = 0;
  const failed = [], uncertain = [];
  let reason = '';
  try {
    for (const name of names) {
      const d = targets[name];
      if (attemptedPaths.has(d.game_rel)) continue;
      attemptedPaths.add(d.game_rel);
      try {
        const r = await projectFetch('/api/material_save', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ game_rel: d.game_rel, colors: submitted[name], scalars: {}, edit_revision: d.edit_revision }),
        }, project).then(r => r.json());
        if (!r || !r.ok) throw new Error(r?.error || 'Save failed');
        if (r.partial || r.inten_saved === false) {
          const warning = r.warning || 'Check the saved colours and intensity before editing again.';
          uncertain.push(`${labels[name]} · ${warning}`);
          continue;
        }
        window.AtelierRoster?.rememberEditor(d.game_rel,'studio',project);
        ok++;
        for(const key of names.filter(key=>targets[key].game_rel===d.game_rel)) {
          const target=targets[key];
          target.edit_revision=r.edit_revision;
          target.colors=r.colors || target.colors.map(col=>({...col,rgba:submitted[key][col.name]?.slice() || col.rgba}));
          if (gen === generation && edited === draft) {
            for (const [param, rgba] of Object.entries(submitted[key])) {
              // A newer edit made during the request is still unsaved.
              if (JSON.stringify(edited[key]?.[param]) === JSON.stringify(rgba)) delete edited[key][param];
            }
            if (!Object.keys(edited[key] || {}).length) delete edited[key];
          }
        }
      } catch (e) { failed.push(name); reason ||= e?.message || ''; console.warn('viewport: material_save failed', name, e); }
    }
  } finally {
    try { stopBadge?.(); } catch (_) {}
  }
  // A partial save can change disk state. Refresh saved previews and keep the draft for review.
  const wrote = ok || uncertain.length;
  if (wrote) window.AtelierMaterialBall?.invalidate(project);
  const cleanReceipt = project === (window.atelierProject?.() || '') && ok === 1 &&
    !failed.length && !uncertain.length && receipt && receiptCurrent() && !Object.values(edited).some(params => Object.keys(params).length);
  let trayUpdated = false;
  if (wrote && project === (window.atelierProject?.() || '')) {
    try { trayUpdated = await window.loadSidebar?.(cleanReceipt ? {quietTrayPath:trayPath} : undefined); }
    catch (error) { console.warn('Saved material; project list could not refresh', error); }
  }
  const ownsView = stillCurrent();
  const newerEdits = ownsView && Object.values(edited).some(params => Object.keys(params).length);
  const failedLabels = failed.map(name => labels[name]);
  const failedTarget = failedLabels[0] && ` ${failedLabels[0]}${failedLabels.length > 1 ? ` and ${failedLabels.length - 1} more` : ''} did not save.`;
  const failureSummary = ok ? `Saved ${ok} of ${ok + failed.length + uncertain.length} materials.` : 'Could not save changes.';
  const failureReason = reason && reason !== 'Save failed' ? ` ${reason.replace(/\.?$/, '.')}` : '';
  const message = uncertain.length
    ? `Save needs review. ${uncertain.join(' ')}${failedTarget || ''}${failureReason} Your draft is retained.`
    : failed.length
    ? `${failureSummary}${failedTarget || ''}${failureReason} Unsaved recolours are retained. Select Save changes to retry.`
    : newerEdits ? 'Submitted changes saved; newer edits remain unsaved.'
    : `Saved recolours to ${ok} material${ok !== 1 ? 's' : ''}`;
  const state = failed.length || uncertain.length || newerEdits ? 'warning' : 'success';
  const currentProject = project === (window.atelierProject?.() || '');
  // The singleton saving guard forbids another save until this operation finishes.
  saving = false;
  // Only the originating view owns its controls; old results keep their own notification.
  if (ownsView) {
    if (currentProject) {
      const workspaceIssue = (failed.length || uncertain.length) && $('viewport-overlay').classList.contains('mounted');
      const status = $('viewport-status');
      status.textContent = workspaceIssue ? '' : message;
      status.dataset.kind = workspaceIssue ? 'info' : state;
      if (workspaceIssue) {
        $('viewport-save-feedback').dataset.kind = wrote ? 'warning' : 'error';
        saveMessage.textContent = message;
      }
    }
    buildPanel();
  }
  try {
    if (cleanReceipt && trayUpdated && !Object.values(edited).some(params => Object.keys(params).length)) receipt();
  } catch (_) { /* Optional presentation never blocks saving. */ }
  finally { receipt?.dispose?.(); }
  if (currentProject && $('viewport-overlay').classList.contains('active')) return;
  const toastMessage = currentProject ? message : `${project}: ${message}`;
  try {
    if (typeof window.toastMaterialSave === 'function') {
      window.toastMaterialSave(toastMessage, state, state === 'success' ? 3600 : 8000);
      return;
    }
  } catch (error) { console.warn('Viewport save feedback unavailable', error); }
  try {
    const escaped = toastMessage.replace(/[&<>]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;'}[c]));
    if (typeof window.toast === 'function') window.toast(escaped, state);
  } catch (error) { console.warn('Viewport save notification unavailable', error); }
}

function revertEdits() {
  if (saving) return;
  for (const name of Object.keys(_dyeMeshTimer)) {
    clearTimeout(_dyeMeshTimer[name]);
    _dyeMeshRevision[name] = (_dyeMeshRevision[name] || 0) + 1;
  }
  clearLiveDyes({keepDetail:true});
  edited = {};
  for (const name of Object.keys(matData)) {
    retint(name);
    // After a successful save the persisted dye may differ from the original cached map.
    // Rebuild with no draft overrides so Reset shows the last saved material.
    if (matData[name].dyeable || matData[name].eye_preview) dyeRebakeMesh(name,{immediate:true});
  }
  buildPanel();                                            // resets the pickers too
  note('Reverted unsaved changes', 'info');
}

function note(msg, kind) {
  if (msg && !$('viewport-overlay').classList.contains('active') && typeof window.toast === 'function') window.toast(String(msg).replace(/[&<>]/g, c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c])), kind);
  $('viewport-head').removeAttribute('data-worklight');
  $('viewport-status').textContent = msg;
  $('viewport-status').dataset.kind = kind || 'info';
}

function skinFromGameRel(gr) {
  const m = /(?:^|\/)characters\/([0-9]{4})\/([0-9]{7})\//i.exec((gr || '').replaceAll('\\', '/'));
  return m && m[2].startsWith(m[1]) ? m[2] : null;
}

function studioTitle(skinId, title) {
  const hero = /^\d{4}/.exec(skinId || '')?.[0];
  const info = window.AtelierRoster?.describe(`Characters/${hero}/${skinId}`);
  if (info?.skin) return `${info.hero.name} / ${info.skin.name}`;
  return title && !/^3D Preview\b/i.test(title) ? title : skinId ? `Skin ${skinId}` : 'Mesh preview';
}

function showStudioIdentity(skinId, title, sourceTile) {
  const full = studioTitle(skinId, title), heading = $('viewport-title');
  // Keep textContent intact for saved Workspace titles and capture filenames.
  // Compact chrome drops only the redundant hero qualifier, never the variant.
  const owner = window.AtelierRoster?.describe(`Characters/${heroId}/${skinId}`)?.hero?.name;
  const prefix = owner && full.startsWith(owner + ' / ') ? owner + ' / ' : '';
  const qualifier = document.createElement('span'), costume = document.createElement('span');
  qualifier.className = 'vp-title-owner'; qualifier.textContent = prefix;
  window.AtelierFileLabel(costume, full.slice(prefix.length));
  heading.title = full; heading.setAttribute('aria-label', full);
  heading.replaceChildren(qualifier, costume);
  window.AtelierViewportIdentity?.show(skinId, heroId, sourceTile);
}

async function open(skinId, title, preferredMesh=null, materialSet=null, lobby=null, intent=null, ownsIntent=null) {
  const current = ownsIntent || beginSceneIntent(intent?.current);
  if (!intent || intent.variantCarry) window.atelierCancelRosterOpen?.();
  if (!current() || !(await canLeave()) || !current()) return;
  // Capture the card before Studio obscures the Library. Never retain its DOM node in the loader.
  const origin = intent?.origin || (intent?.sourceTile?.isConnected ? intent.sourceTile.getBoundingClientRect() : null);
  if (!inited) {
    const pixels = await studioRoom();
    if (!current()) return;
    init(pixels);
  }
  viewportProject = window.atelierProject?.() || '';
  loader.setRequestHeader({ 'X-Atelier-Project': encodeURIComponent(viewportProject) });
  meshSkin = skinId; chromaSkin = materialSet;
  updateHeroLogo(/^\d{4}/.exec(skinId)?.[0] || '');
  const _cr = $('viewport-chroma-row'); if (_cr) _cr.style.display = 'none';
  showStudioIdentity(materialSet || skinId, title, intent?.sourceTile);
  note('');
  inspection.show();
  showModelLoader(true);
  requestAnimationFrame(onResize);
  invalidateFrame();
  clearModel();
  lobbyForms = lobby?.forms ?? [];
  lobbyShape = lobby?.shape ?? null;
  const gen = generation;
  beginModelPreview();
  window.AtelierMotion?.viewportPoster?.begin({skinId:materialSet || skinId, origin, loading:$('viewport-loading')});
  $('viewport-loading-msg').textContent = 'Decoding model…';
  startViewportLoader();

  try {
    const lobbyForm = lobbyShape === null ? null : lobbyForms.find(form => form.shape === lobbyShape);
    if (lobbyShape !== null && !lobbyForm) throw Error('The chosen lobby form is unavailable');
    const meshes = lobbyForm ? [...lobbyForm.meshes] : intent?.discoveredMeshes ? [...intent.discoveredMeshes] :
      await projectFetch(`/api/skin_meshes?skin_id=${encodeURIComponent(skinId)}`).then(r => r.json());
    if (gen !== generation) return;
    if (!Array.isArray(meshes)) throw Error(meshes?.error || 'Could not read this costume’s model.');
    if (!meshes.length) {
      setViewportLoaderState('empty');
      $('viewport-loading-msg').textContent = 'No meshes found for this skin.';
      return gen;
    }
    if(preferredMesh&&!meshes.some(mesh=>mesh.game_rel===preferredMesh))meshes.push({name:preferredMesh.split('/').pop(),game_rel:preferredMesh,kind:/\/weapons\//i.test(preferredMesh)?'weapon':'body'});
    const order=mesh=>mesh.kind==='weapon' ? 10+(mesh.game_rel===preferredMesh?-2:/_[lr]$/i.test(mesh.name)?-1:0) : mesh.game_rel===preferredMesh?-1:0;
    meshes.sort((a,b)=>order(a)-order(b));
    for(const mesh of meshes) {
      const kind=mesh.kind || (/\/weapons\//i.test(mesh.game_rel)?'weapon':'body');
      const root=new THREE.Group();root.visible=false;
      objects.push({name:mesh.name,kind,autoEquip:mesh.auto_equip!==false,attachment:mesh.attachment,hand:mesh.hand,root,loaded:false,
        ...(kind==='weapon'&&mesh.game_rel===preferredMesh?{enabled:true}:{})});
      meshMeta.push({name:mesh.name,game_rel:mesh.game_rel,lobbyShape,body_form:mesh.body_form,previewLabel:mesh.preview_label});
    }
    // Load one body, then its fixed attachments and automatically held weapons.
    // Hidden forms, duplicate static weapons and optional ability rigs stay on demand.
    let body=null;
    for(const candidate of objects.filter(object=>object.kind!=='weapon')) {
      $('viewport-loading-msg').textContent=`Decoding ${candidate.name}… first time can take a moment`;
      if(await loadObject(candidate,gen)){body=candidate;break;}
      if(gen!==generation)return;
    }
    if(gen!==generation)return;
    if (!body) {
      setViewportLoaderState('error');
      const failed=objects.find(object=>object.loadError);
      $('viewport-loading-msg').textContent = 'Failed to load meshes. '+(failed?`${failed.name}: ${failed.loadError}`:'No body mesh found.');
      return gen;
    }
    body.root.visible=true;
    frameCamera();
    if (!intent?.variantCarry) triggerModelArrivalSpring();
    assembly?.sync();
    setViewportLoaderState('ready');destroyViewportLoader();showModelLoader(false);
    note('Geometry ready · Loading equipped parts…','info');
    await loadAutomaticWeapons(gen);
    if(gen!==generation)return;
    modelLoading=false;
    buildObjectPanel();
    refreshBlenderBtn();
    // The body became interactive before its accessories arrived. Respect an
    // orbit or zoom made in that interval; don't launch a second camera cue.
    if (objects.length > 1) inspection.frameIfFit();
    setViewportLoaderState('ready');
    destroyViewportLoader();
    showModelLoader(false);
    const matReady = loadMaterials(chromaSkin || skinId);
    // Only the newly decoded form moves once its surface is ready, not the selector or source card.
    if (intent?.variantCarry && matReady) {
      matReady.finally(() => {
        if (gen === generation && current() && body.root.visible) triggerVariantCarry();
      });
    }
    rememberWorkspace();
    syncPreviewAnimation();
    // offer other material sets (chromas) for this mesh — keyed off the mesh's real path
    buildChromaPicker(skinId, meshMeta[objects.indexOf(body)].game_rel);
    return gen;
  } catch (e) {
    if (gen !== generation) return;
    setViewportLoaderState('error');
    $('viewport-loading-msg').textContent = 'Error: ' + e.message;
    return gen;
  } finally {
    if(gen===generation) {modelLoading=false;if(!materialTask)inspection.setLoading(false);}
  }
}

async function openMesh(gameRel, name, skinId, angleRequest = null) {
  const skin=skinId || skinFromGameRel(gameRel);
  // A summoned demon is its own actor. Opening its exact Library asset must
  // not fit it to Magik's hand or add her body and sword to the scene.
  const summon = /^Characters\/1029\/(1029\d{3})\/Weapons\/Demon\/Meshes\/SK_WP_\1_Demon$/i
    .test(gameRel.replaceAll('\\', '/'));
  if (!angleRequest && skin && !summon) return open(skin,name,gameRel);
  const current = beginSceneIntent();
  window.atelierCancelRosterOpen?.();
  if (!(await canLeave()) || !current()) return;
  if (!inited) {
    const pixels = await studioRoom();
    if (!current()) return;
    init(pixels);
  }
  viewportProject = window.atelierProject?.() || '';
  loader.setRequestHeader({ 'X-Atelier-Project': encodeURIComponent(viewportProject) });
  const _sk = skinId || skinFromGameRel(gameRel);
  meshSkin = _sk; chromaSkin = null;                         // reset the material-set choice
  updateHeroLogo(/characters\/(\d{4})\//i.exec(gameRel)?.[1] || '');
  const _cr = $('viewport-chroma-row'); if (_cr) _cr.style.display = 'none';
  showStudioIdentity(_sk, name);
  note('');
  inspection.show();
  showModelLoader(true);
  $('viewport-loading-msg').textContent = `Decoding ${name || 'mesh'}… first time can take a moment`;
  requestAnimationFrame(onResize);
  invalidateFrame();
  clearModel();
  const gen = generation;
  // An angle sheet borrows Studio until the user takes control of its scene.
  const borrowed = angleRequest && new AbortController();
  if (borrowed) {
    const claim = () => borrowed.abort();
    for (const type of ['pointerdown', 'keydown', 'wheel'])
      $('viewport-overlay').addEventListener(type, claim, {capture:true, passive:true, signal:borrowed.signal});
  }
  beginModelPreview();
  window.AtelierMotion?.viewportPoster?.begin({skinId:_sk, loading:$('viewport-loading')});
  startViewportLoader();
  try {
    const gltf = await loadViewportGltf(`/api/model_gltf?game_rel=${encodeURIComponent(gameRel)}`);
    if (gen !== generation) { disposeTree(gltf.scene); return; }
    collectMats(gltf.scene,{game_rel:gameRel},gltf.parser);
    animation.register(gltf);
    modelRoot.add(gltf.scene);
    objects.push({ name: name || 'Mesh', kind:'body', loaded:true, root: gltf.scene, animations:gltf.animations, rig:attachmentRig(gltf) });
    meshMeta.push({ name: name || 'Mesh', game_rel: gameRel });
    modelLoading=false;
    refreshBlenderBtn();
    buildObjectPanel();
    assembly?.sync();
    frameCamera();
    if (!angleRequest) triggerModelArrivalSpring();
    $('viewport-status').textContent = name || '';
    setViewportLoaderState('ready');
    destroyViewportLoader();
    showModelLoader(false);
    modelLoading=false;
    const materials = loadMaterials(_sk);
    if (angleRequest) {
      const ready = await materials;
      const owns = () => gen === generation && current() && angleRequest.current()
        && $('viewport-overlay').classList.contains('active') && meshMeta[0]?.game_rel === gameRel;
      if (!owns()) return null;
      const result = ready === false || !angleRequest.valid() ? null : staticAssetAngles({renderer, scene, object:gltf.scene, grid});
      if (!owns()) return null;
      if (borrowed.signal.aborted) {
        animation.discover(gameRel);
        buildChromaPicker(_sk, gameRel);
      } else {
        await close({navigate:false,current:angleRequest.current});
      }
      return angleRequest.current() && angleRequest.valid() ? result : null;
    }
    animation.discover(gameRel);
    buildChromaPicker(_sk, gameRel);   // same "materials from" picker as the skin path
  } catch (e) {
    if (gen !== generation) return;
    const reason = await loadErrorText(e);
    if (gen !== generation) return;
    setViewportLoaderState('error');
    $('viewport-loading-msg').textContent = 'Failed to load: ' + reason;
  } finally {
    borrowed?.abort();
    if(gen===generation){modelLoading=false;if(!materialTask)inspection.setLoading(false);}
  }
}

function mount(host) {
  const overlay=$('viewport-overlay'), box=$('viewport-box');
  (host || document.body).append(overlay);
  overlay.classList.toggle('mounted',!!host); overlay.classList.toggle('overlay',!host);
  box.setAttribute('role',host?'region':'dialog');
  if(host)box.removeAttribute('aria-modal');else box.setAttribute('aria-modal','true');
  configureInspector(!!host);
  studioNavigation?.sync();
  requestAnimationFrame(()=>{if(inited)onResize();});
}

// Mounting is route ownership (dialog vs embedded workspace). Inspector mode
// changes only the controls; the project, mesh, material map and orbit stay live.
function configureInspector(guided) {
  $('viewport-box').classList.toggle('is-guided', guided);
  $('viewport-workspace-label').textContent = guided ? 'Model Studio' : 'Assembly View';
  $('viewport-inspector-mode').textContent = guided ? 'Use Assembly tools' : 'Use guided recolouring';
  if (guided) {
    for (const id of ['viewport-uv-toggle','viewport-skin-vfx-toggle','viewport-showcase']) {
      const control = $(id);
      if (control.matches('[aria-expanded=true],[aria-pressed=true]')) control.click();
    }
  }
  const beginner = $('viewport-recolour-start'), advanced = $('viewport-guided-advanced');
  const materialBrowser = [$('viewport-mat-head'), $('viewport-material-search').closest('label'), $('viewport-mat-list')];
  beginner.hidden = advanced.hidden = !guided;
  if (guided) $('viewport-guided-shaders').before(...materialBrowser);
  else {
    beginner.after(materialBrowser[0]);
    $('assembly-material-browse').after(...materialBrowser.slice(1));
  }
  $('viewport-mat-head').querySelector('h3').textContent='Materials';
  $('viewport-material-search').placeholder=guided?'Find a part':'Find a material';
  $('viewport-material-search').setAttribute('aria-label',guided?'Find a part':'Find a material');
  $('viewport-mat-list').setAttribute('aria-label',guided?'Choose a part':'Choose a material');
  $('viewport-material-empty').querySelector('p').textContent=guided?'Click a part on the model or choose one above to see its colours.':'Click the model or choose a material above. Its controls will appear here.';
}

$('viewport-inspector-mode').addEventListener('click', event => {
  if (!assembly || inspection.capturing() || connectedEditorPending) return;
  const guided = !guidedInspector();
  // Legacy/unverified texture previews cannot become verified Assembly links.
  // Never discard an existing preview in order to change the UI.
  if (!guided && recolour.pending() && !verifiedBinding(matData[selectedMaterial])) {
    note('Apply or cancel this preview first. Assembly cannot verify its texture link.', 'warning');
    return;
  }
  preserveOrbit();
  configureInspector(guided);
  assembly.setActive(!guided);
  studioNavigation.show('material', true);
  buildPanel();
  $('viewport-mat-section').scrollTop = 0;
  requestAnimationFrame(onResize);
});

function rememberWorkspace() {
  if(!meshSkin)return;
  const body=objects.findIndex(object=>object.kind!=='weapon'&&object.root.visible);
  window.AtelierWorkspace?.remember({skin_id:meshSkin,title:$('viewport-title').textContent,
    model:lobbyShape===null ? meshMeta[body]?.game_rel || '' : '',material_set:chromaSkin || ''});
}

async function close({navigate=true, current:external, preserveRosterIntent=false}={}) {
  const current = beginSceneIntent(external);
  if (!current() || !(await canLeave()) || !current()) return false;
  resetModelArrival();
  if (!preserveRosterIntent) window.atelierCancelRosterOpen?.();
  if (inited) { clearModel(); trimTextureCache(0); }
  window.AtelierMotion?.viewportPoster?.end();
  $('viewport-overlay').classList.remove('active');
  stopFrames();
  inspection?.closed();
  window.AtelierViewportIdentity?.clear();
  if (!$('viewport-overlay').classList.contains('mounted') && guidedInspector()) configureInspector(false);
  if(navigate && $('viewport-overlay').classList.contains('mounted'))window.AtelierWorkspace?.library({closed:true});
  return true;
}

$('viewport-used-textures')?.addEventListener('click', () => {
  const menu = $('viewport-model-menu');
  const opener = menu.querySelector('summary');
  const skin = /^[0-9]{7}$/.test(chromaSkin || '') ? chromaSkin : meshSkin;
  if (!/^[0-9]{7}$/.test(skin || '')) {
    note('Open a costume to find its texture links.', 'info'); return;
  }
  menu.open = false;
  window.AtelierCostumeTextures?.open({
    skin, name:$('viewport-chroma').selectedOptions[0]?.text || $('viewport-title').textContent,
    view:lobbyShape == null ? 'gameplay' : 'lobby', opener,
    async openAsset(gameRel, project) {
      if (viewportProject !== project || project !== window.atelierProject?.()) return 'superseded';
      if (!await close({navigate:false})) { opener.focus({preventScroll:true}); return 'superseded'; }
      if (document.body.dataset.page !== 'library') await window.AtelierWorkspace?.library({closed:true});
      return window.AtelierAssetEditors.revealLibraryAsset({gameRel, fileType:'texture'}, project);
    },
  });
});

$('viewport-close').addEventListener('click', close);
$('viewport-overlay').addEventListener('click', e => { if (e.target.id === 'viewport-overlay') close(); });
window.addEventListener('keydown', e => {
  const overlay = $('viewport-overlay');
  const saveKey = (e.ctrlKey || e.metaKey) && !e.altKey && e.key.toLowerCase() === 's';
  // Disabling Apply while a texture saves can move focus to the body. Keep the normal
  // retry shortcut there, but never claim a shortcut from another active dialog or control.
  const bodySave = saveKey && e.target === document.body &&
    !document.querySelector('.overlay.active:not(#viewport-overlay), dialog[open]');
  if (e.defaultPrevented || e.target.closest?.('dialog[open]') || !overlay.classList.contains('active') ||
      (overlay.classList.contains('mounted') && !bodySave && !(e.target instanceof Node && $('viewport-box').contains(e.target))) ||
      document.querySelector('#material-overlay.active, #bulk-overlay.active')) return;
  if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === 'z' &&
      e.target.closest?.('.vp-recolour, #viewport-recolour-footer, #viewport-task-rail, #viewport-canvas') &&
      !e.target.matches('textarea, [contenteditable], input:not([type=range]):not([type=color])')) {
    const undo = $('viewport-recolour-footer').querySelector('.vp-recolour-undo:not(:disabled):not([hidden])');
    if (undo) {
      e.preventDefault(); e.stopPropagation();
      undo.click();
      return;
    }
  }
  if (saveKey) {
    const saveBtn = $('viewport-mat-save');
    const applyBtn = $('viewport-box').querySelector('.vp-recolour-apply:not(:disabled)');
    if (!saveBtn.disabled) {
      e.preventDefault(); e.stopPropagation();
      saveEdits();
      return;
    }
    if (applyBtn) {
      e.preventDefault(); e.stopPropagation();
      applyBtn.click();
      return;
    }
  }
  if (e.key === 'Escape') {
    e.preventDefault();
    if (artwork.active()) { artwork.cancel(); return; }
    if (areaProof?.active()) { areaProof.clear(true); return; }
    if (recolour.picking()) { recolour.cancelPick(); return; }
    if (e.target.matches?.('#assembly-search, #viewport-material-search') && e.target.value) {
      e.target.value = '';
      e.target.dispatchEvent(new Event('input', {bubbles:true}));
      return;
    }
    if (studioNavigation?.dismissMenu()) return;
    if (skinVfx?.dismiss()) return;
    if (shaderOracle.dismiss()) return;
    if (assembly?.restoreIsolation(true)) return;
    if (studioNavigation?.dismissPanels()) return;
    close();
  }
  else inspection?.keydown(e);
});

window.addEventListener('beforeunload', event => {
  if (saving || recolour.pending() || visibilityBusy.size || skinVfx?.dirty() || Object.values(edited).some(params => Object.keys(params).length)) {
    event.preventDefault(); event.returnValue = 'Model Studio has unsaved changes.';
  }
});
window.addEventListener('pagehide', () => {
  if(inited)clearModel();
  stopFrames();
  inspection?.closed();window.AtelierViewportIdentity?.clear();
});

function hasPendingEdits() {
  return saving || artwork.active() || recolour.pending() || visibilityBusy.size > 0 || Object.values(edited).some(params => Object.keys(params).length);
}

function focusPendingEdits() {
  if (!hasPendingEdits()) return;
  if (artwork.active()) { artwork.focus(); return; }
  $('viewport-overlay').classList.add('active');
  if ($('viewport-box').dataset.studioPane !== 'all') studioNavigation?.show('material');
  const status = $('viewport-status');
  const busy = saving || visibilityBusy.size || recolour.saving();
  const paused = recolour.draftStatus() === 'paused';
  const texture = recolour.pending();
  note(busy ? 'Preview save in progress. Wait for it to finish.'
    : paused ? 'Switch back to the paused recolour and apply or cancel it first.'
    : texture ? 'Apply or cancel the texture preview first.'
    : 'Save or revert these unsaved preview recolours before continuing.', 'warning');
  status.setAttribute('role', 'status');
  const save = texture ? $('viewport-box').querySelector(paused
    ? '[data-recolour-tab][aria-selected=false]' : '.vp-recolour-apply') : $('viewport-mat-save');
  if (!busy && save && !save.disabled && save.getClientRects().length) save.focus();
  else { status.tabIndex = -1; status.focus(); }
  if (inited) {
    requestAnimationFrame(onResize);
    invalidateFrame();
  }
}

function captureModPoster(context){
  if(!inited||hasPendingEdits()||context.project!==viewportProject||!context.skin||context.skin!==(currentSkin||meshSkin))return null;
  return inspection.cardPoster();
}
// After an edit leaves the project (the dock's Restore, or its Undo), show the costume's colours
// as they now are. Drafts win: a reload would discard them, so the caller is told it didn't run.
function reloadMaterials() {
  if (!inited || !meshSkin || modelLoading || hasPendingEdits()) return false;
  loadMaterials(chromaSkin || meshSkin);
  return true;
}

const _normRel = path => String(path || '').replace(/\\/g, '/').replace(/^\/+/, '').toLowerCase();

async function hotReloadTexture(gameRel, ver, project, fromRecolour = false) {
  if (!inited || modelLoading || !$('viewport-overlay')?.classList.contains('active')) return false;
  if (project && viewportProject && project !== viewportProject) return false;
  const target = _normRel(gameRel);
  if (!target) return false;
  const stamp = String(ver || Date.now());
  const gen = generation, matGen = materialGeneration;
  let refreshDetail = false;
  const jobs = [];
  const hairShadows = hairShadowSources(matData);
  for (const [name, info] of Object.entries(matData)) {
    if (!info || !info.game_rel) continue;
    const tex = info.textures || {};
    const roles = textureRoles(info);
    const detail = characterSurfaceDetails(info, roles);
    const shadow = hairShadows.get(name);
    const urls = info.texture_urls || {};
    const matches = candidate => Boolean(candidate) && (fromRecolour ? candidate === gameRel : _normRel(candidate) === target);
    if (fromRecolour && (!matches(roles.basecolor) || previewTextureUrl(info, 'basecolor', roles.basecolor))) continue;
    let updatedSlot = false;
    if (info.eye_preview && Object.values(tex).some(matches)) {
      info.eye_ver = stamp;
      jobs.push(applyMatTexture(name, tex.ScleraBaseColor || gameRel, info.eye_atlas ? 'eyeAtlasMap' : 'map', stamp,
        `/api/eye_texture?size=${eyePreviewSize}&game_rel=${encodeURIComponent(info.game_rel)}&v=${encodeURIComponent(stamp)}`));
      updatedSlot = true;
    } else if (info.dyeable && (matches(tex.BaseColor) || matches(tex.DyeingTexture) || matches(roles.basecolor))) {
      info.dye_ver = stamp;
      const materialSource = info.preview_game_rel || info.game_rel;
      jobs.push(applyMatTexture(name, tex.BaseColor || materialSource, 'map', stamp,
        dyeTextureUrl(info, materialSource, stamp)));
      updatedSlot = true;
    } else if (matches(roles.basecolor)) {
      info.tex_ver = {...(info.tex_ver || {}), [roles.basecolor]: stamp};
      jobs.push(applyMatTexture(name, roles.basecolor, 'map', stamp, previewTextureUrl(info, 'basecolor', roles.basecolor)));
      updatedSlot = true;
    }
    if (fromRecolour) continue;
    if (matches(roles.emissive)) {
      info.tex_ver = {...(info.tex_ver || {}), [roles.emissive]: stamp};
      jobs.push(applyMatTexture(name, roles.emissive, 'emissiveMap', stamp, previewTextureUrl(info, 'emissive', roles.emissive)));
      updatedSlot = true;
    }
    const mask = previewOpacityMap(info, roles);
    for (const [path, slot, url] of [[mask.path, 'alphaMap', previewTextureUrl(info, mask.role, mask.path, mask.param)],
      [detail.normal, 'normalMap', detail.normal && previewTextureUrl(info, 'normal', detail.normal, translucentPreview(info)?.normal === detail.normal ? 'nmtex02' : null)],
      [detail.orm, 'roughnessMap', urls.orm], [detail.specular, 'gallerySpecularMap', urls.specular],
      [detail.anisotropy, 'galleryHairMap', urls.anisotropy], [detail.shift, 'galleryHairShift', urls.anisotropy_rotation],
      [detail.noise, 'galleryHairNoise', urls.anisotropy_noise], [shadow?.path, 'aoMap', shadow?.url], ...translucentTextures(info)]) {
      if (!matches(path) || (slot === 'aoMap' && shadow?.stockOnly)) continue;
      info.tex_ver = {...(info.tex_ver || {}), [path]: stamp};
      jobs.push(applyMatTexture(name, path, slot, stamp, url));
      updatedSlot = true;
    }
    if (pbrDetailOn) {
      for (const input of optionalSurfaceMaps(info)) {
        if (!matches(input.path) || !input.url.startsWith('/api/texture_png?')) continue;
        info.tex_ver = {...(info.tex_ver || {}), [input.path]: stamp};
        refreshDetail = true;
      }
    }
    if (!updatedSlot && Object.values(tex).some(matches)) {
      info.tex_ver = {...(info.tex_ver || {}), [gameRel]: stamp};
    }
  }
  if (refreshDetail) jobs.push(loadEditedDetail().then(result => {
    if (result) invalidateFrame();
    return result && result.loaded === result.total;
  }));
  if (!jobs.length) return false;
  const results = await Promise.allSettled(jobs);
  if (gen !== generation || matGen !== materialGeneration || results.some(r => r.status !== 'fulfilled' || !r.value)) return false;
  trimTextureCache();
  if (fromRecolour) return true;
  const shortName = String(gameRel).replace(/\\/g, '/').split('/').pop() || 'texture';
  const status = $('viewport-status');
  if (status) {
    status.textContent = `Updated ${shortName} live`;
    status.dataset.kind = 'success';
  }
  return true;
}

window.addEventListener('atelier:asset-updated', event => {
  const detail = event.detail || {};
  if (detail.game_rel) hotReloadTexture(detail.game_rel, detail.ver, detail.project);
});

async function openReviewedSlot(project, skin, target, guided = false, title = skin) {
  if (window.atelierProject?.() !== project || !/^\d{7}$/.test(skin)) return false;
  if (hasPendingEdits() || skinVfx?.dirty() || connectedEditorPending || inspection?.capturing()) {
    window.toast?.('Finish the current model edit before opening a different slot.', 'warning');
    return false;
  }
  const ownsIntent = beginSceneIntent();
  const controller = new AbortController();
  let interacted = false;
  const current = () => ownsIntent() && !interacted;
  for (const type of ['pointerdown', 'keydown', 'wheel']) {
    $('viewport-overlay').addEventListener(type, () => { interacted = true; }, {capture:true, signal:controller.signal});
  }
  window.atelierCancelRosterOpen?.();
  try {
    let lobby = null;
    if (target.view === 'lobby') {
      const res = await window.atelierFetch('/api/skin_lobby_forms?skin_id='+skin, {}, project);
      const {forms} = await res.json();
      if (!current()) return false;
      if (!forms?.some(f => f.shape === target.shape && f.meshes.some(m => m.game_rel === target.mesh))) {
        throw Error('This Lobby form has changed. Refresh the review.');
      }
      lobby = {forms, shape:target.shape};
    }
    const inScene = () => current() && viewportProject === project && !modelLoading &&
      (chromaSkin || meshSkin) === skin && lobbyShape === (lobby?.shape ?? null) &&
      $('viewport-overlay').classList.contains('active');
    let gen = generation;
    if (!inScene() || !meshMeta.some((m,i) => m.game_rel === target.mesh && objects[i]?.root.visible)) {
      gen = await open(skin, title, target.mesh, null, lobby, {current}, current);
    }
    if (!inScene() || gen !== generation) return false;
    if (materialTask) await materialTask;
    if (!inScene() || gen !== generation || hasPendingEdits()) return false;
    const binding = assembly.resolveReviewedSlot(target);
    if (!binding) throw Error('This exact slot is no longer visible or its binding changed. Refresh the review.');
    if (binding.ids) {
      surfaceIsolation.clear();
      selection.clear();
      selectedMaterial = null;
      configureInspector(false);
      assembly.setActive(true);
      buildPanel();
      assembly.offerReviewedSections(binding);
      requestAnimationFrame(onResize);
      return true;
    }
    configureInspector(guided);
    assembly.setActive(!guided);
    buildPanel();
    if (guided) {
      inspection.selectSurface(binding.section);
      pickMaterial(binding.section.name, false);
      $('viewport-mat-list').querySelector('[aria-selected=true], .active')?.focus({preventScroll:true});
    } else assembly.restoreLibraryBinding(binding)().focus({preventScroll:true});
    requestAnimationFrame(onResize);
    return true;
  } catch (error) {
    if (current()) window.toast?.(error.message, 'warning');
    return false;
  } finally {
    controller.abort();
  }
}

function workspaceSkinId() {
  const overlay = $('viewport-overlay');
  if (!overlay.matches('.mounted.active') || viewportProject !== (window.atelierProject?.() || '')) return '';
  return meshSkin || '';
}

window.AtelierViewport = { open, openMesh, openReviewedSlot, close, mount, libraryMaterialSurface,
  sessionSelection:selection.sessionSelection, restoreSelection:selection.restoreSelection, canShowOnModel, showLibraryAsset, hasPendingEdits, focusPendingEdits,captureModPoster, reloadMaterials, hotReloadTexture, workspaceSkinId, label:materialLabel };

// Expressive presets, comparison and captures show the complete costume.
$('viewport-box').addEventListener('click', event => {
  if (event.target.closest?.('#viewport-capture-menu .vp-capture-panel button,' +
      isolationExclusions.map(id => '#' + id).join(','))) surfaceIsolation.clear();
}, true);

// Pointer or keyboard interaction takes precedence over the load reveal.
$('viewport-box').addEventListener('pointerdown', stopTextureScan, true);
$('viewport-box').addEventListener('keydown', stopTextureScan, true);
window.addEventListener('atelier:preferences', stopTextureScan);
window.addEventListener('pagehide', stopTextureScan);
