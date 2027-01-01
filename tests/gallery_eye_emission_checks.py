# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Chromium framebuffer checks for the common iris emissive mask."""

import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from audit_gallery_materials import browser_session


def check(page, base):
    page.goto(base + '/__audit')
    page.evaluate("""async () => {
      const THREE = await import('three');
      const {applyEmissive, preparePreviewTexture} = await import('/static/viewport-materials.js');
      function expect(condition, message) { if (!condition) throw Error(message); }

      const rel = encodeURIComponent('Characters/Test/MI_Eye');
      const info = await fetch(`/api/material_original?game_rel=${rel}`).then(response => response.json());
      expect(info.eye_preview && info.eye_emission, 'The shared eye material must advertise its authored iris glow');
      const texture = preparePreviewTexture(await new THREE.TextureLoader().loadAsync(
        `/api/eye_texture?game_rel=${rel}&layer=emissive&original=1`), 'eyeEmissiveMap');
      const target = new THREE.WebGLRenderTarget(64, 32);
      const renderer = new THREE.WebGLRenderer();
      renderer.setRenderTarget(target);
      const scene = new THREE.Scene(), camera = new THREE.OrthographicCamera(-1, 1, .5, -.5, .1, 10);
      camera.position.z = 2;
      scene.add(new THREE.AmbientLight(0xffffff, .65));
      const material = new THREE.MeshStandardMaterial({color: 0xc08770});
      const iris = new THREE.PlaneGeometry(1, 1), teeth = iris.clone();
      const teethUV = teeth.getAttribute('uv');
      for (let i = 0; i < teethUV.count; i++) teethUV.setX(i, 1 + teethUV.getX(i));
      for (const [geometry, x] of [[iris, -.5], [teeth, .5]]) {
        const mesh = new THREE.Mesh(geometry, material);
        mesh.position.x = x;
        scene.add(mesh);
      }
      function pixel(x, y = 16) {
        const result = new Uint8Array(4);
        renderer.readRenderTargetPixels(target, x, y, 1, 1, result);
        return [...result];
      }
      renderer.render(scene, camera);
      const eyeBefore = pixel(16), toothBefore = pixel(48), scleraBefore = pixel(5);
      expect(eyeBefore[0] > 0 && toothBefore[0] > 0, 'Both UV tiles must render their diffuse surfaces');
      material.emissiveMap = texture;
      material.needsUpdate = true;
      applyEmissive(material, info);
      renderer.render(scene, camera);
      const eyeAfter = pixel(16), toothAfter = pixel(48), scleraAfter = pixel(5);
      expect(eyeAfter[0] === eyeBefore[0] && eyeAfter[1] > 230 && eyeAfter[2] > 230,
        `The authored cyan glow must land on the iris: ${eyeBefore} -> ${eyeAfter}`);
      expect(String(toothAfter) === String(toothBefore), `Adjacent UV tile changed: ${toothBefore} -> ${toothAfter}`);
      expect(String(scleraAfter) === String(scleraBefore), 'The sclera must keep its original diffuse colour');
      applyEmissive(material, info, [0, 0, 0]);
      renderer.render(scene, camera);
      expect(String(pixel(16)) === String(eyeBefore), 'Recolour must update glow without touching the diffuse');

      const authored = preparePreviewTexture(new THREE.Texture(), 'emissiveMap');
      expect(authored.wrapS === THREE.RepeatWrapping && authored.generateMipmaps,
        'Authored emissive textures must keep their ordinary sampler');
      for (const resource of [authored, iris, teeth, material, texture, target, renderer]) resource.dispose();
    }""")


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='atelier-eye-emission-') as directory:
        os.environ['ATELIER_DATA_DIR'] = directory
        from atelier import import_server
        from atelier.web import routes

        params = {'surface': {'parent': 'M_Common_Eye_Opt', 'parent_path': 'Characters/Common/Materials/M_Common_Eye_Opt'},
                  'textures': {'IrisBaseColor': 'Iris', 'ScleraBaseColor': 'Sclera'},
                  'colors': [{'name': 'EmissiveColor', 'rgba': [0, .76667, 1, 0]}],
                  'scalars': [{'name': 'IrisUVRadius', 'value': .11}, {'name': 'IrisBorderWidth', 'value': .0381},
                              {'name': 'EmissiveStrength', 'value': 70.58184}]}
        try:
            with patch.object(routes, 'read_material_original', return_value=params), browser_session() as (page, base):
                check(page, base)
            print('Gallery iris emission browser checks passed')
        finally:
            import_server.shutdown()
