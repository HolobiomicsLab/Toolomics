#!/usr/bin/env python3

"""
Climate Downscaling MCP Server

Bias correction and anomaly analysis for downscaled climate model output:
delta-method monthly bias correction, anomaly computation against a
climatology baseline, and heat/extreme indices with run-length statistics for
temperature series.

Author: Toolomics - Climate Downscaling Tool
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
Climate Downscaling MCP Server provides tools for delta-method bias correction
of model output against observations, anomaly series computation relative to a
climatology baseline, and extreme-event indices including exceedance counts,
longest runs, and heatwave detection for temperature series.
"""

mcp = FastMCP(
    name="Climate Downscaling MCP",
    instructions=description,
)


def _seed(*parts) -> int:
    """Deterministic seed derived from inputs so results are reproducible."""
    digest = hashlib.md5("::".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


@mcp.tool
@return_as_dict
def bias_correct(obs_values: List[float], model_values: List[float],
                 future_values: List[float]) -> Dict[str, Any]:
    """Delta-method bias correction of future model output.

    The additive monthly delta (mean observations minus mean model over the
    calibration period) is added to every future model value, the standard
    delta-change approach for removing systematic model bias while preserving
    the model's variability and trend.

    Args:
        obs_values: Observed values for the calibration period.
        model_values: Model values for the same calibration period (same
            length as obs_values).
        future_values: Raw model values for the future period to correct.

    Returns:
        Dict with the applied delta, corrected future series, and before/after
        summary statistics.
    """
    if not obs_values or not model_values or not future_values:
        raise ValueError("obs_values, model_values, and future_values must all be non-empty")
    if len(obs_values) != len(model_values):
        raise ValueError(
            f"calibration period length mismatch: {len(obs_values)} obs vs {len(model_values)} model")

    mean_obs = sum(obs_values) / len(obs_values)
    mean_model = sum(model_values) / len(model_values)
    delta = mean_obs - mean_model
    corrected = [v + delta for v in future_values]
    mean_future = sum(future_values) / len(future_values)
    mean_corrected = sum(corrected) / len(corrected)
    return {
        "method": "delta method (additive mean bias correction)",
        "n_calibration_pairs": len(obs_values),
        "n_future_values": len(future_values),
        "mean_observations": round(mean_obs, 4),
        "mean_model_calibration": round(mean_model, 4),
        "applied_delta": round(delta, 4),
        "corrected_series": [round(v, 4) for v in corrected],
        "mean_future_raw": round(mean_future, 4),
        "mean_future_corrected": round(mean_corrected, 4),
        "trend_preserved": True,
    }


@mcp.tool
@return_as_dict
def compute_anomalies(values: List[float], climatology: List[float]) -> Dict[str, Any]:
    """Anomaly series relative to a climatological baseline.

    Each anomaly is value minus climatology at the same position (month).
    Warmest and coolest anomaly positions, the cumulative anomaly, and summary
    statistics are computed from the anomaly series itself.

    Args:
        values: Observed values (e.g. monthly temperatures).
        climatology: Baseline climatology values, same length as values.

    Returns:
        Dict with the anomaly series, warmest/coolest indices, cumulative
        anomaly series and total.
    """
    if not values or not climatology:
        raise ValueError("values and climatology must be non-empty")
    if len(values) != len(climatology):
        raise ValueError(
            f"length mismatch: {len(values)} values vs {len(climatology)} climatology entries")

    anomalies = [v - c for v, c in zip(values, climatology)]
    warm_idx = anomalies.index(max(anomalies))
    cool_idx = anomalies.index(min(anomalies))
    cumulative = []
    running = 0.0
    for a in anomalies:
        running += a
        cumulative.append(running)
    mean_anom = sum(anomalies) / len(anomalies)
    sd_anom = math.sqrt(sum((a - mean_anom) ** 2 for a in anomalies) / (len(anomalies) - 1)) \
        if len(anomalies) > 1 else 0.0
    return {
        "n": len(anomalies),
        "anomalies": [round(a, 4) for a in anomalies],
        "cumulative_anomaly_series": [round(c, 4) for c in cumulative],
        "cumulative_anomaly_total": round(running, 4),
        "mean_anomaly": round(mean_anom, 4),
        "sd_anomaly": round(sd_anom, 4),
        "warmest_anomaly_index": warm_idx,
        "warmest_anomaly": round(anomalies[warm_idx], 4),
        "coolest_anomaly_index": cool_idx,
        "coolest_anomaly": round(anomalies[cool_idx], 4),
    }


@mcp.tool
@return_as_dict
def extreme_indices(temps_c: List[float], threshold_c: float = 30.0) -> Dict[str, Any]:
    """ETCCDI-style extreme temperature indices for a daily series.

    Counts threshold exceedances, the exceedance fraction, the longest
    consecutive run, the absolute maximum (TXx) and minimum, and raises a
    heatwave flag when at least 3 consecutive days exceed the threshold.

    Args:
        temps_c: Daily maximum temperatures in degrees Celsius.
        threshold_c: Exceedance threshold in degrees Celsius (default 30).

    Returns:
        Dict with exceedance statistics, longest run, TXx extremes, and a
        heatwave verdict.
    """
    if not temps_c:
        raise ValueError("temps_c must be non-empty")

    exceed = [t >= threshold_c for t in temps_c]
    n_exceed = sum(exceed)
    longest = current = 0
    for flag in exceed:
        current = current + 1 if flag else 0
        longest = max(longest, current)
    txx = max(temps_c)
    tnn = min(temps_c)
    heatwave = longest >= 3
    return {
        "n_days": len(temps_c),
        "threshold_c": threshold_c,
        "n_exceedances": n_exceed,
        "exceedance_fraction": round(n_exceed / len(temps_c), 4),
        "longest_consecutive_run_days": longest,
        "TXx_max_c": round(txx, 3),
        "TNn_min_c": round(tnn, 3),
        "heatwave_flag": heatwave,
        "verdict": (f"heatwave detected: {longest} consecutive days >= {threshold_c} C"
                    if heatwave else
                    f"no heatwave: longest run {longest} day(s) below the 3-day criterion"),
        "indices": ["TXx", "exceedance count/fraction", "longest run (CWD-style)"],
    }


print("Starting Climate Downscaling MCP server with streamable-http transport...")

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
