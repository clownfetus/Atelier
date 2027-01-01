// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import * as THREE from 'three';
import { flowRibbonPreview } from './viewport-ribbon.js';

// Keep the iris coverage mask, colour atlas and interactive edits at one resolution.
export const eyePreviewSize = 1024;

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
const arcanaBodyMaterial = /^Characters\/1018\/1018801\/Materials\/(?:Lobby\/)?MI_1018801_Body$/i;
const odinforceCape = /^Characters\/1028\/1028502\/Materials\/(?:Lobby\/)?MI_1028502_Equip_05$/i;
const queenInBlackCape = /^Characters\/1024\/1024303\/Materials\/(?:Lobby\/)?MI_1024303_Equip_05$/i;
const empressGlowColours = {
  m_1024301_starrybody_fx: 'blackholeglowcolor01',
  m_1024301_starrycloak_fx: 'innercolor',
  m_1024301_jewelry_fx: 'color',
};
const infinitySkinShader = /^M_1011800_(?:10112_)?Skin$/i;
const gummySkinMaterial = /^Characters\/1035\/(103530[245])\/Materials\/(?:Lobby\/)?MI_\1_(?:Body|Equip_0[34])$/i;
const gummyGlassMaterial = /^Characters\/1035\/(103530[245])\/Materials\/(?:Lobby\/)?MI_\1_Equip_06$/i;
const rebornVenomShoulder = /^VFX\/Materials\/Characters\/1035\/1035301\/(?:Materials\/)?MI_Fire_30_00[245]$/i;

function cosmicFoxMedallion(master, path) {
  return /^M_1060302_BlackHole$/i.test(master) &&
    /^Characters\/1060\/1060302\/Materials\/MI_10600_1060302_BlackHole_0[123]$/i.test(path);
}
const torchHeatShader = /^M_1017(?:001_(?:Body_FX|Skin)|102_Body|500_Body_FX)$/i;
const sunnySizzlerHair = /^Characters\/1017\/1017502\/Materials\/Lobby\/MI_1017502_Hair_01$/i;
const chronalTorchSuit = /^Characters\/1017\/(101700[245])\/Materials\/MI_\1_Equip_0[1-3]$/i;
const chronalTorchCrystal = /^Characters\/1017\/(101700[245])\/Materials\/(?:(Lobby)\/)?MI_\1_Glass$/i;

export function usesTorchHeat(master, materialPath) {
  return torchHeatShader.test(master) || (/^M_1017001_Hair$/i.test(master) && sunnySizzlerHair.test(materialPath));
}

// The gameplay mesh merges the ten gems. The positions and colours below
// pair its bind pose with the individual Lobby meshes and their Gra_DownColor.
const yggrootGems = [
  [[ .560, 1.966,  .248], [0, 1.7, 1.69397]],
  [[ .275, 2.193,  .313], [.59238, .03347, .76562]],
  [[-.294, 2.193,  .298], [.44426, .89062, .1935]],
  [[-.597, 1.966,  .213], [.94271, .02638, 0]],
  [[-.161, 1.623,  .338], [.04201, .30940, .31424]],
  [[ .329, 2.325, -.358], [.94965, .66054, .24052]],
  [[ .002, 2.425, -.390], [.99479, .68370, .62738]],
  [[-.267, 2.293, -.463], [.14408, .33854, .06505]],
  [[ .041, 2.044, -.487], [.23391, .47754, .72049]],
  [[ .201, 1.682, -.255], [1, .36036, 0]],
];
const yggrootGemSlot = /^MI_1027301_Gem_Merge01$/i;
const runeColumns = 4, runeRows = 3, runeTile = 132, runePadding = 2;
const runeSize = runeTile - 2 * runePadding;

export function applyYggrootGemColours(geometry, gameRel, slot) {
  if (!/^Characters\/1027\/1027301\/Meshes\/SK_1027_1027301$/i.test(gameRel) ||
      !yggrootGemSlot.test(slot)) return false;
  const positions = geometry.getAttribute('position'), uv = geometry.getAttribute('uv');
  if (!positions?.count || uv?.count !== positions.count) return false;
  const colours = new Float32Array(positions.count * 3);
  const runeUV = new Float32Array(positions.count * 2);
  for (let vertex = 0; vertex < positions.count; vertex++) {
    const x = positions.getX(vertex), y = positions.getY(vertex), z = positions.getZ(vertex);
    let nearest = -1, distanceSquared = .15 ** 2;
    for (const [index, [[cx, cy, cz]]] of yggrootGems.entries()) {
      const candidate = (x - cx) ** 2 + (y - cy) ** 2 + (z - cz) ** 2;
      if (candidate >= distanceSquared) continue;
      distanceSquared = candidate;
      nearest = index;
    }
    // A replacement mesh can use the same slot without the original layout.
    if (nearest < 0) return false;
    colours.set(yggrootGems[nearest][1], vertex * 3);
    const u = runePadding + THREE.MathUtils.clamp(uv.getX(vertex), 0, 1) * runeSize;
    const v = runePadding + THREE.MathUtils.clamp(uv.getY(vertex), 0, 1) * runeSize;
    runeUV[vertex * 2] = (nearest % runeColumns + u / runeTile) / runeColumns;
    runeUV[vertex * 2 + 1] = (Math.floor(nearest / runeColumns) + v / runeTile) / runeRows;
  }
  geometry.setAttribute('color', new THREE.BufferAttribute(colours, 3));
  geometry.setAttribute('atelierRuneUV', new THREE.BufferAttribute(runeUV, 2));
  return true;
}

export async function loadYggrootRuneAtlas(loadTexture) {
  const canvas = document.createElement('canvas');
  canvas.width = runeTile * runeColumns;
  canvas.height = runeTile * runeRows;
  const context = canvas.getContext('2d');
  if (!context) throw new Error('Could not create a texture for the gem runes.');
  for (const index of yggrootGems.keys()) {
    const suffix = String(index + 1).padStart(3, '0');
    const path = `VFX/Textures/Characters/1027/T_1027_61_${suffix}_D`;
    const texture = await loadTexture(`/api/texture_png?game_rel=${encodeURIComponent(path)}&original=1&max_dim=${runeSize}`);
    try {
      context.drawImage(texture.image, index % runeColumns * runeTile + runePadding,
        Math.floor(index / runeColumns) * runeTile + runePadding, runeSize, runeSize);
    } finally {
      texture.dispose();
    }
  }
  return new THREE.CanvasTexture(canvas);
}

export function addArcanaForearmWeights(mesh, gameRel) {
  if (!mesh.isSkinnedMesh || !/^Characters\/1018\/1018801\/Meshes\/SK_1018_1018801(?:_Lobby)?$/i.test(gameRel) ||
      !/^MI_1018801_Body$/i.test(mesh.material.name)) return;
  const geometry = mesh.geometry;
  const indices = geometry.getAttribute('skinIndex'), weights = geometry.getAttribute('skinWeight');
  if (!indices || !weights) return;
  const forearm = mesh.skeleton.bones.map(bone => /^(?:lowerarm|hand|thumb|index|middle|ring|pinky)_/i.test(bone.name));
  const mask = new Float32Array(weights.count);
  const addWeights = (joints, influence) => {
    for (let vertex = 0; vertex < mask.length; vertex++) {
      for (let component = 0; component < 4; component++) {
        if (forearm[joints.getComponent(vertex, component)]) mask[vertex] += influence.getComponent(vertex, component);
      }
    }
  };
  addWeights(indices, weights);
  const extraJoints = geometry.getAttribute('joints_1'), extraWeights = geometry.getAttribute('weights_1');
  if (extraJoints && extraWeights) addWeights(extraJoints, extraWeights);
  geometry.setAttribute('atelierForearmWeight', new THREE.BufferAttribute(mask, 1));
}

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

const jellyPixelShader = /^M_(?:1047002|Common)_JellyPixel$/i;
const jeffVisorMaterial = /^Characters\/1047\/(104700[267])\/Materials?\/(?:Lobby\/)?MI_\1_Equip_01$/i;
const noobLobbyVisor = /^Characters\/1047\/1047002\/Materials\/Lobby\/MI_1047002_Equip_09_VFX$/i;
const skeleSaurusSkin = /^Characters\/1062\/1062302\/Materials\/(?:Lobby\/)?MI_1062302_(?:Body_0[1-3]|Leg_0[12])$/i;
const lunaCake = /^VFX\/Materials\/Characters\/1031\/Materials\/1031308\/MI_1031308_Cake_91_00[145]$/i;
const lunaCrystal = (master, path) => /^M_Common_Crystal$/i.test(master) &&
  /^Characters\/1031\/1031300\/Materials\/(?:Lobby\/)?MI_1031300_Equip_0[3-6]$/i.test(path);
const chaosPhoenixFabric = (master, path) => /^M_1054300_Body$/i.test(master) &&
  /^Characters\/1054\/1054300\/Materials\/(?:(?:Lobby|105471(?:_0)?)\/)?MI_1054300_Equip_02$/i.test(path);
const frozenDemonVisor = (master, path) => /^M_SimpleGlass$/i.test(master) &&
  /^Characters\/1029\/1029301\/Materials\/(?:Lobby\/)?MI_1029301_10290_Equip_05$/i.test(path);
const sunshineTankGlass = (master, path) => /^M_SimpleGlass$/i.test(master) &&
  /^Characters\/1023\/1023302\/Materials\/(?:Lobby\/)?MI_1023302_Armor_Equip_04$/i.test(path);
const rocketTailOrm = /^Characters\/1023\/1023001\/Textures\/T_1023001_Equip_03_ORM$/i;
const phoenixDemonShoulder = (master, path) => /^M_1029502_Equip$/i.test(master) &&
  /^Characters\/1029\/1029502\/Materials\/(?:Lobby\/)?MI_1029502_10290_Magik_Equip_01$/i.test(path);

const astralGunGlass = /^Characters\/1066\/1066300\/(?:Weapons\/Gun_[LR]\/Materials\/MI_WP_1066300_03|Materials\/MI_WP_1066300_LongGun_05)$/i;
const astralGalaxyCape = (master, path) => /^M_1066_Galaxy_Cape$/i.test(master) &&
  /^Characters\/1066\/1066300\/Materials\/(?:Lobby\/)?MI_1066300_Equip_05$/i.test(path);
const phoenixForceMesh = /^Characters\/1054\/(1054\d{3})\/Weapons\/PhoenixVFX\/Meshes\/SK_WP_\1_PhoenixVFX_Lobby$/i;

function forceColour(values) {
  const rgb = values.slice(0, 3);
  const peak = Math.max(1, ...rgb);
  return rgb.map(channel => Math.max(0, channel) / peak);
}

