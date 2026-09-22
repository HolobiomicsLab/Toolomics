#!/usr/bin/env python3

"""
Sequence Aligner MCP Server

Pairwise sequence alignment: global alignment by Needleman-Wunsch and local
alignment by Smith-Waterman with full dynamic-programming matrices and
traceback, plus alignment-derived statistics including percent identity and
transition/transversion counts for DNA.

Author: Toolomics - Sequence Aligner Tool
"""

import os
import sys
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple

project_root = Path(__file__).resolve().parents[3]
sys.path.append(str(project_root))
from shared import return_as_dict

from fastmcp import FastMCP

description = """
Sequence Aligner MCP Server provides tools for pairwise sequence alignment:
global Needleman-Wunsch alignment, local Smith-Waterman alignment, and
alignment statistics (percent identity, gap counts, transition/transversion
ratios for DNA pairs) using explicit dynamic-programming matrices with full traceback.
Sequences up to 1200 characters are supported.
"""

mcp = FastMCP(
    name="Sequence Aligner MCP",
    instructions=description,
)

MAX_LENGTH = 1200
DNA_LETTERS = set("ACGTUN-")
PURINES = ("A", "G")


def _clean(seq: str) -> str:
    """Uppercase and strip whitespace, digits and gap symbols."""
    return "".join(ch for ch in seq.upper() if ch.isalpha())


def _needleman_wunsch(a: str, b: str, match: int, mismatch: int, gap: int) -> Tuple[str, str, int]:
    """Global alignment with full DP matrix and traceback."""
    n, m = len(a), len(b)
    score = [[0] * (m + 1) for _ in range(n + 1)]
    pointers = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        score[i][0] = i * gap
        pointers[i][0] = 2  # gap in b
    for j in range(1, m + 1):
        score[0][j] = j * gap
        pointers[0][j] = 3  # gap in a
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            diagonal = score[i - 1][j - 1] + (match if a[i - 1] == b[j - 1] else mismatch)
            up = score[i - 1][j] + gap
            left = score[i][j - 1] + gap
            if diagonal >= up and diagonal >= left:
                score[i][j] = diagonal
                pointers[i][j] = 1
            elif up >= left:
                score[i][j] = up
                pointers[i][j] = 2
            else:
                score[i][j] = left
                pointers[i][j] = 3
    aligned_a: List[str] = []
    aligned_b: List[str] = []
    i, j = n, m
    while i > 0 or j > 0:
        move = pointers[i][j]
        if move == 1:
            aligned_a.append(a[i - 1])
            aligned_b.append(b[j - 1])
            i -= 1
            j -= 1
        elif move == 2:
            aligned_a.append(a[i - 1])
            aligned_b.append("-")
            i -= 1
        else:
            aligned_a.append("-")
            aligned_b.append(b[j - 1])
            j -= 1
    return "".join(reversed(aligned_a)), "".join(reversed(aligned_b)), score[n][m]


def _smith_waterman(a: str, b: str, match: int, mismatch: int, gap: int) -> Tuple[str, str, int]:
    """Local alignment: best-scoring cell and traceback to the first zero."""
    n, m = len(a), len(b)
    score = [[0] * (m + 1) for _ in range(n + 1)]
    best_value = 0
    best_cell = (0, 0)
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            diagonal = score[i - 1][j - 1] + (match if a[i - 1] == b[j - 1] else mismatch)
            value = max(0, diagonal, score[i - 1][j] + gap, score[i][j - 1] + gap)
            score[i][j] = value
            if value > best_value:
                best_value = value
                best_cell = (i, j)
    aligned_a: List[str] = []
    aligned_b: List[str] = []
    i, j = best_cell
    while i > 0 and j > 0 and score[i][j] > 0:
        if score[i][j] == score[i - 1][j - 1] + (match if a[i - 1] == b[j - 1] else mismatch):
            aligned_a.append(a[i - 1])
            aligned_b.append(b[j - 1])
            i -= 1
            j -= 1
        elif score[i][j] == score[i - 1][j] + gap:
            aligned_a.append(a[i - 1])
            aligned_b.append("-")
            i -= 1
        else:
            aligned_a.append("-")
            aligned_b.append(b[j - 1])
            j -= 1
    return "".join(reversed(aligned_a)), "".join(reversed(aligned_b)), best_value


