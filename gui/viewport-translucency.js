// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import * as THREE from 'three';
import { flowRibbonLayers } from './viewport-ribbon.js';
import { compileWarlockRing } from './viewport-warlock.js';

function proceduralLayers(kind, has, maps) {
  if (kind === 'jeffGoggleCover') {
    // Approximate the glass cover with the authored centre and edge opacities.
    return {surface: `
      float coverFacing = abs(dot(normal, normalize(vViewPosition)));
      float coverEdge = pow(1.0 - clamp(coverFacing, 0., 1.), 2.);
      diffuseColor.a *= mix(atelierCoverMin, atelierCoverMax, coverEdge);
    `, emission: ''};
  }
  if (kind === 'jeffVisor') {
    const surface = has('visorFace') ? `
      vec4 visorFace = texture2D(atelier_visorFace, vAtelierFxUV);
      diffuseColor.rgb = mix(diffuseColor.rgb, visorFace.rgb, visorFace.a);
    ` : '';
    return {surface, emission: ''};
  }
  if (kind === 'astralGunGlass' && has('astralGunMask')) {
    // The inlay adds its masked emissive light over the painted barrel.
    return {
      surface: `
        vec2 gunMaskUV = vAtelierFxUV * atelierAstralGunMaskUV.xy + atelierAstralGunMaskUV.zw;
        float gunMask = texture2D(atelier_astralGunMask, gunMaskUV).r;
        diffuseColor.a *= atelierAstralGunOpacity * pow(gunMask, atelierAstralGunMaskPower);
      `,
      emission: '',
      lighting: `
        ${has('astralGunFlow') ? `
          vec2 gunFlowUV = vAtelierFxUV * atelierAstralGunFlowUV.xy + atelierAstralGunFlowUV.zw * atelierFxTime;
          float gunFlow = texture2D(atelier_astralGunFlow, fract(gunFlowUV)).r;
        ` : 'float gunFlow = 0.0;'}
        outgoingLight = atelierAstralGunTint + atelierAstralGunFlowTint * gunFlow * atelierAstralGunFlowStrength;
      `,
    };
  }
  if (kind === 'thorHammerDisplay' && has('hammerDisplay')) {
    return {
      surface: `
        vec3 panelMask = texture2D(atelier_hammerDisplay, vAtelierFxUV).rgb;
        float lettering = smoothstep(.05, .68, panelMask.g);
        float panel = max(panelMask.r, panelMask.b);
        diffuseColor.rgb = atelierHammerPanel * .18;
        diffuseColor.a *= max(lettering, .48 * panel);
      `,
      emission: `
        totalEmissiveRadiance += atelierHammerPanel * panel * atelierHammerGlow.x
          + atelierHammerLettering * lettering * atelierHammerGlow.y;
      `,
    };
  }
  if (kind === 'punisherVisor') {
    const layers = has('visorSweep') && has('visorHex') ? `
      vec2 sweepUV = vAtelierFxUV * atelierPunisherSweep.xy + atelierPunisherSweep.zw;
      vec2 hexUV = (vAtelierFxUV - .5) * atelierPunisherHex.xy;
      hexUV = mat2(atelierPunisherHex.z, atelierPunisherHex.w, -atelierPunisherHex.w, atelierPunisherHex.z) * hexUV
        + .5 + atelierPunisherScroll.xy * atelierFxTime;
      float sweep = pow(texture2D(atelier_visorSweep, fract(sweepUV)).r, atelierPunisherLayers.x) * atelierPunisherLayers.y;
      float grid = pow(texture2D(atelier_visorHex, fract(hexUV)).r, atelierPunisherLayers.z) * atelierPunisherLayers.w;
    ` : 'float sweep = 0.0; float grid = 0.0;';
    return {
      surface: layers + `
        diffuseColor.rgb = atelierPunisherVisorTint * .32;
        diffuseColor.a *= clamp(.64 + .16 * sweep + .19 * grid, 0., .95);
      `,
      emission: 'totalEmissiveRadiance += atelierPunisherVisorTint * (.20 + .32 * sweep + .68 * grid);',
    };
  }
  if (kind === 'lunaCrystal' && has('crystalLines')) {
    return {
      surface: 'diffuseColor.rgb *= mix(vec3(1.0), atelierCrystalRamp, .65);',
      emission: `totalEmissiveRadiance += texture2D(atelier_crystalLines, vAtelierFxUV).r
        * atelierCrystalLine * atelierCrystalEmission;`,
    };
  }
  if (kind === 'chaosPhoenixFabric') {
    // The galaxy mask isolates the fabric. Soften the bright pink highlights
    // in the studio while retaining the painted armour and its reflection.
    const lighting = has('chaosFabricMask') ? `
      float fabricCoverage = smoothstep(.05, .18, texture2D(atelier_chaosFabricMask, vAtelierFxUV).r);
      vec3 fabricLight = vec3(.43, .65, .48) * outgoingLight / (1. + 2. * outgoingLight);
      outgoingLight = mix(outgoingLight, fabricLight, fabricCoverage);
    ` : '';
    return {surface: '', emission: '', lighting};
  }
  if (kind === 'frozenDemonVisor') {
    return {
      surface: `
        float visorFacing = abs(dot(nonPerturbedNormal, normalize(vViewPosition)));
        float visorRim = pow(1. - clamp(visorFacing, 0., 1.), atelierVisorPower);
        diffuseColor.a = max(diffuseColor.a, .24 + visorRim * .48);
      `,
      emission: 'totalEmissiveRadiance += atelierVisorTint + atelierVisorRim * visorRim * .9;',
    };
  }
  if (kind === 'sunshineTank') {
    return {
      surface: `
        float tankFacing = abs(dot(nonPerturbedNormal, normalize(vViewPosition)));
        float tankRim = pow(1. - clamp(tankFacing, 0., 1.), 2.);
        diffuseColor.rgb = mix(atelierTankTint, atelierTankHighlight, .18 + .26 * tankRim);
        diffuseColor.a = clamp(.36 + atelierTankOpacity + .18 * tankRim, 0., 1.);
      `,
      emission: 'totalEmissiveRadiance += atelierTankTint * .38 + atelierTankHighlight * tankRim * .13;',
    };
  }
  if (kind === 'phoenixDemonShoulder' && has('phoenixFire') && has('phoenixEdge')) {
    return {
      surface: '',
      emission: `
        vec2 fireUV = vAtelierFxUV * atelierPhoenixUV.xy + atelierPhoenixUV.zw * atelierFxTime;
        float fire = texture2D(atelier_phoenixFire, vAtelierFxUV).r;
        float edge = texture2D(atelier_phoenixEdge, vAtelierFxUV).r;
        float flame = ${has('phoenixNoise') ? 'texture2D(atelier_phoenixNoise, fireUV).r' : '.5'};
        totalEmissiveRadiance += atelierPhoenixFire * fire * (1.25 + 2. * flame)
          + atelierPhoenixEdge * edge * (.24 + .35 * flame);
      `,
    };
  }
  if (kind === 'phoenixForce' || kind === 'phoenixForceCrown') {
    const figure = kind === 'phoenixForce';
    const heightVarying = figure ? 'varying float vForceHeight;\n' : '';
    return {
      declarations: heightVarying,
      vertexDeclarations: heightVarying,
      vertexUV: figure ? 'vForceHeight = position.y;' : '',
      surface: '',
      emission: '',
      lighting: `
        float facing = clamp(dot(normal, normalize(vViewPosition)), 0., 1.);
        float rim = pow(1. - facing, 2.2);
        float shade = smoothstep(-.35, .85, dot(normal, normalize(vec3(.22, .61, .76))));
        ${kind === 'phoenixForceCrown' ? 'outgoingLight = atelierForceTint * (.36 + .56 * shade + .10 * rim);' : `
          vec2 smokeUV = vAtelierFxUV * vec2(1.5, 1.1) - vec2(.035, .12) * atelierFxTime;
          float density = ${has('forceSmoke') ? 'texture2D(atelier_forceSmoke, smokeUV).r' : '.5'};
          float mask = ${has('forceMask') ? 'texture2D(atelier_forceMask, vAtelierFxUV).r' : '1.0'};
          float bodyGradient = smoothstep(.21, .9, vForceHeight);
          vec3 tail = atelierForceTail / max(1., max(atelierForceTail.r, max(atelierForceTail.g, atelierForceTail.b)));
          vec3 pigment = mix(tail, atelierForceTint, bodyGradient);
          outgoingLight = pigment * (.54 + .78 * shade + .19 * density)
            + atelierForceRim * rim * (.035 + .085 * mask);
          ${has('forceStars') ? 'outgoingLight += atelierForceStars * texture2D(atelier_forceStars, smokeUV * 1.5).r * .48;' : ''}
        `}
      `,
    };
  }
  if (kind === 'makerFluid') {
    // Preview the Niagara FluidCell motion inside the existing lenses with a continuous field.
    return {
      declarations: `
        vec4 makerLensSample(vec4 lens, vec3 fluidUV) {
          vec2 aperture = (vAtelierFxUV - lens.xy) / lens.zw;
          return vec4(aperture, (aperture - fluidUV.xy) * fluidUV.z);
        }
        vec4 makerNearestLens(vec4 first, vec4 second) {
          return dot(second.xy, second.xy) < dot(first.xy, first.xy) ? second : first;
        }
        float makerMergeCells(float a, float b) {
          float overlap = max(.12 - abs(a - b), 0.);
          return min(a, b) - overlap * overlap / .48;
        }
      `,
      surface: `
        vec4 makerLens = makerLensSample(atelierMakerFront, atelierMakerFluidFront);
        makerLens = makerNearestLens(makerLens, makerLensSample(atelierMakerBack, atelierMakerFluidBack));
        makerLens = makerNearestLens(makerLens, makerLensSample(atelierMakerClavicleFront, vec3(0., 0., 1.25)));
        makerLens = makerNearestLens(makerLens, makerLensSample(atelierMakerClavicleBack, vec3(0., 0., 1.25)));
        float makerRadius = length(makerLens.xy);
        float makerCoverage = 1. - smoothstep(.91, 1., makerRadius);
        diffuseColor.rgb *= 1. - .97 * makerCoverage;
      `,
      emission: `
        if (makerCoverage > 0.) {
          float drift = atelierFxTime * .75 + step(.5, vAtelierFxUV.y) * 1.9;
          vec2 interior = makerLens.zw + nonPerturbedNormal.xy * vec2(.10, -.10);
          float cells = 1.;
          for (int i = 0; i < 6; i++) {
            float index = float(i);
            float phase = index * 2.4 + drift * (.74 + .15 * index);
            vec2 orbit = vec2(cos(phase), sin(phase * .92 + index * .18));
            float orbitRadius = mix(.14, .63, fract(index * .42 + .12));
            float radius = mix(.058, .143, fract(index * .71 + .68));
            radius *= 1. + .28 * sin(drift * 1.6 + index);
            float cell = length((interior - orbitRadius * orbit) * vec2(1., 1.14)) - radius;
            cells = makerMergeCells(cells, cell);
          }
          float insideCell = 1. - smoothstep(-.011, .020, cells);
          float cellEdge = 1. - smoothstep(.008, .032, abs(cells + .014));
          float innerLight = 1. - smoothstep(.12, 1.10, length(makerLens.zw));
          vec3 fluid = mix(vec3(.012, .14, .37), vec3(.13, .85, 1.52), innerLight);
          vec3 cellTint = vec3(.0008, .0015, .003) + vec3(.013, .062, .13) * cellEdge;
          float rim = smoothstep(.69, .91, makerRadius) * (1. - smoothstep(.93, .99, makerRadius));
          vec3 light = mix(fluid + vec3(.09, .65, 1.14) * rim, cellTint, insideCell);
          totalEmissiveRadiance = mix(totalEmissiveRadiance, light, makerCoverage);
        }
      `,
    };
  }
  if (kind === 'skeleSaurusGlow' && has('skeleMask') && has('skeleFlow')) {
    return {surface: '', emission: `
      vec2 skeleUV = vAtelierFxUV * atelierSkeleFlowUV.xy + atelierSkeleFlowUV.zw * atelierFxTime * .15;
      float skeleFlow = texture2D(atelier_skeleFlow, skeleUV).r;
      float skeleMask = texture2D(atelier_skeleMask, vAtelierFxUV * atelierSkeleMaskUV.xy + atelierSkeleMaskUV.zw).r;
      ${has('skeleNoise') ? 'skeleFlow *= mix(.65, 1.0, texture2D(atelier_skeleNoise, skeleUV).r);' : ''}
      totalEmissiveRadiance += atelierSkeleLight * atelierSkeleStrength * pow(skeleMask, atelierSkeleMaskPower)
        * mix(.45, 1.4, skeleFlow);
    `};
  }
  if (kind === 'torchCrownFlame') {
    if (!has('torchCrownAtlas')) return {surface: 'diffuseColor.a = 0.;', emission: ''};
    return {
      surface: `
        float frame = mod(floor(atelierFxTime * 24.), 30.);
        vec2 cell = vec2(mod(frame, 6.), floor(frame / 6.));
        vec2 atlasUV = vec2(vAtelierFxUV.x, 1. - vAtelierFxUV.y);
        vec4 fire = texture2D(atelier_torchCrownAtlas, (cell + .10 + .80 * atlasUV) / vec2(6., 5.));
        diffuseColor.a = fire.a * smoothstep(.0, .19, vAtelierFxUV.y);
      `,
      emission: 'totalEmissiveRadiance += mix(vec3(.989, .219, .065), vec3(1.5, .85, .20), smoothstep(.52, .92, fire.r)) * 1.8;',
    };
  }
  if (kind === 'torchArmFlame') {
    if (!Object.keys(maps).every(has)) return {surface: 'diffuseColor.a = 0.;', emission: ''};
    return {
      surface: `
        vec2 flameUV = vAtelierFxUV * vec2(2., .7) + vec2(.04, .56) * atelierFxTime;
        float flameWarp = texture2D(atelier_torchFlameNoise, flameUV).r;
        float trail = texture2D(atelier_torchFlameTrail, flameUV + vec2(.19 * flameWarp, .0)).r;
        float tip = smoothstep(.0, .20, vAtelierFxUV.y) * (1. - smoothstep(.65, 1., vAtelierFxUV.y));
        float flame = smoothstep(.27, .80, trail * .74 + flameWarp * .38);
        diffuseColor.a = flame * tip * texture2D(atelier_torchFlameMask, vAtelierFxUV).r;
      `,
      emission: 'totalEmissiveRadiance += mix(vec3(1., .037, 0.), vec3(5., 3.779, 0.), flame * flame);',
    };
  }
  if (kind === 'torchHeat') {
    if (!has('torchCells')) return {surface: '', emission: ''};
    return {
      surface: `
        float torchEdge = pow(1. - clamp(dot(nonPerturbedNormal, normalize(vViewPosition)), 0., 1.), 2.);
        float torchRimCoverage = min(1., length(atelierTorchRim) * atelierTorchHeat)
          * smoothstep(.12, .8, torchEdge);
        diffuseColor.rgb *= 1. - .76 * torchRimCoverage;
        diffuseColor.rgb *= mix(vec3(1.), sqrt(max(atelierTorchFlame, vec3(0.))), atelierTorchWarmth);
      `,
      emission: `
        vec2 torchUV = vAtelierFxUV * 2. + vec2(0., -.15) * atelierFxTime;
        float cells = texture2D(atelier_torchCells, torchUV).r;
        float heatNoise = ${has('torchNoise') ? 'texture2D(atelier_torchNoise, torchUV * 1.5).r' : '.5'};
        totalEmissiveRadiance += atelierTorchHeat * (diffuseColor.rgb * atelierTorchPaint
          + atelierTorchBase * (.16 + .24 * heatNoise)
          + atelierTorchFlame * atelierTorchWarmth * (.12 + .23 * heatNoise)
          + atelierTorchRim * (.52 * torchEdge + .28 * smoothstep(.35, .8, torchEdge)
            + .12 * smoothstep(.65, .95, cells) * heatNoise));
      `,
    };
  }
  if (kind === 'infinityHulk') {
    if (!has('infinityCracks')) return {surface: '', emission: ''};
    return {
      surface: '',
      emission: `
        float crack = pow(texture2D(atelier_infinityCracks, vAtelierFxUV).r, atelierInfinityPower);
        ${has('infinityNoise') ? `
          vec2 crackUV = vAtelierFxUV * atelierInfinityUV.xy + atelierInfinityUV.zw * atelierFxTime;
          crack *= mix(.55, 1.0, texture2D(atelier_infinityNoise, crackUV).r);
        ` : ''}
        totalEmissiveRadiance += atelierInfinityTint * crack * atelierInfinityStrength;
      `,
    };
  }
  if (kind === 'gummyJelly' && has('gummyMatcap')) {
    return {
      surface: `
        vec2 gummyUv = normal.xy * vec2(.49, -.49) + .5;
        float gummyHighlight = texture2D(atelier_gummyMatcap, gummyUv).r;
        float gummyEdge = pow(1.0 - clamp(abs(dot(normal, normalize(vViewPosition))), 0.0, 1.0),
          atelierGummyFresnel);
      `,
      emission: `
        totalEmissiveRadiance += .40 * atelierGummyTint * smoothstep(.12, .9, gummyHighlight)
          + atelierGummyRim * gummyEdge;
      `,
    };
  }
  if (kind === 'infinityThingEyes') {
    return {
      surface: '',
      emission: `
        vec2 iris = (vAtelierFxUV - .5) / atelierIrisRadius;
        vec2 glint = abs(iris - vec2(-.28, .30));
        float ray = min(glint.x + 3.0 * glint.y, glint.y + 3.0 * glint.x);
        float sparkle = (1.0 - smoothstep(.06, .39, ray)) * (1.0 - smoothstep(.74, 1.0, length(iris)));
        totalEmissiveRadiance = mix(totalEmissiveRadiance, vec3(2.5, 3.5, 4.0), sparkle);
      `,
    };
  }
  if (kind === 'yggrootRune' || kind === 'yggrootRuneAtlas') {
    if (!has(kind)) return {surface: '', emission: ''};
    const atlas = kind === 'yggrootRuneAtlas';
    return {
      declarations: atlas ? 'varying vec2 vAtelierRuneUV;\n' : '',
      vertexDeclarations: atlas ? 'attribute vec2 atelierRuneUV; varying vec2 vAtelierRuneUV;\n' : '',
      vertexUV: atlas ? 'vAtelierRuneUV = atelierRuneUV;' : '',
      surface: `
        vec4 rune = texture2D(atelier_${kind}, ${atlas ? 'vAtelierRuneUV' : 'vAtelierFxUV'});
        float facing = abs(dot(normal, normalize(vViewPosition)));
        float runeLight = rune.a * smoothstep(.10, .80, facing);
        diffuseColor.rgb *= .60 + .22 * facing;
      `,
      emission: 'totalEmissiveRadiance += rune.rgb * runeLight * 1.25;',
    };
  }
  if (kind === 'stdAdv' && has('advBase') && has('advDetail') && Object.keys(maps).every(has)) {
    const read = (sampler, uv, movement) => `texture2D(atelier_${sampler}, atelierAdvCoords(${uv}, ${movement}))`;
    return {
      declarations: `
        vec2 atelierAdvCoords(vec3 transform, vec4 movement) {
          vec2 tiled = (vAtelierFxUV - .5) * transform.xy;
          float sine = sin(transform.z), cosine = cos(transform.z);
          return mat2(cosine, sine, -sine, cosine) * tiled + .5 + movement.xy * atelierFxTime + movement.zw;
        }
        float atelierAdvStep(float density, vec3 stage) {
          float threshold = 1. - stage.x;
          return smoothstep(threshold - stage.y, threshold + stage.y, density) * step(.001, stage.x);
        }
      `,
      surface: `
        vec2 baseUV = atelierAdvCoords(atelierAdvBaseUV, atelierAdvBaseMotion);
        baseUV.x += (vAtelierFxUV.y - .5) * atelierAdvWarp.w;
        ${has('advWarp') ? `
          float warp = pow(${read('advWarp', 'atelierAdvWarpUV', 'atelierAdvWarpMotion')}.r, atelierAdvWarp.y) - .5;
          ${has('advWarpMask') ? `warp *= ${read('advWarpMask', 'atelierAdvWarpMaskUV', 'atelierAdvWarpMaskMotion')}.r;` : ''}
          baseUV += vec2(warp, -warp) * atelierAdvWarp.x;
        ` : ''}
        vec4 primary = texture2D(atelier_advBase, baseUV);
        vec4 secondary = ${read('advDetail', 'atelierAdvDetailUV', 'atelierAdvDetailMotion')};
        float firstLayer = pow(primary.r, atelierAdvLayer.x) * primary.a * atelierAdvLayer.y;
        float secondLayer = pow(secondary.r, atelierAdvLayer.z) * secondary.a * atelierAdvLayer.w;
        ${has('advDetailMask') ? `secondLayer *= ${read('advDetailMask', 'atelierAdvDetailMaskUV', 'atelierAdvDetailMaskMotion')}.r;` : ''}
        float density = clamp(firstLayer * mix(1., .45 + .55 * min(secondLayer, 1.), min(atelierAdvLayer.w, 1.)), 0., 1.);
        float mask = ${has('advMask') ? read('advMask', 'atelierAdvMaskUV', 'atelierAdvMaskMotion') + '.r' : '1.0'};
        float progress = atelierAdvDissolve.x;
        vec2 dissolveAxis = vec2(cos(atelierAdvDissolve.w), sin(atelierAdvDissolve.w));
        float direction = clamp(.5 + dot(fract(vAtelierFxUV) - .5, dissolveAxis), 0., 1.);
        float dissolveSample = ${has('advDissolve') ? read('advDissolve', 'atelierAdvDissolveUV', 'atelierAdvDissolveMotion') + '.r' : 'primary.r'};
        dissolveSample = mix(direction, dissolveSample, atelierAdvDissolve.z);
        ${has('advDissolveNoise') ? `dissolveSample += (${read('advDissolveNoise', 'atelierAdvDissolveNoiseUV', 'atelierAdvDissolveNoiseMotion')}.r - .5)
          * atelierAdvWarp.z;` : ''}
        float feather = .08 + .25 / atelierAdvDissolve.y;
        float remaining = mix(1., smoothstep(progress - feather, progress + feather, dissolveSample), smoothstep(0., .25, progress))
          * (1. - smoothstep(.92, 1., progress));
        float firstStep = atelierAdvStep(density, atelierAdvFirstStep);
        float secondStep = atelierAdvStep(density, atelierAdvSecondStep);
        float thirdStep = atelierAdvStep(density, atelierAdvThirdStep);
        vec3 tint = mix(atelierAdvBaseTint, atelierAdvFirstTint, firstStep);
        tint = mix(mix(tint, atelierAdvSecondTint, secondStep), atelierAdvThirdTint, thirdStep);
        float stepAlpha = mix(1., atelierAdvFirstStep.z, firstStep);
        stepAlpha = mix(mix(stepAlpha, atelierAdvSecondStep.z, secondStep), atelierAdvThirdStep.z, thirdStep);
        diffuseColor.rgb = atelierAdvBaseTint * atelierAdvSurface.y;
        diffuseColor.a *= min(1., density * 1.65) * mask * remaining * stepAlpha * atelierAdvSurface.x;
      `,
      emission: 'totalEmissiveRadiance += tint * atelierAdvSurface.z * mix(.55, 1., density);',
    };
  }
  if (kind === 'zombieCloak' && has('cloakCoverage') && has('cloakSmoke')) {
    return {
      surface: `
        vec2 smokeUV = vAtelierFxUV * atelierSmokeUV.xy + atelierSmokeUV.zw * atelierFxTime;
        float smoke = pow(texture2D(atelier_cloakSmoke, smokeUV).r, atelierSmokePower);
        float coverage = texture2D(atelier_cloakCoverage, vAtelierFxUV).r;
        diffuseColor.rgb = atelierSmokeTint + atelierSmokeDetailTint * smoke * .04;
        diffuseColor.a *= coverage * mix(.42, 1., smoke) * atelierSmokeOpacity;
      `,
      emission: 'totalEmissiveRadiance += atelierSmokeEdgeTint * pow(smoke, 4.) * .2;',
    };
  }
  const arcana = kind === 'arcanaForearms';
  const astralCape = kind === 'astralCapeGalaxy';
  const galaxyLining = has('liningColour') ? `if (!gl_FrontFacing) diffuseColor.rgb =
    texture2D(atelier_liningColour, vAtelierFxUV).rgb${astralCape ? ' * atelierGalaxyLiningTint' : ''};` : '';
  if ((kind === 'galaxy' || kind === 'jellyGalaxy' || arcana || astralCape) && has('galaxyCloud') && has('galaxyHaze')) {
    const opaque = kind !== 'galaxy';
    const tint = layer => astralCape
      ? `(gl_FrontFacing ? atelierGalaxy${layer}Tint : atelierGalaxyBack${layer}Tint)`
      : `atelierGalaxy${layer}Tint`;
    return {
      surface: `
        vec2 cloudUV = vAtelierFxUV * atelierGalaxyCloudUV.xy + atelierGalaxyCloudUV.zw * atelierFxTime;
        vec2 hazeUV = vAtelierFxUV * atelierGalaxyHazeUV.xy + atelierGalaxyHazeUV.zw * atelierFxTime;
        float cloud = pow(texture2D(atelier_galaxyCloud, cloudUV).r, atelierGalaxyCloudPower);
        float haze = pow(texture2D(atelier_galaxyHaze, hazeUV).r, atelierGalaxyHazePower);
        float coverage = ${has('galaxyCoverage') ? 'texture2D(atelier_galaxyCoverage, vAtelierFxUV).r' : '1.0'};
        ${galaxyLining}
        ${opaque ? 'diffuseColor.rgb *= 1. - .24 * coverage;' : `diffuseColor.rgb = atelierGalaxyBase;
          diffuseColor.a *= coverage * (.24 + .4 * max(cloud, haze));`}
        ${has('galaxyStars') ? `
          vec2 starUV = vAtelierFxUV * atelierGalaxyStarUV.xy + atelierGalaxyStarUV.zw * atelierFxTime;
          vec3 starRGB = texture2D(atelier_galaxyStars, starUV).rgb;
          float stars = max(max(starRGB.r, starRGB.g), starRGB.b);
        ` : ''}
        ${has('galaxyConstellations') ? `
          vec2 constellationUV = vAtelierFxUV * atelierGalaxyConstellationUV.xy + atelierGalaxyConstellationUV.zw * atelierFxTime;
          float constellations = texture2D(atelier_galaxyConstellations, constellationUV).r;
        ` : ''}
      `,
      emission: `
        vec3 galaxyLight = ${tint('Cloud')} * cloud * .3 + ${tint('Haze')} * haze * .45;
        ${has('galaxyStars') ? `galaxyLight += ${tint('Star')} * stars;` : ''}
        ${has('galaxyConstellations') ? `galaxyLight += ${tint('Constellation')} * constellations * 2.;` : ''}
        totalEmissiveRadiance += galaxyLight * atelierGalaxyIntensity ${opaque ? '* coverage' : ''}${arcana ? ' * (1. - .72 * forearm)' : ''};
      `,
    };
  }
  if (astralCape) return {surface: galaxyLining, emission: ''};
  if (kind === 'jellyGalaxy' || arcana) return {surface: '', emission: ''};
  if (kind === 'blackHolePaint') {
    return has('blackHolePaint') ? {
      surface: 'vec3 blackHolePaint = texture2D(atelier_blackHolePaint, vAtelierFxUV).rgb; diffuseColor.rgb = blackHolePaint;',
      emission: 'totalEmissiveRadiance += blackHolePaint * .35;',
    } : {surface: 'diffuseColor.rgb = vec3(.01, .005, .025);', emission: ''};
  }
  if (kind === 'cloakVoid') {
    return {
      surface: `
        float voidNoise = ${has('voidNoise') ? 'texture2D(atelier_voidNoise, vAtelierFxUV * 1.5 + vec2(.02, -.04) * atelierFxTime).r' : '0.0'};
        diffuseColor.rgb = atelierVoidPigment * mix(.55, 1.15, voidNoise);
        ${has('voidStars') ? `
          vec2 voidStarUV = vAtelierFxUV * atelierVoidStarUV.xy + atelierVoidStarUV.zw * atelierFxTime;
          vec3 voidStar = texture2D(atelier_voidStars, voidStarUV).rgb;
          float voidStars = max(voidStar.r, max(voidStar.g, voidStar.b));
        ` : ''}
      `,
      emission: `
        totalEmissiveRadiance += atelierVoidGlow * smoothstep(.18, .95, voidNoise) * .22;
        ${has('voidStars') ? 'totalEmissiveRadiance += atelierVoidStarTint * voidStars * .45;' : ''}
      `,
    };
  }
  if (kind === 'capeLining') {
    return {
      surface: has('liningColour') ? `
        if (!gl_FrontFacing) diffuseColor.rgb = texture2D(atelier_liningColour, vAtelierFxUV).rgb * atelierLiningTint;
      ` : '',
      emission: `
        if (!gl_FrontFacing) {
          float liningRim = pow(1. - clamp(abs(dot(normal, normalize(vViewPosition))), 0., 1.), atelierLiningFresnel);
          totalEmissiveRadiance += atelierLiningRimTint * liningRim;
          ${has('liningStars') ? `
            vec2 liningStarUV = vAtelierFxUV * atelierLiningStarUV.xy + atelierLiningStarUV.zw * atelierFxTime;
            float liningStars = texture2D(atelier_liningStars, liningStarUV).r;
            totalEmissiveRadiance += atelierLiningStarTint * pow(liningStars, 2.) * .24;
          ` : ''}
        }
      `,
    };
  }
  if (kind === 'blackHole') {
    // The cooked Curve Linear Color Atlas has no preview decoder. Derive the
    // two rings from the disc UVs and the material's radius and width controls.
    return {
      surface: `
        vec2 disc = vAtelierFxUV - .5;
        float radius = length(disc);
        ${has('ringWarp') ? `
          float warp = texture2D(atelier_ringWarp, vAtelierFxUV + atelierFxTime * .04).r - .5;
          radius += warp * atelierRingInner.z;
        ` : ''}
        float mainDistance = abs(radius - atelierRingMain.x);
        float innerDistance = abs(radius - atelierRingInner.x);
        float outerRing = pow(1. - smoothstep(0., atelierRingMain.y, mainDistance), atelierRingMain.z);
        float innerRing = 1. - smoothstep(0., atelierRingInner.y, innerDistance);
        ${has('ringBreak') ? `
          float angle = atan(disc.y, disc.x) / (2. * PI) + .5;
          vec2 breakUV = vec2(angle * atelierRingAnimation.x + atelierFxTime * atelierRingAnimation.z,
                              radius - atelierFxTime * atelierRingAnimation.y);
          outerRing *= mix(.35, 1., texture2D(atelier_ringBreak, breakUV).r);
        ` : ''}
        float core = 1. - smoothstep(atelierRingInner.x * .86, max(.001, atelierRingInner.x), radius);
        diffuseColor.rgb = vec3(0.);
        diffuseColor.a *= max(core, max(outerRing, innerRing));
      `,
      emission: `
        totalEmissiveRadiance += atelierRingTint * outerRing * atelierRingMain.w
          + atelierRingInnerTint * innerRing + atelierRingCoreTint * core * .08;
      `,
    };
  }
  if (kind === 'hologram' && has('hologramColour') && has('hologramFade')) {
    return {
      surface: `
        vec3 paint = texture2D(atelier_hologramColour, vAtelierFxUV).rgb;
        vec3 fade = texture2D(atelier_hologramFade, vAtelierFxUV).rgb;
        float hex = ${has('hologramHex') ? 'texture2D(atelier_hologramHex, vAtelierFxUV).r' : '0.0'};
        vec3 energy = ${has('hologramEnergy') ? 'texture2D(atelier_hologramEnergy, vAtelierFxUV).rgb' : 'vec3(0.)'};
        // Some companion layers author black paint and fade maps with only an
        // energy mask. Keep the unused parts of those sections transparent.
        float painted = max(max(paint.r, paint.g), paint.b);
        float coverage = max(max(fade.r, fade.g), painted);
        float energyCoverage = max(max(energy.r, energy.g), max(energy.b, fade.b));
        diffuseColor.rgb = mix(atelierHologramBase, paint, .8);
        float dissolve = atelierHologramLine.z;
        float remaining = clamp((1. - dissolve) * 5., 0., 1.) * smoothstep(dissolve - .2, dissolve, coverage + energyCoverage);
        diffuseColor.a *= .9 * max(coverage, max(hex, energyCoverage)) * remaining;
        ${has('hologramLine') ? `
          vec2 lineUV = vAtelierFxUV * atelierHologramLineUV.xy + atelierHologramLineUV.zw * atelierFxTime;
          float line = pow(texture2D(atelier_hologramLine, lineUV).r, atelierHologramLine.x)
            * atelierHologramLine.y * coverage;
        ` : ''}
      `,
      emission: `
        totalEmissiveRadiance += paint * .24 + atelierHologramHighlight * (hex * .2 + fade.b * .2);
        totalEmissiveRadiance += atelierHologramEnergy * energy.r + atelierHologramHighlight * max(energy.g, energy.b);
        ${has('hologramLine') ? 'totalEmissiveRadiance += atelierHologramEnergy * line;' : ''}
      `,
    };
  }
  if (kind === 'shadowTrail' && has('trailBase')) {
    return {
      declarations: `
        vec2 atelierTrailCoords(vec2 uv, vec3 transform, vec4 movement) {
          vec2 tiled = (uv - .5) * transform.xy;
          float sine = sin(transform.z), cosine = cos(transform.z);
          return mat2(cosine, sine, -sine, cosine) * tiled + .5 + movement.xy * atelierFxTime + movement.zw;
        }
      `,
      surface: `
        vec2 trailUV = atelierTrailCoords(vAtelierFxUV, atelierTrailUV, atelierTrailMovement);
        vec4 ribbon = texture2D(atelier_trailBase, trailUV);
        float primary = pow(ribbon.r, atelierTrailLayer.x) * atelierTrailLayer.y;
        ${has('trailDetail') ? `
          vec2 trailDetailUV = atelierTrailCoords(vAtelierFxUV, atelierTrailDetailUV, atelierTrailDetailMovement);
          float detail = pow(texture2D(atelier_trailDetail, trailDetailUV).r, atelierTrailLayer.z);
          primary *= mix(1., .65 + .35 * detail, min(1., atelierTrailLayer.w));
        ` : ''}
        vec2 uvEdge = min(vAtelierFxUV, 1. - vAtelierFxUV);
        float sheetEdge = smoothstep(0., .08, min(uvEdge.x, uvEdge.y));
        ${has('trailMask') ? `
          vec2 maskUV = atelierTrailCoords(vAtelierFxUV, atelierTrailMaskUV, atelierTrailMaskMovement);
          float mask = pow(texture2D(atelier_trailMask, maskUV).r, atelierTrailCoverage.x) * atelierTrailCoverage.y;
          sheetEdge *= min(1., mask);
        ` : ''}
        ${has('trailDissolve') ? `
          vec2 dissolveUV = atelierTrailCoords(vAtelierFxUV, atelierTrailDissolveUV, atelierTrailDissolveMovement);
          float dissolveNoise = texture2D(atelier_trailDissolve, dissolveUV).r;
          sheetEdge *= smoothstep(atelierTrailCoverage.w - .32, atelierTrailCoverage.w + .06, dissolveNoise);
        ` : ''}
        float trailDensity = clamp(primary, 0., 1.);
        diffuseColor.rgb = mix(atelierTrailBase, atelierTrailBright, trailDensity * .28);
        diffuseColor.a *= sheetEdge * ribbon.a * trailDensity * atelierTrailCoverage.z;
      `,
      emission: 'totalEmissiveRadiance += atelierTrailBright * trailDensity * trailDensity * .22;',
    };
  }
  // Avoid drawing a flat placeholder while the effect's primary textures load.
  return {surface: 'diffuseColor.a = 0.0;', emission: ''};
}

