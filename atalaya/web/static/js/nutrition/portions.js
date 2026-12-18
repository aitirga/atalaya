// How people count each kind of food: eggs by the unit, oil by the spoon, milk by the glass, rice
// by the plate. The weights are household references, editable in grams, never part of the catalog.

const fold = (text) =>
  (text || "")
    .toLowerCase()
    .normalize("NFKD")
    .replace(/[̀-ͯ]/g, "");

/** A unit with its singular and plural, and the grams of one. */
const unit = (one, many, grams) => ({ one, many, grams });

// Units for countable foods, most specific first. Each matches words of the Spanish name or the
// English USDA description.
const COUNTED = [
  [/clara/, unit("clara", "claras", 33)],
  [/huevo|egg\b|eggs\b/, unit("huevo", "huevos", 50)],
  [/platano|banana/, unit("plátano", "plátanos", 120)],
  [/manzana|\bapples?\b(?! ?juice)/, unit("manzana", "manzanas", 150)],
  [/naranja|\boranges?\b(?! ?juice)/, unit("naranja", "naranjas", 140)],
  [/mandarina|tangerine/, unit("mandarina", "mandarinas", 70)],
  [/kiwi/, unit("kiwi", "kiwis", 80)],
  [/\bperas?\b|\bpears?\b/, unit("pera", "peras", 140)],
  [/melocoton|peach/, unit("melocotón", "melocotones", 140)],
  [/aguacate|avocado/, unit("aguacate", "aguacates", 140)],
  [/tomate(?! frito)(?!.*salsa)|tomato(?!.*sauce)/, unit("tomate", "tomates", 120)],
  [/yogur|yogurt/, unit("yogur", "yogures", 125)],
  [/galleta|cookie|biscuit/, unit("galleta", "galletas", 8)],
  [/tostada|toast/, unit("tostada", "tostadas", 30)],
  [/\bpan\b|bread/, unit("rebanada", "rebanadas", 40)],
  [/jamon|\bham\b/, unit("loncha", "lonchas", 15)],
  [/pavo|turkey/, unit("loncha", "lonchas", 10)],
  [/(queso|cheese)(?!.*(cottage|rallad|parmesan|crema|untar|fresco batido|grated|spread))/, unit("loncha", "lonchas", 20)],
  [/sushi|nigiri|maki/, unit("pieza", "piezas", 30)],
  [/pizza/, unit("porción", "porciones", 110)],
  [/croqueta/, unit("croqueta", "croquetas", 30)],
  [/tortilla de patata|tortilla espanola/, unit("pincho", "pinchos", 120)],
  [/tortilla|omelet/, unit("tortilla", "tortillas", 100)],
  [/sandia|watermelon/, unit("rodaja", "rodajas", 200)],
  [/\bpina\b|pineapple/, unit("rodaja", "rodajas", 80)],
  [/\bmelon\b|cantaloupe/, unit("rodaja", "rodajas", 150)],
  [/zanahoria|carrot/, unit("zanahoria", "zanahorias", 80)],
  [/\bajos?\b|garlic/, unit("diente", "dientes", 5)],
  [/atun|tuna/, unit("lata", "latas", 56)],
  [/\bonzas?\b|chocolate/, unit("onza", "onzas", 10)],
];

// Drinks: containers with their millilitres. Grams equal millilitres here (water density).
const GLASSES = {
  taza: { label: "Taza", many: "tazas", ml: 200, shape: "cup" },
  tacita: { label: "Café solo", many: "cafés solos", ml: 40, shape: "cup" },
  vaso: { label: "Vaso", many: "vasos", ml: 250, shape: "glass" },
  copa: { label: "Copa", many: "copas", ml: 125, shape: "wine" },
  cana: { label: "Caña", many: "cañas", ml: 200, shape: "beer" },
  lata: { label: "Lata", many: "latas", ml: 330, shape: "can" },
  botella: { label: "Botella", many: "botellas", ml: 500, shape: "bottle" },
};
const DRINKS = [
  [/cafe|coffee|espresso/, ["tacita", "taza", "vaso"]],
  [/\bte\b|infusion|\btea\b/, ["taza", "vaso"]],
  [/vino|wine|cava|champan/, ["copa", "botella"]],
  [/cerveza|beer/, ["cana", "lata", "botella"]],
  [/refresco|\bcola\b|\bsoda\b|tonica|carbonated/, ["vaso", "lata", "botella"]],
  [/leche|milk|bebida de|kefir|batido|smoothie|shake/, ["taza", "vaso"]],
  [/zumo|juice|\bagua\b|\bwater\b|bebida|beverage|drink|caldo|broth/, ["vaso", "botella"]],
];

