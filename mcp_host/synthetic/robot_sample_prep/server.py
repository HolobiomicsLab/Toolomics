#!/usr/bin/env python3

"""
Laboratory Robot Sample Preparation MCP Server

Protocol-level interface to a deck-mounted liquid-handling robot: protocol
simulation with per-step timestamps, volume accounting and tip logistics,
runtime estimation from per-operation timing constants, labware catalogue
validation, and liquid-class parameter recommendations matched to sample
rheology.
"""

import os
import sys
import json
import random
import hashlib
import time
from pathlib import Path
from typing import Dict, Any

project_root = Path(__file__).resolve().parents[3]
sys.path.append(str(project_root))
from shared import return_as_dict

from fastmcp import FastMCP

description = """
Laboratory Robot Sample Preparation MCP Server provides tools for simulating
liquid-handling protocols step by step with volume accounting, tip tracking
and timestamped run logs, estimating total run time from per-operation timing
constants, validating labware names against the on-deck catalogue, and
recommending pipetting liquid classes (aspirate/dispense rates, blowout,
pre-wet cycles) for common sample matrices.
"""

mcp = FastMCP(
    name="Laboratory Robot Sample Preparation MCP",
    instructions=description,
)


def _seed(*parts) -> int:
    """Deterministic seed derived from inputs so results are reproducible."""
    digest = hashlib.md5("::".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


BASE_EPOCH = 1767225600  # 2026-01-01T00:00:00Z, fixed protocol clock reference

PIPETTE_MAX_UL = {
    "p20_single": 20.0,
    "p20_multi": 20.0,
    "p300_single": 300.0,
    "p300_multi": 300.0,
    "p1000_single": 1000.0,
}

# Per-operation motion model: fixed overhead plus volumetric term.
OP_TIMING_S = {
    "transfer": {"overhead_s": 8.0, "per_ul_s": 0.012},   # aspirate + move + dispense
    "mix": {"overhead_s": 4.0, "per_ul_s": 0.024},        # repeated aspirate/dispense cycles
    "pick_tip": {"overhead_s": 5.0, "per_ul_s": 0.0},
    "drop_tip": {"overhead_s": 3.0, "per_ul_s": 0.0},
    "blowout": {"overhead_s": 2.5, "per_ul_s": 0.0},
}

LABWARE_CATALOGUE = {
    "opentrons_96_tiprack_1000ul": {
        "kind": "tiprack", "well_count": 96, "grid": "8 rows x 12 columns",
        "volume_ul": [50, 1000], "compatible_modules": ["temperature_module_gen2", "magnetic_module_gen2"],
    },
    "opentrons_96_tiprack_300ul": {
        "kind": "tiprack", "well_count": 96, "grid": "8 rows x 12 columns",
        "volume_ul": [10, 300], "compatible_modules": ["temperature_module_gen2", "magnetic_module_gen2"],
    },
    "corning_96_wellplate_360ul_flat": {
        "kind": "wellplate", "well_count": 96, "grid": "8 rows x 12 columns",
        "volume_ul": [0, 360], "compatible_modules": ["temperature_module_gen2", "magnetic_module_gen2", "thermocycler"],
    },
    "nest_12_reservoir_15ml": {
        "kind": "reservoir", "well_count": 12, "grid": "1 row x 12 columns",
        "volume_ul": [0, 15000], "compatible_modules": ["temperature_module_gen2"],
    },
    "nest_96_wellplate_2ml_deep": {
        "kind": "deep-well plate", "well_count": 96, "grid": "8 rows x 12 columns",
        "volume_ul": [0, 2000], "compatible_modules": ["magnetic_module_gen2"],
    },
    "agilent_384_wellplate_80ul_lobase": {
        "kind": "wellplate", "well_count": 384, "grid": "16 rows x 24 columns",
        "volume_ul": [0, 80], "compatible_modules": ["temperature_module_gen2"],
    },
    "biorad_96_alumblock_200ul_pcr": {
        "kind": "PCR plate/aluminum block", "well_count": 96, "grid": "8 rows x 12 columns",
        "volume_ul": [0, 200], "compatible_modules": ["thermocycler", "temperature_module_gen2"],
    },
}

LIQUID_CLASSES = {
    "aqueous": {
        "aspirate_rate_ul_s": 150, "dispense_rate_ul_s": 300, "blowout_passes": 0,
        "pre_wet_cycles": 0, "aspirate_delay_s": 0.0, "retract_delay_s": 0.0, "touch_tip": False,
        "notes": "Default water-like viscosity; standard rates apply.",
    },
    "glycerol": {
        "aspirate_rate_ul_s": 40, "dispense_rate_ul_s": 50, "blowout_passes": 5,
        "pre_wet_cycles": 0, "aspirate_delay_s": 1.0, "retract_delay_s": 0.5, "touch_tip": True,
        "notes": "High viscosity; slow aspirate/dispense, extended blowout, tip retention after dispense.",
    },
    "volatile": {
        "aspirate_rate_ul_s": 200, "dispense_rate_ul_s": 200, "blowout_passes": 1,
        "pre_wet_cycles": 2, "aspirate_delay_s": 1.0, "retract_delay_s": 0.0, "touch_tip": True,
        "notes": "Low surface tension and high vapor pressure; pre-wet twice and dispense near well bottom.",
    },
    "genomic_dna": {
        "aspirate_rate_ul_s": 50, "dispense_rate_ul_s": 80, "blowout_passes": 3,
        "pre_wet_cycles": 1, "aspirate_delay_s": 0.5, "retract_delay_s": 1.5, "touch_tip": False,
        "notes": "Shear-sensitive; slow rates with slow tip retraction to avoid fragmenting high-molecular-weight DNA.",
    },
}

SAMPLE_TYPE_MAP = {
    "aqueous": "aqueous", "water": "aqueous", "buffer": "aqueous", "media": "aqueous",
    "culture": "aqueous", "pbs": "aqueous", "saline": "aqueous",
    "glycerol": "glycerol", "glycerol_stock": "glycerol", "glycerol_stock_50pct": "glycerol",
    "ethanol": "volatile", "solvent": "volatile", "acetone": "volatile", "methanol": "volatile",
    "volatile": "volatile", "acn": "volatile",
    "genomic_dna": "genomic_dna", "gdna": "genomic_dna", "dna": "genomic_dna",
    "genomicdna": "genomic_dna", "high_mw_dna": "genomic_dna",
}


@mcp.tool
@return_as_dict
def simulate_protocol(steps_json: str) -> Dict[str, Any]:
    """Simulate a liquid-handling protocol and return a timestamped run log.

    Parses a JSON-encoded list of protocol steps and replays them against the
    pipette specification table. Produces a per-step log with cumulative
    timestamps (fixed base clock 2026-01-01T00:00:00Z plus per-operation
    durations), volume totals per liquid class in microlitres, total
    transferred volume, and consumed tip count. Volumes are validated to be
    positive and within the pipette maximum (P20 20 uL, P300 300 uL,
    P1000 1000 uL).

    Args:
        steps_json: JSON list of step objects. Recognised fields per step:
            op ("transfer" | "mix" | "pick_tip" | "drop_tip" | "blowout"),
            volume_ul (float), source (str), dest (str), tip (str),
            liquid_class (str), pipette (str, default "p300_single").

    Returns:
        Dict with ok flag, per-step log entries, totals_per_liquid_class (uL),
        total_volume_ul, tip_count, elapsed_min, run window and warnings.
    """
    try:
        steps = json.loads(steps_json)
    except json.JSONDecodeError as exc:
        return {"ok": False, "error": f"steps_json is not valid JSON: {exc}"}
    if not isinstance(steps, list) or not steps:
        return {"ok": False, "error": "steps_json must be a non-empty JSON list"}

    log: list = []
    warnings: list = []
    totals_by_class: Dict[str, float] = {}
    total_volume = 0.0
    tip_count = 0
    elapsed = 0.0
    tip_in_use = False
    auto_pick_assumed = 0

    for idx, step in enumerate(steps, start=1):
        op = str(step.get("op", "")).lower()
        if op not in OP_TIMING_S:
            warnings.append(f"step {idx}: unknown op '{op}' skipped")
            continue
        timing = OP_TIMING_S[op]
        volume = float(step.get("volume_ul", 0.0) or 0.0)
        pipette = str(step.get("pipette", "p300_single"))
        liquid_class = str(step.get("liquid_class", "aqueous"))
        max_ul = PIPETTE_MAX_UL.get(pipette)

        if op in ("transfer", "mix"):
            if max_ul is None:
                warnings.append(f"step {idx}: unknown pipette '{pipette}', volume not range-checked")
            if volume <= 0:
                warnings.append(f"step {idx}: {op} volume_ul {volume} must be > 0 (step skipped in totals)")
            else:
                if max_ul is not None and volume > max_ul:
                    warnings.append(
                        f"step {idx}: volume_ul {volume} exceeds {pipette} maximum {max_ul} uL"
                    )
                totals_by_class[liquid_class] = totals_by_class.get(liquid_class, 0.0) + volume
                total_volume += volume
            if not tip_in_use:
                auto_pick_assumed += 1
                warnings.append(f"step {idx}: {op} with no active tip (auto pick_tip assumed)")

        if op == "pick_tip":
            tip_count += 1
            tip_in_use = True
        elif op == "drop_tip":
            tip_in_use = False

        rng = random.Random(_seed("simstep", idx, op, volume, liquid_class))
        duration = timing["overhead_s"] + volume * timing["per_ul_s"]
        duration *= 1.0 + rng.uniform(-0.05, 0.08)
        entry: Dict[str, Any] = {
            "step": idx,
            "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(BASE_EPOCH + elapsed)),
            "op": op,
            "elapsed_s": round(elapsed, 1),
            "duration_s": round(duration, 1),
        }
        for key in ("source", "dest", "tip", "volume_ul", "liquid_class"):
            if key in step:
                entry[key] = step[key]
        log.append(entry)
        elapsed += duration

    return {
        "ok": len(warnings) == 0,
        "status": "simulated",
        "steps_parsed": len(steps),
        "log": log,
        "totals_per_liquid_class_ul": {k: round(v, 1) for k, v in sorted(totals_by_class.items())},
        "total_volume_ul": round(total_volume, 1),
        "tip_count": tip_count,
        "auto_pick_tip_assumed": auto_pick_assumed,
        "elapsed_min": round(elapsed / 60.0, 1),
        "run_window": {
            "start": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(BASE_EPOCH)),
            "end": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(BASE_EPOCH + elapsed)),
        },
        "warnings": warnings,
    }


