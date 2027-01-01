# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Browser checks for HDR file selection and the optional Blender project texture copies."""
from io import BytesIO
import json

from PIL import Image


def run_texture_workflow_checks(context, url, report, checks):
    tab = context.new_page(); errors, extracts, opened, replacements = [], [], [], []
    tab.on('pageerror', lambda error: errors.append(str(error)))
    key = 'atelier.blenderProjectTextures'; saved = None
    tab.route('**/api/blender_status', lambda route: route.fulfill(json={'ok': True}))
    launches = []
    def extract(route):
        extracts.append(route.request.post_data_json)
        if extracts[-1]['game_rel'] == 'Fixtures/SK_Cloth' and not extracts[-1]['force']:
            route.fulfill(json={'ok':False, 'can_force':True, 'error':
                'SK_Cloth: NOT SUPPORTED\n  - cloth: sections carry cloth mapping data (vertex-indexed; a rebuild invalidates it)\n'
                '  ! morphs: Morph targets are preserved\n  1 LOD(s), 18 material(s)'})
            return
        route.fulfill(json={'ok': True, 'blend': 'fixture.blend', 'textures': ['Textures/T_Body'],
                           'materials': ['Body'], 'warnings': [], 'project_textures': extracts[-1]['project_textures']})
    tab.route('**/api/mesh_blend_extract', extract)
    def open_blend(route):
        assert route.request.method == 'POST'
        opened.append(route.request.url)
        if 'Await' in route.request.url:
            launches.append(route)
        else:
            route.fulfill(json={'ok': True})
    tab.route('**/api/open_blend?*', open_blend)
    def replace(route):
        replacements.append(route.request.post_data_buffer)
        route.fulfill(json={'ok': True, 'game_rel': 'Fixtures/T_Cube', 'hdr': True, 'texture_class': 'TextureCube'})
    tab.route('**/api/replace_texture', replace)
    rows = []
    tab.route('**/api/imported', lambda route: route.fulfill(json=rows))
    try:
        tab.goto(url); tab.wait_for_function('window.atelierProject?.()')
        saved = tab.evaluate('key=>localStorage.getItem(key)', key)
        control = tab.locator('#settings-blender-project-textures')
        assert control.is_checked() == (saved != '0')
        tab.evaluate('openPaths()')
        control.uncheck()
        field = tab.locator('.setup-field').filter(has=control)
        assert field.evaluate('node=>node.scrollWidth<=node.clientWidth')
        field.screenshot(path=str(report/'blender-project-textures-setting.png'), animations='disabled')
        tab.locator('#setup-close').click()
        tab.reload(); tab.wait_for_function('window.atelierProject?.()')
        assert not control.is_checked()
        with tab.expect_response('**/api/open_blend?*'):
            tab.evaluate("meshBlendExtract('Fixtures/SK_Body','Fixture model')")
        tab.wait_for_function('!document.querySelector("#atelier-confirm-overlay.active")')
        assert extracts[-1]['project_textures'] is False
        tab.wait_for_function('document.body.textContent.includes("Textures are packed in the Blender file")')
        assert opened
        tab.evaluate("""() => { window.handoff = meshBlendExtract('Fixtures/SK_Await','Await model'); }""")
        progress = tab.locator('#toast-area .toast').filter(has_text='Await model')
        progress.filter(has_text='Opening').wait_for(timeout=5000)
        assert len(launches) == 1 and progress.count() == 1
        assert progress.get_attribute('data-operation-state') == 'busy'
        progress.evaluate('node => window.handoffNode = node')
        launches.pop().fulfill(json={'ok': False, 'error': 'Fixture launch failed'})
        tab.evaluate('handoff')
        assert progress.count() == 1 and progress.evaluate('node => window.handoffNode === node')
        assert progress.get_attribute('data-operation-state') == 'error'
        assert 'Fixture launch failed' in progress.inner_text()
        checks.append('Blender keeps one progress row through the launch response; a failed open never claims success')

        tab.emulate_media(reduced_motion='reduce')
        tab.evaluate("""() => { window.inspection = meshBlendExtract('Fixtures/SK_Cloth','Cloth model'); }""")
        tab.locator('#atelier-confirm-title').filter(has_text='Extract for inspection').wait_for(timeout=5000)
        dialog = tab.locator('#atelier-confirm-body')
        assert 'cloth' in dialog.inner_text().lower() and 'vertices' in dialog.inner_text()
        assert 'cannot' in dialog.inner_text() and 'morphs' not in dialog.inner_text()
        assert tab.locator('#atelier-confirm-ok').inner_text() == 'Inspect in Blender'
        tab.screenshot(path=str(report/'blender-cloth-inspection.png'), animations='disabled')
        tab.locator('#atelier-confirm-ok').click()
        tab.evaluate('inspection')
        assert extracts[-1]['force'] == 1
        notice = tab.locator('#toast-area .toast').filter(has_text='Cloth model')
        assert notice.count() == 1 and notice.get_attribute('data-operation-state') == 'warning'
        assert 'inspection only' in notice.inner_text().lower()
        tab.emulate_media(reduced_motion='no-preference')
        checks.append('With motion off, the cloth blocker explains the missing rebuild and opens only after an explicit inspection choice')
        control.evaluate("node=>{node.checked=true;node.dispatchEvent(new Event('change',{bubbles:true}));}")
        rows.extend([
            dict(token='mesh', game_rel='Fixtures/SK_Body', name='SK_Body', file_type='mesh', selected=True),
            dict(token='map', game_rel='Textures/T_Body', name='T_Body', file_type='texture', selected=False),
        ])
        with tab.expect_response('**/api/open_blend?*'):
            tab.evaluate("()=>{window.editing=meshBlendExtract('Fixtures/SK_Body','Fixture model')}")
            dialog.wait_for(state='visible')
            assert 'unticked' in dialog.inner_text()
            tab.locator('#atelier-confirm-ok').click()
            tab.evaluate('editing')
        assert extracts[-1]['project_textures'] is True
        tab.wait_for_function("sidebarData.map && sidebarData.mesh")
        assert tab.evaluate("_captureExportReview().included.map(i=>i.game_rel)") == ['Fixtures/SK_Body']
        assert 'Mod tray' in tab.locator('#toast-area').inner_text()
        tab.route('**/api/project/asset_selection', lambda route: route.fulfill(json={'ok': True}))
        with tab.expect_request('**/api/project/asset_selection') as request:
            tab.locator('#sidebar-list [data-token="map"] .sb-check').click()
        assert set(request.value.post_data_json['selected']) == {'Fixtures/SK_Body', 'Textures/T_Body'}
        assert len(tab.evaluate("_captureExportReview().included")) == 2
        checks.append('Blender explains the unticked textures and Review mod includes only the mesh until the texture is selected')
        checks.append('The Blender project texture preference persists across reload; off opens with packed textures and no import confirmation, while on retains project texture copies')

        tab.evaluate("replaceTextureFromFile(new File(['#?RADIANCE\\nfixture'], 'Reflection.hdr', {type:''}), 'Fixtures/T_Cube')")
        assert replacements and b'Reflection.hdr' in replacements[-1]
        assert b'#?RADIANCE' in replacements[-1]
        tab.wait_for_function('document.body.textContent.includes("HDR cubemap replaced")')

        with tab.expect_response('**/api/replace_texture'):
            tab.evaluate("replaceTextureFromFile(new File(['exr-fixture'], 'Reflection.EXR', {type:''}), 'Fixtures/T_Cube')")
        assert b'Reflection.EXR' in replacements[-1] and b'exr-fixture' in replacements[-1]
        checks.append('An EXR panorama with no browser MIME type reaches texture replacement unchanged')
        checks.append('A Radiance file with no browser MIME type reaches texture replacement unchanged and returns HDR-specific preview feedback')

        tab.evaluate("""() => {
          matEditor={game_rel:'Fixtures/MI_Body',textures:{Reflection:'Fixtures/T_Cube'},textureClasses:{Reflection:'TextureCube'},custom:{}};
          const host=document.createElement('section');host.id='hdr-picker-fixture';
          host.style.cssText='position:fixed;inset:40px;z-index:9999;background:var(--bg2);padding:20px;overflow:auto';
          host.innerHTML=_matTexturesHtml(matEditor,new Map());document.body.append(host);
        }""")
        button = tab.locator('#hdr-picker-fixture').get_by_role('button', name='Use my HDR cubemap…')
        with tab.expect_file_chooser() as chooser:
            button.click()
        assert chooser.value.element.get_attribute('accept') == '.hdr,.exr,.dds'
        assert 'all six faces and HDR values' in tab.locator('#hdr-picker-fixture').inner_text()
        tab.screenshot(path=str(report/'hdr-material-picker.png'), animations='disabled')
        tab.evaluate("document.getElementById('hdr-picker-fixture').remove();matEditor=null")
        checks.append('TextureCube material slots offer HDR/EXR/DDS selection with an explicit six-face and HDR preview explanation')
        assert not errors, errors
    finally:
        tab.evaluate('args=>{if(args.saved===null)localStorage.removeItem(args.key);else localStorage.setItem(args.key,args.saved);}', {'key': key, 'saved': saved})
        tab.close()
