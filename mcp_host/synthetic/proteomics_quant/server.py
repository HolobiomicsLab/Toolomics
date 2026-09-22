#!/usr/bin/env python3

"""
Proteomics Quantification MCP Server

Label-free quantification (LFQ) utilities for mass-spectrometry proteomics:
intensity matrices with replicate CVs, left-censored Gaussian imputation of
missing values, differential abundance testing in log2 intensity space with
Benjamini-Hochberg correction, and peptide sequence coverage computation.

Author: Toolomics - Proteomics Quantification Tool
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
Proteomics Quantification MCP Server provides tools for LC-MS/MS label-free
quantification workflows. It builds log2 LFQ intensity matrices in the 2^20-2^30
range with per-replicate coefficients of variation, imputes missing values from a
Perseus-style down-shifted Gaussian, performs Welch t-tests on log2 intensities
with Benjamini-Hochberg FDR control, and computes sequence coverage from peptide
spans via interval union.
"""

mcp = FastMCP(
    name="Proteomics Quantification MCP",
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


@mcp.tool
@return_as_dict
def quantify_lfq(protein_list: List[str], n_replicates: int = 3) -> Dict[str, Any]:
    """Build a label-free quantification (LFQ) intensity matrix for a protein list.

    log2 LFQ intensities are modeled in the 20-30 log2 range (linear 2^20-2^30,
    the typical Orbitrap LFQ dynamic range) with per-protein abundance and
    0.2-0.4 log2 technical/biological spread across replicates. Replicate CV% is
    computed on linear intensities as SD / mean x 100.

    Args:
        protein_list: UniProt accessions or gene symbols; duplicates collapsed in order.
        n_replicates: Replicate measurements per protein (2-10, default 3).

    Returns:
        Dict with the intensity matrix (log2 and linear), per-protein CV and group summary.
    """
    proteins = list(dict.fromkeys(p.strip() for p in protein_list if p and p.strip()))
    if not proteins:
        return {"error": "protein_list is empty after cleaning"}
    if len(proteins) > 200:
        return {"error": "protein_list too long; maximum 200 proteins per call"}
    if not 2 <= n_replicates <= 10:
        return {"error": "n_replicates must be between 2 and 10"}

    matrix, cvs = [], []
    for p in proteins:
        rng = random.Random(_seed("lfq", p, n_replicates))
        mu = rng.uniform(20.0, 30.0)
        sigma = rng.uniform(0.2, 0.4)
        logs = [rng.gauss(mu, sigma) for _ in range(n_replicates)]
        lin = [2.0 ** v for v in logs]
        mean = sum(lin) / n_replicates
        sd = math.sqrt(sum((v - mean) ** 2 for v in lin) / (n_replicates - 1))
        cv = 100.0 * sd / mean if mean > 0 else 0.0
        cvs.append(cv)
        matrix.append({
            "protein": p,
            "log2_intensity": [round(v, 3) for v in logs],
            "linear_intensity": [round(v, 1) for v in lin],
            "mean_log2": round(sum(logs) / n_replicates, 3),
            "cv_pct": round(cv, 2),
        })
    cvs_sorted = sorted(cvs)
    mid = len(cvs_sorted) // 2
    median_cv = (cvs_sorted[mid] if len(cvs_sorted) % 2 else (cvs_sorted[mid - 1] + cvs_sorted[mid]) / 2)
    return {
        "n_proteins": len(matrix),
        "n_replicates": n_replicates,
        "matrix": matrix,
        "units": {"log2_intensity": "log2 LFQ intensity", "linear_intensity": "LFQ intensity (arbitrary units)"},
        "median_cv_pct": round(median_cv, 2),
        "max_cv_pct": round(max(cvs), 2),
        "missing_values": "none (complete matrix)",
        "warnings": ["proteins with CV > 20% should be treated cautiously"] if max(cvs) > 20 else [],
    }


@mcp.tool
@return_as_dict
def impute_missing(values: List[float], width_factor: float = 1.8) -> Dict[str, Any]:
    """Impute missing values by left-censored Gaussian imputation (Perseus-style).

    Entries <= 0 or NaN are treated as missing (left-censored, e.g. below detection
    limit). The imputation distribution is a Gaussian centered width_factor x SD
    below the observed mean with a narrowed SD of 0.3 x observed SD; draws are
    seeded from the observed statistics so imputed values are reproducible.

    Args:
        values: log2 intensity vector; entries <= 0 or NaN mark missing values.
        width_factor: Down-shift of the imputation mean in units of observed SD (default 1.8).

    Returns:
        Dict with the imputed vector, imputed indices, percent imputed and model parameters.
    """
    if len(values) < 3:
        return {"error": "values must contain at least 3 entries"}
    vals = [float(v) for v in values]
    observed = [v for v in vals if not math.isnan(v) and v > 0]
    if len(observed) < 3:
        return {"error": "need at least 3 observed (non-missing) values"}
    mu = sum(observed) / len(observed)
    sd = math.sqrt(sum((v - mu) ** 2 for v in observed) / (len(observed) - 1))
    if sd <= 0:
        return {"error": "observed values are constant; cannot estimate imputation spread"}

    rng = random.Random(_seed("impute", len(vals), round(mu, 4), round(sd, 4), width_factor))
    imp_mean = mu - width_factor * sd
    imp_sd = max(0.3 * sd, 1e-6)
    imputed, idx = [], []
    for i, v in enumerate(vals):
        if math.isnan(v) or v <= 0:
            imputed.append(round(rng.gauss(imp_mean, imp_sd), 4))
            idx.append(i)
        else:
            imputed.append(round(v, 4))
    pct = 100.0 * len(idx) / len(vals)
    return {
        "n_values": len(vals),
        "n_imputed": len(idx),
        "percent_imputed": round(pct, 1),
        "imputed_indices": idx,
        "imputed_values": imputed,
        "imputation": {
            "model": "Gaussian down-shifted (left-censored MNAR)",
            "downshift_sd": width_factor,
            "narrowed_sd": 0.3,
            "observed_mean_log2": round(mu, 3),
            "observed_sd_log2": round(sd, 3),
            "imputation_mean_log2": round(imp_mean, 3),
            "imputation_sd_log2": round(imp_sd, 3),
        },
        "warnings": [f"{pct:.1f}% of values imputed; interpret downstream statistics with care"] if pct > 20 else [],
    }


@mcp.tool
@return_as_dict
def differential_abundance(
    protein_list: List[str], n_replicates: int = 3, fdr_cutoff: float = 0.05
) -> Dict[str, Any]:
    """Test proteins for differential abundance between two conditions.

    Per protein, log2 LFQ intensities (20-30 range) are modeled for both
    conditions with a seeded log2 difference and 0.15-0.35 log2 replicate spread.
    Welch's two-sample t-test is computed on the log2 replicate values and
    p-values are adjusted across proteins with Benjamini-Hochberg.

    Args:
        protein_list: UniProt accessions or gene symbols; duplicates collapsed in order.
        n_replicates: Replicates per condition (2-10, default 3).
        fdr_cutoff: Benjamini-Hochberg FDR threshold for the significance call (default 0.05).

    Returns:
        Dict with the per-protein results table, up/down/ns counts and method metadata.
    """
    proteins = list(dict.fromkeys(p.strip() for p in protein_list if p and p.strip()))
    if not proteins:
        return {"error": "protein_list is empty after cleaning"}
    if len(proteins) > 200:
        return {"error": "protein_list too long; maximum 200 proteins per call"}
    if not 2 <= n_replicates <= 10:
        return {"error": "n_replicates must be between 2 and 10"}

    profiles = []
    for p in proteins:
        rng = random.Random(_seed("proteomics-da", p, n_replicates))
        mu_a = rng.uniform(20.0, 30.0)
        delta = max(-1.5, min(1.5, rng.gauss(0.0, 0.8)))  # true log2 difference
        sigma = rng.uniform(0.15, 0.35)
        cond_a = [rng.gauss(mu_a, sigma) for _ in range(n_replicates)]
        cond_b = [rng.gauss(mu_a + delta, sigma) for _ in range(n_replicates)]
        t, pv = _welch_t(cond_a, cond_b)
        profiles.append({
            "protein": p,
            "mean_log2_condition_a": round(sum(cond_a) / n_replicates, 3),
            "mean_log2_condition_b": round(sum(cond_b) / n_replicates, 3),
            "log2fc": round(sum(cond_b) / n_replicates - sum(cond_a) / n_replicates, 4),
            "t_statistic": round(t, 3),
            "p_value": pv,
            "replicates_a": [round(v, 3) for v in cond_a],
            "replicates_b": [round(v, 3) for v in cond_b],
        })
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
            "protein": pr["protein"],
            "mean_log2_condition_a": pr["mean_log2_condition_a"],
            "mean_log2_condition_b": pr["mean_log2_condition_b"],
            "log2fc": pr["log2fc"],
            "t_statistic": pr["t_statistic"],
            "p_value": round(pr["p_value"], 6),
            "padj": round(q, 6),
            "call": call,
        })
    return {
        "n_proteins": len(table),
        "n_up": calls["up"],
        "n_down": calls["down"],
        "n_not_significant": calls["ns"],
        "results": table,
        "units": {"intensities": "log2 LFQ intensity", "log2fc": "log2 ratio condition B / condition A"},
        "method": {
            "test": "Welch two-sample t-test on log2 LFQ intensities",
            "p_value": "two-sided, normal approximation via erfc",
            "multiple_testing": "Benjamini-Hochberg FDR",
            "fdr_cutoff": fdr_cutoff,
            "n_replicates": n_replicates,
        },
    }


