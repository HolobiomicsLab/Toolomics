#!/usr/bin/env python3

"""
Codon Usage MCP Server

Codon usage analytics on coding sequences: absolute counts with per-1000
frequencies and RSCU per synonymous family, Codon Adaptation Index against
curated organism weight tables (E. coli, human, yeast), deterministic
codon-optimised CDS design, and rare-codon flagging with positions.

Author: Toolomics - Codon Usage Tool
"""

import os
import sys
import math
from pathlib import Path
from typing import Dict, Any, List

project_root = Path(__file__).resolve().parents[3]
sys.path.append(str(project_root))
from shared import return_as_dict

from fastmcp import FastMCP

description = """
Codon Usage MCP Server provides tools for codon usage analysis of coding sequences:
codon counts with per-1000 frequencies and RSCU (relative synonymous codon usage) per family,
Codon Adaptation Index (CAI) scoring against curated organism weight tables for E. coli,
human and yeast, deterministic codon-optimised CDS synthesis, and rare-codon reporting with positions.
"""

mcp = FastMCP(
    name="Codon Usage MCP",
    instructions=description,
)

# --- Standard genetic code (NCBI translation table 1) ---

CODON_TABLE: Dict[str, str] = {
    "TTT": "F", "TTC": "F", "TTA": "L", "TTG": "L",
    "CTT": "L", "CTC": "L", "CTA": "L", "CTG": "L",
    "ATT": "I", "ATC": "I", "ATA": "I", "ATG": "M",
    "GTT": "V", "GTC": "V", "GTA": "V", "GTG": "V",
    "TCT": "S", "TCC": "S", "TCA": "S", "TCG": "S",
    "CCT": "P", "CCC": "P", "CCA": "P", "CCG": "P",
    "ACT": "T", "ACC": "T", "ACA": "T", "ACG": "T",
    "GCT": "A", "GCC": "A", "GCA": "A", "GCG": "A",
    "TAT": "Y", "TAC": "Y", "TAA": "*", "TAG": "*",
    "CAT": "H", "CAC": "H", "CAA": "Q", "CAG": "Q",
    "AAT": "N", "AAC": "N", "AAA": "K", "AAG": "K",
    "GAT": "D", "GAC": "D", "GAA": "E", "GAG": "E",
    "TGT": "C", "TGC": "C", "TGA": "*", "TGG": "W",
    "CGT": "R", "CGC": "R", "CGA": "R", "CGG": "R",
    "AGT": "S", "AGC": "S", "AGA": "R", "AGG": "R",
    "GGT": "G", "GGC": "G", "GGA": "G", "GGG": "G",
}

# --- Relative adaptiveness weights (w) per organism; 1.0 = family best ---
# Derived from highly expressed gene sets (E. coli K-12, H. sapiens, S. cerevisiae).

