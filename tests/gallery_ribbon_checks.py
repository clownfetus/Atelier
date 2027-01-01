# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""WebGL regression for the shared flowing-ribbon preview."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from audit_gallery_materials import browser_session


def check(page, base):
    page.goto(base + '/__audit')
    page.evaluate("""async () => {
      const THREE = await import('three');
      const {applySurface, translucentPreview} = await import('/static/viewport-materials.js');
      const {createTranslucentShading} = await import('/static/viewport-translucency.js');
      function expect(condition, message) { if (!condition) throw Error(message); }

      const flow = {
        surface: {blend_mode:'BLEND_TranslucentGreyTransmittance', shader_master:'M_1030300_26_002', opacity:1},
        textures: {BaseTexture1:'ribbon', BaseTexture2:'detail', Mask:'mask', Dissolve01:'dissolve'},
        colors: [{name:'Step1Color', rgba:[0,.1,.8,1]}, {name:'Step2Color', rgba:[0,.1,.8,1]},
          {name:'Step3Color', rgba:[0,.1,.8,1]}, {name:'UVSpeedOffset_Base01', rgba:[.5,0,0,0]}],
      };
      const layers = translucentPreview(flow);
      expect(layers?.maps.ribbonBase === 'ribbon' && layers.maps.ribbonMask === 'mask'
        && layers.maps.ribbonDetail === 'detail' && layers.maps.ribbonDissolve === 'dissolve',
        'The shared ribbon master should bind the authored base, detail, mask and dissolve textures');
      expect(!translucentPreview({...flow, surface:{...flow.surface, shader_master:'M_Other_26_002'}}),
        'An unrelated master with matching texture names should keep its existing preview');
      expect(!translucentPreview({...flow, surface:{...flow.surface, blend_mode:'BLEND_Opaque'}}),
        'Opaque materials should keep their existing preview');
      const plume = {...flow, surface:{...flow.surface, parent:'MI_Ribbon', shader_master:'M_1030300_97_001'},
        textures:{BaseTexture1:'ribbon', Dissolve01:'dissolve'}};
      expect(translucentPreview(plume)?.maps.ribbonBase === 'ribbon',
        'The plume master should resolve through an intermediate material instance');

      const shader = createTranslucentShading();
      const material = new THREE.MeshStandardMaterial();
      material.customProgramCacheKey = () => shader.flags(material);
      material.onBeforeCompile = program => shader.compile(program, material);
      const geometry = new THREE.PlaneGeometry(2, 2);
      const secondary = geometry.attributes.uv.clone();
      for (let i = 0; i < secondary.count; i++) secondary.setX(i, secondary.getX(i) + 14.5);
      geometry.setAttribute('uv1', secondary);
      const picture = new THREE.Scene();
      picture.add(new THREE.Mesh(geometry, material));
      const camera = new THREE.OrthographicCamera(-1, 1, 1, -1, .1, 10);
      camera.position.z = 2;
      const webgl = new THREE.WebGLRenderer({alpha:true});
      const target = new THREE.WebGLRenderTarget(32, 32);
      webgl.setRenderTarget(target);
      const redMask = (...levels) => {
        // These cooked masks keep alpha white even on black texels.
        const texture = new THREE.DataTexture(new Uint8Array(levels.flatMap(red => [red, 0, 0, 255])), levels.length, 1);
        texture.wrapS = texture.wrapT = THREE.RepeatWrapping;
        texture.needsUpdate = true;
        return texture;
      };
      const black = redMask(0), white = redMask(255), stripes = redMask(0, 255);
      const pixelAt = (x, y = 16, seconds = 0) => {
        shader.update(material, material, seconds);
        webgl.render(picture, camera);
        const pixel = new Uint8Array(4);
        webgl.readRenderTargetPixels(target, x, y, 1, 1, pixel);
        return pixel;
      };
      applySurface(material, flow);
      material.translucentMaps = {ribbonBase: white, ribbonDetail: black, ribbonDissolve: white};
      expect(pixelAt(24)[3] === 0, 'An expected coverage texture keeps the ribbon hidden while it loads');
      const {Mask, ...unmaskedTextures} = flow.textures;
      applySurface(material, {...flow, textures:unmaskedTextures});
      expect(pixelAt(24)[3] > 150, 'A ribbon with no authored mask must display with the same loaded maps');
      applySurface(material, flow);
      expect(pixelAt(24)[3] === 0, 'Returning to a masked ribbon must restore its coverage requirement');
      material.translucentMaps = {...material.translucentMaps, ribbonBase: stripes, ribbonMask: white};
      expect(pixelAt(8)[3] === 0, 'Black red-channel texels leave the background clear');
      const stripe = pixelAt(24);
      expect(stripe[2] > stripe[0] && stripe[3] > 150, `The white stripe carries the authored emissive tint: ${stripe}`);
      expect(pixelAt(8, 16, 1)[3] > 150 && pixelAt(24, 16, 1)[3] === 0,
        'Authored UV speed scrolls the ribbon at a fixed time');
      material.translucentMaps = {...material.translucentMaps, ribbonMask: black};
      expect(pixelAt(24)[3] === 0, 'The coverage mask controls opacity independently of the base map');

      applySurface(material, {...flow, scalars:[{name:'Dissolve', value:1}, {name:'UVDissolveDir_MaskLerp', value:1},
        {name:'EdgeSharpness', value:4}]});
      material.translucentMaps = {ribbonBase: white, ribbonDetail: black, ribbonDissolve: white, ribbonMask: white};
      expect(pixelAt(8)[3] === 0 && pixelAt(29)[3] > 0,
        'At the authored dissolve endpoint only the surviving end of the directional ramp should render');

      applySurface(material, plume);
      material.translucentMaps = {ribbonBase: stripes, ribbonDissolve: white};
      expect(pixelAt(8)[3] > 150 && pixelAt(24)[3] === 0,
        'The plume should sample its authored secondary UVs with values above one');
      geometry.deleteAttribute('uv1');
      expect(pixelAt(8)[3] === 0 && pixelAt(24)[3] > 150,
        'The plume falls back to primary UVs if an imported mesh lacks secondary UVs');
      applySurface(material, {...plume, scalars:[{name:'Dissolve', value:1}, {name:'UVDissolveDir_MaskLerp', value:.712}]});
      material.translucentMaps = {ribbonBase: white, ribbonDissolve: black};
      const plumeCrown = pixelAt(16, 26);
      expect(plumeCrown[2] > plumeCrown[0] && plumeCrown[3] > 100 && plumeCrown[3] < 250,
        `The plume's authored reveal endpoint keeps a blue translucent crown: ${plumeCrown}`);
      applySurface(material, {...plume, scalars:[{name:'Dissolve', value:0}, {name:'UVDissolveDir_MaskLerp', value:.712}]});
      expect(pixelAt(16, 26)[3] === 0, 'An unrevealed plume clears the background through the dissolve map');
      black.dispose(); white.dispose(); stripes.dispose();
      material.dispose(); geometry.dispose(); target.dispose(); webgl.dispose();
    }""")


if __name__ == '__main__':
    from atelier import import_server
    try:
        with browser_session() as (page, base):
            check(page, base)
        print('Gallery ribbon browser checks passed')
    finally:
        import_server.shutdown()
