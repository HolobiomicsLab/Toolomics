#!/usr/bin/env python3

"""
Titration Simulator MCP Server

Rigorous weak-acid/strong-base titration curves from the charge balance
solved by bisection, buffer formulation by the Henderson-Hasselbalch
equation with weighable acid/base pairs, and equivalence-point location from
finite differences of measured curves.

Author: Toolomics - Titration Simulator Tool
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
Titration Simulator MCP Server provides tools for simulating complete
potentiometric titration curves of weak acids with strong base by solving
the charge balance, designing buffer recipes from Henderson-Hasselbalch
ratios with directly weighable acid/base salts, and locating equivalence
points from measured volume-pH data by finite differences.
"""

mcp = FastMCP(
    name="Titration Simulator MCP",
    instructions=description,
)

KW = 1.0e-14  # water autoionization constant at 25 C


# --- buffer systems: (conjugate acid, MW), (conjugate base, MW), useful range ---
BUFFER_SYSTEMS: Dict[str, Dict[str, Any]] = {
    "acetate": {
        "pka": 4.76,
        "acid": ("acetic acid, CH3COOH", 60.052),
        "base": ("sodium acetate, CH3COONa", 82.034),
        "range": (3.8, 5.8),
    },
    "formate": {
        "pka": 3.75,
        "acid": ("formic acid, HCOOH", 46.025),
        "base": ("sodium formate, HCOONa", 68.007),
        "range": (2.8, 4.8),
    },
    "citrate": {
        "pka": 4.76,
        "acid": ("citric acid, C6H8O7", 192.124),
        "base": ("trisodium citrate dihydrate", 294.095),
        "range": (3.0, 6.0),
    },
    "phosphate": {
        "pka": 7.21,
        "acid": ("potassium phosphate monobasic, KH2PO4", 136.086),
        "base": ("potassium phosphate dibasic, K2HPO4", 174.176),
        "range": (6.2, 8.2),
    },
    "tris": {
        "pka": 8.06,
        "acid": ("Tris-HCl", 157.596),
        "base": ("Tris base", 121.135),
        "range": (7.1, 9.1),
    },
}


def _ph_at(volume_ml: float, analyte_mol: float, ka: float, titrant_conc: float,
           analyte_volume_ml: float) -> float:
    """Solve the charge balance for [H+] by bisection over pH -1 to 15.

    H + [Na+] = Kw/H + [A-] with [A-] = C_a(diluted) * Ka / (Ka + H).
    """
    total_volume_l = (analyte_volume_ml + volume_ml) / 1000.0
    na_dil = analyte_mol / total_volume_l
    nb_dil = titrant_conc * volume_ml / 1000.0 / total_volume_l

    def charge_balance(ph: float) -> float:
        h = 10.0 ** (-ph)
        oh = KW / h
        a_minus = na_dil * ka / (ka + h)
        return h + nb_dil - oh - a_minus

    lo, hi = -1.0, 15.0
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if charge_balance(mid) > 0.0:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


@mcp.tool
@return_as_dict
def simulate_titration(analyte_conc: float, analyte_volume_ml: float, ka: float,
                       titrant_conc: float, points: int = 50) -> Dict[str, Any]:
    """Simulate the titration of a monoprotic weak acid with strong base.

    The pH at each titrant volume is obtained by solving the full charge
    balance H + [Na+] = Kw/H + [A-] with bisection (200 iterations, no small
    dissociation approximation), so the curve is correct before the buffer
    region, across the equivalence jump and in the excess-base regime. The
    equivalence volume is the stoichiometric CaVa/Cb and the pH at half
    equivalence equals pKa.

    Args:
        analyte_conc: Analyte (weak acid) molar concentration in mol/L.
        analyte_volume_ml: Initial analyte volume in the flask, mL.
        ka: Acid dissociation constant of the analyte (e.g. 1.8e-5 for
            acetic acid).
        titrant_conc: Strong base (NaOH) titrant concentration in mol/L.
        points: Number of curve points (default 50, max 500).

    Returns:
        Dict with the volume/pH curve, equivalence volume, pH at half
        equivalence and pKa.
    """
    if analyte_conc <= 0 or titrant_conc <= 0:
        raise ValueError("Concentrations must be positive")
    if analyte_volume_ml <= 0:
        raise ValueError("Analyte volume must be positive")
    if not 1e-14 < ka < 1.0:
        raise ValueError("ka must be between 1e-14 and 1 (weak acid regime)")
    if not 5 <= points <= 500:
        raise ValueError("points must be between 5 and 500")
    analyte_mol = analyte_conc * analyte_volume_ml / 1000.0
    v_eq_ml = analyte_mol / titrant_conc * 1000.0
    volumes: List[float] = [round(i * 2.0 * v_eq_ml / (points - 1), 4) for i in range(points)]
    phs = [round(_ph_at(v, analyte_mol, ka, titrant_conc, analyte_volume_ml), 3) for v in volumes]
    half_idx = min(range(points), key=lambda i: abs(volumes[i] - v_eq_ml / 2.0))
    eq_idx = min(range(points), key=lambda i: abs(volumes[i] - v_eq_ml))
    return {
        "curve": [
            {"titrant_volume_ml": v, "ph": ph} for v, ph in zip(volumes, phs)
        ],
        "initial_ph": phs[0],
        "equivalence_volume_ml": round(v_eq_ml, 4),
        "ph_at_half_equivalence": phs[half_idx],
        "pka_theoretical": round(-math.log10(ka), 3),
        "ph_at_equivalence_nearest_point": phs[eq_idx],
        "method": "charge balance solved by bisection (200 iterations) at each volume",
        "titrant": "NaOH (strong base)",
        "notes": "pH at half equivalence equals pKa for a monoprotic weak acid",
    }


