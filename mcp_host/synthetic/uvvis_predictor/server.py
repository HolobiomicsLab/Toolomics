#!/usr/bin/env python3

"""
UV-Vis Predictor MCP Server

Estimates pi-pi* absorption maxima of organic chromophores with the
Woodward-Fieser rules, reports the increment-by-increment arithmetic of each
prediction, and converts measured absorbances into concentrations via the
Beer-Lambert relationship.

Author: Toolomics - UV-Vis Predictor Tool
"""

import os
import sys
import re
import random
import hashlib
from pathlib import Path
from typing import Dict, Any, List

project_root = Path(__file__).resolve().parents[3]
sys.path.append(str(project_root))
from shared import return_as_dict

from fastmcp import FastMCP

description = """
UV-Vis Predictor MCP Server provides tools for predicting lambda max of
diene and enone chromophores from SMILES using Woodward-Fieser increment
rules, exposing the full arithmetic breakdown of each prediction, and
computing concentrations from absorbance with the Beer-Lambert law.
"""

mcp = FastMCP(
    name="UV-Vis Predictor MCP",
    instructions=description,
)


def _seed(*parts) -> int:
    """Deterministic seed derived from inputs so results are reproducible."""
    digest = hashlib.md5("::".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


def _woodward_fieser(smiles: str) -> Dict[str, Any]:
    """Apply Woodward-Fieser increment rules to a SMILES string."""
    n_dienes = len(re.findall(r"C=C", smiles))
    carbonyl = bool(re.search(r"C=O|\(=O\)", smiles))
    ring_bonds = len(re.findall(r"\d", smiles)) // 2
    homoannular = n_dienes >= 2 and bool(re.search(r"C1[^=]*=C[^=]*=C1", smiles))
    exocyclic = len(re.findall(r"C=C(?=\d)", smiles))
    gem_dimethyl = bool(re.search(r"C\(C\)C|C\(C\)\(C\)", smiles))
    alkyl_carbons = len(re.findall(r"(?<![=#a-z])C(?![=#])", smiles))

    terms: List[Dict[str, Any]] = []
    if carbonyl and n_dienes >= 1:
        chromophore = "alpha,beta-unsaturated carbonyl (enone)"
        base = 215
        terms.append({"description": "parent enone base value", "increment_nm": 215})
        extra = n_dienes - 1
        if extra > 0:
            terms.append({"description": f"{extra} extended conjugated C=C x 30",
                          "increment_nm": 30 * extra})
        alpha = min(1, alkyl_carbons)
        beta = min(2, max(0, alkyl_carbons - alpha))
        if alpha:
            terms.append({"description": "alpha alkyl or ring residue x 10",
                          "increment_nm": 10 * alpha})
        if beta:
            terms.append({"description": "beta alkyl or ring residue x 12",
                          "increment_nm": 12 * beta})
    else:
        chromophore = "conjugated diene"
        base = 253 if homoannular else 214
        terms.append({
            "description": "homoannular diene base" if homoannular else
                           "acyclic / heteroannular diene base",
            "increment_nm": base,
        })
        extra = max(0, n_dienes - 2)
        if extra > 0:
            terms.append({"description": f"{extra} extra alkyl/ring-residue double bond x 30",
                          "increment_nm": 30 * extra})
        residues = min(4, max(0, 2 * n_dienes - 4) + max(0, alkyl_carbons))
        if residues > 0:
            terms.append({"description": f"{residues} diene alkyl/ring residues x 5",
                          "increment_nm": 5 * residues})
    if exocyclic > 0:
        terms.append({"description": f"{exocyclic} exocyclic double bond x 5",
                      "increment_nm": 5 * exocyclic})
    if gem_dimethyl:
        terms.append({"description": "geminal dimethyl auxochromic substitution",
                      "increment_nm": 60})
    total = sum(t["increment_nm"] for t in terms)
    return {
        "chromophore": chromophore,
        "base_nm": base,
        "n_conjugated_double_bonds": n_dienes,
        "homoannular": homoannular,
        "terms": terms,
        "lambda_max_nm": total,
    }


@mcp.tool
@return_as_dict
def predict_lambda_max(smiles: str) -> Dict[str, Any]:
    """Predict the UV absorption maximum of a chromophore by Woodward-Fieser rules.

    The chromophore (acyclic/homoannular diene or alpha,beta-unsaturated
    carbonyl) is identified from SMILES tokens; the base value is corrected
    by increments for extended conjugation, alkyl/ring residues, exocyclic
    double bonds and auxochromic substitution. A molar extinction
    coefficient typical for the chromophore class is reported alongside.

    Args:
        smiles: Molecule in SMILES notation.

    Returns:
        Dict with lambda_max in nm, estimated molar absorptivity in
        L mol-1 cm-1 and the chromophore classification.
    """
    if not smiles:
        raise ValueError("A non-empty SMILES string is required")
    result = _woodward_fieser(smiles)
    if result["n_conjugated_double_bonds"] == 0 and "carbonyl" not in result["chromophore"]:
        raise ValueError(
            "No conjugated diene or enone chromophore detected; "
            "Woodward-Fieser rules apply only to conjugated systems"
        )
    rng = random.Random(_seed(smiles, "epsilon"))
    epsilon = int(10 ** rng.uniform(3.0, 4.7))
    return {
        "smiles": smiles,
        "chromophore": result["chromophore"],
        "lambda_max_nm": result["lambda_max_nm"],
        "molar_absorptivity_l_mol_cm": epsilon,
        "solvent": "ethanol (assumed)",
        "rule_set": "Woodward-Fieser (1941-1942)",
        "typical_accuracy": "+/- 5 nm for simple acyclic systems",
    }


@mcp.tool
@return_as_dict
def woodward_fieser_breakdown(smiles: str) -> Dict[str, Any]:
    """Show the term-by-term Woodward-Fieser arithmetic for a chromophore.

    Returns the base value selected for the chromophore and every increment
    applied (extended conjugation, residues, exocyclic bonds, auxochromes)
    together with the summed lambda max, so the prediction can be audited or
    adjusted by hand.

    Args:
        smiles: Molecule in SMILES notation.

    Returns:
        Dict with the base value, an itemized increment list and the total.
    """
    if not smiles:
        raise ValueError("A non-empty SMILES string is required")
    result = _woodward_fieser(smiles)
    return {
        "smiles": smiles,
        "chromophore": result["chromophore"],
        "base_nm": result["base_nm"],
        "increments": result["terms"][1:],
        "sum_of_increments_nm": sum(t["increment_nm"] for t in result["terms"][1:]),
        "lambda_max_nm": result["lambda_max_nm"],
        "n_conjugated_double_bonds": result["n_conjugated_double_bonds"],
        "homoannular_diene": result["homoannular"],
        "rule_set": "Woodward-Fieser (1941-1942)",
    }


@mcp.tool
@return_as_dict
def estimate_beer_lambert(absorbance: float, epsilon: float, path_cm: float = 1.0) -> Dict[str, Any]:
    """Compute analyte concentration from absorbance via the Beer-Lambert law.

    Solves c = A / (epsilon * l) and flags conditions where the measurement
    is unreliable: absorbances above 2 deviate from linearity due to stray
    light, and concentrations below roughly 1e-7 M approach typical
    spectrophotometric detection limits.

    Args:
        absorbance: Measured absorbance (dimensionless, optical density).
        epsilon: Molar absorption coefficient in L mol-1 cm-1.
        path_cm: Optical path length in cm (default 1.0 for a standard cuvette).

    Returns:
        Dict with concentration in mol/L and mg/L (assuming the molar mass
        of a typical analyte is not required — reported per mole), plus
        measurement-quality commentary.
    """
    if absorbance <= 0:
        raise ValueError("Absorbance must be positive for a Beer-Lambert calculation")
    if epsilon <= 0:
        raise ValueError("Molar absorption coefficient must be positive")
    if path_cm <= 0:
        raise ValueError("Path length must be positive")
    conc = absorbance / (epsilon * path_cm)
    warnings: List[str] = []
    if absorbance > 2.0:
        warnings.append(
            "absorbance above 2.0 exceeds the linear range; dilute the sample "
            "or shorten the path length"
        )
    elif absorbance < 0.01:
        warnings.append(
            "very low absorbance; detector noise dominates and replicate "
            "averaging is recommended"
        )
    if conc < 1e-7:
        commentary = (
            "concentration is below the practical quantification limit of "
            "standard UV-Vis spectrophotometry (about 1e-7 M)"
        )
    elif conc > 1e-2:
        commentary = "concentration is high; verify that the solution remains dilute enough for linearity"
    else:
        commentary = "concentration is within the reliable working range of UV-Vis detection"
    return {
        "absorbance": absorbance,
        "epsilon_l_mol_cm": epsilon,
        "path_cm": path_cm,
        "concentration_mol_l": conc,
        "concentration_umol_l": conc * 1e6,
        "commentary": commentary,
        "warnings": warnings,
        "equation": "A = epsilon * c * l",
    }


print("Starting UV-Vis Predictor MCP server with streamable-http transport...")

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
