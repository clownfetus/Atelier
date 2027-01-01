# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Chromium pixel checks for the untextured eyelid shadow."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from audit_gallery_materials import browser_session


def check(page, base):
    page.goto(base + '/__audit')
    page.evaluate("""async () => {
      const THREE = await import('three');
      const {applySurface, applyEyeOverlay} = await import('/static/viewport-materials.js');
      const {createViewportEffects} = await import('/static/viewport-effects.js');
      function expect(condition, message) { if (!condition) throw Error(message); }
      const surface = {shader_master:'M_Common_FakeEyeShadow', blend_mode:'BLEND_TranslucentGreyTransmittance', opacity:1};
      const fields = {
        'Height - TotalOpacity': .88322, 'Height - UseLinearGradient': .688, HeightLinearPower: .90826,
        HeightRangeMin: .2, HeightRangeMax: 1.136, ReverseHeight: 1,
      };
      const renderer = new THREE.WebGLRenderer({alpha:true});
      const target = new THREE.WebGLRenderTarget(32, 32);
      renderer.setRenderTarget(target);
      const scene = new THREE.Scene(), modelRoot = new THREE.Group(), grid = new THREE.Group();
      const effects = createViewportEffects({renderer, scene, modelRoot, grid, reduced:{matches:true}});
      const camera = new THREE.OrthographicCamera(-1, 1, 1, -1, .1, 10);
      camera.position.z = 2;
      const geometry = new THREE.PlaneGeometry(2, 2);
      // Match the installed eyelid strip: the upper edge uses V=0.
      const uv = geometry.getAttribute('uv');
      for (let i = 0; i < uv.count; i++) uv.setY(i, 1 - uv.getY(i));
      const source = new THREE.MeshStandardMaterial(), display = new THREE.MeshBasicMaterial({transparent:true});
      scene.add(new THREE.Mesh(geometry, display));
      function update(values, textures) {
        const info = {surface, textures, scalars:Object.entries(values).map(([name,value]) => ({name,value}))};
        applySurface(source, info);
        applyEyeOverlay(source, info);
        display.opacity = source.opacity;
        effects.tint(display, source, true);
        renderer.render(scene, camera);
      }
      function alpha(y) {
        const pixel = new Uint8Array(4);
        renderer.readRenderTargetPixels(target, 16, y, 1, 1, pixel);
        return pixel[3];
      }
      update(fields);
      const top = alpha(31), middle = alpha(16), bottom = alpha(5);
      expect(top > 40 && top < 57 && top > middle && middle > 10 && bottom === 0,
        `The lash edge should feather towards the iris: ${top},${middle},${bottom}`);
      update({...fields, ReverseHeight:0});
      expect(alpha(31) === 0 && alpha(0) > 40, 'Authored direction should reverse the falloff');
      const mask = new THREE.DataTexture(new Uint8Array([0, 128, 0, 255]), 1, 1);
      mask.needsUpdate = true;
      display.alphaMap = mask;
      display.needsUpdate = true;
      update(fields, {OpacityMask:'Characters/Common/EyeShadowMask'});
      expect(alpha(31) === alpha(5) && alpha(31) >= 26 && alpha(31) <= 30,
        `A texture-masked overlay must keep its existing coverage path: ${alpha(31)},${alpha(5)}`);
      display.alphaMap = null;
      display.needsUpdate = true;
      update(fields);
      expect(alpha(31) === top && alpha(5) === bottom,
        `Returning to the cached gradient shader must restore the active height uniforms: ${alpha(31)},${alpha(5)} (expected ${top},${bottom})`);
      for (const resource of [mask, geometry, source, display, target, renderer]) resource.dispose();
      effects.clear();
    }""")


if __name__ == '__main__':
    from atelier import import_server
    try:
        with browser_session() as (page, base):
            check(page, base)
        print('Gallery eyelid shadow browser checks passed')
    finally:
        import_server.shutdown()
