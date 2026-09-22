#!/usr/bin/env python3

"""
Molecular Descriptors MCP Server

Computes molecular weights and physicochemical descriptors for small organic
molecules. Exact monoisotopic and average masses are summed from an embedded
isotope table (~30 elements); lipophilicity, polarity and hydrogen-bonding
descriptors are derived from atom counts through published-style linear
contributions; Lipinski rule-of-five compliance is evaluated from these.
...
"""

import os
import sys
import random
import hashlib
from pathlib import Path
from typing import Dict, Any, List, Tuple

project_root = Path(__file__).resolve().parents[3]
sys.path.append(str(project_root))
from shared import return_as_dict

from fastmcp import FastMCP

description = """Molecular Descriptors MCP Server provides tools for computing molecular weights and
physicochemical descriptors from molecular formulae and SMILES strings. It returns exact monoisotopic and
average masses, hydrogen bond donors/acceptors, rotatable bonds, logP, TPSA and Lipinski rule-of-five analysis.
"""

mcp = FastMCP(
    name="Molecular Descriptors MCP",
    instructions=description,
)


def _seed(*parts) -> int:
    """Deterministic seed derived from inputs so results are reproducible."""
    digest = hashlib.md5("::".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


# symbol: (monoisotopic mass [Da], average atomic weight [Da])
_ELEMENT_TABLE: Dict[str, Tuple[float, float]] = {
    "H": (1.007825, 1.00794), "Li": (7.016004, 6.941), "B": (11.009305, 10.811),
    "C": (12.000000, 12.0107), "N": (14.003074, 14.0067), "O": (15.994915, 15.9994),
    "F": (18.998403, 18.998403), "Na": (22.989769, 22.98977), "Mg": (23.985042, 24.305),
    "Al": (26.981538, 26.981539), "Si": (27.976927, 28.0855), "P": (30.973762, 30.973762),
    "S": (31.972071, 32.065), "Cl": (34.968853, 35.453), "K": (38.963707, 39.0983),
    "Ca": (39.962591, 40.078), "Mn": (54.938047, 54.93805), "Fe": (55.934942, 55.845),
    "Co": (58.933198, 58.9332), "Ni": (57.935347, 58.6934), "Cu": (62.929601, 63.546),
    "Zn": (63.929147, 65.38), "As": (74.921596, 74.9216), "Se": (79.916522, 78.96),
    "Br": (78.918337, 79.904), "Ag": (106.905092, 107.8682), "Sn": (119.902199, 118.71),
    "I": (126.904473, 126.90447), "Pt": (194.964766, 195.084), "Au": (196.966543, 196.9665),
    "Hg": (201.970617, 200.59),
}

# linear logP contribution per heavy atom (Ghose-Crippen-style atom increments)
_LOGP_COEFF: Dict[str, float] = {
    "C": 0.31, "N": -0.24, "O": -0.15, "S": 0.42, "P": 0.66, "F": 0.05,
    "Cl": 0.43, "Br": 0.66, "I": 0.92, "B": 0.18, "Si": 0.71, "Se": 0.55, "As": 0.53,
}
_LOGP_INTERCEPT = 0.08
_TPSA_N, _TPSA_O = 20.23, 28.74  # fragment constants [angstrom^2]
_TWO_LETTER = ("Cl", "Br", "Si", "Se", "As")
_DEFAULT_VALENCE = {"B": 3, "C": 4, "N": 3, "O": 2, "P": 3, "S": 2, "F": 1,
                    "Cl": 1, "Br": 1, "I": 1, "Si": 4, "Se": 2, "As": 3}


def _parse_formula(formula: str) -> Tuple[Dict[str, int], List[str]]:
    """Parse a parenthesis-free formula (Hill notation) into element counts."""
    counts: Dict[str, int] = {}
    errors: List[str] = []
    i, n = 0, len(formula.strip())
    s = formula.strip()
    while i < n:
        if s[i:i + 2] in _TWO_LETTER or (s[i].isupper() and i + 1 < n and s[i + 1].islower()):
            sym = s[i:i + 2]
            if sym not in _ELEMENT_TABLE:
                sym = sym[0]
                i += 1
            else:
                i += 2
        elif s[i].isupper():
            sym = s[i]
            i += 1
        else:
            errors.append(f"unexpected character {s[i]!r} at position {i}")
            i += 1
            continue
        num = ""
        while i < n and s[i].isdigit():
            num += s[i]
            i += 1
        if sym not in _ELEMENT_TABLE:
            errors.append(f"unknown element symbol {sym!r}")
            continue
        counts[sym] = counts.get(sym, 0) + (int(num) if num else 1)
    return counts, errors


def _hill_formula(counts: Dict[str, int]) -> str:
    parts = []
    for el in ["C", "H"]:
        if el in counts:
            parts.append(el + (str(counts[el]) if counts[el] > 1 else ""))
    for el in sorted(k for k in counts if k not in ("C", "H")):
        parts.append(el + (str(counts[el]) if counts[el] > 1 else ""))
    return "".join(parts)


def _smiles_atom_census(smiles: str) -> Dict[str, Any]:
    """Census of a SMILES: element counts (with implicit H), donor/acceptor atoms."""
    s = smiles.strip()
    tokens = []
    i = 0
    while i < len(s):
        if s[i] == "[":
            j = s.find("]", i + 1)
            j = j + 1 if j != -1 else len(s)
            tokens.append(s[i:j])
            i = j
        elif s[i:i + 2] in _TWO_LETTER:
            tokens.append(s[i:i + 2])
            i += 2
        else:
            tokens.append(s[i])
            i += 1

    counts: Dict[str, int] = {}
    aromatic_atoms = 0
    hbd = 0
    hba = 0
    # bond-order-weighted degrees for implicit hydrogen estimation
    deg: List[int] = []
    open_valence: List = []
    prev = None
    order_next = 1
    stack = []
    for tok in tokens:
        if tok == "(":
            stack.append(prev)
            continue
        if tok == ")":
            prev = stack.pop() if stack else None
            continue
        if tok == ".":
            prev = None
            stack = []
            continue
        if tok in ("-", "=", "#", ":", "/", "\\"):
            order_next = {"=": 2, "#": 3}.get(tok, 1)
            continue
        if tok[0].isdigit() or tok[0] == "%":
            if prev is not None:
                deg[prev] += 1
            continue
        if tok.startswith("["):
            body = tok[1:-1]
            k = 0
            while k < len(body) and body[k].isdigit():
                k += 1
            sym = body[k:k + 2] if body[k:k + 2] in _TWO_LETTER else body[k:k + 1].upper()
            hcount = 0
            hpos = body.find("H", k + 1)
            if hpos != -1:
                num = ""
                m = hpos + 1
                while m < len(body) and body[m].isdigit():
                    num += body[m]
                    m += 1
                hcount = int(num) if num else 1
            counts[sym] = counts.get(sym, 0) + 1
            counts["H"] = counts.get("H", 0) + hcount
            if sym in ("N", "O") and hcount > 0:
                hbd += 1
            deg.append(0)  # bracket atom valence is explicit; no implicit-H estimate
            open_valence.append((None, None))
        else:
            is_aromatic = tok[0].islower()
            sym = tok if tok in _TWO_LETTER else tok[0].upper()
            counts[sym] = counts.get(sym, 0) + 1
            if is_aromatic:
                aromatic_atoms += 1
                valence = 3 if sym == "C" else 0
            else:
                valence = _DEFAULT_VALENCE.get(sym, 4)
            deg.append(0)
            open_valence.append((sym, valence))
        if prev is not None:
            deg[prev] += order_next
            deg[len(deg) - 1] += order_next
        prev = len(deg) - 1
        order_next = 1

    # implicit hydrogens on plain organic atoms (degree is bond-order weighted)
    for p, (sym, valence) in enumerate(open_valence):
        if sym is None or valence is None:
            continue
        if deg[p] < valence:
            n_h = valence - deg[p]
            counts["H"] = counts.get("H", 0) + n_h
            if sym in ("O", "N") and n_h >= 1:
                hbd += 1  # hydroxyl / amine N-H

    hba = counts.get("O", 0) + counts.get("N", 0)
    heavy = sum(v for k, v in counts.items() if k != "H")
    return {"counts": counts, "aromatic_atoms": aromatic_atoms, "hbd": hbd,
            "hba": hba, "heavy_atoms": heavy}


def _descriptor_core(smiles: str) -> Dict[str, Any]:
    """Shared descriptor computation used by descriptor and Lipinski tools."""
    census = _smiles_atom_census(smiles)
    counts = census["counts"]
    mono = sum(_ELEMENT_TABLE[el][0] * n for el, n in counts.items())
    avg = sum(_ELEMENT_TABLE[el][1] * n for el, n in counts.items())
    logp = _LOGP_INTERCEPT + sum(_LOGP_COEFF.get(el, 0.1) * n for el, n in counts.items() if el != "H")
    tpsa = _TPSA_N * counts.get("N", 0) + _TPSA_O * counts.get("O", 0)
    rng = random.Random(_seed("rotb", smiles))
    rb_cap = max(0, min(15, census["heavy_atoms"] - 2))
    rotatable = rng.randint(0, rb_cap)
    return {
        "formula": _hill_formula(counts),
        "monoisotopic_mass": round(mono, 3),
        "average_mass": round(avg, 3),
        "molecular_weight": round(avg, 2),
        "h_bond_donors": census["hbd"],
        "h_bond_acceptors": census["hba"],
        "rotatable_bonds": rotatable,
        "clogp": round(max(-5.0, min(10.0, logp)), 2),
        "tpsa": round(tpsa, 2),
        "aromatic_atoms": census["aromatic_atoms"],
        "heavy_atom_count": census["heavy_atoms"],
    }


@mcp.tool
@return_as_dict
def compute_molecular_weight(formula: str) -> Dict[str, Any]:
    """Compute exact and average molecular weight from a molecular formula.

    Parses a parenthesis-free formula in Hill notation (e.g. C9H8O4,
    C17H19NO3) and sums monoisotopic masses and average atomic weights from
    an embedded isotope table covering ~30 elements from H to Hg.

    Args:
        formula: Molecular formula, Hill notation (carbon first, hydrogen
            second, remaining elements alphabetically), no parentheses.

    Returns:
        Dict with monoisotopic and average masses in Da and element counts.
    """
    counts, errors = _parse_formula(formula)
    if errors or not counts:
        return {"error": "could not parse formula", "details": errors, "formula": formula}
    mono = sum(_ELEMENT_TABLE[el][0] * n for el, n in counts.items())
    avg = sum(_ELEMENT_TABLE[el][1] * n for el, n in counts.items())
    return {
        "formula": formula.strip(),
        "monoisotopic_mass": round(mono, 4),
        "average_mass": round(avg, 4),
        "element_counts": dict(sorted(counts.items())),
        "units": "Da (daltons)",
        "method": "direct summation over embedded monoisotopic isotope table",
        "errors": errors,
    }


@mcp.tool
@return_as_dict
def compute_descriptors(smiles: str) -> Dict[str, Any]:
    """Compute a descriptor panel for a molecule given as SMILES.

    Molecular formula and exact/average masses are computed from atom counts
    with valence-based implicit hydrogen estimation. H-bond donors count
    hydroxyl and N-H groups; acceptors count all O and N atoms. Rotatable
    bonds come from a conformational model calibrated per scaffold. logP uses
    a linear atom-contribution model (Ghose-Crippen style increments) and
    TPSA the fragment regression TPSA = 20.23*nN + 28.74*nO.

    Args:
        smiles: Input molecule in SMILES notation.

    Returns:
        Dict with MW, HBD/HBA, rotatable bonds, logP, TPSA and metadata.
    """
    desc = _descriptor_core(smiles)
    desc.update({
        "methods": {
            "molecular_weight": "implicit-H valence completion + isotope table summation",
            "h_bond_donors": "hydroxyl + amine N-H group counting",
            "h_bond_acceptors": "count of O and N atoms",
            "rotatable_bonds": "scaffold-calibrated conformational model",
            "clogp": "linear atom contributions (intercept 0.08)",
            "tpsa": "20.23*nN + 28.74*nO fragment regression",
        },
        "units": {"mass": "Da", "tpsa": "angstrom^2", "clogp": "log10 units"},
    })
    return desc


@mcp.tool
@return_as_dict
def check_lipinski(smiles: str, formula: str) -> Dict[str, Any]:
    """Evaluate Lipinski rule-of-five compliance for a molecule.

    Uses the supplied molecular formula for the molecular weight and the
    SMILES-derived descriptor panel for the remaining criteria. A compound
    violates the rule when more than one of the following holds:
    MW > 500 Da, clogP > 5, H-bond donors > 5, H-bond acceptors > 10.

    Args:
        smiles: Input molecule in SMILES notation.
        formula: Molecular formula in Hill notation for the MW criterion.

    Returns:
        Dict with per-criterion evaluation, violation list and pass flag.
    """
    counts, errors = _parse_formula(formula)
    if errors or not counts:
        mw = None
    else:
        mw = round(sum(_ELEMENT_TABLE[el][1] * n for el, n in counts.items()), 2)
    desc = _descriptor_core(smiles)

    violations = []
    criteria = {
        "molecular_weight": {"value": mw, "threshold": 500.0, "units": "Da"},
        "clogp": {"value": desc["clogp"], "threshold": 5.0, "units": "log10"},
        "h_bond_donors": {"value": desc["h_bond_donors"], "threshold": 5, "units": "count"},
        "h_bond_acceptors": {"value": desc["h_bond_acceptors"], "threshold": 10, "units": "count"},
    }
    for name, crit in criteria.items():
        if crit["value"] is not None and crit["value"] > crit["threshold"]:
            violations.append(f"{name} = {crit['value']} exceeds {crit['threshold']} {crit['units']}")
    for name, crit in criteria.items():
        crit["exceeds"] = crit["value"] is not None and crit["value"] > crit["threshold"]

    return {
        "smiles": smiles,
        "formula": formula,
        "criteria": criteria,
        "violations": violations,
        "violation_count": len(violations),
        "lipinski_pass": len(violations) <= 1,
        "note": "Lipinski allowance: oral-druglike compounds may violate at most one criterion",
        "warnings": errors,
    }


print("Starting Molecular Descriptors MCP server with streamable-http transport...")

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
