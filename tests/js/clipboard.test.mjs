import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const source = await readFile(new URL("../../atalaya/web/static/js/clipboard.js", import.meta.url), "utf8");
const { canAskClipboard, copiedFiles, pastedFiles } = await import(`data:text/javascript;base64,${Buffer.from(source).toString("base64")}`);

const file = (name, type) => new File(["x"], name, { type });
const withClipboard = (clipboard) => Object.defineProperty(globalThis, "navigator", { value: { clipboard }, configurable: true });
const item = (...types) => ({ types, getType: async (type) => new Blob([type], { type }) });

test("a paste gives its pictures and PDFs, and a copied picture gets a name", () => {
  const event = { clipboardData: { files: [file("image.png", "image/png"), file("luz.pdf", "application/pdf"), file("notes.txt", "text/plain")] } };
  assert.deepEqual(pastedFiles(event, "Imagen pegada").map((one) => [one.name, one.type]), [["Imagen pegada.png", "image/png"], ["luz.pdf", "application/pdf"]]);
  assert.deepEqual(pastedFiles({ clipboardData: null }, "x"), []);
});

test("the button takes the picture among what was copied, and nothing when it is only text", async () => {
  withClipboard({ read: async () => [item("text/html", "image/svg+xml", "image/png")] });
  assert.equal(canAskClipboard(), true);
  const [picture, ...rest] = await copiedFiles("Imagen pegada");
  assert.equal(rest.length, 0);
  assert.equal(picture.type, "image/png");
  assert.equal(await picture.text(), "image/png");
  withClipboard({ read: async () => [item("text/plain")] });
  assert.deepEqual(await copiedFiles("x"), []);
  withClipboard(undefined); // plain http
  assert.equal(canAskClipboard(), false);
});
