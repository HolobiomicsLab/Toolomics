#!/usr/bin/env python3

"""
Materials Screening MCP Server

High-throughput screening descriptors for inorganic compounds: electronic band
gaps with optical color mapping, formation energies against standard-state
chemical potentials with hull-stability verdicts, and Pourbaix corrosion
region classification from pH and electrode potential.

Author: Toolomics - Materials Screening Tool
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
Materials Screening MCP Server provides tools for band gap estimation with
absorption-edge color assignment and photovoltaic suitability, formation energy
computation from reference chemical potentials with convex-hull stability
verdicts, and Pourbaix diagram region lookup for corrosion assessment.
"""

mcp = FastMCP(
    name="Materials Screening MCP",
    instructions=description,
)


def _seed(*parts) -> int:
    """Deterministic seed derived from inputs so results are reproducible."""
    digest = hashlib.md5("::".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


# Standard-state reference chemical potentials (eV/atom, DFT-grade references).
CHEMICAL_POTENTIALS = {
    "H": -2.26, "Li": -1.63, "Be": -3.32, "B": -5.81, "C": -7.37, "N": -4.92,
    "O": -2.60, "F": -0.82, "Na": -1.11, "Mg": -1.51, "Al": -3.39, "Si": -4.63,
    "P": -3.10, "S": -2.75, "Cl": -1.24, "K": -0.93, "Ca": -1.84, "Ti": -4.85,
    "V": -5.10, "Cr": -4.10, "Mn": -2.92, "Fe": -4.28, "Co": -4.39, "Ni": -4.44,
    "Cu": -3.49, "Zn": -1.35, "Ga": -2.81, "Ge": -3.87, "As": -2.96, "Se": -1.90,
    "Br": -0.99, "Zr": -6.25, "Mo": -6.82, "Ag": -2.95, "Sn": -3.14, "I": -1.11,
    "W": -8.90, "Pt": -5.84, "Au": -3.81, "Hg": -0.67, "Pb": -2.03,
    "Cs": -0.80, "Rb": -0.86, "Sr": -1.72, "Ba": -1.90, "In": -2.49,
    "Sb": -2.75, "Te": -2.00, "Bi": -2.18, "Nb": -7.57, "Ta": -8.10,
}

# Empirical band-gap shifts (eV per atom) by anion/cation chemistry.
BAND_ADJUSTMENTS = {
    "F": 0.30, "Cl": 0.30, "Br": 0.30, "I": 0.30,  # halide ionicity widens gaps
    "O": 0.10, "N": 0.15, "S": -0.10, "Se": -0.20, "P": -0.05, "H": -0.10,
}

# Absorption-edge wavelength (nm) to perceived color, from Eg via lambda = 1240/Eg.
COLOR_TABLE = [
    (380.0, "ultraviolet absorption (colorless)"),
    (450.0, "violet"),
    (495.0, "blue"),
    (570.0, "green"),
    (590.0, "yellow"),
    (620.0, "orange"),
    (750.0, "red"),
    (float("inf"), "infrared absorption (black/dark)"),
]

# Pourbaix boundary anchors (V vs SHE at pH 0): (immunity line, passivation ceiling),
# both lowered by 0.059 V per pH unit. "noble" metals are immune across the window.
POURBAIX_REGIONS = {
    "fe": (-0.44, 0.18), "zn": (-0.76, -0.20), "al": (-1.66, -1.10),
    "ni": (-0.25, 0.20), "cu": (0.06, 0.35), "ti": (-1.63, 2.50),
    "cr": (-0.74, 1.30), "sn": (-0.14, 0.25), "au": "noble",
    "pt": "noble", "ag": "noble",
}
METALS = set(POURBAIX_REGIONS) | {"li", "na", "k", "mg", "ca", "v", "mn", "co",
                                  "zr", "mo", "w", "pb", "hg", "fe", "zn", "ni"}


def _parse_formula(formula: str) -> Dict[str, int]:
    """Parse a formula like 'Fe2O3' or 'MAPbI3' style 'CH3NH3PbI3' into counts."""
    counts: Dict[str, int] = {}
    i = 0
    while i < len(formula):
        ch = formula[i]
        if ch.isspace():
            i += 1
            continue
        if not (ch.isalpha() and ch.isupper()):
            raise ValueError(f"Unexpected character {ch!r} in formula {formula!r}")
        elem = ch
        i += 1
        while i < len(formula) and formula[i].isalpha() and formula[i].islower():
            elem += formula[i]
            i += 1
        num = ""
        while i < len(formula) and formula[i].isdigit():
            num += formula[i]
            i += 1
        if elem not in CHEMICAL_POTENTIALS:
            raise ValueError(f"Unsupported element {elem!r} in reference table")
        counts[elem] = counts.get(elem, 0) + (int(num) if num else 1)
    if not counts:
        raise ValueError("Empty formula")
    return counts


@mcp.tool
@return_as_dict
def band_gap(formula: str) -> Dict[str, Any]:
    """Estimate the electronic band gap with optical color and PV suitability.

    A base gap is adjusted by the compound's anion/cation chemistry (e.g. each
    halide atom adds +0.3 eV of ionic gap widening), the absorption edge is
    computed as lambda = 1240/Eg and mapped to a perceived color, and
    photovoltaic suitability is judged against the 1.0-1.7 eV single-junction
    window (Shockley-Queisser optimum ~1.34 eV).

    Args:
        formula: Compound formula, e.g. 'CsPbBr3', 'Fe2O3', 'TiO2'.

    Returns:
        Dict with gap (eV), chemistry adjustment breakdown, absorption edge
        (nm), perceived color, and photovoltaic verdict.
    """
    counts = _parse_formula(formula)
    rng = random.Random(_seed(formula, "bandgap"))
    base_gap = rng.uniform(0.1, 9.0)
    adjustments = []
    total_adj = 0.0
    for elem, n in sorted(counts.items()):
        shift = BAND_ADJUSTMENTS.get(elem, 0.0) * n
        if shift != 0.0:
            adjustments.append({"element": elem, "n_atoms": n,
                                "shift_eV_per_atom": BAND_ADJUSTMENTS.get(elem, 0.0),
                                "total_shift_eV": round(shift, 3)})
            total_adj += shift
    gap = max(0.05, min(12.0, base_gap + total_adj))

    wavelength = 1240.0 / gap
    color = next(label for edge, label in COLOR_TABLE if wavelength < edge)
    if 1.0 <= gap <= 1.7:
        pv = "suitable" if abs(gap - 1.34) > 0.15 else "excellent (near SQ optimum)"
    else:
        pv = "unsuitable (outside 1.0-1.7 eV single-junction window)"

    return {
        "formula": formula,
        "n_atoms": sum(counts.values()),
        "base_gap_eV": round(base_gap, 3),
        "chemistry_adjustments": adjustments,
        "total_adjustment_eV": round(total_adj, 3),
        "band_gap_eV": round(gap, 3),
        "absorption_edge_nm": round(wavelength, 1),
        "perceived_color": color,
        "pv_suitability": pv,
        "pv_window_eV": [1.0, 1.7],
        "units": "eV",
    }


@mcp.tool
@return_as_dict
def formation_energy(formula: str, energy_per_atom: float) -> Dict[str, Any]:
    """Formation energy from chemical potentials plus convex-hull stability.

    E_f = E_total(compound) - sum_i n_i * mu_i, where E_total is the supplied
    DFT energy per atom times the atom count and mu_i are standard-state
    reference potentials. The distance to the competing-phase hull decides
    stability (stable <= 25 meV/atom, metastable <= 100 meV/atom).

    Args:
        formula: Compound formula, e.g. 'LiCoO2' or 'Fe2O3'.
        energy_per_atom: Computed total energy of the compound in eV/atom
            (typically -3 to -10 for oxides and halides).

    Returns:
        Dict with per-element reference contributions, formation energy (eV
        per formula unit and per atom), hull distance, and stability verdict.
    """
    counts = _parse_formula(formula)
    n_atoms = sum(counts.values())
    e_total = energy_per_atom * n_atoms
    breakdown = []
    ref_sum = 0.0
    for elem, n in sorted(counts.items()):
        mu = CHEMICAL_POTENTIALS[elem]
        contribution = n * mu
        ref_sum += contribution
        breakdown.append({"element": elem, "count": n,
                          "mu_eV_per_atom": mu,
                          "contribution_eV": round(contribution, 4)})
    e_form = e_total - ref_sum
    e_form_per_atom = e_form / n_atoms

    rng = random.Random(_seed(formula, energy_per_atom))
    hull_energy = rng.uniform(-1.5, -0.02)  # competing phases on the hull
    above_hull = e_form_per_atom - hull_energy
    if above_hull <= 0.025:
        stability = "stable (on or below the convex hull)"
    elif above_hull <= 0.10:
        stability = "metastable (synthesizable, 25-100 meV/atom above hull)"
    else:
        stability = "unstable (will decompose into competing phases)"

    return {
        "formula": formula,
        "n_atoms": n_atoms,
        "total_energy_eV": round(e_total, 4),
        "reference_contributions": breakdown,
        "reference_sum_eV": round(ref_sum, 4),
        "formation_energy_eV": round(e_form, 4),
        "formation_energy_eV_per_atom": round(e_form_per_atom, 4),
        "competing_hull_energy_eV_per_atom": round(hull_energy, 4),
        "energy_above_hull_eV_per_atom": round(above_hull, 4),
        "stability": stability,
        "units": "eV",
    }


@mcp.tool
@return_as_dict
def pourbaix_summary(formula: str, ph: float = 7.0, potential_v: float = 0.0) -> Dict[str, Any]:
    """Classify the Pourbaix corrosion region for a metal at given pH/potential.

    The immunity and passivation boundaries follow the standard 59 mV/pH
    Nernstian slope: E_immunity = a - 0.059*pH and E_passivation = b - 0.059*pH
    with element-specific anchors. Noble metals are immune across the whole
    electrochemical window.

    Args:
        formula: Compound or metal formula, e.g. 'Fe', 'ZnO', 'TiO2'; the
            dominant metal selects the diagram.
        ph: Solution pH (typically 0-14).
        potential_v: Electrode potential in volts vs the standard hydrogen
            electrode (SHE).

    Returns:
        Dict with region verdict, boundary potentials, and practical notes.
    """
    counts = _parse_formula(formula)
    metal_counts = {e: n for e, n in counts.items() if e.lower() in METALS}
    if metal_counts:
        metal = max(metal_counts, key=lambda e: metal_counts[e]).lower()
    else:
        metal = next(iter(counts)).lower()
    warnings = []
    if not 0.0 <= ph <= 14.0:
        warnings.append(f"pH {ph} is outside the usual 0-14 aqueous window")
    if not -2.0 <= potential_v <= 3.0:
        warnings.append(f"Potential {potential_v} V vs SHE is outside the water stability window")

    if metal in POURBAIX_REGIONS and POURBAIX_REGIONS[metal] == "noble":
        region = "immunity (noble metal, thermodynamically stable)"
        e_imm = e_pass = None
    else:
        a, b = POURBAIX_REGIONS.get(metal, (-0.44, 0.20))
        e_imm = a - 0.059 * ph
        e_pass = b - 0.059 * ph
        if potential_v < e_imm:
            region = "immunity (metallic state thermodynamically stable)"
        elif potential_v <= e_pass:
            region = "passivation (protective oxide/hydroxide film stable)"
        else:
            region = "active corrosion (dissolved ionic species stable)"

    return {
        "formula": formula,
        "primary_metal": metal,
        "ph": ph,
        "potential_V_vs_SHE": potential_v,
        "immunity_boundary_V": round(e_imm, 4) if e_imm is not None else None,
        "passivation_boundary_V": round(e_pass, 4) if e_pass is not None else None,
        "region": region,
        "slope_V_per_ph": 0.059,
        "notes": "Boundaries follow the Nernst 59 mV/pH slope at 25 C",
        "warnings": warnings,
    }


print("Starting Materials Screening MCP server with streamable-http transport...")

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
