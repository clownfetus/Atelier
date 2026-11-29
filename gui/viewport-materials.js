import * as THREE from 'three';

const aliases = {
  basecolor:['basecolor','base','diffuse','albedo','basecolormap','basecolortexture','diffusemap'],
  emissive:['emissive','emissivemap','emission','emissivetexture','emissivecolor'],
  opacity:['opacity','opacitymap','opacitymask','opacitytexture','alphamap','alphamask'],
  normal:['normal','normalmap','normaltexture','normaltex','base_normal','basenormal','n'],
  ao:['shadowcoloruv1'],
  specular:['speculartexture','specularmap'],
  anisotropy:['anisotropybrightness'],
  anisotropy_noise:['anisotropynoise'],
  anisotropy_rotation:['specularshift'],
  highlight:['highlightmask'],
  orm:['orm','ormmap','rma','rmamap','arm','mra','roughnessmetallic','metallicroughness','metallicmap','roughnessmap','maskmap','m','s'],
};

const pathSuffixRoles = {
  normal: /(?:^|_)(?:n|normal)$/i,
  orm: /(?:^|_)(?:m|orm|rma|arm|mra)$/i,
};

const canonical = name => name.toLowerCase().replace(/[^a-z0-9]/g, '');

export function surfaceScalar(info, name) {
  for (const rows of [info.scalars, info.inherited_scalars]) {
    const value = rows?.find(row => canonical(row.name) === name)?.value;
    if (Number.isFinite(value)) return value;
  }
  return undefined;
}

function surfaceColour(info, name) {
  for (const rows of [info.colors, info.inherited_colors]) {
    const value = rows?.find(row => canonical(row.name) === name)?.rgba;
    if (value?.length >= 3 && value.every(Number.isFinite)) return value;
  }
  return undefined;
}

export function cosmicSurface(info) {
  const textures = new Map(Object.entries(info.textures || {}).map(([name, path]) => [canonical(name), path]));
  const galaxy = textures.get('xktex2');
  const baseParam = ['charactersdiffuse', 'basetex', 'bgtex'].find(name => textures.get(name));
  const base = textures.get(baseParam);
  // These authored inputs are shared by the starry body, cloak and jewellery graphs.
  if (!galaxy || !textures.get('xktexmask') || !base) return null;
  return {base, baseParam, galaxy, cloak: baseParam === 'basetex' && Boolean(base) && /translucent/i.test(info.surface?.blend_mode || '')};
}

