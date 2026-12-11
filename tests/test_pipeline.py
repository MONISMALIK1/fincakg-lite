import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from fincakg.evaluate import evaluate, load_gold, spans_from_bio  # noqa: E402
from fincakg.graph import CausalKG  # noqa: E402
from fincakg.pipeline import Pipeline, Resources, read_documents  # noqa: E402
from fincakg.resources import Ontology  # noqa: E402
from fincakg.steps import (  # noqa: E402
    ConnectiveSpanIdentifier,
    LexiconSentenceClassifier,
    Mention,
    bond,
)
from fincakg.text import normalize, split_sentences  # noqa: E402

DATA = ROOT / "data"
PAPER_SENTENCE = (
    "The increase in provision for bad debts during fiscal 2019 primarily related to $2.7 million of "
    "client OTC derivative account deficits in the Commercial segment, and $1.4 million in the "
    "Institutional segment, partially offset by client recoveries in the Commercial segment."
)


class TextTests(unittest.TestCase):
    def test_short_sentences_dropped(self):
        text = "Too short. " + PAPER_SENTENCE
        self.assertEqual(split_sentences(text), [PAPER_SENTENCE])

    def test_normalize_plural(self):
        self.assertEqual(normalize("Bad debts"), normalize("bad debt"))
        self.assertEqual(normalize("currency swaps"), "currency swap")


class StepTests(unittest.TestCase):
    def setUp(self):
        self.res = Resources.from_dir(DATA)
        self.pipe = Pipeline(self.res)

    def test_paper_example_end_to_end(self):
        """Table 1 of the paper, step by step."""
        self.assertTrue(LexiconSentenceClassifier().is_causal(PAPER_SENTENCE))  # Step 1
        spans = ConnectiveSpanIdentifier().identify(PAPER_SENTENCE)  # Step 2
        self.assertEqual(spans.effect, "The increase in provision for bad debts during fiscal 2019")
        self.assertTrue(spans.cause.startswith("$2.7 million of client OTC derivative"))
        self.assertEqual(spans.tags.count("B-C"), 1)
        self.assertEqual(spans.tags.count("B-E"), 1)
        effect_kw = {m.entity for m in self.pipe.keyword_predictor.predict(spans.effect)}  # Step 3
        self.assertIn("Bad debt", effect_kw)
        cause_links = {m.entity for m in self.pipe.entity_linker.link(spans.cause)}  # Step 3*
        self.assertIn("Derivative (finance)", cause_links)
        cause_kw = self.pipe.keyword_predictor.predict(spans.cause)
        pairs_plain = bond(cause_kw, self.pipe.keyword_predictor.predict(spans.effect))
        self.assertNotIn(("Derivative (finance)", "Bad debt"), pairs_plain)
        pairs_onto = bond(
            cause_kw + self.pipe.entity_linker.link(spans.cause),
            self.pipe.keyword_predictor.predict(spans.effect),
        )
        self.assertIn(("Derivative (finance)", "Bad debt"), pairs_onto)  # Step 4

    def test_direction_cause_first(self):
        s = ConnectiveSpanIdentifier().identify(
            "Losses on fuel hedging contracts resulted in a decrease in operating margin during the second half."
        )
        self.assertEqual(s.cause, "Losses on fuel hedging contracts")
        self.assertTrue(s.effect.startswith("a decrease in operating margin"))

    def test_sentence_initial_due_to(self):
        s = ConnectiveSpanIdentifier().identify(
            "Due to weaker demand on transatlantic routes, revenue from premium cabins declined by 6%."
        )
        self.assertEqual(s.cause, "weaker demand on transatlantic routes")
        self.assertTrue(s.effect.startswith("revenue from premium cabins"))

    def test_bond_cartesian_no_self_loops(self):
        c = [Mention("a", "A", "Investo_concept", "3"), Mention("b", "B", "Investo_concept", "3")]
        e = [Mention("b", "B", "Investo_concept", "3"), Mention("c", "C", "Investo_concept", "3")]
        self.assertEqual(sorted(bond(c, e)), [("A", "B"), ("A", "C"), ("B", "C")])

    def test_alias_and_instance_linking(self):
        links = {m.entity: m.kind for m in self.pipe.entity_linker.link("strength of the U.S. dollar and SOFR")}
        self.assertEqual(links.get("United States dollar"), "FIBO_instance")
        self.assertEqual(links.get("Secured Overnight Financing Rate"), "FIBO_instance")


class GraphTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.res = Resources.from_dir(DATA)
        cls.plain, cls.onto, cls.log = Pipeline(cls.res).run(read_documents(DATA / "sample_reports"))

    def test_onto_graph_captures_more_relations(self):
        """The paper's main statistical finding (Table 5) holds on the sample."""
        a, b = self.plain.stats(), self.onto.stats()
        self.assertGreater(b["relations"], a["relations"])
        self.assertGreater(b["nodes"], a["nodes"])
        self.assertEqual(a["taxonomic_edges"], 0)
        self.assertGreater(b["taxonomic_edges"], 0)

    def test_plain_edges_subset_of_onto(self):
        self.assertTrue(set(self.plain.causal) <= set(self.onto.causal))

    def test_inference_exploration_matches_section_6_2(self):
        result = self.onto.explore("Bad debt", self.res.ontology)
        direct = {c for c, _ in result["direct_causes"]}
        self.assertIn("Derivative (finance)", direct)
        inferred = {h["candidate"] for h in result["inferred_causes"]}
        self.assertIn("Futures contract", inferred)
        self.assertTrue(inferred.isdisjoint(direct))  # hypotheses never duplicate facts

    def test_plain_graph_has_no_ontology_inference(self):
        self.assertEqual(self.plain.explore("Bad debt")["inferred_causes"], [])

    def test_stats_definitions(self):
        kg = CausalKG("t")
        for c, e in [("A", "B"), ("A", "B"), ("B", "C")]:
            kg.add_causal(c, e, "s")
        st = kg.stats()
        self.assertEqual((st["nodes"], st["relations"], st["unique_edges"]), (3, 3, 2))
        self.assertAlmostEqual(st["density"], 2 / 6)
        self.assertAlmostEqual(st["avg_degree"], 4 / 3)

    def test_exports(self):
        data = json.loads(self.onto.to_json())
        self.assertEqual(data["name"], "FinCaKG-Onto")
        ttl = self.onto.to_turtle()
        self.assertIn("fincakg:cause", ttl)
        self.assertIn("rdfs:subClassOf", ttl)


class OntologyTests(unittest.TestCase):
    def test_rdfxml_loader(self):
        rdf = """<?xml version="1.0"?>
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
         xmlns:rdfs="http://www.w3.org/2000/01/rdf-schema#"
         xmlns:owl="http://www.w3.org/2002/07/owl#">
  <owl:Class rdf:about="http://ex/Derivative"><rdfs:label>derivative instrument</rdfs:label>
    <rdfs:subClassOf rdf:resource="http://ex/Instrument"/></owl:Class>
  <owl:Class rdf:about="http://ex/Instrument"><rdfs:label>financial instrument</rdfs:label></owl:Class>
  <owl:NamedIndividual rdf:about="http://ex/USD"><rdfs:label>US Dollar</rdfs:label>
    <rdf:type rdf:resource="http://ex/Currency"/></owl:NamedIndividual>
  <owl:Class rdf:about="http://ex/Currency"><rdfs:label>currency</rdfs:label></owl:Class>
</rdf:RDF>"""
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "mini.rdf"
            p.write_text(rdf, encoding="utf-8")
            onto = Ontology.load(p)
        self.assertEqual(onto.parents["derivative instrument"], {"financial instrument"})
        self.assertEqual(onto.kind("US Dollar"), "FIBO_instance")

    def test_subclasses_depth(self):
        onto = Ontology.load(DATA / "fibo_subset.tsv")
        one = {s for s, _ in onto.subclasses("Derivative (finance)", 1)}
        two = {s for s, _ in onto.subclasses("Derivative (finance)", 2)}
        self.assertIn("Swap (finance)", one)
        self.assertNotIn("Currency swap", one)
        self.assertIn("Currency swap", two)


class EvalTests(unittest.TestCase):
    def test_bio_decoding_strict(self):
        tags = ["B-C", "I-C", "O", "I-E", "B-E", "I-E"]
        self.assertEqual(spans_from_bio(tags), {("C", 0, 2), ("E", 4, 6)})

    def test_eval_runs_and_reports_errors(self):
        scores = evaluate(load_gold(DATA / "gold_spans.jsonl"), LexiconSentenceClassifier(), ConnectiveSpanIdentifier())
        self.assertGreater(scores["step1"].f1, 0.5)
        # implicit causality is a known miss of the lexicon baseline
        self.assertGreater(scores["step1"].fn, 0)


if __name__ == "__main__":
    unittest.main()
