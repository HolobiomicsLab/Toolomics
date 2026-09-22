#!/usr/bin/env python3

"""
Flow Cytometry MCP Server

Flow cytometry analysis utilities: fluorescence event distribution summaries with
positivity thresholds derived from the negative mode, quadrant gate resolution
from marker-positive marginals with a phi correlation, single-stain spillover
(compensation) matrices, and spectral compensation of event vectors via matrix
inversion.

Author: Toolomics - Flow Cytometry Tool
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
Flow Cytometry MCP Server provides tools for analyzing flow cytometry data. It
summarizes fluorescence distributions per marker with medians, robust SDs and
percent-positive computed against a negative-mode threshold, resolves 2x2
quadrant gates from marginal positive fractions with a seeded phi correlation,
builds single-stain spillover matrices for 2-12 channel panels, and applies
compensation to measured event vectors by Gauss-Jordan matrix inversion.
"""

mcp = FastMCP(
    name="Flow Cytometry MCP",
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


@mcp.tool
@return_as_dict
def generate_events(
    marker_list: List[str], n_events: int = 10000, seed_label: str = "sample"
) -> Dict[str, Any]:
    """Summarize fluorescence event distributions per marker.

    For each marker a bimodal log10-fluorescence distribution is modeled: a
    negative (unstained) mode near 10^2.2-10^3.2 plus a positive subpopulation
    displaced by 0.8-1.5 decades carrying 15-85% of events. The positivity
    threshold is set at negative mode + 2.5 x negative SD (log10 units).
    Summary statistics are computed from up to 2000 seeded event draws.

    Args:
        marker_list: Marker names, e.g. ["CD3", "CD4", "CD8a", "CD19"] (1-20 markers).
        n_events: Total events acquired per tube (informational; default 10000).
        seed_label: Sample label folded into the deterministic seed.

    Returns:
        Dict with per-marker statistics (median fluorescence, robust SD, % positive) and thresholds.
    """
    markers = list(dict.fromkeys(m.strip() for m in marker_list if m and m.strip()))
    if not markers:
        return {"error": "marker_list is empty after cleaning"}
    if len(markers) > 20:
        return {"error": "marker_list too long; maximum 20 markers per call"}
    if not 100 <= n_events <= 5_000_000:
        return {"error": "n_events must be between 100 and 5000000"}

    rows = []
    for m in markers:
        rng = random.Random(_seed("flow", seed_label, m))
        neg_mode = rng.uniform(2.2, 3.2)
        neg_sd = rng.uniform(0.25, 0.45)
        pos_mode = neg_mode + rng.uniform(0.8, 1.5)
        pos_sd = rng.uniform(0.30, 0.55)
        pos_frac = rng.uniform(0.15, 0.85)
        threshold = neg_mode + 2.5 * neg_sd
        draws = [
            rng.gauss(pos_mode, pos_sd) if rng.random() < pos_frac else rng.gauss(neg_mode, neg_sd)
            for _ in range(2000)
        ]
        positive = [d for d in draws if d > threshold]
        med = _median(draws)
        rsd = 1.4826 * _median([abs(d - med) for d in draws])  # MAD-based robust SD, log10
        rows.append({
            "marker": m,
            "n_events_requested": n_events,
            "n_events_analyzed": len(draws),
            "median_fluorescence": round(10 ** med, 1),
            "robust_sd_log10": round(rsd, 4),
            "percent_positive": round(100.0 * len(positive) / len(draws), 2),
            "positivity_threshold": round(10 ** threshold, 1),
            "threshold_definition": "10^(negative mode + 2.5 x negative SD), log10 units",
        })
    return {
        "sample": seed_label,
        "n_markers": len(rows),
        "markers": rows,
        "units": "fluorescence intensity (arbitrary units); spread in log10 decades",
        "method": "per-marker bimodal log10-Gaussian model; statistics from 2000 event draws",
    }


@mcp.tool
@return_as_dict
def quadrant_gating(
    parent_fraction: float, marker_a_pos: float, marker_b_pos: float, n_parent: int = 100000
) -> Dict[str, Any]:
    """Resolve a 2x2 quadrant gate split from marker-positive marginal fractions.

    Given the fraction of the parent population positive for marker A and marker B
    and a seeded phi correlation coefficient, the joint double-positive probability
    is solved from phi = (p11 - pa*pb) / sqrt(pa(1-pa)*pb(1-pb)), clipped to the
    Frechet feasible interval [max(0, pa+pb-1), min(pa, pb)]. Quadrant counts are
    n_gated = n_parent x parent_fraction distributed over the four quadrants.

    Args:
        parent_fraction: Fraction of acquired events inside this parent gate (0-1).
        marker_a_pos: Fraction of parent events positive for marker A (0-1).
        marker_b_pos: Fraction of parent events positive for marker B (0-1).
        n_parent: Total acquired events in the parent population (default 100000).

    Returns:
        Dict with the four quadrant counts/percentages and the phi correlation coefficient.
    """
    for name, v in (("parent_fraction", parent_fraction), ("marker_a_pos", marker_a_pos), ("marker_b_pos", marker_b_pos)):
        if not 0.0 <= v <= 1.0:
            return {"error": f"{name} must be between 0 and 1"}
    if n_parent < 1000:
        return {"error": "n_parent must be at least 1000 events"}

    rng = random.Random(_seed("quadrant", marker_a_pos, marker_b_pos))
    phi = rng.uniform(-0.3, 0.8)
    pa, pb = marker_a_pos, marker_b_pos
    lo, hi = max(0.0, pa + pb - 1.0), min(pa, pb)
    p11 = pa * pb + phi * math.sqrt(pa * (1 - pa) * pb * (1 - pb))
    p11 = min(max(p11, lo), hi)
    phi_effective = (p11 - pa * pb) / math.sqrt(pa * (1 - pa) * pb * (1 - pb))
    p10, p01, p00 = pa - p11, pb - p11, 1.0 - pa - pb + p11

    n_gated = round(n_parent * parent_fraction)
    quads = {
        "Q2_double_positive": p11,
        "Q4_a_positive_b_negative": p10,
        "Q1_a_negative_b_positive": p01,
        "Q3_double_negative": p00,
    }
    quadrants = {
        name: {"count": round(p * n_gated), "percent_of_parent": round(p * 100.0, 2)}
        for name, p in quads.items()
    }
    return {
        "n_parent": n_parent,
        "parent_fraction": parent_fraction,
        "n_gated": n_gated,
        "marker_a_positive_fraction": pa,
        "marker_b_positive_fraction": pb,
        "quadrants": quadrants,
        "phi_correlation": round(phi, 3),
        "phi_effective_after_feasibility_clip": round(phi_effective, 3),
        "feasible_bounds_double_positive": [round(lo, 4), round(hi, 4)],
        "method": "joint probability solved from phi coefficient; counts = probability x n_gated",
    }


def _spill_matrix(channels: List[str]) -> List[List[float]]:
    """Single-stain spillover matrix: 1.0 diagonal, 3-12% off-diagonal coefficients."""
    n = len(channels)
    matrix = [[0.0] * n for _ in range(n)]
    for i in range(n):
        matrix[i][i] = 1.0
    for i in range(n):
        for j in range(n):
            if i != j:
                rng = random.Random(_seed("spill", channels[i], channels[j]))
                matrix[i][j] = round(rng.uniform(0.03, 0.12), 4)
    return matrix


def _invert(matrix: List[List[float]]) -> List[List[float]]:
    """Matrix inverse by Gauss-Jordan elimination with partial pivoting."""
    n = len(matrix)
    a = [row[:] + [1.0 if i == j else 0.0 for j in range(n)] for i, row in enumerate(matrix)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(a[r][col]))
        if abs(a[piv][col]) < 1e-12:
            raise ValueError("spillover matrix is singular")
        a[col], a[piv] = a[piv], a[col]
        pv = a[col][col]
        a[col] = [v / pv for v in a[col]]
        for r in range(n):
            if r != col and a[r][col] != 0.0:
                f = a[r][col]
                a[r] = [v - f * w for v, w in zip(a[r], a[col])]
    return [row[n:] for row in a]


@mcp.tool
@return_as_dict
def compensation_matrix(channels: List[str]) -> Dict[str, Any]:
    """Build the spillover (compensation) matrix for a fluorescence panel.

    Off-diagonal entries are single-stain spillover coefficients: the fraction of
    donor-channel signal (3-12%) measured in the receiver detector. The diagonal
    is 1.0. Entries are deterministic for a given ordered channel pair.

    Args:
        channels: Detector/fluorochrome names, 2-12 entries, e.g. ["FITC", "PE", "PerCP", "APC"].

    Returns:
        Dict with channel order, the spillover matrix and dominant spillover pairs.
    """
    chans = list(dict.fromkeys(c.strip() for c in channels if c and c.strip()))
    if not 2 <= len(chans) <= 12:
        return {"error": "channels must contain 2 to 12 unique detector names"}

    matrix = _spill_matrix(chans)
    off_diag = [
        {"from_channel": chans[i], "to_channel": chans[j], "spillover_pct": round(matrix[i][j] * 100.0, 2)}
        for i in range(len(chans)) for j in range(len(chans)) if i != j
    ]
    off_diag.sort(key=lambda d: d["spillover_pct"], reverse=True)
    return {
        "channels": chans,
        "matrix": matrix,
        "matrix_layout": "matrix[i][j] = fraction of channel i signal measured in detector j",
        "diagonal": "1.0 (self-signal)",
        "units": "fraction of donor-channel signal",
        "dominant_spillovers": off_diag[:3],
        "warnings": [
            f"{d['from_channel']} -> {d['to_channel']}: {d['spillover_pct']}% spillover"
            for d in off_diag if d["spillover_pct"] > 10.0
        ],
    }


@mcp.tool
@return_as_dict
def apply_compensation(event_vector: List[float], channels: List[str]) -> Dict[str, Any]:
    """Apply spectral compensation to a measured event vector.

    The spillover matrix is rebuilt deterministically from the channel names, its
    inverse is computed by Gauss-Jordan elimination with partial pivoting, and the
    compensated values are corrected = M^-1 x measured. A forward-projection
    residual max |M x corrected - measured| is reported as a numerical check.

    Args:
        event_vector: Measured fluorescences for one event, aligned with channels.
        channels: Detector/fluorochrome names, same order as event_vector (2-12).

    Returns:
        Dict with compensated values, the matrix used and the forward-projection residual.
    """
    chans = list(dict.fromkeys(c.strip() for c in channels if c and c.strip()))
    if not 2 <= len(chans) <= 12:
        return {"error": "channels must contain 2 to 12 unique detector names"}
    if len(event_vector) != len(chans):
        return {"error": "event_vector length must match the number of channels"}
    event = [float(v) for v in event_vector]

    matrix = _spill_matrix(chans)
    try:
        inverse = _invert(matrix)
    except ValueError as exc:
        return {"error": str(exc)}
    compensated = [
        sum(inverse[i][j] * event[j] for j in range(len(chans))) for i in range(len(chans))
    ]
    residual = max(
        abs(sum(matrix[i][j] * compensated[j] for j in range(len(chans))) - event[i])
        for i in range(len(chans))
    )
    return {
        "channels": chans,
        "measured": [round(v, 1) for v in event],
        "compensated": [round(v, 1) for v in compensated],
        "spillover_matrix": matrix,
        "method": "corrected = M^-1 x measured (Gauss-Jordan inverse)",
        "forward_projection_residual": round(residual, 6),
        "units": "fluorescence intensity (arbitrary units)",
        "warnings": ["forward residual above 1e-3 indicates numerical instability"] if residual > 1e-3 else [],
    }


print("Starting Flow Cytometry MCP server with streamable-http transport...")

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
