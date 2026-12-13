import { html, render } from "../vendor/preact-htm.js";
import { Spotify } from "./spotify.js";

const lang = navigator.language.startsWith("en") ? "en" : "es";
document.documentElement.lang = lang;
const open = () => {
  const token = location.hash.slice(1);
  render(html`<${Spotify} key=${token} token=${token} lang=${lang} />`, document.getElementById("music"));
};
open();
addEventListener("hashchange", open);
