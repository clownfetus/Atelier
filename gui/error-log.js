// Interface errors go into this session's log, so a problem report can include them.
// Loaded first, before any other script, so errors while the page starts are caught too.
(() => {
  'use strict';
  const origin = location.origin;
  const local = text => String(text || '').split(origin).join('');
  const MAX_SENT = 100;
  const repeats = new Map();
  let sent = 0;

  function post(entry) {
    if (sent >= MAX_SENT) return;
    sent += 1;
    try {
      fetch('/api/client_error', {
        method: 'POST', keepalive: true, credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(entry),
      }).catch(() => {});
    } catch (_) { /* Logging must never raise an error of its own. */ }
  }

  function flush(key) {
    const pending = repeats.get(key);
    if (!pending) return;
    repeats.delete(key);
    if (pending.count > 0) post({ ...pending.entry, count: pending.count });
  }

  // The first occurrence goes at once. Repeats within 10 seconds are counted and sent as one line.
  function report(entry) {
    const key = [entry.kind, entry.message, entry.source].join('\u0000');
    const pending = repeats.get(key);
    if (pending) {
      pending.count += 1;
      return;
    }
    post(entry);
    repeats.set(key, { entry, count: 0 });
    setTimeout(() => flush(key), 10000);
  }

  function describe(kind, error, fallback, source) {
    const message = error instanceof Error ? `${error.name}: ${error.message}`
      : typeof error === 'string' ? error : fallback || String(error);
    return {
      kind, message: local(message).slice(0, 1000), source: local(source).slice(0, 300),
      screen: String(document.body?.dataset.page || ''),
      stack: local(error instanceof Error ? error.stack : '').slice(0, 4000),
    };
  }

  window.addEventListener('error', event => {
    // Failed images and scripts reach window only in the capture phase, which this doesn't use.
    const source = event.filename ? `${event.filename}:${event.lineno}:${event.colno}` : '';
    report(describe('error', event.error, event.message, source));
  });
  window.addEventListener('unhandledrejection', event => {
    report(describe('unhandled rejection', event.reason, 'A promise was rejected without a reason.', ''));
  });
  // For errors the interface catches and shows: `atelierLogError(error, 'Export')`.
  window.atelierLogError = (error, where = '') => report(describe('shown', error, '', where));
})();
