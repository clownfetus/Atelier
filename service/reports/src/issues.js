// What the person sees in My reports, read from GitHub on demand: the GitHub App has no
// webhook, so each issue is fetched when someone asks (or in the daily run) and its summary
// is cached in the bucket for GITHUB.cacheMs. Comments are untrusted except a maintainer's
// commands (/reply, /experiment, /public), and comments the Worker posts itself never count.

import { addComment, createIssue, getIssue, listComments } from './github.js';
import { publicIssue } from './format.js';
import { GITHUB, RETENTION, readJson, updateJson, writeJson } from './limits.js';

const DAY_MS = 86400_000;
const MAINTAINERS = new Set(['OWNER', 'MEMBER', 'COLLABORATOR']);
const REPLY_CHARS = 5000;
const KEEP_REPLIES = 50;
const COMMENT_PAGES = 3;
const CLAIM_MS = 10 * 60_000;
const EXPERIMENT_PREFIX = '/clownfetus/Atelier/releases/';

// Labels the status reads. scripts/labels.json lists these and the rest.
export const STATUS_LABELS = ['needs-info', 'looking', 'accepted', 'not-planned'];

// GitHub calls one request or daily run may still make. Installation tokens aren't counted:
// the limits in GITHUB leave room for them.
export class Budget {
  constructor(calls) { this.left = calls; }
  spend(calls = 1) {
    if (this.left < calls) return false;
    this.left -= calls;
    return true;
  }
}

const isBot = comment => Boolean(comment.performed_via_github_app) || comment.user?.type === 'Bot' ||
  /\[bot\]$/.test(comment.user?.login || '');
const fromMaintainer = comment => !isBot(comment) && MAINTAINERS.has(comment.author_association);

// The text after `/<name>` when the comment starts with that command, else null.
function command(body, name) {
  const text = String(body || '').replace(/\r\n?/g, '\n');
  const match = new RegExp(`^\\s*/${name}(?=\\s|$)`).exec(text);
  return match ? text.slice(match[0].length) : null;
}

// `/experiment <url> [name]`: only an https release page of the public Atelier repo.
export function experimentLink(rest) {
  const match = /^\s*(\S+)[ \t]*([^\n]*)/.exec(rest || '');
  if (!match || !match[1].startsWith('https://github.com/')) return null;
  let url;
  try {
    url = new URL(match[1]);
  } catch {
    return null;
  }
  if (url.protocol !== 'https:' || url.hostname !== 'github.com' || url.port || url.username || url.password) return null;
  if (!url.pathname.startsWith(EXPERIMENT_PREFIX) || url.pathname.length === EXPERIMENT_PREFIX.length) return null;
  return { url: `https://github.com${url.pathname}`, name: match[2].trim().slice(0, 100) || null };
}

const labelNames = issue => (issue.labels || []).map(l => (typeof l === 'string' ? l : l?.name)).filter(Boolean);

// The parts of an issue and its comments that the status needs. `comments` null keeps the
// comment-derived parts of `previous`.
export function summarise(issue, comments, previous = null) {
  const summary = {
    number: issue.number,
    state: issue.state === 'closed' ? 'closed' : 'open',
    state_reason: issue.state_reason || null,
    closed_at: issue.closed_at || null,
    updated_at: issue.updated_at || null,
    labels: labelNames(issue),
    milestone: issue.milestone?.title || null,
    assignees: (issue.assignees || []).length || (issue.assignee ? 1 : 0),
    comments: Number(issue.comments) || 0,
    replies: previous?.replies || [],
    experiment: previous?.experiment || null,
    public: previous?.public || null,
  };
  if (!comments) return summary;
  summary.replies = [];
  summary.experiment = null;
  summary.public = null;
  const ordered = [...comments].sort((a, b) => Date.parse(a.created_at) - Date.parse(b.created_at));
  for (const comment of ordered) {
    if (!fromMaintainer(comment)) continue;
    const reply = command(comment.body, 'reply');
    if (reply !== null) {
      const text = reply.trim().slice(0, REPLY_CHARS);
      if (text) summary.replies.push({ id: comment.id, at: comment.created_at, text });
      continue;
    }
    const experiment = command(comment.body, 'experiment');
    if (experiment !== null) {
      const link = experimentLink(experiment);
      if (link) summary.experiment = { ...link, at: comment.created_at };
      continue;
    }
    const copy = command(comment.body, 'public');
    if (copy !== null && copy.trim()) summary.public = { text: copy.trim().slice(0, 20000), at: comment.created_at, id: comment.id };
  }
  summary.replies = summary.replies.slice(-KEEP_REPLIES);
  return summary;
}

