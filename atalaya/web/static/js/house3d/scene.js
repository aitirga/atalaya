// The house in 3D: a cut-away model of the floor plan whose lamps, air conditioners, TV and
// blinds follow Home Assistant live, lit by the real sun (or the night) from where it is.
//
// Plain three.js, no framework: views/house.js mounts it on a canvas and feeds it the states.
// Coordinates come in plan cells (floorplan.py) and are turned into metres here.

import * as T from "../../vendor/three/three-casa.js";
import { buildPiece, furnitureMaterials } from "./furniture.js";
import { heatHex } from "./heat.js";
import { DOOR_HEAD, OPEN_AIR, WINDOW_HEAD, WINDOW_SILL, sunOpenings } from "./openings.js";

const WALL = 1.05; // the cut height of the walls: low enough to look into every room
const SILL = 0.38;
const LAMP_FLOAT = WALL + 0.32; // ceiling lights float over the cut walls
// The house as the sun meets it, whole: the model is cut low to look in, but the sun only comes in
// where the real house lets it, through its windows and glass doors, under its ceilings.
const CEILING = 2.5;
const BEAM_GLOW = 0.034; // how much each sheet of a sunbeam adds to what is behind it
const WALLISH = new Set(["#", "W", "G", "=", "+", "D"]);
const SOLID = new Set(["#", "W", "G", "="]);

const PALETTE = {
  light: {
    wall: "#f6f3ee",
    cap: "#59606f",
    glass: "#a9d2f5",
    furniture: "#ece5da",
    furnitureTop: "#f7f3ec",
    floors: { wood: "#e3d2b8", tile: "#e6e7e3", terracotta: "#dba586", stone: "#d8d4cc", deck: "#c19f78", grass: "#afc897" },
    door: "#b48a5c",
  },
  dark: {
    wall: "#4b5263",
    cap: "#161a24",
    glass: "#7fb1e6",
    furniture: "#3d4352",
    furnitureTop: "#474e5f",
    floors: { wood: "#3b342c", tile: "#30343b", terracotta: "#4b3326", stone: "#38383a", deck: "#3f3427", grass: "#2c3b29" },
    door: "#6b5238",
  },
};

const clamp01 = (value) => Math.min(1, Math.max(0, value));

/** A light's colour from its state: the colour it reports, or its white temperature. */
export function lampColor(attributes) {
  const rgb = attributes?.rgb_color;
  if (Array.isArray(rgb) && rgb.length === 3) return rgb.map((value) => value / 255);
  const kelvin = attributes?.color_temp_kelvin || (attributes?.color_temp ? 1e6 / attributes.color_temp : 2900);
  return kelvinToRgb(kelvin);
}

// Tanner Helland's approximation of a black body's colour.
export function kelvinToRgb(kelvin) {
  const t = Math.min(40000, Math.max(1000, kelvin)) / 100;
  const r = t <= 66 ? 255 : 329.7 * (t - 60) ** -0.1332;
  const g = t <= 66 ? 99.47 * Math.log(t) - 161.12 : 288.12 * (t - 60) ** -0.0755;
  const b = t >= 66 ? 255 : t <= 19 ? 0 : 138.52 * Math.log(t - 10) - 305.04;
  return [r, g, b].map((value) => clamp01(value / 255));
}

/** Where the sun shines from, in the plan's frame: a unit vector, or null below the horizon. */
export function sunDirection(azimuth, elevation, bearing = 0) {
  if (elevation == null || elevation <= 0 || azimuth == null) return null;
  const turn = ((azimuth - bearing) * Math.PI) / 180; // clockwise from the top of the plan
  const up = (elevation * Math.PI) / 180;
  return new T.Vector3(Math.cos(up) * Math.sin(turn), Math.sin(up), -Math.cos(up) * Math.cos(turn));
}

/** Runs of furniture cells joined into rectangles, so a sofa is one piece and not four. */
export function furnitureBlocks(grid) {
  const taken = grid.map((row) => [...row].map(() => false));
  const blocks = [];
  for (let z = 0; z < grid.length; z++) {
    for (let x = 0; x < grid[z].length; x++) {
      if (grid[z][x] !== "o" || taken[z][x]) continue;
      let w = 1;
      while (grid[z][x + w] === "o" && !taken[z][x + w]) w++;
      let d = 1;
      const rowFree = (zz) => grid[zz] && [...Array(w).keys()].every((i) => grid[zz][x + i] === "o" && !taken[zz][x + i]);
      while (rowFree(z + d)) d++;
      for (let zz = z; zz < z + d; zz++) for (let xx = x; xx < x + w; xx++) taken[zz][xx] = true;
      blocks.push({ x, z, w, d });
    }
  }
  return blocks;
}

function radialTexture(stops) {
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = 128;
  const ctx = canvas.getContext("2d");
  const gradient = ctx.createRadialGradient(64, 64, 0, 64, 64, 64);
  for (const [at, color] of stops) gradient.addColorStop(at, color);
  ctx.fillStyle = gradient;
  ctx.fillRect(0, 0, 128, 128);
  const texture = new T.CanvasTexture(canvas);
  texture.colorSpace = T.SRGBColorSpace;
  return texture;
}

/** A pill: a rectangle with a half circle at each end, `w` by `d`, flat in the xz plane. */
function stadiumShape(w, d) {
  const r = Math.min(w, d) / 2;
  const half = Math.max(0, Math.max(w, d) / 2 - r);
  const shape = new T.Shape();
  shape.moveTo(-half, -r);
  shape.lineTo(half, -r);
  shape.absarc(half, 0, r, -Math.PI / 2, Math.PI / 2, false);
  shape.lineTo(-half, r);
  shape.absarc(-half, 0, r, Math.PI / 2, (3 * Math.PI) / 2, false);
  return shape;
}

/** Where a thing on a wall really goes: its back against the face of the wall behind it, if there is one. */
export function againstWall(grid, spec, thick, cell) {
  const back = { north: [0, 1], south: [0, -1], east: [-1, 0], west: [1, 0] }[spec.facing || "south"];
  let { x, z } = spec;
  for (let k = 0; k <= 2; k++) {
    const cx = back[0] ? Math.round(x + back[0] * k) : Math.round(x);
    const cz = back[1] ? Math.round(z + back[1] * k) : Math.round(z);
    if (!WALLISH.has(grid[cz]?.[cx] ?? " ")) continue;
    if (back[0]) x = cx - (back[0] * thick) / 2 / cell;
    else z = cz - (back[1] * thick) / 2 / cell;
    return { x, z, wall: true };
  }
  return { x, z, wall: false };
}

/** Where a robot's base goes: against the wall nearest its resting cell, facing the room; null with no wall near. */
export function dockAgainstWall(grid, spec, thick, cell) {
  const sides = spec.facing ? [spec.facing] : ["south", "west", "north", "east"];
  let best = null;
  for (const facing of sides) {
    const placed = againstWall(grid, { ...spec, facing }, thick, cell);
    if (!placed.wall) continue;
    const distance = Math.abs(placed.x - spec.x) + Math.abs(placed.z - spec.z);
    if (!best || distance < best.distance) best = { x: placed.x, z: placed.z, facing, distance };
  }
  return best;
}

