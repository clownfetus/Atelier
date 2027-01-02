# Atelier reports service

A Cloudflare Worker that receives problem reports and ideas from Atelier, keeps their
attachments in one R2 bucket and files each one as an issue in the private
`clownfetus/atelier-reports` repo through the **Atelier Reports** GitHub App.

Atelier can't write to GitHub itself: any token shipped in the app could be extracted.
The Worker holds the app's private key instead. The app talks to the Worker from
Atelier's local backend (not the browser), so there are no CORS headers.

## How a report travels

1. `POST /v1/reports` with the report text (the bundle's `report.json`) and the list of
   files to come, plus an `X-Atelier-Install` header carrying the install's random ID.
   The Worker checks the limits, reserves the space and answers with a report ID and a
   secret. Only Atelier on that PC keeps the secret; the bucket stores its SHA-256.
2. `PUT /v1/reports/<id>/files/<name>` for each file, with `Authorization: Bearer <secret>`
   and its exact `Content-Length`. Files stream into R2.
3. `POST /v1/reports/<id>/submit` once every file is in. The Worker files the issue and
   answers `filed`. If GitHub is down it answers `202 queued`, and the daily run files it.

Attachment links in an issue go to `GET /v1/files/<id>/<name>?sig=...`, signed with
`FILE_LINK_KEY`. Only people who can read the private repo see them. Downloads come
back as attachments with `Content-Security-Policy: sandbox`.

Report text is untrusted. In the issue it only appears inside code blocks, which can't
mention anyone, link issues or add formatting, and mentions in the title are broken up.

Maintainers: `docs/reports/maintainers.md` says how to work the queue, and
`docs/reports/bug-report-skill.md` is the skill for agents on `agent-ready` issues.

## My reports: status and replies

The GitHub App has Issues: write and Metadata: read, and no webhook. Everything the person
sees is read from GitHub when Atelier asks, and each issue's summary is cached in the bucket
for 10 minutes (`GITHUB.cacheMs` in `src/limits.js`). When an issue's `updated_at` and
comment count haven't changed since the last read, its comments aren't fetched again. One
request makes at most 30 GitHub calls and the daily run 40 (`GITHUB`), inside the free plan's
50 outside requests per invocation; reports past that budget get their last cached answer.

`POST /v1/reports/status` with up to 50 reports (the burst limit applies):

```json
{ "reports": [{ "id": "<ticket id>", "secret": "<report secret>" }] }
```

answers, in the same order:

```json
{ "ok": true, "reports": [
  { "id": "...", "state": "filed", "status": "looking", "fixed_in": null, "closed_at": null,
    "updated": "2027-01-02T10:00:00.000Z",
    "messages": [{ "id": 123, "at": "2027-01-02T10:00:00Z", "text": "Thanks, we can see it." }],
    "experiment": null },
  { "id": "...", "state": "not_found" }
] }
```

A wrong secret and a missing report get the same `not_found`. `state` is the ticket's
(`uploading`, `uploaded`, `filed`). `status` is, first match wins:

| `status` | When |
| --- | --- |
| `queued` | not filed yet |
| `not_planned` | label `not-planned`, or closed as not planned |
| `fixed` | closed as completed; `fixed_in` from a `fixed-in:<version>` label, else the milestone title, else null |
| `looking` | closed as a duplicate |
| `need_info` | open with label `needs-info` |
| `looking` | open with a maintainer `/reply`, an assignee, or label `looking` or `accepted` |
| `sent` | filed, nothing from a maintainer yet |

`messages` are maintainer replies only: comments starting with `/reply` by an OWNER, MEMBER
or COLLABORATOR, with `/reply` removed, trimmed and clipped to 5000 characters (the last 50).
Comments the Worker posts never count. `experiment` is `{ url, name }` from the latest
`/experiment <url> [name]` whose URL is an https release page under
`github.com/clownfetus/Atelier/releases/` (anything else is ignored); `name` may be null.
`updated` is the newest of: filing, closing, the last status change seen, the experiment
and the replies, so Atelier can tell what's new.

## Follow-ups from the person

Once a report is filed (409 before), the person can add text, files or both. Each follow-up
becomes one comment from the Worker on the issue: a header line saying it's from the
reporter, the text in a code block like the report's, and signed attachment links.

1. `POST /v1/reports/<id>/messages` with `Authorization: Bearer <secret>` and
   `{"text": "...", "files": [{"name": "logs.zip", "bytes": 1234}]}`. Text is required unless
   there are files, at most 5000 characters. Files follow the report's limits (names, 90 MB,
   8 files) and their bytes count against the install's and the day's allowances and the
   storage cap, but not the report count. 20 follow-ups per report a day. Answers `201`
   `{"ok": true, "message_id": "<12 hex>", "upload": [{"name", "bytes", "path"}]}`.
2. `PUT /v1/reports/<id>/messages/<message id>/files/<name>` for each file, with its exact
   `Content-Length`. Stored as `files/<id>/_<message id>_<name>`; a report's own files start
   with a letter or digit, so they can't clash.
3. `POST /v1/reports/<id>/messages/<message id>/submit` answers `{"ok": true, "state": "posted"}`,
   or `202 {"ok": true, "state": "queued"}` if GitHub is down; the daily run posts it.

Follow-ups never submitted are removed after 24 hours.

## Automation on filing

