# Specialist method for Hero Audit

Use the bundled, reviewed capture scripts under [hero-audit](hero-audit/). They record evidence through Model Studio with a dedicated source-mode server. Resolve the exact checkout and set up the [development runtime](../../../../docs/DEVELOPMENT.md#recreate-the-environment), including Playwright, hardware WebGL and native tools configured with the permitted local game build. Start the documented [source browser runner](../../../../docs/DEVELOPMENT.md#run-from-source) on a loopback port and a dedicated data directory outside AppData. Use a development test-mods folder. Run one source instance and one browser per audit directory. Use the project venv Python (`.venv/Scripts/python.exe` on Windows, `.venv/bin/python` on Linux); `capture.py` and `checkpoint_capture.py` default `--channel` to `msedge` on Windows and `chromium` on Linux (override only when needed).

Run these from the repository root, using an absolute `AUDIT_DATA` already used to launch the audit server, a writable `REPORTS` destination and your actual loopback port. Read each helper's `--help` for the supported flags.

| Pass | Command | Evidence |
| --- | --- | --- |
| List costume and Colour IDs | `.venv/bin/python .agents/skills/atelier-mod-workflows/references/hero-audit/capture.py --url http://127.0.0.1:8767 --list --hero 1029` | The live catalogue IDs and forms. Write a JSON array of seven-digit IDs in review order, with Colour IDs beside their base costume. |
| Optional cold-cache prewarm | `.venv/bin/python .agents/skills/atelier-mod-workflows/references/hero-audit/prewarm_lobby.py --repo . --data-dir AUDIT_DATA --manifest COSTUME_IDS.json` | Lobby cache preparation. The capture still checks every requested form through Model Studio. |
| Resumable capture | `.venv/bin/python .agents/skills/atelier-mod-workflows/references/hero-audit/checkpoint_capture.py --url http://127.0.0.1:8767 --manifest COSTUME_IDS.json --out REPORTS --repo .` | Gameplay and Lobby front/back renders, source revision, timings, exact surface slots, pose, attachments, authored swatches and console issues. Lobby discovery is enabled by default (pass `--no-lobby` for gameplay-only passes). Add `--art-dir` for seven-digit reference files when available. |
| Targeted retake | `.venv/bin/python .agents/skills/atelier-mod-workflows/references/hero-audit/checkpoint_capture.py --url http://127.0.0.1:8767 --skin COSTUME_ID --repo . --out RETAKES` | Keep lighting, pose (default Studio at 0.4) and requested form/ability settings consistent. Use a separate retake directory so the new checkpoints can feed the contact sheet. |
| Contact sheets | `.venv/bin/python .agents/skills/atelier-mod-workflows/references/hero-audit/parity_sheets.py REPORTS --after RETAKES` | Review per-hero sheets. Omit `--after` for the first pass. Only a retake carrying a review verdict can replace its matching baseline form. |

Each Colour ID uses its own costume chooser entry. Inspect the body, rig and idle before changing material values. Review front and back against the exact costume's artwork. Check held props, attachments, alternate bodies, capes, eyes, transparency and persistent effects on each relevant form. Capture ability layers or PBR separately when requested. `checkpoint_capture.py` reads authored swatches concurrently by default; with `capture.py`, pass `--swatches` and `--lobby` explicitly when needed, retain original linear values and mark uncertain bindings as unknown.

For each captured form, populate `review.<form>` in `checkpoint.json` using verdicts `matched`, `difference`, or `not verified`:

```json
"review": {
  "gameplay": {
    "shape": "matched",
    "equipment": "matched",
    "materials": "difference",
    "pose": "matched",
    "notes": "Describe the specific difference or unavailable reference."
  }
}
```

Keep unavailable art, forms and abilities explicit. Resume with the same report directory and settings. Deliver the gallery, coverage counts, per-form verdicts, source revision and the observed runtime. The helpers require the real local catalogue for a live verdict. Fixture and command-availability checks cover only what they exercise.
