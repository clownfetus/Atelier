# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Editor controls and texture inspection with controlled save and image responses."""
from pathlib import Path
from viewer_navigation import open_edit_menu, open_editor_tool
from urllib.parse import parse_qs, urlsplit

from PIL import Image


def _curve_history(tab):
    original = {'R': [{'time': 0, 'value': 1, 'interp': 'RCIM_Linear'}]}
    saves = []
    tab.route('**/api/curve_params?*', lambda route: route.fulfill(json={'ok': True, 'channels': original}))
    tab.route('**/api/curve_save', lambda route: saves.append(route))
    tab.route('**/api/curve_reset', lambda route: route.fulfill(json={'ok': True, 'channels': original}))
    tab.evaluate("openCurveEditor({name:'Curve fixture',game_rel:'Fixture/Curve'})")
    value = tab.locator('#curve-body input[data-curve-field="value"]').first
    value.fill('2')
    tab.locator('#curve-save').click()
    tab.wait_for_function("document.getElementById('curve-status').textContent==='Saving…'")
    assert saves and saves[0].request.post_data_json['edits']['R'][0]['value'] == 2, 'Unexpected pending curve save'
    try:
        value.press('Control+z')
        assert value.input_value() == '2', 'Undo changed the curve while its save was in flight'
        value.fill('3')
    finally:
        saves.pop().fulfill(json={'ok': True})
    tab.wait_for_function("document.getElementById('curve-status').textContent.includes('Submitted edits saved')")
    open_edit_menu(tab).locator('#curve-undo').click()
    assert value.input_value() == '2', 'Undo did not return to the acknowledged save'
    assert not tab.evaluate('_curveDirty()'), 'Undo to the saved curve is still marked dirty'
    open_edit_menu(tab).locator('#curve-redo').click()
    assert value.input_value() == '3' and tab.evaluate('_curveDirty()'), 'Redo did not restore the newer change'
    tab.locator('#curve-close').click()
    tab.locator('#atelier-confirm-cancel').click()
    assert value.input_value() == '3', 'Cancel changed the curve draft'
    open_edit_menu(tab).locator('#curve-reset').click()
    tab.locator('#atelier-confirm-ok').click()
    tab.wait_for_function("document.getElementById('curve-status').textContent === 'Reset to vanilla.'")
    assert value.input_value() == '1', 'Reset did not restore the original curve'
    assert tab.locator('#curve-undo').is_disabled() and tab.locator('#curve-redo').is_disabled(), 'Reset retained old undo history'
    add_key = tab.locator('#curve-body').get_by_role('button', name='Add key', exact=True).first
    add_key.click()
    add_key.click()
    open_edit_menu(tab).locator('#curve-undo').click()
    assert tab.locator('#curve-body input[data-curve-field="value"]').count() == 2, 'Separate add-key clicks coalesced'


def _material_history(tab):
    def params(value):
        return {'ok': True, 'colors': [{'name': 'Tint', 'rgba': value}], 'scalars': []}

    tab.route('**/api/material_params?*', lambda route: route.fulfill(json=params([.25, .5, .75, .5])))
    tab.route('**/api/material_original?*', lambda route: route.fulfill(json=params([1, 1, 1, 1])))
    tab.route('**/api/dye_info?*', lambda route: route.fulfill(json={'dyeable': False}))
    tab.evaluate("openMaterialEditor({name:'Material fixture',game_rel:'Fixture/Material'})")
    open_editor_tool(tab, 'find')
    tab.get_by_role('button', name='Game original', exact=True).click()
    tab.locator('#matrow0 .mat-restore').click()
    assert tab.locator('#mat-undo').is_enabled(), 'Material Use value bypassed Undo'
    open_edit_menu(tab).locator('#mat-undo').click()
    assert not tab.evaluate('materialDirtyCount()')
    assert tab.locator('#matwell0').evaluate("node => node.classList.contains('is-split')")
    open_edit_menu(tab).locator('#mat-redo').click()
    assert tab.evaluate('materialDirtyCount()') == 1


