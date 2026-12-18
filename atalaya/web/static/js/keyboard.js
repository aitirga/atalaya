// Whether a phone's on-screen keyboard is up. Android only: index.html asks it to shrink the window
// for its keyboard (interactive-widget=resizes-content), so the keyboard shows as the window getting
// shorter at the same width. An iPhone ignores that and leaves the window as it is (Safari pans the
// page to the field itself), so there this never fires and nothing changes.
//
// While it is up the page's root has the class "keyboard" (app.css hides the bottom bar, which would
// otherwise ride on top of the keyboard).

const SHORTER = 120; // px: less than this is a browser bar folding away, not a keyboard
const listeners = new Set();
let width = innerWidth;
let full = innerHeight;
let up = false;

addEventListener("resize", () => {
  if (innerWidth !== width) {
    // Turned sideways or back: start measuring again.
    width = innerWidth;
    full = innerHeight;
  }
  full = Math.max(full, innerHeight);
  const now = innerHeight < full - SHORTER;
  if (now === up) return;
  up = now;
  document.documentElement.classList.toggle("keyboard", up);
  for (const listener of listeners) listener(up);
});

/** Calls back with true when the keyboard comes up and false when it goes; returns the unsubscribe. */
export function onKeyboard(listener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}
