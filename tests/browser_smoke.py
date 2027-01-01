# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Real Chromium + Bottle smoke and failure checks; native/game APIs use explicit fixtures.

Run separately from run_checks.py: python tests/browser_smoke.py --report-dir <folder>
No production test hooks: viewport state access is appended only to the intercepted module.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from urllib.parse import urlparse
from wsgiref.simple_server import WSGIRequestHandler

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

HOOK = """
window.__vp = {
  seed() {
    generation++; materialGeneration++; saving = false; viewportProject = 'Smoke A';
    matsByName = {}; edited = { Body: { Tint: [1,0,0,1] }, Hair: { Tint: [0,1,0,1] } };
    matData = Object.fromEntries(['Body','Hair'].map(n => [n, {
      game_rel: 'Characters/Smoke/MI_' + n, colors: [{name:'Tint', rgba:[1,1,1,1]}]
    }]));
    refreshFoot();
  },
  state: () => ({edited, saving, project: viewportProject}),
  edit: (name, rgba) => { (edited[name] ||= {}).Tint = rgba; },
  save: saveEdits, revert: revertEdits, canLeave,
  renderStats: () => ({geometries: renderer?.info.memory.geometries,
                       textures: renderer?.info.memory.textures, animating: !!raf}),
  async dyeTiming() {
    const fetchSaved = materialFetch, loadSaved = texLoader.loadAsync;
    const dataSaved = matData, matsSaved = matsByName;
    const calls = [], textures = [];
    let release;
    matData = {Timing: {game_rel:'fixture/Timing', dyeable:true}};
    matsByName = {Timing:[{color:new THREE.Color()}]};
    materialFetch = () => { calls.push(1); return Promise.resolve({ok:true,blob:async()=>new Blob()}); };
    texLoader.loadAsync = async () => {
      const tex = new THREE.Texture();
      tex.addEventListener('dispose',()=>tex.userData.disposed=true); textures.push(tex);
      if (textures.length === 1) await new Promise(resolve=>release=resolve);
      return tex;
    };
    try {
      dyeRebakeMesh('Timing'); dyeRebakeMesh('Timing');
      const queued = calls.length === 0;
      dyeRebakeMesh('Timing',{immediate:true});
      const immediate = calls.length === 1;
      await new Promise(resolve=>setTimeout(resolve,0));
      dyeRebakeMesh('Timing',{immediate:true});
      await new Promise(resolve=>setTimeout(resolve,0));
      release(); await new Promise(resolve=>setTimeout(resolve,200));
      return {queued,immediate,count:calls.length,staleDisposed:textures[0].userData.disposed,
              latestKept:matsByName.Timing[0].map === textures[1]};
    } finally {
      clearTimeout(_dyeMeshTimer.Timing); textures.forEach(tex=>tex.dispose());
      liveDyeTextures.delete('Timing'); delete _dyeMeshRevision.Timing;
      materialFetch=fetchSaved; texLoader.loadAsync=loadSaved; matData=dataSaved; matsByName=matsSaved;
    }
  },
  async staleTexture() {
    const original = materialTexture;
    const fresh = new THREE.Texture();
    let complete;
    materialTexture = () => new Promise(r => complete = r);
    matsByName = {Body: [{map: fresh, color: new THREE.Color()}]};
    const pending = applyMatTexture('Body', 'Test/Old');
    materialGeneration++;
    const stale = new THREE.Texture();
    complete(stale); await pending;
    const kept = matsByName.Body[0].map === fresh;
    materialTexture = original;
    matsByName = {};
    return kept;
  }
};
"""