def _mpc_history(tab):
    tab.route('**/api/vfx_params?*', lambda route: route.fulfill(json={
        'ok': True, 'kind': 'mpc', 'scalars': [{'name': 'Roughness', 'value': .35}],
        'vectors': [{'name': 'Tint', 'rgba': [.25, .5, .75, 1]}],
    }))
    tab.evaluate("openVfxEditor({name:'MPC fixture',game_rel:'Fixture/MPC'})")
    open_editor_tool(tab, 'values', 'vfx')
    value = tab.locator('#mpcsn0')
    value.fill('.75')
    assert tab.locator('#vfx-undo').is_enabled(), 'MPC scalar edits bypassed Undo'
    value.press('Control+z')
    assert value.input_value() == '0.35' and not tab.evaluate('_vfxDirty()')
    open_edit_menu(tab).locator('#vfx-redo').click()
    assert value.input_value() == '0.75' and tab.evaluate('_vfxDirty()')


def hold_choice_motion(tab):
    # Hold tiny detents at their midpoint without freezing image loads, camera or app timers.
    tab.emulate_media(reduced_motion='no-preference')
    tab.evaluate("""() => {
      const control = document.getElementById('settings-motion');
      control.value = 'full'; control.dispatchEvent(new Event('change'));
      const animate = Element.prototype.animate;
      window.__choices = [];
      window.__resumeChoices = () => { Element.prototype.animate = animate; };
      Element.prototype.animate = function(frames, options) {
        const animation = animate.call(this, frames, options);
        if (options?.id?.startsWith('atelier-choice-')) {
          animation.pause(); animation.currentTime = 60;
          __choices.push(animation);
        }
        return animation;
      };
    }""")


def assert_choice_motion(tab, selector, pseudo='::after'):
    actual = tab.evaluate("""selector => __choices.map(a => [a.effect.target.matches(selector),
      a.effect.pseudoElement, a.effect.getTiming().duration, a.effect.getKeyframes().map(f => f.scale)])""", selector)
    assert len(actual) == 1 and actual[0][:3] == [True, pseudo, 120], (selector, actual)
    assert actual[0][3][0] != actual[0][3][-1] == '1', actual


def _texture_inspector(tab):
    from atelier import config

    asset = 'Fixture/Texture'
    edited = Image.new('RGBA', (512, 1024), (0, 255, 0, 255))
    edited.paste((215, 62, 17, 0), (0, 768, 512, 1024))
    original = Image.new('RGBA', (512, 1024), (255, 0, 0, 255))
    for image, directory in [(edited, config.project_dir('Smoke A')), (original, config.CACHE_3DVIEW)]:
        path = Path(config.project_base(asset, directory) + '.png')
        path.parent.mkdir(parents=True, exist_ok=True)
        image.save(path, 'PNG')

    tab.evaluate("asset=>previewLibraryCard({type:'asset',file_type:'texture',imported:true,label:'Texture fixture',game_rel:asset})", asset)
    dialog = tab.locator('#library-preview')
    compare = dialog.locator('#library-preview-compare-group > summary')
    view = dialog.locator('#library-preview-view > summary')
    channels = dialog.locator('#library-preview-channels > summary')
    compare.click()
    hold_choice_motion(tab)
    dialog.get_by_role('button', name='Compare', exact=True).click()
    wipe = dialog.get_by_role('slider', name='Original and edited split')
    wipe.wait_for()
    assert_choice_motion(tab, '.lp-wipe-line')
    assert not dialog.locator('#library-preview-frame').evaluate(
        "el => el.getAnimations({subtree:true}).some(a => a.effect.target.matches('canvas,img'))")
    wipe.evaluate("el=>{el.value=25;el.dispatchEvent(new Event('input',{bubbles:true}));}")
    assert tab.evaluate("__choices[0].playState === 'idle'"), 'Dragging should cancel the before/after pin'
    width = wipe.bounding_box()['width']
    image = dialog.locator('#library-preview-edited img').bounding_box()
    assert abs(width - image['width']) < 1 and abs(width * 2 - image['height']) < 2, (width, image)
    picture = wipe.bounding_box()
    tab.mouse.move(picture['x'] + width * .1, picture['y'] + picture['height'] * .5)
    dialog.locator('#library-preview-pixel').get_by_text('#FF0000', exact=False).wait_for()
    tab.mouse.move(picture['x'] + width * .9, picture['y'] + picture['height'] * .5)
    dialog.locator('#library-preview-pixel').get_by_text('#00FF00', exact=False).wait_for()
    view.click()
    dialog.get_by_role('button', name='200%').click()
    assert wipe.bounding_box()['width'] == 1024
    stage = dialog.locator('.library-preview-stage')
    assert stage.evaluate('el => {el.scrollLeft=100;el.scrollTop=100;return el.scrollLeft>0 && el.scrollTop>0;}')
    pan = stage.evaluate('el => [el.scrollLeft,el.scrollTop]')
    channels.click()
    dialog.get_by_role('button', name='Red', exact=True).click()
    dialog.locator('#library-preview-canvas').wait_for()
    assert stage.evaluate('el => [el.scrollLeft,el.scrollTop]') == pan
    assert wipe.input_value() == '25'
    assert tab.evaluate("__choices.length === 1"), 'Changing channel replayed the pin'
    tab.evaluate('AtelierLibraryTools.closePreview()')
    tab.evaluate("""() => {
      const control = document.getElementById('settings-motion');
      control.value = 'off'; control.dispatchEvent(new Event('change'));
    }""")
    dialog.wait_for(state='hidden')
    tab.evaluate("asset=>previewLibraryCard({type:'asset',file_type:'texture',imported:true,label:'Texture fixture',game_rel:asset})", asset)
    compare.click()
    dialog.get_by_role('button', name='Compare', exact=True).click()
    wipe.wait_for()
    assert wipe.bounding_box()['width'] == 1024 and wipe.input_value() == '25'
    assert tab.evaluate("__choices.length === 1"), 'Off animated the comparison'
    from studio_drag_probe import drag_probe
    wipe.press('0')
    assert wipe.input_value() == '50'
    wipe.press('c')
    assert not wipe.is_visible()
    dialog.get_by_role('button', name='Edited', exact=True).press('c')
    wipe.wait_for()
    assert wipe.input_value() == '50'
    assert stage.evaluate('el => [el.scrollLeft,el.scrollTop]') == pan
    view.click()
    dialog.get_by_role('button', name='Fit', exact=True).click()
    drag_probe(tab, wipe, 'library-split')
    compare.click()
    dialog.get_by_role('button', name='Edited', exact=True).click()
    view.click()
    dialog.get_by_role('button', name='Fit', exact=True).click()
    channels.click()
    dialog.get_by_role('button', name='Red', exact=True).click()
    canvas = dialog.locator('#library-preview-canvas')
    canvas.wait_for()
    assert canvas.evaluate("el => [...el.getContext('2d').getImageData(30,900,1,1).data]") == [215, 215, 215, 255]
    picture = canvas.bounding_box()
    tab.mouse.move(picture['x'] + picture['width'] * .2, picture['y'] + picture['height'] * .9)
    assert '#D73E11 · A 0' in dialog.locator('#library-preview-pixel').inner_text()



