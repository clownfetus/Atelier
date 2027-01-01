// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// A shared state vocabulary, not a generic importer. Each editor still owns its
// own checks and the only operation allowed to publish an edit.
(() => {
  'use strict';
  const labels = {select: 'Select', checking: 'Checking', ready: 'Ready',
    unsupported: 'Unsupported', inspection: 'Inspection only', working: 'Applying',
    failed: 'Needs attention', done: 'Applied to project'};
  const packagePart = /\.(uasset|uexp|ubulk|uptnl)$/i;
  const imageFile = /\.(png|tga|jpe?g|webp|bmp|dds|hdr|exr)$/i;
  const modelFile = /\.(zip|blend|fbx|glb|pskx?|uasset)$/i;

  function mark(host, phase) {
    if (!host || host.dataset.phase === phase) return;
    host.classList.add('intake-state');
    host.dataset.phase = phase;
    host.textContent = labels[phase];
  }

  function cookedIssue(files, mesh) {
    const main = files.filter(file => /\.uasset$/i.test(file.name));
    if (main.length !== 1) return 'Choose one .uasset with its matching companion files.';
    const base = main[0].name.replace(packagePart, '');
    if (files.some(file => !packagePart.test(file.name) || file.name.replace(packagePart, '') !== base))
      return 'Choose companion files with the same name as ' + main[0].name + '.';
    if (mesh && files.some(file => /\.uptnl$/i.test(file.name)))
      return 'Choose the model with .uexp and any .ubulk file. Leave out texture .uptnl files.';
    if (mesh && !files.some(file => /\.uexp$/i.test(file.name)))
      return 'Select ' + base + '.uexp together with ' + main[0].name + '.';
    return '';
  }

  // Local file-set checks only. Never promise the native decoder will accept it.
  function assetIssue(files, kind) {
    if (!files.length) return '';
    if (kind === 'texture' && files.length === 1 && imageFile.test(files[0].name))
      return files[0].size ? '' : 'The image is empty. Choose another file.';
    if (files.some(file => packagePart.test(file.name))) return cookedIssue(files, false);
    if (kind === 'mesh' && files.some(file => modelFile.test(file.name)))
      return 'Copy a game mesh first, then choose Replace model to fit this file.';
    return kind === 'texture' ? 'Choose one image or a cooked .uasset and its companions.' :
      'Choose one cooked .uasset and its matching companion files.';
  }

  function modelIssue(files) {
    const models = files.filter(file => modelFile.test(file.name));
    if (models.length !== 1) return 'Choose one model or model ZIP with any linked JSON and PNG files.';
    if (files.some(file => packagePart.test(file.name)))
      return cookedIssue(files.filter(file => !/\.(json|png)$/i.test(file.name)), true);
    if (files.some(file => file !== models[0] && !/\.(json|png)$/i.test(file.name)))
      return 'Choose only the model and its linked JSON and PNG files.';
    return '';
  }

  async function confirmTexture(file, target, project, {adding = false, nameplateRole, makePrivate} = {}) {
    if (project !== window.atelierProject()) return false;
    const details = document.createElement('div');
    details.className = 'intake-image-review';
    const state = document.createElement('strong');
    state.id = 'texture-intake';
    const message = document.createElement('span');
    const preview = new Image();
    preview.alt = ''; preview.hidden = true;
    preview.dataset.intakePreview = '';
    details.setAttribute('role', 'status');
    details.append(preview, state, message);
    const impact = window.AtelierCostumeTextures.impactReview(target, project, true);
    let url, disposed = false;
    const review = {
      element: details,
      async prepare() {
        mark(state, 'checking');
        message.textContent = 'Reading ' + file.name + '…';
        if (!file.size || !/\.(png|jpe?g|tga|bmp|dds|hdr|exr|webp|tiff?)$/i.test(file.name)) {
          mark(state, 'unsupported');
          message.textContent = 'Choose a supported, non-empty image file.';
          return false;
        }
        if (/\.(png|jpe?g|webp|bmp)$/i.test(file.name)) {
          try {
            url = URL.createObjectURL(file);
            preview.src = url;
            await preview.decode();
          } catch {
            if (disposed) return false;
            mark(state, 'unsupported');
            message.textContent = 'Could not decode this image. Choose a different file.';
            return false;
          }
          if (disposed) return false;
          preview.hidden = false;
          message.textContent = preview.naturalWidth + ' × ' + preview.naturalHeight + ' px';
        } else {
          message.textContent = 'No browser preview. Atelier will check the original file when you replace it.';
        }
        if (disposed) return false;
        details.append(impact.element);
        const current = await impact.prepare();
        if (disposed) return false;
        if (!current || project !== window.atelierProject()) {
          mark(state, 'failed');
          message.textContent = 'Project changed. Choose the texture in the current project.';
          return false;
        }
        if (impact.shared) review.alternateLabel = 'Make private';
        mark(state, 'ready');
        return true;
      },
      dispose() {
        disposed = true;
        impact.dispose();
        preview.removeAttribute('src');
        if (url) URL.revokeObjectURL(url);
      },
    };
    const accepted = await window.AtelierDialog.confirm({
      title: adding ? 'Add and replace texture?' : 'Replace texture?',
      body: project + ' · ' + target + '\n' + file.name + '\n' +
        (nameplateRole === 'static_fallback' ? 'Only the static fallback changes. The animated nameplate uses a separate atlas.\n' : '') +
        (adding ? 'Adds this texture to your project and replaces it with the selected image.' :
          'This overwrites your current edit and cannot be undone.') +
        '\nEvery surface that uses the texture will change.',
      confirmLabel: adding ? 'Add and replace' : 'Replace', tone: 'danger', review,
    });
    const current = () => project === window.atelierProject();
    if (accepted === 'alternate' && current()) {
      // The original upload must never run, including after a cancelled or failed private review.
      if (makePrivate) await makePrivate(file);
      else {
        const result = await window.AtelierAssetRefs.privateCopy({gameRel:target}, project, current, file);
        if (result?.ok && current()) {
          await window.loadSidebar?.();
          if (current()) window.toast?.('Private texture and material links added to the Mod tray. Check that the shared original is unticked.', 'success', 7000);
        }
      }
    }
    return accepted === true && current();
  }
  window.AtelierIntake = Object.freeze({mark, assetIssue, modelIssue, confirmTexture});
})();
