# Contributing to Atelier

Contributions to Atelier are welcome. Start with the [documentation index](docs/README.md), [development guide](docs/DEVELOPMENT.md#run-from-source) and [workflow checklist](docs/ATELIER_AGENT_WORKFLOW.md#patch-checklist). Keep changes focused and reviewable.

## Development workflow

1. Discuss substantial features or architectural changes before investing in implementation.
2. Create a task branch from the current `main`.
3. Preserve existing project formats and documented design and reliability constraints. Use British English for UI copy.
4. Add appropriate regression coverage, run the applicable checks and state any tests you could not run.
5. Open a pull request describing the change, its provenance and verification. Do not merge before maintainer review.

## Licensing and provenance

Atelier's GPL-covered code uses the [GNU GPL v3](LICENSE). By submitting an original contribution for inclusion in the GPL-covered project, you should intend for it to be distributed under the applicable project licence. Do not submit material unless you have the right to contribute it on those terms.

- Preserve existing author, copyright and licence notices.
- Identify copied or adapted code, artwork, fonts, models, binaries and other material in the pull request. Include the upstream URL, version or commit, applicable licence and any relevant permission.
- Check compatibility before introducing third-party material; permission to view or download material does not necessarily permit redistribution.
- Keep confidential material, game files, credentials and user data out of the repository and review artefacts.
- Add relevant acknowledgements to [NOTICE.md](NOTICE.md), and update [CONTRIBUTORS.md](CONTRIBUTORS.md) if appropriate.

This guidance does not introduce a contributor licence agreement, copyright assignment, mandatory DCO sign-off or additional binding GPL terms. Any such change requires separate maintainer review.

## Review checklist

- [ ] I have described the change and verification.
- [ ] I have the right to contribute the material, and disclosed external sources and licences.
- [ ] I have preserved applicable notices and documented any new dependency or asset.
- [ ] I have not included game files, credentials or personal data.

For questions about attribution, branding or redistribution, see [docs/LICENSING.md](docs/LICENSING.md).