export function translucentPreview(info) {
  const surface = info.surface || {};
  if (surface.preview_omitted || !/translucent|additive|alphacomposite/i.test(surface.blend_mode || '')) return null;
  const textures = new Map(Object.entries(info.textures || {}).map(([name, path]) => [canonical(name), path]));
  const scalar = name => surfaceScalar(info, name);
  const colour = (name, fallback) => surfaceColour(info, name) || fallback;
  const master = surface.shader_master || surface.parent || '';
  // The two-sided flow cloak and the colour-textured cape expose different masks.
  const cloak = textures.has('1tex') && textures.has('colortex') && textures.has('colorflowtex');
  const capeMask = textures.get('capemask');
  const glass = /glass(?:_|$)/i.test(master) && !/eyes?_?highlight/i.test(master);
  const matcap = glass && textures.get('matcaptex');
  const reflection = glass && textures.get('fakereflection2d');
  const optics = Boolean(matcap || reflection);
  const columns = scalar('usequences'), rows = scalar('vsequences');
  const flipbook = [columns, rows].every(value => Number.isInteger(value) && value >= 1 && value <= 64)
    && textures.get('sequencestex');
  const flow = cloak ? textures.get('colorflowtex') : (capeMask || glass) && scalar('flownoiseswitch') !== 0 && textures.get('fxflowtex');
  if (!cloak && !capeMask && !flow && !optics && !flipbook) return null;
  const opaqueTint = colour('color2', [0, .08, .10]);
  const brightTint = colour('color1', [0, .7, .43]);
  const fireTint = colour('step1color', [1, .34, .06]);
  const fireHot = colour('step2color', [1, .86, .43]);
  const flowUV = colour('flowtexuvtile', cloak ? [1.5, 1.5, 0, -.2] : [1, 1, 0, -.12]);
  return {
    cloak, capeMask: cloak ? textures.get('1tex') : capeMask, optics,
    opacity: cloak ? .25 + .45 * THREE.MathUtils.clamp(scalar('alpha') ?? .5, 0, 1) : undefined,
    normal: cloak ? textures.get('nmtex02') : undefined,
    flowUV, flowTint: colour('fxflownoisecolor', brightTint),
    flowAmount: THREE.MathUtils.clamp((cloak ? scalar('colorflow') : scalar('fxflownoisestrength')) ?? .12, 0, 1),
    opaqueTint, brightTint,
    glass: [scalar('reflectionintensity') ?? .65, scalar('opacityrimrange') ?? 1.5, scalar('fakereflectionrotate') ?? 0],
    glassTint: colour('reflectiontint01', [1, 1, 1]),
    highlightTint: colour('fakehighlightcolor', colour('highlighttint', [1, 1, 1])),
    sequence: flipbook ? [columns, rows, Math.max(0, scalar('bpplayspeed') ?? 1), scalar('sequencestexstrength') ?? 1] : null,
    fireOnly: Boolean(flipbook && !glass && !textures.has('basecolor') && !textures.has('opacitymask')),
    fireUV: [...colour('uvsbasetexture', [1, 1]).slice(0, 2), ...colour('uvoffsetrbasetexture', [0, 0]).slice(0, 2)],
    fireTint, fireHot,
    params: {flow: cloak ? 'colorflowtex' : 'fxflowtex', flowMask: cloak ? 'colortex' : 'fxflowmask',
      flowNoise: 'fxflownoisemask', flipbook: 'sequencestex',
      flipbookMask: textures.get('fxlobbymask') ? 'fxlobbymask' : 'dissolve01',
      matcap: 'matcaptex', reflection: 'fakereflection2d', highlight: 'highlightmask'},
    maps: Object.fromEntries(Object.entries({
      flow, flowMask: cloak ? textures.get('colortex') : flow && textures.get('fxflowmask'),
      flowNoise: flow && !cloak && textures.get('fxflownoisemask'),
      flipbook, flipbookMask: flipbook && (textures.get('fxlobbymask') || textures.get('dissolve01')),
      matcap, reflection, highlight: optics && textures.get('highlightmask'),
    }).filter(([, path]) => path)),
  };
}

export function translucentTextureSlot(name) { return `translucent:${name}`; }

export function characterSurfaceDetails(info, roles = textureRoles(info)) {
  const hair = hairTextureRoles(info, roles);
  if (hair.normal || hair.ao || usesHairMaster(info)) return {hair: true, normal: hair.normal,
    anisotropy: roles.anisotropy, noise: roles.anisotropy_noise, shift: roles.anisotropy_rotation};
  const master = info.surface?.shader_master || info.surface?.parent || '';
  const cape = translucentPreview(info);
  if (cape?.capeMask) return {normal: cape.normal || roles.normal};
  if (/(?:^|_)glass(?:_|$)/i.test(master)) return {normal: roles.normal};
  const cosmicBody = cosmicSurface(info)?.base && /starrybody/i.test(master);
  if (!(cosmicBody || /(?:^|_)(?:skin|body|fluff)(?:_|$)/i.test(master)) || /translucent|additive/i.test(info.surface?.blend_mode || '')) return {};
  const explicitOrm = Object.entries(info.textures || {}).find(([param]) => /^(?:orm|ormmap|ormtexture|arm)$/.test(canonical(param)))?.[1];
  const orm = explicitOrm && explicitOrm !== roles.opacity && !/(?:^|\/)T_Common_(?:Linear)?Black$/i.test(explicitOrm) ? explicitOrm : null;
  return {normal: roles.normal, orm, specular: roles.specular};
}

export function applyPreviewOrm(material, texture, info) {
  material.roughnessMap = material.metalnessMap = texture;
  if (!material.aoMap?.userData.hairDetail) material.aoMap = texture;
  material.roughness = 1;
  const metallic = surfaceScalar(info, 'metallic') ?? surfaceScalar(info, 'metailic') ?? 1;
  material.metalness = THREE.MathUtils.clamp(metallic, 0, 1);
}

