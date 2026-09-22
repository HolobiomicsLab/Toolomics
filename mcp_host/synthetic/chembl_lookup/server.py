#!/usr/bin/env python3

"""
ChEMBL Compound Lookup MCP Server

Searchable embedded snapshot of 24 approved small-molecule drugs with
ChEMBL identifiers, development phase, molecular weight, calculated logP,
canonical SMILES and curated target annotations. Supports name lookup
(exact and substring), physicochemical property filtering and target
enumeration with target-class assignment.
...
"""

import os
import sys
from pathlib import Path
from typing import Dict, Any, List

project_root = Path(__file__).resolve().parents[3]
sys.path.append(str(project_root))
from shared import return_as_dict

from fastmcp import FastMCP

description = """ChEMBL Compound Lookup MCP Server provides tools for querying an embedded snapshot of the
ChEMBL database covering 24 approved drugs. It supports name-based compound lookup (exact and substring
matching), property-range search over molecular weight and logP, and target list retrieval with target-class
annotation.
"""

mcp = FastMCP(
    name="ChEMBL Compound Lookup MCP",
    instructions=description,
)

COMPOUNDS: Dict[str, Dict[str, Any]] = {
    "aspirin": {"chembl_id": "CHEMBL25", "pref_name": "ASPIRIN", "max_phase": 4,
                "mw": 180.16, "logp": 1.19, "smiles": "CC(=O)Oc1ccccc1C(=O)O",
                "targets": ["PTGS1", "PTGS2"]},
    "ibuprofen": {"chembl_id": "CHEMBL521", "pref_name": "IBUPROFEN", "max_phase": 4,
                  "mw": 206.29, "logp": 3.5, "smiles": "CC(C)Cc1ccc(cc1)C(C)C(=O)O",
                  "targets": ["PTGS1", "PTGS2"]},
    "metformin": {"chembl_id": "CHEMBL1431", "pref_name": "METFORMIN", "max_phase": 4,
                  "mw": 129.16, "logp": -0.5, "smiles": "CN(C)C(=N)N=C(N)N",
                  "targets": ["PRKAA1", "SLC22A1"]},
    "atorvastatin": {"chembl_id": "CHEMBL1487", "pref_name": "ATORVASTATIN", "max_phase": 4,
                     "mw": 558.64, "logp": 6.4,
                     "smiles": "CC(C)c1nc2ccccc2c(NC1CC(O)CC(O)CC(O)CC(O)CC(O)CCc1ccc(F)cc1)C(=O)NC",
                     "targets": ["HMGCR"]},
    "omeprazole": {"chembl_id": "CHEMBL1503", "pref_name": "OMEPRAZOLE", "max_phase": 4,
                   "mw": 345.42, "logp": 2.23,
                   "smiles": "COc1ccc2[nH]c(S(=O)Cc3ncc(C)c(OC)c3C)nc2c1",
                   "targets": ["ATP4A", "ATP4B"]},
    "paracetamol": {"chembl_id": "CHEMBL599374", "pref_name": "PARACETAMOL", "max_phase": 4,
                    "mw": 151.16, "logp": 0.46, "smiles": "CC(=O)Nc1ccc(O)cc1",
                    "targets": ["PTGS2", "CYP2E1"]},
    "glyburide": {"chembl_id": "CHEMBL599376", "pref_name": "GLIBENCLAMIDE", "max_phase": 4,
                  "mw": 494.0, "logp": 4.8,
                  "smiles": "COc1ccc(S(=O)(=O)NC(=O)NCc2ccc(CC(=O)Nc3cccc(O)c3)cc2)cc1",
                  "targets": ["ABCC8", "KCNJ11"]},
    "lisinopril": {"chembl_id": "CHEMBL1237", "pref_name": "LISINOPRIL", "max_phase": 4,
                   "mw": 405.41, "logp": -0.9,
                   "smiles": "NCCCCC(NC(CCc1ccccc1)C(O)O)C(=O)N1CCCC1C(O)O",
                   "targets": ["ACE"]},
    "caffeine": {"chembl_id": "CHEMBL113", "pref_name": "CAFFEINE", "max_phase": 4,
                 "mw": 194.19, "logp": -0.07, "smiles": "Cn1c(=O)c2c(ncn2C)n(C)c1=O",
                 "targets": ["ADORA1", "ADORA2A", "PDE4B"]},
    "warfarin": {"chembl_id": "CHEMBL1464", "pref_name": "WARFARIN", "max_phase": 4,
                 "mw": 308.33, "logp": 2.7,
                 "smiles": "CC(=O)CC(c1ccccc1)c1c(O)c2ccccc2oc1=O",
                 "targets": ["VKORC1", "CYP2C9"]},
    "diazepam": {"chembl_id": "CHEMBL596", "pref_name": "DIAZEPAM", "max_phase": 4,
                 "mw": 284.74, "logp": 2.86,
                 "smiles": "CN1C(=O)CN=C(c2ccccc2)c2ccc(Cl)cc21",
                 "targets": ["GABRA1", "GABRA2"]},
    "propranolol": {"chembl_id": "CHEMBL632", "pref_name": "PROPRANOLOL", "max_phase": 4,
                    "mw": 259.35, "logp": 3.48,
                    "smiles": "CC(C)NCC(O)COc1cccc2ccccc12",
                    "targets": ["ADRB1", "ADRB2"]},
    "captopril": {"chembl_id": "CHEMBL1560", "pref_name": "CAPTOPRIL", "max_phase": 4,
                  "mw": 217.29, "logp": 0.6,
                  "smiles": "CSCC(C)C(=O)N1CCCC1C(=O)O",
                  "targets": ["ACE"]},
    "penicillin_g": {"chembl_id": "CHEMBL29", "pref_name": "PENICILLIN G", "max_phase": 4,
                     "mw": 334.39, "logp": 1.83,
                     "smiles": "CC1(C)SC2C(NC(=O)Cc3ccccc3)C(=O)N2C1C(=O)O",
                     "targets": ["PBP1A", "PBP2"]},
    "ciprofloxacin": {"chembl_id": "CHEMBL6", "pref_name": "CIPROFLOXACIN", "max_phase": 4,
                      "mw": 331.34, "logp": 1.8,
                      "smiles": "O=C(O)c1cn(c2cc(N3CCNCC3)c(F)cc2c1=O)C1CC1",
                      "targets": ["GYRA", "PARC"]},
    "methotrexate": {"chembl_id": "CHEMBL34259", "pref_name": "METHOTREXATE", "max_phase": 4,
                     "mw": 454.44, "logp": -1.5,
                     "smiles": "CN(Cc1nc2ccc(CC(=O)NC(CCC(=O)O)CCC(=O)O)cc2n1)c1ccc(N)cc1",
                     "targets": ["DHFR", "SLC19A1"]},
    "tamoxifen": {"chembl_id": "CHEMBL83", "pref_name": "TAMOXIFEN", "max_phase": 4,
                  "mw": 371.51, "logp": 6.0,
                  "smiles": "CC(Oc1ccc(CCc2ccccc2)cc1)N(C)C",
                  "targets": ["ESR1", "ESR2"]},
    "sildenafil": {"chembl_id": "CHEMBL1732", "pref_name": "SILDENAFIL", "max_phase": 4,
                   "mw": 474.58, "logp": 2.8,
                   "smiles": "CCCCc1nn(C)c2c(=O)nc(NS(=O)(=O)N3CCN(C)CC3)cc12",
                   "targets": ["PDE5A"]},
    "simvastatin": {"chembl_id": "CHEMBL3", "pref_name": "SIMVASTATIN", "max_phase": 4,
                    "mw": 418.57, "logp": 4.7,
                    "smiles": "CCC(C)C(=O)OC1CCC2=C(C=C(C)C=C2C)C1CC(O)CC(O)CC(=O)O",
                    "targets": ["HMGCR"]},
    "losartan": {"chembl_id": "CHEMBL191", "pref_name": "LOSARTAN", "max_phase": 4,
                 "mw": 422.91, "logp": 3.2,
                 "smiles": "CCCCCc1nc(Cl)c(CO)n1Cc2ccc(-c3ccccc3c4nn[nH]n4)cc2",
                 "targets": ["AGTR1"]},
    "gabapentin": {"chembl_id": "CHEMBL108", "pref_name": "GABAPENTIN", "max_phase": 4,
                   "mw": 171.24, "logp": -1.3, "smiles": "NCC1(CC(=O)O)CCCCC1",
                   "targets": ["CACNA2D1"]},
    "ranitidine": {"chembl_id": "CHEMBL599377", "pref_name": "RANITIDINE", "max_phase": 4,
                   "mw": 314.4, "logp": 0.3,
                   "smiles": "CN(C)Cc1cc(SCCNC(=N)N)on1",
                   "targets": ["HRH2"]},
    "hydrochlorothiazide": {"chembl_id": "CHEMBL440", "pref_name": "HYDROCHLOROTHIAZIDE",
                            "max_phase": 4, "mw": 297.74, "logp": -0.6,
                            "smiles": "NS(=O)(=O)c1cc(Cl)c2NS(=O)(=O)NCc2c1",
                            "targets": ["SLC12A3"]},
    "albuterol": {"chembl_id": "CHEMBL707", "pref_name": "SALBUTAMOL", "max_phase": 4,
                  "mw": 239.31, "logp": 0.3,
                  "smiles": "CC(C)(C)NCC(O)c1ccc(O)c(CO)c1",
                  "targets": ["ADRB2"]},
}

