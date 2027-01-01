# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Library suites use production startup with an optional Heroes preference."""


def enter_library_on_startup(context, *, heroes_open=True):
    # Existing roster/artwork suites exercise an explicitly enabled Heroes view.
    # Preference coverage passes False to exercise the real, folders-first default.
    if heroes_open:
        # Playwright also injects this into the initial about:blank document.
        # Only the local app has an origin with a persistent preference.
        context.add_init_script("""if (location.protocol === 'http:' && window === top &&
            localStorage.getItem('atelier.homeHeroesOpen') === null) {
          localStorage.setItem('atelier.homeHeroesOpen', '1');
        }""")
