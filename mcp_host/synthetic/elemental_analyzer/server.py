#!/usr/bin/env python3

"""
Elemental Analyzer MCP Server

CHN(O/S) composition arithmetic for molecular formulas: mass fractions from
standard atomic weights, oxygen by difference as performed on combustion
analyzers, and exhaustive formula proposals from a high-resolution mass and
measured percentages.

Author: Toolomics - Elemental Analyzer Tool
"""

import os
import sys
import re
from pathlib import Path
from typing import Dict, Any, List

project_root = Path(__file__).resolve().parents[3]
sys.path.append(str(project_root))
from shared import return_as_dict

from fastmcp import FastMCP

description = """
Elemental Analyzer MCP Server provides tools for computing elemental mass
fractions of CHNOS and heavier elements from molecular formulas, estimating
oxygen by difference in the style of combustion analysis, and enumerating
candidate formulas consistent with a target exact mass and measured CHN
percentages.
"""

mcp = FastMCP(
    name="Elemental Analyzer MCP",
    instructions=description,
)

# Standard atomic weights (IUPAC 2021, conventional) and exact masses.
ATOMIC_WEIGHTS: Dict[str, float] = {
    "C": 12.011, "H": 1.008, "N": 14.007, "O": 15.999, "S": 32.06,
    "F": 18.998, "Cl": 35.45, "Br": 79.904, "I": 126.904, "P": 30.974,
    "Na": 22.990, "K": 39.098, "Ca": 40.078, "Mg": 24.305, "Fe": 55.845,
    "Zn": 65.38, "Si": 28.085,
}
EXACT_MASSES: Dict[str, float] = {
    "C": 12.0, "H": 1.007825, "N": 14.003074, "O": 15.994915, "S": 31.972071,
}
CHNOS = ("C", "H", "N", "O", "S")


def _parse_formula(formula: str) -> Dict[str, int]:
    """Parse a molecular formula into element counts."""
    if not re.fullmatch(r"(?:[A-Z][a-z]?\d*)+", formula or ""):
        raise ValueError(f"Cannot parse formula: '{formula}'")
    counts: Dict[str, int] = {}
    for sym, num in re.findall(r"([A-Z][a-z]?)(\d*)", formula):
        if sym not in ATOMIC_WEIGHTS:
            raise ValueError(f"Element '{sym}' is not in the supported element table")
        counts[sym] = counts.get(sym, 0) + (int(num) if num else 1)
    if not counts:
        raise ValueError(f"Cannot parse formula: '{formula}'")
    return counts


@mcp.tool
@return_as_dict
def compute_elemental_composition(formula: str) -> Dict[str, Any]:
    """Compute the elemental mass fractions of a molecular formula.

    Uses IUPAC conventional standard atomic weights, as reported by
    combustion CHN/CHNS analysis. The C/H/N molar ratio is included for
    ratio-matching against microanalysis reports.

    Args:
        formula: Molecular formula, e.g. "C8H10N4O2" (caffeine) or
            "C6H12O6" (glucose).

    Returns:
        Dict with mass percent per element, total molar mass and the
        C/H/N molar ratio.
    """
    counts = _parse_formula(formula)
    molar_mass = sum(ATOMIC_WEIGHTS[s] * n for s, n in counts.items())
    percents = {
        s: round(n * ATOMIC_WEIGHTS[s] / molar_mass * 100.0, 2)
        for s, n in sorted(counts.items(), key=lambda kv: -kv[1] * ATOMIC_WEIGHTS[kv[0]])
    }
    c, h, n = counts.get("C", 0), counts.get("H", 0), counts.get("N", 0)
    gcd = min([v for v in (c, h, n) if v] or [1])
    ratio = {}
    for label, v in (("C", c), ("H", h), ("N", n)):
        if v:
            ratio[label] = round(v / gcd, 2)
    return {
        "formula": formula,
        "molar_mass_g_mol": round(molar_mass, 3),
        "mass_percent": percents,
        "chn_molar_ratio": ratio,
        "basis": "IUPAC 2021 conventional standard atomic weights",
        "units": {"mass_percent": "weight %"},
    }


@mcp.tool
@return_as_dict
def estimate_by_difference(formula: str) -> Dict[str, Any]:
    """Estimate the oxygen content by difference, as a CHN analyzer does.

    Combustion analyzers measure C, H, N (and optionally S) directly; oxygen
    is conventionally obtained by subtracting the measured fractions from
    100 percent under the assumption that only CHNOS is present. This tool
    evaluates that difference for the given formula.

    Args:
        formula: Molecular formula containing C, H, N, O and/or S.

    Returns:
        Dict with direct percentages and the oxygen-by-difference value,
        including a warning when elements outside CHNOS are present.
    """
    counts = _parse_formula(formula)
    other = [s for s in counts if s not in CHNOS]
    if not other and "O" not in counts:
        raise ValueError("Formula contains no oxygen and no other elements to estimate")
    molar_mass = sum(ATOMIC_WEIGHTS[s] * n for s, n in counts.items())
    direct = {
        s: round(n * ATOMIC_WEIGHTS[s] / molar_mass * 100.0, 2)
        for s, n in counts.items() if s != "O"
    }
    known = sum(direct.values())
    oxygen_by_difference = round(100.0 - known, 2)
    warnings = []
    if other:
        warnings.append(
            "elements outside CHNOS are present; the by-difference value "
            "attributes them all to oxygen and is therefore an overestimate"
        )
    if "O" in counts:
        true_o = round(counts["O"] * ATOMIC_WEIGHTS["O"] / molar_mass * 100.0, 2)
        warnings.append(f"formula oxygen content is {true_o}%; by-difference agrees exactly for pure CHNOS")
    return {
        "formula": formula,
        "direct_mass_percent": direct,
        "oxygen_by_difference_percent": oxygen_by_difference,
        "assumption": "sample contains only C, H, N, O and S; no ash or moisture",
        "warnings": warnings,
    }


