#!/usr/bin/env python3

"""
Plate Reader MCP Server

Absorbance and fluorescence plate reading with full well-map layout,
kinetic growth-curve acquisition with logistic fits, and blank correction.
Reports plate-level statistics (mean, SD, CV) and well-position effects
computed directly from the well values.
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
Plate Reader MCP Server provides tools for reading absorbance (OD) or
fluorescence (RFU) plates with per-well values and plate statistics,
acquiring kinetic growth series with logistic fits and maximum specific
growth-rate estimation, and blank-correcting raw readings against blank
wells.
"""

mcp = FastMCP(
    name="Plate Reader MCP",
    instructions=description,
)


def _seed(*parts) -> int:
    """Deterministic seed derived from inputs so results are reproducible."""
    digest = hashlib.md5("::".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


BASE_EPOCH = 1767225600  # 2026-01-01T00:00:00Z, fixed acquisition clock reference

PLATE_LAYOUTS = {
    "96": {"rows": 8, "columns": 12, "row_labels": "ABCDEFGH", "max_volume_ul": 360},
    "384": {"rows": 16, "columns": 24, "row_labels": "ABCDEFGHIJKLMNOP", "max_volume_ul": 80},
}

READ_TYPES = {
    "absorbance": {"unit": "OD", "range": [0.05, 2.5], "wavelength_range_nm": [200, 999]},
    "fluorescence": {"unit": "RFU", "range": [1000.0, 900000.0], "wavelength_range_nm": [250, 850]},
}


def _well_labels(plate_type: str) -> List[str]:
    layout = PLATE_LAYOUTS[plate_type]
    return [f"{row}{col}" for row in layout["row_labels"] for col in range(1, layout["columns"] + 1)]


def _mean(values: List[float]) -> float:
    return sum(values) / len(values)


def _sample_sd(values: List[float]) -> float:
    if len(values) < 2:
        return 0.0
    m = _mean(values)
    return math.sqrt(sum((v - m) ** 2 for v in values) / (len(values) - 1))


def _edge_wells(plate_type: str) -> List[str]:
    layout = PLATE_LAYOUTS[plate_type]
    last_row = layout["row_labels"][-1]
    last_col = layout["columns"]
    edges = []
    for well in _well_labels(plate_type):
        row, col = well[0], int(well[1:])
        if row in ("A", last_row) or col in (1, last_col):
            edges.append(well)
    return edges


@mcp.tool
@return_as_dict
def read_plate(plate_type: str = "96", read_type: str = "absorbance",
               wavelength_nm: int = 600, label: str = "plate1") -> Dict[str, Any]:
    """Read a full microplate and return per-well values with plate statistics.

    Acquires every well of a 96-well (A1..H12) or 384-well (A1..P24) plate in
    absorbance mode (OD 0.05-2.5) or fluorescence mode (RFU 1e3-9e5). Returns
    the per-well map, plate mean, standard deviation, CV %, and an
    edge-effect assessment comparing the mean of perimeter wells against
    interior wells (flagged when the deviation exceeds 5%).

    Args:
        plate_type: Plate format, "96" or "384".
        read_type: Detection mode, "absorbance" or "fluorescence".
        wavelength_nm: Measurement wavelength in nanometres (200-999 for
            absorbance, 250-850 for fluorescence).
        label: Operator label for the plate, echoed in the read metadata.

    Returns:
        Dict with per-well values, statistics, edge-effect assessment and
        read metadata (method, units, warnings).
    """
    warnings: list = []
    if plate_type not in PLATE_LAYOUTS:
        return {"ok": False, "error": f"unsupported plate_type '{plate_type}' (use '96' or '384')"}
    if read_type not in READ_TYPES:
        return {"ok": False, "error": f"unsupported read_type '{read_type}' (use 'absorbance' or 'fluorescence')"}
    spec = READ_TYPES[read_type]
    lo, hi = spec["wavelength_range_nm"]
    if not (lo <= wavelength_nm <= hi):
        warnings.append(f"wavelength {wavelength_nm} nm outside {read_type} range {lo}-{hi} nm; filter check advised")

    vmin, vmax = spec["range"]
    wells: Dict[str, float] = {}
    for well in _well_labels(plate_type):
        rng = random.Random(_seed("read", label, plate_type, read_type, wavelength_nm, well))
        if read_type == "absorbance":
            wells[well] = round(rng.uniform(vmin, min(1.2, vmax)) if rng.random() < 0.85 else rng.uniform(1.2, vmax), 4)
        else:
            wells[well] = round(10 ** rng.uniform(math.log10(vmin), math.log10(vmax)), 1)

    values = list(wells.values())
    mean = _mean(values)
    sd = _sample_sd(values)

    edges = [wells[w] for w in _edge_wells(plate_type)]
    interior = [v for w, v in wells.items() if w not in set(_edge_wells(plate_type))]
    edge_mean = _mean(edges)
    interior_mean = _mean(interior)
    edge_deviation_pct = (edge_mean - interior_mean) / interior_mean * 100.0 if interior_mean else 0.0

    return {
        "ok": True,
        "label": label,
        "read_metadata": {
            "method": f"{read_type}_{plate_type}_well_full_plate",
            "read_type": read_type,
            "wavelength_nm": wavelength_nm,
            "unit": spec["unit"],
            "plate_type": plate_type,
            "well_count": len(wells),
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(BASE_EPOCH + _seed("ts", label, plate_type, read_type) % 3600)),
        },
        "wells": wells,
        "statistics": {
            "mean": round(mean, 4),
            "sd": round(sd, 4),
            "cv_pct": round(sd / mean * 100.0, 2) if mean else None,
            "min": round(min(values), 4),
            "max": round(max(values), 4),
        },
        "edge_effect": {
            "edge_well_count": len(edges),
            "interior_well_count": len(interior),
            "edge_mean": round(edge_mean, 4),
            "interior_mean": round(interior_mean, 4),
            "edge_deviation_pct": round(edge_deviation_pct, 2),
            "detected": abs(edge_deviation_pct) > 5.0,
            "note": "Perimeter wells deviate more than 5% from interior wells; evaporation or thermal gradient likely."
                    if abs(edge_deviation_pct) > 5.0
                    else "Perimeter and interior wells agree within 5%.",
        },
        "warnings": warnings,
    }


