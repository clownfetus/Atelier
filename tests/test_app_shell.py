# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Regressions for keyboard navigation and standalone frontend bundling."""
from pathlib import Path
import re
import sys
import tempfile
import unittest
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
GUI = ROOT / 'gui'
sys.path.insert(0, str(ROOT))

from scripts import bundle_frontend


class AppShellBrowserTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        playwright = sync_playwright().start()
        cls.addClassCleanup(playwright.stop)
        cls.browser = playwright.chromium.launch()
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        self.page = self.browser.new_page()
        self.addCleanup(self.page.close)

    def script(self, filename):
        self.page.add_script_tag(path=GUI / filename)

    def test_menu_and_palette_icons_are_available_offline(self):
        self.script('vendor/material-symbols/symbols.js')
        self.script('icons.js')
        names = set()
        for source in ('app.js', 'command-palette.js', 'context-menu-texopts.js'):
            text = (GUI / source).read_text(encoding='utf-8')
            names.update(re.findall(r'''(?:data-lucide=|\bicon:\s*)["']([a-z0-9-]+)["']''', text))
        self.assertIn('folder-search', names)
        self.assertEqual(self.page.evaluate(
            'names => names.filter(name => !AtelierIcons.hasSymbol(name))', sorted(names)), [])

    def test_command_palette_enter_runs_the_focused_result(self):
        self.page.set_content('''
            <style>.overlay:not(.active) { display: none }</style>
            <button id="page-library" onclick="document.body.dataset.command = 'library'">Library</button>
            <button id="page-workspace" onclick="document.body.dataset.command = 'workspace'">Workspace</button>
        ''')
        self.script('modal-trap.js')
        self.script('command-palette.js')
        self.page.locator('#page-library').focus()
        self.page.keyboard.press('Control+k')
        self.page.keyboard.press('Tab')
        self.page.keyboard.press('Tab')
        expect(self.page.get_by_role('option', name='Open Recolour costume workspace')).to_be_focused()
        self.page.keyboard.press('Enter')
        self.assertEqual(self.page.locator('body').get_attribute('data-command'), 'workspace')
        expect(self.page.locator('#page-library')).to_be_focused()

    def test_focus_search_uses_the_current_workspace(self):
        self.page.set_content('''
            <style>.overlay:not(.active) { display: none }</style>
            <body data-page="workspace">
              <input id="search-input" hidden>
              <section id="workspace-choice"><input id="workspace-search"></section>
              <div class="overlay mounted active" id="viewport-overlay"><input id="viewport-material-search"></div>
            </body>
        ''')
        self.script('command-palette.js')
        for target in ('#workspace-search', '#viewport-material-search'):
            with self.subTest(target=target):
                self.page.locator('#workspace-choice').evaluate('(choice, target) => { choice.hidden = target !== "#workspace-search" }', target)
                self.page.keyboard.press('Control+k')
                self.page.locator('#cmd-input').fill('Focus search')
                self.page.keyboard.press('Enter')
                expect(self.page.locator(target)).to_be_focused(timeout=1000)

    def test_focus_search_reveals_collapsed_guided_material_search(self):
        self.page.set_content('''
            <style>.overlay:not(.active) { display: none }</style>
            <body data-page="workspace">
              <section id="workspace-choice" hidden><input id="workspace-search"></section>
              <div class="mounted active" id="viewport-overlay">
                <details id="viewport-guided-advanced">
                  <summary>Advanced</summary>
                  <input id="viewport-material-search" type="search" aria-label="Find a part" value="body">
                </details>
              </div>
            </body>
        ''')
        errors = []
        self.page.on('pageerror', lambda error: errors.append(str(error)))
        self.script('command-palette.js')
        search = self.page.get_by_role('searchbox', name='Find a part', include_hidden=True)
        expect(search).to_be_hidden()
        self.page.keyboard.press('Control+k')
        self.page.locator('#cmd-input').fill('Focus search')
        self.page.keyboard.press('Enter')
        expect(self.page.locator('#viewport-guided-advanced')).to_have_attribute('open', '')
        expect(search).to_be_focused()
        self.assertEqual(search.evaluate('input => [input.selectionStart, input.selectionEnd]'), [0, 4])
        self.assertEqual(errors, [])

    def test_explicit_focus_search_marks_only_its_destination(self):
        self.page.set_content('''
            <style>.overlay:not(.active) { display: none } :root { --acc: #444 }</style>
            <input type="search" id="search-input"><button id="other">Other</button>
        ''')
        self.script('preferences.js')
        self.page.evaluate("window.AtelierNorthStar = {mode: AtelierMotionPolicy.mode}")
        self.script('north-continuity.js')
        self.script('command-palette.js')
        self.page.evaluate("""() => {
            const original = AtelierNorthContinuity.destination;
            window.destinationRuns = [];
            window.AtelierNorthContinuity = {...AtelierNorthContinuity, destination(node) {
                original(node);
                const animation = node.getAnimations().find(a => a.id === 'atelier-destination');
                if (animation) {
                    destinationRuns.push({id:node.id, focused:document.activeElement === node});
                    animation.pause();
                }
            }};
        }""")
        search = self.page.locator('#search-input')
        def focus_search():
            self.page.keyboard.press('Control+k')
            self.page.locator('#cmd-input').fill('Focus search')
            self.page.keyboard.press('Enter')
            expect(search).to_be_focused()
        self.page.emulate_media(reduced_motion='no-preference')
        focus_search()
        self.assertEqual(self.page.evaluate('destinationRuns'),
                         [{'id': 'search-input', 'focused': True}])
        search.press('Tab')
        self.page.wait_for_function("!document.querySelector('#search-input').getAnimations().some(a => a.id === 'atelier-destination')")
        self.page.emulate_media(reduced_motion='reduce')
        focus_search()
        self.page.emulate_media(reduced_motion='no-preference', forced_colors='active')
        focus_search()
        self.assertEqual(self.page.evaluate('destinationRuns.length'), 1)
        self.page.emulate_media(forced_colors='none')
        search.focus()
        self.assertEqual(self.page.evaluate('destinationRuns.length'), 1)

    def test_modal_tab_wrap_skips_negative_tabindex(self):
        self.page.set_content('''
            <button id="background-start">Open</button>
            <div class="overlay active">
              <section role="dialog">
                <button tabindex="-1">Programmatic start</button>
                <button id="first">First</button>
                <button id="last">Last</button>
                <button tabindex="-1">Programmatic end</button>
              </section>
            </div>
            <button id="background-end">Outside</button>
        ''')
        self.script('modal-trap.js')
        self.page.locator('#last').focus()
        self.page.keyboard.press('Tab')
        expect(self.page.locator('#first')).to_be_focused(timeout=1000)
        self.page.keyboard.press('Shift+Tab')
        expect(self.page.locator('#last')).to_be_focused(timeout=1000)

    def test_context_menu_can_handle_tab_while_a_modal_is_open(self):
        self.page.set_content('''
            <div class="overlay active">
              <section role="dialog"><button id="menu-opener">Open menu</button></section>
            </div>
            <div id="ctx-menu" class="active"><button id="menu-option">Menu option</button></div>
            <script>
              document.getElementById('ctx-menu').addEventListener('keydown', event => {
                document.body.dataset.handledTab = String(!event.defaultPrevented);
                event.preventDefault();
                document.getElementById('menu-opener').focus();
                event.currentTarget.classList.remove('active');
              });
            </script>
        ''')
        self.script('modal-trap.js')
        self.page.locator('#menu-option').focus()
        self.page.keyboard.press('Tab')
        self.assertEqual(self.page.locator('body').get_attribute('data-handled-tab'), 'true')
        expect(self.page.locator('#menu-opener')).to_be_focused()

    def test_settings_arrow_navigation_exposes_the_labelled_section(self):
        self.page.set_content('''
            <div id="setup-overlay" class="overlay active">
              <div id="setup-dialog" role="dialog">
                <div id="settings-tabs" role="tablist" aria-label="Settings sections"></div>
                <div class="setup-body">
                  <input aria-label="Theme" data-settings-group="appearance">
                  <input aria-label="Game folder" data-settings-group="paths">
                </div>
              </div>
            </div>
        ''')
        self.page.add_style_tag(path=GUI / 'settings-tabs.css')
        self.script('settings-tabs.js')
        self.page.get_by_role('tab', name='All', exact=True).focus()
        self.page.keyboard.press('ArrowRight')
        self.page.keyboard.press('ArrowRight')
        expect(self.page.get_by_role('tab', name='Paths & keys', selected=True)).to_be_focused()
        panel = self.page.get_by_role('tabpanel', name='Paths & keys')
        expect(panel.get_by_role('textbox', name='Game folder')).to_be_visible(timeout=1000)
        expect(self.page.get_by_role('textbox', name='Theme')).to_be_hidden()

    def test_settings_tabs_fit_on_one_row_in_the_settings_dialog(self):
        # Served from one origin so the stylesheets load the app's own font; a fallback face has other widths.
        shell = '''<!doctype html><meta charset="utf-8">
            <link rel="stylesheet" href="/static/tokens.css">
            <link rel="stylesheet" href="/static/style.css">
            <link rel="stylesheet" href="/static/settings-tabs.css">
            <div id="setup-overlay" class="overlay active">
              <div id="setup-dialog" class="modal setup-modal" role="dialog">
                <div id="settings-tabs" class="settings-tabs" role="tablist" aria-label="Settings sections"></div>
                <div class="setup-body"><input aria-label="Theme" data-settings-group="appearance"></div>
              </div>
            </div>'''

        def serve(route):
            path = urlparse(route.request.url).path
            asset = GUI / path.removeprefix('/static/')
            if path == '/':
                route.fulfill(content_type='text/html', body=shell)
            elif path.startswith('/static/') and asset.is_file():
                route.fulfill(path=asset)
            else:
                route.fulfill(status=404)

        self.page.route('http://atelier.test/**', serve)
        self.page.set_viewport_size({'width': 1440, 'height': 900})
        self.page.goto('http://atelier.test/')
        self.script('settings-tabs.js')
        tabs = self.page.get_by_role('tab')
        self.assertEqual(tabs.count(), 6)
        self.assertTrue(self.page.evaluate(
            "document.fonts.load('500 12px Inter').then(faces => faces.some(face => face.status === 'loaded'))"))
        for paths_error, export_error in ((False, False), (True, False), (False, True), (True, True)):
            self.page.evaluate("""([pathsError, exportError]) => {
                window.AtelierSettingsTabs.setTabError('paths', pathsError);
                window.AtelierSettingsTabs.setTabError('export', exportError);
            }""", [paths_error, export_error])
            for tab in tabs.all():
                with self.subTest(tab=tab.inner_text(), paths_error=paths_error, export_error=export_error):
                    tab.click()
                    rows = self.page.evaluate("""new Set(
                        [...document.querySelectorAll('#settings-tabs [role=tab]')].map(tab => tab.offsetTop)
                    ).size""")
                    self.assertEqual(rows, 1)


    def test_heroes_disclosure_keeps_keyboard_focus_on_first_expansion(self):
        self.page.set_content('<section id="hero-roster"></section>')
        self.page.evaluate('''() => {
            window.fetch = async () => ({
                ok: true,
                json: async () => ({heroes: [{name: 'Magik', path: 'Characters/1029', skins: []}]}),
            });
        }''')
        self.script('roster.js')
        self.page.evaluate('AtelierRoster.show(true, () => {})')
        toggle = self.page.get_by_role('button', name='Heroes', exact=True)
        expect(toggle).to_have_attribute('aria-expanded', 'false')
        toggle.focus()
        self.page.keyboard.press('Space')
        expect(toggle).to_have_attribute('aria-expanded', 'true')
        expect(toggle).to_be_focused(timeout=1000)
        self.page.keyboard.press('Tab')
        expect(self.page.get_by_role('button', name='All', exact=True)).to_be_focused()

    def test_mod_reader_allows_retry_after_rejected_password_and_read(self):
        html = (GUI / 'index.html').read_text(encoding='utf-8')
        overlay_id = html.index('id="mod-open-overlay"')
        start = html.rindex('<div', 0, overlay_id)
        self.page.set_content(html[start:html.index('\n<!--', overlay_id)])
        self.page.evaluate('''() => {
            window.atelierProject = () => 'Project';
            window.atelierFetch = async path => {
                if (path !== '/api/mod_open/pick') throw Error(path);
                return {json: async () => ({ok: true, path: 'mod.zip', locked: true})};
            };
            window.AtelierJobs = {
                run: async (path, {body}) => {
                    if (path !== '/api/mod_open/read') throw Error(path);
                    return JSON.parse(body).unlock === 'incorrect'
                        ? {ok: false, locked: true}
                        : {ok: false, error: 'Could not read the mod archive.'};
                },
            };
        }''')
        self.script('mod-open.js')
        self.page.evaluate('AtelierModOpen.open()')
        picker = self.page.locator('#mod-open-pick')
        password = self.page.locator('#mod-open-password')
        unlock = self.page.locator('#mod-open-unlock')
        picker.click()
        password.fill('incorrect')
        unlock.click()
        expect(self.page.locator('#mod-open-password-what')).to_contain_text('That password')
        expect(unlock).to_be_enabled(timeout=1000)
        expect(picker).to_be_enabled()

        password.fill('correct')
        unlock.click()
        expect(self.page.locator('#mod-open-what')).to_have_text('Could not read the mod archive.')
        expect(picker).to_be_enabled()

    def test_mod_reader_requires_a_package_choice_for_mixed_folders(self):
        html = (GUI / 'index.html').read_text(encoding='utf-8')
        overlay_id = html.index('id="mod-open-overlay"')
        start = html.rindex('<div', 0, overlay_id)
        self.page.set_content(html[start:html.index('\n<!--', overlay_id)])
        self.page.evaluate('''() => {
            window.atelierFetch = async (path, {body}) => {
                if (path !== '/api/mod_open/pick' || !JSON.parse(body).folder) throw Error(path);
                return {json: async () => ({ok: true, path: '/mods/mixed'})};
            };
            window.AtelierJobs = {
                run: async (path, {body}) => {
                    const {selection} = JSON.parse(body);
                    if (!selection) return {ok: true, choices: [
                        {id: 'first', name: 'first.pak'}, {id: 'second', name: 'second.utoc'}
                    ]};
                    if (path !== '/api/mod_open/read' || selection !== 'second') throw Error(path);
                    return {ok: true, mod: {assets: [{id: 'a0', name: 'Selected package asset',
                        kind: 'other', path: '/only-this', references: []}], containers: []}};
                },
            };
        }''')
        self.script('mod-open.js')
        self.page.evaluate('AtelierModOpen.open()')
        self.page.get_by_role('button', name='Choose folder…').click()
        expect(self.page.get_by_role('combobox', name='Package')).to_be_focused()
        expect(self.page.locator('#mod-open-what')).to_have_text('2 packages found')
        self.page.get_by_role('combobox', name='Package').select_option('second')
        self.page.get_by_role('button', name='Open package').click()
        expect(self.page.get_by_text('Selected package asset')).to_be_visible()

    def test_activity_can_reveal_a_replaced_mod_and_its_backup(self):
        self.page.set_content('<div id="topbar"><button id="menu-btn">Menu</button></div>')
        self.page.evaluate('''() => {
            window.atelierProject = () => 'Project';
            window.revealed = [];
            window.atelierFetch = async (path, opts, project) => {
                if (path !== '/api/jobs') {
                    revealed.push([path, opts.method, JSON.parse(opts.body), project]);
                    return {ok: true, json: async () => ({ok: true})};
                }
                return {ok: true, json: async () => ({jobs: [{
                    id: 'repatch-1', kind: 'repatch', project: 'Project', state: 'succeeded',
                    label: 'Repatch mod', result: {ok: true, replacement: {
                        path: 'mods/My Cape.pak', backup: 'assets/repatch-backups/My Cape.zip',
                    }},
                }]})};
            };
        }''')
        self.script('job-tools.js')
        self.page.evaluate("document.dispatchEvent(new Event('DOMContentLoaded'))")
        self.page.get_by_role('button', name='Activity', exact=True).click()
        row = self.page.locator('.job-row')
        row.get_by_role('button', name='Show replaced mod').click(timeout=2000)
        row.get_by_role('button', name='Show backup').click()
        self.assertEqual(self.page.evaluate('revealed'), [
            ['/api/open_export_folder', 'POST', {'job_id': 'repatch-1', 'artifact': 'replacement'}, 'Project'],
            ['/api/open_export_folder', 'POST', {'job_id': 'repatch-1', 'artifact': 'backup'}, 'Project'],
        ])

    def test_activity_resumes_one_poll_after_visibility_changes_during_refresh(self):
        self.page.clock.install()
        self.page.set_content('<div id="topbar"><button id="menu-btn">Menu</button></div>')
        self.page.evaluate('''() => {
            window.atelierProject = () => 'Project';
            window.polls = [];
            window.atelierFetch = path => {
                if (path !== '/api/jobs') throw Error(path);
                return new Promise(resolve => polls.push(() =>
                    resolve({ok: true, json: async () => ({jobs: []})})
                ));
            };
            window.setHidden = hidden => {
                Object.defineProperty(document, 'hidden', {configurable: true, value: hidden});
                document.dispatchEvent(new Event('visibilitychange'));
            };
        }''')
        self.script('job-tools.js')
        self.page.evaluate('setHidden(true); setHidden(false);')
        self.assertEqual(self.page.evaluate('polls.length'), 0)

        self.page.evaluate("document.dispatchEvent(new Event('DOMContentLoaded'))")
        self.page.clock.run_for(400)
        self.assertEqual(self.page.evaluate('polls.length'), 1)

        self.page.evaluate('setHidden(true); setHidden(false);')
        self.assertEqual(self.page.evaluate('polls.length'), 1)
        self.page.evaluate('polls[0]()')
        self.page.clock.run_for(2200)
        self.assertEqual(self.page.evaluate('polls.length'), 2)


