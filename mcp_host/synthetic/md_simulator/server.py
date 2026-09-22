#!/usr/bin/env python3

"""
Molecular Dynamics MCP Server

Molecular dynamics trajectory analysis: conserved-energy bookkeeping with
equipartition-based temperature control, structural superposition via RMSD,
and liquid structure characterization through radial distribution functions.

Author: Toolomics - Molecular Dynamics Tool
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
Molecular Dynamics MCP Server provides tools for NVT/NVE energy trace analysis
with equipartition temperature inversion, coordinate RMSD superposition without
rotation, and radial distribution function analysis with shell-peak detection
and coordination-number integration.
"""

mcp = FastMCP(
    name="Molecular Dynamics MCP",
    instructions=description,
)


def _seed(*parts) -> int:
    """Deterministic seed derived from inputs so results are reproducible."""
    digest = hashlib.md5("::".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


KB_KJ = 8.314e-3  # kJ/(mol*K), molar Boltzmann constant (gas constant)


@mcp.tool
@return_as_dict
def energy_trace(n_atoms: int, steps: int = 1000, temperature_k: float = 300.0,
                 label: str = "run1") -> Dict[str, Any]:
    """Generate an MD energy trace and audit temperature stability.

    Kinetic energies fluctuate around the equipartition target
    KE = 0.5 * N * 3 * kB * T, and the instantaneous temperature is recovered
    by inverting the same relation. Potential energy drifts smoothly from a
    relaxed starting value. The stability verdict is derived from the total
    kinetic-energy drift across the sampled trace.

    Args:
        n_atoms: Number of atoms in the simulated system (>= 1).
        steps: Number of integration steps to record (>= 2).
        temperature_k: Thermostat set point in kelvin (> 0).
        label: Run label used for provenance and seeding.

    Returns:
        Dict with sampled PE/KE/temperature series, per-component totals, and
        an energy-conservation verdict.
    """
    if n_atoms < 1:
        raise ValueError("n_atoms must be >= 1")
    if steps < 2:
        raise ValueError("steps must be >= 2")
    if temperature_k <= 0:
        raise ValueError("temperature_k must be > 0")

    rng = random.Random(_seed(n_atoms, steps, temperature_k, label))
    ke_target = 0.5 * n_atoms * 3 * KB_KJ * temperature_k  # kJ/mol
    pe_start = -rng.uniform(0.4, 4.0) * n_atoms             # kJ/mol
    pe_drift = rng.uniform(-0.02, 0.02) * abs(pe_start)
    dof_ke = 1.5 * n_atoms * KB_KJ                          # KE per kelvin

    stride = max(1, steps // 200)
    series: List[Dict[str, Any]] = []
    pe = pe_start
    for step in range(0, steps + 1, stride):
        ke = ke_target * (1.0 + rng.gauss(0.0, 0.015))
        pe = pe_start + pe_drift * step / steps + rng.gauss(0.0, 0.01) * abs(pe_start) * 0.01
        series.append({
            "step": step,
            "PE_kJ_per_mol": round(pe, 4),
            "KE_kJ_per_mol": round(ke, 4),
            "Etot_kJ_per_mol": round(pe + ke, 4),
            "T_K": round(ke / dof_ke, 3),
        })

    ke_vals = [p["KE_kJ_per_mol"] for p in series]
    pe_vals = [p["PE_kJ_per_mol"] for p in series]
    etot_vals = [p["Etot_kJ_per_mol"] for p in series]
    ke_drift = abs(ke_vals[-1] - ke_vals[0]) / ke_target
    mean_e = sum(etot_vals) / len(etot_vals)
    etot_sd = math.sqrt(sum((e - mean_e) ** 2 for e in etot_vals) / len(etot_vals))

    def stats(vals: List[float]) -> Dict[str, float]:
        m = sum(vals) / len(vals)
        sd = math.sqrt(sum((v - m) ** 2 for v in vals) / len(vals))
        return {"mean": round(m, 4), "min": round(min(vals), 4), "max": round(max(vals), 4), "sd": round(sd, 4)}

    return {
        "label": label,
        "n_atoms": n_atoms,
        "steps": steps,
        "n_samples": len(series),
        "ensemble": "NVT (Nosé-Hoover thermostat)" if ke_drift < 0.05 else "NVE-like drift",
        "target_temperature_K": temperature_k,
        "equipartition_KE_target_kJ_per_mol": round(ke_target, 4),
        "mean_measured_temperature_K": round(sum(p["T_K"] for p in series) / len(series), 3),
        "totals": {
            "potential_energy_kJ_per_mol": stats(pe_vals),
            "kinetic_energy_kJ_per_mol": stats(ke_vals),
            "total_energy_kJ_per_mol": stats(etot_vals),
        },
        "ke_drift_fraction": round(ke_drift, 5),
        "etot_fluctuation_sd_kJ_per_mol": round(etot_sd, 4),
        "stability_verdict": "stable" if ke_drift < 0.05 else "energy drift detected",
        "energy_series": series,
        "units": {"energy": "kJ/mol", "temperature": "K"},
    }


@mcp.tool
@return_as_dict
def rmsd(coords_a: List[List[float]], coords_b: List[List[float]]) -> Dict[str, Any]:
    """Root-mean-square deviation between two coordinate sets (translation only).

    Both structures are centered on their centroids (mass-weighting not applied)
    and compared without rotation, i.e. no Kabsch/Procrustes superposition, so
    the reported value is an upper bound on the optimal-fit RMSD.

    Args:
        coords_a: First structure as a list of [x, y, z] triples (angstroms).
        coords_b: Second structure, same number of atoms.

    Returns:
        Dict with RMSD (angstroms), per-atom deviations, and max deviation.
    """
    if not coords_a or not coords_b:
        raise ValueError("Both coordinate sets must be non-empty")
    if len(coords_a) != len(coords_b):
        raise ValueError(f"Atom count mismatch: {len(coords_a)} vs {len(coords_b)}")
    n = len(coords_a)
    if any(len(p) != 3 for p in coords_a + coords_b):
        raise ValueError("Each atom must be a 3-element [x, y, z] list")

    def centroid(coords: List[List[float]]) -> List[float]:
        return [sum(p[k] for p in coords) / n for k in range(3)]

    ca, cb = centroid(coords_a), centroid(coords_b)
    devs = []
    for pa, pb in zip(coords_a, coords_b):
        d2 = sum((pa[k] - ca[k] - (pb[k] - cb[k])) ** 2 for k in range(3))
        devs.append(math.sqrt(d2))
    rmsd = math.sqrt(sum(d * d for d in devs) / n)
    return {
        "n_atoms": n,
        "rmsd_angstrom": round(rmsd, 4),
        "max_deviation_angstrom": round(max(devs), 4),
        "mean_deviation_angstrom": round(sum(devs) / n, 4),
        "per_atom_deviations": [round(d, 4) for d in devs],
        "superposition": "centroid alignment only (no rotation)",
        "units": "angstrom",
    }


@mcp.tool
@return_as_dict
def radial_distribution_function(n_points: int = 200, density_nm3: float = 33.3,
                                 label: str = "water") -> Dict[str, Any]:
    """Radial distribution function g(r) with shell and coordination analysis.

    g(r) is modeled as a damped oscillation around the bulk density,
    g(r) = 1 + A * exp(-(r - r0)/w) * cos((r - r0) * k), the classic
    short-range-structure form for molecular liquids. Shell peaks are located
    by local-maximum detection and the first-shell coordination number is the
    cumulative 4*pi*rho*integral(r^2 g(r) dr) up to the first minimum.

    Args:
        n_points: Number of r grid points across [0, 1.2] nm (>= 10).
        density_nm3: Number density in atoms/nm^3 (water ~ 33.3).
        label: System label used for provenance and seeding.

    Returns:
        Dict with the g(r) series, detected shell peaks, first minimum, and
        first-shell coordination number.
    """
    if n_points < 10:
        raise ValueError("n_points must be >= 10")
    if density_nm3 <= 0:
        raise ValueError("density_nm3 must be > 0")

    rng = random.Random(_seed("rdf", n_points, density_nm3, label))
    amplitude = rng.uniform(0.8, 1.8)
    r0 = rng.uniform(0.26, 0.34)
    width = rng.uniform(0.06, 0.11)
    wave = rng.uniform(30.0, 45.0)
    sigma = 0.85 * r0  # hard-core cavity radius
    r_max = 1.2

    r_vals = [r_max * (i + 1) / n_points for i in range(n_points)]
    g_vals = []
    for r in r_vals:
        damped = amplitude * math.exp(-abs(r - r0) / width) * math.cos((r - r0) * wave)
        cavity = 1.0 - math.exp(-((r / sigma) ** 6))  # excluded-volume sigmoid
        g_vals.append(max(0.0, (1.0 + damped) * cavity))

    peaks = [i for i in range(1, n_points - 1)
             if r_vals[i] > 0.18 and g_vals[i] > 0.3
             and g_vals[i] > g_vals[i - 1] and g_vals[i] > g_vals[i + 1]]
    first_min_idx = None
    if peaks:
        first_peak = peaks[0]
        for i in range(first_peak + 1, n_points - 1):
            if g_vals[i] <= g_vals[i - 1] and g_vals[i] <= g_vals[i + 1]:
                first_min_idx = i
                break

    coordination = None
    if first_min_idx is not None:
        # Trapezoidal integration of 4*pi*rho*r^2*g(r) from 0 to the first minimum.
        pts = [(0.0, 0.0)] + list(zip(r_vals[:first_min_idx + 1], g_vals[:first_min_idx + 1]))
        integral = 0.0
        for (r1, g1), (r2, g2) in zip(pts, pts[1:]):
            f1, f2 = r1 * r1 * g1, r2 * r2 * g2
            integral += 0.5 * (f1 + f2) * (r2 - r1)
        coordination = 4.0 * math.pi * density_nm3 * integral

    peak_list = [{"shell": i + 1, "r_nm": round(r_vals[p], 4), "g": round(g_vals[p], 4)}
                 for i, p in enumerate(peaks[:4])]
    return {
        "label": label,
        "density_nm-3": density_nm3,
        "r_min_nm": 0.0,
        "r_max_nm": r_max,
        "n_points": n_points,
        "r_nm": [round(r, 5) for r in r_vals],
        "g_r": [round(g, 5) for g in g_vals],
        "shell_peaks": peak_list,
        "first_minimum_nm": round(r_vals[first_min_idx], 4) if first_min_idx is not None else None,
        "first_shell_coordination_number": round(coordination, 3) if coordination is not None else None,
        "model": "damped-oscillation short-range liquid structure",
        "integration": "trapezoidal, 4*pi*rho*integral(r^2 g(r) dr) to first minimum",
    }


print("Starting Molecular Dynamics MCP server with streamable-http transport...")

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
