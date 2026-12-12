/* Graph tab: toolbar, node details, key drivers, path finder. Uses $, h, state and friends from app.js. */
"use strict";

let kg;
const graphTab = { minScore: 0, report: "", gainOn: false, view: null, gain: null };

function fillReports() {
  const names = Object.keys(state.builtDocs), sel = $("#reportSel");
  if (!names.includes(graphTab.report)) graphTab.report = "";
  sel.replaceChildren(h("option", { value: "" }, "All reports"), ...names.map(n => h("option", { value: n }, n)));
  sel.value = graphTab.report;
}

function graphFor(which) {
  const g = state.result[which];
  return KGA.aboveScore(graphTab.report ? KGA.forReport(g, state.result.trace, graphTab.report, which) : g, graphTab.minScore);
}

function renderGraph() {
  if (!state.result) return;
  graphTab.view = graphFor(state.graph);
  graphTab.gain = state.graph === "onto" ? KGA.ontologyGain(graphFor("plain"), graphTab.view) : null;
  kg.setData(graphTab.view.nodes, graphTab.view.edges, graphTab.view.taxonomy);
  syncGraphControls();
  showNode(null);
}

function syncGraphControls() {
  document.querySelectorAll("#graphSeg button").forEach(b => b.classList.toggle("active", b.dataset.g === state.graph));
  document.querySelectorAll("#layoutSeg button").forEach(b => b.classList.toggle("active", b.dataset.l === kg.layout));
  const scored = state.result.onto.edges.some(e => e.score != null);
  document.querySelectorAll(".score-control").forEach(el => { el.hidden = !scored; });
  $("#showGain").disabled = state.graph === "plain";
  $("#showTax").disabled = state.graph === "plain" || kg.layout === "flow";
  kg.setGain(graphTab.gainOn ? graphTab.gain : null);
}

const isGained = e => !!graphTab.gain && graphTab.gain.edges.has(KGA.key(e.source, e.target));
const scorePill = e => e.score == null ? null : h("span", { class: "pill " + (e.score < 0.5 ? "err" : "yes"), title: "Link checker: estimated chance that this link is correct" }, e.score.toFixed(2));
const evidence = e => h("div", { class: "ev" }, e.evidence.map(s => h("p", {}, s)),
  (e.why || []).length ? [h("p", {}, h("b", {}, "Why this score")),
    e.why.map(w => h("p", { class: w.effect > 0 ? "ok" : "bad" }, `${w.effect > 0 ? "▲" : "▼"} ${w.text}`))] : null);

/* ------------------------------------------------------------ default panel */
function graphLegend() {
  const items = legendItems();
  if (graphTab.gainOn && graphTab.gain) {
    items[3] = h("span", {}, h("i", { class: "line", style: "border-color:var(--cause)" }), "cause, found only with the ontology");
    items.splice(4, 0, h("span", {}, h("i", { class: "line", style: "border-color:#a8a6a0" }), "cause, in both graphs"),
      h("span", {}, h("i", { style: "background:#fff;border:2.5px solid #f59e0b" }), "term new to the causal graph"));
  }
  return h("div", { class: "legend", style: "margin-top:18px" }, items);
}

function showOverviewPanel() {
  const g = graphTab.view, causal = g.nodes.filter(n => n.degree > 0).length;
  const rows = KGA.drivers(g.edges).slice(0, 6), max = rows.length ? rows[0].reach : 1;
  const gain = graphTab.gain;
  $("#nodePanel").replaceChildren(
    h("h3", {}, g.name), h("p", { class: "sub" }, graphTab.report || "All reports", ` · ${causal} terms · ${g.edges.length} causal links`),
    gain ? h("p", {}, h("b", {}, `${gain.edges.size} of ${g.edges.length}`), ` links and ${gain.nodes.size} terms appear only because of the ontology. `,
      h("span", { class: "sub" }, "More links does not mean all are correct; see Evaluation.")) : "",
    scoreSummary(g),
    h("h4", {}, "Key drivers"),
    h("p", { class: "sub", style: "margin:0 0 4px" }, "Ranked by how many terms are downstream of each cause."),
    rows.length ? h("ul", { class: "rank" }, rows.map(d => h("li", {},
      h("div", { class: "row" }, h("button", { class: "link lbl", onclick: () => kg.select(d.id) }, d.id), h("span", { class: "w" }, `${d.reach} downstream`)),
      h("div", { class: "wbar", style: `width:${(d.reach / max) * 100}%` })))) : h("p", { class: "sub" }, "No causal links here."),
    pathFinder(), graphLegend());
}

