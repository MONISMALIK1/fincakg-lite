"""The five pipeline steps of FinCaKG (paper, Section 3 and Figure 1).

Each step is a small class behind a Protocol, so the lightweight default can
be swapped for the model the paper uses:

    Step  Paper's model                               Default here
    1     BERT sentence classifier (labels 0/1)       causal-connective lexicon
    2     ilab-FinCau: BERT + CEG graph + GNN/BiLSTM  connective-anchored span
          + Viterbi, tags B-C I-C B-E I-E O            splitter, same tag set
    3     XLM-RoBERTa token classifier, B-F I-F O     longest-match vocabulary
    3*    GENRE / mGENRE entity linking via Wikidata  alias table + FIBO labels
    4     keyword causality bonding                   same as paper
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Protocol

from .resources import AliasTable, Ontology, Vocabulary
from .text import normalize, tokenize

# ---------------------------------------------------------------- data types


@dataclass
class CausalSpans:
    sentence: str
    cause: str
    effect: str
    tokens: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)  # B-C I-C B-E I-E O


@dataclass
class Mention:
    surface: str
    entity: str  # canonical label
    kind: str  # Investo_concept | FIBO_concept | FIBO_instance
    step: str  # "3" (keyword prediction) or "3*" (entity linking)


# ---------------------------------------------------------------- Step 1

# (pattern, direction). "effect_first": EFFECT <conn> CAUSE.
# "cause_first": CAUSE <conn> EFFECT. Sentence-initial forms are handled in Step 2.
CONNECTIVES: list[tuple[str, str]] = [
    (r"primarily (?:due|related|attributable) to", "effect_first"),
    (r"(?:mainly|largely|partly|partially) (?:due|attributable) to", "effect_first"),
    (r"due to", "effect_first"),
    (r"attributable to", "effect_first"),
    (r"because of", "effect_first"),
    (r"as a result of", "effect_first"),
    (r"driven (?:primarily |mainly |largely )?by", "effect_first"),
    (r"caused by", "effect_first"),
    (r"resulting from", "effect_first"),
    (r"(?:was|were) (?:negatively |adversely |positively )?(?:impacted|affected) by", "effect_first"),
    (r"because", "effect_first"),
    (r"resulted in", "cause_first"),
    (r"led to", "cause_first"),
    (r"contributed to", "cause_first"),
    (r"caused", "cause_first"),
]
_CONN_RE = [(re.compile(rf"\b{p}\b", re.I), d) for p, d in CONNECTIVES]
_INITIAL_RE = re.compile(r"^(due to|because of|as a result of|because)\b", re.I)


class SentenceClassifier(Protocol):
    def is_causal(self, sentence: str) -> bool: ...


class LexiconSentenceClassifier:
    """Step 1 default: a sentence is causal if it contains a causal connective."""

    def is_causal(self, sentence: str) -> bool:
        return any(rx.search(sentence) for rx, _ in _CONN_RE)


# ---------------------------------------------------------------- Step 2


class SpanIdentifier(Protocol):
    def identify(self, sentence: str) -> CausalSpans | None: ...


def _clean(span: str) -> str:
    return span.strip(" ,;:.").strip()


def bio_tags(tokens: list[str], cause: str, effect: str) -> list[str]:
    """Tag tokens with the paper's Step 2 label set (B-C, I-C, B-E, I-E, O)."""
    tags = ["O"] * len(tokens)
    for span, label in ((cause, "C"), (effect, "E")):
        start, end = find_token_span(tokens, tokenize(span))
        if start is not None:
            tags[start] = f"B-{label}"
            for i in range(start + 1, end):
                tags[i] = f"I-{label}"
    return tags


def find_token_span(tokens: list[str], sub: list[str]) -> tuple[int | None, int]:
    n = len(sub)
    for i in range(len(tokens) - n + 1):
        if n and tokens[i : i + n] == sub:
            return i, i + n
    return None, 0


