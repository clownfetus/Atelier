# Specialist method for Hero Audit

For a reported defect, inspect the exact requested hero, costume, Colour ID and Gameplay/Lobby form. Expand only to affected shared assets or a useful control. A full sweep of selectable costumes and Colour IDs is for a requested full audit or new-hero release parity; do not order it for one attachment, material or pose report. Retake only affected forms and report coverage gaps.

Use the bundled, reviewed capture scripts under [hero-audit](hero-audit/). They record evidence through Model Studio with a dedicated source-mode server. Resolve the exact checkout and set up the [development runtime](../../../../docs/DEVELOPMENT.md#recreate-the-environment), including Playwright, hardware WebGL and native tools configured with the permitted local game build. Start the documented [source browser runner](../../../../docs/DEVELOPMENT.md#run-from-source) on a loopback port and a dedicated data directory outside AppData. Use a development test-mods folder. Run one source instance and one browser per audit directory. Use the project venv Python (`.venv/Scripts/python.exe` on Windows, `.venv/bin/python` on Linux); `capture.py` and `checkpoint_capture.py` default `--channel` to `msedge` on Windows and `chromium` on Linux (override only when needed).

Use the browser runner’s `-Automation` option or `tests/dev_server.py --automation` on Linux. In the capture terminal, set `ATELIER_DEV_SESSION` to the temporary file path printed by this server. Use that run’s exact `http://127.0.0.1:PORT` origin. Keep the private launch link and the session file out of evidence and reports.

Run these from the repository root, using an absolute `AUDIT_DATA` already used to launch the audit server, a writable `REPORTS` destination and your actual loopback port. Read each helper's `--help` for the supported flags.

| Pass | Command | Evidence |
| --- | --- | --- |
| List costume and Colour IDs | `.venv/bin/python .agents/skills/atelier-mod-workflows/references/hero-audit/capture.py --url http://127.0.0.1:8767 --list --hero 1029` | The live catalogue IDs and forms. Write a JSON array of seven-digit IDs in review order, with Colour IDs beside their base costume. |
| Optional cold-cache prewarm | `.venv/bin/python .agents/skills/atelier-mod-workflows/references/hero-audit/prewarm_lobby.py --repo . --data-dir AUDIT_DATA --manifest COSTUME_IDS.json` | Lobby cache preparation. The capture still checks every requested form through Model Studio. |
| Resumable capture | `.venv/bin/python .agents/skills/atelier-mod-workflows/references/hero-audit/checkpoint_capture.py --url http://127.0.0.1:8767 --manifest COSTUME_IDS.json --out REPORTS --repo .` | Gameplay and Lobby front/back renders, source revision, timings, exact surface slots, pose, attachments, authored swatches and console issues. Lobby discovery is enabled by default (pass `--no-lobby` for gameplay-only passes). Also saves the exact installed FullSkin reference when available. |
| Targeted retake | `.venv/bin/python .agents/skills/atelier-mod-workflows/references/hero-audit/checkpoint_capture.py --url http://127.0.0.1:8767 --skin COSTUME_ID --repo . --out RETAKES` | Keep lighting, pose (default Studio at 0.4) and requested form/ability settings consistent. Use a separate retake directory so the new checkpoints can feed the contact sheet. |
| Contact sheets | `.venv/bin/python .agents/skills/atelier-mod-workflows/references/hero-audit/parity_sheets.py REPORTS --after RETAKES` | Review per-hero sheets. Omit `--after` for the first pass. Only a retake carrying a review verdict can replace its matching baseline form. |

Each Colour ID uses its own costume chooser entry. Inspect the body, rig and idle before changing material values. Use the exact installed full-body render as the primary front appearance reference. The scripts fetch `/api/catalogue/fullskin/<seven-digit costume or Colour ID>` and record the source plus image SHA-256 in the checkpoint. Use the unframed route for audits; Atelier's UI can request a separately cached subject-framed preview to remove transparent canvas padding. The stock render is not proof of back detail, exact pose, animated equipment or alternate/Lobby forms. Mark unsupported comparisons `not verified` unless independent exact evidence covers that view or state. Check held props, attachments, alternate bodies, capes, eyes, transparency and persistent effects on each relevant form. Capture ability layers or PBR separately when requested. `checkpoint_capture.py` reads authored swatches concurrently by default; with `capture.py`, pass `--swatches` and `--lobby` explicitly when needed, retain original linear values and mark uncertain bindings as unknown.

When a costume has its own body but appears to be missing shared equipment, compare the stock actor's exact mesh references against **Body parts & weapons**. Check both the initial pose and manual selection. A separate ability mesh can be missing from the picker even when a version of the weapon is already part of the body; do not auto-equip a duplicate.

The capture probe fits each frozen pose to its own visible bounds and waits for a submitted frame. Compare shape and attachments across views. The framing can change with the pose, so pixel height alone cannot establish a scale difference. If the model changes or the WebGL context is lost during readback, retake the affected view.

For each captured form, populate `review.<form>` in `checkpoint.json` using verdicts `matched`, `difference`, or `not verified`:

```json
"review": {
  "gameplay": {
    "shape": "matched",
    "equipment": "matched",
    "materials": "difference",
    "pose": "not verified",
    "notes": "Describe the specific difference or unavailable reference."
  }
}
```

Never substitute a catalogue thumbnail, illustration or the base skin for a missing Colour ID. Missing FullSkin references show `not verified`. If you already have an exact image for that ID, `--reference-dir` can supply `<id>.webp`, `.png` or `.jpg` as a clearly labelled local fallback; it is not automatically treated as official.

Resume with the same report directory and settings for the same game build. Existing exact installed reference bytes are reused while their hash matches. Missing references and reports from the artwork-based workflow get another lookup without repeating completed viewport captures; changing the reference archives any earlier review verdicts under `prior_reference_reviews` so they can be checked again. Use `--refresh-reference` to check the mounted reference again on demand. After a game build change, use a new report directory to avoid comparing current art against older captures. Deliver the gallery, coverage counts, per-form verdicts, source revision and the observed runtime. The helpers require the real local catalogue for a live verdict. Fixture and command-availability checks cover only what they exercise.
