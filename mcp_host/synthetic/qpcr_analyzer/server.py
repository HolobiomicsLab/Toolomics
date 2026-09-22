#!/usr/bin/env python3

"""
qPCR Analysis MCP Server

Quantitative PCR data analysis: delta-delta-Ct relative expression with
per-replicate fold changes, amplification efficiency from dilution series
slopes, and melt-curve analysis with derivative-based Tm calling.

Author: Toolomics - qPCR Analysis Tool
"""

import os
import sys
import math
from pathlib import Path
from typing import Dict, Any, List

project_root = Path(__file__).resolve().parents[3]
sys.path.append(str(project_root))
from shared import return_as_dict

from fastmcp import FastMCP

description = """
qPCR Analysis MCP Server provides tools for real-time quantitative PCR data
reduction. It computes the delta-delta-Ct (Livak) method with per-replicate
fold changes and mean +/- SD, estimates amplification efficiency from the slope
of Cq versus log10 input quantity (E = 10^(-1/slope) - 1) with a 90-110%
verdict, and calls the melting temperature from the maximum of the negative
first derivative of the melt fluorescence.
"""

mcp = FastMCP(
    name="qPCR Analysis MCP",
    instructions=description,
)


def _mean_sd(vals: List[float]):
    """Mean and sample standard deviation (n-1 denominator)."""
    n = len(vals)
    mean = sum(vals) / n
    if n < 2:
        return mean, 0.0
    sd = math.sqrt(sum((v - mean) ** 2 for v in vals) / (n - 1))
    return mean, sd


@mcp.tool
@return_as_dict
def delta_delta_ct(
    target_cts: List[float],
    reference_cts: List[float],
    control_target_cts: List[float],
    control_reference_cts: List[float],
) -> Dict[str, Any]:
    """Compute relative expression by the delta-delta-Ct (Livak) method.

    Per replicate: dCt = Ct(target) - Ct(reference); dCt is normalized to the
    mean control dCt to give ddCt, and fold change = 2^(-ddCt). Summary
    statistics (mean +/- SD) are computed across replicate fold changes.

    Args:
        target_cts: Ct values of the target gene in treated samples (>= 2 replicates).
        reference_cts: Ct values of the reference gene (e.g. GAPDH), aligned with target_cts.
        control_target_cts: Ct values of the target gene in control samples.
        control_reference_cts: Ct values of the reference gene in control samples, aligned.

    Returns:
        Dict with per-replicate dCt/ddCt/fold-change, mean +/- SD and regulation call.
    """
    n = len(target_cts)
    if n < 2 or len(reference_cts) != n:
        return {"error": "target_cts and reference_cts must be aligned lists of >= 2 replicates"}
    if len(control_target_cts) != len(control_reference_cts) or len(control_target_cts) < 1:
        return {"error": "control_target_cts and control_reference_cts must be aligned and non-empty"}
    all_cts = list(target_cts) + list(reference_cts) + list(control_target_cts) + list(control_reference_cts)
    if any(c <= 0 or c > 45 for c in all_cts):
        return {"error": "Ct values must be within (0, 45] cycles"}

    ctrl_dct = [t - r for t, r in zip(control_target_cts, control_reference_cts)]
    ctrl_mean_dct = sum(ctrl_dct) / len(ctrl_dct)

    table, fold_changes, ddcts = [], [], []
    for t, r in zip(target_cts, reference_cts):
        dct = t - r
        ddct = dct - ctrl_mean_dct
        fc = 2.0 ** (-ddct)
        table.append({
            "dct": round(dct, 4),
            "ddct": round(ddct, 4),
            "fold_change": round(fc, 4),
        })
        ddcts.append(ddct)
        fold_changes.append(fc)
    fc_mean, fc_sd = _mean_sd(fold_changes)
    ddct_mean, ddct_sd = _mean_sd(ddcts)
    return {
        "n_replicates": n,
        "control_mean_dct": round(ctrl_mean_dct, 4),
        "replicates": table,
        "mean_ddct": round(ddct_mean, 4),
        "sd_ddct": round(ddct_sd, 4),
        "mean_fold_change": round(fc_mean, 4),
        "sd_fold_change": round(fc_sd, 4),
        "summary_fold_change_2^-ddct": round(2.0 ** (-ddct_mean), 4),
        "regulation": "up" if ddct_mean < 0 else "down" if ddct_mean > 0 else "unchanged",
        "formula": "fold change = 2^(-(dCt - mean control dCt)), Livak & Schmittgen (2001)",
        "units": "Ct values in cycles; fold change dimensionless (relative to control)",
        "warnings": ["high replicate spread (SD fold change > 1); check melting curves and pipetting"] if fc_sd > 1.0 else [],
    }