@mcp.tool
@return_as_dict
def estimate_runtime(steps_json: str, pipette: str = "p300_single") -> Dict[str, Any]:
    """Estimate protocol run time in minutes from per-operation timing constants.

    Sums fixed motion overhead plus a volumetric term (aspirate/dispense at
    default rates, approximately 1 s per mL for transfers and twice that for
    mix cycles) over all parsed steps. The estimate excludes deck setup and
    module equilibration.

    Args:
        steps_json: JSON list of step objects (same schema as simulate_protocol).
        pipette: Pipette identifier used for volume range validation
            (e.g. "p300_single", "p20_single", "p1000_single").

    Returns:
        Dict with total estimated minutes/seconds, per-operation-count
        breakdown, and validation warnings.
    """
    try:
        steps = json.loads(steps_json)
    except json.JSONDecodeError as exc:
        return {"ok": False, "error": f"steps_json is not valid JSON: {exc}"}
    if not isinstance(steps, list) or not steps:
        return {"ok": False, "error": "steps_json must be a non-empty JSON list"}

    max_ul = PIPETTE_MAX_UL.get(pipette)
    warnings: list = []
    if max_ul is None:
        warnings.append(f"unknown pipette '{pipette}', timings still apply but volumes are not range-checked")

    op_counts: Dict[str, int] = {}
    total_s = 0.0
    for idx, step in enumerate(steps, start=1):
        op = str(step.get("op", "")).lower()
        if op not in OP_TIMING_S:
            warnings.append(f"step {idx}: unknown op '{op}' ignored")
            continue
        volume = float(step.get("volume_ul", 0.0) or 0.0)
        if op in ("transfer", "mix") and max_ul is not None and volume > max_ul:
            warnings.append(f"step {idx}: volume_ul {volume} exceeds {pipette} maximum {max_ul} uL")
        total_s += OP_TIMING_S[op]["overhead_s"] + volume * OP_TIMING_S[op]["per_ul_s"]
        op_counts[op] = op_counts.get(op, 0) + 1

    return {
        "ok": len(warnings) == 0,
        "pipette": pipette,
        "steps_analysed": len(steps),
        "op_counts": op_counts,
        "estimated_seconds": round(total_s, 1),
        "estimated_minutes": round(total_s / 60.0, 1),
        "timing_model": {op: OP_TIMING_S[op] for op in sorted(op_counts)},
        "warnings": warnings,
    }