WEIGHT_SPECS = {
    "e_coli": """
        TTT 0.34 TTC 1.00 TTA 0.07 TTG 0.07 CTT 0.11 CTC 0.08 CTA 0.03 CTG 1.00
        ATT 0.31 ATC 1.00 ATA 0.04 ATG 1.00 GTT 0.34 GTC 0.27 GTA 0.19 GTG 1.00
        TCT 0.30 TCC 0.31 TCA 0.22 TCG 0.16 AGT 0.23 AGC 1.00
        CCT 0.17 CCC 0.08 CCA 0.22 CCG 1.00 ACT 0.19 ACC 1.00 ACA 0.14 ACG 0.20
        GCT 0.24 GCC 0.43 GCA 0.33 GCG 1.00 TAT 0.34 TAC 1.00 TAA 1.00 TAG 0.03
        CAT 0.33 CAC 1.00 CAA 0.26 CAG 1.00 AAT 0.29 AAC 1.00 AAA 1.00 AAG 0.31
        GAT 1.00 GAC 0.53 GAA 1.00 GAG 0.29 TGT 0.33 TGC 1.00 TGA 0.02 TGG 1.00
        CGT 1.00 CGC 0.84 CGA 0.09 CGG 0.08 AGA 0.05 AGG 0.04
        GGT 0.60 GGC 1.00 GGA 0.13 GGG 0.14
    """,
    "human": """
        TTT 0.54 TTC 1.00 TTA 0.10 TTG 0.21 CTT 0.22 CTC 0.44 CTA 0.10 CTG 1.00
        ATT 0.53 ATC 1.00 ATA 0.21 ATG 1.00 GTT 0.25 GTC 0.42 GTA 0.12 GTG 1.00
        TCT 0.32 TCC 1.00 TCA 0.38 TCG 0.12 AGT 0.31 AGC 0.87
        CCT 0.39 CCC 1.00 CCA 0.48 CCG 0.12 ACT 0.33 ACC 1.00 ACA 0.42 ACG 0.14
        GCT 0.38 GCC 1.00 GCA 0.35 GCG 0.09 TAT 0.53 TAC 1.00 TAA 0.42 TAG 0.19
        CAT 0.56 CAC 1.00 CAA 0.39 CAG 1.00 AAT 0.53 AAC 1.00 AAA 0.55 AAG 1.00
        GAT 0.54 GAC 1.00 GAA 0.58 GAG 1.00 TGT 0.62 TGC 1.00 TGA 1.00 TGG 1.00
        CGT 0.15 CGC 0.38 CGA 0.28 CGG 0.60 AGA 0.72 AGG 1.00
        GGT 0.24 GGC 1.00 GGA 0.50 GGG 0.42
    """,
    "yeast": """
        TTT 1.00 TTC 0.55 TTA 0.75 TTG 1.00 CTT 0.17 CTC 0.10 CTA 0.14 CTG 0.15
        ATT 1.00 ATC 0.45 ATA 0.19 ATG 1.00 GTT 1.00 GTC 0.34 GTA 0.25 GTG 0.22
        TCT 1.00 TCC 0.75 TCA 0.60 TCG 0.25 AGT 0.55 AGC 0.50
        CCT 1.00 CCC 0.30 CCA 0.65 CCG 0.15 ACT 1.00 ACC 0.65 ACA 0.45 ACG 0.22
        GCT 1.00 GCC 0.55 GCA 0.50 GCG 0.15 TAT 1.00 TAC 0.55 TAA 1.00 TAG 0.08
        CAT 1.00 CAC 0.55 CAA 1.00 CAG 0.35 AAT 1.00 AAC 0.65 AAA 1.00 AAG 0.40
        GAT 1.00 GAC 0.55 GAA 1.00 GAG 0.35 TGT 1.00 TGC 0.50 TGA 0.25 TGG 1.00
        CGT 0.20 CGC 0.10 CGA 0.15 CGG 0.06 AGA 1.00 AGG 0.25
        GGT 1.00 GGC 0.35 GGA 0.60 GGG 0.15
    """,
}

def _parse_weights(spec: str) -> Dict[str, float]:
    """Parse 'TTT 0.34 TTC 1.00 ...' blocks into a codon->weight mapping."""
    tokens = spec.split()
    return {tokens[i]: float(tokens[i + 1]) for i in range(0, len(tokens), 2)}


ORGANISM_WEIGHTS = {name: _parse_weights(spec) for name, spec in WEIGHT_SPECS.items()}
ORGANISM_ALIASES = {
    "e_coli": "e_coli", "e. coli": "e_coli", "escherichia_coli": "e_coli",
    "human": "human", "h_sapiens": "human", "homo_sapiens": "human",
    "yeast": "yeast", "s_cerevisiae": "yeast", "saccharomyces_cerevisiae": "yeast",
}

# Per-organism best codon per residue, precomputed from the weight tables
BEST_CODONS = {
    organism: {
        aa: max((c for c in CODON_TABLE if CODON_TABLE[c] == aa), key=lambda c: weights[c])
        for aa in set(CODON_TABLE.values())
    }
    for organism, weights in ORGANISM_WEIGHTS.items()
}

