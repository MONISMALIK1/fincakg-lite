/* Small dependency-free force-directed graph renderer (SVG). */
"use strict";

const NS = "http://www.w3.org/2000/svg";
const COLORS = { FIBO_instance: "#0e7490", FIBO_concept: "#15803d", Investo_concept: "#2563eb" };

function nodeKind(types) {
  if (types.includes("FIBO_instance")) return "FIBO_instance";
  if (types.includes("FIBO_concept")) return "FIBO_concept";
  return "Investo_concept";
}

function svgEl(tag, attrs = {}, parent = null) {
  const el = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  if (parent) parent.appendChild(el);
  return el;
}

class KGraph {
  constructor(svg, { onSelect } = {}) {
    this.svg = svg;
    this.onSelect = onSelect || (() => {});
    this.view = { x: 0, y: 0, k: 1 };
    this.nodes = []; this.links = [];
    this.showTax = true;
    this.selected = null;
    this._raf = null;
    this._setupDefs();
    this.root = svgEl("g", {}, svg);
    this.gEdges = svgEl("g", {}, this.root);
    this.gNodes = svgEl("g", {}, this.root);
    this._setupInteraction();
  }

  _setupDefs() {
    const defs = svgEl("defs", {}, this.svg);
    const m = svgEl("marker", { id: "arrow", viewBox: "0 0 10 10", refX: 9, refY: 5, markerUnits: "userSpaceOnUse",
      markerWidth: 9, markerHeight: 9, orient: "auto-start-reverse" }, defs);
    svgEl("path", { d: "M0,0 L10,5 L0,10 z", fill: "#c2410c", "fill-opacity": 0.7 }, m);
  }

  size() {
    const r = this.svg.getBoundingClientRect();
    return { w: r.width || 800, h: r.height || 500 };
  }

  setData(nodes, causal, taxonomy) {
    const { w, h } = this.size();
    const old = new Map(this.nodes.map(n => [n.id, n]));
    this.nodes = nodes.map((n, i) => {
      const prev = old.get(n.id);
      const a = (i / Math.max(nodes.length, 1)) * Math.PI * 2;
      return {
        ...n, kind: nodeKind(n.types),
        r: 5 + Math.sqrt(n.degree || 0) * 2.6,
        x: prev ? prev.x : w / 2 + Math.cos(a) * (120 + Math.random() * 120),
        y: prev ? prev.y : h / 2 + Math.sin(a) * (120 + Math.random() * 120),
        vx: 0, vy: 0, fixed: false,
      };
    });
    const byId = new Map(this.nodes.map(n => [n.id, n]));
    this.links = [
      ...causal.map(e => ({ ...e, type: "causal" })),
      ...taxonomy.map(e => ({ ...e, type: "tax" })),
    ].filter(l => byId.has(l.source) && byId.has(l.target))
     .map(l => ({ ...l, s: byId.get(l.source), t: byId.get(l.target) }));
    this._buildDom();
    if (old.size && this.visible()) return this.start(0.5);
    this._needsLayout = true;
    this.onShow();
  }

  visible() { return this.svg.getBoundingClientRect().width > 0; }

  /* Lay out synchronously once the SVG has a real size, then animate briefly. */
  onShow() {
    if (!this.visible()) return;
    if (this._needsLayout) {
      this._needsLayout = false;
      const { w, h } = this.size();
      this.nodes.forEach((n, i) => {
        const a = (i / this.nodes.length) * Math.PI * 2;
        n.x = w / 2 + Math.cos(a) * w * 0.3; n.y = h / 2 + Math.sin(a) * h * 0.3;
      });
      this.alpha = 1;
      for (let i = 0; i < 350; i++) { this._step(); this.alpha = Math.max(0.05, this.alpha * 0.99); }
      this.fit();
      return;
    }
    this.start(0.15);
  }

