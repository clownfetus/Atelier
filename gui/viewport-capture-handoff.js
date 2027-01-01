// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Only the rendered blob is confirmed. A browser download request does not
// establish where (or whether) the desktop saved a file.
const $ = id => document.getElementById(id);

function download(blob, name) {
  const url = URL.createObjectURL(blob), anchor = document.createElement('a');
  anchor.download = name;
  anchor.href = url;
  try { anchor.click(); }
  finally { setTimeout(() => URL.revokeObjectURL(url), 30000); }
}

export function createCaptureHandoff(api) {
  const menu = $('viewport-capture-menu');
  const previous = $('capture-last-output');
  let epoch = 0, output = null, preview = null;

  function view() {
    if (!output || preview) return;
    const {blob, label, name} = output;
    const dialog = document.createElement('dialog');
    dialog.id = 'capture-output';
    dialog.setAttribute('aria-labelledby', 'capture-output-title');
    const title = document.createElement('h2');
    title.id = 'capture-output-title';
    title.textContent = label;
    const video = name.endsWith('.webm');
    const media = document.createElement(video ? 'video' : 'img');
    const url = URL.createObjectURL(blob);
    media.src = url;
    if (video) media.controls = true;
    else media.alt = label;
    const foot = document.createElement('footer');
    const filename = document.createElement('span');
    filename.textContent = name;
    const save = document.createElement('a');
    save.href = url; save.download = name; save.textContent = 'Download again';
    const close = document.createElement('button');
    close.type = 'button'; close.textContent = 'Close'; close.autofocus = true;
    close.className = 'btn'; close.dataset.purpose = 'close';
    close.addEventListener('click', () => dialog.close());
    dialog.addEventListener('keydown', event => event.stopPropagation());
    dialog.addEventListener('close', () => {
      URL.revokeObjectURL(url);
      dialog.remove();
      if (preview === dialog) preview = null;
    }, {once:true});
    foot.append(filename, save, close);
    dialog.append(title, media, foot);
    document.body.append(dialog);
    preview = dialog;
    dialog.showModal();
  }
  previous.addEventListener('click', view);

  function begin(type, controller) {
    const currentEpoch = epoch;
    const context = api.context();
    const identity = $('viewport-title').textContent;
    const label = type + ' · ' + identity;
    const stem = ($('viewport-capture-name').value.trim() || identity)
      .replace(/[<>:"/\\|?*\x00-\x1f]/g,'_').slice(0,100);
    const job = window.AtelierJobs?.beginLocal?.('capture', label, context.project);
    const fromMenu = menu.contains(document.activeElement);
    const current = () => currentEpoch === epoch && context.project === api.context().project &&
      context.skin === api.context().skin;
    let file, failure;
    job?.update('Preparing ' + type.toLowerCase());
    return {
      progress(stage) {
        if (!current() || controller.signal.aborted) return;
        job?.update(stage);
        api.notify(stage);
      },
      deliver(blob, extension) {
        if (!current() || controller.signal.aborted) return;
        const name = stem + extension;
        download(blob, name);
        file = {blob, name, label};
      },
      fail(error) {
        if (error.name === 'AbortError') controller.abort();
        else failure = type + ' could not be created. ' + error.message;
      },
      finish() {
        const cancelled = controller.signal.aborted || !current();
        const state = cancelled ? 'cancelled' : file ? 'succeeded' : 'failed';
        const stage = cancelled ? 'Capture cancelled' : file ? type + ' ready · Download requested' :
          failure || type + ' could not be created.';
        job?.finish(state, stage, {ok:state === 'succeeded', name:file?.name,
          error:state === 'failed' ? stage : undefined});
        if (!current()) return;
        if (state === 'succeeded') {
          output = file;
          previous.hidden = false;
          previous.title = label + ' · ' + file.name;
          api.notify(identity + ' · ' + stage, 'success');
          const button = document.createElement('button');
          button.type = 'button';
          button.textContent = 'View output';
          button.addEventListener('click', view);
          // In short windows the pinned Studio header already identifies
          // the costume. Keep the outcome and its action in one footer row.
          const receipt = document.createElement('span');
          receipt.className = 'vp-capture-receipt';
          const source = document.createElement('span');
          source.textContent = identity + ' · ';
          receipt.append(source, stage);
          $('viewport-status').replaceChildren(receipt, button);
        } else {
          api.notify(stage, cancelled ? 'info' : 'error');
        }
        const focus = document.activeElement;
        if (focus === $('viewport-capture-cancel') ||
            (fromMenu && (focus === document.body || menu.contains(focus)) && !menu.open)) {
          menu.querySelector('summary').focus({preventScroll:true});
        }
      },
    };
  }
  function reset() {
    epoch++;
    if (preview?.open) preview.close();
    output = null;
    previous.hidden = true;
    previous.removeAttribute('title');
  }
  return {begin, reset};
}