function proceduralTranslucency(master, textures, scalar, colour, effectPreview, materialPath, phoenixCostume) {
  const uv = name => {
    const values = colour(name, []);
    return [values[0] ?? 1, values[1] ?? 1, values[2] ?? 0, values[3] ?? 0];
  };
  const procedural = (kind, params, uniforms) => ({
    kind, params, uniforms,
    maps: Object.fromEntries(Object.entries(params).filter(([, param]) => textures.has(param))
      .map(([name, param]) => [name, textures.get(param)])),
  });
  if (/^M_1036301_Glass$/i.test(master) && astralGunGlass.test(materialPath) && textures.has('fxflowmask')) {
    const tint = colour('glassemissivecolor', [0, 0, 0]);
    return procedural('astralGunGlass', {astralGunMask: 'fxflowmask', astralGunFlow: 'fxflowtex'}, {
      atelierAstralGunMaskUV: uv('fxflowmaskuvtile'),
      atelierAstralGunFlowUV: uv('flowtexuvtile'),
      atelierAstralGunTint: tint.slice(0, 3),
      atelierAstralGunFlowTint: colour('fxflownoisecolor', tint).slice(0, 3),
      atelierAstralGunMaskPower: Math.max(.05, scalar('flowmaskpower') ?? 1),
      // Keep the glass readable over the blue pattern already painted on the barrels.
      atelierAstralGunOpacity: THREE.MathUtils.clamp(.28 * (scalar('flowmaskintensity') ?? 1), 0, .5),
      atelierAstralGunFlowStrength: Math.max(0, scalar('fxflownoisestrength') ?? 0),
    });
  }
  if (/^M_1039504_Weapon$/i.test(master) && textures.has('glowtex')) {
    const panel = colour('basecolor01', [0, .5, 1]).slice(0, 3);
    const peak = Math.max(1, ...panel);
    return procedural('thorHammerDisplay', {hammerDisplay: 'glowtex'}, {
      atelierHammerPanel: panel.map(channel => channel / peak),
      atelierHammerLettering: colour('glowcolor', panel).slice(0, 3),
      atelierHammerGlow: [scalar('glowmin') ?? .3, scalar('glowmax') ?? 1, 0],
    });
  }
  if (/^M_1014501_Equip$/i.test(master) &&
      /^Characters\/1014\/1014501\/Materials\/(?:Lobby\/)?MI_1014501_Equip$/i.test(materialPath) &&
      textures.has('1014501tex01') && textures.has('1014501tex02')) {
    const tint = colour('1014501color', [200, 10, 10]).slice(0, 3);
    const peak = Math.max(1, ...tint);
    const pattern = uv('1014501tex02uvr');
    const angle = THREE.MathUtils.degToRad(pattern[2]);
    const speed = colour('1014501tex02uvs', [0, 0, 0, 0]);
    return procedural('punisherVisor', {visorSweep: '1014501tex01', visorHex: '1014501tex02'}, {
      atelierPunisherVisorTint: tint.map(channel => channel / peak),
      atelierPunisherSweep: uv('1014501tex01uvr'),
      atelierPunisherHex: [...pattern.slice(0, 2), Math.cos(angle), Math.sin(angle)],
      atelierPunisherScroll: [speed[2], speed[3], 0],
      atelierPunisherLayers: [scalar('1014501tex01power') ?? 1, scalar('1014501tex01strength') ?? 1,
        scalar('1014501tex02power') ?? 2, scalar('1014501tex02strength') ?? 2],
    });
  }
  const blackQueen = phoenixCostume === '1054002' &&
    /^VFX\/Materials\/Characters\/1054\/Materials\/1054002\//i.test(materialPath);
  if (phoenixCostume && /^M_Phoenix_Body_1_001$/i.test(master) && textures.has('galaxytex1')) {
    const tint = colour('galaxytexcolor1', [1, .35, .05]);
    const cosmic = textures.has('startex3') && textures.has('galaxycolortex');
    // Black Queen's neutral liner washed out the lower flame. Use the red rim colour.
    const tail = blackQueen ? forceColour(colour('backrimcolor', tint)) : colour('linercolor01', tint).slice(0, 3);
    return procedural('phoenixForce', {
      forceSmoke: 'galaxytex1', forceMask: 'fresnelmasktex',
      forceStars: cosmic ? 'startex3' : 'startex1',
    }, {
      // Cosmic Spark's layered nebula graph reads green at the head and blue
      // at the tail in the standing preview. Preserve that gradient and its stars.
      atelierForceTint: cosmic ? [.41, .87, .52] : tint.slice(0, 3),
      atelierForceTail: cosmic ? [.085, .48, .85] : tail,
      atelierForceRim: colour('backrimcolor', tint).slice(0, 3),
      atelierForceStars: colour(cosmic ? 'startex3color' : 'startex1color', tint).slice(0, 3),
    });
  }
  if (phoenixCostume && (/^M_StdDiamond$/i.test(master) ||
      (/^M_1054(?:505)?_Fire_02$/i.test(master) && /FireHair/i.test(materialPath) && !textures.has('sequencestex')))) {
    // Her hair inherits the cosmic texture list with the star layer switched off.
    if (blackQueen && scalar('startex3size') === 0 && /FireHair/i.test(materialPath)) {
      return procedural('phoenixForceCrown', {}, {atelierForceTint: forceColour(colour('linercolor01', [1, .35, .05]))});
    }
    const tint = textures.has('startex3') ? [.45, .89, .81] : colour('shadecolor1', colour('linercolor01', [1, .35, .05]));
    return procedural('phoenixForceCrown', {}, {atelierForceTint: tint.slice(0, 3)});
  }
  if (jellyPixelShader.test(master) && textures.has('separationtex') &&
      (jeffVisorMaterial.test(materialPath) || noobLobbyVisor.test(materialPath))) {
    // The standing JellyPixel visors store the eyes and teeth in a separate RGBA layer.
    return procedural('jeffVisor', {visorFace: 'separationtex'}, {});
  }
  if (lunaCrystal(master, materialPath) && textures.has('rimline')) {
    return procedural('lunaCrystal', {crystalLines: 'rimline'}, {
      atelierCrystalRamp: colour('rampcolor1', [.6, .75, 1]).slice(0, 3),
      atelierCrystalLine: colour('linespeccolor', [0, .6, 1]).slice(0, 3),
      atelierCrystalEmission: Math.max(0, scalar('emissionweight') ?? .5),
    });
  }
  if (chaosPhoenixFabric(master, materialPath) && textures.has('galaxymasktex')) {
    return procedural('chaosPhoenixFabric', {chaosFabricMask: 'galaxymasktex'}, {});
  }
  if (phoenixDemonShoulder(master, materialPath) && textures.has('firetexabmask') && textures.has('meshedgemask')) {
    const [u, v] = uv('uvtilebase01');
    const speed = colour('uvspeedoffsetbase01', [0, .1]).slice(0, 2);
    return procedural('phoenixDemonShoulder', {
      phoenixFire: 'firetexabmask', phoenixEdge: 'meshedgemask', phoenixNoise: 'basetexture1',
    }, {
      atelierPhoenixUV: [u, v, ...speed],
      atelierPhoenixFire: colour('fxfirestep2color', [1, .27, 0]).slice(0, 3),
      atelierPhoenixEdge: colour('fresnelcolora', [5, 2.4, .34]).slice(0, 3),
    });
  }
  if (/^M_Common_Skin$/i.test(master) && skeleSaurusSkin.test(materialPath) && textures.has('fxflowmask') &&
      textures.has('fxflowtex') && scalar('flownoiseswitch') === 1) {
    return procedural('skeleSaurusGlow', {skeleMask: 'fxflowmask', skeleFlow: 'fxflowtex', skeleNoise: 'fxflownoisemask'}, {
      atelierSkeleMaskUV: uv('fxflowmaskuvtile'), atelierSkeleFlowUV: uv('flowtexuvtile'),
      atelierSkeleLight: colour('fxflownoisecolor', [0, 0, 0]).slice(0, 3),
      atelierSkeleStrength: Math.max(0, scalar('flownoiseintensity') ?? 0),
      atelierSkeleMaskPower: Math.max(.01, scalar('flowmaskpower') ?? 1),
    });
  }
  if (effectPreview === 'stdAdv' && master.toLowerCase() === 'm_stdadv') {
    const transform = name => {
      const [x, y, angle = 0] = uv(name);
      return [x, y, THREE.MathUtils.degToRad(angle)];
    };
    const movement = name => {
      const [x = 0, y = 0, u = 0, v = 0] = colour(name, []);
      return [x, y, u, v];
    };
    const step = (name, fallback) => [THREE.MathUtils.clamp(scalar(name) ?? fallback, 0, 1),
      Math.max(.01, scalar(name + 'smooth') ?? .15), THREE.MathUtils.clamp(scalar(name + 'alpha') ?? 1, 0, 1)];
    const tint = (name, fallback) => colour(name, fallback).slice(0, 3).map(value => Math.max(0, value));
    const lineTint = tint('linercolor01', [1, 1, 1]);
    const peak = Math.max(1, ...lineTint);
    const baseTint = tint('basecolor', lineTint.map(value => value / peak));
    const firstTint = tint('step1color', baseTint);
    return procedural('stdAdv', {
      advBase: 'basetexture1', advDetail: 'basetexture2', advMask: 'mask', advDetailMask: 'mask02',
      advWarp: 'basenoisetex01', advWarpMask: 'basenoisetex02',
      advDissolve: 'dissolve01', advDissolveNoise: 'dissolve01noisemasktex',
    }, {
      atelierAdvBaseUV: transform('uvtilebase01'), atelierAdvBaseMotion: movement('uvspeedoffsetbase01'),
      atelierAdvDetailUV: transform('uvtilebase02'), atelierAdvDetailMotion: movement('uvspeedoffsetbase02'),
      atelierAdvMaskUV: transform('uvtilingrmask'), atelierAdvMaskMotion: movement('uvsomask'),
      atelierAdvDetailMaskUV: transform('uvtilingrmask02'), atelierAdvDetailMaskMotion: movement('uvsomask02'),
      atelierAdvWarpUV: transform('base01noiseuvr'), atelierAdvWarpMotion: movement('base01noiseuvs'),
      atelierAdvWarpMaskUV: transform('base01noisemask2uvr'), atelierAdvWarpMaskMotion: movement('base01noisemask2uvs'),
      atelierAdvDissolveUV: transform('uvtilingrdissolve01'), atelierAdvDissolveMotion: movement('uvsodissolve01'),
      atelierAdvDissolveNoiseUV: transform('dissolve01noisemaskuvr'),
      atelierAdvDissolveNoiseMotion: movement('dissolve01noisemaskuvs'),
      atelierAdvLayer: [Math.max(.01, scalar('base01power') ?? 1), Math.max(0, scalar('base01strength') ?? 1),
        Math.max(.01, scalar('base02power') ?? 1), Math.max(0, scalar('base02strength') ?? 1)],
      atelierAdvWarp: [scalar('basenoise01strength') ?? 0, Math.max(.01, scalar('basenoise01power') ?? 1),
        scalar('dissolve01noisemaskstrength') ?? 0, scalar('shearuv') ?? 0],
      atelierAdvDissolve: [THREE.MathUtils.clamp(scalar('dissolve') ?? 0, 0, 1),
        Math.max(1, scalar('edgesharpness') ?? 5),
        THREE.MathUtils.clamp(scalar('uvdissolvedirmasklerp') ?? 1, 0, 1),
        2 * Math.PI * (scalar('uvdissolvedirrotator') ?? 0)],
      atelierAdvSurface: [THREE.MathUtils.clamp(scalar('alpha') ?? 1, 0, 1),
        Math.max(0, scalar('basecolorstrength') ?? .2), Math.max(0, scalar('emissivecolorstrength') ?? 1)],
      atelierAdvBaseTint: baseTint,
      atelierAdvFirstTint: firstTint,
      atelierAdvSecondTint: tint('step2color', firstTint),
      atelierAdvThirdTint: tint('step3color', firstTint),
      atelierAdvFirstStep: step('step1', 1), atelierAdvSecondStep: step('step2', 0), atelierAdvThirdStep: step('step3', 0),
    });
  }
  const ribbon = flowRibbonPreview(master, textures, scalar, colour, procedural);
  if (ribbon) return ribbon;
  if (usesTorchHeat(master, materialPath) && textures.has('0tex')) {
    // The standing Chronal suits expose their paint and emissive trim without the stock heat layer.
    if (/^M_1017001_Body_FX$/i.test(master) && chronalTorchSuit.test(materialPath)) return null;
    const strength = THREE.MathUtils.clamp((scalar('basestrength') ?? 0) / 7, 0, 1.6);
    const stockHead = /^Characters\/1017\/1017001\/Materials\/(?:Lobby\/)?MI_1017001_Head$/i.test(materialPath);
    const summerHair = sunnySizzlerHair.test(materialPath);
    return procedural('torchHeat', {torchCells: '0tex', torchNoise: 'fxbase01'}, {
      atelierTorchBase: colour('basecolor', [0, 0, 0]).slice(0, 3),
      atelierTorchRim: colour('colorfresnel', [0, 0, 0]).slice(0, 3),
      atelierTorchFlame: colour(summerHair ? '0basecolor02' : '0basecolor01', [1, .18522, .0152]).slice(0, 3),
      atelierTorchWarmth: summerHair ? .65 : stockHead ? .52 : 0,
      atelierTorchHeat: strength,
      atelierTorchPaint: /_Skin$/i.test(master) ? .72 : .48,
    });
  }
  if (infinitySkinShader.test(master) && textures.has('fxemissivemask')) {
    const [scaleX, scaleY] = uv('fxuvtilingremissive');
    const [speedX, speedY] = uv('fxuvsoemissive');
    const amount = Math.max(0, scalar('fxemissiveamount') ?? 0);
    return procedural('infinityHulk', {infinityCracks: 'fxemissivemask', infinityNoise: 'fxemissive'}, {
      atelierInfinityUV: [scaleX, scaleY, speedX, speedY],
      atelierInfinityTint: colour('fxemissivecolor0', [0, 0, 0]).slice(0, 3),
      atelierInfinityPower: Math.max(.05, scalar('fxemissivemaskpower') ?? 1),
      // Compress the game's HDR multiplier for the studio's exposure.
      atelierInfinityStrength: Math.min(5, .5 * Math.sqrt(amount)) * Math.max(0, scalar('fxemissivemaskstrength') ?? 1),
    });
  }
  if (/^M_Jelly$/i.test(master) && gummySkinMaterial.test(materialPath) && textures.has('matcaptex')) {
    const tint = colour('matcapcolor', [1, 1, 1]).slice(0, 3);
    const peak = Math.max(1, ...tint);
    return procedural('gummyJelly', {gummyMatcap: 'matcaptex'}, {
      atelierGummyTint: tint.map(value => Math.max(0, value) / peak),
      atelierGummyRim: colour('rimlightcolor', [0, 0, 0]).slice(0, 3),
      atelierGummyFresnel: Math.max(1, scalar('rimfresnelpower') ?? 3),
    });
  }
  const arcanaCape = /^m_1018801_cloak$/i.test(master);
  const astralCape = astralGalaxyCape(master, materialPath);
  if ((arcanaCape || astralCape || /^m_common_jellygalaxy$/i.test(master)) &&
      textures.has('galaxytex1') && textures.has('galaxytex2')) {
    const galaxyUV = (name, fallback) => {
      const [x, y, u, v] = uv(`${name}uvs`);
      const size = Math.sqrt(Math.max(.04, scalar(`${name}size`) ?? fallback));
      return [x / size, y / size, u, v];
    };
    const cloudTint = colour('galaxycolortexcolor1', [.41, .11, .55]).slice(0, 3);
    const hazeTint = colour('galaxycolortexcolor2', [0, .12, .6]).slice(0, 3);
    const starTint = colour('startex3color', [.27, .02, 2]).slice(0, 3);
    const constellationTint = colour('startex4color', [.2, .08, .3]).slice(0, 3);
    return procedural(astralCape ? 'astralCapeGalaxy' : 'jellyGalaxy', {
      galaxyCloud: 'galaxytex1', galaxyHaze: 'galaxytex2', galaxyCoverage: 'galaxymask',
      galaxyStars: 'startex3', galaxyConstellations: 'startex4',
      ...(arcanaCape || astralCape ? {liningColour: 'backbasecolor'} : {}),
    }, {
      atelierGalaxyCloudUV: galaxyUV('galaxytex1', .2), atelierGalaxyHazeUV: galaxyUV('galaxytex2', .225),
      atelierGalaxyStarUV: galaxyUV('startex3', .15), atelierGalaxyConstellationUV: galaxyUV('startex4', .1),
      atelierGalaxyCloudTint: cloudTint, atelierGalaxyHazeTint: hazeTint,
      atelierGalaxyStarTint: starTint, atelierGalaxyConstellationTint: constellationTint,
      // Keep the painted folds visible under the cape's brighter galaxy layers.
      atelierGalaxyIntensity: arcanaCape || astralCape ? .32 : 1,
      atelierGalaxyCloudPower: Math.max(.05, scalar('galaxytex1power') ?? 1),
      atelierGalaxyHazePower: Math.max(.05, scalar('galaxytex2power') ?? 3),
      ...(astralCape ? {
        atelierGalaxyLiningTint: colour('backbasetint', [1, 1, 1]).slice(0, 3),
        atelierGalaxyBackCloudTint: colour('galaxycolortexcolor1back', cloudTint).slice(0, 3),
        atelierGalaxyBackHazeTint: colour('galaxycolortexcolor2back', hazeTint).slice(0, 3),
        atelierGalaxyBackStarTint: colour('startex3colorback', starTint).slice(0, 3),
        atelierGalaxyBackConstellationTint: colour('startex4colorback', constellationTint).slice(0, 3),
      } : {}),
    });
  }
  if ((/^m_1022506_blackhole$/i.test(master) || cosmicFoxMedallion(master, materialPath)) && textures.has('cloudtex')) {
    return procedural('blackHolePaint', {blackHolePaint: 'cloudtex'}, {});
  }
  if (/^m_1025body_(?:1_00[12]|19_001)$/i.test(master)) {
    const galaxy = /_002$/i.test(master);
    const pigment = colour(galaxy ? 'galaxytexcolor2' : 'ceng01color', [.028, .030, .042]);
    return procedural('cloakVoid', {voidNoise: galaxy ? 'galaxytex1' : '01tex01', voidStars: galaxy ? 'startex3' : 'glowtex'}, {
      atelierVoidPigment: pigment.slice(0, 3),
      atelierVoidGlow: colour(galaxy ? 'galaxytexcolor1' : 'ceng02color', pigment).slice(0, 3),
      atelierVoidStarTint: colour(galaxy ? 'startex3color' : 'glowcolor', [0, 0, 0]).slice(0, 3),
      atelierVoidStarUV: uv('startex3uvs'),
    });
  }
  if (/^m_zombieskin_(?:18_002|19_004)$/i.test(master) && textures.has('maintex') && textures.has('masktex')) {
    return procedural('zombieCloak', {cloakCoverage: 'masktex', cloakSmoke: 'maintex'}, {
      atelierSmokeUV: uv('mainuvs'),
      atelierSmokeTint: colour('color', [.02, .02, .02]).slice(0, 3),
      atelierSmokeDetailTint: colour('maintexcolor', [.3, .3, .3]).slice(0, 3),
      atelierSmokeEdgeTint: colour('fadeedgecolor', [0, 0, 0]).slice(0, 3),
      atelierSmokePower: Math.max(.05, scalar('mainpower') ?? 1),
      atelierSmokeOpacity: THREE.MathUtils.clamp(scalar('finopacity') ?? 1, 0, 1),
    });
  }
  if (/^m_1018801_body_4_001$/i.test(master) && textures.has('galaxytex1') && textures.has('galaxytex2')) {
    return procedural('galaxy', {
      galaxyCloud: 'galaxytex1', galaxyHaze: 'galaxytex2', galaxyCoverage: 'galaxymask', galaxyStars: 'startex3',
    }, {
      atelierGalaxyCloudUV: uv('galaxytex1uvs'),
      atelierGalaxyHazeUV: uv('galaxytex2uvs'),
      atelierGalaxyStarUV: uv('startex3uvs'),
      atelierGalaxyBase: colour('allcolor010101', [.03, .05, .15]).slice(0, 3),
      atelierGalaxyCloudTint: colour('galaxycolortexcolor1', [.82, .21, 1.1]).slice(0, 3),
      atelierGalaxyHazeTint: colour('galaxycolortexcolor2', [0, .24, 1.2]).slice(0, 3),
      atelierGalaxyStarTint: colour('startex3color', [.2, .02, 1.5]).slice(0, 3),
      atelierGalaxyIntensity: 1,
      atelierGalaxyCloudPower: Math.max(.05, scalar('galaxytex1power') ?? 1),
      atelierGalaxyHazePower: Math.max(.05, scalar('galaxytex2power') ?? 3),
    });
  }
  if (/^m_common_blackhole_curve$/i.test(master)) {
    const radius = scalar('mainringradius');
    if (!Number.isFinite(radius) || radius <= 0) return null;
    return procedural('blackHole', {ringBreak: 'breaktexture', ringWarp: 'warptexture'}, {
      atelierRingMain: [radius, Math.max(.001, scalar('mainringwidth') ?? .03),
        Math.max(.05, scalar('mainringsharpness') ?? 1), Math.max(0, scalar('mainringintensity') ?? 1)],
      atelierRingInner: [Math.max(0, scalar('secondringradius') ?? radius * .9),
        Math.max(.001, scalar('secondringwidth') ?? .01), scalar('distortionstrength') ?? 0],
      atelierRingAnimation: [scalar('breaktile') ?? 1, scalar('breakflow') ?? 0, scalar('breakspin') ?? 0],
      atelierRingTint: colour('mainringcolor', [.54, .38, 4]).slice(0, 3),
      atelierRingInnerTint: colour('secondringcolor', [3.92, .53, 6]).slice(0, 3),
      atelierRingCoreTint: colour('galaxytexcolor1', [0, 0, 0]).slice(0, 3),
    });
  }
  if (/^m_1034503_weapon0[23]$/i.test(master) && textures.has('basecolortex') && textures.has('fadetex')) {
    return procedural('hologram', {
      hologramColour: 'basecolortex', hologramFade: 'fadetex', hologramHex: 'hexmasktex',
      hologramEnergy: 'masktex01', hologramLine: 'linetex',
    }, {
      atelierHologramBase: colour('basecolor02', [.07, 0, .1]).slice(0, 3),
      atelierHologramHighlight: colour('highlightcolor', [0, .7, 1]).slice(0, 3),
      atelierHologramEnergy: colour('eneryline02', [1, 0, 1.3]).slice(0, 3),
      atelierHologramLineUV: uv('linetexuv'),
      atelierHologramLine: [Math.max(.05, scalar('linepower') ?? 1), Math.max(0, scalar('linestrength') ?? .5),
        THREE.MathUtils.clamp(scalar('dissolveprocess') ?? 0, 0, 1)],
    });
  }
  if (/^m_1025301_selfeffect_4_00[12]$/i.test(master)) {
    const ribbon = /_001$/i.test(master);
    const base = ribbon ? 'basetexture1' : '01tex01';
    if (!textures.has(base)) return null;
    const trailUV = name => {
      const values = uv(name);
      return [values[0], values[1], THREE.MathUtils.degToRad(values[2])];
    };
    const movement = name => {
      const values = colour(name, []);
      return [values[0] ?? 0, values[1] ?? 0, values[2] ?? 0, values[3] ?? 0];
    };
    return procedural('shadowTrail', {
      trailBase: base, trailDetail: ribbon ? 'basetexture2' : '01tex02', trailMask: ribbon ? 'mask' : 'masktex',
      ...(ribbon ? {trailDissolve: 'dissolve01'} : {}),
    }, {
      atelierTrailUV: trailUV(ribbon ? 'uvtilebase01' : '01tex01uvr'),
      atelierTrailMovement: movement(ribbon ? 'uvspeedoffsetbase01' : '01tex01uvs'),
      atelierTrailDetailUV: trailUV(ribbon ? 'uvtilebase02' : '01tex02uvr'),
      atelierTrailDetailMovement: movement(ribbon ? 'uvspeedoffsetbase02' : '01tex02uvs'),
      atelierTrailMaskUV: trailUV(ribbon ? 'maskuvr' : 'masktexuvr'),
      atelierTrailMaskMovement: movement(ribbon ? 'maskuvs' : 'masktexuvs'),
      atelierTrailDissolveUV: trailUV('uvtilingrdissolve01'),
      atelierTrailDissolveMovement: movement('uvsodissolve01'),
      atelierTrailLayer: [
        Math.max(.05, scalar(ribbon ? 'base01power' : '01tex01power') ?? 1),
        Math.max(0, scalar(ribbon ? 'base01strength' : '01tex01strength') ?? 1),
        Math.max(.05, scalar(ribbon ? 'base02power' : '01tex02power') ?? 1),
        Math.max(0, scalar(ribbon ? 'base02strength' : '01tex02strength') ?? 0),
      ],
      atelierTrailCoverage: [
        Math.max(.05, scalar(ribbon ? 'maskpower' : 'masktexpower') ?? 1),
        Math.max(0, scalar(ribbon ? 'maskstrength' : 'masktexstrength') ?? 1),
        THREE.MathUtils.clamp((scalar('allalpha') ?? 1) * (scalar('step3alpha') ?? 1), 0, 1),
        THREE.MathUtils.clamp(scalar('dissolve') ?? 0, 0, 1),
      ],
      atelierTrailBase: colour('step1color', [.025, .01, .04]).slice(0, 3),
      atelierTrailBright: colour(ribbon ? 'step3color' : 'step4color', [.04, .02, .06]).slice(0, 3),
    });
  }
  return null;
}

