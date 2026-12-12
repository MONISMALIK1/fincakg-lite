"""Command line: build, compare, explore and evaluate."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .checker import evaluate_checker
from .evaluate import compare_bonding, evaluate, load_gold, paired_bootstrap
from .graph import CausalKG
from .pipeline import Pipeline, Resources, read_documents
from .resources import Ontology
from .steps import BONDERS

DEFAULT_DATA = Path(__file__).resolve().parents[2] / "data"


def _resources(args) -> Resources:
    onto = Path(args.ontology) if args.ontology else None
    return Resources.from_dir(Path(args.data), onto)


def _build(args):
    res = _resources(args)
    docs = read_documents(Path(args.reports))
    if not docs:
        sys.exit(f"no .txt/.md reports found under {args.reports}")
    plain, onto, log = Pipeline(res, bonder=BONDERS[args.bonding]()).run(docs)
    return res, plain, onto, log


def comparison_table(plain: CausalKG, onto: CausalKG) -> str:
    a, b = plain.stats(), onto.stats()
    rows = [
        ("#Docs", "docs", "{:d}"),
        ("#Nodes", "nodes", "{:d}"),
        ("#Relations", "relations", "{:d}"),
        ("#Unique edges", "unique_edges", "{:d}"),
        ("Density", "density", "{:.2%}"),
        ("Avg degree", "avg_degree", "{:.2f}"),
        ("#Taxonomic edges", "taxonomic_edges", "{:d}"),
    ]
    out = [f"{'':<18}{'FinCaKG':>12}{'FinCaKG-Onto':>14}"]
    for name, key, fmt in rows:
        out.append(f"{name:<18}{fmt.format(a[key]):>12}{fmt.format(b[key]):>14}")
    return "\n".join(out)


def cmd_build(args) -> None:
    _, plain, onto, log = _build(args)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for kg in (plain, onto):
        stem = kg.name.lower()
        (out / f"{stem}.json").write_text(kg.to_json(), encoding="utf-8")
        (out / f"{stem}.ttl").write_text(kg.to_turtle(), encoding="utf-8")
    print(
        f"Step 1  sentences kept (>=70 chars): {log.sentences}, causal: {log.causal_sentences}\n"
        f"Step 2  cause/effect span pairs: {log.span_pairs}\n"
        f"Step 3  keyword mentions: {log.keyword_mentions}   Step 3*  linked FIBO mentions: {log.linked_mentions}\n"
        f"Step 4  causal pairs  FinCaKG: {log.pairs_plain}   FinCaKG-Onto: {log.pairs_onto}\n"
    )
    print(comparison_table(plain, onto))
    print(f"\nwrote {out}/fincakg.(json|ttl) and {out}/fincakg-onto.(json|ttl)")


def cmd_explore(args) -> None:
    res, plain, onto, log = _build(args)
    kg = onto if args.graph == "onto" else plain
    result = kg.explore(args.anchor, res.ontology if args.graph == "onto" else None, depth=args.depth,
                        mentions=log.mentions, sentences=log.sentence_texts())
    if args.json:
        print(json.dumps(result, indent=2))
        return
    print(f"[{kg.name}] causes of '{args.anchor}':")
    if not result["direct_causes"]:
        print("  (none; the anchor is matched exactly, check spelling/case)")
    for cause, w in result["direct_causes"]:
        kinds = ",".join(sorted(kg.node_types.get(cause, ())))
        print(f"  {cause:<32} freq={w:<3} [{kinds}]")
        if args.evidence:
            for ev in kg.evidence.get((cause, args.anchor), []):
                print(f"      \"{ev}\"")
    if result["inferred_causes"]:
        print("\nHypotheses from the FIBO taxonomy (might also cause; not stated in any text),")
        print("ranked by textual evidence, then score:")
        for h in result["inferred_causes"]:
            print(f"  [{h['evidence']:<12} {h['score']:.2f}] {h['path']}")


def cmd_eval(args) -> None:
    from .steps import ConnectiveSpanIdentifier, LexiconSentenceClassifier

    scores = evaluate(load_gold(Path(args.gold)), LexiconSentenceClassifier(), ConnectiveSpanIdentifier())
    print("Step 1, causal sentence extraction (binary):")
    print("  " + scores["step1"].row("causal"))
    print("Step 2, cause/effect spans (strict, seqeval-style):")
    for k in ("CAUSE", "EFFECT", "span_micro"):
        print("  " + scores[k].row(k))

    edges = load_gold(Path(args.edges))
    res = Resources.from_dir(Path(args.data))
    print("\nSteps 1-4, causal edges (micro over sentence-level (cause, effect) pairs):")
    print(f"  {'bonding':<10}{'split':<6}{'graph':<14}{'P':>8}{'R':>8}{'F1':>8}   tp  fp  fn  rev")
    for bonding, splits in compare_bonding(edges, res).items():
        for split, graphs in splits.items():
            for graph, s in graphs.items():
                name = "FinCaKG-Onto" if graph == "onto" else "FinCaKG"
                print(f"  {bonding:<10}{split:<6}{name:<14}{s['precision']:>8.2%}{s['recall']:>8.2%}{s['f1']:>8.2%}"
                      f"  {s['tp']:>3} {s['fp']:>3} {s['fn']:>3} {s['reversed']:>4}")
    a, b = Pipeline(res, bonder=BONDERS["cartesian"]()), Pipeline(res, bonder=BONDERS["clause"]())
    print("\nPaired bootstrap, 2000 resamples of sentences (F1 difference, 95% interval, one-sided p):")
    tests = [
        ("clause vs cartesian, FinCaKG-Onto, test", [e for e in edges if e.get("split") == "test"], a, b, "onto", None),
        ("clause vs cartesian, FinCaKG-Onto, all ", edges, a, b, "onto", None),
        ("Onto vs plain, cartesian (paper), all ", edges, a, a, "onto", "plain"),
    ]
    for label, gold, pa, pb, graph, graph_a in tests:
        r = paired_bootstrap(gold, pa, pb, graph, graph_a=graph_a)
        print(f"  {label}  dF1={r['delta_f1']:+.3f}  CI95=[{r['ci95'][0]:+.3f}, {r['ci95'][1]:+.3f}]"
              f"  p={r['p_value']:.4f}  (n={r['sentences']})")

    c = evaluate_checker(edges, res)
    print(f"\nLink checker (logistic regression, leave-one-sentence-out, FinCaKG-Onto, {c['candidates']} candidate links):")
    print(f"  {'bonding':<10}{'checker':<16}{'P':>8}{'R':>8}{'F1':>8}   tp  fp  fn")
    names = {"none": "none", "text": "text only", "full": "text + ontology"}
    for r in c["rows"]:
        print(f"  {r['bonding']:<10}{names[r['checker']]:<16}{r['precision']:>8.2%}{r['recall']:>8.2%}{r['f1']:>8.2%}"
              f"  {r['tp']:>3} {r['fp']:>3} {r['fn']:>3}")
    print(f"  AUC  text only {c['auc']['text']:.3f}   text + ontology {c['auc']['full']:.3f}")
    for r in c["bootstrap"]:
        print(f"  {r['label']:<50} dF1={r['delta_f1']:+.3f}  CI95=[{r['ci95'][0]:+.3f}, {r['ci95'][1]:+.3f}]  p={r['p_value']:.4f}")


def cmd_ui(args) -> None:
    from .server import serve

    serve(Path(args.data), Path(args.ontology) if args.ontology else None, args.host, args.port, not args.no_browser)


def cmd_ontology(args) -> None:
    onto = Ontology.load(Path(args.path))
    print(f"concepts={len(onto.concepts)} instances={len(onto.instances)} "
          f"subClassOf={sum(len(v) for v in onto.parents.values())} type={sum(len(v) for v in onto.types.values())}")


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="fincakg", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp):
        sp.add_argument("--reports", default=str(DEFAULT_DATA / "sample_reports"))
        sp.add_argument("--data", default=str(DEFAULT_DATA), help="folder with vocabulary.txt, aliases.tsv, fibo_subset.tsv")
        sp.add_argument("--ontology", help="alternative ontology: .tsv, or FIBO .rdf/.owl (RDF/XML)")
        sp.add_argument("--bonding", choices=sorted(BONDERS), default="cartesian",
                        help="Step 4 strategy: the paper's Cartesian product (default) or clause-aware")

    b = sub.add_parser("build", help="build FinCaKG and FinCaKG-Onto and print the comparison table")
    common(b)
    b.add_argument("--out", default="out")
    b.set_defaults(func=cmd_build)

    e = sub.add_parser("explore", help="causes of an anchor term plus ontology-inferred hypotheses")
    common(e)
    e.add_argument("anchor")
    e.add_argument("--graph", choices=["onto", "plain"], default="onto")
    e.add_argument("--depth", type=int, default=1, help="how many subclass levels to expand")
    e.add_argument("--evidence", action="store_true", help="show source sentences")
    e.add_argument("--json", action="store_true")
    e.set_defaults(func=cmd_explore)

    v = sub.add_parser("eval", help="score Steps 1-2 (spans) and Steps 1-4 (edges) against gold JSONL")
    v.add_argument("--gold", default=str(DEFAULT_DATA / "gold_spans.jsonl"))
    v.add_argument("--edges", default=str(DEFAULT_DATA / "gold_edges.jsonl"))
    v.add_argument("--data", default=str(DEFAULT_DATA))
    v.set_defaults(func=cmd_eval)

    u = sub.add_parser("ui", help="open the local web interface")
    u.add_argument("--data", default=str(DEFAULT_DATA))
    u.add_argument("--ontology")
    u.add_argument("--host", default="127.0.0.1")
    u.add_argument("--port", type=int, default=8077)
    u.add_argument("--no-browser", action="store_true")
    u.set_defaults(func=cmd_ui)

    o = sub.add_parser("ontology", help="load an ontology file and print its size")
    o.add_argument("path")
    o.set_defaults(func=cmd_ontology)

    args = p.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
