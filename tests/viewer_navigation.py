# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Use the same visible rail controls as someone working in Model Studio."""
from playwright.sync_api import expect


def open_model_tool(page, tool):
    rail = page.locator('#viewport-tools')
    rail.wait_for()
    if tool in ('material', 'parts', 'textures', 'all'):
        panel = page.locator('#viewport-box')
        if panel.get_attribute('data-studio-pane') == tool:
            return
        if tool == 'all':
            open_model_tool(page, 'model')
            rail.locator('#viewport-panels').click()
        else:
            rail.locator(f'[data-studio-open="{tool}"]').click()
        expect(panel).to_have_attribute('data-studio-pane', tool)
        return
    menu = rail.locator(f'#viewport-{tool}-menu')
    if not menu.evaluate('node => node.open'):
        menu.locator(':scope > summary').click()
    expect(menu.locator(':scope > .viewer-tool')).to_be_visible()

def open_editor_tool(page, tool, overlay='material'):
    trigger = page.locator(f'#{overlay}-overlay .viewer-rail [data-tool="{tool}"]')
    expect(trigger).to_be_visible()
    if trigger.get_attribute('aria-expanded') != 'true':
        trigger.click()
    expect(trigger).to_have_attribute('aria-expanded', 'true')


def open_edit_menu(page):
    menu = page.locator('.technical-editor:visible .editor-history')
    if not menu.evaluate('el => el.open'):
        menu.locator('summary').click()
    return menu