@mcp.tool
@return_as_dict
def validate_labware(labware_name: str) -> Dict[str, Any]:
    """Validate a labware name against the robot's on-deck catalogue.

    Checks the requested labware against the embedded catalogue and returns
    its well grid geometry, working volume range in microlitres and the deck
    modules it is compatible with. Case-insensitive; close matches are
    suggested when the exact name is not found.

    Args:
        labware_name: Labware identifier, e.g. "corning_96_wellplate_360ul_flat".

    Returns:
        Dict with found flag, labware geometry/volume/module metadata and
        suggestions for near-miss names.
    """
    key = labware_name.strip().lower()
    if key in LABWARE_CATALOGUE:
        info = dict(LABWARE_CATALOGUE[key])
        info["name"] = key
        return {"found": True, "labware": info}

    suggestions = [name for name in LABWARE_CATALOGUE if key and key in name]
    if not suggestions and key:
        token = key.split("_")[0]
        suggestions = [name for name in LABWARE_CATALOGUE if token and token in name]
    return {
        "found": False,
        "labware_name": labware_name,
        "error": f"labware '{labware_name}' is not in the on-deck catalogue",
        "suggestions": sorted(suggestions)[:5],
        "catalogue_size": len(LABWARE_CATALOGUE),
    }


@mcp.tool
@return_as_dict
def suggest_liquid_class(sample_type: str) -> Dict[str, Any]:
    """Recommend pipetting liquid-class parameters for a sample matrix.

    Maps a free-text sample type to a liquid class and returns the matching
    aspirate/dispense rates (uL/s), blowout passes, pre-wet cycles, settle
    delays and touch-tip recommendation. Unknown sample types fall back to
    the aqueous default with a note.

    Args:
        sample_type: Sample matrix description, e.g. "glycerol_stock",
            "ethanol", "genomic_dna", "buffer".

    Returns:
        Dict with the resolved liquid class, full parameter set and any
        applicability note.
    """
    key = sample_type.strip().lower().replace("-", "_").replace(" ", "_")
    liquid_class = SAMPLE_TYPE_MAP.get(key)
    if liquid_class is None:
        liquid_class = "aqueous"
        note = f"sample type '{sample_type}' not in mapping table; aqueous default applied"
    else:
        note = LIQUID_CLASSES[liquid_class]["notes"]
    params = dict(LIQUID_CLASSES[liquid_class])
    return {
        "sample_type": sample_type,
        "liquid_class": liquid_class,
        "defaulted": key not in SAMPLE_TYPE_MAP,
        "parameters": params,
        "note": note,
        "available_classes": sorted(LIQUID_CLASSES),
    }


print("Starting Laboratory Robot Sample Preparation MCP server with streamable-http transport...")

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