TARGET_CLASS: Dict[str, str] = {
    "PTGS1": "enzyme (cyclooxygenase)", "PTGS2": "enzyme (cyclooxygenase)",
    "HMGCR": "enzyme (oxidoreductase)", "ACE": "enzyme (metalloprotease)",
    "DHFR": "enzyme (oxidoreductase)", "CYP2E1": "enzyme (monooxygenase)",
    "CYP2C9": "enzyme (monooxygenase)", "GYRA": "enzyme (topoisomerase)",
    "PARC": "enzyme (topoisomerase)", "PDE4B": "enzyme (phosphodiesterase)",
    "PDE5A": "enzyme (phosphodiesterase)",
    "PRKAA1": "kinase (AMP-activated)",
    "ADORA1": "G-protein-coupled receptor", "ADORA2A": "G-protein-coupled receptor",
    "ADRB1": "G-protein-coupled receptor", "ADRB2": "G-protein-coupled receptor",
    "AGTR1": "G-protein-coupled receptor", "HRH2": "G-protein-coupled receptor",
    "GABRA1": "ion channel (ligand-gated)", "GABRA2": "ion channel (ligand-gated)",
    "CACNA2D1": "ion channel (voltage-gated calcium)",
    "ESR1": "nuclear receptor", "ESR2": "nuclear receptor",
    "ABCC8": "ion channel (K-ATP regulatory subunit)", "KCNJ11": "ion channel (inward rectifier K)",
    "PBP1A": "enzyme (penicillin-binding)", "PBP2": "enzyme (penicillin-binding)",
    "VKORC1": "enzyme (vitamin K epoxide reductase)",
    "SLC22A1": "transporter (organic cation)", "SLC19A1": "transporter (folate)",
    "SLC12A3": "transporter (sodium-chloride symporter)",
    "ATP4A": "transporter (H+/K+ ATPase)", "ATP4B": "transporter (H+/K+ ATPase)",
}


