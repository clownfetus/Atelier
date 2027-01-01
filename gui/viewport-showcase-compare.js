// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
/**
 * Lazy-loaded Showcase 2.0 helpers:
 *   1. Side-by-side Original vs Edited two-model comparison inside Showcase
 *   2. Client-side WebM turntable video capture (Discord / Nexus ready)
 */
import {createComparisonTextures, createCompressedTextureLoader} from './showcase-texture.js';
import {isRimShell, presentationClock} from './viewport-preparation.js';
import {bindComparisonPose} from './viewport-comparison-pose.js';

// The native glTF writer can label a material with its imported object name
// instead of its slot name. A face and hair can share that object. Verify
// the emitted table against the reviewed binding before using either label.
function originalHairSlots(hair, bySlot, path, definitions, unavailable) {
  const required = new Map();
  for (const info of hair) {
    const proof = info.hair_stock_identity;
    if (!proof) continue;
    const slot = info.slot_index, index = proof.material_index;
    if (info.hair_added || info.mapping_error || info.mapping_via !== 'imports' ||
        info.preview_game_rel || info.material_set_override || (Array.isArray(info.shared_slots) ? info.shared_slots.length : info.shared_slots) ||
        !Number.isSafeInteger(slot) || slot < 0 || bySlot.get(slot) !== info ||
        !Number.isSafeInteger(index) || index < 0 || !Array.isArray(definitions) ||
        proof.mesh !== path || proof.slot_index !== slot || proof.slot_name !== info.slot_name ||
        proof.stock !== info.hair_stock_game_rel || proof.donor !== info.game_rel ||
        !proof.donor || typeof proof.stock !== 'string' || !proof.name ||
        proof.name !== proof.stock.split('/').pop() || proof.name !== definitions[index]?.name ||
        definitions[index]?.extras?.atelier_slot_index !== slot) unavailable();
    // An imported name can cover both a changed section and a retained one.
    // Require a unique original draw binding for every slot using that import.
    const siblings = new Set();
    for (const [key, row] of bySlot) {
      if ((row.hair_swap ? row.hair_stock_game_rel : row.game_rel) === proof.stock) siblings.add(key);
    }
    for (const [ordinal, definition] of definitions.entries()) {
      const key = definition?.extras?.atelier_slot_index;
      if (!siblings.has(key) && definition?.name !== proof.name) continue;
      if (!siblings.has(key) || definition.name !== proof.name ||
          (required.has(key) && required.get(key) !== ordinal)) unavailable();
      required.set(key, ordinal);
    }
    for (const key of siblings) if (!required.has(key)) unavailable();
  }
  return required;
}

export function computeDuoOffsets(boxWidth, minGap = 0.28) {
  const safeWidth = Number.isFinite(boxWidth) && boxWidth > 0 ? boxWidth : 1.0;
  const halfShift = safeWidth * 0.56 + Math.max(0.05, minGap) * 0.5;
  return {
    originalX: -halfShift,
    editedX: halfShift,
    totalSpan: halfShift * 2 + safeWidth,
  };
}

export function pickWebmMimeType(recorderCtor = globalThis.MediaRecorder) {
  if (!recorderCtor || typeof recorderCtor.isTypeSupported !== 'function') return '';
  for (const candidate of ['video/webm;codecs=vp9', 'video/webm;codecs=vp8', 'video/webm']) {
    if (recorderCtor.isTypeSupported(candidate)) return candidate;
  }
  return '';
}

