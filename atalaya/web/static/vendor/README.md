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

`three/three-casa.js` is the part of [three.js](https://threejs.org) 0.186.0 that
the 3D model of the house uses (MIT License, © three.js authors, `three/LICENSE`):
the classes listed in `three/entry.js`, bundled and minified into one ES module.
It only loads when the Model tab is opened. To rebuild it, bundle `entry.js`
against the `three` npm package with any bundler (Vite's library mode:
`formats: ["es"]`, `minify: true`).

`exifr/lite.js` is the unmodified `dist/lite.esm.mjs` build of [exifr](https://github.com/MikeKovarik/exifr)
7.1.3, licensed under MIT (see `exifr/LICENSE`). It is loaded locally when importing
meal photos, to read the capture timestamp and GPS coordinates before re-encoding.

`leaflet/` contains the browser build (JS, CSS and images) of [Leaflet](https://leafletjs.com)
1.9.4 from the leaflet npm package, BSD-2-Clause (see leaflet/LICENSE).
