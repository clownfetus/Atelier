// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// A single on-demand explanation beside the active control. Save and disabled
// reasons stay in the editor's existing visible status.
export function addColourRegionHelp(heading, kind) {
  const control = document.createElement('button');
  control.type = 'button';
  control.className = 'vp-colour-help-button';
  const icon = document.createElement('i');
  icon.dataset.lucide = 'circle-help';
  icon.setAttribute('aria-hidden', 'true');
  icon.setAttribute('size', '17');
  icon.textContent = '?';
  control.append(icon);
  window.AtelierIcons?.createIcons({nodes:[control]});
  control.setAttribute('aria-label', 'How colour regions work');
  control.setAttribute('aria-expanded', 'false');
  control.setAttribute('aria-controls', 'viewport-colour-help');
  const text = document.createElement('p');
  text.id = 'viewport-colour-help';
  text.className = 'vp-colour-help';
  text.hidden = true;
  text.textContent = kind === 'native'
    ? 'This part has a Colour ID mask. The game marks the paintable areas, so changing a swatch updates a material colour without repainting the texture.'
    : 'This part uses the colours painted into its texture. Detect colours groups similar pixels; Apply recolour repaints those pixels without changing a material’s dye settings.';
  function toggle(open) {
    text.hidden = !open;
    control.setAttribute('aria-expanded', String(open));
  }
  control.addEventListener('click', () => toggle(text.hidden));
  control.addEventListener('keydown', event => {
    if (event.key === 'Escape' && !text.hidden) {
      event.preventDefault(); event.stopPropagation(); toggle(false);
    }
  });
  heading.append(control);
  return text;
}
