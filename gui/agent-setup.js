// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// A setup checklist and copyable commands; the desktop never starts MCP.
(() => {
  'use strict';

  const $ = id => document.getElementById(id);
  const details = $('agent-setup');
  if (!details) return;

  const form = $('agent-setup-fields');
  const status = $('agent-setup-status');
  const output = $('agent-setup-output');
  const commands = $('agent-setup-command');
  const settings = $('agent-setup-config');
  const copyInit = $('agent-setup-copy-init');
  const copyConfig = $('agent-setup-copy-config');
  const recheck = $('agent-setup-recheck');
  let runtime;

  function localPath(value) {
    const windows = runtime.platform === 'windows';
    if (!value || /[\x00-\x1f\x7f]/.test(value)) return null;
    const normal = windows ? value.replace(/\\/g, '/') : value;
    const absolute = windows ? /^[A-Za-z]:\/[^/]/.test(normal) : /^\/[^/]/.test(normal);
    const parts = normal.replace(windows ? /^[A-Za-z]:\// : /^\//, '').replace(/\/$/, '').split('/');
    if (!absolute || parts.some(part => !part || part === '.' || part === '..')) return null;
    if (windows && parts.some(part => /[<>:"|?*]|[ .]$/.test(part))) return null;
    return normal.replace(/\/$/, '');
  }

  function assets(text) {
    return text.split(/\r?\n/).map(line => line.trim()).filter(Boolean);
  }

  function exactName(value) {
    return value.length <= 512
      && !/^game\/marvel\//i.test(value)
      && !/\.(uasset|uexp|ubulk|umap)$/i.test(value)
      && /^[A-Za-z0-9_.-]+(?:\/[A-Za-z0-9_.-]+)+$/.test(value)
      && value.split('/').every(part => part !== '.' && part !== '..');
  }

  const ps = value => "'" + value.replace(/'/g, "''") + "'";
  const bash = value => "'" + value.replace(/'/g, "'\\''") + "'";
  const toml = value => JSON.stringify(value);

  function setupCommand(scratch, paks, project, textures, materials) {
    const args = ['-m', 'atelier.mcp_stdio', 'init', '--project', project, '--paks', paks];
    for (const texture of textures) args.push('--asset', texture);
    for (const material of materials) args.push('--material', material);

    if (runtime.platform === 'windows') {
      return [
        '& {',
        '  Push-Location -LiteralPath ' + ps(runtime.checkout) + ' -ErrorAction Stop',
        '  $previous = $env:ATELIER_DATA_DIR',
        '  try {',
        '    $env:ATELIER_DATA_DIR = ' + ps(scratch),
        '    & ' + [runtime.python, ...args].map(ps).join(' '),
        '  } finally {',
        '    $env:ATELIER_DATA_DIR = $previous',
        '    Pop-Location',
        '  }',
        '}',
      ].join('\n');
    }
    return '(cd -- ' + bash(runtime.checkout) + ' && ATELIER_DATA_DIR=' + bash(scratch)
      + ' ' + [runtime.python, ...args].map(bash).join(' ') + ')';
  }

  function clientConfig(scratch) {
    return [
      '[mcp_servers.atelier_textures]',
      'command = ' + toml(runtime.python),
      'args = ["-m", "atelier.mcp_stdio", "serve"]',
      'cwd = ' + toml(runtime.checkout),
      'tool_timeout_sec = 300',
      '',
      '[mcp_servers.atelier_textures.env]',
      'ATELIER_DATA_DIR = ' + toml(scratch),
    ].join('\n');
  }

  function render() {
    output.hidden = true;
    commands.value = settings.value = '';
    if (!runtime?.source) return;
    const scratch = localPath($('agent-setup-scratch').value.trim());
    const paks = localPath($('agent-setup-paks').value.trim());
    const project = $('agent-setup-project').value.trim();
    const textures = assets($('agent-setup-textures').value);
    const materials = assets($('agent-setup-materials').value);
    const selected = [...textures, ...materials];
    const compare = path => runtime.platform === 'windows' ? path.toLowerCase() : path;
    const within = (child, parent) => compare(child) === compare(parent) || compare(child).startsWith(compare(parent) + '/');
    const separate = (a, b) => !within(a, b) && !within(b, a);
    let message;
    if (!scratch || !paks) message = 'Enter absolute paths for a new working folder and the game’s Paks folder.';
    else if (!separate(scratch, paks) || !separate(scratch, runtime.checkout)) {
      message = 'Use a new working folder outside the source checkout and game Paks.';
    } else if (!/^[A-Za-z0-9][A-Za-z0-9 _-]{0,63}$/.test(project)
        || /^(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])$/i.test(project)) {
      message = 'Enter a project name using up to 64 letters, numbers, spaces, underscores or hyphens.';
    } else if (!selected.length) message = 'Choose at least one exact texture or material path.';
    else if (selected.length > 32 || new Set(selected).size !== selected.length
        || selected.some(path => !exactName(path)) || materials.some(path => !/(^|\/)MI_[^/]+$/.test(path))) {
      message = 'Use up to 32 different indexed paths, one per line. Material names start with MI_.';
    } else {
      message = 'Ready to copy. The setup command checks your folders when you run it.';
      commands.value = setupCommand(scratch, paks, project, textures, materials);
      settings.value = clientConfig(scratch);
      output.hidden = false;
    }
    $('agent-setup-input-status').textContent = message;
  }

  async function check() {
    runtime = null;
    form.hidden = output.hidden = true;
    $('agent-setup-install-row').hidden = true;
    status.textContent = 'Checking this Atelier installation…';
    recheck.disabled = true;
    try {
      const response = await fetch('/api/agent_setup_info', {cache: 'no-store'});
      if (!response.ok) throw new Error('Unavailable');
      const result = await response.json();
      runtime = result;
      if (!result.source) {
        status.textContent = 'This build does not include MCP. Open a source checkout to continue.';
        return;
      }
      form.hidden = false;
      if (!result.sdk_ready) {
        status.textContent = 'The required MCP package is missing or does not match this checkout.';
        $('agent-setup-install-row').hidden = false;
        const install = [result.python, '-m', 'pip', 'install', '-r', result.checkout + '/requirements-mcp.txt'];
        $('agent-setup-install').value = result.platform === 'windows'
          ? '& ' + install.map(ps).join(' ') : install.map(bash).join(' ');
      } else {
        status.textContent = 'Source checkout and MCP package found. Native tools, key and mapping still need checking in the separate working folder.';
      }
      render();
    } catch {
      status.textContent = 'Could not check this installation. Try again or open the setup guide.';
    } finally {
      recheck.disabled = false;
    }
  }

  async function copy(field, name) {
    if (!field.value) return;
    const feedback = $('agent-setup-copy-status');
    try {
      await navigator.clipboard.writeText(field.value);
      feedback.textContent = name + ' copied.';
    } catch {
      field.focus();
      field.select();
      feedback.textContent = 'Clipboard unavailable. Copy the selected text.';
    }
  }

  details.addEventListener('toggle', () => { if (details.open && !runtime && !recheck.disabled) check(); });
  recheck.addEventListener('click', check);
  form.addEventListener('input', render);
  copyInit.addEventListener('click', () => copy(commands, 'Setup command'));
  copyConfig.addEventListener('click', () => copy(settings, 'Codex config'));
  $('agent-setup-copy-install').addEventListener('click', () => copy($('agent-setup-install'), 'Install command'));
})();
