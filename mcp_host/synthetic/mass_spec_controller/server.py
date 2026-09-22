#!/usr/bin/env python3

"""
Mass Spectrometer Controller MCP Server

Instrument status and vacuum health, electrospray tune-parameter review,
acquisition queue acknowledgement with method cycle-time estimation, and
mass-axis calibration reporting with residual ppm against reference mixes.
"""

import os
import sys
import random
import hashlib
from pathlib import Path
from typing import Dict, Any

project_root = Path(__file__).resolve().parents[3]
sys.path.append(str(project_root))
from shared import return_as_dict

from fastmcp import FastMCP

description = """
Mass Spectrometer Controller MCP Server provides tools for checking
instrument state (vacuum, ion source hours, tune file, calibration age),
reviewing electrospray tune parameters including the S-lens RF table,
acknowledging acquisition queue submissions with estimated cycle times,
and reviewing mass-axis calibration residuals in ppm against standard
reference mixes.
"""

mcp = FastMCP(
    name="Mass Spectrometer Controller MCP",
    instructions=description,
)


def _seed(*parts) -> int:
    """Deterministic seed derived from inputs so results are reproducible."""
    digest = hashlib.md5("::".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


CALIBRATION_MAX_AGE_DAYS = 7
SOURCE_MAINTENANCE_HOURS = 750

TUNE_FILES = [
    "standard_pos_esi.tune",
    "high_sensitivity_pos_esi.tune",
    "standard_neg_esi.tune",
    "low_flow_nano_esi.tune",
]

ACQUISITION_METHODS: Dict[str, float] = {
    "std_dda_top10": 45.0,
    "targeted_prm": 18.0,
    "full_scan_ms1": 12.0,
    "dia_var_windows": 55.0,
}

REFERENCE_MIXES: Dict[str, list] = {
    "agitune": [118.086255, 322.048121, 622.028960, 922.009798,
                1221.990637, 1521.971475, 1620.964775],
    "sodium_formate": [90.976704, 158.963130, 226.949556, 294.935982,
                       362.922408, 430.908834, 594.881687, 862.961506],
    "sodium_tfa": [112.985591, 181.975270, 268.982497, 378.979341, 542.976309],
}

S_LENS_BANDS = [(50, 200), (200, 500), (500, 1000), (1000, 2000)]


@mcp.tool
@return_as_dict
def get_instrument_status(instrument_id: str) -> Dict[str, Any]:
    """Return the operating status and health summary of a mass spectrometer.

    Reports the current state machine position (running/idle/tuning),
    foreline-to-analyzer vacuum in Torr, ion source operating hours,
    active tune file and calibration age in days. Warnings are raised when
    the calibration is older than 7 days, the source is within 100 hours
    of its maintenance interval, or the vacuum reading is elevated.

    Args:
        instrument_id: Registered instrument identifier, e.g. "MS-01".

    Returns:
        Dict with state, vacuum, source hours, tune file, calibration age
        and a warnings list evaluated against maintenance thresholds.
    """
    rng = random.Random(_seed("msstatus", instrument_id))
    state = rng.choices(["running", "idle", "tuning"], weights=[70, 20, 10])[0]
    vacuum_torr = rng.uniform(1.0e-6, 9.0e-6)
    source_hours = round(rng.uniform(50.0, 800.0), 1)
    tune_file = rng.choice(TUNE_FILES)
    cal_age_days = rng.randint(0, 14)

    warnings: list = []
    if cal_age_days > CALIBRATION_MAX_AGE_DAYS:
        warnings.append(f"calibration is {cal_age_days} days old (max {CALIBRATION_MAX_AGE_DAYS}); recalibrate before quantitative work")
    if source_hours > SOURCE_MAINTENANCE_HOURS - 100:
        warnings.append(f"ion source at {source_hours} h, approaching the {SOURCE_MAINTENANCE_HOURS} h maintenance interval")
    if vacuum_torr > 5.0e-6:
        warnings.append(f"analyzer vacuum {vacuum_torr:.2e} Torr is above the 5.0e-6 Torr comfort level; check foreline trap")

    return {
        "ok": True,
        "instrument_id": instrument_id,
        "state": state,
        "vacuum_torr": f"{vacuum_torr:.2e}",
        "ion_source_hours": source_hours,
        "tune_file": tune_file,
        "calibration_age_days": cal_age_days,
        "thresholds": {
            "calibration_max_age_days": CALIBRATION_MAX_AGE_DAYS,
            "source_maintenance_hours": SOURCE_MAINTENANCE_HOURS,
            "vacuum_warning_torr": 5.0e-6,
        },
        "warnings": warnings,
    }


@mcp.tool
@return_as_dict
def get_tune_parameters(instrument_id: str) -> Dict[str, Any]:
    """Return the active electrospray tune parameters for an instrument.

    Reports spray voltage in kV, capillary temperature, sheath and aux gas
    settings, and the S-lens RF level applied per m/z transmission band.

    Args:
        instrument_id: Registered instrument identifier, e.g. "MS-01".

    Returns:
        Dict with source settings and the S-lens RF table (m/z band to RF
        percent).
    """
    rng = random.Random(_seed("mstune", instrument_id))
    spray_kv = round(rng.uniform(2.5, 4.0), 1)
    capillary_c = int(rng.uniform(250, 350))
    sheath_gas = int(rng.uniform(20, 60))
    aux_gas = int(rng.uniform(5, 25))

    s_lens_table: list = []
    for band_lo, band_hi in S_LENS_BANDS:
        rf = int(rng.uniform(45, 95))
        s_lens_table.append({"m_z_band": [band_lo, band_hi], "s_lens_rf_percent": rf})

    return {
        "ok": True,
        "instrument_id": instrument_id,
        "source": "ESI (electrospray ionization)",
        "polarity": rng.choice(["positive", "negative"]),
        "parameters": {
            "spray_voltage_kv": spray_kv,
            "capillary_temp_c": capillary_c,
            "sheath_gas_setting": sheath_gas,
            "aux_gas_setting": aux_gas,
            "sweep_gas_setting": int(rng.uniform(0, 5)),
        },
        "s_lens_rf_table": s_lens_table,
        "units": {
            "spray_voltage_kv": "kilovolt", "capillary_temp_c": "degree Celsius",
            "gas_settings": "arbitrary instrument units 0-100", "s_lens_rf_percent": "percent RF amplitude",
        },
    }


@mcp.tool
@return_as_dict
def queue_acquisition(instrument_id: str, sample_id: str,
                      method: str = "std_dda_top10",
                      injection_volume_ul: float = 1.0) -> Dict[str, Any]:
    """Acknowledge a queued acquisition request for a sample.

    Validates the acquisition method, assigns a run identifier and an
    autosampler position hint, and estimates the cycle time from the
    method table. This is an acknowledgement only; the instrument queue is
    not modified and the operator retains final run-list control.

    Args:
        instrument_id: Registered instrument identifier, e.g. "MS-01".
        sample_id: Sample identifier to queue, e.g. "S-20481".
        method: Acquisition method name; one of "std_dda_top10",
            "targeted_prm", "full_scan_ms1", "dia_var_windows".
        injection_volume_ul: Injection volume in microlitres (0.1-50).

    Returns:
        Dict with queued acknowledgement, run_id, tray position hint and
        estimated cycle time in minutes.
    """
    key = method.strip().lower()
    if key not in ACQUISITION_METHODS:
        return {
            "ok": False,
            "queued": False,
            "error": f"unknown acquisition method '{method}'",
            "available_methods": sorted(ACQUISITION_METHODS),
        }
    if not (0.1 <= injection_volume_ul <= 50.0):
        return {"ok": False, "queued": False, "error": "injection_volume_ul must be between 0.1 and 50"}

    digest = hashlib.md5(f"runid::{instrument_id}::{sample_id}::{key}".encode("utf-8")).hexdigest()
    run_id = f"RUN-{digest[:8].upper()}"
    rng = random.Random(_seed("msqueue", instrument_id, sample_id, key))
    tray = rng.choice(["A", "B"])
    position = rng.randint(1, 54)
    cycle_min = ACQUISITION_METHODS[key]

    return {
        "ok": True,
        "queued": True,
        "instrument_id": instrument_id,
        "sample_id": sample_id,
        "method": key,
        "run_id": run_id,
        "position_hint": f"tray {tray} position {position}",
        "injection_volume_ul": injection_volume_ul,
        "estimated_cycle_time_min": cycle_min,
        "note": "Acknowledged for the next run list build; no queue state was modified.",
    }


@mcp.tool
@return_as_dict
def calibrate_mass_axis(reference: str = "agitune") -> Dict[str, Any]:
    """Report mass-axis calibration residuals against a reference mix.

    Evaluates each reference ion of the selected mix, reporting theoretical
    m/z, observed m/z and the residual in ppm. The calibration passes when
    every residual is within +/-2.0 ppm of theory.

    Args:
        reference: Reference calibrant mix; one of "agitune",
            "sodium_formate", "sodium_tfa".

    Returns:
        Dict with the calibration table (m/z, residual ppm), the worst
        absolute residual and an overall pass/fail verdict.
    """
    key = reference.strip().lower()
    if key not in REFERENCE_MIXES:
        return {
            "ok": False,
            "error": f"unknown reference mix '{reference}'",
            "available_references": sorted(REFERENCE_MIXES),
        }

    rows: list = []
    worst_ppm = 0.0
    for theoretical_mz in REFERENCE_MIXES[key]:
        rng = random.Random(_seed("calib", key, theoretical_mz))
        residual_ppm = round(rng.uniform(-1.9, 1.9), 2)
        observed = theoretical_mz * (1.0 + residual_ppm / 1.0e6)
        worst_ppm = max(worst_ppm, abs(residual_ppm))
        rows.append({
            "theoretical_mz": theoretical_mz,
            "observed_mz": round(observed, 5),
            "residual_ppm": residual_ppm,
        })

    passed = worst_ppm < 2.0
    return {
        "ok": True,
        "reference_mix": key,
        "ion_count": len(rows),
        "calibration_table": rows,
        "mass_range": {"low_mz": min(REFERENCE_MIXES[key]), "high_mz": max(REFERENCE_MIXES[key])},
        "worst_absolute_residual_ppm": round(worst_ppm, 2),
        "acceptance_ppm": 2.0,
        "verdict": "pass" if passed else "fail",
        "report": f"Mass axis within {worst_ppm:.2f} ppm across {len(rows)} reference ions; specification is 2.00 ppm."
                  if passed else
                  f"Worst residual {worst_ppm:.2f} ppm exceeds the 2.00 ppm specification; recalibration required.",
    }


print("Starting Mass Spectrometer Controller MCP server with streamable-http transport...")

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
