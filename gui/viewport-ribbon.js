// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import * as THREE from 'three';

export function flowRibbonPreview(master, textures, scalar, colour, procedural) {
  if (!/^m_1030300_(?:26_002|97_001)$/i.test(master) || !textures.get('basetexture1')) return null;

  const coordinates = name => {
    const values = colour(name, []);
    return [values[0] ?? 1, values[1] ?? 1, THREE.MathUtils.degToRad(values[2] ?? 0)];
  };
  const movement = name => {
    const values = colour(name, []);
    return [values[0] ?? 0, values[1] ?? 0, values[2] ?? 0, values[3] ?? 0];
  };
  const unit = name => THREE.MathUtils.clamp(scalar(name) ?? 1, 0, 1);
  const power = name => Math.max(.05, scalar(name) ?? 1);
  const noise = Math.max(0, scalar('basenoise01strength') ?? 0);
  const plume = /_97_001$/i.test(master);
  // The 97 graph's lobby endpoint is the revealed plume in the game.
  const dissolve = scalar('dissolve') ?? (plume ? 1 : 0);
  const threshold = THREE.MathUtils.clamp(plume ? 1 - dissolve : dissolve, 0, 1);
  return procedural(plume ? 'flowPlume' : 'flowRibbon', {
    ribbonBase: 'basetexture1', ribbonDetail: 'basetexture2', ribbonMask: 'mask', ribbonDissolve: 'dissolve01',
    ...(noise > 0 ? {ribbonNoise: 'basenoisetex01'} : {}),
  }, {
    atelierRibbonUV: coordinates('uvtilebase01'),
    atelierRibbonMovement: movement('uvspeedoffsetbase01'),
    atelierRibbonDetailUV: coordinates('uvtilebase02'),
    atelierRibbonDetailMovement: movement('uvspeedoffsetbase02'),
    atelierRibbonMaskUV: coordinates('uvtilingrmask'),
    atelierRibbonMaskMovement: movement('uvsomask'),
    atelierRibbonDissolveUV: coordinates('uvtilingrdissolve01'),
    atelierRibbonDissolveMovement: movement('uvsodissolve01'),
    atelierRibbonNoiseUV: coordinates('base01noiseuvr'),
    atelierRibbonNoiseMovement: movement('base01noiseuvs'),
    atelierRibbonLayer: [power('base01power'), Math.max(0, scalar('base01strength') ?? 1),
      power('base02power'), noise],
    atelierRibbonMaskPower: power('maskpower'),
    atelierRibbonDissolve: [threshold,
      THREE.MathUtils.clamp(scalar('uvdissolvedirmasklerp') ?? 0, 0, 1),
      (scalar('uvdissolvedirrotator') ?? 0) * 2 * Math.PI, 1 / Math.max(2, scalar('edgesharpness') ?? 4)],
    atelierRibbonSteps: [scalar('step1') ?? .85, scalar('step2') ?? .5, scalar('step3') ?? .2],
    atelierRibbonSoftness: ['step1smooth', 'step2smooth', 'step3smooth'].map(name => Math.max(.001, scalar(name) ?? .15)),
    atelierRibbonAlpha: [unit('step1alpha'), unit('step2alpha'), unit('step3alpha')],
    atelierRibbonHigh: colour('step1color', [1, 1, 1]).slice(0, 3),
    atelierRibbonMid: colour('step2color', [.5, .5, .5]).slice(0, 3),
    atelierRibbonLow: colour('step3color', [.15, .15, .15]).slice(0, 3),
    atelierRibbonLine: colour('linercolor02', plume ? [1, 1, 1] : [0, 0, 0]).slice(0, 3),
    ...(plume ? {atelierRibbonPlumeTint: colour('linercolor01', [.14, .17, .23]).slice(0, 3)} : {}),
    atelierRibbonEmission: Math.max(0, scalar('emissivecolorstrength') ?? 1),
  });
}

