# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Check the Audio & Voice Studio bank browser with a fixture catalogue."""

import io
import re
import wave
from urllib.parse import parse_qs, unquote, urlsplit
from playwright.sync_api import expect


def _audio_tool(studio, key):
    button = studio.locator(f'.viewer-rail [data-tool="{key}"]')
    expect(button).to_be_visible()
    if button.get_attribute('aria-expanded') != 'true':
        button.click()
    expect(button).to_have_attribute('aria-expanded', 'true')


def _audio_filters(studio):
    _audio_tool(studio, 'browse')
    filters = studio.locator('#as-browse-filters')
    if not filters.evaluate('el=>el.open'):
        filters.locator('summary').click()


def _audio_edit(studio):
    menu = studio.locator('.editor-history')
    if not menu.evaluate('el=>el.open'):
        menu.locator('summary').click()
    return menu


def run_audio_studio_checks(context, url, checks):
    tab = context.new_page()
    tab.set_viewport_size({'width': 1024, 'height': 600})
    moon = {
        'bank_rel': 'WwiseAudio/Windows/halloween2_bnk_1030.bnk',
        'stem': 'halloween2_bnk_1030', 'group_label': 'Moon Knight',
        'hero_id': '1030', 'category': 'hero',
    }
    banks = [moon] + [
        {'bank_rel': f'WwiseAudio/Windows/UI_{i}.bnk', 'stem': f'UI_{i}',
         'group_label': f'Announcer bank {i}', 'category': 'ui'}
        for i in range(1, 26)
    ]
    english = {**moon, 'bank_id': 'bank-en', 'bank_rel': 'voices.bnk', 'stem': 'Voices',
               'group_label': 'English voices', 'locale': 'English(US)',
               'source_path': 'WwiseAudio/Windows/English(US)/voices.bnk'}
    japanese = {**english, 'bank_id': 'bank-ja', 'group_label': 'Japanese voices',
                'locale': 'Japanese (JP)', 'source_path': 'WwiseAudio/Windows/Japanese/voices.bnk'}
    more_banks = [
        {'bank_rel': f'WwiseAudio/Windows/Ambience_{i}.bnk', 'stem': f'Ambience_{i}',
         'group_label': f'Ambience bank {i}', 'category': 'ambient'}
        for i in range(1, 245)
    ]
    banks += [english, japanese, *more_banks]
    clips = {
        bank['bank_id']: {
            **bank, 'ok': True, 'kind': 'bank', 'media_id': '42', 'bank_stem': bank['stem'],
            'game_rel': f"Audio/Banks/{bank['bank_id']}/42", 'label': f"{bank['group_label']} clip",
            'wem': {'codec': 'PCM', 'sample_rate': 48000, 'duration': 1, 'channels': 1},
            'original_wave': {'peaks': [0.1, 0.2], 'duration': 1}, 'edited': False,
        }
        for bank in (english, japanese)
    }
    clips['bank-en']['edited'] = True
    english_clip = clips['bank-en']['game_rel']
    japanese_clip = clips['bank-ja']['game_rel']
    legacy_clip = 'Audio/Banks/voices/42'
    stream = {'game_rel': 'Audio/Streams/moon-knight', 'media_id': '1030001',
              'group_label': 'Moon Knight', 'hero_id': '1030', 'category': 'hero'}
    english_stream = {'game_rel': 'Audio/Streams/voice-en', 'media_id': '2000001',
                      'group_label': 'English streamed voice', 'locale': 'English (US)',
                      'label': 'Community title music', 'label_source': 'sheet', 'category': 'music'}
    chinese_stream = {**english_stream, 'game_rel': 'Audio/Streams/voice-cn',
                      'group_label': 'Chinese streamed voice', 'locale': 'Chinese(CN)',
                      'label': 'Chinese streamed voice', 'label_source': ''}
    listed = [
        {**clips['bank-en'], 'label': 'Community melee swing', 'label_source': 'sheet'},
        {**clips['bank-ja'], 'label': 'Community Japanese line', 'label_source': 'sheet'},
        english_stream,
    ]
    listed.extend({'game_rel': f'Audio/Streams/fixture-{index}', 'media_id': str(index),
                   'label': f'Extra sound {index}', 'label_source': 'sheet'} for index in range(100))
    startup_sheets = []
    sheet_ready = False
    sheet_url = '**/api/audio/labels/sheet'

    def bank_details(route):
        key = parse_qs(urlsplit(route.request.url).query)['bank_rel'][0]
        if key == moon['bank_rel']:
            label = 'Fixture dialogue from sheet' if sheet_ready else 'Fixture dialogue'
            result = [{'media_id': '77771', 'game_rel': 'Audio/Banks/Moon/77771', 'label': label}]
        else:
            result = [clips[key]] if key in clips else []
        route.fulfill(json={'ok': True, 'clips': result})

    def clip_details(route):
        game_rel = parse_qs(urlsplit(route.request.url).query)['game_rel'][0]
        key = 'bank-ja' if game_rel == legacy_clip else game_rel.split('/')[2]
        route.fulfill(json=clips[key])

    def hold_startup_sheet(route):
        startup_sheets.append(route)

    tab.route('**/api/audio/catalog', lambda route: route.fulfill(json={
        'ok': True, 'banks': banks, 'streams': [stream, english_stream, chinese_stream],
        'tools': {'vgmstream': True, 'wav2wem': False},
    }))
    tab.route('**/api/audio/bank?*', bank_details)
    tab.route('**/api/audio/clip?*', clip_details)
    tab.route('**/api/audio/labels/clips', lambda route: route.fulfill(
        json={'ok': True, 'clips': listed, 'has_labels': True, 'skipped_banks': 0}))
    tab.route(sheet_url, hold_startup_sheet)
    try:
        scripts = []

        def load_editor(route):
            scripts.append(route.request.url)
            if len(scripts) == 1:
                route.abort()
            else:
                route.continue_()

        tab.route('**/static/audio-studio.js', load_editor)
        tab.goto(url)
        tab.wait_for_function('window.AtelierAudioStudio && window.atelierProject?.()')
        assert not scripts and not startup_sheets
        tab.locator('#settings-theme').select_option('dark', force=True)
        tab.wait_for_function("document.documentElement.dataset.theme === 'dark'")
        tab.locator('#menu-btn').click()
        tab.get_by_text('Audio & Voice Studio…', exact=True).click()
        tab.get_by_text('Audio Studio could not load. Open it again to retry.').wait_for()
        tab.locator('#ctx-menu.active').wait_for(state='hidden')
        tab.keyboard.press('Control+k')
        tab.get_by_role('combobox', name='Search commands').fill('Audio & Voice Studio')
        with tab.expect_request(sheet_url, timeout=5000) as startup:
            tab.keyboard.press('Enter')
        assert startup.value.method == 'POST' and startup.value.post_data_json == {'initial': True}
        assert len(scripts) == 2
        studio = tab.get_by_role('dialog', name='Audio & Voice Studio')
        _audio_tool(studio, 'file')
        studio.get_by_text('Compressed previews ready', exact=True).wait_for(timeout=3000)
        _audio_tool(studio, 'browse')
        english_bank = studio.locator('[data-audio-bank="bank-en"]')
        japanese_bank = studio.locator('[data-audio-bank="bank-ja"]')
        english_stream_row = studio.locator('[data-audio-clip="Audio/Streams/voice-en"]')
        chinese_stream_row = studio.locator('[data-audio-clip="Audio/Streams/voice-cn"]')
        assert japanese_bank.count() == 0, 'Non-English SoundBanks should be hidden by default.'
        assert chinese_stream_row.count() == 0, 'Non-English streams should be hidden by default.'
        expect(english_bank).to_be_visible()
        expect(english_stream_row).to_be_visible()
        expect(studio.locator('[data-audio-clip="Audio/Streams/moon-knight"]')).to_be_visible()
        _audio_filters(studio)
        language = studio.get_by_role('combobox', name='Audio language')
        expect(language).to_have_value('english')
        language.select_option(label='All languages')
        expect(japanese_bank).to_be_visible()
        expect(chinese_stream_row).to_be_visible()
        language.select_option(label='English')
        expect(japanese_bank).to_have_count(0)
        expect(chinese_stream_row).to_have_count(0)
        checks.append('Audio Studio starts with English and unlocalised audio and can show all languages')
        studio.get_by_text('Fixture dialogue', exact=True).wait_for()
        sheet_ready = True
        startup_sheets.pop().fulfill(json={'ok': True, 'labels': 1, 'cached': False})
        studio.get_by_text('Fixture dialogue from sheet', exact=True).wait_for()
        tab.unroute(sheet_url, hold_startup_sheet)
        checks.append('Atelier opens while first-launch sheet labels are pending and updates the open Audio Studio when they arrive')

        tab.set_viewport_size({'width': 740, 'height': 580})
        instructions = studio.locator('.as-empty-stage p')
        assert instructions.evaluate("""node =>
            getComputedStyle(node.parentElement, '::before').content === 'none'""")
        assert instructions.evaluate("""node => {
            const text = node.getBoundingClientRect();
            const editor = node.closest('.as-stage').getBoundingClientRect();
            return text.top >= editor.top && text.bottom <= editor.bottom;
        }"""), 'Choosing a clip should stay readable in the stacked layout.'
        tab.set_viewport_size({'width': 1024, 'height': 600})

        all_filter = studio.get_by_role('button', name='All', exact=True)
        selected_contrast = all_filter.evaluate("""button => {
            const {color, backgroundColor} = getComputedStyle(button);
            return AtelierColourFit.contrast(color, backgroundColor);
        }""")

        studio.get_by_role('button', name='UI & Announcer').click()
        studio.get_by_text('SoundBanks (25)', exact=True).wait_for()
        last_bank = studio.locator('.as-bank').last
        last_bank.scroll_into_view_if_needed()
        bank_layout = last_bank.evaluate("""bank => {
            const card = bank.getBoundingClientRect();
            const button = bank.querySelector('button').getBoundingClientRect();
            const list = bank.parentElement;
            const viewport = list.getBoundingClientRect();
            return {
                labelFits: button.bottom <= card.bottom,
                scrolledToBank: list.scrollTop > 0 && card.top >= viewport.top && card.bottom <= viewport.bottom,
            };
        }""")

        all_filter.click()
        studio.get_by_role('searchbox').fill('moon')
        assert studio.locator('.as-bank-name').all_text_contents() == ['Moon Knight']
        studio.get_by_role('button', name='Heroes').click()
        hero_banks = studio.locator('.as-bank-name').all_text_contents()
        hero_streams = studio.locator(f'[data-audio-clip="{stream["game_rel"]}"]').count()

        actual = {'contrast_passes': selected_contrast >= 4.5, 'bank_layout': bank_layout,
                  'hero_banks': hero_banks, 'hero_streams': hero_streams}
        assert actual == {
            'contrast_passes': True,
            'bank_layout': {'labelFits': True, 'scrolledToBank': True},
            'hero_banks': ['Moon Knight'],
            'hero_streams': 1,
        }, (actual, selected_contrast)
        checks.append('Audio Studio scrolls full SoundBank rows, keeps selected categories readable, '
                      'and finds Moon Knight banks and streams under Heroes')

        all_filter.click()
        moon_bank = studio.locator('[data-audio-bank]').filter(has_text='Moon Knight')
        if moon_bank.get_attribute('aria-expanded') == 'false':
            moon_bank.click()
        moon_clip = studio.get_by_role('button', name='Fixture dialogue', exact=False)
        studio.locator('.as-bank-clips').first.wait_for()
        moon_clip.wait_for(timeout=1500)
        studio.get_by_role('searchbox').fill('moon 77771')
        moon_clip.wait_for(timeout=1500)
        checks.append('Searching by hero reveals sounds in its bank and also supports narrowing the search by clip ID')

        studio.get_by_role('searchbox').fill('')
        more = studio.get_by_role('button', name=re.compile(r'Show \d+ more SoundBanks'))
        tail = studio.get_by_role('button', name=re.compile(r'^Ambience bank 244\b'))
        for _ in range(5):
            if not more.count() or tail.count():
                break
            more.click()
        last_bank_reachable = tail.count() == 1

        for path in (japanese_clip, legacy_clip):
            _audio_tool(studio, 'browse')
            if japanese_bank.count() and japanese_bank.get_attribute('aria-expanded') == 'true':
                japanese_bank.click()
            tab.evaluate('path => AtelierAudioStudio.openClip(path)', path)
            studio.get_by_role('heading', name='Japanese voices clip').wait_for()
            _audio_filters(studio)
            expect(language).to_have_value('all')
            actual[path] = {
                'expanded': japanese_bank.get_attribute('aria-expanded') == 'true',
                'selected': studio.locator(f'[data-audio-clip="{japanese_clip}"][aria-current="true"]').count() == 1,
            }
        _audio_tool(studio, 'listen')
        original = studio.get_by_role('button', name='Original', exact=True)
        original.click()
        play = studio.get_by_role('button', name='Play', exact=True)
        assert play.is_enabled()
        studio.locator('[data-tool="listen"]').click()
        for width, height in ((536, 281), (715, 375), (429, 225)):
            tab.set_viewport_size({'width': width, 'height': height})
            expect(play).to_be_in_viewport(ratio=1)
            menu = _audio_edit(studio)
            for selector in ('#as-undo', '#as-redo'):
                menu.locator(selector).scroll_into_view_if_needed()
                expect(menu.locator(selector)).to_be_in_viewport(ratio=1)
            menu.locator('summary').click()
            _audio_tool(studio, 'file')
            studio.locator('#as-audio-mod-tools').scroll_into_view_if_needed()
            expect(studio.locator('#as-audio-mod-tools')).to_be_in_viewport(ratio=1)
            expect(studio.get_by_role('button', name='Save edit')).to_be_in_viewport(ratio=1)
            expect(studio.get_by_role('button', name='Close Audio Studio')).to_be_in_viewport(ratio=1)
            _audio_tool(studio, 'browse')
            expect(studio.get_by_role('searchbox')).to_be_in_viewport(ratio=1)
            studio.locator('[data-tool="browse"]').click()
            expect(play).to_be_in_viewport(ratio=1)
            _audio_tool(studio, 'replace')
            studio.locator('.as-dropzone').scroll_into_view_if_needed()
            expect(studio.locator('.as-dropzone')).to_be_in_viewport()
            studio.locator('[data-tool="replace"]').click()
        tab.set_viewport_size({'width': 1024, 'height': 600})
        checks.append('Short Audio Studio windows keep playback and Save edit visible and switch between the bank browser and clip editor')
        play_contrast = play.evaluate("""button => {
            const ink = getComputedStyle(button.querySelector('span')).color;
            const icon = getComputedStyle(button.querySelector('path')).fill;
            const {backgroundColor} = getComputedStyle(button);
            return Math.min(AtelierColourFit.contrast(ink, backgroundColor),
                            AtelierColourFit.contrast(icon, backgroundColor));
        }""")

        _audio_tool(studio, 'browse')
        for key in ('bank-en', 'bank-ja'):
            bank = studio.locator(f'[data-audio-bank="{key}"]')
            if bank.get_attribute('aria-expanded') == 'false':
                bank.click()
        english_row = studio.locator(f'[data-audio-clip="{english_clip}"]')
        japanese_row = studio.locator(f'[data-audio-clip="{japanese_clip}"]')

        studio.locator('#as-stage').evaluate('el=>el.scrollTop=0')
        canvas = studio.locator('#as-wave-canvas').element_handle()
        transport = studio.locator('.as-transport').element_handle()
        def positions():
            return [target.bounding_box()['y'] for target in (canvas, transport)]
        start = positions()
        clips['bank-ja']['subtitle'] = 'A long project note that wraps across several lines. ' * 4
        tab.evaluate("""path => {
            const fetch = window.atelierFetch;
            window.atelierFetch = (url, ...opts) => {
                if (url !== '/api/audio/clip?game_rel=' + encodeURIComponent(path)) return fetch(url, ...opts);
                return new Promise(resolve => {
                    window.resumeAudioClip = async () => {
                        window.atelierFetch = fetch;
                        const response = await fetch(url, ...opts);
                        const json = await response.json();
                        resolve({ok: response.ok, json: () => json});
                    };
                });
            };
        }""", english_clip)
        english_row.click()
        tab.wait_for_function('!!window.resumeAudioClip')
        assert canvas.evaluate('el=>el.isConnected') and transport.evaluate('el=>el.isConnected')
        expect(studio.locator('.as-wave-card')).to_have_attribute('aria-busy', 'true')
        expect(studio.locator('#as-play-btn')).to_be_disabled()
        expect(english_row).to_be_focused()
        assert positions() == start, (positions(), start)
        japanese_row.click()
        studio.get_by_role('heading', name='Japanese voices clip').wait_for()
        expect(japanese_row).to_be_focused()
        expect(studio.locator('#as-play-btn')).to_be_enabled()
        expect(studio.locator('.as-wave-card')).to_have_attribute('aria-busy', 'false')
        baseline = canvas.evaluate('async el=>{await new Promise(requestAnimationFrame);return el.toDataURL()}')
        tab.evaluate('window.resumeAudioClip()')
        assert canvas.evaluate('async el=>{await new Promise(requestAnimationFrame);return el.toDataURL()}') == baseline
        assert positions() == start, (positions(), start)
        del clips['bank-ja']['subtitle']
        checks.append('Delayed clip and a long subtitle keep the same waveform, transport and row focus; stale results never repaint the active clip')
        assert studio.locator('.as-clip-heading').count() == 1
        latest_clip_wins = studio.locator('.as-clip-heading').inner_text() == 'Japanese voices clip'

        # Finish a real WAV decode after moving to another clip.
        english_row.click()
        studio.get_by_role('heading', name='English voices clip').wait_for()
        tab.evaluate("""() => {
            const decode = AudioContext.prototype.decodeAudioData;
            AudioContext.prototype.decodeAudioData = async function (...args) {
                const audio = await decode.apply(this, args);
                return new Promise(resolve => {
                    window.resumeDecodedAudio = () => {
                        AudioContext.prototype.decodeAudioData = decode;
                        resolve(audio);
                    };
                });
            };
        }""")
        sample = io.BytesIO()
        with wave.open(sample, 'wb') as wav:
            wav.setparams((1, 2, 48000, 480, 'NONE', 'not compressed'))
            wav.writeframes(bytes(960))
        _audio_tool(studio, 'replace')
        studio.locator('#as-file-input').set_input_files(
            {'name': 'delayed.wav', 'mimeType': 'audio/wav', 'buffer': sample.getvalue()})
        tab.wait_for_function('!!window.resumeDecodedAudio')
        _audio_tool(studio, 'browse')
        japanese_row.click()
        studio.get_by_role('heading', name='Japanese voices clip').wait_for()
        tab.evaluate("""async () => {
            window.resumeDecodedAudio();
            await new Promise(requestAnimationFrame);
        }""")
        _audio_tool(studio, 'listen')
        replacement_stays_with_clip = studio.get_by_role('group', name='Audio preview source').get_by_role(
            'button', name='Edited', exact=True).is_disabled()
        expected_link = {'expanded': True, 'selected': True}
        regressions = {
            'last_bank_reachable': last_bank_reachable,
            'canonical_link': actual[japanese_clip],
            'legacy_link': actual[legacy_clip],
            'play_readable': play_contrast >= 4.5,
            'latest_clip_wins': latest_clip_wins,
            'replacement_stays_with_clip': replacement_stays_with_clip,
        }
        assert regressions == {
            'last_bank_reachable': True,
            'canonical_link': expected_link,
            'legacy_link': expected_link,
            'play_readable': True,
            'latest_clip_wins': True,
            'replacement_stays_with_clip': True,
        }, (regressions, play_contrast)
        checks.append('Audio Studio reveals later SoundBanks, follows canonical and legacy language-specific clips, '
                      'keeps Play legible, and ignores a delayed clip or replacement from an earlier selection')
        _audio_tool(studio, 'browse')
        english_row.click()
        _audio_tool(studio, 'file')
        expect(studio.get_by_text('SoundBank: Voices', exact=False)).to_be_visible()
        edit_state = studio.locator('.as-edit-state')
        expect(edit_state).to_have_text('Applied to project')
        test_wav = io.BytesIO()
        with wave.open(test_wav, 'wb') as wav:
            wav.setparams((1, 2, 48000, 48000, 'NONE', 'not compressed'))
            wav.writeframes(bytes(96000))
        preview_url = '**/api/audio/wav?*'

        def unavailable(route):
            route.fulfill(status=503, body='Preview unavailable')

        tab.route(preview_url, unavailable)
        _audio_tool(studio, 'listen')
        studio.locator('#as-ver-orig').click()
        tab.emulate_media(reduced_motion='reduce')
        wave_notice = studio.locator('.as-wave-notice')
        play = studio.get_by_role('button', name='Play', exact=True)
        play.press('Enter')
        expect(wave_notice).to_have_text('This preview could not play. Select Play to retry or switch recording.')
        expect(wave_notice).to_have_attribute('role', 'status')
        expect(wave_notice).to_be_in_viewport()
        assert studio.locator('.as-wave-card').evaluate("el => getComputedStyle(el).transitionDuration") == '0s'
        expect(play).to_be_focused()
        tab.unroute(preview_url, unavailable)
        tab.route(preview_url, lambda route: route.fulfill(body=test_wav.getvalue(), content_type='audio/wav'))
        play.press('Enter')
        expect(studio.get_by_role('button', name='Pause', exact=True)).to_be_visible()
        expect(wave_notice).to_be_empty()
        studio.get_by_role('button', name='Pause', exact=True).press('Enter')
        tab.emulate_media(reduced_motion='no-preference')
        checks.append('A failed waveform preview reports locally without motion; Play retries the same source and keeps keyboard focus')
        tab.route('**/api/audio/mix', lambda route: route.fulfill(
            body=test_wav.getvalue(), content_type='audio/wav',
            headers={'X-Atelier-Wave': '{"peaks":[0.1,0.2],"duration":1,"lufs":-20}'}))
        waveform = studio.locator('#as-wave-canvas').element_handle()
        studio.locator('#as-ver-orig').click()
        assert waveform.evaluate("el => el === document.getElementById('as-wave-canvas')")
        expect(studio.locator('#as-ver-orig')).to_have_attribute('aria-pressed', 'true')
        expect(studio.locator('#as-ver-edit')).to_have_attribute('aria-pressed', 'false')
        from studio_drag_probe import drag_probe
        wrap = studio.locator('#as-wave-wrap')
        studio.locator('#as-ver-orig').press('c')
        expect(studio.locator('#as-ver-edit')).to_have_attribute('aria-pressed', 'true')
        studio.locator('#as-ver-edit').press('c')
        expect(studio.locator('#as-ver-orig')).to_have_attribute('aria-pressed', 'true')
        drag_probe(tab, wrap, 'audio-waveform')
        wrap.scroll_into_view_if_needed()
        bounds = wrap.bounding_box()
        wrap.click(position={'x': bounds['width'] / 2, 'y': bounds['height'] / 2})
        half_second = re.compile(r'^0:00\.(?:4[89]|5[012]) / 0:01\.00$')
        expect(studio.locator('#as-time')).to_have_text(half_second)
        seek = studio.get_by_role('slider', name='Playback position')
        studio.get_by_role('button', name='Original', exact=True).focus()
        tab.keyboard.press('Tab')
        # Focus order can include Edited and the existing gain control; the seek
        # surface itself must be reachable without clicking the waveform.
        for _ in range(15):
            if seek.evaluate('el => document.activeElement === el'):
                break
            tab.keyboard.press('Tab')
        expect(seek).to_be_focused()
        expect(seek).to_be_in_viewport()
        expect(seek).to_have_attribute('aria-valuenow', '50')
        burst = seek.evaluate("""async control => {
          // Synchronously send a burst through the existing keyboard seek
          // handler. Observe the real canvas so a throttled label alone
          // cannot pass this check.
          await new Promise(resolve=>requestAnimationFrame(resolve));
          const proto = CanvasRenderingContext2D.prototype;
          const draw = proto.fillRect;
          let waveformDraws = 0;
          proto.fillRect = function(...args) {
            if (this.canvas.id === 'as-wave-canvas' && args[0] === 0 && args[1] === 0) waveformDraws++;
            return draw.apply(this, args);
          };
          try {
            for (let i=0; i<16; i++) control.dispatchEvent(new KeyboardEvent('keydown', {key:'ArrowRight', bubbles:true}));
            const immediate = {value: control.getAttribute('aria-valuenow'), draws:waveformDraws,
              text:document.getElementById('as-time').textContent};
            await new Promise(resolve=>requestAnimationFrame(resolve));
            return {...immediate, nextDraws:waveformDraws};
          } finally { proto.fillRect = draw; }
        }""")
        assert burst == {'value':'66','text':'0:00.66 / 0:01.00','draws':0,'nextDraws':1}, burst
        checks.append('A burst of audio seeks updates the actual playhead and numeric readout immediately and paints one waveform frame')
        x, y = bounds['x'] + 10, bounds['y'] + bounds['height'] / 2
        tab.mouse.move(x, y)
        tab.mouse.down()
        tab.mouse.move(x + (bounds['width'] - 20) * 0.75, y, steps=4)
        tab.mouse.up()
        expect(seek).to_have_attribute('aria-valuenow', '75')
        wrap.click(position={'x': bounds['width'] / 2, 'y': bounds['height'] / 2})
        expect(seek).to_have_attribute('aria-valuetext', '0:00.50 of 0:01.00')
        seek.press('ArrowRight')
        expect(seek).to_have_attribute('aria-valuenow', '51')
        seek.press('PageDown')
        expect(seek).to_have_attribute('aria-valuenow', '41')
        seek.press('End')
        expect(studio.locator('#as-time')).to_have_text('0:01.00 / 0:01.00')
        seek.press('Home')
        expect(studio.locator('#as-time')).to_have_text('0:00.00 / 0:01.00')
        seek.press('Space')
        expect(studio.get_by_role('button', name='Pause', exact=True)).to_be_visible()
        seek.press('Space')
        expect(studio.get_by_role('button', name='Play', exact=True)).to_be_visible()
        wrap.click(position={'x': bounds['width'] / 2, 'y': bounds['height'] / 2})
        expect(studio.locator('#as-time')).to_have_text(half_second)
        checks.append('Waveform is keyboard-reachable at 1024x600: arrow, page and endpoint keys seek, Space still plays/pauses, and pointer seeking still works')
        scrubbed = studio.locator('#as-time').inner_text()
        studio.locator('#as-ver-edit').click()
        assert waveform.evaluate("el => el === document.getElementById('as-wave-canvas')")
        expect(studio.locator('#as-ver-edit')).to_have_attribute('aria-pressed', 'true')
        expect(studio.locator('#as-ver-orig')).to_have_attribute('aria-pressed', 'false')
        expect(studio.locator('#as-time')).to_have_text(scrubbed)
        expect(studio.locator('#as-ver-edit')).to_be_focused()
        plate = studio.locator('.as-ab-segment .at-detent-plate')
        expect(plate).to_have_count(1)
        expect(plate).to_have_attribute('aria-hidden', 'true')
        tab.wait_for_function("""() => {
            const selected = document.querySelector('.as-ab-segment [aria-pressed="true"]');
            const plate = document.querySelector('.as-ab-segment .at-detent-plate');
            const a = selected.getBoundingClientRect(), b = plate.getBoundingClientRect();
            return !plate.hidden && Math.abs(a.x - b.x) < 1 && Math.abs(a.width - b.width) < 1;
        }""", timeout=3000)
        # The same controls and readout survive an accessibility change
        # without adding a second cue over the waveform.
        tab.emulate_media(reduced_motion='reduce')
        for version in ('orig', 'edit'):
            selector = studio.locator('#as-ver-' + version)
            selector.press('Enter')
            expect(selector).to_be_focused()
            expect(selector).to_have_attribute('aria-pressed', 'true')
            expect(studio.locator('#as-time')).to_have_text(scrubbed)
            assert waveform.evaluate("el => el === document.getElementById('as-wave-canvas')")
            assert studio.locator('.as-ab-segment .at-detent-plate').count() <= 1
        tab.emulate_media(reduced_motion='no-preference')
        checks.append('Switching preview sources keeps focus, waveform and playback position with a single selection indicator')
        _audio_tool(studio, 'mix')
        gain = studio.locator('#as-gain')
        drag_probe(tab, gain, 'audio-gain')
        gain.fill('0')
        gain.fill('2')
        expect(edit_state).to_have_text('Unsaved mix changes')
        expect(studio.locator('#as-undo')).to_be_enabled()
        expect(studio.locator('#as-status')).to_contain_text('Preview only')
        gain.press('Control+z')
        expect(gain).to_have_value('0')
        expect(gain).to_be_focused()
        expect(studio.locator('#as-redo')).to_be_enabled()
        gain.press('Control+Shift+z')
        expect(gain).to_have_value('2')
        assert waveform.evaluate("el => el === document.getElementById('as-wave-canvas')")
        expect(studio.locator('.as-advanced')).to_be_visible()
        expect(studio.locator('[data-tool="mix"]')).to_have_attribute('aria-expanded', 'true')
        checks.append('Mix undo and redo preserve the open gain panel, keyboard focus and exact waveform element')
        studio.locator('#as-gain').fill('0')
        expect(edit_state).to_have_text('Applied to project')
        studio.locator('#as-gain').fill('3')
        _audio_tool(studio, 'replace')
        studio.locator('#as-clear-file-btn').click()
        expect(edit_state).to_have_text('Applied to project')
        expect(studio.locator('#as-gain')).to_have_value('0')
        expect(studio.locator('#as-undo')).to_be_disabled()
        expect(studio.locator('#as-redo')).to_be_disabled()
        studio.locator('#as-file-input').set_input_files(
            {'name': 'audit.wav', 'mimeType': 'audio/wav', 'buffer': test_wav.getvalue()})
        expect(edit_state).to_have_text('Unsaved replacement')
        studio.locator('#as-clear-file-btn').click()
        expect(edit_state).to_have_text('Applied to project')
        tab.unroute('**/api/audio/wav?*')
        checks.append('Audio Studio identifies the active bank and save state, preserves A/B position and keyboard focus, and labels unsaved mix/replacement edits')
        _check_audio_draft(tab, studio, english_row, japanese_row, test_wav.getvalue(), checks)
        english_row.click()
        studio.get_by_role('heading', name='English voices clip').wait_for()
        _check_save_cue(tab, studio, clips['bank-en'], checks)
        _check_clip_writes(tab, studio, english_row, japanese_row, clips['bank-en'], sample.getvalue(), checks)
        _check_subtitle_search(tab, studio, english_row, checks)
        _check_sheet_labels(tab, studio, english_row, clips['bank-en'], sample.getvalue(), checks)
        _check_test_download(tab, studio, japanese_row, checks)
        _check_audio_mod_tools(tab, studio, checks)
        _check_project_context(tab, studio, english_row, checks)
        tab.locator('#menu-btn').click()
        tab.locator('#ctx-menu').get_by_role('button', name='Audio & Voice Studio…').click()
        expect(studio).to_be_visible()
        assert len(scripts) == 2
        checks.append('Audio Studio defers the editor and sheet request, retries from the keyboard palette, '
                      'and reopens from the menu without loading the editor again')
        _audio_filters(studio)
        language.select_option(label='English')
        search = studio.get_by_role('searchbox')
        sheet_filter = studio.get_by_role('button', name='Sheet labels', exact=True)
        expect(sheet_filter).to_have_attribute('aria-pressed', 'false')
        expect(english_bank).to_have_attribute('aria-expanded', 'false')
        search.fill('melee swing')
        row = studio.get_by_text('Community melee swing', exact=True)
        expect(row).to_be_visible(timeout=2000)
        row.click()
        expect(studio.get_by_role('heading', name='English voices clip')).to_be_visible()
        search.fill('community')
        expect(studio.get_by_text('Community Japanese line', exact=True)).to_have_count(0)
        expect(studio.get_by_text('Community title music', exact=True)).to_have_count(1)
        studio.get_by_role('button', name='Heroes').click()
        expect(studio.get_by_text('Community title music', exact=True)).to_have_count(0)
        expect(row).to_be_visible()
        studio.get_by_role('button', name='All', exact=True).click()
        checks.append('Normal audio search finds sheet labels in closed banks and respects language, category and visible matches')
        search.fill('')
        sheet_filter.click(timeout=2000)
        expect(studio.get_by_text('Community melee swing', exact=True)).to_be_visible()
        expect(studio.get_by_text('Community title music', exact=True)).to_be_visible()
        expect(studio.get_by_text('Community Japanese line', exact=True)).to_have_count(0)
        expect(studio.locator('.as-bank')).to_have_count(0)
        studio.get_by_role('button', name='Show 2 more clips', exact=True).click()
        expect(studio.get_by_text('Extra sound 99', exact=True)).to_be_visible()
        search.fill('English swing')
        expect(studio.locator('.as-clip-row')).to_have_count(1)
        studio.get_by_text('Community melee swing', exact=True).click()
        expect(studio.get_by_role('heading', name='English voices clip')).to_be_visible()
        search.fill('')
        language.select_option(label='All languages')
        expect(studio.get_by_text('Community Japanese line', exact=True)).to_be_visible()
        checks.append('Sheet labels browses unopened banks and loose streams, searches labels and opens the exact clip')
    finally:
        tab.close()


