/* fincakg-lite UI. All user and model text is inserted with textContent. */
"use strict";

const $ = sel => document.querySelector(sel);
const state = { docs: {}, current: null, result: null, graph: "onto", traceFilter: "causal", evalLoaded: false };

function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v);
  }
  for (const kid of kids.flat(Infinity)) if (kid != null && kid !== false) el.append(kid instanceof Node ? kid : String(kid));
  return el;
}
const pct = x => (x * 100).toFixed(x < 0.1 ? 2 : 1) + "%";
const pill = (text, cls) => h("span", { class: `pill ${cls}` }, text);
const kindPill = t => pill(t.replace("_concept", "").replace("_instance", " instance"), t);

function toast(msg) {
  const t = $("#toast"); t.textContent = msg; t.classList.add("show");
  clearTimeout(toast._t); toast._t = setTimeout(() => t.classList.remove("show"), 2600);
}

async function api(path, body) {
  const res = await fetch(path, body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {});
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || res.statusText);
  return data;
}

/* ------------------------------------------------------------ documents */
function saveCurrent() {
  if (state.current == null) return;
  const name = $("#docName").value.trim() || state.current;
  const text = $("#docText").value;
  if (name !== state.current) delete state.docs[state.current];
  state.docs[name] = text; state.current = name;
}
function renderDocs() {
  const list = $("#docList"); list.replaceChildren();
  for (const name of Object.keys(state.docs)) {
    list.append(h("button", { class: "doc-chip" + (name === state.current ? " active" : ""), title: name,
      onclick: () => { saveCurrent(); state.current = name; renderDocs(); } }, name));
  }
  $("#docName").value = state.current || "";
  $("#docText").value = state.current ? state.docs[state.current] : "";
}
async function loadSample() {
  const { docs } = await api("/api/sample");
  state.docs = docs; state.current = Object.keys(docs)[0] || null; renderDocs();
}

/* ------------------------------------------------------------ build */
async function build() {
  saveCurrent();
  const docs = Object.fromEntries(Object.entries(state.docs).filter(([, t]) => t.trim()));
  if (!Object.keys(docs).length) return toast("Add some report text first.");
  const btn = $("#buildBtn"); btn.disabled = true; btn.textContent = "Building…";
  try {
    const result = await api("/api/build", { docs, bonding: $("#bondingSel").value });
    state.result = result; state.builtDocs = docs;
    renderOverview(); fillReports(); renderGraph(); renderTrace(); fillNodeOptions();
    toast(`Built: ${state.result.onto.stats.nodes} nodes, ${state.result.onto.stats.relations} causal relations (Onto)`);
  } catch (e) { toast("Build failed: " + e.message); }
  finally { btn.disabled = false; btn.textContent = "Build knowledge graphs"; }
}

