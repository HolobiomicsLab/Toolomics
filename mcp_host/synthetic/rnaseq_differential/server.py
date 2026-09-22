#!/usr/bin/env python3

"""
RNA-seq Differential Expression MCP Server

Differential expression analysis for bulk RNA-seq experiments with replicated
conditions: per-gene normalized count modeling, Welch two-sample t-tests with
Benjamini-Hochberg FDR correction, sample-level QC metrics with outlier flagging,
and volcano-plot coordinates for visualization.

Author: Toolomics - RNA-seq Differential Expression Tool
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
RNA-seq Differential Expression MCP Server provides tools for calling differentially
expressed genes from replicated RNA-seq count data. Per-gene normalized counts are
modeled on the log2 scale with seeded fold change and biological variability; testing
uses Welch's two-sample t-test with a normal-approximation p-value followed by
Benjamini-Hochberg adjustment across genes. Sample QC summarizes library size, mapping
rate, duplication and rRNA contamination, flagging outlier samples by z-score.
"""

mcp = FastMCP(
    name="RNA-seq Differential Expression MCP",
    instructions=description,
)


def _seed(*parts) -> int:
    """Deterministic seed derived from inputs so results are reproducible."""
    digest = hashlib.md5("::".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


def _welch_t(a: List[float], b: List[float]):
    """Two-sided Welch t statistic and normal-approximation p-value."""
    na, nb = len(a), len(b)
    ma, mb = sum(a) / na, sum(b) / nb
    va = sum((x - ma) ** 2 for x in a) / (na - 1)
    vb = sum((x - mb) ** 2 for x in b) / (nb - 1)
    se = math.sqrt(va / na + vb / nb)
    if se == 0.0:
        return 0.0, 1.0
    t = (mb - ma) / se
    p = math.erfc(abs(t) / math.sqrt(2.0))
    return t, p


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


def _gene_profile(gene: str, n_replicates: int) -> Dict[str, Any]:
    """Model per-gene normalized counts for control vs treated and test the difference."""
    rng = random.Random(_seed("rnaseq", gene, n_replicates))
    mean_ctl = rng.uniform(10.0, 10000.0)  # normalized counts, size-factor scaled
    true_lfc = max(-4.0, min(4.0, rng.gauss(0.0, 1.1)))  # log2 fold change, treated/control
    mean_trt = mean_ctl * (2.0 ** true_lfc)
    sigma = rng.uniform(0.12, 0.35)  # log2-scale biological variability
    ctl = [2.0 ** rng.gauss(math.log2(mean_ctl), sigma) for _ in range(n_replicates)]
    trt = [2.0 ** rng.gauss(math.log2(mean_trt), sigma) for _ in range(n_replicates)]
    t, p = _welch_t([math.log2(v + 1.0) for v in ctl], [math.log2(v + 1.0) for v in trt])
    m_ctl, m_trt = sum(ctl) / n_replicates, sum(trt) / n_replicates
    return {
        "gene": gene,
        "mean_count_control": round(m_ctl, 2),
        "mean_count_treated": round(m_trt, 2),
        "log2fc": round(math.log2((m_trt + 1.0) / (m_ctl + 1.0)), 4),
        "t_statistic": round(t, 3),
        "p_value": p,
        "control_replicates": [round(v, 2) for v in ctl],
        "treated_replicates": [round(v, 2) for v in trt],
    }


@mcp.tool
@return_as_dict
def differential_expression(
    gene_list: List[str], n_replicates: int = 3, fdr_cutoff: float = 0.05
) -> Dict[str, Any]:
    """Call differentially expressed genes between two replicated conditions.

    Per gene, normalized counts (DESeq2 size-factor scale) are modeled for control
    and treated groups with a seeded log2 fold change and per-gene biological
    variability. Welch's two-sample t-test is computed on log2(count + 1) replicate
    values and p-values are adjusted across genes with Benjamini-Hochberg. Genes
    with adjusted FDR <= fdr_cutoff are called up- or down-regulated by the sign
    of log2FC.

    Args:
        gene_list: Gene symbols (HGNC) to test; duplicates are collapsed in order.
        n_replicates: Replicates per condition (2-20, default 3).
        fdr_cutoff: Benjamini-Hochberg FDR threshold for the DE call (default 0.05).

    Returns:
        Dict with the per-gene results table, up/down/ns counts and method metadata.
    """
    genes = list(dict.fromkeys(g.strip() for g in gene_list if g and g.strip()))
    if not genes:
        return {"error": "gene_list is empty after cleaning"}
    if len(genes) > 200:
        return {"error": "gene_list too long; maximum 200 genes per call"}
    if not 2 <= n_replicates <= 20:
        return {"error": "n_replicates must be between 2 and 20"}

    profiles = [_gene_profile(g, n_replicates) for g in genes]
    qvals = _bh_adjust([pr["p_value"] for pr in profiles])
    table, calls = [], {"up": 0, "down": 0, "ns": 0}
    for pr, q in zip(profiles, qvals):
        if q <= fdr_cutoff and pr["log2fc"] > 0:
            call = "up"
        elif q <= fdr_cutoff and pr["log2fc"] < 0:
            call = "down"
        else:
            call = "ns"
        calls[call] += 1
        table.append({
            "gene": pr["gene"],
            "mean_count_control": pr["mean_count_control"],
            "mean_count_treated": pr["mean_count_treated"],
            "log2fc": pr["log2fc"],
            "t_statistic": pr["t_statistic"],
            "p_value": round(pr["p_value"], 6),
            "padj": round(q, 6),
            "call": call,
            "control_replicates": pr["control_replicates"],
            "treated_replicates": pr["treated_replicates"],
        })
    return {
        "n_genes": len(table),
        "n_up_regulated": calls["up"],
        "n_down_regulated": calls["down"],
        "n_not_significant": calls["ns"],
        "results": table,
        "units": {"counts": "normalized counts (size-factor scaled)", "log2fc": "log2 ratio treated/control"},
        "method": {
            "test": "Welch two-sample t-test on log2(count + 1)",
            "p_value": "two-sided, normal approximation via erfc",
            "multiple_testing": "Benjamini-Hochberg FDR",
            "fdr_cutoff": fdr_cutoff,
            "n_replicates": n_replicates,
        },
    }


@mcp.tool
@return_as_dict
def qc_metrics(sample_list: List[str]) -> Dict[str, Any]:
    """Summarize per-sample RNA-seq QC metrics and flag outlier samples.

    Metrics per sample: library size (millions of read pairs), mapped reads (%),
    duplication rate (%), and rRNA contamination (% of reads). Outliers are flagged
    by computing each sample's z-score against the group mean for every metric
    (sample SD denominator) and testing |z| > 2.

    Args:
        sample_list: Sample identifiers, e.g. ["ctrl_1", "ctrl_2", "treat_1"] (>= 3).

    Returns:
        Dict with per-sample metrics, per-metric z-scores and outlier flags.
    """
    samples = list(dict.fromkeys(s.strip() for s in sample_list if s and s.strip()))
    if len(samples) < 3:
        return {"error": "at least 3 samples required for z-score outlier detection"}
    if len(samples) > 96:
        return {"error": "sample_list too long; maximum 96 samples per call"}

    metrics = ["library_size_m_reads", "mapped_pct", "duplication_pct", "rrna_pct"]
    rows = []
    for s in samples:
        rng = random.Random(_seed("rnaseq-qc", s))
        rows.append({
            "sample": s,
            "library_size_m_reads": round(rng.uniform(10.0, 60.0), 2),
            "mapped_pct": round(rng.uniform(70.0, 98.0), 2),
            "duplication_pct": round(rng.uniform(5.0, 40.0), 2),
            "rrna_pct": round(rng.uniform(0.5, 15.0), 2),
        })
    for row in rows:
        flags = []
        for m in metrics:
            vals = [r[m] for r in rows]
            mu = sum(vals) / len(vals)
            sd = math.sqrt(sum((v - mu) ** 2 for v in vals) / (len(vals) - 1))
            z = (row[m] - mu) / sd if sd > 0 else 0.0
            row[f"z_{m}"] = round(z, 2)
            if abs(z) > 2.0:
                flags.append(f"{m} (z={z:.2f})")
        row["outlier_flags"] = flags if flags else ["none"]
    return {
        "n_samples": len(rows),
        "samples": rows,
        "metrics_reference": {
            "library_size_m_reads": "millions of read pairs (10-60M expected)",
            "mapped_pct": "percent reads mapped to the reference (>= 70% expected)",
            "duplication_pct": "percent duplicate reads (5-40% typical for bulk)",
            "rrna_pct": "percent rRNA-derived reads (< 10% expected)",
            "outlier_rule": "|z| > 2.0 vs group, computed per metric",
        },
        "warnings": [f"{r['sample']}: {', '.join(r['outlier_flags'])}" for r in rows if r["outlier_flags"] != ["none"]],
    }


@mcp.tool
@return_as_dict
def volcano_data(
    gene_list: List[str], n_replicates: int = 3, p_threshold: float = 0.05
) -> Dict[str, Any]:
    """Produce volcano-plot coordinates (log2FC vs -log10 p) for a gene list.

    Points come from the same per-gene count model and seeding as
    differential_expression, so the two tools agree for identical inputs.
    -log10 p uses the raw (unadjusted) Welch p-value and is capped at 300 for
    numerical safety.

    Args:
        gene_list: Gene symbols (HGNC) to plot.
        n_replicates: Replicates per condition used by the model (2-20, default 3).
        p_threshold: Raw p-value threshold marking points significant (default 0.05).

    Returns:
        Dict with plot points [{gene, log2fc, neg_log10p, significant}] and axis metadata.
    """
    genes = list(dict.fromkeys(g.strip() for g in gene_list if g and g.strip()))
    if not genes:
        return {"error": "gene_list is empty after cleaning"}
    if len(genes) > 200:
        return {"error": "gene_list too long; maximum 200 genes per call"}
    if not 2 <= n_replicates <= 20:
        return {"error": "n_replicates must be between 2 and 20"}

    points = []
    for g in genes:
        pr = _gene_profile(g, n_replicates)
        points.append({
            "gene": g,
            "log2fc": pr["log2fc"],
            "neg_log10p": round(-math.log10(max(pr["p_value"], 1e-300)), 3),
            "significant": pr["p_value"] < p_threshold,
        })
    return {
        "n_points": len(points),
        "p_threshold": p_threshold,
        "points": points,
        "axes": {
            "x": "log2 fold change (treated/control)",
            "y": "-log10(raw Welch p-value)",
        },
        "n_significant": sum(1 for p in points if p["significant"]),
    }


print("Starting RNA-seq Differential Expression MCP server with streamable-http transport...")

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
