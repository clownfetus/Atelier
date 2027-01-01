// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Hair fits use the exact material names emitted by the reviewed preview.
// In particular, an appended loose strand must never paint the brows or lashes
// that still occupy the target's original slot.
import * as THREE from 'three';
import {applyEmissive, applyHairShadowShader, applySurface, characterSurfaceDetails, hairShadowShaderKey,
  hairShadowSources, preparePreviewTexture, previewBaseIdx, previewOpacityMap, previewPaintTint, previewTextureUrl, dyeTextureUrl}
  from './viewport-materials.js';
import {createGalleryShading, galleryShade, studioHighlights} from './viewport-gallery.js';

export function emittedSlot(gltf, material) {
  const parser = gltf?.parser, rows = parser?.json?.materials;
  if (!Array.isArray(rows)) return null;
  const index = parser.associations?.get(material)?.materials;
  const name = Number.isInteger(index) ? rows[index]?.name : material.name;
  return name && rows.filter(row => row.name === name).length === 1 ? name : null;
}

// Only accept the named Studio input. A filename suffix or another role
// pointing at the same asset is not enough to identify a mask or a shadow.
function inputUrl(info, role, file) {
  const sources = info.texture_sources.filter(item => item.role === role);
  const source = sources[0];
  if (sources.length !== 1 || source.preview_role !== role || info.textures[source.slot] !== file ||
      info.texture_roles[role] !== file || (source.texture_class && source.texture_class !== 'Texture2D')) return null;
  const url = previewTextureUrl(info, role, file);
  if (source.custom || url) {
    if (!source.custom || url !== source.url || !url?.startsWith('/api/material_custom_texture/preview?')) return null;
    return url;
  }
  if (source.game_rel !== file) return null;
  return '/api/texture_png?game_rel=' + encodeURIComponent(file) + '&v=' + encodeURIComponent(info.tex_ver?.[file] || '0');
}

function inputsFor(info, slot, path) {
  if (info?.slot_name !== slot || info.mesh_game_rel !== path || info.hair_swap !== true || !info.game_rel ||
      info.material_error || info.mapping_error || info.preview_hidden || info.surface?.preview_omitted ||
      !Array.isArray(info.texture_sources) || !info.textures || !info.texture_roles) return null;
  const blend = info.surface?.blend_mode;
  if (!/^(?:BLEND_)?(?:opaque|masked|translucent(?:greytransmittance)?)$/i.test(blend)) return null;
  const roles = info.texture_roles;
  let paint = roles.basecolor && inputUrl(info, 'basecolor', roles.basecolor);
  if (!paint) return null;
  if (info.dyeable) {
    if (!info.textures.DyeingTexture || info.inherited_textures?.DyeingTexture) return null;
    paint = dyeTextureUrl(info, info.game_rel) + '&size=1024';
  }
  const mask = previewOpacityMap(info, roles);
  const alpha = mask.path && inputUrl(info, mask.role, mask.path);
  if (!alpha && (mask.path || !/opaque/i.test(blend))) return null;
  const maps = {map:paint};
  if (alpha) maps.alphaMap = alpha;
  const detail = characterSurfaceDetails(info, roles);
  const highlights = studioHighlights(info, galleryShade(info));
  const fields = [
    ['emissiveMap', 'emissive', roles.emissive],
    ['normalMap', 'normal', detail.normal],
  ];
  if (highlights?.hair) fields.push(
    ['galleryHairMap', 'anisotropy', detail.anisotropy],
    ['galleryHairShift', 'anisotropy_rotation', detail.shift],
    ['galleryHairNoise', 'anisotropy_noise', detail.noise]);
  for (const [field, role, file] of fields) if (file) maps[field] = inputUrl(info, role, file);
  const authored = info.colors?.[previewBaseIdx(info)] || info.inherited_colors?.[previewBaseIdx(info, info.inherited_colors)];
  const tint = previewPaintTint(info, authored?.rgba);
  if (tint && (!Array.isArray(tint) || tint.length < 3 || !tint.every(Number.isFinite))) return null;
  return {info, maps, tint, highlights};
}

