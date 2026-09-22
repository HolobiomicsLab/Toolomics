#!/usr/bin/env python3

"""
Freezer Inventory MCP Server

Cold-storage sample inventory: sample lookup with fuzzy matching, per-box
contents with a position occupancy grid, and aggregate storage reporting
with utilisation percentages across boxes and temperature classes.
"""

import os
import sys
import random
import hashlib
import time
from pathlib import Path
from typing import Dict, Any, List

project_root = Path(__file__).resolve().parents[3]
sys.path.append(str(project_root))
from shared import return_as_dict

from fastmcp import FastMCP

description = """
Freezer Inventory MCP Server provides tools for locating samples stored
in ultra-low and minus-twenty freezers (exact or fuzzy identifier match),
listing the contents of a storage box with a full position occupancy
grid, and generating an aggregate storage report with counts by sample
type, temperature class and box plus utilisation percentages.
"""

mcp = FastMCP(
    name="Freezer Inventory MCP",
    instructions=description,
)


def _seed(*parts) -> int:
    """Deterministic seed derived from inputs so results are reproducible."""
    digest = hashlib.md5("::".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


BASE_EPOCH = 1767225600  # 2026-01-01T00:00:00Z, fixed inventory clock reference
BOX_ROWS = "ABCDEFGHI"
BOX_COLS = 9

BOXES: Dict[str, Dict[str, Any]] = {
    "BX-101": {"freezer": "F2 (-20 C chest)", "temp_class": "-20"},
    "BX-102": {"freezer": "F2 (-20 C chest)", "temp_class": "-20"},
    "BX-201": {"freezer": "F1 (-80 C upright)", "temp_class": "-80"},
    "BX-202": {"freezer": "F1 (-80 C upright)", "temp_class": "-80"},
    "BX-203": {"freezer": "F3 (-80 C upright)", "temp_class": "-80"},
}

# (sample_id, box, position, type, owner)
_RAW_SAMPLES = [
    ("FB-1042", "BX-201", "D7", "plasmid", "lmenard"),
    ("FB-1087", "BX-201", "E2", "plasmid", "aokonfe"),
    ("FB-1091", "BX-201", "C4", "glycerol_stock", "svarga"),
    ("FB-1150", "BX-201", "B1", "serum", "rperez"),
    ("FB-1151", "BX-201", "B2", "serum", "rperez"),
    ("FB-1188", "BX-201", "G4", "plasmid", "jthoma"),
    ("FB-1203", "BX-201", "A9", "glycerol_stock", "mweller"),
    ("FB-1500", "BX-201", "A1", "plasmid", "lmenard"),
    ("FB-1301", "BX-202", "A1", "plasmid", "lmenard"),
    ("FB-1315", "BX-202", "C3", "glycerol_stock", "aokonfe"),
    ("FB-1320", "BX-202", "D5", "enzyme", "svarga"),
    ("FB-1333", "BX-202", "E8", "serum", "jthoma"),
    ("FB-1341", "BX-202", "F1", "glycerol_stock", "chyune"),
    ("FB-1362", "BX-202", "B4", "enzyme", "mweller"),
    ("FB-1380", "BX-202", "H9", "plasmid", "lmenard"),
    ("FB-1601", "BX-202", "I9", "glycerol_stock", "dbossar"),
    ("FB-1404", "BX-203", "C1", "plasmid", "svarga"),
    ("FB-1425", "BX-203", "E5", "glycerol_stock", "jthoma"),
    ("FB-1430", "BX-203", "F3", "enzyme", "aokonfe"),
    ("FB-1444", "BX-203", "D9", "serum", "mweller"),
    ("FB-1455", "BX-203", "A5", "glycerol_stock", "dbossar"),
    ("FB-1460", "BX-203", "G1", "plasmid", "chyune"),
    ("FB-1471", "BX-203", "H2", "serum", "rperez"),
    ("FB-1702", "BX-203", "B2", "serum", "lmenard"),
    ("FB-2001", "BX-101", "A1", "enzyme", "chyune"),
    ("FB-2015", "BX-101", "B3", "glycerol_stock", "lmenard"),
    ("FB-2026", "BX-101", "C6", "serum", "aokonfe"),
    ("FB-2034", "BX-101", "D2", "glycerol_stock", "rperez"),
    ("FB-2048", "BX-101", "E4", "plasmid", "mweller"),
    ("FB-2059", "BX-101", "F6", "enzyme", "svarga"),
    ("FB-2077", "BX-101", "H1", "glycerol_stock", "dbossar"),
    ("FB-2201", "BX-101", "D7", "enzyme", "jthoma"),
    ("FB-2101", "BX-102", "B5", "serum", "chyune"),
    ("FB-2112", "BX-102", "C8", "plasmid", "lmenard"),
    ("FB-2123", "BX-102", "D4", "enzyme", "rperez"),
    ("FB-2145", "BX-102", "E1", "serum", "mweller"),
    ("FB-2156", "BX-102", "F2", "plasmid", "aokonfe"),
    ("FB-2178", "BX-102", "H4", "glycerol_stock", "chyune"),
    ("FB-2190", "BX-102", "B8", "plasmid", "rperez"),
    ("FB-2301", "BX-102", "G6", "plasmid", "svarga"),
]


def _build_samples() -> List[Dict[str, Any]]:
    samples: list = []
    for sample_id, box, position, sample_type, owner in _RAW_SAMPLES:
        rng = random.Random(_seed("frz-date", sample_id))
        stored_epoch = BASE_EPOCH - rng.randint(30, 700) * 86400
        samples.append({
            "sample_id": sample_id,
            "box": box,
            "position": position,
            "type": sample_type,
            "owner": owner,
            "date_stored": time.strftime("%Y-%m-%d", time.gmtime(stored_epoch)),
            "temp_class": BOXES[box]["temp_class"],
            "freezer": BOXES[box]["freezer"],
        })
    return samples


SAMPLES = _build_samples()


def _digits(text: str) -> str:
    return "".join(ch for ch in text if ch.isdigit())


@mcp.tool
@return_as_dict
def find_sample(sample_id: str) -> Dict[str, Any]:
    """Locate a stored sample by identifier, with fuzzy suffix matching.

    Matches the identifier case-insensitively against the inventory. When
    no exact match exists, falls back to numeric-suffix matching (so
    "1042" or "fb-1042" resolve to FB-1042) and substring matching, then
    lists candidates.

    Args:
        sample_id: Sample identifier, e.g. "FB-1042" or its numeric part.

    Returns:
        Dict with the located sample record (box, position, type, owner,
        date stored, temperature class) or candidate suggestions.
    """
    key = sample_id.strip().upper()
    for sample in SAMPLES:
        if sample["sample_id"] == key:
            return {"ok": True, "match_type": "exact", "sample": sample}

    digits = _digits(key)
    candidates = []
    if digits:
        candidates = [s for s in SAMPLES if _digits(s["sample_id"]) == digits]
    match_type = "numeric_suffix"
    if not candidates:
        candidates = [s for s in SAMPLES if key in s["sample_id"]]
        match_type = "substring"
    if not candidates:
        candidates = [s for s in SAMPLES if key and key in s["type"].upper()]
        match_type = "type_hint"

    if len(candidates) == 1:
        return {"ok": True, "match_type": match_type, "sample": candidates[0]}
    if candidates:
        return {"ok": True, "match_type": match_type, "multiple_matches": True,
                "candidates": [c["sample_id"] for c in candidates]}
    return {"ok": False, "error": f"no inventory entry matches '{sample_id}'",
            "inventory_size": len(SAMPLES)}


@mcp.tool
@return_as_dict
def list_contents(box: str) -> Dict[str, Any]:
    """List the contents of a storage box with a position occupancy grid.

    Returns every sample stored in the box plus a rendered 9x9 grid
    (rows A-I, columns 1-9) showing the sample identifier in each occupied
    position and "." in free positions.

    Args:
        box: Box identifier, e.g. "BX-201".

    Returns:
        Dict with the box metadata, sample list, occupancy grid and
        free-position count.
    """
    key = box.strip().upper()
    if key not in BOXES:
        return {"ok": False, "error": f"unknown box '{box}'", "available_boxes": sorted(BOXES)}

    contents = [s for s in SAMPLES if s["box"] == key]
    grid: List[Dict[str, Any]] = []
    free_positions = 0
    for row in BOX_ROWS:
        cells: List[str] = []
        for col in range(1, BOX_COLS + 1):
            position = f"{row}{col}"
            entry = next((s for s in contents if s["position"] == position), None)
            if entry:
                cells.append(entry["sample_id"])
            else:
                cells.append(".")
                free_positions += 1
        grid.append({"row": row, "cells": cells})

    return {
        "ok": True,
        "box": key,
        "storage": BOXES[key],
        "grid_dimensions": {"rows": BOX_ROWS, "columns": BOX_COLS},
        "occupancy_grid": grid,
        "samples": contents,
        "sample_count": len(contents),
        "free_positions": free_positions,
        "capacity": len(BOX_ROWS) * BOX_COLS,
    }


@mcp.tool
@return_as_dict
def storage_report() -> Dict[str, Any]:
    """Generate an aggregate storage report across all boxes.

    Counts samples by type, temperature class and box, and computes
    utilisation as occupied positions over the 81-position capacity of
    each box, with the overall fleet utilisation.

    Args:
        No arguments; the report covers the entire embedded inventory.

    Returns:
        Dict with counts by type, temperature class and box, per-box and
        overall utilisation percentages.
    """
    by_type: Dict[str, int] = {}
    by_temp: Dict[str, int] = {}
    by_box: Dict[str, int] = {}
    for sample in SAMPLES:
        by_type[sample["type"]] = by_type.get(sample["type"], 0) + 1
        by_temp[sample["temp_class"]] = by_temp.get(sample["temp_class"], 0) + 1
        by_box[sample["box"]] = by_box.get(sample["box"], 0) + 1

    capacity_per_box = len(BOX_ROWS) * BOX_COLS
    per_box: Dict[str, Any] = {}
    for box_name in sorted(BOXES):
        occupied = by_box.get(box_name, 0)
        per_box[box_name] = {
            "freezer": BOXES[box_name]["freezer"],
            "temp_class": BOXES[box_name]["temp_class"],
            "samples": occupied,
            "utilization_pct": round(occupied / capacity_per_box * 100.0, 1),
        }

    total_capacity = len(BOXES) * capacity_per_box
    return {
        "ok": True,
        "total_samples": len(SAMPLES),
        "boxes": len(BOXES),
        "counts_by_type": dict(sorted(by_type.items())),
        "counts_by_temp_class": dict(sorted(by_temp.items())),
        "counts_by_box": dict(sorted(by_box.items())),
        "per_box": per_box,
        "capacity_per_box": capacity_per_box,
        "overall_utilization_pct": round(len(SAMPLES) / total_capacity * 100.0, 1),
        "owners": sorted({s["owner"] for s in SAMPLES}),
    }


print("Starting Freezer Inventory MCP server with streamable-http transport...")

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
