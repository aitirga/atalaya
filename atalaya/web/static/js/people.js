// The household's people as the page draws them, for any view: a colour each (always the same for the same
// person), their initial in it, a row of them, and the chips that choose whose things are shown. «Mi lista»
// (tv.js) and the channels each person follows (views/creators.js) use them. Names only, never where anybody is.

import { html } from "../vendor/preact-htm.js";
import { Icon } from "./icons.js";
import { store } from "./store.js";

const PERSON_COLOURS = ["#3b82c4", "#d9774a", "#2f9e78", "#c4508e", "#b8902a", "#4f9bb0"];

/** A colour for each person (or anything with an id), from the id, so the same one always looks the same. */
export function personColour(id = "") {
  let sum = 0;
  for (const char of id) sum = (sum * 31 + char.charCodeAt(0)) >>> 0;
  return PERSON_COLOURS[sum % PERSON_COLOURS.length];
}

/** The household by name ({ id, name }), as the server sends it. */
export const household = () => store.tvPeople || [];

/** Who this device belongs to (a person entity), or null when nobody is recognised on it. */
export const me = () => store.viewer?.person || null;

/** How a person is called: the household's list, else their Home Assistant name, else their id. */
export function personName(id) {
  if (!id) return "";
  return household().find((person) => person.id === id)?.name || store.states?.[id]?.a?.friendly_name || id.replace(/^person\./, "");
}

/** Somebody's initial in their colour; `size`: "s" (20 px, the default), "m" (28) or "l" (40). */
export function Avatar({ id, name, label, size = "s" }) {
  if (!id) return null;
  const shown = name || personName(id);
  return html`<span class=${`tv-avatar avatar ${size}`} style=${{ "--who": personColour(id) }} title=${label || shown} aria-label=${label || shown}>${shown.slice(0, 1).toUpperCase()}</span>`;
}

/** Several people overlapping, at most `max` and «+2» for the rest; `house` adds the house's own mark. */
export function AvatarStack({ ids = [], max = 3, house = false, label }) {
  const shown = ids.slice(0, max);
  if (!shown.length && !house) return null;
  return html`<span class="avatar-stack" role="img" aria-label=${label || ids.map(personName).join(", ")}>
    ${house && html`<span class="avatar s house"><${Icon} name="home" /></span>`}
    ${shown.map((id) => html`<${Avatar} key=${id} id=${id} />`)}
    ${ids.length > max && html`<span class="avatar s more">+${ids.length - max}</span>`}
  </span>`;
}

/**
 * Chips to choose whose things are shown: `options` [{ id, label, icon?, person? }] (a person's shows their
 * initial), the `chosen` id pressed. Nothing is drawn with fewer than two options.
 */
export function WhoseChips({ options, chosen, onPick, label, small = true }) {
  if (options.length < 2) return null;
  return html`<div class="chips whose" role="group" aria-label=${label}>
    ${options.map(
      (option) => html`<button type="button" key=${option.id} class=${`chip${small ? " small" : ""}`} aria-pressed=${String(option.id === chosen)} onClick=${() => onPick(option.id)}>
        ${option.person ? html`<${Avatar} id=${option.person} />` : option.icon && html`<${Icon} name=${option.icon} />`}${option.label}
      </button>`,
    )}
  </div>`;
}
