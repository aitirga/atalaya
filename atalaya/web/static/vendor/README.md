# Vendored libraries

`preact-htm.js` is `htm/preact/standalone.module.js` from the npm package
[htm](https://github.com/developit/htm) 3.1.1, unmodified. It bundles
[Preact](https://preactjs.com) and its hooks.

- htm: Apache License 2.0, © Google LLC
- Preact: MIT License, © Jason Miller

It is kept here, rather than loaded from a CDN, so the dashboard works on a home
network with no internet access.

`cristal-liquido/` is the liquid-glass navigation (iOS 26 style: refraction on the
edge, a sliding indicator, the open tab showing its name). It is a copy of the
author's `cristal-liquido` skill; update it from there with its `install.sh`
rather than editing it here. Atalaya's colours for it are in `css/app.css`.