export function createHouse(canvas, overlay, plan, { dark = false, onPickRoom = () => {}, onPickDevice = () => {}, onZoom = () => {} } = {}) {
  const cell = plan.cell || 0.8;
  const grid = plan.grid;
  const width = Math.max(...grid.map((row) => row.length));
  const depth = grid.length;
  const centerX = (width - 1) / 2;
  const centerZ = (depth - 1) / 2;
  const at = (px, pz) => [(px - centerX) * cell, (pz - centerZ) * cell];
  const glyph = (px, pz) => grid[pz]?.[px] ?? " ";
  const span = Math.max(width, depth) * cell;

  const renderer = new T.WebGLRenderer({ canvas, antialias: true, alpha: true, powerPreference: "high-performance" });
  renderer.setPixelRatio(Math.min(devicePixelRatio || 1, 2));
  renderer.outputColorSpace = T.SRGBColorSpace;
  renderer.toneMapping = T.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.05;
  renderer.shadowMap.enabled = true;

  const scene = new T.Scene();
  const camera = new T.PerspectiveCamera(34, 1, 0.1, 200);
  const controls = new T.OrbitControls(camera, canvas);
  controls.enableDamping = true;
  controls.dampingFactor = 0.08;
  controls.screenSpacePanning = true;
  controls.maxPolarAngle = 1.28;
  controls.minPolarAngle = 0.12;
  controls.minDistance = span * 0.35;
  controls.maxDistance = span * 2.4;

  const home = new T.Group();
  scene.add(home);
  let dirty = true; // something changed: draw the next frame even if nothing moves
  const OFF = new T.Color("#9ba1ab");
  const WHITE = new T.Color(1, 1, 1);
  const IDLE_STRIP = new T.Color("#333944");
  const disposables = [];
  const keep = (thing) => (disposables.push(thing), thing);

  // ---- materials ----------------------------------------------------------------------
  const mats = {
    wall: keep(new T.MeshStandardMaterial({ roughness: 0.92 })),
    cap: keep(new T.MeshStandardMaterial({ roughness: 0.8 })),
    glass: keep(new T.MeshStandardMaterial({ transparent: true, opacity: 0.28, roughness: 0.05, metalness: 0.1, depthWrite: false })),
    rail: keep(new T.MeshStandardMaterial({ roughness: 0.4, metalness: 0.5 })),
    furniture: keep(new T.MeshStandardMaterial({ roughness: 0.85 })),
    door: keep(new T.MeshStandardMaterial({ roughness: 0.7 })),
    dark: keep(new T.MeshStandardMaterial({ color: "#20242c", roughness: 0.35, metalness: 0.2 })),
    white: keep(new T.MeshStandardMaterial({ color: "#f3f4f6", roughness: 0.5 })),
  };
  const floorMats = new Map();
  const floorMat = (kind) => {
    if (!floorMats.has(kind)) floorMats.set(kind, keep(new T.MeshStandardMaterial({ roughness: 0.75 })));
    return floorMats.get(kind);
  };

  // ---- ground, floors -------------------------------------------------------------------
  const floors = [];
  // Each floor reaches half a cell past its room to run under the walls, so two rooms with no wall between them
  // (an open kitchen, a living room that opens onto the hall) overlap in the same plane and the GPU flickers
  // between them, the more when one glows. A depth offset per room settles which one is drawn, without moving any.
  for (const [index, room] of (plan.rooms || []).entries()) {
    const material = floorMat(room.floor || "wood").clone();
    Object.assign(material, { polygonOffset: true, polygonOffsetFactor: 0, polygonOffsetUnits: -2 * (index + 1) });
    keep(material);
    const geometry = keep(new T.BoxGeometry((room.w + 1) * cell, 0.06, (room.d + 1) * cell));
    const mesh = new T.Mesh(geometry, material);
    const [x, z] = at(room.x + (room.w - 1) / 2, room.z + (room.d - 1) / 2);
    mesh.position.set(x, -0.03, z);
    mesh.receiveShadow = true;
    mesh.userData = { area: room.area || null, kind: room.floor || "wood", glow: 0, target: 0, base: new T.Color() };
    home.add(mesh);
    floors.push(mesh);
  }

  // ---- walls: a post on each wall cell and an arm towards each wall neighbour -------------
  // Keep a subfloor under doorways and open passages between room rectangles.
  const parts = { wall: [], cap: [], glass: [], rail: [], subfloor: [], shade: [] };
  mats.subfloor = keep(new T.MeshStandardMaterial({ roughness: 0.85 }));
  // What stands over the cut: the rest of each wall up to the ceiling, the lintels, the ceilings. Never
  // drawn, it only casts the sun's shadow, so the light falls where it really gets in.
  mats.shade = keep(new T.MeshBasicMaterial({ colorWrite: false, depthWrite: false }));
  const sunSides = plan.sun_sides?.length ? new Set(plan.sun_sides) : null;
  /** An opening the sun cannot use: it gives onto a side of the plan that is closed to the sky (a light well, a party wall). */
  const shutToSun = (px, pz) => {
    if (!sunSides) return false;
    const outside = [["north", 0, -1], ["south", 0, 1], ["east", 1, 0], ["west", -1, 0]].filter(([, dx, dz]) => glyph(px + dx, pz + dz) === " ");
    return outside.length > 0 && !outside.some(([side]) => sunSides.has(side));
  };
  const shadeBox = (cx, cz, sx, sz, from, to) => to - from > 0.01 && parts.shade.push([cx, (from + to) / 2, cz, sx, to - from, sz]);
  // The building across the street (or the courtyard): a long wall facing each side the sun comes in
  // from, `distance` metres out and `height` metres over this floor. Low suns go behind it.
  const opposite = plan.opposite;
  if (opposite?.height > 0) {
    const [halfX, halfZ] = [(width * cell) / 2, (depth * cell) / 2];
    const long = span * 6;
    for (const [side, dx, dz] of [["north", 0, -1], ["south", 0, 1], ["east", 1, 0], ["west", -1, 0]]) {
      if (sunSides && !sunSides.has(side)) continue;
      const out = (dx ? halfX : halfZ) + opposite.distance + 0.5;
      shadeBox(dx * out, dz * out, dx ? 1 : long, dz ? 1 : long, -0.1, opposite.height);
    }
  }
  for (const room of plan.rooms || []) {
    if (OPEN_AIR.has(room.floor)) continue;
    const [x, z] = at(room.x + (room.w - 1) / 2, room.z + (room.d - 1) / 2);
    shadeBox(x, z, (room.w + 1) * cell, (room.d + 1) * cell, CEILING, CEILING + 0.06);
  }
  grid.forEach((row, z) => {
    for (const run of row.matchAll(/[.o+D]+/g)) {
      const length = run[0].length;
      const [x, depthAtRow] = at(run.index + (length - 1) / 2, z);
      parts.subfloor.push([x, -0.035, depthAtRow, length * cell, 0.05, cell]);
    }
  });
  const thick = Math.min(0.16, cell * 0.2);
  const addBox = (kind, x, y, z, sx, sy, sz) => parts[kind].push([x, y, z, sx, sy, sz]);
  const segment = (kind, x0, z0, x1, z1, shut = false) => {
    // A piece of wall from one point to another (axis-aligned), drawn the way its cell is.
    const cx = (x0 + x1) / 2;
    const cz = (z0 + z1) / 2;
    const sx = Math.abs(x1 - x0) + thick;
    const sz = Math.abs(z1 - z0) + thick;
    if (kind === "#") {
      addBox("wall", cx, WALL / 2, cz, sx, WALL, sz);
      addBox("cap", cx, WALL + 0.012, cz, sx, 0.024, sz);
    } else if (kind === "W") {
      addBox("wall", cx, SILL / 2, cz, sx, SILL, sz);
      addBox("cap", cx, SILL + 0.012, cz, sx, 0.024, sz);
      addBox("glass", cx, (SILL + WALL) / 2 + 0.012, cz, sx, WALL - SILL, sz * 0.4);
      addBox("rail", cx, WALL, cz, sx, 0.03, sz * 0.6);
    } else if (kind === "G") {
      addBox("glass", cx, WALL / 2, cz, sx, WALL, sz * 0.4);
      addBox("rail", cx, WALL, cz, sx, 0.03, sz * 0.6);
      addBox("rail", cx, 0.015, cz, sx, 0.03, sz * 0.6);
    } else if (kind === "=") {
      addBox("glass", cx, 0.45, cz, sx, 0.9, sz * 0.3);
      addBox("rail", cx, 0.92, cz, sx, 0.04, sz * 0.5);
    }
    // The same piece up to the ceiling, for the sun: solid over a wall, open in a window or a glass door.
    if (kind === "#") shadeBox(cx, cz, sx, sz, WALL, CEILING);
    else if (shut) shadeBox(cx, cz, sx, sz, kind === "W" ? SILL : 0, CEILING);
    else if (kind === "W") {
      shadeBox(cx, cz, sx, sz, SILL, WINDOW_SILL);
      shadeBox(cx, cz, sx, sz, WINDOW_HEAD, CEILING);
    } else if (kind === "G") shadeBox(cx, cz, sx, sz, DOOR_HEAD, CEILING);
  };
  for (let pz = 0; pz < depth; pz++) {
    for (let px = 0; px < width; px++) {
      const kind = glyph(px, pz);
      if (!SOLID.has(kind)) continue;
      const [x, z] = at(px, pz);
      const shut = kind !== "#" && shutToSun(px, pz);
      let arms = 0;
      for (const [dx, dz] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) {
        if (!WALLISH.has(glyph(px + dx, pz + dz))) continue;
        arms++;
        segment(kind, x, z, x + (dx * cell) / 2, z + (dz * cell) / 2, shut);
      }
      if (!arms) segment(kind, x, z, x, z, shut);
    }
  }
  // Doorways keep their lintel; the front door is shut to the sun.
  for (let pz = 0; pz < depth; pz++) {
    for (let px = 0; px < width; px++) {
      const kind = glyph(px, pz);
      if (kind !== "+" && kind !== "D") continue;
      const [x, z] = at(px, pz);
      const alongX = WALLISH.has(glyph(px - 1, pz)) || WALLISH.has(glyph(px + 1, pz));
      shadeBox(x, z, alongX ? cell : thick, alongX ? thick : cell, kind === "D" ? 0 : DOOR_HEAD, CEILING);
    }
  }
  const unit = keep(new T.BoxGeometry(1, 1, 1));
  const dummy = new T.Object3D();
  for (const [kind, boxes] of Object.entries(parts)) {
    if (!boxes.length) continue;
    const mesh = keep(new T.InstancedMesh(unit, mats[kind], boxes.length));
    boxes.forEach(([x, y, z, sx, sy, sz], index) => {
      dummy.position.set(x, y, z);
      dummy.scale.set(sx, sy, sz);
      dummy.updateMatrix();
      mesh.setMatrixAt(index, dummy.matrix);
    });
    mesh.castShadow = kind !== "glass" && kind !== "subfloor";
    mesh.receiveShadow = kind !== "glass" && kind !== "rail" && kind !== "shade";
    home.add(mesh);
  }

  // Doors: a wooden threshold on each inner door, and the front door ajar.
  for (let pz = 0; pz < depth; pz++) {
    for (let px = 0; px < width; px++) {
      const kind = glyph(px, pz);
      if (kind !== "+" && kind !== "D") continue;
      const [x, z] = at(px, pz);
      const alongX = WALLISH.has(glyph(px - 1, pz)) || WALLISH.has(glyph(px + 1, pz));
      const sill = new T.Mesh(unit, mats.door);
      sill.scale.set(alongX ? cell : thick * 1.6, 0.02, alongX ? thick * 1.6 : cell);
      sill.position.set(x, 0.01, z);
      sill.receiveShadow = true;
      home.add(sill);
      if (kind === "D") {
        const leaf = new T.Mesh(unit, mats.door);
        leaf.scale.set(alongX ? cell * 0.92 : 0.05, WALL * 0.98, alongX ? 0.05 : cell * 0.92);
        const hinge = new T.Group();
        hinge.position.set(alongX ? x - cell / 2 : x, 0, alongX ? z : z - cell / 2);
        leaf.position.set(alongX ? (cell * 0.92) / 2 : 0, (WALL * 0.98) / 2, alongX ? 0 : (cell * 0.92) / 2);
        hinge.rotation.y = alongX ? -0.5 : 0.5;
        leaf.castShadow = true;
        hinge.add(leaf);
        home.add(hinge);
      }
    }
  }

  // ---- furniture ---------------------------------------------------------------------------
  // A plan that lists its furniture gets each piece drawn as what it is; otherwise the grid's o cells
  // stand for it, joined into soft blocks.
  const furnitureMats = furnitureMaterials(keep);
  const cylinderGeometry = keep(new T.CylinderGeometry(0.5, 0.5, 1, 28));
  const shapes = new Map();
  const cached = (key, make) => {
    if (!shapes.has(key)) shapes.set(key, keep(make()));
    return shapes.get(key);
  };
  const pieceKit = {
    cell,
    cut: WALL,
    mats: furnitureMats,
    unit,
    cylinder: cylinderGeometry,
    sphere: keep(new T.SphereGeometry(0.5, 18, 12)),
    taper: (ratio) => cached(`taper:${ratio.toFixed(2)}`, () => new T.CylinderGeometry(0.5 * ratio, 0.5, 1, 28)),
    rounded: (sx, sy, sz, radius) => {
      const r = Math.max(0.002, Math.min(radius, sx / 2 - 0.001, sy / 2 - 0.001, sz / 2 - 0.001));
      return cached(`round:${sx.toFixed(3)}:${sy.toFixed(3)}:${sz.toFixed(3)}:${r.toFixed(3)}`, () => new T.RoundedBoxGeometry(sx, sy, sz, 2, r));
    },
  };
  if (plan.furniture?.length) {
    for (const spec of plan.furniture) {
      const [x, z] = at(spec.x, spec.z);
      home.add(buildPiece(spec, { ...pieceKit, x, z }));
    }
  } else {
    for (const block of furnitureBlocks(grid)) {
      const big = block.w * block.d;
      const h = big >= 6 ? 0.42 : big >= 3 ? 0.5 : 0.56;
      const inset = cell * 0.12;
      const sx = block.w * cell - inset;
      const sz = block.d * cell - inset;
      const geometry = keep(new T.RoundedBoxGeometry(sx, h, sz, 3, Math.min(0.08, sx / 4, sz / 4)));
      const mesh = new T.Mesh(geometry, mats.furniture);
      const [x, z] = at(block.x + (block.w - 1) / 2, block.z + (block.d - 1) / 2);
      mesh.position.set(x, h / 2, z);
      mesh.castShadow = true;
      mesh.receiveShadow = true;
      home.add(mesh);
    }
  }

  // ---- lights ------------------------------------------------------------------------------
  const glowTexture = keep(radialTexture([[0, "rgba(255,255,255,1)"], [0.25, "rgba(255,255,255,0.55)"], [1, "rgba(255,255,255,0)"]]));
  const poolTexture = keep(radialTexture([[0, "rgba(255,255,255,0.95)"], [0.45, "rgba(255,255,255,0.35)"], [1, "rgba(255,255,255,0)"]]));
  const bulbGeometry = keep(new T.SphereGeometry(0.07, 16, 12));
  const discGeometry = keep(new T.CylinderGeometry(0.26, 0.26, 0.04, 32));
  const shadeGeometry = keep(new T.CylinderGeometry(0.08, 0.2, 0.16, 24, 1, false));
  const poolGeometry = keep(new T.CircleGeometry(1, 48));

  const cordMaterial = keep(new T.MeshStandardMaterial({ color: "#2b2f37", roughness: 0.6 }));
  const brass = keep(new T.MeshStandardMaterial({ color: "#c9a55a", roughness: 0.35, metalness: 0.6 }));
  const lampShade = () => keep(new T.MeshStandardMaterial({ color: "#efe9de", roughness: 0.7, emissive: "#000000" }));
  /** A thin bar from one point to another in the house's frame, for cords and lamp arms. */
  const bar = (material, from, to, thickness = 0.022) => {
    const mesh = new T.Mesh(unit, material);
    mesh.scale.set(thickness, thickness, from.distanceTo(to));
    mesh.position.copy(from).add(to).multiplyScalar(0.5);
    mesh.lookAt(to);
    mesh.castShadow = true;
    home.add(mesh);
    return mesh;
  };

  const lamps = plan.lights.map((spec) => {
    const [x, z] = at(spec.x, spec.z);
    const kind = spec.kind || "ceiling";
    const overhead = kind === "ceiling" || kind === "pendant" || kind === "oval";
    const y = overhead ? LAMP_FLOAT : kind === "table" ? (spec.y ?? 0.7) : Math.min(spec.y ?? 1, kind === "arc" ? 2 : WALL + 0.15);
    const group = new T.Group();
    group.position.set(x, y, z);
    const bulbMaterial = keep(new T.MeshBasicMaterial({ color: "#555a63" }));
    let shadeMaterial = null;
    let glowAt = 0;
    if (kind === "oval") {
      // A flush mount shaped like a pill: a white rim, and the face the camera sees from above glowing.
      const w = (spec.w || 0.85) * cell;
      const d = (spec.d || 0.42) * cell;
      const rim = new T.Mesh(keep(new T.ExtrudeGeometry(stadiumShape(w + 0.05, d + 0.05), { depth: 0.035, bevelEnabled: false })), mats.white);
      rim.rotation.x = -Math.PI / 2;
      const face = new T.Mesh(keep(new T.ExtrudeGeometry(stadiumShape(w, d), { depth: 0.04, bevelEnabled: false })), bulbMaterial);
      face.rotation.x = -Math.PI / 2;
      face.position.y = 0.004;
      group.add(rim, face);
    } else if (kind === "table") {
      // A linen cylinder on three little brass feet, standing on whatever is under it.
      shadeMaterial = lampShade();
      for (let i = 0; i < 3; i++) {
        const foot = new T.Mesh(bulbGeometry, brass);
        const angle = (i / 3) * Math.PI * 2;
        foot.scale.setScalar(0.22);
        foot.position.set(Math.cos(angle) * 0.05, 0.012, Math.sin(angle) * 0.05);
        group.add(foot);
      }
      const shade = new T.Mesh(cylinderGeometry, shadeMaterial);
      shade.scale.set(0.17, 0.24, 0.17);
      shade.position.y = 0.025 + 0.12;
      shade.castShadow = false;
      const cap = new T.Mesh(cylinderGeometry, bulbMaterial);
      cap.scale.set(0.15, 0.004, 0.15);
      cap.position.y = 0.025 + 0.242;
      group.add(shade, cap);
      glowAt = 0.15;
    } else if (kind === "arc") {
      // A floor lamp whose arm arches from its marble base over the table.
      const [bx, bz] = at(spec.bx ?? spec.x, spec.bz ?? spec.z);
      const foot = new T.Mesh(cylinderGeometry, mats.white);
      foot.scale.set(0.3, 0.04, 0.3);
      foot.position.set(bx, 0.02, bz);
      foot.castShadow = true;
      home.add(foot);
      const base = new T.Vector3(bx, 0.04, bz);
      const pole = new T.Vector3(bx, y + 0.25, bz);
      const head = new T.Vector3(x, y + 0.2, z);
      const crest = new T.Vector3((bx * 2 + x) / 3, y + 0.4, (bz * 2 + z) / 3);
      bar(cordMaterial, base, pole);
      bar(cordMaterial, pole, crest);
      bar(cordMaterial, crest, head);
      shadeMaterial = lampShade();
      const shade = new T.Mesh(shadeGeometry, shadeMaterial);
      shade.scale.set(1.35, 1.1, 1.35);
      shade.position.y = 0.1;
      group.add(new T.Mesh(bulbGeometry, bulbMaterial), shade);
    } else {
      const bulb = new T.Mesh(kind === "ceiling" ? discGeometry : bulbGeometry, bulbMaterial);
      group.add(bulb);
      if (kind === "pendant" || kind === "lamp") {
        // A fabric shade: lit from inside when the lamp is on.
        shadeMaterial = lampShade();
        const shade = new T.Mesh(shadeGeometry, shadeMaterial);
        shade.position.y = 0.07;
        group.add(shade);
      }
      if (kind === "pendant") bar(cordMaterial, new T.Vector3(x, y + 0.15, z), new T.Vector3(x, y + 0.75, z), 0.012);
      if (kind === "lamp") {
        // A floor lamp: its stand comes down to the floor.
        bar(cordMaterial, new T.Vector3(x, 0.02, z), new T.Vector3(x, y - 0.02, z), 0.025);
        const foot = new T.Mesh(cylinderGeometry, cordMaterial);
        foot.scale.set(0.24, 0.025, 0.24);
        foot.position.set(x, 0.012, z);
        home.add(foot);
      }
    }
    const glowMaterial = keep(new T.SpriteMaterial({ map: glowTexture, blending: T.AdditiveBlending, depthWrite: false, transparent: true, opacity: 0 }));
    const glow = new T.Sprite(glowMaterial);
    glow.scale.setScalar(kind === "ceiling" || kind === "oval" ? 1.4 : kind === "table" ? 0.75 : 0.9);
    glow.position.y = glowAt;
    group.add(glow);
    const light = new T.PointLight("#ffffff", 0, kind === "ceiling" || kind === "oval" ? 10 : 7.5, 1.4);
    light.position.y = overhead ? -0.25 : kind === "table" ? 0.15 : 0.05;
    group.add(light);
    const poolMaterial = keep(new T.MeshBasicMaterial({ map: poolTexture, blending: T.AdditiveBlending, depthWrite: false, transparent: true, opacity: 0 }));
    const pool = new T.Mesh(poolGeometry, poolMaterial);
    pool.rotation.x = -Math.PI / 2;
    pool.position.set(x, 0.012, z);
    const reach = kind === "ceiling" || kind === "oval" ? 1.9 : kind === "pendant" ? 1.25 : 1.0;
    pool.scale.setScalar(reach);
    home.add(group, pool);
    return {
      spec,
      group,
      light,
      glow,
      pool,
      bulbMaterial,
      shadeMaterial,
      overhead: overhead || kind === "arc",
      level: 0,
      target: 0,
      color: new T.Color(1, 0.85, 0.65),
      targetColor: new T.Color(1, 0.85, 0.65),
    };
  });

  // ---- things: air conditioners, TV, blinds, the robot, speakers, doors ---------------------
  const FACING = { north: Math.PI, south: 0, east: Math.PI / 2, west: -Math.PI / 2 };
  // Air conditioners hang high on a wall, over the walls' cut: they keep to the wall behind them and a
  // stub of it rises to hold them, so one over a door leaves the doorway open.
  const AC_Y = WALL + 0.2;
  const things = plan.things.filter((spec) => spec.kind !== "presence" && spec.kind !== "sensor").map((spec) => {
    const placed = spec.kind === "ac" ? againstWall(grid, spec, thick, cell) : spec;
    const [x, z] = at(placed.x, placed.z);
    const group = new T.Group();
    group.position.set(x, 0, z);
    group.rotation.y = FACING[spec.facing || "south"] ?? 0;
    const thing = { spec, group, value: 0, target: 0, active: false };
    if (spec.kind === "ac") {
      const body = new T.Mesh(keep(new T.RoundedBoxGeometry(0.86, 0.26, 0.2, 2, 0.05)), mats.white);
      body.position.set(0, AC_Y, 0.1);
      body.castShadow = true;
      if (placed.wall) {
        const stub = new T.Mesh(unit, mats.wall);
        stub.scale.set(1.0, AC_Y + 0.17 - WALL, thick);
        stub.position.set(0, (AC_Y + 0.17 + WALL) / 2, -thick / 2);
        const cap = new T.Mesh(unit, mats.cap);
        cap.scale.set(1.0, 0.02, thick);
        cap.position.set(0, AC_Y + 0.18, -thick / 2);
        stub.castShadow = true;
        group.add(stub, cap);
      }
      const stripMaterial = keep(new T.MeshBasicMaterial({ color: "#333944" }));
      const strip = new T.Mesh(unit, stripMaterial);
      strip.scale.set(0.7, 0.025, 0.02);
      strip.position.set(0, AC_Y - 0.08, 0.205);
      const count = 42;
      const positions = new Float32Array(count * 3);
      const geometry = keep(new T.BufferGeometry());
      geometry.setAttribute("position", new T.BufferAttribute(positions, 3));
      const air = new T.Points(geometry, keep(new T.PointsMaterial({ size: 0.07, map: glowTexture, transparent: true, depthWrite: false, blending: T.AdditiveBlending, opacity: 0 })));
      air.frustumCulled = false;
      group.add(body, strip, air);
      Object.assign(thing, { stripMaterial, air, seeds: Array.from({ length: count }, () => [Math.random(), Math.random() - 0.5, Math.random()]) });
    } else if (spec.kind === "tv") {
      const panel = new T.Mesh(unit, mats.dark);
      panel.scale.set(1.25, 0.72, 0.05);
      panel.position.set(0, 0.86, 0.05);
      const screenMaterial = keep(new T.MeshBasicMaterial({ color: "#0b0d12" }));
      const screen = new T.Mesh(keep(new T.PlaneGeometry(1.19, 0.66)), screenMaterial);
      screen.position.set(0, 0.86, 0.078);
      const light = new T.PointLight("#7fb0ff", 0, 3.2, 1.6);
      light.position.set(0, 0.86, 0.5);
      panel.castShadow = true;
      group.add(panel, screen, light);
      Object.assign(thing, { screenMaterial, light });
    } else if (spec.kind === "blind") {
      const along = (spec.w || 2) * cell;
      const fabric = new T.Mesh(unit, keep(new T.MeshStandardMaterial({ color: "#efe7d6", roughness: 0.95, transparent: true, opacity: 0.92 })));
      const bar = new T.Mesh(unit, mats.rail);
      bar.scale.set(along, 0.05, 0.06);
      bar.position.set(0, WALL + 0.02, 0);
      // The drawn fabric stops at the cut; the one the sun meets hangs from the head of the real window.
      const shade = new T.Mesh(unit, mats.shade);
      shade.castShadow = true;
      group.add(fabric, bar, shade);
      Object.assign(thing, { fabric, along, shade });
    } else if (spec.kind === "robot") {
      // A robot vacuum as it is: a low white puck with a darker bumper, its lidar turret, and a thin
      // ring of light in the colour of what it is doing. Part of the room, not a marker over it.
      const body = new T.Mesh(cylinderGeometry, mats.white);
      body.scale.set(0.35, 0.075, 0.35);
      body.position.y = 0.052;
      body.castShadow = true;
      const bumper = new T.Mesh(cylinderGeometry, mats.dark);
      bumper.scale.set(0.362, 0.04, 0.362);
      bumper.position.y = 0.04;
      const turret = new T.Mesh(cylinderGeometry, mats.dark);
      turret.scale.set(0.1, 0.03, 0.1);
      turret.position.set(0, 0.104, -0.03);
      const ledMaterial = keep(new T.MeshBasicMaterial({ color: "#5ad19a" }));
      const led = new T.Mesh(keep(new T.RingGeometry(0.058, 0.07, 28)), ledMaterial);
      led.rotation.x = -Math.PI / 2;
      led.position.set(0, 0.0915, -0.03);
      // While it cleans, a soft ring spreads on the floor around it.
      const wakeMaterial = keep(new T.MeshBasicMaterial({ color: "#7fd3ff", transparent: true, opacity: 0, depthWrite: false, side: T.DoubleSide }));
      const wake = new T.Mesh(keep(new T.RingGeometry(0.2, 0.225, 40)), wakeMaterial);
      wake.rotation.x = -Math.PI / 2;
      wake.position.y = 0.014;
      group.add(body, bumper, turret, led, wake);
      // Its base stands against the nearest wall of where it rests, the ramp towards the room.
      const dock = dockAgainstWall(grid, spec, thick, cell);
      if (dock) {
        const [dx, dz] = at(dock.x, dock.z);
        const station = new T.Group();
        station.position.set(dx, 0, dz);
        station.rotation.y = FACING[dock.facing];
        const tower = new T.Mesh(keep(new T.RoundedBoxGeometry(0.4, 0.46, 0.3, 2, 0.04)), mats.white);
        tower.position.set(0, 0.23, 0.15);
        tower.castShadow = true;
        const ramp = new T.Mesh(unit, mats.white);
        ramp.scale.set(0.4, 0.02, 0.26);
        ramp.position.set(0, 0.01, 0.42);
        const mouth = new T.Mesh(unit, mats.dark);
        mouth.scale.set(0.34, 0.1, 0.012);
        mouth.position.set(0, 0.07, 0.302);
        const lid = new T.Mesh(unit, mats.dark);
        lid.scale.set(0.3, 0.008, 0.2);
        lid.position.set(0, 0.461, 0.15);
        station.add(tower, ramp, mouth, lid);
        home.add(station);
        // Docked, the robot sits on the ramp with its back in the base.
        const rest = new T.Vector3(0, 0, 0.44).applyAxisAngle(new T.Vector3(0, 1, 0), station.rotation.y).add(station.position);
        Object.assign(thing, { rest, restTurn: station.rotation.y });
      }
      Object.assign(thing, { body, led, ledMaterial, wake, wakeMaterial, home: new T.Vector3(x, 0, z) });
    } else if (spec.kind === "speaker") {
      const body = new T.Mesh(keep(new T.CylinderGeometry(0.07, 0.07, 0.15, 24)), mats.white);
      body.position.y = 0.6;
      const ringMaterial = keep(new T.MeshBasicMaterial({ color: "#9bc3ff", transparent: true, opacity: 0, depthWrite: false, side: T.DoubleSide }));
      const ring = new T.Mesh(keep(new T.RingGeometry(0.16, 0.19, 40)), ringMaterial);
      ring.rotation.x = -Math.PI / 2;
      ring.position.y = 0.62;
      group.add(body, ring);
      Object.assign(thing, { ring, ringMaterial });
    } else if (spec.kind === "door") {
      const leaf = new T.Mesh(unit, mats.door);
      leaf.scale.set(cell * 0.9, WALL, 0.05);
      leaf.position.set((cell * 0.9) / 2, WALL / 2, 0);
      const hinge = new T.Group();
      hinge.position.x = -cell * 0.45;
      hinge.add(leaf);
      group.add(hinge);
      Object.assign(thing, { hinge });
    }
    home.add(group);
    return thing;
  });

  // ---- sky light ------------------------------------------------------------------------------
  const hemisphere = new T.HemisphereLight("#dfe9ff", "#e9dcc8", 1.4);
  const sun = new T.DirectionalLight("#fff3df", 0);
  sun.castShadow = true;
  sun.shadow.mapSize.set(2048, 2048);
  const shade = span * 0.8;
  // Far enough out for the light to start beyond the building across, when the plan has one.
  const sunReach = span * 1.6 + (plan.opposite?.distance || 0) + 2;
  Object.assign(sun.shadow.camera, { left: -shade, right: shade, top: shade, bottom: -shade, near: 0.5, far: sunReach + span * 2.5 });
  sun.shadow.bias = -0.0004;
  sun.shadow.normalBias = 0.02;
  // The moon: from overhead, so it fills the floors of the rooms when the sun is gone.
  const moon = new T.DirectionalLight("#bdd1ff", 0);
  moon.position.set(-0.22, 1, 0.3).multiplyScalar(span);
  scene.add(hemisphere, sun, sun.target, moon);
  const sky = { daylight: 1, target: 1 };

  // ---- sunbeams: the light in the air, from each opening the sun gets through to where it lands -----
  // Sheets standing along the sun's way in, lit only where the sun reaches them: the shadow of the
  // house cuts each one to the shaft that really comes in, so it shows over the cut walls too, where
  // the light ends on a table or high on a wall and leaves no patch on the floor.
  const BEAMS_PER_CELL = 6;
  const beamMaterial = keep(new T.MeshLambertMaterial({ color: "#ffdca8", transparent: true, opacity: 0, depthWrite: false, side: T.DoubleSide, blending: T.AdditiveBlending, vertexColors: true }));
  beamMaterial.onBeforeCompile = (shader) => {
    shader.fragmentShader = shader.fragmentShader
      .replace("#include <shadowmap_pars_fragment>", "#include <shadowmap_pars_fragment>\n#include <shadowmask_pars_fragment>")
      .replace("#include <opaque_fragment>", "gl_FragColor = vec4( diffuseColor.rgb, diffuseColor.a * getShadowMask() );");
  };
  const beamSheet = keep(new T.PlaneGeometry(1, 1, 8, 1));
  beamSheet.translate(0.5, 0.5, 0); // from the opening (x 0) to where it ends (x 1), from the floor up
  {
    // Fainter the further in: the shaft thins out as it crosses the room.
    const along = beamSheet.attributes.position;
    const fade = new Float32Array(along.count * 3);
    for (let index = 0; index < along.count; index++) fade.fill(1 - 0.75 * along.getX(index), index * 3, index * 3 + 3);
    beamSheet.setAttribute("color", new T.BufferAttribute(fade, 3));
  }
  const openings = sunOpenings(grid, plan.rooms || [], sunSides);
  const beams = new T.InstancedMesh(beamSheet, beamMaterial, Math.max(1, openings.length * BEAMS_PER_CELL));
  beams.receiveShadow = true;
  beams.frustumCulled = false;
  beams.visible = false;
  disposables.push(beams);
  home.add(beams);
  const indoors = (x, z) => glyph(Math.round(x / cell + centerX), Math.round(z / cell + centerZ)) !== " ";
  /** Lays each sheet from its opening along the sun's way in, as far as the light can go inside the house. */
  function layBeams(direction) {
    const flat = direction ? Math.hypot(direction.x, direction.z) : 0;
    const sheet = new T.Object3D();
    openings.forEach(({ x: px, z: pz, out: [dx, dz], head }, index) => {
      // Not through an opening the sun is behind, or only grazes.
      const facing = flat > 0.01 ? (dx * direction.x + dz * direction.z) / flat : 0;
      const [wayX, wayZ] = facing > 0.12 ? [-direction.x / flat, -direction.z / flat] : [0, 0];
      const reach = facing > 0.12 ? Math.min(span * 1.5, (head * flat) / Math.max(0.02, direction.y) + 0.2) : 0;
      for (let k = 0; k < BEAMS_PER_CELL; k++) {
        const across = ((k + 0.5) / BEAMS_PER_CELL - 0.5) * cell;
        const [x, z] = at(px, pz);
        const [fromX, fromZ] = [x - dz * across, z + dx * across];
        let length = 0;
        while (length < reach && indoors(fromX + wayX * (length + 0.1), fromZ + wayZ * (length + 0.1))) length += 0.1;
        sheet.position.set(fromX, 0, fromZ);
        sheet.rotation.set(0, Math.atan2(-wayZ, wayX), 0);
        sheet.scale.set(Math.max(length, 0.0001), length > 0.3 ? head : 0.0001, 1);
        sheet.updateMatrix();
        beams.setMatrixAt(index * BEAMS_PER_CELL + k, sheet.matrix);
      }
    });
    beams.instanceMatrix.needsUpdate = true;
  }
  // How much light there is before any lamp is on: the sky by night and by day, the moon and
  // the sun; and how much a lamp gives. The dark theme's surfaces soak up most of the light, so
  // it needs far more of each for a room to read.
  const BASE = {
    light: { night: 1, day: 1.57, moon: 0.5, sun: 1, lamp: 1.3 },
    dark: { night: 2.2, day: 2.3, moon: 5.5, sun: 2.4, lamp: 3.2 },
  };
  let base = BASE.light;

  // ---- labels ----------------------------------------------------------------------------------
  let measureLabels = true;
  const labels = new Map(); // area -> { el, position }
  const areaCenters = new Map();
  for (const room of plan.rooms || []) {
    if (!room.area) continue;
    const size = room.w * room.d;
    if ((areaCenters.get(room.area)?.size || 0) >= size) continue;
    const [x, z] = at(room.x + (room.w - 1) / 2, room.z + (room.d - 1) / 2);
    areaCenters.set(room.area, { size, position: new T.Vector3(x, WALL + 0.1, z) });
  }

  function setLabels(items) {
    const seen = new Set();
    for (const item of items) {
      const center = areaCenters.get(item.area);
      if (!center) continue;
      seen.add(item.area);
      let label = labels.get(item.area);
      if (!label) {
        const el = document.createElement("button");
        el.type = "button";
        el.className = "h3-label";
        el.addEventListener("click", () => onPickRoom(item.area));
        overlay.appendChild(el);
        label = { el, position: center.position, key: "" };
        labels.set(item.area, label);
      }
      const key = `${item.title}|${item.detail || ""}|${item.lit ? 1 : 0}|${item.busy ? 1 : 0}|${item.presence}`;
      if (key !== label.key) {
        measureLabels = true;
        label.key = key;
        label.el.classList.toggle("lit", !!item.lit);
        label.el.classList.toggle("busy", !!item.busy);
        label.el.classList.toggle("occupied", !!item.presence);
        label.el.replaceChildren();
        if (item.presence) {
          const badge = document.createElement("span");
          badge.className = "h3-person";
          badge.setAttribute("role", "img");
          badge.setAttribute("aria-label", item.presence);
          badge.title = item.presence;
          label.el.appendChild(badge);
        }
        const title = document.createElement("span");
        title.className = "h3-name";
        title.textContent = item.title;
        label.el.appendChild(title);
        if (item.detail) {
          const detail = document.createElement("span");
          detail.className = "h3-detail";
          detail.textContent = item.detail;
          label.el.appendChild(detail);
        }
      }
    }
    for (const [area, label] of labels) {
      if (seen.has(area)) continue;
      label.el.remove();
      labels.delete(area);
    }
    dirty = true;
  }

  const projected = new T.Vector3();
  function placeLabels(viewWidth, viewHeight) {
    if (measureLabels) {
      for (const label of labels.values()) {
        label.width = label.el.offsetWidth;
        label.height = label.el.offsetHeight;
      }
      measureLabels = false;
    }
    const placed = [];
    for (const thing of things) {
      if (!thing.pin || !thing.group.visible) continue;
      projected.copy(thing.group.position).project(camera);
      const x = ((projected.x + 1) / 2) * viewWidth;
      const y = ((1 - projected.y) / 2) * viewHeight;
      thing.pin.style.visibility = projected.z < 1 && projected.z > -1 && x >= 0 && x <= viewWidth && y >= 0 && y <= viewHeight ? "" : "hidden";
      thing.pin.style.transform = `translate(${x}px, ${y}px) translate(-50%, -50%)`;
      placed.push({ x, y, w: 26, h: 26 });
    }
    // Reserve the robot's tap target first. Nudge overlapping room names vertically.
    for (const label of labels.values()) {
      projected.copy(label.position).project(camera);
      const visible = Math.abs(projected.z) < 1 && Math.abs(projected.x) < 1 && Math.abs(projected.y) < 1;
      label.el.style.visibility = visible ? "" : "hidden";
      if (!visible) continue;
      const w = label.width;
      const h = label.height;
      const x = Math.max(w / 2 + 4, Math.min(viewWidth - w / 2 - 4, ((projected.x + 1) / 2) * viewWidth));
      const top = ((1 - projected.y) / 2) * viewHeight - h / 2;
      const y = [0, -1, 1, -2, 2, -3, 3].map((step) => top + step * (h + 3)).find((cy) =>
        cy >= h / 2 && cy <= viewHeight - h / 2 &&
        placed.every((p) => Math.abs(x - p.x) >= (w + p.w) / 2 + 3 || Math.abs(cy - p.y) >= (h + p.h) / 2 + 2)
      );
      if (y == null) {
        label.el.style.visibility = "hidden";
        continue;
      }
      placed.push({ x, y, w, h });
      label.el.style.transform = `translate(-50%, -50%) translate(${x}px, ${y}px)`;
    }
  }

  // ---- theme -------------------------------------------------------------------------------------
  function setTheme(isDark) {
    const palette = PALETTE[isDark ? "dark" : "light"];
    mats.wall.color.set(palette.wall);
    mats.cap.color.set(palette.cap);
    mats.glass.color.set(palette.glass);
    mats.rail.color.set(isDark ? "#8d97a8" : "#b9c0cc");
    mats.furniture.color.set(palette.furniture);
    furnitureMats.setTheme(isDark);
    mats.door.color.set(palette.door);
    mats.subfloor.color.set(palette.floors.wood);
    base = BASE[isDark ? "dark" : "light"];
    for (const floor of floors) {
      floor.userData.base.set(palette.floors[floor.userData.kind] || palette.floors.wood);
      floor.material.color.copy(floor.userData.base);
    }
    dirty = true;
  }
  setTheme(dark);

  // ---- view ------------------------------------------------------------------------------------
  const center = new T.Vector3(0, 0.3, 0);
  // Project the outermost occupied cells of each row. Empty corners of an
  // irregular plan should not shrink the model or push the balcony off screen.
  const outline = [];
  grid.forEach((row, z) => {
    const first = row.search(/\S/);
    if (first < 0) return;
    for (const x of [first, row.trimEnd().length - 1]) {
      const [px, pz] = at(x, z);
      outline.push(new T.Vector3(px, 0, pz), new T.Vector3(px, WALL, pz));
    }
  });
  let userMoved = false;
  let homeCloseness = Infinity; // how far the first view stands, its zoom counted in
  let flight = null; // the camera on its way into a room
  controls.addEventListener("start", () => {
    userMoved = true;
    flight = null;
  });
  /** The first view: from the south-east, the whole house in the frame (turned on a tall phone). */
  function resetView() {
    flight = null;
    camera.clearViewOffset();
    camera.zoom = 1;
    camera.updateProjectionMatrix();
    const tall = camera.aspect < 0.95;
    const turn = tall && width > depth; // the long side of the house along the screen's long side
    const across = (turn ? depth : width) * cell; // what has to fit side to side
    const halfWide = Math.atan(Math.tan(T.MathUtils.degToRad(camera.fov / 2)) * camera.aspect);
    const distance = Math.max(span * 1.18, (across * 0.54) / Math.tan(halfWide));
    const [sx, sz] = turn ? [0.76, -0.23] : [0.35, 0.76];
    camera.position.set(center.x + distance * sx, distance * 0.78, center.z + distance * sz);
    controls.target.copy(center);
    controls.maxDistance = Math.max(span * 2.4, distance * 1.4);
    controls.update();
    camera.updateMatrixWorld();
    homeCloseness = controls.getDistance();
    if (outline.length && viewWidth > 100 && viewHeight > 160) {
      const points = outline.map((point) => point.clone().project(camera));
      const xs = points.map((point) => point.x);
      const ys = points.map((point) => point.y);
      const left = Math.min(...xs);
      const right = Math.max(...xs);
      const bottom = Math.min(...ys);
      const top = Math.max(...ys);
      const head = viewWidth < 640 ? 60 : 12;
      const zoom = Math.min(1.6, (2 - 68 / viewWidth) / (right - left), (2 - (96 + head * 2) / viewHeight) / (top - bottom));
      camera.zoom = zoom;
      homeCloseness = controls.getDistance() / zoom;
      const dx = (left + right) * zoom * viewWidth / 4;
      const dy = -(top + bottom) * zoom * viewHeight / 4 - head / 2;
      camera.setViewOffset(viewWidth, viewHeight, dx, dy, viewWidth, viewHeight);
    }
    userMoved = false;
    dirty = true;
  }

  /** Flies the camera into a room, from the side it is seen from now, close enough to tell its things apart. */
  function focusRoom(area) {
    const parts = (plan.rooms || []).filter((room) => room.area === area);
    if (!parts.length) return;
    const x0 = Math.min(...parts.map((room) => room.x));
    const z0 = Math.min(...parts.map((room) => room.z));
    const x1 = Math.max(...parts.map((room) => room.x + room.w));
    const z1 = Math.max(...parts.map((room) => room.z + room.d));
    const [x, z] = at((x0 + x1 - 1) / 2, (z0 + z1 - 1) / 2);
    const extent = ((x1 - x0 + z1 - z0) / 2) * cell + 1.8;
    const half = Math.tan(T.MathUtils.degToRad(camera.fov / 2)) * Math.min(1, camera.aspect);
    // Close enough that its things answer a tap (see `zoomed` below), however big the room.
    const distance = Math.max(controls.minDistance, Math.min((extent * camera.zoom) / (2 * half), homeCloseness * camera.zoom * 0.55));
    const target = new T.Vector3(x, 0.3, z);
    const direction = camera.position.clone().sub(controls.target).normalize();
    if (direction.y < 0.55) direction.setY(0.55).normalize(); // from above enough to see over the walls
    camera.clearViewOffset();
    flight = {
      t: 0,
      fromTarget: controls.target.clone(),
      fromPosition: camera.position.clone(),
      toTarget: target,
      toPosition: target.clone().add(direction.multiplyScalar(distance)),
    };
    userMoved = true;
    dirty = true;
  }

  // ---- picking ------------------------------------------------------------------------------------
  // A tap on a room opens it; a double tap flies into it. Close enough in, a tap on an air conditioner
  // or a lamp picks that one instead.
  const raycaster = new T.Raycaster();
  const pointer = new T.Vector2();
  let downAt = null;
  let pendingTap = null;
  let lastTap = null;
  let zoomed = false;
  const pickables = floors.filter((floor) => floor.userData.area);
  const screenOf = (object, offset = 0) => {
    object.getWorldPosition(projected);
    projected.y += offset;
    projected.project(camera);
    return { x: ((projected.x + 1) / 2) * viewWidth, y: ((1 - projected.y) / 2) * viewHeight, front: projected.z < 1 };
  };
  /** The device nearest the tap on the screen, if the view is close enough and one is near it. */
  function deviceAt(px, py) {
    if (!zoomed) return null;
    let best = null;
    let reach = 34;
    const consider = (kind, entity, object, offset) => {
      const point = screenOf(object, offset);
      const distance = Math.hypot(point.x - px, point.y - py);
      if (point.front && distance < reach) {
        reach = distance;
        best = { kind, entity };
      }
    };
    for (const thing of things) if (thing.spec.kind === "ac") consider("climate", thing.spec.entity, thing.group, AC_Y);
    for (const lamp of lamps) consider("light", lamp.spec.entity, lamp.group, 0);
    return best;
  }
  const onDown = (event) => {
    downAt = { x: event.clientX, y: event.clientY, t: performance.now() };
  };
  const onUp = (event) => {
    if (!downAt) return;
    const moved = Math.hypot(event.clientX - downAt.x, event.clientY - downAt.y);
    const quick = performance.now() - downAt.t < 450;
    downAt = null;
    if (moved > 8 || !quick) return;
    const rect = canvas.getBoundingClientRect();
    const px = event.clientX - rect.left;
    const py = event.clientY - rect.top;
    const device = deviceAt(px, py);
    if (device) {
      clearTimeout(pendingTap);
      onPickDevice(device);
      return;
    }
    pointer.set((px / rect.width) * 2 - 1, -(py / rect.height) * 2 + 1);
    raycaster.setFromCamera(pointer, camera);
    const area = raycaster.intersectObjects(pickables, false)[0]?.object.userData.area;
    if (!area) return;
    const now = performance.now();
    if (lastTap && now - lastTap.t < 320 && lastTap.area === area) {
      clearTimeout(pendingTap);
      lastTap = null;
      focusRoom(area);
      return;
    }
    lastTap = { t: now, area };
    clearTimeout(pendingTap);
    pendingTap = setTimeout(() => {
      lastTap = null; // answered as one tap: a later one starts again, and does not fly in under the room's sheet
      onPickRoom(area);
    }, 300);
  };
  canvas.addEventListener("pointerdown", onDown);
  canvas.addEventListener("pointerup", onUp);

  // Air conditioners get a marker once the view is close: their target and what they do, to tap.
  const acPins = things.filter((thing) => thing.spec.kind === "ac").map((thing) => {
    const el = document.createElement("button");
    el.type = "button";
    el.className = "h3-device";
    el.addEventListener("click", () => onPickDevice({ kind: "climate", entity: thing.spec.entity }));
    overlay.appendChild(el);
    thing.acPin = el;
    return thing;
  });
  function placePins() {
    for (const thing of acPins) {
      const el = thing.acPin;
      const point = screenOf(thing.group, AC_Y + 0.32);
      const visible = zoomed && point.front && point.x > 0 && point.x < viewWidth && point.y > 0 && point.y < viewHeight;
      el.classList.toggle("shown", visible);
      if (visible) el.style.transform = `translate(${point.x}px, ${point.y}px) translate(-50%, -100%)`;
    }
  }

  // ---- state ----------------------------------------------------------------------------------------

  /** Feed it the house: Home Assistant's states, the labels, which areas have someone in them. */
  function update({ states, labels: labelItems, occupied, robots, heat = null, names = null }) {
    for (const lamp of lamps) {
      const state = states[lamp.spec.entity];
      const on = state?.s === "on";
      const brightness = on ? (state.a.brightness ?? 255) / 255 : 0;
      lamp.target = on ? 0.18 + 0.82 * brightness : 0;
      if (on) lamp.targetColor.setRGB(...lampColor(state.a), T.SRGBColorSpace);
    }
    for (const thing of things) {
      const state = states[thing.spec.entity];
      const s = state?.s;
      if (thing.spec.kind === "ac") {
        const mode = s && s !== "off" && s !== "unavailable" ? s : null;
        const action = state?.a?.hvac_action;
        thing.active = !!mode && action !== "idle" && action !== "off";
        thing.mode = mode === "heat" || action === "heating" ? "heat" : mode === "dry" || mode === "fan_only" ? "fan" : mode === "auto" ? "auto" : "cool";
        thing.target = mode ? 1 : 0;
        const goal = state?.a?.temperature;
        const text = mode ? (goal != null ? `${Math.round(goal * 2) / 2}°` : "·") : "";
        if (thing.acPin && thing.acPin.dataset.text !== `${text}|${thing.mode}|${!!mode}`) {
          thing.acPin.dataset.text = `${text}|${thing.mode}|${!!mode}`;
          thing.acPin.dataset.mode = mode ? thing.mode : "off";
          thing.acPin.textContent = text;
          thing.acPin.setAttribute("aria-label", thing.spec.entity);
        }
      } else if (thing.spec.kind === "tv") {
        thing.target = ["on", "playing", "paused", "idle", "buffering"].includes(s) ? 1 : 0;
        thing.active = thing.target > 0;
      } else if (thing.spec.kind === "blind") {
        const position = state?.a?.current_position;
        thing.target = position != null ? 1 - position / 100 : s === "closed" ? 1 : 0;
      } else if (thing.spec.kind === "robot") {
        const position = robots.get(thing.spec.entity)?.position;
        thing.pin = overlay.parentElement.querySelector(`[data-robot="${thing.spec.entity}"]`);
        thing.group.visible = !!position;
        if (position?.docked && thing.rest) {
          thing.group.position.copy(thing.rest);
          thing.group.rotation.y = thing.restTurn;
        } else if (position) {
          const [x, z] = at(position.x, position.z);
          thing.group.position.set(x, 0, z);
        } else thing.pin?.removeAttribute("style");
        thing.active = s === "cleaning" || s === "returning";
        thing.target = thing.active ? 1 : 0;
        thing.error = s === "error";
      } else if (thing.spec.kind === "speaker") {
        thing.active = s === "playing";
        thing.target = thing.active ? 1 : 0;
      } else if (thing.spec.kind === "door") {
        thing.target = s === "on" || s === "open" ? 1 : 0;
      }
    }
    for (const floor of floors) {
      floor.userData.target = floor.userData.area && occupied?.has(floor.userData.area) ? 1 : 0;
      const degrees = heat?.get(floor.userData.area);
      floor.userData.heat = degrees == null ? null : new T.Color(heatHex(degrees));
    }
    if (names) for (const thing of acPins) thing.acPin.title = names.get(thing.spec.entity) || "";
    if (labelItems) setLabels(labelItems);
    dirty = true;
  }

  /** Light from the sky: the sun where Home Assistant says it is, or night. */
  function setSky({ azimuth, elevation }) {
    const direction = sunDirection(azimuth, elevation, plan.bearing || 0);
    layBeams(direction);
    sky.target = direction ? clamp01(0.25 + elevation / 25) : 0;
    if (direction) {
      sun.position.copy(direction).multiplyScalar(sunReach);
      sun.target.position.set(0, 0, 0);
      const low = clamp01(1 - elevation / 30);
      sun.color.setRGB(1, 0.93 - 0.18 * low, 0.84 - 0.34 * low);
      // Strong enough for the patches it leaves indoors to read against the light of the sky.
      sky.sunTarget = 5 * clamp01(elevation / 10);
    } else {
      sky.sunTarget = 0;
    }
    dirty = true;
  }

  const approach = (value, target, rate, dt) => value + (target - value) * (1 - Math.exp(-rate * dt));
  let previous = 0;
  let running = false;
  let frame = 0;
  let viewWidth = 0;
  let viewHeight = 0;
  const heatMix = new T.Color();
  const airColors = { heat: new T.Color("#ffab66"), cool: new T.Color("#8cd3ff"), fan: new T.Color("#dfe8f2"), auto: new T.Color("#b9f0d6") };

  function step(timestamp) {
    frame = requestAnimationFrame(step);
    const dt = Math.max(0, Math.min(0.05, (timestamp - previous) / 1000));
    previous = timestamp;
    const time = timestamp / 1000;
    let busy = false;
    if (flight) {
      flight.t = Math.min(1, flight.t + dt / 0.75);
      const ease = 1 - (1 - flight.t) ** 3;
      controls.target.lerpVectors(flight.fromTarget, flight.toTarget, ease);
      camera.position.lerpVectors(flight.fromPosition, flight.toPosition, ease);
      busy = true;
      if (flight.t >= 1) flight = null;
    }
    const moved = controls.update();
    const closer = controls.getDistance() / camera.zoom < homeCloseness * 0.62;
    if (closer !== zoomed) {
      zoomed = closer;
      onZoom(zoomed);
      dirty = true;
    }

    sky.daylight = approach(sky.daylight, sky.target, 2, dt);
    if (Math.abs(sky.daylight - sky.target) > 0.002) busy = true;
    const day = sky.daylight;
    hemisphere.intensity = base.night + (base.day - base.night) * day;
    hemisphere.color.setRGB(0.56 + 0.31 * day, 0.63 + 0.28 * day, 0.86 + 0.14 * day);
    hemisphere.groundColor.setRGB(0.3 + 0.61 * day, 0.31 + 0.55 * day, 0.42 + 0.36 * day);
    moon.intensity = base.moon * (1 - day) ** 2;
    const sunTarget = (sky.sunTarget || 0) * base.sun;
    sun.intensity = approach(sun.intensity, sunTarget, 2, dt);
    if (Math.abs(sun.intensity - sunTarget) > 0.002) busy = true;
    beamMaterial.opacity = BEAM_GLOW * clamp01(sun.intensity / (5 * base.sun));
    beams.visible = openings.length > 0 && beamMaterial.opacity > 0.002;

    for (const lamp of lamps) {
      lamp.level = approach(lamp.level, lamp.target, 7, dt);
      lamp.color.lerp(lamp.targetColor, 1 - Math.exp(-6 * dt));
      if (Math.abs(lamp.level - lamp.target) > 0.002) busy = true;
      const level = lamp.level;
      // The night makes a lamp count for more; by day it only warms its corner.
      const presence = 0.55 + 0.45 * (1 - day);
      lamp.light.color.copy(lamp.color);
      lamp.light.intensity = level * (lamp.spec.kind === "ceiling" ? 9 : 5.5) * presence * base.lamp;
      lamp.glow.material.color.copy(lamp.color);
      lamp.glow.material.opacity = level * 0.95;
      lamp.pool.material.color.copy(lamp.color);
      lamp.pool.material.opacity = level * (0.22 + 0.4 * (1 - day));
      lamp.bulbMaterial.color.copy(level > 0.02 ? lamp.color : OFF);
      if (level > 0.02) lamp.bulbMaterial.color.lerp(WHITE, 0.35);
      if (lamp.shadeMaterial) lamp.shadeMaterial.emissive.copy(lamp.color).multiplyScalar(level * 0.75);
    }

    for (const thing of things) {
      thing.value = approach(thing.value, thing.target, thing.spec.kind === "blind" ? 2.5 : 5, dt);
      if (Math.abs(thing.value - thing.target) > 0.002) busy = true;
      if (thing.spec.kind === "ac") {
        const color = airColors[thing.mode] || airColors.cool;
        thing.stripMaterial.color.copy(thing.value > 0.05 ? color : IDLE_STRIP);
        const flow = thing.active ? thing.value : thing.value * 0.25;
        thing.air.material.opacity = flow * 0.85;
        thing.air.material.color.copy(color);
        if (flow > 0.01) {
          busy = true;
          const positions = thing.air.geometry.attributes.position.array;
          thing.seeds.forEach(([offset, spread, lift], index) => {
            const t = (time * 0.32 + offset) % 1;
            positions[index * 3] = spread * (0.75 + t * 0.8);
            positions[index * 3 + 1] = AC_Y - 0.1 - t * (0.75 + lift * 0.3) + (thing.mode === "heat" ? t * t * 0.3 : 0);
            positions[index * 3 + 2] = 0.22 + t * 1.6;
          });
          thing.air.geometry.attributes.position.needsUpdate = true;
        }
      } else if (thing.spec.kind === "tv") {
        const flicker = thing.value * (0.75 + 0.25 * Math.sin(time * 7.3 + Math.sin(time * 2.1) * 3));
        thing.screenMaterial.color.setRGB(0.04 + 0.42 * flicker, 0.05 + 0.55 * flicker, 0.07 + 0.85 * flicker);
        thing.light.intensity = flicker * 2.4 * (0.4 + 0.6 * (1 - day));
        if (thing.active) busy = true;
      } else if (thing.spec.kind === "blind") {
        const drop = Math.max(0.02, thing.value * WALL);
        thing.fabric.scale.set(thing.along, drop, 0.03);
        thing.fabric.position.set(0, WALL - drop / 2, 0);
        const real = Math.max(0.02, thing.value * DOOR_HEAD);
        thing.shade.scale.set(thing.along, real, 0.03);
        thing.shade.position.set(0, DOOR_HEAD - real / 2, 0);
      } else if (thing.spec.kind === "robot") {
        thing.ledMaterial.color.set(thing.error ? "#ff6b6b" : thing.active ? "#7fd3ff" : "#5ad19a");
        const pulse = (time * 0.55) % 1;
        thing.wake.scale.setScalar(1 + pulse * 1.6);
        thing.wakeMaterial.opacity = thing.value * (1 - pulse) * 0.5;
        if (thing.active && thing.group.visible) busy = true;
      } else if (thing.spec.kind === "speaker") {
        const pulse = (time * 0.8) % 1;
        thing.ring.scale.setScalar(1 + pulse * 2.2);
        thing.ringMaterial.opacity = thing.value * (1 - pulse) * 0.7;
        if (thing.active) busy = true;
      } else if (thing.spec.kind === "door") {
        thing.hinge.rotation.y = -thing.value * 1.35;
      }
    }

    for (const floor of floors) {
      const data = floor.userData;
      data.glow = approach(data.glow, data.target, 3, dt);
      if (Math.abs(data.glow - data.target) > 0.002) busy = true;
      floor.material.emissive.setRGB(0.25 * data.glow, 0.4 * data.glow, 0.85 * data.glow);
      // The temperature map tints each floor towards the colour of its temperature.
      heatMix.copy(data.base);
      if (data.heat) heatMix.lerp(data.heat, 0.62);
      if (!floor.material.color.equals(heatMix)) {
        floor.material.color.lerp(heatMix, 1 - Math.exp(-5 * dt));
        if (Math.abs(floor.material.color.r - heatMix.r) + Math.abs(floor.material.color.g - heatMix.g) + Math.abs(floor.material.color.b - heatMix.b) > 0.004) busy = true;
        else floor.material.color.copy(heatMix);
      }
      floor.material.emissiveIntensity = data.glow > 0 ? 0.18 + 0.06 * Math.sin(time * 2) : 0;
      if (data.target > 0) busy = true;
    }

    if (moved || busy || dirty) {
      renderer.render(scene, camera);
      placeLabels(viewWidth, viewHeight);
      placePins();
      dirty = false;
    }
  }

  function resize() {
    measureLabels = true;
    const rect = canvas.parentElement.getBoundingClientRect();
    viewWidth = Math.max(1, rect.width);
    viewHeight = Math.max(1, rect.height);
    renderer.setSize(viewWidth, viewHeight, false);
    camera.aspect = viewWidth / viewHeight;
    // A narrow phone sees the whole house by standing further back.
    camera.fov = viewWidth < viewHeight ? 46 : 34;
    camera.updateProjectionMatrix();
    if (!userMoved) resetView();
    else camera.clearViewOffset();
    dirty = true;
  }
  const observer = new ResizeObserver(resize);
  observer.observe(canvas.parentElement);
  resize();

  function start() {
    if (running) return;
    running = true;
    previous = performance.now();
    frame = requestAnimationFrame(step);
  }
  function stop() {
    running = false;
    cancelAnimationFrame(frame);
  }
  const onVisibility = () => (document.hidden ? stop() : start());
  document.addEventListener("visibilitychange", onVisibility);
  start();

  return {
    update,
    setSky,
    setTheme,
    resetView,
    focusRoom,
    dispose() {
      stop();
      clearTimeout(pendingTap);
      for (const thing of acPins) thing.acPin.remove();
      observer.disconnect();
      document.removeEventListener("visibilitychange", onVisibility);
      canvas.removeEventListener("pointerdown", onDown);
      canvas.removeEventListener("pointerup", onUp);
      controls.dispose();
      for (const label of labels.values()) label.el.remove();
      for (const thing of disposables) thing.dispose?.();
      renderer.dispose();
    },
  };
}
