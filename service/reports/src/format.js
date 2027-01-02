// The issue a report becomes. Report text is untrusted: it only ever appears inside code
// blocks, whose fence is longer than any run of backticks in it, so it can't mention
// people, link issues or add formatting. The title has mentions broken up.

export function fence(text) {
  const longest = Math.max(2, ...[...String(text).matchAll(/`+/g)].map(m => m[0].length));
  const marks = '`'.repeat(longest + 1);
  return `${marks}text\n${text}\n${marks}`;
}

import { areaLabel } from './fingerprint.js';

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

function attachmentLines(lines, links) {
  lines.push('', '### Attachments');
  if (links.length) {
    for (const link of links) lines.push(`- [${link.name}](${link.url}) (${size(link.bytes)})`);
    lines.push('', '_Open attachments in a sandbox: projects and `.blend` files may run scripts._');
  } else {
    lines.push('None.');
  }
}

export function issueBody(ticket, report, links, fingerprint = null) {
  const system = report.system || {};
  const kind = report.kind === 'idea' ? 'Idea' : 'Problem report';
  const lines = [
    `<!-- atelier-report ticket=${ticket.id} schema=${report.schema ?? 1}${fingerprint ? ` fingerprint=${fingerprint}` : ''} -->`,
    `**${kind}** from Atelier ${system.atelier_version || 'unknown'} (${system.install_type || 'unknown install'}), ` +
      `install \`${ticket.install.slice(0, 8)}\``,
    '',
    report.kind === 'idea' ? '### The idea' : '### What happened',
    fence(report.what_happened || ''),
  ];
  if (report.trying_to_do) lines.push('', '### What they were trying to do', fence(report.trying_to_do));
  if (report.name) lines.push('', '### Name they gave', fence(report.name));
  if (report.context?.error) lines.push('', '### Error shown', fence(report.context.error));
  attachmentLines(lines, links);
  const data = {
    ticket: ticket.id,
    kind: report.kind,
    fingerprint,
    created: report.created,
    context: report.context || {},
    system,
    facts: report.facts || {},
    attachments: { ...(report.attachments || {}), links },
  };
  lines.push('', '<details><summary>Report data</summary>', '', jsonFence(data), '', '</details>');
  return lines.join('\n');
}

export function issueLabels(report) {
  const labels = [report.kind === 'idea' ? 'idea' : 'bug', 'from-app'];
  const area = areaLabel(report.context?.screen);
  if (area) labels.push(area);
  return labels;
}

// A follow-up from the person, posted by the Worker as a comment on their issue. Their text
// goes in a fence like the report's, so it can't mention anyone either.
export function followupBody(ticket, message, text, links) {
  const lines = [
    `<!-- atelier-followup ticket=${ticket.id} message=${message.id} -->`,
    '**Follow-up from the person who sent this report** (through Atelier).',
  ];
  if (text) lines.push('', fence(text));
  if (links.length) attachmentLines(lines, links);
  return lines.join('\n');
}

// Issue numbers only: never any report text.
export function duplicateComment(numbers) {
  const shown = numbers.slice(-10).reverse();
  const more = numbers.length > shown.length ? `, and ${numbers.length - shown.length} earlier` : '';
  return `Possible duplicate: the same error fingerprint is on ${shown.map(n => `#${n}`).join(', ')}${more}.`;
}

// The public copy of an accepted issue is only what a maintainer wrote in a /public comment.
export function publicIssue(text) {
  const title = text.split('\n').map(line => line.trim()).find(Boolean).slice(0, 200);
  return { title, body: `${text}\n\n_This issue came from a report sent in Atelier._` };
}

