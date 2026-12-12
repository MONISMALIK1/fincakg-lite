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
    this.layout = "force";          // "force" | "flow"
    this.gain = null;               // {edges, nodes} gained by the ontology, or null
    this.showScores = true;         // print the link checker score on each link
    this.path = null;               // {edges, nodes} of a highlighted causal path, or null
    this._raf = null;
    this._setupDefs();
    this.root = svgEl("g", {}, svg);
    this.gEdges = svgEl("g", {}, this.root);
    this.gScores = svgEl("g", {}, this.root);
    this.gNodes = svgEl("g", {}, this.root);
    this._setupInteraction();
  }

  _setupDefs() {
    const defs = svgEl("defs", {}, this.svg);
    for (const [id, fill] of Object.entries({ arrow: "#c2410c", "arrow-shared": "#a8a6a0", "arrow-path": "#1d1e22" })) {
      const m = svgEl("marker", { id, viewBox: "0 0 10 10", refX: 9, refY: 5, markerUnits: "userSpaceOnUse",
        markerWidth: 9, markerHeight: 9, orient: "auto-start-reverse" }, defs);
      svgEl("path", { d: "M0,0 L10,5 L0,10 z", fill, "fill-opacity": id === "arrow-path" ? 1 : 0.7 }, m);
    }
  }

  size() {
    const r = this.svg.getBoundingClientRect();
    return { w: r.width || 800, h: r.height || 500 };
  }

  setData(nodes, causal, taxonomy) {
    const { w, h } = this.size();
    this.selected = null; this.path = null;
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
    if (old.size && this.visible() && this.layout === "force") { this._refit = true; return this.start(0.5); }
    this._needsLayout = true;
    this.onShow();
  }

  visible() { return this.svg.getBoundingClientRect().width > 0; }

  /* Lay out synchronously once the SVG has a real size, then animate briefly. */
  onShow() {
    if (!this.visible()) return;
    if (this._needsLayout) {
      this._needsLayout = false;
      if (this.layout === "flow") { this._flowLayout(); return this.fit(); }
      // A force layout can settle in a stretched shape: try several starts, keep the one that fills the canvas best.
      const { w, h } = this.size(), N = this.nodes, starts = N.length > 150 ? [1] : [1, 5, 7, 11, 13, 17, 19, 23];
      let best = null;
      for (const stride of starts) {
        N.forEach((n, i) => {
          const a = (((i * stride) % 997) / N.length) * Math.PI * 2;
          n.x = w / 2 + Math.cos(a) * w * 0.3; n.y = h / 2 + Math.sin(a) * h * 0.3; n.vx = n.vy = 0;
        });
        this.alpha = 1;
        for (let i = 0; i < 350; i++) { this._step(w, h); this.alpha = Math.max(0.05, this.alpha * 0.99); }
        const k = this._fitScale(w, h);
        if (!best || k > best.k) best = { k, at: N.map(n => [n.x, n.y]) };
      }
      N.forEach((n, i) => { [n.x, n.y] = best.at[i]; n.vx = n.vy = 0; });
      this.fit();
      return;
    }
    if (this.layout === "force") this.start(0.15);
  }

  /* Columns by causal depth: root causes on the left, final effects on the right. */
  _flowLayout() {
    const { w, h } = this.size();
    const causal = this.links.filter(l => l.type === "causal"), layer = KGA.layers(causal);
    const cols = [];
    for (const n of this.nodes) if (layer.has(n.id)) (cols[layer.get(n.id)] ||= []).push(n);
    const spread = () => cols.forEach((c, i) => c.forEach((n, j) => {
      n.x = 170 + (i * Math.max(200, w - 360)) / Math.max(cols.length - 1, 1);
      n.y = 20 + ((j + 0.5) * Math.max(h - 40, 17 * Math.max(...cols.map(x => x.length)))) / c.length;
    }));
    cols.forEach(c => c.sort((a, b) => b.degree - a.degree));
    spread();
    for (let pass = 0; pass < 12; pass++) {        // barycentre ordering: fewer crossings
      for (const c of cols) {
        for (const n of c) {
          const ys = causal.filter(l => l.s === n || l.t === n).map(l => (l.s === n ? l.t.y : l.s.y));
          n.bary = ys.reduce((s, y) => s + y, 0) / (ys.length || 1);
        }
        c.sort((a, b) => a.bary - b.bary);
        spread();
      }
    }
    this.nodes.forEach(n => { n.vx = n.vy = 0; n.layer = layer.get(n.id); });
  }

  setLayout(name) { this.layout = name; this.relayout(); this.applyFilters(); }
  setShowScores(on) { this.showScores = on; this.applyFilters(); }
  setGain(gain) { this.gain = gain; this.applyFilters(); }
  setPath(edges) {
    this.selected = null;
    this.path = edges && { edges: new Set(edges.map(e => KGA.key(e.source, e.target))), nodes: new Set(edges.flatMap(e => [e.source, e.target])) };
    this.applyFilters();
  }

  /* Taxonomy has no causal direction, so the flow layout leaves it out. */
  taxVisible() { return this.showTax && this.layout === "force"; }
  shown(n) { return n.degree > 0 || this.taxVisible(); }

  _fitScale(w, h) {
    const xs = this.nodes.map(n => n.x), ys = this.nodes.map(n => n.y);
    return Math.min((w - 160) / (Math.max(...xs) - Math.min(...xs) || 1), (h - 48) / (Math.max(...ys) - Math.min(...ys) || 1));
  }

  /* Zoom and pan so every visible node (plus its label) is inside the canvas. */
  fit(pad = 24) {
    const N = this.nodes.filter(n => this.shown(n));
    if (!N.length) return;
    const { w, h } = this.size(), flow = this.layout === "flow";
    const wide = pick => 30 + Math.max(60, ...N.filter(pick).map(n => n.labelWidth)), last = Math.max(...N.map(n => n.layer || 0));
    const left = flow ? wide(n => n.layer === 0) : 70, right = flow ? wide(n => n.layer === last) : 90;   // label room, screen px
    const xs = N.map(n => n.x), ys = N.map(n => n.y);
    const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
    const k = Math.max(0.2, Math.min(1.8, (w - left - right) / (x1 - x0 || 1), (h - 2 * pad) / (y1 - y0 || 1)));
    this.view = { k, x: left + (w - left - right - (x1 - x0) * k) / 2 - x0 * k, y: (h - (y1 - y0) * k) / 2 - y0 * k };
    this.render(); this.placeLabels();
  }

  /* Greedy label placement in screen space: important nodes first, a label that fits nowhere is
     hidden until you zoom in or hover. Text keeps its size, so zooming in reveals more labels. */
  placeLabels() {
    const { k, x, y } = this.view, H = 13, { w } = this.size(), N = this.nodes.filter(n => this.shown(n));
    const boxes = N.map(n => ({ n, x0: n.x * k + x - n.r * k, x1: n.x * k + x + n.r * k, y0: n.y * k + y - n.r * k, y1: n.y * k + y + n.r * k }));
    const rank = n => (n.id === this.selected ? 1e6 : 0) + (n.el.classList.contains("dim") ? 0 : 1e3) + n.degree;
    const last = Math.max(...N.map(n => n.layer || 0));
    for (const n of [...N].sort((a, b) => rank(b) - rank(a))) {
      const W = n.labelWidth, cx = n.x * k + x, cy = n.y * k + y, r = n.r * k + 4;
      const spots = { r: [cx + r, cy - H / 2], l: [cx - r - W, cy - H / 2], t: [cx - W / 2, cy - r - H], b: [cx - W / 2, cy + r] };
      const order = this.layout === "flow" ? (n.layer === 0 ? ["l", "t"] : n.layer === last ? ["r", "t"] : ["r", "l", "t", "b"]) : ["r", "l", "b", "t"];
      const spot = order.find(s => {
        const [bx, by] = spots[s];
        const onScreen = cx > 0 && cx < w;
        return !(onScreen && (bx < 0 || bx + W > w)) && !boxes.some(b => b.n !== n && bx < b.x1 && bx + W > b.x0 && by < b.y1 - 1 && by + H - 1 > b.y0);
      });
      n.label.classList.toggle("crowded", !spot);
      const [bx, by] = spots[spot || order[0]];
      if (spot) boxes.push({ n, x0: bx, x1: bx + W, y0: by, y1: by + H });
      n.label.setAttribute("transform", `translate(${(bx - cx) / k},${(by + H - 3 - cy) / k}) scale(${1 / k})`);
    }
    // scores: three candidate spots along the link; crowded ones wait for a zoom or a click on a term
    for (const l of this.links.filter(l => l.badge)) {
      const off = !this.showScores || l.el.classList.contains("dim"), len = off ? 0 : l.el.getTotalLength();
      const spot = off ? null : [0.5, 0.35, 0.65].map(t => l.el.getPointAtLength(len * t)).find(p => {
        const px = p.x * k + x, py = p.y * k + y;
        return !boxes.some(b => px - 11 < b.x1 && px + 11 > b.x0 && py - 6 < b.y1 && py + 6 > b.y0);
      });
      l.badge.style.display = spot ? "" : "none";
      if (!spot) continue;
      const px = spot.x * k + x, py = spot.y * k + y;
      boxes.push({ x0: px - 11, x1: px + 11, y0: py - 6, y1: py + 6 });
      l.badge.setAttribute("transform", `translate(${spot.x},${spot.y}) scale(${1 / k}) translate(0,3.5)`);
    }
  }

  _buildDom() {
    this.gEdges.replaceChildren(); this.gScores.replaceChildren(); this.gNodes.replaceChildren();
    const maxW = Math.max(1, ...this.links.filter(l => l.type === "causal").map(l => l.weight || 1));
    for (const l of this.links) {
      l.el = svgEl("path", {
        class: `edge ${l.type}`,
        "stroke-width": l.type === "causal" ? 1 + 2.5 * ((l.weight || 1) / maxW) : 1.2,
      }, this.gEdges);
      if (l.score != null) {
        l.badge = svgEl("text", { class: "score" + (l.score < 0.5 ? " low" : ""), "text-anchor": "middle" }, this.gScores);
        l.badge.textContent = l.score.toFixed(2);
      }
      const t = svgEl("title", {}, l.el);
      t.textContent = l.type === "causal" ? `${l.source} → cause → ${l.target} (×${l.weight}${l.score == null ? "" : `, score ${l.score.toFixed(2)}`})`
        : `${l.source} — ${l.rel} → ${l.target}`;
    }
    const ctx = document.createElement("canvas").getContext("2d");
    ctx.font = "11px " + getComputedStyle(document.body).fontFamily;
    for (const n of this.nodes) {
      n.el = svgEl("g", { class: "node" }, this.gNodes);
      svgEl("circle", { r: n.r, fill: COLORS[n.kind] }, n.el);
      n.label = svgEl("text", {}, n.el);
      n.label.textContent = n.id;
      n.labelWidth = ctx.measureText(n.id).width + 2;
      n.el.addEventListener("pointerdown", ev => this._dragStart(ev, n));
      n.el.addEventListener("click", ev => { ev.stopPropagation(); if (!this._dragged) this.select(n.id); });
    }
    this.render();                                 // links need a path before scores can sit on them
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
    else if (this._refit) { this._refit = false; this.fit(); } else this.placeLabels();
  }

  _step(w, h) {
    if (!w) ({ w, h } = this.size());
    const N = this.nodes, a = this.alpha;
    for (let i = 0; i < N.length; i++) {           // repulsion
      for (let j = i + 1; j < N.length; j++) {
        const p = N[i], q = N[j];
        let dx = q.x - p.x, dy = q.y - p.y, d2 = dx * dx + dy * dy || 0.01;
        if (d2 > 640000) continue;
        const f = (6000 * a) / d2, d = Math.sqrt(d2);
        dx /= d; dy /= d;
        p.vx -= dx * f; p.vy -= dy * f; q.vx += dx * f; q.vy += dy * f;
      }
    }
    for (const l of this.links) {                  // springs
      if (l.type === "tax" && !this.taxVisible()) continue;
      const len = l.type === "tax" ? 70 : 90;
      const dx = l.t.x - l.s.x, dy = l.t.y - l.s.y, d = Math.sqrt(dx * dx + dy * dy) || 0.01;
      const f = ((d - len) / d) * 0.1 * a;
      l.s.vx += dx * f; l.s.vy += dy * f; l.t.vx -= dx * f; l.t.vy -= dy * f;
    }
    for (const n of N) {                           // gravity + integrate
      n.vx += (w / 2 - n.x) * 0.013 * a; n.vy += (h / 2 - n.y) * 0.013 * Math.min(2, Math.max(0.6, (w - 160) / (h - 48))) * a;
      if (n.fixed) { n.vx = n.vy = 0; continue; }
      n.vx *= 0.6; n.vy *= 0.6;
      n.x += n.vx; n.y += n.vy;
    }
  }

  render() {
    for (const l of this.links) {
      const dx = l.t.x - l.s.x, dy = l.t.y - l.s.y, d = Math.sqrt(dx * dx + dy * dy) || 1;
      const ex = l.t.x - (dx / d) * (l.t.r + 2), ey = l.t.y - (dy / d) * (l.t.r + 2);
      if (this.layout === "flow") {
        const tx = l.t.x - l.t.r - 2, mx = (l.s.x + tx) / 2;
        l.el.setAttribute("d", `M${l.s.x + l.s.r},${l.s.y} C${mx},${l.s.y} ${mx},${l.t.y} ${tx},${l.t.y}`);
      } else if (l.type === "causal") {            // slight curve so A→B and B→A stay apart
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
    const path = this.path, gain = this.gain;
    for (const n of this.nodes) {
      const hit = q && n.id.toLowerCase().includes(q);
      n.el.style.display = this.shown(n) ? "" : "none";
      n.el.classList.toggle("hit", !!hit || n.id === sel);
      n.el.classList.toggle("gain", !!gain && gain.nodes.has(n.id));
      n.el.classList.toggle("dim", !!((q && !hit) || (sel && !neigh.has(n.id)) || (path && !path.nodes.has(n.id))));
    }
    for (const l of this.links) {
      const k = KGA.key(l.source, l.target), causal = l.type === "causal";
      const onPath = causal && !!path && path.edges.has(k), shared = causal && !!gain && !gain.edges.has(k);
      l.el.style.display = causal || this.taxVisible() ? "" : "none";
      const dim = (sel && l.source !== sel && l.target !== sel) || (path && !onPath)
        || (q && !l.source.toLowerCase().includes(q) && !l.target.toLowerCase().includes(q));
      l.el.classList.toggle("dim", !!dim);
      l.el.classList.toggle("shared", shared);
      l.el.classList.toggle("low", this.showScores && l.score < 0.5);
      l.el.classList.toggle("path", onPath);
      if (causal) l.el.setAttribute("marker-end", `url(#${onPath ? "arrow-path" : shared ? "arrow-shared" : "arrow"})`);
    }
    if (this.visible() && this.nodes.length) this.placeLabels();
  }

  select(id) {
    this.selected = id; this.path = null;
    this.applyFilters();
    this.onSelect(id);
  }

  setShowTax(on) { this.showTax = on; this.applyFilters(); if (this.layout === "force") this.start(0.4); }

  /* PNG of the whole current view, at twice the screen resolution. */
  async toPng(scale = 2) {
    const { w, h } = this.size(), copy = this.svg.cloneNode(true);
    const props = ["fill", "fill-opacity", "stroke", "stroke-width", "stroke-opacity", "stroke-dasharray", "opacity", "display", "font", "paint-order", "text-anchor"];
    const from = this.svg.querySelectorAll("path, circle, text, g"), to = copy.querySelectorAll("path, circle, text, g");
    from.forEach((el, i) => { const cs = getComputedStyle(el); for (const p of props) to[i].style.setProperty(p, cs.getPropertyValue(p)); });
    copy.setAttribute("xmlns", NS); copy.setAttribute("width", w); copy.setAttribute("height", h);
    const img = new Image();
    img.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(new XMLSerializer().serializeToString(copy));
    await img.decode();
    const c = document.createElement("canvas"); c.width = w * scale; c.height = h * scale;
    const ctx = c.getContext("2d");
    ctx.fillStyle = "#fff"; ctx.fillRect(0, 0, c.width, c.height); ctx.drawImage(img, 0, 0, c.width, c.height);
    return new Promise(done => c.toBlob(done, "image/png"));
  }

  relayout() {
    this.view = { x: 0, y: 0, k: 1 };
    if (this._raf) { cancelAnimationFrame(this._raf); this._raf = null; }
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
    this._dragged = false;
    const sx = ev.clientX, sy = ev.clientY;
    const move = e => {
      if (!this._dragged && Math.hypot(e.clientX - sx, e.clientY - sy) < 4) return;   // a click, not a drag
      this._dragged = n.fixed = true;
      const p = this._toGraph(e); n.x = p.x; n.y = p.y; this.render();
    };
    const up = () => {
      window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", up);
      if (!this._dragged) return;
      if (this.layout === "force") this.start(0.3); else this.placeLabels();
    };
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
      this.render(); this.placeLabels();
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
