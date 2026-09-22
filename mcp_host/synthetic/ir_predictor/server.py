#!/usr/bin/env python3

"""
Infrared Spectroscopy MCP Server

Predicts characteristic IR absorption bands for organic molecules from SMILES
using a functional-group frequency table, interprets observed wavenumbers
against the same table with distance-based confidence, and compares two
spectra by band pairing and binned-vector cosine similarity.

Author: Toolomics - Infrared Spectroscopy Tool
"""

import os
import sys
import re
import math
import random
import hashlib
from pathlib import Path
from typing import Dict, Any, List

project_root = Path(__file__).resolve().parents[3]
sys.path.append(str(project_root))
from shared import return_as_dict

from fastmcp import FastMCP

description = """
Infrared Spectroscopy MCP Server provides tools for predicting characteristic
IR absorption bands of organic molecules from SMILES, interpreting observed
wavenumbers against a functional-group frequency table, and quantitatively
comparing two IR spectra via band matching and cosine similarity.
"""

mcp = FastMCP(
    name="Infrared Spectroscopy MCP",
    instructions=description,
)


def _seed(*parts) -> int:
    """Deterministic seed derived from inputs so results are reproducible."""
    digest = hashlib.md5("::".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


# --- master frequency table ---
BAND_TABLE = [
    ("O-H stretch (alcohol/phenol)", 3200, 3600, "strong", "broad", r"(?<![)=])O(?![\]])"),
    ("O-H stretch (carboxylic acid)", 2500, 3300, "strong", "very broad", r"C\(=O\)O|OC\(=O\)"),
    ("N-H stretch", 3300, 3500, "medium", "sharp", r"N(?=$|\))|\[NH"),
    ("terminal alkyne =C-H stretch", 3200, 3300, "medium", "sharp", r"C#C\[H\]|#C$"),
    ("alkene =C-H stretch", 3020, 3100, "medium", "sharp", r"C=C|c"),
    ("sp3 C-H stretch", 2850, 2960, "medium", "sharp", r"C"),
    ("aldehyde C-H (Fermi doublet)", 2720, 2820, "weak", "doublet", r"C=O(?=$|\))"),
    ("C#C stretch", 2100, 2260, "weak", "sharp", r"C#C"),
    ("C#N stretch", 2210, 2260, "medium", "sharp", r"C#N"),
    ("C=O stretch (ester)", 1735, 1750, "strong", "sharp", r"C\(=O\)O|OC\(=O\)"),
    ("C=O stretch (aldehyde)", 1720, 1740, "strong", "sharp", r"C=O(?=$|\))"),
    ("C=O stretch (ketone)", 1705, 1725, "strong", "sharp", r"C\(=O\)(?!O|N|S)"),
    ("C=O stretch (amide)", 1650, 1690, "strong", "sharp", r"C\(=O\)N"),
    ("C=C stretch (alkene)", 1620, 1680, "medium", "sharp", r"C=C"),
    ("aromatic ring C=C stretches", 1450, 1600, "medium", "multiple bands", r"c"),
    ("C-O stretch", 1050, 1300, "strong", "broad", r"OC(?!\(=O)|CO(?!=)|Oc|cO"),
    ("C-Cl stretch", 600, 800, "strong", "sharp", r"Cl"),
    ("C-Br stretch", 500, 650, "strong", "sharp", r"Br"),
]


@mcp.tool
@return_as_dict
def predict_ir_bands(smiles: str) -> Dict[str, Any]:
    """Predict characteristic IR absorption bands for a molecule.

    Functional groups are detected from SMILES substructure heuristics and
    matched against a group-frequency table. Each predicted band reports a
    wavenumber drawn deterministically inside the literature range for that
    vibration, its expected intensity, shape and assignment.

    Args:
        smiles: Molecule in SMILES notation.

    Returns:
        Dict with predicted bands sorted by decreasing wavenumber (cm-1).
    """
    if not smiles:
        raise ValueError("A non-empty SMILES string is required")
    rng = random.Random(_seed(smiles))
    bands: List[Dict[str, Any]] = []
    for assignment, lo, hi, intensity, shape, trigger in BAND_TABLE:
        if trigger and re.search(trigger, smiles):
            bands.append({
                "wavenumber_cm1": round(rng.uniform(lo, hi)),
                "range_cm1": [lo, hi],
                "intensity": intensity,
                "shape": shape,
                "assignment": assignment,
            })
    if not bands:
        raise ValueError(f"No recognizable functional groups in SMILES: '{smiles}'")
    bands.sort(key=lambda b: b["wavenumber_cm1"], reverse=True)
    return {
        "smiles": smiles,
        "technique": "ATR-FTIR (assumed)",
        "resolution_cm1": 4,
        "bands": bands,
        "n_bands": len(bands),
        "units": {"wavenumber": "cm-1"},
        "method": "group-frequency table triggered by SMILES substructure",
    }


@mcp.tool
@return_as_dict
def interpret_ir_band(wavenumber: float, tolerance: float = 60.0) -> Dict[str, Any]:
    """Interpret an observed IR wavenumber against functional-group frequency ranges.

    Candidate assignments are ranked by distance from the queried wavenumber
    to each table range; confidence decays linearly with distance and is
    reported only within the requested tolerance.

    Args:
        wavenumber: Observed band position in cm-1.
        tolerance: Maximum distance (cm-1) from a table range for a candidate
            to be considered (default 60).

    Returns:
        Dict with ranked candidate assignments and confidences.
    """
    candidates: List[Dict[str, Any]] = []
    for assignment, lo, hi, _intensity, _shape, _trigger in BAND_TABLE:
        if lo <= wavenumber <= hi:
            distance = 0.0
        else:
            distance = min(abs(wavenumber - lo), abs(wavenumber - hi))
        if distance <= tolerance:
            candidates.append({
                "assignment": assignment,
                "range_cm1": [lo, hi],
                "distance_cm1": round(distance, 1),
                "confidence": round(max(0.02, 1.0 - distance / tolerance if tolerance else 0.0), 3),
            })
    candidates.sort(key=lambda c: (-c["confidence"], c["distance_cm1"]))
    return {
        "wavenumber_cm1": wavenumber,
        "tolerance_cm1": tolerance,
        "candidates": candidates[:4],
        "n_candidates": len(candidates),
        "note": "multiple C=O subtypes overlap; use intensity and neighboring bands to discriminate"
        if candidates else "no table match within tolerance",
    }


@mcp.tool
@return_as_dict
def compare_ir_spectra(bands_a: List[float], bands_b: List[float], match_window: float = 25.0) -> Dict[str, Any]:
    """Compare two IR peak lists quantitatively.

    Two scores are computed: (1) the symmetric fraction of bands paired
    between the spectra within a match window, and (2) the cosine similarity
    of the spectra binned into 100 cm-1 bins between 400 and 4000 cm-1.
    The combined score is their mean.

    Args:
        bands_a: Peak positions of spectrum A in cm-1.
        bands_b: Peak positions of spectrum B in cm-1.
        match_window: Maximum separation for two bands to be paired (cm-1,
            default 25).

    Returns:
        Dict with pairing fraction, cosine similarity and combined score.
    """
    if not bands_a or not bands_b:
        raise ValueError("Both spectra must contain at least one band position")
    a = [float(v) for v in bands_a]
    b = [float(v) for v in bands_b]

    def _matched(fraction: List[float], against: List[float]) -> int:
        return sum(1 for v in fraction if any(abs(v - w) <= match_window for w in against))

    matched_a = _matched(a, b)
    matched_b = _matched(b, a)
    pairing = 0.5 * (matched_a / len(a) + matched_b / len(b))

    n_bins = 36  # 400-4000 cm-1 in 100 cm-1 bins
    va = [0.0] * n_bins
    vb = [0.0] * n_bins
    for v in a:
        idx = int((v - 400.0) / 100.0)
        if 0 <= idx < n_bins:
            va[idx] += 1.0
    for v in b:
        idx = int((v - 400.0) / 100.0)
        if 0 <= idx < n_bins:
            vb[idx] += 1.0
    dot = sum(x * y for x, y in zip(va, vb))
    na = math.sqrt(sum(x * x for x in va))
    nb = math.sqrt(sum(x * x for x in vb))
    cosine = dot / (na * nb) if na > 0 and nb > 0 else 0.0
    combined = 0.5 * (pairing + cosine)
    if combined >= 0.9:
        verdict = "essentially identical"
    elif combined >= 0.7:
        verdict = "same compound class, likely related"
    elif combined >= 0.4:
        verdict = "partial similarity"
    else:
        verdict = "distinct spectra"
    return {
        "pairing_fraction": round(pairing, 4),
        "matched_bands_a": matched_a,
        "matched_bands_b": matched_b,
        "n_bands_a": len(a),
        "n_bands_b": len(b),
        "cosine_similarity_100cm1_bins": round(cosine, 4),
        "combined_score": round(combined, 4),
        "verdict": verdict,
        "match_window_cm1": match_window,
    }


print("Starting Infrared Spectroscopy MCP server with streamable-http transport...")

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
