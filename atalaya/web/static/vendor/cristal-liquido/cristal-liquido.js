/* ==========================================================================
   cristal-liquido.js v1.1.0 — refracción, indicador líquido y morph icono ↔ texto
   Origen: ~/.claude/skills/cristal-liquido (no editar la copia vendorizada: actualizar desde la skill)
   Sin dependencias. Expone window.LiquidGlass. Requiere cristal-liquido.css.

   LiquidGlass.refract(el)            refracción real en el borde (Chromium)
   LiquidGlass.tabs(nav, {onChange})  indicador que se estira y se arrastra
   LiquidGlass.expand(btn, open?)     icono → icono + texto
   LiquidGlass.morph(el, state)       una cara sustituye a otra (icono ⇄ texto)
   LiquidGlass.split(el)              letras en cascada para el morph
   LiquidGlass.compactOnScroll(scroller, el)  añade .is-compact al bajar
   LiquidGlass.auto(root?)            inicializa todo lo marcado en el DOM
   ========================================================================== */
(function (global) {
  'use strict';

  const SVG_NS = 'http://www.w3.org/2000/svg';
  const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
  const mq = (q) => typeof matchMedia === 'function' && matchMedia(q).matches;
  const reducedMotion = () => mq('(prefers-reduced-motion: reduce)');
  const reducedTransparency = () => mq('(prefers-reduced-transparency: reduce)');
  const cssNum = (cs, name, dflt) => {
    const v = parseFloat(cs.getPropertyValue(name));
    return Number.isFinite(v) ? v : dflt;
  };

  /* Solo Blink aplica filtros SVG (url()) dentro de backdrop-filter.
     Safari/WebKit (incl. Chrome en iOS) y Firefox se quedan en blur + tono. */
  const supportsRefraction = (() => {
    if (typeof navigator === 'undefined' || typeof CSS === 'undefined') return false;
    const brands = navigator.userAgentData && navigator.userAgentData.brands;
    const blink = brands ? brands.some((b) => /Chromium/i.test(b.brand))
                         : /\b(Chrome|Chromium|Edg)\/\d+/.test(navigator.userAgent) && !/\b(CriOS|FxiOS|EdgiOS)\b/.test(navigator.userAgent);
    return blink && CSS.supports('backdrop-filter', 'url(#x)');
  })();

  /* ------------------------------------------------------------------------
     Mapa de desplazamiento
     R = desplazamiento X, G = desplazamiento Y (128 = nada).
     Solo la banda del bisel (bezel px desde el borde) desplaza; el centro
     queda neutro. Dirección: normal del rectángulo redondeado (SDF).
     ------------------------------------------------------------------------ */
  const mapCache = new Map();
  let canvas;

  function displacementMap(w, h, r, bezel, res) {
    const key = [w, h, r, bezel, res].join('x');
    if (mapCache.has(key)) return mapCache.get(key);
    const W = Math.max(2, Math.round(w * res));
    const H = Math.max(2, Math.round(h * res));
    canvas = canvas || document.createElement('canvas');
    canvas.width = W; canvas.height = H;
    const ctx = canvas.getContext('2d');
    const img = ctx.createImageData(W, H);
    const d = img.data;
    const hx = w / 2, hy = h / 2, rr = Math.min(r, hx, hy);
    for (let j = 0; j < H; j++) {
      for (let i = 0; i < W; i++) {
        const px = (i + 0.5) / res - hx;
        const py = (j + 0.5) / res - hy;
        const qx = Math.abs(px) - (hx - rr);
        const qy = Math.abs(py) - (hy - rr);
        let dist, nx, ny;
        if (qx > 0 && qy > 0) {
          const len = Math.hypot(qx, qy) || 1;
          dist = len - rr; nx = (qx / len) * Math.sign(px); ny = (qy / len) * Math.sign(py);
        } else if (qx > qy) {
          dist = qx - rr; nx = Math.sign(px) || 1; ny = 0;
        } else {
          dist = qy - rr; nx = 0; ny = Math.sign(py) || 1;
        }
        // depth: 0 en el canto, 1 donde acaba el bisel
        const depth = clamp(-dist / bezel, 0, 1);
        // perfil de lente convexa (squircle): pendiente máxima en el canto
        const m = Math.pow(1 - depth, 2.4) * (1 - Math.pow(1 - depth, 18) * 0.35);
        const o = (j * W + i) * 4;
        // muestreo hacia dentro: el canto "amplía" el contenido cercano
        d[o]     = 128 - nx * m * 127;
        d[o + 1] = 128 - ny * m * 127;
        d[o + 2] = 128;
        d[o + 3] = 255;
      }
    }
    ctx.putImageData(img, 0, 0);
    const url = canvas.toDataURL('image/png');
    if (mapCache.size > 64) mapCache.delete(mapCache.keys().next().value);
    mapCache.set(key, url);
    return url;
  }

  let defs, uid = 0;
  function svgDefs() {
    if (defs) return defs;
    const svg = document.createElementNS(SVG_NS, 'svg');
    svg.setAttribute('aria-hidden', 'true');
    svg.setAttribute('width', '0');
    svg.setAttribute('height', '0');
    svg.style.cssText = 'position:absolute;width:0;height:0;overflow:hidden;pointer-events:none';
    defs = document.createElementNS(SVG_NS, 'defs');
    svg.appendChild(defs);
    document.body.appendChild(svg);
    return defs;
  }

  /* ------------------------------------------------------------------------
     refract(el): sustituye el blur CSS por un filtro SVG
       blur → desplazamiento en el bisel → saturación, y encadena contraste
       y brillo en CSS. Se regenera al cambiar de tamaño (rAF + caché).
     ------------------------------------------------------------------------ */
  function refract(el, opts = {}) {
    if (!supportsRefraction || reducedTransparency()) return { update() {}, destroy() {} };
    const id = 'lg-refract-' + (++uid);
    const filter = document.createElementNS(SVG_NS, 'filter');
    filter.id = id;
    filter.setAttribute('color-interpolation-filters', 'sRGB'); // ¡imprescindible! si no, el mapa se lee en linearRGB
    filter.setAttribute('filterUnits', 'userSpaceOnUse');
    filter.setAttribute('primitiveUnits', 'userSpaceOnUse');
    filter.innerHTML =
      '<feGaussianBlur in="SourceGraphic" stdDeviation="0" result="blur"/>' +
      '<feImage result="map" preserveAspectRatio="none"/>' +
      '<feDisplacementMap in="blur" in2="map" scale="0" xChannelSelector="R" yChannelSelector="G" result="disp"/>' +
      '<feColorMatrix in="disp" type="saturate" values="1.6"/>';
    svgDefs().appendChild(filter);
    const [blur, image, disp, sat] = filter.children;

    let frame = 0, lastKey = '';
    function update() {
      frame = 0;
      const w = Math.round(el.offsetWidth), h = Math.round(el.offsetHeight);
      if (!w || !h) return;
      const cs = getComputedStyle(el);
      const r = Math.min(parseFloat(cs.borderTopLeftRadius) || 0, w / 2, h / 2);
      const bezel = opts.bezel ?? cssNum(cs, '--lg-bezel', 20);
      const scale = opts.refraction ?? cssNum(cs, '--lg-refraction', 60);
      const res = opts.resolution ?? 0.5; // el mapa es suave: media resolución basta
      const key = [w, h, Math.round(r), bezel, scale, res].join('|');
      if (key !== lastKey) {
        lastKey = key;
        for (const node of [filter, image]) {
          node.setAttribute('x', '0'); node.setAttribute('y', '0');
          node.setAttribute('width', w); node.setAttribute('height', h);
        }
        image.setAttribute('href', displacementMap(w, h, Math.round(r), Math.min(bezel, h / 2, w / 2), res));
        disp.setAttribute('scale', scale);
      }
      blur.setAttribute('stdDeviation', opts.blur ?? cssNum(cs, '--lg-blur', 3));
      sat.setAttribute('values', opts.saturate ?? cssNum(cs, '--lg-saturate', 1.6));
      const tone = `contrast(${cssNum(cs, '--lg-contrast', 0.72)}) brightness(${cssNum(cs, '--lg-brightness', 1.06)})`;
      el.style.backdropFilter = `url(#${id}) ${tone}`;
      el.dataset.lgRefracting = '';
    }
    const schedule = () => { if (!frame) frame = requestAnimationFrame(update); };
    const ro = new ResizeObserver(schedule);
    ro.observe(el);
    update();
    return {
      update: schedule,
      destroy() { ro.disconnect(); cancelAnimationFrame(frame); filter.remove(); el.style.backdropFilter = ''; delete el.dataset.lgRefracting; },
    };
  }

  /* ------------------------------------------------------------------------
     tabs(nav): indicador líquido
       Dos muelles, uno por borde. El borde que va delante es rígido y el de
       detrás blando: el indicador se estira en la dirección del movimiento,
       se aplasta en vertical (volumen constante) y "se levanta" (--lift)
       según la velocidad. Arrastrable con el dedo; flechas de teclado.
     ------------------------------------------------------------------------ */
  const LEAD = { k: 520, c: 40 };   // ~10% rebote
  const TRAIL = { k: 190, c: 25 };  // llega ~120 ms después: estira y luego recoge
  const FOLLOW = { k: 1400, c: 74 };

  // Seleccionada: aria-selected="true" (pestañas) o aria-current="page" (enlaces de navegación).
  const isSelected = (t) => t.getAttribute('aria-selected') === 'true' || t.getAttribute('aria-current') === 'page';

  /* opts.onChange(i, el)  al elegir con clic, arrastre o teclado
     opts.aria = true      gestiona aria-selected/tabindex (false si el framework es dueño del estado)
     opts.keyboard = true  flechas, Inicio y Fin
     El indicador persigue la geometría VIVA de la pestaña: si su ancho se anima
     (variante en línea: icono → icono + texto), lo acompaña frame a frame. */
  function tabs(nav, opts = {}) {
    const ind = nav.querySelector('.lg-indicator');
    let items = [...nav.querySelectorAll('.lg-tab')];
    if (!ind || !items.length) return null;
    const manageAria = opts.aria !== false;
    let index = Math.max(0, items.findIndex(isSelected));
    const L = { x: 0, v: 0, t: 0, p: LEAD };
    const R = { x: 0, v: 0, t: 0, p: LEAD };
    let raf = 0, prev = 0, drag = null, suppressUntil = 0, still = 0;

    const geo = (i) => ({ l: items[i].offsetLeft, r: items[i].offsetLeft + items[i].offsetWidth, w: items[i].offsetWidth });

    // un <a> se puede arrastrar de forma nativa: cancelaría el gesto del indicador
    const noNativeDrag = () => items.forEach((t) => { t.draggable = false; });
    function aria() {
      noNativeDrag();
      if (!manageAria) return;
      items.forEach((t, i) => {
        t.setAttribute('aria-selected', String(i === index));
        t.tabIndex = i === index ? 0 : -1;
      });
    }

    function render() {
      const w = Math.max(R.x - L.x, 4);
      const base = geo(index).w || w;
      const stretch = clamp(w / base - 1, 0, 1.5);
      const speed = Math.max(Math.abs(L.v), Math.abs(R.v));
      const lift = drag && drag.active ? 1 : clamp(speed / 2600, 0, 1);
      const sy = 1 - Math.min(stretch, 1) * 0.16 + lift * 0.08;
      ind.style.width = w + 'px';
      ind.style.transform = `translateX(${L.x}px) scaleY(${sy.toFixed(4)})`;
      ind.style.setProperty('--lift', lift.toFixed(3));
    }

    function snap() {
      const g = geo(index);
      L.x = L.t = g.l; R.x = R.t = g.r; L.v = R.v = 0;
      render();
    }

    function tick(now) {
      const dt = Math.min(0.064, (now - (prev || now)) / 1000);
      prev = now;
      // seguir a la pestaña mientras su ancho cambia (transiciones CSS)
      let moved = false;
      if (!(drag && drag.active)) {
        const g = geo(index);
        moved = Math.abs(g.l - L.t) > 0.05 || Math.abs(g.r - R.t) > 0.05;
        L.t = g.l; R.t = g.r;
      }
      still = moved ? 0 : still + 1;
      const steps = Math.max(1, Math.ceil(dt / (1 / 240)));
      const h = dt / steps;
      for (let s = 0; s < steps; s++) {
        for (const S of [L, R]) {
          const a = -S.p.k * (S.x - S.t) - S.p.c * S.v;
          S.v += a * h; S.x += S.v * h; // Euler semiimplícito: estable con k altos
        }
      }
      render();
      const resting = still > 2 && [L, R].every((S) => Math.abs(S.x - S.t) < 0.25 && Math.abs(S.v) < 4);
      if (resting && !(drag && drag.active)) { snap(); raf = 0; prev = 0; return; }
      raf = requestAnimationFrame(tick);
    }
    const run = () => { if (!raf) { prev = 0; still = 0; raf = requestAnimationFrame(tick); } };

    function moveTo(l, r, follow) {
      const right = (l + r) / 2 > (L.x + R.x) / 2;
      L.t = l; R.t = r;
      if (follow) { L.p = R.p = FOLLOW; }
      else { R.p = right ? LEAD : TRAIL; L.p = right ? TRAIL : LEAD; }
      if (reducedMotion() && !follow) { snap(); return; }
      run();
    }

    function select(i, { focus = false, silent = false } = {}) {
      i = clamp(i, 0, items.length - 1);
      // A router may be outside the bar (settings or a temporary page). The first
      // tab is then only the indicator's resting place and must still navigate.
      const changed = i !== index || (!manageAria && !items.some(isSelected));
      index = i;
      aria();
      const g = geo(i);
      moveTo(g.l, g.r, false);
      if (focus) items[i].focus({ preventScroll: true });
      if (changed && !silent && opts.onChange) opts.onChange(i, items[i]);
    }

    const nearest = (x) => {
      let best = 0, dist = Infinity;
      items.forEach((t, i) => { const g = geo(i); const dd = Math.abs((g.l + g.r) / 2 - x); if (dd < dist) { dist = dd; best = i; } });
      return best;
    };
    const localX = (e) => e.clientX - nav.getBoundingClientRect().left - nav.clientLeft;

    // A press belongs to the bar from the first touch: the pointer is captured at once (a page still
    // scrolling cannot take it), the indicator heads for the pressed tab, and lifting the finger
    // goes there — without waiting for a click, which a browser may swallow to stop a scroll.
    function onDown(e) {
      if (e.button !== 0 || !e.isPrimary) return;
      const tab = e.target.closest('.lg-tab');
      drag = { id: e.pointerId, x0: e.clientX, active: false, tab };
      try { nav.setPointerCapture(e.pointerId); } catch (_) { /* a pointer already gone */ }
      if (tab && items.includes(tab)) { const g = geo(items.indexOf(tab)); moveTo(g.l, g.r, false); }
    }
    function onMove(e) {
      if (!drag || e.pointerId !== drag.id) return;
      if (!drag.active && Math.abs(e.clientX - drag.x0) < 6) return;
      if (!drag.active) { drag.active = true; nav.classList.add('is-dragging'); }
      const g = geo(index);
      const first = geo(0), last = geo(items.length - 1);
      const minC = (first.l + first.r) / 2, maxC = (last.l + last.r) / 2;
      let c = localX(e);
      // goma elástica más allá de los extremos
      if (c < minC) c = minC - Math.sqrt(minC - c) * 3;
      if (c > maxC) c = maxC + Math.sqrt(c - maxC) * 3;
      moveTo(c - g.w / 2, c + g.w / 2, true);
    }
    function onUp(e) {
      if (!drag || e.pointerId !== drag.id) return;
      const { active, tab } = drag;
      drag = null;
      nav.classList.remove('is-dragging');
      // The click that follows (if the browser sends one) must not select again.
      suppressUntil = performance.now() + 600;
      if (active) select(nearest((L.x + R.x) / 2));
      else if (e.type === 'pointerup' && tab && items.includes(tab)) select(items.indexOf(tab));
      else select(index, { silent: true }); // cancelled: back where it was
    }
    function onClick(e) {
      const tab = e.target.closest('.lg-tab');
      if (performance.now() < suppressUntil) { e.preventDefault(); return; }
      if (tab) { e.preventDefault(); select(items.indexOf(tab)); }
    }
    function onKey(e) {
      if (opts.keyboard === false) return;
      const dir = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
      if (dir) { e.preventDefault(); select((index + dir + items.length) % items.length, { focus: true }); }
      else if (e.key === 'Home') { e.preventDefault(); select(0, { focus: true }); }
      else if (e.key === 'End') { e.preventDefault(); select(items.length - 1, { focus: true }); }
    }

    nav.addEventListener('pointerdown', onDown);
    nav.addEventListener('pointermove', onMove);
    nav.addEventListener('pointerup', onUp);
    nav.addEventListener('pointercancel', onUp);
    nav.addEventListener('click', onClick);
    nav.addEventListener('keydown', onKey);
    const onTransition = () => run(); // una etiqueta empieza a plegarse o desplegarse
    nav.addEventListener('transitionrun', onTransition);
    const ro = new ResizeObserver(() => run());
    ro.observe(nav);

    aria();
    snap();
    return {
      select: (i) => select(i),
      /** Refleja un cambio hecho fuera (router, framework) sin llamar a onChange. */
      sync(i) { select(i ?? Math.max(0, items.findIndex(isSelected)), { silent: true }); },
      /** Vuelve a leer las pestañas (alguna apareció o desapareció) y va a la seleccionada. */
      refresh() {
        items = [...nav.querySelectorAll('.lg-tab')];
        index = clamp(index, 0, items.length - 1);
        select(Math.max(0, items.findIndex(isSelected)), { silent: true });
      },
      get index() { return index; },
      destroy() {
        ro.disconnect(); cancelAnimationFrame(raf);
        nav.removeEventListener('pointerdown', onDown); nav.removeEventListener('pointermove', onMove);
        nav.removeEventListener('pointerup', onUp); nav.removeEventListener('pointercancel', onUp);
        nav.removeEventListener('click', onClick); nav.removeEventListener('keydown', onKey);
        nav.removeEventListener('transitionrun', onTransition);
      },
    };
  }

  /* ------------------------------------------------------------------------
     expand(btn, open?): icono → icono + texto. El CSS hace todo el trabajo
     (grid 0fr → 1fr + blur/opacity); aquí solo el estado y la accesibilidad.
     ------------------------------------------------------------------------ */
  function expand(btn, open) {
    const next = open ?? btn.getAttribute('aria-expanded') !== 'true';
    btn.setAttribute('aria-expanded', String(next));
    return next;
  }

  /* ------------------------------------------------------------------------
     split(el): parte el texto en letras con --i para el escalonado.
     ------------------------------------------------------------------------ */
  function split(el) {
    if (el.dataset.lgSplitDone) return;
    const text = el.textContent;
    el.setAttribute('aria-label', text.trim());
    el.textContent = '';
    [...text].forEach((ch, i) => {
      const s = document.createElement('span');
      s.className = 'lg-char';
      s.setAttribute('aria-hidden', 'true');
      s.style.setProperty('--i', i);
      s.textContent = ch;
      el.appendChild(s);
    });
    el.dataset.lgSplitDone = '1';
  }

  /* ------------------------------------------------------------------------
     morph(el, state): cambia de cara ([data-lg-face]) y anima el ancho con
     FLIP + muelle. Interrumpible: parte del ancho animado actual.
     ------------------------------------------------------------------------ */
  function easing(el, name = '--lg-spring') {
    const v = getComputedStyle(el).getPropertyValue(name).trim();
    try { new Animation(new KeyframeEffect(null, null, { easing: v })); return v; } catch { return 'cubic-bezier(0.34, 1.36, 0.64, 1)'; }
  }

  function morph(el, state) {
    const faces = [...el.querySelectorAll('[data-lg-face]')];
    const from = el.offsetWidth;
    el.getAnimations().forEach((a) => { if (a.id === 'lg-morph') a.cancel(); });
    el.dataset.lgState = state;
    faces.forEach((f) => {
      const on = f.dataset.lgFace === state;
      f.classList.toggle('is-active', on);
      f.toggleAttribute('aria-hidden', !on);
    });
    const to = el.offsetWidth;
    if (reducedMotion() || Math.abs(from - to) < 1) return;
    const anim = el.animate([{ width: from + 'px' }, { width: to + 'px' }], { duration: 560, easing: easing(el) });
    anim.id = 'lg-morph';
  }

  /* ------------------------------------------------------------------------
     compactOnScroll(scroller, el): al bajar se compacta, al subir se expande.
     ------------------------------------------------------------------------ */
  function compactOnScroll(scroller, el, { threshold = 18, top = 48, cls = 'is-compact', onToggle } = {}) {
    let last = scroller.scrollTop, acc = 0, compact = el.classList.contains(cls);
    const set = (v) => { if (v === compact) return; compact = v; el.classList.toggle(cls, v); onToggle && onToggle(v); };
    function onScroll() {
      const y = scroller.scrollTop, dy = y - last;
      last = y;
      if (y <= top) { acc = 0; set(false); return; }
      acc = Math.sign(dy) === Math.sign(acc) ? acc + dy : dy;
      if (acc > threshold) set(true);
      else if (acc < -threshold) set(false);
    }
    scroller.addEventListener('scroll', onScroll, { passive: true });
    return { set, destroy() { scroller.removeEventListener('scroll', onScroll); } };
  }

  /* ------------------------------------------------------------------------
     auto(root): .lg[data-lg-refract] · .lg-tabbar · .lg-expand[data-lg-toggle]
                 .lg-morph · [data-lg-split]
     ------------------------------------------------------------------------ */
  function auto(root = document) {
    const out = { refract: [], tabs: [] };
    root.querySelectorAll('[data-lg-split]').forEach(split);
    root.querySelectorAll('.lg[data-lg-refract]').forEach((el) => out.refract.push(refract(el)));
    root.querySelectorAll('.lg-tabbar').forEach((el) => out.tabs.push(tabs(el)));
    root.querySelectorAll('.lg-expand[data-lg-toggle]').forEach((b) => b.addEventListener('click', () => expand(b)));
    root.querySelectorAll('.lg-morph').forEach((el) => {
      const faces = [...el.querySelectorAll('[data-lg-face]')].map((f) => f.dataset.lgFace);
      const initial = el.dataset.lgState || faces[0];
      el.querySelectorAll('[data-lg-face]').forEach((f) => { f.classList.toggle('is-active', f.dataset.lgFace === initial); f.toggleAttribute('aria-hidden', f.dataset.lgFace !== initial); });
      el.dataset.lgState = initial;
      if (el.hasAttribute('data-lg-cycle')) {
        el.addEventListener('click', () => morph(el, faces[(faces.indexOf(el.dataset.lgState) + 1) % faces.length]));
      }
    });
    return out;
  }

  global.LiquidGlass = {
    version: '1.1.0',
    refract, tabs, expand, morph, split, compactOnScroll, auto, displacementMap, supportsRefraction,
  };
})(typeof window !== 'undefined' ? window : globalThis);
