# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Exercise editor panels and asset menus through their visible controls."""
from io import BytesIO
import re
import unittest

from PIL import Image
from playwright.sync_api import expect

from recovery_browser import BrowserRecovery


class EditorRails(BrowserRecovery):
    def setUp(self):
        super().setUp()
        self.page.set_viewport_size({'width': 1320, 'height': 840})
        self.page.emulate_media(reduced_motion='reduce')
        self.open_library()

    def check_tools(self, root, labels, stage, active):
        rail = root.locator('.viewer-rail')
        expect(rail.locator(':scope > button')).to_have_text(labels)
        expect(rail.locator('[aria-expanded=true]')).to_have_text([active])
        canvas = root.locator(stage)
        expect(canvas).to_be_visible()
        box = canvas.bounding_box()
        column = root.locator('.editor-controls').bounding_box()
        self.assertLessEqual(box['x'] + box['width'], column['x'] + 1)
        self.assertAlmostEqual(column['x'] + column['width'], rail.bounding_box()['x'], delta=1)
        self.assertGreater(box['width'], column['width'])
        return rail

    def material(self, scalar=None):
        pixels = BytesIO()
        Image.new('RGB', (32, 32), '#5775bf').save(pixels, 'PNG')
        def reply(route):
            route.fulfill(body=pixels.getvalue(), content_type='image/png')
        page = self.page
        for url in ('**/api/dye_preview', '**/api/dye_overlay?*', '**/api/texture_png?*'):
            page.route(url, reply)
        page.route('**/api/material_params?*', lambda r: r.fulfill(json={
            'ok': True,
            'colors': [{'name': k, 'rgba': [.2, .3, .4, 1]} for k in
                       ['Region 1 - ColorA', 'Region 1 - ColorB', 'Region 2 - ColorA', 'Tint']],
            'scalars': [{'name': 'Roughness', 'value': .25}],
            'textures': {'BaseColor': 'Textures/Body', 'DyeingTexture': 'Textures/Mask'},
        }))
        page.route('**/api/dye_info?*', lambda r: r.fulfill(json={
            'dyeable': True, 'used': {'1': True, '2': True}, 'coverage': {'1': 64, '2': 36},
        }))
        page.evaluate("""shaderScalar => openMaterialEditor({
            name:'Body', game_rel:'Materials/MI_Body', shaderScalar})""", scalar)
        return page.locator('#material-overlay')

    def test_material_regions_and_filters_reveal_the_actual_fields(self):
        root = self.material()
        rail = self.check_tools(root, ['Regions', 'Colours', 'Textures', 'Values', 'Find', 'File'],
                                '#dye-prev', 'Regions')
        expect(root.locator('#mathx0')).to_be_visible()
        expect(root.locator('#mathx2')).to_be_hidden()
        root.get_by_label('Dye region', exact=True).select_option('2')
        expect(root.locator('#mathx2')).to_be_visible()
        root.locator('#mathx2').fill('#abcde0')
        root.locator('#mat-dye-view-regions').click()
        expect(root.locator('#dye-prev')).to_have_attribute('alt', 'Colour region map')
        rail.get_by_role('button', name='Textures', exact=True).click()
        expect(root.locator('.mat-texture').first).to_be_visible()
        expect(root.locator('#mathx2')).to_be_hidden()
        rail.get_by_role('button', name='Find', exact=True).click()
        root.locator('#mat-param-search').fill('roughness')
        expect(root.locator('#msn0')).to_be_visible()
        rail.get_by_role('button', name='Regions', exact=True).click()
        expect(root.locator('#mathx2')).to_have_value(re.compile('#abcde0', re.I))
        self.page.keyboard.press('Escape')
        expect(root.locator('.editor-controls')).to_be_hidden()
        expect(root.locator('#dye-prev')).to_be_visible()
        expect(rail.get_by_role('button', name='Regions', exact=True)).to_be_focused()
        self.page.keyboard.press('End')
        expect(rail.get_by_role('button', name='File', exact=True)).to_be_focused()
        self.page.keyboard.press('Enter')
        expect(root.locator('#mat-revert')).to_be_enabled()
        expect(root.locator('#mat-dirty')).to_contain_text('Unsaved')

    def test_oracle_handoff_opens_values_and_preserves_keyboard_history(self):
        root = self.material('Roughness')
        value = root.locator('#msn0')
        expect(value).to_be_focused()
        expect(root.locator('.viewer-rail [aria-expanded=true]')).to_have_text('Values')
        value.fill('0.85')
        value.press('Control+z')
        expect(value).to_have_value('0.25')
        expect(value).to_be_focused()
        value.press('Control+Shift+z')
        expect(value).to_have_value('0.85')
        expect(value).to_be_focused()

    def test_graph_picks_exact_key_and_only_that_channel_is_edited(self):
        page = self.page
        page.route('**/api/curve_params?*', lambda r: r.fulfill(json={
            'ok': True, 'channels': {
                'R': [{'time': 0, 'value': 1, 'interp': 'RCIM_Constant'},
                      {'time': .7, 'value': .85}, {'time': 1, 'value': .48}],
                'G': [{'time': 0, 'value': .88}, {'time': .28, 'value': .64},
                      {'time': .7, 'value': .29}, {'time': 1, 'value': .1}],
                'B': [{'time': 0, 'value': .72}, {'time': .28, 'value': .4},
                      {'time': .7, 'value': .26}, {'time': 1, 'value': .21}],
            },
        }))
        page.evaluate("openCurveEditor({name:'Ember fade', game_rel:'Effects/Curve_Ember'})")
        root = page.locator('#curve-overlay')
        rail = self.check_tools(root, ['Keys', 'Channels', 'View', 'File'], '#curve-stage', 'Keys')
        point = root.locator('.curve-point[data-ch="G"][data-index="1"]')
        point.click()
        selected = root.locator('.curve-key:visible')
        expect(selected).to_have_count(1)
        expect(selected).to_have_attribute('data-ch', 'G')
        expect(selected).to_have_attribute('data-index', '1')
        expect(selected.locator('[data-curve-field=time]')).to_have_value('0.28')
        value = selected.locator('[data-curve-field=value]')
        y = point.bounding_box()['y']
        value.fill('.5')
        self.assertGreater(point.bounding_box()['y'], y)
        expect(root.locator('#curve-draft')).to_contain_text('Unsaved')
        self.assertEqual(self.page.evaluate('_curveChangedChannels(curveEditor)'), ['G'])
        value.press('Control+z')
        expect(value).to_be_focused()
        expect(value).to_have_value('0.64')
        selected.locator('select').select_option('RCIM_Cubic')
        selected.get_by_text('Tangents', exact=True).click()
        selected.locator('[data-curve-field="leave tangent"]').fill('2.5')
        rail.get_by_role('button', name='Channels').click()
        root.get_by_role('button', name='Blue 4 keys', exact=True).click()
        expect(selected).to_have_attribute('data-ch', 'B')
        root.locator('.curve-stop-handle[data-time="0.28"]').press('Enter')
        expect(selected.locator('[data-curve-field=time]')).to_have_value('0.28')
        rail.get_by_role('button', name='Keys').click()
        expect(root.locator('.editor-controls')).to_be_hidden()
        point.press('Enter')
        expect(selected.locator('select')).to_have_value('RCIM_Cubic')
        self.assertEqual(self.page.evaluate('curveEditor.channels.G[1].leaveTangent'), 2.5)
        self.assertEqual(self.page.evaluate('_curveChangedChannels(curveEditor)'), ['G'])

    def test_empty_curve_channel_and_last_key_can_be_reached_by_keyboard(self):
        page = self.page
        page.route('**/api/curve_params?*', lambda r: r.fulfill(json={
            'ok': True, 'channels': {
                'R': [{'time': 0, 'value': 1, 'interp': 'RCIM_Constant'},
                      {'time': .7, 'value': .85}, {'time': 1, 'value': .48}],
                'G': [{'time': 0, 'value': .88}, {'time': .28, 'value': .64},
                      {'time': .7, 'value': .29}, {'time': 1, 'value': .1}],
                'B': [{'time': 0, 'value': .72}, {'time': .28, 'value': .4},
                      {'time': .7, 'value': .26}, {'time': 1, 'value': .21}],
            },
        }))
        page.evaluate("openCurveEditor({name:'Ember fade', game_rel:'Effects/Curve_Ember'})")
        root = page.locator('#curve-overlay')
        root.locator('.viewer-rail [data-tool="channels"]').press('Enter')
        root.get_by_role('button', name='Alpha 0 keys', exact=True).press('Enter')
        root.locator('#curve-add-A').press('Enter')
        expect(root.locator('.curve-key:visible')).to_have_attribute('data-ch', 'A')
        root.get_by_role('button', name='Remove key 1 from Alpha').press('Enter')
        expect(root.locator('#curve-add-A')).to_be_focused()
        self.assertFalse(page.evaluate('_curveDirty()'))

    def test_effect_changes_one_stop_and_keeps_preview_time_out_of_the_edit(self):
        page = self.page
        colours = [[1.8, .7, .2, 1], [2.2, 1.1, .4, .9], [2.4, .92, .12, .8],
                   [1.7, .43, .1, .53], [.8, .13, .03, .24], [.22, .02, .02, 0]]
        group = {'kind': 'color', 'channels': 4, 'export_indices': [1], 'is_hdr': True,
                 'label': 'Sparks', 'stops': colours, 'sample_count': 128,
                 'bindings': [{'source': 'binding', 'names': ['Particles.Color']}],
                 'original_stops': colours,
                 'original_samples': [[2.4 * i / 127, 0, 0, 1 - i / 127] for i in range(128)]}
        values = [[0.1], [.4], [.8], [.3], [.2], [0]]
        opacity = {'kind': 'scalar', 'channels': 1, 'export_indices': [2], 'label': 'Fade',
                   'bindings': [{'source': 'binding', 'names': ['Particles.Opacity']}],
                   'sample_count': 64, 'stops': values, 'original_stops': values}
        page.route('**/api/vfx_params?*', lambda r: r.fulfill(json={'ok': True, 'groups': [group, opacity]}))
        page.evaluate("openVfxEditor({name:'Ember burst', game_rel:'Effects/NS_Embers'})")
        root = page.locator('#vfx-overlay')
        rail = self.check_tools(root, ['Colour', 'Intensity', 'Tracks', 'Timing', 'View', 'File'],
                                '#mb-stage-panel', 'Colour')
        expect(root.locator('#mb-tracks')).to_be_hidden()
        expect(root.locator('#mb-stage-panel')).to_contain_text('Simulated')
        root.locator('#mb-point').fill('2')
        root.locator('#mb-point').press('Tab')
        root.locator('#mb-colour').fill('#ff8000')
        self.assertEqual(page.evaluate('vfxEditor.groups[0].stops[1][2]'), 0)
        self.assertEqual(page.evaluate('vfxEditor.groups[0].stops[0]'), colours[0])
        root.locator('#mb-alpha').fill('.55')
        root.locator('#mb-alpha').press('Tab')
        rail.get_by_text('Intensity').click()
        root.locator('#mb-brightness').fill('3')
        root.locator('#mb-brightness').press('Tab')
        self.assertEqual(page.evaluate('vfxEditor.groups[0].stops[1][3]'), .55)
        power = root.locator('#mb-power')
        before = page.evaluate('vfxEditor.groups[0].stops')
        power.press('Home')
        self.assertEqual(page.evaluate('vfxEditor.groups[0].stops[1]'), [0, 0, 0, .55])
        power.fill('3')
        self.assertEqual(page.evaluate('vfxEditor.groups[0].stops'), before)
        draft = page.evaluate('_vfxSnapshot(vfxEditor)')
        rail.get_by_text('Timing').click()
        root.locator('#mb-duration').fill('3')
        root.locator('#mb-duration').press('Tab')
        root.locator('#mb-scrub').fill('0.45')
        root.locator('#mb-scrub').press('c')
        expect(root.locator('#mb-view-source')).to_have_text('Original / Edited')
        root.locator('#mb-scrub').press('c')
        expect(root.locator('#mb-view-source')).to_have_text('Edited')
        rail.get_by_text('View').click()
        root.locator('[data-mb-compare="original"]').click()
        rail.get_by_text('Colour').click()
        expect(root.locator('#mb-colour')).to_be_disabled()
        expect(root.locator('#mb-colour-stops button')).to_have_count(len(colours))
        expect(root.locator('#mb-colour')).to_have_value('#330000')
        self.assertAlmostEqual(float(root.locator('#mb-alpha').input_value()), .8)
        rail.get_by_text('Tracks').click()
        expect(root.locator('#mb-tracks')).to_be_visible()
        expect(root.locator('#mb-value')).to_be_disabled()
        self.assertEqual(page.evaluate('_vfxSnapshot(vfxEditor)'), draft)
        rail.get_by_text('View').click()
        root.locator('[data-mb-compare="edited"]').click()
        rail.get_by_text('Colour').click()
        expect(root.locator('#mb-colour')).to_have_value('#ff8000')
        expect(root.locator('#mb-point')).to_have_value('2')
        self.assertEqual(page.evaluate('_vfxSnapshot(vfxEditor)'), draft)

    def test_shared_effect_parameters_keep_context_on_undo(self):
        page = self.page
        page.route('**/api/vfx_params?*', lambda route: route.fulfill(json={
            'ok': True, 'kind': 'mpc',
            'scalars': [{'name': 'Glow', 'value': 2}, {'name': 'Pulse speed', 'value': .15}],
            'vectors': [{'name': 'Energy core', 'rgba': [1, .76, .44, 1]},
                        {'name': 'Spark trail', 'rgba': [.8, .28, .06, .7]},
                        {'name': 'Shadow', 'rgba': [.34, .1, .22, .5]}],
        }))
        page.evaluate("openVfxEditor({name:'Ember colours',game_rel:'Effects/MPC_Embers'})")
        root = page.locator('#vfx-overlay')
        rail = self.check_tools(root, ['Colours', 'Values', 'File'], '#mpc-stage', 'Colours')
        expect(root.locator('#mpc-stage')).to_contain_text('every material')
        root.locator('#mpc-vector-1').click()
        expect(root.locator('#mpchx1')).to_be_focused()
        root.locator('#mpchx1').fill('#ffaa22')
        root.locator('#mpchx1').press('Tab')
        expect(root.locator('#mpc-vector-1')).to_contain_text(re.compile('#ffaa22', re.I))
        root.locator('#mpc-scalar-0').click()
        expect(rail.locator('[aria-expanded=true]')).to_have_text('Values')
        expect(root.locator('#mpcsn0')).to_be_focused()
        root.locator('#mpcsn0').fill('3')
        root.locator('#mpcsn0').press('Control+z')
        expect(root.locator('#mpcsn0')).to_be_focused()
        expect(root.locator('#mpcsn0')).to_have_value('2')
        expect(root.locator('#mpc-vector-1')).to_contain_text(re.compile('#ffaa22', re.I))
        rail.get_by_text('File').click()
        expect(root.locator('.editor-controls')).to_contain_text('Effects/MPC_Embers')
        expect(root.locator('#mpcsn0')).to_be_hidden()

    def test_replacement_rechecks_changes_and_never_confirms_an_outdated_fit(self):
        page = self.page
        body = {'name':'Golden Panther', 'game_rel':'Characters/1066/1066002/Meshes/SK_Body','kind':'body'}
        claw = dict(body, name='Claws', game_rel='Characters/1066/1066002/Weapon/SK_Claw', kind='weapon')
        page.route('**/api/skin_meshes?*', lambda route:route.fulfill(json=[body,claw]))
        writes, accepted, discarded = [], [], []
        def preview(route):
            writes.append(route.request.post_data_buffer)
            if len(writes) == 2:
                return route.fulfill(json={'ok':False, 'error':'Could not update this fit.'})
            route.fulfill(json={'ok':True, 'state':'fit-preview', 'fit_token':'fit-'+str(len(writes)),
                'validation':{'lods':3, 'retained_weight_vertices':3420, 'transferred_weight_vertices':1148,
                    'preserved_parts':['Boots'], 'materials':['Armour','Boots'],
                    'imported_slots':[{'source':'New armour', 'targets':['Armour'], 'matched':True}]}})
        def discard(route):
            discarded.append(route.request.post_data_json)
            route.fulfill(json={'ok':True})
        page.route('**/api/mesh_replace', preview)
        page.route('**/api/mesh_fit_accept', lambda route:accepted.append(route.request.post_data_json))
        page.route('**/api/mesh_fit_discard', discard)
        page.route('**/static/mesh-fit-preview.js', lambda route:route.fulfill(content_type='application/javascript',
                   body="""export async function showMeshFit({scrub, motion}) {
                     scrub.disabled=false; motion.textContent="Walk cycle";
                     return {motionAvailable:true};
                   }"""))
        page.evaluate('item=>AtelierMeshEdit.open(item)',body)
        root = page.locator('#mesh-edit-overlay')
        rail = root.locator('.viewer-rail')
        expect(rail.locator('button')).to_have_text(['Fit','Materials','Rig','Hair','File'])
        root.get_by_text('Claws', exact=True).click()
        expect(rail.get_by_text('Hair', exact=True)).to_have_count(0)
        root.get_by_text('Golden Panther', exact=True).click()
        rail.get_by_text('Fit', exact=True).click()
        scale = root.locator('#mesh-import-scale')
        scale.fill('1.1')
        root.locator('input[type=file]').set_input_files({'name':'armour.fbx','mimeType':'application/octet-stream','buffer':b'fixture'})
        confirm = root.get_by_role('checkbox', name='I checked the replacement in motion.')
        expect(confirm).to_be_enabled()
        self.check_tools(root, ['Fit','Materials','Rig','Pose','Checks','File'], '.mesh-fit-canvas', 'Fit')
        confirm.check()
        save = root.get_by_role('button', name='Use replacement')
        expect(save).to_be_enabled()
        scale.fill('1.2')
        expect(save).to_be_disabled()
        expect(confirm).not_to_be_checked()
        rail.get_by_text('Materials', exact=True).click()
        root.get_by_role('combobox', name='New armour').select_option('Boots')
        rail.get_by_text('Fit', exact=True).click()
        update = root.get_by_role('button', name='Update preview', exact=True)
        update.click()
        expect(root.locator('#mesh-edit-status')).to_contain_text('Could not update this fit')
        expect(save).to_be_disabled()
        self.assertFalse(discarded)
        update.click()
        expect(confirm).to_be_enabled()
        expect(confirm).not_to_be_checked()
        for payload in writes[1:]:
            self.assertIn(b'"material_slot_map":{"New armour":"Boots"}', payload)
            self.assertIn(b'"scale":1.2', payload)
        self.assertEqual(len(writes),3)
        expect(save).to_be_disabled()
        rail.get_by_text('Pose',exact=True).click()
        expect(root.get_by_label('Scrub both previews')).to_be_visible()
        rail.get_by_text('Checks',exact=True).click()
        expect(root.locator('.editor-controls')).to_contain_text('3420')
        page.set_viewport_size({'width': 429, 'height': 225})
        expect(save).to_be_in_viewport(ratio=1, timeout=1400)
        expect(confirm).to_be_in_viewport(ratio=1)
        root.get_by_role('button',name='Discard fit').click()
        expect(root.locator('.mesh-edit-targets')).to_be_visible()
        expect(scale).to_be_hidden()
        self.assertFalse(accepted)

    def test_audio_tools_preserve_selection_position_and_drafts(self):
        page = self.page
        import math
        import wave
        silent = BytesIO()
        with wave.open(silent, 'wb') as output:
            output.setparams((1, 2, 48000, 167040, 'NONE', 'not compressed'))
            output.writeframes(bytes(334080))
        page.route('**/api/audio/wav?*', lambda r: r.fulfill(body=silent.getvalue(), content_type='audio/wav'))
        banks = [{'bank_id':'bank'+str(i), 'bank_rel':name+'.bnk', 'stem':name, 'category':'ui',
                  'group_label':name} for i,name in enumerate(('Armour', 'Footsteps', 'Gadgets', 'Impact', 'Interface'))]
        peaks = [round(.025 + (.6 + .25*math.cos(7*i) + .12*math.sin(i/4)) *
                       sum(peak*math.exp(-((i-offset)/span)**2) for peak,offset,span in
                           ((.93,86,45),(.58,167,22),(.85,240,33),(.32,300,33),(.17,371,19))),3)
                 for i in range(440)]
        clip = {**banks[3], 'ok':True, 'game_rel':'Audio/Banks/bank3/42', 'label':'Armour impact',
                'media_id':'42', 'kind':'bank', 'bank_stem':'Impact', 'edited':True,
                'wem':{'codec':'PCM','sample_rate':48000,'duration':3.48,'channels':1},
                'original_wave':{'peaks':peaks,'duration':3.48,'lufs':-17.2},
                'edited_wave':{'peaks':peaks,'duration':3.48,'lufs':-17.6}}
        page.route('**/api/audio/catalog',lambda r:r.fulfill(json={'ok':True,'banks':banks,'streams':[],
                    'tools':{'vgmstream':True,'wav2wem':True},'edited_count':1}))
        page.route('**/api/audio/bank?*', lambda r:r.fulfill(json={'ok':True,'clips':[clip] if 'bank_rel=bank3' in r.request.url else []}))
        page.route('**/api/audio/clip?*', lambda r:r.fulfill(json=clip))
        page.route('**/api/audio/labels/sheet', lambda r:r.fulfill(json={'ok':True,'labels':0,'cached':True}))
        page.evaluate("AtelierAudioStudio.openClip('Audio/Banks/bank3/42')")
        root = page.locator('#audio-studio-dialog')
        rail = self.check_tools(root, ['Browse','Listen','Mix','Replace','Notes','File'], '#as-stage', 'Listen')
        wrap = root.locator('#as-wave-wrap')
        wrap.press('ArrowRight')
        elapsed = root.locator('#as-time').text_content()
        canvas = root.locator('#as-wave-canvas').element_handle()
        rail.get_by_text('Mix').click()
        expect(root.locator('#as-ver-orig')).to_be_hidden()
        expect(root.locator('#as-gain')).to_be_visible()
        expect(root.locator('.as-dropzone')).to_be_hidden()
        rail.get_by_text('Notes').click()
        root.locator('#as-edit-sub-btn').click()
        root.locator('#as-label-input').fill('New impact')
        rail.get_by_text('Replace').click()
        expect(root.locator('.as-dropzone')).to_be_visible()
        rail.get_by_text('File').click()
        expect(root.get_by_label('Extract original WAV')).to_be_visible()
        rail.get_by_text('Browse').click()
        expect(root.locator('#as-search-input')).to_be_visible()
        rail.get_by_text('Notes').click()
        expect(root.locator('#as-label-input')).to_have_value('New impact')
        self.assertTrue(canvas.evaluate('c=>c.isConnected'))
        expect(root.locator('#as-time')).to_have_text(elapsed)
        wrap.press('c')
        expect(root.locator('#as-ver-orig')).to_have_attribute('aria-pressed','true')
        expect(root.locator('#as-time')).to_have_text(elapsed)
        page.set_viewport_size({'width':440, 'height':320})
        rail.get_by_text('Notes').click()
        expect(wrap).to_be_visible()
        expect(root.locator('#as-play-btn')).to_be_in_viewport()
        expect(root.locator('#as-save-btn')).to_be_in_viewport()

    def test_asset_menu_groups_secondary_actions_and_restores_keyboard_focus(self):
        page = self.page
        pixels = BytesIO()
        Image.new('RGB', (24, 24), '#5775bf').save(pixels, 'PNG')
        page.route('**/api/thumb?*', lambda r: r.fulfill(body=pixels.getvalue(), content_type='image/png'))
        path = 'Characters/1015/1015502/Textures/T_Body_D'
        page.evaluate("""path => {
            allItems = [{type:'asset', file_type:'texture', name:'Body colour', imported:true,
                game_rel:path, rel_path:path, asset_path:'Marvel/Content/Marvel/'+path+'.uasset', token:'body'}];
            buildGrid(allItems.map(_makeCard));
        }""", path)
        card = page.locator('#grid-area button.card').first
        menu = page.locator('#ctx-menu')
        paths = menu.get_by_role('button', name='Copy path', exact=True)
        more = menu.get_by_role('button', name='More actions', exact=True)
        card.press('Shift+F10')
        expect(menu.get_by_role('button', name='Quick preview')).to_be_focused()
        expect(menu.get_by_role('button', name='Replace with Image')).to_be_visible()
        expect(menu.get_by_text('Delete edits')).to_be_hidden()
        paths.press('ArrowRight')
        expect(menu.get_by_role('button', name='Copy asset path')).to_be_focused()
        page.keyboard.press('ArrowDown')
        expect(menu.get_by_role('button', name='Copy object path')).to_be_focused()
        page.keyboard.press('ArrowLeft')
        expect(paths).to_be_focused()
        page.keyboard.press('End')
        expect(more).to_be_focused()
        page.keyboard.press('Enter')
        expect(menu.get_by_text('Delete edits')).to_be_visible()
        page.keyboard.press('Escape')
        expect(more).to_be_focused()
        page.keyboard.press('Escape')
        expect(card).to_be_focused()
        page.set_viewport_size({'width': 420, 'height': 240})
        card.press('Shift+F10')
        more.click()
        expect(menu).to_be_in_viewport(ratio=1)
        menu.get_by_role('button', name=re.compile('Back to actions')).click()
        expect(more).to_be_focused()
        expect(menu).to_be_in_viewport(ratio=1)
        page.keyboard.press('Escape')
        expect(card).to_be_focused()

    def test_drag_curve_uses_displayed_time_range(self):
        page = self.page
        page.route('**/api/curve_params?*', lambda r: r.fulfill(json={
            'ok': True, 'channels': {'R': [{'time': t, 'value': 1} for t in (2, 4, 6)]},
        }))
        page.evaluate("openCurveEditor({name:'Fade', game_rel:'Effects/Curve_Fade'})")
        handle = page.locator('.curve-stop-handle[data-time="4"]')
        handle.hover()
        point = handle.bounding_box()
        width = handle.evaluate('h=>h.parentElement.getBoundingClientRect().width')
        page.mouse.down()
        page.mouse.move(point['x'] + point['width'] / 2 + width / 4, point['y'] + point['height'] / 2, steps=6)
        page.mouse.up()
        times = page.evaluate('curveEditor.channels.R.map(key=>key.time)')
        self.assertEqual([times[0], times[2]], [2, 6])
        self.assertAlmostEqual(times[1], 5, delta=.015)
        self.assertEqual(page.evaluate('curveEditor.keyIndex'), 1)


if __name__ == '__main__':
    unittest.main()
