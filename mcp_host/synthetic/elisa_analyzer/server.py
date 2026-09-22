#!/usr/bin/env python3

"""
ELISA Analysis MCP Server

Standard-curve fitting and concentration back-calculation for sandwich ELISA
assays: log10-linear regression of OD on standard concentration with R^2 and
dynamic-range extraction, inverse calculation of sample concentrations with
dilution correction and extrapolation flags, and replicate precision checking.

Author: Toolomics - ELISA Analysis Tool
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
ELISA Analysis MCP Server provides tools for quantitative ELISA data reduction.
It fits standard curves by least-squares regression of absorbance on
log10(concentration) (the linearized core of the 4-parameter logistic model),
extracts the dynamic range from residuals, back-calculates sample concentrations
with dilution factors and out-of-range warnings, and evaluates replicate
precision by coefficient of variation.
"""

mcp = FastMCP(
    name="ELISA Analysis MCP",
    instructions=description,
)


def _fit_log_linear(standards_conc: List[float], od_readings: List[float]) -> Dict[str, Any]:
    """Least-squares fit of OD on log10(concentration) with R^2, predictions, residuals."""
    xs = [math.log10(c) for c in standards_conc]
    ys = list(od_readings)
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    slope = sxy / sxx
    intercept = my - slope * mx
    predicted = [slope * x + intercept for x in xs]
    residuals = [y - p for y, p in zip(ys, predicted)]
    ss_res = sum(r * r for r in residuals)
    ss_tot = sum((y - my) ** 2 for y in ys)
    r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else 1.0
    return {
        "slope": slope,
        "intercept": intercept,
        "r_squared": r2,
        "predicted_od": predicted,
        "residuals": residuals,
    }


def _validate_standards(standards_conc: List[float], od_readings: List[float]) -> str:
    if len(standards_conc) != len(od_readings):
        return "standards_conc and od_readings must have the same length"
    if any(c < 0 for c in standards_conc):
        return "standard concentrations must be non-negative"
    if any(o <= 0 for o in od_readings):
        return "OD readings must be positive"
    return ""


def _split_blanks(standards_conc: List[float], od_readings: List[float]):
    """Separate blank wells (concentration 0) from the positive standards used in the fit."""
    conc, od, blanks = [], [], []
    for c, o in zip(standards_conc, od_readings):
        if c == 0:
            blanks.append(o)
        else:
            conc.append(c)
            od.append(o)
    return conc, od, blanks


@mcp.tool
@return_as_dict
def fit_standard_curve(
    standards_conc: List[float], od_readings: List[float]
) -> Dict[str, Any]:
    """Fit an ELISA standard curve by log10-linear regression.

    Absorbance (OD at 450 nm) is regressed on log10(concentration) by ordinary
    least squares; this is the linearized core of the 4-parameter logistic (4PL)
    model and is valid within the linear dynamic range. R^2 is computed from the
    residual and total sums of squares; the dynamic range reports the lowest and
    highest standards whose |residual| <= 0.15 OD.

    Args:
        standards_conc: Standard concentrations (e.g. ng/mL); positive, 0 = blank (excluded from fit).
        od_readings: Measured absorbance for each standard, aligned with standards_conc.

    Returns:
        Dict with slope, intercept, R^2, per-standard fit table and the dynamic range.
    """
    err = _validate_standards(standards_conc, od_readings)
    if err:
        return {"error": err}
    conc, od, blanks = _split_blanks(standards_conc, od_readings)
    if len(conc) < 3:
        return {"error": "at least 3 positive standards are required for regression"}
    fit = _fit_log_linear(conc, od)
    table, in_range = [], []
    for c, o, pred, res in zip(conc, od, fit["predicted_od"], fit["residuals"]):
        ok = abs(res) <= 0.15
        if ok:
            in_range.append(c)
        table.append({
            "concentration": c,
            "od": o,
            "predicted_od": round(pred, 4),
            "residual_od": round(res, 4),
            "within_linear_range": ok,
        })
    dynamic_range = [min(in_range), max(in_range)] if in_range else []
    return {
        "model": "OD = slope * log10(concentration) + intercept (log10-linear core of 4PL)",
        "n_standards": len(table),
        "slope": round(fit["slope"], 4),
        "intercept": round(fit["intercept"], 4),
        "r_squared": round(fit["r_squared"], 4),
        "standards": table,
        "dynamic_range_concentration": dynamic_range,
        "blank_od_excluded": blanks,
        "blank_note": "concentration-0 blank wells are excluded from the log-linear fit" if blanks else "",
        "warnings": (
            ["R^2 below 0.98; consider a full 4-parameter logistic fit or rerunning the plate"]
            if fit["r_squared"] < 0.98 else
            ["no standard met the 0.15 OD residual criterion; dynamic range undefined"]
            if not in_range else []
        ),
    }