def _check_audio_mod_tools(tab, studio, checks):
    _audio_tool(studio, 'file')
    studio.get_by_role('button', name='Audio mod tools').click()
    tools = tab.get_by_role('dialog', name='Audio mod tools')
    route_url = '**/api/audio/tools/run'
    requests = []

    def run(route):
        requests.append(route.request)
        if route.request.headers.get('content-type') == 'application/json':
            body = route.request.post_data_json
            assert body['action'] == 'layer_targets'
            assert body['options']['media_id'] == 42
            route.fulfill(json={'ok': True, 'result': {'bank_path': 'WwiseAudio/Windows/Japanese/voices.bnk',
                           'targets': [{'event_id': 7, 'event_name': 'Voice event', 'template_id': 8}]}})
            return
        route.fulfill(json={'ok': True, 'result': {'collisions': [{'path': 'fixture'}]},
                            'download': {'id': 'test-output', 'name': 'atelier-audio-merge.zip'}})

    tab.route(route_url, run)
    try:
        tools.get_by_label('Workflow').select_option('merge')
        tools.get_by_label('Priority mod').set_input_files(
            {'name': 'first.pak', 'mimeType': 'application/octet-stream', 'buffer': b'first'})
        tools.get_by_label('Second mod').set_input_files(
            {'name': 'second.pak', 'mimeType': 'application/octet-stream', 'buffer': b'second'})
        tools.get_by_role('button', name='Merge', exact=True).click()
        tools.get_by_text('1 overlap', exact=True).wait_for()
        link = tools.get_by_role('link', name='Download results')
        assert link.get_attribute('href') == '/api/audio/tools/download/test-output'
        assert requests[0].method == 'POST'
        assert 'multipart/form-data' in requests[0].headers['content-type']
        assert 'priority' in requests[0].post_data and 'secondary' in requests[0].post_data
        tools.get_by_label('Workflow').select_option('layer')
        tools.get_by_role('button', name='Find events for this clip').click()
        tools.get_by_label('Playback event').select_option('7')
        tools.get_by_label('Audio to add').set_input_files(
            {'name': 'layer.wav', 'mimeType': 'audio/wav', 'buffer': b'fixture'})
        tools.get_by_role('button', name='Add layer to package').click()
        tools.get_by_role('button', name='Build audio package').click()
        tools.get_by_role('link', name='Download results').wait_for()
        assert 'stage_authoring' in requests[-1].post_data and 'audio_0' in requests[-1].post_data
    finally:
        tab.unroute(route_url, run)
        tools.get_by_role('button', name='Close', exact=True).click()
    checks.append('Audio mod tools merges uploaded containers and builds a staged event layer inside Atelier')