RARE_WEIGHT_THRESHOLD = 0.1


def _clean(cds: str) -> str:
    """Uppercase, convert U to T, keep A/C/G/T/N only."""
    return "".join(ch for ch in cds.upper() if ch in "ACGTUN").replace("U", "T")


def _resolve_organism(organism: str) -> str:
    """Normalise an organism name to a supported weight-table key."""
    return ORGANISM_ALIASES.get(organism.strip().lower().replace(" ", "_"), "")


def _codons(cds: str) -> List[str]:
    """Split a cleaned CDS into codons."""
    return [cds[i:i + 3] for i in range(0, len(cds) - len(cds) % 3, 3)]


def _cai(weights: Dict[str, float], codon_list: List[str]) -> float:
    """CAI = exp(mean ln w) over sense codons (Met/Trp/stops skipped)."""
    log_terms = [
        math.log(weights.get(c, 1.0)) for c in codon_list
        if CODON_TABLE.get(c) not in (None, "M", "W", "*")
    ]
    return math.exp(sum(log_terms) / len(log_terms)) if log_terms else 0.0


def _validate_cds(cds: str) -> List[str]:
    """CDS structural checks; returns warnings."""
    warnings = []
    if len(cds) % 3 != 0:
        warnings.append(f"CDS length {len(cds)} is not a multiple of 3; trailing partial codon ignored")
    if not cds.startswith("ATG"):
        warnings.append("CDS does not start with ATG")
    if any("N" in c for c in _codons(cds)):
        warnings.append("ambiguous codons (containing N) present and excluded from metrics")
    return warnings


@mcp.tool
@return_as_dict
def codon_frequency(cds: str) -> Dict[str, Any]:
    """Compute codon counts, per-1000 frequencies and RSCU for a CDS.

    The coding sequence is split into codons (a trailing partial codon is
    ignored with a warning). For each observed codon the report gives the
    absolute count, the frequency per 1000 codons, and the RSCU (relative
    synonymous codon usage = observed count divided by the family mean) within
    its synonymous family. Non-ATG starts and frameshift-length inputs are
    flagged.

    Args:
        cds: Coding DNA sequence (5'->3'); case-insensitive, U is treated as T.

    Returns:
        Dict with per-codon counts/frequencies/RSCU, per-family summaries and
        structural warnings.
    """
    seq = _clean(cds)
    if len(seq) < 3:
        return {"status": "error", "message": "CDS shorter than one codon"}
    codon_list = [c for c in _codons(seq) if "N" not in c]
    if not codon_list:
        return {"status": "error", "message": "no unambiguous codons in sequence"}
    total = len(codon_list)
    counts = {c: codon_list.count(c) for c in set(codon_list)}
    families: Dict[str, List[str]] = {}
    for codon, aa in CODON_TABLE.items():
        families.setdefault(aa, []).append(codon)
    per_codon: Dict[str, Dict[str, Any]] = {}
    for codon in sorted(counts):
        aa = CODON_TABLE.get(codon, "X")
        family = families.get(aa, [codon])
        family_total = sum(counts.get(c, 0) for c in family)
        rscu = round(counts[codon] * len(family) / family_total, 2) if family_total else 0.0
        per_codon[codon] = {
            "amino_acid": aa,
            "count": counts[codon],
            "per_1000": round(1000.0 * counts[codon] / total, 2),
            "rscu": rscu,
            "family_size": len(family),
        }
    aa_composition: Dict[str, int] = {}
    for codon in codon_list:
        aa = CODON_TABLE.get(codon, "X")
        aa_composition[aa] = aa_composition.get(aa, 0) + 1
    return {
        "status": "success",
        "total_codons": total,
        "sequence_length_nt": len(seq),
        "codons": per_codon,
        "amino_acid_composition": dict(sorted(aa_composition.items())),
        "warnings": _validate_cds(seq),
        "rscu_note": "RSCU = count / family mean; 1.0 means the codon is used evenly within its family",
    }


