// Compra in two panels: the shopping list (shopping.js) and the house's shared expenses (split.js), what
// gets bought and who paid for it. The switch at the top says what each holds: what is left to buy, and
// who owes whom.

import { html } from "../../vendor/preact-htm.js";
import { t } from "../i18n.js";
import { PanelBody, PanelSwitch, usePanel } from "../panels.js";
import { useStore } from "../store.js";
import { ShoppingView } from "./shopping.js";
import { SplitPanel, splitHint, useSplit } from "./split.js";

const PANELS = [
  { id: "", title: "shop.panel", icon: "cart" },
  { id: "gastos", title: "split.panel", icon: "users", tone: "ok" },
];

export function CompraView() {
  const store = useStore();
  useSplit(); // loaded here too, so the switch can say who owes whom before the panel is opened
  const panel = usePanel(PANELS);
  const todo = store.shopping.items.filter((item) => !item.done).length;
  const hints = {
    "": todo ? t("shop.panel_hint", { n: todo }) : t("shop.panel_none"),
    gastos: splitHint(store.split),
  };
  const panels = PANELS.map((item) => ({ ...item, title: t(item.title), hint: hints[item.id] }));
  return html`
    <${PanelSwitch} route="compra" panels=${panels} current=${panel.id} label=${t("tab.shopping")} />
    <${PanelBody} id=${panel.id} step=${panel.step}>
      ${panel.id === "gastos" ? html`<${SplitPanel} />` : html`<${ShoppingView} />`}
    <//>
  `;
}
