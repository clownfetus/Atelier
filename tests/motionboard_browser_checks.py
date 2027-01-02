# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Real editor/HTTP persistence and lifecycle checks with explicit native LUT fixtures."""
import copy
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from playwright.sync_api import expect

from motionboard_fixtures import ASSET, details, bindings
from viewer_navigation import open_editor_tool, open_edit_menu


def check_plot_scrubbing(tab, report, checks):
    """The plot is a scrub surface, except for its editable handles."""
    before = tab.evaluate('_vfxSnapshot(vfxEditor)')
    viewport = tab.viewport_size
    row = tab.locator('.mb-track[data-track-key="3"]')
    plot = row.locator('svg')
    for width, height, zoom in ((1400, 900, 1), (1024, 768, 1.5), (720, 540, 2)):
        tab.set_viewport_size({'width':width,'height':height})
        row.locator('.mb-track-select').click()
        if zoom != 1:
            tab.get_by_label('Track height', exact=True).select_option(str(zoom))
        plot.scroll_into_view_if_needed()
        expect(tab.locator('#mb-play'), f'Zoom at {width}px must not scroll playback out of view').to_be_in_viewport(ratio=1)
        box = plot.bounding_box()
        assert abs(box['height'] - 64 * zoom) <= 1
        assert plot.locator('[data-mb-point="2"]').evaluate("""key => {
          const {x,y,width,height} = key.getBoundingClientRect();
          return [-7,0,7].every(dx => document.elementFromPoint(x + width/2 + dx, y + height/2)?.closest('[data-mb-point]') === key);
        }"""), f'Curve handle lost its hit area at {width}px'
        y = box['y'] + 10
        tab.mouse.move(box['x'] + box['width'] * .21, y)
        tab.mouse.down()
        try:
            tab.mouse.move(box['x'] + box['width'] * .745, y, steps=4)
            position = float(tab.locator('#mb-scrub').input_value())
            assert abs(position - .75) < .004, (width, position)
            actual = row.locator('.mb-playhead').bounding_box()['x']
            assert abs(actual - box['x'] - box['width'] * .745) < 2
        finally:
            tab.mouse.up()
        assert tab.evaluate('_vfxSnapshot(vfxEditor)') == before
        plot.press('Home')
        plot.press('ArrowRight')
        expect(tab.locator('#mb-point')).to_have_value('2')
        plot.press('Shift+ArrowUp')
        assert tab.evaluate('_vfxSnapshot(vfxEditor)') != before
        tab.locator('#mb-reset-point').evaluate('button=>button.click()')
        assert tab.evaluate('_vfxSnapshot(vfxEditor)') == before
        plot.press('Space')
        tab.wait_for_function("Number(document.getElementById('mb-scrub').value)>.76")
        plot.press('Space')
        expect(tab.locator('#mb-play')).to_have_attribute('aria-pressed','false')
        tab.screenshot(path=str(report/f'motionboard-track-{width}.png'),animations='disabled')
    tab.get_by_label('Track height', exact=True).select_option('1')
    tab.set_viewport_size(viewport)
    tab.locator('#mb-scrub').press('Home')
    checks.append('Plot dragging follows the pointer before release, with keyboard nudge, restore and playback at all three track heights')


