"""Step 5: the causality knowledge graph, its statistics (paper Table 5) and
the ontology-based inference exploration (paper Section 6.2)."""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from .resources import Ontology


@dataclass
class CausalKG:
    name: str
    node_types: dict[str, set[str]] = field(default_factory=dict)
    causal: Counter = field(default_factory=Counter)  # (cause, effect) -> frequency
    evidence: dict[tuple[str, str], list[str]] = field(default_factory=dict)
    edge_docs: dict[tuple[str, str], set[str]] = field(default_factory=dict)
    subclass_of: set[tuple[str, str]] = field(default_factory=set)  # T-Box
    type_of: set[tuple[str, str]] = field(default_factory=set)  # A-Box
    docs: set[str] = field(default_factory=set)

    # ------------------------------------------------------------ building
    def add_node(self, label: str, kind: str) -> None:
        self.node_types.setdefault(label, set()).add(kind)

    def add_causal(self, cause: str, effect: str, sentence: str, doc: str = "", max_evidence: int = 3) -> None:
        self.causal[(cause, effect)] += 1
        self.edge_docs.setdefault((cause, effect), set()).add(doc)
        ev = self.evidence.setdefault((cause, effect), [])
        if len(ev) < max_evidence and sentence not in ev:
            ev.append(sentence)

    def attach_taxonomy(self, onto: Ontology, include_ancestors: bool = True) -> None:
        """Add rdfs:subClassOf / rdf:type edges for every FIBO node in the graph.

        With include_ancestors the full superclass chain is added, so that a
        node can later be reached through its parents (as in Figure 3).
        """
        queue = [n for n, kinds in self.node_types.items() if kinds & {"FIBO_concept", "FIBO_instance"}]
        seen = set(queue)
        while queue:
            node = queue.pop()
            ups = [("type", c) for c in onto.types.get(node, ())] + [
                ("sub", p) for p in onto.parents.get(node, ())
            ]
            for rel, parent in ups:
                (self.type_of if rel == "type" else self.subclass_of).add((node, parent))
                if include_ancestors and parent not in seen:
                    seen.add(parent)
                    self.add_node(parent, "FIBO_concept")
                    queue.append(parent)

    # ------------------------------------------------------------ stats
    def causal_nodes(self) -> set[str]:
        return {n for edge in self.causal for n in edge}

    def stats(self) -> dict[str, float]:
        """Graph statistics over the causal (fincakg:cause) layer.

        Definitions used here (the paper does not state them):
          relations      = causal relation occurrences (with frequency)
          unique_edges   = distinct directed (cause, effect) pairs
          density        = unique_edges / (N * (N - 1))   directed density
          avg_degree     = 2 * unique_edges / N           mean in+out degree
        """
        n = len(self.causal_nodes())
        u = len(self.causal)
        return {
            "docs": len(self.docs),
            "nodes": n,
            "relations": sum(self.causal.values()),
            "unique_edges": u,
            "density": u / (n * (n - 1)) if n > 1 else 0.0,
            "avg_degree": 2 * u / n if n else 0.0,
            "taxonomic_edges": len(self.subclass_of) + len(self.type_of),
        }

    # ------------------------------------------------------------ exploration
    def causes_of(self, effect: str) -> list[tuple[str, int]]:
        return sorted(
            ((c, w) for (c, e), w in self.causal.items() if e == effect), key=lambda x: (-x[1], x[0])
        )

    def effects_of(self, cause: str) -> list[tuple[str, int]]:
        return sorted(
            ((e, w) for (c, e), w in self.causal.items() if c == cause), key=lambda x: (-x[1], x[0])
        )

    def explore(
        self,
        anchor: str,
        onto: Ontology | None = None,
        depth: int = 1,
        mentions: dict[str, set[int]] | None = None,
        sentences: list[str] | None = None,
        decay: float = 0.5,
    ) -> dict:
        """Section 6.2: query an anchor, list its causes, then expand every
        cause that is a FIBO concept to its subclasses/instances.

        Expanded nodes are *hypotheses* ("might also cause"), never facts:
        they are returned separately with the path that produced them.

        The paper lists hypotheses unranked. Here each one gets
          score    = w(cause -> anchor) / max_w  *  decay ** (levels - 1)
                     (stronger parent link, fewer taxonomy hops = higher),
          evidence = "co-mentioned" if some corpus sentence names both the
                     candidate and the anchor, "mentioned" if the candidate
                     occurs anywhere in the corpus, else "unattested",
        and the list is sorted by evidence, then score. `mentions` maps an
        entity to the indices of the `sentences` that mention it.
        """
        direct = self.causes_of(anchor)
        inferred: list[dict[str, Any]] = []
        if onto is not None:
            known = {c for c, _ in direct} | {anchor}
            max_w = max((w for _, w in direct), default=1)
            for cause, weight in direct:
                if onto.kind(cause) != "FIBO_concept":
                    continue
                for sub, level in onto.subclasses(cause, depth):
                    if sub in known:
                        continue
                    rel = "rdf:type" if sub in onto.instances and level == 1 else "rdfs:subClassOf"
                    hyp = {
                        "candidate": sub,
                        "via": cause,
                        "levels": level,
                        "score": round(weight / max_w * decay ** (level - 1), 4),
                        "path": f"{sub} --{rel}{'*' if level > 1 else ''}--> {cause} --cause({weight})--> {anchor}",
                    }
                    if mentions is not None:
                        both = sorted(mentions.get(sub, set()) & mentions.get(anchor, set()))
                        hyp["evidence"] = (
                            "co-mentioned" if both else "mentioned" if mentions.get(sub) else "unattested"
                        )
                        if sentences is not None:
                            hyp["evidence_sentences"] = [sentences[i] for i in both[:2]]
                    inferred.append(hyp)
            rank = {"co-mentioned": 0, "mentioned": 1, "unattested": 2}
            inferred.sort(key=lambda h: (rank.get(h.get("evidence", ""), 0), -h["score"], h["candidate"]))
        return {"anchor": anchor, "direct_causes": direct, "inferred_causes": inferred}

    # ------------------------------------------------------------ export
    def to_json(self) -> str:
        return json.dumps(
            {
                "name": self.name,
                "stats": self.stats(),
                "nodes": [{"label": n, "types": sorted(t)} for n, t in sorted(self.node_types.items())],
                "causal_edges": [
                    {"cause": c, "effect": e, "weight": w, "doc_support": len(self.edge_docs.get((c, e), ())),
                     "evidence": self.evidence.get((c, e), [])}
                    for (c, e), w in sorted(self.causal.items())
                ],
                "subclass_of": sorted(self.subclass_of),
                "type_of": sorted(self.type_of),
            },
            indent=2,
        )

    def to_turtle(self) -> str:
        """RDF serialisation matching Figure 1: fincakg:cause in the A-Box,
        rdfs:subClassOf / rdf:type from FIBO."""

        def iri(label: str) -> str:
            return "fincakg:" + (re.sub(r"[^A-Za-z0-9]+", "_", label).strip("_") or "node")

        def lit(text: str) -> str:
            return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'

        lines = [
            "@prefix fincakg: <https://example.org/fincakg#> .",
            "@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .",
            "@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .",
            "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .",
            "",
        ]
        for node, kinds in sorted(self.node_types.items()):
            lines.append(f"{iri(node)} rdfs:label {lit(node)} .")
            for k in sorted(kinds):
                lines.append(f"{iri(node)} fincakg:nodeKind fincakg:{k} .")
        lines.append("")
        for c, p in sorted(self.subclass_of):
            lines.append(f"{iri(c)} rdfs:subClassOf {iri(p)} .")
        for i, c in sorted(self.type_of):
            lines.append(f"{iri(i)} rdf:type {iri(c)} .")
        lines.append("")
        for (c, e), w in sorted(self.causal.items()):
            lines.append(f"{iri(c)} fincakg:cause {iri(e)} .")
            # frequency kept on an RDF-star style reified statement would need
            # RDF 1.2; a plain reification keeps it valid RDF 1.1 Turtle.
            lines.append(
                f"[] a rdf:Statement ; rdf:subject {iri(c)} ; rdf:predicate fincakg:cause ; "
                f'rdf:object {iri(e)} ; fincakg:frequency "{w}"^^xsd:integer .'
            )
        return "\n".join(lines) + "\n"
