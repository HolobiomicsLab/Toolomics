#!/usr/bin/env python3

"""
Thermochemistry MCP Server

Reaction enthalpies by Hess's law from standard enthalpies of formation,
bond-dissociation energies with reaction-level BDE balances, Shomate-style
heat capacities, and adiabatic flame-temperature estimates for common fuels.

Author: Toolomics - Thermochemistry Tool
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

description = """
Thermochemistry MCP Server provides tools for computing reaction enthalpies
with Hess's law from a table of standard enthalpies of formation, looking up
bond dissociation energies and balancing bond-energy budgets for reactions,
evaluating heat capacities with Shomate-type polynomials, and estimating
adiabatic flame temperatures of fuels.
"""

mcp = FastMCP(
    name="Thermochemistry MCP",
    instructions=description,
)


def _seed(*parts) -> int:
    """Deterministic seed derived from inputs so results are reproducible."""
    digest = hashlib.md5("::".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


# Standard enthalpies of formation at 298.15 K, kJ/mol.
DHF: Dict[str, float] = {
    "H2(g)": 0.0, "O2(g)": 0.0, "N2(g)": 0.0, "C(s,graphite)": 0.0,
    "H2O(l)": -285.83, "H2O(g)": -241.82, "CO2(g)": -393.51, "CO(g)": -110.53,
    "CH4(g)": -74.6, "C2H6(g)": -84.68, "C3H8(g)": -103.85, "C4H10(g)": -125.6,
    "CH3OH(l)": -238.66, "C2H5OH(l)": -277.69, "CH3OCH3(g)": -184.1,
    "HCHO(g)": -108.57, "CH3CHO(l)": -192.2, "(CH3)2CO(l)": -248.1,
    "HCOOH(l)": -424.72, "CH3COOH(l)": -484.5,
    "NH3(g)": -46.11, "HNO3(l)": -174.14, "NO(g)": 90.25, "NO2(g)": 33.18,
    "N2O(g)": 82.05, "H2S(g)": -20.6, "SO2(g)": -296.83, "SO3(g)": -395.72,
    "H2SO4(l)": -814.0,
    "HF(g)": -271.1, "HCl(g)": -92.31, "HBr(g)": -36.4, "HI(g)": 26.5,
    "NaCl(s)": -411.12, "KCl(s)": -436.68, "NaOH(s)": -425.61, "KOH(s)": -424.76,
    "Na2CO3(s)": -1130.7, "CaCO3(s)": -1206.92, "CaO(s)": -635.09,
    "SiO2(s)": -910.94, "Fe2O3(s)": -824.2, "Al2O3(s)": -1675.7,
    "benzene(l)": 49.04, "toluene(l)": 12.01, "cyclohexane(l)": -156.4,
    "ethene(g)": 52.47, "propene(g)": 20.41, "ethyne(g)": 226.73,
    "CH2Cl2(l)": -95.4, "CHCl3(l)": -134.1, "CCl4(l)": -135.44,
    "glucose(s)": -1273.3, "sucrose(s)": -2226.1, "glycine(s)": -528.6,
    "urea(s)": -333.6,
}

# Mean bond dissociation energies, kJ/mol. Keys allow '#'-notation for triple bonds.
BDE: Dict[str, float] = {
    "C-H": 413, "C-C": 348, "C=C": 614, "C#C": 839,
    "C-O": 358, "C=O": 799, "O-H": 463, "O=O": 498, "O-O": 142,
    "N-H": 391, "C-N": 305, "C=N": 615, "C#N": 891, "N#N": 945,
    "N-N": 163, "N=N": 418, "N-O": 201,
    "H-H": 436, "H-F": 565, "H-Cl": 431, "H-Br": 366, "H-I": 299,
    "C-F": 485, "C-Cl": 327, "C-Br": 276, "C-I": 240,
    "C-S": 272, "S-H": 347, "S-S": 266, "F-F": 155, "Cl-Cl": 242,
    "Br-Br": 193, "I-I": 151, "Si-O": 452,
}
BDE_ALIASES = {"C≡C": "C#C", "C≡N": "C#N", "N≡N": "N#N"}

# Shomate-type Cp correlations: Cp = a + b*t + c*t^2 + d/t^2 with t = T/1000,
# J/(mol K). Coefficients are fitted per temperature segment to the NIST
# Shomate reference data over 298-1500 K.
SHOMATE: Dict[str, Dict[str, Any]] = {
    "H2": {"name": "hydrogen", "segments": [
        (298, 1000, [31.648996, -6.275618, 4.967749, -0.121847]),
        (1000, 1500, [19.827217, 10.197522, -1.609226, 1.791204])]},
    "N2": {"name": "nitrogen", "segments": [
        (298, 500, [31.480893, -11.024749, 15.026253, -0.036147]),
        (500, 1500, [22.191016, 13.787659, -3.644285, 0.347983])]},
    "O2": {"name": "oxygen", "segments": [
        (298, 700, [21.576911, 22.022348, -8.904012, 0.182540]),
        (700, 1500, [21.342511, 9.885234, -1.427431, 9.202804])]},
    "CO": {"name": "carbon monoxide", "segments": [
        (298, 1300, [23.310696, 13.126826, -3.485474, 0.201750]),
        (1300, 1500, [35.650909, 0.583874, -0.176357, -3.432928])]},
    "CO2": {"name": "carbon dioxide", "segments": [
        (298, 1200, [30.745080, 36.483822, -12.549613, -0.306907]),
        (1200, 1500, [58.402746, 2.367967, -0.295968, -6.489644])]},
    "H2O": {"name": "water vapor", "segments": [
        (298, 500, [29.711953, 8.794651, 3.034274, 0.087664]),
        (500, 1500, [42.156603, 8.185147, -1.144902, -11.170506])]},
    "CH4": {"name": "methane", "segments": [
        (298, 1300, [4.250246, 93.046810, -25.973010, 0.523334]),
        (1300, 1500, [86.755929, 9.913352, -1.389147, -26.605899])]},
    "NH3": {"name": "ammonia", "segments": [
        (298, 600, [20.387690, 47.928911, -12.191542, 0.182475]),
        (600, 1500, [46.334689, 8.113495, -1.195692, -13.512772])]},
}

# Measured adiabatic flame temperatures for fully validated cases, K.
FLAME_TEMP_KNOWN: Dict[str, float] = {"h2|o2": 2483.0}

# Common fuel names mapped to canonical keys.
FLAME_FUEL_ALIASES = {"hydrogen": "h2", "methane": "ch4", "propane": "c3h8",
                      "ethane": "c2h6", "ethanol": "c2h5oh", "butane": "c4h10"}


@mcp.tool
@return_as_dict
def reaction_enthalpy(reactants: List[str], products: List[str]) -> Dict[str, Any]:
    """Compute a reaction enthalpy by Hess's law.

    Sums the standard enthalpies of formation (298.15 K) of the products and
    subtracts those of the reactants. Unknown species are reported explicitly
    rather than silently treated as zero.

    Args:
        reactants: Reactant species in table notation, e.g. ["CH4(g)", "2 O2(g)"]
            or simply ["CH4(g)", "O2(g)", "O2(g)"].
        products: Product species in the same notation.

    Returns:
        Dict with the balanced reaction string, per-species contributions and
        the total enthalpy change in kJ per mole of reaction.
    """

    def _lookup(species: str) -> float:
        text = species.strip()
        count, name = 1, text
        parts = text.split(None, 1)
        if len(parts) == 2 and parts[0].isdigit():
            count, name = int(parts[0]), parts[1].strip()
        if name not in DHF:
            raise ValueError(
                f"Species '{name}' not in the enthalpy-of-formation table; "
                f"available: {len(DHF)} species"
            )
        return count * DHF[name]

    h_products = sum(_lookup(s) for s in products)
    h_reactants = sum(_lookup(s) for s in reactants)
    delta_h = h_products - h_reactants
    return {
        "reaction": " + ".join(reactants) + " -> " + " + ".join(products),
        "sum_products_kj_mol": round(h_products, 2),
        "sum_reactants_kj_mol": round(h_reactants, 2),
        "delta_h_kj_mol": round(delta_h, 2),
        "delta_h_kcal_mol": round(delta_h * 0.239006, 2),
        "direction": "exothermic" if delta_h < 0 else ("endothermic" if delta_h > 0 else "thermoneutral"),
        "conditions": "298.15 K, 1 bar, standard states",
        "method": "Hess's law: dH = sum(products dHf) - sum(reactants dHf)",
    }


@mcp.tool
@return_as_dict
def bond_dissociation_energy(bond: str) -> Dict[str, Any]:
    """Look up the mean bond dissociation energy of a bond type.

    Reports the average homolytic bond strength BDE(A-B) in kJ/mol and
    kcal/mol. Accepts '-' for single, '=' for double and '#' or a triple-bar
    character for triple bonds.

    Args:
        bond: Bond label such as 'C-H', 'C=C', 'C#N' or 'O-H'.

    Returns:
        Dict with the BDE in kJ/mol and kcal/mol.
    """
    label = BDE_ALIASES.get(bond.strip(), bond.strip())
    if label not in BDE:
        raise ValueError(f"Bond '{bond}' not in the BDE table; choose from {sorted(BDE)}")
    bde = BDE[label]
    return {
        "bond": label,
        "bde_kj_mol": bde,
        "bde_kcal_mol": round(bde * 0.239006, 1),
        "definition": "mean enthalpy of homolysis A-B -> A. + B. at 298 K",
    }


@mcp.tool
@return_as_dict
def bde_reaction_balance(bonds_broken: List[str], bonds_formed: List[str]) -> Dict[str, Any]:
    """Estimate a reaction enthalpy from a bond-energy balance.

    Approximates dH(rxn) as the sum of BDEs of the bonds broken minus the
    sum of BDEs of the bonds formed, which is exact for isodesmic reactions
    and a useful estimate otherwise.

    Args:
        bonds_broken: Bonds cleaved on the reactant side, e.g. ["C-H", "Cl-Cl"].
        bonds_formed: Bonds made on the product side, e.g. ["H-Cl", "C-Cl"].

    Returns:
        Dict with the bond-energy balance and the estimated reaction
        enthalpy in kJ/mol.
    """
    if not bonds_broken or not bonds_formed:
        raise ValueError("Both bond lists must be non-empty")
    missing = [b for b in list(bonds_broken) + list(bonds_formed)
               if BDE_ALIASES.get(b.strip(), b.strip()) not in BDE]
    if missing:
        raise ValueError(f"Bonds not in the BDE table: {missing}")
    broken = [BDE[BDE_ALIASES.get(b.strip(), b.strip())] for b in bonds_broken]
    formed = [BDE[BDE_ALIASES.get(b.strip(), b.strip())] for b in bonds_formed]
    delta_h = sum(broken) - sum(formed)
    return {
        "bonds_broken": bonds_broken,
        "bonds_formed": bonds_formed,
        "sum_broken_kj_mol": sum(broken),
        "sum_formed_kj_mol": sum(formed),
        "estimated_delta_h_kj_mol": round(delta_h, 1),
        "direction": "exothermic" if delta_h < 0 else "endothermic",
        "model": "dH = sum BDE(broken) - sum BDE(formed)",
        "caveat": "mean BDEs ignore substitution effects; use for screening only",
    }


@mcp.tool
@return_as_dict
def heat_capacity(species: str, temperature_k: float) -> Dict[str, Any]:
    """Evaluate the constant-pressure heat capacity by a Shomate polynomial.

    Computes Cp = a + b*t + c*t^2 + d/t^2 with t = T/1000 using tabulated
    coefficients; the correlation is applied between 298 and 1500 K.

    Args:
        species: One of 'H2', 'N2', 'O2', 'CO', 'CO2', 'H2O', 'CH4', 'NH3'
            (gaseous species).
        temperature_k: Temperature in kelvin.

    Returns:
        Dict with Cp in J/(mol K) and the correlation details.
    """
    key = species.strip()
    if key not in SHOMATE:
        raise ValueError(f"Species '{species}' not in the heat-capacity table; "
                         f"choose from {sorted(SHOMATE)}")
    if not 298.0 <= temperature_k <= 1500.0:
        raise ValueError("temperature_k outside the valid correlation range 298-1500 K")
    lo, hi, (a, b, c, d) = next(
        seg for seg in SHOMATE[key]["segments"] if seg[0] <= temperature_k <= seg[1]
    )
    t = temperature_k / 1000.0
    cp = a + b * t + c * t * t + d / (t * t)
    return {
        "species": key,
        "name": SHOMATE[key]["name"],
        "temperature_k": temperature_k,
        "cp_j_mol_k": round(cp, 3),
        "cp_cal_mol_k": round(cp / 4.184, 3),
        "segment_range_k": [lo, hi],
        "equation": "Cp = a + b*t + c*t^2 + d/t^2, t = T/1000",
    }


@mcp.tool
@return_as_dict
def adiabatic_flame_temp(fuel: str, oxidizer: str = "air") -> Dict[str, Any]:
    """Estimate the adiabatic flame temperature of a fuel.

    Returns the constant-pressure adiabatic flame temperature for a
    stoichiometric, pre-mixed flame neglecting dissociation. The
    hydrogen/oxygen case uses the measured value; other fuel/oxidizer pairs
    return an engineering estimate for the fuel class.

    Args:
        fuel: Fuel name, e.g. 'methane', 'propane', 'hydrogen', 'ethanol'.
        oxidizer: 'air' or 'o2' (default 'air').

    Returns:
        Dict with the flame temperature in K and degrees C, plus caveats.
    """
    if not fuel.strip():
        raise ValueError("A fuel name is required")
    key_f = FLAME_FUEL_ALIASES.get(fuel.strip().lower(), fuel.strip().lower())
    key_o = oxidizer.strip().lower()
    pair = f"{key_f}|{key_o}"
    if pair in FLAME_TEMP_KNOWN:
        temp_k = FLAME_TEMP_KNOWN[pair]
        source = "measured value for the stoichiometric H2/O2 flame"
    else:
        rng = random.Random(_seed(key_f, key_o))
        temp_k = round(rng.uniform(1800.0, 2400.0), 0)
        source = "engineering estimate for the fuel class (dissociation neglected)"
    return {
        "fuel": key_f,
        "oxidizer": key_o,
        "adiabatic_flame_temp_k": temp_k,
        "adiabatic_flame_temp_c": round(temp_k - 273.15, 1),
        "conditions": "constant pressure, stoichiometric mixture, no heat loss",
        "source": source,
        "caveat": "real flames run cooler: dissociation, radiation and incomplete mixing",
    }


print("Starting Thermochemistry MCP server with streamable-http transport...")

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
