// A choice among options as a row of pills, never a dropdown: every option stays in sight and takes one tap.
// `options` are values, or { value, label, icon, hint }. A long row scrolls sideways; `wrap` lets it break into lines.
// Arrow keys move the choice, as in any radio group.

import { html } from "../vendor/preact-htm.js";
import { Icon } from "./icons.js";

const optionOf = (option) => (option !== null && typeof option === "object" ? option : { value: option, label: String(option) });

export function Pills({ options, value, onChange, label, disabled = false, wrap = false, className = "" }) {
  const list = options.map(optionOf);
  const index = list.findIndex((option) => String(option.value) === String(value));
  const onKeyDown = (event) => {
    const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
    if (!step || disabled || !list.length) return;
    event.preventDefault();
    const next = (Math.max(index, 0) + step + list.length) % list.length;
    onChange(list[next].value);
    requestAnimationFrame(() => event.currentTarget?.children[next]?.focus());
  };
  return html`<div class=${`choice${wrap ? " wrap" : ""} ${className}`} role="radiogroup" aria-label=${label} onKeyDown=${onKeyDown}>
    ${list.map((option, i) => {
      const on = i === index;
      return html`<button
        type="button"
        role="radio"
        key=${String(option.value)}
        aria-checked=${on ? "true" : "false"}
        tabindex=${on || (index < 0 && i === 0) ? 0 : -1}
        class=${`choice-pill${on ? " on" : ""}`}
        disabled=${disabled}
        title=${option.title || null}
        onClick=${() => !on && onChange(option.value)}
      >
        ${option.icon && html`<${Icon} name=${option.icon} />`}<span>${option.label}</span>${option.hint && html`<small>${option.hint}</small>`}
      </button>`;
    })}
  </div>`;
}