@mcp.tool
@return_as_dict
def cai_score(cds: str, organism: str = "e_coli") -> Dict[str, Any]:
    """Score a CDS with the Codon Adaptation Index for an organism.

    CAI is the geometric mean of relative adaptiveness values w (codon weight
    normalised to the best codon of its synonymous family), computed as
    exp(mean ln w) over sense codons; ATG, TGG and stop codons are excluded.
    Weight tables are curated from highly expressed gene sets of E. coli,
    human and yeast.

    Args:
        cds: Coding DNA sequence (5'->3'); case-insensitive, U is treated as T.
        organism: One of 'e_coli', 'human', 'yeast' (aliases accepted).

    Returns:
        Dict with the CAI (0-1, higher is better), codons considered, the
        lowest-weight codons used and structural warnings.
    """
    key = _resolve_organism(organism)
    if not key:
        return {"status": "error", "message": f"unsupported organism '{organism}'; supported: e_coli, human, yeast"}
    seq = _clean(cds)
    if len(seq) < 3:
        return {"status": "error", "message": "CDS shorter than one codon"}
    codon_list = [c for c in _codons(seq) if "N" not in c]
    weights = ORGANISM_WEIGHTS[key]
    considered = [c for c in codon_list if CODON_TABLE.get(c) not in (None, "M", "W", "*")]
    cai = _cai(weights, codon_list)
    weakest = sorted({c for c in considered if c in weights}, key=lambda c: weights[c])[:5]
    return {
        "status": "success",
        "organism": key,
        "cai": round(cai, 3),
        "cai_range": "0-1; higher indicates codon usage closer to highly expressed genes",
        "n_codons_total": len(codon_list),
        "n_codons_considered": len(considered),
        "excluded": "Met (ATG), Trp (TGG) and stop codons",
        "weakest_codons_used": [
            {"codon": c, "amino_acid": CODON_TABLE[c], "weight": weights[c]} for c in weakest
        ],
        "formula": "CAI = exp(mean ln w) over sense codons",
        "warnings": _validate_cds(seq),
    }


@mcp.tool
@return_as_dict
def optimize_cds(protein: str, organism: str = "e_coli") -> Dict[str, Any]:
    """Codon-optimise a protein for expression in a chosen organism.

    Each residue is rendered with the highest-weight codon of its synonymous
    family in the organism table (ATG start and the preferred stop appended).
    The report includes the CAI of the optimised CDS and the expected CAI
    baseline of a naive uniform codon choice (arithmetic mean of ln w within
    each family), quantifying the optimisation gain.

    Args:
        protein: Protein sequence in one-letter code; case-insensitive. A
            leading M is rendered as the ATG start codon.
        organism: One of 'e_coli', 'human', 'yeast' (aliases accepted).

    Returns:
        Dict with the optimised DNA and RNA CDS, CAI before (uniform baseline)
        and after optimisation, GC content and codon statistics.
    """
    key = _resolve_organism(organism)
    if not key:
        return {"status": "error", "message": f"unsupported organism '{organism}'; supported: e_coli, human, yeast"}
    residues = [ch for ch in protein.upper() if ch.isalpha()]
    if not residues:
        return {"status": "error", "message": "empty protein sequence"}
    best = BEST_CODONS[key]
    weights = ORGANISM_WEIGHTS[key]
    unknown = [ch for ch in residues if ch not in best and ch != "*"]
    residues = [ch for ch in residues if ch != "*"]
    warnings = []
    if unknown:
        warnings.append(f"unknown residue symbols rendered as N-families: {sorted(set(unknown))}")
    if residues and residues[0] != "M":
        warnings.append("protein does not start with M; ATG start codon still applied")
        residues = ["M"] + residues
    codon_list = [best.get(aa, "NNN") for aa in residues]
    optimized = "".join(codon_list) + best["*"]

    # Uniform-choice baseline: expected ln w when every family codon is equally likely
    families: Dict[str, List[str]] = {}
    for codon, aa in CODON_TABLE.items():
        families.setdefault(aa, []).append(codon)
    log_sum = 0.0
    n_sense = 0
    for aa in residues:
        if aa in ("M", "W"):
            continue
        family = families.get(aa, [])
        if len(family) <= 1:
            continue
        log_sum += sum(math.log(weights[c]) for c in family) / len(family)
        n_sense += 1
    baseline = math.exp(log_sum / n_sense) if n_sense else 0.0
    gc = 100.0 * (optimized.count("G") + optimized.count("C")) / len(optimized)
    return {
        "status": "success",
        "organism": key,
        "optimized_dna": optimized,
        "optimized_rna": optimized.replace("T", "U"),
        "length_nt": len(optimized),
        "protein_length": len(residues),
        "cai_after": round(_cai(weights, codon_list), 3),
        "cai_baseline_uniform_choice": round(baseline, 3),
        "optimization_gain": round(_cai(weights, codon_list) - baseline, 3),
        "gc_content_percent": round(gc, 1),
        "stop_codon": best["*"],
        "method": "highest relative-adaptiveness codon per residue from the organism weight table",
        "warnings": warnings,
    }