/* ------------------------------------------------------------ overview */
function renderOverview() {
  const { log, plain, onto } = state.result, a = plain.stats, b = onto.stats;
  const steps = [
    ["Step 1", log.causal_sentences, `causal of ${log.sentences} sentences`],
    ["Step 2", log.span_pairs, "cause / effect span pairs"],
    ["Step 3", log.keyword_mentions, "vocabulary keyword mentions"],
    ["Step 3*", log.linked_mentions, "FIBO entity links", true],
    ["Step 4", `${log.pairs_plain} → ${log.pairs_onto}`, "causal pairs: plain → onto"],
    ["Step 5", b.taxonomic_edges, "taxonomy edges attached", true],
  ];
  const gainRel = a.relations ? ((b.relations / a.relations - 1) * 100).toFixed(0) : "∞";
  const rows = [["Documents", "docs"], ["Nodes", "nodes"], ["Causal relations", "relations"], ["Unique edges", "unique_edges"],
    ["Density", "density", pct], ["Avg degree", "avg_degree", x => x.toFixed(2)], ["Taxonomic edges", "taxonomic_edges"]];
  const max = k => Math.max(a[k], b[k]) || 1;
  $("#view-overview").replaceChildren(
    h("div", { class: "card" },
      h("p", { class: "finding" },
        "From the same text, adding the ontology raised causal relations from ", h("b", {}, a.relations), " to ", h("b", {}, b.relations),
        ` (+${gainRel}%) and nodes from ${a.nodes} to ${b.nodes}. `,
        "The paper reports the same direction at scale: 11,633 → 32,994 relations over 5,093 10-K reports.")),
    h("div", { class: "card" }, h("h3", {}, "Pipeline"),
      h("p", { class: "sub" }, "Green steps exist only in the FinCaKG-Onto path (Figure 1 of the paper)."),
      h("div", { class: "flow" }, steps.map(([k, n, d, o]) =>
        h("div", { class: "step" + (o ? " onto" : "") }, h("div", { class: "k" }, k), h("div", { class: "n" }, n), h("div", { class: "d" }, d))))),
    h("div", { class: "grid2", style: "margin-top:16px" },
      h("div", { class: "card" }, h("h3", {}, "Graph statistics (paper Table 5)"),
        h("p", { class: "sub" }, "Density = unique edges / N(N−1); degree = 2·unique edges / N. The paper does not state its definitions."),
        h("table", { class: "cmp" },
          h("tr", {}, h("th", {}, ""), h("th", {}, "FinCaKG"), h("th", {}, "FinCaKG-Onto")),
          rows.map(([label, k, f = x => x]) => h("tr", {}, h("td", {}, label),
            h("td", {}, f(a[k]), h("div", { class: "bar", style: `width:${(a[k] / max(k)) * 100}%;margin-left:auto` })),
            h("td", {}, f(b[k]), h("div", { class: "bar onto", style: `width:${(b[k] / max(k)) * 100}%;margin-left:auto` })))))),
      h("div", { class: "card" }, h("h3", {}, "Why the ontology adds edges"),
        h("p", {}, "Step 3 only finds terms from the keyword vocabulary. Step 3* is a second, independent detector that links mentions such as ",
          h("i", {}, "“OTC derivative”"), " to FIBO concepts (", h("i", {}, "Derivative (finance)"), "). Cause spans with no vocabulary keyword still produce edges."),
        h("p", {}, "Then the taxonomy (", h("code", {}, "rdfs:subClassOf"), ", ", h("code", {}, "rdf:type"),
          ") lets you propose new causes: if a class causes X, its subclasses ", h("i", {}, "might"), " too. See the Explore tab."),
        h("div", { class: "legend", style: "margin-top:12px" }, legendItems())))
  );
}
function legendItems() {
  return [
    h("span", {}, h("i", { style: "background:var(--investo)" }), "Investo concept (Step 3)"),
    h("span", {}, h("i", { style: "background:var(--fibo)" }), "FIBO concept (Step 3*)"),
    h("span", {}, h("i", { style: "background:var(--inst)" }), "FIBO instance"),
    h("span", {}, h("i", { class: "line", style: "border-color:var(--cause)" }), "cause"),
    h("span", {}, h("i", { class: "dash", style: "border-color:var(--fibo)" }), "subClassOf / type"),
  ];
}