def _check_test_download(tab, studio, row, checks):
    _audio_tool(studio, 'browse')
    row.click()
    studio.get_by_role('heading', name='Japanese voices clip').wait_for()
    _audio_tool(studio, 'file')
    studio.get_by_text('In-game test', exact=True).click(timeout=2000)
    studio.get_by_label('Test scope').select_option('isolate')
    route_url = '**/api/audio/test-build'
    tab.route(route_url, lambda route: route.fulfill(
        body=b'PK\x03\x04 fixture', content_type='application/zip'))
    try:
        with tab.expect_request(route_url) as request, tab.expect_download() as download:
            studio.get_by_role('button', name='Download test package').click()
        assert request.value.post_data_json == {'bank_rel': 'bank-ja', 'media_id': '42',
                                                 'mode': 'numbered', 'isolate': True}
        assert download.value.suggested_filename == 'atelier-audio-test.zip'
        assert studio.get_by_role('heading', name='Japanese voices clip').is_visible()
    finally:
        tab.unroute(route_url)
    checks.append('The in-game test exports a separate download for the exact selected costume and language')


def _check_sheet_labels(tab, studio, english_row, clip, wav_bytes, checks):
    saved = dict(clip)
    clip['event_names'] = ['vo_fixture_ult_play']
    clip.update(subtitle='Costume dialogue', subtitle_source='hero_voice', voice_category='Ultimate callout')
    _audio_tool(studio, 'browse')
    english_row.click()
    studio.get_by_role('heading', name='English voices clip').wait_for()
    _audio_tool(studio, 'replace')
    studio.locator('#as-file-input').set_input_files({'name': 'sheet-test.wav', 'mimeType': 'audio/wav', 'buffer': wav_bytes})
    studio.get_by_text('Replacement ready: sheet-test.wav', exact=False).wait_for()

    def load(route):
        clip.update(label='Community ultimate', label_source='sheet')
        route.fulfill(json={'ok': True, 'labels': 1, 'cached': False})

    _audio_tool(studio, 'file')
    url = '**/api/audio/labels/sheet'
    tab.route(url, load)
    try:
        with tab.expect_request(url) as request:
            studio.get_by_role('button', name='Refresh audio catalogue and sheet labels', exact=True).click(timeout=2000)
        assert request.value.method == 'POST' and request.value.post_data_json == {'initial': False}
        heading = studio.get_by_role('heading', name='Community ultimate')
        heading.wait_for()
        assert 'vo_fixture_ult_play' in heading.get_attribute('title')
        assert 'Costume dialogue' in studio.locator('.as-subtitle-quote').inner_text()
        assert 'Ultimate callout' in studio.locator('.as-specs').inner_text()
        assert 'Community ultimate' in english_row.inner_text()
        assert 'Costume dialogue' in english_row.inner_text()
        assert 'sheet-test.wav' in studio.locator('.as-drop-title').inner_text()
        checks.append('Loading sheet labels updates the selected clip and retains its staged replacement')
    finally:
        clip.clear()
        clip.update(saved)
        tab.unroute(url, load)


