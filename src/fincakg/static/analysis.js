/* Pure graph analysis used by the Graph tab. No DOM access, so it is unit-tested with node. */
"use strict";

const KGA = (() => {
  const key = (s, t) => JSON.stringify([s, t]);

  function adjacency(edges) {
    const out = new Map();
    for (const e of edges) {
      if (!out.has(e.source)) out.set(e.source, []);
      out.get(e.source).push(e);
    }
    return out;
  }

  /* Edges and nodes of `onto` that the plain graph does not have. */
  function ontologyGain(plain, onto) {
    const had = new Set(plain.edges.map(e => key(e.source, e.target)));
    const causal = new Set(plain.edges.flatMap(e => [e.source, e.target]));
    const gained = onto.edges.filter(e => !had.has(key(e.source, e.target)));
    return {
      edges: new Set(gained.map(e => key(e.source, e.target))),
      nodes: new Set(gained.flatMap(e => [e.source, e.target]).filter(n => !causal.has(n))),
    };
  }

  /* The part of a graph supported by one report, rebuilt from the pipeline trace. */
  function forReport(graph, trace, doc, which) {
    const edges = new Map();
    for (const t of trace) {
      if (t.doc !== doc) continue;
      for (const [source, target] of t["pairs_" + which] || []) {
        const k = key(source, target);
        const e = edges.get(k) || { source, target, weight: 0, docs: 1, evidence: [] };
        e.weight += 1;
        const link = (t.links || []).find(l => l.cause === source && l.effect === target);
        if (link && !(e.score >= link.score)) { e.score = link.score; e.why = link.why; }
        if (e.evidence.length < 3 && !e.evidence.includes(t.sentence)) e.evidence.push(t.sentence);
        edges.set(k, e);
      }
    }
    return restrict(graph, [...edges.values()]);
  }

  /* Links whose checker score is below `min` are dropped; unscored links are kept. */
  const aboveScore = (graph, min) => min > 0 ? restrict(graph, graph.edges.filter(e => e.score == null || e.score >= min)) : graph;

  /* The graph reduced to these links, the terms they join and those terms' superclasses. */
  function restrict(graph, list) {
    const degree = new Map();
    for (const e of list) for (const n of [e.source, e.target]) degree.set(n, (degree.get(n) || 0) + 1);
    const keep = new Set(degree.keys()), queue = [...keep], taxonomy = new Set();
    while (queue.length) {                         // keep the superclass chain of every kept node
      const n = queue.pop();
      for (const t of graph.taxonomy) if (t.source === n) {
        taxonomy.add(t);
        if (!keep.has(t.target)) { keep.add(t.target); queue.push(t.target); }
      }
    }
    return {
      ...graph, edges: list, taxonomy: [...taxonomy],
      nodes: graph.nodes.filter(n => keep.has(n.id)).map(n => ({ ...n, degree: degree.get(n.id) || 0 })),
    };
  }

  function reachable(out, start) {
    const seen = new Set([start]), queue = [start];
    while (queue.length) for (const e of out.get(queue.pop()) || []) {
      if (!seen.has(e.target)) { seen.add(e.target); queue.push(e.target); }
    }
    seen.delete(start);
    return seen;
  }

  /* Causes ranked by how many terms lie downstream of them, then by direct effects. */
  function drivers(edges) {
    const out = adjacency(edges), hasCause = new Set(edges.map(e => e.target));
    return [...out].map(([id, es]) => ({ id, direct: es.length, reach: reachable(out, id).size, root: !hasCause.has(id) }))
      .sort((a, b) => b.reach - a.reach || b.direct - a.direct || a.id.localeCompare(b.id));
  }

  /* Simple directed paths, shortest first. Bounded, so dense graphs stay responsive. */
  function findPaths(edges, from, to, { maxHops = 6, limit = 5, budget = 20000 } = {}) {
    const out = adjacency(edges), found = [];
    if (from === to) return found;
    const queue = [[from, []]];
    for (let i = 0; i < queue.length && i < budget && found.length < limit; i++) {
      const [node, path] = queue[i];
      if (node === to) { found.push(path); continue; }
      if (path.length === maxHops) continue;
      for (const e of out.get(node) || []) {
        if (e.target !== from && !path.some(p => p.target === e.target)) queue.push([e.target, [...path, e]]);
      }
    }
    return found;
  }

  /* The pair whose shortest path is longest: used as the path finder's example. */
  function longestChain(edges) {
    const out = adjacency(edges);
    let best = null;
    for (const start of [...out.keys()].sort()) {
      const dist = new Map([[start, 0]]), queue = [start];
      for (let i = 0; i < queue.length; i++) for (const e of out.get(queue[i]) || []) {
        if (!dist.has(e.target)) { dist.set(e.target, dist.get(queue[i]) + 1); queue.push(e.target); }
      }
      const last = queue[queue.length - 1], hops = dist.get(last);
      if (hops && (!best || hops > best.hops)) best = { from: start, to: last, hops };
    }
    return best;
  }

  /* Layer = longest causal distance from a root cause. Edges that close a loop are ignored. */
  function layers(edges) {
    const out = adjacency(edges), mark = new Map(), order = [], back = new Set();
    const targets = new Set(edges.map(e => e.target));
    const starts = [...new Set(edges.flatMap(e => [e.source, e.target]))]
      .sort((a, b) => targets.has(a) - targets.has(b) || a.localeCompare(b));
    for (const s of starts) {
      if (mark.has(s)) continue;
      mark.set(s, 1);
      const stack = [[s, 0]];
      while (stack.length) {
        const top = stack[stack.length - 1], es = out.get(top[0]) || [];
        if (top[1] === es.length) { mark.set(top[0], 2); order.push(top[0]); stack.pop(); continue; }
        const e = es[top[1]++];
        if (mark.get(e.target) === 1) back.add(e);
        else if (!mark.has(e.target)) { mark.set(e.target, 1); stack.push([e.target, 0]); }
      }
    }
    const layer = new Map(order.map(n => [n, 0]));
    for (const n of order.reverse()) for (const e of out.get(n) || []) {
      if (!back.has(e)) layer.set(e.target, Math.max(layer.get(e.target), layer.get(n) + 1));
    }
    return layer;
  }

  return { key, ontologyGain, forReport, aboveScore, drivers, findPaths, longestChain, layers };
})();

if (typeof module !== "undefined") module.exports = KGA;