- **Fingerprint:** the first 16 hex characters of the SHA-256 of the report kind, the screen
  and the error text normalised (lower case; numbers, hex ids, quoted strings, file paths and
  URLs replaced by placeholders; whitespace collapsed). Reports with no error text get none.
  It goes in the first line's HTML comment (`fingerprint=<fp>`) and the report data JSON.
  `fingerprints/<fp>.json` lists the issue numbers that have it (the last 50).
- **Duplicates:** when earlier issues share the fingerprint, the new one gets
  `possible-duplicate` and one comment from the Worker listing them as `#123` (numbers only,
  never report text).
- **Labels:** `bug` or `idea`, `from-app`, and `area:<screen>` from the report's screen (only
  a-z, 0-9 and hyphens, at most 30 characters, left out if empty).

`scripts/labels.json` lists every label the service and the maintainers' workflow use, with
colours and descriptions. Create them once (GitHub makes `area:*` labels on first use):

```bash
node -e 'for (const l of require("./scripts/labels.json").labels) require("child_process").execFileSync("gh", ["label", "create", l.name, "--repo", "clownfetus/atelier-reports", "--color", l.color, "--description", l.description, "--force"], { stdio: "inherit" })'
```

## Attachment retention

The daily run deletes a filed report's attachments (the ticket, the report text and the file
list stay, with `files_deleted_at` and each file marked deleted):

- 30 days after the issue closed, and
- 90 days after filing while the issue is open with no maintainer `/reply`.

A follow-up with files restarts both clocks from when it was sent. The windows are
`RETENTION` in `src/limits.js`. Deleted attachments' links answer `410 This attachment has
been deleted.` The issue is read (through the cache) only for reports old enough for a
window to have passed, and files are deleted only on a summary read in that run. Storage is
recounted afterwards.

## Public copy of accepted issues

Off unless the `PUBLIC_REPO` variable is set (for example `clownfetus/Atelier`). Then, on
status reads and in the daily run, a filed report whose issue has label `accepted` and a
maintainer comment starting with `/public` gets one issue in `PUBLIC_REPO`: the title is the
comment's first line, the body is only the comment's text plus a line saying it came from a
report sent in Atelier. No report text, attachments or private issue number. Without a
`/public` comment nothing is made yet. The ticket records `public_issue`, and the Worker notes
the public issue's number on the private one.

Installation tokens are requested per repository, each with Issues: write only. The owner
must add the public repo to the GitHub App's installation first; until then the copy waits
and is tried again.

## Limits

They keep the service inside the free plan and well under R2's free 10 GB
(`src/limits.js`):

| Limit | Value |
| --- | --- |
| One file, and one report in all | 90 MB (Cloudflare's free plan takes 100 MB per request) |
| Files per report | 8 |
| Reports per install per day | 5, and 200 MB |
| Reports per day in all | 300, and 3 GB |
| Total storage | 8 GB, then new reports are refused with a message |
| Requests per IP address | 20 a minute, counted by Cloudflare; addresses are never stored |
| Follow-ups per report | 20 a day, 5000 characters each |
| Reports per status call | 50 |

Counters are JSON files in the bucket, updated with etag checks so two requests can't
both take the last place. A daily run (03:17 UTC) removes uploads and follow-ups that were
never finished after 24 hours, retries filing and follow-ups, deletes old attachments,
makes public copies, drops old day counters and recounts storage.

## Bucket layout (`atelier-bucket`)

```text
tickets/<id>.json             state, hashed install ID and secret, files, issue number,
                              fingerprint, follow-ups, files_deleted_at, public_issue
reports/<id>.json             the report text as received (validated and clipped)
messages/<id>/<message>.json  a follow-up's text
files/<id>/<name>             attachments; follow-ups' as _<message>_<name>
fingerprints/<fp>.json        issue numbers with that error fingerprint
cache/issues/<number>.json    the issue's summary as last read, and when
limits/<day>/...              day counters, per install (hashed), per report and in all
stats/storage.json            bytes stored and reserved
```

The bucket's public `r2.dev` URL must stay **off**: the Worker reads the bucket through
its binding, and attachments are private.

## Test

```bash
npm install      # pinned wrangler, for local runs and deploys
npm test         # node --test: a fake bucket and a fake GitHub that checks the JWT signature
                 # and that each installation token is used only on its own repository
```

For a run in the real Workers runtime, put a test key (not the real one), a
`FILE_LINK_KEY`, `GITHUB_API` pointing at a local mock and `PUBLIC_URL` in `.dev.vars`,
then `npx wrangler dev --local`. `.dev.vars` and `*.pem` are ignored by git.

## Deploy

On this machine Cloudflare commands go through `cf`, which supplies the personal account's
token and ID (so `account_id` stays out of this public repo). From this folder:

```bash
cf --account personal npx wrangler deploy
```

Then the two secrets. Neither is ever printed:

```bash
# The GitHub App key exactly as GitHub downloaded it (PKCS#1 is converted in the code).
cf --account personal npx wrangler secret put GITHUB_APP_PRIVATE_KEY < /path/to/atelier-reports.*.private-key.pem
# A random key for signing attachment links. Changing it later breaks links in existing issues.
openssl rand -hex 32 | cf --account personal npx wrangler secret put FILE_LINK_KEY
```

Delete the downloaded `.pem` once the secret is stored. `GET /v1/health` answers
`{"ok":true}` when the Worker is up.

The address, `https://atelier-reports.clownfetus.workers.dev`, is built into Atelier
releases. Keep the Worker's name and the account's `workers.dev` name as they are.