def _check_subtitle_search(tab, studio, english_row, checks):
    _audio_tool(studio, 'browse')
    english_row.click()
    studio.get_by_role('heading', name='English voices clip').wait_for()
    delayed = []

    def search(route):
        query = parse_qs(urlsplit(route.request.url).query).get('q', [''])[0]
        if query == 'old':
            delayed.append(route)
        else:
            route.fulfill(json={'ok': True, 'lines': [{'text': 'Result for ' + query, 'key': query}]})

    tab.route('**/api/audio/subtitles/search?*', search)
    try:
        _audio_tool(studio, 'notes')
        studio.locator('#as-find-sub-btn').click()
        searchbox = studio.locator('#as-sub-search-input')
        with tab.expect_request(lambda request: 'q=old' in request.url):
            searchbox.fill('old')
        searchbox.fill('new')
        hits = studio.locator('#as-sub-search-results')
        hits.get_by_text('Result for new', exact=False).wait_for()
        assert delayed
        with tab.expect_response(lambda response: 'q=old' in response.url):
            delayed.pop().fulfill(json={'ok': True, 'lines': [{'text': 'Obsolete result', 'key': 'old'}]})
        tab.evaluate('new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))')
        assert 'Result for new' in hits.inner_text(), hits.inner_text()
        assert 'Obsolete result' not in hits.inner_text()
        searchbox.press('Escape')
        expect(searchbox).to_have_count(0)
        expect(studio.locator('#as-find-sub-btn')).to_be_focused()
        expect(studio).to_be_visible()
        checks.append('Audio subtitle search ignores late results; Escape dismisses it in place and restores focus')
    finally:
        tab.unroute('**/api/audio/subtitles/search?*', search)


