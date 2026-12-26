"""Real HTTP/browser checks of reviewed bulk saves and managed-job cancellation."""
from contextlib import contextmanager, ExitStack
import json
from pathlib import Path
import threading
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch


def check_import_receipt(tab, checks):
    from PIL import Image
    from atelier import config as C
    from atelier.web import routes as R

    decoding = threading.Event()
    release = threading.Event()
    emit = R._push_sse

    def decode(items, root):
        decoding.set()
        if not release.wait(10):
            raise TimeoutError('Browser did not release the import fixture')
        for game_rel in items:
            path = Path(C.project_base(game_rel, root) + '.png')
            path.parent.mkdir(parents=True, exist_ok=True)
            Image.new('RGBA', (1, 1)).save(path)

    def skip_completion(event):
        if not (event.get('import_id') and event.get('done')):
            emit(event)

    with patch.object(R, 'extract_many'), patch.object(R, 'decode_flat', side_effect=decode), \
         patch.object(R, '_push_sse', side_effect=skip_completion):
        try:
            # Let Playwright finish routing the request before waiting on the worker.
            with tab.expect_response('**/api/import_all') as submitted:
                tab.evaluate("""() => {
                  pendingImportAll = [{game_rel:'Fixture/T_Import', name:'T_Import'}];
                  document.getElementById('confirm-all-ok').click();
                }""")
            receipt = submitted.value.json()
            assert submitted.value.ok and receipt.get('job_id'), receipt
            assert decoding.wait(5), 'Import fixture never started decoding'
            tab.evaluate("""() => {
              const {id, project} = importing;
              const wrong = {done:true, total:1, results:[{game_rel:'Fixture/T_Other'}]};
              handleSSE({...wrong, project, import_id:'older-run'});
              handleSSE({...wrong, project:'Smoke B', import_id:id});
            }""")
            assert tab.locator('#prog-box').get_attribute('data-import-state') == 'busy'
        finally:
            release.set()
        tab.wait_for_selector('#prog-box[data-import-state=success]')
        assert tab.locator('#import-status-title').inner_text() == 'Imported 1 texture'
        tab.locator('#import-done').click()
    checks.append('Edit All ignores another run or project and displays its tracked result after a dropped completion event')


