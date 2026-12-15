// webOS may change "HDMI 1" to "PC" while Windows wakes, or report a stale name for another port.
const TV_ON = new Set(["on", "playing", "paused", "idle", "buffering"]);

export function showsPc(pc, tv) {
  if (!pc) return false;
  if (!tv) return !!pc.on_tv;
  if (!TV_ON.has(tv.s)) return false;
  const a = tv.a || {};
  if (pc.input_app && a.app_id) return pc.input_app === a.app_id;
  return !!pc.input && a.source === pc.input;
}

// A player can open successfully while the TV is still on another input.
export function pcInputNotice(answer) {
  if (!answer || answer.superseded) return null;
  if (answer.late) return "pc.tv_off";
  if (answer.tv_on && !answer.input) return "pc.no_input";
  if (answer.shown === false || answer.error) return "pc.input_failed";
  if (answer.tv_on === false) return "pc.tv_off";
  if (answer.wake_failed) return "pc.wake_failed";
  if (answer.woke) return "pc.waking";
  return null;
}