export function createTranslucentShading() {
  const states = new WeakMap();
  const time = {value: 0};

  function update(material, source, seconds) {
    time.value = seconds;
    const effect = (material.isMeshStandardMaterial || source.translucency?.kind === 'warlockRing') && source.translucency;
    const maps = source.translucentMaps;
    const previous = states.get(material);
    if ((!effect && !previous) || (previous?.effect === effect && previous.maps === maps)) return;
    const mapNames = effect ? Object.keys(effect.maps).sort() : [];
    const keys = mapNames.filter(name => maps?.[name]);
    const flags = effect ? JSON.stringify([effect.cloak, effect.optics, effect.paintedFlow, effect.fireOnly,
      effect.forceAtlas, effect.foxTail, Boolean(effect.fireMaskUV), Boolean(effect.fireWidth), effect.kind, mapNames, keys]) : '';
    if ((previous?.flags || '') !== flags) material.needsUpdate = true;
    const uniforms = previous?.uniforms || {atelierFxTime: time};
    const set = (name, value) => { (uniforms[name] ||= {}).value = value; };
    for (const name of new Set([...(previous?.keys || []), ...keys])) set(`atelier_${name}`, maps?.[name] || null);
    states.set(material, {effect, maps, flags, keys, uniforms});
    if (!flags) return;
    for (const [name, values] of Object.entries({
      atelierFlowUV: effect.flowUV, atelierFlowTint: effect.flowTint, atelierCloakDark: effect.opaqueTint,
      atelierCloakLight: effect.brightTint, atelierGlass: effect.glass, atelierGlassTint: effect.glassTint,
      atelierHighlightTint: effect.highlightTint, atelierFlipbook: effect.sequence, atelierFireUV: effect.fireUV,
      atelierFireTint: effect.fireTint, atelierFireHot: effect.fireHot,
    })) {
      if (values) set(name, name === 'atelierFlowUV' || name === 'atelierFlipbook' || name === 'atelierFireUV'
        ? new THREE.Vector4().fromArray(values) : new THREE.Vector3().fromArray(values));
    }
    set('atelierFlowAmount', effect.flowAmount);
    if (effect.sequence) {
      set('atelierFireCoverage', effect.fireCoverage ?? 1);
      set('atelierFireRotation', effect.fireRotation ?? 0);
      if (effect.fireWidth) set('atelierFireWidth', new THREE.Vector4().fromArray(effect.fireWidth));
      if (effect.fireMaskUV) {
        set('atelierFireMaskUV', new THREE.Vector4().fromArray(effect.fireMaskUV));
        set('atelierFireMaskShape', new THREE.Vector3().fromArray(effect.fireMaskShape));
      }
      if (effect.fireDissolveUV) {
        set('atelierFireDissolveUV', new THREE.Vector4().fromArray(effect.fireDissolveUV));
        set('atelierFireDissolveShape', new THREE.Vector3().fromArray(effect.fireDissolveShape));
      }
    }
    if (effect.highlightStrength) set('atelierHighlightStrength', new THREE.Vector2().fromArray(effect.highlightStrength));
    for (const [name, value] of Object.entries(effect.uniforms || {})) {
      set(name, Array.isArray(value) ? (value.length === 4 ? new THREE.Vector4() : new THREE.Vector3()).fromArray(value) : value);
    }
  }

  function compile(shader, material) {
    const state = states.get(material);
    if (!state?.flags) return;
    const {effect, keys} = state;
    const has = name => keys.includes(name);
    if (effect.kind === 'warlockRing') {
      if (has('warlockMask') && has('warlockTrail')) compileWarlockRing(shader, state.uniforms);
      return;
    }
    let declarations = `varying vec2 vAtelierFxUV;\nuniform float atelierFxTime;\n${keys
      .map(name => `uniform sampler2D atelier_${name};`).join('\n')}\n`;
    let surface = '', emission = '', lighting = '', vertexDeclarations = '', vertexUV = '';
    if (effect.kind) {
      for (const [name, value] of Object.entries(effect.uniforms)) {
        declarations += `uniform ${Array.isArray(value) ? `vec${value.length}` : 'float'} ${name};\n`;
      }
      const layers = flowRibbonLayers(effect.kind, has, effect.maps) || proceduralLayers(effect.kind, has, effect.maps);
      vertexDeclarations = layers.vertexDeclarations || '';
      vertexUV = layers.vertexUV || '';
      declarations += layers.declarations || '';
      ({surface, emission, lighting = ''} = layers);
      if (effect.kind === 'arcanaForearms') {
        vertexDeclarations += 'attribute float atelierForearmWeight;\nvarying float vAtelierForearmWeight;\n';
        vertexUV += '\nvAtelierForearmWeight = atelierForearmWeight;\n';
        declarations += 'varying float vAtelierForearmWeight;\n';
        surface +=
          '\nfloat forearm = smoothstep(.08, .9, vAtelierForearmWeight);' +
          '\nfloat forearmEdge = pow(1. - abs(dot(normal, normalize(vViewPosition))), 2.);' +
          '\ndiffuseColor.rgb *= mix(vec3(1.), vec3(.14, .5, .72), forearm);\n';
        emission += '\ntotalEmissiveRadiance += atelierForearmGlow * forearm * (.16 + .39 * forearmEdge);\n';
      }
    }
    if (has('flow')) {
      declarations += 'uniform vec4 atelierFlowUV;\nuniform vec3 atelierFlowTint;\nuniform float atelierFlowAmount;\n';
      surface += `
        vec2 flowUV = vAtelierFxUV * atelierFlowUV.xy + atelierFlowUV.zw * atelierFxTime;
        ${has('flowNoise') ? 'flowUV += (texture2D(atelier_flowNoise, vAtelierFxUV - atelierFlowUV.zw * atelierFxTime * .5).rg - .5) * .12;' : ''}
        float flowMask = ${has('flowMask') ? 'texture2D(atelier_flowMask, vAtelierFxUV).r' : '1.0'};
        float flow = texture2D(atelier_flow, flowUV).r * flowMask;
      `;
      if (effect.cloak) {
        declarations += 'uniform vec3 atelierCloakDark;\nuniform vec3 atelierCloakLight;\n';
        surface += `diffuseColor.rgb = mix(atelierCloakDark, atelierCloakLight, clamp(.18 + flow * atelierFlowAmount, 0., 1.));
          diffuseColor.a *= .50 + .50 * flowMask;
        `;
      } else if (effect.paintedFlow) {
        surface += 'diffuseColor.rgb *= vec3(1.0) + atelierFlowTint * flow * atelierFlowAmount;\n';
      } else {
        surface += 'diffuseColor.rgb += atelierFlowTint * flow * atelierFlowAmount;\n';
      }
    }
    if (effect.optics && (has('matcap') || has('reflection') || has('highlight'))) {
      const maskedGlint = has('highlight') && !has('matcap') && !has('reflection');
      declarations += 'uniform vec3 atelierGlass;\nuniform vec3 atelierGlassTint;\nuniform vec3 atelierHighlightTint;\n';
      if (maskedGlint) declarations += 'uniform vec2 atelierHighlightStrength;\n';
      surface += `
        vec3 viewDir = normalize(vViewPosition);
        float glassEdge = pow(1.0 - clamp(abs(dot(normal, viewDir)), 0., 1.), max(.1, atelierGlass.y));
        diffuseColor.a *= mix(.48, 1.0, glassEdge);
        vec3 glassLight = vec3(0.0);
        ${has('matcap') ? 'glassLight += texture2D(atelier_matcap, normal.xy * vec2(.49, -.49) + .5).rgb;' : ''}
        ${has('reflection') ? `vec3 reflected = reflect(-viewDir, normal);
          vec2 reflectionUV = vec2(atan(reflected.z, reflected.x) / (2. * PI) + .5 + atelierGlass.z,
                                    acos(clamp(reflected.y, -1., 1.)) / PI);
          glassLight += texture2D(atelier_reflection, reflectionUV).rgb;` : ''}
        float glassHighlight = ${has('highlight') ? 'texture2D(atelier_highlight, vAtelierFxUV).r' : '0.0'};
        diffuseColor.rgb *= mix(.22, .65, glassEdge);
      `;
      if (maskedGlint) {
        surface += `
          glassHighlight *= mix(.35, 1.0, glassEdge) * atelierHighlightStrength.y;
          #ifdef USE_ALPHAMAP
          glassHighlight *= texture2D(alphaMap, vAlphaMapUv).g;
          #endif
          diffuseColor.a = max(diffuseColor.a, glassHighlight * atelierHighlightStrength.x);
        `;
      }
      emission += `totalEmissiveRadiance += glassLight * atelierGlassTint * atelierGlass.x
        + atelierHighlightTint * glassHighlight * ${maskedGlint ? '1.0' : '.25'};\n`;
    }
    if (has('flipbook')) {
      if (effect.fireWidth) {
        // Spread each strip along its authored U direction before skinning, so
        // a posed forearm carries its own flame. Keep the source mesh intact.
        vertexDeclarations += `#ifndef USE_TANGENT
          attribute vec4 tangent;
          #endif
          uniform vec4 atelierFireWidth;
        `;
        shader.vertexShader = shader.vertexShader.replace('#include <begin_vertex>', `$&
          float fireTaper = pow(clamp(1. - uv.y, 0., 1.), atelierFireWidth.w);
          float fireSpan = atelierFireWidth.x * mix(atelierFireWidth.y, atelierFireWidth.z, fireTaper);
          transformed += tangent.xyz * ((uv.x - .5) * fireSpan);
        `);
      }
      declarations += 'uniform vec4 atelierFlipbook, atelierFireUV;\nuniform vec3 atelierFireTint, atelierFireHot;\nuniform float atelierFireCoverage, atelierFireRotation;\n';
      const shapedMask = has('flipbookMask') && effect.fireMaskUV;
      const fireAlpha = effect.forceAtlas || effect.foxTail || shapedMask
        ? 'flame.a * smoothstep(.09, .47, flame.r)' : 'flame.a';
      if (shapedMask) declarations += 'uniform vec4 atelierFireMaskUV;\nuniform vec3 atelierFireMaskShape;\n';
      if (has('fireDissolve')) declarations += 'uniform vec4 atelierFireDissolveUV;\nuniform vec3 atelierFireDissolveShape;\n';
      surface += `
        vec2 atlasGrid = atelierFlipbook.xy;
        float frameIndex = floor(fract(atelierFxTime * atelierFlipbook.z) * atlasGrid.x * atlasGrid.y);
        vec2 cell = vec2(mod(frameIndex, atlasGrid.x), floor(frameIndex / atlasGrid.x));
        vec2 inset = min(vec2(.49), .5 * atlasGrid / vec2(textureSize(atelier_flipbook, 0)));
        vec2 fireUV = vAtelierFxUV;
        ${effect.forceAtlas || effect.foxTail ? `
          float sine = sin(atelierFireRotation), cosine = cos(atelierFireRotation);
          fireUV = mat2(cosine, sine, -sine, cosine) * (fireUV - .5) + .5;
        ` : ''}
        fireUV = clamp(fireUV * atelierFireUV.xy + atelierFireUV.zw, inset, 1. - inset);
        vec4 flame = texture2D(atelier_flipbook, (cell + fireUV) / atlasGrid);
        ${shapedMask ? `
          float maskSine = sin(atelierFireMaskShape.x), maskCosine = cos(atelierFireMaskShape.x);
          vec2 maskUV = mat2(maskCosine, maskSine, -maskSine, maskCosine) * (vAtelierFxUV - .5) + .5;
          float maskPaint = texture2D(atelier_flipbookMask, maskUV * atelierFireMaskUV.xy + atelierFireMaskUV.zw).r;
          float fireMask = pow(maskPaint, atelierFireMaskShape.y) * atelierFireMaskShape.z;
        ` : `float fireMask = ${has('flipbookMask') ? 'texture2D(atelier_flipbookMask, vAtelierFxUV).r' : '1.0'};`}
        ${has('fireDissolve') ? `
          vec2 dissolveUV = vAtelierFxUV * atelierFireDissolveUV.xy + atelierFxTime * atelierFireDissolveUV.zw;
          float noise = pow(texture2D(atelier_fireDissolve, dissolveUV).r, atelierFireDissolveShape.z);
          float edge = atelierFireDissolveShape.y;
          fireMask *= smoothstep(atelierFireDissolveShape.x - edge, atelierFireDissolveShape.x + edge, noise);
        ` : ''}
        ${effect.fireOnly ? `diffuseColor.rgb = vec3(0.0); diffuseColor.a *= min(1., ${fireAlpha} * fireMask * atelierFireCoverage);` : ''}
      `;
      if (shapedMask) {
        lighting += `outgoingLight = mix(atelierFireTint * .65, atelierFireHot * .9,
          smoothstep(.18, .8, flame.r));\n`;
      } else if (effect.foxTail) {
        lighting += `outgoingLight = mix(atelierFireTint * mix(.62, 1., smoothstep(.08, .72, flame.r)),
          atelierFireHot, .38 * smoothstep(.54, .89, flame.r));\n`;
      } else if (effect.forceAtlas) {
        lighting += `outgoingLight = mix(atelierFireTint * .76, atelierFireHot * 1.25,
          smoothstep(.18, .71, flame.r)) * (.72 + .28 * fireMask);\n`;
      } else emission += `totalEmissiveRadiance += mix(atelierFireTint, atelierFireHot, smoothstep(.08, .8, flame.r))
        * (.4 + flame.r * 2.) * ${effect.fireOnly ? '1.0' : 'flame.a * fireMask'} * atelierFlipbook.w;\n`;
    } else if (effect.fireOnly) surface += 'diffuseColor.a = 0.0;\n';
    Object.assign(shader.uniforms, state.uniforms);
    shader.vertexShader = 'varying vec2 vAtelierFxUV;\n' + vertexDeclarations + shader.vertexShader.replace(
      '#include <uv_vertex>', `#include <uv_vertex>\nvAtelierFxUV = uv;\n${vertexUV}`);
    shader.fragmentShader = declarations + shader.fragmentShader
      .replace('#include <normal_fragment_maps>', `#include <normal_fragment_maps>\n${surface}`)
      .replace('#include <emissivemap_fragment>', `#include <emissivemap_fragment>\n${emission}`);
    if (lighting) shader.fragmentShader = shader.fragmentShader.replace('#include <opaque_fragment>', `${lighting}\n$&`);
  }

  return {update, compile, flags: material => states.get(material)?.flags || ''};
}
