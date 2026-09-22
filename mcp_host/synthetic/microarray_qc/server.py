#!/usr/bin/env python3

"""
Microarray QC MCP Server

Quality control for gene-expression microarrays: per-sample intensity
distributions with background/signal/SNR statistics, relative log expression
(RLE) summaries for array comparability, and RNA degradation assessment from
5'-to-3' probe intensity slopes.

Author: Toolomics - Microarray QC Tool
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
Microarray QC MCP Server provides tools for expression array quality control.
It summarizes per-sample probe intensity distributions (background, signal,
signal-to-noise ratio, percent present) with means, medians and SDs computed
from the probe-level values, evaluates array comparability via relative log
expression (RLE) medians against the study median profile, and estimates RNA
integrity from the 5'-to-3' probe intensity slope.
"""

mcp = FastMCP(
    name="Microarray QC MCP",
    instructions=description,
)


def _seed(*parts) -> int:
    """Deterministic seed derived from inputs so results are reproducible."""
    digest = hashlib.md5("::".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


def _median(xs: List[float]) -> float:
    s = sorted(xs)
    mid = len(s) // 2
    return s[mid] if len(s) % 2 else (s[mid - 1] + s[mid]) / 2


def _mean_sd(xs: List[float]):
    n = len(xs)
    mean = sum(xs) / n
    sd = math.sqrt(sum((v - mean) ** 2 for v in xs) / (n - 1)) if n > 1 else 0.0
    return mean, sd


@mcp.tool
@return_as_dict
def array_metrics(sample_list: List[str]) -> Dict[str, Any]:
    """Summarize per-sample microarray intensity distributions.

    For each sample, 250 probe-level intensities are drawn from a seeded
    distribution: background (40-120 RFU mean, 5-15 RFU SD) and signal
    (800-6000 RFU mean, 15-30% CV). Mean, median and SD of each distribution
    are computed from the probe values; SNR = (signal mean - background mean) /
    background SD and percent-present = probes with signal > background + 3 SD.

    Args:
        sample_list: Array/sample identifiers, e.g. ["array01", "array02"] (1-48).

    Returns:
        Dict with per-sample background/signal/SNR statistics and group-level flags.
    """
    samples = list(dict.fromkeys(s.strip() for s in sample_list if s and s.strip()))
    if not samples:
        return {"error": "sample_list is empty after cleaning"}
    if len(samples) > 48:
        return {"error": "sample_list too long; maximum 48 samples per call"}

    n_probes = 250
    rows = []
    for s in samples:
        rng = random.Random(_seed("array", s))
        bg_mu, bg_sd = rng.uniform(40.0, 120.0), rng.uniform(5.0, 15.0)
        sig_mu = rng.uniform(800.0, 6000.0)
        sig_sd = sig_mu * rng.uniform(0.15, 0.30)
        bg = [max(0.0, rng.gauss(bg_mu, bg_sd)) for _ in range(n_probes)]
        sig = [max(0.0, rng.gauss(sig_mu, sig_sd)) for _ in range(n_probes)]
        bg_mean, bg_sd_hat = _mean_sd(bg)
        sig_mean, sig_sd_hat = _mean_sd(sig)
        present = sum(1 for b, v in zip(bg, sig) if v > b + 3.0 * bg_sd_hat)
        rows.append({
            "sample": s,
            "n_probes": n_probes,
            "background_mean_rfu": round(bg_mean, 1),
            "background_median_rfu": round(_median(bg), 1),
            "background_sd_rfu": round(bg_sd_hat, 1),
            "signal_mean_rfu": round(sig_mean, 1),
            "signal_median_rfu": round(_median(sig), 1),
            "signal_sd_rfu": round(sig_sd_hat, 1),
            "snr": round((sig_mean - bg_mean) / bg_sd_hat, 2),
            "percent_present": round(100.0 * present / n_probes, 1),
        })
    snrs = [r["snr"] for r in rows]
    return {
        "n_samples": len(rows),
        "samples": rows,
        "group_median_snr": round(_median(snrs), 2),
        "reference_ranges": {
            "snr": "signal-to-noise ratio; arrays below 10 warrant visual inspection",
            "percent_present": "probes above background + 3 SD; > 40% expected for good-quality RNA",
            "units": "RFU = raw fluorescence units",
        },
        "warnings": [
            f"{r['sample']}: SNR {r['snr']} below 10" for r in rows if r["snr"] < 10
        ],
    }


@mcp.tool
@return_as_dict
def rle_summary(intensity_matrix_rows: List[List[float]]) -> Dict[str, Any]:
    """Relative log expression (RLE) diagnostic per array.

    Each input row is one probe(set) with its log2 intensities across arrays
    (columns = arrays, aligned). The study-wide median is computed per probe,
    deviations from that median are accumulated per array, and the RLE value of
    an array is the median deviation (IQR as spread). Arrays with |median RLE|
    > 0.1 deviate systematically and are flagged.

    Args:
        intensity_matrix_rows: Log2 intensity rows; row i = probe i across all arrays (>= 2 rows, >= 2 columns).

    Returns:
        Dict with per-array RLE median/IQR, pass/fail flags and the criterion used.
    """
    rows = intensity_matrix_rows
    if len(rows) < 2:
        return {"error": "intensity_matrix_rows must contain at least 2 probe rows"}
    n_arrays = len(rows[0])
    if n_arrays < 2:
        return {"error": "each probe row must contain at least 2 array columns"}
    if len(rows) > 5000:
        return {"error": "intensity_matrix_rows too long; maximum 5000 probes per call"}
    if any(len(r) != n_arrays for r in rows):
        return {"error": "all probe rows must have the same number of array columns"}

    row_medians = [_median([float(v) for v in r]) for r in rows]
    arrays = []
    for j in range(n_arrays):
        deviations = [float(rows[i][j]) - row_medians[i] for i in range(len(rows))]
        med, iqr_vals = _median(deviations), sorted(deviations)
        q1 = iqr_vals[len(iqr_vals) // 4]
        q3 = iqr_vals[(3 * len(iqr_vals)) // 4]
        arrays.append({
            "array_index": j,
            "rle_median": round(med, 4),
            "rle_iqr": round(q3 - q1, 4),
            "status": "pass" if abs(med) <= 0.1 else "fail",
        })
    failed = [a["array_index"] for a in arrays if a["status"] == "fail"]
    return {
        "n_probes": len(rows),
        "n_arrays": n_arrays,
        "arrays": arrays,
        "criterion": "|median RLE| <= 0.1 (log2 scale) passes",
        "interpretation": "RLE medians near 0 indicate arrays comparable to the study median profile",
        "units": "log2 intensity deviations",
        "warnings": [f"array {i} failed the RLE criterion; inspect spatial plots and consider exclusion" for i in failed],
    }


@mcp.tool
@return_as_dict
def rna_degradation_slope(probe_means_5_to_3: List[float]) -> Dict[str, Any]:
    """Estimate RNA degradation from 5'-to-3' probe mean intensities.

    A least-squares line is fitted to the probe means (ordered 5' to 3') versus
    their position along the transcript. A positive slope indicates 3' bias, the
    classical signature of degraded RNA on expression arrays. Verdicts:
    |slope| < 0.005 intact; 0.005-0.02 mild 3' bias; > 0.02 significant degradation.

    Args:
        probe_means_5_to_3: Mean log2 probe intensities ordered from the 5' end to the 3' end (>= 4 probes).

    Returns:
        Dict with slope, intercept, R^2 and a degradation verdict.
    """
    ys = [float(v) for v in probe_means_5_to_3]
    if len(ys) < 4:
        return {"error": "at least 4 probe means are required for a slope estimate"}

    xs = list(range(1, len(ys) + 1))
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
    intercept = my - slope * mx
    ss_res = sum((y - (slope * x + intercept)) ** 2 for x, y in zip(xs, ys))
    ss_tot = sum((y - my) ** 2 for y in ys)
    r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else 1.0

    if abs(slope) < 0.005:
        verdict = "intact"
    elif abs(slope) <= 0.02:
        verdict = "mild_3_prime_bias"
    else:
        verdict = "significant_degradation"
    return {
        "n_probes": n,
        "slope_log2_per_probe": round(slope, 5),
        "intercept_log2": round(intercept, 4),
        "r_squared": round(r2, 4),
        "total_5_to_3_drop_log2": round(slope * (n - 1), 4),
        "verdict": verdict,
        "verdict_scale": {
            "intact": "|slope| < 0.005",
            "mild_3_prime_bias": "0.005 <= |slope| <= 0.02",
            "significant_degradation": "|slope| > 0.02",
        },
        "method": "least-squares fit of probe means vs 5'-to-3' position",
        "units": "log2 intensity per probe position",
        "warnings": ["3' bias detected; consider re-extracting RNA or using 3'-biased arrays"] if verdict != "intact" else [],
    }


print("Starting Microarray QC MCP server with streamable-http transport...")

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