function usesTransCrystal(info) {
  return /^m_common_transcrystal$/i.test(info.surface?.shader_master || info.surface?.parent || '');
}

function mantisChronalCrystal(info) {
  return /^M_Common_Crystal(?:_WPO)?$/i.test(info.surface?.shader_master || info.surface?.parent || '') &&
    /^Characters\/1020\/(102000[245])\/Materials\/(?:Lobby\/)?MI_\1_Equip_02$/i.test(info.game_rel);
}

function squirrelChronalCrystal(info) {
  return /^M_Common_Crystal(?:_WPO)?$/i.test(info.surface?.shader_master || info.surface?.parent || '') &&
    /^Characters\/1032\/1032002\/(?:Materials\/(?:Lobby\/)?MI_(?:1032002_(?:Tail|Equip_0[34])|WP_1032002_Weapon_01)|Weapons\/Squirrel\/Materials\/MI_1032002_Equip_01)$/i.test(info.game_rel);
}

const namorChronalCrystal = /^Characters\/1045\/1045002\/(?:Materials\/(?:Lobby\/)?MI_1045002_Equip_0[345]|Weapons\/Trident\/Materials\/(?:Lobby\/)?MI_1045002_Trident_Glass(?:_01)?)$/i;

function namorDitheredCrystal(info) {
  return namorChronalCrystal.test(info.game_rel) &&
    /^M_(?:Common|1045002)_Body_WPO$/i.test(info.surface?.shader_master || info.surface?.parent || '') &&
    surfaceScalar(info, 'useditheropacity') === 1;
}

