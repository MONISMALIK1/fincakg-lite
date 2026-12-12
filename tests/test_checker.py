import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from fincakg.checker import ALL_FEATURES, FeatureExtractor, LinkChecker, LogisticRegression  # noqa: E402
from fincakg.evaluate import load_gold  # noqa: E402
from fincakg.pipeline import Pipeline, Resources  # noqa: E402
from fincakg.server import App  # noqa: E402

DATA = ROOT / "data"
RES = Resources.from_dir(DATA)
GOLD = load_gold(DATA / "gold_edges.jsonl")


class ModelTests(unittest.TestCase):
    def test_fit_reaches_the_optimum_and_separates(self):
        rows = [{"x": float(v)} for v in (0, 1, 2, 3, 4, 5)]
        labels = [0, 0, 1, 0, 1, 1]
        m = LogisticRegression.fit(rows, labels, ["x"])
        self.assertLess(m.score({"x": 0}), 0.5)
        self.assertGreater(m.score({"x": 5}), 0.5)
        residual = [m.score(r) - y for r, y in zip(rows, labels)]
        self.assertAlmostEqual(sum(residual), 0, places=5)  # gradient of the bias
        z = [(r["x"] - m.mean[0]) / m.std[0] for r in rows]
        self.assertAlmostEqual(sum(a * b for a, b in zip(residual, z)) + m.weights[0], 0, places=5)  # + L2 term


class FeatureTests(unittest.TestCase):
    def features(self, sentence, cause, effect):
        return FeatureExtractor(Pipeline(RES)).extract(sentence, [(cause, effect)])[0]

    def test_second_causal_phrase_between_the_terms(self):
        s = "Gross margin decreased, mainly due to higher cost of goods sold driven by inflation in Asia."
        self.assertEqual(self.features(s, "Inflation", "Gross margin")["extra_connective"], 1)
        self.assertEqual(self.features(s, "Inflation", "Cost of goods sold")["extra_connective"], 0)

    def test_contrast_and_modifier(self):
        s = "Higher income tax expense resulted in a decline in earnings per share despite stable operating income."
        self.assertEqual(self.features(s, "Income tax", "Operating income")["contrast"], 1)
        self.assertEqual(self.features(s, "Income tax", "Earnings per share")["contrast"], 0)
        s = "Higher volatility resulted in increased demand for our commodity futures clearing services."
        self.assertEqual(self.features(s, "Volatility", "Futures contract")["effect_modifier"], 1)
        self.assertEqual(self.features(s, "Volatility", "Demand")["effect_modifier"], 0)

    def test_ontology_features(self):
        s = "The fall in crude oil led to weaker trading in commodity markets and in loans for the year."
        self.assertEqual(self.features(s, "Crude oil", "Commodity")["same_branch"], 1)
        self.assertEqual(self.features(s, "Crude oil", "Loan")["same_branch"], 0)


class CheckerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.checker = LinkChecker(GOLD, RES)

    def test_labelled_sentence_is_scored_without_its_own_labels(self):
        i = 0
        ex = self.checker.examples[i]
        flipped = [dict(g) for g in GOLD]
        flipped[i]["edges"] = []  # change only this sentence's labels
        other = LinkChecker(flipped, RES)
        self.assertEqual(self.checker.score(ex.sentence, ex.pairs), other.score(ex.sentence, ex.pairs))
        self.assertNotEqual(self.checker.model.weights, other.model.weights)

    def test_scores_are_probabilities_with_reasons(self):
        for ex in self.checker.examples:
            for s in self.checker.score(ex.sentence, ex.pairs):
                self.assertTrue(0 <= s["score"] <= 1)
                self.assertLessEqual(len(s["why"]), 3)
        self.assertEqual(self.checker.model.names, ALL_FEATURES)


class ServerTests(unittest.TestCase):
    def test_every_link_has_its_best_sentence_score(self):
        app = App(DATA)
        r = app.build_payload(app.sample())
        best = {}
        for link in (x for t in r["trace"] for x in t.get("links", ())):
            key = (link["cause"], link["effect"])
            best[key] = max(best.get(key, 0), link["score"])
        for graph in ("plain", "onto"):
            for e in r[graph]["edges"]:
                self.assertEqual(e["score"], best[e["source"], e["target"]])

    def test_app_works_without_labelled_edges(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp) / "data"
            shutil.copytree(DATA, data)
            (data / "gold_edges.jsonl").unlink()
            app = App(data)
            r = app.build_payload(app.sample())
            self.assertTrue(r["onto"]["edges"])
            self.assertNotIn("score", r["onto"]["edges"][0])


if __name__ == "__main__":
    unittest.main()
