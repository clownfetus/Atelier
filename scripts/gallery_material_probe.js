// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import * as THREE from 'three';
import {
  applyEyeOverlay, applySurface, characterSurfaceDetails, cosmicSurface, eyeShadowLayer, hairShadowSources,
  previewOpacityMap, surfaceScalar, textureRoles, translucentPreview,
} from '/static/viewport-materials.js';
import { galleryShade } from '/static/viewport-gallery.js';

const canonical = name => name.toLowerCase().replace(/[^a-z0-9]/g, '');
const diffuseNames = new Set(['basecolor', 'basecolormap', 'basecolortexture', 'albedo',
  'diffuse', 'diffusemap', 'diffusetex', 'charactersdiffuse', 'basetex']);
const normalNames = new Set(['normal', 'normalmap', 'normaltexture', 'normaltex']);

function inspect(row, shadow) {
  const info = row.material, surface = info.surface || {};
  const findings = [], features = [], bindings = {};
  const finding = (code, level, label) => findings.push({code, level, label});
  if (row.rim_shell) {
    finding('rim-shell', 'intentional', 'Viewport suppresses the Unreal rim shell');
    return {findings, features, bindings};
  }
  if (row.empty_slot) {
    finding('empty-cooked-slot', 'intentional', 'Cooked mesh explicitly has no material in this slot');
    return {findings, features, bindings};
  }
  if (row.read_error) {
    finding('unresolved-material', 'missing', 'Rendered slot has no readable cooked material binding');
    return {findings, features, bindings};
  }
  const shader = surface.shader_master || surface.parent || '';
  const textures = new Map(Object.entries(info.textures || {}).map(([name, path]) => [canonical(name), path]));
  const names = [...textures.keys()];
  const roles = textureRoles(info), detail = characterSurfaceDetails(info, roles);
  const cosmic = cosmicSurface(info), opacityMap = previewOpacityMap(info, roles), translucent = translucentPreview(info);
  const shade = galleryShade(info);
  const material = new THREE.MeshStandardMaterial();
  applySurface(material, info);
  applyEyeOverlay(material, info);
  const {opacity, transparent} = material;
  const eyeHeight = Boolean(material.userData.eyeShadowHeight);
  const eyeShadow = eyeShadowLayer(info);
  material.dispose();
  if (surface.preview_omitted) {
    const disabled = surface.preview_omitted === 'Disabled game effect';
    finding(disabled ? 'disabled-effect' : 'animated-effect', disabled ? 'intentional' : 'unsupported',
      disabled ? 'Game material explicitly disables this effect' : 'Viewer omits the animated material graph');
    return {findings, features, bindings, opacity};
  }
  const dye = info.textures?.DyeingTexture && !info.inherited_textures?.DyeingTexture;
  for (const [label, path] of Object.entries({
    colour: info.eye_preview ? roles.sclera : roles.basecolor,
    'dye mask': dye ? info.textures.DyeingTexture : null,
    iris: info.eye_preview ? roles.iris : null,
    emission: roles.emissive, opacity: opacityMap.path, normal: detail.normal, orm: detail.orm,
    'hair shadow': shadow?.path, anisotropy: detail.anisotropy, 'strand noise': detail.noise,
    'specular shift': detail.shift, 'extra specular': shade?.specular ? detail.specular : null,
  })) {
    if (path) bindings[label] = path;
  }
  if (info.eye_preview) features.push('composited eye');
  if (info.eye_emission && !roles.emissive) features.push('authored iris emission');
  if (cosmic) features.push('cosmic');
  for (const [name, path] of Object.entries(translucent?.maps || {})) bindings[`effect ${name}`] = path;
  if (translucent?.capeMask) features.push('cape mask');
  if (translucent?.maps.flow) features.push('animated flow');
  if (translucent?.sequence) features.push('flipbook');
  if (translucent?.optics) features.push('glass optics');
  if (translucent?.kind) features.push(translucent.kind);
  if (detail.hair) features.push('hair');
  if (shade?.glassOpacity !== undefined) features.push('thin glass');
  if (eyeShadow) features.push('procedural eye shadow');
  if (dye) features.push('dye');
  if (transparent) features.push('translucent');

  if ((textures.has('irisbasecolorleft') || textures.has('irisbasecolorright')) && !info.eye_preview) {
    finding('separate-irises-unbound', 'unsupported', 'Separate left and right iris inputs need a side-aware eye preview');
  }
  if (eyeShadow && !opacityMap.path) {
    finding('eye-shadow-approximation', 'review', eyeHeight
      ? 'Eye shadow previews the authored height controls using the mesh UVs'
      : 'Eye shadow uses a uniform opacity across the mesh');
  }
  if (!bindings.colour && !row.gltf_base && names.some(name => diffuseNames.has(name))) {
    finding('missing-colour', 'missing', 'Authored colour input has no preview binding');
  }
  if (transparent && opacity > 0 && names.some(name => !name.startsWith('dissolve'))
      && !Object.keys(bindings).length && !row.gltf_base && !eyeShadow) {
    finding('translucent-inputs-unbound', 'unsupported', 'Textured translucent graph reaches the viewer with no texture bindings');
  }
  if (!detail.normal && bindings.colour && surfaceScalar(info, 'normalintensity') !== 0 && names.some(name => normalNames.has(name))) {
    finding('normal-unbound', 'review', 'Authored normal input stays unused in the viewport');
  }
  if (roles.specular && (!detail.specular || !shade?.specular)) {
    finding('specular-unbound', 'review', 'Authored specular texture has no active extra lobe in Hero Gallery');
  }
  if (textures.has('shadowcoloruv1') && row.geometry.some(layout => !layout.includes('TEXCOORD_1'))) {
    finding('hair-uv1', 'review', 'A mesh section lacks the UV set requested by its hair shadow');
  }
  if (transparent && opacity >= .999 && !opacityMap.path && shade?.glassOpacity === undefined
      && !cosmic && surfaceScalar(info, 'heighttotalopacity') === undefined && bindings.colour) {
    finding('alpha-unresolved', 'review', 'Translucency relies on colour texture alpha or graph logic');
  }
  const cubes = Object.entries(info.texture_classes || {}).filter(([, type]) => type === 'TextureCube').map(([name]) => canonical(name));
  const approximateReflection = cubes.includes('fakereflection') &&
    (bindings['effect reflection'] || (opacityMap.role === 'highlight' && bindings.opacity));
  if (approximateReflection) {
    finding('reflection-approximation', 'review', 'Glass reflection uses the authored 2D texture or eye highlight mask in the preview');
  }
  if (cubes.some(name => !(name === 'fakereflection' && approximateReflection) &&
      !(name === 'icecubemap' && surfaceScalar(info, 'icecubemapstrength') === 0))) {
    finding('material-cubemap', 'review', 'Material-specific cubemap is absent from the preview bindings');
  }
  if (cosmic) {
    finding('cosmic-approximation', 'review', 'Cosmic preview approximates the Unreal projection, refraction and layered star effects');
  } else if (translucent?.kind) {
    finding('procedural-approximation', 'review', 'Procedural preview uses authored inputs with simplified Unreal layer blending');
  } else if (translucent?.maps.flow) {
    finding('flow-approximation', 'review', 'Animated flow uses the authored inputs with simplified Unreal layer blending');
  } else if (/(?:scroll|flipbook|uvspeed|flow|worlduv)/i.test(names.join(' ')) && /translucent|additive/i.test(surface.blend_mode || '')) {
    finding('procedural-uv', 'review', 'Translucent graph contains UV motion inputs that require visual review');
  }
  if (!surface.blend_mode) {
    finding('unknown-surface', 'review', 'Cooked material exposes no verified surface mode');
  }
  return {bindings, findings, features, opacity, shader};
}

export function probeMaterials(rows) {
  const meshes = new Map();
  for (const row of rows) {
    if (!meshes.has(row.mesh)) meshes.set(row.mesh, {});
    meshes.get(row.mesh)[row.index] = {...row.material, slot_name: row.slot, mesh_game_rel: row.mesh};
  }
  const shadows = new Map([...meshes].map(([mesh, materials]) => [mesh, hairShadowSources(materials)]));
  return rows.map(row => inspect(row, shadows.get(row.mesh).get(String(row.index))));
}
