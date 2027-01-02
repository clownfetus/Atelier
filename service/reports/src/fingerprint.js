// Error fingerprints: reports of the same error on the same screen get the same 16 hex
// characters, so a new issue can be linked to earlier ones. The error text is normalised
// first, so numbers, ids, quoted values, paths and addresses don't make two reports differ.

const sha256 = async text => [...new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text)))]
  .map(b => b.toString(16).padStart(2, '0')).join('');

export function normaliseError(text) {
  return String(text || '')
    .toLowerCase()
    .replace(/\b[a-z][a-z0-9+.-]*:\/\/[^\s"'`<>)]+/g, '<url>')
    .replace(/"[^"\n]*"|`[^`\n]*`|(?<![a-z0-9])'[^'\n]*'(?![a-z0-9])/g, '<str>')
    // Windows paths (C:\... or C:/...), UNC paths, absolute and home paths, then relative ones
    // with at least one folder and an extension.
    .replace(/\b[a-z]:[\\/][^\s"'<>|]*/g, '<path>')
    .replace(/\\\\[^\s"'<>|]+/g, '<path>')
    .replace(/(?<![\w.<>-])(?:~|\.{1,2})?\/[^\s"'<>:]*\/[^\s"'<>:]*/g, '<path>')
    .replace(/\b[\w.-]+(?:[\\/][\w.-]+)+\.[a-z0-9]{1,8}\b/g, '<path>')
    .replace(/\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b/g, '<id>')
    .replace(/\b0x[0-9a-f]+\b/g, '<id>')
    .replace(/\b(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{6,}\b/g, '<id>')
    .replace(/\d+(?:\.\d+)*/g, '<n>')
    .replace(/\s+/g, ' ')
    .trim();
}

// Null when the report has no error text: reports without one have nothing to match on.
export async function errorFingerprint(report) {
  const error = normaliseError(report?.context?.error);
  if (!error) return null;
  const screen = String(report?.context?.screen || '').trim().toLowerCase();
  return (await sha256(`${report.kind}\n${screen}\n${error}`)).slice(0, 16);
}

// `area:<screen>` from the screen the report came from: only a-z, 0-9 and hyphens, at most
// 30 characters after the prefix. Null when nothing is left.
export function areaLabel(screen) {
  const area = String(screen || '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '')
    .slice(0, 30).replace(/-+$/, '');
  return area ? `area:${area}` : null;
}
