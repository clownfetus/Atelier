# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Workspace navigation and renderer lifetime with generated geometry and local PNGs."""
from io import BytesIO
import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from PIL import Image
from playwright.sync_api import expect
from viewer_navigation import open_model_tool

ROOT = Path(__file__).resolve().parents[1]
HOOK = r"""
(() => {
  const renderers=new Set();
  let disposed=0, renders=0, countedRenderer;
  loader.loadAsync=async()=>{
    if(window.__holdWorkspaceMesh) await new Promise(resolve=>window.__finishWorkspaceMesh=resolve);
    const group=new THREE.Group();
    const material=new THREE.MeshStandardMaterial();material.name='MI_Body';
    for(const [w,h,d,x,y] of [[.7,1,.35,0,1.4],[.4,.4,.4,0,2.1],[.24,.9,.26,-.2,.45],[.24,.9,.26,.2,.45],[.2,.85,.25,-.5,1.4],[.2,.85,.25,.5,1.4]]){
      const geometry=new THREE.BoxGeometry(w,h,d);geometry.addEventListener('dispose',()=>disposed++);
      const mesh=new THREE.Mesh(geometry,material);mesh.position.set(x,y,0);group.add(mesh);
    }
    for(let i=1;i<=8;i++){
      const part=material.clone();part.name='MI_Equip_'+String(i).padStart(2,'0');
      const mesh=new THREE.Mesh(new THREE.BoxGeometry(.04,.04,.04),part);mesh.position.set(0,1+i*.05,.2);group.add(mesh);
    }
    return {scene:group};
  };
  window.__workspace={
    async settled(){await materialTask;await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));},
    renderCount(){
      if(countedRenderer!==renderer){
        countedRenderer=renderer;
        const render=renderer.render.bind(renderer);
        renderer.render=(...args)=>{renders++;return render(...args);};
      }
      return renders;
    },
    setRelatedFixture(active){inspection.setRelated(active ? new Set(['MI_Body']) : null);},
    abilityMaterialVisible(enabled){
      const mesh=objects[0].root.children[0], original=mesh.material;
      const previousFlag=original.userData.previewAbilityWeapon;
      const previousToggle=showAbilityWeapons, render=renderer.render;
      let visible;
      original.userData.previewAbilityWeapon=true;
      showAbilityWeapons=enabled;
      renderer.render=function(world,...args){
        if(world===scene) visible=mesh.material.visible;
        return render.call(this,world,...args);
      };
      try { inspection.render(); return visible; }
      finally {
        if(previousFlag===undefined) delete original.userData.previewAbilityWeapon;
        else original.userData.previewAbilityWeapon=previousFlag;
        showAbilityWeapons=previousToggle;
        renderer.render=render;
      }
    },
    async settleAnimation(){
      const object=objects[0];
      animation.register({scene:object.root,animations:[new THREE.AnimationClip('Fixture idle',1,[
        new THREE.NumberKeyframeTrack('.rotation[y]',[0,.5,1],[0,.2,0])
      ])]});
      await animation.discover(meshMeta[0].game_rel);
    },
    stats(){renderers.add(renderer);return {renderers:renderers.size,textures:renderer.info.memory.textures,
      geometries:renderer.info.memory.geometries,cached:texCache.size,disposed,animating:!!raf};},
    state:()=>({skin:meshSkin,materialSet:chromaSkin,project:viewportProject}),
    recolouring:()=>recolour.previewing(),
  };
})();
"""


def _workspace_theme(page, theme):
    # Theme application writes inline role tokens as well as data-theme.
    page.locator('#settings-theme').evaluate(
        '(field, value) => { field.value = value; field.dispatchEvent(new Event("change")); }', theme)
    page.wait_for_function("""theme => {
      const root = document.documentElement, style = getComputedStyle(root);
      const brightness = key => {
        const sample = document.createElement('span');
        sample.style.color = style.getPropertyValue('--md-sys-color-' + key);
        root.append(sample);
        const [r,g,b] = getComputedStyle(sample).color.match(/[0-9.]+/g).map(Number);
        sample.remove();
        return .2126*r + .7152*g + .0722*b;
      };
      const surface = brightness('surface'), ink = brightness('on-surface');
      return root.dataset.theme === theme && (theme === 'dark' ? ink - surface : surface - ink) > 90;
    }""", arg=theme)