export function createShowcaseDuo({
  THREE,
  GLTFLoader,
  modelRoot,
  objects,
  primaryMeshRel,
  meshPath,
  materials,
  textureRoles,
  applySurface,
  repairPreviewNormals,
  addLunaEyeAtlasUV,
  hasShadowUV,
  originalSurfaces,
  loadTexture,
  renderer,
  fetchTexture,
  frame,
  invalidate = () => {},
  notify,
  onChanged,
}) {
  const loader = new GLTFLoader();
  const loadCompressed = createCompressedTextureLoader(renderer, fetchTexture);
  let active = false;
  let loading = false;
  let duoGroup = null;
  let comparisonTextures = null, separation = null, intent = null;
  let originalPose = [], editedSockets = [];
  const savedPositions = new Map();
  const systemStill = globalThis.matchMedia?.('(prefers-reduced-motion: reduce), (forced-colors: active)');
  const mayMove = () => !!systemStill && !!globalThis.document && !document.hidden && !systemStill.matches && globalThis.window?.AtelierMotionPolicy?.mode?.() === 'full';

  function settle() {
    intent?.abort();
    intent = null;
    if (!separation) return false;
    const move = separation;
    separation = null;
    // Restore the final transforms, not a sampled point from the transition.
    move.group.position.x = move.originalX;
    for (const [root,x] of move.edited) root.position.x = x;
    for (const align of editedSockets) align();
    invalidate();
    return true;
  }

  function arm() {
    if (!mayMove()) return;
    const guard = intent = new AbortController(), {signal} = guard;
    const interrupt = () => { if (intent === guard) settle(); };
    for (const type of ['pointerdown','wheel','keydown'])
      renderer?.domElement?.addEventListener(type, interrupt, {capture:true, passive:true, signal});
    for (const type of ['resize','atelier:preferences','pagehide'])
      window.addEventListener(type, interrupt, {signal});
    document.addEventListener('visibilitychange', interrupt, {signal});
    systemStill.addEventListener('change', interrupt, {signal});
  }

  function shift(move, offset) {
    move.group.position.x = move.originalX + offset;
    for (const [root,x] of move.edited) root.position.x = x - offset;
    // A socket can move while the pair separates. Its saved X is already stale.
    for (const align of editedSockets) align();
  }

  function syncPose() {
    for (const apply of originalPose) apply();
  }

  function separate(group, edited, width, originalX, rel) {
    if (!intent || !mayMove()) { settle(); return; }
    // Use proven free space at the authored final placement. Never make the
    // two meshes touch, even when a replacement or its held item is asymmetric.
    const originalBox = new THREE.Box3().setFromObject(group);
    const editedBox = new THREE.Box3();
    for (const root of edited.keys()) editedBox.expandByObject(root);
    const gap = editedBox.min.x - originalBox.max.x;
    const nudge = Math.min(width * .105, gap * .32);
    if (originalBox.isEmpty() || editedBox.isEmpty() || !Number.isFinite(nudge) || nudge <= .008) {
      settle(); return;
    }
    separation = {group,edited,originalX,rel,nudge,progress:presentationClock(225)};
    shift(separation,nudge);
    invalidate();
  }

  // Called only by the viewer's existing demand-driven presentation frame.
  function tick() {
    const move = separation;
    if (!move) return false;
    if (!mayMove() || primaryMeshRel?.() !== move.rel || move.group.parent !== modelRoot) {
      settle(); return false;
    }
    // Shader and map preparation can span several frames. Spend the
    // separation on the first drawable pair, never on load time.
    const progress = move.progress();
    if (progress >= 1) { settle(); return false; }
    shift(move, move.nudge * (1-progress) ** 3);
    return true;
  }

  function restoreEditedPositions() {
    for (const [root, x] of savedPositions) {
      root.position.x = x;
    }
    savedPositions.clear();
  }

  function disposeScene(root, { disposeMaps = false } = {}) {
    if (!root) return;
    const mats = new Set();
    const textures = new Set();
    root.traverse(node => {
      if (node.isMesh) {
        node.geometry?.dispose?.();
        node.skeleton?.dispose?.();
        const m = node.material;
        for (const item of (Array.isArray(m) ? m : [m])) {
          if (!item) continue;
          mats.add(item);
          if (disposeMaps || node.userData.previewEffect) {
            for (const key of ['map', 'emissiveMap', 'alphaMap', 'normalMap', 'roughnessMap', 'metalnessMap', 'aoMap']) {
              if (item[key]) textures.add(item[key]);
            }
          }
          if (node.userData.previewEffect) {
            for (const texture of Object.values(item.translucentMaps || {})) textures.add(texture);
          }
        }
      }
    });
    textures.forEach(t => t.dispose?.());
    mats.forEach(m => m.dispose?.());
  }

  function clear() {
    settle();
    active = false;
    loading = false;
    restoreEditedPositions();
    for (const align of editedSockets) align();
    originalPose = [];
    editedSockets = [];
    if (duoGroup) {
      duoGroup.removeFromParent();
      disposeScene(duoGroup);
      duoGroup = null;
    }
    comparisonTextures?.close();
    comparisonTextures = null;
    onChanged?.();
  }

  async function enable() {
    const rel = primaryMeshRel?.();
    if (!rel) {
      notify?.('Load a character mesh before comparing side by side.', 'warning');
      return false;
    }
    clear();
    active = true;
    loading = true;
    arm();
    const textures = createComparisonTextures(
      path => loadTexture(`/api/texture_png?game_rel=${encodeURIComponent(path)}&original=1`),
      loadCompressed,
    );
    comparisonTextures = textures;
    onChanged?.();

    const visibleObjects = (objects() || []).filter(o => o?.root?.visible);
    const edited = visibleObjects.find(o => o.kind !== 'weapon' && (!meshPath || meshPath(o) === rel));
    const box = new THREE.Box3();
    for (const o of visibleObjects) {
      o.root.updateMatrixWorld(true);
      box.expandByObject(o.root);
    }
    const width = box.isEmpty() ? 1.0 : box.getSize(new THREE.Vector3()).x;
    const { originalX, editedX } = computeDuoOffsets(width);

    const parts = [{path: rel}];
    if (/^Characters\/1046\//i.test(rel)) {
      for (const object of visibleObjects) {
        const path = meshPath?.(object);
        if (object.kind === 'weapon' && /^Characters\/1046\/1046[0-9]{3}\/Weapons\/(?:Wand|Trident)\/Meshes\//i.test(path || ''))
          parts.push({path, weapon: object});
      }
    }
    const loadMesh = path => loader.loadAsync(`/api/model_gltf?game_rel=${encodeURIComponent(path)}&original=1`);
    const group = new THREE.Group();
    try {
      const texTasks = [], pose = [], sockets = [];
      let body;
      for (const {path, weapon} of parts) {
        const surfaceRead = originalSurfaces?.(path).catch(() => null);
        const gltf = await loadMesh(path);
        const surfaces = await surfaceRead;
        if (comparisonTextures !== textures) {
          disposeScene(gltf.scene, {disposeMaps: true});
          disposeScene(group);
          return false;
        }
        group.add(gltf.scene);

        const matData = materials()?.data || {};
        const hair = Object.values(matData).filter(info=>info?.mesh_game_rel === path && info.hair_swap);
        const unavailable = () => { throw Error('Cannot verify the original hair. Reopen the model and try again.'); };
        if (hair.length && !surfaces) unavailable();
        const byName = new Map(), byCookedSlot = new Map();
        for (const [slotKey, info] of Object.entries(matData)) {
          if (!info || (info.mesh_game_rel && info.mesh_game_rel !== path)) continue;
          const names = new Set([info.slot_name?.toLowerCase(), slotKey.includes('::') ? '' : slotKey.toLowerCase()]);
          for (const name of names) {
            if (name) byName.set(name, byName.has(name) ? null : info);
          }
          if (info.mesh_game_rel === path && Number.isInteger(info.slot_index) && info.slot_index >= 0) {
            byCookedSlot.set(info.slot_index, info);
          }
        }

        function loadMap(path, material, slot, srgb = true) {
          if (!path || !loadTexture) return;
          texTasks.push(textures.load(path, tex => {
            tex.colorSpace = srgb ? THREE.SRGBColorSpace : THREE.NoColorSpace;
            tex.flipY = false;
            tex.wrapS = tex.wrapT = THREE.RepeatWrapping;
            material[slot] = tex;
            if (slot === 'emissiveMap') {
              material.emissive.setHex(0xffffff);
              material.emissiveIntensity = 1;
            }
            material.needsUpdate = true;
          }));
        }
        const parser = gltf.parser;
        const required = originalHairSlots(hair, byCookedSlot, path, parser?.json?.materials, unavailable);
        gltf.scene.traverse(node => {
          if (!node.isMesh) return;
          repairPreviewNormals?.(node.geometry, path);
          const slotList = Array.isArray(node.material) ? node.material : [node.material];
          const nextMats = slotList.map(origMat => {
            const index = parser?.associations?.get(origMat)?.materials;
            const definition = parser?.json?.materials?.[index];
            const name = (definition?.name ?? origMat?.name ?? '').toLowerCase();
            if (isRimShell(name)) {
              origMat.visible = false;
              return origMat;
            }
            const slot = definition?.extras?.atelier_slot_index;
            const hasCookedSlot = Number.isInteger(slot);
            const info = hasCookedSlot ? byCookedSlot.get(slot) : byName.get(name);
            const original = surfaces?.get(hasCookedSlot ? slot : name || index);
            if (required.has(slot)) {
              if (!original || required.get(slot) !== index) unavailable();
              required.delete(slot);
            }
            if (info?.hair_swap) {
              if (!original || info.hair_added) unavailable();
              if (info.hair_stock_identity) {
                if (slot !== info.slot_index || index !== info.hair_stock_identity.material_index) unavailable();
              } else if (info.slot_name?.toLowerCase() !== name) unavailable();
            }
            if (original) {
              if (original.map?.channel === 3) addLunaEyeAtlasUV?.(node.geometry, path, name);
              const material = original.clone();
              material.visible = origMat.visible && !info?.preview_hidden;
              material.gallerySpecularMap = original.gallerySpecularMap;
              material.galleryHairMap = original.galleryHairMap;
              material.galleryHairShift = original.galleryHairShift;
              material.galleryHairNoise = original.galleryHairNoise;
              material.translucency = original.translucency;
              material.translucentMaps = original.translucentMaps;
              material.userData.hasShadowUV = hasShadowUV(node.geometry);
              if (info?.preview_ability_weapon) material.userData.previewAbilityWeapon = true;
              origMat.dispose();
              return material;
            }
            // Original and Edited GLBs can order their material arrays differently.
            if (hasCookedSlot && !info) return origMat;
            const std = new THREE.MeshStandardMaterial({
              color: 0xffffff,
              roughness: 0.55,
              metalness: 0.08,
              vertexColors: false,
              visible: (origMat?.visible ?? true) && !info?.preview_hidden,
            });
            if (info) {
              if (info.preview_ability_weapon) std.userData.previewAbilityWeapon = true;
              applySurface?.(std, info);
              const roles = textureRoles?.(info) || {};
              loadMap(roles.basecolor, std, 'map', true);
              loadMap(roles.emissive, std, 'emissiveMap', true);
              loadMap(roles.alpha, std, 'alphaMap', false);
            }
            if (origMat) {
              for (const key of ['map', 'emissiveMap', 'alphaMap', 'normalMap', 'roughnessMap', 'metalnessMap', 'aoMap']) {
                origMat[key]?.dispose?.();
              }
              origMat.dispose?.();
            }
            return std;
          });
          node.material = Array.isArray(node.material) ? nextMats : nextMats[0];
          node.raycast = () => {};
        });

        if (required.size) unavailable();
        if (!weapon) pose.push(bindComparisonPose(edited, gltf.scene));
        const cosmicWarlock = /^Characters\/1046\/1046302\//i.test(path);
        const torch = /^Characters\/1017\/1017\d{3}\/Meshes\//i.test(path);
        if (weapon || parts.length > 1 || cosmicWarlock || torch) {
          const {attachmentRig, bindWeapon, updateWeapon} = await import('./viewport-attachments.js');
          const rig = attachmentRig(gltf);
          if (weapon) {
            const original = {name: weapon.name, root: gltf.scene, rig};
            const binding = bindWeapon(original, body, weapon.hand || 'auto');
            if (!binding) throw Error('The original staff has no compatible hand socket.');
            pose.push(() => updateWeapon(original, binding));
            if (weapon.binding) sockets.push(() => updateWeapon(weapon, weapon.binding));
          } else {
            body = {name: path.split('/').at(-1), root: gltf.scene, rig};
            const originalTexture = texture => loadTexture(`/api/texture_png?game_rel=${encodeURIComponent(texture)}&original=1`);
            const disposeEffect = root => disposeScene(root, {disposeMaps: true});
            if (cosmicWarlock) {
              const {loadWarlockStar} = await import('./viewport-warlock.js');
              await loadWarlockStar(path, gltf.scene, rig, loadMesh, originalTexture, disposeEffect);
            }
            if (torch) {
              const {loadTorchFlames} = await import('./viewport-torch.js');
              await loadTorchFlames(path, rig, loadMesh, originalTexture, disposeEffect);
            }
            if (comparisonTextures !== textures) {
              disposeScene(group);
              return false;
            }
          }
        }
      }

      await Promise.allSettled(texTasks);
      if (comparisonTextures !== textures) {
        disposeScene(group);
        return false;
      }
      originalPose = pose;
      editedSockets = sockets;
      syncPose();
      for (const o of visibleObjects) {
        if (!savedPositions.has(o.root)) savedPositions.set(o.root, o.root.position.x);
        o.root.position.x = savedPositions.get(o.root) + editedX;
      }

      duoGroup = group;
      duoGroup.name = '__atelier_showcase_duo__';
      duoGroup.position.x = originalX;
      modelRoot.add(duoGroup);
      loading = false;
      // Frame and snap the ground once using the exact finished arrangement.
      // Full mode then adds a presentation-only separation inside those bounds.
      frame?.(true, false);
      separate(group, new Map(visibleObjects.map(({root})=>[root,root.position.x])), width, originalX, rel);
      onChanged?.();
      notify?.('Side-by-side comparison ready (Original left · Edited right)', 'success');
      return true;
    } catch (error) {
      if (duoGroup !== group) disposeScene(group);
      if (comparisonTextures !== textures) return false;
      clear();
      notify?.(`Side-by-side comparison unavailable: ${error.message}`, 'warning');
      return false;
    }
  }

  return {
    toggle: async () => (active ? (clear(), frame?.(true, true), false) : enable()),
    clear, settle, tick, syncPose,
    state: () => ({ active, loading, separating: !!separation }),
  };
}

export async function recordTurntableWebm({ width = 720, totalFrames = 60, fps = 24, drawFrame, signal }) {
  const mimeType = pickWebmMimeType();
  if (!mimeType) throw new Error('WebM video recording is not supported in this browser.');
  const canvas = document.createElement('canvas');
  canvas.width = width;
  canvas.height = width;
  const ctx = canvas.getContext('2d');
  const stream = canvas.captureStream(fps);
  const chunks = [];
  const recorder = new MediaRecorder(stream, { mimeType, videoBitsPerSecond: 4_500_000 });
  const finished = new Promise((resolve, reject) => {
    recorder.ondataavailable = e => { if (e.data && e.data.size > 0) chunks.push(e.data); };
    recorder.onerror = e => reject(e.error || new Error('Video recording failed'));
    recorder.onstop = () => resolve(new Blob(chunks, { type: mimeType }));
  });
  const onAbort = () => { if (recorder.state !== 'inactive') recorder.stop(); };
  signal?.addEventListener('abort', onAbort, { once: true });
  recorder.start();
  const frameMs = Math.round(1000 / fps);
  try {
    for (let i = 0; i < totalFrames; i++) {
      if (signal?.aborted) throw new DOMException('Capture cancelled', 'AbortError');
      await drawFrame(ctx, i, totalFrames);
      await new Promise(resolve => setTimeout(resolve, frameMs));
    }
    if (recorder.state !== 'inactive') recorder.stop();
    const blob = await finished;
    if (signal?.aborted) throw new DOMException('Capture cancelled', 'AbortError');
    return blob;
  } finally {
    signal?.removeEventListener('abort', onAbort);
    stream.getTracks().forEach(t => t.stop());
  }
}