  /* Zoom and pan so every node (plus its label) is inside the canvas. */
  fit(pad = 40) {
    if (!this.nodes.length) return;
    const { w, h } = this.size();
    const xs = this.nodes.map(n => n.x), ys = this.nodes.map(n => n.y);
    const x0 = Math.min(...xs) - 10, x1 = Math.max(...xs) + 120;  // room for labels on the right
    const y0 = Math.min(...ys) - 10, y1 = Math.max(...ys) + 10;
    const top = 50;                                              // keep clear of the toolbar
    const k = Math.min(1.6, (w - 2 * pad) / (x1 - x0 || 1), (h - top - 2 * pad) / (y1 - y0 || 1));
    this.view = { k, x: (w - (x1 - x0) * k) / 2 - x0 * k, y: top + (h - top - (y1 - y0) * k) / 2 - y0 * k };
    this.render();
  }

  _buildDom() {
    this.gEdges.replaceChildren(); this.gNodes.replaceChildren();
    const maxW = Math.max(1, ...this.links.filter(l => l.type === "causal").map(l => l.weight || 1));
    for (const l of this.links) {
      l.el = svgEl("path", {
        class: `edge ${l.type}`,
        "stroke-width": l.type === "causal" ? 1 + 2.5 * ((l.weight || 1) / maxW) : 1.2,
        "marker-end": l.type === "causal" ? "url(#arrow)" : "",
      }, this.gEdges);
      const t = svgEl("title", {}, l.el);
      t.textContent = l.type === "causal" ? `${l.source} → cause → ${l.target} (×${l.weight})`
        : `${l.source} — ${l.rel} → ${l.target}`;
    }
    const showAll = this.nodes.length <= 70;
    for (const n of this.nodes) {
      n.el = svgEl("g", { class: "node" }, this.gNodes);
      svgEl("circle", { r: n.r, fill: COLORS[n.kind] }, n.el);
      n.label = svgEl("text", { x: n.r + 3, y: 4 }, n.el);
      n.label.textContent = n.id;
      if (!showAll && n.degree < 2) n.label.style.display = "none";
      n.el.addEventListener("pointerdown", ev => this._dragStart(ev, n));
      n.el.addEventListener("click", ev => { ev.stopPropagation(); this.select(n.id); });
    }
    this.applyFilters();
  }

  start(alpha = 1) {
    this.alpha = alpha;
    if (!this._raf) this._raf = requestAnimationFrame(() => this._tick());
  }

  _tick() {
    this._raf = null;
    this._step();
    this.render();
    this.alpha *= 0.985;
    if (this.alpha > 0.02) this._raf = requestAnimationFrame(() => this._tick());
  }

  _step() {
    const { w, h } = this.size();
    const N = this.nodes, a = this.alpha;
    for (let i = 0; i < N.length; i++) {           // repulsion
      for (let j = i + 1; j < N.length; j++) {
        const p = N[i], q = N[j];
        let dx = q.x - p.x, dy = q.y - p.y, d2 = dx * dx + dy * dy || 0.01;
        if (d2 > 250000) continue;
        const f = (2200 * a) / d2, d = Math.sqrt(d2);
        dx /= d; dy /= d;
        p.vx -= dx * f; p.vy -= dy * f; q.vx += dx * f; q.vy += dy * f;
      }
    }
    for (const l of this.links) {                  // springs
      if (l.type === "tax" && !this.showTax) continue;
      const len = l.type === "tax" ? 50 : 85;
      const dx = l.t.x - l.s.x, dy = l.t.y - l.s.y, d = Math.sqrt(dx * dx + dy * dy) || 0.01;
      const f = ((d - len) / d) * 0.1 * a;
      l.s.vx += dx * f; l.s.vy += dy * f; l.t.vx -= dx * f; l.t.vy -= dy * f;
    }
    for (const n of N) {                           // gravity + integrate
      n.vx += (w / 2 - n.x) * 0.009 * a; n.vy += (h / 2 - n.y) * 0.012 * a;
      if (n.fixed) { n.vx = n.vy = 0; continue; }
      n.vx *= 0.6; n.vy *= 0.6;
      n.x += n.vx; n.y += n.vy;
    }
  }

