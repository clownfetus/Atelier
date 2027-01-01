# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Focused Chromium regressions for Gallery translucency and compositing."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from audit_gallery_materials import browser_session


def check(page, base):
    page.goto(base + '/__audit')
    page.evaluate("""async () => {
      const THREE = await import('three');
      const {createViewportEffects} = await import('/static/viewport-effects.js');
      const {applyEmissive, applySurface, capeLiningSlot, characterSurfaceDetails, previewEffects, previewOpacityMap, textureRoles, translucentPreview} = await import('/static/viewport-materials.js');
      const {createTranslucentShading} = await import('/static/viewport-translucency.js');
      function expect(condition, message) { if (!condition) throw Error(message); }
      const scene = new THREE.Scene(), root = new THREE.Group(), floor = new THREE.Group();
      const solid = new THREE.MeshStandardMaterial(), sheer = new THREE.MeshStandardMaterial({transparent:true});
      const disabled = new THREE.MeshStandardMaterial({visible:false, transparent:true});
      const mesh = new THREE.Mesh(new THREE.BoxGeometry(), [solid, sheer, disabled]);
      root.add(mesh); scene.add(root, floor);
      const phases = [];
      const renderer = {autoClear:true, getSize: size => size.set(100,100), render: () => {
        phases.push([mesh.material.map(m => m.visible ? m.side === THREE.BackSide ? 'outline'
          : m.transparent ? 'sheer' : 'solid' : null).filter(Boolean).join(','), renderer.autoClear, floor.visible]);
      }};
      const effects = createViewportEffects({renderer, scene, modelRoot:root, grid:floor, reduced:{matches:true}});
      effects.renderGallery(() => renderer.render());
      expect(JSON.stringify(phases) === JSON.stringify([['solid',true,true], ['outline',false,false], ['sheer',false,false]]),
        `Wrong pass order: ${JSON.stringify(phases)}`);
      expect(solid.visible && sheer.visible && !disabled.visible && renderer.autoClear && floor.visible, 'Visibility or clear state leaked');
      phases.length = 0;
      sheer.visible = false;
      effects.renderGallery(() => renderer.render());
      expect(phases.length === 2, 'Opaque models need no extra pass');

      const surface = {blend_mode:'BLEND_TranslucentGreyTransmittance', opacity:1};
      const cape = {surface, textures:{CapeMask:'cape-alpha', BaseColor:'cloth', FX_FlowTex:'flow', FX_FlowMask:'flowMask'}};
      expect(previewOpacityMap(cape).path === 'cape-alpha' && translucentPreview(cape).maps.flow === 'flow', 'Cape inputs not resolved');
      const cloak = {surface, textures:{'1Tex':'cloak-alpha', ColorTex:'cloak-colour', ColorFlow_Tex:'noise'}};
      applySurface(sheer, cloak);
      expect(previewOpacityMap(cloak).path === 'cloak-alpha' && sheer.translucency.maps.flowMask === 'cloak-colour', 'Cloak graph not recognised');
      const helaCloak = {surface:{...surface, parent:'M_1024001_Cloak01_TimeA',
        parent_path:'Characters/1024/1024001/Materials/M_1024001_Cloak01_TimeA'},
        textures:{NMTex01:'normal'}, colors:[{name:'color2', rgba:[.002, .769, 1, 1]}]};
      const galacta = translucentPreview(helaCloak);
      expect(previewOpacityMap(helaCloak).path === 'VFX/Textures/Characters/1024/T_Cloak_1_001_M'
        && galacta?.maps.flow === 'VFX/Textures/Common/Normal/T_FlowMap_4_004_F'
        && galacta.maps.flowMask === 'VFX/Textures/Common/Old/Noises/T_Noise_1_018_01_M'
        && galacta.opaqueTint[2] === 1, 'The shared Hela cloak should retain the master masks and the child palette');
      const override = {...helaCloak, textures:{'1Tex':'custom-coverage'}};
      expect(previewOpacityMap(override).path === 'custom-coverage', 'An authored mask should override the master default');
      expect(!translucentPreview({...helaCloak, surface:{...surface, parent_path:'Other/M_1024001_Cloak01_TimeA'}}),
        'An unrelated graph should keep its own missing-input behaviour');
      const queenCape = {surface:{...surface, parent:'M_1024303_Glass'},
        game_rel:'Characters/1024/1024303/Materials/Lobby/MI_1024303_Equip_05',
        textures:{BaseColor:'red-cloth', Opacity:'coverage', FX_FlowTex:'gold-sheen'},
        scalars:[{name:'GlassOpacity',value:.8}]};
      applySurface(sheer, queenCape);
      expect(sheer.translucency.paintedFlow && sheer.opacity === .8 && textureRoles(queenCape).basecolor === 'red-cloth',
        'The patterned cape must keep its paint beneath the authored flow');
      const empress = {surface:{...surface, parent:'M_1024301_StarryCloak_FX'},
        textures:{BaseTex:'teal-cloth', XKTex2:'stars', XKTexMask:'star-mask', NMTex02:'fold-normal'},
        colors:[{name:'InnerColor',rgba:[.139,.63542,.26895,0]},{name:'XKTex2RefColor',rgba:[.05,.04152,.08,1]}]};
      sheer.emissiveMap = new THREE.Texture();
      applyEmissive(sheer, empress);
      expect(sheer.userData.cosmicLuma && sheer.emissive.g > sheer.emissive.b
        && characterSurfaceDetails(empress).normal === 'fold-normal', 'The Empress cape must keep its green glow and cloth folds');
      applyEmissive(sheer, {...empress, surface});
      expect(!sheer.userData.cosmicLuma && sheer.emissive.b > sheer.emissive.g, 'Other galaxy materials retain their RGB star maps');
      sheer.emissiveMap.dispose();
      sheer.emissiveMap = null;
      const fire = {surface, textures:{SequencesTex:'atlas', Dissolve01:'mask'}, scalars:[
        {name:'USequences',value:5}, {name:'VSequences',value:5}, {name:'BP_PlaySpeed', value:2}]};
      const sequence = translucentPreview(fire);
      expect(sequence.sequence[0] === 5 && sequence.sequence[1] === 5 && sequence.sequence[2] === 2
        && sequence.maps.flipbook === 'atlas' && sequence.maps.flipbookMask === 'mask', 'Flipbook layout or maps missing');
      expect(!translucentPreview({...fire, surface:{...surface,blend_mode:'BLEND_Opaque'}}), 'Opaque graph changed');
      expect(!translucentPreview({...fire, scalars:[]}), 'Unverified atlas grid should preserve the existing material');
      for (const form of ['', 'Lobby/']) {
        const odinforce = {...fire, surface:{...surface,parent:'M_1028502_Body',two_sided:true},
          game_rel:'Characters/1028/1028502/Materials/'+form+'MI_1028502_Equip_05',
          textures:{...fire.textures,BaseColor:'red-cloth'}};
        applySurface(sheer, odinforce);
        expect(textureRoles(odinforce).basecolor === 'red-cloth' && !sheer.translucency?.maps?.flipbook
          && sheer.side === THREE.DoubleSide, 'Odinforce’s standing cape must show its painted cloth');
      }
      const glass = {surface:{...surface,shader_master:'M_CrystalBall_Glass'},
        textures:{'Matcap - Tex':'sphere', FakeReflection_2d:'reflection', HighlightMask:'highlight'}};
      const optics = translucentPreview(glass);
      expect(optics.maps.matcap === 'sphere' && optics.maps.reflection === 'reflection' && optics.maps.highlight === 'highlight', 'Glass maps missing');
      const simple = translucentPreview({...glass, surface:{...surface,shader_master:'M_SimpleGlass'},
        textures:{HighlightMask:'highlight', FakeReflection_2d:'reflection'}});
      expect(simple?.maps.reflection === 'reflection' && simple.maps.highlight === 'highlight', 'Shared SimpleGlass maps missing');
      expect(!translucentPreview({...glass, surface:{...surface,shader_master:'M_SimpleGlass_EyesHighLight'},
        textures:{HighlightMask:'highlight', FakeReflection:'cubemap'}}), 'Eye overlay should retain its existing behaviour');

      const shader = createTranslucentShading(), material = new THREE.MeshStandardMaterial();
      const atlas = (left, right) => {
        const pixels = new Uint8Array([255, 255, 255, left, 255, 255, 255, right]);
        const texture = new THREE.DataTexture(pixels, 2, 1);
        texture.needsUpdate = true;
        return texture;
      };
      const originalAtlas = atlas(0, 255), editedAtlas = atlas(0, 0);
      material.customProgramCacheKey = () => shader.flags(material);
      material.onBeforeCompile = program => shader.compile(program, material);
      const webgl = new THREE.WebGLRenderer({alpha:true});
      const target = new THREE.WebGLRenderTarget(16, 16);
      webgl.setRenderTarget(target);
      const camera = new THREE.OrthographicCamera(-1, 1, 1, -1, .1, 10);
      camera.position.z = 2;
      const picture = new THREE.Scene(), plane = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), material);
      picture.add(plane);
      const pixelAt = (seconds, x = 8, y = 8) => {
        shader.update(material, material, seconds);
        webgl.render(picture, camera);
        const pixel = new Uint8Array(4);
        webgl.readRenderTargetPixels(target, x, y, 1, 1, pixel);
        return pixel;
      };
      const infinity = {surface:{blend_mode:'BLEND_Masked', parent:'M_1011800_Skin'},
        textures:{FX_EmissiveMask:'cracks', FX_Emissive:'noise', BaseColor:'paint'},
        colors:[{name:'FX_Emissive_Color0',rgba:[0,.927,.324,1]}],
        scalars:[{name:'FX_Emissive_Amount',value:50}]};
      const crackMask = new THREE.DataTexture(new Uint8Array([0, 255]), 2, 1, THREE.RedFormat);
      crackMask.needsUpdate = true;
      for (const parent of ['M_1011800_Skin','M_1011800_10112_Skin']) {
        applySurface(material, {...infinity, surface:{...infinity.surface,parent}});
        expect(material.translucency?.maps.infinityCracks === 'cracks', 'Both Infinity Hulk forms need their authored crack masks');
        material.translucentMaps = {infinityCracks: crackMask};
        const unlit = pixelAt(0, 2), glowing = pixelAt(0, 13);
        expect(unlit[3] === 255 && glowing[3] === 255 && glowing[1] > unlit[1] + 80 && glowing[1] > glowing[0],
          'Only the masked cracks should emit green light on opaque skin');
      }
      crackMask.dispose();
      const skeleSaurus = {game_rel:'Characters/1062/1062302/Materials/MI_1062302_Body_02',
        surface:{blend_mode:'BLEND_Masked',parent:'M_Common_Skin'},
        textures:{FX_FlowMask:'ribs',FX_FlowTex:'flow'},
        scalars:[{name:'FlowNoiseSwitch',value:1},{name:'FlowNoiseIntensity',value:.5}],
        colors:[{name:'FX_FlowNoiseColor',rgba:[.04282,1.2,.693,1]}]};
      const boneMask = new THREE.DataTexture(new Uint8Array([0,255]), 2, 1, THREE.RedFormat);
      boneMask.needsUpdate = true;
      applySurface(material, skeleSaurus);
      expect(material.translucency?.maps.skeleMask === 'ribs', 'The body should use its authored Skele-Saurus mask');
      material.translucentMaps = {skeleMask:boneMask,skeleFlow:boneMask};
      const bone = pixelAt(0, 2), glow = pixelAt(0, 13);
      expect(bone[3] === 255 && glow[3] === 255 && glow[1] > bone[1] + 60 && glow[2] > glow[0],
        'The ribs should glow teal where the mask allows it');
      boneMask.dispose();
      const torch = {surface:{blend_mode:'BLEND_Masked', parent:'M_1017001_Body_FX'},
        textures:{'0-Tex':'cells', FX_Base01:'noise', BaseColor:'suit'},
        colors:[{name:'Base_Color',rgba:[.25,.03,0,1]}, {name:'Color_Fresnel',rgba:[1.5,.55,.075,1]}],
        scalars:[{name:'Base_Strength',value:7}]};
      const heatMap = new THREE.DataTexture(new Uint8Array([255]), 1, 1, THREE.RedFormat);
      heatMap.needsUpdate = true;
      applySurface(material, torch);
      expect(material.translucency?.maps.torchCells === 'cells' && material.translucency.maps.torchNoise === 'noise',
        'The standing heat effect should use the costume’s authored textures');
      material.translucentMaps = {torchCells:heatMap, torchNoise:heatMap};
      const heated = pixelAt(0);
      expect(heated[3] === 255 && heated[0] > 40 && heated[0] > heated[2],
        'The authored heat should emit without making the underlying body translucent');
      expect(!translucentPreview({...torch, surface:{...torch.surface,parent:'M_Common_Body'}}),
        'Ordinary body shaders keep their original shading');
      const summerHair = {...torch, game_rel:'Characters/1017/1017502/Materials/Lobby/MI_1017502_Hair_01',
        surface:{...torch.surface,parent:'M_1017001_Hair'}, colors:[{name:'0_BaseColor02',rgba:[1,.66,.22,1]}]};
      expect(translucentPreview(summerHair)?.uniforms.atelierTorchFlame[1] === .66
        && !translucentPreview({...summerHair,game_rel:'Characters/1017/1017502/Materials/MI_1017502_Hair_01'}),
        'Only the affected Sunny Sizzler lobby slot uses its warm hair mask');
      material.transparent = true;
      material.opacity = 0;
      material.alphaTest = 0;
      material.depthWrite = false;
      for (const [kind, maps] of [
        ['torchCrownFlame', {torchCrownAtlas:'atlas'}],
        ['torchArmFlame', {torchFlameNoise:'noise', torchFlameTrail:'trail', torchFlameMask:'mask'}],
      ]) {
        material.translucency = {kind, maps, uniforms:{}};
        material.translucentMaps = {};
        expect(pixelAt(0)[3] === 0, `${kind} needs its stock textures to show`);
        material.translucentMaps = Object.fromEntries(Object.keys(maps).map(name => [name, heatMap]));
        expect(pixelAt(0)[3] > 100, `${kind} should show through the transparent geometry`);
      }
      heatMap.dispose();
      applySurface(material, {surface, textures:{SequencesTex:'atlas'}, scalars:[
        {name:'USequences',value:2}, {name:'VSequences',value:1}], colors:[{name:'Step2Color',rgba:[0,1,0,1]}]});
      material.translucentMaps = null;
      expect(pixelAt(.75)[3] === 0, 'Fire geometry stays hidden until the atlas arrives');
      material.translucentMaps = {flipbook:originalAtlas};
      expect(pixelAt(0)[3] === 0, 'The first atlas frame must leave the background transparent');
      const flame = pixelAt(.75);
      expect(flame[1] > 200 && flame[3] > 240, `The second frame must emit green: ${flame}`);
      material.translucentMaps = {flipbook:editedAtlas};
      expect(pixelAt(.75)[3] === 0, 'Changing the atlas must update the active shader sampler');
      const sequenceEffect = material.translucency;
      material.translucency = null;
      pixelAt(.75);
      material.translucency = sequenceEffect;
      material.translucentMaps = {flipbook:originalAtlas};
      expect(pixelAt(.75)[3] > 240, 'Returning to the flipbook must refresh the cached shader sampler');

      const headFire = {...fire, surface:{...surface, parent:'M_StdMoAni'}, textures:{SequencesTex:'atlas', Mask:'coverage'},
        colors:[{name:'LinerColor01',rgba:[0,.9,1,1]},{name:'LinerColor02',rgba:[0,1,1,1]}]};
      const costumeMaterials = [
        ['VFX/Materials/Characters/1061/Materials/1061303/MI_1061303_Fire_25_003', 180],
        ['VFX/Materials/Characters/1026/Materials/1026302/MI_1026302_Fire_18_001', 240],
      ];
      const faintAtlas = atlas(30, 30), coverage = atlas(255, 255);
      for (const [game_rel, expectedAlpha] of costumeMaterials) {
        applySurface(material, {...headFire, game_rel});
        expect(material.translucency.maps.flipbookMask === 'coverage', 'Costume head flames use the authored coverage mask');
        material.translucentMaps = {flipbook:faintAtlas, flipbookMask:coverage};
        const stronger = pixelAt(0)[3];
        expect(Math.abs(stronger - expectedAlpha) <= 2, `The head flame's alpha was ${stronger}, expected ${expectedAlpha}`);
      }
      faintAtlas.dispose(); coverage.dispose();

      const black = new THREE.DataTexture(new Uint8Array([0, 0, 0, 255]), 1, 1);
      black.needsUpdate = true;
      const smoke = {surface:{...surface, parent:'M_ZombieSkin_19_004'}, textures:{MainTex:'smoke', MaskTex:'coverage'}};
      expect(!translucentPreview({...smoke, surface:{...surface, parent:'M_Other'}}), 'Unrelated MainTex and MaskTex graph changed');
      applySurface(material, smoke);
      expect(pixelAt(0)[3] === 0, 'Smoke geometry must stay hidden while its textures load');
      material.translucentMaps = {cloakSmoke:originalAtlas, cloakCoverage:black};
      expect(pixelAt(0)[3] === 0, 'Smoke must respect its authored coverage mask');
      material.translucentMaps = {cloakSmoke:originalAtlas, cloakCoverage:originalAtlas};
      expect(pixelAt(0)[3] > 240, 'Replacing the smoke coverage texture must refresh the active sampler');

      const galaxy = {surface:{...surface, parent:'M_1018801_Body_4_001'},
        textures:{GalaxyTex1:'cloud', GalaxyTex2:'haze', GalaxyMask:'coverage', StarTex3:'stars'}};
      expect(translucentPreview(galaxy)?.maps.galaxyStars === 'stars', 'Galaxy overlay must bind its authored stars');
      applySurface(material, galaxy);
      material.translucentMaps = {galaxyCloud:originalAtlas, galaxyHaze:originalAtlas, galaxyStars:originalAtlas, galaxyCoverage:originalAtlas};
      const nebula = pixelAt(0);
      expect(nebula[2] > nebula[0] && nebula[3] > 0 && nebula[3] < 255, `Galaxy overlay should emit through translucent coverage: ${nebula}`);

      const jelly = {surface:{...surface, blend_mode:'BLEND_Masked', parent:'M_Common_JellyGalaxy'},
        textures:{BaseColor:'paint', GalaxyTex1:'cloud', GalaxyTex2:'haze', GalaxyMask:'coverage',
          StarTex3:'stars', StarTex4:'constellations'}};
      expect(translucentPreview(jelly)?.maps.galaxyConstellations === 'constellations', 'Jelly galaxy must bind its stars and constellations');
      applySurface(material, jelly);
      material.translucentMaps = {galaxyCloud:black, galaxyHaze:black, galaxyStars:originalAtlas,
        galaxyConstellations:black, galaxyCoverage:black};
      const covered = pixelAt(0);
      material.translucentMaps = {...material.translucentMaps, galaxyCoverage:originalAtlas};
      const starry = pixelAt(0);
      expect(covered[3] === 255 && starry[3] === 255 && starry[2] > covered[2], 'Jelly galaxy must add masked starlight to the opaque body');

      const arcanaBody = {...jelly, game_rel:'Characters/1018/1018801/Materials/Lobby/MI_1018801_Body',
        colors:[{name:'RimLightColor',rgba:[0,.5,.33785,1]},{name:'DynamicLineColor',rgba:[.15553,.58325,2.5,1]}]};
      plane.geometry.setAttribute('atelierForearmWeight', new THREE.Float32BufferAttribute([0,1,0,1],1));
      const beforeGlow = pixelAt(0,0);
      applySurface(material, arcanaBody);
      const plainTorso = pixelAt(0,0), cyanForearm = pixelAt(0,15);
      expect(plainTorso.every((channel, i) => channel === beforeGlow[i]), 'The forearm glow must leave the torso alone');
      expect(cyanForearm[1] > plainTorso[1] + 20 && cyanForearm[2] > cyanForearm[1] && cyanForearm[3] === 255,
        'Astral Arcana must emit cyan on the forearms of the standing preview');

      const arcanaCape = {...jelly, surface:{...jelly.surface, parent:'M_1018801_Cloak', two_sided:true},
        textures:{...jelly.textures, BackBaseColor:'lining'}};
      const capeEffect = translucentPreview(arcanaCape);
      expect(capeEffect?.maps.liningColour === 'lining' && capeEffect.maps.galaxyCoverage === 'coverage',
        'Astral Arcana’s cape must bind the painted reverse and the authored star coverage');
      applySurface(material, arcanaCape);
      material.translucentMaps = {...material.translucentMaps, galaxyCoverage:black, liningColour:originalAtlas};
      const unlitCape = pixelAt(0);
      material.translucentMaps = {...material.translucentMaps, galaxyCoverage:originalAtlas};
      const starryCape = pixelAt(0);
      expect(unlitCape[3] === 255 && starryCape[3] === 255 && starryCape[2] > unlitCape[2],
        'The star mask must add emission without changing the opacity of Astral Arcana’s cape');

      const shell = {surface:{...surface, blend_mode:'BLEND_Masked', parent:'M_1022506_BlackHole'},
        textures:{CloudTex:'paint'}};
      applySurface(material, shell);
      material.translucentMaps = {blackHolePaint:black};
      const darkShell = pixelAt(0);
      material.translucentMaps = {blackHolePaint:originalAtlas};
      const paintedShell = pixelAt(0);
      expect(darkShell[3] === 255 && paintedShell[3] === 255 && paintedShell[0] > darkShell[0],
        'Astral Aegis inserts must use their painted black hole texture');

      const cloakFabric = {surface:{...surface, blend_mode:'BLEND_Masked', parent:'M_1025Body_1_001'},
        textures:{'01_Tex01':'noise'}, colors:[{name:'Ceng_01_Color', rgba:[.028, .03, .042, 1]}]};
      expect(translucentPreview(cloakFabric)?.maps.voidNoise === 'noise', 'Cloak fabric must bind its authored noise');
      applySurface(material, cloakFabric);
      material.translucentMaps = {voidNoise:originalAtlas};
      const fill = new THREE.AmbientLight(0xffffff, 1);
      picture.add(fill);
      const fabric = pixelAt(0);
      picture.remove(fill);
      expect(fabric[3] === 255 && fabric[0] > 0 && fabric[0] < 100 && fabric[2] > fabric[0],
        `Cloak fabric must retain its dark pigment: ${fabric}`);

      const capeLining = {mesh_game_rel:'Characters/1025/1025001/Meshes/SK_10251_1025001',
        surface:{...surface, blend_mode:'BLEND_Masked', two_sided:true, parent:'M_1025001_Cape'},
        textures:{BaseColor:'outer', BackBaseColor:'inner', '0-Tex':'stars'}};
      expect(capeLiningSlot(capeLining) === 'BackBaseColor' && previewEffects(capeLining)?.maps.liningStars === 'stars',
        'The cape lining must use its own authored texture and stars');
      expect(!capeLiningSlot({...capeLining, mesh_game_rel:'Characters/1025/1025001/Meshes/SK_10250_1025001'}),
        'The Dagger body keeps its ordinary materials');
      applySurface(material, capeLining);
      material.translucentMaps = {liningColour:black};
      picture.add(fill);
      const exterior = pixelAt(0);
      plane.rotation.y = Math.PI;
      const lining = pixelAt(0);
      plane.rotation.y = 0;
      picture.remove(fill);
      expect(lining[3] === 255 && lining[0] < exterior[0], 'The lining texture is visible only on the inside of the cape');

      const portal = {surface:{...surface, parent:'M_Common_BlackHole_Curve'},
        textures:{Curve:'atlas', 'Break - Texture':'break', 'Warp - Texture':'warp'},
        scalars:[{name:'MainRing - Radius', value:.326}, {name:'MainRing - Width', value:.055}]};
      const ring = translucentPreview(portal);
      expect(ring?.maps.ringBreak === 'break' && ring.maps.ringWarp === 'warp' && !ring.maps.curve, 'Portal should use its 2D warp and break textures');
      applySurface(material, portal);
      material.translucentMaps = null;
      const core = pixelAt(0), edge = pixelAt(0, 13, 8);
      expect(core[3] > 240 && edge[2] > core[2] && pixelAt(0, 0, 0)[3] === 0, 'Portal should draw a dark core and luminous ring inside the disc');

      const hologram = {surface:{...surface, shader_master:'M_1034503_Weapon03'},
        textures:{BaseColorTex:'paint', FadeTex:'fade', HexMaskTex:'hex', MaskTex01:'energy'}};
      expect(translucentPreview(hologram)?.maps.hologramEnergy === 'energy', 'Hologram must bind the highlight layer');
      applySurface(material, hologram);
      material.translucentMaps = {hologramColour:black, hologramFade:black, hologramHex:black, hologramEnergy:black};
      expect(pixelAt(0)[3] === 0, 'Black placeholders in a hologram companion layer must be transparent');
      material.translucentMaps = {...material.translucentMaps, hologramEnergy:originalAtlas};
      expect(pixelAt(0)[2] > 180 && pixelAt(0)[3] > 200, 'Hologram energy must show through an otherwise transparent layer');
      applySurface(material, {...hologram, scalars:[{name:'DissolveProcess', value:1}]});
      expect(pixelAt(0)[3] === 0, 'Fully dissolved holograms must stay hidden');

      const trail = {surface:{...surface, parent:'M_1025301_SelfEffect_4_001'},
        textures:{BaseTexture1:'ribbon', BaseTexture2:'detail', Mask:'opacity', Dissolve01:'noise'},
        scalars:[{name:'Dissolve', value:.625}]};
      expect(translucentPreview(trail)?.maps.trailDissolve === 'noise', 'Ribbon graph must bind its dissolve texture');
      applySurface(material, trail);
      material.translucentMaps = {trailBase:editedAtlas, trailDetail:originalAtlas, trailMask:originalAtlas, trailDissolve:originalAtlas};
      expect(pixelAt(0)[3] === 0, 'Ribbon alpha must keep transparent texels clear');
      material.translucentMaps = {...material.translucentMaps, trailBase:originalAtlas};
      expect(pixelAt(0)[3] > 220, 'Ribbon should appear through its authored coverage');
      material.translucentMaps = {...material.translucentMaps, trailDissolve:black};
      expect(pixelAt(0)[3] === 0, 'Dissolve noise should soften ribbon coverage');
      const trailSmoke = {surface:{...surface, parent:'M_1025301_SelfEffect_4_002'},
        textures:{'01_Tex01':'noise', MaskTex:'opacity'}};
      expect(translucentPreview(trailSmoke)?.maps.trailBase === 'noise', 'Smoke graph must bind its primary noise');
      expect(!translucentPreview({...trailSmoke, surface:{...trailSmoke.surface, blend_mode:'BLEND_Masked'}}),
        'The masked trail variant keeps its existing blend path');

      black.dispose(); originalAtlas.dispose(); editedAtlas.dispose(); material.dispose(); plane.geometry.dispose(); target.dispose(); webgl.dispose();
    }""")


if __name__ == '__main__':
    from atelier import import_server
    try:
        with browser_session() as (page, base):
            check(page, base)
        print('Gallery translucency browser checks passed')
    finally:
        import_server.shutdown()
