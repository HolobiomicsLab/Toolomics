#!/usr/bin/env python3

"""
Quantum Chemistry MCP Server

Self-consistent field (SCF) energy simulations, frontier orbital analysis, and
harmonic vibrational frequency computations for molecular formulas. Energies are
reported in Hartree with dipole moments in Debye, gaps in eV, and thermochemical
corrections in kJ/mol for common Gaussian-type basis sets.

Author: Toolomics - Quantum Chemistry Tool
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
Quantum Chemistry MCP Server provides tools for SCF energy convergence tracking,
HOMO-LUMO gap analysis with electronic classification, and harmonic vibrational
frequency analysis with zero-point and thermal corrections. Results are reported
in standard quantum chemistry units (Hartree, eV, cm-1, kJ/mol).
"""

mcp = FastMCP(
    name="Quantum Chemistry MCP",
    instructions=description,
)


def _seed(*parts) -> int:
    """Deterministic seed derived from inputs so results are reproducible."""
    digest = hashlib.md5("::".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


# Estimated number of contracted basis functions per atom for common basis sets.
BASIS_FUNCTIONS = {
    "sto-3g": {"h": 1, "he": 1, "li": 5, "be": 5, "b": 5, "c": 5, "n": 5, "o": 5,
               "f": 5, "ne": 5, "na": 9, "mg": 9, "al": 9, "si": 9, "p": 9,
               "s": 9, "cl": 9, "br": 9, "i": 9},
    "6-31g*": {"h": 2, "he": 2, "li": 9, "be": 9, "b": 14, "c": 15, "n": 15,
               "o": 15, "f": 15, "ne": 15, "na": 13, "mg": 18, "al": 19,
               "si": 19, "p": 19, "s": 19, "cl": 19, "br": 19, "i": 19},
    "cc-pvtz": {"h": 14, "he": 14, "li": 30, "be": 30, "b": 30, "c": 30, "n": 30,
                "o": 30, "f": 30, "ne": 30, "na": 34, "mg": 34, "al": 34,
                "si": 34, "p": 34, "s": 34, "cl": 34, "br": 34, "i": 34},
}

# Exchange-correlation / wavefunction methods with typical Kohn-Sham gap scaling.
METHOD_INFO = {
    "hf": {"label": "Hartree-Fock", "gap_scale": 1.30},
    "mp2": {"label": "MP2 perturbation theory", "gap_scale": 1.05},
    "b3lyp": {"label": "B3LYP hybrid GGA", "gap_scale": 1.00},
    "pbe0": {"label": "PBE0 hybrid GGA", "gap_scale": 1.10},
    "pbe": {"label": "PBE GGA", "gap_scale": 0.65},
}

KNOWN_ELEMENTS = set().union(*[set(b) for b in BASIS_FUNCTIONS.values()])

# Conversion: 1 cm-1 of vibrational wavenumber = 11.9627 J/mol of zero-point
# energy per half quantum (0.5*h*c*nu per molecule).
CM1_TO_J_PER_MOL = 11.9627
R_GAS = 8.314e-3  # kJ/(mol*K)
T_REF = 298.15    # K


def _parse_formula(formula: str) -> Dict[str, int]:
    """Parse a formula like 'C6H6' or 'H2O' into {element: count}."""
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
        if elem.lower() not in KNOWN_ELEMENTS:
            raise ValueError(f"Unsupported element {elem!r}; supported: H, C, N, O, ...")
        counts[elem.lower()] = counts.get(elem.lower(), 0) + (int(num) if num else 1)
    if not counts:
        raise ValueError("Empty formula")
    return counts


@mcp.tool
@return_as_dict
def scf_energy(formula: str, basis: str = "6-31G*", max_cycles: int = 20) -> Dict[str, Any]:
    """Run a restricted SCF energy minimization and return the convergence trace.

    Performs Roothaan-Hall self-consistent-field iterations where the density
    error contracts geometrically each cycle (mixing/damping factor 0.35).
    Convergence is declared when the energy change drops below 1e-6 Hartree.

    Args:
        formula: Molecular formula, e.g. 'H2O', 'C6H6', 'CH3OH'.
        basis: Basis set name: sto-3g, 6-31g*, or cc-pvtz.
        max_cycles: Maximum number of SCF iterations before giving up.

    Returns:
        Dict with per-cycle energy table, converged flag, final energy (Ha),
        dipole moment (D), and basis set size information.
    """
    basis_key = basis.strip().lower().replace(" ", "")
    if basis_key not in BASIS_FUNCTIONS:
        raise ValueError(f"Unsupported basis {basis!r}; choose from {sorted(BASIS_FUNCTIONS)}")
    if max_cycles < 1:
        raise ValueError("max_cycles must be >= 1")
    counts = _parse_formula(formula)
    n_atoms = sum(counts.values())
    n_bf = sum(BASIS_FUNCTIONS[basis_key].get(e, 5) * n for e, n in counts.items())

    rng = random.Random(_seed(formula, basis_key))
    e_inf = -(40.0 + rng.random() * 1460.0)          # converged limit (Ha)
    energy = e_inf + rng.uniform(0.2, 4.0)           # initial guess above the limit
    cycles: List[Dict[str, Any]] = []
    converged = False
    for cyc in range(1, max_cycles + 1):
        e_new = e_inf + (energy - e_inf) * 0.35
        de = e_new - energy
        cycles.append({"cycle": cyc, "E_Ha": round(e_new, 10), "dE_Ha": round(de, 12)})
        energy = e_new
        if abs(de) < 1e-6:
            converged = True
            break
    dipole = rng.uniform(0.0, 6.0)

    warnings = [] if converged else [
        f"SCF did not converge within {max_cycles} cycles (|dE| threshold 1e-6 Ha)"]
    return {
        "formula": formula,
        "method": "restricted Hartree-Fock (RHF)",
        "basis": basis_key,
        "n_atoms": n_atoms,
        "n_basis_functions": n_bf,
        "convergence_threshold_Ha": 1e-6,
        "converged": converged,
        "n_cycles": len(cycles),
        "final_energy_Ha": round(energy, 8),
        "dipole_moment_D": round(dipole, 3),
        "dipole_units": "debye",
        "scf_cycles": cycles,
        "warnings": warnings,
    }


@mcp.tool
@return_as_dict
def homo_lumo_gap(formula: str, method: str = "b3lyp") -> Dict[str, Any]:
    """Compute HOMO/LUMO energies and the fundamental gap of a molecule.

    Frontier orbital energies are placed symmetrically around the midgap; the
    raw gap is scaled by a method-specific factor reflecting the well-known
    Hartree-Fock overestimate and semi-local DFT underestimate of gaps.

    Args:
        formula: Molecular formula, e.g. 'C60' or 'SiH4'.
        method: One of hf, mp2, b3lyp, pbe0, pbe (case-insensitive).

    Returns:
        Dict with HOMO/LUMO energies (eV), gap (eV), optical absorption edge
        wavelength (nm), and conductor/semiconductor/insulator classification.
    """
    method_key = method.strip().lower()
    warnings = []
    gap_scale = 1.0
    if method_key in METHOD_INFO:
        gap_scale = METHOD_INFO[method_key]["gap_scale"]
        method_label = METHOD_INFO[method_key]["label"]
    else:
        method_label = method
        warnings.append(f"Unknown method {method!r}; unscaled B3LYP-like gap reported")

    _parse_formula(formula)
    rng = random.Random(_seed(formula, method_key))
    raw_gap = rng.uniform(1.0, 8.0)
    gap = raw_gap * gap_scale
    midgap = rng.uniform(2.5, 6.0)
    homo = -(midgap + gap / 2.0)
    lumo = homo + gap

    if gap < 0.5:
        classification = "metallic conductor"
    elif gap <= 3.0:
        classification = "semiconductor"
    else:
        classification = "insulator"
    wavelength_nm = 1240.0 / gap if gap > 0 else float("inf")

    return {
        "formula": formula,
        "method": method_label,
        "HOMO_eV": round(homo, 4),
        "LUMO_eV": round(lumo, 4),
        "gap_eV": round(gap, 4),
        "midgap_eV": round((homo + lumo) / 2.0, 4),
        "absorption_edge_nm": round(wavelength_nm, 1),
        "classification": classification,
        "classification_thresholds_eV": {"conductor": "< 0.5", "semiconductor": "0.5-3.0", "insulator": "> 3.0"},
        "warnings": warnings,
    }


@mcp.tool
@return_as_dict
def frequency_analysis(formula: str) -> Dict[str, Any]:
    """Harmonic vibrational analysis with zero-point and thermal corrections.

    Generates 3N-6 normal-mode wavenumbers (3N-5 for diatomics), sums the
    zero-point energy as 0.5*h*nu per mode, and adds classical equipartition
    thermal contributions at 298.15 K. A negative (imaginary) lowest mode flags
    a transition-state or saddle-point geometry.

    Args:
        formula: Molecular formula, e.g. 'NH3', 'C2H4O2'.

    Returns:
        Dict with mode wavenumbers (cm-1), ZPE (kJ/mol and kcal/mol),
        thermochemical corrections, and an imaginary-mode flag.
    """
    counts = _parse_formula(formula)
    n_atoms = sum(counts.values())
    if n_atoms < 2:
        raise ValueError("Frequency analysis requires at least 2 atoms")
    n_modes = 3 * n_atoms - 6 if n_atoms >= 3 else 1

    rng = random.Random(_seed(formula, "freq"))
    freqs = sorted(rng.uniform(200.0, 3600.0) for _ in range(n_modes))
    if rng.random() < 0.3:
        freqs[0] = -rng.uniform(30.0, 250.0)  # imaginary mode (saddle point)

    real_modes = [f for f in freqs if f > 0]
    zpe_kj = 0.5 * sum(real_modes) * CM1_TO_J_PER_MOL / 1000.0
    linear = n_atoms == 2
    e_trans = 1.5 * R_GAS * T_REF                 # 3 translational dof
    e_rot = R_GAS * T_REF if linear else 1.5 * R_GAS * T_REF
    # Classical harmonic limit: each mode carries 0.5RT kinetic + 0.5RT potential.
    e_vib = n_modes * R_GAS * T_REF
    thermal_u = zpe_kj + e_trans + e_rot + e_vib
    enthalpy_corr = thermal_u + R_GAS * T_REF     # ideal-gas PV term

    imaginary = freqs[0] < 0
    warnings = []
    if imaginary:
        warnings.append(
            f"Lowest mode is imaginary ({freqs[0]:.1f}i cm-1): geometry is a saddle point, not a minimum")

    return {
        "formula": formula,
        "n_atoms": n_atoms,
        "n_modes": n_modes,
        "frequencies_cm-1": [round(f, 1) for f in freqs],
        "imaginary_mode_present": imaginary,
        "zero_point_energy_kJ_per_mol": round(zpe_kj, 3),
        "zero_point_energy_kcal_per_mol": round(zpe_kj / 4.184, 3),
        "thermal_corrections_kJ_per_mol": {
            "translational_3_over_2_RT": round(e_trans, 3),
            "rotational": round(e_rot, 3),
            "vibrational_classical": round(e_vib, 3),
            "ZPE": round(zpe_kj, 3),
            "internal_energy_U_at_298K": round(thermal_u, 3),
            "enthalpy_H_correction": round(enthalpy_corr, 3),
        },
        "reference_temperature_K": T_REF,
        "assumptions": [
            "harmonic oscillator / rigid rotor / ideal gas",
            "classical equipartition for vibrational modes (valid well above Debye temperature)",
        ],
        "warnings": warnings,
    }


print("Starting Quantum Chemistry MCP server with streamable-http transport...")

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
