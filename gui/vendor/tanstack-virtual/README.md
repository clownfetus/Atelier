# TanStack Virtual Core

`virtual-core.js` bundles `@tanstack/virtual-core` 3.19.13 (MIT) for Atelier's
local browser client. The package has no runtime dependencies.

- Source: [npm tarball](https://registry.npmjs.org/@tanstack/virtual-core/-/virtual-core-3.19.13.tgz)
- Tarball integrity: `sha512-CyCvMm7m5JuvPW6eMPZkZBZk6diySrlUQNNRpQPiEnh2vakyghx82Hw3wW2THFUsl6xJ6uM4lSUaiA2T0oYW8w==`
- Bundle SHA-256: `9f65a75329c2236d3399f6a9ddd88d80ff16e159f28c3b4c30664902e3207350`

To regenerate the bundle, extract the tarball and run esbuild 0.25.12 from
inside its `package` directory:

```sh
esbuild dist/esm/index.js --bundle --format=iife --global-name=AtelierVirtualCore --platform=browser --target=es2020 --minify '--banner:js=/* @tanstack/virtual-core 3.19.13 (MIT). See LICENSE. */' --outfile=virtual-core.js
```
