# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Real Activity/Repatch surfaces; synthetic job snapshots, no game or folder writes."""
from pathlib import Path
import re
import unittest

from playwright.sync_api import expect, sync_playwright

GUI = Path(__file__).resolve().parents[1] / 'gui'


class RepairActivityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pw = sync_playwright().start()
        cls.addClassCleanup(pw.stop)
        cls.browser = pw.chromium.launch()
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        page = self.page = self.browser.new_page(viewport={'width': 1024, 'height': 768})
        self.addCleanup(page.close)
        html = (GUI / 'index.html').read_text(encoding='utf-8')
        bar = html[html.index('<div id="topbar">'):html.index('<div class="notice-banner"')]
        panel = html[html.index('<div class="overlay" id="repatch-overlay">'):html.index('Open a mod: a page on the identity ground')]
        page.set_content('<!doctype html>' + bar + panel)
        for sheet in re.findall(r'<link rel="stylesheet" href="/static/([^"]+)"', html):
            page.add_style_tag(path=GUI / sheet)
        page.evaluate("""() => {
            window.project = 'Costume';
            window.atelierProject = () => project;
            window.folder = {id:'folder', kind:'repatch', project, label:'Check mods folder',
                state:'running', stage:'Checking Gloves.utoc', can_cancel:true, current:2, total:2,
                skip_mod:{name:'Gloves.utoc',token:'gloves',pending:false}};
            window.jobs = [folder];
            window.posts = [];
            window.atelierFetch = async (url, opts) => {
                if (opts.method === 'POST') posts.push([url,JSON.parse(opts.body)]);
                if (url.endsWith('/skip_mod')) folder.skip_mod.pending = true;
                const data = url === '/api/jobs' ? {jobs} : {ok:true,job:folder};
                return {ok:true, json:async()=>structuredClone(data)};
            };
            window.cues = [];
            const animate = Element.prototype.animate;
            Element.prototype.animate = function(frames, options) {
                if (this.closest('#repatch-overlay')) cues.push([this.getAttribute('class'), options.duration]);
                return animate.call(this,frames,options);
            };
        }""")
        for script in ('preferences.js', 'motion/timing.js', 'motion/north-star.js', 'north-continuity.js',
                       'job-tools.js', 'repatcher.js'):
            page.add_script_tag(path=GUI / script)
        page.evaluate("document.dispatchEvent(new Event('DOMContentLoaded'))")
        self.activity = page.locator('#job-activity')
        self.row = page.locator('.job-row[data-job-id="folder"]')
        self.result = page.locator('#repatch-result')

    def test_keyboard_skip_keeps_the_same_job_or_its_status_not_cancel(self):
        page = self.page
        page.evaluate("""jobs.push({id:'other', project, label:'Import', kind:'import',
            state:'running', stage:'Reading', current:1, total:2, can_cancel:true})""")
        self.activity.press('Enter')
        skip = self.row.get_by_role('button', name='Skip this mod')
        skip.focus()
        page.evaluate("""() => {
            window.first = document.querySelector('.job-row');
            window.unrelated = first.nextElementSibling;
            jobs.reverse(); folder.skip_mod.pending = true;
            return AtelierJobs.refresh();
        }""")
        status = self.row.get_by_role('status')
        expect(status).to_be_focused()
        self.assertTrue(page.evaluate("first.isConnected && unrelated.isConnected"))
        page.evaluate("""() => {
            folder.skip_mod = {name:'Coat.utoc',token:'coat',pending:false};
            folder.stage = 'Checking Coat.utoc'; return AtelierJobs.refresh();
        }""")
        expect(status).to_be_focused()
        page.keyboard.press('Enter')
        self.assertEqual(page.evaluate('posts'), [])
        page.keyboard.press('Tab')
        expect(self.row.get_by_role('button', name='Open Repatch')).to_be_focused()
        page.keyboard.press('Tab')
        expect(skip).to_be_focused()
        page.keyboard.press('Enter')
        expect(self.row.get_by_role('button', name='Skipping this mod')).to_be_disabled()
        expect(status).to_be_focused()
        page.keyboard.press('Enter')
        self.assertEqual(page.evaluate('posts'), [['/api/jobs/folder/skip_mod', {'token':'coat'}]])
        page.evaluate("delete folder.skip_mod; folder.can_cancel = false; AtelierJobs.refresh()")
        expect(status).to_be_focused()
        page.keyboard.press('Escape')
        expect(self.activity).to_be_focused()

    def test_cancel_never_moves_under_a_pointer_that_just_skipped(self):
        page = self.page
        self.activity.click()
        skip = self.row.get_by_role('button', name='Skip this mod')
        cancel = self.row.get_by_role('button', name='Cancel', exact=True)
        before = cancel.bounding_box()['x']
        skip.click()
        expect(self.row.get_by_role('button', name='Skipping this mod')).to_be_disabled()
        page.evaluate("delete folder.skip_mod; AtelierJobs.refresh()")
        self.assertAlmostEqual(cancel.bounding_box()['x'], before, delta=1)
        self.assertFalse(cancel.evaluate("el=>el.matches(':hover')"))

    def test_counted_and_verifying_snapshots_match_across_activity_and_repatch(self):
        page = self.page
        self.activity.click()
        ring = self.activity.locator('.activity-ring')
        self.assertEqual(ring.evaluate("el=>el.style.getPropertyValue('--job-progress')"), '50%')
        expect(self.row.locator('.job-count')).to_have_text('1 of 2 processed')
        self.row.get_by_role('button', name='Open Repatch').press('Enter')
        marker = self.result.locator('.repatch-bookmark')
        expect(marker).to_have_text('Check mods folder')
        expect(self.result.locator('progress')).to_have_attribute('value', '1')
        expect(self.result.locator('.spinner')).to_have_count(0)
        page.evaluate("""() => {
            Object.assign(folder,{stage:'Verifying copies',can_cancel:false,skip_mod:null});
            return AtelierJobs.refresh();
        }""")
        expect(self.activity.locator('.activity-ring.indeterminate')).to_have_count(1)
        expect(self.row.locator('.job-count')).to_be_hidden()
        expect(self.result).to_contain_text('Verifying copies')
        expect(self.result.locator('progress')).to_have_count(0)
        expect(self.result.locator('.spinner')).to_have_count(1)
        self.assertEqual(page.evaluate('cues'), [['repatch-bookmark', 180]])
        page.locator('#repatch-close').click()
        page.evaluate('openRepatcher()')
        expect(marker).to_have_count(0)
        page.locator('#repatch-close').click()
        page.evaluate("""() => {
            Object.assign(folder,{state:'succeeded', result:{ok:true,checked:2,fixable:0,packages:[]}});
            return AtelierJobs.refresh();
        }""")
        expect(self.result).to_contain_text('2 checked')
        expect(ring).to_have_count(0)
        page.evaluate('openRepatcher()')
        expect(marker).to_have_count(0)
        self.assertEqual(page.evaluate('cues'), [['repatch-bookmark', 180]])

    def test_progress_and_dismissal_fit_the_header_and_dialog(self):
        page = self.page
        for theme in ('light', 'dark'):
            page.evaluate('theme => document.documentElement.dataset.theme = theme', theme)
            self.activity.press('Enter')
            expect(self.row.get_by_role('button', name='Open Repatch')).to_be_in_viewport(ratio=1)
            expect(page.locator('#job-close')).to_be_in_viewport(ratio=1)
            close = page.get_by_role('button', name='Close', exact=True)
            self.assertLess(close.bounding_box()['width'], 160)
            close.press('Enter')
            expect(self.activity).to_be_focused()
            self.assertEqual(page.locator('.activity-pip').inner_text(), '1')
            self.assertTrue(self.activity.evaluate("""button => {
                const peer = document.getElementById('mods-drawer-btn');
                return getComputedStyle(button).borderRadius === getComputedStyle(peer).borderRadius
                    && button.clientHeight === peer.clientHeight && button.scrollWidth <= button.clientWidth;
            }"""))

    def test_package_ticks_are_readable_but_only_a_major_phase_changes_the_live_status(self):
        page = self.page
        page.evaluate("folder.total=394")
        self.activity.press('Enter')
        status = self.row.get_by_role('status')
        self.assertEqual(status.inner_text(), 'Checking mods')
        session = page.context.new_cdp_session(page)

        def watch(surface):
            # Chromium's live-region contract, not a claim about audible screen reader output.
            region = surface.get_by_role('status')
            expect(region).to_have_text('Checking mods')
            expect(page.get_by_role('status').filter(has_text='Checking mods')).to_have_count(1)
            self.assertEqual(surface.locator('[role=status], [aria-live]').count(), 1)
            props = region.evaluate("""target => {
                window.trackedPhase = target;
                window.phases = [];
                new MutationObserver(()=>phases.push(target.textContent))
                    .observe(target,{subtree:true,childList:true,characterData:true});
                return target.getAttribute('aria-live');
            }""")
            self.assertEqual(props, 'polite')
            target = session.send('Runtime.evaluate', {'expression':'trackedPhase'})['result']['objectId']
            node = session.send('Accessibility.getPartialAXTree', {
                'objectId':target, 'fetchRelatives':False})['nodes'][0]
            self.assertFalse(node['ignored'])
            self.assertEqual(node['role']['value'], 'status')
            properties = {p['name']:p['value']['value'] for p in node['properties']}
            self.assertEqual(properties['live'], 'polite')
            self.assertTrue(properties['atomic'])
            self.assertFalse(region.locator('progress, button, .job-stage, .job-count').count())

        watch(self.row)
        page.evaluate("""async () => {
            for(let n=3; n<=214; n++) {
                const name = 'Coat_'+n+'.utoc';
                Object.assign(folder,{current:n, stage:'Checking '+name,
                    skip_mod:{name,token:'token-'+n,pending:false}});
                await AtelierJobs.refresh();
            }
            folder.stage = 'Scanning material imports (32/64).';
            await AtelierJobs.refresh();
        }""")
        self.assertTrue(page.evaluate('trackedPhase.isConnected && phases.length===0'))
        expect(self.row).to_contain_text('Coat_214.utoc')
        page.evaluate("""async () => {
            window.barUpdates = 0;
            const bar = document.querySelector('.job-row progress');
            new MutationObserver(()=>barUpdates++).observe(bar,{attributes:true});
            for (const n of [33,34,35]) {
                folder.stage = 'Scanning material imports ('+n+'/64).';
                await AtelierJobs.refresh();
            }
        }""")
        self.assertEqual(page.evaluate('barUpdates'), 0)
        resume = self.row.get_by_role('button', name='Open Repatch')
        resume.press('Enter')
        watch(self.result)
        for surface in (self.row, self.result):
            expect(surface.locator('.job-identity')).to_have_text('Job folder')
            expect(surface.locator('.job-stage')).to_have_text('Scanning material imports (35/64).')
            expect(surface.locator('.job-count')).to_have_text('213 of 394 processed')
            expect(surface.locator('progress')).to_have_attribute('value', '213')
            expect(surface.locator('progress')).to_have_attribute('max', '394')
            expect(surface).to_contain_text('Coat_214.utoc')
        page.evaluate("""Object.assign(folder,{current:394, stage:'Checking Final.utoc',
            skip_mod:{name:'Final.utoc',token:'last',pending:false}})""")
        expect(self.result.locator('progress')).to_have_attribute('value','393')
        self.assertTrue(page.evaluate("trackedPhase.isConnected && phases.length===0"))
        page.evaluate("Object.assign(folder,{can_cancel:false,stage:'Verifying copies',skip_mod:null})")
        expect(self.result.get_by_role('status')).to_have_text('Verifying')
        expect(self.result.locator('progress')).to_have_count(0)
        self.assertEqual(page.evaluate('phases'), ['Verifying'])
        page.keyboard.press('Escape')
        expect(resume).to_be_focused()
        expect(status).to_have_text('Verifying')
        self.assertEqual(page.evaluate('posts'), [])

    def test_repatch_skip_is_local_to_the_displayed_package_and_cancel_stays_in_activity(self):
        page = self.page
        page.set_viewport_size({'width':819,'height':614})
        page.evaluate("""() => {
            folder.stage = 'Scanning material imports (30/64).';
            folder.skip_mod.name = 'Unusually_long_'+'Outfit_'.repeat(14)+'Gloves.utoc';
        }""")
        self.activity.press('Enter')
        resume = self.row.get_by_role('button', name='Open Repatch')
        resume.press('Enter')
        skip = self.result.get_by_role('button', name='Skip this mod')
        expect(skip).to_be_in_viewport(ratio=1)
        self.assertIn('Gloves.utoc', skip.get_attribute('aria-description'))
        self.assertTrue(self.result.evaluate('node=>node.scrollWidth<=node.clientWidth'))
        expect(self.result.get_by_role('button', name='Cancel')).to_have_count(0)
        skip.focus()
        page.evaluate("""window.stale = document.activeElement;
            folder.skip_mod = {name:'Cape.utoc',token:'cape',pending:false};""")
        expect(skip).to_have_attribute('title', 'Skip Cape.utoc and continue')
        expect(self.result.get_by_role('status')).to_be_focused()
        page.evaluate('stale.click()')
        self.assertEqual(page.evaluate('posts'), [])
        skip.press('Enter')
        expect(self.result.get_by_role('button', name='Skipping this mod')).to_be_disabled()
        expect(self.result.get_by_role('status')).to_be_focused()
        page.get_by_role('button', name='Back to Activity').press('Enter')
        expect(resume).to_be_focused()
        cancel = self.row.get_by_role('button', name='Cancel', exact=True)
        expect(cancel).to_be_enabled()
        self.assertIn('entire job', cancel.get_attribute('aria-description'))
        self.assertEqual(page.evaluate('posts'), [['/api/jobs/folder/skip_mod', {'token':'cape'}]])

    def test_cancelled_last_package_is_not_a_completed_count(self):
        page = self.page
        self.activity.click()
        phase = self.row.get_by_role('status')
        page.evaluate("folder.state='cancelling'; folder.stage='Stopping'; AtelierJobs.refresh()")
        expect(phase).to_have_text('Cancelling')
        expect(self.row.locator('progress')).to_have_count(0)
        expect(self.row.locator('[data-job-action=skip]')).to_have_count(0)
        expect(self.row.get_by_role('button', name='Cancel', exact=True)).to_be_disabled()
        page.evaluate("""Object.assign(folder,{state:'cancelled',stage:'Cancelled',can_cancel:false,
            result:{ok:false,cancelled:true,error:'Operation cancelled.'}}); AtelierJobs.refresh()""")
        expect(phase).to_have_text('Cancelled')
        expect(self.row.locator('.job-count')).to_be_hidden()
        expect(self.row).not_to_contain_text('2 / 2')
        self.assertEqual(page.evaluate('posts'), [])

    def test_resumed_progress_and_skip_are_reachable_in_short_windows(self):
        page = self.page
        page.evaluate("""Object.assign(folder,{current:214,total:394,stage:'Scanning material imports (32/64).',
            skip_mod:{name:'Sample_Outfit_214.utoc',token:'214',pending:false}})""")
        for width, height, mode in [(536,421,'contrast'), (429,400,'off'), (429,225,'system')]:
            with self.subTest(size=(width,height), mode=mode):
                page.set_viewport_size({'width':width, 'height':height})
                self.set_motion(mode)
                self.activity.press('Enter')
                resume = self.row.get_by_role('button', name='Open Repatch')
                resume.press('Enter')
                skip = self.result.get_by_role('button', name='Skip this mod')
                if height >= 400:
                    expect(self.result.locator('progress')).to_be_in_viewport(ratio=1)
                    expect(skip).to_be_in_viewport(ratio=1)
                expect(page.get_by_role('button', name='Back to Activity')).to_be_in_viewport(ratio=1)
                skip.focus()
                expect(skip).to_be_in_viewport(ratio=1)
                self.assertTrue(self.result.evaluate('node=>node.scrollWidth<=node.clientWidth'))
                page.keyboard.press('Escape')
                expect(resume).to_be_focused()
                expect(resume).to_be_in_viewport(ratio=1)
                page.keyboard.press('Escape')
        self.assertEqual(page.evaluate('posts'), [])

    def test_keyboard_resume_keeps_the_return_anchor_after_the_tooltip_delay(self):
        page = self.page
        page.clock.install()
        page.add_script_tag(path=GUI / 'tooltips.js')
        self.activity.press('Enter')
        resume = self.row.get_by_role('button', name='Open Repatch')
        resume.press('Enter')
        # A focused Close icon used to spawn a tooltip after 400 ms, swallowing
        # the first Escape if the user paused to read the running job.
        page.clock.run_for(550)
        self.assertFalse(page.locator('#atelier-tooltip').is_visible())
        expect(page.get_by_role('button', name='Back to Activity')).to_be_focused()
        page.keyboard.press('Escape')
        expect(resume).to_be_focused()
        self.assertEqual(page.evaluate('posts'), [])

    def test_job_bookmark_is_static_in_calm_off_and_when_the_system_limits_motion(self):
        page = self.page
        page.set_viewport_size({'width': 819, 'height': 614})
        marker = self.result.locator('.repatch-bookmark')
        for mode in ('calm', 'off', 'system', 'contrast'):
            with self.subTest(mode=mode):
                self.set_motion(mode)
                self.activity.click()
                self.row.get_by_role('button', name='Open Repatch').click()
                expect(marker).to_have_text('Check mods folder')
                expect(marker).to_be_in_viewport(ratio=1)
                expect(self.result.locator('progress')).to_have_attribute('value', '1')
                page.locator('#repatch-close').click()
                self.assertEqual(page.evaluate('cues'), [])
        # A handoff from a stale row may not switch to a different current job.
        self.set_motion('full')
        page.evaluate("openRepatcher({job: {...folder, id:'stale'}})")
        expect(page.locator('#repatch-overlay')).to_be_hidden()
        page.evaluate("project = 'Other'; openRepatcher({job:folder})")
        expect(page.locator('#repatch-overlay')).to_be_hidden()
        page.evaluate("""async () => {
            project = folder.project;
            const stale = structuredClone(folder);
            folder.state = 'succeeded';
            await AtelierJobs.refresh();
            openRepatcher({job:stale});
        }""")
        expect(page.locator('#repatch-overlay')).to_be_hidden()
        expect(marker).to_have_count(0)
        self.assertEqual(page.evaluate('cues'), [])
        self.assertEqual(page.evaluate('posts'), [])

    def set_motion(self, mode):
        self.page.emulate_media(reduced_motion='reduce' if mode == 'system' else 'no-preference',
                                forced_colors='active' if mode == 'contrast' else 'none')
        self.page.evaluate("""mode => {
            dispatchEvent(new StorageEvent('storage', {key:'atelier.motion',newValue:mode}));
            cues.length = 0;
        }""", mode if mode in ('calm', 'off') else 'full')

    def test_hidden_or_interactive_check_does_not_start_a_late_reveal(self):
        page = self.page
        page.evaluate("""() => {
            jobs.length = 0;
            AtelierJobs.run = () => new Promise(resolve => {window.finish = () => resolve({
                ok:true, checked:1, fixable:1, folder_token:'t',
                packages:[{id:'coat',name:'Coat.utoc',ready:true,issues:[]}],
            });});
            openRepatcher();
        }""")
        check = page.locator('#repatch-batch')
        check.press('Enter')
        page.locator('#repatch-close').click()
        page.evaluate('finish()')
        page.evaluate('openRepatcher()')
        expect(self.result).to_contain_text('Coat.utoc')
        check.press('Enter')
        page.locator('#repatch-close').hover()
        page.evaluate('finish()')
        expect(self.result).to_contain_text('Coat.utoc')
        self.assertEqual(page.evaluate('cues'), [])

    def test_optional_motion_cannot_turn_a_successful_check_into_an_error(self):
        page = self.page
        page.evaluate("""() => {
            jobs.length = 0;
            AtelierJobs.run = async () => ({
                ok:true, checked:1, fixable:1, folder_token:'t',
                packages:[{id:'coat',name:'Coat.utoc',ready:true,issues:[]}],
            });
            AtelierMotion.unfold = () => {throw new Error('motion unavailable')};
            openRepatcher();
        }""")
        page.locator('#repatch-batch').press('Enter')
        expect(self.result).to_contain_text('Coat.utoc')
        expect(page.locator('#repatch-fix-folder')).to_be_enabled()

    def test_folder_recheck_keeps_previous_results_read_only_and_reports_real_progress(self):
        page = self.page
        page.evaluate("""() => {
            jobs.length = 0;
            window.scans = [];
            AtelierJobs.run = (url, options) => new Promise(resolve => {
                scans.push({resolve, update: options.onUpdate, body: JSON.parse(options.body)});
            });
            openRepatcher();
        }""")
        check = page.locator('#repatch-batch')
        fix = page.locator('#repatch-fix-folder')
        replace = page.locator('#repatch-replace-folder')
        check.press('Enter')
        page.evaluate("""scans[0].resolve({ok:true,checked:1,fixable:1,folder_token:'old',packages:[
            {id:'old-coat',name:'Old coat.utoc',ready:true,issues:[]}]})""")
        expect(fix).to_be_enabled()
        replace.check()
        check.press('Enter')
        previous = self.result.locator('.repatch-previous-check')
        expect(previous).to_contain_text('Previous check')
        expect(previous).to_contain_text('Old coat.utoc')
        expect(previous.get_by_role('checkbox')).to_have_count(0)
        expect(replace).to_be_disabled()
        expect(fix).to_be_disabled()
        page.evaluate("""scans[1].update({...folder, id:'second', stage:'Scanning material imports (12/64).',
            current:12,total:64,folder_check:{name:'New cape.utoc',completed:2,total:3,already_fixed:1,skipped:1}})""")
        expect(self.result.locator('.job-file')).to_have_text('New cape.utoc')
        expect(self.result.locator('.job-count')).to_have_text('2 of 3 processed')
        expect(self.result.locator('.job-scan-findings')).to_have_text('1 already fixed · 1 skipped')
        expect(self.result.locator('progress')).to_have_attribute('max', '3')
        expect(self.result.locator('progress')).to_have_attribute('value', '2')
        expect(previous).to_be_visible()
        page.evaluate("scans[1].resolve({ok:false,error:'Check stopped',cancelled:true})")
        expect(self.result).to_contain_text('Check stopped')
        expect(previous).to_contain_text('Old coat.utoc')
        expect(fix).to_be_disabled()
        check.press('Enter')
        expect(fix).to_be_disabled()
        page.evaluate("""scans[2].resolve({ok:true,checked:1,fixable:1,folder_token:'fresh',packages:[
            {id:'new-cape',name:'New cape.utoc',ready:true,issues:[]}]})""")
        expect(previous).to_have_count(0)
        expect(fix).to_be_enabled()
        fix.click()
        self.assertEqual(page.evaluate('scans[3].body.folder_token'), 'fresh')
        self.assertEqual(page.evaluate('scans[3].body.package_ids'), ['new-cape'])

    def test_receipt_unfolds_once_and_destination_only_moves_on_explicit_change(self):
        page = self.page
        page.evaluate("""() => {
            jobs.length = 0;
            AtelierJobs.run = () => new Promise(resolve => {window.finish = () => resolve({
                ok:true, checked:2, fixable:2, folder_token:'token',
                packages:['Gloves','Coat'].map(id=>({id, name:id+'.utoc', ready:true, issues:[]})),
            });});
            openRepatcher();
        }""")
        check = page.locator('#repatch-batch')
        replace = page.locator('#repatch-replace-folder')
        destinations = page.locator('#repatch-folder-destination')
        for mode in ('full', 'calm', 'off', 'system', 'contrast'):
            with self.subTest(mode=mode):
                self.set_motion(mode)
                check.press('Enter')
                page.evaluate('finish()')
                search = self.result.get_by_role('searchbox')
                search.fill('Coat')
                expect(self.result.locator('.repatch-mod-list label')).to_have_count(1)
                expect(page.locator('.repatch-carbon')).to_be_visible()
                replace.dispatch_event('change')
                # Measure the destination toggle separately from the overlay entrance.
                # The receipt and sheet animations remain live throughout this check.
                page.locator('#repatch-overlay').evaluate(
                    'el => Promise.allSettled(el.getAnimations().map(a => a.finished))')
                before = check.bounding_box()
                replace.press('Space')
                after = check.bounding_box()
                expect(replace).to_be_checked()
                expect(destinations).to_contain_text('Back up and replace')
                replace.press('Space')
                expect(replace).not_to_be_checked()
                expect(destinations).to_contain_text('leave the originals unchanged')
                for position in (after, check.bounding_box()):
                    self.assertAlmostEqual(position['x'], before['x'], delta=1)
                    self.assertAlmostEqual(position['y'], before['y'], delta=1)
                expected = [['repatch-reviewed', 280]] + [['repatch-sheet', 160]] * 4
                self.assertEqual(page.evaluate('cues'), expected if mode == 'full' else [])
        self.assertEqual(page.evaluate('posts'), [])


if __name__ == '__main__':
    unittest.main()