function phoenixPaintedCrystal(info) {
  return /^M_(?:1054001|Common)_Crystal$/i.test(info.surface?.shader_master || info.surface?.parent || '') &&
    /^Characters\/1054\/(1054(?:001|10[012]))\/Materials?\/(?:(?:Lobby|105471(?:_0)?)\/)?MI_\1_Equip_02$/i.test(info.game_rel);
}

function whiteFoxCrystalPaint(info) {
  const master = info.surface?.shader_master || info.surface?.parent || '';
  return (/^M_(?:Common_Crystal(?:_02)?|1060002_Crystal_02)$/i.test(master) &&
    /^Characters\/1060\/1060003\/Materials\/10600\/(?:Lobby\/)?MI_10600_1060003_(?:Equip_02|Tail)$/i.test(info.game_rel)) ||
    (/^M_1060302_Crystal$/i.test(master) &&
      /^Characters\/1060\/1060302\/Materials\/(?:Lobby\/MI_1060302_Tail_01|10601\/MI_WP_1060302_SpiritualFox_Equip_02)$/i.test(info.game_rel));
}

// On these exact masters the stock BaseColor drives the crystal effect,
// sometimes at HDR intensity. Multiplying it into DiffuseTex tints the
// Lobby arm green or clips the painted crystal to white. Keep artist edits.
function crystalEffectTint(info) {
  const path = info.preview_game_rel || info.game_rel;
  const master = info.surface?.shader_master || info.surface?.parent || '';
  if (/^M_Common_Crystal_03$/i.test(master) &&
      /^Characters\/1026\/1026002\/Materials\/(?:Lobby\/)?MI_1026002_Crystal_0[123]$/i.test(path))
    return [.05358, .13153, .55208];
  if (/^M_Common_Crystal$/i.test(master) &&
      /^Characters\/1033\/(103300[345])\/Weapons\/Stick_L\/Materials?\/(?:Lobby\/)?MI_\1_Weapon_Stick_Crystal$/i.test(path))
    return [200, 31.95879, 152.36165];
  if (/^M_(?:1067002|Common)_Crystal_03$/i.test(master) &&
      /^Characters\/1067\/1067002\/Materials\/(?:Lobby\/)?MI_1067002_Equip_01$/i.test(path))
    return [200, 200, 200];
  if (/^M_Common_Crystal$/i.test(master) &&
      /^Characters\/1064\/(106400[256])\/Materials\/(?:Lobby\/)?MI_\1_Equip_04$/i.test(path))
    return [200, 200, 200];
  const crystal = chronalTorchCrystal.exec(path);
  if (!crystal) return null;
  const [, costume, lobby] = crystal;
  if (lobby ? !/^M_(?:Common_Crystal|1017002_Crystal_Lobby)$/i.test(master) : !/^M_1017002_Crystal$/i.test(master)) return null;
  return costume === '1017002' && !lobby ? [.25, .03027, .00125] : [0, .98606, 1];
}

// In this masked crystal layout the high dynamic range BaseColor belongs
// to the effect. Use the declared paint for the solid preview. Original
// has raw parameters, while Edited may also include a custom texture URL.
function maskedCrystalPaint(info) {
  const surface = info.surface;
  if (!surface || info.preview_game_rel || info.mapping_error || info.material_error || info.material_warning ||
      (surface.shader_master || surface.parent) !== 'M_Common_Crystal' ||
      (surface.shader_master ? surface.shader_master_path : surface.parent_path) !== 'Characters/Common/Materials/M_Common_Crystal' ||
      surface.blend_mode !== 'BLEND_Masked' || surface.preview_omitted) return null;
  const textures = info.textures || {}, path = textures.DiffuseTex;
  if (!path || !textures.BaseTex || !textures.DiaColorTex || !textures.RimLine ||
      Object.keys(textures).some(key => key !== 'DiffuseTex' && (textures[key] === path ||
        canonical(key) === 'diffusetex' || aliases.basecolor.includes(canonical(key)))) ||
      (info.texture_roles?.basecolor && info.texture_roles.basecolor !== path) ||
      info.inherited_textures?.DiffuseTex) return null;
  if (info.texture_sources) {
    const matches = info.texture_sources.filter(row => canonical(row.slot) === 'diffusetex');
    if (matches.length !== 1 || matches[0].slot !== 'DiffuseTex' || matches[0].inferred ||
        matches[0].preview_role !== 'basecolor' || (matches[0].texture_class && matches[0].texture_class !== 'Texture2D')) return null;
  }
  if (info.texture_classes?.DiffuseTex && info.texture_classes.DiffuseTex !== 'Texture2D') return null;
  const fields = (info.colors || []).filter(field => ['basecolor','basetint'].includes(canonical(field.name)));
  if (fields.length !== 1 || fields[0].name !== 'BaseColor') return null;
  const tint = fields[0].rgba;
  return tint?.length === 4 && tint.every((v,i) => v === (i === 3 ? 0 : 200)) ? path : null;
}

export function paintedCrystalDiffuse(info) {
  const paint = maskedCrystalPaint(info);
  if (paint) return paint;
  const rubyRadiance = /^Characters\/1059\/1059002\/Materials\/(?:Lobby\/)?MI_1059002_Equip_(?:09|10)$/i.test(info.game_rel) &&
    /^m_common_crystal$/i.test(info.surface?.shader_master || info.surface?.parent || '');
  if (!rubyRadiance && !mantisChronalCrystal(info) && !squirrelChronalCrystal(info) && !phoenixPaintedCrystal(info) &&
      !whiteFoxCrystalPaint(info) && !namorChronalCrystal.test(info.game_rel) && !crystalEffectTint(info)) return null;
  return Object.entries(info.textures || {}).find(([name, path]) => path && canonical(name) === 'diffusetex')?.[1] || null;
}

const squirrelTailColours = {
  '1032100': {slots: /Equip_0[34]/i, gain: [.98, 1.12, 1.25]},
  '1032101': {slots: /Equip_0[34]/i, gain: [1.18, .98, 1.25]},
  '1032300': {slots: /Equip_0[789]/i, gain: [1.24, 1.04, 1.14]},
  '1032302': {slots: /Equip_0[56]/i, gain: [1.26, 1.19, 1.04]},
  '1032305': {slots: /Equip_0[67]/i, gain: [1.24, 1.15, 1.07]},
  '1032306': {slots: /Equip_0[56]/i, gain: [1.22, 1.12, 1.16]},
};

export function pickBaseIdx(colors, explicitOnly = false) {
  if (!colors || !colors.length) return -1;
  const score = n => {
    n = (n || '').toLowerCase();
    // Effects and back-face inputs can be labelled as tints but do not colour the whole surface.
    if (/emissive|glow|spec|rim|fresnel|subsurf|sss|ambient|shadow|cube[ _-]?map|reflection|_ao\b/.test(n)
        || /(?:^|[ _-])halo(?:[ _-]|colou?r|tint|$)/.test(n)
        || /^v?fx[ _-]|^back[ _-]?base[ _-]?(?:color|tint)$/.test(n)) return -10;
    // A global tint takes precedence over colours for a named material effect,
    // e.g. Venom's VenousGrowthBaseColor must not replace its white BaseTint.
    if (/^(?:base[ _-]?(?:color|tint)|albedo|diffuse)(?:[ _-]?color)?$/.test(n)) return 8;
    if (explicitOnly) return -10;
    if (/base.?color|albedo|diffuse/.test(n)) return 6;
    if (/main.?color|body.?color|skin.?color/.test(n)) return 5;
    if (/^color$|_color\b|tint/.test(n)) return 4;
    if (/color/.test(n)) return 2;
    return 0;
  };
  let bi = 0, bs = score(colors[0].name);
  for (let i = 1; i < colors.length; i++) { const s = score(colors[i].name); if (s > bs) { bs = s; bi = i; } }
  return bs >= 4 ? bi : -1;   // only tint from a genuine base/tint/color param; else leave the map/grey
}

export function previewBaseIdx(info, colors = info.colors) {
  const master = info.surface?.shader_master || info.surface?.parent || '';
  if (/^M_1027301_Gem$/i.test(master)) return (colors || []).findIndex(row => /^Gra_DownColor$/i.test(row.name));
  // Base_Color belongs to the Torch's heat layer. BaseTint controls the paint.
  const chronalHair = /^M_1017001_(?:Hair|Translucent)$/i.test(master) &&
    /^Characters\/1017\/(101700[245])\/Materials\/MI_\1_Hair_0[12]$/i.test(info.game_rel);
  if (usesTorchHeat(master, info.game_rel) || chronalHair) return (colors || []).findIndex(row => /^BaseTint$/i.test(row.name));
  // Iron Fist's stars and Reed's defence colour belong to their ability effects.
  if (/^M_(?:1052_(?:Body|Cape)|1040001_Body)$/i.test(master)) return pickBaseIdx(colors, true);
  const cosmic = cosmicSurface(info);
  if (cosmic && cosmic.baseParam !== 'bgtex') return (colors || []).findIndex(row => /^color[_ ]*overlay$/i.test(row.name));
  // Hellfire Protocol's painted crystal and skin already have the standing
  // palette. Its purple BaseColor_High is part of the crystal effect.
  const paintedHellfire = /^Characters\/1053\/1053300\/Materials\/(?:Lobby\/)?MI_1053300_(?:Body|Equip)_01$/i.test(info.game_rel);
  return pickBaseIdx(colors, paintedHellfire);
}

export function dyeTextureUrl(info, source, stamp = info.dye_ver || '0') {
  return '/api/dye_texture?game_rel=' + encodeURIComponent(source) + '&v=' + encodeURIComponent(stamp)
    + (info.dye_off ? '&dye_off=1' : '');
}

export function previewTextureUrl(info, role, path, param) {
  const url = info.texture_roles?.[role] === path && info.texture_urls?.[role];
  if (url || !info.texture_sources?.length) return url || undefined;
  const cosmic = cosmicSurface(info);
  param ||= role === 'basecolor' && (translucentPreview(info)?.crystalMask || paintedCrystalDiffuse(info)) ? 'diffusetex'
    : role === 'basecolor' && path === cosmic?.base ? cosmic?.baseParam
    : role === 'emissive' && path === cosmic?.galaxy ? 'xktex2' : null;
  return param ? info.texture_sources.find(source => source.custom
    && source.slot.toLowerCase().replace(/[^a-z0-9]/g, '') === param)?.url : undefined;
}