def _check_save_cue(tab, studio, clip, checks):
    tab.locator('[data-theme-preset=comic]').dispatch_event('click')
    tab.wait_for_function("document.documentElement.dataset.palette === 'comic'")
    assert studio.locator('.as-head').evaluate('el => getComputedStyle(el).backgroundImage').startswith('linear-gradient')
    assert studio.locator('#as-wave-canvas').evaluate('el => getComputedStyle(el).backdropFilter') == 'none'
    row_border = studio.locator('.as-bank').first.evaluate("""el => {
        const style=getComputedStyle(el); return [style.borderTopWidth,style.borderBottomWidth]
    }""")
    assert row_border == ['0px', '1px'], row_border
    save = studio.locator('#as-save-btn')
    url = '**/api/audio/save'
    # Observe the cue at insertion, including if its 640 ms run is over by the next test step.
    tab.evaluate("""() => {
        window.__savePulses = [];
        window.__savePulseWatch = new MutationObserver(records => {
            for (const record of records) for (const node of record.addedNodes) {
                if (!node.matches?.('.as-save-pulse')) continue;
                const s=getComputedStyle(node);
                window.__savePulses.push([s.animationDuration, s.animationIterationCount]);
            }
        });
        window.__savePulseWatch.observe(document.getElementById('as-save-btn'), {childList:true});
    }""")
    try:
        for mode, ok, count in [('full', False, 0), ('full', True, 1), ('off', True, 1)]:
            tab.evaluate("mode => document.documentElement.dataset.motionMode = mode", mode)
            tab.route(url, lambda route: route.fulfill(
                status=200 if ok else 500, json={'ok':ok, 'clip':clip, 'error':'Fixture save failed'}))
            save.click()
            expect(studio.locator('#as-status')).to_contain_text(
                'Applied to project' if ok else 'Save error: Fixture save failed')
            expect(save).to_be_enabled()
            tab.evaluate('new Promise(requestAnimationFrame)')
            assert tab.evaluate('window.__savePulses') == [['0.64s','1']] * count
            expect(studio.locator('.as-save-pulse')).to_have_count(0)
            tab.unroute(url)
    finally:
        tab.locator('[data-theme-preset=studio]').dispatch_event('click')
        tab.evaluate("document.documentElement.dataset.motionMode = 'full'")
    checks.append('Atmospheric Audio uses a palette-aware header and flat banks; only current confirmed Full-motion saves pulse')


