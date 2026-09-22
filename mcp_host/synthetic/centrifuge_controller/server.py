#!/usr/bin/env python3

"""
Centrifuge Controller MCP Server

Rotor physics and run validation: relative centrifugal force from speed and
radius, speed required for a target RCF clamped to rotor specification,
k-factor and clearing-time estimation, and pre-run validation of rotor,
tube count, speed and temperature against the rotor table.
"""

import os
import sys
import math
import hashlib
from pathlib import Path
from typing import Dict, Any

project_root = Path(__file__).resolve().parents[3]
sys.path.append(str(project_root))
from shared import return_as_dict

from fastmcp import FastMCP

description = """
Centrifuge Controller MCP Server provides tools for converting between
rotor speed and relative centrifugal force (RCF), solving for the speed
required to reach a target RCF with rotor-limit clamping, estimating rotor
k-factors and particle clearing times, and validating planned runs against
rotor tube-count, speed and temperature specifications.
"""

mcp = FastMCP(
    name="Centrifuge Controller MCP",
    instructions=description,
)


def _seed(*parts) -> int:
    """Deterministic seed derived from inputs so results are reproducible."""
    digest = hashlib.md5("::".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


# RCF = 1.118e-5 * r_cm * rpm^2  (F = m * omega^2 * r with omega = 2*pi*rpm/60
# in rad/s; the coefficient is omega-squared per unit g with r in cm.)
RCF_COEFFICIENT = 1.118e-5

ROTORS: Dict[str, Dict[str, Any]] = {
    "FA-45x24": {
        "type": "fixed-angle", "capacity": "24 x 2 mL microcentrifuge tubes",
        "max_tubes": 24, "max_rpm": 15000, "r_min_cm": 6.1, "r_max_cm": 15.3,
        "temp_min_c": -10.0, "temp_max_c": 40.0,
    },
    "FA-8x50": {
        "type": "fixed-angle", "capacity": "8 x 50 mL conical tubes",
        "max_tubes": 8, "max_rpm": 12000, "r_min_cm": 5.4, "r_max_cm": 10.8,
        "temp_min_c": -10.0, "temp_max_c": 40.0,
    },
    "SW-32": {
        "type": "swinging-bucket", "capacity": "6 x 38.5 mL tubes",
        "max_tubes": 6, "max_rpm": 32000, "r_min_cm": 8.0, "r_max_cm": 17.2,
        "temp_min_c": 0.0, "temp_max_c": 40.0,
    },
    "FA-96x0.2": {
        "type": "fixed-angle", "capacity": "4 x 96-well PCR plates",
        "max_tubes": 4, "max_rpm": 6000, "r_min_cm": 5.0, "r_max_cm": 8.2,
        "temp_min_c": -20.0, "temp_max_c": 40.0,
    },
}


def _resolve_rotor(rotor: str) -> str:
    """Case-insensitive rotor identifier resolution to the catalogue key."""
    folded = rotor.strip().upper()
    return {key.upper(): key for key in ROTORS}.get(folded, rotor.strip().upper())


@mcp.tool
@return_as_dict
def calculate_rcf(rpm: int, radius_cm: float) -> Dict[str, Any]:
    """Compute the relative centrifugal force for a speed and radius.

    Evaluates RCF = 1.118e-5 x r(cm) x rpm^2 expressed as a multiple of g,
    alongside the underlying angular velocity and centripetal force terms
    (F = m x omega^2 x r with omega = 2*pi*rpm/60 in rad/s).

    Args:
        rpm: Rotor speed in revolutions per minute (100-100000).
        radius_cm: Radius from the rotation axis to the sample in
            centimetres (0.5-30).

    Returns:
        Dict with RCF in x g, angular velocity in rad/s and the formula
        reference.
    """
    if rpm <= 0 or radius_cm <= 0:
        return {"ok": False, "error": "rpm and radius_cm must both be positive"}
    if not (100 <= rpm <= 100000) or not (0.5 <= radius_cm <= 30.0):
        return {"ok": False, "error": "rpm must be 100-100000 and radius_cm 0.5-30"}

    rcf = RCF_COEFFICIENT * radius_cm * rpm ** 2
    omega = 2.0 * math.pi * rpm / 60.0
    return {
        "ok": True,
        "rpm": rpm,
        "radius_cm": radius_cm,
        "rcf_x_g": round(rcf, 1),
        "rcf_scientific": f"{rcf:.3e}",
        "angular_velocity_rad_s": round(omega, 2),
        "formula": "RCF = 1.118e-5 x r_cm x rpm^2; F = m * omega^2 * r",
    }


@mcp.tool
@return_as_dict
def rpm_for_target_rcf(rcf_g: float, radius_cm: float, rotor: str = "FA-45x24") -> Dict[str, Any]:
    """Solve for the rotor speed that reaches a target relative centrifugal force.

    Inverts RCF = 1.118e-5 x r x rpm^2 to rpm = sqrt(rcf / (1.118e-5 x r)),
    rounds to the nearest 10 rpm and clamps to the selected rotor's maximum
    rated speed. When clamped, the actually achievable RCF at the rotor
    limit is reported.

    Args:
        rcf_g: Target relative centrifugal force in x g (100-1000000).
        radius_cm: Effective radius in centimetres (0.5-30).
        rotor: Rotor identifier from the rotor table used for the speed
            clamp, e.g. "FA-45x24".

    Returns:
        Dict with the required rpm, clamping status and achievable RCF.
    """
    key = _resolve_rotor(rotor)
    if key not in ROTORS:
        return {"ok": False, "error": f"unknown rotor '{rotor}'", "available_rotors": sorted(ROTORS)}
    if rcf_g <= 0 or radius_cm <= 0:
        return {"ok": False, "error": "rcf_g and radius_cm must both be positive"}
    if not (100 <= rcf_g <= 1_000_000) or not (0.5 <= radius_cm <= 30.0):
        return {"ok": False, "error": "rcf_g must be 100-1000000 and radius_cm 0.5-30"}

    spec = ROTORS[key]
    rpm_raw = math.sqrt(rcf_g / (RCF_COEFFICIENT * radius_cm))
    rpm_required = int(round(rpm_raw / 10.0) * 10)
    clamped = rpm_required > spec["max_rpm"]
    rpm_set = min(rpm_required, spec["max_rpm"])
    achieved_rcf = RCF_COEFFICIENT * radius_cm * rpm_set ** 2

    return {
        "ok": True,
        "rotor": key,
        "target_rcf_x_g": rcf_g,
        "radius_cm": radius_cm,
        "rpm_required": rpm_required,
        "rpm_set": rpm_set,
        "clamped_to_rotor_max": clamped,
        "rotor_max_rpm": spec["max_rpm"],
        "achieved_rcf_x_g": round(achieved_rcf, 1),
        "warning": f"Target RCF exceeds rotor {key} capability; set to rotor limit {spec['max_rpm']} rpm "
                   f"({achieved_rcf:.0f} x g achievable)." if clamped else None,
    }


@mcp.tool
@return_as_dict
def k_factor_estimate(rotor: str, rpm: int, hours: float,
                      sedimentation_coefficient_s: float = 500.0) -> Dict[str, Any]:
    """Estimate the rotor k-factor and the clearing time for a particle.

    Computes k = ln(r_max/r_min) x 1e13 / (3600 x omega^2), the standard
    k-factor in Svedberg-normalised units, and the clearing time
    t = k / s (hours) for a particle with the given sedimentation
    coefficient s in Svedberg units (1e-13 s). Also reports the RCF at the
    rotor's minimum and maximum radii and whether the planned duration is
    sufficient.

    Args:
        rotor: Rotor identifier from the rotor table, e.g. "SW-32".
        rpm: Planned rotor speed in rpm (100 up to the rotor maximum).
        hours: Planned spin duration in hours (0.1-72).
        sedimentation_coefficient_s: Particle sedimentation coefficient in
            Svedberg units (1-100000).

    Returns:
        Dict with the k-factor, clearing time in hours, RCF at both radii
        and a sufficiency verdict for the planned duration.
    """
    key = _resolve_rotor(rotor)
    if key not in ROTORS:
        return {"ok": False, "error": f"unknown rotor '{rotor}'", "available_rotors": sorted(ROTORS)}
    if rpm <= 0 or hours <= 0 or sedimentation_coefficient_s <= 0:
        return {"ok": False, "error": "rpm, hours and sedimentation_coefficient_s must all be positive"}

    spec = ROTORS[key]
    if rpm > spec["max_rpm"]:
        return {"ok": False, "error": f"rpm {rpm} exceeds rotor {key} maximum {spec['max_rpm']} rpm"}

    omega = 2.0 * math.pi * rpm / 60.0
    k_factor = math.log(spec["r_max_cm"] / spec["r_min_cm"]) * 1.0e13 / (3600.0 * omega ** 2)
    clearing_h = k_factor / sedimentation_coefficient_s
    rcf_min = RCF_COEFFICIENT * spec["r_min_cm"] * rpm ** 2
    rcf_max = RCF_COEFFICIENT * spec["r_max_cm"] * rpm ** 2

    return {
        "ok": True,
        "rotor": key,
        "rpm": rpm,
        "k_factor": round(k_factor, 1),
        "sedimentation_coefficient_s": sedimentation_coefficient_s,
        "clearing_time_hours": round(clearing_h, 2),
        "planned_hours": hours,
        "duration_sufficient": clearing_h <= hours,
        "rcf_at_r_min_x_g": round(rcf_min, 1),
        "rcf_at_r_max_x_g": round(rcf_max, 1),
        "formula": "k = ln(r_max/r_min) * 1e13 / (3600 * omega^2); t(h) = k / s(S)",
        "note": f"Planned {hours} h spin {'clears' if clearing_h <= hours else 'does not clear'} the particle "
                f"(requires {clearing_h:.2f} h at {rpm} rpm).",
    }


@mcp.tool
@return_as_dict
def validate_run(rotor: str, tubes: int, speed_rpm: int, temp_c: float) -> Dict[str, Any]:
    """Validate a planned centrifuge run against the rotor specification.

    Cross-checks the rotor identifier, tube/slot count, speed and setpoint
    temperature against the embedded rotor table (maximum tube count,
    maximum rated rpm and permissible temperature range).

    Args:
        rotor: Rotor identifier, e.g. "FA-45x24".
        tubes: Number of filled tube positions in the planned run.
        speed_rpm: Planned rotor speed in rpm.
        temp_c: Planned setpoint temperature in degrees Celsius.

    Returns:
        Dict with an ok flag, the rotor specification and a violations
        list (empty when the run is valid).
    """
    key = _resolve_rotor(rotor)
    if key not in ROTORS:
        return {"ok": False, "error": f"unknown rotor '{rotor}'", "available_rotors": sorted(ROTORS)}

    spec = ROTORS[key]
    violations: list = []
    if tubes <= 0:
        violations.append(f"tube count must be positive (got {tubes})")
    elif tubes > spec["max_tubes"]:
        violations.append(f"tube count {tubes} exceeds rotor capacity {spec['max_tubes']} ({spec['capacity']})")
    if tubes > 0 and tubes < spec["max_tubes"] and spec["max_tubes"] > 6 and tubes % 2 == 1:
        violations.append(f"odd tube count {tubes}; load symmetrically for balance")
    if speed_rpm <= 0:
        violations.append(f"speed must be positive (got {speed_rpm} rpm)")
    elif speed_rpm > spec["max_rpm"]:
        violations.append(f"speed {speed_rpm} rpm exceeds rotor maximum {spec['max_rpm']} rpm")
    if not (spec["temp_min_c"] <= temp_c <= spec["temp_max_c"]):
        violations.append(
            f"temperature {temp_c} C outside rotor range {spec['temp_min_c']} to {spec['temp_max_c']} C"
        )

    rcf_at_max = RCF_COEFFICIENT * spec["r_max_cm"] * min(speed_rpm, spec["max_rpm"]) ** 2
    return {
        "ok": len(violations) == 0,
        "rotor": key,
        "rotor_spec": spec,
        "planned_run": {"tubes": tubes, "speed_rpm": speed_rpm, "temp_c": temp_c},
        "rcf_at_r_max_x_g": round(rcf_at_max, 1),
        "violations": violations,
        "verdict": "run authorized" if not violations else "run rejected; correct violations above",
    }


print("Starting Centrifuge Controller MCP server with streamable-http transport...")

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