// Spoonfuls in grams: a teaspoon is a third of a tablespoon.
const SPOONED = [
  [/aceite|\boils?\b/, 10],
  [/mantequilla|butter(?!milk)/, 12],
  [/miel|honey|sirope|syrup|mermelada|jam\b/, 20],
  [/crema de cacahuete|peanut butter|tahini|nocilla|nutella/, 16],
  [/azucar|sugar/, 12],
  [/\bsal\b|\bsalt\b/, 6],
  [/pimienta|pepper,? (black|white)|especia|spice|canela|cinnamon|oregano|pimenton/, 3],
  [/vinagre|vinegar|salsa de soja|soy sauce|mayonesa|mayonnaise|ketchup|mostaza|mustard|salsa\b|sauce|alinho|dressing/, 15],
  [/chia|sesamo|sesame|semillas|seeds|linaza|flax|cacao en polvo|cocoa/, 10],
  [/\bnata\b|heavy cream|sour cream|whipped cream/, 15],
  [/limon|lemon|\blima\b|\blime\b/, 15],
];

const HANDFUL = /almendra|anacardo|nuez|nueces|pistacho|cacahuete|avellana|frutos secos|almond|cashew|walnut|pistachio|peanut|hazelnut|nuts|pipas|pasas|raisin/;
const BOWL = /arandano|frambuesa|fresa|cereza|uva|blueberr|raspberr|strawberr|cherr|grape|cereales|cereal|granola|muesli|copos|oats|avena|ensalada|salad|sopa|soup|gazpacho|crema de/;
const PLATE = /arroz|rice|pasta|espagueti|macarron|spaghetti|noodle|fideo|yakisoba|ramen|quinoa|cuscus|couscous|lenteja|lentil|garbanzo|chickpea|alubia|judia|bean|patata|potato|boniato|pure|verdura|vegetable|brocoli|broccoli|coliflor|cauliflower|espinaca|spinach|calabacin|zucchini|pisto|paella|guiso|estofado|lasaña|lasagna|risotto/;
const PIECE = /pollo|chicken|pechuga|cerdo|pork|ternera|beef|buey|cordero|lamb|filete|steak|lomo|solomillo|hamburguesa|burger|salmon|bacalao|cod\b|merluza|hake|dorada|lubina|pescado|fish|gamba|shrimp|prawn|calamar|squid|tofu|tempeh|seitan|salchicha|sausage/;
const RAW = /crudo|cruda|seco|seca|\braw\b|dry|dried|harina|flour|copos|oats/;

/** The unit a countable food is counted in. */
function counted(name) {
  for (const [re, u] of COUNTED) if (re.test(name)) return u;
  return null;
}

/**
 * What a food's amount control looks like. `kind` picks the component: count, drink, spoon,
 * handful, bowl, plate, piece or weight. Every kind also keeps the plain gram field.
 */
export function portionOf(food) {
  const name = fold(food?.name);
  const serving = food?.serving > 0 ? food.serving : null;
  for (const [re, keys] of DRINKS)
    if (re.test(name) && !/en polvo|powder|grano|bean|limon|lemon|\blima\b|\blime\b/.test(name))
      return { kind: "drink", glasses: keys.map((k) => ({ key: k, ...GLASSES[k] })), step: 50 };
  for (const [re, grams] of SPOONED)
    if (re.test(name))
      return {
        kind: "spoon",
        units: [unit("cucharadita", "cucharaditas", Math.round((grams / 3) * 10) / 10), unit("cucharada", "cucharadas", grams)],
      };
  if (HANDFUL.test(name)) return { kind: "handful", unit: unit("puñado", "puñados", 25) };
  const each = counted(name);
  // A label's serving replaces the household unit when they are about the same size (one yogurt),
  // and becomes «ración» when it holds several (four biscuits).
  if (each)
    return {
      kind: "count",
      unit: !serving ? each : serving / each.grams < 1.6 && serving / each.grams > 0.6 ? { ...each, grams: serving } : unit("ración", "raciones", serving),
    };
  if (serving) return { kind: "count", unit: unit("ración", "raciones", serving) };
  const plate = PLATE.exec(name),
    piece = PIECE.exec(name);
  // «Yakisoba de pollo» is a plate, «pechuga de pollo» a piece: the first word decides.
  if (piece && !(plate && plate.index < piece.index))
    return {
      kind: "piece",
      sizes: [
        { label: "Pequeño", grams: 100 },
        { label: "Mediano", grams: 150 },
        { label: "Grande", grams: 220 },
      ],
    };
  if (plate && !RAW.test(name)) {
    const base = food?.grams > 30 && food.grams < 400 ? food.grams : 180;
    return {
      kind: "plate",
      sizes: [
        { label: "Guarnición", grams: Math.round(base * 0.5), fill: 0.35 },
        { label: "Ración", grams: base, fill: 0.65 },
        { label: "Plato lleno", grams: Math.round(base * 1.6), fill: 0.95 },
      ],
    };
  }
  if (BOWL.test(name))
    return {
      kind: "bowl",
      sizes: RAW.test(name)
        ? [
            { label: "Poco", grams: 30 },
            { label: "Cuenco", grams: 45 },
            { label: "Mucho", grams: 70 },
          ]
        : [
            { label: "Puñado", grams: 50 },
            { label: "Cuenco", grams: 120 },
            { label: "Bol grande", grams: 250 },
          ],
    };
  return { kind: "weight", presets: [25, 50, 100, 150, 200, 300] };
}

