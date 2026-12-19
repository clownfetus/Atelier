# Versioned Atelier release copy

[Documentation index](../README.md) · [Release preparation archive](../archive/README.md#release-preparation-and-announcements) · [Published releases](https://github.com/clownfetus/Atelier/releases)

Release notes and Discord copy are grouped under the exact application version.
Versions with notes alone are historical records, not complete packaging inputs.

## Candidate-bundle lookup

The [legacy candidate bundler](../../scripts/release_bundle.py) reads
`docs/releases/<version>/release-notes.md` and `docs/releases/<version>/discord.md`
together. If either grouped file exists, both must be there. Only checkouts
without either grouped file use the older `docs/release-<version>.md` and
`docs/discord-<version>.md` pair. The two layouts cannot be mixed; changing either
layout after commit invalidates the bundle.

The normal [Release Atelier workflow](../automatic-releases.md) uses the
[project changelog](../../CHANGELOG.md) rather than these candidate files. This
organisation does not change release triggers or require a Discord announcement.

## Historical files

- **0.4.0:** [Release notes](0.4.0/release-notes.md) (notes only)
- **0.4.1:** [Release notes](0.4.1/release-notes.md) (notes only)
- **1.0.0:** [Release notes](1.0.0/release-notes.md), [Discord copy](1.0.0/discord.md)
- **1.1.0:** [Release notes](1.1.0/release-notes.md), [Discord copy](1.1.0/discord.md)
- **1.1.1:** [Release notes](1.1.1/release-notes.md), [Discord copy](1.1.1/discord.md)
- **1.1.2:** [Release notes](1.1.2/release-notes.md), [Discord copy](1.1.2/discord.md)
- **1.1.3:** [Release notes](1.1.3/release-notes.md), [Discord copy](1.1.3/discord.md)
- **1.1.4:** [Release notes](1.1.4/release-notes.md) (notes only)
- **1.2.0:** [Release notes](1.2.0/release-notes.md), [Discord copy](1.2.0/discord.md)