@mcp.tool
@return_as_dict
def propose_formulas(c_pct: float, h_pct: float, n_pct: float, mass_target: float,
                     tolerance: float = 0.05) -> Dict[str, Any]:
    """Enumerate CHNOS formulas matching an exact mass and CHN percentages.

    Performs a bounded search (C 0-40, H 0-80, N 0-10, O 0-10, S 0-4) with
    exact-mass pruning against the target, then reports candidates whose
    monoisotopic mass falls within tolerance, ranked primarily by mass error
    and secondarily by agreement with the measured C/H/N percentages.

    Args:
        c_pct: Measured carbon weight percent.
        h_pct: Measured hydrogen weight percent.
        n_pct: Measured nitrogen weight percent.
        mass_target: Target exact (monoisotopic) mass in Da, e.g. the
            HRMS [M+H]+ m/z minus a proton.
        tolerance: Mass window in Da (default 0.05, i.e. +/- 50 ppm at 1000 Da).

    Returns:
        Dict with up to 15 candidate formulas, their exact masses, mass
        errors and composition deviations.
    """
    if not (0 <= c_pct <= 100 and 0 <= h_pct <= 100 and 0 <= n_pct <= 100):
        raise ValueError("Percentages must lie between 0 and 100")
    if mass_target <= 0:
        raise ValueError("Target mass must be positive")
    candidates: List[Dict[str, Any]] = []
    h_mass, h_w = EXACT_MASSES["H"], ATOMIC_WEIGHTS["H"]
    for nC in range(0, 41):
        base_c = nC * EXACT_MASSES["C"]
        base_cw = nC * ATOMIC_WEIGHTS["C"]
        for nN in range(0, 11):
            base_cn = base_c + nN * EXACT_MASSES["N"]
            base_cnw = base_cw + nN * ATOMIC_WEIGHTS["N"]
            for nO in range(0, 11):
                base_cno = base_cn + nO * EXACT_MASSES["O"]
                base_cnow = base_cnw + nO * ATOMIC_WEIGHTS["O"]
                for nS in range(0, 5):
                    base = base_cno + nS * EXACT_MASSES["S"]
                    basew = base_cnow + nS * ATOMIC_WEIGHTS["S"]
                    if not -tolerance <= mass_target - base <= 81 * h_mass + tolerance:
                        continue
                    for nH in range(0, 81):
                        exact = base + nH * h_mass
                        err = exact - mass_target
                        if -tolerance <= err <= tolerance:
                            mw = basew + nH * h_w
                            calc_c = nC * ATOMIC_WEIGHTS["C"] / mw * 100.0
                            calc_h = nH * h_w / mw * 100.0
                            calc_n = nN * ATOMIC_WEIGHTS["N"] / mw * 100.0
                            dev = abs(calc_c - c_pct) + abs(calc_h - h_pct) + abs(calc_n - n_pct)
                            candidates.append({
                                "formula": "".join(
                                    f"{el}{n}" for el, n in
                                    (("C", nC), ("H", nH), ("N", nN), ("O", nO), ("S", nS)) if n
                                ),
                                "exact_mass_da": round(exact, 5),
                                "mass_error_da": round(err, 5),
                                "mass_error_ppm": round(err / mass_target * 1e6, 1),
                                "calc_c_pct": round(calc_c, 2),
                                "calc_h_pct": round(calc_h, 2),
                                "calc_n_pct": round(calc_n, 2),
                                "composition_deviation_pct": round(dev, 2),
                            })
    candidates.sort(key=lambda c: (abs(c["mass_error_da"]), c["composition_deviation_pct"]))
    candidates = candidates[:15]
    if not candidates:
        raise ValueError(
            f"No CHNOS formula within {tolerance} Da of {mass_target} Da in the "
            "search bounds (C<=40, H<=80, N<=10, O<=10, S<=4)"
        )
    return {
        "mass_target_da": mass_target,
        "tolerance_da": tolerance,
        "measured_percent": {"C": c_pct, "H": h_pct, "N": n_pct},
        "n_candidates": len(candidates),
        "candidates": candidates,
        "search_bounds": "C 0-40, H 0-80, N 0-10, O 0-10, S 0-4",
        "masses": "monoisotopic exact masses",
    }


print("Starting Elemental Analyzer MCP server with streamable-http transport...")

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