@mcp.tool
@return_as_dict
def kinetic_read(plate_type: str = "96", wavelength_nm: int = 600,
                 timepoints_min: int = 12, interval_min: float = 15.0,
                 label: str = "plate1") -> Dict[str, Any]:
    """Acquire kinetic OD curves and estimate maximum specific growth rates.

    Tracks an 8-well subset of the top row with a logistic growth model
    OD(t) = OD0 + (ODmax - OD0) / (1 + exp(-k * (u - 0.5))) where u is
    normalised elapsed time, with per-well seeded parameters and read noise.
    The maximum specific growth rate mu_max (per hour) is computed by finite
    differences of ln(OD) versus time, and doubling time as ln(2)/mu_max.

    Args:
        plate_type: Plate format, "96" or "384" (subset taken from row A).
        wavelength_nm: Measurement wavelength in nanometres, typically 600.
        timepoints_min: Number of time points to acquire (3-60).
        interval_min: Interval between reads in minutes (0.5-120).
        label: Operator label echoed in the acquisition metadata.

    Returns:
        Dict with per-well time series, fitted parameters, mu_max and
        doubling times per well, plus the plate mean mu_max.
    """
    if plate_type not in PLATE_LAYOUTS:
        return {"ok": False, "error": f"unsupported plate_type '{plate_type}' (use '96' or '384')"}
    if not (3 <= timepoints_min <= 60):
        return {"ok": False, "error": "timepoints_min must be between 3 and 60"}
    if not (0.5 <= interval_min <= 120.0):
        return {"ok": False, "error": "interval_min must be between 0.5 and 120"}

    wells = _well_labels(plate_type)[:8]
    times_h = [i * interval_min / 60.0 for i in range(timepoints_min)]
    span = times_h[-1] if len(times_h) > 1 else 1.0

    series: Dict[str, Any] = {}
    mu_values: List[float] = []
    for well in wells:
        rng = random.Random(_seed("kinetic", label, plate_type, wavelength_nm, well))
        od0 = rng.uniform(0.05, 0.15)
        odmax = rng.uniform(0.6, 1.8)
        k = rng.uniform(8.0, 14.0)
        curve = []
        for t in times_h:
            u = t / span if span else 0.0
            od = od0 + (odmax - od0) / (1.0 + math.exp(-k * (u - 0.5)))
            od = max(0.01, od + rng.uniform(-0.008, 0.008))
            curve.append(round(od, 4))

        ln_od = [math.log(v) for v in curve]
        slopes = [(ln_od[i + 1] - ln_od[i]) / (times_h[i + 1] - times_h[i])
                  for i in range(len(times_h) - 1) if times_h[i + 1] > times_h[i]]
        mu = max(slopes) if slopes else 0.0
        mu_values.append(mu)
        series[well] = {
            "od_values": curve,
            "model_parameters": {"od0": round(od0, 3), "od_max": round(odmax, 3), "k": round(k, 2)},
            "mu_max_per_h": round(mu, 4),
            "doubling_time_min": round(math.log(2) / mu * 60.0, 1) if mu > 0 else None,
        }

    return {
        "ok": True,
        "label": label,
        "acquisition_metadata": {
            "method": "kinetic_absorbance_interval",
            "wavelength_nm": wavelength_nm,
            "plate_type": plate_type,
            "wells_tracked": wells,
            "timepoints": timepoints_min,
            "interval_min": interval_min,
            "total_span_h": round(span, 2),
            "unit": "OD600",
        },
        "times_h": [round(t, 3) for t in times_h],
        "series": series,
        "summary": {
            "mean_mu_max_per_h": round(_mean(mu_values), 4),
            "mean_doubling_time_min": round(_mean([math.log(2) / m * 60.0 for m in mu_values if m > 0]), 1),
            "mu_method": "max finite difference of ln(OD600) versus time",
        },
    }