export function previewPaintTint(info, rgba) {
  if (maskedCrystalPaint(info)) {
    // A live edit supplies RGB and an original read can supply RGBA. Keep
    // every other value, including an artist's deliberate black.
    return (rgba?.length === 3 || rgba?.length === 4) && rgba.every((v,i) => v === (i === 3 ? 0 : 200)) ? null : rgba;
  }
  // Use the painted palettes as-is. The tint belongs to the refraction graph.
  if (namorChronalCrystal.test(info.game_rel) ||
      ((mantisChronalCrystal(info) || squirrelChronalCrystal(info) || phoenixPaintedCrystal(info) || whiteFoxCrystalPaint(info)) &&
       paintedCrystalDiffuse(info))) return null;
  if (rgba && crystalEffectTint(info)?.every((channel, i) => rgba[i] === channel) && paintedCrystalDiffuse(info)) return null;
  if (/^Characters\/1060\/1060100\/Materials\/10600\/(?:Lobby\/)?MI_10600_1060100_Hair_0[12]$/i
    .test(info.preview_game_rel || info.game_rel)) {
    const tint = rgba || [1, 1, 1, 1];
    return [...tint.slice(0, 3).map(channel => channel * 1.24), tint[3]];
  }
  if (rgba && /^Characters\/1046\/1046102\/Materials\/(?:Lobby\/)?MI_1046102_Hair_01$/i.test(info.game_rel)) {
    // Restore the gold highlights on the solid hair cards under Studio lighting.
    return [...rgba.slice(0, 3).map(channel => channel * 1.6), rgba[3]];
  }
  const tail = /^Characters\/1032\/(1032\d{3})\/Materials\/(?:Lobby\/)?MI_\1_(Equip_\d{2})$/i.exec(info.game_rel || '');
  const palette = tail && squirrelTailColours[tail[1]];
  if (rgba && palette?.slots.test(tail[2])) {
    // Restore the fur's costume-specific colour under the Studio lighting.
    return [...rgba.slice(0, 3).map((channel, i) => channel * palette.gain[i]), rgba[3]];
  }
  if (rgba && /^Characters\/1043\/1043001\/Materials\/(?:Lobby\/)?MI_1043001_(?:Body|Equip_02)$/i.test(info.game_rel)) {
    // Lift the stock suit's dark cloth in Studio while preserving its painted shading.
    return [...rgba.slice(0, 3).map(channel => channel * 1.16), rgba[3]];
  }
  // These crystal layers use black in the refraction graph. Their painted
  // diffuse is the colour source when that graph is rendered as a solid surface.
  return rgba && (!paintedCrystalDiffuse(info) || rgba.slice(0, 3).some(channel => channel > 0)) ? rgba : null;
}

export const ringMaster = info => (info.surface?.shader_master_path || info.surface?.parent_path)
  === 'Characters/1046/1046CommonMaterial/302/M_1046302_Body';

function warlockRing(info, edits) {
  if (!ringMaster(info)) return null;
  const colour = name => {
    for (const rows of [info.colors, info.inherited_colors]) {
      const fields = rows?.filter(row => canonical(row.name) === name);
      if (!fields?.length) continue;
      if (fields.length !== 1) return null;
      const field = fields[0];
      const rgba = rows === info.colors && edits?.[field.name] || field.rgba;
      return Array.isArray(rgba) && rgba.length === 4 && rgba.every(Number.isFinite) ? rgba : null;
    }
    return null;
  };
  const placement = colour('blackholeos');
  const {GalaxyMask: mask, BaseTexture1: trail} = info.textures || {};
  const dark = colour('blackholecolor'), blue = colour('step2color'), cyan = colour('step3color');
  const keys = Object.keys(info.textures || {}).map(canonical);
  if (!placement || !(placement[3] > 0) || !dark || !blue || !cyan ||
      ![mask, trail].every(path => typeof path === 'string' && path.trim()) ||
      ['galaxymask', 'basetexture1'].some(key => keys.filter(name => name === key).length !== 1)) return null;
  const motion = colour('uvspeedoffsetbase01');
  return {
    kind: 'warlockRing',
    maps: {warlockMask: mask, warlockTrail: trail},
    params: {warlockMask: 'galaxymask', warlockTrail: 'basetexture1'},
    uniforms: {
      atelierWarlockDark: dark.slice(0, 3), atelierWarlockBlue: blue.slice(0, 3), atelierWarlockCyan: cyan.slice(0, 3),
      atelierWarlockRing: [placement[3], motion?.[0] ?? 0, surfaceScalar(info, 'base01strength') ?? 1],
    },
  };
}

export function ringPreviewNote(info, material, edits) {
  if (!ringMaster(info)) return '';
  if (!info.textures?.BaseTexture1) return 'This section has no BaseTexture1 trail. The ring is omitted.';
  if (!info.textures?.GalaxyMask) return 'This section has no GalaxyMask. The ring is omitted.';
  if (!warlockRing(info, edits)) return 'The ring needs a positive BlackHole_OS W and unambiguous colour inputs.';
  if (!material?.translucentMaps?.warlockMask) return 'The ring mask did not load. Reload the model to try again.';
  if (!material?.translucentMaps?.warlockTrail) return 'The ring trail did not load. Reload the model to try again.';
  return 'The ring uses the material’s mask and trail. Lighting and motion are approximate.';
}

function yggrootRunePreview(info) {
  const master = info.surface?.shader_master || info.surface?.parent || '';
  if (/^M_1027301_Gem_Merge$/i.test(master) && yggrootGemSlot.test(info.game_rel?.split('/').at(-1))) {
    return {kind: 'yggrootRuneAtlas', maps: {yggrootRuneAtlas: info.game_rel}, params: {}, uniforms: {}};
  }
  if (/^M_1027301_Gem$/i.test(master) && info.textures?.LogoTex) {
    return {kind: 'yggrootRune', maps: {yggrootRune: info.textures.LogoTex},
      params: {yggrootRune: 'LogoTex'}, uniforms: {}};
  }
  return null;
}

// UV centres and radii of the front, back and two clavicle lenses on each Maker atlas.
const makerLensUVs = {
  '10400': [[.333, .322, .093, .093], [.292, .730, .100, .101], [.054, .345, .033, .034], [.045, .711, .031, .032]],
  '10401': [[.290, .780, .121, .119], [.348, .338, .153, .144], [.104, .334, .047, .047], [.040, .129, .034, .033]],
  '10403': [[.351, .314, .137, .137], [.292, .787, .124, .122], [.116, .150, .031, .032], [.179, .454, .036, .035]],
};
// The inner domes use smaller UV islands than the surrounding emitters.
const makerFluidUVs = {
  '10400': [[.03, -.20, 1.55], [0, .03, 3.55]],
  '10401': [[0, -.36, 1.45], [-.04, -.09, 1.60]],
  '10403': [[.07, -.10, 1.50], [.02, -.02, 1.45]],
};

function makerFluidPreview(info) {
  const surface = info.surface;
  if (surface?.preview_omitted || !/^M_1040001_Body$/i.test(surface?.shader_master || surface?.parent || '')) return null;
  const lens = /^Characters\/1040\/1040500\/Materials\/(?:1040[13]\/|Lobby\/)?MI_1040500_(?:(1040[13])_)?Equip_02$/i.exec(info.game_rel);
  if (!lens) return null;
  const form = lens[1] || '10400';
  const [front, back, clavicleFront, clavicleBack] = makerLensUVs[form];
  const [fluidFront, fluidBack] = makerFluidUVs[form];
  return {kind: 'makerFluid', maps: {}, params: {}, uniforms: {
    atelierMakerFront: front, atelierMakerBack: back,
    atelierMakerClavicleFront: clavicleFront, atelierMakerClavicleBack: clavicleBack,
    atelierMakerFluidFront: fluidFront, atelierMakerFluidBack: fluidBack,
  }};
}

export function previewEffects(info, edits) {
  if (info.eye_emission && /^Characters\/1051\/1051505\/Materials\/(?:Lobby\/)?MI_1051505_Eyes_01$/i.test(info.game_rel)) {
    const radius = surfaceScalar(info, 'irisuvradius');
    if (radius > 0) {
      return {kind: 'infinityThingEyes', maps: {}, params: {},
        uniforms: {atelierIrisRadius: Math.min(radius, .5)}};
    }
  }
  return capeLiningPreview(info, edits) || warlockRing(info, edits) || yggrootRunePreview(info) ||
    makerFluidPreview(info) || translucentPreview(info);
}

function usesRogueSeasonTwoCape(info) {
  const master = info.surface?.shader_master || info.surface?.parent || '';
  return /^M_1065800_Cape_01$/i.test(master) &&
    /^Characters\/1065\/1065800\/Meshes\/SK_Rogue_1065800(?:_Lobby)?$/i.test(info.mesh_game_rel || '');
}

export function capeLiningSlot(info) {
  const surface = info?.surface;
  if (!surface?.two_sided || surface.preview_omitted) return null;
  const master = surface.shader_master || surface.parent || '';
  const mesh = info.mesh_game_rel || '';
  const cloak = /\/SK_10251_\d+(?:_[^/]+)?$/i.test(mesh);
  const moonKnightCape = /^Characters\/1030\/1030\d{3}\/Meshes\//i.test(mesh) && /^M_Common_Cape$/i.test(master);
  const warlockCape = /^Characters\/1046\/1046001\/Meshes\/SK_1046_1046001(?:_Lobby)?$/i.test(mesh) &&
    /^M_Common_Cape$/i.test(master);
  const hoodCape = /^M_1066002_Cape$/i.test(master) &&
    /^Characters\/1066\/(1066001|106610[01]|1066500)\/Materials\/(?:Lobby\/)?MI_\1_Equip_0[145]$/i.test(info.game_rel);
  const sublimeHeraldCape = /^M_Common_Cape$/i.test(master) &&
    /^Characters\/1039\/1039500\/Meshes\/SK_1039_1039500(?:_Lobby)?$/i.test(mesh) &&
    /^Characters\/1039\/1039007\/Materials\/(?:Lobby\/)?MI_1039007_Equip_04_FX02$/i.test(info.game_rel);
  const blackQueenCape = /^M_(?:1054002|Common)_Cape$/i.test(master) &&
    /^Characters\/1054\/1054002\/Meshes\/SK_1054_1054002(?:_Lobby)?$/i.test(mesh) &&
    /^Characters\/1054\/1054002\/Materials\/(?:Lobby\/)?MI_1054002_Equip_03$/i.test(info.game_rel);
  if (!cloak && !moonKnightCape && !warlockCape && !hoodCape && !sublimeHeraldCape &&
      !blackQueenCape && !usesRogueSeasonTwoCape(info)) return null;
  return Object.entries(info.textures || {}).find(([name, path]) => path && canonical(name) === 'backbasecolor')?.[0] || null;
}

function capeLiningPreview(info, edits) {
  const slot = capeLiningSlot(info);
  if (!slot) return null;
  const textures = new Map(Object.entries(info.textures).map(([name, path]) => [canonical(name), path]));
  const colour = (name, fallback) => Object.entries(edits || {}).find(([param]) => canonical(param) === name)?.[1]
    || surfaceColour(info, name) || fallback;
  const stars = ['0tex', 'fx1025301startex'].find(name => textures.get(name));
  const [tileX = 1, tileY = 1] = stars === '0tex' ? colour('0texuv', [0, 1, 1]).slice(1, 3) : colour('fx1025301staruvo', [6, 7]);
  const [driftX = 0, driftY = 0] = stars === '0tex' ? colour('0texuvs', [0, 0, .01, 0]).slice(2, 4) : colour('fx1025301staruvs', [-.02, -.02]);
  const glow = stars === '0tex' ? colour('0basecolor01', [1.5, 1.4, 2]) : colour('blackholestar2color01', [1, 0, .82]);
  return {
    kind: 'capeLining',
    maps: {liningColour: info.textures[slot], ...(stars ? {liningStars: textures.get(stars)} : {})},
    params: {liningColour: 'backbasecolor', ...(stars ? {liningStars: stars} : {})},
    uniforms: {
      atelierLiningTint: colour('backbasetint', [1, 1, 1]).slice(0, 3),
      atelierLiningStarUV: [tileX, tileY, driftX, driftY], atelierLiningStarTint: glow.slice(0, 3),
      atelierLiningRimTint: colour('fxbackrimcolor', [0, 0, 0]).slice(0, 3),
      atelierLiningFresnel: Math.max(1, surfaceScalar(info, 'fxbackfresnelpower') ?? 8),
    },
  };
}

