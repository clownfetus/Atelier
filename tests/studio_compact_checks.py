# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Zoomed standalone Studio: real Library entry, renderer, draft and keyboard route.

python tests/studio_compact_checks.py --report-dir <new directory>
"""
import argparse
from pathlib import Path

from playwright.sync_api import expect

from studio_continuity_checks import MANNEQUIN, start, studio


def check(context, url, report):
    errors, writes = [], []
    page = start(context, url, MANNEQUIN, errors)

    def materials(route):
        result = {}
        for mesh in route.request.post_data_json['meshes']:
            for slot in mesh['slots']:
                result[slot['key']] = dict(
                    game_rel='Materials/' + slot['name'], mesh_game_rel=mesh['game_rel'],
                    slot_name=slot['name'], slot_index=slot['material_index'], mapping_via='imports',
                    colors=[{'name': 'BaseTint', 'rgba': [.1, .3, .65, 1]}], scalars=[], textures={})
        route.fulfill(json={'ok': True, 'materials': result})

    page.route('**/api/skin_materials', materials)
    page.route('**/api/assembly_references', lambda r: r.fulfill(json={'ok': True, 'effects': []}))
    page.route('**/api/material_original?*', lambda r: r.fulfill(json={'ok': True, 'colors': [], 'textures': {}}))
    page.route('**/api/dye_info?*', lambda r: r.fulfill(json={'dyeable': False}))
    def unexpected_save(route):
        writes.append(route.request.post_data)
        route.abort()

    page.route('**/api/material_save', unexpected_save)
    page.emulate_media(reduced_motion='reduce')
    opener = page.locator('.roster-skin').first
    opener.press('Enter')
    canvas = page.locator('#viewport-canvas')
    expect(canvas).to_have_attribute('aria-busy', 'false')
    colours = page.locator('[data-studio-open="material"]')
    colours.click()
    page.locator('#assembly-material-browse').click()
    page.locator('.vp-material-select').first.click()
    colour = page.locator('#viewport-material-editor .vp-hex').first
    colour.fill('#70459B')
    colour.press('Tab')
    save = page.locator('#viewport-mat-save')
    expect(save).to_be_enabled()
    panels = page.locator('#viewport-panels')
    close = page.locator('#viewport-close')
    before = page.evaluate('__assembly.state()')
    colours.click()
    for width, height, theme, minimum in ((536, 281, 'light', 150), (429, 225, 'dark', 100)):
        page.locator('#settings-theme').select_option(theme, force=True)
        page.set_viewport_size({'width': width, 'height': height})
        expect(panels).to_have_attribute('aria-expanded', 'false')
        expect(page.locator('#viewport-settings-menu > summary')).to_have_text('View')
        expect(close).to_be_in_viewport(ratio=.99)
        close.click(trial=True)
        expect(save).to_be_enabled()
        expect(page.locator('#viewport-fit')).to_be_hidden()
        expect(canvas).to_be_in_viewport(ratio=.99)
        assert page.locator('#viewport-title').bounding_box()['width'] >= 60
        stage = canvas.bounding_box()
        rail = page.locator('#viewport-tools').bounding_box()
        assert stage['height'] >= minimum and stage['width'] >= width - rail['width'] - 12, stage
        canvas.click(trial=True)
        page.screenshot(path=str(report / f'studio-{width}.png'))
        for menu, first in (('settings', 'edited'), ('capture', 'saved-looks')):
            trigger = page.locator(f'#viewport-{menu}-menu > summary')
            trigger.press('Enter')
            page.keyboard.press('Tab')
            expect(page.locator('#viewport-' + first)).to_be_focused()
            expect(page.locator('#viewport-' + first)).to_be_in_viewport(ratio=.99)
            page.keyboard.press('Escape')
            expect(trigger).to_be_focused()
        colours.press('Enter')
        expect(canvas).not_to_be_visible()
        colour.click()
        expect(colour).to_have_value('#70459B')
        page.keyboard.press('Escape')
        expect(colours).to_be_focused()
        expect(canvas).to_be_visible()
        # Success adds a real View output button. Long costume names must
        # not take a second row away from the working area at high zoom.
        capture = page.locator('#viewport-capture-menu > summary')
        capture.press('Enter')
        with page.expect_download() as poster:
            page.locator('#viewport-poster').press('Enter')
        assert poster.value.suggested_filename.endswith('.png')
        status = page.locator('#viewport-status')
        expect(status).to_contain_text('Download requested')
        expect(capture).to_be_focused()
        output = status.get_by_role('button', name='View output')
        expect(output).to_be_in_viewport(ratio=.99)
        output.click(trial=True)
        assert status.evaluate('node => node.scrollHeight <= node.clientHeight && node.scrollWidth <= node.clientWidth')
        assert canvas.bounding_box() == stage, (stage, canvas.bounding_box())
        page.screenshot(path=str(report / f'studio-output-{width}.png'))
        print(f'PASS {theme} {width}x{height}: {stage} Close {close.bounding_box()}', flush=True)

    close.click()
    page.get_by_role('button', name='Cancel', exact=True).click()
    expect(save).to_be_enabled()
    page.set_viewport_size({'width': 1024, 'height': 768})
    if colours.get_attribute('aria-expanded') == 'false':
        colours.click()
    expect(colours).to_have_attribute('aria-expanded', 'true')
    expect(page.locator('#viewport-settings-menu > summary')).to_have_text('View')
    expect(colour).to_be_visible()
    expect(colour).to_have_value('#70459B')
    after = page.evaluate('__assembly.state()')
    for key in ('selected', 'project', 'decodes', 'mesh'):
        assert before[key] == after[key], (key, before, after)
    page.locator('.vp-revert-material').click()
    expect(save).to_be_disabled()
    close.press('Enter')
    expect(opener).to_be_focused()
    # A second open at high zoom must not inherit the desktop panel state.
    page.set_viewport_size({'width': 429, 'height': 225})
    opener.press('Enter')
    expect(canvas).to_have_attribute('aria-busy', 'false')
    expect(panels).to_have_attribute('aria-expanded', 'false')
    expect(canvas).to_be_visible()
    close.click()
    expect(opener).to_be_focused()

    # Mounting the very same live nodes in Workspace must return ownership
    # to the embedded layout, even while the window is still short.
    page.set_viewport_size({'width': 1024, 'height': 768})
    page.locator('#page-workspace').click()
    page.locator('.workspace-costume').first.click()
    expect(canvas).to_have_attribute('aria-busy', 'false')
    page.set_viewport_size({'width': 429, 'height': 225})
    expect(page.locator('#viewport-compact-bar')).to_be_hidden()
    expect(page.locator('#workspace #viewport-workarea #viewport-tools')).to_have_count(1)
    expect(page.locator('#workspace #viewport-model-menu #viewport-inspector-mode')).to_have_count(1)
    page.set_viewport_size({'width': 1024, 'height': 768})
    page.locator('#viewport-model-menu > summary').click()
    page.locator('#viewport-inspector-mode').scroll_into_view_if_needed()
    expect(page.locator('#viewport-inspector-mode')).to_be_in_viewport()
    assert not writes and not errors, (writes, errors)
    page.close()
    print('PASS Studio retained its draft, model and decoded mesh and returned to the Library opener.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report-dir', type=Path, required=True)
    output = parser.parse_args().report_dir
    output.mkdir(exist_ok=True, parents=True)
    with studio() as (browser, address):
        check(browser, address, output)