@mcp.tool
@return_as_dict
def blank_correct(raw_values: List[float], blank_values: List[float]) -> Dict[str, Any]:
    """Blank-correct raw readings by subtraction with negative clamping.

    Subtracts the blank signal from each raw reading. When the lists have
    equal length the subtraction is pairwise; otherwise the mean of all
    blank wells is subtracted from every raw value. Corrected values below
    zero are clamped to zero and reported.

    Args:
        raw_values: Raw sample readings (OD or RFU, same units as blanks).
        blank_values: Blank well readings (medium/buffer only).

    Returns:
        Dict with corrected values, blank statistics, clamped count and
        corrected mean/SD, all in the input units.
    """
    if not raw_values or not blank_values:
        return {"ok": False, "error": "raw_values and blank_values must both be non-empty"}
    if len(raw_values) == len(blank_values):
        mode = "pairwise"
        corrected = [r - b for r, b in zip(raw_values, blank_values)]
    else:
        mode = "mean_blank"
        blank_mean = _mean(blank_values)
        corrected = [r - blank_mean for r in raw_values]

    clamped = [v for v in corrected if v < 0]
    clamped_values = [round(max(0.0, v), 4) for v in corrected]
    blank_mean = _mean(blank_values)

    return {
        "ok": True,
        "method": mode,
        "blank_statistics": {
            "n": len(blank_values),
            "mean": round(blank_mean, 4),
            "sd": round(_sample_sd(blank_values), 4),
        },
        "corrected_values": clamped_values,
        "corrected_statistics": {
            "mean": round(_mean(clamped_values), 4),
            "sd": round(_sample_sd(clamped_values), 4),
            "min": round(min(clamped_values), 4),
            "max": round(max(clamped_values), 4),
        },
        "clamped_below_zero": len(clamped),
        "note": f"{len(clamped)} of {len(corrected)} values were below the blank and clamped to 0."
                if clamped else "No values required clamping.",
    }


print("Starting Plate Reader MCP server with streamable-http transport...")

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
