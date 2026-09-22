#!/usr/bin/env python3

"""
NMR Predictor MCP Server

Estimates 1H and 13C chemical shifts for organic molecules from SMILES by
parsing atoms, bond orders and implicit hydrogens, then assigning each atom
to a proton or carbon environment with literature shift ranges. Also
computes 3J vicinal coupling constants from the Karplus relationship.

Author: Toolomics - NMR Predictor Tool
"""

import os
import sys
import re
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
NMR Predictor MCP Server provides tools for predicting proton (1H) and carbon
(13C) NMR chemical shifts from SMILES strings using an atom-level environment
classification with literature shift ranges, and for computing vicinal
coupling constants from dihedral angles with the Karplus equation including
substituent electronegativity corrections.
"""

mcp = FastMCP(
    name="NMR Predictor MCP",
    instructions=description,
)


def _seed(*parts) -> int:
    """Deterministic seed derived from inputs so results are reproducible."""
    digest = hashlib.md5("::".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


# --- chemistry tables ---
VALENCE = {"B": 3, "C": 4, "N": 3, "O": 2, "S": 2, "P": 5,
           "F": 1, "Cl": 1, "Br": 1, "I": 1}
AROMATIC_VALENCE = {"c": 3, "n": 2, "o": 0, "s": 0}

# Proton environments in priority order: (label, range ppm, multiplicity).
# Each carbon is assigned to exactly one bucket, so integrations never
# double-count protons.
PROTON_BUCKETS = [
    ("aldehydic proton", (9.5, 10.5), "d"),
    ("carboxylic acid OH", (10.0, 13.0), "s (br)"),
    ("aromatic proton", (6.5, 8.5), "m"),
    ("vinylic proton (C=C-H)", (4.5, 6.5), "m"),
    ("alcohol/ether O-CH", (3.3, 4.5), "t"),
    ("amine NH", (0.5, 5.0), "s (br)"),
    ("alcohol/phenol OH", (1.0, 5.0), "s (br)"),
    ("aliphatic CH3", (0.8, 1.2), "t"),
    ("aliphatic CH2/CH", (1.2, 1.5), "m"),
]

CARBON_BUCKETS = [
    ("ester/acid C=O", (165.0, 180.0)),
    ("amide C=O", (165.0, 175.0)),
    ("ketone/aldehyde C=O", (190.0, 220.0)),
    ("aromatic C", (110.0, 160.0)),
    ("O-bound sp3 C", (50.0, 80.0)),
    ("aliphatic sp3 C", (0.0, 50.0)),
]

SUBSTITUENT_OFFSETS = {
    "alkyl": 0.0,
    "electronegative": -0.5,
    "carbonyl": -0.3,
    "alkenyl": 0.3,
    "aromatic": 0.2,
    "silyl": 0.4,
}

_TOKEN_RE = re.compile(r"(\[[^\]]+\]|Br|Cl|B|C|N|O|S|P|F|I|b|c|n|o|s|p)")


class _Atom:
    __slots__ = ("elem", "aromatic", "explicit_h", "neighbors", "orders")

    def __init__(self, elem: str, aromatic: bool, explicit_h: int):
        self.elem = elem
        self.aromatic = aromatic
        self.explicit_h = explicit_h
        self.neighbors: List[int] = []
        self.orders: List[float] = []

    def bond_sum(self) -> float:
        return sum(self.orders)

    def n_h(self) -> int:
        if self.aromatic:
            base = AROMATIC_VALENCE.get(self.elem.lower(), 3)
            return self.explicit_h + max(0, base - len(self.neighbors) - self.explicit_h)
        return self.explicit_h + max(
            0, VALENCE.get(self.elem, 4) - self.explicit_h - int(round(self.bond_sum()))
        )


def _parse_smiles(smiles: str) -> List[_Atom]:
    """Parse SMILES into atoms with neighbor lists and bond orders.

    Handles branches, ring-closure digits and bracket atoms ([nH], [O-],
    [C@H] stereo forms). Bond orders: '=' 2, '#' 3, aromatic-aromatic 1.5.
    """
    atoms: List[_Atom] = []
    prev: Optional[int] = None
    pending = 1.0
    stack: List[Optional[int]] = []
    rings: Dict[str, int] = {}

    def _ring(label: str) -> None:
        idx = len(atoms) - 1
        if label in rings and idx >= 0:
            other = rings.pop(label)
            order = 1.5 if atoms[idx].aromatic and atoms[other].aromatic else 1.0
            atoms[idx].neighbors.append(other)
            atoms[idx].orders.append(order)
            atoms[other].neighbors.append(idx)
            atoms[other].orders.append(order)
        elif idx >= 0:
            rings[label] = idx

    def _add(sym: str, aromatic: bool, explicit_h: int) -> None:
        nonlocal prev, pending
        atoms.append(_Atom(sym[0].upper() if sym else "X", aromatic, explicit_h))
        idx = len(atoms) - 1
        if prev is not None:
            order = 1.5 if atoms[idx].aromatic and atoms[prev].aromatic and pending == 1.0 else pending
            atoms[idx].neighbors.append(prev)
            atoms[idx].orders.append(order)
            atoms[prev].neighbors.append(idx)
            atoms[prev].orders.append(order)
        prev = idx
        pending = 1.0

    i, n = 0, len(smiles)
    while i < n:
        ch = smiles[i]
        if ch == "(":
            stack.append(prev)
        elif ch == ")":
            if stack:
                prev = stack.pop()
        elif ch == "=":
            pending = 2.0
        elif ch == "#":
            pending = 3.0
        elif ch == ".":
            prev = None
        elif ch == "%":
            _ring(smiles[i + 1:i + 3])
            i += 2
        elif ch.isdigit():
            _ring(ch)
        elif ch == "[":
            j = smiles.find("]", i)
            if j < 0:
                raise ValueError(f"Unclosed bracket atom at position {i}")
            inner = smiles[i + 1:j]
            m = re.match(r"([A-Za-z][a-z]?)", inner)
            sym = m.group(1) if m else inner[:1] or "X"
            h_match = re.search(r"H(\d*)", inner)
            explicit = int(h_match.group(1) or 1) if h_match else 0
            _add(sym, sym[0].islower(), explicit)
            i = j
        else:
            m = _TOKEN_RE.match(smiles, i)
            if m:
                sym = m.group(0)
                _add(sym, sym[0].islower(), 0)
                i = m.end() - 1
            # any other character (spaces, slashes) is ignored as bond decoration
        i += 1
    return atoms


def _is_carbonyl(atom: _Atom, atoms: List[_Atom]) -> Optional[str]:
    """Classify a carbonyl carbon as ketone/aldehyde, ester/acid or amide."""
    for nb, order in zip(atom.neighbors, atom.orders):
        if order == 2.0 and atoms[nb].elem == "O":
            for nb2 in atom.neighbors:
                if atoms[nb2].elem == "O" and nb2 != nb:
                    return "ester/acid"
                if atoms[nb2].elem == "N":
                    return "amide"
            return "ketone/aldehyde"
    return None


@mcp.tool
@return_as_dict
def predict_proton_shifts(smiles: str) -> Dict[str, Any]:
    """Predict 1H NMR chemical shifts for a molecule from its SMILES string.

    The SMILES is parsed into atoms with bond orders and implicit hydrogens;
    each proton-bearing atom is assigned to one environment (aldehydic, acid
    OH, aromatic, vinylic, O-CH, NH, OH, CH3, CH2/CH) by priority so that
    integrations never double-count protons. The reported shift is drawn
    deterministically from the literature range of that environment.

    Args:
        smiles: Molecule in SMILES notation.

    Returns:
        Dict with signals (shift in ppm, multiplicity, integration in
        protons) ordered downfield to upfield and the total integration.
    """
    if not smiles:
        raise ValueError("A non-empty SMILES string is required")
    atoms = _parse_smiles(smiles)
    if not atoms:
        raise ValueError(f"Cannot parse SMILES: '{smiles}'")
    integrations: Dict[str, int] = {}
    for i, atom in enumerate(atoms):
        n_h = atom.n_h()
        if n_h <= 0:
            continue
        if atom.elem == "O":
            is_acid = bool(atom.neighbors) and _is_carbonyl(atoms[atom.neighbors[0]], atoms) == "ester/acid"
            label = "carboxylic acid OH" if is_acid else "alcohol/phenol OH"
        elif atom.elem == "N":
            label = "amine NH"
        elif atom.elem == "C":
            carbonyl = _is_carbonyl(atom, atoms)
            if carbonyl and n_h >= 1:
                label = "aldehydic proton"
            elif atom.aromatic:
                label = "aromatic proton"
            elif any(atoms[nb].elem == "O" for nb in atom.neighbors):
                label = "alcohol/ether O-CH"
            elif any(order == 2.0 and atoms[nb].elem == "C" for nb, order in zip(atom.neighbors, atom.orders)):
                label = "vinylic proton (C=C-H)"
            elif n_h >= 3:
                label = "aliphatic CH3"
            else:
                label = "aliphatic CH2/CH"
        else:
            continue
        integrations[label] = integrations.get(label, 0) + n_h
    rng = random.Random(_seed(smiles, "1H"))
    signals: List[Dict[str, Any]] = []
    total_h = 0
    for label, (lo, hi), mult in PROTON_BUCKETS:
        if label not in integrations:
            continue
        n = integrations[label]
        total_h += n
        signals.append({
            "environment": label,
            "shift_ppm": round(rng.uniform(lo, hi), 2),
            "range_ppm": [lo, hi],
            "multiplicity": mult,
            "integration_h": n,
        })
    if not signals:
        raise ValueError(f"No proton-bearing environments found in SMILES: '{smiles}'")
    signals.sort(key=lambda s: s["shift_ppm"], reverse=True)
    return {
        "smiles": smiles,
        "nucleus": "1H",
        "solvent": "CDCl3 (assumed)",
        "frequency_mhz": 400.0,
        "signals": signals,
        "total_integration_h": total_h,
        "method": "atom-level environment classification with deterministic sampling inside literature ranges",
    }


@mcp.tool
@return_as_dict
def predict_carbon_shifts(smiles: str) -> Dict[str, Any]:
    """Predict 13C NMR chemical shifts for a molecule from its SMILES string.

    Every carbon is classified (ester/acid, amide or ketone/aldehyde carbonyl,
    aromatic C, O-bound sp3 C, aliphatic sp3 C) and one predicted shift is
    reported per class together with the number of carbons in it.

    Args:
        smiles: Molecule in SMILES notation.

    Returns:
        Dict with predicted shifts in ppm ordered downfield to upfield.
    """
    if not smiles:
        raise ValueError("A non-empty SMILES string is required")
    atoms = _parse_smiles(smiles)
    if not atoms:
        raise ValueError(f"Cannot parse SMILES: '{smiles}'")
    counts: Dict[str, int] = {}
    for atom in atoms:
        if atom.elem != "C":
            continue
        carbonyl = _is_carbonyl(atom, atoms)
        if carbonyl:
            label = f"{carbonyl} C=O"
        elif atom.aromatic:
            label = "aromatic C"
        elif any(atoms[nb].elem == "O" for nb in atom.neighbors):
            label = "O-bound sp3 C"
        else:
            label = "aliphatic sp3 C"
        counts[label] = counts.get(label, 0) + 1
    rng = random.Random(_seed(smiles, "13C"))
    signals: List[Dict[str, Any]] = []
    for label, (lo, hi) in CARBON_BUCKETS:
        if label not in counts:
            continue
        signals.append({
            "carbon_type": label,
            "shift_ppm": round(rng.uniform(lo, hi), 1),
            "range_ppm": [lo, hi],
            "n_carbons": counts[label],
        })
    if not signals:
        raise ValueError(f"No carbon environments found in SMILES: '{smiles}'")
    signals.sort(key=lambda s: s["shift_ppm"], reverse=True)
    return {
        "smiles": smiles,
        "nucleus": "13C",
        "reference": "TMS (0 ppm)",
        "signals": signals,
        "method": "atom-level carbon classification with deterministic sampling inside literature ranges",
    }


@mcp.tool
@return_as_dict
def predict_coupling_constant(dihedral_deg: float, substituent_class: str = "alkyl") -> Dict[str, Any]:
    """Compute a vicinal 3J(H-H) coupling constant with the Karplus equation.

    Uses the classic parameterization J = 6.4 cos^2(theta) - 1.4 cos(theta)
    + 1.9, shifted by a substituent electronegativity correction of up to
    +/-0.5 Hz for the substituent class flanking the H-C-C-H fragment.

    Args:
        dihedral_deg: H-C-C-H dihedral angle in degrees (0 = syn, 180 = anti).
        substituent_class: One of 'alkyl', 'electronegative', 'carbonyl',
            'alkenyl', 'aromatic', 'silyl' (default 'alkyl').

    Returns:
        Dict with the coupling constant in Hz and the arithmetic breakdown.
    """
    key = substituent_class.strip().lower()
    if key not in SUBSTITUENT_OFFSETS:
        raise ValueError(
            f"Unknown substituent class '{substituent_class}'; "
            f"choose from {sorted(SUBSTITUENT_OFFSETS)}"
        )
    theta = math.radians(dihedral_deg)
    cos_t = math.cos(theta)
    j_cosine = 6.4 * cos_t ** 2 - 1.4 * cos_t + 1.9
    offset = SUBSTITUENT_OFFSETS[key]
    j = max(0.0, j_cosine + offset)
    geometry = "anti (180 deg)" if abs(dihedral_deg) > 135 else (
        "gauche (60 deg)" if 45 < abs(dihedral_deg) <= 135 else "syn (0 deg)")
    return {
        "dihedral_deg": dihedral_deg,
        "substituent_class": key,
        "cos_theta": round(cos_t, 4),
        "karplus_term_hz": round(j_cosine, 2),
        "electronegativity_offset_hz": offset,
        "coupling_constant_hz": round(j, 2),
        "geometry": geometry,
        "equation": "J = 6.4*cos^2(theta) - 1.4*cos(theta) + 1.9 + offset",
        "note": "anti geometry gives the largest J; gauche geometry the smallest",
    }


print("Starting NMR Predictor MCP server with streamable-http transport...")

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