def _check_audio_draft(tab, studio, english_row, japanese_row, wav_bytes, checks):
    _audio_tool(studio, 'browse')
    japanese_row.click()
    studio.get_by_role('heading', name='Japanese voices clip').wait_for()
    expect(studio.locator('#as-gain')).to_be_disabled()
    expect(studio.locator('.as-subtitle-quote')).to_be_hidden()
    _audio_tool(studio, 'replace')
    with tab.expect_request('**/api/audio/mix') as mix:
        studio.locator('#as-file-input').set_input_files(
            {'name': 'new.wav', 'mimeType': 'audio/wav', 'buffer': wav_bytes})
    assert 'multipart/form-data' in mix.value.headers['content-type']
    expect(studio.locator('#as-play-btn')).to_be_enabled()
    _audio_tool(studio, 'browse')
    english_row.click()
    studio.get_by_role('heading', name='English voices clip').wait_for()
    expect(studio.locator('.as-drop-title')).not_to_contain_text('new.wav')
    studio.get_by_role('button', name='Drafts (1)').click()
    expect(studio.locator('.as-drop-title')).to_contain_text('new.wav')
    expect(studio.locator('#as-play-btn')).to_be_enabled()
    # The real endpoint returns a sidecar and processed waveform, not a clip.
    url = '**/api/audio/save'
    tab.route(url, lambda route: route.fulfill(json={
        'ok': True, 'meta': {'dsp': {'gain_db': 2}}, 'edited_wave': {'duration': 0.6, 'peaks': [0.2]},
    }))
    try:
        with tab.expect_request(url) as save:
            studio.locator('#as-save-btn').click()
        assert 'multipart/form-data' in save.value.headers['content-type']
        expect(studio.locator('.as-edit-state')).to_have_text('Applied to project')
        expect(studio.locator('#as-time')).to_contain_text('/ 0:00.60')
        expect(studio.locator('#as-reset-btn')).to_be_enabled()
        expect(studio.locator('#as-ver-edit')).to_have_attribute('aria-pressed', 'true')
        expect(studio.locator('#as-drafts')).to_be_hidden()
        expect(studio.locator('#as-undo')).to_be_disabled()
        checks.append('Drafts stay with their source and a sidecar-only save immediately enables edited playback and reset')
    finally:
        tab.unroute(url)


