# Floating UI vendored browser modules

- `floating-ui-dom.js`: [@floating-ui/dom 1.7.4](https://registry.npmjs.org/@floating-ui/dom/-/dom-1.7.4.tgz), `package/dist/floating-ui.dom.browser.min.mjs`.
- `floating-ui-core.js`: [@floating-ui/core 1.7.3](https://registry.npmjs.org/@floating-ui/core/-/core-1.7.3.tgz), `package/dist/floating-ui.core.browser.min.mjs`.

The upstream browser builds already inline the utilities they use. The DOM
module's only edit is the bare core import rewritten to a local relative path.
Both are served with the app and never loaded from a CDN. See [MIT licence](LICENSE).
Upstream source: [Floating UI](https://github.com/floating-ui/floating-ui).

| Distributed file | SHA-256 |
| --- | --- |
| `floating-ui-core.js` | `5c0a32bf2838b22a389fb18f9927ff7b9e246f936b7f0225e7fe1683dfb3b93f` |
| `floating-ui-dom.js` | `fcd39b034c11cece1abebb4933713a6fc878cddc6463a598769f8cd88de15f03` |