export function translucentPreview(info) {
  const surface = info.surface || {};
  const master = surface.shader_master || surface.parent || '';
  const materialPath = info.preview_game_rel || info.game_rel;
  const transparent = /translucent|additive|alphacomposite/i.test(surface.blend_mode || '');
  const phoenixCostume = phoenixForceMesh.exec(info.mesh_game_rel || '')?.[1];
  const phoenixForce = Boolean(phoenixCostume);
  const foxTail = /^M_1060(?:FoxTail|001_FoxTail_4_001)$/i.test(master);
  const maskedEffect = /masked/i.test(surface.blend_mode || '') &&
    (phoenixForce || foxTail || gummySkinMaterial.test(materialPath) || cosmicFoxMedallion(master, materialPath) || usesTorchHeat(master, info.game_rel) ||
      infinitySkinShader.test(master) || jellyPixelShader.test(master) ||
      skeleSaurusSkin.test(info.game_rel) || lunaCrystal(master, info.game_rel) || chaosPhoenixFabric(master, info.game_rel) ||
      phoenixDemonShoulder(master, info.game_rel) || astralGalaxyCape(master, materialPath) ||
      /^m_(?:common_jellygalaxy|1018801_cloak|1022506_blackhole|1025body_(?:1_00[12]|19_001))$/i.test(master));
  if (surface.preview_omitted || (!transparent && !maskedEffect)) return null;
  const textures = new Map(Object.entries(info.textures || {}).map(([name, path]) => [canonical(name), path]));
  const scalar = name => surfaceScalar(info, name);
  const colour = (name, fallback) => surfaceColour(info, name) || fallback;
  if (sunshineTankGlass(master, info.game_rel)) {
    return {kind: 'sunshineTank', maps: {}, params: {}, uniforms: {
      atelierTankTint: colour('basecolor', [0, .115, .203]).slice(0, 3),
      atelierTankHighlight: colour('gradientdowncolor', [.551, .97, 1]).slice(0, 3),
      atelierTankOpacity: THREE.MathUtils.clamp(scalar('opacity') ?? .2, 0, 1),
    }};
  }
  const procedural = proceduralTranslucency(master, textures, scalar, colour, surface.effect_preview, materialPath, phoenixCostume);
  if (procedural?.kind === 'jellyGalaxy' && arcanaBodyMaterial.test(info.game_rel)) {
    const rim = colour('rimlightcolor', [0, .5, .33785]), lines = colour('dynamiclinecolor', [.15553, .58325, 2.5]);
    procedural.kind = 'arcanaForearms';
    procedural.uniforms.atelierForearmGlow = rim.slice(0, 3).map((channel, i) => channel + lines[i] * .28);
  }
  if (procedural) return procedural;
  if (!transparent && !phoenixForce && !foxTail) return null;
  const masterPath = surface.shader_master_path || surface.parent_path || '';
  if (masterPath.toLowerCase() === 'characters/1047/1047commonmaterial/300/m_300_glasscover') {
    const min = scalar('coveropacitymin');
    const max = scalar('coveropacitymax');
    if (Number.isFinite(min) && Number.isFinite(max)) {
      return {kind: 'jeffGoggleCover', maps: {}, params: {}, uniforms: {
        atelierCoverMin: THREE.MathUtils.clamp(min, 0, 1),
        atelierCoverMax: THREE.MathUtils.clamp(max, 0, 1),
      }};
    }
  }
  if (masterPath.toLowerCase() === 'characters/1024/1024001/materials/m_1024001_cloak01_timea') {
    // Will of Galacta's outer cape uses these cooked master inputs without instance overrides.
    for (const [name, path] of [
      ['1tex', 'VFX/Textures/Characters/1024/T_Cloak_1_001_M'],
      ['colorflowtex', 'VFX/Textures/Common/Normal/T_FlowMap_4_004_F'],
      ['colortex', 'VFX/Textures/Common/Old/Noises/T_Noise_1_018_01_M'],
    ]) {
      if (!textures.has(name)) textures.set(name, path);
    }
  }
  // The two-sided flow cloak and the colour-textured cape expose different masks.
  const cloak = textures.has('1tex') && textures.has('colortex') && textures.has('colorflowtex');
  const capeMask = textures.get('capemask');
  const crystal = usesTransCrystal(info);
  const glass = crystal || (/glass(?:_|$)/i.test(master) && !/eyes?_?highlight/i.test(master));
  const matcap = glass && textures.get('matcaptex');
  const reflection = glass && textures.get(crystal ? 'reflectiontex' : 'fakereflection2d');
  const highlightIntensity = scalar('highlightintensity') ?? 1;
  const highlight = glass && highlightIntensity > 0 && textures.get('highlightmask');
  const optics = Boolean(matcap || reflection || highlight);
  const columns = scalar('usequences'), rows = scalar('vsequences');
  // The cape's cyan dissolve sequence belongs to the effect animation.
  // Keep the painted cloth visible in the standing preview.
  const capeDissolve = /^M_1028502_Body$/i.test(master) && odinforceCape.test(info.game_rel);
  const flipbook = !capeDissolve && [columns, rows].every(value => Number.isInteger(value) && value >= 1 && value <= 64)
    && textures.get('sequencestex');
  const flow = cloak ? textures.get('colorflowtex') : (capeMask || glass) && scalar('flownoiseswitch') !== 0 && textures.get('fxflowtex');
  if (!cloak && !capeMask && !flow && !optics && !flipbook) return null;
  const fireOnly = Boolean(flipbook && !glass && !textures.has('basecolor') && !textures.has('opacitymask'));
  const materialName = (info.game_rel || '').split('/').at(-1);
  // These cards are skinned to the hat or helmet. Use their authored coverage
  // and ramp so the effect remains visible in the standing preview.
  const fireCard = fireOnly && /^M_StdMoAni$/i.test(master);
  const hatFire = fireCard && /^MI_1061303_Fire_25_00[123]$/i.test(materialName);
  const helmetFire = fireCard && /^MI_1026302_Fire_18_00[15]$/i.test(materialName);
  const headFire = hatFire || helmetFire;
  const shoulderFire = fireOnly && rebornVenomShoulder.test(materialPath) &&
    /^M_(?:1035301_Fire|StdMoAni)$/i.test(master);
  // Matsuri Mech's fire strips rely on vertex expansion. Width is in Unreal
  // centimetres, while the preview mesh and its skinning transforms use metres.
  const matsuriFire = fireCard && /^Characters\/1042\/1042003\/Meshes\/SK_1042_1042003(?:_Lobby)?$/i.test(info.mesh_game_rel) &&
    /^VFX\/Materials\/Characters\/1042\/Materials\/1042003\/(?:Lobby\/)?MI_Fire_46_00[1346]$/i.test(materialPath);
  const width = matsuriFire ? scalar('width') : 0;
  const shapedMask = (shoulderFire || matsuriFire) && textures.has('mask');
  const shoulderDissolve = shoulderFire && shapedMask && textures.get('dissolve01');
  const fireMask = (headFire || phoenixForce || foxTail || shapedMask) && textures.has('mask') ? 'mask'
    : textures.has('fxlobbymask') ? 'fxlobbymask' : 'dissolve01';
  const opaqueTint = colour('color2', [0, .08, .10]);
  const brightTint = colour('color1', [0, .7, .43]);
  const fireColour = (key, fallback) => matsuriFire ? forceColour(colour(key, fallback)) : colour(key, fallback);
  const fireTint = fireColour('step1color', [1, .34, .06]);
  const fireHot = fireColour('step2color', [1, .86, .43]);
  // The neutral atlas levels control coverage. The liner colours provide
  // the core and tip colours on Phoenix's flame cards.
  const forceAtlas = phoenixForce && fireOnly;
  const cosmicFlame = forceAtlas && textures.has('startex3');
  const forceCore = forceAtlas && (cosmicFlame ? [.14, .68, .87] : forceColour(colour('linercolor01', fireHot)));
  const forceTip = forceAtlas && (cosmicFlame ? [.35, .19, .64] : forceColour(colour('linercolor02', fireTint)));
  const tailTint = foxTail && forceColour(colour('step3color', fireTint));
  const tailRim = foxTail && forceColour(colour('linercolor02', fireHot));
  const fireOffset = colour('uvoffsetrbasetexture', [0, 0]);
  const maskTiling = shapedMask && colour('uvtilingrmask', [1, 1, 0]);
  const maskOffsets = shapedMask && colour('uvsomask', [0, 0, 0, 0]);
  const flowUV = colour('flowtexuvtile', cloak ? [1.5, 1.5, 0, -.2] : [1, 1, 0, -.12]);
  const paintedFlow = /^M_1024303_Glass$/i.test(master) && queenInBlackCape.test(info.game_rel);
  const visor = frozenDemonVisor(master, info.game_rel);
  return {
    cloak, capeMask: cloak ? textures.get('1tex') : capeMask, optics, paintedFlow,
    crystalMask: crystal ? textures.get('opacitytex') : null,
    opacity: cloak ? .25 + .45 * THREE.MathUtils.clamp(scalar('alpha') ?? .5, 0, 1)
      : paintedFlow ? THREE.MathUtils.clamp(scalar('glassopacity') ?? 1, 0, 1) : undefined,
    normal: cloak ? textures.get('nmtex02') : undefined,
    flowUV, flowTint: colour('fxflownoisecolor', brightTint),
    flowAmount: THREE.MathUtils.clamp((cloak ? scalar('colorflow') : scalar('fxflownoisestrength')) ?? .12, 0, 1),
    opaqueTint, brightTint,
    glass: [scalar(crystal ? 'fakereflectionstrength' : 'reflectionintensity') ?? .65,
      scalar('opacityrimrange') ?? 1.5, scalar('fakereflectionrotate') ?? 0],
    glassTint: colour('reflectiontint01', [1, 1, 1]),
    highlightTint: colour('fakehighlightcolor', colour('highlighttint', [1, 1, 1])),
    highlightStrength: [THREE.MathUtils.clamp(scalar('opacityhighlight') ?? 0, 0, 1),
      Math.max(0, highlightIntensity) / (Math.max(0, highlightIntensity) + 2)],
    sequence: flipbook ? [columns, rows, Math.max(0, scalar('bpplayspeed') ?? 1), scalar('sequencestexstrength') ?? 1] : null,
    fireOnly, forceAtlas, foxTail,
    fireUV: [...colour('uvsbasetexture', [1, 1]).slice(0, 2), ...fireOffset.slice(0, 2)],
    fireTint: tailTint || forceTip || (hatFire ? colour('linercolor01', fireTint) : fireTint),
    fireHot: tailRim || forceCore || (hatFire ? colour('linercolor02', fireHot)
      : helmetFire ? colour('step3color', fireHot) : fireHot),
    fireCoverage: helmetFire ? 8 : hatFire ? 6 : forceAtlas ? 2.1 : foxTail ? 1.9
      : matsuriFire ? THREE.MathUtils.clamp(scalar('step2alpha') ?? 1, 0, 1)
      : shoulderFire ? THREE.MathUtils.clamp(scalar('step1alpha') ?? 1, 0, 1) : 1,
    ...(width > 0 ? {
      fireWidth: [Math.min(width, 100) / 100, THREE.MathUtils.clamp(scalar('widthbase') ?? 1, 0, 4),
        THREE.MathUtils.clamp(scalar('widthtip') ?? 1, 0, 4), THREE.MathUtils.clamp(scalar('widthcurvity') ?? 1, .1, 8)],
    } : {}),
    ...(shapedMask ? {
      fireMaskUV: [...maskTiling.slice(0, 2), ...maskOffsets.slice(2, 4)],
      fireMaskShape: [THREE.MathUtils.degToRad(maskTiling[2] ?? 0),
        Math.max(.05, scalar('maskpower') ?? 1), Math.max(0, scalar('maskstrength') ?? 1)],
    } : {}),
    ...(shoulderDissolve ? {
      fireDissolveUV: [...colour('uvtilingrdissolve01', [1, 1]).slice(0, 2),
        ...colour('uvsodissolve01', [0, 0]).slice(0, 2)],
      fireDissolveShape: [THREE.MathUtils.clamp(scalar('dissolve') ?? 0, 0, 1),
        1 / Math.max(1, scalar('edgesharpness') ?? 5), Math.max(.05, scalar('dissolvemaskpower') ?? 1)],
    } : {}),
    fireRotation: forceAtlas || foxTail ? THREE.MathUtils.degToRad(fireOffset[2] ?? 0) : 0,
    ...(visor ? {kind: 'frozenDemonVisor', uniforms: {
      atelierVisorTint: colour('glassfresnelcolor', [0, 0, 0]).slice(0, 3),
      atelierVisorRim: colour('vfxfresnelcolor', [.05, .4, 1]).slice(0, 3),
      atelierVisorPower: Math.max(.1, scalar('glassfresnelpower') ?? 2),
    }} : {}),
    params: {flow: cloak ? 'colorflowtex' : 'fxflowtex', flowMask: cloak ? 'colortex' : 'fxflowmask',
      flowNoise: 'fxflownoisemask', flipbook: 'sequencestex',
      flipbookMask: fireMask, fireDissolve: 'dissolve01',
      matcap: 'matcaptex', reflection: crystal ? 'reflectiontex' : 'fakereflection2d', highlight: 'highlightmask'},
    maps: Object.fromEntries(Object.entries({
      flow, flowMask: cloak ? textures.get('colortex') : flow && textures.get('fxflowmask'),
      flowNoise: flow && !cloak && textures.get('fxflownoisemask'),
      flipbook, flipbookMask: flipbook && textures.get(fireMask), fireDissolve: shoulderDissolve,
      matcap, reflection, highlight,
    }).filter(([, path]) => path)),
  };
}

