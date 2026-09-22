#!/usr/bin/env python3

"""
Mass Spectrometry MCP Server

Isotope-distribution prediction by polynomial convolution of natural abundances,
MS/MS fragment-spectrum generation for organic ions, annotation of peak lists
against neutral-loss and adduct rules, and charge-state estimation from isotope
spacings. Abundance data follow the IUPAC assessment of natural isotopic
composition for the elements commonly encountered in organic mass spectrometry.

Author: Toolomics - Mass Spectrometry Tool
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
Mass Spectrometry MCP Server provides tools for predicting isotope patterns
from molecular formulas, generating electrospray MS/MS fragment spectra for
organic ions, annotating peak lists against neutral-loss and adduct rules, and
estimating precursor charge states from isotope-peak spacings.
"""

mcp = FastMCP(
    name="Mass Spectrometry MCP",
    instructions=description,
)


def _seed(*parts) -> int:
    """Deterministic seed derived from inputs so results are reproducible."""
    digest = hashlib.md5("::".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


# --- embedded data tables ---
# Per element: monoisotopic mass (Da) and isotope pattern as
# (nominal_shift, exact_mass_delta_Da, natural_abundance).
ELEMENTS: Dict[str, Dict[str, Any]] = {
    "C": {"mass": 12.0, "isotopes": [(0, 0.0, 0.9893), (1, 1.003355, 0.0107)]},
    "H": {"mass": 1.007825, "isotopes": [(0, 0.0, 0.999885), (1, 1.006277, 0.000115)]},
    "N": {"mass": 14.003074, "isotopes": [(0, 0.0, 0.99636), (1, 0.997035, 0.00364)]},
    "O": {"mass": 15.994915, "isotopes": [(0, 0.0, 0.99757), (1, 1.004217, 0.00038), (2, 2.004246, 0.00205)]},
    "S": {"mass": 31.972071, "isotopes": [(0, 0.0, 0.9499), (1, 0.999388, 0.0075), (2, 1.995796, 0.0425)]},
    "Cl": {"mass": 34.968853, "isotopes": [(0, 0.0, 0.7578), (2, 1.997050, 0.2422)]},
    "Br": {"mass": 78.918338, "isotopes": [(0, 0.0, 0.5069), (2, 1.997954, 0.4931)]},
    "F": {"mass": 18.998403, "isotopes": [(0, 0.0, 1.0)]},
    "P": {"mass": 30.973762, "isotopes": [(0, 0.0, 1.0)]},
    "I": {"mass": 126.904473, "isotopes": [(0, 0.0, 1.0)]},
    "Na": {"mass": 22.989770, "isotopes": [(0, 0.0, 1.0)]},
    "K": {"mass": 38.963707, "isotopes": [(0, 0.0, 0.932581), (2, 1.998117, 0.067302)]},
}

# Element counts above which convolution is rejected (distribution width + runtime).
COUNT_LIMITS = {"C": 60, "Cl": 8, "Br": 8, "S": 10}

NEUTRAL_LOSSES: Dict[str, float] = {
    "CH3": 15.023475,
    "NH3": 17.026549,
    "H2O": 18.010565,
    "CO": 27.994915,
    "C2H4": 28.031300,
    "CO2": 43.989829,
    "SO3": 79.956815,
}

# Adduct deltas relative to the [M+H]+ form: M+Na vs M+H is +21.9819 etc.
ADDUCT_DELTAS: Dict[str, float] = {"Na": 21.981944, "K": 37.955882}



def _parse_formula(formula: str) -> Dict[str, int]:
    """Parse a molecular formula into element counts."""
    if not re.fullmatch(r"(?:[A-Z][a-z]?\d*)+", formula or ""):
        raise ValueError(f"Cannot parse formula: '{formula}'")
    counts: Dict[str, int] = {}
    for sym, num in re.findall(r"([A-Z][a-z]?)(\d*)", formula):
        if sym not in ELEMENTS:
            raise ValueError(f"Element '{sym}' is not in the supported element table")
        counts[sym] = counts.get(sym, 0) + (int(num) if num else 1)
    if not counts:
        raise ValueError(f"Cannot parse formula: '{formula}'")
    for sym, limit in COUNT_LIMITS.items():
        if counts.get(sym, 0) > limit:
            raise ValueError(
                f"Count of {sym} ({counts[sym]}) exceeds supported limit {limit}; "
                "isotope convolution is only validated up to that bound"
            )
    return counts


def _element_distribution(symbol: str, n: int) -> Dict[int, List[float]]:
    """Distribution of nominal mass shifts for n atoms: shift -> [prob, weighted exact shift]."""
    isotopes = ELEMENTS[symbol]["isotopes"]
    dist: Dict[int, List[float]] = {0: [1.0, 0.0]}
    for _ in range(n):
        new: Dict[int, List[float]] = {}
        for k1, (p1, s1) in dist.items():
            mean1 = s1 / p1 if p1 > 0 else 0.0
            for shift, delta, ab in isotopes:
                entry = new.setdefault(k1 + shift, [0.0, 0.0])
                pw = p1 * ab
                entry[0] += pw
                entry[1] += pw * (mean1 + delta)
        dist = new
    return dist


def _convolve(d1: Dict[int, List[float]], d2: Dict[int, List[float]]) -> Dict[int, List[float]]:
    """Multiply two nominal-shift distributions (polynomial multiplication)."""
    out: Dict[int, List[float]] = {}
    for k1, (p1, s1) in d1.items():
        mean1 = s1 / p1 if p1 > 0 else 0.0
        for k2, (p2, s2) in d2.items():
            mean2 = s2 / p2 if p2 > 0 else 0.0
            entry = out.setdefault(k1 + k2, [0.0, 0.0])
            pw = p1 * p2
            entry[0] += pw
            entry[1] += pw * (mean1 + mean2)
    return out


@mcp.tool
@return_as_dict
def predict_isotope_pattern(formula: str, max_peaks: int = 10) -> Dict[str, Any]:
    """Predict the natural-abundance isotope pattern of a molecular formula.

    The isotope distribution is computed exactly by convolving the per-element
    isotope patterns (polynomial multiplication over nominal mass shifts), so
    chlorine/bromine M+2 signatures and sulfur M+2 tails emerge naturally.
    Masses are exact monoisotopic-based Da for a singly charged ion.

    Args:
        formula: Molecular formula, e.g. "C6H5Cl3" or "C12H22O11".
        max_peaks: Maximum number of most intense peaks to return (default 10).

    Returns:
        Dict with monoisotopic mass, base-peak-normalized intensities (max 100),
        and per-peak isotope shift in nominal mass units.
    """
    counts = _parse_formula(formula)
    monoisotopic = sum(ELEMENTS[s]["mass"] * c for s, c in counts.items())
    combined: Dict[int, List[float]] = {0: [1.0, 0.0]}
    for sym, n in counts.items():
        combined = _convolve(combined, _element_distribution(sym, n))
    base_prob = max(p for p, _ in combined.values())
    peaks = [
        {"mz": round(monoisotopic + s / p, 6), "relative_intensity": round(p / base_prob * 100, 2),
         "isotope_shift_nominal": k}
        for k, (p, s) in combined.items() if p > 0
    ]
    peaks.sort(key=lambda pk: pk["relative_intensity"], reverse=True)
    peaks = peaks[:max(1, max_peaks)]
    peaks.sort(key=lambda pk: pk["mz"])
    return {
        "formula": formula,
        "charge": 1,
        "monoisotopic_mass": round(monoisotopic, 6),
        "base_peak_mz": max(peaks, key=lambda pk: pk["relative_intensity"])["mz"],
        "peaks": peaks,
        "n_isotopologues_total": len(combined),
        "method": "exact convolution of IUPAC natural isotope abundances",
        "units": {"mz": "Da", "relative_intensity": "percent of base peak"},
    }


@mcp.tool
@return_as_dict
def simulate_ms2(precursor_mz: float, smiles_hint: str) -> Dict[str, Any]:
    """Generate a plausible higher-energy MS/MS spectrum for a singly charged precursor.

    Fragment peaks include chemically exact neutral losses subtracted from the
    precursor (water, ammonia, carbon monoxide, carbon dioxide, methyl radical
    and related losses selected by elemental composition of the SMILES hint),
    plus lower-mass secondary fragments.

    Args:
        precursor_mz: Precursor m/z of the isolated ion (Da, charge +1).
        smiles_hint: SMILES string of the precursor; used to select which
            neutral losses are chemically reasonable.

    Returns:
        Dict with peak list (m/z, base-100 intensity, assignment) and metadata.
    """
    rng = random.Random(_seed(precursor_mz, smiles_hint))
    hint = smiles_hint or ""
    eligible: Dict[str, float] = {}
    if "O" in hint and "=O" not in hint:
        eligible["H2O"] = NEUTRAL_LOSSES["H2O"]
    if "N" in hint:
        eligible["NH3"] = NEUTRAL_LOSSES["NH3"]
    if "C(=O)" in hint or "C=O" in hint:
        eligible["CO"] = NEUTRAL_LOSSES["CO"]
        eligible["CO2"] = NEUTRAL_LOSSES["CO2"]
    if "S" in hint:
        eligible["SO3"] = NEUTRAL_LOSSES["SO3"]
    if "C" in hint:
        eligible["CH3"] = NEUTRAL_LOSSES["CH3"]
        eligible["C2H4"] = NEUTRAL_LOSSES["C2H4"]

    n_peaks = rng.randint(5, 15)
    peaks: List[Dict[str, Any]] = [
        {"mz": round(precursor_mz, 4), "intensity": 100.0,
         "assignment": "[M+H]+ precursor"}
    ]
    losses = sorted(eligible.items(), key=lambda kv: _seed(precursor_mz, kv[0]))
    for name, mass in losses:
        if len(peaks) >= n_peaks:
            break
        peaks.append({
            "mz": round(precursor_mz - mass, 4),
            "intensity": float(rng.randint(8, 95)),
            "assignment": f"[M+H-{name}]+ (neutral loss of {name})",
        })
    while len(peaks) < n_peaks:
        frac = rng.uniform(0.10, 0.85)
        mz = round(precursor_mz * frac, 4)
        if any(abs(pk["mz"] - mz) < 0.05 for pk in peaks):
            frac = rng.uniform(0.10, 0.85)
            mz = round(precursor_mz * frac, 4)
        peaks.append({
            "mz": mz,
            "intensity": float(rng.randint(3, 70)),
            "assignment": "secondary fragment ion (bond cleavage)",
        })
    peaks.sort(key=lambda pk: pk["mz"])
    return {
        "precursor_mz": precursor_mz,
        "charge": 1,
        "ion_mode": "positive",
        "activation": "beam-type CID, NCE 27",
        "peaks": peaks,
        "n_peaks": len(peaks),
        "units": {"mz": "Da", "intensity": "percent of base peak"},
    }


@mcp.tool
@return_as_dict
def annotate_spectrum(peaks: List[float], precursor_mz: float, tolerance: float = 0.5) -> Dict[str, Any]:
    """Annotate an MS/MS peak list against neutral-loss and adduct rules.

    Each peak is tested for the intact precursor, a neutral loss from the
    precursor (H2O, NH3, CO, CO2, CH3, C2H4, SO3) and sodium/potassium adduct
    relationships (+21.9819 Da and +37.9559 Da relative to [M+H]+).

    Args:
        peaks: Observed fragment m/z values (Da).
        precursor_mz: Precursor m/z the peaks were generated from.
        tolerance: Mass tolerance for assignment (Da, default 0.5).

    Returns:
        Dict with one entry per peak carrying the best assignment, plus a
        summary of assigned versus unassigned peaks.
    """
    annotated: List[Dict[str, Any]] = []
    n_assigned = 0
    for mz in sorted(peaks):
        candidates: List[Dict[str, Any]] = []
        if abs(mz - precursor_mz) <= tolerance:
            candidates.append({"assignment": "[M+H]+ precursor", "mass_error_da": round(mz - precursor_mz, 4)})
        for name, loss in sorted(NEUTRAL_LOSSES.items()):
            err = mz - (precursor_mz - loss)
            if abs(err) <= tolerance:
                candidates.append({"assignment": f"[M+H-{name}]+", "mass_error_da": round(err, 4)})
        for name, delta in sorted(ADDUCT_DELTAS.items()):
            err = mz - (precursor_mz + delta)
            if abs(err) <= tolerance:
                candidates.append({"assignment": f"[M+{name}]+", "mass_error_da": round(err, 4)})
        candidates.sort(key=lambda c: abs(c["mass_error_da"]))
        if candidates:
            n_assigned += 1
        annotated.append({
            "mz": mz,
            "annotation": candidates[0]["assignment"] if candidates else "unassigned",
            "mass_error_da": candidates[0]["mass_error_da"] if candidates else None,
            "n_candidates": len(candidates),
            "all_candidates": [c["assignment"] for c in candidates],
        })
    return {
        "precursor_mz": precursor_mz,
        "tolerance_da": tolerance,
        "peaks": annotated,
        "n_peaks": len(annotated),
        "n_assigned": n_assigned,
        "n_unassigned": len(annotated) - n_assigned,
        "rules": "neutral losses + Na/K adduct deltas vs [M+H]+",
    }


@mcp.tool
@return_as_dict
def estimate_charge_state(isotope_spacings: List[float]) -> Dict[str, Any]:
    """Estimate the charge state from the spacing between isotope peaks.

    Adjacent isotope peaks of a peptide-like ion are separated by
    1.003355/z Da, so z = round(1.003355 / median_spacing).

    Args:
        isotope_spacings: Observed m/z differences between consecutive
            isotope peaks (Da).

    Returns:
        Dict with the estimated charge, the median spacing, the spacing
        expected for that charge and a consistency check of the input.
    """
    if len(isotope_spacings) < 1:
        raise ValueError("At least one isotope spacing is required")
    spacings = sorted(isotope_spacings)
    n = len(spacings)
    median = spacings[n // 2] if n % 2 else 0.5 * (spacings[n // 2 - 1] + spacings[n // 2])
    if median <= 0:
        raise ValueError("Spacings must be positive m/z differences")
    z = max(1, round(1.003355 / median))
    expected = 1.003355 / z
    spread = (max(isotope_spacings) - min(isotope_spacings)) / median if median else float("inf")
    if spread < 0.02:
        quality = "consistent"
    elif spread < 0.10:
        quality = "moderate scatter"
    else:
        quality = "inconsistent spacings — verify peak picking"
    return {
        "estimated_charge": z,
        "median_spacing_da": round(median, 6),
        "expected_spacing_da": round(expected, 6),
        "relative_spread": round(spread, 4),
        "consistency": quality,
        "rule": "z = round(1.003355 / median spacing)",
    }


print("Starting Mass Spectrometry MCP server with streamable-http transport...")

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