@mcp.tool
@return_as_dict
def pcr_efficiency(dilution_series: List[float], cq_values: List[float]) -> Dict[str, Any]:
    """Estimate PCR amplification efficiency from a dilution series.

    The slope of Cq versus log10(relative input quantity) is obtained by least
    squares; efficiency is E = 10^(-1/slope) - 1 (0 < E <= 1 for a doubling
    per cycle). Verdicts: 90-110% optimal; 80-90% or 110-120% acceptable;
    otherwise poor (primer/redesign optimization advised).

    Args:
        dilution_series: Relative input quantities per point, e.g. [1.0, 0.1, 0.01, 0.001].
        cq_values: Quantification cycle (Cq) for each dilution point, aligned with the series.

    Returns:
        Dict with slope, intercept, R^2, efficiency % and verdict.
    """
    if len(dilution_series) != len(cq_values):
        return {"error": "dilution_series and cq_values must have the same length"}
    if len(dilution_series) < 3:
        return {"error": "at least 3 dilution points are required"}
    if any(d <= 0 for d in dilution_series):
        return {"error": "dilution series entries must be positive relative quantities"}
    if any(q <= 0 or q > 45 for q in cq_values):
        return {"error": "Cq values must be within (0, 45] cycles"}

    xs = [math.log10(d) for d in dilution_series]
    ys = list(cq_values)
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
    intercept = my - slope * mx
    ss_res = sum((y - (slope * x + intercept)) ** 2 for x, y in zip(xs, ys))
    ss_tot = sum((y - my) ** 2 for y in ys)
    r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else 1.0
    if slope >= 0:
        return {"error": "slope must be negative (Cq should increase as input quantity decreases); check series order"}

    efficiency_pct = (10 ** (-1.0 / slope) - 1.0) * 100.0
    if 90.0 <= efficiency_pct <= 110.0:
        verdict = "optimal"
    elif 80.0 <= efficiency_pct < 90.0 or 110.0 < efficiency_pct <= 120.0:
        verdict = "acceptable"
    else:
        verdict = "poor"
    return {
        "n_points": n,
        "slope": round(slope, 4),
        "intercept": round(intercept, 4),
        "r_squared": round(r2, 4),
        "efficiency_pct": round(efficiency_pct, 2),
        "efficiency_formula": "E = 10^(-1/slope) - 1",
        "verdict": verdict,
        "verdict_scale": {"optimal": "90-110%", "acceptable": "80-90% or 110-120%", "poor": "outside 80-120%"},
        "units": "Cq in cycles; dilution series as relative quantities (dimensionless)",
        "warnings": [
            w for w in [
                "R^2 below 0.99; pipetting error suspected" if r2 < 0.99 else None,
                "efficiency outside 90-110%; do not compare runs without correction" if verdict != "optimal" else None,
            ] if w
        ],
    }


@mcp.tool
@return_as_dict
def melt_curve_analysis(temps: List[float], fluorescence: List[float]) -> Dict[str, Any]:
    """Call the melting temperature from a melt-curve profile.

    The negative first derivative -dF/dT is computed by central differences on
    the fluorescence profile; Tm is the temperature of maximal -dF/dT. Peak width
    is reported at half the maximum derivative height (nearest crossings on each
    side); a width above 2 degrees C suggests multiple or unspecific products.

    Args:
        temps: Acquisition temperatures in degrees Celsius, ascending, >= 5 points.
        fluorescence: Melt fluorescence (RFU) at each temperature, aligned with temps.

    Returns:
        Dict with Tm, peak width, derivative peak height and a specificity verdict.
    """
    if len(temps) != len(fluorescence):
        return {"error": "temps and fluorescence must have the same length"}
    if len(temps) < 5:
        return {"error": "at least 5 temperature points are required"}
    t, f = list(temps), [float(v) for v in fluorescence]
    if any(t[i] >= t[i + 1] for i in range(len(t) - 1)):
        return {"error": "temps must be strictly ascending"}

    derivs = [
        (t[i], -(f[i + 1] - f[i - 1]) / (t[i + 1] - t[i - 1]))
        for i in range(1, len(t) - 1)
    ]
    tm_temp, peak_height = max(derivs, key=lambda d: d[1])
    peak_idx = derivs.index((tm_temp, peak_height))
    half = peak_height / 2.0
    left = peak_idx
    while left > 0 and derivs[left][1] > half:
        left -= 1
    right = peak_idx
    while right < len(derivs) - 1 and derivs[right][1] > half:
        right += 1
    width = derivs[right][0] - derivs[left][0]
    specificity = "single_product" if width <= 2.0 else "multiple_or_unspecific_products"
    return {
        "tm_celsius": round(tm_temp, 1),
        "peak_height_rfu_per_c": round(peak_height, 2),
        "peak_width_celsius": round(width, 2),
        "melting_range_celsius": [round(t[1], 1), round(t[-1], 1)],
        "min_fluorescence_rfu": round(min(f), 1),
        "max_fluorescence_rfu": round(max(f), 1),
        "method": "Tm = temperature of maximal -dF/dT (central first differences)",
        "specificity": specificity,
        "units": "temperature in degrees Celsius; derivative in RFU per degree C",
        "warnings": [f"derivative peak width {width:.1f} C exceeds 2 C; verify primer specificity"] if width > 2.0 else [],
    }


print("Starting qPCR Analysis MCP server with streamable-http transport...")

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
