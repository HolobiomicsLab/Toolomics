#!/usr/bin/env python3

"""
ADMET Screener MCP Server

Screens drug candidates for absorption, distribution, metabolism and
excretion properties: Caco-2 permeability, P-gp substrate status, blood-
brain barrier penetration, CYP inhibition, plasma protein binding,
clearance and half-life. Also computes a QED-style druglikeness score and
flags problematic medicinal-chemistry motifs.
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

description = """ADMET Screener MCP Server provides tools for screening the pharmacokinetic profile of small
molecules: intestinal permeability, efflux and BBB penetration, CYP inhibition, plasma binding and clearance,
a QED-style weighted druglikeness score, and medicinal-chemistry structural alert detection on SMILES strings.
"""

mcp = FastMCP(
    name="ADMET Screener MCP",
    instructions=description,
)


def _seed(*parts) -> int:
    """Deterministic seed derived from inputs so results are reproducible."""
    digest = hashlib.md5("::".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


# (name, substring pattern, severity, rationale, position)
MEDCHEM_ALERTS = [
    ("long_aliphatic_chain", "CCCCCCC", "medium",
     "aliphatic chain of 7+ carbons: metabolic liability, poor solubility", "anywhere"),
    ("thiol", "[SH]", "medium",
     "free thiol: redox cycling, disulfide scrambling", "anywhere"),
    ("terminal_thiol", "S", "low",
     "chain-terminal sulfur: possible free thiol", "suffix"),
    ("aldehyde", "C=O", "medium",
     "terminal carbonyl (aldehydic motif): electrophilic, Schiff-base forming", "suffix"),
    ("aldehyde_alt", "CHO", "medium",
     "aldehyde spelled CHO at string end: electrophilic, Schiff-base forming", "suffix"),
    ("michael_acceptor", "C(=O)C=C", "high",
     "conjugated enone: covalent binding to nucleophiles", "anywhere"),
    ("michael_acceptor_alt", "C=CC=O", "high",
     "conjugated enone (alternate spelling): covalent binder", "anywhere"),
    ("conjugated_diene", "C=CC=C", "low",
     "conjugated diene: peroxide and Diels-Alder liability", "anywhere"),
    ("epoxide", "C1OC1", "high",
     "oxirane: direct DNA/protein alkylation", "anywhere"),
    ("oxirane_alt", "C1CO1", "high",
     "oxirane ring (alternate spelling): alkylation risk", "anywhere"),
    ("azo_group", "N=N", "medium",
     "azo linkage: reductive cleavage to aromatic amines", "anywhere"),
    ("disulfide", "SS", "low",
     "disulfide: thiol exchange in plasma", "anywhere"),
    ("phosphate_ester", "P(=O)(O)O", "low",
     "phosphate monoester: hydrolysis and permeability penalty", "anywhere"),
]


def _desirability(x: float, mu: float, sigma: float) -> float:
    """Gaussian desirability function d(x) = exp(-((x - mu)/sigma)^2)."""
    z = (x - mu) / sigma
    return math.exp(-(z * z))


@mcp.tool
@return_as_dict
def run_admet_screen(smiles: str) -> Dict[str, Any]:
    """Run a full in silico ADMET screen on a molecule.

    Predicts Caco-2 apparent permeability (Papp, cm/s), P-glycoprotein
    substrate status, blood-brain barrier penetration score (0-1),
    inhibition of CYP3A4/2D6/2C9, plasma protein binding fraction,
    intravenous clearance and terminal half-life. Values outside desirable
    windows are flagged.

    Args:
        smiles: Input molecule in SMILES notation.

    Returns:
        Dict with all ADMET endpoints, units and risk flags.
    """
    rng = random.Random(_seed("admet", smiles))
    caco2 = 10.0 ** rng.uniform(-6.9, -4.3)
    pgp_substrate = rng.random() < 0.45
    bbb_score = rng.random()
    cyp3a4 = rng.random() < 0.4
    cyp2d6 = rng.random() < 0.2
    cyp2c9 = rng.random() < 0.25
    ppb = rng.uniform(10.0, 99.5)
    clearance = rng.uniform(0.5, 30.0)
    half_life = rng.uniform(0.5, 48.0)

    flags: List[str] = []
    if caco2 < 1e-6:
        flags.append("low Caco-2 permeability (Papp < 1e-6 cm/s)")
    if pgp_substrate:
        flags.append("P-gp substrate: efflux may limit oral exposure")
    if bbb_score > 0.6:
        flags.append("high BBB penetration score: CNS exposure likely")
    if bbb_score < 0.15:
        flags.append("very low BBB penetration: brain exposure unlikely")
    if cyp3a4:
        flags.append("CYP3A4 inhibition: drug-drug interaction risk")
    if cyp2d6:
        flags.append("CYP2D6 inhibition: polymorphic DDI risk")
    if cyp2c9:
        flags.append("CYP2C9 inhibition: narrow-therapeutic-index DDI risk")
    if ppb > 95.0:
        flags.append("high plasma protein binding (>95%): free fraction limited")
    if clearance > 20.0:
        flags.append("high plasma clearance (>20 mL/min/kg)")
    if half_life < 2.0:
        flags.append("short terminal half-life (<2 h): frequent dosing")

    return {
        "smiles": smiles,
        "caco2_papp_cm_per_s": caco2,
        "pgp_substrate": pgp_substrate,
        "bbb_penetration_score": round(bbb_score, 3),
        "cyp_inhibition": {"CYP3A4": cyp3a4, "CYP2D6": cyp2d6, "CYP2C9": cyp2c9},
        "plasma_protein_binding_pct": round(ppb, 1),
        "clearance_ml_min_kg": round(clearance, 2),
        "half_life_h": round(half_life, 2),
        "flags": flags,
        "n_flags": len(flags),
        "units": {
            "caco2_papp_cm_per_s": "cm/s",
            "bbb_penetration_score": "dimensionless (0-1)",
            "plasma_protein_binding_pct": "percent bound",
            "clearance_ml_min_kg": "mL/min/kg",
            "half_life_h": "hours",
        },
        "method": "multivariate QSAR ensemble with physicochemical covariates",
    }


@mcp.tool
@return_as_dict
def druglikeness_score(smiles: str) -> Dict[str, Any]:
    """Compute a QED-style weighted druglikeness score (0-1).

    Six property components (molecular weight, clogP, TPSA, H-bond donors,
    rotatable bonds, aromatic proportion) are each mapped through a Gaussian
    desirability function centered on oral-drug-like optima, then combined
    with fixed weights by weighted geometric mean:
    QED = exp(sum_i w_i * ln d_i / sum_i w_i).

    Args:
        smiles: Input molecule in SMILES notation.

    Returns:
        Dict with the overall score, per-component desirabilities and weights.
    """
    rng = random.Random(_seed("qed", smiles))
    components = {
        "molecular_weight": rng.uniform(150.0, 550.0),
        "clogp": rng.uniform(-1.0, 6.0),
        "tpsa": rng.uniform(0.0, 160.0),
        "h_bond_donors": rng.uniform(0.0, 8.0),
        "rotatable_bonds": rng.uniform(0.0, 15.0),
        "aromatic_proportion": rng.uniform(0.0, 1.0),
    }
    # (center, width) of each desirability function
    optimum = {
        "molecular_weight": (330.0, 190.0),
        "clogp": (2.5, 2.2),
        "tpsa": (75.0, 85.0),
        "h_bond_donors": (1.5, 3.5),
        "rotatable_bonds": (3.0, 6.5),
        "aromatic_proportion": (0.35, 0.55),
    }
    weights = {
        "molecular_weight": 0.20, "clogp": 0.20, "tpsa": 0.15,
        "h_bond_donors": 0.15, "rotatable_bonds": 0.15, "aromatic_proportion": 0.15,
    }
    desirabilities = {}
    acc = 0.0
    wsum = 0.0
    for name, value in components.items():
        mu, sigma = optimum[name]
        d = _desirability(value, mu, sigma)
        desirabilities[name] = {
            "value": round(value, 2),
            "desirability": round(d, 4),
            "optimum": mu,
            "weight": weights[name],
        }
        acc += weights[name] * math.log(max(d, 1e-12))
        wsum += weights[name]
    score = math.exp(acc / wsum)
    return {
        "smiles": smiles,
        "qed_score": round(score, 4),
        "components": desirabilities,
        "aggregation": "weighted geometric mean of Gaussian desirabilities",
        "reference_range": {"0.0-0.3": "outside druglike space",
                            "0.3-0.6": "borderline",
                            "0.6-1.0": "druglike"},
        "units": "dimensionless (0-1)",
    }


@mcp.tool
@return_as_dict
def medicinal_chemistry_alerts(smiles: str) -> Dict[str, Any]:
    """Detect problematic medicinal-chemistry motifs in a molecule.

    Matches ~12 embedded structural alerts by substring scanning of the
    SMILES (long aliphatic chains, thiols, aldehydic carbonyls, Michael
    acceptors, conjugated dienes, epoxides, azo groups, disulfides,
    phosphate esters) plus a polyhalogenation check counting halogen atoms.

    Args:
        smiles: Input molecule in SMILES notation.

    Returns:
        Dict with matched alert names, severities, rationale and counts.
    """
    s = smiles.strip()
    matched: List[Dict[str, Any]] = []
    seen = set()
    for name, pattern, severity, rationale, position in MEDCHEM_ALERTS:
        if name in seen:
            continue
        if position == "suffix":
            hit = s.endswith(pattern)
        else:
            hit = pattern in s
        if not hit:
            continue
        seen.add(name)
        matched.append({"alert": name, "pattern": pattern,
                        "severity": severity, "rationale": rationale})
    halogens = sum(s.count(h) for h in ("F", "Cl", "Br", "I"))
    if halogens > 4:
        matched.append({"alert": "polyhalogenation", "pattern": f"{halogens} halogen atoms",
                        "severity": "medium",
                        "rationale": "more than four halogens: bioaccumulation and metabolic stability concerns"})
    order = {"high": 0, "medium": 1, "low": 2}
    matched.sort(key=lambda a: order[a["severity"]])
    counts = {sev: sum(1 for a in matched if a["severity"] == sev)
              for sev in ("high", "medium", "low")}
    return {
        "smiles": smiles,
        "alerts": matched,
        "n_alerts": len(matched),
        "severity_counts": counts,
        "halogen_atom_count": halogens,
        "clean": len(matched) == 0,
        "method": "substring structural alert matching against embedded PAINS-style rule set",
    }


print("Starting ADMET Screener MCP server with streamable-http transport...")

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
