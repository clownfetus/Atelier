# Scoped browser accessibility audit

[Deque axe-core](https://github.com/dequelabs/axe-core) is pinned by version and
integrity in `package-lock.json`. Its [MPL-2.0 licence](axe-core.LICENSE) applies
to the dependency, which is only loaded into browser test pages. It is not a
runtime dependency and is not included in packaged Atelier.

From the repository root, using the existing browser-test environment:

```sh
npm ci --prefix tests/a11y --ignore-scripts
python tests/browser_smoke.py --a11y-only --report-dir reports/a11y
```

The harness opens the Assembly material inspector and Review mod in synthetic
projects, and runs WCAG-tagged automated checks in light and dark themes. It
writes a JSON file per state and theme with rule IDs, impacted selectors and
suggested follow-up. A violation makes the command exit non-zero; entries under
`manualReview` require human inspection. Report fixture and browser separately
from packaged-app or full-app coverage. Automated results do not replace
keyboard, zoom, contrast over images, reduced-motion or assistive-technology QA.
