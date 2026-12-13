// Where the sun can get into the house: the heights of its windows and glass doors, and which of
// them have the sky on the other side. Plain geometry over the plan's grid, no three.js.

export const WINDOW_SILL = 0.9;
export const WINDOW_HEAD = 2.1;
export const DOOR_HEAD = 2.15;
export const OPEN_AIR = new Set(["grass", "deck"]); // floors with the sky over them

/**
 * The openings the sun can come in through: each window, glass door or doorway cell with the sky on one
 * side (the outside of the plan, or a balcony or terrace open to it) and a room on the other. `sides`
 * names the sides of the plan the sun reaches (all of them when null). Each one says which way is out
 * and how high its opening goes.
 */
export function sunOpenings(grid, rooms = [], sides = null) {
  const glyph = (px, pz) => grid[pz]?.[px] ?? " ";
  const SIDES = [["north", 0, -1], ["south", 0, 1], ["east", 1, 0], ["west", -1, 0]];
  const reached = (side) => !sides || sides.has(side);
  const skyAt = (px, pz) => SIDES.some(([side, dx, dz]) => glyph(px + dx, pz + dz) === " " && reached(side));
  // A room out in the open: a lawn or a deck, or a balcony, whose railing gives onto the sky.
  const open = rooms.filter((room) => {
    if (OPEN_AIR.has(room.floor)) return true;
    for (let pz = room.z - 1; pz <= room.z + room.d; pz++)
      for (let px = room.x - 1; px <= room.x + room.w; px++) if (glyph(px, pz) === "=" && skyAt(px, pz)) return true;
    return false;
  });
  const inOpenRoom = (px, pz) => open.some((room) => px >= room.x && px < room.x + room.w && pz >= room.z && pz < room.z + room.d);
  const floor = (px, pz) => glyph(px, pz) === "." || glyph(px, pz) === "o";
  const found = [];
  grid.forEach((row, pz) => {
    [...row].forEach((kind, px) => {
      if (kind !== "W" && kind !== "G" && kind !== "+") return;
      for (const [side, dx, dz] of SIDES) {
        const outside = glyph(px + dx, pz + dz) === " " ? reached(side) : floor(px + dx, pz + dz) && inOpenRoom(px + dx, pz + dz);
        if (!outside || !floor(px - dx, pz - dz) || inOpenRoom(px - dx, pz - dz)) continue;
        found.push({ x: px, z: pz, out: [dx, dz], sill: kind === "W" ? WINDOW_SILL : 0, head: kind === "W" ? WINDOW_HEAD : DOOR_HEAD });
        break;
      }
    });
  });
  return found;
}