/* ------------------------------------------------------------ explore */
function fillNodeOptions() {
  const dl = $("#nodeOptions"); dl.replaceChildren();
  const ids = new Set([...state.result.onto.nodes, ...state.result.plain.nodes].map(n => n.id));
  [...ids].sort().forEach(id => dl.append(h("option", { value: id })));
  if (!$("#anchorInput").value && ids.has("Bad debt")) $("#anchorInput").value = "Bad debt";
}
function exploreAnchor(id) { $("#anchorInput").value = id; switchView("explore"); runExplore(); }
async function runExplore() {
  if (!state.builtDocs) return toast("Build the graphs first.");
  const anchor = $("#anchorInput").value.trim();
  if (!anchor) return;
  const graph = $("#exploreGraph").value, depth = +$("#exploreDepth").value;
  let r;
  try { r = await api("/api/explore", { docs: state.builtDocs, anchor, graph, depth, bonding: state.result.bonding }); }
  catch (e) { return toast(e.message); }
  const maxW = Math.max(1, ...r.direct_causes.map(c => c[1]), ...r.effects.map(c => c[1]));
  const rank = (items, evid) => items.length ? h("ul", { class: "rank" }, items.map(([lbl, w]) => h("li", {},
    h("div", { class: "row" }, h("span", { class: "lbl", onclick: () => exploreAnchor(lbl) }, lbl), h("span", { class: "w" }, "×" + w)),
    h("div", { class: "wbar", style: `width:${(w / maxW) * 100}%` }),
    h("details", {}, h("summary", {}, "evidence"), h("div", { class: "ev" }, (evid[lbl] || []).map(s => h("p", {}, s))))))) : h("p", { class: "sub" }, "none found");
  const out = $("#exploreOut");
  out.replaceChildren(
    h("div", { class: "ego" },
      h("div", { class: "card" }, h("h3", {}, `Causes (${r.direct_causes.length})`), rank(r.direct_causes, r.evidence)),
      h("div", { class: "card anchor-card" }, h("div", { class: "sub" }, graph === "onto" ? "FinCaKG-Onto" : "FinCaKG"),
        h("h2", {}, r.anchor), h("div", {}, r.types.map(kindPill)),
        !r.types.length ? h("p", { class: "sub", style: "margin-top:10px" }, "Not a node in this graph. Names match exactly.") : null),
      h("div", { class: "card" }, h("h3", {}, `Effects (${r.effects.length})`), rank(r.effects, r.effect_evidence))),
    h("div", { class: "card", style: "margin-top:16px" },
      h("h3", {}, `Ontology-inferred hypotheses (${r.inferred_causes.length})`),
      h("div", { class: "callout" }, "These causes are not stated in any sentence. They are proposed because they are subclasses or instances of a stated cause (paper §6.2). Treat them as candidates to verify, not facts. Ranked by textual evidence (co-mentioned with the anchor > mentioned in the corpus > unattested), then by score = parent edge weight × 0.5^(hops − 1)."),
      graph === "plain" ? h("p", { class: "sub" }, "The plain FinCaKG has no taxonomy, so it cannot infer anything. Switch to FinCaKG-Onto.") :
        r.inferred_causes.length ? r.inferred_causes.map(x => h("div", { class: "hypo" },
          h("span", { class: "cand", onclick: () => exploreAnchor(x.candidate) }, x.candidate),
          h("span", { class: "arrow" }, x.levels > 1 ? `subClassOf×${x.levels} →` : "subClassOf/type →"),
          h("span", {}, x.via), h("span", { class: "arrow" }, "cause →"), h("b", {}, r.anchor),
          h("span", { class: "spacer" }), pill(x.evidence, "ev-" + x.evidence), h("span", { class: "score" }, x.score.toFixed(2)),
          (x.evidence_sentences || []).length ? h("details", { class: "hypo-ev" }, h("summary", {}, "co-mention"),
            x.evidence_sentences.map(s => h("p", {}, s))) : null)) :
        h("p", { class: "sub" }, "No cause of this anchor is a FIBO class with subclasses.")));
}

/* ------------------------------------------------------------ trace */
function renderTrace() {
  if (!state.result) return;
  const f = state.traceFilter;
  const isGain = t => t.pairs_onto && t.pairs_onto.length > (t.pairs_plain || []).length;
  const items = state.result.trace.filter(t => f === "all" || (f === "causal" && t.causal) || (f === "gain" && isGain(t)));
  $("#traceCount").textContent = `${items.length} of ${state.result.trace.length} sentences`;
  const out = $("#traceOut"); out.replaceChildren();
  if (!items.length) return out.append(h("div", { class: "empty" }, "No sentences match this filter."));
  for (const t of items) {
    const card = h("div", { class: "sent" + (isGain(t) ? " gain" : "") },
      h("div", { class: "meta" }, h("span", {}, t.doc), pill(t.causal ? "Step 1: causal" : "Step 1: not causal", t.causal ? "yes" : "no"),
        isGain(t) ? pill("edges gained by ontology", "gain") : null));
    if (!t.tokens) { card.append(h("div", {}, t.sentence)); out.append(card); continue; }
    card.append(h("div", { class: "toks" }, t.tokens.map((tok, i) => {
      const tag = t.tags[i]; const span = tag === "O" ? "" : tag.slice(2);
      return [h("span", { class: `tok ${span} ${tag.startsWith("B-") ? "B" : ""}` }, tok, tag.startsWith("B-") ? h("sup", {}, tag) : null), " "];
    })));
    const ments = (arr) => arr.length ? arr.map(m => pill(m.entity, m.kind)) : h("span", { class: "sub", style: "margin:0" }, "none");
    const plainSet = new Set((t.pairs_plain || []).map(p => p.join("→")));
    const scoreOf = (c, e, show) => {
      const l = show && (t.links || []).find(x => x.cause === c && x.effect === e);
      return l ? h("b", { class: l.score < 0.5 ? "bad" : "ok" }, " " + l.score.toFixed(2)) : null;
    };
    const pairs = (arr, markGain) => arr.length ? arr.map(([c, e]) => h("span", { class: "pair" + (markGain && !plainSet.has(c + "→" + e) ? " gain" : "") }, `${c} → ${e}`, scoreOf(c, e, markGain)))
      : h("span", { class: "sub", style: "margin:0" }, "none");
    card.append(h("div", { class: "stepgrid" },
      h("div", { class: "k" }, "Step 3"), h("div", { class: "v" }, "cause: ", ments(t.keywords.cause), " effect: ", ments(t.keywords.effect)),
      h("div", { class: "k" }, "Step 3*"), h("div", { class: "v" }, "cause: ", ments(t.linked.cause), " effect: ", ments(t.linked.effect)),
      h("div", { class: "k" }, "Step 4 plain"), h("div", { class: "v" }, pairs(t.pairs_plain, false)),
      h("div", { class: "k" }, "Step 4 onto"), h("div", { class: "v" }, pairs(t.pairs_onto, true))));
    out.append(card);
  }
}

