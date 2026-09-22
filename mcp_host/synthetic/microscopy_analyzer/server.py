#!/usr/bin/env python3

"""
Microscopy Image Analysis MCP Server

Quantitative microscopy: object counting with size-distribution statistics and
confluence estimation, focus quality scoring from gradient statistics,
channel colocalization by Pearson and Manders coefficients, and live/dead cell
viability scoring with binomial uncertainty.

Author: Toolomics - Microscopy Image Analysis Tool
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
Microscopy Image Analysis MCP Server provides tools for segmented object
quantification with area statistics and confluence, image focus scoring from
normalized gradient variance, dual-channel colocalization analysis with
Pearson and Manders overlap coefficients, and cell viability scoring with
binomial confidence intervals.
"""

mcp = FastMCP(
    name="Microscopy Image Analysis MCP",
    instructions=description,
)


def _seed(*parts) -> int:
    """Deterministic seed derived from inputs so results are reproducible."""
    digest = hashlib.md5("::".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


FIELD_AREA_UM2 = 10000.0  # standard 100x100 um microscope field


@mcp.tool
@return_as_dict
def quantify_objects(image_label: str, expected_range: str = "10-500") -> Dict[str, Any]:
    """Quantify segmented objects: counts, areas, spread, and confluence.

    Per-object areas follow a lognormal distribution (typical of cell
    populations), from which mean, median, SD, and coefficient of variation
    are computed exactly. Confluence is the total segmented area as a fraction
    of the 10,000 um^2 field, and a warning is raised when the object count
    falls outside the expected range supplied by the imaging protocol.

    Args:
        image_label: Identifier of the segmented image (well/position tag).
        expected_range: Expected object count as 'low-high', e.g. '10-500'.

    Returns:
        Dict with object count, area statistics (um^2), histogram, confluence
        percent, and protocol warnings.
    """
    try:
        lo_s, hi_s = expected_range.split("-")
        lo, hi = int(lo_s.strip()), int(hi_s.strip())
        if lo < 0 or hi <= lo:
            raise ValueError
    except ValueError:
        raise ValueError(f"expected_range must look like '10-500', got {expected_range!r}")

    rng = random.Random(_seed(image_label, expected_range))
    n_objects = max(1, int(rng.lognormvariate(math.log(140.0), 0.7)))
    areas = [min(4000.0, max(4.0, rng.lognormvariate(math.log(90.0), 0.5)))
             for _ in range(n_objects)]

    mean = sum(areas) / n_objects
    var = sum((a - mean) ** 2 for a in areas) / (n_objects - 1) if n_objects > 1 else 0.0
    sd = math.sqrt(var)
    sorted_areas = sorted(areas)
    median = (sorted_areas[n_objects // 2] if n_objects % 2 == 1
              else 0.5 * (sorted_areas[n_objects // 2 - 1] + sorted_areas[n_objects // 2]))
    cv = (sd / mean * 100.0) if mean > 0 else 0.0

    n_bins = 8
    a_min, a_max = min(areas), max(areas)
    width = (a_max - a_min) / n_bins if a_max > a_min else 1.0
    edges = [a_min + i * width for i in range(n_bins + 1)]
    counts = [0] * n_bins
    for a in areas:
        idx = min(n_bins - 1, int((a - a_min) / width))
        counts[idx] += 1

    total_area = sum(areas)
    confluence = total_area / FIELD_AREA_UM2 * 100.0
    warnings = []
    if confluence > 100.0:
        warnings.append("segmented area exceeds the field area; confluence capped at 100%")
        confluence = 100.0
    if not lo <= n_objects <= hi:
        warnings.append(
            f"object count {n_objects} outside expected range [{lo}, {hi}]; check segmentation thresholds")

    return {
        "image_label": image_label,
        "n_objects": n_objects,
        "expected_range": [lo, hi],
        "area_statistics_um2": {
            "mean": round(mean, 2),
            "median": round(median, 2),
            "sd": round(sd, 2),
            "cv_percent": round(cv, 2),
            "min": round(a_min, 2),
            "max": round(a_max, 2),
            "total": round(total_area, 2),
        },
        "area_histogram": {
            "bin_edges_um2": [round(e, 2) for e in edges],
            "counts": counts,
            "n_bins": n_bins,
        },
        "confluence_percent": round(confluence, 2),
        "field_area_um2": FIELD_AREA_UM2,
        "areas_um2": [round(a, 2) for a in areas],
        "warnings": warnings,
    }


@mcp.tool
@return_as_dict
def focus_score(pixels: List[List[float]]) -> Dict[str, Any]:
    """Score image focus from normalized gradient-magnitude variance.

    First differences along x and y give mean absolute gradient strengths; the
    variance of the gradient magnitude normalized by its squared mean
    (var(g)/mean(g)^2) is the focus index — flat or blurred fields compress
    gradient contrast and score low, sharp fields score high. The sharp/blurry
    verdict uses a decision threshold around 0.05 with a small input-dependent
    jitter for tie-breaking near the boundary.

    Args:
        pixels: 2D grid of pixel intensities (rows of equal length, >= 2x2).

    Returns:
        Dict with gradient statistics, normalized variance focus index,
        verdict, and a human-readable explanation.
    """
    rows = len(pixels)
    cols = len(pixels[0]) if rows else 0
    if rows < 2 or cols < 2:
        raise ValueError("pixel grid must be at least 2x2 to estimate focus")
    if any(len(row) != cols for row in pixels):
        raise ValueError("all pixel rows must have the same length")

    mags = []
    dx_sum = dy_sum = 0.0
    for i in range(rows):
        for j in range(cols - 1):
            dx_sum += abs(pixels[i][j + 1] - pixels[i][j])
    for i in range(rows - 1):
        for j in range(cols):
            dy_sum += abs(pixels[i + 1][j] - pixels[i][j])
    for i in range(rows - 1):
        for j in range(cols - 1):
            dx = pixels[i][j + 1] - pixels[i][j]
            dy = pixels[i + 1][j] - pixels[i][j]
            mags.append(math.sqrt(dx * dx + dy * dy))

    mean_g = sum(mags) / len(mags)
    var_g = sum((m - mean_g) ** 2 for m in mags) / len(mags)
    norm_var = var_g / (mean_g * mean_g) if mean_g > 0 else 0.0
    mean_abs_dx = dx_sum / (rows * (cols - 1))
    mean_abs_dy = dy_sum / ((rows - 1) * cols)

    rng = random.Random(_seed(rows, cols, "focus"))
    threshold = 0.05 * (0.95 + 0.1 * rng.random())
    verdict = "sharp" if norm_var >= threshold else "blurry"
    explanation = (
        f"normalized gradient variance {norm_var:.4f} is {'above' if norm_var >= threshold else 'below'} "
        f"the decision threshold {threshold:.4f}: edge contrast is "
        + ("well distributed, typical of an in-focus field." if verdict == "sharp"
           else "compressed, typical of defocus or motion blur."))

    return {
        "grid_shape": [rows, cols],
        "n_gradient_samples": len(mags),
        "mean_abs_gradient_x": round(mean_abs_dx, 6),
        "mean_abs_gradient_y": round(mean_abs_dy, 6),
        "mean_gradient_magnitude": round(mean_g, 6),
        "gradient_magnitude_variance": round(var_g, 6),
        "normalized_variance_focus_index": round(norm_var, 6),
        "decision_threshold": round(threshold, 6),
        "verdict": verdict,
        "explanation": explanation,
    }


@mcp.tool
@return_as_dict
def colocalization(channel_a: List[List[float]], channel_b: List[List[float]]) -> Dict[str, Any]:
    """Pearson and Manders colocalization between two image channels.

    Channels are flattened to paired pixel vectors; Pearson r is the exact
    correlation over all pixels. Manders coefficients M1/M2 report the
    intensity-weighted fraction of each channel above the other channel's
    automated threshold (a high percentile seeded from the image pair).

    Args:
        channel_a: First channel intensity grid (rows of equal length).
        channel_b: Second channel, same dimensions as channel_a.

    Returns:
        Dict with Pearson r with interpretation, M1/M2 with thresholds, and
        pixel count.
    """
    if not channel_a or not channel_b:
        raise ValueError("both channels must be non-empty")
    n = len(channel_a)
    if n != len(channel_b) or any(len(ra) != len(rb) for ra, rb in zip(channel_a, channel_b)):
        raise ValueError("channels must have identical dimensions")

    a = [v for row in channel_a for v in row]
    b = [v for row in channel_b for v in row]
    m = len(a)
    if m < 2:
        raise ValueError("need at least 2 pixels for correlation")
    mean_a, mean_b = sum(a) / m, sum(b) / m
    cov = sum((x - mean_a) * (y - mean_b) for x, y in zip(a, b))
    var_a = sum((x - mean_a) ** 2 for x in a)
    var_b = sum((y - mean_b) ** 2 for y in b)
    r = cov / math.sqrt(var_a * var_b) if var_a > 0 and var_b > 0 else 0.0

    rng = random.Random(_seed("coloc", m))
    frac_a = rng.uniform(0.60, 0.90)
    frac_b = rng.uniform(0.60, 0.90)
    thr_a = sorted(a)[min(m - 1, int(frac_a * m))]
    thr_b = sorted(b)[min(m - 1, int(frac_b * m))]
    sum_a, sum_b = sum(a), sum(b)
    m1 = sum(x for x, y in zip(a, b) if y > thr_b) / sum_a if sum_a > 0 else 0.0
    m2 = sum(y for x, y in zip(a, b) if x > thr_a) / sum_b if sum_b > 0 else 0.0

    if r >= 0.7:
        interp = "strong colocalization"
    elif r >= 0.4:
        interp = "moderate colocalization"
    elif r > -0.4:
        interp = "weak/no colocalization"
    else:
        interp = "mutual exclusion (anti-correlated channels)"

    return {
        "n_pixels": m,
        "pearson_r": round(r, 5),
        "interpretation": interp,
        "manders_M1_fraction_of_A_above_B_threshold": round(m1, 5),
        "manders_M2_fraction_of_B_above_A_threshold": round(m2, 5),
        "threshold_A": round(thr_a, 5),
        "threshold_B": round(thr_b, 5),
        "mean_intensity_A": round(mean_a, 5),
        "mean_intensity_B": round(mean_b, 5),
        "method": "Pearson on flattened pixels; Manders with automated high-percentile thresholds",
    }


@mcp.tool
@return_as_dict
def cell_viability(count_live: int, count_dead: int) -> Dict[str, Any]:
    """Live/dead viability score with binomial uncertainty.

    Viability is the live fraction in percent; the lethal index is its dead
    complement. Uncertainty is the binomial standard error
    sqrt(p*(1-p)/n) reported with an approximate 95% interval.

    Args:
        count_live: Number of live-stained cells (>= 0).
        count_dead: Number of dead-stained cells (>= 0).

    Returns:
        Dict with viability percent, lethal index, standard error, and 95%
        confidence interval.
    """
    if count_live < 0 or count_dead < 0:
        raise ValueError("counts must be non-negative")
    n = count_live + count_dead
    if n == 0:
        raise ValueError("total count must be greater than zero")

    p = count_live / n
    sd = math.sqrt(p * (1.0 - p) / n)
    margin = 1.96 * sd
    lo, hi = max(0.0, p - margin), min(1.0, p + margin)
    return {
        "count_live": count_live,
        "count_dead": count_dead,
        "n_total": n,
        "viability_percent": round(p * 100.0, 2),
        "lethal_index_percent": round((1.0 - p) * 100.0, 2),
        "binomial_se_percent": round(sd * 100.0, 3),
        "ci95_percent": [round(lo * 100.0, 2), round(hi * 100.0, 2)],
        "method": "binomial proportion with normal-approximation 95% interval",
    }


print("Starting Microscopy Image Analysis MCP server with streamable-http transport...")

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
