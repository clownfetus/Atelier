# Licensing, provenance and compliance

Atelier uses the [GNU GPL v3](../LICENSE) with a [section 7(b) attribution requirement](../ATTRIBUTION.md) for marked original code. This guide explains the distribution and review process.

## Redistributing Atelier or a derivative

Where the GPL applies, follow the actual licence, including Sections 4–6: preserve required notices, mark modified versions as required, provide a copy of the licence, license covered modified works on the required terms, and provide corresponding source by a method permitted by Section 6 when conveying object code. Keep separately licensed third-party material under its applicable terms. A distinct name or UI does not remove these obligations.

Private use/modification and independent implementations are not automatically violations. The GPL does not require public promotion of Atelier, ban competition or prohibit compliant forks.

## Release checklist

Before distributing official binaries, review the following alongside [PACKAGING.md](PACKAGING.md):

- Ensure the exact source commit and corresponding source, including relevant build and installation scripts, are available by a method allowed by GPL Section 6.
- Preserve the GPL text, applicable notices, modification notices, and third-party licence texts. Confirm that all original credits and provenance are accurate.
- Verify the contents of Windows installers, portable ZIPs, Linux AppImages and update archives, not only the Git checkout. Ensure project notices are available in distributed builds (including Settings > About) and accessible alongside the release.
- Review native tool and vendor provenance, source availability, distribution permissions and bundled asset permissions. Pay particular attention to material staged outside Git: exclude it from distribution unless its permissions and any applicable source obligations have been resolved.
- Record the reviewed source SHA, artifact checksums and the evidence of source availability with release verification.

This checklist is not a completed audit. Existing packaging documentation and toolchain manifests remain the authoritative descriptions of build inputs; validate the actual output.

## Reporting a possible licence issue

1. Ask privately for clarification. Similar features, visual design, timing and silence are not proof of copying.
2. Record public evidence: URLs, dated releases, source commit IDs, hashes, and the exact suspected overlapping material. Obtain copies lawfully; distinguish original Atelier work from shared dependencies and game assets.
3. Identify the affected rights holders and whether any relevant material has actually been conveyed under non-compliant terms. Review the applicable version of the licence and any separate permissions.
4. Contact the distributor privately with specific, supported findings and a practical remedy (for example, restoring required notices, providing corresponding source or ceasing non-compliant distribution). Give a reasonable opportunity to respond; consult GPL Section 8 for termination and reinstatement conditions.
5. If substantiated non-compliance persists, the relevant rights holder or authorised representative should consider legal advice before escalation. Avoid speculative public accusations or filing a takedown without authority and evidence.

Maintain sensitive evidence privately; record outcomes without exposing unnecessary personal information.

## Preserving credit when reusing code

The [additional term](../ATTRIBUTION.md) under [GPLv3 section 7(b)](https://www.gnu.org/licenses/gpl-3.0.html#section7) applies to original Atelier code in files carrying the attribution pointer. The project maintainers confirmed authorisation from the copyright holders for that material. The term takes effect with the first distribution of the marked source and builds made from it. Earlier copies retain the terms under which they were distributed.

When conveying covered code, including in a fork or another application, keep this credit in the material or in the Appropriate Legal Notices displayed by the work containing it.

> Atelier — Noobmaster, Clownfetus, Tendo and contributors

Keep the source pointers and supply the term with redistributed source. When distributing binaries, include `licenses/ATTRIBUTION.md` and keep the credit accessible. Atelier also displays it under Settings → About. Using a different product name does not remove attribution obligations. The term does not require a particular screen, advertising or public credit for private use.

The requirement covers only original Atelier portions. Keep upstream licences and attribution in mixed files. Do not apply the term to third-party components or game assets. See [project notices](../NOTICE.md), [contribution guidance](../CONTRIBUTING.md) and [brand guidance](../TRADEMARKS.md).
