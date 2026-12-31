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

Counters are JSON files in the bucket, updated with etag checks so two requests can't
both take the last place. A daily run (03:17 UTC) removes uploads that were never
finished after 24 hours, retries filing, drops old day counters and recounts storage.

Not built yet: deleting attachments after an issue closes, `/reply` messages and status
for **My reports** (they need the webhook), and error fingerprints.

## Bucket layout (`atelier-bucket`)

```text
tickets/<id>.json     state, hashed install ID and secret, files, issue number
reports/<id>.json     the report text as received (validated and clipped)
files/<id>/<name>     attachments
limits/<day>/...      day counters, per install (hashed) and in all
stats/storage.json    bytes stored and reserved
```

The bucket's public `r2.dev` URL must stay **off**: the Worker reads the bucket through
its binding, and attachments are private.

## Test

```bash
npm install      # pinned wrangler, for local runs and deploys
npm test         # node --test: a fake bucket and a fake GitHub that checks the JWT signature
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
