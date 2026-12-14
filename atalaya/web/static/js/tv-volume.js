// An explicit change of the master level applies only to the source actually on screen.
// Absolute commands are idempotent if Apple TV and the TV share a receiver over CEC.
export function volumeTargets(now, roles) {
  const targets = [{ entity: roles.media, name: "TV" }];
  if (now?.onPc && now.pc?.online) {
    const { audio, page } = now.pc.state || {};
    if (Number.isFinite(audio?.windows)) targets.push({ target: "windows", name: "Windows" });
    if (Number.isFinite(page?.video?.volume)) targets.push({ target: "player", name: page.player === "mpv" ? "mpv" : "Chrome" });
  } else if (now?.onBox && roles.streamer && roles.streamer !== roles.media && (now.box?.supported_features & 4)) {
    targets.push({ entity: roles.streamer, name: "Apple TV" });
  }
  return targets;
}
