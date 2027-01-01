# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Chromium pixel checks for the shared M_StdAdv viewport recipe."""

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

      const surface = {parent:'MI_WaterR', shader_master:'M_StdAdv', effect_preview:'stdAdv', opacity:.5,
        blend_mode:'BLEND_TranslucentGreyTransmittance', two_sided:true};
      const material = {surface, textures:{BaseTexture1:'water', BaseTexture2:'detail', Mask:'coverage', Dissolve01:'noise'},
        inherited_colors:[{name:'UVSpeedOffset_Base01', rgba:[.5, 0, 0, 0]}, {name:'Step1Color', rgba:[0, .6, 1, 1]}]};
      const effect = translucentPreview(material);
      expect(effect.maps.advMask === 'coverage' && effect.maps.advDissolve === 'noise', 'Authored mask and dissolve are required');
      expect(effect.uniforms.atelierAdvBaseMotion[0] === .5, 'Inherited scrolling parameters are required');
      expect(!translucentPreview({...material, surface:{...surface, effect_preview:undefined}}), 'Unidentified graph changed');
      expect(!translucentPreview({...material, surface:{...surface, preview_omitted:'Disabled game effect'}}), 'Disabled effect changed');

      const renderer = new THREE.WebGLRenderer({alpha:true});
      const target = new THREE.WebGLRenderTarget(16, 16);
      renderer.setRenderTarget(target);
      const stage = new THREE.Scene();
      const camera = new THREE.OrthographicCamera(-1, 1, 1, -1, .1, 10);
      camera.position.z = 2;
      const geometry = new THREE.PlaneGeometry(2, 2);
      const shader = createTranslucentShading(), preview = new THREE.MeshStandardMaterial();
      preview.customProgramCacheKey = () => shader.flags(preview);
      preview.onBeforeCompile = program => shader.compile(program, preview);
      applySurface(preview, material);
      stage.add(new THREE.Mesh(geometry, preview));
      function texture(...grey) {
        const pixels = new Uint8Array(grey.flatMap(level => [level, level, level, 255]));
        const map = new THREE.DataTexture(pixels, grey.length, 1);
        map.wrapS = map.wrapT = THREE.RepeatWrapping;
        map.needsUpdate = true;
        return map;
      }
      const clear = texture(0), solid = texture(255), strip = texture(0, 255);
      function pixel(seconds) {
        shader.update(preview, preview, seconds);
        renderer.render(stage, camera);
        const rgba = new Uint8Array(4);
        renderer.readRenderTargetPixels(target, 4, 8, 1, 1, rgba);
        return rgba;
      }
      preview.translucentMaps = {advBase:strip, advDetail:solid};
      expect(pixel(1)[3] === 0, 'Geometry must stay clear while authored masks load');
      preview.translucentMaps = {...preview.translucentMaps, advMask:solid, advDissolve:solid};
      expect(pixel(0)[3] === 0, 'Texture coverage must keep the dark texels clear');
      const water = pixel(1);
      expect(water[2] > water[1] && water[1] > water[0] && water[3] >= 122 && water[3] <= 132,
        `Scrolling should reveal a blue layer at its inherited opacity: ${water}`);
      preview.translucentMaps = {...preview.translucentMaps, advMask:clear};
      expect(pixel(1)[3] === 0, 'Editing the coverage texture should replace the active sampler');
      preview.translucentMaps = {...preview.translucentMaps, advMask:solid};
      applySurface(preview, {...material, scalars:[{name:'Dissolve', value:1}]});
      expect(pixel(1)[3] === 0, 'Fully dissolved geometry must stay clear');

      const fire = {...material, textures:{BaseTexture1:'noise', BaseTexture2:'flame', BaseNoiseTex01:'warp',
        BaseNoiseTex02:'warp mask', Dissolve01NoiseMask_Tex:'distortion'},
        colors:[{name:'Step1Color', rgba:[1, .35, 0, 1]}], scalars:[{name:'Alpha', value:.5},
          {name:'BaseNoise01_Strength', value:.13}, {name:'Dissolve01NoiseMask_Strength', value:.152}]};
      applySurface(preview, fire);
      preview.translucentMaps = {advBase:solid, advDetail:solid, advWarp:clear, advWarpMask:solid, advDissolveNoise:solid};
      const flame = pixel(1);
      expect(flame[0] > flame[1] && flame[1] > flame[2] && flame[3] >= 59 && flame[3] <= 68,
        `The warped flame must render its authored warm tint at quarter opacity: ${flame}`);
      for (const resource of [clear, solid, strip, geometry, preview, target, renderer]) resource.dispose();
    }""")


if __name__ == '__main__':
    from atelier import import_server
    try:
        with browser_session() as (page, base):
            check(page, base)
        print('Gallery M_StdAdv browser checks passed')
    finally:
        import_server.shutdown()
