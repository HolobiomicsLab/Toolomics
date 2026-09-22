#!/usr/bin/env python3

"""
Reagent Inventory MCP Server

Laboratory reagent stock management: per-reagent stock checks against
minimum levels and expiry, consolidated reorder suggestions with pack-size
rounding, and lot-level chain-of-custody records.
"""

import os
import sys
import math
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
Reagent Inventory MCP Server provides tools for checking individual
reagent stock levels against minimum on-hand quantities and expiry dates,
generating consolidated order suggestions for items that are low,
expired or expiring soon (with quantities rounded to supplier pack
sizes), and retrieving lot-level records with received/tested/opened
chain-of-custody dates.
"""

mcp = FastMCP(
    name="Reagent Inventory MCP",
    instructions=description,
)


def _seed(*parts) -> int:
    """Deterministic seed derived from inputs so results are reproducible."""
    digest = hashlib.md5("::".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


REF_EPOCH = 1768435200  # 2026-01-15T00:00:00Z, fixed stockroom reference date
DAY_S = 86400
EXPIRY_SOON_DAYS = 90

OPERATORS = ["LT", "MB", "KD", "RS", "AY"]

# (name, catalog, volume_ml, min_ml, location, hazard_class, pack_sizes_ml)
_RAW_REAGENTS = [
    ("TAE buffer 1x", "BUF-2010", 3800.0, 1000.0, "Shelf 3 - room temp", "none", [1000, 4000]),
    ("TBS buffer tablets", "BUF-2015", 190.0, 100.0, "Shelf 3 - room temp", "none", [100, 500]),
    ("PBS tablets", "BUF-2020", 480.0, 100.0, "Shelf 3 - room temp", "none", [100, 500]),
    ("Triton X-100", "DET-1100", 85.0, 50.0, "Chemical cabinet - irritants", "irritant", [100, 500]),
    ("Tween-20", "DET-1110", 42.0, 50.0, "Chemical cabinet - irritants", "irritant", [100, 500]),
    ("DMSO anhydrous", "SOL-3001", 410.0, 100.0, "Shelf 4 - room temp", "irritant", [100, 500]),
    ("Glycerol molecular biology grade", "SOL-3005", 720.0, 100.0, "Shelf 4 - room temp", "none", [500, 1000]),
    ("EDTA 0.5M pH 8.0", "BUF-2030", 380.0, 200.0, "Cold room shelf B2", "irritant", [100, 500]),
    ("Tris base", "BUF-2035", 950.0, 250.0, "Shelf 3 - room temp", "irritant", [500, 1000]),
    ("Sodium chloride", "SAL-4001", 2400.0, 500.0, "Shelf 3 - room temp", "none", [1000, 5000]),
    ("Imidazole", "SAL-4010", 96.0, 50.0, "Chemical cabinet - irritants", "irritant", [100, 500]),
    ("IPTG", "IND-5001", 4.8, 2.0, "Freezer F2 box R1", "irritant", [5, 25]),
    ("Ampicillin sodium salt", "ABX-6001", 22.0, 10.0, "Freezer F2 box R1", "irritant", [25, 100]),
    ("Kanamycin sulfate", "ABX-6005", 8.0, 10.0, "Freezer F2 box R1", "irritant", [25, 100]),
    ("Chloramphenicol", "ABX-6010", 17.5, 5.0, "Freezer F2 box R1", "irritant", [25, 100]),
    ("LB broth powder Miller", "MED-7001", 1650.0, 500.0, "Shelf 1 - room temp", "none", [500, 2500]),
    ("Agar powder", "MED-7005", 2100.0, 500.0, "Shelf 1 - room temp", "none", [500, 2500]),
    ("SOC medium", "MED-7010", 480.0, 200.0, "Cold room shelf B1", "none", [500, 1000]),
    ("SYBR Safe DNA gel stain", "STA-8001", 0.9, 0.5, "Fridge 2 - door rack", "irritant", [0.5, 2]),
    ("Ethidium bromide 10 mg/mL", "STA-8005", 1.6, 1.0, "Chemical cabinet - toxic", "toxic", [10, 50]),
    ("Beta-mercaptoethanol", "RED-9001", 68.0, 25.0, "Chemical cabinet - toxic", "toxic", [100, 250]),
    ("PMSF", "INH-9101", 2.1, 5.0, "Freezer F1 box R2", "toxic", [5, 25]),
    ("Protease inhibitor cocktail", "INH-9105", 3.2, 2.0, "Freezer F1 box R2", "irritant", [5, 25]),
    ("DNase I", "ENZ-10001", 0.35, 0.2, "Freezer F1 box R3", "none", [0.5, 2]),
    ("RNase A", "ENZ-10005", 0.12, 0.2, "Freezer F1 box R3", "none", [0.5, 2]),
    ("T4 DNA ligase", "ENZ-10010", 0.08, 0.05, "Freezer F1 box R3", "none", [0.1, 0.5]),
    ("EcoRI-HF restriction enzyme", "ENZ-10015", 0.4, 0.25, "Freezer F1 box R3", "none", [0.5, 2]),
    ("dNTP mix 10 mM", "NUC-11001", 0.55, 0.2, "Freezer F1 box R4", "none", [0.5, 2]),
    ("ATP 100 mM", "NUC-11005", 1.1, 0.5, "Freezer F1 box R4", "none", [1, 5]),
    ("Acetonitrile HPLC grade", "SOL-31001", 3400.0, 1000.0, "Flammables cabinet 1", "flammable", [1000, 4000]),
    ("Methanol HPLC grade", "SOL-31005", 1250.0, 1000.0, "Flammables cabinet 1", "flammable", [1000, 4000]),
    ("Formic acid LC-MS grade", "SOL-31010", 92.0, 50.0, "Chemical cabinet - corrosives", "corrosive", [50, 250]),
    ("Water LC-MS grade", "SOL-31015", 5100.0, 1000.0, "Shelf 2 - room temp", "none", [1000, 5000]),
    ("BSA fraction V", "PRO-12001", 38.0, 20.0, "Fridge 2 - shelf A", "none", [50, 100]),
    ("Skim milk powder blocking grade", "PRO-12005", 420.0, 100.0, "Shelf 1 - room temp", "none", [500, 1000]),
]


def _build_reagents() -> List[Dict[str, Any]]:
    reagents: list = []
    for name, catalog, volume_ml, min_ml, location, hazard, packs in _RAW_REAGENTS:
        rng = random.Random(_seed("reagent", name))
        lot = f"R-{rng.randint(10_000_000, 99_999_999)}"
        expiry_epoch = REF_EPOCH + rng.randint(-300, 500) * DAY_S
        opened = None
        if rng.random() < 0.7:
            opened = REF_EPOCH - rng.randint(1, 600) * DAY_S
        reagents.append({
            "name": name,
            "lot": lot,
            "catalog": catalog,
            "expiry_date": time.strftime("%Y-%m-%d", time.gmtime(expiry_epoch)),
            "expiry_epoch": expiry_epoch,
            "opened_date": time.strftime("%Y-%m-%d", time.gmtime(opened)) if opened else None,
            "volume_ml": volume_ml,
            "min_ml": min_ml,
            "location": location,
            "hazard_class": hazard,
            "pack_sizes_ml": packs,
        })
    return reagents


REAGENTS = _build_reagents()


def _round_to_pack(need_ml: float, packs: List[float]) -> float:
    for pack in sorted(packs):
        if need_ml <= pack:
            return pack
    largest = max(packs)
    return float(math.ceil(need_ml / largest) * largest)


def _find(reagent_name: str) -> List[Dict[str, Any]]:
    key = reagent_name.strip().lower()
    exact = [r for r in REAGENTS if r["name"].lower() == key]
    if exact:
        return exact
    return [r for r in REAGENTS if key in r["name"].lower()]


@mcp.tool
@return_as_dict
def check_stock(reagent_name: str) -> Dict[str, Any]:
    """Check the stock status of a reagent against minimum level and expiry.

    Looks up the reagent (case-insensitive exact match, then substring)
    and classifies it: "expired" when the expiry date precedes the fixed
    stockroom reference date 2026-01-15, "low" when the remaining volume is
    below the minimum on-hand level, otherwise "ok".

    Args:
        reagent_name: Reagent name, e.g. "Kanamycin sulfate" or "tris".

    Returns:
        Dict with the reagent record (lot, expiry, volumes, location,
        hazard), days to expiry and the stock status.
    """
    matches = _find(reagent_name)
    if not matches:
        return {"ok": False, "error": f"no reagent matches '{reagent_name}'",
                "catalog_size": len(REAGENTS)}
    if len(matches) > 1:
        return {"ok": True, "multiple_matches": True,
                "candidates": [r["name"] for r in matches]}

    r = matches[0]
    days_to_expiry = int((r["expiry_epoch"] - REF_EPOCH) // DAY_S)
    expired = days_to_expiry < 0
    low = r["volume_ml"] < r["min_ml"]
    status = "expired" if expired else ("low" if low else "ok")

    reasons: list = []
    if expired:
        reasons.append(f"expired {-days_to_expiry} days ago ({r['expiry_date']})")
    elif days_to_expiry < EXPIRY_SOON_DAYS:
        reasons.append(f"expires in {days_to_expiry} days")
    if low:
        reasons.append(f"remaining {r['volume_ml']} mL below minimum {r['min_ml']} mL")

    return {
        "ok": True,
        "reagent": {k: r[k] for k in ("name", "lot", "catalog", "expiry_date", "opened_date",
                                      "volume_ml", "min_ml", "location", "hazard_class", "pack_sizes_ml")},
        "reference_date": time.strftime("%Y-%m-%d", time.gmtime(REF_EPOCH)),
        "days_to_expiry": days_to_expiry,
        "below_minimum": low,
        "status": status,
        "reasons": reasons,
    }


@mcp.tool
@return_as_dict
def order_suggestions() -> Dict[str, Any]:
    """Generate reorder suggestions for low, expired or soon-expiring reagents.

    Scans the inventory against the fixed reference date 2026-01-15 and
    selects reagents that are below their minimum level, already expired,
    or expiring within 90 days. The suggested order quantity is
    max(2 x minimum - remaining, minimum), rounded up to the smallest
    supplier pack size that covers it.

    Args:
        No arguments; the scan covers the entire embedded inventory.

    Returns:
        Dict with one suggestion per flagged reagent (reason, needed and
        suggested pack size in mL) and the unflagged count.
    """
    suggestions: list = []
    for r in REAGENTS:
        days_to_expiry = int((r["expiry_epoch"] - REF_EPOCH) // DAY_S)
        expired = days_to_expiry < 0
        soon = days_to_expiry < EXPIRY_SOON_DAYS
        low = r["volume_ml"] < r["min_ml"]
        if not (expired or soon or low):
            continue
        need_ml = max(2.0 * r["min_ml"] - r["volume_ml"], r["min_ml"])
        pack_ml = _round_to_pack(need_ml, r["pack_sizes_ml"])
        reasons = []
        if expired:
            reasons.append(f"expired {-days_to_expiry} days ago")
        if soon and not expired:
            reasons.append(f"expires in {days_to_expiry} days")
        if low:
            reasons.append(f"stock {r['volume_ml']} mL below minimum {r['min_ml']} mL")
        suggestions.append({
            "name": r["name"],
            "catalog": r["catalog"],
            "lot": r["lot"],
            "reasons": reasons,
            "remaining_ml": r["volume_ml"],
            "minimum_ml": r["min_ml"],
            "needed_ml": round(need_ml, 2),
            "suggested_order_ml": pack_ml,
            "hazard_class": r["hazard_class"],
        })

    suggestions.sort(key=lambda s: len(s["reasons"]), reverse=True)
    return {
        "ok": True,
        "reference_date": time.strftime("%Y-%m-%d", time.gmtime(REF_EPOCH)),
        "expiring_within_days": EXPIRY_SOON_DAYS,
        "suggestion_count": len(suggestions),
        "suggestions": suggestions,
        "reagents_within_limits": len(REAGENTS) - len(suggestions),
    }


@mcp.tool
@return_as_dict
def lot_info(lot: str) -> Dict[str, Any]:
    """Retrieve lot-level information with chain-of-custody dates.

    Looks up a reagent by lot number (case-insensitive; numeric-only input
    accepted) and reports its custody chain: received at the stockroom
    dock, QC release testing, putaway to the storage location and first
    opening, each with a deterministic date and operator initials.

    Args:
        lot: Lot identifier in the form "R-12345678" (digits only also
            accepted).

    Returns:
        Dict with the reagent record and the chronological custody
        chain entries.
    """
    key = lot.strip().upper()
    if key.isdigit():
        key = f"R-{key}"
    match = next((r for r in REAGENTS if r["lot"] == key), None)
    if match is None:
        return {"ok": False, "error": f"lot '{lot}' not found in inventory",
                "known_lots": [r["lot"] for r in REAGENTS[:5]] + ["..."]}

    rng = random.Random(_seed("lot", match["lot"]))
    received_epoch = match["expiry_epoch"] - rng.randint(540, 760) * DAY_S
    tested_epoch = received_epoch + rng.randint(3, 20) * DAY_S
    received_by = rng.choice(OPERATORS)
    tested_by = rng.choice(OPERATORS)

    chain = [
        {"event": "received", "date": time.strftime("%Y-%m-%d", time.gmtime(received_epoch)),
         "by": received_by, "detail": "Stockroom dock, temperature log verified"},
        {"event": "qc_release_tested", "date": time.strftime("%Y-%m-%d", time.gmtime(tested_epoch)),
         "by": tested_by, "detail": "Identity and concentration check against certificate of analysis"},
        {"event": "putaway", "date": time.strftime("%Y-%m-%d", time.gmtime(tested_epoch)),
         "by": received_by, "detail": f"Stored at {match['location']}"},
    ]
    if match["opened_date"]:
        chain.append({"event": "first_opened", "date": match["opened_date"],
                      "by": rng.choice(OPERATORS), "detail": "Recorded opening; expiry per label applies"})

    return {
        "ok": True,
        "lot": match["lot"],
        "reagent": {k: match[k] for k in ("name", "catalog", "expiry_date", "opened_date",
                                          "volume_ml", "min_ml", "location", "hazard_class")},
        "chain_of_custody": chain,
        "shelf_life_days": int((match["expiry_epoch"] - received_epoch) // DAY_S),
    }


print("Starting Reagent Inventory MCP server with streamable-http transport...")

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