@mcp.tool
@return_as_dict
def peptide_coverage(protein_length: int, n_peptides: int) -> Dict[str, Any]:
    """Compute protein sequence coverage from a set of identified peptide spans.

    Peptide start positions and lengths (7-25 residues, typical tryptic range)
    are seeded from the inputs. Coverage is the percentage of residues covered by
    the union of the peptide intervals, computed by merging overlapping spans.

    Args:
        protein_length: Protein length in residues (50-5000).
        n_peptides: Number of identified peptides (1-100).

    Returns:
        Dict with peptide spans, union coverage % and summary statistics.
    """
    if not 50 <= protein_length <= 5000:
        return {"error": "protein_length must be between 50 and 5000 residues"}
    if not 1 <= n_peptides <= 100:
        return {"error": "n_peptides must be between 1 and 100"}

    rng = random.Random(_seed("peptides", protein_length, n_peptides))
    peptides = []
    for _ in range(n_peptides):
        length = min(rng.randint(7, 25), protein_length)
        start = rng.randint(1, protein_length - length + 1)
        peptides.append({"start": start, "end": start + length - 1, "length": length})
    peptides.sort(key=lambda p: (p["start"], p["end"]))

    merged = []
    for p in peptides:
        if merged and p["start"] <= merged[-1][1] + 1:
            merged[-1][1] = max(merged[-1][1], p["end"])
        else:
            merged.append([p["start"], p["end"]])
    covered = sum(end - start + 1 for start, end in merged)
    coverage_pct = 100.0 * covered / protein_length
    return {
        "protein_length_residues": protein_length,
        "n_peptides": n_peptides,
        "peptides": peptides,
        "covered_residues": covered,
        "coverage_pct": round(coverage_pct, 2),
        "n_merged_segments": len(merged),
        "mean_peptide_length_residues": round(sum(p["length"] for p in peptides) / n_peptides, 1),
        "method": "sequence coverage = |union of peptide intervals| / protein_length x 100",
        "warnings": ["coverage below 30%; consider deeper gradient or additional protease"] if coverage_pct < 30 else [],
    }


print("Starting Proteomics Quantification MCP server with streamable-http transport...")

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