@mcp.tool
@return_as_dict
def buffer_recipe(target_ph: float, pka: float, total_conc: float, volume_l: float,
                  system: str = "acetate") -> Dict[str, Any]:
    """Compute the weighable acid/base amounts for a buffer at a target pH.

    Uses the Henderson-Hasselbalch relation [base]/[acid] = 10^(pH - pKa)
    at fixed total buffer concentration, then converts the required moles of
    each component to masses with an embedded table of common buffer salts.

    Args:
        target_ph: Desired buffer pH.
        pka: pKa of the buffer acid (should be within 1 unit of target_ph).
        total_conc: Total buffer concentration (acid + base), mol/L.
        volume_l: Final buffer volume in liters.
        system: Buffer system for molar masses: 'acetate', 'formate',
            'citrate', 'phosphate' or 'tris' (default 'acetate').

    Returns:
        Dict with the base/acid ratio, moles and grams of each component.
    """
    key = system.strip().lower()
    if key not in BUFFER_SYSTEMS:
        raise ValueError(f"Unknown buffer system '{system}'; choose from {sorted(BUFFER_SYSTEMS)}")
    if not (0.0 < target_ph < 14.0):
        raise ValueError("target_ph must be between 0 and 14")
    if total_conc <= 0 or volume_l <= 0:
        raise ValueError("Total concentration and volume must be positive")
    info = BUFFER_SYSTEMS[key]
    ratio = 10.0 ** (target_ph - pka)
    total_mol = total_conc * volume_l
    mol_acid = total_mol / (1.0 + ratio)
    mol_base = total_mol - mol_acid
    acid_name, acid_mw = info["acid"]
    base_name, base_mw = info["base"]
    warnings: List[str] = []
    if abs(target_ph - pka) > 1.0:
        warnings.append(
            f"|pH - pKa| = {abs(target_ph - pka):.2f} exceeds 1; buffering capacity is poor"
        )
    lo, hi = info["range"]
    if not lo <= target_ph <= hi:
        warnings.append(f"target pH outside the typical working range {lo}-{hi} for the {key} system")
    return {
        "system": key,
        "acid_component": {"name": acid_name, "moles": round(mol_acid, 5),
                           "grams": round(mol_acid * acid_mw, 4)},
        "base_component": {"name": base_name, "moles": round(mol_base, 5),
                           "grams": round(mol_base * base_mw, 4)},
        "base_to_acid_ratio": round(ratio, 4),
        "total_conc_mol_l": total_conc,
        "volume_l": volume_l,
        "pka_used": pka,
        "target_ph": target_ph,
        "equation": "pH = pKa + log10([base]/[acid])",
        "warnings": warnings,
        "preparation": "dissolve both components, then adjust to final volume; "
                       "verify with a calibrated pH electrode",
    }


@mcp.tool
@return_as_dict
def find_equivalence_point(volumes: List[float], phs: List[float]) -> Dict[str, Any]:
    """Locate the equivalence point of a titration curve by finite differences.

    Computes dpH/dV by central differences and reports the volume of maximum
    slope (the inflection point), which corresponds to the equivalence point
    for symmetric titrations.

    Args:
        volumes: Titrant volumes in mL, ascending order.
        phs: Measured pH values at those volumes.

    Returns:
        Dict with the inflection volume, the maximum slope in pH/mL and the
        slope profile.
    """
    if len(volumes) != len(phs):
        raise ValueError("volumes and phs must have the same length")
    if len(volumes) < 3:
        raise ValueError("At least three points are needed for finite differences")
    pairs = sorted(zip(volumes, phs), key=lambda p: p[0])
    vols = [p[0] for p in pairs]
    vals = [p[1] for p in pairs]
    slopes: List[Dict[str, Any]] = []
    for i in range(1, len(vols) - 1):
        dv = vols[i + 1] - vols[i - 1]
        if dv == 0:
            raise ValueError("Duplicate volume values in the curve")
        slope = (vals[i + 1] - vals[i - 1]) / dv
        slopes.append({"volume_ml": round(vols[i], 4), "dpH_dV": round(slope, 4)})
    steepest = max(slopes, key=lambda s: abs(s["dpH_dV"]))
    return {
        "equivalence_volume_ml": steepest["volume_ml"],
        "max_dph_dv": steepest["dpH_dV"],
        "n_points": len(vols),
        "slope_profile": slopes,
        "method": "central finite differences, maximum |dpH/dV|",
        "note": "for polyprotic acids each dissociation step yields its own inflection",
    }


print("Starting Titration Simulator MCP server with streamable-http transport...")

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
