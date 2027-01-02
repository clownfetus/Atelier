# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Exercise the real browser Fit → Preview → Use replacement flow in an isolated dev server."""
import argparse
import json
from pathlib import Path
import time
from urllib.parse import quote

from playwright.sync_api import expect, sync_playwright
from dev_session import browser_cookies


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--url', required=True)
    ap.add_argument('--source', required=True, type=Path)
    ap.add_argument('--game-rel', required=True)
    ap.add_argument('--report-dir', required=True, type=Path)
    args = ap.parse_args()
    args.report_dir.mkdir(parents=True, exist_ok=True)
    project = f'Mesh Fit UI QA {time.time_ns()}'
    headers = {'X-Atelier-Project': quote(project)}
    with sync_playwright() as pw, pw.chromium.launch(channel='msedge', headless=True,
                                                     args=['--enable-gpu', '--use-angle=d3d11']) as browser:
        context = browser.new_context(viewport={'width': 1400, 'height': 960})
        context.add_cookies(browser_cookies(args.url))
        req = context.request
        assert req.post(args.url+'/api/project/create', data={'name': project}).json()['ok']
        page = context.new_page()
        errors = []
        page.on('pageerror', lambda exc: errors.append(str(exc)))
        page.goto(args.url, wait_until='domcontentloaded')
        page.wait_for_function('project => window.atelierProject?.() === project', arg=project)
        base = page.locator('#mesh-edit-overlay')

        def count():
            return next(row['asset_count'] for row in req.get(args.url+'/api/projects').json()['projects']
                        if row['name'] == project)

        def fit():
            page.evaluate('path => AtelierMeshEdit.open({game_rel:path,name:"Spider-Man"})', args.game_rel)
            expect(base.get_by_text('Advanced fit and texture options')).to_be_visible()
            expect(base.locator('#mesh-import-keep_skeleton')).not_to_be_visible()
            with page.expect_response(lambda r: '/api/mesh_fit_preview/' in r.url and r.ok,
                                      timeout=240_000) as response:
                base.locator('input[type=file]').set_input_files(str(args.source))
            fit_url = response.value.url
            payload = req.get(fit_url, headers=headers).body()
            assert payload.startswith(b'glTF')
            assert req.get(fit_url, headers={'X-Atelier-Project':''}).status == 404
            expect(base.get_by_role('checkbox', name='I checked the replacement in motion.')).to_be_enabled(timeout=120_000)
            assert count() == 0
            expect(base.get_by_role('button', name='Use replacement')).to_be_disabled()
            base.locator('[data-tool="checks"]').click()
            expect(base.get_by_text('Materials: no new textures assigned.', exact=False)).to_be_visible()
            expect(base.get_by_text('Fit: 4 detail levels checked.', exact=False)).to_be_visible()
            base.locator('[data-tool="pose"]').click()
            slider = base.get_by_role('slider', name='Scrub both previews')
            slider.focus()
            initial = slider.input_value()
            slider.press('Home')
            slider.press('ArrowRight')
            assert float(slider.input_value()) > 0
            base.get_by_role('button', name='Rest pose').click()
            expect(base.locator('output')).to_have_text('Rest pose')
            slider.press('ArrowRight')
            assert ' / ' in base.locator('output').inner_text()
            slider.evaluate('(el,v)=>{el.value=v;el.dispatchEvent(new Event("input",{bubbles:true}));}',initial)
            return fit_url, payload

        first, _ = fit()
        with page.expect_response(lambda r: r.url.endswith('/api/mesh_fit_discard') and r.ok):
            base.get_by_role('button', name='Discard fit').click()
        assert req.get(first, headers=headers).status == 404 and count() == 0
        second, preview = fit()
        base.locator('section.modal').screenshot(path=str(args.report_dir/'mesh-fit-review.png'))
        base.get_by_role('checkbox', name='I checked the replacement in motion.').check()
        base.get_by_role('button', name='Use replacement').click()
        expect(base.get_by_text('Model saved to the mod tray.', exact=False)).to_be_visible(timeout=30_000)
        assert count() == 1 and req.get(second, headers=headers).status == 404
        saved = req.get(args.url+'/api/model_gltf', headers=headers, params={'game_rel':args.game_rel})
        assert saved.ok and saved.body() == preview
        assert not errors, errors
        (args.report_dir/'results.json').write_text(json.dumps({
            'project': project, 'preview_bytes': len(preview), 'page_errors': errors,
            'discard_preserves_empty_tray': True, 'accept_keeps_preview_bytes': True
        }, indent=2), encoding='utf-8')
        print('PASS real game idle, preview isolation, shared scrubbing, discard and byte-exact accept')


if __name__ == '__main__':
    main()
