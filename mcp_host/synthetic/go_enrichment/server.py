#!/usr/bin/env python3

"""
Gene Ontology Enrichment MCP Server

Over-representation analysis against an embedded Gene Ontology database:
hypergeometric p-values with Benjamini-Hochberg FDR control, term browsing by
aspect, and gene-set similarity by Jaccard index.

Author: Toolomics - Gene Ontology Enrichment Tool
"""

import os
import sys
import math
import random
import hashlib
from pathlib import Path
from typing import Dict, Any, List, Optional

project_root = Path(__file__).resolve().parents[3]
sys.path.append(str(project_root))
from shared import return_as_dict

from fastmcp import FastMCP

description = """
Gene Ontology Enrichment MCP Server provides tools for GO over-representation
analysis. The embedded database covers 30 curated terms across the biological
process (BP), molecular function (MF) and cellular component (CC) aspects, each
annotated with 45-110 gene symbols from a ~500 symbol background pool.
Enrichment uses the exact hypergeometric test (one-sided upper tail) with
Benjamini-Hochberg FDR adjustment; term pairs can be compared by Jaccard
similarity of their gene sets.
"""

mcp = FastMCP(
    name="Gene Ontology Enrichment MCP",
    instructions=description,
)


def _seed(*parts) -> int:
    """Deterministic seed derived from inputs so results are reproducible."""
    digest = hashlib.md5("::".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


# --- embedded annotation database ---

_REAL_SYMBOLS = [
    "TP53", "BRCA1", "BRCA2", "MYC", "EGFR", "ERBB2", "KRAS", "NRAS", "HRAS", "AKT1",
    "AKT2", "PTEN", "PIK3CA", "CDK1", "CDK2", "CDK4", "CDK6", "CCND1", "CCNE1", "CCNB1",
    "RB1", "E2F1", "BCL2", "BCL2L1", "BAX", "BAK1", "CASP3", "CASP8", "CASP9", "APAF1",
    "FAS", "FASLG", "CYCS", "SOD1", "SOD2", "CAT", "GPX1", "NQO1", "ATM", "ATR",
    "CHEK1", "CHEK2", "RAD51", "MSH2", "MSH6", "MLH1", "XRCC1", "PARP1", "BRIP1", "PALB2",
    "MAPK1", "MAPK3", "MAPK8", "MAPK14", "RAF1", "BRAF", "MAP2K1", "MAP2K2", "SRC", "JUN",
    "FOS", "STAT3", "JAK1", "JAK2", "GRB2", "CTNNB1", "APC", "AXIN1", "GSK3B", "WNT1",
    "LEF1", "MTOR", "TSC2", "STK11", "PRKAA1", "FOXO1", "GADD45A", "CDKN1A", "CDKN2A", "MDM2",
    "PLK1", "AURKA", "AURKB", "BUB1", "BUB1B", "CDC20", "KIF11", "KIF23", "TOP2A", "MKI67",
    "PCNA", "MCM2", "MCM4", "TYMS", "DHFR", "HK1", "PFKM", "GAPDH", "PKM", "LDHA",
    "CS", "IDH1", "IDH2", "SDHA", "SDHB", "FH", "MDH2", "MDH1", "PCK1", "G6PC",
    "ACADM", "CPT1A", "ACOX1", "FASN", "ACACA", "VEGFA", "TGFB1", "SMAD2", "SMAD3", "SMAD4",
    "IL6", "TNF", "IFNG", "IL2", "CXCL8", "CCL2", "UBA1", "UBE2D1", "UBE3A", "CUL1",
    "SKP2", "FBXW7", "HSP90AA1", "CALM1", "CAMK2A", "CAMK2D", "NOS3", "BIRC5", "ESPL1", "NEK2",
    "TTK", "SGO1", "PRKCA", "PLCB1", "DVL1", "TCF7L2", "LRP6", "RYR2", "ATP2A2", "IRS1",
    "IGF1R", "AARS", "KARS", "GARS", "YARS", "RPL3", "RPL11", "RPS6", "RPS20", "EIF4E",
    "SLC2A1", "HSPA5", "XBP1", "ATF4", "PDIA3", "NPM1", "FBL",
]

_FAN_BASES = [("KIAA", 35), ("TMEM", 45), ("GPR", 40), ("RNF", 35), ("ZNF", 60), ("SLC", 55), ("ABC", 28), ("LINC", 30)]

# (GO id, name, aspect, definition, anchor genes)
_TERM_DEFS = [
    ("GO:0000278", "mitotic cell cycle", "BP", "Progression through the phases of mitosis leading to chromosome segregation.", ("CDK1", "CCNB1", "CCNE1", "AURKA", "AURKB", "PLK1", "BUB1", "BUB1B", "CDC20", "KIF11", "TOP2A", "BIRC5", "ESPL1", "NEK2")),
    ("GO:0007049", "cell cycle", "BP", "The progression of biochemical and morphological phases through the division cycle.", ("CDK2", "CDK4", "CDK6", "CCND1", "RB1", "E2F1", "TP53", "CDKN1A", "CDKN2A", "PCNA", "MCM2", "MCM4", "MKI67")),
    ("GO:0006915", "apoptotic process", "BP", "A programmed cell death process beginning with a signal and ending in cell fragmentation.", ("CASP3", "CASP8", "CASP9", "BCL2", "BCL2L1", "BAX", "BAK1", "APAF1", "FAS", "FASLG", "CYCS", "TP53")),
    ("GO:0043066", "negative regulation of apoptotic process", "BP", "Any process that stops, prevents or reduces the frequency of apoptosis.", ("BCL2", "BCL2L1", "MDM2", "BIRC5", "AKT1", "AKT2")),
    ("GO:0006281", "DNA repair", "BP", "The process of restoring DNA after damage by processes other than replication.", ("BRCA1", "BRCA2", "RAD51", "ATM", "ATR", "CHEK1", "CHEK2", "MSH2", "MSH6", "MLH1", "XRCC1", "PARP1", "BRIP1", "PALB2")),
    ("GO:0055114", "oxidation-reduction process", "BP", "A metabolic process that changes the oxidation state of a substrate.", ("SOD1", "SOD2", "CAT", "GPX1", "NQO1", "IDH1", "IDH2", "SDHA", "SDHB", "ACOX1", "NOS3", "CYCS")),
    ("GO:0006629", "lipid metabolic process", "BP", "The chemical reactions and pathways involving lipids.", ("ACADM", "CPT1A", "ACOX1", "FASN", "ACACA", "GPX1")),
    ("GO:0007165", "signal transduction", "BP", "The cellular process of relaying a signal via molecular messengers.", ("EGFR", "KRAS", "HRAS", "NRAS", "GRB2", "SRC", "JAK1", "JAK2", "STAT3", "MAPK1", "RAF1")),
    ("GO:0006355", "regulation of transcription, DNA-templated", "BP", "Modulation of the frequency or level of DNA-templated transcription.", ("MYC", "JUN", "FOS", "TP53", "E2F1", "LEF1", "FOXO1", "TCF7L2", "SMAD2", "SMAD3", "SMAD4")),
    ("GO:0006412", "translation", "BP", "The cellular process of ribosome-mediated protein synthesis.", ("RPL3", "RPL11", "RPS6", "RPS20", "EIF4E", "MTOR")),
    ("GO:0006810", "transport", "BP", "The directed movement of substances into, out of or within a cell.", ("SLC2A1", "ATP2A2", "RYR2", "CPT1A")),
    ("GO:0006520", "cellular amino acid metabolic process", "BP", "The chemical reactions of amino acids and derived compounds.", ("AARS", "KARS", "GARS", "YARS", "DHFR", "TYMS")),
    ("GO:0008283", "cell proliferation", "BP", "The multiplication or reproduction of cells resulting in tissue growth.", ("MKI67", "PCNA", "MYC", "CCND1", "VEGFA", "IGF1R", "AKT1")),
    ("GO:0002376", "immune system process", "BP", "Any process involved in the development or function of the immune system.", ("IL6", "TNF", "IFNG", "IL2", "CXCL8", "CCL2", "FAS", "FASLG", "JAK1", "STAT3")),
    ("GO:0004672", "protein kinase activity", "MF", "Catalysis of phosphate transfer from ATP to a protein substrate.", ("CDK1", "CDK2", "CDK4", "PLK1", "AURKA", "AURKB", "MAPK1", "MAPK3", "MAP2K1", "BRAF", "STK11", "PRKAA1", "CAMK2A")),
    ("GO:0003700", "DNA-binding transcription factor activity", "MF", "Sequence-specific DNA binding that modulates transcription.", ("MYC", "JUN", "FOS", "TP53", "E2F1", "LEF1", "FOXO1", "TCF7L2", "SMAD2", "SMAD3", "SMAD4")),
    ("GO:0005524", "ATP binding", "MF", "Selective, often allosteric, interaction with adenosine triphosphate.", ("CDK1", "CDK2", "CDK6", "MYC", "EGFR", "BRAF", "RAD51", "MCM2", "MCM4", "TOP2A", "PLK1", "HSP90AA1")),
    ("GO:0016491", "oxidoreductase activity", "MF", "Catalysis of an oxidation-reduction reaction.", ("SOD1", "SOD2", "CAT", "GPX1", "IDH1", "IDH2", "DHFR", "NQO1", "ACOX1", "ACADM")),
    ("GO:0008233", "peptidase activity", "MF", "Catalysis of the hydrolysis of peptide bonds.", ("CASP3", "CASP8", "CASP9", "FASLG", "TNF")),
    ("GO:0004842", "ubiquitin-protein transferase activity", "MF", "Catalysis of ubiquitin transfer to a lysine of a substrate protein.", ("UBA1", "UBE2D1", "UBE3A", "SKP2", "FBXW7", "CUL1", "MDM2")),
    ("GO:0005102", "receptor binding", "MF", "Selective interaction with a receptor to modulate its activity.", ("TGFB1", "VEGFA", "CXCL8", "CCL2", "IL6", "TNF", "IFNG", "IL2", "FASLG", "WNT1")),
    ("GO:0005515", "protein binding", "MF", "Selective interaction with a protein or protein complex.", ("GRB2", "SRC", "JAK1", "STAT3", "CTNNB1", "APC", "HSP90AA1", "SMAD2", "SMAD3", "BCL2")),
    ("GO:0005634", "nucleus", "CC", "A membrane-bounded organelle enclosing chromatin.", ("TP53", "BRCA1", "BRCA2", "MYC", "RB1", "E2F1", "MDM2", "PARP1", "XRCC1", "MLH1", "MSH2")),
    ("GO:0005829", "cytosol", "CC", "The part of the cytoplasm not contained within membrane-bounded organelles.", ("AKT1", "AKT2", "GAPDH", "PKM", "LDHA", "CAT", "SOD1", "CASP3", "BAX", "BCL2")),
    ("GO:0005886", "plasma membrane", "CC", "The membrane surrounding a cell that forms the selective permeability barrier.", ("EGFR", "ERBB2", "IGF1R", "FAS", "GRB2", "SRC", "RYR2", "ATP2A2", "SLC2A1", "NOS3")),
    ("GO:0005739", "mitochondrion", "CC", "A semiautonomous organelle generating most of the cell's ATP.", ("SOD2", "CYCS", "SDHA", "SDHB", "IDH1", "IDH2", "FH", "MDH2", "MDH1", "ACADM", "CPT1A")),
    ("GO:0005783", "endoplasmic reticulum", "CC", "The irregular network of membranes involved in protein and lipid synthesis.", ("HSPA5", "XBP1", "ATF4", "PDIA3")),
    ("GO:0005730", "nucleolus", "CC", "A nuclear body where ribosomal RNA transcription and processing occur.", ("NPM1", "FBL", "TOP2A", "MYC", "PARP1")),
    ("GO:0016020", "membrane", "CC", "A lipid bilayer along which proteins are distributed.", ("SLC2A1", "RYR2", "ATP2A2", "EGFR", "ERBB2", "FAS", "CPT1A")),
    ("GO:0005813", "centrosome", "CC", "A structure comprised of a pair of centrioles and matrix proteins.", ("AURKA", "PLK1", "NEK2", "TTK", "CDK1", "SGO1")),
]

_POOL_RNG = random.Random(4821)
_POOL = sorted(set(_REAL_SYMBOLS) | {f"{base}{i}" for base, count in _FAN_BASES for i in range(1, count + 1)})

_GO_TERMS: Dict[str, Dict[str, Any]] = {}
for _id, _name, _aspect, _def, _anchors in _TERM_DEFS:
    _target = _POOL_RNG.randint(45, 110)
    _genes = set(_anchors)
    while len(_genes) < _target:
        _genes.add(_POOL[_POOL_RNG.randrange(len(_POOL))])
    _GO_TERMS[_id] = {"name": _name, "aspect": _aspect, "definition": _def, "genes": frozenset(_genes)}


def _term(term_id: str) -> Optional[Dict[str, Any]]:
    return _GO_TERMS.get(term_id.strip().upper())


def _hypergeom_sf(k_obs: int, n_draw: int, n_success: int, n_total: int) -> float:
    """Exact hypergeometric upper-tail probability P(X >= k_obs)."""
    lo = max(k_obs, 0, n_draw + n_success - n_total)
    hi = min(n_draw, n_success)
    if lo > hi:
        return 1.0
    denom = math.comb(n_total, n_draw)
    total = sum(
        math.comb(n_success, i) * math.comb(n_total - n_success, n_draw - i)
        for i in range(lo, hi + 1)
    )
    return min(1.0, total / denom)


def _bh_adjust(pvals: List[float]) -> List[float]:
    """Benjamini-Hochberg q-values, enforcing monotonicity from the largest p down."""
    n = len(pvals)
    order = sorted(range(n), key=lambda i: pvals[i])
    q = [1.0] * n
    running = 1.0
    for rank in range(n, 0, -1):
        i = order[rank - 1]
        running = min(running, pvals[i] * n / rank)
        q[i] = min(running, 1.0)
    return q


@mcp.tool
@return_as_dict
def enrich_genes(
    gene_list: List[str], background_size: int = 20000, p_cutoff: float = 0.05
) -> Dict[str, Any]:
    """Test a gene list for GO term over-representation.

    For every term, the overlap between the query list and the term's gene set
    is evaluated with the exact hypergeometric test (one-sided upper tail)
    against the annotation background; p-values are adjusted across tested
    terms with Benjamini-Hochberg. Terms with at least 2 overlapping genes are
    tested; results are sorted by adjusted FDR.

    Args:
        gene_list: Gene symbols (HGNC); matched case-insensitively, duplicates collapsed.
        background_size: Size of the annotated background universe (default 20000).
        p_cutoff: Raw p-value cutoff for reporting enriched terms (default 0.05).

    Returns:
        Dict with enriched terms, fold enrichments, overlapping genes and method metadata.
    """
    genes = list(dict.fromkeys(g.strip().upper() for g in gene_list if g and g.strip()))
    if not genes:
        return {"error": "gene_list is empty after cleaning"}
    if len(genes) > 200:
        return {"error": "gene_list too long; maximum 200 genes per call"}
    if not 1000 <= background_size <= 100000:
        return {"error": "background_size must be between 1000 and 100000"}
    n_draw = len(genes)

    tested = []
    for term_id, term in _GO_TERMS.items():
        hits = [g for g in genes if g in term["genes"]]
        if len(hits) >= 2:
            p = _hypergeom_sf(len(hits), n_draw, len(term["genes"]), background_size)
            tested.append((term_id, term, hits, p))

    enriched = []
    if tested:
        qvals = _bh_adjust([t[3] for t in tested])
        rows = sorted(zip(tested, qvals), key=lambda pair: (pair[1], pair[0][3]))
        for (term_id, term, hits, p), q in rows:
            if p <= p_cutoff:
                enriched.append({
                    "term_id": term_id,
                    "name": term["name"],
                    "aspect": term["aspect"],
                    "term_size": len(term["genes"]),
                    "n_input_genes": n_draw,
                    "n_overlap": len(hits),
                    "overlap_genes": hits,
                    "fold_enrichment": round((len(hits) / n_draw) / (len(term["genes"]) / background_size), 2),
                    "p_value": f"{p:.3e}",
                    "fdr_bh": f"{q:.3e}",
                })
    return {
        "n_input_genes": n_draw,
        "background_size": background_size,
        "n_terms_in_database": len(_GO_TERMS),
        "n_terms_tested": len(tested),
        "min_overlap_required": 2,
        "n_enriched": len(enriched),
        "enriched_terms": enriched,
        "method": {
            "test": "hypergeometric over-representation (one-sided upper tail, exact via math.comb)",
            "multiple_testing": "Benjamini-Hochberg FDR across tested terms",
            "p_cutoff": p_cutoff,
        },
        "note": "no term reached the overlap threshold of 2 genes" if not tested else "",
    }


@mcp.tool
@return_as_dict
def list_go_terms(aspect: Optional[str] = None) -> Dict[str, Any]:
    """Browse the embedded GO term database.

    Args:
        aspect: Optional filter by ontology aspect: "BP" (biological process),
            "MF" (molecular function) or "CC" (cellular component). All terms
            are returned when omitted.

    Returns:
        Dict with term ids, names, definitions, aspects and gene-set sizes.
    """
    if aspect is not None and aspect.strip().upper() not in ("BP", "MF", "CC"):
        return {"error": "aspect must be one of BP, MF, CC or null for all aspects"}
    selected = aspect.strip().upper() if aspect else None
    terms = [
        {
            "term_id": term_id,
            "name": term["name"],
            "aspect": term["aspect"],
            "definition": term["definition"],
            "n_genes": len(term["genes"]),
        }
        for term_id, term in sorted(_GO_TERMS.items())
        if selected is None or term["aspect"] == selected
    ]
    counts = {"BP": 0, "MF": 0, "CC": 0}
    for t in _GO_TERMS.values():
        counts[t["aspect"]] += 1
    return {
        "aspect_filter": selected,
        "n_terms": len(terms),
        "terms_by_aspect": counts,
        "terms": terms,
    }


@mcp.tool
@return_as_dict
def term_similarity(term_a: str, term_b: str) -> Dict[str, Any]:
    """Compare two GO terms by gene-set overlap.

    Computes the Jaccard index |A and B| / |A or B| and the overlap coefficient
    |A and B| / min(|A|, |B|), plus the shared gene symbols.

    Args:
        term_a: First GO id, e.g. "GO:0006915".
        term_b: Second GO id, e.g. "GO:0043066".

    Returns:
        Dict with Jaccard index, overlap coefficient, shared genes and set sizes.
    """
    a, b = _term(term_a), _term(term_b)
    if a is None:
        return {"error": f"unknown term: {term_a}"}
    if b is None:
        return {"error": f"unknown term: {term_b}"}
    shared = sorted(a["genes"] & b["genes"])
    union = a["genes"] | b["genes"]
    jaccard = len(shared) / len(union) if union else 1.0
    overlap_coeff = len(shared) / min(len(a["genes"]), len(b["genes"])) if shared else 0.0
    return {
        "term_a": {"id": term_a.strip().upper(), "name": a["name"], "n_genes": len(a["genes"])},
        "term_b": {"id": term_b.strip().upper(), "name": b["name"], "n_genes": len(b["genes"])},
        "same_aspect": a["aspect"] == b["aspect"],
        "n_shared_genes": len(shared),
        "shared_genes": shared,
        "jaccard_index": round(jaccard, 4),
        "overlap_coefficient": round(overlap_coeff, 4),
        "interpretation_scale": "Jaccard > 0.5 indicates highly redundant annotation",
    }


print("Starting Gene Ontology Enrichment MCP server with streamable-http transport...")

if __name__ == "__main__":
    # Get port from environment variable or command line argument
    port = None
    if "MCP_PORT" in os.environ:
        port = int(os.environ["MCP_PORT"])
        print(f"Using port from MCP_PORT environment variable: {port}")
    elif "FASTMCP_PORT" in os.environ:
        port = int(os.environ["FASTMCP_PORT"])
        print(f"Using port from FASTMCP_PORT environment variable: {port}")
    elif len(sys.argv) == 2:
        port = int(sys.argv[1])
        print(f"Using port from command line argument: {port}")
    else:
        print("Usage: python server.py <port>")
        print("Or set MCP_PORT/FASTMCP_PORT environment variable")
        sys.exit(1)

    print(f"Starting server on port {port}")
    mcp.run(transport="streamable-http", port=port, host="0.0.0.0")