@mcp.tool
@return_as_dict
def rare_codon_report(cds: str, organism: str = "e_coli") -> Dict[str, Any]:
    """Flag rare codons in a CDS against an organism weight table.

    Codons whose relative adaptiveness weight falls below 0.1 in the selected
    organism are reported with every occurrence position (codon index and
    nucleotide coordinate), together with the overall rare-codon fraction and
    an expression-risk verdict.

    Args:
        cds: Coding DNA sequence (5'->3'); case-insensitive, U is treated as T.
        organism: One of 'e_coli', 'human', 'yeast' (aliases accepted).

    Returns:
        Dict with rare-codon positions, counts, the rare fraction of sense
        codons and an expression risk verdict.
    """
    key = _resolve_organism(organism)
    if not key:
        return {"status": "error", "message": f"unsupported organism '{organism}'; supported: e_coli, human, yeast"}
    seq = _clean(cds)
    if len(seq) < 3:
        return {"status": "error", "message": "CDS shorter than one codon"}
    weights = ORGANISM_WEIGHTS[key]
    rare: Dict[str, Dict[str, Any]] = {}
    total_rare = 0
    total_sense = 0
    for idx, codon in enumerate(_codons(seq)):
        aa = CODON_TABLE.get(codon)
        if aa is None or "N" in codon:
            continue
        total_sense += 1
        w = weights.get(codon, 1.0)
        if w < RARE_WEIGHT_THRESHOLD:
            total_rare += 1
            entry = rare.setdefault(
                codon,
                {"amino_acid": aa, "weight": w, "positions_codon_index": [], "positions_nt": []},
            )
            entry["positions_codon_index"].append(idx + 1)
            entry["positions_nt"].append(3 * idx + 1)
    fraction = total_rare / total_sense if total_sense else 0.0
    if fraction > 0.05:
        verdict = "high rare-codon load; consider codon harmonisation or a supplemented tRNA strain"
    elif total_rare:
        verdict = "a few rare codons present; usually tolerable for soluble expression"
    else:
        verdict = "no rare codons detected"
    return {
        "status": "success",
        "organism": key,
        "rare_threshold": RARE_WEIGHT_THRESHOLD,
        "rare_codons": dict(sorted(rare.items(), key=lambda kv: kv[1]["weight"])),
        "total_rare_codons": total_rare,
        "total_sense_codons": total_sense,
        "rare_fraction": round(fraction, 4),
        "rare_fraction_percent": round(100.0 * fraction, 2),
        "verdict": verdict,
        "warnings": _validate_cds(seq),
    }


print("Starting Codon Usage MCP server with streamable-http transport...")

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
