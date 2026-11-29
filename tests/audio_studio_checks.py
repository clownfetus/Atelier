"""Check the Audio & Voice Studio bank browser with a fixture catalogue."""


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
    stream = {'game_rel': 'Audio/Streams/moon-knight', 'media_id': '1030001',
              'group_label': 'Moon Knight', 'hero_id': '1030', 'category': 'hero'}
    tab.route('**/api/audio/catalog', lambda route: route.fulfill(
        json={'ok': True, 'banks': banks, 'streams': [stream], 'tools': {}}))
    tab.route('**/api/audio/bank?*', lambda route: route.fulfill(json={'ok': True, 'clips': []}))
    try:
        tab.goto(url)
        tab.wait_for_function('window.AtelierAudioStudio && window.atelierProject?.()')
        tab.locator('#settings-theme').select_option('dark', force=True)
        tab.wait_for_function("document.documentElement.dataset.theme === 'dark'")
        tab.evaluate('() => window.AtelierAudioStudio.open()')
        studio = tab.get_by_role('dialog', name='Audio & Voice Studio')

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
        hero_streams = studio.locator('[data-audio-clip]').count()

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
    finally:
        tab.close()
