# Contributing to Atelier

Contributions to Atelier are welcome. Start with the [documentation index](docs/README.md), [development guide](docs/DEVELOPMENT.md#run-from-source) and [workflow checklist](docs/ATELIER_AGENT_WORKFLOW.md#patch-checklist). Keep changes focused and reviewable.

## Development workflow

1. Discuss substantial features or architectural changes before investing in implementation.
2. Create a task branch from the current `main`.
3. Preserve existing project formats and documented design and reliability constraints. Use British English for UI copy.
4. Add appropriate regression coverage, run the applicable checks and state any tests you could not run.
5. Open a pull request describing the change, its provenance and verification. Do not merge before maintainer review.

## Licensing and provenance

Atelier uses the [GNU GPL v3](LICENSE) with the [section 7(b) attribution term](ATTRIBUTION.md) for marked original code. Submit original Atelier code only if you have the right to contribute it on those terms. Identify any separate terms for third-party material.

Keep the attribution pointer in existing files. Add the following line using the language’s comment syntax in new original source files, after any required interpreter or encoding line.

```text
Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
```

- Preserve existing author, copyright and licence notices.
- Identify copied or adapted code, artwork, fonts, models, binaries and other material in the pull request. Include the upstream URL, version or commit, applicable licence and any relevant permission.
- Check compatibility before introducing third-party material; permission to view or download material does not necessarily permit redistribution.
- Keep confidential material, game files, credentials and user data out of the repository and review artefacts.
- Add relevant acknowledgements to [NOTICE.md](NOTICE.md), and update [CONTRIBUTORS.md](CONTRIBUTORS.md) if appropriate.

Contributors retain their copyrights. No copyright assignment or mandatory DCO sign-off is required.

## Review checklist

- [ ] I have described the change and verification.
- [ ] I have the right to contribute the material, and disclosed external sources and licences.
- [ ] I have preserved applicable notices and documented any new dependency or asset.
- [ ] I have not included game files, credentials or personal data.

For questions about attribution, branding or redistribution, see [docs/LICENSING.md](docs/LICENSING.md).
