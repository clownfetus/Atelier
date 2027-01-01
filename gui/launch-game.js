// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
(() => {
  const button = document.getElementById('launch-game');
  const label = document.getElementById('launch-game-label');
  const labels = {
    checking: ['Launch game', 'Checking whether Marvel Rivals is running'],
    failed: ['Retry launch', 'The game did not start.'],
    unknown: ['Checking…', 'Could not check whether Marvel Rivals is running'],
    ready: ['Launch game', 'Launch Marvel Rivals through Steam'],
    starting: ['Starting…', 'Waiting for Marvel Rivals to start'],
    running: ['Game running', 'Marvel Rivals is running'],
  };
  let api;
  let poll;
  let request = 0;
  let waiting = false;
  let failure = '';

  function show(state) {
    const [text, description] = labels[state];
    const title = state === 'failed' ? failure : description;
    if (button.dataset.state === state && button.title === title) return;
    if (label.textContent !== text) label.textContent = text;
    button.title = title;
    button.setAttribute('aria-description', title);
    button.setAttribute('aria-disabled', String(state !== 'ready' && state !== 'failed'));
    button.dataset.state = state;
  }

  async function refresh(launch = false) {
    clearTimeout(poll);
    const current = ++request;
    if (launch) { waiting = true; failure = ''; show('starting'); }
    let result;
    try {
      result = await (launch ? api.launch_game() : api.game_status());
    } catch {
      result = {state: 'unknown', error: 'Could not launch Marvel Rivals.'};
    }
    // A launch click can overtake a pending status poll.
    if (current !== request) return;
    // Steam accepting the request is not evidence that the game started.
    // Preserve a launch failure across polls until the user retries or the
    // native process check reports the game running (even if started by hand).
    const state = ['ready', 'starting', 'running'].includes(result?.state) ? result.state : 'unknown';
    if (state === 'running') { waiting = false; failure = ''; }
    if (state === 'starting') waiting = true;
    if ((launch && result?.error) || (waiting && state === 'ready')) {
      waiting = false;
      failure = result?.error || 'Could not confirm the game started. Check Steam, then try again.';
      toast(failure, 'error');
    }
    show(state === 'ready' && failure ? 'failed' : state);
    poll = setTimeout(refresh, 2500);
  }

  function connect() {
    const bridge = window.pywebview?.api;
    if (api || !bridge?.game_status || !bridge.launch_game) return;
    api = bridge;
    button.hidden = false;
    show('checking');
    refresh();
  }

  button.addEventListener('click', () => {
    if (['ready', 'failed'].includes(button.dataset.state)) refresh(true);
  });
  window.addEventListener('pywebviewready', connect);
  connect();
})();