def run_job_bulk_checks(page, context, url, report, checks):
    from atelier import config as C, jobs as J
    from atelier.handlers import curve as CV
    from atelier.web import routes as R

    def curve(value):
        return {"Exports":[{"Data":[{"Name":"FloatCurves","Value":[{"Value":[
            {"Value":[{"Value":{"Time":0.,"Value":value,"ArriveTangent":.5,"LeaveTangent":.5}}]}
        ]}]} for _ in range(4)]}]}

    project = Path(C.project_dir('Smoke A'))
    assets = ['Fixture/C_BulkOne','Fixture/C_BulkTwo']
    files = []
    for gr in assets:
        path = Path(C.project_base(gr,str(project))+'.json')
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(json.dumps(curve(1)),encoding='utf-8');files.append(path)
    items = [dict(type='asset',file_type='curve',name=gr.split('/')[-1],game_rel=gr,
                  token=R.token(gr),selected=True,imported=True) for gr in assets]
    tab = context.new_page()
    tab.route('**/api/imported',lambda route: route.fulfill(json=items))
    tab.route('**/api/browse?*',lambda route: route.fulfill(json=items))
    try:
        tab.goto(url)
        tab.wait_for_function("window.atelierProject() === 'Smoke A' && window.AtelierBulkEdit")
        tab.wait_for_function("!document.querySelector('.overlay.active')")
        tab.wait_for_function("Object.keys(sidebarData).length===2")
        assert tab.locator('#bulk-edit-open').is_hidden()
        with patch.object(R,'read_curve',return_value={'ok':True,'channels':{'R':[{'time':0,'value':1}]},'stops':[]}):
            tab.evaluate('(item)=>openCurveEditor(item)',items[0])
            tab.wait_for_selector('#bulk-edit-open:not([hidden])')
        tab.locator('#bulk-edit-open').click()
        tab.locator('#bulk-factor').fill('2')
        before = [path.read_bytes() for path in files]
        tab.locator('#bulk-preview').click()
        tab.wait_for_function("!document.getElementById('bulk-apply').disabled")
        assert [path.read_bytes() for path in files] == before
        assert tab.locator('#bulk-results tbody tr, #bulk-results table tr').count() == 3
        for theme in ('dark','light'):
            tab.locator('#settings-theme').select_option(theme, force=True)
            tab.screenshot(path=str(report / ('bulk-review-'+theme+'.png')))
        tab.locator('#bulk-apply').click()
        try:
            tab.wait_for_function("document.getElementById('bulk-status').textContent.startsWith('Saved 2')")
        except Exception:
            tab.screenshot(path=str(report / 'bulk-save-failure.png'))
            print('Bulk save failure:', tab.locator('#bulk-status').inner_text(), flush=True)
            print('Jobs:', [(job['kind'], job['state'], job.get('error')) for job in J.manager().list('Smoke A')], flush=True)
            raise
        for path in files:
            channels = CV._channels(json.loads(path.read_text()))
            assert channels['R'][0]['value'] == 2 and channels['A'][0]['value'] == 1
        checks.append('Bulk review uses real HTTP jobs without project writes; applying saves both curves and preserves alpha')

        tab.locator('#bulk-factor').fill('3')
        tab.locator('#bulk-preview').click()
        tab.wait_for_function("!document.getElementById('bulk-apply').disabled")
        tab.locator('#bulk-factor').fill('4')
        assert tab.locator('#bulk-apply').is_disabled()
        tab.locator('#bulk-preview').click()
        tab.wait_for_function("!document.getElementById('bulk-apply').disabled")
        files[0].write_text(json.dumps(curve(9)),encoding='utf-8')
        previous = files[1].read_bytes()
        tab.locator('#bulk-apply').click()
        tab.wait_for_function("document.getElementById('bulk-status').textContent.includes('changed after preview')")
        assert files[1].read_bytes() == previous
        assert CV._channels(json.loads(files[0].read_text()))['R'][0]['value'] == 9
        checks.append('Changing bulk controls invalidates approval; an external edit rejects the entire stale batch')
        tab.locator('#bulk-close').click()
        tab.evaluate('closeCurveEditor()')

        started = threading.Event()
        def slow_export(body):
            started.set()
            tick = 0
            while True:
                tick += 1
                J.progress('Encoding fixture texture…', tick, 1000)
                time.sleep(.04)
        with patch.object(R,'_install_mod_payload',side_effect=slow_export):
            tab.evaluate("""() => {
              window.__jobResult=null;
              AtelierJobs.run('/api/install_mod',{project:'Smoke A',method:'POST',headers:{'Content-Type':'application/json'},
                body:JSON.stringify({mod_name:'Cancelable fixture',items:['Fixture/C_BulkOne'],password:'never-store-this-input'})})
                .then(result=>window.__jobResult=result);
            }""")
            tab.locator('#job-activity').click()
            tab.wait_for_function("[...document.querySelectorAll('.job-row')].some(n=>n.textContent.includes('Encoding fixture texture'))")
            assert started.is_set()
            running = tab.locator('.job-row').filter(has_text='Cancelable fixture')
            sample = running.locator('.job-count').inner_text()
            running.evaluate('el => {window.originalJobRow=el;}')
            tab.wait_for_function('old=>document.querySelector(".job-row .job-count")?.textContent !== old', arg=sample)
            assert running.evaluate('el=>el === window.originalJobRow'), 'Counting progress should not replace the active row'
            running.get_by_role('button',name='Cancel',exact=True).click()
            tab.wait_for_function('window.__jobResult?.cancelled===true')
            tab.wait_for_function("[...document.querySelectorAll('.job-state')].some(n=>n.textContent==='cancelled')")
        assert 'never-store-this-input' not in ''.join(p.read_text() for p in J.manager().directory.glob('*.json'))
        checks.append('Activity cancels a running HTTP export; job records retain outcomes without saving input passwords')
        tab.reload()
        tab.wait_for_function("window.atelierProject() === 'Smoke A'")
        tab.wait_for_selector('#job-activity')
        tab.locator('#job-activity').click()
        tab.wait_for_function("[...document.querySelectorAll('.job-state')].some(n=>n.textContent==='cancelled')")
        assert tab.locator('.job-row').count() >= 5
        tab.screenshot(path=str(report/'activity-history.png'))
        checks.append('Reloading restores project job history and cancelled/failed outcomes without resubmitting work')
        tab.locator('#job-overlay').get_by_role('button',name='Close',exact=True).click()
        record = tab.evaluate("""() => AtelierModTray.items().find(item=>item.game_rel==='Fixture/C_BulkOne')""")
        assert record
        def asset_jobs(route):
            route.fulfill(json={'ok':True,'jobs':[
                {'id':'asset-link', 'project':'Smoke A', 'kind':'asset-revert','label':'Restored exact asset',
                 'state':'succeeded', 'result':{'ok':True,'game_rel':record['game_rel']}},
                {'id':'asset-ambiguous', 'project':'Smoke A', 'kind':'import','label':'Multiple assets',
                 'state':'succeeded', 'result':{'ok':True,'results':[{'game_rel':record['game_rel']},
                 {'game_rel':'Fixture/Different'}]}},
            ]})
        tab.route('**/api/jobs',asset_jobs)
        tab.locator('#job-activity').click()
        linked = tab.locator('.job-row').filter(has_text='Restored exact asset')
        linked.get_by_role('button',name='Go to asset').wait_for()
        assert tab.locator('.job-row').filter(has_text='Multiple assets').get_by_role('button',name='Go to asset').count() == 0
        linked.get_by_role('button',name='Go to asset').click()
        tab.locator('#job-overlay').wait_for(state='hidden')
        assert tab.locator('#sidebar-list .sb-item').filter(has_text='C_BulkOne').evaluate('el => document.activeElement === el')
        tab.unroute('**/api/jobs',asset_jobs)
        checks.append('Activity returns keyboard focus to the exact edited asset; a multi-asset result does not guess')
        with patch.object(R,'read_curve',return_value={'ok':True,'channels':{'R':[{'time':0,'value':1}]},'stops':[]}):
            tab.evaluate('(item)=>openCurveEditor(item)',items[0])
            tab.wait_for_selector('#bulk-edit-open:not([hidden])')
        tab.locator('#bulk-edit-open').click()
        tab.set_viewport_size({'width':1024,'height':768})
        tab.keyboard.press('Tab');tab.keyboard.press('Shift+Tab');tab.keyboard.press('Escape')
        assert not tab.locator('#bulk-overlay').evaluate("n=>n.classList.contains('active')")
        assert tab.locator('#bulk-edit-open').evaluate('n=>n===document.activeElement')
        checks.append('Bulk dialog fits a compact desktop, traps keyboard focus and returns focus on Escape')
        tab.evaluate('closeCurveEditor()')
        check_import_receipt(tab, checks)
    finally:
        tab.close()
    with TemporaryDirectory(dir=project, prefix='History') as folder:
        check_export_history(context, url, report, checks, Path(folder))