/* ------------------------------------------------------------ eval */
async function renderEval() {
  if (state.evalLoaded) return;
  const view = $("#view-eval");
  let r;
  try { r = await api("/api/eval"); } catch (e) { view.replaceChildren(h("div", { class: "empty" }, e.message)); return; }
  state.evalLoaded = true;
  const names = { step1: "Step 1: causal sentence", CAUSE: "Step 2: CAUSE span", EFFECT: "Step 2: EFFECT span", span_micro: "Step 2: micro average" };
  const same = (a, b) => (a || "").trim() === (b || "").trim();
  view.replaceChildren(
    h("div", { class: "card" }, h("h3", {}, "Scores on data/gold_spans.jsonl"),
      h("p", { class: "sub" }, "Same metrics as the paper: binary P/R/F1 (Table 3), strict span matching like seqeval (Figure 2). These are rule-based baselines; the paper uses BERT and ilab-FinCau."),
      h("table", { class: "scores" }, h("tr", {}, ["", "Precision", "Recall", "F1", "TP", "FP", "FN"].map(x => h("th", {}, x))),
        Object.entries(r.scores).map(([k, s]) => h("tr", {}, h("td", {}, names[k] || k), h("td", {}, pct(s.precision)), h("td", {}, pct(s.recall)),
          h("td", {}, h("b", {}, pct(s.f1))), h("td", {}, s.tp), h("td", {}, s.fp), h("td", {}, s.fn))))),
    ...edgeCard(r.edges),
    checkerCard(r.edges.checker),
    h("div", { class: "card" }, h("h3", {}, "Step 2 examples: gold vs predicted spans"),
      r.examples.map(ex => {
        const s1ok = ex.pred_causal === ex.causal;
        return h("div", { class: "ex" },
          h("div", { class: "q" }, ex.sentence),
          h("div", { class: "cmp" },
            h("span", { class: "h" }, ""), h("span", { class: "h" }, "GOLD"), h("span", { class: "h" }, "PREDICTED"),
            h("span", { class: "h" }, "causal"), h("span", {}, String(ex.causal)), h("span", { class: s1ok ? "ok" : "bad" }, String(ex.pred_causal)),
            ex.causal ? [h("span", { class: "h" }, "cause"), h("span", {}, ex.cause), h("span", { class: same(ex.cause, ex.pred_cause) ? "ok" : "bad" }, ex.pred_cause ?? "–"),
              h("span", { class: "h" }, "effect"), h("span", {}, ex.effect), h("span", { class: same(ex.effect, ex.pred_effect) ? "ok" : "bad" }, ex.pred_effect ?? "–")] : null),
          ex.note ? h("div", { class: "note" }, ex.note) : null);
      })));
}

