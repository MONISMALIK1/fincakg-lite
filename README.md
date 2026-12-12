# fincakg-lite

A small, readable re-implementation of the **FinCaKG / FinCaKG-Onto** framework:

> Ziwei Xu, Ryutaro Ichise. *Comparing Foundations: Insights into the Construction
> of Financial Causal Knowledge Graphs with and without Ontology.* JSAI 2024.
> [doi:10.11517/pjsai.JSAI2024.0_2Q5IS102](https://doi.org/10.11517/pjsai.JSAI2024.0_2Q5IS102)

It builds two causality knowledge graphs from the **same** financial text:

- **FinCaKG**: a mono-relation graph whose only edge type is `cause`, with nodes
  taken from a financial keyword vocabulary.
- **FinCaKG-Onto**: the same pipeline plus entity linking to a FIBO-style
  ontology, with `rdfs:subClassOf` / `rdf:type` edges.

It then reproduces the paper's comparison (Table 5) and its ontology-based
inference exploration (Section 6.2).

Beyond reproduction, it addresses four gaps in the paper (see
[Beyond the paper](#beyond-the-paper)):

1. **Edge-level evaluation.** The paper compares the graphs by size only. This
   repo scores the edges against a hand-labelled gold set, with a paired
   bootstrap significance test.
2. **Clause-aware bonding.** The paper's Step 4 is a Cartesian product, which
   flattens causal chains. An alternative bonder keeps them.
3. **Ranked inference.** Taxonomy hypotheses are scored and checked against the
   corpus instead of listed unranked.

4. **Link checker.** A small logistic regression scores every link and explains
   the score.

**Main findings** ([full write-up with pictures](docs/FINDINGS.md)), from a pilot on 33
hand-labelled sentences:

- The ontology doubles the links (30 → 60) and raises recall from 55% to 86%, while
  precision moves from 76% to 70%.
- Keeping causal chains instead of linking everything to everything adds 9.9 F1 points.
- The link checker adds 6.0 F1 points to the paper's method, but almost nothing to the
  clause-aware one, and ontology features did not measurably help it.

![Cause to effect view; orange links exist only with the ontology](docs/screenshots/graph-flow.png)

It has no dependencies (Python standard library only) and runs in under a
second on a laptop. See [docs/PAPER_NOTES.md](docs/PAPER_NOTES.md) for a summary
of the paper, a critical reading, and research directions.

## Quick start

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e .
fincakg build --out out          # Steps 1-5, writes JSON + Turtle, prints comparison
fincakg explore "Bad debt" --evidence
fincakg build --bonding clause   # same, with clause-aware Step 4
fincakg eval                     # span scores (Steps 1-2) and edge scores (Steps 1-4) with bootstrap
fincakg ui                       # web interface at http://127.0.0.1:8077
python -m unittest discover -s tests   # 52 tests
mypy                                   # type check (pip install -e ".[dev]")
```

CI runs the tests, mypy and an end-to-end smoke run on Python 3.10–3.13.

## Web interface

```bash
fincakg ui        # opens http://127.0.0.1:8077
```

A local, dependency-free UI (no build step, no CDN):

| Tab | What it shows |
| --- | --- |
| **Overview** | per-step counts, the plain-vs-ontology comparison table, and why the ontology adds edges |
| **Graph** | interactive graph as a network or left-to-right by causal depth; highlight the links that exist only because of the ontology, filter by report, rank key drivers by downstream reach, find causal paths between two terms with their evidence, save as PNG; link checker scores on every link, with reasons and a minimum-score filter |
| **Explore** | the paper's §6.2 query: causes and effects of an anchor term, plus ontology-inferred hypotheses shown separately from facts |
| **Pipeline trace** | every sentence through Steps 1–4: BIO-tagged cause/effect tokens, keywords (Step 3), FIBO links (Step 3*), and the pairs gained only through the ontology |
| **Evaluation** | Step 1–2 scores and gold-vs-predicted examples |

Edit the sample reports, paste your own, or upload `.txt` files, then rebuild.
Deep links work: `/#graph`, `/#explore`, `/#trace`, `/#eval`.

![Overview](docs/screenshots/overview.png)
![Graph](docs/screenshots/graph.png)
![Causal path between two terms](docs/screenshots/graph-path.png)
![Link scores with reasons](docs/screenshots/graph-scores.png)
![Explore](docs/screenshots/explore.png)
![Pipeline trace](docs/screenshots/trace.png)
![Evaluation](docs/screenshots/evaluation.png)
![Link checker](docs/screenshots/link-checker.png)

## Command line

Output on the bundled sample (3 fictional reports, 26 sentences):

```
                       FinCaKG  FinCaKG-Onto
#Docs                        3             3
#Nodes                      37            59
#Relations                  30            60
#Unique edges               30            60
Density                  2.25%         1.75%
Avg degree                1.62          2.03
#Taxonomic edges             0            18
```

```
[FinCaKG-Onto] causes of 'Bad debt':
  Currency swap                    freq=1   [FIBO_concept]
  Derivative (finance)             freq=1   [FIBO_concept]
  Forward contract                 freq=1   [FIBO_concept]
  Japanese yen                     freq=1   [FIBO_instance]

Hypotheses from the FIBO taxonomy (might also cause; not stated in any text),
ranked by textual evidence, then score:
  [mentioned    1.00] Futures contract --rdfs:subClassOf--> Derivative (finance) --cause(1)--> Bad debt
  [unattested   1.00] Entitlement --rdfs:subClassOf--> Derivative (finance) --cause(1)--> Bad debt
  [unattested   0.50] Credit default swap --rdfs:subClassOf*--> Derivative (finance) --cause(1)--> Bad debt   (--depth 2)
  ...
```

The ordinary FinCaKG finds **no** cause of `Bad debt` in the same text. The
cause spans contain no vocabulary keyword, and only the ontology linker (Step 3*)
recovers `Derivative (finance)`. This is the mechanism behind the paper's
3× relation gain.

## Beyond the paper

### Edge-level evaluation (`evaluate.evaluate_edges`, `data/gold_edges.jsonl`)

There are 33 sentences with hand-labelled (cause, effect) entity pairs: 19 **dev**
sentences (the sample reports) and 14 **test** sentences. The test sentences
were held out while the clause-aware bonder was developed. The score is micro
P/R/F1 over (sentence, cause, effect) triples. `rev` counts direction errors.

```
bonding   split graph                P       R      F1   tp  fp  fn  rev
cartesian dev   FinCaKG         80.00%  52.17%  63.16%   24   6  22    0
cartesian dev   FinCaKG-Onto    70.00%  91.30%  79.25%   42  18   4    0
cartesian test  FinCaKG         70.83%  60.71%  65.38%   17   7  11    0
cartesian test  FinCaKG-Onto    70.97%  78.57%  74.58%   22   9   6    0
clause    dev   FinCaKG         89.66%  56.52%  69.33%   26   3  20    0
clause    dev   FinCaKG-Onto    74.58%  95.65%  83.81%   44  15   2    0
clause    test  FinCaKG        100.00%  71.43%  83.33%   20   0   8    0
clause    test  FinCaKG-Onto    96.30%  92.86%  94.55%   26   1   2    0

Paired bootstrap, 2000 resamples of sentences (F1 difference, 95% interval, one-sided p):
  clause vs cartesian, FinCaKG-Onto, test  dF1=+0.200  CI95=[+0.057, +0.348]  p=0.0020  (n=14)
  clause vs cartesian, FinCaKG-Onto, all   dF1=+0.099  CI95=[+0.030, +0.186]  p=0.0005  (n=33)
  Onto vs plain, cartesian (paper), all   dF1=+0.135  CI95=[+0.043, +0.241]  p=0.0000  (n=33)
```

What this shows:

- The ontology's gain is real at the edge level, not only in graph size. Recall
  rises from 52% to 91% on dev.
- It may also cost precision (80% to 70% on dev, unchanged at 71% on test). Most of the new false positives
  are entities that only modify the effect (*"demand for our commodity
  **futures** clearing services"*). The paper has no measurement that could show
  this trade-off.

**Caveat.** The gold set is small, written and labelled by one annotator (me),
and the test sentences deliberately include chain and concession structures.
Treat these numbers as a working evaluation harness, not a benchmark result.
The next step is FinCausal-style data with several annotators and agreement
scores.

### Clause-aware bonding (`steps.ClauseAwareBonder`)

- **Nested causality.** *"Gross margin decreased … due to higher cost of goods
  sold driven by inflation"*. Cartesian bonding produces
  `Inflation → Gross margin`. The clause-aware bonder calls `decompose()` on
  each span recursively and produces the chain `Inflation → Cost of goods sold
  → Gross margin`. It works in both directions, for chains in the cause span
  and for *"…, which led to …"* in the effect span.
- **Non-causal clauses.** Concessions (*"despite stable operating income"*) and
  baselines (*"compared with the prior year"*) are dropped. *"Offset by"* is
  dropped only inside the effect span. In the cause span it names a
  counter-cause, which is still causal (the paper's Table 1: *"partially offset
  by client recoveries"*).

The default stays the paper's Cartesian bonder, so `fincakg build` reproduces
the paper. Pass `--bonding clause` or pick it in the UI to switch.

### Link checker (`checker.LinkChecker`)

A logistic regression (standard library, no dependencies) that scores each
bonded link from 10 text features (another causal phrase between the terms,
contrast clauses, prepositions, modifiers, ...) and 6 ontology features
(instance or class, breadth of the class, shared branch, ...). It is trained on
the 97 candidate links (27 wrong) of the 33 gold sentences. Scores are
leave-one-sentence-out, in the table and in the UI.

| FinCaKG-Onto, all 33 sentences | P | R | F1 |
| --- | ---: | ---: | ---: |
| Cartesian (paper) | 70.3% | 86.5% | 77.6% |
| Cartesian + checker | 84.7% | 82.4% | 83.6% |
| Clause-aware | 81.4% | 94.6% | 87.5% |
| Clause-aware + checker | 85.9% | 90.5% | 88.2% |

- On the paper's bonding the checker adds +6.0 F1 points (95% CI [+0.2, +11.1]).
- On clause-aware bonding the gain (+0.7, CI [-4.4, +4.6]) is within noise. The
  hand-written clause rules already remove most of what the checker learns.
- **The ontology features do not help measurably here**: +0.3 to +0.4 F1 points over
  text features alone, and a lower AUC (0.85 vs 0.88). With 27 wrong links and a
  36-term taxonomy this is inconclusive, not a negative result.
- Known failure: the paper's own example, `Derivative (finance) → Bad debt`, is
  correct but scores near 0, mainly because the model learned to distrust broad
  ontology classes as causes.

The L2 strength (1) and the threshold (0.5) were fixed in advance. The features were
designed after reading the errors on these same sentences, so expect lower
scores on new text. The checker only annotates links; nothing is dropped unless
you raise the minimum score in the UI.

### Ranked inference (`CausalKG.explore`)

In Section 6.2 the paper lists subclass hypotheses without ranking them. Here
each hypothesis gets two things:

- **score** = parent edge weight / max weight × 0.5^(hops − 1). The decay is a
  simple model of "causality vanishing along chains".
- **evidence**:
  - `co-mentioned`: some corpus sentence names both the candidate and the
    anchor.
  - `mentioned`: the candidate appears anywhere in the corpus.
  - `unattested`: the candidate never appears.

The list is sorted by evidence, then by score.

### Smaller fixes found by the evaluation

- `losses` used to normalise to `losse`. It now normalises to `loss`, so *"credit
  losses"* finds `Credit loss`.
- Passive auxiliaries (*"were caused by"*) belong to the connective, not to the
  effect span. Step 2 EFFECT F1 went from 66.7% to 77.8%.
- Edges carry document support, which appears in the JSON export and the UI.

## How it maps to the paper

| Step | Paper | Here (default, swappable) | Module |
| --- | --- | --- | --- |
| 1 Causal sentences | BERT classifier | causal-connective lexicon | `steps.LexiconSentenceClassifier` |
| 2 Cause/effect spans | ilab-FinCau (BERT + CEG + GNN/BiLSTM + Viterbi) | connective-anchored splitter, same B-C/I-C/B-E/I-E/O tags | `steps.ConnectiveSpanIdentifier` |
| 3 Keywords | XLM-R token tagger on Investopedia NPs | longest-match vocabulary lookup | `steps.VocabularyKeywordPredictor` |
| 3* Entity linking | GENRE/mGENRE via Wikidata to FIBO | alias table (Wikidata's role) to FIBO labels | `steps.OntologyEntityLinker` |
| 4 Causality bonding | cause keywords × effect keywords | same (default); clause-aware variant | `steps.CartesianBonder`, `steps.ClauseAwareBonder` |
| 5 KG + taxonomy | FinCaKG / FinCaKG-Onto | same, plus JSON and RDF Turtle export | `graph.CausalKG` |
| 4b Link check | none | logistic regression on text + ontology features | `checker.LinkChecker` |
| Eval | P/R/F1; seqeval spans; graph size | same, plus edge-level P/R/F1 and paired bootstrap | `evaluate.py` |

Each step sits behind a `Protocol`. To use the paper's neural models, implement
`is_causal`, `identify`, `predict` or `link` with a Hugging Face model and pass
it to `Pipeline(...)`. The rest of the pipeline is unchanged.

## Data

| File | Paper resource | Note |
| --- | --- | --- |
| `data/sample_reports/*.txt` | R0, 10-K reports | fictional companies; one sentence is the paper's own Table 1 example |
| `data/vocabulary.txt` | R3, Investopedia (6,259 NPs) | hand-picked demo list |
| `data/fibo_subset.tsv` | R4, FIBO 2022Q4 | hand-written FIBO-style taxonomy, **not** the FIBO release |
| `data/aliases.tsv` | R5, Wikidata | small synonym/alias table |
| `data/gold_spans.jsonl` | R1, FinCausal labels | 15 hand-labelled sentences, including hard cases |
| `data/gold_edges.jsonl` | none (the paper has no edge gold) | 33 sentences with gold (cause, effect) pairs, dev/test split |

To use the real FIBO, download it from
[edmcouncil/fibo](https://github.com/edmcouncil/fibo/releases) and pass a
`.rdf`/`.owl` file with `--ontology`. The loader reads named classes,
`rdfs:subClassOf` and `rdf:type`.

## Honest limitations

- The rule-based Steps 1–2 are baselines. On the small gold set they score
  F1 84% (Step 1) and 83% (span micro-F1). They miss implicit causality (*"freight
  rates squeezed our margins"*) and temporal connectives (*"Following the
  downgrade…"*). These are the cases the paper's neural span model is meant to
  handle.
- Generic ontology classes over-link: *"fuel hedging contracts"* links to the
  top-level class `Contract`. FIBO-scale ontologies make this worse. Filtering by
  class depth or specificity is a natural next step.
- The sample is tiny. The comparison shows the *direction* of the paper's
  finding (more relations with the ontology), not its magnitude.
- Taxonomy inferences are hypotheses and are reported separately from facts.

## Licence

MIT. FIBO is © EDM Council (MIT licence). The paper and its results belong to
the authors.