export function flowRibbonLayers(kind, has, maps) {
  if (kind !== 'flowRibbon' && kind !== 'flowPlume') return null;
  const plume = kind === 'flowPlume';
  if (!has('ribbonBase') || ['ribbonMask', 'ribbonDissolve'].some(name => maps[name] && !has(name))) return null;
  return {
    vertexDeclarations: plume ? `
      #ifndef USE_UV1
        attribute vec2 uv1;
      #endif
      varying vec2 vAtelierRibbonUV1;
    ` : '',
    vertexUV: plume ? 'vAtelierRibbonUV1 = uv1;' : '',
    declarations: `
      ${plume ? 'varying vec2 vAtelierRibbonUV1;' : ''}
      vec2 atelierRibbonCoords(vec2 uv, vec3 transform, vec4 movement) {
        vec2 tiled = (uv - .5) * transform.xy;
        float sine = sin(transform.z), cosine = cos(transform.z);
        return mat2(cosine, sine, -sine, cosine) * tiled + .5 + movement.xy * atelierFxTime + movement.zw;
      }
    `,
    surface: `
      vec2 ribbonUV = vAtelierFxUV;
      ${plume ? 'if (any(notEqual(vAtelierRibbonUV1, vec2(0.0)))) ribbonUV = vAtelierRibbonUV1;' : ''}
      vec2 baseUV = atelierRibbonCoords(ribbonUV, atelierRibbonUV, atelierRibbonMovement);
      ${has('ribbonNoise') ? `
        vec2 noiseUV = atelierRibbonCoords(ribbonUV, atelierRibbonNoiseUV, atelierRibbonNoiseMovement);
        baseUV += (texture2D(atelier_ribbonNoise, noiseUV).rg - .5) * atelierRibbonLayer.w;
      ` : ''}
      // These cooked ribbon textures store their shapes in red with solid alpha.
      float shape = texture2D(atelier_ribbonBase, baseUV).r;
      float signal = pow(shape, atelierRibbonLayer.x) * atelierRibbonLayer.y;
      ${has('ribbonDetail') ? `
        vec2 detailUV = atelierRibbonCoords(ribbonUV, atelierRibbonDetailUV, atelierRibbonDetailMovement);
        float detail = pow(texture2D(atelier_ribbonDetail, detailUV).r, atelierRibbonLayer.z);
        signal = mix(signal, max(signal, detail), .5);
      ` : ''}
      float coverage = smoothstep(.015, .32, shape);
      ${has('ribbonMask') ? `
        vec2 maskUV = atelierRibbonCoords(vAtelierFxUV, atelierRibbonMaskUV, atelierRibbonMaskMovement);
        coverage *= pow(texture2D(atelier_ribbonMask, maskUV).r, atelierRibbonMaskPower);
      ` : ''}
      // The directional ramp uses the section's primary UV even when the plume
      // pattern tiles along a separate UV set. Keep the surviving edge at 1.
      float angle = atelierRibbonDissolve.z;
      vec2 axis = vec2(cos(angle), sin(angle));
      float direction = dot(clamp(vAtelierFxUV, 0., 1.) - .5, axis)
        / (abs(axis.x) + abs(axis.y)) + .5;
      ${has('ribbonDissolve') ? `
        vec2 dissolveUV = atelierRibbonCoords(ribbonUV, atelierRibbonDissolveUV, atelierRibbonDissolveMovement);
        float dissolveNoise = texture2D(atelier_ribbonDissolve, dissolveUV).r;
      ` : 'float dissolveNoise = 1.;'}
      float dissolveSignal = mix(dissolveNoise, direction, atelierRibbonDissolve.y);
      float dissolve = smoothstep(atelierRibbonDissolve.x - 2. * atelierRibbonDissolve.w,
        atelierRibbonDissolve.x, dissolveSignal);
      vec3 bands = smoothstep(atelierRibbonSteps - atelierRibbonSoftness, atelierRibbonSteps, vec3(signal));
      vec3 tint = mix(atelierRibbonLow * bands.z, atelierRibbonMid, bands.y);
      tint = mix(tint, atelierRibbonHigh, bands.x);
      float alpha = mix(mix(atelierRibbonAlpha.z, atelierRibbonAlpha.y, bands.y), atelierRibbonAlpha.x, bands.x);
      float edge = min(vAtelierFxUV.y, 1. - vAtelierFxUV.y);
      diffuseColor.rgb = vec3(0.);
      diffuseColor.a *= alpha * coverage * dissolve * smoothstep(0., .075, edge);
      ${plume ? `
        diffuseColor.a *= mix(.30, .75, smoothstep(.03, .24, signal))
          * (1. - smoothstep(.9, 1., atelierRibbonDissolve.x));
      ` : ''}
    `,
    emission: `
      vec3 ribbonLight = tint + atelierRibbonLine * bands.x * bands.y * .25;
      ${plume ? `
        // Bring out the strata near the bright end of the plume's greyscale wave.
        float sheen = smoothstep(.815, .85, shape);
        vec3 icyWave = mix(atelierRibbonPlumeTint * .8, atelierRibbonLine * .23, sheen);
        ribbonLight = mix(icyWave, tint * .35, .10) * vec3(1.02, 1.19, 1.42);
      ` : ''}
      totalEmissiveRadiance += ribbonLight * atelierRibbonEmission;
    `,
  };
}