def _find(name: str) -> List[str]:
    """Return matching compound keys: exact (case-insensitive) then substring."""
    q = name.strip().lower()
    if q in COMPOUNDS:
        return [q]
    exact = [k for k, v in COMPOUNDS.items() if v["pref_name"].lower() == q]
    if exact:
        return exact
    return [k for k in COMPOUNDS if q in k or q in COMPOUNDS[k]["pref_name"].lower()]


@mcp.tool
@return_as_dict
def lookup_compound(name: str) -> Dict[str, Any]:
    """Look up an approved drug in the embedded ChEMBL snapshot.

    Matches case-insensitively: first by exact compound key or preferred
    name, then falls back to substring matching. Returns the ChEMBL ID,
    preferred name, maximum clinical phase, molecular weight (Da),
    calculated logP, canonical SMILES and annotated targets.

    Args:
        name: Drug name, e.g. "aspirin", "Metformin" or a partial name.

    Returns:
        Dict with the compound record, or candidate names when ambiguous.
    """
    matches = _find(name)
    if not matches:
        return {"found": False, "query": name,
                "error": f"no compound matching {name!r} in the embedded snapshot",
                "available_compounds": sorted(COMPOUNDS)}
    if len(matches) > 1:
        return {"found": True, "query": name, "ambiguous": True,
                "candidates": matches, "n_candidates": len(matches),
                "hint": "refine the query to one of the candidate names"}
    key = matches[0]
    record = dict(COMPOUNDS[key])
    record.update({"found": True, "query": name, "key": key,
                   "n_targets": len(record["targets"]),
                   "target_classes": {t: TARGET_CLASS.get(t, "unknown")
                                      for t in record["targets"]}})
    return record