const round = (x, step) => Math.round(x / step) * step;

/** How many units `grams` makes, rounded to halves. */
export const units = (grams, u) => round((grams || 0) / u.grams, 0.5);

/** «2 huevos», «½ aguacate», «1,5 cucharadas». */
export function amount(n, u) {
  const text = n === 0.5 ? "½" : n.toLocaleString("es-ES", { maximumFractionDigits: 1 });
  return text + " " + (n > 0 && n <= 1 ? u.one : u.many);
}

/** The unit grams used for `count` steps: halves for big things, whole ones for small. */
export const stepOf = (u) => (u.grams >= 60 ? 0.5 : 1);

/** Grams after moving `delta` units, never below one step. */
export function bump(grams, u, delta) {
  const step = stepOf(u);
  const now = Math.max(0, round((grams || 0) / u.grams, step));
  return Math.round(Math.max(step, now + delta * step) * u.grams * 10) / 10;
}

/** Which preset matches the current grams, if any (within 3 %). */
export const chosen = (grams, list) => list.findIndex((p) => Math.abs((p.grams ?? p.ml) - grams) <= Math.max(1, grams * 0.03));

/** A meal's slot from words in a description: «una cena con…» → Cena. */
export function slotOf(text) {
  const t = fold(text);
  if (/\bdesayun/.test(t)) return "Desayuno";
  if (/\bmerienda|\bmerend/.test(t)) return "Merienda";
  if (/\bcena\b|\bcenar|\bcene\b|\bcenamos/.test(t)) return "Cena";
  if (/\bcomida\b|\balmuerzo|\balmorz|\bcomer\b|\bcomimos/.test(t)) return "Comida";
  return null;
}

/** Text that describes a meal rather than names one food: worth sending to the AI. */
export function descriptive(text) {
  const t = fold(text).trim();
  if (!t || /^\d+$/.test(t)) return false;
  const words = t.split(/\s+/);
  return words.length >= 4 || /\d/.test(t) || /[,;+]| con | y | de postre|un poco|medio|media/.test(" " + t + " ");
}

/**
 * A slider whose marks (guarnición, ración, plato lleno…) sit evenly along the track whatever their
 * grams: the scale is linear between neighbouring marks. Positions run from 0 to 1.
 */
export function scale(marks, max, min = 0) {
  const knots = [min, ...marks, max].map((g, i, all) => ({ g, p: i / (all.length - 1) }));
  const step = max > 600 ? 10 : max > 120 ? 5 : 1;
  const at = (x, key, other) => {
    for (let i = 1; i < knots.length; i++) {
      const a = knots[i - 1],
        b = knots[i];
      if (x <= b[key] || i === knots.length - 1) {
        const t = b[key] === a[key] ? 0 : (x - a[key]) / (b[key] - a[key]);
        return a[other] + Math.min(1, Math.max(0, t)) * (b[other] - a[other]);
      }
    }
    return knots[0][other];
  };
  return {
    step,
    marks: knots.slice(1, -1),
    position: (grams) => at(Math.min(max, Math.max(min, grams || 0)), "g", "p"),
    /** Grams at a position, drawn to the nearest mark within `pull` of it, else rounded to the step. */
    grams(position, pull = 0.035) {
      const near = knots.slice(1, -1).find((k) => Math.abs(k.p - position) <= pull);
      if (near) return near.g;
      return Math.max(step, Math.round(at(position, "p", "g") / step) * step);
    },
  };
}
