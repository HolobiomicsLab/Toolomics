#!/usr/bin/env python3

"""
Autosampler Queue MCP Server

Queue inspection for HPLC autosamplers: current sequence status with
per-injection detail and progress, completion-time estimation from cycle
time, and tray occupancy maps with vial barcodes.
"""

import os
import sys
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
Autosampler Queue MCP Server provides tools for inspecting the injection
queue of an autosampler-equipped chromatography system (per-injection
status, progress percent, firmware), estimating sequence completion time
from the method cycle time, and mapping tray occupancy with vial barcodes.
"""

mcp = FastMCP(
    name="Autosampler Queue MCP",
    instructions=description,
)


def _seed(*parts) -> int:
    """Deterministic seed derived from inputs so results are reproducible."""
    digest = hashlib.md5("::".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


BASE_NOW_EPOCH = 1768435200  # 2026-01-15T00:00:00Z, fixed scheduler clock reference

FIRMWARE_VERSIONS = ["v2.4.1", "v3.1.0", "v4.2.1", "v5.0.3"]
QUEUE_METHODS = ["default_gradient_30min", "fast_screen_10min", "isocratic_50_50"]
INJECTION_VOLUMES_UL = [1.0, 2.0, 5.0, 10.0, 20.0]
DEFAULT_CYCLE_TIME_MIN = 8.5

TRAYS = {
    "A": {"side": "left", "rows": "ABCDEF", "columns": 9, "note": "54-position tray, 2 mL vials"},
    "B": {"side": "right", "rows": "ABCDEF", "columns": 9, "note": "54-position tray, 2 mL vials"},
}


def _iso(epoch_seconds: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(epoch_seconds))


@mcp.tool
@return_as_dict
def get_queue_status(instrument_id: str) -> Dict[str, Any]:
    """Return the current autosampler injection queue and progress.

    Reports the full injection sequence for the instrument: per-injection
    tray position, sample identifier, method, injection volume and status
    (injected/queued). Progress percent is derived from the completed
    injection count relative to the sequence length, and an estimated
    remaining time is computed at the default cycle time.

    Args:
        instrument_id: Registered instrument identifier, e.g. "HPLC-02".

    Returns:
        Dict with the injection list, completed/remaining counts, progress
        percent, current position, firmware version and warnings.
    """
    rng = random.Random(_seed("queue", instrument_id))
    total = rng.randint(10, 40)
    completed = rng.randint(0, total)
    firmware = rng.choice(FIRMWARE_VERSIONS)

    injections: list = []
    for pos in range(1, total + 1):
        injections.append({
            "position": pos,
            "sample_id": f"S-{rng.randint(0, 99999):05d}",
            "method": rng.choice(QUEUE_METHODS),
            "injection_volume_ul": rng.choice(INJECTION_VOLUMES_UL),
            "status": "injected" if pos <= completed else "queued",
        })

    remaining = total - completed
    warnings: list = []
    if completed == 0:
        warnings.append("sequence loaded but no injections completed yet")
    if remaining == 0:
        warnings.append("sequence finished; load next sequence or park needle")

    return {
        "ok": True,
        "instrument_id": instrument_id,
        "firmware": firmware,
        "queue_length": total,
        "completed": completed,
        "remaining": remaining,
        "progress_pct": round(completed / total * 100.0, 1),
        "current_position": min(completed + 1, total),
        "next_sample": injections[min(completed, total - 1)]["sample_id"] if remaining else None,
        "estimated_remaining_min": round(remaining * DEFAULT_CYCLE_TIME_MIN, 1),
        "injections": injections,
        "warnings": warnings,
    }


@mcp.tool
@return_as_dict
def estimate_completion(instrument_id: str, injection_count_remaining: int,
                        cycle_time_min: float = 8.5) -> Dict[str, Any]:
    """Estimate when the running sequence will finish.

    Multiplies the remaining injection count by the per-injection cycle time
    (draw, inject, gradient re-equilibration) and returns the remaining
    hours/minutes plus the projected completion timestamp from the fixed
    scheduler clock (2026-01-15T00:00:00Z base).

    Args:
        instrument_id: Registered instrument identifier, echoed in the result.
        injection_count_remaining: Number of injections still queued.
        cycle_time_min: Total per-injection cycle time in minutes including
            re-equilibration (default 8.5).

    Returns:
        Dict with remaining minutes/hours and projected completion ISO
        timestamp.
    """
    if injection_count_remaining < 0:
        return {"ok": False, "error": "injection_count_remaining must be >= 0"}
    if cycle_time_min <= 0:
        return {"ok": False, "error": "cycle_time_min must be > 0"}

    remaining_min = injection_count_remaining * cycle_time_min
    completion_epoch = BASE_NOW_EPOCH + remaining_min * 60.0

    return {
        "ok": True,
        "instrument_id": instrument_id,
        "injections_remaining": injection_count_remaining,
        "cycle_time_min": cycle_time_min,
        "remaining_minutes": round(remaining_min, 1),
        "remaining_hours": round(remaining_min / 60.0, 2),
        "projected_completion": _iso(completion_epoch),
        "reference_now": _iso(BASE_NOW_EPOCH),
        "note": "Projection assumes uninterrupted runs at the stated cycle time; add 5-10% for wash/equilibration overhead.",
    }


@mcp.tool
@return_as_dict
def tray_map(tray_id: str = "A") -> Dict[str, Any]:
    """Return the occupancy map of a 54-position autosampler tray.

    Layouts the requested tray (6 rows x 9 columns, 54 positions) with
    seeded occupancy, vial barcodes and assigned sample identifiers for
    occupied positions, plus per-tray utilisation.

    Args:
        tray_id: Tray identifier, "A" (left) or "B" (right).

    Returns:
        Dict with the position grid, occupied/empty counts, utilisation
        percent and per-position detail for occupied slots.
    """
    key = tray_id.strip().upper()
    if key not in TRAYS:
        return {"ok": False, "error": f"unknown tray '{tray_id}' (available: {sorted(TRAYS)})"}
    tray = TRAYS[key]

    frac_rng = random.Random(_seed("tray-occupancy", key))
    occupancy = frac_rng.uniform(0.55, 0.85)

    grid: list = []
    occupied_detail: list = []
    occupied_count = 0
    for row in tray["rows"]:
        row_entries: list = []
        for col in range(1, tray["columns"] + 1):
            position = f"{row}{col}"
            rng = random.Random(_seed("tray", key, position))
            if rng.random() < occupancy:
                barcode = f"V{rng.randint(10_000_000, 99_999_999)}"
                sample_id = f"S-{rng.randint(0, 99999):05d}"
                occupied_count += 1
                row_entries.append({"position": position, "occupied": True, "barcode": barcode})
                occupied_detail.append({"position": position, "barcode": barcode, "sample_id": sample_id})
            else:
                row_entries.append({"position": position, "occupied": False, "barcode": None})
        grid.append({"row": row, "positions": row_entries})

    total_positions = len(tray["rows"]) * tray["columns"]
    return {
        "ok": True,
        "tray_id": key,
        "tray": tray,
        "total_positions": total_positions,
        "occupied": occupied_count,
        "empty": total_positions - occupied_count,
        "utilization_pct": round(occupied_count / total_positions * 100.0, 1),
        "grid": grid,
        "occupied_positions": occupied_detail,
    }


print("Starting Autosampler Queue MCP server with streamable-http transport...")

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