def _hud_frame_and_external_texture_save(tab):
    from atelier import config

    asset = 'UI/Textures/T_AbilityIcon_HotReload'
    original = Path(config.project_base(asset, config.CACHE_3DVIEW) + '.png')
    original.parent.mkdir(parents=True, exist_ok=True)
    Image.new('RGB', (128, 128), (255, 0, 0)).save(original)
    tab.evaluate("path => previewLibraryCard({type:'asset',file_type:'texture',label:'Ability icon',game_rel:path})", asset)
    dialog = tab.locator('#library-preview')
    edited = dialog.locator('#library-preview-edited img')
    edited.wait_for()
    dialog.locator('#library-preview-view > summary').click()
    hud = dialog.get_by_role('button', name='HUD frame', exact=True)
    overlay = dialog.locator('#library-preview-hud-overlay')
    preset = dialog.get_by_label('HUD frame preset')
    hud.click()
    overlay.wait_for()
    assert preset.input_value() == 'ability'
    preset.select_option('crosshair')
    assert overlay.get_attribute('data-preset') == 'crosshair'
    hud.click()
    overlay.wait_for(state='hidden')
    caption = dialog.locator('#library-preview-caption')
    assert caption.inner_text() == 'Original game texture'

    target = Path(config.project_base(asset, config.project_dir('Smoke A')) + '.png')
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix('.png.tmp')
    Image.new('RGB', (128, 128), (0, 255, 0)).save(temp, format='PNG')
    with tab.expect_response(lambda response: '/api/preview?' in response.url
                             and parse_qs(urlsplit(response.url).query).get('game_rel') == [asset]):
        temp.replace(target)
    tab.wait_for_function("""() => {
        const preview = document.querySelector('#library-preview-edited img');
        return preview.complete && preview.naturalWidth > 0 && preview.src.includes('_t=');
    }""")
    assert caption.inner_text() == 'Edited texture · updated live', caption.inner_text()
    source = edited.get_attribute('src')
    tab.evaluate("""game_rel => window.dispatchEvent(new CustomEvent('atelier:asset-updated', {
        detail:{game_rel, project:'Smoke B', ver:'late-project'},
    }))""", asset)
    assert edited.get_attribute('src') == source

    hud.click()
    overlay.wait_for()
    hud.click()
    overlay.wait_for(state='hidden')
    assert caption.inner_text() == 'Edited texture · updated live', caption.inner_text()


