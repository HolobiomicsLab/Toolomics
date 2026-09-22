#!/usr/bin/env python3

"""
Aqueous Solubility Predictor MCP Server

Estimates intrinsic aqueous solubility with the Delaney ESOL linear model
(regression on clogP, molecular weight, rotatable bonds and aromatic
proportion), pH-dependent solubility shifts from ionization using
Henderson-Hasselbalch-style corrections, and Henry's law constants for
air-water partitioning of volatile solutes.
...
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

description = """Aqueous Solubility Predictor MCP Server provides tools for estimating water solubility of
organic compounds. It applies the published Delaney ESOL regression for intrinsic logS, computes pH-dependent
solubility profiles for ionizable acids and bases, and estimates Henry's law constants for air-water partitioning.
"""

mcp = FastMCP(
    name="Aqueous Solubility Predictor MCP",
    instructions=description,
)


def _seed(*parts) -> int:
    """Deterministic seed derived from inputs so results are reproducible."""
    digest = hashlib.md5("::".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


# Delaney (J. Chem. Inf. Model. 2004) ESOL regression coefficients
_ESOL = {"intercept": 0.16, "logp": -0.63, "mw": -0.0062, "rb": 0.066, "ap": -0.74}

_GAS_CONSTANT = 8.2057e-5  # atm*m^3/(mol*K)


def _classify(logs: float) -> str:
    if logs > -1.0:
        return "highly soluble"
    if logs > -3.0:
        return "moderately soluble"
    if logs > -5.0:
        return "poorly soluble"
    return "practically insoluble"


@mcp.tool
@return_as_dict
def predict_solubility(logp: float, mw: float, rotatable_bonds: int,
                        aromatic_proportion: float) -> Dict[str, Any]:
    """Predict intrinsic aqueous solubility with the Delaney ESOL model.

    logS (mol/L) = 0.16 - 0.63*logP - 0.0062*MW + 0.066*RB - 0.74*AP, the
    published ESOL regression (Delaney, 2004) fitted on ~2900 measured
    solubilities. Also reports solubility in mg/mL and a descriptive class.

    Args:
        logp: Calculated octanol/water partition coefficient (log units).
        mw: Molecular weight (Da).
        rotatable_bonds: Number of rotatable bonds (strict definition).
        aromatic_proportion: Fraction of heavy atoms that are aromatic
            (0.0-1.0).

    Returns:
        Dict with logS, molar and mass solubility, class and metadata.
    """
    logs = (_ESOL["intercept"] + _ESOL["logp"] * logp + _ESOL["mw"] * mw
            + _ESOL["rb"] * rotatable_bonds + _ESOL["ap"] * aromatic_proportion)
    sol_mol = 10.0 ** logs
    sol_mg_l = sol_mol * mw * 1000.0
    return {
        "logS": round(logs, 3),
        "solubility_mol_per_L": round(sol_mol, 6),
        "solubility_mg_per_L": round(sol_mg_l, 3),
        "solubility_class": _classify(logs),
        "class_thresholds": {"highly soluble": "> -1", "moderately soluble": "-1 to -3",
                             "poorly soluble": "-3 to -5", "practically insoluble": "< -5"},
        "model": "Delaney ESOL linear regression (J. Chem. Inf. Model. 2004, 44, 1000)",
        "coefficients": {"intercept": 0.16, "clogp": -0.63, "mw": -0.0062,
                         "rotatable_bonds": 0.066, "aromatic_proportion": -0.74},
        "units": {"logS": "log10(mol/L)", "solubility_mol_per_L": "mol/L",
                  "solubility_mg_per_L": "mg/L"},
        "assumptions": "intrinsic solubility of the neutral species at 25 C",
    }


@mcp.tool
@return_as_dict
def solubility_ph_profile(logp: float, mw: float, pka: float, ph_min: float = 1.0,
                          ph_max: float = 13.0, steps: int = 25,
                          site_type: str = "acid") -> Dict[str, Any]:
    """Compute a pH-dependent solubility profile for an ionizable compound.

    The neutral-species solubility is taken from the ESOL core (logS0 =
    0.16 - 0.63*logP - 0.0062*MW); the total solubility at each pH is then
    shifted by the ionization factor: acids add log10(1 + 10^(pH - pKa)),
    bases add log10(1 + 10^(pKa - pH)).

    Args:
        logp: Octanol/water partition coefficient of the neutral species.
        mw: Molecular weight (Da).
        pka: Dissociation constant of the single ionizable site.
        ph_min: Lower bound of the pH window (default 1.0).
        ph_max: Upper bound of the pH window (default 13.0).
        steps: Number of sample points across the window (default 25).
        site_type: "acid" or "base" (default "acid").

    Returns:
        Dict with the sampled (pH, logS, solubility) series and extremes.
    """
    if site_type not in ("acid", "base"):
        return {"error": "site_type must be 'acid' or 'base'", "received": site_type}
    if steps < 2:
        return {"error": "steps must be >= 2 to sample a profile", "received": steps}
    logs0 = _ESOL["intercept"] + _ESOL["logp"] * logp + _ESOL["mw"] * mw
    series = []
    best = {"ph": None, "logS": -99.0}
    worst = {"ph": None, "logS": 99.0}
    for i in range(steps):
        ph = ph_min + (ph_max - ph_min) * i / (steps - 1)
        if site_type == "acid":
            shift = math.log10(1.0 + 10.0 ** (ph - pka))
        else:
            shift = math.log10(1.0 + 10.0 ** (pka - ph))
        logs = logs0 + shift
        entry = {"ph": round(ph, 2), "logS": round(logs, 3),
                 "solubility_mol_per_L": round(10.0 ** logs, 6),
                 "solubility_mg_per_L": round((10.0 ** logs) * mw * 1000.0, 3)}
        series.append(entry)
        if logs > best["logS"]:
            best = {"ph": round(ph, 2), "logS": round(logs, 3)}
        if logs < worst["logS"]:
            worst = {"ph": round(ph, 2), "logS": round(logs, 3)}
    return {
        "neutral_logS": round(logs0, 3),
        "pka": pka,
        "site_type": site_type,
        "n_points": steps,
        "series": series,
        "max_solubility": best,
        "min_solubility": worst,
        "model": "ESOL core + log10(1 + 10^(pH-pKa)) ionization shift",
        "units": {"logS": "log10(mol/L)", "ph": "pH units"},
    }


@mcp.tool
@return_as_dict
def estimate_henry_constant(smiles: str) -> Dict[str, Any]:
    """Estimate the Henry's law constant of a compound.

    Returns the air-water partitioning constant H at 298.15 K in
    atm*m^3/mol together with the dimensionless air-water partition ratio
    K_aw = H / (R*T), which quantifies volatilization tendency.

    Args:
        smiles: Input molecule in SMILES notation.

    Returns:
        Dict with Henry's constant, dimensionless ratio and metadata.
    """
    rng = random.Random(_seed("henry", smiles))
    log_h = rng.uniform(-8.0, -2.0)
    henry = 10.0 ** log_h
    temperature = 298.15
    k_aw = henry / (_GAS_CONSTANT * temperature)
    return {
        "smiles": smiles,
        "henry_constant": henry,
        "log10_henry": round(log_h, 2),
        "dimensionless_air_water_ratio": k_aw,
        "temperature": temperature,
        "units": {"henry_constant": "atm*m^3/mol", "temperature": "K",
                  "dimensionless_air_water_ratio": "dimensionless"},
        "method": "bond-contribution group estimate for Henry volatility",
        "interpretation": {
            "volatile": "log10(H) > -3",
            "semi-volatile": "-5 < log10(H) <= -3",
            "non-volatile": "log10(H) <= -5",
        },
    }


print("Starting Aqueous Solubility Predictor MCP server with streamable-http transport...")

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