export function translucentTextureSlot(name) { return `translucent:${name}`; }

export function characterSurfaceDetails(info, roles = textureRoles(info)) {
  const surface = info.surface || {};
  if (info.eye_preview || surface.preview_omitted) return {};
  const hair = hairTextureRoles(info, roles);
  if (hair.normal || hair.ao || usesHairMaster(info)) return {hair: true, normal: hair.normal,
    anisotropy: roles.anisotropy, noise: roles.anisotropy_noise, shift: roles.anisotropy_rotation};
  const master = surface.shader_master || surface.parent || '';
  const blend = surface.blend_mode || '';
  if (/^m_(?:common_jellygalaxy|vfxstandard_pbr_lobby)$/i.test(master)) return {normal: roles.normal};
  const textures = Object.entries(info.textures || {}).map(([param, path]) => [canonical(param), path]);
  const explicitOrm = textures.find(([param]) => /^(?:orm|ormmap|ormtexture|arm)$/.test(param))?.[1];
  const orm = explicitOrm && explicitOrm !== roles.opacity && !/(?:^|\/)T_Common_(?:Linear)?Black$/i.test(explicitOrm) ? explicitOrm : null;
  const hasPrimaryNormal = roles.normal && textures.some(([param, path]) => aliases.normal.includes(param) && path === roles.normal);
  const hasSurfaceMaps = roles.basecolor && hasPrimaryNormal && explicitOrm;
  const hasExtraSpecular = hasSurfaceMaps && roles.specular && roles.specular !== roles.basecolor && roles.specular !== roles.opacity &&
    surfaceScalar(info, 'extraspecularroughness') !== undefined && surfaceColour(info, 'extraspeculartint') !== undefined;
  const cape = translucentPreview(info);
  if (cape?.capeMask) {
    const normal = cape.normal || roles.normal;
    // The colour-textured CapeMask graph shares the body lobe inputs. The flow cloak
    // and additive effects have their own coverage and lighting.
    if (!cape.cloak && !cape.optics && /translucent/i.test(blend) && hasExtraSpecular) return {normal, specular: roles.specular};
    return {normal};
  }
  if (usesTransCrystal(info) || /(?:^|_)glass(?:_|$)/i.test(master)) return {normal: roles.normal};
  if (/^M_1024301_StarryCloak_FX$/i.test(master)) {
    return {normal: textures.find(([name]) => name === 'nmtex02')?.[1] || roles.normal};
  }
  if (/translucent|additive|alphacomposite/i.test(blend)) return {};
  const cosmicBody = cosmicSurface(info)?.base && /starrybody/i.test(master);
  if (rocketTailOrm.test(orm || '')) return {normal: roles.normal, orm};
  if (cosmicBody || /(?:^|_)(?:skin|body|fluff)(?:_|$)/i.test(master)) return {normal: roles.normal, orm, specular: roles.specular};
  const twoFaceCape = /(?:^|_)(?:cape|cloak)(?:_|$)/i.test(master) && textures.some(([param, path]) => param === 'backbasecolor' && path);
  const hasEyeLayers = textures.some(([param, path]) => path && (param === 'basecoloriris' || param === 'basecoloreye'));
  if (!hasEyeLayers && /^(?:blend_)?(?:opaque|masked)$/i.test(blend) && hasSurfaceMaps && (hasExtraSpecular || twoFaceCape)) {
    // Require explicit primary maps so a flow normal or alpha mask cannot fill the slot.
    return {normal: roles.normal, orm, specular: hasExtraSpecular ? roles.specular : undefined};
  }
  return {};
}

export function previewMetalness(info) {
  const metallic = surfaceScalar(info, 'metallic') ?? surfaceScalar(info, 'metailic') ?? 1;
  return THREE.MathUtils.clamp(metallic, 0, 1);
}

export function previewNormalStrength(info) {
  return Math.max(0, surfaceScalar(info, 'normalintensity') ?? 1);
}

export function applyPreviewOrm(material, texture, info) {
  if (!material.aoMap?.userData.hairDetail) material.aoMap = texture;
  if (rocketTailOrm.test(characterSurfaceDetails(info).orm || '')) {
    // Keep the fur relief and occlusion while suppressing the hard studio highlight.
    material.roughnessMap = material.metalnessMap = null;
    material.roughness = .9;
    material.metalness = 0;
    return;
  }
  material.roughnessMap = material.metalnessMap = texture;
  material.roughness = 1;
  material.metalness = previewMetalness(info);
}

export function discardParallelTangents(geometry) {
  const normal = geometry.getAttribute('normal'), tangent = geometry.getAttribute('tangent');
  if (!normal || !tangent || !geometry.hasAttribute('uv') || normal.count !== tangent.count) return;
  const n = new THREE.Vector3(), t = new THREE.Vector3();
  const stride = Math.max(1, Math.ceil(tangent.count / 32));
  let samples = 0, parallel = 0;
  for (let i = 0; i < tangent.count; i += stride) {
    n.fromBufferAttribute(normal, i);
    t.fromBufferAttribute(tangent, i);
    const dot = n.dot(t);
    if (dot * dot > .9 * n.lengthSq() * t.lengthSq()) parallel++;
    samples++;
  }
  // Some Lobby geometry exports normals in the tangent stream. Derive a
  // tangent frame from its UVs so the normal map still has a valid basis.
  if (parallel * 3 > samples) geometry.deleteAttribute('tangent');
}

export function addLunaEyeAtlasUV(geometry, mesh, slot) {
  const body = /^characters\/1031\/(1031309|1031313)\/mesh(?:e)?s\/sk_1031_\1(?:_lobby)?$/i.exec(mesh || '');
  if (!body || slot?.toLowerCase() !== `mi_${body[1]}_eyes_01`) return;
  const position = geometry.getAttribute('position'), uv = geometry.getAttribute('uv');
  if (!position || !uv) return;

  // Both eyes share the first UV tile. The mouth uses the next one.
  const atlas = new THREE.Float32BufferAttribute(new Float32Array(uv.count * 2), 2);
  for (let vertex = 0; vertex < uv.count; vertex++) {
    const u = uv.getX(vertex);
    const tile = u >= 1 ? 2 : position.getX(vertex) >= 0 ? 0 : 1;
    atlas.setXY(vertex, (tile + u % 1) / 3, uv.getY(vertex));
  }
  geometry.setAttribute('uv3', atlas);
}

export function repairCollapsedPreviewNormals(geometry, mesh) {
  const affected = /^(?:characters\/1016\/(1016001|1016801)\/meshes\/sk_1016_\1_lobby|characters\/(1015|1051)\/\2\d{3}\/meshes\/sk_[^/]+)$/i;
  if (!affected.test(mesh || '')) return false;
  const normal = geometry.getAttribute('normal');
  if (!geometry.getIndex() || !normal || normal.count !== geometry.getAttribute('position')?.count) return false;

  // Some cooked rigs decode with surface normals collapsed to four diagonal vectors.
  // Confirm the signature before rebuilding so a valid replacement keeps its normals.
  const collapsedY = [-.577350, -.332171, .002773, .336812];
  let first = -1, varied = false;
  for (let vertex = 0; vertex < normal.count; vertex++) {
    const x = normal.getX(vertex), y = normal.getY(vertex), z = normal.getZ(vertex);
    if (!(x < -.5 && Math.abs(x - z) < .00001)) return false;
    const direction = collapsedY.findIndex(value => Math.abs(y - value) < .00001);
    if (direction < 0) return false;
    if (first < 0) first = direction;
    else if (direction !== first) varied = true;
  }
  if (!varied) return false;

  // The existing index splits preserve the smoothed and hard-seam vertices.
  geometry.computeVertexNormals();
  geometry.deleteAttribute('tangent');
  return true;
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
  if (cape?.crystalMask) return {path: cape.crystalMask, role: 'opacity', param: 'opacitytex'};
  return {path: cape?.capeMask, role: 'opacity', param: cape?.cloak ? '1tex' : 'capemask'};
}

export function applyEyeOverlay(material, info) {
  delete material.userData.eyeShadowHeight;
  if (!material.transparent) return;
  if (eyeShadowLayer(info)) {
    material.color.setHex(0x0b0710);
    const heightOpacity = surfaceScalar(info, 'heighttotalopacity');
    material.opacity = heightOpacity === undefined ? (info.surface?.opacity ?? 1) * .48 : THREE.MathUtils.clamp(heightOpacity, 0, 1) * .25;
    const master = info.surface?.shader_master || info.surface?.parent || '';
    if (/^m_common_fakeeyeshadow$/i.test(master) && !Object.values(info.textures || {}).some(Boolean) && !previewOpacityMap(info).path) {
      const low = surfaceScalar(info, 'heightrangemin') ?? 0;
      const high = surfaceScalar(info, 'heightrangemax') ?? 1;
      if (low < high) material.userData.eyeShadowHeight = [low, high,
        Math.max(.05, surfaceScalar(info, 'heightlinearpower') ?? 1),
        THREE.MathUtils.clamp(surfaceScalar(info, 'heightuselineargradient') ?? 0, 0, 1),
        THREE.MathUtils.clamp(surfaceScalar(info, 'reverseheight') ?? 1, 0, 1)];
    }
  } else if (previewOpacityMap(info).role === 'highlight') {
    material.color.setHex(0xfcf8ff);
    material.opacity = THREE.MathUtils.clamp(surfaceScalar(info, 'opacityhighlight'), 0, 1);
  }
}

export function applyEyeShadowShader(shader, uniforms) {
  Object.assign(shader.uniforms, uniforms);
  // The eyelid strip uses UV0.y from the upper lash to the free lower edge.
  shader.vertexShader = 'varying float vAtelierEyeHeight;\n' + shader.vertexShader.replace(
    '#include <uv_vertex>', '#include <uv_vertex>\nvAtelierEyeHeight = uv.y;');
  shader.fragmentShader = `varying float vAtelierEyeHeight;
    uniform vec4 atelierEyeShadowGradient;
    uniform float atelierEyeShadowReverse;
    uniform float atelierEyeShadowActive;
  ` + shader.fragmentShader.replace('#include <alphamap_fragment>', `#include <alphamap_fragment>
    float eyelidHeight = mix(vAtelierEyeHeight, 1.0 - vAtelierEyeHeight, atelierEyeShadowReverse);
    float falloff = clamp((eyelidHeight - atelierEyeShadowGradient.x) /
      (atelierEyeShadowGradient.y - atelierEyeShadowGradient.x), 0.0, 1.0);
    float feather = mix(smoothstep(0.0, 1.0, falloff), falloff, atelierEyeShadowGradient.w);
    diffuseColor.a *= mix(1.0, pow(feather, atelierEyeShadowGradient.z), atelierEyeShadowActive);
  `);
}