def run_workspace_checks(context, url, report, checks):
    from export_review_checks import synthetic_dependencies
    page = context.new_page()
    errors, texture_reads = [], []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.route('**/static/viewport.js', lambda route: route.fulfill(
        body=(ROOT / 'gui/viewport.js').read_text(encoding='utf-8') + HOOK, content_type='text/javascript'))
    png = BytesIO(); Image.new('RGB', (16, 16), (110, 136, 190)).save(png, 'PNG')
    skins = [dict(name='Original costume' if i == 0 else f'Costume {i+1}', path=f'Characters/1029/{1029001+i}') for i in range(20)]
    heroes = [dict(name='Magik', path='Characters/1029', skins=skins)]
    page.route('**/api/catalogue/library', lambda route: route.fulfill(json={'heroes': heroes}))
    page.route('**/api/catalogue/hero/**', lambda route: route.fulfill(body=png.getvalue(), content_type='image/png'))
    page.route('**/api/catalogue/fullskin/**', lambda route: route.fulfill(body=png.getvalue(), content_type='image/png'))
    page.route('**/api/skin_meshes?*', lambda route: route.fulfill(json=[{
        'name': 'Body', 'game_rel': f'Characters/1029/{parse_qs(urlparse(route.request.url).query)["skin_id"][0]}/Meshes/Body'}]))
    page.route('**/api/idle_animations?*', lambda route: route.fulfill(json={'ok': True, 'animations': []}))
    page.route('**/api/browse_material_dirs?*', lambda route: route.fulfill(json={'dirs': [
        {'name': '1029001', 'materials': 1, 'meshes': 1}, {'name': '1029002', 'materials': 1, 'meshes': 0}]}))
    def materials(route):
        skin = route.request.post_data_json['skin_id']
        route.fulfill(json={'ok': True, 'materials': {name: {
            'game_rel': f'Characters/1029/{skin}/Materials/{name}',
            'colors': [{'name': 'BaseTint', 'rgba': [.6, .6, .9, 1]}, {'name': 'DetailTint', 'rgba': [.1, .2, .3, 1]}], 'scalars': [],
            'textures': {'BaseColor': f'Characters/1029/{skin}/Textures/T_Body'},
            'texture_roles': {'basecolor': f'Characters/1029/{skin}/Textures/T_Body'}, 'tex_ver': {}}
            for name in ['MI_Body'] + [f'MI_Equip_{i:02}' for i in range(1, 9)]}})
    page.route('**/api/skin_materials', materials)
    page.route('**/api/material_original?*', lambda route: route.fulfill(json={
        'ok': True,
        'colors': [{'name': 'BaseTint', 'rgba': [.5, .6, .85, 1]}], 'scalars': [],
        'textures': {'BaseColor': 'Characters/1029/1029001/Textures/T_Body'},
        'texture_roles': {'basecolor': 'Characters/1029/1029001/Textures/T_Body'},
    }))
    def texture(route):
        texture_reads.append(route.request.url)
        route.fulfill(body=png.getvalue(), content_type='image/png')
    page.route('**/api/texture_png?*', texture)
    # The Mod tray's edits, as /api/imported reports them; a viewport save adds the material.
    imported = []
    material_requests = []
    reject_material = False
    material_error = 'The material file is locked by another application. Close the file before retrying the save.'
    body_edit = {'token': 'tok-body', 'game_rel': 'Characters/1029/1029001/Materials/MI_Body', 'name': 'MI_Body',
                 'file_type': 'material', 'skin_id': '1029001', 'char_id': '1029', 'char_name': 'Magik',
                 'skin_name': 'Original costume', 'mtime': 1, 'selected': True, 'opts': {}}
    def save(route):
        material_requests.append(route.request.post_data_json)
        if reject_material:
            route.fulfill(json={'ok': False, 'error': material_error})
            return
        if not imported: imported.append(dict(body_edit))
        route.fulfill(json={'ok': True})
    def delete(route):
        imported.clear()
        route.fulfill(json={'ok': True, 'deleted': 1})
    page.route('**/api/material_save', save)
    page.route('**/api/imported', lambda route: route.fulfill(json=imported))
    synthetic_dependencies(page)
    page.route('**/api/material_changes?*', lambda route: route.fulfill(json={'ok': True, 'changes': [
        {'name': 'BaseTint', 'before': '#9999e6', 'after': '#9644cc'}, {'name': 'Trim', 'before': None, 'after': '#ffffff'}]}))
    page.route('**/api/delete_imported', delete)
    texture_rel = 'Characters/1029/1029001/Textures/T_Body'
    recolour_saves = []
    reject_recolour = False
    blue = BytesIO(); Image.new('RGB', (16, 16), (32, 80, 255)).save(blue, 'PNG')
    page.route('**/api/texture_recolour?*', lambda route: route.fulfill(json={
        'ok': True, 'recipe': {k: recolour_saves[-1][k] for k in ('colour', 'mode', 'strength', 'curve')} if recolour_saves else None,
        'edited': bool(recolour_saves), 'hand_edited': False, 'hdr': False, 'token': 'tok-tex'}))
    page.route('**/api/texture_recolour/detect', lambda route: route.fulfill(json={'ok':True, 'colours':['#2050FF','#dd2211']}))
    page.route('**/api/texture_recolour/preview', lambda route: route.fulfill(
        body=blue.getvalue(), content_type='image/png', headers={'X-Atelier-Recolour': 'a'*64}))
    def recolour_save(route):
        if reject_recolour:
            route.fulfill(json={'ok': False, 'error': 'The fixture could not save the recolour.'})
            return
        recolour_saves.append(route.request.post_data_json)
        imported.append({**body_edit, 'token': 'tok-tex', 'game_rel': texture_rel, 'name': 'T_Body', 'file_type': 'texture'})
        route.fulfill(json={'ok': True, 'token': 'tok-tex', 'game_rel': texture_rel, 'ver': '2'})
    page.route('**/api/texture_recolour', recolour_save)
    try:
        page.add_init_script("localStorage.setItem('atelier.editorMode','workspace')")
        page.goto(url)
        page.wait_for_selector('#grid-area .card')
        page.wait_for_function('window.__workspace && window.AtelierWorkspace')
        assert page.evaluate('atelierProject()') == 'Smoke A'
        assert page.locator('#page-library').inner_text() == 'Library'
        assert page.locator('#page-workspace').inner_text() == 'Recolour costume'
        assert page.locator('#page-library').get_attribute('aria-current') == 'page'
        page.locator('#project-overlay').wait_for(state='hidden')
        assert page.locator('#workspace').is_hidden()
        assert page.locator('#searchbar').is_visible()
        page.screenshot(path=str(report / 'library-startup.png'), animations='disabled')
        checks.append('Configured startup opens the active project directly in Library, even with a saved Workspace preference')
        page.locator('#project-chip').click()
        page.wait_for_selector('#project-overlay.active .proj-card')
        assert page.locator('.proj-modal').get_attribute('role') == 'dialog'
        assert page.locator('.proj-modal').get_attribute('aria-modal') == 'true'
        real_projects = page.evaluate('_projAll')
        folder_projects = real_projects + [
            {'name': name, 'asset_count': i * 3, 'mtime': 1762041600 + i, 'last_opened_at': 0,
             'recent_edit': f'Fixture/T_Clothing_{i}', 'recent_costume': 'Magik / Original costume' if i == 1 else ''}
            for i, name in enumerate([
                'Magik — Midnight blue', 'Luna Snow — Soft lilac', 'Scarlet Witch — Crimson',
                'A very long project name that should wrap without covering the folder or its actions',
                'Storm — Silver lining', 'Venom — Black & white', 'Mantis — Spring green',
                'Rocket — Racing stripes', 'Groot — Autumn', 'Psylocke — Violet'], 1)]
        page.evaluate('projects=>_renderProjectPicker(projects)', folder_projects)
        for width, height in [(1400, 900), (900, 600)]:
            page.set_viewport_size({'width': width, 'height': height})
            for theme in ['light', 'dark']:
                _workspace_theme(page, theme)
                page.locator('#proj-grid').evaluate('el=>el.scrollTop=0')
                page.screenshot(path=str(report / f'project-picker-{theme}-{width}.png'), animations='disabled')
                bounds = page.locator('.proj-modal').bounding_box()
                assert 0 < bounds['x'] and bounds['width'] <= 660
                assert bounds['y'] >= 0 and bounds['y'] + bounds['height'] <= height
                assert page.locator('#proj-grid').evaluate('el=>el.scrollWidth<=el.clientWidth+1')
                assert page.locator('.proj-card').evaluate_all("cards=>cards.every(card=>card.querySelector('.proj-name').title)")
            page.locator('.proj-card').last.scroll_into_view_if_needed()
            assert page.locator('.proj-card').last.evaluate('el=>el.getBoundingClientRect().bottom<=innerHeight+1')
        page.locator('#proj-search').fill('Midnight')
        assert page.locator('.proj-card').count() == 1
        page.locator('.proj-card').hover()
        page.locator('.proj-check input').check()
        assert page.locator('#proj-selbar').inner_text().startswith('1 selected')
        page.locator('#proj-search').fill('')
        page.locator('#proj-view-list').click()
        assert page.locator('.proj-row').count() == len(folder_projects)
        assert page.locator('#proj-view-list').get_attribute('aria-pressed') == 'true'
        page.locator('#proj-view-grid').click()
        page.evaluate('projects=>_renderProjectPicker(projects)', real_projects)
        page.set_viewport_size({'width': 1400, 'height': 900})
        _workspace_theme(page, 'light')
        page.keyboard.press('Escape')
        page.locator('#project-overlay').wait_for(state='hidden')
        assert page.locator('#project-chip').evaluate('el=>el===document.activeElement')
        page.locator('#project-chip').click()
        page.locator('#proj-close').click()
        page.locator('#project-overlay').wait_for(state='hidden')
        page.locator('#project-chip').click()
        page.locator('#project-overlay').click(position={'x': 2, 'y': 2})
        page.locator('#project-overlay').wait_for(state='hidden')
        checks.append('Compact project picker supports search, selection, grid/list, scrolling and close/Escape/backdrop in both themes')
        page.locator('#page-workspace').click()
        costume = page.locator('.workspace-costume').first
        expect(costume).to_be_visible()
        page.evaluate("""() => {
            window.__holdWorkspaceMesh = true;
            window.workspacePosterFrames = [];
            const animate = Element.prototype.animate;
            Element.prototype.animate = function(frames, ...args) {
                if (this.classList.contains('vp-poster')) workspacePosterFrames.push({
                    frames, src:this.querySelector('img').getAttribute('src')});
                return animate.call(this,frames,...args);
            };
        }""")
        costume.click()
        poster = page.locator('#viewport-loading .vp-poster')
        expect(poster.locator('img')).to_have_attribute('src', '/api/catalogue/fullskin/1029001?framing=subject')
        expect(poster).to_have_attribute('aria-hidden', 'true')
        page.wait_for_function('window.workspacePosterFrames.length === 1 && typeof __finishWorkspaceMesh === "function"')
        # The chooser origin reuses the viewport's existing circular reveal.
        assert page.evaluate("workspacePosterFrames[0].frames[0].clipPath.startsWith('circle(')")
        page.locator('#page-library').press('Enter')
        expect(poster).to_have_count(0)
        expect(page.locator('#search-input')).to_be_focused()
        page.evaluate("window.__holdWorkspaceMesh = false; __finishWorkspaceMesh()")
        page.locator('#page-workspace').click()
        expect(costume).to_be_enabled()
        costume.click()
        page.wait_for_selector('#workspace-stage #viewport-overlay.active')
        checks.append('The chosen Workspace costume anchors the existing exact-art reveal; returning to Library clears it and restores focus before late geometry')
        page.evaluate('__workspace.settled()')
        assert page.locator('#viewport-box').get_attribute('role') == 'region'
        assert page.locator('#viewport-box').get_attribute('aria-modal') is None
        assert page.locator('#workspace-step-edit').get_attribute('aria-current') == 'step'
        open_model_tool(page, 'material')
        expect(page.get_by_label('Part to recolour')).to_be_visible()
        expect(page.locator('#viewport-mat-head h3')).to_be_hidden()
        assert page.locator('#viewport-view-actions').is_hidden()
        assert page.locator('#viewport-uv-toggle').is_hidden()
        page.locator('#viewport-model-menu > summary').click()
        assert page.locator('#viewport-blender-send').is_hidden()
        assert page.locator('#viewport-mesh-edit').is_hidden()
        page.locator('#viewport-model-menu > summary').click()
        assert page.locator('#page-library').is_visible()
        assert page.locator('#workspace-dock').is_visible()
        assert 'Save a colour change' in page.locator('#workspace-dock-status').inner_text()
        assert page.locator('#workspace-review').is_disabled()
        open_model_tool(page, 'material')
        advanced = page.locator('#viewport-guided-advanced')
        open_advanced = advanced.locator(':scope > summary')
        chooser = page.get_by_label('Part to recolour')
        expect(advanced.locator('#viewport-mat-list')).to_be_hidden()
        expect(chooser).to_be_enabled()
        expect(chooser.locator('option[value="MI_Body"]')).to_have_count(1)
        chooser.select_option('MI_Body')
        expect(chooser.locator('option:checked')).to_have_text('Body')
        expect(page.locator('#viewport-material-editor .vp-recolour-file')).to_have_text(texture_rel)
        expect(page.locator('#viewport-material-editor').get_by_role('heading', name='Body', exact=True)).to_have_count(0)
        help_control = page.get_by_role('button', name='How colour regions work')
        help_text = page.locator('#viewport-colour-help')
        expect(help_control).to_have_attribute('aria-expanded', 'false')
        expect(help_text).to_be_hidden()
        help_control.focus()
        page.keyboard.press('Enter')
        expect(help_control).to_have_attribute('aria-expanded', 'true')
        expect(help_text).to_contain_text('Detect colours groups similar pixels')
        expect(help_text).to_be_visible()
        page.keyboard.press('Escape')
        expect(help_text).to_be_hidden()
        expect(help_control).to_be_focused()
        expect(page.locator('#viewport-overlay.active')).to_be_visible()
        checks.append('Colour regions help explains the texture mode and dismisses without leaving the workspace')
        details = advanced.locator('.vp-target-details')
        expect(details).to_be_hidden()
        assert page.locator('.vp-curve-preset').first.is_hidden()
        editor = page.locator('#viewport-material-editor')
        expect(editor.locator('.vp-recolour-file')).to_have_text(texture_rel)
        expect(editor.get_by_role('tab', name='Colour regions')).to_have_attribute('aria-selected', 'true')
        expect(editor.get_by_label('Region 1 target colour')).to_have_value('#2050ff')
        assert not recolour_saves
        assert editor.locator('.vp-recolour-apply').is_disabled()
        expect(advanced.get_by_role('heading', name='Material colours', exact=True, include_hidden=True)).to_be_hidden()
        expect(advanced.locator('.vp-material-edit')).to_be_hidden()
        expect(editor.get_by_label('Region 1 tolerance', exact=True)).to_be_hidden()
        tuning = editor.get_by_label('Blend and tolerance for region 1')
        tuning.press('Enter')
        expect(editor.get_by_label('Region 1 tolerance', exact=True)).to_be_visible()
        tuning.press('Enter')
        chooser.focus()
        page.screenshot(path=str(report / 'guided-colour-regions-closed.png'), animations='disabled')
        open_advanced.press('Enter')
        details.locator('summary').press('Enter')
        expect(details.locator('code')).to_have_text('Characters/1029/1029001/Materials/MI_Body')
        expect(details.locator('code')).to_be_visible()
        details.locator('summary').press('Enter')
        expect(details.locator('code')).to_be_hidden()
        expect(advanced.get_by_role('heading', name='Material colours', exact=True)).to_be_visible()
        expect(advanced.get_by_role('button', name='Open full material editor')).to_be_visible()
        shader_toggle = advanced.locator('.vp-advanced > summary')
        expect(shader_toggle).to_contain_text('Shader colours')
        shader_toggle.press('Enter')
        expect(advanced.locator('.vp-advanced input[type=color]').first).to_be_visible()
        shader_toggle.press('Enter')
        expect(advanced.locator('.vp-advanced input[type=color]').first).to_be_hidden()
        page.keyboard.press('Control+f')
        expect(advanced.get_by_role('searchbox', name='Find a part')).to_be_focused()
        checks.append('Beginner Recolour defaults to Colour regions and never saves on detection; Advanced opens by keyboard and retains the complete material editor and search')
        page.set_viewport_size({'width': 1024, 'height': 768})
        editor.get_by_role('tab', name='Whole texture').click()
        page.get_by_role('slider', name='Strength').fill('64')
        page.get_by_text('Preview only', exact=True).wait_for()
        apply_recolour = page.get_by_role('button', name='Apply recolour')
        cancel_preview = page.get_by_role('button', name='Cancel preview')
        expect(apply_recolour).to_be_enabled()
        expect(apply_recolour).to_be_in_viewport(ratio=1)
        expect(cancel_preview).to_be_in_viewport(ratio=1)
        expect(page.locator('#viewport-unsaved')).to_have_text('Preview only')
        expect(page.get_by_text('Preview only', exact=True)).to_have_count(1)
        page.locator('#viewport-materials').evaluate('el => el.scrollTop = el.scrollHeight')
        expect(page.get_by_text('Preview only', exact=True)).to_be_in_viewport(ratio=1)
        page.screenshot(path=str(report / 'recolour-draft-1024.png'), animations='disabled')
        cancel_preview.click()
        page.wait_for_function('!__workspace.recolouring()')
        expect(page.locator('#viewport-recolour-footer').get_by_role('button')).to_have_count(0)
        checks.append('At 1024×768 an active texture preview keeps Apply recolour and Cancel preview visible')
        for width, height in [(1400, 900), (1280, 720), (1024, 768), (900, 600)]:
            page.set_viewport_size({'width': width, 'height': height})
            for theme in ['light', 'dark']:
                _workspace_theme(page, theme)
                page.screenshot(path=str(report / f'workspace-{theme}-{width}.png'), animations='disabled')
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
                assert page.locator('#viewport-mat-save').is_visible()
                # The screenshot regression: nine materials and the complete recolour
                # form must remain usable in the shorter embedded panel, in both themes.
                assert page.locator('#viewport-mat-count').inner_text() == '9'
                assert page.locator('#viewport-mat-list').evaluate('el=>el.clientHeight') >= 200
                assert page.locator('#viewport-skin-card').is_hidden()
                assert page.locator('#viewport-material-editor').evaluate('el=>el.scrollWidth<=el.clientWidth+1')
                for selector in ('.vp-recolour .vp-hex', '.vp-recolour select', '.vp-recolour-strength input',
                                 '.vp-recolour-curve > summary', '#viewport-guided-advanced .vp-material-edit'):
                    control = page.locator(selector)
                    control.scroll_into_view_if_needed()
                    bounds = control.evaluate('''el=>{
                      const r=el.getBoundingClientRect(),p=document.getElementById('viewport-mat-section').getBoundingClientRect();
                      return {fits:r.left>=p.left-1 && r.right<=p.right+1 && r.top>=p.top-1 && r.bottom<=p.bottom+1,
                        control:r.toJSON(),panel:p.toJSON()};
                    }''')
                    if not bounds['fits']:
                        page.screenshot(path=str(report / 'inspector-layout-failure.png'))
                    assert bounds['fits'], (width, height, theme, selector, bounds)
                page.locator('.vp-editor-dismiss').click()
                page.locator('.vp-section-select').last.click()
                assert page.get_by_label('Material part', exact=True).input_value() == 'MI_Equip_08'
                expect(chooser.locator('option:checked')).to_have_text('Equip 08')
                expect(page.locator('#viewport-material-editor')).to_have_attribute('data-material', chooser.input_value())
                page.locator('.vp-editor-dismiss').click()
                page.locator('.vp-material-select').first.click()
        checks.append('Nine-material inspector keeps full-sized controls, reachable advanced settings and selectable last sections at 900x600 through 1400x900 in both themes')
        page.set_viewport_size({'width': 1400, 'height': 900})
        material_hex = page.locator('.vp-quick-colour .vp-hex').first
        material_hex.fill('#9644CC')
        material_hex.press('Tab')
        assert page.locator('#viewport-mat-save').is_enabled()
        assert page.locator('#viewport-material-editor').get_by_text('Unsaved changes', exact=True).is_visible()
        assert page.locator('.vp-saved-hex').first.is_visible()
        page.locator('#project-chip').click()
        page.wait_for_selector('#atelier-confirm.active')
        page.locator('#atelier-confirm-cancel').click()
        assert page.locator('#workspace').is_visible()
        save_button = page.locator('#viewport-mat-save')
        assert save_button.is_enabled()
        page.set_viewport_size({'width': 900, 'height': 600})
        reject_material = True
        save_button.click()
        page.wait_for_function('!document.getElementById("viewport-mat-save").disabled')
        issue = page.locator('#viewport-save-feedback')
        assert issue.is_visible(), 'Save failure feedback is missing next to Save changes'
        assert material_error in issue.inner_text()
        assert issue.locator('[data-outcome=error]').is_visible()
        assert 'Save changes' in issue.inner_text()
        assert issue.evaluate('el => el.scrollWidth <= el.clientWidth && el.scrollHeight <= el.clientHeight')
        notice_box, button_box = issue.bounding_box(), save_button.bounding_box()
        assert 0 <= notice_box['y'] - button_box['y'] < 72
        assert notice_box['y'] + notice_box['height'] <= 600
        assert material_hex.input_value() == '#9644CC'
        assert page.evaluate('AtelierViewport.hasPendingEdits()')
        assert not imported
        page.screenshot(path=str(report / 'workspace-save-failure-900.png'), animations='disabled')
        reject_material = False
        save_button.click()
        page.wait_for_function('!AtelierViewport.hasPendingEdits()')
        assert issue.is_hidden() and not issue.locator('#viewport-save-message').text_content()
        assert len(material_requests) == 2 and material_requests[0] == material_requests[1]
        page.set_viewport_size({'width': 1400, 'height': 900})
        checks.append('A failed Workspace save leaves the draft and a readable retry message beside Save changes at 900x600')
        checks.append('Workspace guides costume and part selection, hides technical model tools, and preserves colour drafts when navigation is cancelled')

        slot = page.locator('#workspace-dock-list .workspace-slot')
        slot.wait_for()
        imported.append(dict(game_rel='Characters/1029/1029001/Meshes/Body', token='mesh',
                             name='Body', file_type='mesh', selected=True))
        page.evaluate('() => loadSidebar()')
        visual = page.locator('.workspace-slot[data-file-type="mesh"] .workspace-slot-visual')
        assert visual.evaluate('el => el.offsetHeight === 40 && el.offsetWidth === 40')
        imported.pop()
        page.evaluate('() => loadSidebar()')
        page.wait_for_selector('.workspace-slot[data-changes="2"]')
        assert slot.locator('strong').inner_text() == 'Body'
        assert 'Magik / Original costume' in slot.inner_text()
        swatches = slot.locator('.workspace-swatch')
        assert swatches.nth(0).evaluate('e=>getComputedStyle(e).backgroundColor') == 'rgb(153, 153, 230)'
        assert swatches.nth(1).evaluate('e=>getComputedStyle(e).backgroundColor') == 'rgb(150, 68, 204)'
        assert slot.locator('.workspace-swatch-more').inner_text() == '+1'
        assert page.locator('#workspace-dock-count').inner_text() == '1'
        assert page.locator('#workspace-review').is_enabled()
        include = slot.get_by_role('checkbox')
        include.focus()
        page.keyboard.press('Space')
        assert not include.is_checked()
        assert include.evaluate('el => el === document.activeElement'), 'Include checkbox lost focus after toggling'
        assert page.locator('#workspace-review').is_disabled()
        page.keyboard.press('Space')
        assert include.is_checked()
        assert include.evaluate('el => el === document.activeElement')
        assert page.locator('#atelier-confirm').is_hidden()
        assert page.locator('#workspace-review').is_enabled()
        checks.append('Space toggles the same Mod tray checkbox twice without moving focus to Restore')
        for theme in ['light', 'dark']:
            _workspace_theme(page, theme)
            page.locator('#workspace-dock').screenshot(path=str(report / f'dock-{theme}.png'), animations='disabled')
        _workspace_theme(page, 'light')
        page.screenshot(path=str(report / 'workspace-with-dock-1400.png'), animations='disabled')

        page.set_viewport_size({'width': 1024, 'height': 768})
        page.locator('#workspace-review').click()
        page.wait_for_selector('#export-review-overlay.active')
        assert page.locator('#export-review-title').inner_text() == 'Review mod'
        filename = page.get_by_role('dialog', name='Review mod').get_by_role('textbox', name='Mod filename')
        expect(filename).to_be_in_viewport(ratio=1)
        expect(filename).to_have_value('Smoke A')
        filename.fill('Magik: Midnight')
        expect(filename).to_have_value('Magik Midnight')
        expect(page.get_by_role('button', name='Export mod', exact=True)).to_be_in_viewport(ratio=1)
        footer_scope = page.locator('.export-review-action-scope')
        expect(footer_scope).to_have_text('Export folder only · Installed mods stay unchanged')
        page.locator('.export-review-scroll').evaluate('el => el.scrollTop = el.scrollHeight')
        expect(footer_scope).to_be_in_viewport(ratio=1)
        expect(page.get_by_role('button', name='Export mod', exact=True)).to_be_in_viewport(ratio=1)
        expect(page.locator('.export-review-packing-slip summary')).to_have_count(0)
        expect(page.locator('.export-review-packing-slip li')).to_have_count(1)
        page.screenshot(path=str(report / 'workspace-export-review-1024.png'), animations='disabled')
        assert page.get_by_role('combobox', name='Destination').input_value() == 'export'
        assert 'MI_Body' in page.locator('#export-review-overlay').inner_text()
        pending_exports = []
        page.route('**/api/check_mod_conflict?*', lambda route: route.fulfill(json={'default': False, 'mods': False}))
        page.route('**/api/install_mod', lambda route: pending_exports.append(route))
        with page.expect_request('**/api/check_mod_conflict?*') as conflict_request, \
                page.expect_request('**/api/install_mod') as export_request:
            page.locator('#export-review-confirm').click()
        assert parse_qs(urlparse(conflict_request.value.url).query)['mod_name'] == ['Magik Midnight']
        assert export_request.value.post_data_json['mod_name'] == 'Magik Midnight'
        assert export_request.value.post_data_json['items'] == [body_edit['game_rel']]
        assert export_request.value.post_data_json['dependency_check'] == 'd'*64
        checks.append('At 1024×768 the filename edited in Workspace review reaches both conflict checks and the build')
        overlay = page.locator('#export-review-overlay')
        overlay.get_by_role('button', name='Hide', exact=True).click()
        overlay.wait_for(state='hidden')
        result_button = page.locator('#workspace-export-result')
        assert result_button.is_visible()
        assert result_button.inner_text() == 'View export progress'
        assert page.locator('#workspace-review').is_disabled()
        include.focus()
        assert len(pending_exports) == 1
        pending_exports[0].fulfill(json={'ok': True, 'pak_path': 'D:/Fixture/Body.pak', 'applied': ['mat MI_Body']})
        page.wait_for_function("document.getElementById('workspace-export-result').textContent === 'Previous export'")
        assert overlay.is_hidden()
        assert include.evaluate('el => el === document.activeElement')
        assert page.locator('#workspace-review').is_enabled()
        result_button.click()
        assert overlay.get_by_role('heading', name='Mod exported', exact=True).is_visible()
        assert 'D:/Fixture/Body.pak' in overlay.inner_text()
        assert len(pending_exports) == 1
        page.keyboard.press('Escape')
        page.wait_for_selector('#export-review-overlay.active', state='hidden')
        assert result_button.evaluate('el => el === document.activeElement')
        checks.append('Workspace exposes hidden export progress and the finished result without interrupting the current edit')

        slot.locator('.workspace-restore').click()
        page.wait_for_selector('#atelier-confirm.active')
        with page.expect_request('**/api/skin_materials'):
            page.locator('#atelier-confirm-ok').click()
        page.wait_for_function('!document.querySelector("#workspace-dock-list .workspace-slot")')
        assert page.locator('#workspace-review').is_disabled()
        assert 'Save a colour change' in page.locator('#workspace-dock-status').inner_text()
        checks.append('Mod tray dock lists saved edits with before and after colours, opens the export review, and Restore reloads the costume')

        if not page.locator('.vp-recolour').count():
            chooser.select_option('MI_Body')
        section = page.locator('.vp-recolour')
        section.wait_for()
        assert section.locator('.vp-recolour-apply').is_disabled()
        section.get_by_role('tab', name='Whole texture').click()
        section.get_by_label('Blend mode').select_option('multiply')
        page.wait_for_function('__workspace.recolouring()')
        page.get_by_text('Preview only', exact=True).wait_for()
        assert not section.locator("[data-worklight]").count()
        assert page.locator('#viewport-unsaved').inner_text() == 'Preview only'
        assert page.locator('#viewport-mat-save').is_disabled()
        cancel_preview.click()
        page.wait_for_function('!__workspace.recolouring()')
        assert page.locator('.vp-recolour .vp-recolour-apply').is_disabled()
        assert page.locator('#viewport-unsaved').inner_text() == 'All changes saved'
        section = page.locator('.vp-recolour')
        assert section.get_by_text('Preview only', exact=True).is_hidden()
        section.get_by_label('Blend mode').select_option('hue')
        section.get_by_label('Strength', exact=True).fill('64')
        section.locator('.vp-hex').fill('#2050ff')
        section.locator('.vp-hex').press('Tab')
        page.get_by_text('Preview only', exact=True).wait_for()
        section = page.locator('.vp-recolour')
        section.get_by_text('Tone curve', exact=True).click()
        for button in ('.vp-recolour-apply', '.vp-recolour-cancel', '.vp-curve-preset'):
            assert page.locator(f'{button} svg').first.is_visible(), button
        lighter = [[0, 0], [.5, .65], [1, 1]]
        with page.expect_request('**/api/texture_recolour/preview') as request:
            section.locator('.vp-curve-preset[data-preset="Lighter"]').click()
        assert request.value.post_data_json['curve'] == lighter
        assert section.locator('.vp-curve-preset[data-preset="Lighter"]').get_attribute('aria-pressed') == 'true'
        assert section.locator('.vp-curve-graph').is_hidden()
        section.locator('.vp-curve-custom > summary').click()
        middle = section.locator('.vp-curve-point').nth(1)
        section.locator('.vp-curve-graph').scroll_into_view_if_needed()
        box = middle.bounding_box()
        page.mouse.move(box['x'] + box['width'] / 2, box['y'] + box['height'] / 2)
        page.mouse.down(); page.mouse.move(box['x'] + box['width'] / 2, box['y'] - 20, steps=4); page.mouse.up()
        raised = int(section.locator('.vp-curve-point').nth(1).get_attribute('aria-valuenow'))
        assert raised > 65 and section.locator('.vp-curve-preset[aria-pressed="true"]').count() == 0
        section.locator('.vp-curve-point').nth(1).focus()
        for _ in range(3):
            page.keyboard.press('ArrowDown')
        assert int(section.locator('.vp-curve-point').nth(1).get_attribute('aria-valuenow')) == raised - 3
        page.keyboard.press('Delete')
        assert section.locator('.vp-curve-point').count() == 2
        assert section.locator('.vp-curve-reset').is_hidden()
        section.locator('.vp-curve-preset[data-preset="Lighter"]').click()
        page.get_by_text('Preview only', exact=True).wait_for()
        # A tall window so the whole section fits in the inspector for review.
        page.set_viewport_size({'width': 1400, 'height': 1900})
        for theme in ['light', 'dark']:
            _workspace_theme(page, theme)
            for state, open_ in (('', False), ('-curve', True)):
                section.locator('.vp-curve-custom').evaluate('(e,o)=>{e.open=o}', open_)
                section.screenshot(path=str(report / f'recolour-panel{state}-{theme}.png'), animations='disabled')
        page.set_viewport_size({'width': 1024, 'height': 768})
        _workspace_theme(page, 'light')
        page.emulate_media(reduced_motion='reduce')
        reject_recolour = True
        apply_recolour.focus()
        page.keyboard.press('Enter')
        page.get_by_role('button', name='Apply everywhere').click()
        footer = page.locator('#viewport-recolour-footer')
        expect(page.locator('#viewport-unsaved')).to_be_in_viewport(ratio=1)
        expect(page.locator('#viewport-unsaved')).to_have_text('Not saved')
        expect(footer.get_by_role('button', name='Undo', exact=True)).to_be_in_viewport(ratio=1)
        cause = page.locator('#viewport-recolour-error')
        expect(cause).to_have_text('The fixture could not save the recolour.')
        expect(cause).to_be_in_viewport(ratio=1)
        expect(apply_recolour).to_have_accessible_description('The fixture could not save the recolour.')
        assert abs(cause.bounding_box()['y'] - apply_recolour.bounding_box()['y']) < 70
        assert apply_recolour.is_enabled()
        assert result_button.evaluate("button => !!button.closest('#workspace-dock')")
        assert page.locator('#viewport-task-rail button:enabled:visible').count() == 1
        assert not recolour_saves
        assert not page.locator('#viewport-head[data-worklight]').count()
        page.screenshot(path=str(report / 'recolour-failed-1024.png'), animations='disabled')
        reject_recolour = False
        page.keyboard.press('Control+s')
        page.get_by_role('button', name='Apply everywhere').click()
        page.wait_for_selector(f'.workspace-slot[data-game-rel="{texture_rel}"]')
        assert recolour_saves[-1] == {'game_rel': texture_rel, 'colour': '#2050FF', 'mode': 'hue', 'strength': .64,
                                      'curve': lighter, 'replace': False, 'review': 'a'*64}
        assert not page.evaluate('__workspace.recolouring()')
        expect(footer.get_by_role('status')).to_have_text('Applied to project')
        expect(cause).to_be_empty()
        expect(page.locator('#viewport-unsaved')).to_be_in_viewport(ratio=1)
        expect(page.locator('#viewport-unsaved')).to_have_text('All changes saved')
        expect(footer.get_by_text('Applied to project', exact=True)).to_be_in_viewport(ratio=1)
        expect(footer.get_by_role('button')).to_have_count(0)
        expect(apply_recolour).to_be_disabled()
        assert not page.locator('#viewport-head[data-worklight]').count()
        page.screenshot(path=str(report / 'recolour-saved-1024.png'), animations='disabled')
        page.emulate_media(reduced_motion='no-preference')
        page.set_viewport_size({'width': 1400, 'height': 900})
        assert page.locator('.vp-recolour .vp-hex').input_value() == '#2050FF'
        expect(section.get_by_role('button', name='Restore original texture')).to_be_visible()
        assert page.locator('.vp-curve-preset[data-preset="Lighter"]').get_attribute('aria-pressed') == 'true'
        page.screenshot(path=str(report / 'workspace-recoloured-1400.png'), animations='disabled')
        page.locator(f'.workspace-slot[data-game-rel="{texture_rel}"] .workspace-restore').click()
        page.wait_for_selector('#atelier-confirm.active')
        page.locator('#atelier-confirm-ok').click()
        page.wait_for_function('!document.querySelector(".workspace-slot")')
        checks.append('Recolour texture previews a blend and a curve on the model, Cancel puts the map back, and Ctrl+S saves both into Mod tray from the footer')

        page.locator('#viewport-model-menu > summary').click()
        page.locator('#viewport-chroma').select_option('1029002')
        page.evaluate('__workspace.settled()')
        page.locator('#viewport-model-menu > summary').click()

        page.locator('#project-chip').click()
        page.locator('#proj-grid [data-name="Smoke A"]').click()
        page.wait_for_function('document.body.dataset.page==="library"')
        page.locator('#page-workspace').click()
        page.wait_for_selector('#workspace-stage #viewport-overlay.active')
        page.evaluate('__workspace.settled()')
        assert page.evaluate('__workspace.state().skin') == '1029001'
        assert page.evaluate('__workspace.state().materialSet') == '1029002'
        page.locator('#page-library').click()
        page.wait_for_selector('#grid-area .card')
        assert not page.evaluate('__workspace.stats().animating')
        assert page.locator('#page-library').get_attribute('aria-current') == 'page'
        page.evaluate("AtelierViewport.open('1029001','Magik / Original costume')")
        page.wait_for_selector('#viewport-overlay.active')
        page.evaluate('__workspace.settled()')
        open_model_tool(page, 'settings')
        assert page.locator('#viewport-view-actions').is_visible()
        open_model_tool(page, 'material')
        assert page.locator('#viewport-box.is-assembly').is_visible()
        assert page.locator('#viewport-uv-toggle').is_visible()
        page.locator('#viewport-model-menu > summary').click()
        expect(page.locator('#viewport-blender-send')).to_be_visible()
        expect(page.locator('#viewport-mesh-edit')).to_be_visible()
        page.locator('#viewport-model-menu > summary').click()
        def rendered():
            return page.evaluate('__workspace.renderCount()')

        def sleep_when_static():
            page.wait_for_function('!__workspace.stats().animating')
            before = rendered()
            page.evaluate("""new Promise(resolve=>{let frames=8; const tick=()=>{
                if(--frames)requestAnimationFrame(tick);else resolve();
            };requestAnimationFrame(tick);})""")
            assert rendered() == before, 'The idle viewport issued extra renders'
            return before

        rendered()  # Start counting actual Three.js draws after the initial scene is visible.
        page.mouse.move(0, 0)
        before = sleep_when_static()
        assert page.evaluate('__workspace.abilityMaterialVisible(false)') is False, 'Hidden ability material rendered'
        assert page.evaluate('__workspace.abilityMaterialVisible(true)') is True, 'Enabled ability material was hidden'
        for related in (True, False):
            before = sleep_when_static()
            page.evaluate('active => __workspace.setRelatedFixture(active)', related)
            page.wait_for_function('n=>__workspace.renderCount()>n', arg=before, timeout=3000)
        checks.append('Ability material visibility and related highlighting work without continuous idle redraws')
        page.locator('#viewport-settings-menu > summary').click()
        # The panel changes the available canvas width after the click.
        page.evaluate('__workspace.settled()')
        page.wait_for_function('n => __workspace.renderCount() > n', arg=before)
        before = sleep_when_static()
        page.locator('#viewport-wipe').click()
        page.wait_for_function("document.getElementById('viewport-wipe').getAttribute('aria-pressed')==='true'")
        page.wait_for_function('n=>__workspace.renderCount()>=n', arg=before+2)
        before = sleep_when_static()
        page.locator('#viewport-wipe-range').fill('63')
        page.wait_for_function('n=>__workspace.renderCount()>=n', arg=before+2)
        before = sleep_when_static()
        page.locator('#viewport-edited').click()
        page.wait_for_function('n=>__workspace.renderCount()>n', arg=before)
        before = sleep_when_static()
        page.evaluate('__workspace.settleAnimation()')
        page.wait_for_function('n=>__workspace.renderCount()>=n', arg=before+4)
        page.locator('#viewport-pose-menu > summary').click()
        page.locator('#viewport-play').click()
        assert page.locator('#viewport-play').get_attribute('aria-pressed') == 'false'
        before = sleep_when_static()
        from studio_drag_probe import drag_probe
        drag_probe(page, page.locator('#viewport-scrub'), 'studio-playhead')
        page.locator('#viewport-scrub').evaluate("""el=>{el.value='0.75';el.dispatchEvent(new Event('input',{bubbles:true}));}""")
        page.wait_for_function('n=>__workspace.renderCount()>n', arg=before)
        sleep_when_static()
        checks.append('Static and paused Model Studio stop drawing; comparison, divider changes, playback and scrubbing restart rendering')

        page.locator('#viewport-settings-menu > summary').click()
        page.locator('#viewport-wireframe').click()
        assert page.locator('#viewport-wireframe').get_attribute('aria-pressed') == 'true'
        page.locator('#viewport-settings-menu > summary').click()
        page.locator('#viewport-close').click()
        page.locator('#project-chip').click()
        page.locator('#proj-grid [data-name="Smoke A"]').click()
        page.wait_for_function('document.body.dataset.page==="library"')
        assert page.locator('#workspace').is_hidden()
        page.locator('#page-workspace').click()
        page.wait_for_selector('#workspace-stage #viewport-overlay.active')
        page.evaluate('__workspace.settled()')
        assert not page.locator('#viewport-box.is-assembly').count()
        assert page.locator('#viewport-wireframe').get_attribute('aria-pressed') == 'false'
        assert page.locator('#assembly-material-browse').is_hidden()
        checks.append('Library opens the full Assembly editor and the guided Workspace restores the saved costume and material set with its simpler controls')

        async_switch = r"""async start=>{
          const samples=[];
          for(let i=0;i<20;i++){
            await AtelierViewport.open(String(1029001+i),'Fixture costume '+(i+1));
            await __workspace.settled();samples.push(__workspace.stats());
          }
          return samples;
        }"""
        warm = page.evaluate(async_switch, 0)
        before = len(texture_reads)
        measured = page.evaluate(async_switch, 0)
        assert len(texture_reads) == before, (before, len(texture_reads))
        assert all(s['renderers'] == 1 for s in measured), measured
        assert all(s['textures'] == warm[-1]['textures'] for s in measured), measured
        assert all(s['geometries'] == warm[-1]['geometries'] for s in measured), measured
        assert measured[-1]['disposed'] > warm[-1]['disposed']
        (report / 'skin-switch-stress.json').write_text(json.dumps({'warmup': warm, 'measured': measured, 'texture_reads': before, 'additional_reads': len(texture_reads)-before}, indent=2))
        checks.append('Twenty measured skin switches after cache warmup keep one renderer, stable live textures/geometries and zero repeated texture downloads')

        page.locator('#project-chip').click()
        page.locator('#proj-grid [data-name="Smoke B"]').click()
        page.wait_for_function('document.body.dataset.page==="library" && atelierProject()==="Smoke B"')
        assert page.locator('#workspace').is_hidden()
        page.locator('#page-workspace').click()
        page.wait_for_selector('.workspace-costume')
        assert page.locator('#workspace-stage').is_hidden()
        page.reload()
        page.wait_for_selector('#grid-area .card')
        assert page.evaluate('atelierProject()') == 'Smoke B'
        page.locator('#project-overlay').wait_for(state='hidden')
        assert page.locator('#page-library').get_attribute('aria-current') == 'page'
        checks.append('Switching projects and reloading return to Library; Workspace still asks for a costume when the project has none')

        page.route('**/api/projects', lambda route: route.fulfill(json={'ok': True, 'active': 'Missing project', 'projects': real_projects}))
        page.reload()
        page.wait_for_selector('#project-overlay.active .proj-card')
        assert page.locator('#proj-close').is_hidden()
        page.keyboard.press('Escape')
        assert page.locator('#project-overlay').is_visible()
        page.locator('#proj-grid [data-name="Smoke A"]').click()
        page.wait_for_selector('#grid-area .card')
        page.locator('#project-overlay').wait_for(state='hidden')
        assert page.locator('#page-library').get_attribute('aria-current') == 'page'
        page.unroute('**/api/projects')
        checks.append('A missing active project offers the picker and opens a valid selection in Library')

        page.route('**/api/projects', lambda route: route.fulfill(json={'ok': True, 'active': '', 'projects': []}))
        page.reload()
        page.wait_for_selector('#project-overlay.active .proj-empty')
        assert 'No projects yet' in page.locator('.proj-empty').inner_text()
        assert page.locator('#proj-close').is_hidden()
        page.screenshot(path=str(report / 'projects-empty.png'), animations='disabled')
        page.keyboard.press('Escape')
        assert page.locator('#project-overlay').is_visible()
        page.unroute('**/api/projects')
        page.locator('#proj-new-btn').click()
        page.locator('#proj-name-input').fill('Library first project')
        page.locator('#proj-name-ok').click()
        page.wait_for_selector('#grid-area .card')
        page.wait_for_function('atelierProject()==="Library first project"')
        page.locator('#project-overlay').wait_for(state='hidden')
        assert page.locator('#page-library').get_attribute('aria-current') == 'page'
        page.locator('#page-workspace').click()
        page.wait_for_selector('.workspace-costume')
        assert page.locator('#workspace-step-choose').get_attribute('aria-current') == 'step'
        page.screenshot(path=str(report / 'choose-costume.png'), animations='disabled')
        page.locator('.workspace-costume').first.click()
        page.wait_for_selector('#workspace-stage #viewport-overlay.active')
        assert page.evaluate('atelierProject()') == 'Library first project'
        checks.append('First-project creation opens Library immediately; Workspace remains available for costume editing')
        assert not errors, errors
    finally:
        page.close()
    run_project_picker_checks(context, url, report, checks)


