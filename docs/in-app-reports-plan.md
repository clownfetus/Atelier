# Plan: in-app reports, ideas, backups and experimental builds

Status: draft. The build order marks what is done. The decisions below are included.

## Decisions
- Reports go into a private GitHub repo under `clownfetus`, the personal account (not an organisation) that holds the public Atelier repo.
- The service runs on a personal Cloudflare account, free plan.
- Go directly to the online service. Don't stop at a ZIP-only version first. The logs work and ZIP export are still needed, because the form and the offline fallback use them.

## Chosen while building (easy to change)
- **Report a problem** sits in the top bar just before **Menu**, with its words, and **Share an idea** is an icon button beside it. On narrow windows Report a problem shrinks to its icon. **My reports** is in Menu, which shows a dot when there's news. The other two placements (one Feedback button with a list, or beside the page tabs) were mocked up and not built.
- Attachments are deleted 30 days after an issue closes and 90 days after filing if nobody answered (`RETENTION` in `service/reports/src/limits.js`).
- Every attachment starts unticked, as recommended.

## Build order
1. **Atelier groundwork:** log interface (JavaScript) errors, add a version and system header to logs, keep 30 days of logs, remove usernames and home paths, and build the report bundle and its preview. Extend what exists rather than adding a second system:
   - Logs: `_setup_logging()` in `window.py` already writes one file per launch to `<data>/_logs/<timestamp>.txt` by teeing stdout and stderr. Add the header and the 30-day pruning there. Send interface errors to it through a small route that prints them, so they land in the same file.
   - Projects: reuse `_build_project_zip()` behind `/api/project/export` in `atelier/web/routes.py`. It already applies the copy exclusions, writes to `_cache/project_export` and prunes after 10 minutes.
   - **Reset data** deletes `_logs` (`routes.py`, reset handler). That's fine for logs, but the report ID and secrets must live elsewhere.
