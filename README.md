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

It has no dependencies (Python standard library only) and runs in under a
second on a laptop. See [docs/PAPER_NOTES.md](docs/PAPER_NOTES.md) for a summary
of the paper, a critical reading, and research directions.

## Quick start

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e .
fincakg build --out out          # Steps 1-5, writes JSON + Turtle, prints comparison
fincakg explore "Bad debt" --evidence
fincakg eval                     # Step 1 / Step 2 scores against data/gold_spans.jsonl
fincakg ui                       # web interface at http://127.0.0.1:8077
python -m unittest discover -s tests
```

## Web interface

```bash
fincakg ui        # opens http://127.0.0.1:8077
```

A local, dependency-free UI (no build step, no CDN):

| Tab | What it shows |
| --- | --- |
| **Overview** | per-step counts, the plain-vs-ontology comparison table, and why the ontology adds edges |
| **Graph** | interactive force-directed graph; switch FinCaKG / FinCaKG-Onto, toggle taxonomy edges, search, click a node for its causes, effects and evidence |
| **Explore** | the paper's §6.2 query: causes and effects of an anchor term, plus ontology-inferred hypotheses shown separately from facts |
| **Pipeline trace** | every sentence through Steps 1–4: BIO-tagged cause/effect tokens, keywords (Step 3), FIBO links (Step 3*), and the pairs gained only through the ontology |
| **Evaluation** | Step 1–2 scores and gold-vs-predicted examples |

Edit the sample reports, paste your own, or upload `.txt` files, then rebuild.
Deep links work: `/#graph`, `/#explore`, `/#trace`, `/#eval`.

![Overview](docs/screenshots/overview.png)
![Graph](docs/screenshots/graph.png)
![Explore](docs/screenshots/explore.png)
![Pipeline trace](docs/screenshots/trace.png)

## Command line

Output on the bundled sample (3 fictional reports, 26 sentences):

```
                       FinCaKG  FinCaKG-Onto
#Docs                        3             3
#Nodes                      36            57
#Relations                  28            55
Density                  2.22%         1.72%
Avg degree                1.56          1.93
#Taxonomic edges             0            18
```

```
[FinCaKG-Onto] causes of 'Bad debt':
  Currency swap                    freq=1   [FIBO_concept]
  Derivative (finance)             freq=1   [FIBO_concept]
  Forward contract                 freq=1   [FIBO_concept]
  Japanese yen                     freq=1   [FIBO_instance]

Hypotheses from the FIBO taxonomy (might also cause; not stated in any text):
  Futures contract --rdfs:subClassOf--> Derivative (finance) --cause(1)--> Bad debt
  Option (finance) --rdfs:subClassOf--> Derivative (finance) --cause(1)--> Bad debt
  ...
```

The ordinary FinCaKG finds **no** cause of `Bad debt` in the same text. The
cause spans contain no vocabulary keyword, and only the ontology linker (Step 3*)
recovers `Derivative (finance)`. This is the mechanism behind the paper's
3× relation gain.

## How it maps to the paper

| Step | Paper | Here (default, swappable) | Module |
| --- | --- | --- | --- |
| 1 Causal sentences | BERT classifier | causal-connective lexicon | `steps.LexiconSentenceClassifier` |
| 2 Cause/effect spans | ilab-FinCau (BERT + CEG + GNN/BiLSTM + Viterbi) | connective-anchored splitter, same B-C/I-C/B-E/I-E/O tags | `steps.ConnectiveSpanIdentifier` |
| 3 Keywords | XLM-R token tagger on Investopedia NPs | longest-match vocabulary lookup | `steps.VocabularyKeywordPredictor` |
| 3* Entity linking | GENRE/mGENRE via Wikidata to FIBO | alias table (Wikidata's role) to FIBO labels | `steps.OntologyEntityLinker` |
| 4 Causality bonding | cause keywords × effect keywords | same | `steps.bond` |
| 5 KG + taxonomy | FinCaKG / FinCaKG-Onto | same, plus JSON and RDF Turtle export | `graph.CausalKG` |
| Eval | P/R/F1; seqeval spans | same metrics, implemented locally | `evaluate.py` |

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

To use the real FIBO, download it from
[edmcouncil/fibo](https://github.com/edmcouncil/fibo/releases) and pass a
`.rdf`/`.owl` file with `--ontology`. The loader reads named classes,
`rdfs:subClassOf` and `rdf:type`.

## Honest limitations

- The rule-based Steps 1–2 are baselines. On the small gold set they score
  F1 84% (Step 1) and 78% (span micro-F1). They miss implicit causality (*"freight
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