def run_project_picker_checks(context, url, report, checks):
    """Closing the restored picker must never expose a deleted active project."""
    page = context.new_page()
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    try:
        page.goto(url)
        page.wait_for_selector('#grid-area .card')
        page.locator('#menu-btn').click()
        page.get_by_text('My projects', exact=True).click()
        page.locator('#proj-new-btn').click()
        page.locator('#proj-name-input').fill('Picker deletion fixture')
        page.locator('#proj-name-ok').click()
        page.wait_for_function('atelierProject()==="Picker deletion fixture" && !_projectOpening')
        page.locator('#project-overlay').wait_for(state='hidden')
        page.locator('#project-chip').click()
        card = page.locator('#proj-grid [data-name="Picker deletion fixture"]')
        card.hover()
        card.locator('[data-action=delete]').click()
        page.locator('#proj-delete-ok').click()
        card.wait_for(state='detached')
        page.wait_for_function('!atelierProject()')
        assert page.locator('#proj-close').is_hidden()
        page.locator('.proj-modal').focus()
        page.keyboard.press('Escape')
        assert page.locator('#project-overlay').is_visible()
        page.locator('#proj-grid [data-name="Smoke A"]').click()
        page.wait_for_function('atelierProject()==="Smoke A" && !_projectOpening')
        page.locator('#project-overlay').wait_for(state='hidden')
        assert page.locator('#page-library').get_attribute('aria-current') == 'page'
        assert not errors, errors
        checks.append('Menu opens the project picker; deleting the active project requires a valid selection before returning to Library')
    finally:
        page.close()