function usesHairMaster(info) {
  if (/(?:^|_)hair(?:_|$)/i.test(info.surface?.shader_master || info.surface?.parent || '')) return true;
  const names = Object.keys(info.textures || {}).map(canonical);
  const shadow = names.includes('shadowcoloruv1');
  const strands = ['anisotropybrightness', 'anisotropynoise', 'specularshift'].some(name => names.includes(name));
  return isHairSlot(info) ? shadow || strands : shadow && strands;
}

export function isHairSlot(info) {
  return /(?:^|_)hair(?:_|\d|$)/i.test(info.slot_name || String(info.game_rel || '').split('/').pop());
}

export function eyeShadowLayer(info) {
  const name = info.slot_name || info.game_rel || '';
  const master = info.surface?.shader_master || info.surface?.parent || '';
  const textures = textureRoles(info);
  return /(?:^|_)fakeeyeshadow(?:_|$)/i.test(master) || /(?:^|_)eyes?_?shadow(?:_|$)/i.test(name) || Boolean(textures.opacity &&
    /(?:^|\/)T_Common_White$/i.test(textures.basecolor || '') && /_eyes?(?:_|\d)/i.test(textures.opacity));
}

export function previewOpacityMap(info, roles = textureRoles(info)) {
  const master = info.surface?.shader_master || info.surface?.parent || '';
  const eyeHighlight = /eyes?_?highlight/i.test(master) && surfaceScalar(info, 'opacityhighlight') !== undefined;
  if (eyeHighlight && roles.highlight) return {path: roles.highlight, role: 'highlight'};
  if (roles.opacity) return {path: roles.opacity, role: 'opacity'};
  const cape = translucentPreview(info);
  return {path: cape?.capeMask, role: 'opacity', param: cape?.cloak ? '1tex' : 'capemask'};
}

export function applyEyeOverlay(material, info) {
  if (!material.transparent) return;
  if (eyeShadowLayer(info)) {
    material.color.setHex(0x0b0710);
    const heightOpacity = surfaceScalar(info, 'heighttotalopacity');
    // The procedural height fade has no texture. Represent its coverage with a soft tint.
    material.opacity = heightOpacity === undefined ? (info.surface?.opacity ?? 1) * .48 : THREE.MathUtils.clamp(heightOpacity, 0, 1) * .25;
  } else if (previewOpacityMap(info).role === 'highlight') {
    material.color.setHex(0xfcf8ff);
    material.opacity = THREE.MathUtils.clamp(surfaceScalar(info, 'opacityhighlight'), 0, 1);
  }
}

export function textureRoles(info) {
  const roles = {...info.texture_roles};
  const entries = Object.entries(info.textures || {});
  const hair = usesHairMaster(info);
  for (const [name,path] of entries) {
    const canon = canonical(name);
    for (const [role,names] of Object.entries(aliases)) if (!roles[role] && names.includes(canon)) roles[role]=path;
  }
  const cosmic = cosmicSurface(info);
  if (cosmic?.base && !roles.basecolor) roles.basecolor = cosmic.base;
  if (cosmic && !roles.emissive) roles.emissive = cosmic.galaxy;
  for (const [,path] of entries) {
    if (!path) continue;
    const base = String(path).replace(/\\/g, '/').split('/').pop() || '';
    for (const [role, pattern] of Object.entries(pathSuffixRoles)) {
      if (role === 'orm' && hair && /_m$/i.test(base)) continue;
      if (!roles[role] && path !== roles.opacity && pattern.test(base)) roles[role] = path;
    }
  }
  return roles;
}

export function hairTextureRoles(info, roles) {
  if (!usesHairMaster(info)) return {};
  const shadow = Object.entries(info.textures || {}).find(([name]) => canonical(name) === 'shadowcoloruv1')?.[1];
  return {normal: (roles || textureRoles(info)).normal, ao: shadow};
}

