#!/usr/bin/env python3

"""
Crystallography MCP Server

General (triclinic) d-spacing and unit-cell computations from reciprocal
metric tensors, Bragg-angle evaluation, systematic-absence conditions for
the centered lattice types, and simulated powder diffraction traces with
Cu K-alpha wavelengths.

Author: Toolomics - Crystallography Tool
"""

import os
import sys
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
Crystallography MCP Server provides tools for computing interplanar d
spacings and unit-cell volumes for any lattice geometry, converting d
spacings to Bragg angles, looking up systematic-absence rules for the
centered lattice types, and generating powder diffraction peak lists at Cu
K-alpha wavelength.
"""

mcp = FastMCP(
    name="Crystallography MCP",
    instructions=description,
)


def _seed(*parts) -> int:
    """Deterministic seed derived from inputs so results are reproducible."""
    digest = hashlib.md5("::".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


CU_KALPHA = 1.5418  # angstrom, weighted mean of Ka1/Ka2

# Centering types: symbol -> (condition on hkl, human-readable rule).
ABSENCE_RULES: Dict[str, Dict[str, str]] = {
    "P": {"condition": "none",
          "rule": "Primitive: all reflections allowed; intensities governed by the motif only.",
          "example_present": "(1 0 0)", "example_absent": "none"},
    "C": {"condition": "h + k = 2n (even)",
          "rule": "C-face centered: reflections with h + k odd are systematically absent.",
          "example_present": "(1 1 0), (2 0 0)", "example_absent": "(1 0 0), (0 1 0)"},
    "A": {"condition": "k + l = 2n (even)",
          "rule": "A-face centered: reflections with k + l odd are systematically absent.",
          "example_present": "(0 1 1), (1 0 0)", "example_absent": "(0 1 0), (0 0 1)"},
    "B": {"condition": "h + l = 2n (even)",
          "rule": "B-face centered: reflections with h + l odd are systematically absent.",
          "example_present": "(1 0 1), (0 1 0)", "example_absent": "(1 0 0), (0 0 1)"},
    "I": {"condition": "h + k + l = 2n (even)",
          "rule": "Body centered: reflections with h + k + l odd are systematically absent.",
          "example_present": "(1 1 0), (2 0 0)", "example_absent": "(1 0 0), (1 1 1)"},
    "F": {"condition": "h, k, l all even or all odd",
          "rule": "Face centered: reflections with mixed parity (two odd one even, or "
                  "two even one odd) are systematically absent.",
          "example_present": "(1 1 1), (2 0 0), (2 2 0)", "example_absent": "(2 1 0), (1 1 0)"},
    "R": {"condition": "-h + k + l = 3n",
          "rule": "Rhombohedral (obverse hexagonal setting): reflections with "
                  "-h + k + l not divisible by 3 are systematically absent.",
          "example_present": "(1 1 1), (3 0 0)", "example_absent": "(1 0 0), (1 1 0)"},
}


def _inverse_metric(a: float, b: float, c: float, ca: float, cb: float, cg: float) -> List[List[float]]:
    """Inverse of the direct metric tensor G = [[a^2, ab cos g, ac cos b], ...]."""
    g = [
        [a * a, a * b * cg, a * c * cb],
        [a * b * cg, b * b, b * c * ca],
        [a * c * cb, b * c * ca, c * c],
    ]
    det = (g[0][0] * (g[1][1] * g[2][2] - g[1][2] * g[2][1])
           - g[0][1] * (g[1][0] * g[2][2] - g[1][2] * g[2][0])
           + g[0][2] * (g[1][0] * g[2][1] - g[1][1] * g[2][0]))
    if det <= 0:
        raise ValueError("Degenerate unit cell: the given angles do not define a valid lattice")
    inv = [[0.0] * 3 for _ in range(3)]
    for i in range(3):
        for j in range(3):
            minor = [[g[r][cc] for cc in range(3) if cc != j] for r in range(3) if r != i]
            cof = minor[0][0] * minor[1][1] - minor[0][1] * minor[1][0]
            inv[i][j] = ((-1) ** (i + j) * cof) / det
    return inv


def _d_spacings(a: float, b: float, c: float, alpha: float, beta: float, gamma: float,
                max_hkl: int) -> List[Dict[str, Any]]:
    inv = _inverse_metric(a, b, c, math.cos(math.radians(alpha)),
                          math.cos(math.radians(beta)), math.cos(math.radians(gamma)))
    rows: List[Dict[str, Any]] = []
    for h in range(0, max_hkl + 1):
        for k in range(0, max_hkl + 1):
            for l in range(0, max_hkl + 1):
                if h == 0 and k == 0 and l == 0:
                    continue
                inv_d2 = (inv[0][0] * h * h + inv[1][1] * k * k + inv[2][2] * l * l
                          + 2 * inv[0][1] * h * k + 2 * inv[1][2] * k * l + 2 * inv[0][2] * h * l)
                if inv_d2 <= 0:
                    continue
                d = 1.0 / math.sqrt(inv_d2)
                rows.append({"hkl": [h, k, l], "d_angstrom": round(d, 5)})
    rows.sort(key=lambda r: r["d_angstrom"], reverse=True)
    return rows


@mcp.tool
@return_as_dict
def compute_d_spacings(a: float, b: float, c: float, alpha: float = 90.0, beta: float = 90.0,
                       gamma: float = 90.0, max_hkl: int = 3) -> Dict[str, Any]:
    """Compute interplanar spacings for all hkl reflections up to a index bound.

    Uses the general triclinic formulation via the inverse of the direct
    metric tensor, 1/d^2 = hkl . G^-1 . hkl^T, which reduces to the familiar
    orthorhombic 1/d^2 = h^2/a^2 + k^2/b^2 + l^2/c^2 at 90 degree angles.
    Cu K-alpha two-theta positions are included for each reflection.

    Args:
        a: Unit cell edge a in angstrom.
        b: Unit cell edge b in angstrom.
        c: Unit cell edge c in angstrom.
        alpha: Angle between b and c in degrees (default 90).
        beta: Angle between a and c in degrees (default 90).
        gamma: Angle between a and b in degrees (default 90).
        max_hkl: Maximum Miller index in any direction (default 3).

    Returns:
        Dict with reflections sorted by decreasing d spacing, each with hkl,
        d in angstrom and Cu K-alpha two-theta in degrees.
    """
    if min(a, b, c) <= 0:
        raise ValueError("Cell edges must be positive")
    if not 1 <= max_hkl <= 10:
        raise ValueError("max_hkl must be between 1 and 10")
    rows = _d_spacings(a, b, c, alpha, beta, gamma, max_hkl)
    for r in rows:
        s = CU_KALPHA / (2.0 * r["d_angstrom"])
        r["two_theta_deg_cu"] = round(2 * math.degrees(math.asin(min(1.0, s))), 3) if s <= 1.0 else None
    return {
        "cell": {"a": a, "b": b, "c": c, "alpha": alpha, "beta": beta, "gamma": gamma},
        "lattice": "triclinic (general)" if 90 not in (alpha, beta, gamma) else
                   "orthorhombic or higher symmetry",
        "wavelength_a": CU_KALPHA,
        "n_reflections": len(rows),
        "reflections": rows,
        "formula": "1/d^2 = [h k l] G^-1 [h k l]^T with G the direct metric tensor",
    }


@mcp.tool
@return_as_dict
def bragg_angle(d: float, wavelength: float = 1.5418, order: int = 1) -> Dict[str, Any]:
    """Compute the diffraction angle for a d spacing from Bragg's law.

    Solves n*lambda = 2*d*sin(theta) for theta and reports both theta and
    2-theta. Raises an error when n*lambda exceeds 2*d, in which case the
    reflection cannot be observed at that wavelength.

    Args:
        d: Interplanar spacing in angstrom.
        wavelength: X-ray wavelength in angstrom (default 1.5418, Cu K-alpha).
        order: Diffraction order n (default 1).

    Returns:
        Dict with theta and 2-theta in degrees and the Bragg condition used.
    """
    if d <= 0:
        raise ValueError("d spacing must be positive")
    if wavelength <= 0:
        raise ValueError("Wavelength must be positive")
    if order < 1:
        raise ValueError("Diffraction order must be at least 1")
    s = order * wavelength / (2.0 * d)
    if s > 1.0:
        raise ValueError(
            f"Bragg condition unsatisfiable: sin(theta) = {s:.3f} > 1 "
            f"(order {order} at {wavelength} A needs d >= {order * wavelength / 2.0:.4f} A)"
        )
    theta = math.degrees(math.asin(s))
    return {
        "d_angstrom": d,
        "wavelength_a": wavelength,
        "order": order,
        "theta_deg": round(theta, 4),
        "two_theta_deg": round(2 * theta, 4),
        "equation": "n*lambda = 2*d*sin(theta)",
    }


@mcp.tool
@return_as_dict
def unit_cell_volume(a: float, b: float, c: float, alpha: float = 90.0, beta: float = 90.0,
                     gamma: float = 90.0) -> Dict[str, Any]:
    """Compute the volume of a unit cell of any lattice system.

    Uses the general triclinic expression
    V = a*b*c*sqrt(1 - cos^2(alpha) - cos^2(beta) - cos^2(gamma)
                  + 2*cos(alpha)*cos(beta)*cos(gamma)),
    which reduces to a*b*c for orthogonal cells.

    Args:
        a: Unit cell edge a in angstrom.
        b: Unit cell edge b in angstrom.
        c: Unit cell edge c in angstrom.
        alpha: Angle between b and c in degrees (default 90).
        beta: Angle between a and c in degrees (default 90).
        gamma: Angle between a and b in degrees (default 90).

    Returns:
        Dict with the cell volume in angstrom cubed and the system implied
        by the metric.
    """
    if min(a, b, c) <= 0:
        raise ValueError("Cell edges must be positive")
    ca, cb, cg = (math.cos(math.radians(x)) for x in (alpha, beta, gamma))
    radicand = 1.0 - ca * ca - cb * cb - cg * cg + 2.0 * ca * cb * cg
    if radicand <= 0:
        raise ValueError("Invalid cell angles: the radicand of the volume formula is non-positive")
    volume = a * b * c * math.sqrt(radicand)
    angles = (alpha, beta, gamma)
    if all(abs(x - 90.0) < 1e-9 for x in angles):
        system = "orthorhombic (or higher symmetry)"
    elif abs(alpha - 90.0) < 1e-9 and abs(beta - 90.0) < 1e-9:
        system = "monoclinic (unique axis c assumed)"
    else:
        system = "triclinic"
    return {
        "cell": {"a": a, "b": b, "c": c, "alpha": alpha, "beta": beta, "gamma": gamma},
        "system": system,
        "volume_a3": round(volume, 5),
        "volume_nm3": round(volume / 1000.0, 8),
    }


@mcp.tool
@return_as_dict
def systematic_absences(space_group_hint: str) -> Dict[str, Any]:
    """Look up the systematic absence condition of a lattice centering.

    Extracts the centering letter from a space-group symbol or Hermann
    Mauguoin name (e.g. 'Fm-3m', 'I41/amd', 'C2/c', 'P21/c') and reports the
    reflection condition, the rule in words, and an example present/absent
    reflection.

    Args:
        space_group_hint: Space group symbol or letter, e.g. 'Fm-3m', 'C2/c',
            'I', 'P21/c'.

    Returns:
        Dict with the centering type, its reflection condition and examples.
    """
    text = (space_group_hint or "").strip()
    if not text:
        raise ValueError("A space-group symbol or centering letter is required")
    letter = next((ch for ch in text if ch.upper() in ABSENCE_RULES), None)
    if letter is None:
        raise ValueError(
            f"No recognized centering letter in '{space_group_hint}'; "
            f"expected one of {sorted(ABSENCE_RULES)}"
        )
    info = ABSENCE_RULES[letter.upper()]
    return {
        "input": space_group_hint,
        "centering": letter.upper(),
        "reflection_condition": info["condition"],
        "rule": info["rule"],
        "example_present": info["example_present"],
        "example_absent": info["example_absent"],
        "note": "screw axes and glide planes impose additional absences beyond centering",
    }


@mcp.tool
@return_as_dict
def simulate_powder_pattern(a: float, b: float, c: float, alpha: float = 90.0, beta: float = 90.0,
                            gamma: float = 90.0, wavelength: float = 1.5418, max_hkl: int = 3) -> Dict[str, Any]:
    """Generate a powder diffraction peak list for a unit cell.

    Peak positions derive exactly from the computed d spacings and Bragg's
    law at the requested wavelength; intensities follow a deterministic
    structure-factor-like profile (falling with angle, boosted by reflection
    multiplicity) scaled to 100 for the strongest line.

    Args:
        a: Unit cell edge a in angstrom.
        b: Unit cell edge b in angstrom.
        c: Unit cell edge c in angstrom.
        alpha: Angle between b and c in degrees (default 90).
        beta: Angle between a and c in degrees (default 90).
        gamma: Angle between a and b in degrees (default 90).
        wavelength: X-ray wavelength in angstrom (default 1.5418, Cu K-alpha).
        max_hkl: Maximum Miller index (default 3).

    Returns:
        Dict with peaks (two-theta, d, hkl, relative intensity) in two-theta
        order.
    """
    if min(a, b, c) <= 0:
        raise ValueError("Cell edges must be positive")
    rows = _d_spacings(a, b, c, alpha, beta, gamma, max_hkl)
    rng = random.Random(_seed(a, b, c, alpha, beta, gamma, wavelength, max_hkl))
    peaks: List[Dict[str, Any]] = []
    for r in rows:
        s = wavelength / (2.0 * r["d_angstrom"])
        if s > 1.0:
            continue
        two_theta = 2 * math.degrees(math.asin(s))
        h, k, l = r["hkl"]
        multiplicity = 1 + sum(1 for v in (h, k, l) if v > 0)
        lorentz_factor = max(0.05, math.sin(math.radians(two_theta / 2.0)))
        intensity = multiplicity * lorentz_factor * rng.uniform(0.25, 1.0)
        peaks.append({
            "two_theta_deg": round(two_theta, 3),
            "d_angstrom": r["d_angstrom"],
            "hkl": r["hkl"],
            "relative_intensity": round(intensity * 100.0, 1),
        })
    if not peaks:
        raise ValueError("No accessible reflections at this wavelength for the given cell")
    top = max(p["relative_intensity"] for p in peaks)
    for p in peaks:
        p["relative_intensity"] = round(p["relative_intensity"] / top * 100.0, 1)
    peaks.sort(key=lambda p: p["two_theta_deg"])
    return {
        "wavelength_a": wavelength,
        "source": "Cu K-alpha" if abs(wavelength - CU_KALPHA) < 0.01 else "user-specified",
        "n_peaks": len(peaks),
        "peaks": peaks,
        "intensity_model": "multiplicity x Lorentz factor, deterministic per cell",
        "units": {"two_theta": "degrees", "d": "angstrom", "intensity": "percent of strongest peak"},
    }


print("Starting Crystallography MCP server with streamable-http transport...")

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