class Quiet(WSGIRequestHandler):
    def log_message(self, *_args):
        pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report-dir', type=Path, required=True)
    parser.add_argument('--device-scale-factor', type=float, default=1, help='Display scale for HiDPI checks')
    parser.add_argument('--mesh', type=Path, help='Optional real decoded GLB for render/disposal smoke')
    parser.add_argument('--idle', type=Path, help='Optional real decoded standing-idle JSON for playback verification')
    parser.add_argument('--jobs-bulk-only', action='store_true', help='Run only tracked job and bulk editing workflows')
    parser.add_argument('--material-bulk-only', action='store_true', help='Run material-folder selection and reviewed batch saves')
    parser.add_argument('--motionboard-only', action='store_true', help='Run the VFX Motionboard timeline, proxy and persistence checks')
    parser.add_argument('--interface-roles-only', action='store_true', help='Check desktop role pairs, focus, density and fallback states')
    parser.add_argument('--appearance-only', action='store_true', help='Run only interface appearance and dropdown workflows')
    parser.add_argument('--category-icons-only', action='store_true', help='Check category artwork and file-icon plates in both themes')
    parser.add_argument('--glyph-only', action='store_true', help='Run only the assembly glyph checks: planner, clearance, states and Preview motion')
    parser.add_argument('--glyph-surfaces-only', action='store_true', help='Run only the checks in glyph_surfaces_checks.py')
    parser.add_argument('--s-maps-only', action='store_true', help='Run only one-click D/S processing workflows')
    parser.add_argument('--add-assets-only', action='store_true', help='Run only named asset uploads and folder selection workflows')
    parser.add_argument('--viewport-only', action='store_true', help='Run model inspection, capture, loading and material safety checks')
    parser.add_argument('--viewport-loading-only', action='store_true', help='Run viewport cancellation, roster avatar and hero logo checks')
    parser.add_argument('--polish-only', action='store_true', help='Run continuity, presentation preferences and truthful feedback checks')
    parser.add_argument('--asset-package-only', action='store_true', help='Check confirmed asset packages and tray handoff')
    parser.add_argument('--motion-placements-only', action='store_true', help='Check asset/batch feedback, workspace slots, pins and preview reveals in every motion mode')
    parser.add_argument('--material-replacement-only', action='store_true', help='Run material replacement and existing editor safety checks')
    parser.add_argument('--editor-improvements-only', action='store_true', help='Check editor history, the texture inspector and the project palette')
    parser.add_argument('--viewer-followups-only',action='store_true',help='Check story banners, transparency, contextual bulk controls and replacement upload')
    parser.add_argument('--review-followups-only', action='store_true', help='Check project-scoped imports and format-preserving export retries')
    parser.add_argument('--skin-swapper-only', action='store_true', help='Check detected forms, export review and format-preserving retries')
    parser.add_argument('--trust-only', action='store_true', help='Check project trash, themed dialogs and guided setup')
    parser.add_argument('--find-only', action='store_true', help='Check global search, roster home and Continue')
    parser.add_argument('--library-only', action='store_true', help='Check search, home pins, filters and keyboard navigation')
    parser.add_argument('--audio-studio-only', action='store_true', help='Check Audio Studio bank scrolling and filters')
    parser.add_argument('--inks-dial-only', action='store_true', help='Check measured inks, volume dial and moment arbitration')
    parser.add_argument('--surfaces-only',action='store_true',help='Check startup, the index failure notice and the update button')
    parser.add_argument('--working-panels-only', action='store_true', help='Check loading, save/export feedback and active panel borders')
    parser.add_argument('--logo-only', action='store_true', help="Check the header logo's entrance")
    parser.add_argument('--empty-assets-only', action='store_true', help="Check the Mod tray's empty state")
    parser.add_argument('--retired-only', action='store_true', help='Check the surfaces motion v2 retired stay gone')
    parser.add_argument('--showcase-only',action='store_true',help='Check Showcase material restoration, posters and opt-in foley')
    parser.add_argument('--changelog-only', action='store_true', help='Check offline upgrade notes and acknowledgement')
    parser.add_argument('--mod-repair-only', action='store_true', help='Check the startup scan and Repatch repair controls')
    parser.add_argument('--updates-only', action='store_true', help='Check staged updates, restart choice and recoverable errors')
    parser.add_argument('--identity-only', action='store_true', help='Check Home layout, artwork identity, card sizes and saved Heroes preference')
    parser.add_argument('--shared-identity-only', action='store_true', help='Check named ID folders, search, pins and template picking in every content branch')
    parser.add_argument('--texture-workflows-only', action='store_true', help='Check HDR selection and optional Blender project texture copies')
    parser.add_argument('--model-export-only', action='store_true', help='Check Model Studio Blender export controls, jobs, failure and retry')
    parser.add_argument('--taste-workbench-only', action='store_true', help='Check Signal Rail, Specimen Shelf and Proof Bench')
    parser.add_argument('--a11y-only', action='store_true', help='Write scoped axe reports for the opened Assembly inspector and Review mod')
    parser.add_argument('--assembly-only', action='store_true', help='Check connected Assembly surface selection, references and editor continuity')
    parser.add_argument('--skin-vfx-only', action='store_true', help='Check Skin VFX authoring and the Galacta JSON hand-off')
    parser.add_argument('--fullskin-only', action='store_true', help='Check exact FullSkin illustrations and fallback in Atelier')
    parser.add_argument('--workspace-only', action='store_true', help='Check Projects, embedded workspace, costume persistence and twenty skin switches')
    parser.add_argument('--navigation-only', action='store_true', help='Check project form recovery, selection focus and interruptible Workspace loading')
    parser.add_argument('--benchmark-journey-only', action='store_true',
                        help='Exercise filtered Library Back and nonmutating export review at three compact sizes')
    parser.add_argument('--north-star-only', action='store_true', help='Check the canonical mark and its production handoffs')
    args = parser.parse_args()
    if args.a11y_only:
        from scoped_a11y_checks import assert_audit_dependency
        assert_audit_dependency()
    report = args.report_dir.resolve()
    report.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='atelier-browser-') as data:
        os.environ['ATELIER_DATA_DIR'] = data
        from atelier.web import routes as R
        # Fixtures must also cover server-side metadata calls, including any
        # browser retry that reaches the real route during a page transition.
        R._get_latest_usmap_from_github = lambda: None
        from atelier.web.app import local_server
        from playwright.sync_api import sync_playwright
        for name in ('Smoke A', 'Smoke B'):
            Path(R.PROJECTS_ROOT, name).mkdir(parents=True)
        R.set_active_project('Smoke A')
        server = local_server(R.app, Quiet)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        url = f'http://127.0.0.1:{server.server_port}'
        checks, errors = [], []
        fixture_items = [dict(type='folder', name=n, label=n, rel_path=n, count=3)
                         for n in ('Characters', 'UI', 'VFX', 'Maps')]

        def fixtures(route):
            path = urlparse(route.request.url).path
            payload = {
                '/api/update_check': {'available': False},
                '/api/setup_status': {'configured': True},
                '/api/download_usmap': {'ok': True, 'path': 'fixture.usmap'},
                '/api/prereqs': {'issues': []},
                '/api/browse': fixture_items,
                '/api/index_warnings': {'failed': []},
                '/api/stale_mips': {'ok': True, 'count': 0},
                '/api/usmap_update_check': {'ok': True},
                '/api/catalogue/status': {'updating': False, 'portraits': 803},
                '/api/catalogue/library': {'heroes': []},
                '/api/audio/labels/sheet': {'ok': True, 'labels': 0, 'cached': False},
            }.get(path)
            if payload is not None:
                route.fulfill(json=payload)
            elif path.startswith('/api/catalogue/banner/'):
                route.fulfill(status=404, body='No nameplate in this fixture')
            else:
                route.continue_()

        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch()
                context = browser.new_context(viewport={'width': 1400, 'height': 900}, reduced_motion='no-preference',
                                              device_scale_factor=args.device_scale_factor)
                assert context.request.get(url + '/api/app_info').status == 403
                assert context.request.get(url + server.session.launch_path).ok
                assert context.request.get(url + '/api/app_info').ok
                checks.append('Only the launched browser session can read the local API')
                context.route('**/api/**', fixtures)
                context.route('https://**', lambda route: route.fulfill(json={}))
                def north_star():
                    from north_star_browser_checks import run as run_north_star_checks, run_shader as run_north_star_shader
                    north_page = context.new_page()
                    try:
                        north_page.goto(url)
                        run_north_star_checks(north_page)
                        if run_north_star_shader(north_page):
                            checks.append('North Star texture sweep compiles on WebGL and settles to the exact original preview pixels')
                        checks.append('North Star: keyboard replay, contact inspection, Stage-only export, quiet interruptions and inline confirmation')
                    finally:
                        north_page.close()

                if args.north_star_only:
                    north_star()
                    assert not errors, errors
                    (report / 'results.json').write_text(json.dumps({'checks': checks, 'page_errors': errors}, indent=2))
                    for check in checks: print('PASS ' + check)
                    browser.close(); return

                if args.a11y_only:
                    from assembly_browser_checks import run_assembly_checks
                    from export_review_checks import run_export_review_checks
                    run_assembly_checks(context, url, report, checks, audit_only=True)
                    run_export_review_checks(None, context, url, report, checks, audit_only=True)
                    from scoped_a11y_checks import collect_scoped_audits
                    audits = collect_scoped_audits(report)
                    (report / 'results.json').write_text(json.dumps({'reports': checks, 'page_errors': errors,
                                                                      'audits': audits}, indent=2), encoding='utf-8')
                    for check in checks:
                        print(check)
                    if errors or any(audit['violations'] for audit in audits):
                        raise SystemExit(1)
                    browser.close()
                    return

                if args.mod_repair_only:
                    from startup_update_checks import run_mod_repair_checks
                    run_mod_repair_checks(context, url, report, checks)
                    (report / 'results.json').write_text(json.dumps({'checks': checks}, indent=2), encoding='utf-8')
                    for check in checks: print('PASS ' + check)
                    browser.close()
                    return
                if args.navigation_only:
                    from navigation_checks import run_navigation_checks
                    run_navigation_checks(context, url, report, checks)
                    (report / 'results.json').write_text(json.dumps({'checks': checks, 'page_errors': errors}, indent=2), encoding='utf-8')
                    for check in checks: print('PASS ' + check)
                    browser.close()
                    return
                if args.benchmark_journey_only:
                    from benchmark_journey_checks import run_benchmark_journey
                    for width, height, motion in ((900, 600, 'reduce'), (1024, 768, 'no-preference'),
                                                  (1440, 900, 'no-preference')):
                        page = context.new_page()
                        try:
                            page.set_viewport_size({'width': width, 'height': height})
                            page.emulate_media(reduced_motion=motion)
                            output = report / f'{width}x{height}'
                            output.mkdir(exist_ok=True)
                            run_benchmark_journey(page, url, output, checks)
                        finally:
                            page.close()
                    (report / 'results.json').write_text(json.dumps({'checks': checks}, indent=2), encoding='utf-8')
                    for check in checks: print('PASS ' + check)
                    browser.close()
                    return
                if args.workspace_only:
                    from workspace_checks import run_workspace_checks
                    run_workspace_checks(context, url, report, checks)
                    (report / 'results.json').write_text(json.dumps({'checks': checks, 'page_errors': errors}, indent=2), encoding='utf-8')
                    for check in checks: print('PASS ' + check)
                    browser.close()
                    return
                if args.taste_workbench_only:
                    from taste_workbench_checks import run_taste_workbench_checks
                    run_taste_workbench_checks(context, url, report, checks)
                    (report / 'results.json').write_text(json.dumps({'checks': checks}, indent=2), encoding='utf-8')
                    for check in checks: print('PASS ' + check)
                    browser.close()
                    return
                if args.fullskin_only:
                    from fullskin_browser_checks import run_fullskin_checks
                    run_fullskin_checks(context, url, report, checks)
                    (report / 'results.json').write_text(json.dumps({'checks': checks}, indent=2), encoding='utf-8')
                    for check in checks: print('PASS ' + check)
                    browser.close()
                    return
                from browser_startup import enter_library_on_startup
                enter_library_on_startup(context)
                if args.interface_roles_only:
                    from interface_roles_checks import run_interface_role_checks
                    run_interface_role_checks(context, url, report, checks)
                    (report / 'results.json').write_text(json.dumps({'checks': checks}, indent=2), encoding='utf-8')
                    for check in checks: print('PASS ' + check)
                    browser.close()
                    return
                if args.editor_improvements_only:
                    from editor_improvements_browser_checks import run_editor_improvements_checks
                    run_editor_improvements_checks(context, url, checks)
                    (report / 'results.json').write_text(json.dumps({'checks': checks}, indent=2), encoding='utf-8')
                    for check in checks: print('PASS ' + check)
                    return
                if args.asset_package_only:
                    from asset_package_flight_checks import check_asset_packages, check_asset_package_routes
                    from material_save_motion_checks import run_material_save_motion_checks
                    fixture = context.new_page()
                    fixture.set_viewport_size({'width':980,'height':444})
                    check_asset_packages(fixture, report)
                    fixture.close()
                    checks.append('Real previews preserve their artwork; only retired surfaces reform around it into exact tray pieces')
                    check_asset_package_routes(context, url, report, checks)
                    run_material_save_motion_checks(context.new_page(), context, url, report, checks)
                    assert not errors, errors
                    (report / 'results.json').write_text(json.dumps({'checks':checks,'page_errors':errors}, indent=2))
                    for check in checks: print('PASS ' + check)
                    browser.close(); return

                if args.motion_placements_only:
                    from motion_placements_checks import run_motion_placements_checks
                    run_motion_placements_checks(context, url, report, checks)
                    (report / 'results.json').write_text(json.dumps({'checks': checks, 'page_errors': errors}, indent=2), encoding='utf-8')
                    for check in checks: print('PASS ' + check)
                    browser.close()
                    return
                page = context.new_page()
                page.on('pageerror', lambda error: errors.append(error.stack or str(error)))
                page.add_init_script("""
                    // An unavailable remote key service must not block a configured launch.
                    const nativeFetch = window.fetch;
                    window.__remoteCalls = [];
                    window.fetch = (url, opts) => {
                      if (String(url).startsWith('https://')) {
                        window.__remoteCalls.push(String(url));
                        return new Promise(() => {});
                      }
                      return nativeFetch(url, opts);
                    };
                    window.__streams = [];
                    const Original = window.EventSource;
                    window.EventSource = class extends Original {
                      constructor(...args) { super(...args); window.__streams.push(this); }
                    };
                """)
                page.route('**/static/viewport.js', lambda route: route.fulfill(
                    body=(ROOT / 'gui/viewport.js').read_text(encoding='utf-8') + HOOK,
                    content_type='text/javascript'))
                page.goto(url)
                page.wait_for_function("window.__vp && window.atelierProject?.() === 'Smoke A'")
                page.wait_for_selector('#grid-area .folder-card, #grid-area .card')
                page.wait_for_function("!document.querySelector('.overlay.active')")
                assert page.evaluate('__remoteCalls.length') == 0
                assert page.evaluate('__vp.dyeTiming()') == dict(queued=True, immediate=True, count=2, staleDisposed=True, latestKept=True)
                checks.append('Discrete dye changes start immediately, cancel pending debounce and discard stale bakes')
                for width, height in ((1400, 900), (1280, 800), (1920, 1080)):
                    page.set_viewport_size({'width': width, 'height': height})
                    page.screenshot(path=str(report / f'current-{width}x{height}.png'))
                checks.append('UI loads at three desktop sizes without uncaught JavaScript errors')
                checks.append('Configured startup does not wait for remote key/mapping downloads')
                from metadata_rendering_checks import check_metadata
                check_metadata(context, url, checks)
                from startup_update_checks import run_mod_repair_checks, run_startup_update_checks
                run_startup_update_checks(context, url, report, checks)
                run_mod_repair_checks(context, url, report, checks)

                from changelog_checks import run_changelog_checks
                run_changelog_checks(context, url, report, checks)
                from update_browser_checks import run_update_browser_checks
                run_update_browser_checks(context, url, report, checks)
                if args.updates_only:
                    assert not errors, errors
                    (report / 'results.json').write_text(json.dumps({'checks': checks, 'page_errors': errors}, indent=2), encoding='utf-8')
                    browser.close()
                    return
                if args.changelog_only:
                    assert not errors, errors
                    (report / 'results.json').write_text(json.dumps({'checks': checks, 'page_errors': errors}, indent=2))
                    for check in checks:
                        print('PASS ' + check)
                    browser.close()
                    return

                if args.identity_only:
                    from release_interface_checks import run_release_interface_checks
                    run_release_interface_checks(page, context, browser, url, report, checks)
                    assert not errors, errors
                    (report / 'results.json').write_text(json.dumps({'checks': checks, 'page_errors': errors}, indent=2))
                    for check in checks:
                        print('PASS ' + check)
                    browser.close()
                    return

                if args.shared_identity_only or args.texture_workflows_only:
                    from shared_identity_checks import run_shared_identity_checks
                    from texture_workflow_checks import run_texture_workflow_checks
                    if args.shared_identity_only: run_shared_identity_checks(context, url, report, checks)
                    if args.texture_workflows_only: run_texture_workflow_checks(context, url, report, checks)
                    assert not errors, errors
                    (report / 'results.json').write_text(json.dumps({'checks': checks, 'page_errors': errors}, indent=2))
                    for check in checks:
                        print('PASS ' + check)
                    browser.close()
                    return

                if args.skin_vfx_only:
                    from skin_vfx_browser_checks import run_skin_vfx_checks
                    run_skin_vfx_checks(context, url, report, checks)
                    assert not errors, errors
                    (report / 'results.json').write_text(json.dumps({'checks': checks, 'page_errors': errors}, indent=2))
                    for check in checks: print('PASS ' + check)
                    browser.close()
                    return

                if args.assembly_only:
                    from assembly_browser_checks import run_assembly_checks
                    run_assembly_checks(context, url, report, checks)
                    assert not errors, errors
                    (report / 'results.json').write_text(json.dumps({'checks': checks, 'page_errors': errors}, indent=2))
                    for check in checks: print('PASS ' + check)
                    browser.close()
                    return

                if args.model_export_only:
                    from model_studio_export_browser_checks import run_model_studio_export_browser_checks
                    run_model_studio_export_browser_checks(page, context, url, report, checks)
                    assert not errors, errors
                    (report / 'results.json').write_text(json.dumps({'checks': checks, 'page_errors': errors}, indent=2))
                    for check in checks:
                        print('PASS ' + check)
                    browser.close()
                    return

                if args.showcase_only:
                    from showcase_checks import run_showcase_checks
                    run_showcase_checks(page,context,url,report,checks)
                    assert not errors,errors
                    (report/'results.json').write_text(json.dumps({'checks':checks,'page_errors':errors},indent=2))
                    for check in checks:print('PASS '+check)
                    browser.close();return

                if args.surfaces_only:
                    from surfaces_checks import run_surfaces_checks
                    run_surfaces_checks(page,context,url,report,checks)
                    assert not errors,errors
                    (report/'results.json').write_text(json.dumps({'checks':checks,'page_errors':errors},indent=2))
                    for check in checks:print('PASS '+check)
                    browser.close();return

                if args.retired_only:
                    from retired_surfaces_checks import run_retired_surfaces_checks
                    run_retired_surfaces_checks(context, url, report, checks)
                    assert not errors, errors
                    (report / 'results.json').write_text(json.dumps({'checks': checks, 'page_errors': errors}, indent=2))
                    for check in checks: print('PASS ' + check)
                    browser.close(); return

                if args.empty_assets_only:
                    from empty_assets_motion_checks import run_empty_assets_motion_checks
                    run_empty_assets_motion_checks(page, context, url, report, checks)
                    assert not errors, errors
                    (report / 'results.json').write_text(json.dumps({'checks': checks, 'page_errors': errors}, indent=2))
                    for check in checks: print('PASS ' + check)
                    browser.close(); return

                if args.logo_only:
                    from logo_motion_checks import run_logo_motion_checks
                    run_logo_motion_checks(page, context, url, report, checks)
                    assert not errors, errors
                    (report / 'results.json').write_text(json.dumps({'checks': checks, 'page_errors': errors}, indent=2))
                    for check in checks: print('PASS ' + check)
                    browser.close(); return

                if args.working_panels_only:
                    from fluid_work_checks import run_fluid_work_checks
                    from material_save_motion_checks import run_material_save_motion_checks
                    from export_motion_checks import run_export_motion_checks
                    from export_review_checks import run_export_review_checks
                    from viewport_loading_checks import run_viewport_loading_checks
                    from viewport_motion_checks import run_viewport_motion_checks
                    run_fluid_work_checks(context, url, report, checks)
                    run_material_save_motion_checks(page, context, url, report, checks)
                    run_export_motion_checks(page, context, url, report, checks)
                    run_export_review_checks(page, context, url, report, checks)
                    north_star()
                    run_viewport_loading_checks(page, context, url, report, checks)
                    run_viewport_motion_checks(page, context, url, report, checks)
                    assert not errors, errors
                    (report / 'results.json').write_text(json.dumps({'checks': checks, 'page_errors': errors}, indent=2))
                    for check in checks: print('PASS ' + check)
                    browser.close(); return

                if args.inks_dial_only:
                    from inks_dial_checks import run_inks_dial_checks
                    run_inks_dial_checks(page,context,url,report,checks)
                    assert not errors,errors
                    (report/'results.json').write_text(json.dumps({'checks':checks,'page_errors':errors},indent=2))
                    for check in checks:print('PASS '+check)
                    browser.close();return

                if args.review_followups_only or args.skin_swapper_only:
                    if args.skin_swapper_only:
                        from skin_swapper_review_checks import run_skin_swapper_review_checks
                        run_skin_swapper_review_checks(page, context, url, report, checks)
                    from review_followup_checks import run_review_followup_checks
                    run_review_followup_checks(context, url, report, checks)
                    assert not errors, errors
                    (report / 'results.json').write_text(json.dumps({'checks': checks, 'page_errors': errors}, indent=2))
                    for check in checks: print('PASS ' + check)
                    browser.close()
                    return

                if args.audio_studio_only:
                    from audio_studio_checks import run_audio_studio_checks
                    from audio_skim_checks import run_audio_skim_checks
                    run_audio_skim_checks(context, url, checks)
                    run_audio_studio_checks(context, url, checks)
                    assert not errors, errors
                    (report / 'results.json').write_text(json.dumps({'checks': checks, 'page_errors': errors}, indent=2))
                    for check in checks: print('PASS ' + check)
                    browser.close()
                    return

                if args.material_replacement_only:
                    from material_replacement_checks import run_material_replacement_checks
                    from material_workflow_checks import run_material_workflow_checks
                    run_material_replacement_checks(page, context, url, report, checks)
                    run_material_workflow_checks(page, context, url, report, checks)
                    assert not errors, errors
                    (report / 'results.json').write_text(json.dumps({'checks': checks, 'page_errors': errors}, indent=2))
                    for check in checks:
                        print('PASS ' + check)
                    browser.close()
                    return

                if args.viewer_followups_only:
                    from viewer_followup_checks import run_viewer_followup_checks
                    run_viewer_followup_checks(page,context,url,report,checks)
                    assert not errors,errors
                    (report/'results.json').write_text(json.dumps({'checks':checks,'page_errors':errors},indent=2))
                    for check in checks:print('PASS '+check)
                    browser.close();return

                if args.trust_only:
                    from trust_checks import run_trust_checks
                    run_trust_checks(page, context, url, report, checks)
                    assert not errors, errors
                    (report / 'results.json').write_text(json.dumps({'checks':checks,'page_errors':errors},indent=2))
                    for check in checks: print('PASS '+check)
                    browser.close()
                    return

                if args.find_only:
                    from find_checks import run_find_checks
                    run_find_checks(page, context, url, report, checks)
                    assert not errors, errors
                    (report / 'results.json').write_text(json.dumps({'checks':checks,'page_errors':errors},indent=2))
                    for check in checks: print('PASS '+check)
                    browser.close()
                    return

                if args.library_only:
                    from home_layout_checks import run_home_layout_checks
                    run_home_layout_checks(page,context,url,report,checks)
                    from find_checks import run_find_checks
                    from library_pins_checks import run_library_pins_checks
                    from library_workflow_checks import run_library_workflow_checks
                    for check in (run_find_checks,run_library_pins_checks,run_library_workflow_checks):check(page,context,url,report,checks)
                    assert not errors, errors
                    (report / 'results.json').write_text(json.dumps({'checks':checks,'page_errors':errors},indent=2))
                    for check in checks:print('PASS '+check)
                    browser.close()
                    return

                if args.polish_only:
                    from polish_checks import run_polish_checks
                    from motion_placements_checks import run_motion_placements_checks
                    run_motion_placements_checks(context, url, report, checks)
                    run_polish_checks(page, context, url, report, checks)
                    assert not errors, errors
                    (report / 'results.json').write_text(json.dumps({'checks':checks,'page_errors':errors},indent=2))
                    for check in checks: print('PASS '+check)
                    browser.close()
                    return

                if args.viewport_loading_only:
                    from viewport_loading_checks import run_viewport_loading_checks, run_hero_artwork_checks
                    run_viewport_loading_checks(page, context, url, report, checks)
                    run_hero_artwork_checks(page, context, url, report, checks)
                    assert not errors, errors
                    (report / 'results.json').write_text(json.dumps({'checks':checks,'page_errors':errors},indent=2))
                    for check in checks: print('PASS '+check)
                    browser.close()
                    return

                if args.viewport_only:
                    from viewport_loading_checks import run_viewport_loading_checks, run_hero_artwork_checks
                    from viewport_inspection_checks import run_viewport_inspection_checks
                    from viewport_motion_checks import run_viewport_motion_checks
                    from material_workflow_checks import run_material_workflow_checks
                    from material_save_motion_checks import run_material_save_motion_checks
                    run_viewport_inspection_checks(page, context, url, report, checks, args.mesh, args.idle)
                    run_viewport_loading_checks(page, context, url, report, checks)
                    run_hero_artwork_checks(page, context, url, report, checks)
                    run_viewport_motion_checks(page, context, url, report, checks)
                    run_material_workflow_checks(page, context, url, report, checks)
                    run_material_save_motion_checks(page, context, url, report, checks)
                    assert not errors, errors
                    (report / 'results.json').write_text(json.dumps({'checks':checks,'page_errors':errors},indent=2))
                    for check in checks:
                        print('PASS '+check)
                    browser.close()
                    return

                if args.add_assets_only:
                    from added_assets_browser_checks import run_added_asset_checks
                    run_added_asset_checks(page, context, url, report, checks)
                    assert not errors, errors
                    (report / 'results.json').write_text(json.dumps({'checks': checks, 'page_errors': errors}, indent=2))
                    for check in checks: print('PASS ' + check)
                    browser.close()
                    return

                if args.s_maps_only:
                    from s_maps_browser_checks import run_s_maps_checks
                    run_s_maps_checks(page, context, url, report, checks)
                    assert not errors, errors
                    (report / 'results.json').write_text(json.dumps({'checks':checks,'page_errors':errors},indent=2))
                    for check in checks:
                        print('PASS '+check)
                    browser.close()
                    return

                if args.jobs_bulk_only:
                    from jobs_bulk_browser_checks import run_job_bulk_checks
                    run_job_bulk_checks(page, context, url, report, checks)
                    assert not errors, errors
                    (report / 'results.json').write_text(json.dumps({'checks':checks,'page_errors':errors},indent=2))
                    for check in checks:
                        print('PASS '+check)
                    browser.close()
                    return

                if args.material_bulk_only:
                    from material_bulk_browser_checks import run_material_bulk_checks
                    run_material_bulk_checks(page, context, url, report, checks)
                    assert not errors, errors
                    (report / 'results.json').write_text(json.dumps({'checks': checks, 'page_errors': errors}, indent=2))
                    for check in checks:
                        print('PASS ' + check)
                    browser.close()
                    return

                if args.motionboard_only:
                    from motionboard_browser_checks import run_motionboard_checks
                    run_motionboard_checks(page, context, url, report, checks)
                    assert not errors, errors
                    (report / 'results.json').write_text(json.dumps({'checks':checks,'page_errors':errors},indent=2))
                    for check in checks:
                        print('PASS '+check)
                    browser.close()
                    return

                if args.glyph_only:
                    from assembly_planner_checks import run_assembly_planner_checks
                    from assembly_clearance_checks import run_assembly_clearance_checks
                    from assembly_state_checks import run_assembly_state_checks
                    run_assembly_planner_checks(context, url, report, checks)
                    run_assembly_clearance_checks(context, url, report, checks)
                    run_assembly_state_checks(context, url, report, checks)
                    assert not errors, errors
                    (report / 'results.json').write_text(json.dumps({'checks':checks,'page_errors':errors},indent=2))
                    for check in checks: print('PASS '+check)
                    browser.close()
                    return

                if args.glyph_surfaces_only:
                    from glyph_surfaces_checks import run_glyph_surfaces_checks
                    run_glyph_surfaces_checks(page, context, url, report, checks)
                    assert not errors, errors
                    (report / 'results.json').write_text(json.dumps({'checks':checks,'page_errors':errors},indent=2))
                    for check in checks: print('PASS '+check)
                    browser.close()
                    return

                if args.category_icons_only:
                    from category_icon_checks import run_category_icon_checks
                    run_category_icon_checks(page, context, url, report, checks)
                    assert not errors, errors
                    (report / 'results.json').write_text(json.dumps({'checks':checks,'page_errors':errors},indent=2))
                    browser.close()
                    return

                if args.appearance_only:
                    from appearance_checks import run_appearance_checks
                    run_appearance_checks(page, context, url, report, checks)
                    assert not errors, errors
                    (report / 'results.json').write_text(json.dumps({'checks':checks,'page_errors':errors},indent=2))
                    for check in checks: print('PASS '+check)
                    browser.close()
                    return

                from design_checks import run_design_checks
                from showcase_checks import run_showcase_checks
                run_showcase_checks(page,context,url,report,checks)
                from surfaces_checks import run_surfaces_checks
                run_surfaces_checks(page,context,url,report,checks)
                from inks_dial_checks import run_inks_dial_checks
                run_inks_dial_checks(page,context,url,report,checks)
                from assembly_planner_checks import run_assembly_planner_checks
                from assembly_clearance_checks import run_assembly_clearance_checks
                from assembly_state_checks import run_assembly_state_checks
                run_assembly_planner_checks(context, url, report, checks)
                run_assembly_clearance_checks(context, url, report, checks)
                run_assembly_state_checks(context, url, report, checks)
                from fluid_work_checks import run_fluid_work_checks
                run_fluid_work_checks(context, url, report, checks)
                from find_checks import run_find_checks
                run_find_checks(page, context, url, report, checks)
                from shared_identity_checks import run_shared_identity_checks
                run_shared_identity_checks(context, url, report, checks)
                from texture_workflow_checks import run_texture_workflow_checks
                run_texture_workflow_checks(context, url, report, checks)
                from trust_checks import run_trust_checks
                run_trust_checks(page, context, url, report, checks)
                run_design_checks(page, context, url, report, checks)
                from appearance_checks import run_appearance_checks
                run_appearance_checks(page, context, url, report, checks)
                from polish_checks import run_polish_checks
                from motion_placements_checks import run_motion_placements_checks
                run_motion_placements_checks(context, url, report, checks)
                run_polish_checks(page, context, url, report, checks)
                from viewport_inspection_checks import run_viewport_inspection_checks
                run_viewport_inspection_checks(page, context, url, report, checks, args.mesh, args.idle)
                from taste_workbench_checks import run_taste_workbench_checks
                run_taste_workbench_checks(context, url, report, checks)
                from viewport_loading_checks import run_viewport_loading_checks, run_hero_artwork_checks
                run_viewport_loading_checks(page, context, url, report, checks)
                run_hero_artwork_checks(page, context, url, report, checks)
                from viewer_followup_checks import run_viewer_followup_checks
                run_viewer_followup_checks(page, context, url, report, checks)
                from model_studio_export_browser_checks import run_model_studio_export_browser_checks
                run_model_studio_export_browser_checks(page, context, url, report, checks)
                from export_motion_checks import run_export_motion_checks
                run_export_motion_checks(page, context, url, report, checks)
                from viewport_motion_checks import run_viewport_motion_checks
                run_viewport_motion_checks(page, context, url, report, checks)
                from material_save_motion_checks import run_material_save_motion_checks
                run_material_save_motion_checks(page, context, url, report, checks)
                from library_pins_checks import run_library_pins_checks
                run_library_pins_checks(page, context, url, report, checks)
                from jobs_bulk_browser_checks import run_job_bulk_checks
                run_job_bulk_checks(page, context, url, report, checks)
                from material_bulk_browser_checks import run_material_bulk_checks
                run_material_bulk_checks(page, context, url, report, checks)
                from motionboard_browser_checks import run_motionboard_checks
                run_motionboard_checks(page, context, url, report, checks)
                from thumbnail_checks import run_thumbnail_checks
                run_thumbnail_checks(page, context, url, report, checks)
                from retired_surfaces_checks import run_retired_surfaces_checks
                run_retired_surfaces_checks(context, url, report, checks)
                from s_maps_browser_checks import run_s_maps_checks
                run_s_maps_checks(page, context, url, report, checks)
                from added_assets_browser_checks import run_added_asset_checks
                run_added_asset_checks(page, context, url, report, checks)
                from category_icon_checks import run_category_icon_checks
                run_category_icon_checks(page, context, url, report, checks)
                from library_workflow_checks import run_library_workflow_checks
                run_library_workflow_checks(page, context, url, report, checks)
                from pin_label_checks import run_pin_label_checks
                run_pin_label_checks(page, context, url, report, checks)
                from material_workflow_checks import run_material_workflow_checks
                run_material_workflow_checks(page, context, url, report, checks)
                from material_replacement_checks import run_material_replacement_checks
                run_material_replacement_checks(page, context, url, report, checks)
                from export_review_checks import run_export_review_checks
                print("Browser stage: Export review", flush=True)
                run_export_review_checks(page, context, url, report, checks)
                north_star()
                from fullskin_browser_checks import run_fullskin_checks
                run_fullskin_checks(context, url, report, checks)
                from skin_swapper_review_checks import run_skin_swapper_review_checks
                run_skin_swapper_review_checks(page, context, url, report, checks)
                from audio_studio_checks import run_audio_studio_checks
                from audio_skim_checks import run_audio_skim_checks
                run_audio_skim_checks(context, url, checks)
                run_audio_studio_checks(context, url, checks)
                from review_followup_checks import run_review_followup_checks
                run_review_followup_checks(context, url, report, checks)
                from empty_assets_motion_checks import run_empty_assets_motion_checks
                run_empty_assets_motion_checks(page, context, url, report, checks)
                from logo_motion_checks import run_logo_motion_checks
                print("Browser stage: Logo replay", flush=True)
                run_logo_motion_checks(page, context, url, report, checks)
                from glyph_surfaces_checks import run_glyph_surfaces_checks
                run_glyph_surfaces_checks(page, context, url, report, checks)

                from release_interface_checks import run_release_interface_checks
                run_release_interface_checks(page, context, browser, url, report, checks)

                from navigation_checks import run_navigation_checks
                print("Browser stage: Navigation", flush=True)
                run_navigation_checks(context, url, report, checks)

                # Real backend CRUD, with encoded project header rather than a mock bridge.
                result = page.evaluate("""async () => {
                    const post = (url, data, project='Smoke A') => atelierFetch(url, {
                      method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(data)
                    }, project).then(r=>r.json());
                    await post('/api/project/select', {name:'Smoke B'});
                    const saved = await post('/api/project/asset_selection', {deselected:['Test/Texture']});
                    const blocked = await post('/api/project/delete', {name:'../outside'});
                    return {saved, blocked};
                }""")
                assert result['saved']['ok'] and not result['blocked']['ok'], result
                assert R._project_meta.get_deselected(str(Path(R.PROJECTS_ROOT, 'Smoke A'))) == {'Test/Texture'}
                checks.append('Real HTTP project writes stay in their originating project; traversal rejected')

                calls = []
                def save_response(route):
                    body = route.request.post_data_json
                    calls.append((body, route.request.headers.get('x-atelier-project')))
                    route.fulfill(json={'ok': 'Body' in body['game_rel'], 'error': 'Simulated disk failure'})
                page.route('**/api/material_save', save_response)
                page.evaluate('__vp.seed()')
                page.evaluate('__vp.save()')
                state = page.evaluate('__vp.state()')
                assert list(state['edited']) == ['Hair'] and not state['saving'], state
                assert all(h == 'Smoke%20A' for _, h in calls), calls
                assert 'retained' in page.locator('#viewport-status').inner_text()
                checks.append('Partial save failure retains the failed draft and captures the project')
                page.unroute('**/api/material_save', save_response)
                page.route('**/api/material_save', lambda route: route.fulfill(json={'ok': True}))
                page.evaluate('__vp.save()')
                assert not page.evaluate('__vp.state().edited')
                checks.append('Retry saves the retained draft')

                page.evaluate("""() => {
                    __vp.seed();
                    window.__oldFetch = window.atelierFetch;
                    window.__pendingSaves = [];
                    window.atelierFetch = (url, ...args) => url === '/api/material_save'
                        ? new Promise(resolve => window.__pendingSaves.push(resolve))
                        : window.__oldFetch(url, ...args);
                    void __vp.save();
                    __vp.edit('Body', [0,0,1,1]);
                }""")
                try:
                    assert page.evaluate('__vp.canLeave()') is False
                    for index in range(2):
                        page.wait_for_function('index => __pendingSaves.length > index', arg=index)
                        page.evaluate('index => __pendingSaves[index]({json:async()=>({ok:true})})', index)
                    page.wait_for_function('!__vp.state().saving')
                    state = page.evaluate('__vp.state()')
                    assert not state['saving'] and state['edited'] == {'Body': {'Tint': [0, 0, 1, 1]}}, state
                finally:
                    page.evaluate('window.atelierFetch = window.__oldFetch')
                checks.append('Edits made during Save survive; leaving while saving is blocked')

                assert page.evaluate('__vp.staleTexture()')
                checks.append('An old texture response cannot overwrite a newer material set')
                page.evaluate("__streams[0].dispatchEvent(new Event('error'))")
                page.wait_for_timeout(2200)
                assert page.evaluate('__streams.length') == 1
                checks.append('SSE error does not create duplicate EventSource connections')
                if args.mesh:
                    mesh_bytes = args.mesh.read_bytes()
                    page.route('**/api/model_gltf?*', lambda route: route.fulfill(
                        body=mesh_bytes, content_type='model/gltf-binary'))
                    page.route('**/api/skin_materials', lambda route: route.fulfill(
                        json={'ok': True, 'materials': {}}))
                    page.route('**/api/browse_material_dirs?*', lambda route: route.fulfill(json={'dirs': []}))
                    page.evaluate('__vp.revert()')
                    stats = []
                    for index in range(3):
                        page.evaluate("AtelierViewport.openMesh('Characters/1029/1029100/Meshes/10291/SK_10291_1029100', 'Native mesh smoke')")
                        page.wait_for_function("document.getElementById('viewport-loading').style.display === 'none'")
                        page.wait_for_timeout(300)
                        if index == 0:
                            page.screenshot(path=str(report / 'native-mesh-preview.png'))
                        page.evaluate('AtelierViewport.close()')
                        stats.append(page.evaluate('__vp.renderStats()'))
                    assert all(not s['animating'] for s in stats), stats
                    assert stats[-1]['geometries'] <= stats[0]['geometries'], stats
                    assert stats[-1]['textures'] <= stats[0]['textures'], stats
                    checks.append('Real decoded GLB renders; three reopen/close cycles stop animation and release geometry')
                from assembly_browser_checks import run_assembly_checks
                print("Browser stage: Assembly", flush=True)
                run_assembly_checks(context, url, report, checks)
                from skin_vfx_browser_checks import run_skin_vfx_checks
                print("Browser stage: Skin VFX", flush=True)
                run_skin_vfx_checks(context, url, report, checks)
                assert not errors, errors

                # Capture the original frontend against the same deterministic fixture data.
                base_page = context.new_page()
                base_page.on('pageerror', lambda error: errors.append(error.stack or str(error)))
                base_page.set_viewport_size({'width': 1400, 'height': 900})
                def original(file, mime):
                    # Disposable suite copies have no Git metadata. Read only
                    # the historical comparison from the originating checkout.
                    source = subprocess.run(['git', 'show', f'2a3f4e2:gui/{file}'],
                        cwd=Path(os.environ.get('ATELIER_CHECK_SOURCE_ROOT', ROOT)),
                        capture_output=True, check=True).stdout
                    return lambda route: route.fulfill(body=source, content_type=mime)
                base_page.route(url + '/', original('index.html', 'text/html'))
                base_page.route('**/static/app.js', original('app.js', 'text/javascript'))
                # The historical HTML lacks today's Studio controls. Keep its viewer in sync.
                base_page.route('**/static/viewport.js', original('viewport.js', 'text/javascript'))
                base_page.route('**/static/style.css', original('style.css', 'text/css'))
                base_page.route('**/static/vendor/lucide/lucide.min.js', original('vendor/lucide/lucide.min.js', 'text/javascript'))
                base_page.goto(url)
                base_page.wait_for_selector('#grid-area .folder-card, #grid-area .card')
                base_page.screenshot(path=str(report / 'baseline-1400x900.png'))
                browser.close()
                assert not errors, errors
            (report / 'results.json').write_text(json.dumps({'checks': checks, 'page_errors': errors}, indent=2))
            for check in checks:
                print('PASS ' + check)
        finally:
            server.shutdown()
            server.server_close()
            R._observer.stop()
            R._observer.join()


if __name__ == '__main__':
    main()
