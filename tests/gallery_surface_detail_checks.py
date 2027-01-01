# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Chromium regression for authored surface maps and extra specular lighting."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from audit_gallery_materials import browser_session


def check(page, base):
    page.goto(base + '/__audit')
    page.evaluate("""async () => {
      const THREE = await import('three');
      const {characterSurfaceDetails, applySurface} = await import('/static/viewport-materials.js');
      const {createGalleryShading, galleryShade} = await import('/static/viewport-gallery.js');
      function expect(condition, message) { if (!condition) throw Error(message); }
      const shared = {
        textures:{BaseColor:'Cosmetic_D', ORM:'Cosmetic_ORM', Normal:'Cosmetic_N', SpecularTexture:'Cosmetic_S'},
        inherited_colors:[{name:'ExtraSpecularTint',rgba:[.5,.5,.5,1]}],
        inherited_scalars:[{name:'ExtraSpecularRoughness',value:.42},{name:'NormalIntensity',value:.6}],
      };
      const body = {...shared, surface:{shader_master:'M_Common_MucusBody',blend_mode:'BLEND_Masked'},
        textures:{FlowMapNormal:'AnimatedFlow_N', Mucus_Mask:'FlowMask', ...shared.textures}};
      const cape = {...shared, surface:{shader_master:'M_Common_Cape',blend_mode:'BLEND_Masked'},
        textures:{BackBaseColor:'Back_D', BackNormal:'Back_N', ...shared.textures}};
      const stocking = {...shared, surface:{shader_master:'M_Common_Stocking',blend_mode:'BLEND_Masked'}};
      const cloak = {surface:{parent:'M_1018001_Cloak',blend_mode:'BLEND_Masked'},
        textures:{BaseColor:'Cloth_D',BackBaseColor:'Back_D',ORM:'Cloth_ORM',Normal:'Cloth_N'}};
      for (const info of [body, cape, stocking]) {
        const detail = characterSurfaceDetails(info);
        expect(detail.normal === 'Cosmetic_N' && detail.orm === 'Cosmetic_ORM' && detail.specular === 'Cosmetic_S',
          `Wrong surface inputs for ${info.surface.shader_master}: ${JSON.stringify(detail)}`);
      }
      expect(characterSurfaceDetails(cloak).normal === 'Cloth_N', 'Masked cloak should use its authored normal');
      const sheer = {...cape, surface:{shader_master:'M_1024500_27_Cape_001',
        blend_mode:'BLEND_TranslucentGreyTransmittance',opacity:.5,two_sided:true},
        textures:{...cape.textures,CapeMask:'CapeMask'}};
      expect(characterSurfaceDetails(sheer).specular === 'Cosmetic_S', 'Colour-textured cape should bind extra specular');
      expect(!characterSurfaceDetails({...sheer, textures:shared.textures}).specular,
        'General transmittance must leave extra specular to its own shader');
      for (const blend_mode of ['BLEND_Additive','BLEND_AlphaComposite']) {
        const effect = {...sheer, surface:{...sheer.surface, blend_mode}};
        expect(!characterSurfaceDetails(effect).specular && !galleryShade(effect)?.specular,
          `${blend_mode} must leave extra specular to its own shader`);
      }
      const eye = {...shared, surface:{shader_master:'M_Common_Eye',blend_mode:'BLEND_Masked'},eye_preview:true};
      expect(!characterSurfaceDetails(eye).specular, 'Composited eye must keep its own inputs');
      const rotatingEye = {...shared, surface:{shader_master:'M_Common_RotateEyes',blend_mode:'BLEND_Masked'},
        textures:{...shared.textures, BaseColorIris:'Iris'}};
      expect(!characterSurfaceDetails(rotatingEye).specular, 'Rotating iris materials must keep their own lighting');

      const gallery = createGalleryShading();
      const material = new THREE.MeshStandardMaterial({color:0x333333, roughness:.9});
      applySurface(material, sheer);
      expect(material.normalScale.x === .6 && material.normalScale.y === -.6, 'Cape should use authored normal strength');
      const mask = new THREE.DataTexture(new Uint8Array([255,255,255,255]), 1, 1);
      mask.needsUpdate = true;
      material.gallerySpecularMap = mask;
      material.customProgramCacheKey = () => gallery.flags(material);
      material.onBeforeCompile = shader => gallery.compile(shader, material);
      const renderer = new THREE.WebGLRenderer({alpha:true});
      const target = new THREE.WebGLRenderTarget(16, 16);
      renderer.setRenderTarget(target);
      const camera = new THREE.OrthographicCamera(-1, 1, 1, -1, .1, 10);
      camera.position.z = 2;
      const scene = new THREE.Scene(), plane = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), material);
      const light = new THREE.DirectionalLight(0xffffff, .4);
      light.position.set(0, 0, 1);
      scene.add(plane, light);
      const sample = shade => {
        gallery.update(material, shade);
        renderer.render(scene, camera);
        const pixel = new Uint8Array(4);
        renderer.readRenderTargetPixels(target, 8, 8, 1, 1, pixel);
        return pixel;
      };
      const basePixel = sample(null), shinyPixel = sample(galleryShade(sheer));
      expect(shinyPixel[0] > basePixel[0] + 10 && shinyPixel[3] === basePixel[3],
        `Extra specular should brighten the lit cape and preserve its opacity: ${basePixel} vs ${shinyPixel}`);
      expect(sample(null)[0] === basePixel[0], 'Clearing Gallery shading must clear the extra lobe');
      mask.dispose(); material.dispose(); plane.geometry.dispose(); target.dispose(); renderer.dispose();
    }""")


if __name__ == '__main__':
    from atelier import import_server
    try:
        with browser_session() as (page, base):
            check(page, base)
        print('Gallery surface detail browser checks passed')
    finally:
        import_server.shutdown()