function shadowUrl(inputs, shadow) {
  for (const row of Object.values(inputs)) {
    const sources = row.texture_sources.filter(source =>
      source.slot.toLowerCase().replace(/[^a-z0-9]/g,'') === 'shadowcoloruv1');
    const source = sources[0];
    if (sources.length !== 1 || source.role !== 'ao' || row.textures[source.slot] !== shadow.path ||
        (source.texture_class && source.texture_class !== 'Texture2D')) continue;
    if (source.custom) {
      if (source.url === shadow.url && shadow.url?.startsWith('/api/material_custom_texture/preview?')) return shadow.url;
    } else if (!shadow.url && source.game_rel === shadow.path) {
      return '/api/texture_png?game_rel=' + encodeURIComponent(shadow.path) + '&v=' + encodeURIComponent(shadow.version || '0');
    }
  }
  return null;
}

async function readTexture(url, slot, {project, signal}) {
  const response = await atelierFetch(url, {signal, cache:'no-store', redirect:'error'}, project);
  if (!response.ok) throw Error('Hair texture unavailable');
  const blob = await response.blob();
  signal.throwIfAborted();
  const image = URL.createObjectURL(blob);
  try {
    return await new THREE.TextureLoader().loadAsync(image);
  } finally {
    URL.revokeObjectURL(image);
  }
}

function geometryOnly(material) {
  // A solid missing mask could hide the very hairline under review.
  material.transparent = true;
  material.opacity = .32;
  material.depthWrite = false;
  material.needsUpdate = true;
}

export async function prepareHairFit({surfaces, materials, path, project, signal, renderer, read = readTexture}) {
  const plans = new Map(), inputs = Object.create(null);
  for (const name of surfaces.keys()) {
    const plan = inputsFor(materials?.[name], name, path);
    if (!plan) continue;
    plans.set(name, plan);
    inputs[name] = plan.info;
  }
  // Companion strands may borrow a UV1 shadow only with the same mesh,
  // colour and opacity. Keep explicit custom and dyed colours distinct.
  const shadows = hairShadowSources(inputs);
  const requests = new Map(), textures = new Set();
  const dispose = () => {
    for (const texture of textures) texture.dispose();
    textures.clear();
  };
  for (const [name, {maps}] of plans) {
    const shadow = shadows.get(name);
    if (shadow) maps.aoMap = shadowUrl(inputs, shadow);
    for (const [field, url] of Object.entries(maps)) {
      if (!url) continue;
      const key = field + ':' + url;
      if (!requests.has(key)) requests.set(key, {field, url});
      maps[field] = requests.get(key);
    }
  }

  const queue = requests.values();
  async function load() {
    for (const request of queue) {
      if (signal.aborted) return;
      let raw;
      try {
        raw = await read(request.url + '&max_dim=1024', request.field, {project, signal});
        if (signal.aborted) { raw.dispose(); return; }
        request.texture = preparePreviewTexture(raw, request.field, renderer);
        textures.add(request.texture);
      } catch {
        raw?.dispose();
        // Missing inputs are reported per fitted layer below.
      }
    }
  }
  try {
    await Promise.all(Array.from({length:Math.min(4, requests.size)}, load));
    signal.throwIfAborted();
    const gallery = createGalleryShading();
    let painted = 0, partial = 0;
    for (const [name, material] of surfaces) {
      const plan = plans.get(name);
      if (!plan?.maps.map?.texture || ('alphaMap' in plan.maps && !plan.maps.alphaMap?.texture)) {
        geometryOnly(material);
        continue;
      }
      const {info, tint, maps, highlights} = plan;
      applySurface(material, info);
      for (const [field, request] of Object.entries(maps)) if (request?.texture) material[field] = request.texture;
      if (tint) material.color.setRGB(...tint.slice(0,3), THREE.LinearSRGBColorSpace);
      else material.color.setHex(0xffffff);
      applyEmissive(material, info);
      if (highlights?.hair && material.galleryHairMap) gallery.update(material, highlights);
      material.customProgramCacheKey = () => 'fit:' + hairShadowShaderKey(material) + ':' + gallery.flags(material);
      material.onBeforeCompile = shader => {
        applyHairShadowShader(shader, material);
        gallery.compile(shader, material);
      };
      material.needsUpdate = true;
      painted++;
      if (Object.values(maps).some(request => !request?.texture)) partial++;
    }
    return {painted, partial, total:surfaces.size, dispose};
  } catch (error) {
    dispose();
    throw error;
  }
}
