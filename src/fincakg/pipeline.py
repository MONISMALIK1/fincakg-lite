"""Runs Steps 1-5 over a folder of reports and yields FinCaKG and FinCaKG-Onto
from the *same* input text, as the paper does for its comparison."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .graph import CausalKG
from .resources import AliasTable, Ontology, Vocabulary
from .steps import (
    CausalSpans,
    ConnectiveSpanIdentifier,
    EntityLinker,
    KeywordPredictor,
    LexiconSentenceClassifier,
    Mention,
    OntologyEntityLinker,
    SentenceClassifier,
    SpanIdentifier,
    VocabularyKeywordPredictor,
    Bonder,
    CartesianBonder,
)
from .text import split_sentences

TEXT_SUFFIXES = {".txt", ".md"}


@dataclass
class Resources:
    vocab: Vocabulary
    ontology: Ontology
    aliases: AliasTable

    @classmethod
    def from_dir(cls, data_dir: Path, ontology_path: Path | None = None) -> "Resources":
        return cls(
            vocab=Vocabulary.load(data_dir / "vocabulary.txt"),
            ontology=Ontology.load(ontology_path or data_dir / "fibo_subset.tsv"),
            aliases=AliasTable.load(data_dir / "aliases.tsv"),
        )


@dataclass
class RunLog:
    """Per-step counts, so each step is 'quantifiable and traceable' (Section 3)."""

    sentences: int = 0
    causal_sentences: int = 0
    span_pairs: int = 0
    keyword_mentions: int = 0
    linked_mentions: int = 0
    pairs_plain: int = 0
    pairs_onto: int = 0
    spans: list[CausalSpans] = field(default_factory=list)
    trace: list[dict] = field(default_factory=list)  # one entry per kept sentence
    # entity -> indices into trace of every kept sentence that mentions it
    # (Steps 3 + 3* over whole sentences); used to rank taxonomy hypotheses
    mentions: dict[str, set[int]] = field(default_factory=dict)

    def sentence_texts(self) -> list[str]:
        return [t["sentence"] for t in self.trace]


@dataclass
class Pipeline:
    resources: Resources
    classifier: SentenceClassifier = field(default_factory=LexiconSentenceClassifier)
    span_identifier: SpanIdentifier = field(default_factory=ConnectiveSpanIdentifier)
    keyword_predictor: KeywordPredictor | None = None
    entity_linker: EntityLinker | None = None
    bonder: Bonder = field(default_factory=CartesianBonder)

    def __post_init__(self) -> None:
        r = self.resources
        self._predictor: KeywordPredictor = self.keyword_predictor or VocabularyKeywordPredictor(r.vocab, r.aliases)
        self._linker: EntityLinker = self.entity_linker or OntologyEntityLinker(r.ontology, r.aliases)

    def run(self, documents: dict[str, str]) -> tuple[CausalKG, CausalKG, RunLog]:
        plain, onto = CausalKG("FinCaKG"), CausalKG("FinCaKG-Onto")
        log = RunLog()
        for doc_id, text in documents.items():
            plain.docs.add(doc_id)
            onto.docs.add(doc_id)
            for sent in split_sentences(text):
                log.sentences += 1
                entry = {"doc": doc_id, "sentence": sent, "causal": False}
                for m in self.detect_onto(sent):
                    log.mentions.setdefault(m.entity, set()).add(len(log.trace))
                log.trace.append(entry)
                if not self.classifier.is_causal(sent):  # Step 1
                    continue
                log.causal_sentences += 1
                entry["causal"] = True
                spans = self.span_identifier.identify(sent)  # Step 2
                if spans is None:
                    continue
                log.span_pairs += 1
                log.spans.append(spans)
                kw_c = self._predictor.predict(spans.cause)  # Step 3
                kw_e = self._predictor.predict(spans.effect)
                ln_c = self._linker.link(spans.cause)  # Step 3*
                ln_e = self._linker.link(spans.effect)
                log.keyword_mentions += len(kw_c) + len(kw_e)
                log.linked_mentions += len(ln_c) + len(ln_e)

                for m in kw_c + kw_e:
                    plain.add_node(m.entity, m.kind)
                    onto.add_node(m.entity, m.kind)
                for m in ln_c + ln_e:
                    onto.add_node(m.entity, m.kind)

                pairs_plain, pairs_onto = self.bond_pair(spans.cause, spans.effect)  # Step 4
                for c, e in pairs_plain:
                    plain.add_causal(c, e, sent, doc_id)
                for c, e in pairs_onto:
                    onto.add_causal(c, e, sent, doc_id)
                log.pairs_plain += len(pairs_plain)
                log.pairs_onto += len(pairs_onto)
                entry.update(
                    cause=spans.cause,
                    effect=spans.effect,
                    tokens=spans.tokens,
                    tags=spans.tags,
                    keywords={"cause": [vars(m) for m in kw_c], "effect": [vars(m) for m in kw_e]},
                    linked={"cause": [vars(m) for m in ln_c], "effect": [vars(m) for m in ln_e]},
                    pairs_plain=pairs_plain,
                    pairs_onto=pairs_onto,
                )
        onto.attach_taxonomy(self.resources.ontology)  # Step 5 (T-Box / A-Box)
        return plain, onto, log

    @property
    def predictor(self) -> KeywordPredictor:
        """The Step 3 model in use (the default unless one was passed in)."""
        return self._predictor

    @property
    def linker(self) -> EntityLinker:
        """The Step 3* model in use (the default unless one was passed in)."""
        return self._linker

    # Step 3 alone (FinCaKG) and Steps 3 + 3* together (FinCaKG-Onto)
    def detect_plain(self, span: str) -> list[Mention]:
        return self._predictor.predict(span)

    def detect_onto(self, span: str) -> list[Mention]:
        return self._predictor.predict(span) + self._linker.link(span)

    def bond_pair(self, cause: str, effect: str) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
        """Step 4 for both graphs from the same cause/effect spans."""
        return (
            self.bonder.bond(cause, effect, self.detect_plain),
            self.bonder.bond(cause, effect, self.detect_onto),
        )


def read_documents(path: Path) -> dict[str, str]:
    files = [path] if path.is_file() else sorted(p for p in path.rglob("*") if p.suffix in TEXT_SUFFIXES)
    return {str(p.relative_to(path) if path.is_dir() else p.name): p.read_text(encoding="utf-8") for p in files}