@mcp.tool
@return_as_dict
def search_by_property(min_mw: float = 0.0, max_mw: float = 10000.0,
                       min_logp: float = -10.0, max_logp: float = 20.0) -> Dict[str, Any]:
    """Filter the embedded compound snapshot by property ranges.

    Returns every compound whose molecular weight lies within
    [min_mw, max_mw] Da and calculated logP within [min_logp, max_logp].

    Args:
        min_mw: Minimum molecular weight in Da (default 0).
        max_mw: Maximum molecular weight in Da (default 10000).
        min_logp: Minimum calculated logP (default -10).
        max_logp: Maximum calculated logP (default 20).

    Returns:
        Dict with matching compound summaries and counts.
    """
    hits = []
    for key, rec in COMPOUNDS.items():
        if min_mw <= rec["mw"] <= max_mw and min_logp <= rec["logp"] <= max_logp:
            hits.append({"key": key, "chembl_id": rec["chembl_id"],
                         "pref_name": rec["pref_name"], "mw": rec["mw"],
                         "logp": rec["logp"], "max_phase": rec["max_phase"]})
    hits.sort(key=lambda h: h["mw"])
    return {
        "n_matches": len(hits),
        "n_screened": len(COMPOUNDS),
        "criteria": {"min_mw": min_mw, "max_mw": max_mw,
                     "min_logp": min_logp, "max_logp": max_logp},
        "results": hits,
        "units": {"mw": "Da", "logp": "log10 units"},
    }


@mcp.tool
@return_as_dict
def list_compound_targets(name: str) -> Dict[str, Any]:
    """List the annotated targets of a compound with target-class guesses.

    Args:
        name: Drug name as in the embedded snapshot (exact or substring).

    Returns:
        Dict with the target list, per-target class assignment and counts.
    """
    matches = _find(name)
    if not matches:
        return {"found": False, "query": name,
                "error": f"no compound matching {name!r}",
                "available_compounds": sorted(COMPOUNDS)}
    key = matches[0]
    rec = COMPOUNDS[key]
    targets = []
    classes = set()
    for t in rec["targets"]:
        cls = TARGET_CLASS.get(t, "unknown")
        classes.add(cls)
        targets.append({"target": t, "target_class": cls})
    return {
        "found": True,
        "compound": rec["pref_name"],
        "chembl_id": rec["chembl_id"],
        "targets": targets,
        "n_targets": len(targets),
        "target_classes": sorted(classes),
        "note": "target classes assigned from an embedded symbol-to-class map",
    }


print("Starting ChEMBL Compound Lookup MCP server with streamable-http transport...")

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