@mcp.tool
@return_as_dict
def back_calculate(
    od: float,
    standards_conc: List[float],
    od_readings: List[float],
    dilution_factor: float = 1.0,
) -> Dict[str, Any]:
    """Back-calculate a sample concentration from its absorbance.

    The log10-linear standard curve is fitted as in fit_standard_curve and then
    inverted: log10(concentration) = (OD - intercept) / slope. The result is
    multiplied by the dilution factor. Absorbances outside the fitted standard
    range are reported as extrapolated.

    Args:
        od: Measured sample absorbance at 450 nm (unitless).
        standards_conc: Standard concentrations, positive, same units as the result; 0 = blank (excluded).
        od_readings: Measured OD for each standard, aligned with standards_conc.
        dilution_factor: Dilution factor applied to the back-calculated value (default 1.0).

    Returns:
        Dict with concentration, log10 concentration, range flag and fit quality.
    """
    if od <= 0:
        return {"error": "od must be positive"}
    if dilution_factor <= 0:
        return {"error": "dilution_factor must be positive"}
    err = _validate_standards(standards_conc, od_readings)
    if err:
        return {"error": err}
    conc_stds, od_stds, blanks = _split_blanks(standards_conc, od_readings)
    if len(conc_stds) < 3:
        return {"error": "at least 3 positive standards are required for regression"}
    fit = _fit_log_linear(conc_stds, od_stds)
    if fit["slope"] <= 0:
        return {"error": "non-monotonic standard curve (slope <= 0); check plate setup"}

    log10c = (od - fit["intercept"]) / fit["slope"]
    conc = (10 ** log10c) * dilution_factor
    in_range = min(fit["predicted_od"]) <= od <= max(fit["predicted_od"])
    return {
        "od": od,
        "concentration": round(conc, 4),
        "concentration_units": "same as standards_conc input (before dilution factor)",
        "log10_concentration": round(log10c, 4),
        "dilution_factor": dilution_factor,
        "within_dynamic_range": in_range,
        "curve": {
            "slope": round(fit["slope"], 4),
            "intercept": round(fit["intercept"], 4),
            "r_squared": round(fit["r_squared"], 4),
        },
        "method": "inverse of log10-linear regression: log10(c) = (OD - intercept) / slope",
        "warnings": [] if in_range else ["OD outside the fitted standard range; concentration extrapolated"],
    }


@mcp.tool
@return_as_dict
def replicate_cv(od_replicates: List[float]) -> Dict[str, Any]:
    """Assess replicate precision of ELISA absorbance readings.

    Computes mean, sample standard deviation (n-1 denominator) and CV% =
    SD / mean x 100 across replicate wells. Verdict: CV < 10% ok; 10-15%
    acceptable (borderline, consider rerunning); >= 15% repeat the assay.

    Args:
        od_replicates: Replicate absorbance readings at 450 nm (>= 2 wells).

    Returns:
        Dict with mean OD, SD, CV% and a precision verdict.
    """
    vals = [float(v) for v in od_replicates]
    if len(vals) < 2:
        return {"error": "at least 2 replicate readings are required"}
    if any(v <= 0 for v in vals):
        return {"error": "OD readings must be positive"}
    n = len(vals)
    mean = sum(vals) / n
    sd = math.sqrt(sum((v - mean) ** 2 for v in vals) / (n - 1))
    cv = 100.0 * sd / mean
    if cv < 10.0:
        verdict = "ok"
    elif cv < 15.0:
        verdict = "acceptable"
    else:
        verdict = "repeat_assay"
    return {
        "n_replicates": n,
        "mean_od": round(mean, 4),
        "sd_od": round(sd, 4),
        "cv_pct": round(cv, 2),
        "verdict": verdict,
        "verdict_scale": {"ok": "CV < 10%", "acceptable": "10% <= CV < 15%", "repeat_assay": "CV >= 15%"},
        "units": "absorbance at 450 nm (unitless)",
    }


print("Starting ELISA Analysis MCP server with streamable-http transport...")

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
