# Licensing, provenance and compliance

Atelier's goal is open-source code, clear attribution and an identifiable official project. The [GPL v3](../LICENSE) remains unchanged. This guide records a review process and a proposal; it is not an additional licence.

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

## GPL Section 7 — proposal for future review (not in force)

Section 7 allows certain narrowly defined additional terms on material for which the person adding them has appropriate copyright permission. Paragraphs (b), (c) and (e) may be relevant to reasonable notices and attributions, misrepresentation of origin, reasonable marking of modified versions, and declining to grant trademark rights.

For original material whose rights have been verified, the maintainers may consider a narrowly scoped term along these lines, subject to legal and contributor review:

> Preserve the specified reasonable author attributions and legal notices for the identified material. Do not misrepresent its origin; mark modified versions reasonably as distinct from the original. No rights under trademark law to the identified Atelier marks are granted by this software licence.

This is example wording only. It does not apply to any file, grant or withhold any rights, amend the GPL, or create a mandatory About-page credit. Do not publish it as an operative condition until the following are resolved:

- Identify the exact original files, attribution notices and marks covered; verify ownership, existing permissions and third-party terms. A repository owner is not automatically the rights holder for every contribution.
- Obtain explicit permission from the relevant copyright holders to add terms to their material; establish the applicable rights in branding.
- Have the final wording and scope reviewed for GPL compatibility and relevant law. Avoid extra restrictions on lawful reuse, redistribution, competition or modification.
- If adopted, record the approved wording and scope separately, and place the required statement or pointer in each relevant source file as Section 7 requires. Preserve existing notices and the unmodified GPL text.
- Document the effective version and review release packaging. Do not claim the new terms retroactively bind previously distributed copies.

Until this process is complete, the existing GPL and applicable third-party licences govern. [NOTICE.md](../NOTICE.md) and [TRADEMARKS.md](../TRADEMARKS.md) provide non-binding attribution and identity guidance.

References: [GNU GPL v3](https://www.gnu.org/licenses/gpl-3.0.html), [GNU GPL FAQ](https://www.gnu.org/licenses/gpl-faq.html).
