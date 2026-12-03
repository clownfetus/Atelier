/**
 * Lazy-loaded Showcase 2.0 helpers:
 *   1. Side-by-side Original vs Edited two-model comparison inside Showcase
 *   2. Client-side WebM turntable video capture (Discord / Nexus ready)
 */
import {createComparisonTextures, createCompressedTextureLoader} from './showcase-texture.js';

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
  notify,
  onChanged,
}) {
  const loader = new GLTFLoader();
  const loadCompressed = createCompressedTextureLoader(renderer, fetchTexture);
  let active = false;
  let loading = false;
  let duoGroup = null;
  let comparisonTextures = null;
  const savedPositions = new Map();

  function restoreEditedPositions() {
    for (const [root, x] of savedPositions) {
      root.position.x = x;
    }
    savedPositions.clear();
  }

  function disposeMaterial(m) {
    if (!m) return;
    for (const key of ['map', 'emissiveMap', 'alphaMap', 'normalMap', 'roughnessMap', 'metalnessMap', 'aoMap']) {
      if (m[key] && !comparisonTextures) m[key].dispose?.();
    }
    m.dispose?.();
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
    active = false;
    loading = false;
    restoreEditedPositions();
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
    const textures = createComparisonTextures(
      path => loadTexture(`/api/texture_png?game_rel=${encodeURIComponent(path)}&original=1`),
      loadCompressed,
    );
    comparisonTextures = textures;
    onChanged?.();

    const visibleObjects = (objects() || []).filter(o => o?.root?.visible);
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
      const texTasks = [];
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
        gltf.scene.traverse(node => {
          if (!node.isMesh) return;
          repairPreviewNormals?.(node.geometry, path);
          const slotList = Array.isArray(node.material) ? node.material : [node.material];
          const nextMats = slotList.map(origMat => {
            const index = parser?.associations?.get(origMat)?.materials;
            const definition = parser?.json?.materials?.[index];
            const name = (definition?.name ?? origMat?.name ?? '').toLowerCase();
            const slot = definition?.extras?.atelier_slot_index;
            const hasCookedSlot = Number.isInteger(slot);
            const info = hasCookedSlot ? byCookedSlot.get(slot) : byName.get(name);
            const original = surfaces?.get(hasCookedSlot ? slot : name || index);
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

        const cosmicWarlock = /^Characters\/1046\/1046302\//i.test(path);
        const torch = /^Characters\/1017\/1017\d{3}\/Meshes\//i.test(path);
        if (weapon || parts.length > 1 || cosmicWarlock || torch) {
          const {attachmentRig, bindWeapon, updateWeapon} = await import('./viewport-attachments.js');
          const rig = attachmentRig(gltf);
          if (weapon) {
            const original = {name: weapon.name, root: gltf.scene, rig};
            const binding = bindWeapon(original, body, weapon.hand || 'auto');
            if (!binding) throw Error('The original staff has no compatible hand socket.');
            updateWeapon(original, binding);
          } else {
            body = {root: gltf.scene, rig};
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

      if (comparisonTextures !== textures) {
        disposeScene(group);
        return false;
      }
      for (const o of visibleObjects) {
        if (!savedPositions.has(o.root)) savedPositions.set(o.root, o.root.position.x);
        o.root.position.x = savedPositions.get(o.root) + editedX;
      }

      duoGroup = group;
      duoGroup.name = '__atelier_showcase_duo__';
      duoGroup.position.x = originalX;
      modelRoot.add(duoGroup);
      await Promise.allSettled(texTasks);
      if (comparisonTextures !== textures) return false;
      loading = false;
      frame?.(true, true);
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
    clear,
    state: () => ({ active, loading }),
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
