# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Check asset names at the DOM boundary using harmless formatting characters."""


def check_metadata(context, url, checks):
    page = context.new_page()
    label = 'Test & "metal" <em>foil</em>'
    try:
        page.route('**/api/content_mounts', lambda route: route.fulfill(json={
            'ok': True, 'mounts': [{'mount': label, 'assets': 3}], 'has_lq': True,
        }))
        page.route('**/api/browse*', lambda route: route.fulfill(json=[
            dict(type='folder', name='Sample', rel_path='Sample', label=label, count=1),
        ]))
        page.goto(url)
        page.wait_for_selector('#grid-area .card, #grid-area .folder-card')
        assert page.locator('#grid-area').get_by_text(label, exact=True).count()
        assert page.locator('#grid-area em').count() == 0
        page.evaluate('loadContentMounts()')
        assert page.locator('#setup-mounts b').first.text_content() == label
        page.evaluate("""label => {
            vfxEditor = {kind:'mpc', vectors:[{name:label, rgba:[1,1,1,1], inten:1}],
                         scalars:[{name:label, value:2}]};
            renderVfxEditor();
        }""", label)
        labels = page.locator('#vfx-body label[title]')
        assert labels.all_text_contents() == [label, label]
        assert labels.evaluate_all('nodes => nodes.map(n => n.title)') == [label, label]
        page.evaluate("""label => {
            window.AtelierMotionboard = null;
            vfxEditor = {kind:'niagara', groups:[{kind:'scalar', label, channels:1,
                         stops:[[1]], export_indices:[0]}]};
            renderVfxEditor();
        }""", label)
        assert label in page.locator('#vfx-body .mat-section').first.text_content()
        assert page.locator('#vfx-body em, #setup-mounts em').count() == 0
        checks.append('Catalogue, mount, parameter and Niagara labels render as literal text')
    finally:
        page.close()