def run_motionboard_checks(page, context, url, report, checks):
    from atelier import config as C
    from atelier.handlers import vfx as V
    project=Path(C.project_dir('Smoke A'))
    original=project.parent/'motionboard-original'/'NS_Motionboard'
    original.parent.mkdir(exist_ok=True); original.with_suffix('.uasset').write_bytes(b'fixture cooked package')
    native=details(); saves=[]
    tab=context.new_page(); errors=[]
    tab.on('pageerror',lambda error: errors.append(str(error)))
    tab.add_init_script("""const mbClear=CanvasRenderingContext2D.prototype.clearRect;
      window.__mbDraws=0;CanvasRenderingContext2D.prototype.clearRect=function(...args){
      if(this.canvas.id==='mb-canvas')window.__mbDraws++;return mbClear.apply(this,args);};""")
    item={'game_rel':ASSET,'name':'Motionboard fixture','file_type':'vfx'}
    tab.route('**/api/vfx_save',lambda route:(saves.append(route.request.post_data_json),route.continue_())[-1])
    def scrub(value):
        tab.locator('#mb-scrub').evaluate('(node,value)=>{node.value=value;node.dispatchEvent(new Event("input",{bubbles:true}));}',str(value))
    def open_editor():
        tab.evaluate('(item)=>openVfxEditor(item)',item)
        open_editor_tool(tab,'tracks','vfx')
    def select_opacity(point=3):
        open_editor_tool(tab,'tracks','vfx')
        tab.locator('.mb-track[data-track-key="3"] .mb-track-select').click()
        tab.locator('#mb-point').fill(str(point));tab.locator('#mb-point').press('Tab')

    try:
        with patch.object(V,'_ensure_extracted',return_value=str(original)), \
                patch.object(V,'_vfx_labels',side_effect=lambda *_args,**_kwargs:copy.deepcopy(bindings())), \
                patch.object(V,'uat',side_effect=lambda args:SimpleNamespace(returncode=0,stdout=json.dumps(native),stderr='')):
            tab.goto(url);tab.wait_for_function("window.atelierProject?.()==='Smoke A' && window.AtelierMotionboard")
            tab.evaluate('(item)=>handleAssetClick(item)',item)
            open_editor_tool(tab,'view','vfx')
            assert tab.locator('.mb-track').count()==6
            assert not Path(C.project_base(ASSET,str(project))+'.json').exists()
            with tab.expect_response('**/brand/particles/arcane-ring.png') as sprite:
                tab.locator('#mb-arrangement').select_option('ribbon')
            assert sprite.value.ok
            tab.locator('#mb-sprite').select_option('dots')
            tab.locator('#mb-arrangement').select_option('burst')
            tab.locator('#mb-sprite').select_option('auto')
            assert not Path(C.project_base(ASSET,str(project))+'.json').exists()
            checks.append('Ribbon loads the selected preview art without editing the effect')
            assert tab.locator('#mb-map-color').input_value()=='1,2'
            assert tab.locator('#mb-map-opacity').input_value()=='3'
            assert tab.locator('#mb-map-scale').input_value()=='4'
            assert tab.locator('#mb-map-rate').input_value()=='5'
            assert tab.locator('#mb-map-emission').input_value()=='6'
            assert not tab.evaluate('_vfxDirty()')
            checks.append('Clicking an unimported VFX opens its editor and reads six LUT tracks without creating a project edit')

            before=tab.evaluate('_vfxSnapshot(vfxEditor)')
            open_editor_tool(tab,'tracks','vfx')
            for key in ('3','4'):
                track = tab.locator(f'.mb-track[data-track-key="{key}"] .mb-track-select')
                track.focus()
                track.press('Enter')
                expect(track).to_have_attribute('aria-current','true')
                assert tab.locator('.mb-track-select[aria-current=true]').count() == 1
                linked = tab.evaluate("""() => {
                    const edge = selector => {
                        const s = getComputedStyle(document.querySelector(selector),'::before');
                        return [s.content,s.borderInlineStartWidth,s.borderInlineStartColor];
                    };
                    return {row:edge('.mb-selected .mb-track-heading'), head:edge('.mb-inspector-heading'),
                        rest:edge('.mb-track:not(.mb-selected) .mb-track-heading')};
                }""")
                assert linked['row'] == linked['head'] and linked['row'][1] == '2px', linked
                assert linked['rest'][0] == 'none', linked
            tab.emulate_media(forced_colors='active', reduced_motion='reduce')
            try:
                track = tab.locator('.mb-track[data-track-key="3"] .mb-track-select')
                track.press('Enter')
                expect(track).to_be_focused()
                expect(track).to_have_attribute('aria-current', 'true')
                edges = tab.evaluate("""() => {
                    const row = document.querySelector('.mb-selected .mb-track-heading');
                    const head = document.querySelector('.mb-inspector-heading');
                    const style = el => getComputedStyle(el, '::before');
                    return [style(row).borderColor, style(head).borderColor, style(row).borderInlineStartWidth,
                            row.getAnimations().length, head.getAnimations().length];
                }""")
                assert edges[0] == edges[1] and edges[2] == '2px' and edges[3:] == [0, 0], edges
            finally:
                tab.emulate_media(forced_colors='none', reduced_motion='no-preference')
            assert tab.evaluate('_vfxSnapshot(vfxEditor)') == before
            checks.append('Keyboard selection uses the same still edge on the VFX track and inspector in standard and reduced-motion forced colours')
            sample = tab.evaluate("""() => {
              const now = performance.now; performance.now = () => 5000;
              try {
                const row = document.querySelector('.mb-track[data-track-key="3"]');
                row.querySelector('.mb-track-select').click();
                const range = document.getElementById('mb-scrub');
                const value = row.querySelector('.mb-track-value');
                return [0, .5, 1].map(position => {
                  range.value = position;
                  range.dispatchEvent(new Event('input', {bubbles:true}));
                  return [Number(value.textContent), document.getElementById('mb-clock').textContent];
                });
              } finally { performance.now = now; }
            }""")
            assert [point[0] for point in sample] == [1,.5,0], sample
            assert [point[1].split()[0] for point in sample] == ['0.00s','1.00s','2.00s'], sample
            checks.append('The selected track value and clock follow successive scrub inputs before any frame or release')
            check_plot_scrubbing(tab, report, checks)
            from studio_drag_probe import drag_probe
            playhead = tab.locator('#mb-scrub')
            drag_probe(tab, playhead, 'motionboard-ruler')
            drag_probe(tab, playhead, 'motionboard-plot', handle=tab.locator('.mb-track[data-track-key="3"] svg'), y_ratio=.07)
            playhead.press('Home')
            playhead.press('c')
            expect(tab.locator('[data-mb-compare="compare"]')).to_have_attribute('aria-pressed','true')
            playhead.press('c')
            expect(tab.locator('[data-mb-compare="edited"]')).to_have_attribute('aria-pressed','true')
            row=tab.locator('.mb-track[data-track-key="7"]')
            row.get_by_role('button',name='Move up',exact=False).click()
            row.get_by_role('button',name='Hide graph',exact=False).click()
            assert 'mb-track-hidden' in row.get_attribute('class')
            row.get_by_role('button',name='Isolate',exact=False).click()
            assert tab.locator('.mb-track:visible').count()==1
            tab.locator('#mb-show-all').click()
            tab.locator('#mb-track-filter').select_option('scalar');assert tab.locator('.mb-track:visible').count()==2
            tab.locator('#mb-show-all').click()
            assert tab.evaluate('_vfxSnapshot(vfxEditor)')==before
            checks.append('Hide, isolate, category filtering and track reordering change only local presentation; original LUT order, values and dirty state stay intact')

            scrub(.5)
            assert '1.00s / 2.00s' in tab.locator('#mb-clock').inner_text()
            assert all(tab.locator('.mb-playhead').nth(i).evaluate("node=>getComputedStyle(node).left !== '0px'") for i in range(6))
            open_editor_tool(tab,'timing','vfx')
            tab.locator('#mb-duration').fill('.2');tab.locator('#mb-duration').press('Tab')
            tab.locator('#mb-loop').uncheck();scrub(.9);tab.locator('#mb-play').click()
            tab.wait_for_function("document.getElementById('mb-play').getAttribute('aria-pressed')==='false' && Number(document.getElementById('mb-scrub').value)===1")
            tab.locator('#mb-back').click();assert .91<float(tab.locator('#mb-scrub').input_value())<.92
            tab.locator('#mb-forward').click();assert float(tab.locator('#mb-scrub').input_value())==1
            # .37 s avoids a whole-cycle step at the 100 ms low-FPS delta cap.
            tab.locator('#mb-duration').fill('.37');tab.locator('#mb-duration').press('Tab')
            tab.locator('#mb-loop').check();scrub(.98);tab.locator('#mb-speed').select_option('2');tab.locator('#mb-play').click()
            tab.wait_for_function("Number(document.getElementById('mb-scrub').value)<.7 && document.getElementById('mb-play').getAttribute('aria-pressed')==='true'")
            tab.locator('#mb-play').click();tab.locator('#mb-duration').fill('2');tab.locator('#mb-duration').press('Tab')
            checks.append('One normalized playhead scrubs every track; non-looping playback stops at the endpoint, frame stepping uses the chosen preview duration and looping/speed controls remain local')

            select_opacity()
            svg=tab.locator('.mb-track[data-track-key="3"] svg')
            point=svg.locator('[data-mb-point="2"]')
            point.scroll_into_view_if_needed()
            point_steps = drag_probe(tab, tab.locator('#mb-value'), 'motionboard-point', handle=svg, point=point)
            if point_steps:
                for _ in range(point_steps):
                    open_edit_menu(tab).locator('#vfx-undo').click()
                assert tab.evaluate('vfxEditor.groups[1].stops[2][0]') == .5
                point.scroll_into_view_if_needed()
            bounds=point.bounding_box()
            assert point.evaluate('el => { const r=el.getBoundingClientRect(); return document.elementFromPoint(r.x+r.width/2,r.y+r.height/2)?.closest("[data-mb-point]")===el; }')
            tab.mouse.move(bounds['x']+bounds['width']/2,bounds['y']+bounds['height']/2)
            tab.mouse.down()
            tab.mouse.move(bounds['x']+bounds['width']/2,bounds['y']-3)
            # A held handle is still one edit after the keyboard coalescing window.
            tab.evaluate('window.__realNow=Date.now; Date.now=()=>window.__realNow()+800')
            try:
                tab.mouse.move(bounds['x']+bounds['width']/2,bounds['y']-10,steps=3)
            finally:
                tab.mouse.up()
                tab.evaluate('Date.now=window.__realNow; delete window.__realNow')
            adjusted = tab.evaluate('vfxEditor.groups[1].stops[2][0]')
            assert adjusted != .5
            open_edit_menu(tab).locator('#vfx-undo').click()
            assert tab.evaluate('vfxEditor.groups[1].stops[2][0]') == .5
            open_edit_menu(tab).locator('#vfx-redo').click()
            assert tab.evaluate('vfxEditor.groups[1].stops[2][0]') == adjusted
            checks.append('A point drag spanning the keyboard coalescing window remains one undoable gesture')
            tab.locator('#mb-value').fill('.375')
            tab.locator('summary').filter(has_text='All stop values').click()
            legacy=tab.locator('[data-vfx-group="1"] input[data-vfx-stop="2"]')
            assert float(legacy.input_value())==.375
            legacy.fill('.25');assert float(tab.locator('#mb-value').input_value())==.25
            tab.locator('#mb-reset-point').click();assert tab.evaluate('vfxEditor.groups[1].stops[2][0]')==.5
            assert not tab.evaluate('_vfxDirty()')
            tab.locator('#mb-value').fill('.125')
            checks.append('Dragging a real scalar point, precise value entry and existing gradient/numeric inputs edit the same LUT stops; restoring one point returns exactly to its saved value')

            scrub(.5)
            open_editor_tool(tab,'view','vfx')
            tab.get_by_role('button',name='Original',exact=True).click()
            assert tab.locator('#mb-value').is_disabled()
            expect(tab.locator('#mb-view-source')).to_have_text('Original')
            assert float(tab.locator('#mb-value').input_value()) == .5
            expect(tab.locator('.mb-track-select[aria-current=true]')).to_have_count(1)
            expect(tab.locator('#mb-track-source')).to_have_text('Export 3')
            expect(tab.locator('#mb-dirty')).to_have_attribute('data-state', 'draft')
            assert tab.evaluate('vfxEditor.groups[1].original_samples[2][0]')==.5
            compare = tab.get_by_role('button', name='Compare', exact=True)
            compare.click()
            expect(tab.locator('#mb-view-source')).to_have_text('Original / Edited')
            assert float(tab.locator('#mb-scrub').input_value()) == .5
            assert tab.locator('.mb-reference-line').count()>0
            tab.mouse.move(5,5);tab.wait_for_function("!document.querySelector('.toast')")
            tab.wait_for_selector('.mb-compare.is-detent-active .at-detent-plate')
            for theme in ('dark','light'):
                tab.locator('#settings-theme').select_option(theme,force=True)
                tab.wait_for_function('theme => document.documentElement.dataset.theme === theme', arg=theme)
                contrast = compare.evaluate('''button => {
                  const plate = button.parentElement.querySelector('.at-detent-plate');
                  return AtelierColourFit.contrast(getComputedStyle(button).color, getComputedStyle(plate).backgroundColor);
                }''')
                assert contrast >= 4.5, f'The selected Compare label has {contrast:.2f}:1 contrast in {theme}.'
                tab.screenshot(path=str(report/('motionboard-'+theme+'.png')))
            checks.append('The selected Motionboard Compare label has at least 4.5:1 contrast in both themes')
            open_editor_tool(tab,'tracks','vfx')
            tab.set_viewport_size({'width':1024,'height':768})
            canvas=tab.locator('#mb-canvas').bounding_box();timeline=tab.locator('.mb-timeline-panel').bounding_box()
            assert canvas['width']>400 and canvas['height']>100 and timeline['height']>180
            assert tab.locator('#vfx-save').is_visible()
            tab.screenshot(path=str(report/'motionboard-compact.png'))
            draft = tab.evaluate('_vfxSnapshot(vfxEditor)')
            tab.set_viewport_size({'width': 901, 'height': 541})
            tracks = tab.locator('.mb-tracks').bounding_box()
            tab.mouse.move(tracks['x'] + 20, tracks['y'] + 10)
            tab.mouse.wheel(0, 2000)
            last_track = tab.locator('.mb-track:visible').last
            hide_graph = last_track.get_by_role('button', name='Hide graph', exact=False)
            expect(hide_graph, 'The last timeline track actions fit after scrolling').to_be_in_viewport(ratio=1)
            hide_graph.click()
            expect(hide_graph).to_have_attribute('aria-pressed', 'true')
            hide_graph.click()
            assert tab.evaluate('_vfxSnapshot(vfxEditor)') == draft
            tab.mouse.wheel(0, -2000)
            expect(tab.locator('#mb-play')).to_be_in_viewport(ratio=1)
            checks.append('Timeline track actions remain reachable at 901×541 without changing the draft')
            for width, height in ((536, 281), (715, 375), (429, 225), (400, 225), (375, 225)):
                tab.set_viewport_size({'width': width, 'height': height})
                expect(tab.locator('#vfx-save')).to_be_in_viewport(ratio=1)
                open_editor_tool(tab,'tracks','vfx')
                tab.locator('#mb-track-search').fill('opacity')
                expect(tab.locator('#mb-track-search')).to_be_in_viewport()
                tab.locator('#mb-track-search').fill('')
                tab.locator('#mb-value').scroll_into_view_if_needed()
                expect(tab.locator('#mb-value')).to_be_in_viewport()
                tab.locator('#vfx-overlay [data-tool="tracks"]').click()
                expect(tab.locator('#mb-canvas')).to_be_visible()
                expect(tab.locator('#mb-canvas')).to_be_in_viewport()
                expect(tab.locator('#mb-play'), f'Play fits in a {width}x{height} window').to_be_in_viewport(ratio=1)
                assert tab.evaluate('_vfxSnapshot(vfxEditor)') == draft
            checks.append('Short Motionboard windows keep Save and playback reachable and retain the draft when switching panes')
            tab.set_viewport_size({'width':1400,'height':900})
            tab.locator('#vfx-close').click();tab.wait_for_selector('#atelier-confirm.active')
            tab.locator('#atelier-confirm-cancel').click()
            assert tab.locator('#vfx-overlay').evaluate("n=>n.classList.contains('active')")
            assert tab.evaluate('_blockExportForDrafts()')
            assert 'unsaved VFX' in tab.locator('#vfx-status').inner_text()
            checks.append('Pristine samples support read-only Original and synchronized comparison; both themes and compact desktops retain the preview/timeline/save controls, and unsaved edits block close and export')

            tab.locator('#vfx-save').click();tab.wait_for_function('vfxEditor===null')
            saved=json.loads(Path(C.project_base(ASSET,str(project))+'.json').read_text())
            assert len(saved['vfx_edits'])==1 and saved['vfx_edits'][0]['export_indices']==[3]
            assert saved['vfx_edits'][0]['stops'][2][0]==.125
            assert set(saved['vfx_edits'][0])=={'export_indices','stops','sample_count','channels'}
            open_editor();select_opacity();assert float(tab.locator('#mb-value').input_value())==.125
            assert tab.evaluate('vfxEditor.groups[1].original_samples[2][0]')==.5
            tab.locator('#mb-original-track').click();assert tab.evaluate('_vfxDirty()')
            open_edit_menu(tab).locator('#vfx-undo').click()
            assert float(tab.locator('#mb-value').input_value())==.125 and not tab.evaluate('_vfxDirty()')
            open_edit_menu(tab).locator('#vfx-redo').click()
            assert float(tab.locator('#mb-value').input_value())==.5 and tab.evaluate('_vfxDirty()')
            tab.locator('#vfx-save').click();tab.wait_for_function('vfxEditor===null')
            assert json.loads(Path(C.project_base(ASSET,str(project))+'.json').read_text())['vfx_edits']==[]
            checks.append('HTTP save persists only changed exports in the existing four-field sidecar format; reopening retains edits and the game reference, and restoring a track removes its saved LUT override')

            open_editor();select_opacity();tab.locator('#mb-value').fill('.25')
            tab.unroute('**/api/vfx_save')
            error = 'Could not save the effect because another application has locked the destination file.'
            tab.route('**/api/vfx_save',lambda route:route.fulfill(json={'ok':False,'error':error}))
            tab.set_viewport_size({'width': 375, 'height': 225})
            tab.locator('#vfx-save').click()
            status = tab.locator('#vfx-status')
            expect(status).to_have_text(f'Error: {error}')
            expect(status).to_be_in_viewport(ratio=1)
            assert status.evaluate('node => node.scrollWidth === node.clientWidth && node.scrollHeight === node.clientHeight'), 'The full save error must fit in the short footer'
            expect(tab.locator('#vfx-save')).to_be_in_viewport(ratio=1)
            error += ' Affected files: ' + ('C:/Atelier/Projects/Fixture/Content/LockedEffect.uasset ' * 9).strip()
            tab.locator('#vfx-save').click()
            expect(status).to_have_text(f'Error: {error}')
            status.press('End')
            expect(status).to_be_focused()
            tab.wait_for_function("""() => {
                const status = document.getElementById('vfx-status');
                return status.scrollTop > 0 && status.scrollTop + status.clientHeight >= status.scrollHeight - 1;
            }""")
            expect(tab.locator('#vfx-save')).to_be_in_viewport(ratio=1)
            timeline = tab.locator('#vfx-overlay [data-tool="tracks"]')
            timeline.click()
            expect(tab.locator('#mb-play')).to_be_in_viewport(ratio=1)
            expect(timeline).to_be_in_viewport(ratio=1)
            open_editor_tool(tab,'view','vfx')
            compare = tab.locator('[data-mb-compare="compare"]')
            compare.scroll_into_view_if_needed()
            expect(compare).to_be_in_viewport()
            assert compare.bounding_box()['x'] + compare.bounding_box()['width'] <= timeline.bounding_box()['x']
            open_editor_tool(tab,'tracks','vfx')
            tab.screenshot(path=str(report / 'motionboard-short-error.png'))
            tab.set_viewport_size({'width': 1400, 'height': 900})
            assert float(tab.locator('#mb-value').input_value())==.25 and tab.evaluate('_vfxDirty()')
            checks.append('A failed save keeps the full reason and Save control visible in a 375×225 window and retains the draft')
            tab.unroute('**/api/vfx_save');held=[]
            tab.route('**/api/vfx_save',lambda route:held.append(route))
            tab.locator('#vfx-save').click();tab.wait_for_function("document.getElementById('vfx-status').textContent==='Saving…'")
            tab.locator('#mb-value').fill('.75');assert held
            held.pop().continue_()
            tab.wait_for_function("document.getElementById('vfx-status').textContent.includes('newer changes remain unsaved')")
            assert float(tab.locator('#mb-value').input_value())==.75 and tab.evaluate('_vfxDirty()')
            tab.locator('#mb-reset-point').click();assert float(tab.locator('#mb-value').input_value())==.25
            assert not tab.evaluate('_vfxDirty()')
            checks.append('Failed saves retain the timeline draft; a save completing after another edit advances only the submitted baseline and keeps the newer point unsaved')

            tab.locator('#mb-original-track').click()
            tab.locator('#vfx-save').click();tab.wait_for_function("document.getElementById('vfx-status').textContent==='Saving…'")
            tab.locator('#mb-value').fill('.75');assert held
            held.pop().continue_()
            tab.wait_for_function("document.getElementById('vfx-status').textContent.includes('newer changes remain unsaved')")
            tab.locator('#mb-reset-point').click()
            assert float(tab.locator('#mb-value').input_value())==.5 and not tab.evaluate('_vfxDirty()')
            assert json.loads(Path(C.project_base(ASSET,str(project))+'.json').read_text())['vfx_edits']==[]
            assert not tab.evaluate('AtelierMotionboardData.modified(vfxEditor.groups[1])')
            checks.append('A game-original reset saved during a newer edit clears only its submitted restore intent; restoring that newer point leaves the track clean and its native LUT unmodified')

            tab.locator('#mb-play').click()
            tab.wait_for_function('__mbDraws>4')
            open_edit_menu(tab).locator('#bulk-edit-open').click();tab.wait_for_selector('#bulk-overlay.active')
            tab.wait_for_timeout(120);frozen=tab.evaluate('__mbDraws')
            tab.wait_for_timeout(180);assert tab.evaluate('__mbDraws')==frozen
            tab.locator('#bulk-close').click();tab.wait_for_function('count=>__mbDraws>count+2',arg=frozen)
            tab.locator('#mb-play').click();tab.locator('#vfx-close').click();tab.wait_for_function('vfxEditor===null')
            frozen=tab.evaluate('__mbDraws');tab.wait_for_timeout(180);assert tab.evaluate('__mbDraws')==frozen
            checks.append('Opening bulk editing suspends preview rendering and playback time; closing it resumes, and leaving VFX disposes the canvas renderer and stops animation frames')
            assert not errors,errors
    except BaseException:
        tab.screenshot(path=str(report/'motionboard-failure.png'))
        print('Motionboard status:',tab.locator('#vfx-status').inner_text(),flush=True)
        print('Motionboard errors:',errors,flush=True)
        raise
    finally:
        tab.close()
