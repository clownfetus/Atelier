// The issue a report becomes. Report text is untrusted: it only ever appears inside code
// blocks, whose fence is longer than any run of backticks in it, so it can't mention
// people, link issues or add formatting. The title has mentions broken up.

export function fence(text) {
  const longest = Math.max(2, ...[...String(text).matchAll(/`+/g)].map(m => m[0].length));
  const marks = '`'.repeat(longest + 1);
  return `${marks}text\n${text}\n${marks}`;
}

const jsonFence = value => {
  const text = JSON.stringify(value, null, 2);
  const longest = Math.max(2, ...[...text.matchAll(/`+/g)].map(m => m[0].length));
  const marks = '`'.repeat(longest + 1);
  return `${marks}json\n${text}\n${marks}`;
};

export function issueTitle(report) {
  const kind = report.kind === 'idea' ? 'Idea' : 'Problem';
  const first = String(report.what_happened || '').split('\n').find(line => line.trim()) || '(no description)';
  let summary = first.trim().replace(/\s+/g, ' ');
  if (summary.length > 80) summary = `${summary.slice(0, 79)}…`;
  // A zero-width space after @ and # keeps the title from mentioning anyone or linking an issue.
  summary = summary.replace(/([@#])/g, '$1\u200b');
  return `${kind}: ${summary}`;
}

const size = bytes => bytes >= 1024 ** 2 ? `${(bytes / 1024 ** 2).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`;

export function issueBody(ticket, report, links) {
  const system = report.system || {};
  const kind = report.kind === 'idea' ? 'Idea' : 'Problem report';
  const lines = [
    `<!-- atelier-report ticket=${ticket.id} schema=${report.schema ?? 1} -->`,
    `**${kind}** from Atelier ${system.atelier_version || 'unknown'} (${system.install_type || 'unknown install'}), ` +
      `install \`${ticket.install.slice(0, 8)}\``,
    '',
    report.kind === 'idea' ? '### The idea' : '### What happened',
    fence(report.what_happened || ''),
  ];
  if (report.trying_to_do) lines.push('', '### What they were trying to do', fence(report.trying_to_do));
  if (report.name) lines.push('', '### Name they gave', fence(report.name));
  if (report.context?.error) lines.push('', '### Error shown', fence(report.context.error));
  lines.push('', '### Attachments');
  if (links.length) {
    for (const link of links) lines.push(`- [${link.name}](${link.url}) (${size(link.bytes)})`);
    lines.push('', '_Open attachments in a sandbox: projects and `.blend` files may run scripts._');
  } else {
    lines.push('None.');
  }
  const data = {
    ticket: ticket.id,
    kind: report.kind,
    created: report.created,
    context: report.context || {},
    system,
    facts: report.facts || {},
    attachments: { ...(report.attachments || {}), links },
  };
  lines.push('', '<details><summary>Report data</summary>', '', jsonFence(data), '', '</details>');
  return lines.join('\n');
}

export const issueLabels = report => [report.kind === 'idea' ? 'idea' : 'bug', 'from-app'];