export function hairShadowSources(materials) {
  const sources = new Map(), pairs = new Map(), pending = [];
  for (const [name, info] of Object.entries(materials)) {
    const roles = textureRoles(info);
    const path = hairTextureRoles(info, roles).ao;
    const urls = info.texture_urls;
    const colour = urls?.basecolor || roles.basecolor;
    const opacity = urls?.opacity || roles.opacity;
    const key = colour && opacity && JSON.stringify([info.mesh_game_rel, colour, opacity]);
    if (path) {
      const source = {path, url: urls?.ao, version: info.tex_ver?.[path]};
      sources.set(name, source);
      if (key && /masked/i.test(info.surface?.blend_mode || '')) {
        const previous = pairs.get(key);
        if (!pairs.has(key)) pairs.set(key, source);
        else if (previous && (previous.path !== path || previous.url !== source.url)) pairs.set(key, null);
      }
    } else if (key && !info.hidden && /translucent/i.test(info.surface?.blend_mode || '')) {
      pending.push([name, key]);
    }
  }
  // Matching colour and opacity maps on the same mesh identify companion strands.
  // A hair section with its own shadow input always keeps it.
  for (const [name, key] of pending) {
    const source = pairs.get(key);
    if (source) sources.set(name, source);
  }
  return sources;
}

export function hasShadowUV(geometry) {
  const uv = geometry.getAttribute('uv1');
  if (!uv) return false;
  const u = uv.getX(0), v = uv.getY(0);
  for (let i = 1; i < uv.count; i++) {
    if (uv.getX(i) !== u || uv.getY(i) !== v) return true;
  }
  return false;
}

export function applyHairShadowShader(shader, material) {
  if (!material.aoMap?.userData.hairDetail) return;
  // Three provides the sampler and secondary UV through its AO slot. The game's
  // RGB shadow colour modulates the diffuse input, including under direct light.
  const colour = material.userData.hasShadowUV === false
    ? 'textureLod(aoMap, vec2(0.5), 16.0).rgb' // Blend the whole map for cards with dummy UV1.
    : 'texture2D(aoMap, vAoMapUv).rgb';
  shader.fragmentShader = shader.fragmentShader
    .replace('#include <aomap_fragment>', '')
    .replace('#include <color_fragment>', `#include <color_fragment>\n#ifdef USE_AOMAP\ndiffuseColor.rgb *= ${colour};\n#endif`);
}

export function hairShadowShaderKey(material) {
  return material.aoMap?.userData.hairDetail ? (material.userData.hasShadowUV === false ? 'hair-shadow-average' : 'hair-shadow-uv') : '';
}

export function preparePreviewTexture(texture, slot, renderer) {
  if (slot === 'normalMap') {
    // Rivals can ship BC5 with no blue channel. Use Three's packed RG normal
    // path to reconstruct positive Z after filtering, including lower mips.
    const {width, height} = texture.image;
    const canvas = document.createElement('canvas');
    canvas.width = width; canvas.height = height;
    const context = canvas.getContext('2d', {willReadFrequently: true});
    context.drawImage(texture.image, 0, 0);
    const rgba = context.getImageData(0, 0, width, height).data;
    const rg = new Uint8Array(width * height * 2);
    for (let i = 0, j = 0; i < rgba.length; i += 4, j += 2) {
      rg[j] = rgba[i]; rg[j + 1] = rgba[i + 1];
    }
    texture.dispose();
    texture = new THREE.DataTexture(rg, width, height, THREE.RGFormat);
    texture.generateMipmaps = true;
    texture.minFilter = THREE.LinearMipmapLinearFilter;
    texture.magFilter = THREE.LinearFilter;
  }
  const usesColour = ['map', 'emissiveMap', 'aoMap', 'gallerySpecularMap', translucentTextureSlot('matcap'),
    translucentTextureSlot('reflection')].includes(slot);
  texture.colorSpace = usesColour ? THREE.SRGBColorSpace : THREE.NoColorSpace;
  if (slot === translucentTextureSlot('flipbook')) {
    // Atlas mip levels can mix adjacent frames even if the UV stays in the tile.
    texture.generateMipmaps = false;
    texture.minFilter = THREE.LinearFilter;
  }
  if (slot === 'aoMap') texture.userData.hairDetail = true;
  if (['normalMap', 'roughnessMap', 'gallerySpecularMap', 'aoMap'].includes(slot)) texture.userData.surfaceDetail = true;
  texture.channel = slot === 'aoMap' ? 1 : 0;
  texture.flipY = false;
  texture.wrapS = texture.wrapT = THREE.RepeatWrapping;
  if (renderer) texture.anisotropy = renderer.capabilities.getMaxAnisotropy();
  texture.needsUpdate = true;
  return texture;
}