def _matchline(aligned_a: str, aligned_b: str) -> str:
    """'|' for matches, ':' for mismatches, ' ' for gap columns."""
    return "".join(
        "|" if x == y else (":" if x != "-" and y != "-" else " ")
        for x, y in zip(aligned_a, aligned_b)
    )


def _alignment_stats(aligned_a: str, aligned_b: str) -> Dict[str, Any]:
    """Column counts over an alignment."""
    matches = sum(1 for x, y in zip(aligned_a, aligned_b) if x == y and x != "-")
    gaps = sum(1 for x, y in zip(aligned_a, aligned_b) if "-" in (x, y))
    columns = len(aligned_a)
    return {
        "matches": matches,
        "mismatches": columns - matches - gaps,
        "gap_columns": gaps,
        "columns": columns,
        "percent_identity": round(100.0 * matches / columns, 2) if columns else 0.0,
    }


def _validate(seq_a: str, seq_b: str) -> Optional[Dict[str, Any]]:
    """Shared length and emptiness checks; returns an error payload or None."""
    a, b = _clean(seq_a), _clean(seq_b)
    if not a or not b:
        return {"status": "error", "message": "both sequences must be non-empty"}
    if len(a) > MAX_LENGTH or len(b) > MAX_LENGTH:
        return {
            "status": "error",
            "message": f"sequence length exceeds the {MAX_LENGTH}-character limit "
                       f"(got {len(a)} and {len(b)}); truncate or split the input",
        }
    return None


@mcp.tool
@return_as_dict
def needleman_wunsch(seq_a: str, seq_b: str, match: int = 1, mismatch: int = -1, gap: int = -2) -> Dict[str, Any]:
    """Globally align two sequences with the Needleman-Wunsch algorithm.

    A full (len(a)+1) x (len(b)+1) dynamic-programming matrix is computed with
    the supplied scores and traced back from the bottom-right corner. The
    matchline uses '|' for matches, ':' for mismatches and ' ' for gap columns.
    Sequences are uppercased; whitespace, digits and gap symbols are removed.
    Inputs longer than 1200 characters are rejected.

    Args:
        seq_a: First sequence (any alphabet).
        seq_b: Second sequence (any alphabet).
        match: Score for matching characters.
        mismatch: Score for mismatched characters.
        gap: Penalty for a single-character gap.

    Returns:
        Dict with aligned sequences, matchline, alignment score, percent
        identity and gap statistics.
    """
    error = _validate(seq_a, seq_b)
    if error:
        return error
    a, b = _clean(seq_a), _clean(seq_b)
    aligned_a, aligned_b, score = _needleman_wunsch(a, b, match, mismatch, gap)
    stats = _alignment_stats(aligned_a, aligned_b)
    return {
        "status": "success",
        "method": "Needleman-Wunsch global alignment",
        "aligned_a": aligned_a,
        "aligned_b": aligned_b,
        "matchline": _matchline(aligned_a, aligned_b),
        "matchline_legend": "|=match, :=mismatch, space=gap",
        "score": score,
        "length_a": len(a),
        "length_b": len(b),
        **stats,
        "score_params": {"match": match, "mismatch": mismatch, "gap": gap},
    }