function scoreSummary(g) {
  const all = g.edges.filter(e => e.score != null), low = all.filter(e => e.score < 0.5).length;
  if (!all.length) return "";
  return h("div", {}, h("h4", {}, "Link checker"),
    h("p", { style: "margin:0 0 4px" }, h("b", {}, `${low} of ${all.length}`), " links score below 0.50 and look doubtful (dashed)."),
    h("p", { class: "sub", style: "margin:0" }, "A small model trained on 33 labelled sentences. It makes mistakes, so treat scores as hints. ",
      h("button", { class: "link", onclick: () => switchView("eval") }, "How good is it?")));
}

/* ------------------------------------------------------------ path finder */
function pathFinder(from = "", to = "") {
  const g = graphTab.view, example = KGA.longestChain(g.edges), out = h("div", {});
  const a = h("input", { list: "pathTerms", placeholder: "From (cause)", "aria-label": "Path from", value: from });
  const b = h("input", { list: "pathTerms", placeholder: "To (effect)", "aria-label": "Path to", value: to });
  const resolve = v => (g.nodes.find(n => n.id.toLowerCase() === v.trim().toLowerCase()) || {}).id;
  const run = () => {
    const s = resolve(a.value), t = resolve(b.value);
    kg.setPath(null);
    if (!s || !t) return out.replaceChildren(h("p", { class: "sub", style: "margin:0" }, "Pick two terms from the list."));
    const paths = KGA.findPaths(g.edges, s, t);
    if (!paths.length) return out.replaceChildren(h("p", { class: "sub", style: "margin:0" }, `No causal path from ${s} to ${t} in this graph.`));
    const ev = h("div", {});
    const pick = (p, btn) => {
      out.querySelectorAll(".chain").forEach(x => x.classList.toggle("active", x === btn));
      kg.setPath(p);
      ev.replaceChildren(...p.map(e => h("div", { style: "margin-top:8px;font-size:12.5px" },
        h("b", {}, `${e.source} → ${e.target}`), " ", scorePill(e), isGained(e) ? [" ", pill("ontology", "gain")] : null, evidence(e))));
    };
    const btns = paths.map(p => { const btn = h("button", { class: "chain", onclick: () => pick(p, btn) }, [p[0].source, ...p.map(e => e.target)].join(" → ")); return btn; });
    out.replaceChildren(...btns,
      paths.some(p => p.length > 1) ? h("p", { class: "sub", style: "margin:8px 0 0" }, "A chain joins links from separate sentences. It is a lead to check, not proof that the first term causes the last.") : "", ev);
    pick(paths[0], btns[0]);
  };
  const enter = e => { if (e.key === "Enter") run(); };
  a.addEventListener("keydown", enter); b.addEventListener("keydown", enter);
  const box = h("div", {}, h("h4", {}, "Find a causal path"),
    h("datalist", { id: "pathTerms" }, g.nodes.filter(n => n.degree > 0).map(n => h("option", { value: n.id }))),
    h("div", { class: "pathform" }, a, b, h("button", { class: "btn small", onclick: run }, "Find path")),
    example && !from ? h("button", { class: "link", onclick: () => { a.value = example.from; b.value = example.to; run(); } }, `Try: ${example.from} → ${example.to}`) : null, out);
  return box;
}

