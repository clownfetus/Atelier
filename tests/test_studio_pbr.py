"""Unit tests for Studio Fidelity PBR role detection and max_dim preview scaling."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent


class StudioPbrTests(unittest.TestCase):
    def test_gallery_hair_uses_noise_or_direction_without_a_brightness_texture(self):
        script = """
            import { registerHooks } from 'node:module';
            import { pathToFileURL } from 'node:url';
            registerHooks({resolve(name, context, nextResolve) {
                return name === 'three'
                    ? {url: pathToFileURL('./gui/vendor/three/three.module.min.js').href, shortCircuit: true}
                    : nextResolve(name, context);
            }});
            const { MeshStandardMaterial, Texture } = await import('three');
            const { createGalleryShading, galleryShade } = await import('./gui/viewport-gallery.js');
            const { characterSurfaceDetails } = await import('./gui/viewport-materials.js');
            const masked = {surface:{parent:'M_Character_Hair_VFX', blend_mode:'BLEND_Masked'},
                scalars:[{name:'Anisotropy Direction',value:-.9},{name:'SpecularLimit',value:.18}],
                textures:{Normal:'StrandsN',SpecularShift:'Shift',AnisotropyNoise:'Noise'}};
            const directional = {...masked, textures:{Normal:'StrandsN',SpecularShift:'Shift'}};
            const gallery = createGalleryShading();
            function check(info, noise = false) {
                const shade = galleryShade(info);
                const material = new MeshStandardMaterial();
                if (noise) material.galleryHairNoise = new Texture();
                material.galleryHairShift = new Texture();
                gallery.update(material, shade);
                const shader = {vertexShader:'#include <uv_vertex>', fragmentShader:'#include <lights_physical_pars_fragment>', uniforms:{}};
                gallery.compile(shader, material);
                return {hair:shader.fragmentShader.includes('vec3 strand ='), noise:shader.fragmentShader.includes('texture2D(atelierHairNoise'),
                    brightness:shader.fragmentShader.includes('texture2D(atelierHairMap'), limit:shade?.hair?.limit ?? null};
            }
            console.log(JSON.stringify({role:characterSurfaceDetails(masked).noise, masked:check(masked,true), directional:check(directional),
                customRole:characterSurfaceDetails({...masked,slot_name:'MI_Asset_Hair_01',surface:{parent:'M_Asset_Custom'}}).noise,
                disabled:check({...directional,scalars:[{name:'SpecularLimit',value:0}]}),
                basic:check({...directional,scalars:[]}),
                card:check({...masked,surface:{parent:'M_Common_Translucent_Lobby',blend_mode:'BLEND_TranslucentGreyTransmittance'}})}));
        """
        proc = subprocess.run(["node", "--input-type=module", "-e", script], cwd=ROOT,
                              capture_output=True, text=True, check=True)
        data = json.loads(proc.stdout)
        self.assertEqual(data.get('role'), 'Noise')
        self.assertEqual(data.get('customRole'), 'Noise')
        self.assertEqual(data['masked'], {'hair': True, 'noise': True, 'brightness': False, 'limit': .18})
        self.assertEqual(data['directional'], {'hair': True, 'noise': False, 'brightness': False, 'limit': .18})
        self.assertTrue(data['basic']['hair'])
        self.assertFalse(data['disabled']['hair'])
        self.assertFalse(data['card']['hair'])

    def test_procedural_eye_shadow_keeps_the_iris_visible(self):
        script = """
            import { registerHooks } from 'node:module';
            import { pathToFileURL } from 'node:url';
            registerHooks({resolve(name, context, nextResolve) {
                return name === 'three'
                    ? {url: pathToFileURL('./gui/vendor/three/three.module.min.js').href, shortCircuit: true}
                    : nextResolve(name, context);
            }});
            const { MeshStandardMaterial } = await import('three');
            const { applySurface, applyEyeOverlay } = await import('./gui/viewport-materials.js');
            const material = new MeshStandardMaterial();
            const info = {surface:{shader_master:'M_Common_FakeEyeShadow', blend_mode:'BLEND_TranslucentGreyTransmittance'},
                scalars:[{name:'Height - TotalOpacity',value:.945}]};
            applySurface(material, info);
            applyEyeOverlay(material, info);
            console.log(JSON.stringify({opacity:material.opacity, color:material.color.getHex()}));
        """
        proc = subprocess.run(["node", "--input-type=module", "-e", script], cwd=ROOT,
                              capture_output=True, text=True, check=True)
        data = json.loads(proc.stdout)
        self.assertAlmostEqual(data['opacity'], .945 * .25)
        self.assertEqual(data['color'], 0x0b0710)

    def test_jeff_visor_composites_the_authored_face_texture(self):
        script = """
            import { registerHooks } from 'node:module';
            import { pathToFileURL } from 'node:url';
            registerHooks({resolve(name, context, nextResolve) {
                return name === 'three'
                    ? {url: pathToFileURL('./gui/vendor/three/three.module.min.js').href, shortCircuit: true}
                    : nextResolve(name, context);
            }});
            const { MeshStandardMaterial, Texture, SRGBColorSpace } = await import('three');
            const { applySurface, preparePreviewTexture, textureRoles, translucentTextureSlot } =
                await import('./gui/viewport-materials.js');
            const { createTranslucentShading } = await import('./gui/viewport-translucency.js');
            function check(path, master) {
                const info = {
                    game_rel:`Characters/1047/${path}`,
                    surface:{shader_master:master, blend_mode:'BLEND_Masked'},
                    textures:{BaseColor:'visor', SeparationTex:'face'},
                };
                const material = new MeshStandardMaterial();
                applySurface(material, info);
                const face = preparePreviewTexture(new Texture(), translucentTextureSlot('visorFace'));
                material.translucentMaps = {visorFace:face};
                const renderer = createTranslucentShading();
                renderer.update(material, material, 0);
                const shader = {vertexShader:'#include <uv_vertex>',
                    fragmentShader:'#include <normal_fragment_maps>', uniforms:{}};
                renderer.compile(shader, material);
                return {
                    base:textureRoles(info).basecolor,
                    face:material.translucency?.maps.visorFace ?? null,
                    composite:shader.fragmentShader.includes('mix(diffuseColor.rgb, visorFace.rgb, visorFace.a)'),
                    srgb:face.colorSpace === SRGBColorSpace,
                };
            }
            console.log(JSON.stringify({
                gameplay:check('1047002/Materials/MI_1047002_Equip_01','M_1047002_JellyPixel'),
                lobbyChroma:check('1047007/Material/Lobby/MI_1047007_Equip_01','M_Common_JellyPixel'),
                lobbyVfx:check('1047002/Materials/Lobby/MI_1047002_Equip_09_VFX','M_Common_JellyPixel'),
                lobbyBase:check('1047002/Materials/Lobby/MI_1047002_Equip_01','M_Common_Jelly'),
            }));
        """
        proc = subprocess.run(["node", "--input-type=module", "-e", script], cwd=ROOT,
                              capture_output=True, text=True, check=True)
        result = json.loads(proc.stdout)
        expected = {'base': 'visor', 'face': 'face', 'composite': True, 'srgb': True}
        self.assertEqual(result['gameplay'], expected)
        self.assertEqual(result['lobbyChroma'], expected)
        self.assertEqual(result['lobbyVfx'], expected)
        self.assertEqual(result['lobbyBase'], {**expected, 'face': None, 'composite': False})

    def test_jeff_goggle_cover_respects_the_authored_opacity_range(self):
        script = """
            import { registerHooks } from 'node:module';
            import { pathToFileURL } from 'node:url';
            registerHooks({resolve(name, context, nextResolve) {
                return name === 'three'
                    ? {url: pathToFileURL('./gui/vendor/three/three.module.min.js').href, shortCircuit: true}
                    : nextResolve(name, context);
            }});
            const { MeshStandardMaterial } = await import('three');
            const { applySurface } = await import('./gui/viewport-materials.js');
            const { createTranslucentShading } = await import('./gui/viewport-translucency.js');
            const info = {
                surface:{parent:'M_300_GlassCover', blend_mode:'BLEND_TranslucentGreyTransmittance',
                    parent_path:'Characters/1047/1047CommonMaterial/300/M_300_GlassCover'},
                scalars:[{name:'Cover - OpacityMin', value:.14},{name:'Cover - OpacityMax', value:.94542}],
            };
            const material = new MeshStandardMaterial();
            applySurface(material, info);
            const renderer = createTranslucentShading();
            renderer.update(material, material, 0);
            const shader = {vertexShader:'#include <uv_vertex>',
                fragmentShader:'#include <normal_fragment_maps>', uniforms:{}};
            renderer.compile(shader, material);
            const min = shader.uniforms.atelierCoverMin?.value ?? null;
            const max = shader.uniforms.atelierCoverMax?.value ?? null;
            const gradient = shader.fragmentShader.includes('diffuseColor.a *= mix(atelierCoverMin, atelierCoverMax, coverEdge)');
            console.log(JSON.stringify({min, max, gradient, transparent:material.transparent, depthWrite:material.depthWrite}));
        """
        proc = subprocess.run(["node", "--input-type=module", "-e", script], cwd=ROOT,
                              capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(proc.stdout), {'min': .14, 'max': .94542, 'gradient': True,
                                                   'transparent': True, 'depthWrite': False})

    def test_gallery_shading_uses_authored_colours_and_live_overrides(self):
        script = """
            import { registerHooks } from 'node:module';
            import { pathToFileURL } from 'node:url';
            registerHooks({resolve(name, context, nextResolve) {
                return name === 'three'
                    ? {url: pathToFileURL('./gui/vendor/three/three.module.min.js').href, shortCircuit: true}
                    : nextResolve(name, context);
            }});
            const { galleryShade } = await import('./gui/viewport-gallery.js').catch(() => ({}));
            const info = {surface:{parent:'M_Common_Skin'}, colors:[{name:'MC_Shade_1',rgba:[.4,.3,.2,.6]}],
                inherited_colors:[{name:'MC_Shade_0',rgba:[1,.8,.8,.8]},{name:'MC_Shade_2',rgba:[.2,.2,.3,.2]}]};
            const shade = galleryShade?.(info, {MC_Shade_1:[.6,.5,.4,.6]});
            const partial = galleryShade?.({...info, inherited_colors:[]});
            const stockings = galleryShade?.({colors:[{name:'ExtraSpecularTint',rgba:[1,.85,0,1]}],
                scalars:[{name:'ExtraSpecularRoughness',value:.25}]});
            console.log(JSON.stringify({shade, partial, stockings}));
        """
        proc = subprocess.run(["node", "--input-type=module", "-e", script], cwd=ROOT,
                              capture_output=True, text=True, check=True)
        data = json.loads(proc.stdout)
        self.assertEqual(data.get('shade', {}).get('bands'), [[1, .8, .8, .8], [.6, .5, .4, .6], [.2, .2, .3, .2]])
        self.assertIsNone(data.get('partial'))
        self.assertEqual(data.get('stockings', {}).get('specular'), {"tint": [1, .85, 0], "roughness": .25})

    def test_hair_shadow_follows_shared_maps_on_the_same_mesh(self):
        script = """
            import { registerHooks } from 'node:module';
            import { pathToFileURL } from 'node:url';
            registerHooks({resolve(name, context, nextResolve) {
                return name === 'three'
                    ? {url: pathToFileURL('./gui/vendor/three/three.module.min.js').href, shortCircuit: true}
                    : nextResolve(name, context);
            }});
            const { hairShadowSources } = await import('./gui/viewport-materials.js');
            const make = (parent, blend_mode, extras = {}, mesh_game_rel = 'head') => ({
                mesh_game_rel, surface: {parent, blend_mode},
                textures: {BaseColor:'Colour', OpacityMask:'Mask', ...extras},
            });
            const solid = make('M_Common_Hair', 'BLEND_Masked', {'ShadowColor (UV1)':'Shadow1'});
            solid.texture_urls = {ao:'/edited-shadow'};
            solid.tex_ver = {Shadow1:'edit-2'};
            const edge = make('M_Common_Translucent_Lobby','BLEND_TranslucentGreyTransmittance');
            const other = make('M_Common_Hair','BLEND_Masked', {'ShadowColor(UV1)':'Shadow2'}, 'other mesh');
            const ambiguous = make('M_Common_Hair','BLEND_Masked', {'ShadowColor(UV1)':'Shadow3'}, 'other mesh');
            const result = hairShadowSources?.({solid, edge, other, ambiguous,
                isolated: {...edge, mesh_game_rel:'other mesh'},
                separate: {...edge, textures:{...edge.textures, BaseColor:'Painted wisps'}},
                cape: make('M_Common_Body','BLEND_Masked'),
            });
            console.log(JSON.stringify(Object.fromEntries(result || [])));
        """
        proc = subprocess.run(["node", "--input-type=module", "-e", script], cwd=ROOT,
                              capture_output=True, text=True, check=True)
        sources = json.loads(proc.stdout)
        expected = {"path": "Shadow1", "url": "/edited-shadow", "version": "edit-2"}
        self.assertEqual(sources.get("solid"), expected)
        self.assertEqual(sources.get("edge"), expected)
        self.assertEqual(sources.get("other", {}).get("path"), "Shadow2")
        self.assertEqual(sources.get("ambiguous", {}).get("path"), "Shadow3")
        self.assertTrue({"isolated", "separate", "cape"}.isdisjoint(sources))

    def test_texture_roles_detects_normal_and_orm_by_name_and_suffix(self):
        script = """
            import { registerHooks } from 'node:module';
            import { pathToFileURL } from 'node:url';
            registerHooks({
              resolve(specifier, context, nextResolve) {
                if (specifier === 'three') {
                  return { url: pathToFileURL('./gui/vendor/three/three.module.min.js').href, shortCircuit: true };
                }
                return nextResolve(specifier, context);
              },
            });
            const { textureRoles } = await import('./gui/viewport-materials.js');
            const r1 = textureRoles({
              textures: {
                BaseColor: 'Characters/1060/1060501/Textures/T_Body_D',
                NormalMap: 'Characters/1060/1060501/Textures/T_Body_N',
                ORM: 'Characters/1060/1060501/Textures/T_Body_M',
              },
            });
            const r2 = textureRoles({
              textures: {
                Slot0: 'Characters/1029/1029001/Textures/T_Sword_Normal',
                Slot1: 'Characters/1029/1029001/Textures/T_Sword_ORM',
              },
            });
            const hair = textureRoles({textures:{OpacityMask:'Characters/1064/1064300/Textures/T_1064300_Hair_M'}});
            console.log(JSON.stringify({ r1, r2, hair }));
        """
        proc = subprocess.run(
            ["node", "--input-type=module", "-e", script],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=True,
        )
        data = json.loads(proc.stdout.strip())
        self.assertEqual(data["r1"]["basecolor"], "Characters/1060/1060501/Textures/T_Body_D")
        self.assertEqual(data["r1"]["normal"], "Characters/1060/1060501/Textures/T_Body_N")
        self.assertEqual(data["r1"]["orm"], "Characters/1060/1060501/Textures/T_Body_M")
        self.assertEqual(data["r2"]["normal"], "Characters/1029/1029001/Textures/T_Sword_Normal")
        self.assertEqual(data["r2"]["orm"], "Characters/1029/1029001/Textures/T_Sword_ORM")
        self.assertEqual(data["hair"], {"opacity": "Characters/1064/1064300/Textures/T_1064300_Hair_M"})

    def test_scaled_texture_png_downscales_large_maps_and_skips_small_ones(self):
        from atelier.web import routes
        with tempfile.TemporaryDirectory() as tmp:
            big = Path(tmp) / "big.png"
            small = Path(tmp) / "small.png"
            Image.new("RGBA", (2048, 1024), (128, 128, 255, 255)).save(big)
            Image.new("RGBA", (512, 512), (128, 128, 255, 255)).save(small)

            scaled_big = routes._scaled_texture_png(str(big), 1024)
            self.assertNotEqual(scaled_big, str(big))
            with Image.open(scaled_big) as im:
                self.assertEqual(im.size, (1024, 512))

            self.assertEqual(routes._scaled_texture_png(str(small), 1024), str(small))


if __name__ == "__main__":
    unittest.main()
