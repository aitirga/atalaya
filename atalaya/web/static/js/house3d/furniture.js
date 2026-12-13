// The plan's furniture, each piece drawn as what it is: a sofa with its cushions, a bed made up, a
// wardrobe cut open like the walls so its clothes show from above. White and quiet, so the lamps and
// the air conditioners stay what the eye goes to.
//
// Every builder works in the piece's own frame: its front faces +z, its width runs along x, its depth
// along z, and the origin is the middle of its footprint on the floor. Sizes are in metres.

import * as T from "../../vendor/three/three-casa.js";

const FACING = { north: Math.PI, south: 0, east: Math.PI / 2, west: -Math.PI / 2 };

export const FURNITURE_PALETTE = {
  light: {
    body: "#f4f1ec", top: "#fbfaf7", seam: "#d9d4cb", wood: "#e2cfb3", fabric: "#e9e1d4", cushion: "#ddd2c0",
    linen: "#fbfaf6", duvet: "#e6dccb", dark: "#3a3f4a", green: "#9fb88e", greenDeep: "#7e9c72", pot: "#ece7df",
    basin: "#dde7ec", rug: "#ebe4d8", cut: "#cfc9bf",
    clothes: ["#c9d0da", "#d9cbb8", "#b9c7b6", "#e2d9cb", "#a9b6c8", "#d8c3bd"],
    accents: ["#d9a47e", "#c9b48f"],
  },
  dark: {
    body: "#5a6070", top: "#646b7c", seam: "#4a505e", wood: "#6d6556", fabric: "#686670", cushion: "#5f5d66",
    linen: "#727887", duvet: "#676575", dark: "#1d2129", green: "#55704d", greenDeep: "#425a3c", pot: "#5d6271",
    basin: "#53606c", rug: "#4f5463", cut: "#3b404c",
    clothes: ["#5d6678", "#6c6457", "#56655a", "#6e6a62", "#56607a", "#6b5c5a"],
    accents: ["#7f6150", "#73684f"],
  },
};

/** Makes the shared materials once; `setTheme` recolours them in place. */
export function furnitureMaterials(keep) {
  const make = (roughness = 0.8) => keep(new T.MeshStandardMaterial({ roughness }));
  const mats = {
    body: make(0.75), top: make(0.6), seam: make(0.8), wood: make(0.55), fabric: make(0.95), cushion: make(0.95),
    linen: make(0.95), duvet: make(0.95), dark: make(0.45), green: make(0.8), greenDeep: make(0.8), pot: make(0.7),
    basin: make(0.25), rug: make(1), cut: make(0.85),
    clothes: Array.from({ length: 6 }, () => make(0.95)),
    accents: Array.from({ length: 2 }, () => make(0.95)),
  };
  mats.setTheme = (isDark) => {
    const palette = FURNITURE_PALETTE[isDark ? "dark" : "light"];
    for (const [name, value] of Object.entries(palette)) {
      if (Array.isArray(value)) value.forEach((color, index) => mats[name][index].color.set(color));
      else mats[name].color.set(value);
    }
  };
  return mats;
}

/**
 * Builds one piece. `kit` lends the shared materials, geometries and the walls' cut height; what comes
 * back is a group already placed and turned, to add to the house.
 */
export function buildPiece(spec, kit) {
  const { cell } = kit;
  const w = spec.w * cell;
  const d = spec.d * cell;
  const group = new T.Group();
  const make = BUILDERS[spec.kind] || BUILDERS.box;
  make(group, { w, d, h: spec.h, n: spec.n, sink: spec.sink, hob: spec.hob, cell }, partsOf(kit, group));
  group.position.set(kit.x, spec.y || 0, kit.z);
  group.rotation.y = FACING[spec.facing || "south"] ?? 0;
  group.traverse((object) => {
    if (!object.isMesh) return;
    object.castShadow = object.userData.shadow !== false;
    object.receiveShadow = true;
  });
  return group;
}

