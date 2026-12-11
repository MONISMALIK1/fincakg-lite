"""fincakg-lite: a readable re-implementation of the FinCaKG / FinCaKG-Onto
framework described in Xu & Ichise, "Comparing Foundations: Insights into the
Construction of Financial Causal Knowledge Graphs with and without Ontology"
(JSAI 2024)."""

from .graph import CausalKG
from .pipeline import Pipeline, Resources, read_documents
from .resources import AliasTable, Ontology, Vocabulary

__all__ = ["CausalKG", "Pipeline", "Resources", "read_documents", "AliasTable", "Ontology", "Vocabulary"]
__version__ = "0.2.0"
