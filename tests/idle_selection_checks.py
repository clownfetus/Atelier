# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Exercise automatic idle fallback, manual choices and cancelled model loads."""


def run_idle_selection_checks(context, url, report, checks):
    tab = context.new_page()
    errors, requests, held = [], [], []
    title_requests, held_titles = [], []
    tab.on('pageerror', lambda error: errors.append(str(error)))
    lobby, gameplay = 'Characters/1031/Lobby_Stand_Idle', 'Characters/1031/Idle_N'
    emote, other = 'Characters/1031/Emote_Fixture', 'Characters/1031/Other_Fixture'
    mode = {'value': 'fallback'}
    tab.route('**/idle-selection-fixture', lambda route: route.fulfill(content_type='text/html', body='''
        <script type="importmap">{"imports":{"three":"/static/vendor/three/three.module.min.js"}}</script>
        <button id="viewport-play"></button><select id="viewport-animation"></select>'''))
    def discover(route):
        entries = [{'label': 'Lobby idle', 'game_rel': lobby, 'is_idle': True, 'is_lobby_idle': True},
                   {'label': 'Normal idle', 'game_rel': gameplay, 'is_idle': True, 'is_lobby_idle': False}]
        pending = mode['value'] in ('titles', 'hold-titles')
        if pending:
            title_requests.append(route.request.url)
            if mode['value'] == 'hold-titles' and len(title_requests) > 1:
                held_titles.append(route)
                return
            pending = len(title_requests) < 3
            entries.append({'label': 'Emote_Fixture' if pending else 'Authored emote', 'game_rel': emote,
                            'category': 'emote', 'is_idle': False})
            if pending:
                entries.append({'label': 'Other pose', 'game_rel': other, 'category': 'other', 'is_idle': False})
        route.fulfill(json={'ok': True, 'animations': entries, 'labels_pending': pending})

    tab.route('**/api/idle_animations?*', discover)

    def decode(route):
        selected = route.request.post_data_json['animation_rel']
        requests.append(selected)
        if mode['value'] == 'hold':
            held.append(route)
        elif (selected == lobby and mode['value'] != 'both') or mode['value'] == 'fail':
            route.fulfill(json={'ok': False, 'error': 'Animation skeleton is incompatible: fixture'})
        else:
            route.fulfill(json={'ok': True, 'version': 2, 'space': 'atelier-gltf-local', 'name': 'Compatible idle',
                'duration': 1, 'tracks': [{'bone': 'spine', 'times': [0, 1],
                    'positions': [0, 0, 0, 0, 1, 0], 'rotations': [0, 0, 0, 1, 0, 0, 0, 1],
                    'scales': [1, 1, 1, 1, 1, 1]}]})
    tab.route('**/api/idle_animation', decode)
    try:
        tab.goto(url + '/idle-selection-fixture')
        tab.evaluate('''async () => {
            const THREE = await import('three');
            const {createViewportAnimation} = await import('/static/viewport-animation.js');
            const root = new THREE.Group(), bone = new THREE.Bone(); bone.name = 'spine'; root.add(bone);
            window.registerEmbedded = () => idleController.register({scene:root,
                animations:[new THREE.AnimationClip('Embedded idle', 1, [])]});
            window.idleNotices = []; window.idleBone = bone; window.titleSignals = [];
            window.idleController = createViewportAnimation({objects:()=>[{root}], frame:()=>{},
                fetch:(path, options) => {
                    if (path.startsWith('/api/idle_animations?') && options?.signal) titleSignals.push(options.signal);
                    return window.fetch(path, options);
                }, notify:message=>idleNotices.push(message)});
        }''')
        tab.evaluate('void idleController.discover("Characters/1031/Mesh")')
        tab.wait_for_function('document.getElementById("viewport-play").getAttribute("aria-pressed") === "true"')
        assert requests == [lobby, gameplay]
        assert tab.locator('#viewport-animation').input_value() == gameplay
        assert tab.evaluate('idleNotices') == []
        tab.evaluate('idleController.update(.5)')
        assert tab.evaluate('idleBone.position.y') > .1
        tab.locator('#viewport-animation').select_option('')
        assert tab.evaluate('idleBone.position.y') == 0
        checks.append('An incompatible preferred idle falls back to a verified full-body clip, animates real Three.js bones and restores the rest pose')

        requests.clear()
        tab.evaluate('idleController.reset(); void idleController.discover("Characters/1031/Mesh")')
        tab.wait_for_function('document.getElementById("viewport-play").getAttribute("aria-pressed") === "true"')
        assert requests == [gameplay]
        checks.append('Reopening a model tries its previously verified idle first, avoiding repeated incompatible decodes')

        requests.clear()
        tab.locator('#viewport-animation').select_option(lobby)
        tab.wait_for_function('idleNotices.length === 1')
        assert requests == [lobby]
        assert tab.locator('#viewport-animation').input_value() == lobby
        checks.append('An explicitly chosen incompatible idle reports its failure without silently changing the selected animation')

        requests.clear()
        tab.evaluate('idleController.reset(); idleNotices.length = 0')
        mode['value'] = 'hold'
        tab.evaluate('void idleController.discover("Characters/1031/OldMesh")')
        tab.wait_for_timeout(100)
        assert len(held) == 1
        tab.evaluate('idleController.reset()')
        held[0].fulfill(json={'ok': False, 'error': 'Animation skeleton is incompatible: old model'})
        tab.wait_for_timeout(100)
        assert requests == [lobby]
        assert tab.evaluate('idleNotices') == []
        assert tab.locator('#viewport-animation option').count() == 1
        checks.append('Changing models cancels automatic idle fallback and suppresses stale errors')

        mode['value'] = 'fail'
        requests.clear()
        tab.evaluate('void idleController.discover("Characters/1031/UnsupportedMesh")')
        tab.wait_for_function('idleNotices.length === 1 && !idleController.loading()')
        assert requests == [lobby, gameplay]
        assert not errors, errors
        checks.append('If all listed idles are incompatible, playback stops and one clear warning is shown')

        mode['value'] = 'both'
        requests.clear()
        tab.evaluate('idleController.reset(); registerEmbedded(); idleController.discover("Characters/1031/Both")')
        tab.wait_for_function('!idleController.loading()')
        assert requests == [lobby] and tab.locator('#viewport-animation').input_value() == lobby
        tab.locator('#viewport-animation').select_option(gameplay)
        tab.wait_for_function('!idleController.loading()')
        assert tab.locator('#viewport-animation').input_value() == gameplay
        tab.evaluate('idleController.reset(); idleController.discover("Characters/1031/Both")')
        tab.wait_for_function('!idleController.loading()')
        assert requests == [lobby, gameplay, lobby], requests
        checks.append('Lobby takes priority over an embedded idle. Manual playback works without changing the next opening pose')

        mode['value'] = 'titles'
        tab.evaluate('idleController.reset(); void idleController.discover("Characters/1031/TitledMesh")')
        tab.wait_for_function('document.getElementById("viewport-play").getAttribute("aria-pressed") === "true"')
        tab.locator('#viewport-animation').select_option(emote)
        tab.wait_for_function('document.getElementById("viewport-play").getAttribute("aria-pressed") === "true"')
        tab.wait_for_function('''Array.from(document.getElementById('viewport-animation').options)
            .some(option => option.textContent === 'Authored emote')''')
        assert tab.locator('#viewport-animation').input_value() == emote
        assert tab.locator('#viewport-play').get_attribute('aria-pressed') == 'true'
        assert tab.locator(f'#viewport-animation option[value="{other}"]').count() == 1
        assert len(title_requests) == 3 and all('wait_for_labels' not in path for path in title_requests)
        tab.wait_for_timeout(1150)
        assert len(title_requests) == 3
        checks.append('Pose names use short polls until ready and preserve even the manually selected playing pose')

        mode['value'] = 'hold-titles'
        title_requests.clear()
        tab.evaluate('idleController.reset(); titleSignals.length = 0; void idleController.discover("Characters/1031/StaleTitles")')
        tab.wait_for_function('titleSignals.length === 1')
        tab.wait_for_timeout(100)
        assert len(held_titles) == 1
        tab.evaluate('idleController.reset()')
        assert tab.evaluate('titleSignals[0].aborted')
        held_titles[0].fulfill(json={'ok': True, 'animations': [{'label': 'Stale', 'game_rel': emote}],
                                      'labels_pending': True})
        tab.wait_for_timeout(1150)
        assert len(title_requests) == 2 and tab.locator('#viewport-animation option').count() == 1
        assert not errors, errors
        checks.append('Changing models aborts an in-flight pose-title poll and discards its late response')
    finally:
        tab.close()