/** The drawing tools a builder gets: boxes and cylinders anchored at their base, in the piece's frame. */
function partsOf(kit, group) {
  const { mats, unit, cylinder, rounded, cut } = kit;
  const box = (mat, x, y, z, sx, sy, sz, parent = group) => {
    const mesh = new T.Mesh(unit, mat);
    mesh.scale.set(sx, sy, sz);
    mesh.position.set(x, y + sy / 2, z);
    parent.add(mesh);
    return mesh;
  };
  const soft = (mat, x, y, z, sx, sy, sz, radius = 0.04, parent = group) => {
    const mesh = new T.Mesh(rounded(sx, sy, sz, radius), mat);
    mesh.position.set(x, y + sy / 2, z);
    parent.add(mesh);
    return mesh;
  };
  const cyl = (mat, x, y, z, radius, height, top = radius, parent = group) => {
    // The shared cylinders are 1 across and 1 tall; a tapered one keeps its top's share of the bottom.
    const mesh = new T.Mesh(top === radius ? cylinder : kit.taper(top / radius), mat);
    mesh.scale.set(radius * 2, height, radius * 2);
    mesh.position.set(x, y + height / 2, z);
    parent.add(mesh);
    return mesh;
  };
  /** An ellipsoid `sx` by `sy` by `sz`, sitting on `y`. */
  const ball = (mat, x, y, z, sx, sy, sz, parent = group) => {
    const mesh = new T.Mesh(kit.sphere, mat);
    mesh.scale.set(sx, sy, sz);
    mesh.position.set(x, y + sy / 2, z);
    parent.add(mesh);
    return mesh;
  };
  /** A bar from one point to another, for legs that lean and lamp arms. */
  const rod = (mat, from, to, thick = 0.025, parent = group) => {
    const a = new T.Vector3(...from);
    const b = new T.Vector3(...to);
    const mesh = new T.Mesh(unit, mat);
    mesh.scale.set(thick, thick, a.distanceTo(b));
    mesh.position.copy(a).add(b).multiplyScalar(0.5);
    mesh.lookAt(b); // the piece is still at the origin while it is built
    parent.add(mesh);
    return mesh;
  };
  /** How tall a piece may be drawn: tall ones are cut where the walls are, and show the cut. */
  const clip = (height) => Math.min(height, cut - 0.03);
  const cutTop = (height, x, z, sx, sz, parent = group) => {
    if (height < cut - 0.03) return;
    box(mats.cut, x, clip(height), z, sx, 0.012, sz, parent);
  };
  return { mats, box, soft, cyl, ball, rod, clip, cutTop };
}

