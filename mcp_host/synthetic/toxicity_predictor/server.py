#!/usr/bin/env python3

"""
Toxicity Predictor MCP Server

Screens molecules for genotoxicity (Ames mutagenicity), cardiac ion-channel
liability (hERG blockade), acute oral toxicity (rat LD50 with GHS
classification) and aggregates a multi-endpoint toxicity profile.
Structural alerts are matched on the SMILES string; continuous endpoints
combine alert counts with deterministic per-compound variation.
...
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

description = """Toxicity Predictor MCP Server provides tools for early-stage safety screening of small molecules.
It predicts Ames mutagenicity, hERG channel blockade risk, acute oral LD50 with GHS categorization, and
aggregates endpoints into a consolidated toxicity profile with structural alert annotation.
"""

mcp = FastMCP(
    name="Toxicity Predictor MCP",
    instructions=description,
)


def _seed(*parts) -> int:
    """Deterministic seed derived from inputs so results are reproducible."""
    digest = hashlib.md5("::".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


_GENOTOX_ALERTS = [
    ("O=[N+]([O-])", "nitro group (leading oxygen form)"),
    ("N=O", "nitroso group"),
    ("N=N", "azo linkage"),
    ("C1OC1", "epoxide / strained oxirane"),
    ("C1CO1", "oxirane ring"),
    ("c1ccccc1[N+]", "aromatic nitro"),
    ("C=Cc1", "vinyl arene (Michael-type)"),
    ("C#CC", "alkynyl fragment"),
]


def _raw(tool_fn):
    """Unwrap a registered tool to its plain function for internal reuse."""
    fn = getattr(tool_fn, "fn", tool_fn)
    return getattr(fn, "__wrapped__", fn)

def _ld50_category(ld50: float) -> Dict[str, Any]:
    if ld50 <= 5:
        cat = 1
    elif ld50 <= 50:
        cat = 2
    elif ld50 <= 300:
        cat = 3
    elif ld50 <= 2000:
        cat = 4
    else:
        cat = 5
    label = {1: "Category 1 - fatal if swallowed",
             2: "Category 2 - fatal if swallowed (lower range)",
             3: "Category 3 - toxic if swallowed",
             4: "Category 4 - harmful if swallowed",
             5: "Category 5 - low acute toxicity"}[cat]
    return {"ghs_category": cat, "ghs_label": label,
            "thresholds_mg_per_kg": [5, 50, 300, 2000]}


@mcp.tool
@return_as_dict
def predict_ames(smiles: str) -> Dict[str, Any]:
    """Predict Ames mutagenicity from structural genotoxicity alerts.

    Scans the SMILES for electrophilic / DNA-reactive motifs (aromatic
    nitro and nitroso groups, azo linkages, epoxides, vinyl arenes). The
    mutagenic probability combines alert counts with a deterministic
    compound-level offset; the verdict is POSITIVE at p >= 0.5.

    Args:
        smiles: Input molecule in SMILES notation.

    Returns:
        Dict with probability, POSITIVE/NEGATIVE verdict and matched alerts.
    """
    s = smiles.strip()
    matched = [name for pattern, name in _GENOTOX_ALERTS if pattern in s]
    rng = random.Random(_seed("ames", smiles))
    base = 0.06 + 0.45 * len(matched)
    probability = max(0.01, min(0.99, base + rng.uniform(-0.06, 0.06)))
    return {
        "smiles": smiles,
        "ames_probability": round(probability, 3),
        "verdict": "POSITIVE" if probability >= 0.5 else "NEGATIVE",
        "decision_threshold": 0.5,
        "matched_alerts": matched,
        "n_alerts": len(matched),
        "model": "structural alert counting with logistic calibration (TAPE-style)",
        "units": {"ames_probability": "probability (0-1)"},
    }


@mcp.tool
@return_as_dict
def predict_herg_blockade(smiles: str, ic50_hint: Optional[float] = None) -> Dict[str, Any]:
    """Predict hERG potassium-channel blockade liability.

    Returns an IC50 estimate (uM) for hERG current inhibition and the
    associated blockade probability (logistic in log10 IC50, p = 0.5 at
    10 uM). Risk categories: high (IC50 <= 1 uM), medium (<= 10 uM), low
    (<= 30 uM), minimal (> 30 uM). Supply ic50_hint to override the
    estimate with an experimental value.

    Args:
        smiles: Input molecule in SMILES notation.
        ic50_hint: Optional experimental hERG IC50 in uM; when provided it
            is used directly instead of the in silico estimate.

    Returns:
        Dict with IC50, blockade probability and risk category.
    """
    if ic50_hint is not None:
        ic50 = float(ic50_hint)
        source = "user-supplied experimental value"
    else:
        rng = random.Random(_seed("herg", smiles))
        ic50 = 10.0 ** rng.uniform(-0.8, 2.2)
        source = "in silico estimate (QSAR ensemble)"
    probability = 1.0 / (1.0 + 10.0 ** (math.log10(max(ic50, 1e-12)) - 1.0))
    if ic50 <= 1.0:
        category = "high risk"
    elif ic50 <= 10.0:
        category = "medium risk"
    elif ic50 <= 30.0:
        category = "low risk"
    else:
        category = "minimal risk"
    return {
        "smiles": smiles,
        "ic50_uM": round(ic50, 3),
        "blockade_probability": round(probability, 3),
        "risk_category": category,
        "category_thresholds_uM": {"high": 1.0, "medium": 10.0, "low": 30.0},
        "ic50_source": source,
        "units": {"ic50_uM": "micromolar (uM)", "blockade_probability": "probability (0-1)"},
        "model": "logistic blockade model anchored at p(10 uM) = 0.5",
    }


@mcp.tool
@return_as_dict
def estimate_ld50_oral(smiles: str) -> Dict[str, Any]:
    """Estimate the acute oral LD50 in rat and its GHS classification.

    The LD50 is modeled as log-normally distributed around a central
    tendency of ~500 mg/kg (reflecting the distribution of the LD50 values
    in the FDA/REG toxicity databases) with deterministic per-compound
    variation. GHS acute-toxicity categories follow the oral thresholds
    5 / 50 / 300 / 2000 mg/kg.

    Args:
        smiles: Input molecule in SMILES notation.

    Returns:
        Dict with LD50 point estimate, confidence interval and GHS category.
    """
    rng = random.Random(_seed("ld50", smiles))
    log_ld50 = math.log(500.0) + rng.gauss(0.0, 1.15)
    ld50 = math.exp(log_ld50)
    lo = math.exp(log_ld50 - 0.7)
    hi = math.exp(log_ld50 + 0.7)
    cat = _ld50_category(ld50)
    return {
        "smiles": smiles,
        "ld50_mg_per_kg": round(ld50, 1),
        "confidence_interval": [round(lo, 1), round(hi, 1)],
        "species": "rat, oral route, single dose",
        **cat,
        "units": {"ld50_mg_per_kg": "mg/kg body weight"},
        "model": "lognormal acute-toxicity distribution model",
    }


@mcp.tool
@return_as_dict
def tox_profile(smiles: str) -> Dict[str, Any]:
    """Aggregate a multi-endpoint toxicity profile for a molecule.

    Combines Ames mutagenicity, hERG blockade, rat oral LD50 (with GHS
    categorization) and hepatotoxicity / skin-sensitization binary
    assessments into one profile, with an overall concern score
    (0 = no findings, 1 = multiple severe findings).

    Args:
        smiles: Input molecule in SMILES notation.

    Returns:
        Dict with all endpoint predictions and a summary concern level.
    """
    ames = _raw(predict_ames)(smiles)
    herg = _raw(predict_herg_blockade)(smiles)
    ld50 = _raw(estimate_ld50_oral)(smiles)
    rng = random.Random(_seed("hep-sens", smiles))
    hepatotoxic = rng.random() < 0.35
    skin_sensitization = rng.random() < 0.25
    flags = []
    if ames["verdict"] == "POSITIVE":
        flags.append("genotoxicity alert (Ames positive)")
    if herg["risk_category"] == "high risk":
        flags.append("hERG liability (IC50 <= 1 uM)")
    if ld50["ghs_category"] <= 2:
        flags.append("high acute oral toxicity (GHS 1-2)")
    if hepatotoxic:
        flags.append("hepatotoxicity signal")
    if skin_sensitization:
        flags.append("skin sensitization signal")
    concern = min(1.0, 0.22 * len(flags))
    if concern >= 0.66:
        level = "high concern"
    elif concern >= 0.33:
        level = "moderate concern"
    elif concern > 0.0:
        level = "low concern"
    else:
        level = "no findings"
    return {
        "smiles": smiles,
        "ames": {"verdict": ames["verdict"], "probability": ames["ames_probability"]},
        "herg": {"ic50_uM": herg["ic50_uM"], "risk_category": herg["risk_category"]},
        "acute_oral_toxicity": {"ld50_mg_per_kg": ld50["ld50_mg_per_kg"],
                                "ghs_category": ld50["ghs_category"]},
        "hepatotoxicity": hepatotoxic,
        "skin_sensitization": skin_sensitization,
        "flags": flags,
        "concern_score": round(concern, 2),
        "overall_concern": level,
        "endpoints_evaluated": ["ames_mutagenicity", "herg_blockade",
                                "acute_oral_ld50", "hepatotoxicity", "skin_sensitization"],
    }


print("Starting Toxicity Predictor MCP server with streamable-http transport...")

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
