# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Chromium regression for SimpleGlass with a highlight mask and no reflection map."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from audit_gallery_materials import browser_session


if __name__ == '__main__':
    with browser_session() as (page, base):
        page.goto(base + '/__audit')
        page.evaluate("""async () => {
          const THREE = await import('three');
          const {applySurface, characterSurfaceDetails, previewOpacityMap, textureRoles, translucentPreview} = await import('/static/viewport-materials.js');
          const {createTranslucentShading} = await import('/static/viewport-translucency.js');
          const material = new THREE.MeshStandardMaterial();
          const info = {surface:{shader_master:'M_SimpleGlass', blend_mode:'BLEND_Translucent', opacity:.05},
            textures:{HighlightMask:'Mask'}, scalars:[{name:'Opacity_HighLight',value:.5}, {name:'HighlightIntensity',value:3}]};
          const crystal = {surface:{...info.surface,shader_master:'M_Common_TransCrystal'}, textures:{
            DiffuseTex:'Crystal colour', BaseTex:'Secondary texture', NormalMap:'Crystal normal',
            OpacityTex:'Crystal opacity', ReflectionTex:'Crystal reflection'}};
          if (textureRoles(crystal).basecolor !== 'Crystal colour' || previewOpacityMap(crystal).path !== 'Crystal opacity' ||
              characterSurfaceDetails(crystal).normal !== 'Crystal normal' || translucentPreview(crystal)?.maps.reflection !== 'Crystal reflection') {
            throw Error('The shared translucent crystal lost its authored surface inputs');
          }
          applySurface(material, info);
          if (material.translucency?.maps.highlight !== 'Mask') throw Error('The highlight-only material lost its mask');
          const texture = new THREE.DataTexture(new Uint8Array([255,255,255,255]), 1, 1);
          texture.needsUpdate = true;
          material.translucentMaps = {highlight:texture};
          const optics = createTranslucentShading();
          material.customProgramCacheKey = () => optics.flags(material);
          material.onBeforeCompile = shader => optics.compile(shader, material);
          const renderer = new THREE.WebGLRenderer({alpha:true}), scene = new THREE.Scene();
          const camera = new THREE.OrthographicCamera(-1,1,1,-1,.1,5);
          camera.position.z = 2;
          const mesh = new THREE.Mesh(new THREE.PlaneGeometry(2,2), material);
          scene.add(mesh);
          const frame = new THREE.WebGLRenderTarget(16,16);
          renderer.setRenderTarget(frame);
          const render = () => {
            optics.update(material, material, 0);
            renderer.render(scene, camera);
            const pixels = new Uint8Array(4);
            renderer.readRenderTargetPixels(frame, 8, 8, 1, 1, pixels);
            return pixels;
          };
          const lit = render();
          material.translucentMaps = {};
          const plain = render();
          if (!(lit[0] > plain[0] && lit[3] > plain[3] && lit[3] < 255)) {
            throw Error(`The mask must add a translucent glint. Lit ${lit}. Plain ${plain}.`);
          }
          renderer.dispose(); frame.dispose(); material.dispose(); mesh.geometry.dispose(); texture.dispose();
        }""")
    print('Gallery glass rendering check passed')