const BUILDERS = {
  sofa(g, { w, d, n }, { mats, box, soft }) {
    const arm = Math.min(0.22, w * 0.08);
    const back = Math.min(0.24, d * 0.26);
    const inner = w - arm * 2;
    for (const x of [-w / 2 + 0.08, w / 2 - 0.08]) for (const z of [-d / 2 + 0.08, d / 2 - 0.08]) box(mats.dark, x, 0, z, 0.04, 0.07, 0.04);
    soft(mats.fabric, 0, 0.07, 0, w, 0.2, d, 0.05);
    for (const side of [-1, 1]) soft(mats.fabric, side * (w / 2 - arm / 2), 0.07, 0, arm, 0.55, d, 0.07);
    soft(mats.fabric, 0, 0.07, -d / 2 + back / 2, inner + 0.02, 0.74, back, 0.07);
    const seats = n || (inner > 2.2 ? 3 : 2);
    const seatW = inner / seats;
    const seatD = d - back - 0.02;
    for (let i = 0; i < seats; i++) {
      const x = -inner / 2 + seatW * (i + 0.5);
      soft(mats.cushion, x, 0.27, -d / 2 + back + seatD / 2, seatW - 0.025, 0.15, seatD, 0.06);
      const pillow = soft(mats.cushion, x, 0.41, -d / 2 + back + 0.08, seatW - 0.07, 0.42, 0.15, 0.07);
      pillow.rotation.x = -0.18;
    }
    // Two throw cushions in the corners.
    for (const [index, side] of [-1, 1].entries()) {
      const pillow = soft(mats.accents[index], side * (inner / 2 - 0.22), 0.42, -d / 2 + back + 0.2, 0.36, 0.34, 0.12, 0.05);
      pillow.rotation.set(-0.3, side * 0.35, side * -0.12);
    }
  },

  bed(g, { w, d }, { mats, box, soft }) {
    // The foot faces the front; the headboard stands at the back.
    box(mats.body, 0, 0.04, 0, w, 0.28, d);
    box(mats.seam, 0, 0, 0, w - 0.1, 0.04, d - 0.1);
    soft(mats.linen, 0, 0.32, 0, w - 0.05, 0.17, d - 0.05, 0.06);
    const cover = d * 0.66;
    soft(mats.duvet, 0, 0.36, d / 2 - cover / 2 + 0.01, w + 0.02, 0.15, cover, 0.07);
    soft(mats.top, 0, 0.5, d / 2 - cover + 0.08, w + 0.02, 0.02, 0.16, 0.01);
    const pillows = w > 1.2 ? [-w / 4, w / 4] : [0];
    for (const x of pillows) soft(mats.linen, x, 0.48, -d / 2 + 0.3, Math.min(0.7, w / pillows.length - 0.12), 0.13, 0.36, 0.06);
    box(mats.body, 0, 0, -d / 2 - 0.04, w + 0.24, 0.98, 0.07);
    box(mats.seam, 0, 0.62, -d / 2 - 0.002, w + 0.2, 0.012, 0.01);
  },

  wardrobe(g, { w, d, h = 2.2, n }, { mats, box, clip, cutTop }) {
    // An open wardrobe, cut at the height of the walls: in each bay the clothes hang from a rail over
    // baskets or drawers, seen from the room and from above.
    const top = clip(h);
    const bays = n || Math.max(1, Math.round(w / 1.4));
    const side = 0.03;
    box(mats.body, 0, 0, -d / 2 + 0.01, w, top, 0.02);
    box(mats.body, 0, 0, 0, w, 0.05, d);
    for (let i = 0; i <= bays; i++) {
      const x = Math.max(-w / 2 + side / 2, Math.min(w / 2 - side / 2, -w / 2 + (w * i) / bays));
      box(mats.body, x, 0, 0, side, top, d);
      cutTop(h, x, 0, side, d);
    }
    cutTop(h, 0, -d / 2 + 0.01, w, 0.02);
    const bayW = w / bays;
    const rail = top - 0.1;
    const hem = 0.3; // over the baskets
    for (let i = 0; i < bays; i++) {
      const cx = -w / 2 + bayW * (i + 0.5);
      const inner = bayW - side - 0.04;
      box(mats.dark, cx, rail, -0.02, inner, 0.016, 0.016);
      // Shirts and coats on hangers, a little apart, longer in the middle bay.
      const count = Math.max(4, Math.floor(inner / 0.075));
      for (let k = 0; k < count; k++) {
        const x = cx - inner / 2 + 0.04 + (k * (inner - 0.08)) / Math.max(1, count - 1);
        const long = i === Math.floor(bays / 2) && k % 3 !== 0;
        const length = Math.min(rail - hem + (long ? 0.18 : 0), 0.4 + ((k * 37 + i * 11) % 5) * 0.045 + (long ? 0.15 : 0));
        const cloth = box(mats.clothes[(k * 5 + i * 3) % mats.clothes.length], x, rail - 0.02 - length, -0.02, 0.045, length, d * 0.72);
        cloth.rotation.y = ((k % 3) - 1) * 0.06;
        cloth.userData.shadow = false;
        box(mats.dark, x, rail - 0.02, -0.02, 0.006, 0.035, 0.006);
      }
      // Below: drawers in the last bay, wire baskets of folded clothes in the others.
      if (i === bays - 1 && bays > 1) {
        for (let k = 0; k < 2; k++) {
          box(mats.top, cx, 0.06 + k * 0.12, d / 2 - 0.02, inner, 0.11, 0.02);
          box(mats.seam, cx, 0.13 + k * 0.12, d / 2 + 0.002, 0.16, 0.014, 0.014);
        }
      } else {
        box(mats.seam, cx, 0.07, 0.02, inner - 0.04, 0.16, d - 0.14);
        box(mats.clothes[(i * 2 + 1) % mats.clothes.length], cx, 0.12, 0.02, inner - 0.14, 0.12, d - 0.26);
      }
    }
  },

  table(g, { w, d, h = 0.75 }, { mats, box }) {
    box(mats.wood, 0, h - 0.035, 0, w, 0.035, d);
    for (const x of [-w / 2 + 0.06, w / 2 - 0.06]) for (const z of [-d / 2 + 0.06, d / 2 - 0.06]) box(mats.body, x, 0, z, 0.04, h - 0.035, 0.04);
  },

  round_table(g, { w, h = 0.75, n = 4 }, parts) {
    const { mats, cyl, box } = parts;
    cyl(mats.wood, 0, h - 0.035, 0, w / 2, 0.035);
    cyl(mats.body, 0, 0, 0, 0.04, h - 0.035);
    box(mats.body, 0, 0, 0, w * 0.5, 0.03, 0.06);
    box(mats.body, 0, 0, 0, 0.06, 0.03, w * 0.5);
    for (let i = 0; i < n; i++) {
      const angle = (i / n) * Math.PI * 2 + Math.PI / 4;
      const seat = new T.Group();
      seat.position.set(Math.sin(angle) * (w / 2 + 0.08), 0, Math.cos(angle) * (w / 2 + 0.08));
      seat.rotation.y = angle + Math.PI; // facing the table
      g.add(seat);
      chair(seat, parts);
    }
  },

  desk(g, { w, d, h = 0.75, n = 1 }, { mats, box }) {
    box(mats.top, 0, h - 0.03, 0, w, 0.03, d);
    for (const x of [-w / 2 + 0.04, w / 2 - 0.04]) box(mats.body, x, 0, 0, 0.035, h - 0.03, d - 0.08);
    // The screens at the back, the keyboard in front of them.
    for (let i = 0; i < n; i++) {
      const x = (i - (n - 1) / 2) * 0.66;
      box(mats.dark, x, h, -d / 2 + 0.12, 0.18, 0.012, 0.12);
      box(mats.dark, x, h, -d / 2 + 0.12, 0.03, 0.12, 0.03);
      box(mats.dark, x, h + 0.1, -d / 2 + 0.12, 0.58, 0.34, 0.025);
    }
    box(mats.seam, 0, h, -d / 2 + 0.38, 0.42, 0.012, 0.13);
  },

  chair(g, size, parts) {
    chair(g, parts);
  },

  counter(g, { w, d, h = 0.9, sink, hob, cell }, { mats, box, cyl }) {
    box(mats.seam, 0, 0, -0.03, w, 0.1, d - 0.06);
    box(mats.body, 0, 0.1, 0, w, h - 0.14, d);
    box(mats.wood, 0, h - 0.04, 0.01, w + 0.01, 0.04, d + 0.02);
    const doors = Math.max(1, Math.round(w / 0.6));
    for (let i = 0; i < doors; i++) {
      const x = -w / 2 + (w * (i + 0.5)) / doors;
      box(mats.top, x, 0.13, d / 2 + 0.002, w / doors - 0.02, h - 0.2, 0.012);
      box(mats.dark, x, h - 0.17, d / 2 + 0.012, 0.1, 0.016, 0.014);
    }
    if (sink != null) {
      const x = sink * cell;
      box(mats.basin, x, h - 0.005, 0.02, 0.5, 0.008, d * 0.6);
      cyl(mats.seam, x, h, -d / 2 + 0.08, 0.018, 0.26);
      box(mats.seam, x, h + 0.24, -d / 2 + 0.15, 0.025, 0.025, 0.16);
    }
    if (hob != null) box(mats.dark, hob * cell, h - 0.002, 0.02, 0.6, 0.008, d * 0.72);
  },

  fridge(g, { w, d, h = 1.85 }, { mats, box, clip, cutTop }) {
    const top = clip(h);
    box(mats.body, 0, 0, 0, w, top, d);
    cutTop(h, 0, 0, w, d);
    const split = Math.min(top - 0.08, h * 0.38);
    box(mats.seam, 0, split, d / 2 + 0.001, w - 0.02, 0.012, 0.01);
    for (const y of [split - 0.32, split + 0.06]) box(mats.seam, w / 2 - 0.08, y, d / 2 + 0.012, 0.025, Math.min(0.26, top - y - 0.04), 0.025);
  },

  cabinet(g, { w, d, h = 0.9, n }, { mats, box, clip, cutTop }) {
    const top = clip(h);
    box(mats.body, 0, 0, 0, w, top, d);
    if (h < 0.99) box(mats.top, 0, top, 0, w + 0.01, 0.015, d + 0.01);
    else cutTop(h, 0, 0, w, d);
    const doors = n || Math.max(1, Math.round(w / 0.55));
    for (let i = 1; i < doors; i++) box(mats.seam, -w / 2 + (w * i) / doors, 0.03, d / 2 + 0.001, 0.008, top - 0.06, 0.01);
    for (let i = 0; i < doors; i++) box(mats.seam, -w / 2 + (w * (i + 0.5)) / doors, top - 0.14, d / 2 + 0.008, 0.1, 0.014, 0.014);
  },

  shelf(g, { w, d, h = 1.5, n }, { mats, box, clip, cutTop }) {
    const top = clip(h);
    const columns = n || Math.max(1, Math.round(w / 0.42));
    const rows = Math.max(1, Math.round(top / 0.36));
    for (let i = 0; i <= columns; i++) {
      const x = -w / 2 + (w * i) / columns;
      box(mats.body, Math.max(-w / 2 + 0.015, Math.min(w / 2 - 0.015, x)), 0, 0, 0.03, top, d);
    }
    cutTop(h, 0, 0, w, d);
    for (let r = 0; r <= rows; r++) box(mats.body, 0, Math.min(top - 0.02, (top * r) / rows), 0, w, 0.02, d);
    // A few rows of books and boxes, in the clothes' quiet colours.
    const cellW = w / columns;
    for (let r = 0; r < rows; r++) {
      for (let c = 0; c < columns; c++) {
        if ((r + c) % 3 === 2) continue;
        const x0 = -w / 2 + c * cellW + 0.04;
        const y0 = (top * r) / rows + 0.02;
        const height = top / rows - 0.06;
        if ((r * 3 + c) % 4 === 0) {
          box(mats.top, x0 + cellW / 2 - 0.04, y0, 0, cellW - 0.08, height * 0.85, d - 0.06);
          continue;
        }
        for (let k = 0; x0 + k * 0.045 < x0 + cellW - 0.12; k++) {
          box(mats.clothes[(k + r * 2 + c) % mats.clothes.length], x0 + k * 0.045, y0, 0, 0.035, height * (0.7 + ((k * 7) % 3) * 0.1), d * 0.7);
        }
      }
    }
  },

  drawers(g, { w, d, h = 0.6, n = 3 }, { mats, box }) {
    box(mats.body, 0, 0.03, 0, w, h - 0.03, d);
    box(mats.top, 0, h, 0, w + 0.01, 0.015, d + 0.01);
    for (let i = 1; i < n; i++) box(mats.seam, 0, 0.03 + ((h - 0.03) * i) / n, d / 2 + 0.001, w - 0.02, 0.008, 0.01);
    for (let i = 0; i < n; i++) box(mats.seam, 0, 0.03 + ((h - 0.03) * (i + 0.6)) / n, d / 2 + 0.008, Math.min(0.12, w * 0.4), 0.014, 0.014);
  },

  tv_unit(g, { w, d, h = 0.42 }, { mats, box }) {
    // Hung on the wall, off the floor.
    const lift = 0.22;
    box(mats.body, 0, lift, 0, w, h, d);
    box(mats.top, 0, lift + h, 0, w + 0.01, 0.012, d + 0.01);
    const doors = Math.max(1, Math.round(w / 0.8));
    for (let i = 1; i < doors; i++) box(mats.seam, -w / 2 + (w * i) / doors, lift + 0.02, d / 2 + 0.001, 0.008, h - 0.04, 0.01);
  },

  bath(g, { w, d, h = 0.56 }, { mats, box, soft }) {
    soft(mats.body, 0, 0, 0, w, h, d, 0.06);
    soft(mats.basin, 0.04, h - 0.03, 0, w - 0.22, 0.04, d - 0.18, 0.08);
    box(mats.seam, -w / 2 + 0.08, h, 0, 0.04, 0.1, 0.04);
  },

  toilet(g, { w, d }, { mats, box, soft, cyl }) {
    soft(mats.body, 0, 0.36, -d / 2 + 0.09, w * 0.9, 0.34, 0.18, 0.04);
    cyl(mats.body, 0, 0, 0.04, Math.min(w, d) * 0.32, 0.36, Math.min(w, d) * 0.38);
    soft(mats.top, 0, 0.36, 0.06, w * 0.82, 0.04, d * 0.62, 0.08);
  },

  vanity(g, { w, d, h = 0.82 }, { mats, box, soft, cyl }) {
    box(mats.wood, 0, 0.2, 0, w, h - 0.28, d - 0.04);
    soft(mats.body, 0, h - 0.08, 0, w + 0.02, 0.08, d, 0.03);
    soft(mats.basin, 0, h - 0.01, 0.03, w * 0.62, 0.02, d * 0.6, 0.06);
    cyl(mats.seam, 0, h, -d / 2 + 0.07, 0.016, 0.16);
  },

  washer(g, { w, d, h = 0.85 }, { mats, box, cyl }) {
    box(mats.body, 0, 0, 0, w, h, d);
    box(mats.seam, 0, h - 0.1, d / 2 + 0.002, w - 0.06, 0.07, 0.01);
    const door = cyl(mats.dark, 0, -0.01, 0, w * 0.28, 0.02);
    door.rotation.x = Math.PI / 2;
    door.position.set(0, h * 0.42, d / 2 + 0.01);
  },

  plant(g, { w, h = 0.8 }, { mats, cyl, rod, ball }) {
    // A pot and its foliage: a tall plant gets stems and a crown of leaves, a small one a tuft.
    const pot = Math.min(0.42, w * 0.62);
    cyl(mats.pot, 0, 0, 0, pot / 2, pot * 0.85, (pot / 2) * 0.8);
    const leaves = [mats.green, mats.greenDeep];
    const soil = pot * 0.85;
    if (h > 0.9) {
      const crown = Math.min(0.75, w * 1.1);
      for (let i = 0; i < 7; i++) {
        const angle = i * 2.4;
        const reach = (i % 3) * 0.08 + 0.06;
        const tip = [Math.cos(angle) * reach, soil + (h - soil) * (0.55 + (i % 4) * 0.13), Math.sin(angle) * reach];
        rod(mats.greenDeep, [0, soil, 0], tip, 0.018);
        ball(leaves[i % 2], tip[0], tip[1] - 0.05, tip[2], crown * 0.42, 0.22, crown * 0.28).rotation.y = angle;
      }
    } else {
      for (let i = 0; i < 5; i++) {
        const angle = i * 1.26;
        ball(leaves[i % 2], Math.cos(angle) * 0.05, soil - 0.02, Math.sin(angle) * 0.05, pot * 0.5, h - soil, pot * 0.28).rotation.set(Math.cos(angle) * 0.25, angle, Math.sin(angle) * 0.25);
      }
    }
  },

  rug(g, { w, d }, { mats, soft }) {
    const rug = soft(mats.rug, 0, 0.002, 0, w, 0.012, d, 0.005);
    rug.userData.shadow = false;
  },

  piano(g, { w, d, h = 0.78 }, { mats, box, rod }) {
    for (const x of [-w / 2 + 0.2, w / 2 - 0.2]) {
      for (const s of [-1, 1]) rod(mats.dark, [x, 0, s * 0.16], [x, h - 0.12, -s * 0.16], 0.03);
    }
    box(mats.body, 0, h - 0.12, 0, w, 0.12, d);
    box(mats.top, 0, h, d / 2 - 0.1, w - 0.06, 0.012, 0.16);
    for (let x = -w / 2 + 0.06; x < w / 2 - 0.06; x += 0.07) box(mats.dark, x, h + 0.004, d / 2 - 0.13, 0.016, 0.012, 0.08);
  },

  bench(g, { w, d, h = 0.45 }, { mats, box }) {
    box(mats.dark, 0, h - 0.04, 0, w, 0.04, d);
    for (const x of [-w / 2 + 0.04, w / 2 - 0.04]) for (const z of [-d / 2 + 0.04, d / 2 - 0.04]) box(mats.dark, x, 0, z, 0.03, h - 0.04, 0.03);
    box(mats.dark, 0, 0.12, 0, w - 0.06, 0.02, d - 0.06);
  },

  rack(g, { w, d, h = 1.1 }, { mats, box }) {
    for (const x of [-w / 2, w / 2]) for (const z of [-d / 2, d / 2]) box(mats.seam, x, 0, z, 0.02, h, 0.02);
    for (const y of [h * 0.35, h * 0.65, h - 0.02]) {
      for (let z = -d / 2; z <= d / 2 + 0.001; z += d / 5) box(mats.seam, 0, y, z, w, 0.012, 0.012);
    }
  },

  box(g, { w, d, h = 0.5 }, { mats, soft, clip }) {
    soft(mats.body, 0, 0, 0, w, clip(h), d, Math.min(0.06, w / 4, d / 4));
  },
};

/** A simple dining chair facing +z: four legs, a seat and a back. */
function chair(g, { mats, box }) {
  const spread = 0.19;
  for (const x of [-spread, spread]) for (const z of [-spread, spread]) box(mats.dark, x, 0, z, 0.03, z < 0 ? 0.86 : 0.44, 0.03, g);
  box(mats.top, 0, 0.44, 0, 0.44, 0.04, 0.44, g);
  box(mats.top, 0, 0.62, -spread, 0.42, 0.24, 0.03, g);
}