/* ------------------------------------------------------------ node panel */
function showNode(id) {
  if (!state.result || !graphTab.view) return;
  if (!id) return showOverviewPanel();
  const g = graphTab.view, node = g.nodes.find(n => n.id === id) || { types: [] };
  const by = side => g.edges.filter(e => e[side] === id).sort((x, y) => y.weight - x.weight);
  const causes = by("target"), effects = by("source"), tax = g.taxonomy.filter(t => t.source === id || t.target === id);
  const driver = KGA.drivers(g.edges).find(d => d.id === id);
  const list = (edges, side) => edges.length ? h("ul", { class: "rank" }, edges.map(e => h("li", {},
    h("div", { class: "row" }, h("button", { class: "link lbl", onclick: () => kg.select(e[side]) }, e[side]),
      isGained(e) ? pill("ontology", "gain") : null, scorePill(e), h("span", { class: "w" }, "×" + e.weight)),
    h("details", {}, h("summary", {}, e.why ? "evidence and score" : "evidence"), evidence(e))))) : h("p", { class: "sub", style: "margin:0" }, "none");
  $("#nodePanel").replaceChildren(
    h("button", { class: "link", onclick: () => kg.select(null) }, "← Back to graph summary"),
    h("h3", { style: "margin-top:8px" }, id), h("div", { class: "types" }, node.types.map(kindPill)),
    driver ? h("p", { class: "sub", style: "margin:0 0 10px" }, `${driver.root ? "Root cause · " : ""}${driver.reach} terms downstream`) : "",
    h("button", { class: "btn small", onclick: () => exploreAnchor(id) }, "Open in Explore →"),
    h("h4", {}, `Causes (${causes.length})`), list(causes, "source"),
    h("h4", {}, `Effects (${effects.length})`), list(effects, "target"),
    tax.length ? h("h4", {}, "Taxonomy") : "",
    tax.length ? h("ul", { class: "rank" }, tax.map(t => h("li", {}, `${t.source} — ${t.rel} → ${t.target}`))) : "",
    effects.length ? pathFinder(id) : "");
}

/* ------------------------------------------------------------ wiring */
function initGraphTab() {
  kg = new KGraph($("#graph"), { onSelect: showNode });
  document.querySelectorAll("#graphSeg button").forEach(b => b.addEventListener("click", () => { state.graph = b.dataset.g; renderGraph(); }));
  document.querySelectorAll("#layoutSeg button").forEach(b => b.addEventListener("click", () => { kg.setLayout(b.dataset.l); syncGraphControls(); }));
  $("#reportSel").addEventListener("change", e => { graphTab.report = e.target.value; renderGraph(); });
  $("#showGain").addEventListener("change", e => { graphTab.gainOn = e.target.checked; syncGraphControls(); if (!kg.selected && !kg.path) showNode(null); });
  $("#showScores").addEventListener("change", e => kg.setShowScores(e.target.checked));
  $("#minScore").addEventListener("input", e => { $("#minScoreOut").textContent = (+e.target.value).toFixed(2); });
  $("#minScore").addEventListener("change", e => { graphTab.minScore = +e.target.value; renderGraph(); });
  $("#showTax").addEventListener("change", e => kg.setShowTax(e.target.checked));
  $("#graphSearch").addEventListener("input", e => kg.applyFilters(e.target.value));
  $("#fitBtn").addEventListener("click", () => kg.relayout());
  $("#zoomFitBtn").addEventListener("click", () => kg.fit());
  $("#wideBtn").addEventListener("click", e => {
    const on = document.querySelector(".app").classList.toggle("wide");
    e.target.setAttribute("aria-pressed", on); e.target.textContent = on ? "Show reports" : "Wide view";
    if (kg.layout === "flow") kg.relayout(); else kg.fit();
  });
  $("#pngBtn").addEventListener("click", async () => {
    try {
      const url = URL.createObjectURL(await kg.toPng());
      h("a", { href: url, download: `${graphTab.view.name}${graphTab.report ? "-" + graphTab.report.replace(/\.\w+$/, "") : ""}.png` }).click();
      setTimeout(() => URL.revokeObjectURL(url), 5000);
    } catch (e) { toast("Could not save the image: " + e.message); }
  });
}
