# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Real Atelier controls and styles, isolated synthetic jobs. Never touch installed mods."""
from pathlib import Path
import re
import unittest

from playwright.sync_api import expect, sync_playwright

GUI = Path(__file__).resolve().parents[1] / 'gui'


class JobRoutesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pw = sync_playwright().start()
        cls.addClassCleanup(pw.stop)
        cls.browser = pw.chromium.launch()
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        page = self.page = self.browser.new_page(viewport={'width': 819, 'height': 614})
        self.addCleanup(page.close)
        page.set_default_timeout(2500)
        html = (GUI / 'index.html').read_text(encoding='utf-8')
        toolbar = html[html.index('<div id="topbar">'):html.index('<div class="notice-banner"')]
        panel = html[html.index('<div class="overlay" id="repatch-overlay">'):html.index('Open a mod: a page on the identity ground')]
        progress = html[html.index('<div class="overlay" id="prog-overlay">'):html.index('<div class="overlay" id="material-overlay">')]
        page.set_content(toolbar + '<button id="install-btn">Review mod</button>' + progress + panel)
        for sheet in re.findall(r'<link rel="stylesheet" href="/static/([^"]+)"', html):
            page.add_style_tag(path=GUI / sheet)
        page.evaluate("""() => {
            window.project = 'Outfit';
            window.atelierProject = () => project;
            window.jobs = [];
            window.posts = [];
            window.atelierFetch = async (url, opts) => {
                if (opts.method === 'POST') posts.push([url, JSON.parse(opts.body)]);
                if (url === '/api/repatch') return new Promise(resolve => {
                    window.reply = answer => resolve({ok:true,json:async()=>answer});
                });
                const data = url === '/api/jobs' ? {jobs:jobs.filter(job=>job.project===project)}
                    : {ok:true,job:jobs.find(job => job.id!==window.gone && url.endsWith('/'+job.id) && job.project===project)};
                return {ok:true, json:async()=>structuredClone(data)};
            };
        }""")
        for script in ('preferences.js', 'motion/timing.js', 'job-tools.js', 'repatcher.js', 'review-tables.js', 'export-review.js', 'costume-textures.js', 'import-dialog.js', 'dialog.js'):
            page.add_script_tag(path=GUI / script)
        page.evaluate("document.dispatchEvent(new Event('DOMContentLoaded'))")
        self.check = page.locator('#repatch-batch')
        self.save = page.locator('#repatch-fix-folder')
        self.replace = page.locator('#repatch-replace-folder')
        self.result = page.locator('#repatch-result')
        self.activity = page.locator('#job-activity')

    def test_export_keeps_activity_summary_live_without_building_hidden_history(self):
        page = self.page
        page.evaluate("""async () => {
            const snapshot = {project,modName:'Body',included:[{game_rel:'Body'}],excluded:[]};
            AtelierExportReview.open(snapshot,{});
            AtelierExportReview.start(snapshot);
            jobs.push({id:'body', project,kind:'export',label:'Export Body',state:'running',
                       stage:'Building mesh Body',updated:1});
            await AtelierJobs.refresh();
        }""")
        expect(self.activity.locator('.activity-summary')).to_have_text('Building mesh Body')
        expect(page.locator('.job-row')).to_have_count(0)
        page.evaluate("""async () => {
            Object.assign(jobs[0], {state:'succeeded',stage:'Finished',updated:2,result:{ok:true}});
            await AtelierJobs.refresh();
        }""")
        expect(self.activity.locator('.activity-summary')).to_be_hidden()
        expect(page.locator('.job-row')).to_have_count(0)
        page.keyboard.press('Escape')
        self.activity.click()
        expect(page.locator('.job-row')).to_contain_text('Export Body')
        expect(page.locator('.job-state')).to_contain_text('succeeded')

    def test_activity_retains_actual_stage_and_trace_disclosure(self):
        page = self.page
        page.set_viewport_size({'width': 1024, 'height': 768})
        page.emulate_media(reduced_motion='reduce')
        page.evaluate("""async () => {
            jobs = [{id:'export-a',project,kind:'export',label:'Export A',state:'running',
                     stage:'Encoding texture Body',updated:1,current:2,total:5,can_cancel:true,
                     export_trace:[{phase:'prepare',state:'ended',offset_ms:0,duration_ms:250},
                                   {phase:'build',state:'running',offset_ms:250}]}];
            await AtelierJobs.refresh();
        }""")
        expect(self.activity.locator('.activity-summary')).to_have_text('Building assets · 2 / 5')
        self.activity.click()
        trace = page.locator('.job-trace')
        summary = trace.locator('summary')
        summary.focus()
        page.keyboard.press('Enter')
        expect(trace).to_have_attribute('open', '')
        expect(trace).to_contain_text('0.25 s')
        expect(trace.locator('.job-trace-bar')).to_have_count(1)
        trace.locator('.job-trace-stage').first.evaluate('(node) => window.firstTraceRow = node')
        expect(trace).not_to_contain_text('Packing')
        page.evaluate("""async () => {
            Object.assign(jobs[0], {stage:'Packing mod containers…',current:0,total:0,updated:2});
            Object.assign(jobs[0].export_trace[1], {state:'ended',duration_ms:900});
            jobs[0].export_trace.push({phase:'pack',state:'running',offset_ms:1150});
            await AtelierJobs.refresh();
        }""")
        expect(summary).to_be_focused()
        expect(trace).to_have_attribute('open', '')
        expect(trace).to_contain_text('Packing files')
        self.assertTrue(trace.locator('.job-trace-stage').first.evaluate('(node) => node === firstTraceRow'))
        expect(trace.locator('.job-trace-bar')).to_have_count(2)
        first, second = trace.locator('.job-trace-bar').evaluate_all(
            "(bars) => bars.map(bar => parseFloat(bar.style.getPropertyValue('--trace-offset')))"
        )
        self.assertEqual(first, 0)
        self.assertAlmostEqual(second, 250 / 1150 * 100)
        expect(self.activity.locator('.activity-summary')).to_have_text('Packing files')
        page.evaluate("""async () => {
            Object.assign(jobs[0], {state:'failed',stage:'Failed',error:'Pack failed',updated:3});
            Object.assign(jobs[0].export_trace[2], {state:'failed',duration_ms:1200});
            await AtelierJobs.refresh();
        }""")
        expect(trace).to_have_attribute('open', '')
        expect(trace).to_contain_text('Failed · 1.20 s')
        expect(page.locator('.job-recovery')).to_be_visible()
        expect(self.activity.locator('.activity-summary')).to_be_hidden()
        page.keyboard.press('Enter')
        expect(trace).not_to_have_attribute('open', '')
        expect(summary).to_be_focused()

    def test_success_receipt_keeps_readable_ink_and_a_stable_status_edge(self):
        page = self.page
        for theme in ('light', 'dark'):
            measured = page.evaluate('''theme => {
                document.documentElement.dataset.theme = theme;
                const review = {project,modName:'Completed build',copyToMods:true,modsPath:'D:/Test/mods',
                    included:[],excluded:[],skipped:0};
                AtelierExportReview.open(review,{});
                const panel = document.querySelector('.export-review-modal');
                const beforeWidth = getComputedStyle(panel).borderTopWidth;
                AtelierExportReview.finish(review,{ok:true,installed_dir:'D:/Test/mods',applied:['tex T_Painted'],skipped:[]});
                const heading = panel.querySelector('h2');
                const copy = panel.querySelector('.export-review-copy');
                const close = [...panel.querySelectorAll('.export-review-actions button')]
                    .find(button => button.textContent === 'Close');
                const style = getComputedStyle(panel);
                // A canvas resolves CSS Color 4 mixes to sRGB for the WCAG calculation.
                const ctx = document.createElement('canvas').getContext('2d',{willReadFrequently:true});
                const pixel = color => {
                    ctx.clearRect(0,0,1,1);
                    ctx.fillStyle = color;
                    ctx.fillRect(0,0,1,1);
                    return Array.from(ctx.getImageData(0,0,1,1).data);
                };
                const luminance = rgba => rgba.slice(0,3).map(c=>c/255)
                    .map(c=>c<=.04045 ? c/12.92 : ((c+.055)/1.055)**2.4)
                    .reduce((sum,c,i)=>sum+c*[.2126,.7152,.0722][i],0);
                const background = pixel(style.backgroundColor);
                const probe = document.createElement('span');
                probe.style.color = 'var(--studio-success)';
                panel.append(probe);
                const expectedEdge = getComputedStyle(probe).color;
                probe.remove();
                const contrasts = [heading,copy,close].map(el=>{
                    const state = getComputedStyle(el);
                    const own = pixel(state.backgroundColor);
                    const surface = background.map((v,i)=>v*(1-own[3]/255)+own[i]*own[3]/255);
                    const a = luminance(pixel(state.color)), b = luminance(surface);
                    return (Math.max(a,b)+.05)/(Math.min(a,b)+.05);
                });
                return {background, backgroundImage:style.backgroundImage, beforeWidth,
                    afterWidth:style.borderTopWidth, edge:style.borderTopColor, expectedEdge, contrasts};
            }''', theme)
            self.assertEqual(measured['backgroundImage'], 'none', measured)
            self.assertEqual(measured['background'][3], 255, measured)
            self.assertEqual(measured['beforeWidth'], measured['afterWidth'], measured)
            self.assertEqual(measured['afterWidth'], '2px', measured)
            self.assertEqual(measured['edge'], measured['expectedEdge'], measured)
            self.assertGreaterEqual(min(measured['contrasts']), 4.5, measured)
            page.get_by_role('button',name='Close',exact=True).click()

    def test_saved_preview_uses_readable_ink_for_the_light_outline(self):
        self.page.evaluate('''() => {
            document.documentElement.dataset.theme = 'light';
            document.body.insertAdjacentHTML('beforeend', '<div class="material-hero-plate" data-peeking="true"></div>');
        }''')
        plate = self.page.locator('.material-hero-plate')
        self.assertTrue(plate.evaluate('''el => {
            const probe = document.createElement('span');
            probe.style.color = 'var(--text)';
            el.append(probe);
            return getComputedStyle(el).outlineColor === getComputedStyle(probe).color;
        }'''))

    def test_export_route_retains_exact_steps_and_quiet_failure(self):
        page = self.page
        page.set_viewport_size({'width': 405, 'height': 395})
        page.emulate_media(reduced_motion='reduce', forced_colors='active')
        page.evaluate("""() => {
            window.review = {project, modName:'Fixture', included:[], excluded:[], groups:[],
                             profiles:[], skipped:0, copyToMods:false};
            AtelierExportReview.open(review, {});
            AtelierExportReview.start(review);
            window.job = {project, id:'one', kind:'export', state:'running', stage:'Preparing…',
                          can_cancel:true, updated:1};
            AtelierExportReview.attachJob(review, job);
        }""")
        rail = page.locator('.export-phase-rail')
        expect(rail).to_be_hidden()
        page.evaluate("""() => {
            job.export_trace=[{phase:'prepare',state:'ended',offset_ms:0,duration_ms:200},
                {phase:'build',state:'running',offset_ms:200}];
            AtelierExportReview.attachJob(review, job);
            window.firstStop=document.querySelector('.export-phase-stop');
        }""")
        expect(rail).to_be_visible()
        first = rail.locator('.export-phase-stop').first
        for direction in ('ltr', 'rtl'):
            rail.evaluate("(el, direction) => el.dir = direction", direction)
            self.assertTrue(first.evaluate('''(el, direction) => {
                const style = getComputedStyle(el, '::after');
                return parseFloat(style.transformOrigin) ===
                    (direction === 'ltr' ? 0 : parseFloat(style.width));
            }''', direction), 'The phase connector must grow from its inline start')
        rail.evaluate("el => el.removeAttribute('dir')")
        expect(rail.locator('[aria-current="step"]')).to_contain_text('Build')
        expect(rail).not_to_contain_text('Release kit')
        page.evaluate("""() => {
            AtelierExportReview.jobProgress({...job, id:'other', updated:50,
                export_trace:[{phase:'kit',state:'running',offset_ms:0}]});
            AtelierExportReview.jobProgress({...job, updated:0, export_trace:[]});
            AtelierExportReview.jobProgress({...job, state:'failed', updated:2, export_trace:[
                job.export_trace[0], {phase:'build',state:'ended',offset_ms:200,duration_ms:300},
                {phase:'pack',state:'failed',offset_ms:500,duration_ms:400}]});
            AtelierExportReview.finish(review, {ok:false,error:'Packing failed'});
        }""")
        expect(page.locator('#export-review-title')).to_have_text('Export failed')
        expect(rail.locator('[data-phase-state="failed"]')).to_contain_text('Pack')
        expect(rail.locator('[data-phase-state="failed"]')).to_contain_text('Failed')
        expect(rail.locator('[aria-current]')).to_have_count(0)
        self.assertTrue(page.evaluate("firstStop === document.querySelector('.export-phase-stop')"))
        expect(page.locator('canvas.north-star-stage')).to_have_count(0)
        self.assertTrue(rail.evaluate('(node) => node.scrollWidth <= node.clientWidth'))
        page.get_by_role('button', name='Close', exact=True).click()
        page.evaluate("AtelierExportReview.open(review, {}); AtelierExportReview.start(review)")
        expect(rail).to_be_hidden()

    def test_export_reports_only_real_optional_branches_and_retains_receipt(self):
        page = self.page
        page.set_viewport_size({'width': 1024, 'height': 768})
        page.evaluate("""() => {
            window.review = {project, modName:'Fixture', included:[], excluded:[], groups:[],
                             profiles:[], skipped:0, copyToMods:false};
            AtelierExportReview.open(review, {});
            AtelierExportReview.start(review);
            window.phases = [{phase:'publish',state:'ended',offset_ms:0,duration_ms:555},
                            {phase:'kit',state:'running',offset_ms:555}];
            window.job = {project, id:'one', kind:'export', label:'Export mod', state:'running',
                          stage:'Writing release kit…', can_cancel:false, updated:1, export_trace:phases};
            AtelierExportReview.attachJob(review, job);
            window.railBefore=document.querySelector('.export-phase-rail');
        }""")
        rail = page.get_by_role('list', name='Recorded export stages')
        expect(rail.locator('[aria-current=step]')).to_contain_text('Release kit')
        page.evaluate("""async () => {
            const result = {ok:true,pak_path:'exports/Fixture_P.pak',release_kit:{kit_dir:'exports/FixtureKit'}};
            phases[1] = {...phases[1],state:'ended',duration_ms:340};
            Object.assign(job,{state:'succeeded',updated:2,result});
            AtelierExportReview.jobProgress(job);
            AtelierExportReview.finish(review,result);
            jobs = [job];
            await AtelierJobs.refresh();
        }""")
        expect(page.locator('#export-review-title')).to_have_text('Mod exported')
        expect(rail.locator('[data-phase-state="ended"]')).to_have_count(2)
        expect(rail).not_to_contain_text('Install check')
        expect(page.get_by_text('exports/FixtureKit', exact=True)).to_be_visible()
        self.assertTrue(rail.evaluate('(node) => node === railBefore'))
        page.get_by_role('button', name='Close', exact=True).click()
        self.activity.click()
        stage_details = page.locator('.job-trace')
        stage_details.locator('summary').click()
        branch = stage_details.locator('.job-trace-branch')
        expect(branch).to_be_visible()
        expect(branch).to_contain_text('Writing release kit')
        expect(branch).to_contain_text('0.34 s')
        expect(branch).not_to_contain_text('Checking installation')

    def test_identical_foreground_poll_cannot_keep_a_pruned_activity_job(self):
        page = self.page
        page.evaluate("""async () => {
            jobs = [{id:'same', project, kind:'export', label:'Export A', state:'running',
                     stage:'Packing', updated:42, created:40}];
            await AtelierJobs.refresh();
            await new Promise(resolve => { void AtelierJobs.follow('same', project, resolve); });
            jobs = [];
            await AtelierJobs.refresh();
        }""")
        self.assertFalse(page.evaluate("!!AtelierJobs.current('export', project, 'same')"))
        expect(self.activity).to_have_accessible_name('Activity')

    def test_folder_chrome_remains_centred_during_transient_block_layout(self):
        # The Windows CI failure had a correctly sized modal at the left
        # edge for its first reading (x=1), before flex centring (x=381).
        # Exercise that formatting context deterministically without
        # delaying the existing immediate-open/result regression.
        page = self.page
        for width, height, motion in ((1440,900,'no-preference'), (1024,768,'reduce'),
                                      (819,614,'no-preference'), (640,480,'reduce'),
                                      (536,421,'reduce'), (429,400,'reduce')):
            with self.subTest(size=(width,height), motion=motion):
                page.set_viewport_size({'width':width, 'height':height})
                page.emulate_media(reduced_motion=motion)
                states = page.evaluate("""() => {
                    openRepatcher({repairFolder:true});
                    const overlay = document.querySelector('#repatch-overlay');
                    const head = overlay.querySelector('.repatch-head');
                    const rect = () => {
                        const r = head.getBoundingClientRect();
                        return {x:r.x, y:r.y, width:r.width, height:r.height,
                                display:getComputedStyle(overlay).display,
                                focused:document.activeElement.id};
                    };
                    const normal = rect();
                    // Emulate the observed uncentred first layout, independent
                    // of the local Chromium version's display transition timing.
                    overlay.style.setProperty('transition', 'none', 'important');
                    overlay.style.setProperty('display', 'block', 'important');
                    const transient = rect();
                    overlay.style.removeProperty('display');
                    const restored = rect();
                    overlay.style.removeProperty('transition');
                    return {normal,transient,restored};
                }""")
                try:
                    normal, transient, restored = (states[k] for k in ('normal','transient','restored'))
                    self.assertEqual(transient['display'], 'block')
                    self.assertEqual(restored['display'], 'flex')
                    for state in (normal, transient, restored):
                        self.assertAlmostEqual(state['x'] + state['width']/2, width/2, delta=1)
                        self.assertEqual(state['focused'], 'repatch-batch')
                        self.assertAlmostEqual(state['y'], normal['y'], delta=1)
                        self.assertAlmostEqual(state['width'], normal['width'], delta=1)
                        self.assertAlmostEqual(state['height'], normal['height'], delta=1)
                finally:
                    page.locator('#repatch-close').click()

    def test_folder_chrome_is_stationary_even_for_an_immediate_result(self):
        page = self.page
        # Start at the first layout, not after Playwright has waited for any
        # entrance motion. Sample the real controls, not the growing report.
        page.evaluate("""() => {
            window.positions = () => Object.fromEntries([
                '.repatch-head','#repatch-title','#repatch-pick-folder','#repatch-batch',
                '#repatch-fix-folder','#repatch-replace-folder'
            ].map(sel => {
                const r = document.querySelector(sel).getBoundingClientRect();
                return [sel,[r.x,r.y,r.right,r.bottom]];
            }));
        }""")
        for width, height, motion in ((1440,900,'no-preference'), (1024,768,'reduce'),
                                      (819,614,'no-preference'), (640,480,'reduce'),
                                      (536,421,'reduce'), (429,400,'reduce')):
            with self.subTest(size=(width,height), motion=motion):
                page.set_viewport_size({'width':width, 'height':height})
                page.emulate_media(reduced_motion=motion)
                start = page.evaluate("""() => {
                    openRepatcher({repairFolder:true});
                    window.framesSeen = [];
                    const sample = () => {
                        framesSeen.push(positions());
                        window.nextSample = requestAnimationFrame(sample);
                    };
                    sample();
                    return framesSeen[0];
                }""")
                try:
                    self.check.press('Enter')
                    expect(self.save).to_be_disabled()
                    page.evaluate("""reply({ok:true,checked:394,fixable:394,folder_token:'check',
                        packages:Array.from({length:394},(_,i)=>({name:'Coat '+i,id:'m'+i,ready:true}))})""")
                    expect(self.save).to_be_focused()
                    expect(self.save).to_be_enabled()
                    self.replace.check()
                    pane = self.result.locator('.repatch-mod-list')
                    # Enough space to see more than a single status line; the
                    # report must also remain usable after scrolling to its end.
                    self.assertGreaterEqual(self.result.evaluate('el => el.clientHeight'), 100)
                    pane.evaluate('el=>el.scrollTop=el.scrollHeight')
                    diagnostics = self.result.get_by_role('button', name='Copy repair diagnostics')
                    diagnostics.focus()
                    expect(diagnostics).to_be_in_viewport(ratio=1)
                    expect(self.check).to_be_in_viewport(ratio=1)
                    expect(self.save).to_be_in_viewport(ratio=1)
                    self.save.press('Enter')
                    expect(self.save).to_be_disabled()
                    page.evaluate("""reply({ok:true,fixed:394,
                        packages:[{name:'Coat 0',fixed:true,backup:'backed up'}]})""")
                    expect(self.result).to_contain_text('394 mods replaced')
                    expect(self.check).to_be_focused()
                    samples = page.evaluate('()=>[...framesSeen, positions()]')
                    for selector, rect in start.items():
                        distance = max(abs(b-a) for frame in samples
                                       for a,b in zip(rect, frame[selector]))
                        self.assertLessEqual(distance, 2, (selector, rect, samples[-1][selector]))
                    self.assertTrue(page.locator('.repatch-body').evaluate(
                        'e => !e.scrollTop && e.scrollWidth<=e.clientWidth'))
                finally:
                    page.evaluate('cancelAnimationFrame(nextSample)')
                    page.locator('#repatch-close').click()

    def test_short_window_keeps_the_chosen_folder_and_review_reachable(self):
        page = self.page
        page.emulate_media(reduced_motion='reduce')
        folder = 'D:/Fixture/' + 'A long folder name/' * 8 + 'Chosen'
        for width, height in ((536,421),(429,400),(429,225)):
            with self.subTest(size=(width,height)):
                page.set_viewport_size({'width':width,'height':height})
                page.evaluate("""path=>{
                    window.api = async () => ({ok:true,path});
                    openRepatcher();
                }""",folder)
                page.locator('#repatch-pick-folder').press('Enter')
                expect(page.locator('#repatch-file')).to_have_text(folder)
                expect(page.locator('#repatch-batch-hint')).to_be_hidden()
                self.check.press('Enter')
                page.evaluate("""reply({ok:true,checked:1,fixable:1,folder_token:'review',
                    packages:[{id:'a',name:'Coat',ready:true}]})""")
                row = self.result.get_by_label('Coat')
                row.focus()
                expect(row).to_be_in_viewport(ratio=1)
                diagnostics = self.result.get_by_role('button', name='Copy repair diagnostics')
                diagnostics.focus()
                expect(diagnostics).to_be_in_viewport(ratio=1)
                self.save.focus()
                expect(self.save).to_be_in_viewport(ratio=1)
                expect(page.locator('#repatch-close')).to_be_in_viewport(ratio=1)
                page.keyboard.press('Escape')

    def test_replace_names_the_exact_commit_even_when_selected_mods_are_filtered_out(self):
        page = self.page
        page.evaluate('openRepatcher({repairFolder:true})')
        self.check.click()
        page.evaluate("""reply({ok:true,checked:5,fixable:2,copyable:3,folder_token:'exact',
            packages:[{id:'a',name:'Coat',ready:true},{id:'b',name:'Hat',ready:true},
                {id:'zip',name:'Archive',copy_only:'Extract first'},
                {name:'Uncertain',issues:['No exact match']},{name:'Skipped',skipped:'VFX'}]})""")
        self.replace.check()
        expect(self.save).to_have_accessible_name('Back up and replace 2 mods')
        expect(self.result.get_by_label('Archive')).to_be_disabled()
        expect(self.result.get_by_label('Uncertain')).to_have_count(0)
        self.result.get_by_role('searchbox').fill('Coat')
        self.result.get_by_label('Coat').uncheck()
        expect(self.result).to_contain_text('1 selected outside this filter')
        expect(self.save).to_have_text('Back up and replace 1 mod')
        self.result.get_by_role('searchbox').clear()
        self.result.get_by_label('Hat').uncheck()
        expect(self.save).to_be_disabled()
        expect(self.save).to_have_accessible_description(re.compile('Select.*mod'))
        self.replace.uncheck()
        expect(self.save).to_have_text('Save copies')
        expect(self.result.get_by_label('Archive')).to_be_checked()
        self.result.get_by_label('Hat').check()
        self.replace.check()
        self.save.click()
        self.assertEqual(page.evaluate('posts.at(-1)[1]'), {
            'folder_repair':True, 'folder_action':'fix', 'package_ids':['b'],
            'folder_token':'exact', 'background':True})
        page.evaluate("""reply({ok:false,needs_check:true,error:'The folder or game changed.'})""")
        expect(self.save).to_be_disabled()
        expect(self.replace).not_to_be_checked()
        expect(self.result).to_contain_text('The folder or game changed.')
        expect(self.save).to_have_accessible_description(re.compile('Check the folder again'))
        expect(self.check).to_be_focused()

    def test_stale_or_inconsistent_folder_selection_never_offers_replace(self):
        page = self.page
        page.evaluate('openRepatcher({repairFolder:true})')
        for bad in ({'id':'a','name':'Duplicate','ready':True},
                    {'id':'b','name':'Uncertain','ready':True,'issues':['Not an exact match']},
                    {'id':'b','name':'Archive','ready':True,'copy_only':'Extract first'}):
            self.check.click()
            page.evaluate("""row=>reply({ok:true,checked:2,fixable:2,folder_token:'unusable',
                packages:[{id:'a',name:'Coat',ready:true},row]})""",bad)
            expect(self.save).to_be_disabled()
            expect(self.save).to_have_accessible_description('Selection unavailable. Check the folder again.')
            expect(self.result.get_by_role('checkbox')).to_have_count(0)
        self.check.click()
        page.evaluate("""reply({ok:true,checked:1,fixable:1,folder_token:'used',
            packages:[{id:'a',name:'Coat',ready:true}]})""")
        self.replace.check()
        page.evaluate("window.project='Another'")
        self.save.click()
        expect(self.save).to_be_disabled()
        expect(self.replace).not_to_be_checked()
        expect(self.save).to_have_accessible_description(re.compile('Project changed'))
        self.assertTrue(page.evaluate("posts.every(([,p])=>p.folder_action==='check')"))

    def test_cancel_does_not_steal_focus_or_leave_the_previous_review_armed(self):
        page = self.page
        page.evaluate('openRepatcher({repairFolder:true})')
        self.check.click()
        page.evaluate("""reply({ok:true,checked:1,fixable:1,folder_token:'used',
            packages:[{id:'a',name:'Coat',ready:true}]})""")
        self.replace.check()
        self.check.click()
        close = page.locator('#repatch-close')
        close.focus()
        page.evaluate("""reply({ok:false,cancelled:true,error:'Operation cancelled.'})""")
        expect(close).to_be_focused()
        expect(self.save).to_be_disabled()
        expect(self.replace).not_to_be_checked()
        expect(self.result).to_contain_text('Operation cancelled.')
        expect(self.save).to_have_accessible_description(re.compile('Check the folder again'))
        self.assertTrue(page.evaluate("posts.every(([,p])=>p.folder_action==='check')"))

    def test_next_action_only_promotes_verified_eligible_copies(self):
        page = self.page
        page.evaluate('openRepatcher({repairFolder:true})')
        expect(self.check).to_be_focused()
        for invoke in ('keyboard', 'mouse'):
            self.check.press('Enter') if invoke == 'keyboard' else self.check.click()
            expect(self.save).to_be_disabled()
            self.assertFalse(self.save.evaluate("b=>b.classList.contains('primary')"))
            page.evaluate("""reply({ok:true, checked:394, fixable:393, folder_token:'exact',
                packages:Array.from({length:394}, (_,i) => i===0
                    ? {name:'Needs attention.pak',issues:['Unknown material']}
                    : {name:'Coat '+i+'.pak',id:'coat'+i,ready:true})})""")
            expect(self.save).to_be_focused()
            expect(self.save).to_have_class(re.compile(r'\bprimary\b'))
            self.assertFalse(self.check.evaluate("b=>b.classList.contains('primary')"))
            expect(self.check).to_have_text('Check again')
            expect(self.result.locator('.repatch-mod-list > *')).to_have_count(394)
            expect(self.result.locator('.repatch-row-warning')).to_have_count(1)
            expect(self.result.locator('.repatch-row-warning')).to_contain_text('Needs review')
            pane = self.result.locator('.repatch-mod-list')
            self.assertTrue(pane.evaluate('el=>el.scrollHeight>el.clientHeight && el.clientHeight>60'))
            pane.evaluate('el=>el.scrollTop=el.scrollHeight')
            for node in (self.check, self.save, self.result.locator('.repatch-selection'),
                         self.result.get_by_role('button', name='Copy repair diagnostics')):
                expect(node).to_be_in_viewport(ratio=1)
            self.replace.check()
            self.assertFalse(self.save.evaluate("b=>b.classList.contains('primary')"))
            self.replace.uncheck()
            self.result.get_by_label('Select all').uncheck()
            expect(self.save).to_be_disabled()
            self.assertFalse(self.save.evaluate("b=>b.classList.contains('primary')"))
        self.check.click()
        page.evaluate("""reply({ok:true, checked:1, fixable:0, copyable:1, folder_token:'archive',
            packages:[{name:'Archive.rar',id:'rar',copy_only:'Extract first.'}]})""")
        expect(self.save).to_be_enabled()
        self.assertFalse(self.save.evaluate("b=>b.classList.contains('primary')"))
        expect(self.replace).to_be_disabled()
        self.check.click()
        page.evaluate("""reply({ok:true,checked:1,fixable:0,packages:[{name:'Clean.pak'}]})""")
        expect(self.save).to_be_disabled()
        expect(self.result).to_contain_text('No repairs needed')
        self.assertTrue(page.evaluate("posts.every(([,p])=>p.folder_action==='check')"))

    def test_package_mode_hides_folder_and_retains_safe_checked_subset(self):
        page = self.page
        page.evaluate('openRepatcher({repairFolder:true})')
        expect(page.locator('#repatch-run')).to_be_hidden()
        self.check.click()
        page.evaluate("""reply({ok:true,checked:2,fixable:2,folder_token:'exact',
            packages:[{name:'Cape',id:'a',ready:true},{name:'Boot',id:'b',ready:true}]})""")
        self.result.get_by_label('Boot').uncheck()
        self.replace.check()
        page.get_by_role('button', name='One package', exact=True).click()
        expect(self.check).to_be_hidden()
        expect(self.result).to_be_hidden()
        expect(page.locator('#repatch-run')).to_be_visible()
        page.get_by_role('button', name='Installed mods', exact=True).click()
        expect(self.replace).not_to_be_checked()
        expect(self.result.get_by_label('Boot')).not_to_be_checked()
        expect(self.result).to_contain_text('1 of 2 selected')
        self.save.click()
        self.assertEqual(page.evaluate('posts.at(-1)[1]'), {
            'folder_repair': True, 'folder_action': 'copy', 'folder_token': 'exact',
            'package_ids': ['a'], 'background': True,
        })

    def test_session_handoffs_are_project_bound_and_settle_once(self):
        page = self.page
        page.evaluate("""() => {
            window.preview = AtelierJobs.beginLocal('preview', 'Outfit model');
            preview.update('Waiting for geometry');
            window.capture = AtelierJobs.beginLocal('capture', 'Save portrait');
            capture.update('Encoding');
        }""")
        self.activity.click()
        expect(page.locator('.job-row')).to_have_count(2)
        expect(page.locator('.job-activity-button .activity-pip')).to_have_text('2')
        page.evaluate("""() => {
            window.first = document.querySelector('[data-job-id="'+preview.id+'"]');
            preview.update('Checking materials');
            capture.finish('failed','Could not save',{ok:false,error:'E_WRITE: 42'});
            capture.finish('succeeded','Stale success',{ok:true});
        }""")
        self.assertTrue(page.evaluate('first.isConnected'))
        expect(page.locator('.job-row').filter(has_text='Checking materials')).to_have_count(1)
        failure = page.locator('.job-row').filter(has_text='Could not save')
        expect(failure.locator('details')).to_contain_text('E_WRITE: 42')
        expect(failure.locator('.job-state')).to_have_text('failed')
        expect(page.locator('.job-row button')).to_have_count(0)
        page.evaluate("project='Other'; AtelierJobs.refresh()")
        expect(page.locator('.job-row')).to_have_count(0)
        page.evaluate("""() => {
            preview.finish('cancelled','Preview closed');
            project='Outfit'; return AtelierJobs.refresh();
        }""")
        expect(page.locator('.job-row')).to_have_count(2)
        expect(page.locator('.activity-pip')).to_have_count(0)
        self.assertEqual(page.evaluate('posts'), [])

    def test_repatch_return_reuses_filtered_details_and_falls_back_if_pruned(self):
        page = self.page
        page.evaluate("""() => {
            jobs.push({id:'previous',project,kind:'repatch',label:'Previous',state:'succeeded',
                result:{ok:true,checked:2,fixable:0,packages:[{name:'Boot'},{name:'Cape'}]}},
                ...Array.from({length:8},(_,i)=>({id:'job'+i,project,kind:'import',
                    label:'Textures '+i,state:'succeeded',stage:'Finished',result:{ok:true}})),
                {id:'scan',project,kind:'repatch',label:'Check mods folder',state:'running',
                    stage:'Checking',current:45,total:100,can_cancel:true});
        }""")
        self.activity.click()
        details = page.locator('.job-folder-details')
        details.locator('summary').click()
        details.get_by_role('searchbox').fill('Boot')
        open_run = page.locator('[data-job-id="scan"] [data-job-action="open"]')
        open_run.scroll_into_view_if_needed()
        scroll = page.locator('.job-body').evaluate('el=>el.scrollTop')
        open_run.press('Enter')
        expect(self.result.locator('progress')).to_have_attribute('value', '44')
        page.get_by_role('button', name='Back to Activity').click()
        expect(open_run).to_be_focused()
        expect(open_run).to_be_in_viewport(ratio=1)
        expect(details.get_by_role('searchbox')).to_have_value('Boot')
        self.assertAlmostEqual(page.locator('.job-body').evaluate('el=>el.scrollTop'), scroll, delta=2)
        open_run.press('Enter')
        page.evaluate("async () => { jobs.pop(); await AtelierJobs.refresh(); }")
        page.keyboard.press('Escape')
        expect(page.locator('#job-title')).to_be_focused()
        expect(page.locator('#job-title')).to_be_in_viewport(ratio=1)
        self.assertFalse(page.evaluate("!!AtelierJobs.current('repatch', project, 'scan')"))
        expect(self.activity).to_have_accessible_name('Activity', timeout=600)
        self.assertEqual(page.evaluate('posts'), [])

    def test_activity_reads_exact_export_not_latest_or_a_removed_result(self):
        page = self.page
        page.evaluate("""() => {
            for (const id of ['a','b']) jobs.push({id, project, kind:'export',
                label:'Export outfit', state:'succeeded', stage:'Finished',updated:1,
                result:{ok:true,pak_path:'Exports/'+id+'/Outfit.pak',applied:[id+' exact asset']}});
        }""")
        self.activity.click()
        a = page.locator('.job-row[data-job-id="a"]')
        b = page.locator('.job-row[data-job-id="b"]')
        panel = page.locator('#export-review-overlay')
        for row, name in ((b,'b'), (a,'a')):
            open_receipt = row.get_by_role('button', name='View this result')
            open_receipt.press('Enter')
            expect(panel).to_be_visible()
            expect(panel).to_contain_text('Exports/'+name+'/Outfit.pak')
            expect(panel).to_contain_text(name+' exact asset')
            expect(panel.locator('#export-review-confirm,#export-review-retry,[data-worklight]')).to_have_count(0)
            expect(panel.get_by_role('button', name='Review current selection')).to_be_visible()
            page.keyboard.press('Escape')
            expect(open_receipt).to_be_focused()
        # Simulate pruning between receiving the history list and opening a receipt.
        page.evaluate("window.gone='a'")
        a.get_by_role('button', name='View this result').click()
        expect(a).to_contain_text('no longer available')
        expect(panel).to_be_hidden()
        page.evaluate("jobs[1].state='unrecognised'")
        b.get_by_role('button', name='View this result').click()
        expect(b).to_contain_text('no longer available', timeout=600)
        expect(panel).to_be_hidden()
        expect(page.locator('#job-overlay')).to_be_visible()
        self.assertEqual(page.evaluate('posts'), [])

    def test_receipt_request_cannot_steal_focus_after_activity_closed(self):
        page = self.page
        page.evaluate("""() => {
            const first = {id:'first',project,kind:'export',label:'Export',state:'succeeded',
                stage:'Done',result:{ok:true,pak_path:'A.pak'}};
            jobs.push(first);
            const original = atelierFetch;
            window.atelierFetch = (...args) => args[0] === '/api/jobs/first'
                ? new Promise(done => {window.release = () => done({ok:true,json:()=>({job:first})})})
                : original(...args);
        }""")
        self.activity.click()
        page.get_by_role('button', name='View this result').click()
        page.keyboard.press('Escape')
        self.activity.click()
        page.evaluate("release()")
        expect(page.locator('#export-review-overlay')).to_be_hidden(timeout=500)
        expect(page.locator('#job-overlay')).to_be_visible()
        self.assertEqual(page.evaluate('posts'), [])

    def test_errors_keep_raw_diagnostics_and_name_the_next_safe_step(self):
        page = self.page
        page.evaluate("""() => {
            jobs.push({id:'cancel',project,kind:'import',label:'Import',state:'cancelled',stage:'Stopped'},
              {id:'tool',project,kind:'export',label:'Export',state:'failed',error:'Missing dependency: Tool X'},
              {id:'format',project,kind:'import',label:'Import',state:'failed',error:'Unsupported file X'});
        }""")
        self.activity.click()
        for key, recovery, raw in (('tool','in Settings','Missing dependency: Tool X'),
                                   ('format','its format','Unsupported file X'),
                                   ('cancel','Check what finished',None)):
            row = page.locator('.job-row[data-job-id="'+key+'"]')
            expect(row.locator('.job-recovery')).to_contain_text(recovery, timeout=600)
            if raw:
                row.get_by_text('Error details').click()
                expect(row.get_by_text(raw)).to_be_visible()
        self.assertEqual(page.evaluate('posts'), [])

    def test_partial_export_receipt_never_reoffers_install_or_retries(self):
        page = self.page
        page.evaluate("""() => {
            jobs.push({id:'copy',project,kind:'export',label:'Export Cape',state:'failed',
              error:'Access denied',stage:'Finished',result:{ok:false,built:true,
                error:'E_READONLY: cannot replace Cape',pak_path:'Exports/Cape.pak'}},
              {id:'warnings',project,kind:'export',label:'Export Coat',state:'succeeded',
                result:{ok:true,install_token:'never-render',pak_path:'Exports/Coat.pak'}});
        }""")
        self.activity.click()
        panel = page.locator('#export-review-overlay')
        for job, text in (('copy','Export built; copy failed'),('warnings','Install decision')):
            row = page.locator('.job-row[data-job-id="'+job+'"]')
            row.get_by_role('button', name='View this result').click()
            expect(panel).to_contain_text(text)
            expect(panel.get_by_text('Install anyway')).to_have_count(0)
            expect(panel.get_by_text('Retry export')).to_have_count(0)
            expect(panel).not_to_contain_text('never-render')
            if job == 'copy':
                expect(panel).to_contain_text('E_READONLY: cannot replace Cape')
            page.get_by_role('button', name='Back to Activity').click()
        self.assertEqual(page.evaluate('posts'), [])

    def test_late_job_binding_updates_visible_controls_once_and_never_crosses_projects(self):
        page = self.page
        page.evaluate("""() => {
            jobs.push({id:'same',project,kind:'import',label:'Import',state:'running',stage:'Starting',can_cancel:true});
            AtelierImportDialog.begin([{}]);
        }""")
        self.activity.click()
        resume = page.get_by_role('button', name='View import progress')
        cancel = page.locator('.job-row [data-job-action="cancel"]')
        expect(cancel).to_be_visible()
        expect(resume).to_have_count(0)
        cancel.focus()
        page.evaluate('AtelierImportDialog.identify(jobs[0]); AtelierImportDialog.identify(jobs[0])')
        expect(resume).to_have_count(1, timeout=600)
        expect(cancel).to_be_focused()
        page.keyboard.press('Escape')
        page.evaluate("""() => {
            project = 'Other';
            jobs.push({...jobs[0],project});
        }""")
        self.activity.click()
        expect(page.locator('.job-body')).to_contain_text('Project: Other')
        expect(cancel).to_be_visible()
        expect(resume).to_have_count(0, timeout=600)
        self.assertEqual(page.evaluate('posts'), [])

    def test_exact_running_import_and_export_resume_and_escape(self):
        page = self.page
        page.evaluate("""() => {
            jobs.push({id:'exact',project,kind:'import',label:'Edit textures',state:'running',stage:'Reading',can_cancel:true});
            AtelierImportDialog.begin([{}]);
            AtelierImportDialog.identify(jobs[0]);
        }""")
        self.activity.press('Enter')
        resume = page.get_by_role('button', name='View import progress')
        resume.press('Enter')
        expect(page.locator('#import-kicker')).to_contain_text('Job exact')
        page.keyboard.press('Escape')
        expect(resume).to_be_focused()
        page.evaluate("""() => {
            const job = {id:'build',project,kind:'export',label:'Export Coat',
                state:'running',stage:'Building textures',can_cancel:true};
            jobs.splice(0,1,job);
            document.getElementById('job-close').click();
            const snapshot = {project,modName:'Coat',included:[{game_rel:'Coat'}],excluded:[]};
            AtelierExportReview.open(snapshot,{refresh:()=>{}});
            AtelierExportReview.start(snapshot);
            AtelierExportReview.attachJob(snapshot,job);
            AtelierExportReview.jobProgress({...job,id:'stale',stage:'Wrong job'});
            AtelierExportReview.jobProgress({...job,project:'Other',stage:'Wrong project'});
        }""")
        expect(page.locator('#export-job-stage')).to_have_text('Building textures')
        page.keyboard.press('Escape')
        self.activity.press('Enter')
        resume = page.locator('.job-row').get_by_role('button', name='View export progress')
        resume.press('Enter')
        expect(page.locator('#export-job-stage')).to_have_text('Building textures')
        page.keyboard.press('Escape')
        expect(resume).to_be_focused()
        self.assertEqual(page.evaluate('posts'), [])

    def test_review_build_and_receipt_keep_the_same_supporting_pane_and_origin(self):
        page = self.page
        page.emulate_media(reduced_motion='reduce')
        page.evaluate("""() => {
            const trigger = document.getElementById('install-btn');
            trigger.addEventListener('click', () => {
                window.snapshot = {project,modName:'Cape',modsPath:'Scratch/mods',copyToMods:false,
                    included:[{name:'Coat',file_type:'texture',game_rel:'Characters/Coat'}],excluded:[]};
                AtelierExportReview.open(snapshot,{refresh:()=>{}, confirm:()=>{}});
            });
        }""")
        trigger = page.locator('#install-btn')
        pane = page.locator('.export-review-modal')
        for width, height in [(1440,900),(900,600),(819,614)]:
            page.set_viewport_size({'width':width,'height':height})
            trigger.press('Enter')
            expect(pane).to_be_visible()
            self.assertEqual(pane.get_attribute('aria-modal'), 'false')
            rect = pane.bounding_box()
            self.assertGreater(rect['x'], width * .32)
            self.assertLessEqual(width - rect['x'] - rect['width'], 24)
            self.assertEqual(page.locator('#export-review-overlay').evaluate('n=>getComputedStyle(n).backdropFilter'), 'none')
            page.evaluate("""() => {
                window.stable = document.querySelector('.export-review-context');
                AtelierExportReview.start(snapshot);
            }""")
            expect(page.locator('.export-review-context')).to_contain_text('Cape')
            expect(page.get_by_role('button',name='Hide',exact=True)).to_be_in_viewport(ratio=1)
            self.assertAlmostEqual(rect['x'], pane.bounding_box()['x'], delta=1)
            page.evaluate("""AtelierExportReview.finish(snapshot,
              {ok:false,built:true,pak_path:'Exports/Cape.pak',error:'Copy failed: Fixture'})""")
            self.assertTrue(page.evaluate("stable.isConnected && stable===document.querySelector('.export-review-context')"))
            self.assertAlmostEqual(rect['x'], pane.bounding_box()['x'], delta=1)
            expect(pane.get_by_role('button', name='Check mods folder')).to_be_in_viewport(ratio=1)
            expect(pane.get_by_role('button', name='Copy diagnostics')).to_be_visible()
            page.keyboard.press('Escape')
            expect(trigger).to_be_focused()
        self.assertEqual(page.evaluate('posts'), [])


if __name__ == '__main__':
    unittest.main()