@mcp.tool
@return_as_dict
def smith_waterman(seq_a: str, seq_b: str, match: int = 2, mismatch: int = -1, gap: int = -1) -> Dict[str, Any]:
    """Locally align two sequences with the Smith-Waterman algorithm.

    The DP matrix is initialised to zero on both borders, scores are clamped at
    zero, and traceback starts at the highest-scoring cell (first occurrence on
    ties), ending where the score drops to zero. This returns the single best
    local homology block, ignoring flanking dissimilar regions. Inputs longer
    than 1200 characters are rejected.

    Args:
        seq_a: First sequence (any alphabet).
        seq_b: Second sequence (any alphabet).
        match: Score for matching characters.
        mismatch: Score for mismatched characters.
        gap: Penalty for a single-character gap.

    Returns:
        Dict with the locally aligned block, matchline, score, percent identity
        over the block and the block coordinates in both inputs.
    """
    error = _validate(seq_a, seq_b)
    if error:
        return error
    a, b = _clean(seq_a), _clean(seq_b)
    aligned_a, aligned_b, score = _smith_waterman(a, b, match, mismatch, gap)
    if score == 0:
        return {
            "status": "no_local_alignment",
            "message": "no positive-scoring local alignment with the given parameters",
            "score": 0,
        }
    stats = _alignment_stats(aligned_a, aligned_b)
    block_a = aligned_a.replace("-", "")
    block_b = aligned_b.replace("-", "")
    return {
        "status": "success",
        "method": "Smith-Waterman local alignment",
        "aligned_a": aligned_a,
        "aligned_b": aligned_b,
        "matchline": _matchline(aligned_a, aligned_b),
        "matchline_legend": "|=match, :=mismatch, space=gap",
        "score": score,
        "block_start_a": a.find(block_a) + 1,
        "block_end_a": a.find(block_a) + len(block_a),
        "block_start_b": b.find(block_b) + 1,
        "block_end_b": b.find(block_b) + len(block_b),
        **stats,
        "score_params": {"match": match, "mismatch": mismatch, "gap": gap},
    }


@mcp.tool
@return_as_dict
def percent_identity(seq_a: str, seq_b: str) -> Dict[str, Any]:
    """Compute percent identity between two sequences after global alignment.

    The sequences are aligned with Needleman-Wunsch (match +1, mismatch -1,
    gap -2); identity is the percentage of alignment columns that are matches.
    For DNA pairs (alphabet restricted to A/C/G/T/U/N) mismatched columns are
    further classified as transitions (purine<->purine or pyrimidine<->pyrimidine)
    or transversions, and the transition/transversion ratio is reported.

    Args:
        seq_a: First sequence.
        seq_b: Second sequence.

    Returns:
        Dict with percent identity, match/mismatch/gap counts and, for DNA,
        transition and transversion counts with their ratio.
    """
    error = _validate(seq_a, seq_b)
    if error:
        return error
    a, b = _clean(seq_a), _clean(seq_b)
    aligned_a, aligned_b, score = _needleman_wunsch(a, b, 1, -1, -2)
    stats = _alignment_stats(aligned_a, aligned_b)
    result: Dict[str, Any] = {
        "status": "success",
        "method": "percent identity over Needleman-Wunsch alignment (match +1, mismatch -1, gap -2)",
        "percent_identity": stats["percent_identity"],
        "matches": stats["matches"],
        "mismatches": stats["mismatches"],
        "gap_columns": stats["gap_columns"],
        "alignment_score": score,
        "aligned_a": aligned_a,
        "aligned_b": aligned_b,
        "matchline": _matchline(aligned_a, aligned_b),
    }
    if set(a) <= DNA_LETTERS and set(b) <= DNA_LETTERS:
        transitions = transversions = 0
        for x, y in zip(aligned_a, aligned_b):
            if x == "-" or y == "-" or x == y:
                continue
            same_class = (x in PURINES) == (y in PURINES)
            if same_class:
                transitions += 1
            else:
                transversions += 1
        result["transitions"] = transitions
        result["transversions"] = transversions
        result["transition_transversion_ratio"] = (
            round(transitions / transversions, 3) if transversions else None
        )
        result["sequence_type"] = "DNA"
    else:
        result["sequence_type"] = "protein or mixed"
    return result


print("Starting Sequence Aligner MCP server with streamable-http transport...")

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
