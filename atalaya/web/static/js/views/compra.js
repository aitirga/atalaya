// Shopping, shared spending and the owner’s private work reports.
import { html } from "../../vendor/preact-htm.js";
import { t } from "../i18n.js";
import { PanelBody, PanelSwitch, usePanel } from "../panels.js";
import { useStore } from "../store.js";
import { canSeeExpenses, WorkExpenses } from "./expenses.js";
import { ShoppingView } from "./shopping.js";
import { SplitPanel, splitHint, useSplit } from "./split.js";

const PANELS = [
  { id: "", title: "shop.panel", icon: "cart" },
  { id: "gastos", title: "split.panel", icon: "users", tone: "ok" },
];

export function CompraView() {
  const store = useStore();
  useSplit(); // loaded here too, so the switch can say who owes whom before the panel is opened
  const work = canSeeExpenses();
  const available = work ? [...PANELS, { id: "trabajo", title: "shop.work", icon: "receipt" }] : PANELS;
  const panel = usePanel(available);
  const todo = store.shopping.items.filter((item) => !item.done).length;
  const hints = {
    "": todo ? t("shop.panel_hint", { n: todo }) : t("shop.panel_none"),
    gastos: splitHint(store.split),
    trabajo: t("shop.work_hint"),
  };
  const panels = available.map((item) => ({ ...item, title: t(item.title), hint: hints[item.id] }));
  return html`
    <${PanelSwitch} route="compra" panels=${panels} current=${panel.id} label=${t("tab.shopping")} />
    <${PanelBody} id=${panel.id} step=${panel.step}>
      ${panel.id === "trabajo" && work ? html`<${WorkExpenses} />` : panel.id === "gastos" ? html`<${SplitPanel} />` : html`<${ShoppingView} />`}
    <//>
  `;
}