  render() {
    for (const l of this.links) {
      const dx = l.t.x - l.s.x, dy = l.t.y - l.s.y, d = Math.sqrt(dx * dx + dy * dy) || 1;
      const ex = l.t.x - (dx / d) * (l.t.r + 2), ey = l.t.y - (dy / d) * (l.t.r + 2);
      if (l.type === "causal") {                   // slight curve so A→B and B→A stay apart
        const mx = (l.s.x + ex) / 2 - dy * 0.12, my = (l.s.y + ey) / 2 + dx * 0.12;
        l.el.setAttribute("d", `M${l.s.x},${l.s.y} Q${mx},${my} ${ex},${ey}`);
      } else {
        l.el.setAttribute("d", `M${l.s.x},${l.s.y} L${l.t.x},${l.t.y}`);
      }
    }
    for (const n of this.nodes) n.el.setAttribute("transform", `translate(${n.x},${n.y})`);
    this.root.setAttribute("transform", `translate(${this.view.x},${this.view.y}) scale(${this.view.k})`);
  }

  applyFilters(query = this._query || "") {
    this._query = query;
    const q = query.trim().toLowerCase();
    const sel = this.selected;
    const neigh = new Set();
    if (sel) {
      neigh.add(sel);
      for (const l of this.links) {
        if (l.source === sel) neigh.add(l.target);
        if (l.target === sel) neigh.add(l.source);
      }
    }
    for (const n of this.nodes) {
      const hit = q && n.id.toLowerCase().includes(q);
      n.el.classList.toggle("hit", !!hit || n.id === sel);
      n.el.classList.toggle("dim", (q && !hit) || (sel && !neigh.has(n.id)));
      if (hit || neigh.has(n.id)) n.label.style.display = "";
    }
    for (const l of this.links) {
      l.el.style.display = l.type === "tax" && !this.showTax ? "none" : "";
      const dim = (sel && l.source !== sel && l.target !== sel) || (q && !l.source.toLowerCase().includes(q) && !l.target.toLowerCase().includes(q));
      l.el.classList.toggle("dim", !!dim);
    }
  }

  select(id) {
    this.selected = id;
    this.applyFilters();
    this.onSelect(id);
  }

  setShowTax(on) { this.showTax = on; this.applyFilters(); this.start(0.4); }

  relayout() {
    this.view = { x: 0, y: 0, k: 1 };
    for (const n of this.nodes) n.fixed = false;
    this._needsLayout = true;
    this.onShow();
  }

  _toGraph(ev) {
    const r = this.svg.getBoundingClientRect();
    return { x: (ev.clientX - r.left - this.view.x) / this.view.k, y: (ev.clientY - r.top - this.view.y) / this.view.k };
  }

  _dragStart(ev, n) {
    ev.stopPropagation();
    n.fixed = true;
    const move = e => { const p = this._toGraph(e); n.x = p.x; n.y = p.y; this.render(); };
    const up = () => { window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", up); this.start(0.3); };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
  }

  _setupInteraction() {
    this.svg.addEventListener("wheel", ev => {
      ev.preventDefault();
      const r = this.svg.getBoundingClientRect();
      const mx = ev.clientX - r.left, my = ev.clientY - r.top;
      const k = Math.min(4, Math.max(0.2, this.view.k * (ev.deltaY < 0 ? 1.12 : 1 / 1.12)));
      this.view.x = mx - ((mx - this.view.x) * k) / this.view.k;
      this.view.y = my - ((my - this.view.y) * k) / this.view.k;
      this.view.k = k;
      this.render();
    }, { passive: false });
    this.svg.addEventListener("pointerdown", ev => {
      const sx = ev.clientX, sy = ev.clientY, ox = this.view.x, oy = this.view.y;
      let moved = false;
      this.svg.classList.add("dragging");
      const move = e => { moved = true; this.view.x = ox + e.clientX - sx; this.view.y = oy + e.clientY - sy; this.render(); };
      const up = () => {
        this.svg.classList.remove("dragging");
        window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", up);
        if (!moved) this.select(null);
      };
      window.addEventListener("pointermove", move);
      window.addEventListener("pointerup", up);
    });
  }
}

window.KGraph = KGraph;
window.KG_COLORS = COLORS;
