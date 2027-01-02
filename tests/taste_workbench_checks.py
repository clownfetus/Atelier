# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Signal Rail, Specimen Shelf and Proof Bench on real Chromium with synthetic assets."""
from io import BytesIO
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image
from playwright.sync_api import expect

from assembly_browser_checks import HOOK, MESH
from viewer_navigation import open_model_tool


ROOT = Path(__file__).resolve().parents[1]


def run_taste_workbench_checks(context, url, report, checks):
    tab = context.new_page()
    tab.set_viewport_size({'width': 1280, 'height': 880})
    errors, edits = [], []
    tab.on('pageerror', lambda error: errors.append(str(error)))
    trim = 'Characters/1029/1029001/Materials/MI_Trim'
    texture = 'Characters/1029/1029001/Textures/T_Body'
    exact = '../../../MarvelGame/Marvel/Content/' + trim + '.uasset'
    saved = [{'game_rel': trim, 'file_type': 'material', 'name': 'MI_Trim', 'token': 'trim', 'selected': True}]
    fixtures = [
        {'type': 'asset', 'name': 'Shoulder trim', 'rel_path': trim, 'game_rel': trim,
         'asset_path': exact, 'file_type': 'material', 'imported': True, 'swatches': ['#EB9A72', '#884735']},
        {'type': 'asset', 'name': 'Torso diffuse', 'rel_path': texture, 'game_rel': texture, 'file_type': 'texture'},
    ]
    tab.route('**/static/viewport.js', lambda route: route.fulfill(
        body=(ROOT / 'gui/viewport.js').read_text(encoding='utf-8') + HOOK + """
        window.__taste = {
          materialDraft(value) {
            const part = selectedMaterial;
            onColorInput(part, 'Tint', value);
          },
          select(name) {
            const key = Object.keys(matData).find(key => matData[key].slot_name === name);
            pickMaterial(key,false);
          }
        };""", content_type='text/javascript'))

    def materials(route):
        result = {}
        for mesh in route.request.post_data_json.get('meshes', []):
            for slot in mesh['slots']:
                name = slot['name']
                result[slot['key']] = {
                    'game_rel': 'Characters/1029/1029001/Materials/' + name, 'mesh_game_rel': mesh['game_rel'],
                    'slot_name': name, 'slot_index': slot['material_index'],
                    'mapping_via': 'name' if name == 'MI_Unknown' else 'imports',
                    'colors': [{'name': 'Tint', 'rgba': [.1, .3, .65, 1]}], 'scalars': [],
                    'textures': {'BaseColor': texture}, 'texture_roles': {'basecolor': texture},
                    'texture_sources': [{'slot': 'BaseColor', 'game_rel': texture, 'role': 'basecolor',
                                         'preview_role': 'basecolor', 'url': '/api/texture_png?game_rel=' + texture}],
                    'tex_ver': {texture: '0'},
                }
        route.fulfill(json={'ok': True, 'materials': result})

    output = BytesIO()
    Image.new('RGB', (128, 128), (70, 123, 171)).save(output, 'PNG')
    png = output.getvalue()
    tab.route('**/api/thumb?*', lambda route: route.fulfill(body=png, content_type='image/png'))
    tab.route('**/api/texture_png?*', lambda route: route.fulfill(body=png, content_type='image/png'))
    tab.route('**/api/skin_meshes?*', lambda route: route.fulfill(json=[{'game_rel': MESH, 'name': 'Fixture', 'kind': 'body'}]))
    tab.route('**/api/skin_materials', materials)
    tab.route('**/api/idle_animations?*', lambda route: route.fulfill(json={'ok': True, 'animations': []}))
    tab.route('**/api/material_original?*', lambda route: route.fulfill(json={
        'ok': True, 'colors': [{'name': 'Tint', 'rgba': [.05, .1, .15, 1]}], 'scalars': [], 'textures': {}}))
    tab.route('**/api/imported*', lambda route: route.fulfill(json=saved))
    tab.route('**/api/texture_recolour/preview', lambda route: route.fulfill(
        body=png, content_type='image/png', headers={'X-Atelier-Recolour': 'a'*64}))
    def save_texture(route):
        recipe = dict(route.request.post_data_json)
        review, path, replacing = recipe.pop('review'), recipe.pop('game_rel'), recipe.pop('replace')
        assert review == 'a'*64 and path == texture and replacing is False
        if edits.count('/api/texture_recolour') == 1:
            route.fulfill(json={'ok':False, 'error':'Fixture write failed'})
        else:
            saved.append({'game_rel':texture, 'file_type':'texture', 'name':'T_Body', 'token':'body', 'selected':True})
            route.fulfill(json={'ok':True, 'ver':'1', 'token':'body', 'recipe':recipe})
    tab.route('**/api/texture_recolour', save_texture)
    tab.route('**/api/texture_recolour?*', lambda route: route.fulfill(json={'ok': True, 'edited': False, 'recipe': None}))
    tab.route('**/api/assembly_references', lambda route: route.fulfill(json={'ok': True, 'effects': [], 'warnings': []}))
    tab.route('**/api/assembly_thumbnail?*', lambda route: route.fulfill(body=png, content_type='image/png'))
    tab.on('request', lambda request: edits.append(urlsplit(request.url).path)
           if request.method == 'POST' and urlsplit(request.url).path in
           ('/api/material_save', '/api/texture_recolour', '/api/import_texture') else None)

    try:
        tab.emulate_media(reduced_motion='reduce', color_scheme='dark')
        tab.goto(url)
        tab.wait_for_selector('#grid-area .card')
        tab.evaluate("(items)=>{nav={path:'Fixture folder'};allItems=items;buildGrid(items.map(_makeCard));}", fixtures)
        card = tab.locator('#grid-area .card[data-library-kind=material]')
        card.focus()
        shelf = tab.locator('#library-specimen')
        expect(shelf.locator('code')).to_have_text(exact)
        assert card.locator('.card-thumb .card-type-badge').count() == 0
        expect(tab.locator('#search-input')).to_be_visible()
        expect(tab.locator('#library-type')).to_be_visible()
        tab.screenshot(path=str(report / 'specimen-shelf.png'))
        card.press('ArrowRight')
        expect(shelf.locator('code')).to_have_text(texture)
        tab.locator('#library-type').select_option('material')
        expect(shelf.locator('code')).to_have_text(exact)
        checks.append('Specimen Shelf follows keyboard selection, shows the exact package path and does not keep a filtered-out selection without importing')
        tab.locator('#library-type').select_option('all')
        tab.evaluate('loadSidebar()')

        tab.evaluate("mesh => AtelierViewport.openMesh(mesh, 'Assembly · synthetic fixture')", MESH)
        expect(tab.locator('#viewport-canvas')).to_have_attribute('aria-busy', 'false', timeout=15000)
        tab.evaluate("__taste.select('MI_Trim')")
        rail = tab.locator('#viewport-signal')
        expect(rail.locator('[data-asset-type=texture]')).to_be_hidden()
        expect(rail.locator('[data-asset-type=mesh]')).to_be_hidden()
        expect(rail.locator('[data-asset-type=material] span')).to_have_text('Applied to project')
        tab.evaluate("__taste.materialDraft('#ce713a')")
        expect(rail.locator('[data-asset-type=material] span')).to_have_text('Preview only')
        tab.wait_for_function('!__assembly.state().raf')
        tab.screenshot(path=str(report / 'signal-rail.png'))
        tab.set_viewport_size({'width': 1024, 'height': 768})
        expect(rail).to_be_in_viewport()
        assert rail.evaluate('el => el.scrollWidth === el.clientWidth')
        tab.evaluate("document.getElementById('settings-theme').value='light';document.getElementById('settings-theme').dispatchEvent(new Event('change'))")
        expect(rail.locator('[data-asset-type=material] span')).to_have_text('Preview only')
        tab.screenshot(path=str(report / 'signal-rail-light.png'))
        checks.append('Signal Rail distinguishes a saved project asset from the active material draft at 1280px and 1024px, also in light/reduced-motion')

        open_model_tool(tab, 'settings')
        tab.locator('#viewport-wipe').click()
        proof = tab.locator('#viewport-proof')
        pin = proof.get_by_role('button', name='Pin saved values')
        expect(pin).to_be_enabled()
        expect(proof.locator('#viewport-proof-scope')).to_be_hidden()
        pin.focus()
        pin.press('Enter')
        expect(proof).to_contain_text('Pinned saved')
        expect(proof).to_contain_text('RGBA 0.1, 0.3, 0.65, 1')
        expect(proof).to_contain_text('Current preview')
        expect(proof.get_by_role('button', name='Clear reference')).to_be_focused()
        expect(tab.locator('#viewport-comparison span').first).to_have_text('Original')
        tab.screenshot(path=str(report / 'proof-bench.png'))
        tab.evaluate("__taste.select('MI_Body')")
        expect(pin).to_be_hidden()
        expect(proof.locator('#viewport-proof-scope')).to_be_hidden()
        expect(proof.get_by_role('list', name='Changed values, original to edited')).to_be_visible()
        expect(rail).to_be_hidden()
        checks.append('Proof Bench pins saved values by keyboard without altering the viewport wipe; another part restores the original reference')
        assert not edits, edits
        open_model_tool(tab, 'settings')
        tab.locator('#viewport-edited').click()
        expect(proof).to_be_hidden()
        expect(rail).to_be_hidden()
        checks.append('Idle selection hides Signal Rail; pin controls appear only for verified saved values')
        tab.evaluate("""() => {
          window.__glints = [];
          const row = document.querySelector('#viewport-signal [data-asset-type="texture"]');
          new MutationObserver(records => {
            if (row.classList.contains('is-signal-glint') && records.some(r=>!(r.oldValue||'').includes('is-signal-glint')))
              __glints.push(row.dataset.editState);
          }).observe(row,{attributes:true,attributeOldValue:true,attributeFilter:['class']});
        }""")
        tab.emulate_media(reduced_motion='no-preference')
        tab.locator('#settings-motion').select_option('full', force=True)
        open_model_tool(tab, 'material')
        tab.get_by_role('tab', name='Whole texture').click()
        target = tab.get_by_label('Target hex colour', exact=True)
        target.fill('#BB4466')
        target.press('Tab')
        apply = tab.get_by_role('button', name='Apply recolour', exact=True)
        texture_state = rail.locator('[data-asset-type=texture] span')
        expect(texture_state).to_have_text('Preview only')
        apply.click()
        tab.get_by_role('button', name='Apply everywhere').click()
        expect(texture_state).to_have_text('Not saved')
        assert tab.evaluate('__glints') == ['preview']
        apply.click()
        tab.get_by_role('button', name='Apply everywhere').click()
        expect(texture_state).to_have_text('Applied to project')
        tab.wait_for_function("__glints.includes('saved')")
        assert edits == ['/api/texture_recolour', '/api/texture_recolour'], edits
        checks.append('Signal Rail keeps a failed texture preview distinct from a successful retry and confirmed save')
        tab.evaluate("__taste.select('MI_Trim'); __taste.select('MI_Body')")
        expect(texture_state).to_have_text('Applied to project')
        for mode, reduced, colour in [('calm', False, '#773333'), ('off', False, '#665555'), ('full', True, '#66CC33')]:
            tab.emulate_media(reduced_motion='reduce' if reduced else 'no-preference')
            tab.locator('#settings-motion').select_option(mode, force=True)
            tab.get_by_role('tab', name='Whole texture').click()
            target.fill(colour)
            target.press('Tab')
            expect(texture_state).to_have_text('Preview only')
            before = len(edits)
            apply.click()
            confirm = tab.get_by_role('button', name='Apply everywhere')
            expect(confirm).to_be_visible()
            assert len(edits) == before
            confirm.click()
            expect(texture_state).to_have_text('Applied to project')
            assert edits[before:] == ['/api/texture_recolour']
        assert tab.evaluate('__glints') == ['preview', 'saved']
        checks.append('Only a confirmed new save earns the Full glint. Reselection, Calm, Off and reduced motion stay still')
        assert not errors, errors
    finally:
        tab.close()