class StylesheetTypeFloorTest(unittest.TestCase):
    """docs/DESIGN_SYSTEM.md names --studio-text-micro (11px) as the smallest text size."""

    # The X, Y and Z letters of the Model Studio axis gizmo: 10 units of its own 72-unit drawing,
    # shown at 56px. Part of a drawing rather than interface text, and left for a design decision.
    EXEMPT = {('viewport.css', '#viewport-axes text')}

    def _small_font_sizes(self, sheet, text):
        declarations = re.compile(
            r'(?:^|;)\s*((?:font(?:-size)?|--studio-(?:text|type)-[\w-]+)\s*:\s*([^;{}]+))',
            re.I,
        )
        pixels = re.compile(r'(?<![\w.-])(\d+(?:\.\d+)?|\.\d+)px\b', re.I)
        small = []
        text = re.sub(r'/\*.*?\*/', '', text, flags=re.S)
        for rule in re.finditer(r'([^{}]+)\{([^{}]*)\}', text):
            selector = ' '.join(rule.group(1).split())
            if (sheet.name, selector) in self.EXEMPT:
                continue
            for declaration, value in declarations.findall(rule.group(2)):
                # The slash in a font shorthand introduces line height.
                size = pixels.search(value.partition('/')[0])
                if size and 0 < float(size.group(1)) < 11:
                    small.append(f'{sheet.as_posix()}: {selector} ({declaration.strip()})')
        return small

    def test_no_stylesheet_sets_text_below_eleven_pixels(self):
        small = []
        for sheet in sorted(GUI.rglob('*.css')):
            relative = sheet.relative_to(GUI)
            if 'vendor' in relative.parts:
                continue
            small.extend(self._small_font_sizes(relative, sheet.read_text(encoding='utf-8')))
        self.assertEqual(small, [])

    def test_flags_a_typography_token_below_the_floor(self):
        for declaration in (
            '--studio-text-micro: 10px',
            '--studio-type-detail: 400 10.5px/1.5 var(--studio-font)',
        ):
            with self.subTest(declaration=declaration):
                css = f':root {{ {declaration}; }}'
                violations = self._small_font_sizes(Path('tokens.css'), css)
                self.assertEqual(len(violations), 1)
                self.assertIn(declaration, violations[0])

    def test_accepts_a_pixel_line_height_below_the_floor(self):
        css = '.example { font: 500 var(--studio-text-detail)/10px var(--studio-font); }'
        self.assertEqual(self._small_font_sizes(Path('example.css'), css), [])

    def test_flags_literal_font_sizes_below_the_floor(self):
        css = '.example { font-size: 10px; font: 500 10.5px/16px sans-serif; }'
        violations = self._small_font_sizes(Path('example.css'), css)
        self.assertEqual(len(violations), 2)
        self.assertIn('font-size: 10px', violations[0])
        self.assertIn('font: 500 10.5px', violations[1])


class FrontendBundleSafetyTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.source = self.root / 'gui'
        self.source.mkdir()
        self.index = self.source / 'index.html'
        self.index.write_text('<head></head><body></body>', encoding='utf-8')

    def test_rejects_the_source_as_output(self):
        with self.assertRaises(ValueError):
            bundle_frontend.bundle(self.source, self.source)
        self.assertTrue(self.index.is_file())

    def test_rejects_a_parent_of_the_source_as_output(self):
        with self.assertRaises(ValueError):
            bundle_frontend.bundle(self.source, self.root)
        self.assertTrue(self.index.is_file())

    def test_rejects_an_output_inside_the_source(self):
        with self.assertRaises(ValueError):
            bundle_frontend.bundle(self.source, self.source / 'bundle')
        self.assertFalse((self.source / 'bundle').exists())

    def test_preserves_an_existing_destination_with_unrelated_files(self):
        output = self.root / 'output'
        output.mkdir()
        original = output / 'keep.txt'
        original.write_text('keep', encoding='utf-8')
        with self.assertRaises(ValueError):
            bundle_frontend.bundle(self.source, output)
        self.assertEqual(original.read_text(encoding='utf-8'), 'keep')

    def test_can_regenerate_owned_output(self):
        output = self.root / 'output'
        bundle_frontend.bundle(self.source, output)
        self.index.write_text('<head></head><body>Updated</body>', encoding='utf-8')
        bundle_frontend.bundle(self.source, output)
        self.assertIn('Updated', (output / 'index.html').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main(verbosity=2)