2. **The service:** Cloudflare Worker plus one R2 bucket, creating issues in the private repo through the GitHub App. Include size limits, limits per install, a daily total and a total storage cap well under 10 GB, so it can't run up a bill. Test it locally first.
3. **In the app:** the **Report a problem** and **Share an idea** forms, plus bold, underlined **Report this** links on errors. *Done:* `gui/reports.js`, `atelier/report_client.py` and `atelier/web/routes_reports.py`. Screenshots are pasted, dropped or chosen, scaled to 2,560 px and checked by their first bytes. The previewed ZIP is sent as one file. When the service can't be reached the form offers **Save as ZIP** and a pre-filled public GitHub issue with only the person's own words. Warning toasts carry **Report this**.
4. **My reports:** history, `/reply` messages and one toast for new answers. *Done:* Menu → **My reports…** lists what this PC sent, with status, replies and answers (text, and logs for problems), the experimental build link when a maintainer posts one, and **Export…/Import…** for the install ID and secrets. They live in `<data>/_preferences/reports/`, which Reset data leaves alone. Atelier checks once, eight seconds after launch, and shows one toast if anything is new.
5. **Automation:** error fingerprints, labels, the `agent-ready` workflow and a short bug-report skill (check for duplicates, reproduce, write a failing test, fix, reply to the reporter). *Done* in the service: fingerprints and `possible-duplicate`, `area:` labels, retention, the `/public` copy (off until `PUBLIC_REPO` is set). See [maintainers](reports/maintainers.md) and the [bug-report skill](reports/bug-report-skill.md).
6. **Project backups**, then feature switches and experimental builds. *Done:* `atelier/backups.py` (content-addressed store outside the data folder, settle/before-update/before-experiment/manual backups, size limit keeping each project's latest, low-disk stop, restore as a copy) with Settings → Export & tools → Project backups; `atelier/features.py` with Settings → Behaviour & motion → Try new features and `window.atelierFeature()`; `atelier/channel.py` and `.github/workflows/experiment.yml` for experimental builds (own data folder, port 8768, feed, 30-day expiry with copy-back). See [Experimental builds](EXPERIMENTAL_BUILDS.md).

## Goal
People report problems and share ideas inside Atelier, without an account. Maintainers get them as GitHub issues with enough evidence to act on. The person gets an answer back in the app. AI agents can work through the queue without anyone copying things out of chat.

```text
Atelier  ->  one small Cloudflare Worker  ->  issue in a private GitHub repo
                        |                              |
                        +-> R2 bucket                  +-> "accepted" label makes a
                            (logs, projects)               clean public issue
```

The app can't write to GitHub directly: any token shipped in it could be extracted. The Worker holds a GitHub App key instead. It needs one R2 bucket for files and ticket records. KV isn't needed. A pre-filled GitHub issue page or the saved ZIP is the fallback when the service is down. Adding `accepted` creates a public issue from a cleaned-up summary, without the attachments.

## What people see
- **Report a problem**: always visible in the main toolbar.
- **Share an idea**: next to it, quieter. No logs or projects are requested.
- Every error message gets a bold, underlined **Report this** link that opens the form with the error, current screen and job filled in.

The form:
1. What happened? (required)
2. What were you trying to do? (optional)
3. Screenshots: paste, drop or choose.
4. Name (optional, remembered).
5. Attachments, each with its own tick box, all optional: **Add logs from the last [ 3 ] days** (a number input, not a list), and **Add projects** (most recent ones, with sizes, ticked individually).
6. **See exactly what's sent** opens the files before sending.

Suggested wording: "Logs and projects make a fix much more likely. We remove your Windows username from logs, and only the Atelier team can open what you attach." There's no separate agreement. Nothing is attached unless the person ticks it.

## Privacy
- Always included, and shown in the form: Atelier version, install type, operating system version, graphics card, game build, Blender version and free disk space.
- Instead of the username or folder path: username length, whether it has spaces, whether it has accented or non-Latin characters, and the longest path in the failed job.
- Never sent: the AES key, `mr_config.json`, other apps' files or a full folder listing.
- Replace the home folder and username in logs before the preview, so people review what is really sent.
- Projects can contain the username too, such as in `.blend` files. Say so beside the project list.
- Reuse the project ZIP export, which already leaves out trash, unused images and saved looks.

## Identity without accounts
- Atelier creates a random ID on first use. The name is only a label.
- Each report gets its own secret, stored on that PC. The service keeps only a hash. Someone can copy a name, but can't read or reply to another person's report without its secret.
- Don't store IP addresses. Cloudflare can limit bursts by IP without us keeping them, and nothing depends on a stable IP, so VPN users aren't penalised.
- Keep this data separate from the config file, which **Reset data** clears. Offer an export, because losing it means losing access to old replies.

## Replies
**My reports** lists everything sent from that PC with a status: Sent, Looking into it, Need more from you, Fixed in 1.x.x, or Not planned.
- A maintainer comment starting with `/reply` goes to the person. Every other comment stays internal.
- Atelier checks on launch and shows one toast if there's something new.
- The person can answer or add files on the same report.

## AI agents
- Every issue uses the same layout: a short summary, then a JSON block with version, screen, error, job and attachment links.
- Each error gets a fingerprint (error type plus where it happened). Matching reports are linked automatically.
- Labels: `bug` or `idea`, area, `needs-info`, `accepted`, `agent-ready`.
- Only issues a maintainer marks `agent-ready` are picked up. The agent opens a draft pull request and a person merges.
- Treat report text and files as untrusted. Agents that read reports shouldn't hold release or signing keys. Open projects and `.blend` files only in a sandbox with scripts disabled.

## Project backups
For everyone, not only experimental builds. Settings: on or off, folder and maximum size in GB. Back up after a project changes and settles, before every Atelier update, and before an experimental build first opens a copy. Store identical files once. At the limit, remove the oldest first but keep the latest backup of each project. Stop and warn when the drive is nearly full. Restoring creates a copy. The default folder must be outside Atelier's data folder, because **Reset data** deletes that whole folder.

## Experimental builds
A separate app with separate projects: its own installer ID, folder, data folder, port and icon badge, running beside normal Atelier on copies of projects. The normal updater ignores GitHub pre-releases. For small interface ideas, prefer a feature switched off in normal Atelier that the person can turn on. Save separate builds for changes to projects, exports or native tools.

Flow: an accepted idea gets a branch `experiment/<issue>-<short-name>`; CI builds it, with signing keys never available to outside pull requests; the person gets a download link in **My reports**; each launch shows a toast, "You're trying an experimental Atelier: [idea]. Tell us what works and what you'd change.", with an **Add feedback** button; feedback goes to the same idea; the build updates from its own feed, expires after 30 days without an update, then offers to copy projects back.

## Limits
- Cloudflare's free plan accepts requests up to 100 MB. Start with a 90 MB limit and a clear message.
- Free Workers allow 100,000 requests a day.
