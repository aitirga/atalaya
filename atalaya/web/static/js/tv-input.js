// The Apple TV replaces the whole text field. Keep just the latest unsent edit,
// never let a slow earlier write arrive last, and flush before sending Select.
export function remoteText(write, select, report, delay = 120) {
  let timer = null, pending = null, writing = false, confirming = false, stopped = false, failed = false;
  const flush = async () => {
    clearTimeout(timer);
    timer = null;
    if (writing || stopped) return;
    writing = true;
    try {
      while (pending !== null && timer === null && !stopped) {
        const value = pending;
        pending = null;
        try {
          await write(value);
          failed = false;
        } catch {
          failed = true;
        }
        if (pending === null && !stopped) report(failed);
      }
      if (confirming && pending === null && !stopped) {
        confirming = false;
        if (!failed) await select();
      }
    } finally {
      writing = false;
      if (pending !== null && timer === null && !stopped) void flush();
    }
  };
  return {
    change(value, now = false) {
      pending = value;
      confirming = false;
      clearTimeout(timer);
      if (now) return flush();
      timer = setTimeout(flush, delay);
    },
    submit(value) {
      if (failed && !writing) pending = value;
      confirming = true;
      return flush();
    },
    stop() {
      stopped = true;
      clearTimeout(timer);
    },
  };
}

// Held arrows can repeat for as long as a finger is down. Drop automatic
// repeats while one request is outstanding so they cannot pile up after release.
export function holdArrow(press, after = 420, every = 170) {
  let busy = false, interval;
  const tick = async () => {
    if (busy) return;
    busy = true;
    try {
      await press();
    } finally {
      busy = false;
    }
  };
  void tick();
  const timer = setTimeout(() => {
    void tick();
    interval = setInterval(tick, every);
  }, after);
  return () => {
    clearTimeout(timer);
    clearInterval(interval);
  };
}