def _check_clip_writes(tab, studio, english_row, japanese_row, english_clip, wav_bytes, checks):
    actual = {}
    project = tab.evaluate('window.atelierProject()')
    cases = [
        ('save', 'Save edit', {'clip': {**english_clip, 'label': 'Saved English clip'}}, 'Audio edit applied to project'),
        ('reset', 'Reset to original', {}, 'Audio clip restored to original'),
        ('subtitle', 'Save note', {}, 'Subtitle saved for this clip'),
    ]
    for endpoint, button, response, success in cases:
        held = []
        url = f'**/api/audio/{endpoint}'
        tab.route(url, lambda route: held.append(route))
        _audio_tool(studio, 'browse')
        english_row.click()
        studio.get_by_role('heading', name='English voices clip').wait_for()
        if endpoint == 'subtitle':
            _audio_tool(studio, 'notes')
            studio.get_by_role('button', name='Edit note').click()
            studio.get_by_label('Subtitle line').fill('Only for English')
            studio.get_by_label('Friendly label').fill('English note')

        if endpoint == 'reset':
            _audio_edit(studio)
        with tab.expect_request(url) as request:
            studio.get_by_role('button', name=button, exact=True).click()
        payload = request.value.post_data_json
        assert payload['game_rel'] == english_clip['game_rel'], payload
        assert unquote(request.value.headers.get('x-atelier-project', '')) == project

        _audio_tool(studio, 'browse')
        japanese_row.click()
        studio.get_by_role('heading', name='Japanese voices clip').wait_for()
        if endpoint in ('save', 'reset'):
            _audio_tool(studio, 'replace')
            studio.locator('#as-file-input').set_input_files(
                {'name': 'japanese.wav', 'mimeType': 'audio/wav', 'buffer': wav_bytes})
            studio.get_by_text('Replacement ready: japanese.wav', exact=False).wait_for()
        held.pop().fulfill(json={'ok': True, **response})
        tab.get_by_text(success, exact=True).wait_for()
        if endpoint == 'save':
            tab.wait_for_function("!document.getElementById('as-save-btn').disabled")
            assert len(tab.evaluate('window.__savePulses')) == 1, 'A stale save must not pulse for the new clip.'
            tab.evaluate('window.__savePulseWatch.disconnect()')
        tab.evaluate('new Promise(requestAnimationFrame)')
        actual[endpoint] = studio.locator('.as-clip-heading').inner_text() == 'Japanese voices clip'
        if endpoint in ('save', 'reset'):
            actual[endpoint] &= 'japanese.wav' in studio.locator('.as-drop-title').inner_text()
        if endpoint == 'subtitle':
            actual[endpoint] &= 'Only for English' not in studio.locator('.as-subtitle-quote').inner_text()
        tab.unroute(url)

    assert actual == {'save': True, 'reset': True, 'subtitle': True}, actual
    checks.append('Audio Save, Reset and subtitle writes keep their asset and project while a later selection retains its own editor state')


def _check_project_context(tab, studio, english_row, checks):
    _audio_tool(studio, 'browse')
    english_row.click()
    studio.get_by_role('heading', name='English voices clip').wait_for()
    project = tab.evaluate('window.atelierProject()')
    other = 'Smoke A' if project == 'Smoke B' else 'Smoke B'
    try:
        tab.evaluate("""async project => {
            AtelierAudioStudio.close();
            await _selectProject(project);
            await AtelierAudioStudio.open();
        }""", other)
        assert tab.evaluate('window.atelierProject()') == other
        assert studio.get_by_role('heading', name='Choose a sound to preview').count() == 1
    finally:
        tab.evaluate("""async project => {
            AtelierAudioStudio.close();
            await _selectProject(project);
        }""", project)
    checks.append('Reopening Audio Studio in another project clears the prior project’s clip and staged editor state')
