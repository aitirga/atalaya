// The picture (or PDF) that was copied last, for a page that takes files: from a paste (⌘V, Ctrl+V), which works
// everywhere, or asked for by a button, which browsers only allow over https and may ask the person about.

const EXTENSION = { "image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "application/pdf": "pdf" };
const wanted = (type) => type === "application/pdf" || (type.startsWith("image/") && type !== "image/svg+xml");
const named = (blob, type, name) => new File([blob], `${name}.${EXTENSION[type] || type.split("/")[1]}`, { type });

/** Whether a button can ask for what was copied. */
export const canAskClipboard = () => typeof navigator.clipboard?.read === "function";

/** The pictures and PDFs of a paste event. A copied picture has no name of its own: `name` is given to it. */
export function pastedFiles(event, name) {
  const files = [...(event.clipboardData?.files || [])].filter((file) => wanted(file.type));
  return files.map((file) => (!file.name || /^image\.\w+$/i.test(file.name) ? named(file, file.type, name) : file));
}

/** The pictures copied last, asked of the browser: from a click only. Empty when what was copied is something else. */
export async function copiedFiles(name) {
  const files = [];
  for (const item of await navigator.clipboard.read()) {
    const type = item.types.find((one) => EXTENSION[one]) || item.types.find(wanted);
    if (type) files.push(named(await item.getType(type), type, name));
  }
  return files;
}

/** Whether a paste is for a field being written in, not for the page. */
export const pastesInField = (event) => !!event.target?.closest?.("input, textarea, select, [contenteditable]");