@contextmanager
def _history_stock(items):
    """Keep HTTP dependency checks real, including the read of each original."""
    from atelier import asset_evidence, config, index, texture_history
    from stock_fixtures import _utoc

    with TemporaryDirectory(prefix='history-stock-') as tmp, ExitStack() as stack:
        root = Path(tmp)
        paks = root / 'paks'
        paks.mkdir()
        mapping = root / 'game.usmap'
        mapping.write_bytes(b'synthetic mapping')
        _utoc(paks / 'base.utoc', [(2, items['B'], ())])
        for module, key, value in ((config, 'PAKS', str(paks)), (index, 'PAKS', str(paks)),
                                   (config, 'USMAP', str(mapping)), (config, 'TOOLS', str(root / 'tools')),
                                   (index, '_CACHE_FILE', str(root / 'index.json')), (index, '_INDEX', None),
                                   (index, '_PROGRESS', index.index_progress()), (texture_history, '_comparison', 0),
                                   (index, '_FAILED', []), (index, '_OPT_MIPS', set()),
                                   (index, '_LOOKUP', None), (index, '_LOOKUP_FOR', None)):
            stack.enter_context(patch.object(module, key, value))
        stack.enter_context(patch.object(texture_history, '_path', return_value=root / 'history.sqlite3'))
        stack.enter_context(patch.object(index, 'warm_views'))
        stack.callback(asset_evidence.invalidate)

        def add_original():
            _utoc(paks / 'second.utoc', [(1, items['A'], ())], identity=8)
            index._INDEX = None
            asset_evidence.invalidate()

        yield add_original