function edgeCard(E) {
  const label = { cartesian: "Cartesian (paper)", clause: "Clause-aware" }, gname = { plain: "FinCaKG", onto: "FinCaKG-Onto" };
  const rows = [];
  for (const [b, splits] of Object.entries(E.table))
    for (const [sp, graphs] of Object.entries(splits))
      for (const [g, s] of Object.entries(graphs))
        rows.push(h("tr", { class: b === "clause" ? "hl" : "" }, h("td", {}, label[b]), h("td", {}, sp), h("td", {}, gname[g]),
          h("td", {}, pct(s.precision)), h("td", {}, pct(s.recall)), h("td", {}, h("b", {}, pct(s.f1))),
          h("td", {}, s.tp), h("td", {}, s.fp), h("td", {}, s.fn), h("td", {}, s.reversed)));
  const sign = x => (x >= 0 ? "+" : "") + (x * 100).toFixed(1);
  const key = p => p.join(" → ");
  const edgeList = (pred, gold) => {
    const g = new Set(gold.map(key)), pr = new Set(pred.map(key));
    const items = [...pred.map(p => h("span", { class: "pair " + (g.has(key(p)) ? "ok" : "bad") }, key(p))),
      ...gold.filter(p => !pr.has(key(p))).map(p => h("span", { class: "pair miss" }, key(p)))];
    return items.length ? items : h("span", { class: "sub", style: "margin:0" }, "none");
  };
  return [
    h("div", { class: "card" }, h("h3", {}, "Steps 1–4: causal edges (data/gold_edges.jsonl)"),
      h("p", { class: "sub" }, "The paper compares the two graphs only by size. This scores the edges themselves: micro P/R/F1 over (sentence, cause, effect) triples against hand-labelled gold edges. ‘rev’ counts predicted edges whose reverse is gold (direction errors). The test split was held out while the clause-aware bonder was developed on dev; it is small and single-annotator, so read it as a sanity check, not a benchmark."),
      h("table", { class: "scores" }, h("tr", {}, ["Bonding", "Split", "Graph", "Precision", "Recall", "F1", "TP", "FP", "FN", "rev"].map(x => h("th", {}, x))), rows),
      h("h4", { style: "margin-top:16px" }, "Paired bootstrap (2,000 resamples of sentences)"),
      h("table", { class: "scores" }, h("tr", {}, ["Comparison", "ΔF1 (pts)", "95% interval", "p (one-sided)", "n"].map(x => h("th", {}, x))),
        E.bootstrap.map(t => h("tr", {}, h("td", {}, t.label), h("td", {}, h("b", {}, sign(t.delta_f1))),
          h("td", {}, `[${sign(t.ci95[0])}, ${sign(t.ci95[1])}]`), h("td", {}, t.p_value < 0.001 ? "< 0.001" : t.p_value.toFixed(3)), h("td", {}, t.sentences))))),
    h("div", { class: "card" }, h("h3", {}, "Edge examples (FinCaKG-Onto)"),
      h("p", { class: "sub" }, h("span", { class: "pair ok" }, "correct"), " ", h("span", { class: "pair bad" }, "false positive"), " ", h("span", { class: "pair miss" }, "missed gold edge")),
      E.examples.cartesian.map((ex, i) => {
        const cl = E.examples.clause[i];
        return h("div", { class: "ex" },
          h("div", { class: "q" }, ex.sentence, " ", pill(ex.split, ex.split === "test" ? "gain" : "no")),
          h("div", { class: "stepgrid" },
            h("div", { class: "k" }, "Cartesian"), h("div", { class: "v" }, edgeList(ex.pred_onto, ex.edges)),
            h("div", { class: "k" }, "Clause-aware"), h("div", { class: "v" }, edgeList(cl.pred_onto, ex.edges))),
          ex.note ? h("div", { class: "note" }, ex.note) : null);
      })),
  ];
}