def _project_palette(tab):
    tab.route('**/api/project/palette', lambda route: route.fulfill(
        status=500, json={'ok': False, 'error': 'Write failed'}) if route.request.method == 'POST'
        else route.fulfill(json={'ok': True, 'palette': ['#00aabb', '#dd5522']}))
    tab.route('**/api/material_params?*', lambda route: route.fulfill(json={
        'ok': True, 'colors': [{'name': 'Tint', 'rgba': [1, 1, 1, 1]}], 'scalars': [],
    }))
    tab.route('**/api/dye_info?*', lambda route: route.fulfill(json={'dyeable': False}))
    tab.evaluate("openMaterialEditor({name:'Material fixture',game_rel:'Fixture/Palette'})")
    tab.locator('[data-mat-group=Palette] > summary').click()
    palette = tab.locator('#mat-project-palette')
    palette.get_by_role('button', name='Apply colour #00AABB').wait_for()
    with tab.expect_response(lambda response: response.request.method == 'POST' and '/api/project/palette' in response.url):
        palette.get_by_role('button', name='Save colour', exact=False).click()
    assert palette.get_by_role('button', name='Apply colour #FFFFFF').count() == 0, 'A failed palette write appeared saved'
    assert palette.get_by_role('button', name='Apply colour #00AABB').is_visible()
    palette.get_by_role('button', name='Save colour', exact=False).wait_for()
    hold_choice_motion(tab)
    primary = palette.get_by_role('button', name='Apply colour #00AABB')
    neighbour = palette.get_by_role('button', name='Apply colour #DD5522')
    selected = palette.locator('.project-palette-chip[aria-pressed=true]')
    primary.focus()
    # Finish the editor entrance before isolating the swatch gesture itself.
    neighbour.element_handle().wait_for_element_state('stable')
    before = neighbour.bounding_box()
    tab.keyboard.press('Space')
    assert tab.locator('#matsw0').input_value() == '#00aabb'
    assert_choice_motion(tab, '.project-palette-chip', '::before')
    assert primary.evaluate("""el => el.matches(':focus-visible') && getComputedStyle(el).outlineStyle !== 'none'
        && getComputedStyle(el, '::before').borderStyle === 'solid'"""), 'Keyboard ring was replaced by the swatch cue'
    assert selected.count() == 1 and primary.get_attribute('aria-pressed') == 'true'
    after = neighbour.bounding_box()
    assert after == before, f'Applying a colour moved the adjacent palette chip: {before} → {after}'
    assert not tab.locator('.is-colour-transfer,.is-transfer-pop,.is-colour-traced,.swatch-wipe').count()
    neighbour.click()
    assert tab.evaluate("__choices.length === 2 && __choices[0].playState === 'idle'")
    assert selected.count() == 1 and neighbour.get_attribute('aria-pressed') == 'true'
    tab.evaluate("matInten(0, 1.4, true); matInten(0, 1.5, true); matColor(0,'#ffffff')")
    assert tab.evaluate("__choices.length === 2 && __choices[1].playState === 'idle'")
    assert not selected.count(), 'The pin followed an obsolete colour after a direct edit'
    assert not tab.locator('.is-colour-traced,.swatch-wipe').count()
    tab.evaluate("""() => {
      const control = document.getElementById('settings-motion');
      control.value = 'off'; control.dispatchEvent(new Event('change'));
    }""")
    primary.click()
    assert selected.count() == 1 and primary.get_attribute('aria-pressed') == 'true'
    palette.get_by_role('button', name='Harmonies', exact=True).click()
    harmony = palette.locator('.project-palette-harmony-chips button').first
    harmony.focus()
    tab.keyboard.press('Enter')
    assert harmony.evaluate("el => el.matches(':focus-visible') && el.getAttribute('aria-pressed') === 'true'")
    assert tab.locator('#matsw0').input_value() == harmony.get_attribute('data-hex')
    assert selected.count() == 1 and tab.evaluate("__choices.length === 2"), 'Off replayed the swatch detent'



