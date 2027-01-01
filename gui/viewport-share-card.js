// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Optional, static Worklight trim for a share card. The square render is outside
// the clip, so this never changes the model, art backdrop, poster or spec sheet.
export function drawShareCardTrim(ctx, size, footer) {
  if (footer < 1 || size < 1) return;
  const left = Math.round(size * .73), width = size - left;
  const top = size + footer * .18, pitch = Math.max(3, Math.round(size / 112));
  const colours = ['#4F80CC', '#45AB91', '#EB9A72'];
  ctx.save();
  ctx.beginPath();
  ctx.rect(left, top, width, footer * .82);
  ctx.clip();
  for (let y = top + pitch * 1.6, row = 0; y < size + footer; y += pitch, row++) {
    const depth = (y - top) / (footer * .82);
    for (let x = left + (row % 2) * pitch / 2; x < size; x += pitch) {
      const edge = (x - left) / width;
      if (edge < .17 + .65 * (1 - depth)) continue;
      ctx.globalAlpha = (.16 + .70 * depth) * (.35 + .65 * edge);
      ctx.fillStyle = colours[edge < .66 ? 0 : edge < .86 ? 1 : 2];
      ctx.beginPath();
      ctx.arc(x, y, pitch * (.12 + .10 * depth), 0, Math.PI * 2);
      ctx.fill();
    }
  }
  ctx.restore();
}