class ConnectiveSpanIdentifier:
    """Step 2 default: split a causal sentence around its first connective."""

    def identify(self, sentence: str) -> CausalSpans | None:
        body = sentence.strip().rstrip(".")
        m = _INITIAL_RE.match(body)
        if m and "," in body:  # "Due to X, Y."  -> cause X, effect Y
            head, _, tail = body[m.end() :].partition(",")
            cause, effect = _clean(head), _clean(tail)
        else:
            hits = [(rx.search(body), d) for rx, d in _CONN_RE]
            hits = [(h, d) for h, d in hits if h]
            if not hits:
                return None
            # earliest match wins; on ties the longer (more specific) pattern
            hit, direction = min(hits, key=lambda x: (x[0].start(), -len(x[0].group())))
            left, right = _clean(body[: hit.start()]), _clean(body[hit.end() :])
            cause, effect = (right, left) if direction == "effect_first" else (left, right)
        if not cause or not effect:
            return None
        tokens = tokenize(sentence)
        return CausalSpans(sentence, cause, effect, tokens, bio_tags(tokens, cause, effect))


# ---------------------------------------------------------------- Steps 3, 3*


def _ngrams(tokens: list[str], max_n: int):
    """All n-grams, longest first at each position, as (start, end, text)."""
    for i in range(len(tokens)):
        for n in range(min(max_n, len(tokens) - i), 0, -1):
            yield i, i + n, " ".join(tokens[i : i + n])


def _longest_match(span: str, lookup, max_n: int = 6) -> list[tuple[str, str]]:
    """Greedy left-to-right longest match. lookup(norm) -> label | None."""
    tokens = tokenize(span)
    found, covered = [], set()
    for start, end, text in _ngrams(tokens, max_n):
        if any(i in covered for i in range(start, end)):
            continue
        label = lookup(normalize(text))
        if label:
            found.append((text, label))
            covered.update(range(start, end))
    return found


class KeywordPredictor(Protocol):
    def predict(self, span: str) -> list[Mention]: ...


class VocabularyKeywordPredictor:
    """Step 3 default: financial keywords = vocabulary terms present in the span.

    The paper trains XLM-R to tag Investopedia NPs (B-F/I-F/O); its training
    labels are exactly the vocabulary terms found in the corpus, which is what
    this matcher returns directly.
    """

    def __init__(self, vocab: Vocabulary, aliases: AliasTable | None = None):
        self.vocab, self.aliases = vocab, aliases

    def _lookup(self, norm: str) -> str | None:
        hit = self.vocab.get(norm)
        if hit is None and self.aliases is not None:
            target = self.aliases.get(norm)
            if target is not None:
                hit = self.vocab.get(normalize(target))
        return hit

    def predict(self, span: str) -> list[Mention]:
        return [Mention(s, e, "Investo_concept", "3") for s, e in _longest_match(span, self._lookup)]


class EntityLinker(Protocol):
    def link(self, span: str) -> list[Mention]: ...


class OntologyEntityLinker:
    """Step 3* default: link mentions to FIBO concepts or instances.

    The paper routes mentions through Wikidata (GENRE / mGENRE) so that
    inflections and synonyms reach the same entity, then keeps only entities
    in the predefined vocabulary. Here the alias table plays Wikidata's role
    and the FIBO labels are the predefined set.
    """

    def __init__(self, ontology: Ontology, aliases: AliasTable | None = None):
        self.ontology, self.aliases = ontology, aliases
        self.index = {normalize(lbl): lbl for lbl in ontology.labels()}

    def _lookup(self, norm: str) -> str | None:
        if norm in self.index:
            return self.index[norm]
        if self.aliases is not None:
            target = self.aliases.get(norm)
            if target is not None:
                return self.index.get(normalize(target))
        return None

    def link(self, span: str) -> list[Mention]:
        return [
            Mention(s, e, self.ontology.kind(e) or "FIBO_concept", "3*")
            for s, e in _longest_match(span, self._lookup)
        ]


# ---------------------------------------------------------------- Step 4


def bond(cause_mentions: list[Mention], effect_mentions: list[Mention]) -> list[tuple[str, str]]:
    """Step 4, causality bonding: every keyword of the cause span is linked to
    every keyword of the effect span. Self-loops are dropped."""
    causes = list(dict.fromkeys(m.entity for m in cause_mentions))
    effects = list(dict.fromkeys(m.entity for m in effect_mentions))
    return [(c, e) for c in causes for e in effects if c != e]
