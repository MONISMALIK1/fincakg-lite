"""Tests for the extensions beyond the paper: clause-aware bonding, edge-level
evaluation with a paired bootstrap, and ranked taxonomy hypotheses."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from fincakg.evaluate import compare_bonding, evaluate_edges, load_gold, paired_bootstrap  # noqa: E402
from fincakg.pipeline import Pipeline, Resources, read_documents  # noqa: E402
from fincakg.steps import (  # noqa: E402
    CartesianBonder,
    ClauseAwareBonder,
    ConnectiveSpanIdentifier,
    decompose,
    prune_contrast,
)
from fincakg.text import normalize  # noqa: E402

DATA = ROOT / "data"
RES = Resources.from_dir(DATA)
GOLD = load_gold(DATA / "gold_edges.jsonl")


class FixTests(unittest.TestCase):
    def test_es_plurals(self):
        self.assertEqual(normalize("credit losses"), "credit loss")
        self.assertEqual(normalize("income taxes"), "income tax")
        self.assertEqual(normalize("expenses"), "expense")

    def test_passive_auxiliary_not_in_effect(self):
        s = ConnectiveSpanIdentifier().identify(
            "Unrealized losses on our foreign currency forwards were caused by the strengthening of the U.S. dollar."
        )
        self.assertEqual(s.effect, "Unrealized losses on our foreign currency forwards")


class BondingTests(unittest.TestCase):
    def setUp(self):
        self.pipe = Pipeline(RES)

    def test_decompose_chain_in_cause(self):
        head, links = decompose("higher cost of goods sold driven by inflation", "cause")
        self.assertEqual(head, "higher cost of goods sold")
        self.assertEqual(links, [("inflation", "higher cost of goods sold")])

    def test_decompose_chain_in_effect(self):
        head, links = decompose("lower margin, which led to a reduction in our dividend", "effect")
        self.assertTrue(head.startswith("lower margin"))
        self.assertEqual(links[0][1], "a reduction in our dividend")

    def test_prune_depends_on_role(self):
        span = "lower demand, partially offset by favorable exchange rates"
        self.assertEqual(prune_contrast(span, "cause"), span)  # counter-cause is still causal
        self.assertEqual(prune_contrast(span, "effect"), "lower demand")
        self.assertEqual(prune_contrast("a decline in EPS despite stable income", "cause"), "a decline in EPS")

    def test_clause_keeps_chain_cartesian_flattens(self):
        cause = "higher cost of goods sold driven by inflation and supply chain disruption"
        effect = "Gross margin decreased"
        cart = set(CartesianBonder().bond(cause, effect, self.pipe.detect_plain))
        clause = set(ClauseAwareBonder().bond(cause, effect, self.pipe.detect_plain))
        self.assertIn(("Inflation", "Gross margin"), cart)
        self.assertNotIn(("Inflation", "Cost of goods sold"), cart)
        self.assertEqual(clause, {("Inflation", "Cost of goods sold"), ("Supply chain", "Cost of goods sold"),
                                  ("Cost of goods sold", "Gross margin")})

    def test_default_pipeline_is_paper_faithful(self):
        self.assertIsInstance(self.pipe.bonder, CartesianBonder)


class EdgeEvalTests(unittest.TestCase):
    def test_gold_labels_use_known_entities(self):
        onto, pipe = set(RES.ontology.labels()), Pipeline(RES)
        for ex in GOLD:
            for x in (n for edge in ex["edges"] for n in edge):
                self.assertTrue(x in onto or pipe.detect_plain(x), f"unknown gold entity {x!r}")

    def test_both_splits_present(self):
        self.assertEqual({ex["split"] for ex in GOLD}, {"dev", "test"})

    def test_ontology_raises_edge_recall(self):
        s = evaluate_edges(GOLD, Pipeline(RES))["scores"]
        self.assertGreater(s["onto"]["recall"], s["plain"]["recall"])

    def test_clause_beats_cartesian_on_test(self):
        t = compare_bonding(GOLD, RES)
        self.assertGreater(t["clause"]["test"]["onto"]["f1"], t["cartesian"]["test"]["onto"]["f1"])

    def test_bootstrap_deterministic_and_zero_for_identical_systems(self):
        a = Pipeline(RES)
        r = paired_bootstrap(GOLD, a, a, "onto", n=200)
        self.assertEqual((r["delta_f1"], r["ci95"], r["p_value"]), (0.0, (0.0, 0.0), 1.0))
        b = Pipeline(RES, bonder=ClauseAwareBonder())
        self.assertEqual(paired_bootstrap(GOLD, a, b, n=200, seed=1), paired_bootstrap(GOLD, a, b, n=200, seed=1))


class RankedInferenceTests(unittest.TestCase):
    def test_hypotheses_ranked_by_evidence_then_score(self):
        _, onto, log = Pipeline(RES).run(read_documents(DATA / "sample_reports"))
        res = onto.explore("Bad debt", RES.ontology, depth=2, mentions=log.mentions, sentences=log.sentence_texts())
        hyps = res["inferred_causes"]
        self.assertTrue(hyps)
        rank = {"co-mentioned": 0, "mentioned": 1, "unattested": 2}
        keys = [(rank[h["evidence"]], -h["score"]) for h in hyps]
        self.assertEqual(keys, sorted(keys))
        by = {h["candidate"]: h for h in hyps}
        self.assertEqual(by["Futures contract"]["evidence"], "mentioned")  # named elsewhere in the corpus
        self.assertEqual(by["Credit default swap"]["score"], 0.5)  # two taxonomy hops
        self.assertNotIn("Forward contract", by)  # already a stated cause


if __name__ == "__main__":
    unittest.main()