export function emissiveColorIndex(colors = []) {
  colors = colors || [];
  // BaseGlowColor is a different effect on skin materials. The emissive mask
  // uses EmissiveColor even when the unrelated glow colour is listed first.
  const exact = colors.findIndex(color => /^emissive(?:color|tint)$/i.test((color.name || '').replace(/[^a-z0-9]/gi, '')));
  if (exact >= 0) return exact;
  const emissive = colors.findIndex(color => /emiss/i.test(color.name || ''));
  return emissive >= 0 ? emissive : colors.findIndex(color => /glow/i.test(color.name || ''));
}

export function applyEmissive(material, info, rgb) {
  material.emissive.setHex(0x000000);
  material.emissiveIntensity = 0;
  delete material.userData.cosmicUV;
  if (!material.emissiveMap) return;
  const cosmic = cosmicSurface(info);
  if (cosmic && textureRoles(info).emissive === cosmic.galaxy) {
    const tint = surfaceColour(info, 'xktex2refcolor') || [1, 1, 1];
    const peak = Math.max(.001, ...tint.slice(0, 3));
    material.emissive.setRGB(...tint.slice(0, 3).map(value => .45 + .55 * Math.max(0, value) / peak));
    material.emissiveIntensity = THREE.MathUtils.clamp(surfaceScalar(info, 'starlghtpower') ?? 1, 0, 5);
    const uv = surfaceColour(info, 'xktex2uv');
    material.userData.cosmicUV = uv?.length >= 4 ? uv.slice(0, 4) : [1, 1, 0, 0];
    return;
  }
  const color = rgb ?? info.colors?.[emissiveColorIndex(info.colors)]?.rgba ??
    info.inherited_colors?.[emissiveColorIndex(info.inherited_colors)]?.rgba ?? [1, 1, 1];
  material.emissive.setRGB(...color.slice(0, 3).map(value => Math.max(0, value)), THREE.LinearSRGBColorSpace);
  const scalar = info.scalars?.find(scalar => /^emissivestrength$/i.test((scalar.name || '').replace(/[^a-z0-9]/gi, '')))
    ?? info.scalars?.find(scalar => /emiss.*stre|glow.*stre/i.test(scalar.name || ''));
  const strength = scalar?.value ?? surfaceScalar(info, 'emissivestrength');
  // Zero disables emission. A minimum brightness turns unused skin masks into
  // white tattoos, and also brightens effects authored with a small strength.
  material.emissiveIntensity = Number.isFinite(strength) ? Math.max(0, strength) : 1;
}

export function applySurface(material, info) {
  const details = characterSurfaceDetails(info);
  material.translucency = translucentPreview(info);
  material.userData.hairSurface = Boolean(details.hair);
  const surface=info.surface;
  if (!surface) return;
  material.transparent=/translucent|additive|alphacomposite/i.test(surface.blend_mode || '');
  material.opacity=surface.opacity ?? 1;
  if (material.translucency?.opacity !== undefined) material.opacity *= material.translucency.opacity;
  if (cosmicSurface(info)?.cloak) material.opacity *= THREE.MathUtils.clamp(surfaceScalar(info, 'overallalpha') ?? 1, 0, 1);
  material.alphaTest=/masked/i.test(surface.blend_mode || '') ? surface.mask_clip ?? .3333 : 0;
  material.depthWrite=!material.transparent;
  material.side=surface.two_sided ? THREE.DoubleSide : THREE.FrontSide;
  material.blending=/additive/i.test(surface.blend_mode || '') ? THREE.AdditiveBlending : THREE.NormalBlending;
  if (details.normal) {
    const strength = surfaceScalar(info, 'normalintensity');
    const scale = Number.isFinite(strength) ? Math.max(0, strength) : 1;
    material.normalScale.set(scale, -scale); // DirectX green channel convention
  }
  material.needsUpdate=true;
}
