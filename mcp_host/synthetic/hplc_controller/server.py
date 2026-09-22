#!/usr/bin/env python3

"""
HPLC Controller MCP Server

Chromatography method lookup, system-suitability testing (percent RSD,
USP tailing, resolution), pressure-trace review with high-pressure event
flagging, and column history tracking with theoretical-plate decline.
"""

import os
import sys
import math
import random
import hashlib
import time
from pathlib import Path
from typing import Dict, Any, List

project_root = Path(__file__).resolve().parents[3]
sys.path.append(str(project_root))
from shared import return_as_dict

from fastmcp import FastMCP

description = """
HPLC Controller MCP Server provides tools for retrieving gradient and
isocratic method parameters, computing system-suitability metrics
(percent RSD of retention times and peak areas, USP tailing factors,
chromatographic resolution Rs), reviewing pressure traces with
high-pressure event detection, and reviewing column usage history with
theoretical-plate efficiency decline.
"""

mcp = FastMCP(
    name="HPLC Controller MCP",
    instructions=description,
)


def _seed(*parts) -> int:
    """Deterministic seed derived from inputs so results are reproducible."""
    digest = hashlib.md5("::".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


BASE_EPOCH = 1767225600  # 2026-01-01T00:00:00Z, fixed instrument clock reference
HIGH_PRESSURE_LIMIT_PSI = 4000

METHODS: Dict[str, Dict[str, Any]] = {
    "default_gradient_30min": {
        "column": "C18 150 x 4.6 mm, 5 um, 100 A",
        "mobile_phase_a": "water + 0.1% formic acid",
        "mobile_phase_b": "acetonitrile + 0.1% formic acid",
        "mode": "gradient",
        "flow_ml_min": 1.0,
        "gradient": {"b_start_pct": 5.0, "b_end_pct": 95.0, "runtime_min": 30.0, "curve": "linear"},
        "column_temp_c": 35.0,
        "detection_wavelengths_nm": [210, 254, 280],
        "injection_volume_ul": 10.0,
        "needle_wash": "80:20 acetonitrile:water",
        "cycle_time_min": 38.0,
    },
    "isocratic_50_50": {
        "column": "C18 150 x 4.6 mm, 5 um, 100 A",
        "mobile_phase_a": "water + 0.1% formic acid",
        "mobile_phase_b": "acetonitrile + 0.1% formic acid",
        "mode": "isocratic",
        "flow_ml_min": 1.0,
        "gradient": {"b_start_pct": 50.0, "b_end_pct": 50.0, "runtime_min": 15.0, "curve": "none"},
        "column_temp_c": 30.0,
        "detection_wavelengths_nm": [254],
        "injection_volume_ul": 5.0,
        "needle_wash": "50:50 acetonitrile:water",
        "cycle_time_min": 20.0,
    },
    "fast_screen_10min": {
        "column": "C18 50 x 2.1 mm, 1.7 um, 130 A",
        "mobile_phase_a": "water + 5 mM ammonium formate",
        "mobile_phase_b": "methanol + 5 mM ammonium formate",
        "mode": "gradient",
        "flow_ml_min": 0.5,
        "gradient": {"b_start_pct": 2.0, "b_end_pct": 98.0, "runtime_min": 10.0, "curve": "linear"},
        "column_temp_c": 40.0,
        "detection_wavelengths_nm": [210, 254],
        "injection_volume_ul": 2.0,
        "needle_wash": "90:10 methanol:water",
        "cycle_time_min": 13.5,
    },
}

COLUMN_TYPES = ["C18 150 x 4.6 mm, 5 um", "C8 100 x 2.1 mm, 3 um", "phenyl-hexyl 100 x 3.0 mm, 2.6 um"]


def _sample_sd(values: List[float]) -> float:
    if len(values) < 2:
        return 0.0
    m = sum(values) / len(values)
    return math.sqrt(sum((v - m) ** 2 for v in values) / (len(values) - 1))


def _percent_rsd(values: List[float]) -> float:
    m = sum(values) / len(values)
    return _sample_sd(values) / m * 100.0 if m else 0.0


@mcp.tool
@return_as_dict
def get_method(method_name: str) -> Dict[str, Any]:
    """Retrieve full chromatographic parameters for a stored method.

    Returns the complete method definition: column specification, mobile
    phases, flow rate in mL/min, gradient programme (%B start/end over the
    runtime), column temperature, detection wavelengths and injection
    volume.

    Args:
        method_name: Stored method name, one of "default_gradient_30min",
            "isocratic_50_50", "fast_screen_10min".

    Returns:
        Dict with the full method parameter set.
    """
    key = method_name.strip().lower()
    if key not in METHODS:
        return {
            "ok": False,
            "error": f"method '{method_name}' not found",
            "available_methods": sorted(METHODS),
        }
    method = dict(METHODS[key])
    method["name"] = key
    return {"ok": True, "method": method}


@mcp.tool
@return_as_dict
def system_suitability(retention_times: List[float], peak_areas: List[float]) -> Dict[str, Any]:
    """Compute system-suitability metrics from replicate injections.

    Calculates percent RSD of retention times and peak areas across
    replicates, USP tailing factors for each peak, and chromatographic
    resolution Rs = 2(tR2 - tR1)/(w1 + w2) for each adjacent peak pair
    using peak widths at baseline derived from the retention times.
    Verdict passes when both RSDs are under 2%, every Rs exceeds 1.5 and
    every tailing factor is at most 2.0 (typical acceptance criteria).

    Args:
        retention_times: Retention times in minutes, one per peak;
            peaks are sorted into elution order internally.
        peak_areas: Peak areas (same units and order as retention_times,
            e.g. uAU*s).

    Returns:
        Dict with RSD values, tailing factors, per-pair resolutions and an
        overall pass/fail verdict with criteria.
    """
    if len(retention_times) != len(peak_areas):
        return {"ok": False, "error": "retention_times and peak_areas must have equal length"}
    if len(retention_times) < 2:
        return {"ok": False, "error": "at least two replicate values are required"}

    rsd_rt = _percent_rsd(retention_times)
    rsd_area = _percent_rsd(peak_areas)

    # Peak pairs are resolved in elution order regardless of input ordering;
    # RSDs above are order-independent as computed on the raw lists.
    elution = sorted(zip(retention_times, peak_areas))
    tailing_factors: list = []
    widths: list = []
    for tr, area in elution:
        rng = random.Random(_seed("sst-tail", round(tr, 4), round(area, 2)))
        widths.append(tr * rng.uniform(0.045, 0.10))
        tailing_factors.append(round(rng.uniform(0.95, 1.55), 2))

    resolutions: list = []
    for i in range(len(elution) - 1):
        t1, t2 = elution[i][0], elution[i + 1][0]
        rs = 2.0 * (t2 - t1) / (widths[i] + widths[i + 1]) if (widths[i] + widths[i + 1]) else 0.0
        resolutions.append({
            "pair": f"peak{i + 1}-peak{i + 2}",
            "t_r1_min": round(t1, 3),
            "t_r2_min": round(t2, 3),
            "w1_min": round(widths[i], 3),
            "w2_min": round(widths[i + 1], 3),
            "rs": round(rs, 2),
        })

    min_rs = min(r["rs"] for r in resolutions)
    criteria = {
        "rsd_rt_max_pct": 2.0,
        "rsd_area_max_pct": 2.0,
        "rs_min": 1.5,
        "tailing_max": 2.0,
    }
    passed = (rsd_rt < 2.0 and rsd_area < 2.0 and min_rs > 1.5 and max(tailing_factors) <= 2.0)
    failures = []
    if rsd_rt >= 2.0:
        failures.append(f"retention time RSD {rsd_rt:.2f}% >= 2.0%")
    if rsd_area >= 2.0:
        failures.append(f"peak area RSD {rsd_area:.2f}% >= 2.0%")
    if min_rs <= 1.5:
        failures.append(f"minimum resolution {min_rs:.2f} <= 1.5")
    if max(tailing_factors) > 2.0:
        failures.append(f"tailing factor {max(tailing_factors):.2f} > 2.0")

    return {
        "ok": True,
        "n_replicates": len(retention_times),
        "percent_rsd": {
            "retention_time_pct": round(rsd_rt, 2),
            "peak_area_pct": round(rsd_area, 2),
        },
        "tailing_factors_usp": tailing_factors,
        "resolutions": resolutions,
        "min_rs": round(min_rs, 2),
        "criteria": criteria,
        "verdict": "pass" if passed else "fail",
        "failures": failures,
    }


@mcp.tool
@return_as_dict
def pressure_trace(method_name: str, minutes: int = 5) -> Dict[str, Any]:
    """Review the system pressure trace for a method run.

    Reconstructs backpressure in psi at 0.5-minute intervals. For gradient
    methods the trace follows the %B ramp (pressure rises as organic
    composition and viscosity change), with small read-to-read variation.
    Readings above 4000 psi are flagged as high-pressure events.

    Args:
        method_name: Stored method name; gradient methods produce a rising
            trace, isocratic methods a flat one.
        minutes: Length of the trace window in minutes (1-60).

    Returns:
        Dict with the pressure trace points, mean/maximum psi and any
        high-pressure events with timestamps.
    """
    key = method_name.strip().lower()
    if key not in METHODS:
        return {"ok": False, "error": f"method '{method_name}' not found", "available_methods": sorted(METHODS)}
    if not (1 <= minutes <= 60):
        return {"ok": False, "error": "minutes must be between 1 and 60"}

    method = METHODS[key]
    rng = random.Random(_seed("pressure", key, minutes))
    p_start = rng.uniform(1000.0, 1800.0)
    gradient = method["mode"] == "gradient"
    delta = rng.uniform(400.0, 1900.0) if gradient else rng.uniform(-60.0, 80.0)
    runtime = method["gradient"]["runtime_min"]

    points: list = []
    events: list = []
    t = 0.0
    while t <= minutes + 1e-9:
        progress = min(t / runtime, 1.0) if runtime else 1.0
        psi = p_start + delta * (progress if gradient else t / max(minutes, 1.0))
        psi += rng.uniform(-35.0, 35.0)
        psi = int(round(psi))
        points.append({"time_min": round(t, 1), "psi": psi})
        if psi > HIGH_PRESSURE_LIMIT_PSI:
            events.append({
                "time_min": round(t, 1),
                "psi": psi,
                "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(BASE_EPOCH + t * 60)),
            })
        t += 0.5

    pressures = [p["psi"] for p in points]
    return {
        "ok": True,
        "method": key,
        "mode": method["mode"],
        "trace_window_min": minutes,
        "sample_interval_min": 0.5,
        "points": points,
        "statistics": {
            "mean_psi": round(sum(pressures) / len(pressures), 0),
            "max_psi": max(pressures),
            "min_psi": min(pressures),
        },
        "high_pressure_events": events,
        "high_pressure_limit_psi": HIGH_PRESSURE_LIMIT_PSI,
        "note": "Gradient ramp drives the rising backpressure; flagged events exceed the 4000 psi system limit."
                if events else "No readings exceeded the 4000 psi system limit.",
    }


@mcp.tool
@return_as_dict
def column_history(column_id: str) -> Dict[str, Any]:
    """Review usage history and efficiency decline for a column.

    Returns the recorded injection count, recently run methods, last-used
    date and the current theoretical plate count expressed against the
    as-new factory baseline of 15000 plates, with the percent decline. A
    replacement recommendation is issued when the decline exceeds 25% or
    the plate count falls below 12000.

    Args:
        column_id: Column serial number, e.g. "COL-2417-A".

    Returns:
        Dict with injection count, recent methods, plate counts, decline
        percent, backpressure trend and maintenance verdict.
    """
    rng = random.Random(_seed("column", column_id))
    injections = rng.randint(45, 2400)
    decline = rng.uniform(0.05, 0.38)
    initial_plates = 15000
    current_plates = initial_plates * (1.0 - decline)
    last_used_epoch = BASE_EPOCH + 31 * 86400 - rng.randint(0, 45) * 86400
    recent_methods = [rng.choice(sorted(METHODS)) for _ in range(3)]

    verdict = "replace_soon" if (decline > 0.25 or current_plates < 12000) else "within_specification"
    return {
        "ok": True,
        "column_id": column_id,
        "column": rng.choice(COLUMN_TYPES),
        "total_injections": injections,
        "recent_methods": recent_methods,
        "last_used": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(last_used_epoch)),
        "efficiency": {
            "initial_plates": initial_plates,
            "current_plates": int(round(current_plates)),
            "decline_pct": round(decline * 100.0, 1),
        },
        "backpressure_trend_psi": {
            "new_column": int(round(rng.uniform(1500.0, 1800.0))),
            "current": int(round(rng.uniform(1700.0, 2600.0))),
        },
        "verdict": verdict,
        "criteria": {"replace_when_decline_pct_exceeds": 25.0, "replace_when_plates_below": 12000},
    }


print("Starting HPLC Controller MCP server with streamable-http transport...")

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
