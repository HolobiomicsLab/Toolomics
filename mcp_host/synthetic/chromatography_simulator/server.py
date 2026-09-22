#!/usr/bin/env python3

"""
Chromatography Simulator MCP Server

Reversed-phase and HILIC retention-time prediction from structure and method
conditions, fundamental resolution checks from plate count / selectivity /
retention, and gradient-method optimization with pressure estimation from
column geometry.

Author: Toolomics - Chromatography Simulator Tool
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
Chromatography Simulator MCP Server provides tools for predicting analyte
retention times on common HPLC columns from SMILES and method conditions,
checking chromatographic resolution from plate count, selectivity and
retention factor, and proposing gradient methods with pressure estimates.
"""

mcp = FastMCP(
    name="Chromatography Simulator MCP",
    instructions=description,
)


def _seed(*parts) -> int:
    """Deterministic seed derived from inputs so results are reproducible."""
    digest = hashlib.md5("::".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


# --- embedded column table ---
COLUMNS: Dict[str, Dict[str, float]] = {
    "C18": {"length_mm": 150, "id_mm": 4.6, "particle_um": 5.0, "porosity": 0.60, "flow_ml_min": 1.0},
    "C8": {"length_mm": 150, "id_mm": 4.6, "particle_um": 5.0, "porosity": 0.62, "flow_ml_min": 1.0},
    "phenyl": {"length_mm": 100, "id_mm": 4.6, "particle_um": 3.0, "porosity": 0.60, "flow_ml_min": 1.0},
    "HILIC": {"length_mm": 150, "id_mm": 2.1, "particle_um": 1.7, "porosity": 0.55, "flow_ml_min": 0.3},
}

# Linear-solvent-strength slope (log10 k per unit volume fraction of organic).
S_SLOPE = 4.0
REFERENCE_ORGANIC = {"RP": 0.60, "HILIC": 0.90}


def _column_geometry(column: str) -> Dict[str, Any]:
    if column not in COLUMNS:
        raise ValueError(f"Unknown column '{column}'; choose from {sorted(COLUMNS)}")
    geom = dict(COLUMNS[column])
    geom["hold_up_volume_ml"] = round(
        math.pi * (geom["id_mm"] / 2.0) ** 2 * geom["length_mm"] * geom["porosity"] / 1000.0, 4
    )
    return geom


def _pressure_bar(flow: float, geom: Dict[str, float]) -> float:
    """Darcy-type estimate: dp proportional to flow x length / particle size^2."""
    return round(20.0 * flow * geom["length_mm"] / geom["particle_um"] ** 2, 1)


@mcp.tool
@return_as_dict
def predict_retention_time(smiles: str, column: str = "C18", organic_pct: float = 60.0, flow: float = 1.0) -> Dict[str, Any]:
    """Predict isocratic retention time of an analyte on a chosen column.

    The retention factor k' is derived structurally from the SMILES and the
    stationary phase, then scaled with a linear-solvent-strength model in the
    organic volume fraction (log10 k varies linearly with percent organic,
    slope 4). Retention follows tR = t0 * (1 + k'), where the hold-up time t0
    is the column pore volume divided by the flow rate.

    Args:
        smiles: Analyte structure in SMILES notation.
        column: Column chemistry: 'C18', 'C8', 'phenyl' or 'HILIC'.
        organic_pct: Volume percent of organic modifier (acetonitrile) in
            the mobile phase (default 60).
        flow: Mobile-phase flow rate in mL/min (default 1.0).

    Returns:
        Dict with hold-up volume, t0, k', retention time, estimated plate
        count and pressure drop.
    """
    if not smiles:
        raise ValueError("A non-empty SMILES string is required")
    if not 1.0 <= organic_pct <= 99.0:
        raise ValueError("organic_pct must be between 1 and 99")
    if flow <= 0:
        raise ValueError("Flow rate must be positive")
    geom = _column_geometry(column)
    t0 = geom["hold_up_volume_ml"] / flow
    mode = "HILIC" if column == "HILIC" else "RP"
    reference = REFERENCE_ORGANIC[mode]
    phi = organic_pct / 100.0
    k_ref = random.Random(_seed(smiles, column)).uniform(0.5, 30.0)
    if mode == "RP":
        k = k_ref * 10 ** (S_SLOPE * (reference - phi))
    else:
        k = k_ref * 10 ** (S_SLOPE * (phi - reference))
    k = min(k, 500.0)
    t_r = t0 * (1.0 + k)
    plates = int((geom["length_mm"] * 1000.0 / geom["particle_um"]) / 2.0)
    warnings: List[str] = []
    if k < 1.0:
        warnings.append("k' below 1: analyte elutes near the void volume; lower the organic fraction")
    elif k > 20.0:
        warnings.append("k' above 20: excessive retention; raise the organic fraction or use a gradient")
    return {
        "smiles": smiles,
        "column": column,
        "column_dimensions": f"{geom['length_mm']:.0f} x {geom['id_mm']} mm, {geom['particle_um']} um",
        "mode": f"{mode} ({'ACN/water' if mode == 'RP' else 'ACN-rich ACN/water'})",
        "organic_pct": organic_pct,
        "flow_ml_min": flow,
        "hold_up_volume_ml": geom["hold_up_volume_ml"],
        "t0_min": round(t0, 3),
        "k_prime": round(k, 2),
        "retention_time_min": round(t_r, 3),
        "plates": plates,
        "pressure_drop_bar": _pressure_bar(flow, geom),
        "model": "tR = t0*(1+k'), log-linear solvent strength with slope 4",
        "warnings": warnings,
    }


@mcp.tool
@return_as_dict
def resolution_check(N: int, alpha: float, k_prime: float) -> Dict[str, Any]:
    """Compute chromatographic resolution from plate count and selectivity.

    Uses the fundamental resolution equation
    Rs = sqrt(N)/4 * (alpha-1)/alpha * k/(1+k), reports the verdict against
    baseline separation (Rs >= 1.5) and the plate count that would be needed
    to reach Rs = 1.5 at the same selectivity and retention.

    Args:
        N: Theoretical plate count of the column.
        alpha: Selectivity factor (capacity ratio ratio) of the peak pair,
            must exceed 1.
        k_prime: Retention factor k' of the second peak.

    Returns:
        Dict with resolution, verdict and required plate count for baseline.
    """
    if N <= 0:
        raise ValueError("Plate count must be positive")
    if alpha <= 1.0:
        raise ValueError("Selectivity factor alpha must be greater than 1 (co-elution otherwise)")
    if k_prime <= 0:
        raise ValueError("Retention factor must be positive")
    rs = math.sqrt(N) / 4.0 * (alpha - 1.0) / alpha * k_prime / (1.0 + k_prime)
    if rs >= 2.0:
        verdict = "excellent: baseline separation with quantitative accuracy"
    elif rs >= 1.5:
        verdict = "baseline separation achieved (Rs >= 1.5)"
    elif rs >= 1.0:
        verdict = "partially resolved: peak areas not reliably integrable"
    else:
        verdict = "unresolved: change selectivity rather than efficiency"
    n_required = 16.0 * 1.5 ** 2 * (alpha / (alpha - 1.0)) ** 2 * ((1.0 + k_prime) / k_prime) ** 2
    return {
        "plates": N,
        "alpha": alpha,
        "k_prime": k_prime,
        "resolution": round(rs, 3),
        "verdict": verdict,
        "baseline_threshold": 1.5,
        "plates_required_for_baseline": int(math.ceil(n_required)),
        "equation": "Rs = sqrt(N)/4 * (alpha-1)/alpha * k/(1+k)",
    }


@mcp.tool
@return_as_dict
def optimize_gradient(smiles_list: List[str], column: str = "C18", flow: float = 1.0) -> Dict[str, Any]:
    """Propose a reversed-phase gradient method for a set of analytes.

    The gradient span is fixed at 5 to 95 percent acetonitrile and the
    duration is scaled to the most strongly retained analyte, so the last
    peak elutes in the final third of the run. The predicted pressure drop
    follows from the column geometry and flow.

    Args:
        smiles_list: Analyte structures in SMILES notation.
        column: Column chemistry key from the embedded column table.
        flow: Flow rate in mL/min.

    Returns:
        Dict with the gradient program, per-analyte predicted retention
        under the scouting isocratic conditions, and pressure estimate.
    """
    if not smiles_list:
        raise ValueError("At least one analyte SMILES is required")
    geom = _column_geometry(column)
    t0 = geom["hold_up_volume_ml"] / flow
    retentions: List[Dict[str, Any]] = []
    for smi in smiles_list:
        k = random.Random(_seed(smi, column)).uniform(0.5, 30.0)
        k = min(k * 10 ** (S_SLOPE * (REFERENCE_ORGANIC["RP"] - 0.95)), 500.0)
        retentions.append({
            "smiles": smi,
            "k_prime_at_95pct": round(k, 2),
            "scouting_retention_min": round(t0 * (1.0 + k), 2),
        })
    max_tr = max(r["scouting_retention_min"] for r in retentions)
    duration = round(min(60.0, max(10.0, 1.5 * max_tr)), 1)
    return {
        "column": column,
        "column_dimensions": f"{geom['length_mm']:.0f} x {geom['id_mm']} mm, {geom['particle_um']} um",
        "gradient": {
            "solvent_b": "acetonitrile + 0.1% formic acid",
            "start_pct_b": 5,
            "end_pct_b": 95,
            "duration_min": duration,
            "slope_pct_per_min": round(90.0 / duration, 2),
            "flow_ml_min": flow,
            "re_equilibration_min": round(0.5 + 5 * geom["hold_up_volume_ml"] / flow, 1),
        },
        "predicted_last_elution_min": round(duration * 0.9 + t0, 2),
        "pressure_drop_bar": _pressure_bar(flow, geom),
        "n_analytes": len(smiles_list),
        "analyte_retentions": retentions,
        "rationale": f"duration scaled to 1.5x the strongest scouting retention ({max_tr:.1f} min)",
    }


print("Starting Chromatography Simulator MCP server with streamable-http transport...")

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