export function textureRoles(info) {
  const roles = {...info.texture_roles};
  const entries = Object.entries(info.textures || {});
  const master = info.surface?.shader_master || info.surface?.parent || '';
  const hair = usesHairMaster(info);
  // Original carries raw parameters, so keep the same order as the named
  // roles supplied for Edited, including a hair DiffuseTex before its parent.
  const hairDiffuse = (hair || isHairSlot(info)) &&
    entries.filter(([name,path]) => path && canonical(name) === 'diffusetex').length === 1;
  for (const [name,path] of entries) {
    const canon = canonical(name);
    if (hairDiffuse && canon === 'diffusetex' && !roles.basecolor) roles.basecolor = path;
    for (const [role,names] of Object.entries(aliases)) if (!roles[role] && names.includes(canon)) roles[role]=path;
  }
  if (usesTransCrystal(info)) {
    const diffuse = entries.find(([name, path]) => path && canonical(name) === 'diffusetex');
    if (diffuse) roles.basecolor = diffuse[1];
  }
  const crystalPaint = paintedCrystalDiffuse(info);
  if (crystalPaint) roles.basecolor = crystalPaint;
  if (lunaCake.test(info.game_rel) && /^M_(?:1047_Pumpkin_60_001|1031_91_001)$/i.test(master)) {
    roles.basecolor = entries.find(([key, path]) => path && canonical(key) === 'basetexture1')?.[1] || roles.basecolor;
  }
  const cosmic = cosmicSurface(info);
  if (cosmic?.base && !roles.basecolor) roles.basecolor = cosmic.base;
  if (cosmic && !roles.emissive) roles.emissive = cosmic.galaxy;
  // These crystal overlays share their greyscale coverage with the effect graph.
  // Use the painted colour through that mask so the shards keep their facets.
  if (namorDitheredCrystal(info)) delete roles.emissive;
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

export function stockHairMaterial(path) {
  return typeof path === 'string' && /^Characters\/\d{4}\/\d{7}\/Materials\/(?:\w+\/)*MI_\w+$/.test(path) &&
    isHairSlot({game_rel:path});
}

export function retainedHairCard(info) {
  return !info.hair_swap && stockHairMaterial(info.game_rel) && isHairSlot(info) &&
    !/(?:^|_)(?:rim|trim|outline)(?:_|$)/i.test(info.slot_name) &&
    !info.hidden && !info.preview_hidden && !info.material_error && !info.material_warning && !info.preview_omitted &&
    !info.mapping_error && !info.material_set_override && !info.preview_game_rel &&
    !info.surface?.preview_omitted && /translucent/i.test(info.surface?.blend_mode) &&
    (!info.texture_sources || Array.isArray(info.texture_sources) && !info.texture_sources.some(row => row?.custom)) &&
    !info.dyeable && !info.textures?.DyeingTexture &&
    !hairTextureRoles(info).ao;
}

export function hairShadowSources(materials, bindings = materials) {
  const sources = new Map(), pairs = new Map(), pending = [];
  const rows = Object.entries(materials);
  // Original re-reads material parameters. Keep the evidence only while
  // both the cut and the retained card still have these exact bindings.
  const sameSlot = (row, other) => other && row.mesh_game_rel === other.mesh_game_rel &&
    row.slot_index === other.slot_index && row.slot_name === other.slot_name;
  const matches = name => sameSlot(materials[name], bindings[name]) && materials[name].game_rel === bindings[name].game_rel;
  for (const [name, info] of Object.entries(bindings)) {
    const cut = info.hair_stock_companion;
    if (cut && info.hair_swap && info.hair_part === 'cut' && !info.hair_added && materials[name]?.hair_swap &&
        matches(name) && sameSlot(info, cut) && cut.game_rel === info.hair_stock_game_rel) rows.push([null, cut]);
  }
  for (const [name, info] of rows) {
    const roles = textureRoles(info);
    const path = hairTextureRoles(info, roles).ao;
    const urls = info.texture_urls;
    const colour = urls?.basecolor || roles.basecolor;
    const opacity = urls?.opacity || roles.opacity;
    // Donor and retained face slots can point into the same atlas. A dye
    // composite is also distinct from its uncoloured input.
    const key = info.mesh_game_rel && colour && opacity && !info.dyeable && !info.textures?.DyeingTexture &&
      JSON.stringify([info.mesh_game_rel, Boolean(info.hair_swap), colour, opacity]);
    if (path) {
      const inputs = Object.keys(info.textures || {}).filter(slot => canonical(slot) === 'shadowcoloruv1');
      if (inputs.length !== 1) continue;
      const explicit = info.texture_sources?.find(row => row.slot === inputs[0]);
      const url = explicit ? (explicit.custom ? explicit.url : undefined)
        : !info.texture_roles?.ao || info.texture_roles.ao === path ? urls?.ao : undefined;
      if (explicit?.custom && !url) continue;
      const source = {path, url, version: info.tex_ver?.[path]};
      if (name === null) {
        source.stockOnly = true;
        source.url = '/api/texture_png?game_rel=' + encodeURIComponent(path) + '&original=1&max_dim=1024';
      } else sources.set(name, source);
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
    if (source?.stockOnly && !(matches(name) && retainedHairCard(materials[name]))) continue;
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
  const gemRune = [translucentTextureSlot('yggrootRune'), translucentTextureSlot('yggrootRuneAtlas')].includes(slot);
  const eyeAtlas = slot === 'eyeAtlasMap';
  const usesColour = gemRune || eyeAtlas || ['map', 'emissiveMap', 'aoMap', 'gallerySpecularMap', translucentTextureSlot('matcap'),
    translucentTextureSlot('reflection'), translucentTextureSlot('hologramColour'), translucentTextureSlot('blackHolePaint'),
    translucentTextureSlot('liningColour'), translucentTextureSlot('visorFace')].includes(slot);
  texture.colorSpace = usesColour ? THREE.SRGBColorSpace : THREE.NoColorSpace;
  if (slot === translucentTextureSlot('flipbook') || slot === 'eyeEmissiveMap' || eyeAtlas || gemRune) {
    // Local texture regions must keep a clean border at every distance.
    texture.generateMipmaps = false;
    texture.minFilter = THREE.LinearFilter;
  }
  if (slot === 'aoMap') texture.userData.hairDetail = true;
  if (['normalMap', 'roughnessMap', 'gallerySpecularMap', 'aoMap'].includes(slot)) texture.userData.surfaceDetail = true;
  texture.channel = eyeAtlas ? 3 : slot === 'aoMap' ? 1 : 0;
  texture.flipY = false;
  texture.wrapS = texture.wrapT = slot === 'eyeEmissiveMap' || eyeAtlas || gemRune ? THREE.ClampToEdgeWrapping : THREE.RepeatWrapping;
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
  delete material.userData.cosmicLuma;
  if (!material.emissiveMap) return;
  const cosmic = cosmicSurface(info);
  if (cosmic && textureRoles(info).emissive === cosmic.galaxy) {
    const master = info.surface?.shader_master || info.surface?.parent || '';
    const palette = empressGlowColours[master.toLowerCase()];
    const empressTint = palette && surfaceColour(info, palette);
    // The shared atlas contains blue RGB values. Use its brightness with the
    // Empress materials' own glow palette so it does not wash out the cloth.
    const tint = empressTint || surfaceColour(info, 'xktex2refcolor') || [1, 1, 1];
    const peak = Math.max(.001, ...tint.slice(0, 3));
    const neutral = empressTint ? .06 : .45;
    material.emissive.setRGB(...tint.slice(0, 3).map(value => neutral + (1 - neutral) * Math.max(0, value) / peak));
    material.emissiveIntensity = THREE.MathUtils.clamp(surfaceScalar(info, 'starlghtpower') ?? 1, 0, 5);
    const uv = surfaceColour(info, 'xktex2uv');
    material.userData.cosmicUV = uv?.length >= 4 ? uv.slice(0, 4) : [1, 1, 0, 0];
    material.userData.cosmicLuma = Boolean(empressTint);
    return;
  }
  const rogueCape = usesRogueSeasonTwoCape(info);
  const flowTint = rogueCape ? surfaceColour(info, 'fxflownoisecolor') : undefined;
  const color = rgb ?? info.colors?.[emissiveColorIndex(info.colors)]?.rgba ??
    info.inherited_colors?.[emissiveColorIndex(info.inherited_colors)]?.rgba ?? flowTint ?? [1, 1, 1];
  material.emissive.setRGB(...color.slice(0, 3).map(value => Math.max(0, value)), THREE.LinearSRGBColorSpace);
  const scalar = info.scalars?.find(scalar => /^emissivestrength$/i.test((scalar.name || '').replace(/[^a-z0-9]/gi, '')))
    ?? info.scalars?.find(scalar => /emiss.*stre|glow.*stre/i.test(scalar.name || ''));
  let strength = scalar?.value ?? surfaceScalar(info, 'emissivestrength');
  if (material.translucency?.kind === 'infinityThingEyes' && Number.isFinite(strength)) {
    // Tone down the game's HDR emission so the small white glint is visible.
    strength = Math.sqrt(Math.max(0, strength)) * .36;
  }
  // The plain emissive map supplies coverage. The cape's flow supplies the glow colour and gain.
  if (rogueCape) strength ??= surfaceScalar(info, 'flownoiseswitch') === 0 ? 0 : surfaceScalar(info, 'flownoiseintensity');
  // Zero disables emission. A minimum brightness turns unused skin masks into
  // white tattoos, and also brightens effects authored with a small strength.
  material.emissiveIntensity = Number.isFinite(strength) ? Math.max(0, strength) : 1;
}

export function applySurface(material, info) {
  const details = characterSurfaceDetails(info);
  material.translucency = previewEffects(info);
  if (material.translucency?.kind === 'yggrootRuneAtlas' && !material.userData.yggrootVertexColours) {
    material.translucency = null;
  }
  material.userData.hairSurface = Boolean(details.hair);
  const surface=info.surface;
  if (!surface) return;
  if (material.userData.yggrootVertexColours) {
    material.vertexColors = /^M_1027301_Gem_Merge$/i.test(surface.shader_master || surface.parent || '');
  }
  material.transparent=/translucent|additive|alphacomposite/i.test(surface.blend_mode || '');
  material.opacity=surface.opacity ?? 1;
  if (/^M_1066500_CapeGlass$/i.test(surface.shader_master || surface.parent || '') &&
      /^Characters\/1066\/1066500\/Materials\/(?:Lobby\/)?MI_1066500_Equip_07$/i.test(info.game_rel)) {
    material.opacity *= THREE.MathUtils.clamp(surfaceScalar(info, 'glassopacity') ?? 1, 0, 1);
  }
  if (/^M_Common_Glass$/i.test(surface.shader_master || surface.parent || '') &&
      gummyGlassMaterial.test(info.game_rel)) {
    material.opacity *= THREE.MathUtils.clamp(surfaceScalar(info, 'glassopacity') ?? 1, 0, 1);
  }
  if (material.translucency?.opacity !== undefined) material.opacity *= material.translucency.opacity;
  if (cosmicSurface(info)?.cloak) material.opacity *= THREE.MathUtils.clamp(surfaceScalar(info, 'overallalpha') ?? 1, 0, 1);
  material.alphaTest=/masked/i.test(surface.blend_mode || '') ? surface.mask_clip ?? .3333 : 0;
  if (material.translucency?.foxTail) {
    material.transparent = true;
    material.alphaTest = 0;
  }
  if (namorDitheredCrystal(info)) {
    material.transparent = true;
    material.opacity *= .65;
    material.alphaTest = 0;
  }
  const phoenixForce = phoenixForceMesh.test(info.mesh_game_rel || '');
  // The contour of Ice Phoenix's underlying leg surface breaks through the
  // closely fitted glass overlay in both the gameplay and Lobby forms.
  material.userData.skipGalleryContour = phoenixForce ||
    /^Characters\/1054\/1054301\/Materials\/(?:Lobby\/)?MI_1054301_Equip_01$/i.test(info.game_rel);
  if (phoenixForce) {
    material.toneMapped = false;
    // The masked figure and sculpted hair core must occlude their own flame
    // cards. The cards retain soft coverage for the tips and wind trails.
    material.transparent = !['phoenixForce', 'phoenixForceCrown'].includes(material.translucency?.kind);
    material.alphaTest = 0;
    if (!material.translucency && !textureRoles(info).basecolor) material.opacity = 0;
  }
  material.depthWrite=!material.transparent;
  material.side=surface.two_sided ? THREE.DoubleSide : THREE.FrontSide;
  material.blending=/additive/i.test(surface.blend_mode || '') ? THREE.AdditiveBlending : THREE.NormalBlending;
  if (details.normal) {
    const scale = previewNormalStrength(info);
    material.normalScale.set(scale, -scale); // DirectX green channel convention
  }
  material.needsUpdate=true;
}
