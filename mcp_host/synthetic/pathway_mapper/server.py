#!/usr/bin/env python3

"""
Pathway Mapper MCP Server

Gene-to-pathway mapping against an embedded KEGG-style database: membership
lookup with coverage statistics, pathway activity scoring from member z-scores,
and formatted pathway reports with cross-pathway links.

Author: Toolomics - Pathway Mapper Tool
"""

import os
import sys
import math
import random
import hashlib
from pathlib import Path
from typing import Dict, Any, List

project_root = Path(__file__).resolve().parents[3]
sys.path.append(str(project_root))
from shared import return_as_dict

from fastmcp import FastMCP

description = """
Pathway Mapper MCP Server provides tools for mapping gene lists onto curated
metabolic and signaling pathways in a KEGG-style identifier scheme (mapXXXXX).
It reports per-pathway hits and coverage, scores pathway activity from member
z-scores with a one-sample z-test against 1.96, and renders text pathway
reports with cross-links to connected pathways.
"""

mcp = FastMCP(
    name="Pathway Mapper MCP",
    instructions=description,
)


def _seed(*parts) -> int:
    """Deterministic seed derived from inputs so results are reproducible."""
    digest = hashlib.md5("::".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


# --- embedded KEGG-style pathway database (id, name, member genes) ---

_PATHWAYS: Dict[str, Dict[str, Any]] = {
    "map00010": {"name": "Glycolysis / Gluconeogenesis", "genes": {"HK1", "HK2", "G6PC", "GPI", "PFKM", "PFKL", "ALDOA", "TPI1", "GAPDH", "PGK1", "ENO1", "PKM", "PKLR", "LDHA", "LDHB", "PCK1"}},
    "map00020": {"name": "Citrate cycle (TCA cycle)", "genes": {"CS", "ACO1", "ACO2", "IDH1", "IDH2", "IDH3A", "OGDH", "DLST", "SUCLA2", "SDHA", "SDHB", "FH", "MDH1", "MDH2", "PDHA1"}},
    "map00190": {"name": "Oxidative phosphorylation", "genes": {"NDUFS1", "NDUFS3", "NDUFV1", "SDHA", "SDHB", "UQCRC1", "UQCRC2", "CYC1", "COX4I1", "COX5A", "ATP5F1A", "ATP5F1B", "ATP5MC1", "NDUFA1"}},
    "map00071": {"name": "Fatty acid degradation", "genes": {"ACADM", "ACADL", "ACADS", "CPT1A", "CPT2", "CROT", "HADHA", "HADHB", "ACAT1", "ECHS1", "ACOX1", "SLC27A4"}},
    "map04110": {"name": "Cell cycle", "genes": {"CDK1", "CDK2", "CDK4", "CDK6", "CCND1", "CCNE1", "CCNB1", "RB1", "E2F1", "TP53", "CDKN1A", "CDKN1B", "CDC25A", "CDC20", "TGFB1"}},
    "map04210": {"name": "Apoptosis", "genes": {"CASP3", "CASP8", "CASP9", "BCL2", "BCL2L1", "BAX", "BAK1", "APAF1", "FAS", "FASLG", "AKT1", "TP53", "CYCS"}},
    "map04115": {"name": "p53 signaling pathway", "genes": {"TP53", "MDM2", "CDKN1A", "BAX", "BCL2", "CCND1", "GADD45A", "ATM", "ATR", "CHEK2", "PMAIP1", "BBC3"}},
    "map04151": {"name": "PI3K-Akt signaling pathway", "genes": {"PIK3CA", "PIK3CB", "AKT1", "AKT2", "MTOR", "PTEN", "PDPK1", "GSK3B", "TSC2", "RPTOR", "FOXO1", "MDM2", "EGFR", "IGF1R"}},
    "map04010": {"name": "MAPK signaling pathway", "genes": {"KRAS", "NRAS", "HRAS", "RAF1", "BRAF", "MAP2K1", "MAP2K2", "MAPK1", "MAPK3", "MAPK8", "MAPK14", "MAP3K1", "DUSP1", "FOS", "JUN", "EGFR", "SRC"}},
    "map04310": {"name": "Wnt signaling pathway", "genes": {"CTNNB1", "APC", "GSK3B", "AXIN1", "AXIN2", "WNT1", "WNT3A", "LRP5", "LRP6", "TCF7L2", "LEF1", "DVL1", "CSNK1A1"}},
    "map04020": {"name": "Calcium signaling pathway", "genes": {"CALM1", "CALM2", "CAMK2A", "CAMK2D", "ATP2A2", "ATP2B1", "RYR1", "RYR2", "PLCB1", "PRKCA", "NOS1", "NOS3"}},
    "map04152": {"name": "AMPK signaling pathway", "genes": {"PRKAA1", "PRKAA2", "PRKAB1", "PRKAG1", "STK11", "MTOR", "ACACA", "ACACB", "CPT1A", "SREBF1", "IRS1", "PIK3CA", "TSC2"}},
    "map00970": {"name": "Aminoacyl-tRNA biosynthesis", "genes": {"AARS", "RARS", "EPRS", "MARS", "KARS", "DARS", "GARS", "TARS", "FARSA", "LARS", "IARS", "VARS", "SARS", "NARS", "YARS", "QARS"}},
    "map04120": {"name": "Ubiquitin mediated proteolysis", "genes": {"UBA1", "UBE2D1", "UBE2K", "UBE2L3", "UBE3A", "CUL1", "CUL2", "CUL3", "RBX1", "SKP2", "FBXW7", "BTRC", "CTNNB1"}},
    "map04060": {"name": "Cytokine-cytokine receptor interaction", "genes": {"IL1B", "IL2", "IL6", "IL10", "TNF", "IFNG", "CSF2", "CXCL8", "CCL2", "CCR5", "CXCR4", "IL2RA", "IL6R", "TNFRSF1A", "IFNGR1", "EPOR"}},
}

_CROSSLINKS: Dict[str, List[str]] = {
    "map00010": ["map00020", "map00071"],
    "map00020": ["map00190"],
    "map00190": ["map04152"],
    "map00071": ["map00010"],
    "map04110": ["map04115", "map04210"],
    "map04115": ["map04210"],
    "map04151": ["map04110", "map04152", "map04010"],
    "map04010": ["map04310", "map04151"],
    "map04310": ["map04110"],
    "map04020": ["map04010", "map04152"],
    "map04152": ["map00071"],
    "map04120": ["map04110", "map04151"],
    "map04060": ["map04210", "map04010"],
    "map04210": ["map04151"],
    "map00970": [],
}


def _pathway(pathway_id: str):
    return _PATHWAYS.get(pathway_id.strip().lower())


@mcp.tool
@return_as_dict
def map_genes_to_pathways(gene_list: List[str]) -> Dict[str, Any]:
    """Map a gene list onto the embedded pathway database.

    Every pathway is scanned for members of the query list; per-pathway hits and
    coverage (percent of the pathway's member genes present in the query) are
    reported together with a reverse index (gene -> pathways) and the unmapped
    genes.

    Args:
        gene_list: Gene symbols (HGNC); matched case-insensitively, duplicates collapsed.

    Returns:
        Dict with per-pathway hits/coverage, a per-gene pathway index and unmapped genes.
    """
    genes = list(dict.fromkeys(g.strip().upper() for g in gene_list if g and g.strip()))
    if not genes:
        return {"error": "gene_list is empty after cleaning"}
    if len(genes) > 200:
        return {"error": "gene_list too long; maximum 200 genes per call"}

    gene_set = set(genes)
    hits_by_pathway = []
    gene_index: Dict[str, List[str]] = {g: [] for g in genes}
    for pid, pw in sorted(_PATHWAYS.items()):
        hits = sorted(gene_set & pw["genes"])
        for h in hits:
            gene_index[h].append(pid)
        if hits:
            hits_by_pathway.append({
                "pathway_id": pid,
                "name": pw["name"],
                "n_hits": len(hits),
                "pathway_size": len(pw["genes"]),
                "coverage_pct": round(100.0 * len(hits) / len(pw["genes"]), 1),
                "hit_genes": hits,
            })
    hits_by_pathway.sort(key=lambda r: (-r["n_hits"], r["pathway_id"]))
    mapped = [g for g in genes if gene_index[g]]
    return {
        "n_input_genes": len(genes),
        "n_mapped_genes": len(mapped),
        "n_unmapped_genes": len(genes) - len(mapped),
        "unmapped_genes": [g for g in genes if not gene_index[g]],
        "pathways_with_hits": hits_by_pathway,
        "gene_to_pathways": {g: gene_index[g] for g in genes if gene_index[g]},
        "database_size": len(_PATHWAYS),
        "units": "coverage_pct = hit genes / pathway member genes x 100",
    }


@mcp.tool
@return_as_dict
def pathway_activity(
    pathway_id: str, gene_list: List[str], score_min: float = -3.0, score_max: float = 3.0
) -> Dict[str, Any]:
    """Score pathway activity from member gene z-scores.

    Member z-scores (standard deviations from the pathway baseline expression)
    are seeded per gene, clamped to [score_min, score_max], and summarized by
    their mean and SD. The pathway-level statistic is mean / (SD / sqrt(n)) —
    a one-sample z-test of the member scores — with activity called when
    |z| > 1.96 (activated for positive, repressed for negative deviation).

    Args:
        pathway_id: Pathway identifier, e.g. "map04110" (case-insensitive).
        gene_list: Query gene symbols; the scored set is their intersection with
            the pathway membership (full membership if the intersection is empty).
        score_min: Lower clamp for per-gene z-scores (default -3.0).
        score_max: Upper clamp for per-gene z-scores (default 3.0).

    Returns:
        Dict with per-gene z-scores, pathway mean/SD, pathway z statistic and activity call.
    """
    pw = _pathway(pathway_id)
    if pw is None:
        return {"error": f"unknown pathway id: {pathway_id}"}
    pid = pathway_id.strip().lower()
    if score_min >= score_max:
        return {"error": "score_min must be smaller than score_max"}

    genes = list(dict.fromkeys(g.strip().upper() for g in gene_list if g and g.strip()))
    scored = [g for g in genes if g in pw["genes"]]
    membership_note = "queried genes found in pathway"
    if not scored:
        scored = sorted(pw["genes"])
        membership_note = "no queried gene is a member; scored full pathway membership"

    rng = random.Random(_seed("pathway-activity", pid, tuple(scored)))
    scores = {g: max(score_min, min(score_max, rng.gauss(0.0, 1.0))) for g in scored}
    n = len(scored)
    mean = sum(scores.values()) / n
    sd = math.sqrt(sum((v - mean) ** 2 for v in scores.values()) / (n - 1)) if n > 1 else 0.0
    se = sd / math.sqrt(n)
    z_pathway = mean / se if se > 0 else 0.0
    if abs(z_pathway) > 1.96:
        call = "activated" if z_pathway > 0 else "repressed"
    else:
        call = "baseline"
    return {
        "pathway_id": pid,
        "name": pw["name"],
        "membership_source": membership_note,
        "n_scored_genes": n,
        "gene_scores": [{"gene": g, "z_score": round(scores[g], 3)} for g in scored],
        "mean_z": round(mean, 4),
        "sd_z": round(sd, 4),
        "standard_error": round(se, 4),
        "pathway_z_score": round(z_pathway, 3),
        "activity_call": call,
        "decision_rule": "|pathway z| > 1.96 (one-sample z-test of member scores)",
        "units": "z-scores (standard deviations from pathway baseline)",
        "warnings": ["fewer than 5 genes scored; activity estimate is unstable"] if n < 5 else [],
    }


@mcp.tool
def pathway_report(pathway_id: str) -> str:
    """Render a formatted text report for a pathway.

    The report lists the pathway identifier and name, all member genes, the
    membership size, and cross-links to connected pathways in the
    "mapXXXXX -> mapYYYYY" style used by the database.

    Args:
        pathway_id: Pathway identifier, e.g. "map00010" (case-insensitive).

    Returns:
        Multi-line text report.
    """
    pw = _pathway(pathway_id)
    if pw is None:
        available = ", ".join(sorted(_PATHWAYS))
        return f"Pathway '{pathway_id}' not found. Available pathways: {available}"
    pid = pathway_id.strip().lower()
    members = sorted(pw["genes"])
    lines = [
        f"Pathway Report: {pid} - {pw['name']}",
        "=" * (16 + len(pid) + len(pw["name"])),
        f"Member genes ({len(members)}):",
    ]
    for i in range(0, len(members), 6):
        lines.append("  " + ", ".join(members[i:i + 6]))
    links = _CROSSLINKS.get(pid, [])
    lines.append("Cross-links:")
    if links:
        for link in links:
            lines.append(f"  {pid} -> {link} ({_PATHWAYS[link]['name']})")
    else:
        lines.append("  none")
    lines.append("Coverage and activity statistics are available via map_genes_to_pathways / pathway_activity.")
    return "\n".join(lines)


print("Starting Pathway Mapper MCP server with streamable-http transport...")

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
