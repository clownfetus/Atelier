// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Bundled release notes for the first launch after upgrading and for Menu.
(() => {
  'use strict';
  const overlay = document.getElementById('changelog-overlay');
  const panel = overlay.querySelector('.changelog-modal');
  const body = document.getElementById('changelog-body');
  const done = document.getElementById('changelog-done');
  let request, info, ready = false, opened = false, opener, shimmerTimer = 0;

  function inline(parent, value) {
    // Keep the small subset used by CHANGELOG.md. Markdown links become their labels;
    // all source text is inserted as text nodes, never as HTML.
    const text = String(value || '').replace(/\[([^\]]+)\]\([^)]+\)/g, '$1');
    for (const part of text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g)) {
      if (part.startsWith('**') || part.startsWith('`')) {
        const strong = part.startsWith('**');
        const node = document.createElement(strong ? 'strong' : 'code');
        node.textContent = part.slice(strong ? 2 : 1, strong ? -2 : -1);
        parent.append(node);
      } else parent.append(document.createTextNode(part));
    }
  }

  // The installed release supplies the wording. Prefer one change from each
  // workflow over three changes from the first; older versions stay in details.
  function excerpt(markdown, limit) {
    const source = document.createElement('span');
    inline(source, markdown);
    const text = source.textContent.trim();
    const first = text.match(/^.+?[.!?](?=\s|$)/)?.[0] || text;
    if (first.length <= limit) return first;
    return first.slice(0, limit - 1).replace(/\s+\S*$/, '') + '…';
  }

  function highlights(release) {
    const groups = [], loose = [];
    let group;
    for (const block of release.blocks || []) {
      if (block.type === 'heading') {
        group = {title: block.text};
        groups.push(group);
      } else {
        const items = block.type === 'list' ? block.items : [block.text];
        if (group) group.change ||= items[0];
        else for (const change of items) loose.push({change});
      }
    }
    const rows = groups.length ? groups : loose;
    if (groups.length && groups.length < 3 && loose.length) rows.unshift(loose[0]);
    const list = document.getElementById('changelog-highlights');
    list.replaceChildren();
    for (const {title, change} of rows.slice(0, 3)) {
      const row = document.createElement('li');
      if (title) {
        const heading = document.createElement('h3');
        heading.textContent = excerpt(title, 60);
        row.append(heading);
      }
      if (change) {
        const text = document.createElement('p');
        text.textContent = excerpt(change, 128);
        row.append(text);
      }
      list.append(row);
    }
    if (!list.children.length) {
      const row = document.createElement('li');
      row.textContent = 'See the full changelog for this version.';
      list.append(row);
    }
    return list;
  }

  function render(data) {
    document.getElementById('changelog-version').textContent = 'Atelier ' + data.version;
    const list = highlights(data.releases[0]);
    const details = document.getElementById('changelog-details');
    details.open = false;
    const blocks = data.releases[0].blocks || [];
    // The offline fallback may contain only a pointer to the full changelog.
    details.hidden = data.releases.length === 1 && (!blocks.length ||
      (blocks.length === 1 && blocks[0].type === 'paragraph' && blocks[0].text === list.textContent));
    const releases = document.getElementById('changelog-releases');
    releases.replaceChildren();
    for (const release of data.releases) {
      const section = document.createElement('section');
      section.className = 'changelog-release';
      const heading = document.createElement('h3');
      heading.textContent = release.version;
      section.append(heading);
      if (release.date) {
        const date = document.createElement('p');
        date.className = 'changelog-date'; date.textContent = release.date; section.append(date);
      }
      for (const block of release.blocks || []) {
        const node = document.createElement(block.type === 'heading' ? 'h4' : block.type === 'list' ? 'ul' : 'p');
        if (block.type === 'list') {
          for (const item of block.items) {
            const li = document.createElement('li'); inline(li, item); node.append(li);
          }
        } else inline(node, block.text);
        section.append(node);
      }
      releases.append(section);
    }
    body.scrollTop = 0;
  }

  function show(data) {
    if (opened || !data?.releases?.length) return;
    opened = true; info = data;
    opener = document.activeElement;
    render(data);
    overlay.classList.add('active');
    body.scrollTop = 0;
    if (window.AtelierMotion?.isExpressive?.() && window.AtelierMotion?.springs?.frames) {
      const badge = document.getElementById('changelog-version');
      if (badge) {
        clearTimeout(shimmerTimer);
        badge.classList.remove('is-shimmering');
        void badge.offsetWidth;
        badge.classList.add('is-shimmering');
        shimmerTimer = setTimeout(() => { badge.classList.remove('is-shimmering'); shimmerTimer = 0; }, 560);
        const badgeFrames = window.AtelierMotion.springs.frames(v => ({
          scale: (0.84 + 0.16 * v).toFixed(4),
          translate: `0 ${((1 - v) * 8).toFixed(2)}px`,
        }), {preset: 'bouncy', steps: 20});
        window.AtelierMotion.animate(badge, badgeFrames, {duration: 360, easing: 'linear'}, 'version-pop');
      }
      const bullets = [...document.querySelectorAll('#changelog-highlights > li')];
      if (bullets.length) {
        const bulletFrames = window.AtelierMotion.springs.frames(v => ({
          translate: `${((1 - v) * 12).toFixed(2)}px 0`,
          scale: (0.96 + 0.04 * v).toFixed(4),
        }), {preset: 'snappy', steps: 14});
        bullets.forEach((li, idx) => {
          window.AtelierMotion.animate(li, bulletFrames, {
            duration: 180,
            delay: Math.min(idx * 40, 80),
            easing: 'linear',
            fill: 'backwards',
          }, 'bullet-cascade');
        });
      }
      window.AtelierFoley?.pop?.();
    }
    document.addEventListener('keydown', keys, true);
    document.addEventListener('focusin', focus, true);
    done.focus();
  }

  function dismiss() {
    if (!opened) return;
    opened = false;
    clearTimeout(shimmerTimer); shimmerTimer = 0;
    document.getElementById('changelog-version')?.classList.remove('is-shimmering');
    overlay.classList.remove('active');
    document.removeEventListener('keydown', keys, true);
    document.removeEventListener('focusin', focus, true);
    (opener?.isConnected ? opener : document.getElementById('menu-btn'))?.focus();
    info.available = false;
    updateMenuNotice();
    fetch('/api/changelog/acknowledge', {method: 'POST', keepalive: true,
      headers: {'Content-Type': 'application/json'}, body: JSON.stringify({version: info.version})})
      .catch(() => {});
  }

  function focus(event) {
    if (opened && !panel.contains(event.target)) done.focus();
  }

  function keys(event) {
    event.stopImmediatePropagation();
    if (event.key === 'Escape') { event.preventDefault(); dismiss(); }
    else if (event.key === 'Tab') {
      const targets = [...panel.querySelectorAll('button, a[href], summary, [tabindex="0"]')]
        .filter(node => !node.closest('[hidden]'));
      const index = targets.indexOf(document.activeElement);
      event.preventDefault();
      targets[(index + (event.shiftKey ? -1 : 1) + targets.length) % targets.length].focus();
    }
  }

  function start() {
    if (!request) request = fetch('/api/changelog').then(response => response.ok ? response.json() : null)
      .then(data => {
        info = data;
        if (!data) request = null;
        if (ready) updateMenuNotice();
        return data;
      })
      .catch(() => { request = null; return null; });
    return request;
  }

  done.addEventListener('click', dismiss);
  document.getElementById('changelog-close').addEventListener('click', dismiss);
  overlay.addEventListener('click', event => { if (event.target === overlay) dismiss(); });
  window.AtelierChangelog = Object.freeze({
    start,
    ready() { ready = true; updateMenuNotice(); },
    unread() { return ready && info?.available && info.releases?.length ? info.version : ''; },
    async show() {
      const trigger = document.activeElement;
      const data = await start();
      if (document.activeElement !== trigger || document.hidden ||
          document.querySelector('.overlay.active:not(.mounted), dialog[open]')) return;
      if (!data?.releases?.length) {
        toast('Release notes are unavailable. Try again from Menu.', 'warning');
        return;
      }
      show(data);
    },
  });
})();