function checkerCard(C) {
  if (!C) return "";
  const bond = { cartesian: "Cartesian (paper)", clause: "Clause-aware" }, kind = { none: "no checker", text: "text features only", full: "text + ontology features" };
  const sign = x => (x >= 0 ? "+" : "") + (x * 100).toFixed(1), max = Math.max(...C.weights.map(w => Math.abs(w.weight)));
  return h("div", { class: "card" }, h("h3", {}, "Link checker: can a model spot the wrong links?"),
    h("p", { class: "sub" }, `Logistic regression on ${C.candidates} candidate links (${C.wrong} wrong) from ${C.sentences} labelled sentences. Links scoring below ${C.threshold} are dropped. Every sentence is scored by a model trained without it. Settings were fixed before looking at results, but the features were designed after reading the errors on these same sentences, so expect lower scores on new text.`),
    h("table", { class: "scores" }, h("tr", {}, ["Bonding", "Checker", "Precision", "Recall", "F1", "TP", "FP", "FN"].map(x => h("th", {}, x))),
      C.rows.map(r => h("tr", { class: r.checker === "full" ? "hl" : "" }, h("td", {}, bond[r.bonding]), h("td", {}, kind[r.checker]),
        h("td", {}, pct(r.precision)), h("td", {}, pct(r.recall)), h("td", {}, h("b", {}, pct(r.f1))), h("td", {}, r.tp), h("td", {}, r.fp), h("td", {}, r.fn)))),
    h("p", { style: "margin:10px 0 0" }, `Ranking quality (AUC, 0.5 = chance): ${C.auc.text.toFixed(2)} with text features only, ${C.auc.full.toFixed(2)} with ontology features added.`),
    h("h4", { style: "margin-top:16px" }, "Paired bootstrap (2,000 resamples of sentences)"),
    h("table", { class: "scores" }, h("tr", {}, ["Comparison", "ΔF1 (pts)", "95% interval", "p (one-sided)"].map(x => h("th", {}, x))),
      C.bootstrap.map(t => h("tr", {}, h("td", {}, t.label), h("td", {}, h("b", {}, sign(t.delta_f1))),
        h("td", {}, `[${sign(t.ci95[0])}, ${sign(t.ci95[1])}]`), h("td", {}, t.p_value < 0.001 ? "< 0.001" : t.p_value.toFixed(3))))),
    h("h4", { style: "margin-top:16px" }, "What the model learned"),
    h("p", { class: "sub", style: "margin:0 0 6px" }, "Weight of each feature: red lowers the score, green raises it."),
    h("table", { class: "scores" }, C.weights.filter(w => Math.abs(w.weight) >= 0.1).map(w => h("tr", {}, h("td", {}, w.text), h("td", {}, pill(w.group, w.group === "ontology" ? "FIBO_concept" : "no")),
      h("td", { style: "width:35%" }, h("div", { class: "bar", style: `width:${(Math.abs(w.weight) / max) * 100}%;background:${w.weight < 0 ? "#b91c1c" : "var(--fibo)"}` })),
      h("td", {}, (w.weight > 0 ? "+" : "") + w.weight.toFixed(2))))));
}

/* ------------------------------------------------------------ wiring */
function switchView(name) {
  document.querySelectorAll("nav.tabs button").forEach(b => b.classList.toggle("active", b.dataset.view === name));
  document.querySelectorAll(".view").forEach(v => v.classList.toggle("active", v.id === "view-" + name));
  if (name === "graph" && state.result) kg.onShow();
  if (name === "eval") renderEval();
}

document.addEventListener("DOMContentLoaded", async () => {
  initGraphTab();
  document.querySelectorAll("nav.tabs button").forEach(b => b.addEventListener("click", () => switchView(b.dataset.view)));
  document.querySelectorAll("#traceSeg button").forEach(b => b.addEventListener("click", () => {
    state.traceFilter = b.dataset.f;
    document.querySelectorAll("#traceSeg button").forEach(x => x.classList.toggle("active", x === b));
    renderTrace();
  }));
  $("#buildBtn").addEventListener("click", build);
  $("#exploreBtn").addEventListener("click", runExplore);
  $("#anchorInput").addEventListener("keydown", e => { if (e.key === "Enter") runExplore(); });
  $("#resetBtn").addEventListener("click", async () => { await loadSample(); toast("Sample reports restored."); });
  $("#addDoc").addEventListener("click", () => {
    saveCurrent(); let i = 1; while (state.docs[`report_${i}.txt`] != null) i++;
    state.current = `report_${i}.txt`; state.docs[state.current] = ""; renderDocs(); $("#docText").focus();
  });
  $("#delDoc").addEventListener("click", () => {
    if (state.current == null) return;
    delete state.docs[state.current]; state.current = Object.keys(state.docs)[0] || null; renderDocs();
  });
  $("#uploadBtn").addEventListener("click", () => $("#fileInput").click());
  $("#fileInput").addEventListener("change", async e => {
    saveCurrent();
    for (const f of e.target.files) state.docs[f.name] = await f.text();
    if (e.target.files.length) state.current = e.target.files[0].name;
    e.target.value = ""; renderDocs();
  });
  $("#docText").addEventListener("blur", saveCurrent);
  $("#docName").addEventListener("change", () => { saveCurrent(); renderDocs(); });
  try { await loadSample(); await build(); } catch (e) { toast("Could not load sample: " + e.message); }
  const tab = location.hash.slice(1);
  if (["graph", "explore", "trace", "eval"].includes(tab)) { switchView(tab); if (tab === "explore") runExplore(); }
});
