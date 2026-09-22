#!/usr/bin/env python3

"""
Molecule Similarity MCP Server

Computes pairwise molecular similarity between SMILES strings using
character k-gram fingerprints (k = 2..5) combined with the elemental
composition of each molecule. Similarity is expressed as Tanimoto and Dice
coefficients over these fingerprint sets, supporting library comparison,
diversity analysis and nearest/nefarious-neighbour screening.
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

description = """Molecule Similarity MCP Server provides tools for comparing molecules given as SMILES strings.
It builds character k-gram fingerprints enriched with the elemental composition, then computes Tanimoto and Dice
similarity coefficients, full pairwise similarity matrices and library diversity scores.
"""

mcp = FastMCP(
    name="Molecule Similarity MCP",
    instructions=description,
)

_TWO_LETTER = ("Cl", "Br", "Si", "Se", "As")
_AROMATIC_MAP = {"b": "B", "c": "C", "n": "N", "o": "O", "s": "S", "p": "P"}
_KGRAM_RANGE = (2, 3, 4, 5)


def _element_multiset(smiles: str) -> set:
    """Extract the set of element symbols present in a SMILES string."""
    elements = set()
    i, n = 0, len(smiles)
    in_bracket = False
    while i < n:
        c = smiles[i]
        if c == "[":
            in_bracket = True
            i += 1
            continue
        if c == "]":
            in_bracket = False
            i += 1
            continue
        if in_bracket:
            if smiles[i:i + 2] in _TWO_LETTER:
                elements.add(smiles[i:i + 2])
                i += 2
                continue
            if c.isupper():
                elements.add(c)
                i += 1
                continue
            if c in _AROMATIC_MAP:
                elements.add(_AROMATIC_MAP[c])
            i += 1
            continue
        if smiles[i:i + 2] in _TWO_LETTER:
            elements.add(smiles[i:i + 2])
            i += 2
        elif c.isupper():
            elements.add(c)
            i += 1
        elif c in _AROMATIC_MAP:
            elements.add(_AROMATIC_MAP[c])
            i += 1
        else:
            i += 1
    return elements


def _fingerprint(smiles: str) -> set:
    """Fingerprint of a SMILES: character k-grams (k=2..5) plus element set."""
    s = smiles.strip()
    fp = set()
    for k in _KGRAM_RANGE:
        for i in range(len(s) - k + 1):
            fp.add(s[i:i + k])
    for el in _element_multiset(s):
        fp.add("{" + el + "}")
    return fp


def _tanimoto(fp_a: set, fp_b: set) -> float:
    union = fp_a | fp_b
    if not union:
        return 1.0
    return len(fp_a & fp_b) / len(union)


def _dice(fp_a: set, fp_b: set) -> float:
    total = len(fp_a) + len(fp_b)
    if total == 0:
        return 1.0
    return 2.0 * len(fp_a & fp_b) / total


@mcp.tool
@return_as_dict
def tanimoto_similarity(smiles_a: str, smiles_b: str) -> Dict[str, Any]:
    """Compute Tanimoto and Dice similarity between two molecules.

    Each SMILES is fingerprinted as the set of character k-grams for
    k = 2, 3, 4 and 5, augmented with the set of element symbols present in
    the molecule. Tanimoto = |A AND B| / |A OR B|; Dice = 2|A AND B| /
    (|A| + |B|). Both coefficients are 1.0 for identical strings and 0.0 for
    disjoint fingerprints.

    Args:
        smiles_a: First molecule in SMILES notation.
        smiles_b: Second molecule in SMILES notation.

    Returns:
        Dict with tanimoto, dice coefficients and fingerprint metadata.
    """
    fp_a = _fingerprint(smiles_a)
    fp_b = _fingerprint(smiles_b)
    common = fp_a & fp_b
    return {
        "tanimoto": round(_tanimoto(fp_a, fp_b), 4),
        "dice": round(_dice(fp_a, fp_b), 4),
        "common_features": len(common),
        "fingerprint_size_a": len(fp_a),
        "fingerprint_size_b": len(fp_b),
        "method": "character k-grams (k=2..5) + element multiset, set-based coefficients",
        "elements_a": sorted(_element_multiset(smiles_a)),
        "elements_b": sorted(_element_multiset(smiles_b)),
    }


@mcp.tool
@return_as_dict
def similarity_matrix(smiles_list: List[str]) -> Dict[str, Any]:
    """Compute the full pairwise Tanimoto similarity matrix of a compound list.

    Builds an n x n symmetric matrix (diagonal = 1.0) of Tanimoto
    coefficients between every pair of input SMILES, and reports the most and
    least similar pair of distinct compounds.

    Args:
        smiles_list: List of molecules in SMILES notation (at least two).

    Returns:
        Dict with the matrix, labels, and most/least similar pairs.
    """
    if len(smiles_list) < 2:
        return {"error": "similarity_matrix requires at least two SMILES strings",
                "n_compounds": len(smiles_list)}

    fps = [_fingerprint(s) for s in smiles_list]
    n = len(fps)
    matrix = [[1.0] * n for _ in range(n)]
    best = {"i": 0, "j": 1, "similarity": -1.0}
    worst = {"i": 0, "j": 1, "similarity": 2.0}
    for i in range(n):
        for j in range(i + 1, n):
            sim = round(_tanimoto(fps[i], fps[j]), 4)
            matrix[i][j] = sim
            matrix[j][i] = sim
            if sim > best["similarity"]:
                best = {"i": i, "j": j, "similarity": sim}
            if sim < worst["similarity"]:
                worst = {"i": i, "j": j, "similarity": sim}
    labels = [s if len(s) <= 30 else s[:27] + "..." for s in smiles_list]
    return {
        "n_compounds": n,
        "labels": labels,
        "matrix": matrix,
        "most_similar_pair": {
            "compound_a": labels[best["i"]], "compound_b": labels[best["j"]],
            "tanimoto": best["similarity"]},
        "least_similar_pair": {
            "compound_a": labels[worst["i"]], "compound_b": labels[worst["j"]],
            "tanimoto": worst["similarity"]},
        "coefficient": "tanimoto over k-gram + element fingerprints",
    }


@mcp.tool
@return_as_dict
def diversity_score(smiles_list: List[str]) -> Dict[str, Any]:
    """Compute the chemical diversity of a compound list.

    Diversity of each pair is defined as 1 - Tanimoto similarity; the library
    diversity score is the mean over all distinct pairs, with min/max pair
    diversities reported alongside. A score of 0.0 means an identical
    library; values above ~0.8 indicate highly dissimilar compounds.

    Args:
        smiles_list: List of molecules in SMILES notation (at least two).

    Returns:
        Dict with mean/min/max pairwise diversity and pair statistics.
    """
    if len(smiles_list) < 2:
        return {"error": "diversity_score requires at least two SMILES strings",
                "n_compounds": len(smiles_list)}

    fps = [_fingerprint(s) for s in smiles_list]
    diversities: List[float] = []
    for i in range(len(fps)):
        for j in range(i + 1, len(fps)):
            diversities.append(1.0 - _tanimoto(fps[i], fps[j]))
    return {
        "n_compounds": len(smiles_list),
        "n_pairs": len(diversities),
        "mean_diversity": round(sum(diversities) / len(diversities), 4),
        "min_pair_diversity": round(min(diversities), 4),
        "max_pair_diversity": round(max(diversities), 4),
        "pairwise_diversities": [round(d, 4) for d in diversities],
        "method": "mean of (1 - tanimoto) over all distinct pairs",
        "interpretation": {"0.0-0.3": "near-duplicate library",
                           "0.3-0.7": "moderate diversity",
                           "0.7-1.0": "high diversity"},
    }


print("Starting Molecule Similarity MCP server with streamable-http transport...")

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
