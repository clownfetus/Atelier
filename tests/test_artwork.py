"""Model Studio's single-island decal path with a generated plane and a real project PNG."""
from io import BytesIO
from pathlib import Path
import os
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image
from playwright.sync_api import expect

from assembly_browser_checks import HOOK, MESH, ROOT
from studio_continuity_checks import studio


class Placement(unittest.TestCase):
    def test_cancel_review_save_and_remove_on_one_island(self):
        with studio() as (context,url):
            from atelier import artwork
            from atelier.web import routes
            self.addCleanup(routes.shutdown,5)
            top = [1, 0,0, 1,0, 1,1]
            for duplicate in (top, [0, *top[1:]]):
                with self.assertRaisesRegex(ValueError, 'mirrored'):
                    artwork.island_mask(np.asarray([top,duplicate], dtype='<f4').tobytes(),(32,32))
            texture = 'Characters/1029/1029001/Textures/T_Plane_D'
            project = Path(routes.PROJECTS_ROOT,'Smoke A')
            target = project / (texture+'.png')
            target.parent.mkdir(parents=True)
            Image.new('RGBA',(128,128),(50,80,180,123)).save(target)
            initial = target.read_bytes()
            mark = BytesIO()
            Image.new('RGBA',(40,20),(0,255,0,225)).save(mark,'PNG')
            stub = project.parent / 'fixture'
            stub.with_suffix('.uasset').write_bytes(b'fixture')
            page = context.new_page()
            page.set_viewport_size({'width':1420,'height':910})
            page.set_default_timeout(8000)
            errors = []
            page.on('pageerror',lambda e: errors.append(str(e)))
            hook = HOOK.replace('new THREE.BoxGeometry(.75,1.15,.45)',
                'new THREE.PlaneGeometry(1,1.2)').replace("[side*.59,1.58,0],0","[side*.59,1.58,0],1")
            hook += """
              window.__readyArtwork = () => !materialTask && !modelLoading && baselineMaps.size;
              window.__plane = () => {
                const plane=modelRoot.getObjectByName('Torso fixture'), uv=plane.geometry.attributes.uv;
                for(let i=0;i<uv.count;i++)uv.setX(i,uv.getX(i)*.5);
                uv.needsUpdate=true;
                return __assembly.point('Torso fixture');
              };
            """
            source = (ROOT/'gui/viewport.js').read_text(encoding='utf-8') + hook
            page.route('**/static/viewport.js',lambda r:r.fulfill(body=source,content_type='text/javascript'))
            page.route('**/api/skin_meshes?*',lambda r:r.fulfill(json=[dict(game_rel=MESH,name='Test',kind='body')]))
            page.route('**/api/texture_png?*',lambda r:r.fulfill(body=target.read_bytes(),content_type='image/png'))
            def materials(route):
                output = {}
                for obj in route.request.post_data_json['meshes']:
                    for slot in obj['slots']:
                        body = slot['material_index'] == 0
                        output[slot['key']] = dict(game_rel='Materials/'+slot['name'],mesh_game_rel=MESH,
                            slot_name=slot['name'],slot_index=slot['material_index'],mapping_via='imports',
                            colors=[],scalars=[],surface={'parent':'M_Character','blend':'BLEND_Opaque'},
                            textures={'BaseColor':texture} if body else {},tex_ver={texture:'0'},
                            texture_roles={'basecolor':texture} if body else {},
                            texture_sources=[dict(slot='BaseColor',game_rel=texture,role='basecolor',
                                url='/api/texture_png?game_rel='+texture)] if body else [])
                route.fulfill(json={'ok':True,'materials':output})
            page.route('**/api/skin_materials',materials)
            def start():
                page.locator('.vp-art-start').click()
                page.mouse.click(point['x'],point['y'])
                page.wait_for_function("""document.querySelector('.vp-art-body:not([hidden])') ||
                    document.querySelector('.vp-art-start:not([hidden])')""")
                self.assertTrue(page.locator('.vp-art-body').is_visible(), page.locator('.vp-artwork').inner_text())
            def wait_saved():
                page.wait_for_function("""document.querySelector('.vp-art-start:not([hidden])') ||
                    document.querySelector('.vp-art-body:not([hidden]):not([inert])')""",timeout=30000)
                self.assertFalse(page.locator('.vp-art-body').is_visible(),page.locator('.vp-artwork').all_text_contents())
            try:
                with patch.object(routes,'ensure_work_base',return_value=str(stub)):
                    page.goto(url)
                    page.wait_for_function("window.__assembly && window.atelierProject?.()")
                    page.evaluate("mesh=>AtelierViewport.openMesh(mesh,'Decal fixture')", MESH)
                    page.wait_for_function('__readyArtwork()')
                    point = page.evaluate('__plane()')
                    page.mouse.click(point['x'],point['y'])
                    start()
                    file = dict(name='mark.png',mimeType='image/png',buffer=mark.getvalue())
                    page.locator('.vp-art-fields input[type=file]').set_input_files(file)
                    page.locator('.vp-art-confirm').click()
                    expect(page.locator('.vp-art-confirm')).to_have_text('Save artwork')
                    page.locator('.vp-art-cancel').click()
                    self.assertEqual(target.read_bytes(), initial)
                    self.assertFalse((project/'.atelier'/'artwork').exists())
                    start()
                    page.locator('.vp-art-fields input[type=file]').set_input_files(file)
                    page.locator('.vp-art-fields input[name=width]').fill('80')
                    page.locator('.vp-art-confirm').click()
                    expect(page.locator('.vp-art-confirm')).to_have_text('Save artwork')
                    page.locator('.vp-art-confirm').click()
                    wait_saved()
                    with Image.open(target) as image:
                        self.assertEqual(image.getextrema()[3], (123,123))
                        self.assertGreater(image.getpixel((32,64))[1], 180)
                        self.assertEqual(image.crop((64,0,128,128)).getextrema()[1],(80,80))
                    [layer] = (project/'.atelier'/'artwork').glob('*/layer.json')
                    self.assertEqual(artwork.archive_files(project,layer.parent), ['layer.json','before.png'])
                    saved = target.read_bytes()
                    target.write_bytes(initial)
                    self.assertFalse(artwork.archive_files(project,layer.parent))
                    target.write_bytes(saved)
                    page.wait_for_function('__readyArtwork()')
                    start()
                    expect(page.locator('.vp-art-fields input[name=width]')).to_have_value('80')
                    page.locator('.vp-art-remove').click()
                    expect(page.locator('.vp-art-confirm')).to_have_text('Remove layer')
                    page.locator('.vp-art-confirm').click()
                    wait_saved()
                    self.assertEqual(target.read_bytes(), initial)
                    self.assertEqual(errors,[])
            except Exception:
                print('Artwork',errors,page.locator('.vp-artwork').all_text_contents(),flush=True)
                if os.getenv('ATELIER_REVIEW_REPORT'):
                    page.screenshot(path=str(Path(os.environ['ATELIER_REVIEW_REPORT'],'artwork.png')))
                raise
            finally:
                page.close()


if __name__ == '__main__':
    unittest.main()
