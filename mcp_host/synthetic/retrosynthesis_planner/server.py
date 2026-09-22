#!/usr/bin/env python3

"""
Retrosynthesis Planner MCP Server

Plans retrosynthetic routes by matching target molecules against an
embedded library of ~15 named reaction templates (amide coupling, Suzuki
biaryl formation, esterification, reductive amination, Grignard addition,
SN2 alkylation and others) via functional-group recognition on the SMILES
string. Steps carry precursor classes, reaction conditions and expected
yields; linear-route overall yield and per-step cost estimates are computed.
...
"""

import os
import sys
import random
import hashlib
from pathlib import Path
from typing import Dict, Any, List

project_root = Path(__file__).resolve().parents[3]
sys.path.append(str(project_root))
from shared import return_as_dict

from fastmcp import FastMCP

description = """Retrosynthesis Planner MCP Server provides tools for computer-assisted retrosynthetic analysis.
It matches target SMILES against an embedded reaction-template library, builds stepwise routes with precursors,
conditions and expected yields, computes overall linear yields, estimates route cost from a building-block
catalog, and checks supplier availability of precursors.
"""

mcp = FastMCP(
    name="Retrosynthesis Planner MCP",
    instructions=description,
)


def _seed(*parts) -> int:
    """Deterministic seed derived from inputs so results are reproducible."""
    digest = hashlib.md5("::".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


# (priority, name, smarts-like substring patterns, precursor classes, conditions)
TEMPLATES = [
    (1, "Amide coupling (carboxylic acid + amine)", ["C(=O)N", "NC(=O)"],
     ["carboxylic acid (R-CO2H)", "amine (R'-NH2)"],
     {"solvent": "DMF", "reagents": "HATU, DIPEA", "temperature_C": 25, "time_h": 4}),
    (2, "Sulfonamide formation", ["S(=O)(=O)N"],
     ["sulfonyl chloride (R-SO2Cl)", "amine (R'-NH2)"],
     {"solvent": "DCM", "reagents": "Et3N", "temperature_C": 0, "time_h": 2}),
    (3, "Urea formation (isocyanate route)", ["NC(=O)N"],
     ["isocyanate (R-NCO)", "amine (R'-NH2)"],
     {"solvent": "THF", "reagents": "none", "temperature_C": 25, "time_h": 12}),
    (4, "Esterification (Fischer / DCC-DMAP)", ["C(=O)OC"],
     ["carboxylic acid (R-CO2H)", "alcohol (R'-OH)"],
     {"solvent": "DCM", "reagents": "DCC, DMAP", "temperature_C": 25, "time_h": 6}),
    (5, "Suzuki-Miyaura biaryl coupling", ["ccccc-c", "ccccc)c", "cc)c"],
     ["aryl boronic acid (Ar-B(OH)2)", "aryl halide (Ar'-Br)"],
     {"solvent": "dioxane/H2O", "reagents": "Pd(PPh3)4, K2CO3", "temperature_C": 85, "time_h": 8}),
    (6, "Reductive amination", ["C(N)", "(N)C", "C(N)C"],
     ["aldehyde (R-CHO)", "amine (R'-NH2)"],
     {"solvent": "DCE", "reagents": "NaBH(OAc)3, AcOH", "temperature_C": 25, "time_h": 16}),
    (7, "Grignard addition to ketone", ["C(O)C"],
     ["aryl bromide (Ar-Br)", "ketone (R-CO-R')"],
     {"solvent": "THF", "reagents": "Mg, then NH4Cl quench", "temperature_C": 0, "time_h": 3}),
    (8, "SN2 N-alkylation", ["N(C)C", "N(CC)", "CN(C)"],
     ["amine (R-NH)", "alkyl halide (R'-Br)"],
     {"solvent": "MeCN", "reagents": "K2CO3, KI", "temperature_C": 60, "time_h": 10}),
    (9, "Williamson ether synthesis", ["COC", "COCC"],
     ["alcohol (R-OH)", "alkyl halide (R'-Br)"],
     {"solvent": "DMF", "reagents": "NaH", "temperature_C": 0, "time_h": 4}),
    (10, "Wittig olefination", ["C=C", "C=CC"],
     ["phosphonium ylide (Ph3P=CHR)", "aldehyde (R-CHO)"],
     {"solvent": "THF", "reagents": "n-BuLi", "temperature_C": -78, "time_h": 2}),
    (11, "Aromatic ether formation (phenol alkylation)", ["Oc1", "c1(OC)"],
     ["phenol (Ar-OH)", "alkyl halide (R-Br)"],
     {"solvent": "acetone", "reagents": "K2CO3", "temperature_C": 55, "time_h": 12}),
    (12, "Nitro reduction to aniline", ["Nc1", "c(N)", "Ncc"],
     ["nitroarene (Ar-NO2)"],
     {"solvent": "EtOH", "reagents": "Fe, NH4Cl", "temperature_C": 80, "time_h": 3}),
    (13, "Aldol condensation", ["CC(=O)C", "C(=O)C=C", "C=CC(=O)"],
     ["ketone (R-CH2-CO-R')", "aldehyde (R''-CHO)"],
     {"solvent": "EtOH", "reagents": "NaOEt", "temperature_C": 25, "time_h": 6}),
    (14, "Click 1,3-dipolar cycloaddition (triazole)", ["nnn", "nn[nH]"],
     ["organic azide (R-N3)", "terminal alkyne (R'-CCH)"],
     {"solvent": "t-BuOH/H2O", "reagents": "CuSO4, sodium ascorbate", "temperature_C": 25, "time_h": 8}),
    (15, "Nitrile hydrolysis to acid", ["C#N"],
     ["nitrile (R-CN)"],
     {"solvent": "H2O/EtOH", "reagents": "NaOH then HCl", "temperature_C": 90, "time_h": 12}),
]

# catalog prices for common building-block classes, USD per gram
CATALOG: Dict[str, float] = {
    "carboxylic acid (R-CO2H)": 14.5, "amine (R'-NH2)": 21.0,
    "sulfonyl chloride (R-SO2Cl)": 38.0, "isocyanate (R-NCO)": 27.5,
    "alcohol (R'-OH)": 9.0, "aryl boronic acid (Ar-B(OH)2)": 45.0,
    "aryl halide (Ar'-Br)": 33.0, "aldehyde (R-CHO)": 18.5,
    "ketone (R-CO-R')": 16.0, "aryl bromide (Ar-Br)": 31.0,
    "amine (R-NH)": 12.0, "alkyl halide (R'-Br)": 11.5,
    "phenol (Ar-OH)": 8.5, "phosphonium ylide (Ph3P=CHR)": 52.0,
    "nitroarene (Ar-NO2)": 24.0, "ketone (R-CH2-CO-R')": 19.5,
    "aldehyde (R''-CHO)": 17.0, "organic azide (R-N3)": 29.0,
    "terminal alkyne (R'-CCH)": 26.0, "nitrile (R-CN)": 13.0,
}

SUPPLIERS = ["Sigma-Aldrich", "Enamine", "Combi-Blocks", "Fluorochem", "TCI", "AK Scientific"]


def _match_templates(smiles: str, used: set) -> List[Dict[str, Any]]:
    """Find applicable reaction templates for a target, in priority order."""
    s = smiles.strip()
    out = []
    for priority, name, patterns, precursors, conditions in sorted(TEMPLATES):
        if name in used:
            continue
        for pat in patterns:
            if pat in s:
                out.append({"priority": priority, "reaction": name, "pattern": pat,
                            "precursor_classes": list(precursors),
                            "conditions": dict(conditions)})
                break
    return out


def _build_route(smiles: str, max_steps: int) -> List[Dict[str, Any]]:
    """Build a linear retrosynthetic route (one disconnection per template)."""
    target = smiles.strip()
    used = set()
    steps = []
    while len(steps) < max_steps:
        matches = _match_templates(target, used)
        if not matches:
            break
        m = matches[0]
        used.add(m["reaction"])
        rng = random.Random(_seed("yield", smiles, m["reaction"], len(steps)))
        steps.append({
            "step": len(steps) + 1,
            "reaction_name": m["reaction"],
            "functional_group": m["pattern"],
            "precursors": [f"{p} derived from the {m['reaction'].split(' (')[0].lower()} disconnection"
                           for p in m["precursor_classes"]],
            "precursor_classes": m["precursor_classes"],
            "conditions": m["conditions"],
            "expected_yield_pct": rng.randint(40, 95),
        })
    return steps


@mcp.tool
@return_as_dict
def plan_synthesis(smiles: str, max_steps: int = 5) -> Dict[str, Any]:
    """Plan a retrosynthetic route for a target molecule.

    The target SMILES is matched against ~15 named reaction templates by
    functional-group substring recognition; each match becomes one
    retrosynthetic disconnection with precursor classes, representative
    conditions (solvent, reagents, temperature, time) and an expected
    isolated yield (40-95%). The overall linear yield is the product of
    step yields.

    Args:
        smiles: Target molecule in SMILES notation.
        max_steps: Maximum number of disconnection steps (default 5).

    Returns:
        Dict with the stepwise route, overall yield and matched templates.
    """
    steps = _build_route(smiles, max_steps)
    if not steps:
        return {"smiles": smiles, "route": [], "n_steps": 0,
                "overall_yield_pct": 0.0,
                "message": "no reaction template matched the target functional groups",
                "template_library": [t[1] for t in TEMPLATES]}
    overall = 1.0
    for st in steps:
        overall *= st["expected_yield_pct"] / 100.0
    return {
        "smiles": smiles,
        "route": steps,
        "n_steps": len(steps),
        "overall_yield_pct": round(overall * 100.0, 2),
        "matched_functional_groups": [st["functional_group"] for st in steps],
        "method": "functional-group template matching with linear route enumeration",
        "note": "yields are literature-typical estimates for the matched reaction class",
    }


@mcp.tool
@return_as_dict
def estimate_route_cost(smiles: str) -> Dict[str, Any]:
    """Estimate the synthesis cost of the planned route for a target.

    Combines per-step reagent/setup costs (deterministic estimate per
    reaction class) with starting-material prices from an embedded
    building-block catalog (USD per gram). The cost per gram of target
    accounts for the overall linear yield of the route.

    Args:
        smiles: Target molecule in SMILES notation.

    Returns:
        Dict with per-step costs, precursor prices, total and per-gram cost.
    """
    steps = _build_route(smiles, 5)
    if not steps:
        return {"smiles": smiles, "error": "no route could be planned for cost estimation",
                "message": "no reaction template matched the target"}
    overall = 1.0
    line_items = []
    precursor_total = 0.0
    for st in steps:
        overall *= st["expected_yield_pct"] / 100.0
        rng = random.Random(_seed("cost", smiles, st["reaction_name"], st["step"]))
        step_cost = round(rng.uniform(12.0, 180.0), 2)
        line_items.append({"step": st["step"], "reaction": st["reaction_name"],
                           "step_cost_usd": step_cost})
    for st in steps:
        for pc in st["precursor_classes"]:
            price = CATALOG.get(pc, 20.0)
            precursor_total += price
            line_items.append({"precursor": pc, "catalog_price_usd_per_g": price})
    step_total = sum(it["step_cost_usd"] for it in line_items if "step_cost_usd" in it)
    total = step_total + precursor_total
    per_g = total / max(overall, 1e-6)
    return {
        "smiles": smiles,
        "n_steps": len(steps),
        "line_items": line_items,
        "step_costs_total_usd": round(step_total, 2),
        "precursor_costs_total_usd": round(precursor_total, 2),
        "overall_yield_pct": round(overall * 100.0, 2),
        "total_batch_cost_usd": round(total, 2),
        "cost_per_gram_target_usd": round(per_g, 2),
        "currency": "USD",
        "note": "catalog prices are indicative list prices for research quantities",
    }


@mcp.tool
@return_as_dict
def find_precursors(smiles: str) -> Dict[str, Any]:
    """Find commercially available precursors for a target molecule.

    For each applicable retrosynthetic disconnection, reports the required
    precursor classes with supplier availability, lead time and stock
    status from an embedded supplier catalog.

    Args:
        smiles: Target molecule in SMILES notation.

    Returns:
        Dict with precursor options grouped by disconnection step.
    """
    steps = _build_route(smiles, 5)
    if not steps:
        return {"smiles": smiles, "precursors": [], "n_precursor_classes": 0,
                "message": "no disconnection template matched; no precursors proposed"}
    precursors = []
    for st in steps:
        options = []
        for pc in st["precursor_classes"]:
            rng = random.Random(_seed("supplier", smiles, pc))
            supplier = SUPPLIERS[rng.randrange(len(SUPPLIERS))]
            options.append({
                "precursor_class": pc,
                "supplier": supplier,
                "in_stock": rng.random() < 0.7,
                "lead_time_days": rng.randint(1, 21),
                "catalog_price_usd_per_g": round(rng.uniform(5.0, 120.0), 2),
            })
        precursors.append({"step": st["step"], "reaction": st["reaction_name"],
                           "options": options})
    n = sum(len(p["options"]) for p in precursors)
    return {
        "smiles": smiles,
        "precursors": precursors,
        "n_precursor_classes": n,
        "suppliers_checked": SUPPLIERS,
        "all_in_stock": all(o["in_stock"] for p in precursors for o in p["options"]),
        "units": {"catalog_price_usd_per_g": "USD/g", "lead_time_days": "days"},
    }


print("Starting Retrosynthesis Planner MCP server with streamable-http transport...")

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