// queued and sent come from the ticket; the rest from the issue.
export function reportStatus(summary) {
  const labels = new Set(summary.labels);
  if (labels.has('not-planned')) return { status: 'not_planned', fixed_in: null };
  if (summary.state === 'closed') {
    if (summary.state_reason === 'not_planned') return { status: 'not_planned', fixed_in: null };
    // Closed as a duplicate: the work goes on in another issue.
    if (summary.state_reason === 'duplicate') return { status: 'looking', fixed_in: null };
    const label = summary.labels.find(name => name.startsWith('fixed-in:'));
    const version = (label ? label.slice('fixed-in:'.length) : summary.milestone || '').trim().slice(0, 40);
    return { status: 'fixed', fixed_in: version || null };
  }
  if (labels.has('needs-info')) return { status: 'need_info', fixed_in: null };
  if (summary.replies.length || summary.assignees || labels.has('looking') || labels.has('accepted')) {
    return { status: 'looking', fixed_in: null };
  }
  return { status: 'sent', fixed_in: null };
}

const statusKey = summary => {
  const { status, fixed_in } = reportStatus(summary);
  return `${status}|${fixed_in || ''}`;
};

// The cached summary of an issue in the private repo, refreshed when older than `maxAge` and the
// budget allows. When GitHub can't be read, the last summary (marked stale) or null.
export async function issueSummary(env, number, { budget, now = Date.now(), maxAge = GITHUB.cacheMs } = {}) {
  const key = `cache/issues/${number}.json`;
  const cached = (await readJson(env.BUCKET, key))?.value || null;
  if (cached && now - cached.fetched < maxAge) return cached;
  const stale = cached ? { ...cached, stale: true } : null;
  if (!budget.spend(1)) return stale;
  let summary;
  try {
    const issue = await getIssue(env, number);
    const same = cached?.summary.updated_at && cached.summary.updated_at === issue.updated_at &&
      cached.summary.comments === (Number(issue.comments) || 0);
    if (same) {
      // New comments, edits and labels change updated_at (to the second) and new ones the count
      // too; neither changed, so the comments are as cached.
      summary = summarise(issue, null, cached.summary);
    } else {
      const comments = [];
      for (let page = 1; issue.comments > 0 && page <= COMMENT_PAGES; page += 1) {
        if (!budget.spend(1)) return stale;
        const batch = await listComments(env, number, page);
        comments.push(...batch);
        if (batch.length < 100) break;
      }
      summary = summarise(issue, comments);
    }
  } catch (error) {
    console.error('reading issue failed', number, error.status || error.message);
    return stale;
  }
  const current = statusKey(summary);
  const entry = {
    fetched: now,
    summary,
    status_key: current,
    // When the status last changed, so the app can tell something is new. The issue's
    // updated_at is at or after the change.
    status_at: !cached ? (current.startsWith('sent|') ? null : summary.updated_at)
      : cached.status_key === current ? cached.status_at : summary.updated_at || new Date(now).toISOString(),
  };
  await writeJson(env.BUCKET, key, entry);
  return entry;
}

const newest = times => {
  const valid = times.filter(Boolean).map(t => Date.parse(t)).filter(Number.isFinite);
  return valid.length ? new Date(Math.max(...valid)).toISOString() : null;
};

// One report's line in the status answer.
export function statusEntry(ticket, entry) {
  const base = { id: ticket.id, state: ticket.state, fixed_in: null, closed_at: null, messages: [], experiment: null };
  if (ticket.state !== 'filed') {
    return { ...base, status: 'queued', updated: newest([ticket.created, ticket.uploaded_at]) };
  }
  if (!entry) return { ...base, status: 'sent', updated: newest([ticket.filed]) };
  const summary = entry.summary;
  const { status, fixed_in } = reportStatus(summary);
  const closedAt = summary.state === 'closed' ? summary.closed_at : null;
  return {
    ...base,
    status,
    fixed_in,
    closed_at: closedAt,
    updated: newest([ticket.filed, closedAt, entry.status_at, summary.experiment?.at, ...summary.replies.map(r => r.at)]),
    messages: summary.replies.map(({ id, at, text }) => ({ id, at, text })),
    experiment: summary.experiment ? { url: summary.experiment.url, name: summary.experiment.name } : null,
  };
}