def _tray_keeps_the_saved_texture(tab):
    from atelier import config

    asset = 'Fixture/TrayTexture'
    a = Path(config.project_base(asset, config.project_dir('Smoke A')) + '.png')
    b = Path(config.project_base(asset, config.project_dir('Smoke B')) + '.png')
    for path, color in ((a, 'red'), (b, 'blue')):
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new('RGB', (2, 2), color).save(path)

    # Emulate an already cached, unversioned original response. Versioned
    # requests go to the real project PNG endpoint.
    def preview(route):
        query = parse_qs(urlsplit(route.request.url).query)
        if query.get('game_rel') == [asset] and not query.get('_t'):
            from io import BytesIO
            out = BytesIO()
            Image.new('RGB', (2, 2), 'red').save(out, 'PNG')
            return route.fulfill(body=out.getvalue(), content_type='image/png')
        return route.continue_()

    tab.route('**/api/preview?*', preview)
    row = tab.locator(f'.sb-item[data-game-rel="{asset}"]')
    tile = row.locator('.sb-thumb img:not(.image-swap)')

    def assert_pixel(locator, color):
        locator.evaluate('img => img.decode()')
        actual = locator.evaluate("""img => {
            const canvas = document.createElement('canvas');
            const ctx = canvas.getContext('2d');
            ctx.drawImage(img, 0, 0);
            return [...ctx.getImageData(0, 0, 1, 1).data];
        }""")
        assert actual == color, (actual, color, locator.get_attribute('src'))

    tab.evaluate('loadSidebar()')
    assert_pixel(tile, [255, 0, 0, 255])
    Image.new('RGB', (2, 2), 'lime').save(a)
    expected_a, expected_b = a.read_bytes(), b.read_bytes()
    tab.evaluate("""({asset,ver}) => handleSSE({
        file_changed: true, game_rel: asset, token: sidebarData[Object.keys(sidebarData).find(
            key => sidebarData[key].game_rel === asset)].token, ver, project: 'Smoke A'
    })""", {'asset': asset, 'ver': str(a.stat().st_mtime_ns)})
    assert_pixel(tile, [0, 255, 0, 255])
    for _ in range(2):
        row.locator('.sb-check').evaluate('el => el.click()')
        assert_pixel(tile, [0, 255, 0, 255])
    tab.evaluate('loadSidebar()')
    assert_pixel(tile, [0, 255, 0, 255])
    tab.evaluate("""asset => {
        const row = document.querySelector('.sb-item[data-game-rel="'+asset+'"]');
        _showTrayPeek(row, sidebarData[row.dataset.token]);
    }""", asset)
    assert_pixel(tab.locator('.tray-peek-media img'), [0, 255, 0, 255])
    try:
        tab.evaluate("async () => { await _selectProject('Smoke B'); await loadSidebar(); }")
        assert_pixel(tile, [0, 0, 255, 255])
        assert (a.read_bytes(), b.read_bytes()) == (expected_a, expected_b)
    finally:
        tab.evaluate("async () => { await _selectProject('Smoke A'); await loadSidebar(); }")


def run_editor_improvements_checks(context, url, checks):
    from lifecycle_browser_checks import check_technical_editors
    check_technical_editors(context, url, checks)
    failures = []
    for scenario, description in (
        (_curve_history, 'Curve history tracks the latest save, protects in-flight saves and clears on reset'),
        (_material_history, 'Applying a material reference value can be undone and redone'),
        (_mpc_history, 'MPC parameters support undo and redo'),
        (_texture_inspector, 'Texture wipe aligns with the image, samples either side and supports scrollable 200% zoom'),
        (_hud_frame_and_external_texture_save, 'HUD frame presets toggle cleanly and a real external save stays in the correct texture and project'),
        (_tray_keeps_the_saved_texture, 'The Mod tray keeps edited pixels after deselect, reselect and refresh, and scopes them to the active project'),
        (_project_palette, 'Palette write failure stays honest; one chosen outline follows keyboard picks, not scrubs or Off'),
    ):
        tab = context.new_page()
        errors = []
        tab.on('pageerror', lambda error: errors.append(str(error)))
        try:
            tab.goto(url)
            tab.wait_for_function("window.atelierProject?.()==='Smoke A'")
            scenario(tab)
            assert not errors, errors
            checks.append(description)
        except AssertionError as error:
            failures.append(f'{scenario.__name__}: {error}')
        finally:
            tab.close()
    assert not failures, '\n' + '\n'.join(failures)
