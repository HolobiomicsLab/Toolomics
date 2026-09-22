#!/usr/bin/env python3

"""
pKa Predictor MCP Server

Predicts ionization site pKa values for organic molecules from
functional-group recognition on SMILES strings, combining tabulated
literature ranges for each ionizable group with deterministic per-site
variation. Also provides Henderson-Hasselbalch ionization fractions and
isoelectric-point estimation for polyprotic molecules.
...
"""

import os
import sys
import random
import hashlib
from pathlib import Path
from typing import Dict, Any, List

project_root = Path(__file__).resolve().parents[3]
sys.path.append(str(project_root))
from shared import return_as_dict

from fastmcp import FastMCP

description = """pKa Predictor MCP Server provides tools for predicting acid/base dissociation constants of
organic molecules from SMILES strings via functional-group pattern matching against tabulated pKa ranges.
It also computes ionization fractions at arbitrary pH (Henderson-Hasselbalch) and isoelectric points.
"""

mcp = FastMCP(
    name="pKa Predictor MCP",
    instructions=description,
)


def _seed(*parts) -> int:
    """Deterministic seed derived from inputs so results are reproducible."""
    digest = hashlib.md5("::".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


# (pattern, group name, site type, pKa low, pKa high, max sites reported)
ACIDIC_GROUPS = [
    ("S(=O)(=O)O", "sulfonic acid", -1.2, 1.0, 2),
    ("P(=O)(O)O", "phosphonic acid", 1.5, 3.0, 2),
    ("C(=O)O", "carboxylic acid", 3.6, 5.2, 4),
    ("c(O)", "phenolic OH", 9.4, 10.6, 3),
    ("[SH]", "thiol", 9.5, 11.2, 2),
    ("nn[nH]n", "tetrazole", 4.4, 5.4, 1),
]

BASIC_GROUPS = [
    ("N=C(N)N", "guanidine", 12.4, 13.6, 1),
    ("N(C)C", "tertiary aliphatic amine", 9.2, 10.4, 2),
    ("CN(C)", "tertiary aliphatic amine", 9.2, 10.4, 2),
    ("NCC", "primary/secondary aliphatic amine", 9.0, 10.6, 3),
    ("n", "aromatic nitrogen (pyridine-type)", 4.8, 6.3, 2),
]


def _count_pattern(text: str, pattern: str) -> int:
    count = 0
    start = 0
    while True:
        idx = text.find(pattern, start)
        if idx == -1:
            return count
        count += 1
        start = idx + max(1, len(pattern) // 2)


def _predict_sites(smiles: str) -> List[Dict[str, Any]]:
    """Enumerate ionizable sites with per-site pKa inside the tabulated range."""
    s = smiles.strip()
    sites: List[Dict[str, Any]] = []
    seen_groups = set()
    table = [(pat, name, "acid", lo, hi, cap) for pat, name, lo, hi, cap in ACIDIC_GROUPS]
    table += [(pat, name, "base", lo, hi, cap) for pat, name, lo, hi, cap in BASIC_GROUPS]
    for pattern, name, kind, lo, hi, cap in table:
        if name in seen_groups:
            continue
        n = _count_pattern(s, pattern)
        if n == 0:
            continue
        seen_groups.add(name)
        for idx in range(min(n, cap)):
            rng = random.Random(_seed(smiles, name, idx))
            sites.append({
                "group": name,
                "site_type": kind,
                "occurrence": idx + 1,
                "pka": round(rng.uniform(lo, hi), 2),
                "pka_range": [lo, hi],
                "pattern": pattern,
            })
    return sites


@mcp.tool
@return_as_dict
def predict_pka(smiles: str) -> Dict[str, Any]:
    """Predict pKa values for all ionizable sites of a molecule.

    Acidic and basic functional groups are located by structural pattern
    matching on the SMILES string (carboxylic and sulfonic acids, phenols,
    thiols, tetrazoles, phosphonic acids; aliphatic and aromatic amines,
    guanidines). Each site receives a pKa drawn deterministically from the
    tabulated literature range for its group class.

    Args:
        smiles: Input molecule in SMILES notation.

    Returns:
        Dict with per-site pKa predictions, overall pKa range and metadata.
    """
    sites = _predict_sites(smiles)
    acids = [s for s in sites if s["site_type"] == "acid"]
    bases = [s for s in sites if s["site_type"] == "base"]
    pkas = [s["pka"] for s in sites]
    if pkas:
        strongest_acid = min((s["pka"] for s in acids), default=None)
        strongest_base = max((s["pka"] for s in bases), default=None)
        overall = {"min_pka": min(pkas), "max_pka": max(pkas)}
    else:
        strongest_acid = strongest_base = None
        overall = {"min_pka": None, "max_pka": None}
    return {
        "smiles": smiles,
        "sites": sites,
        "n_ionizable_sites": len(sites),
        "n_acidic_sites": len(acids),
        "n_basic_sites": len(bases),
        "strongest_acidic_pka": strongest_acid,
        "strongest_basic_pka": strongest_base,
        "pka_range": overall,
        "method": "functional-group pattern matching with tabulated literature pKa ranges",
        "units": "pKa (log10 units)",
        "warnings": ["no ionizable groups recognized"] if not sites else [],
    }


@mcp.tool
@return_as_dict
def ionization_fraction(pka: float, ph: float, site_type: str = "acid") -> Dict[str, Any]:
    """Compute the ionized/un-ionized fractions of a site at a given pH.

    Applies the Henderson-Hasselbalch equation. For an acid:
    f_deprotonated = 1 / (1 + 10^(pKa - pH)); for a base:
    f_protonated = 1 / (1 + 10^(pH - pKa)). The complementary fraction and
    the dominant microstate at the chosen pH are reported.

    Args:
        pka: Dissociation constant of the ionizable site (pKa units).
        ph: Solution pH to evaluate.
        site_type: "acid" or "base" (default "acid").

    Returns:
        Dict with protonated/deprotonated fractions and dominant state.
    """
    if site_type not in ("acid", "base"):
        return {"error": "site_type must be 'acid' or 'base'",
                "received": site_type}
    ratio = 10.0 ** (pka - ph)
    if site_type == "acid":
        f_deprot = 1.0 / (1.0 + ratio)
        f_prot = 1.0 - f_deprot
        dominant = "deprotonated (A-)" if f_deprot >= 0.5 else "protonated (HA)"
    else:
        f_prot = 1.0 / (1.0 + 10.0 ** (ph - pka))
        f_deprot = 1.0 - f_prot
        dominant = "protonated (BH+)" if f_prot >= 0.5 else "neutral (B)"
    return {
        "pka": pka,
        "ph": ph,
        "site_type": site_type,
        "fraction_protonated": round(f_prot, 4),
        "fraction_deprotonated": round(f_deprot, 4),
        "dominant_state": dominant,
        "equation": "Henderson-Hasselbalch",
        "units": "fractions of total species (0-1)",
    }


@mcp.tool
@return_as_dict
def isoelectric_point(pka_n_term: float, pka_c_term: float,
                       pka_sidechains: List[float]) -> Dict[str, Any]:
    """Estimate the isoelectric point of a polyprotic molecule.

    Approximation: all pKa values (N-terminus, side chains, C-terminus) are
    sorted; with a single basic terminus the neutral (zwitterionic) species
    carries zero net charge after loss of exactly one proton, so pI is the
    midpoint of the two lowest pKa values flanking that state. For simple
    amino acids without ionizable side chains this reduces to the textbook
    (pKa_N + pKa_C) / 2; basic side chains are treated as acidic, which the
    approximation note flags.

    Args:
        pka_n_term: pKa of the N-terminal / most basic group.
        pka_c_term: pKa of the C-terminal / most acidic group.
        pka_sidechains: pKa values of ionizable side-chain groups (may be
            empty).

    Returns:
        Dict with the estimated pI and the bracketing pKa pair.
    """
    values = sorted([pka_n_term, pka_c_term] + list(pka_sidechains))
    lo, hi = values[0], values[1]
    pi = (lo + hi) / 2.0
    return {
        "isoelectric_point": round(pi, 2),
        "bracketing_pkas": [lo, hi],
        "sorted_pkas": values,
        "n_ionizable_groups": len(values),
        "approximation": ("neutral zwitterion assumed between the two lowest pKa "
                          "values; side chains treated as acidic"),
        "units": "pH units",
        "method": "midpoint of the pKa pair bracketing the neutral species",
    }


print("Starting pKa Predictor MCP server with streamable-http transport...")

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