// Public copy of an accepted issue, when PUBLIC_REPO is set: only what a maintainer wrote in a
// /public comment, never the report text or attachments. Acts only on a fresh summary.
export async function maybePublish(env, ticket, entry, budget, now = Date.now()) {
  if (!env.PUBLIC_REPO || ticket.public_issue || !entry || entry.stale || now - entry.fetched > GITHUB.cacheMs) return null;
  const summary = entry.summary;
  if (!summary.labels.includes('accepted') || !summary.public) return null;
  if (!budget.spend(2)) return null;
  const key = `tickets/${ticket.id}.json`;
  let claimed = false;
  // Claim the copy first, so two requests at once can't both create it.
  await updateJson(env.BUCKET, key, ticket, current => {
    claimed = !current.public_issue && !(current.public_claim && now - current.public_claim < CLAIM_MS);
    return claimed ? { ...current, public_claim: now } : current;
  });
  if (!claimed) return null;
  let created;
  try {
    created = await createIssue(env, publicIssue(summary.public.text), env.PUBLIC_REPO);
  } catch (error) {
    console.error('public copy failed', ticket.id, error.status || error.message);
    await updateJson(env.BUCKET, key, ticket, current => ({ ...current, public_claim: undefined })).catch(() => {});
    return null;
  }
  const record = { repo: env.PUBLIC_REPO, number: created.number, url: created.html_url || null, at: new Date(now).toISOString() };
  await updateJson(env.BUCKET, key, ticket, current => ({ ...current, public_issue: record, public_claim: undefined }));
  try {
    await addComment(env, ticket.issue, `Public copy: ${env.PUBLIC_REPO}#${created.number}`);
  } catch (error) {
    console.error('public copy note failed', ticket.id, error.status || error.message);
  }
  return record;
}

// Attachments still stored: the report's own and those of posted follow-ups.
export function liveFiles(ticket) {
  const files = ticket.files.filter(f => f.uploaded && !f.deleted).map(f => ({ stored: f.name, at: ticket.filed }));
  for (const message of ticket.messages || []) {
    if (message.state !== 'posted') continue;
    for (const f of message.files) if (f.uploaded && !f.deleted) files.push({ stored: f.stored, at: message.posted });
  }
  return files;
}

// A follow-up with files restarts the clock, so what the person just sent is kept as long.
function since(ticket, time) {
  const times = [time, ...liveFiles(ticket).map(f => f.at)].map(t => Date.parse(t)).filter(Number.isFinite);
  return Math.max(...times);
}

// Worth reading the issue for: nothing can be due before the shorter window has passed.
export function retentionCandidate(ticket, now) {
  if (ticket.state !== 'filed' || !liveFiles(ticket).length) return false;
  const shortest = Math.min(RETENTION.afterCloseDays, RETENTION.unansweredDays) * DAY_MS;
  return now - since(ticket, ticket.filed) > shortest;
}

export function retentionDue(ticket, summary, now) {
  if (ticket.state !== 'filed' || !liveFiles(ticket).length) return false;
  if (summary.state === 'closed') {
    return Boolean(summary.closed_at) && now - since(ticket, summary.closed_at) > RETENTION.afterCloseDays * DAY_MS;
  }
  return summary.replies.length === 0 && now - since(ticket, ticket.filed) > RETENTION.unansweredDays * DAY_MS;
}

// Delete the attachments, keeping the ticket, the report text and the list of files.
export async function deleteFiles(env, ticket, now = Date.now()) {
  const gone = new Set(liveFiles(ticket).map(f => f.stored));
  if (!gone.size) return 0;
  await env.BUCKET.delete([...gone].map(name => `files/${ticket.id}/${name}`));
  const at = new Date(now).toISOString();
  await updateJson(env.BUCKET, `tickets/${ticket.id}.json`, ticket, current => ({
    ...current,
    files_deleted_at: at,
    files: current.files.map(f => (gone.has(f.name) ? { ...f, deleted: true } : f)),
    messages: (current.messages || []).map(m => ({
      ...m, files: m.files.map(f => (gone.has(f.stored) ? { ...f, deleted: true } : f)),
    })),
  }));
  return gone.size;
}

// Whether a stored attachment name belongs to the ticket and was deleted by retention.
export const wasDeleted = (ticket, name) => ticket.files.some(f => f.name === name && f.deleted) ||
  (ticket.messages || []).some(m => m.files.some(f => f.stored === name && f.deleted));