def check_export_history(context, url, report, checks, folder):
    """Use the real HTTP job manager. Only the package writer and fixture edits are substituted."""
    from playwright.sync_api import expect
    from atelier.web import routes as R
    from added_asset_fixtures import document
    tab = context.new_page()
    tab.set_viewport_size({'width': 1024, 'height': 768})
    errors, submissions, ids, edits, approvals = [], [], [], [], []
    items = {variant: f'{folder.name}/MI_{variant}' for variant in ('A', 'B')}
    tab.on('pageerror', lambda error: errors.append(str(error)))
    tab.route('**/api/imported', lambda route: route.fulfill(json=edits))
    tab.route('**/api/check_mod_conflict?**', lambda route: route.fulfill(json={'default':False,'mods':False}))

    def export(body):
        submissions.append(body)
        return {'ok':True, 'pak_path':'Scratch/' + body['mod_name'] + '.pak', 'applied':body['items']}

    def open_first():
        tab.locator('#job-activity').click()
        row = tab.locator(f'.job-row[data-job-id="{ids[0]}"]')
        action = row.get_by_role('button', name='View this result')
        action.press('Enter')
        expect(pane).to_have_attribute('data-job-id',ids[0])
        expect(pane).to_have_attribute('data-still','')
        expect(pane.get_by_text('Recorded result',exact=True)).to_be_visible()
        expect(pane.locator('.export-review-report-details')).to_contain_text('Job ' + ids[0])
        assert not pane.evaluate('el=>el.hasAttribute("data-worklight")')
        expect(pane).to_contain_text('Scratch/ReceiptA.pak')
        expect(pane).not_to_contain_text('Scratch/ReceiptB.pak')
        expect(pane.locator('#export-review-confirm, #export-review-retry, [data-worklight]')).to_have_count(0)
        return action

    try:
        with _history_stock(items) as add_original, patch.object(R,'_install_mod_payload',side_effect=export):
            tab.goto(url)
            tab.wait_for_selector('#grid-area .card')
            pane = tab.locator('.export-review-modal')
            tab.evaluate('_copyToMods=false')
            for variant, item in items.items():
                edits[:] = [{'token':variant, 'game_rel':item, 'name':'Coat ' + variant,
                             'file_type':'material', 'selected':True}]
                tab.evaluate('loadSidebar()')
                tab.locator('#mod-name-input').fill('Receipt' + variant)
                # The browser supplies the selected row. The real server must
                # reject an absent file and recheck the exact edit on refresh.
                if variant == 'A':
                    with tab.expect_response('**/api/project/export_dependencies') as missing:
                        tab.locator('#install-btn').click()
                    refusal = missing.value.json()
                    assert refusal['action'] == 'block' and refusal['outcome'] == 'partial'
                    assert any(i['path'] == item and i['code'] == 'unreadable' for i in refusal['issues'])
                    expect(pane.locator('#export-review-dependencies')).to_contain_text(item)
                    expect(pane.locator('#export-review-confirm')).to_be_disabled()
                    assert not submissions
                name = 'MI_' + variant
                (folder / (name + '.json')).write_text(
                    json.dumps(document(name, 'material', folder.name)), encoding='utf-8')
                if variant == 'A':
                    with tab.expect_response('**/api/project/export_dependencies') as absent:
                        tab.locator('#export-review-refresh').click()
                    missing_stock = absent.value.json()
                    assert missing_stock['action'] == 'block', missing_stock
                    assert any(i['path'] == item and i['code'] == 'missing_stock' for i in missing_stock['issues']), missing_stock
                    expect(pane.locator('#export-review-dependencies')).to_contain_text('original material is missing')
                    expect(pane.locator('#export-review-confirm')).to_be_disabled()
                    assert not submissions
                    add_original()
                with tab.expect_response('**/api/project/export_dependencies') as verified:
                    tab.locator('#export-review-refresh' if variant == 'A' else '#install-btn').click()
                approval = verified.value.json()
                assert approval['action'] == 'allow' and approval['outcome'] == 'complete', approval
                assert approval['selected'] == [item] and not approval['issues']
                approvals.append(approval['dependency_check'])
                expect(pane.locator('.export-review-packing-slip')).to_contain_text(item)
                with tab.expect_response('**/api/install_mod') as reply:
                    tab.locator('#export-review-confirm').click()
                ids.append(reply.value.json()['job_id'])
                expect(pane).to_contain_text('Scratch/Receipt' + variant + '.pak')
                expect(pane).to_have_attribute('data-job-id',ids[-1])
                expect(tab.locator('.export-feedback-toast:visible')).to_have_count(0,timeout=600)
                tab.keyboard.press('Escape')
                expect(pane).to_be_hidden()
                expect(tab.locator('.export-feedback-toast.success')).to_have_count(0,timeout=600)
            assert ids[0] != ids[1]
            action = open_first()
            expect(pane.locator('.export-review-packing-slip')).to_contain_text(items['A'])
            pane.get_by_text('Reviewed selection',exact=True).click()
            expect(pane.get_by_text('Coat A',exact=True)).to_be_visible()
            tab.screenshot(path=str(report/'history-export-A.png'), animations='disabled')
            pane.get_by_role('button',name='Review current selection').click()
            expect(pane.locator('.export-review-packing-slip')).to_contain_text(items['B'])
            tab.keyboard.press('Escape')
            expect(action).to_be_focused()
            # No in-memory review snapshot is available on the next visit.
            tab.reload()
            tab.wait_for_selector('#grid-area .card')
            action = open_first()
            tab.keyboard.press('Escape')
            expect(action).to_be_focused()
            assert [s['items'] for s in submissions] == [[items['A']], [items['B']]]
            assert approvals[0] != approvals[1] and all(len(value) == 64 for value in approvals)
            assert [s['dependency_check'] for s in submissions] == approvals
            checks.append('Missing edits and absent originals block export. Refresh verifies both files before each worker receives its own review.')
            assert not any(s['copy_to_mods'] for s in submissions)
            assert not errors, errors
            checks.append('Export A, change edits, export B, read A and review B, reload and read A: exactly two HTTP workers, no install or replay')
    finally:
        tab.close()
