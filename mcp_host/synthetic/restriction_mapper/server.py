#!/usr/bin/env python3

"""
Restriction Enzyme Mapper MCP Server

In-silico restriction analysis: site discovery for 20 common type II enzymes
with full IUPAC pattern matching on both strands, double-digest fragment-size
prediction from the curated cut-position table, and per-enzyme annotation
(recognition sequence, cut position, overhang class, supplier).

Author: Toolomics - Restriction Enzyme Mapper Tool
"""

import os
import sys
import re
from pathlib import Path
from typing import Dict, Any, List

project_root = Path(__file__).resolve().parents[3]
sys.path.append(str(project_root))
from shared import return_as_dict

from fastmcp import FastMCP

description = """
Restriction Enzyme Mapper MCP Server provides tools for in-silico restriction enzyme analysis:
recognition-site discovery on both strands with IUPAC pattern support, double-digest fragment-size
prediction from curated cut positions, and enzyme annotation (recognition sequence, cut position,
overhang type, supplier hints) for 20 common type II enzymes.
"""

mcp = FastMCP(
    name="Restriction Enzyme Mapper MCP",
    instructions=description,
)

# --- Enzyme table: recognition site, top-strand cut offset, overhang, supplier ---
# cut_offset = number of bases of the recognition site preceding the top-strand cut.

ENZYMES: Dict[str, Dict[str, Any]] = {
    "ECORI": {"recognition": "GAATTC", "cut_offset": 1, "overhang": "5'", "supplier_hint": "NEB R0101"},
    "BAMHI": {"recognition": "GGATCC", "cut_offset": 1, "overhang": "5'", "supplier_hint": "NEB R0136"},
    "HINDIII": {"recognition": "AAGCTT", "cut_offset": 1, "overhang": "5'", "supplier_hint": "NEB R0104"},
    "NOTI": {"recognition": "GCGGCCGC", "cut_offset": 2, "overhang": "5'", "supplier_hint": "NEB R0189"},
    "XHOI": {"recognition": "CTCGAG", "cut_offset": 1, "overhang": "5'", "supplier_hint": "NEB R0146"},
    "SALI": {"recognition": "GTCGAC", "cut_offset": 1, "overhang": "5'", "supplier_hint": "NEB R0138"},
    "PSTI": {"recognition": "CTGCAG", "cut_offset": 5, "overhang": "3'", "supplier_hint": "NEB R0140"},
    "SMAI": {"recognition": "CCCGGG", "cut_offset": 3, "overhang": "blunt", "supplier_hint": "NEB R0141"},
    "KPNI": {"recognition": "GGTACC", "cut_offset": 5, "overhang": "3'", "supplier_hint": "NEB R0542"},
    "NCOI": {"recognition": "CCATGG", "cut_offset": 1, "overhang": "5'", "supplier_hint": "NEB R0193"},
    "NDEI": {"recognition": "CATATG", "cut_offset": 2, "overhang": "5'", "supplier_hint": "NEB R0111"},
    "ECORV": {"recognition": "GATATC", "cut_offset": 3, "overhang": "blunt", "supplier_hint": "NEB R0195"},
    "HAEIII": {"recognition": "GGCC", "cut_offset": 2, "overhang": "blunt", "supplier_hint": "NEB R0108"},
    "ALUI": {"recognition": "AGCT", "cut_offset": 2, "overhang": "blunt", "supplier_hint": "NEB R0113"},
    "TAQI": {"recognition": "TCGA", "cut_offset": 1, "overhang": "5'", "supplier_hint": "NEB R0149",
             "note": "thermostable; optimum 65 degC"},
    "MSPI": {"recognition": "CCGG", "cut_offset": 1, "overhang": "5'", "supplier_hint": "NEB R0106",
             "note": "cleaves C^mCGG but not C^mCGG (inner) methylation patterns"},
    "HPAII": {"recognition": "CCGG", "cut_offset": 1, "overhang": "5'", "supplier_hint": "NEB R0171",
              "note": "blocked by CpG methylation"},
    "SACI": {"recognition": "GAGCTC", "cut_offset": 5, "overhang": "3'", "supplier_hint": "NEB R0156"},
    "SPEI": {"recognition": "ACTAGT", "cut_offset": 1, "overhang": "5'", "supplier_hint": "NEB R0133"},
    "NHEI": {"recognition": "GCTAGC", "cut_offset": 1, "overhang": "5'", "supplier_hint": "NEB R0131"},
}

# --- IUPAC pattern -> regular expression via str.translate ---

REGEX_TRANSLATION = str.maketrans(
    {
        "A": "A", "C": "C", "G": "G", "T": "T",
        "R": "[AG]", "Y": "[CT]", "S": "[GC]", "W": "[AT]", "K": "[GT]", "M": "[AC]",
        "B": "[CGT]", "D": "[AGT]", "H": "[ACT]", "V": "[ACG]", "N": "[ACGT]",
    }
)

COMPLEMENT = {"A": "T", "T": "A", "G": "C", "C": "G", "R": "Y", "Y": "R",
              "S": "S", "W": "W", "K": "M", "M": "K", "B": "V", "V": "B",
              "D": "H", "H": "D", "N": "N"}

_ENZYME_REGEX = {name: re.compile(entry["recognition"].translate(REGEX_TRANSLATION))
                 for name, entry in ENZYMES.items()}


def _clean(sequence: str) -> str:
    """Uppercase, convert U to T, keep IUPAC nucleotide letters only."""
    seq = "".join(ch for ch in sequence.upper() if ch in COMPLEMENT)
    return seq.replace("U", "T")


def _revcomp(site: str) -> str:
    """Reverse complement of an IUPAC recognition string."""
    return "".join(COMPLEMENT.get(ch, "N") for ch in reversed(site))


def _cut_notation(recognition: str, offset: int) -> str:
    """Insert '^' at the top-strand cut position (e.g. G^AATTC)."""
    return f"{recognition[:offset]}^{recognition[offset:]}"


def _find_occurrences(seq: str, enzyme_key: str) -> List[Dict[str, Any]]:
    """Locate all recognition sites of one enzyme on both strands of seq."""
    entry = ENZYMES[enzyme_key]
    site = entry["recognition"]
    offset = entry["cut_offset"]
    site_len = len(site)
    occurrences: List[Dict[str, Any]] = []
    for match in _ENZYME_REGEX[enzyme_key].finditer(seq):
        start = match.start()
        occurrences.append(
            {
                "position": start + 1,
                "strand": "+",
                "matched_site": match.group(),
                "cut_top_after": start + offset,
                "cut_bottom_after": start + site_len - offset,
            }
        )
    rc_site = _revcomp(site)
    if rc_site != site:
        for match in re.finditer(rc_site.translate(REGEX_TRANSLATION), seq):
            start = match.start()
            occurrences.append(
                {
                    "position": start + 1,
                    "strand": "-",
                    "matched_site": match.group(),
                    "cut_top_after": start + offset,
                    "cut_bottom_after": start + site_len - offset,
                }
            )
    occurrences.sort(key=lambda o: (o["position"], o["strand"]))
    return occurrences


@mcp.tool
@return_as_dict
def find_restriction_sites(sequence: str, enzymes: List[str]) -> Dict[str, Any]:
    """Find restriction enzyme recognition sites in a DNA sequence on both strands.

    Each requested enzyme's recognition pattern (IUPAC degenerate codes
    supported) is matched against both strands. For every occurrence the report
    gives the 1-based position, the strand, and the staggered cut coordinates
    expressed as the number of bases preceding the cut on each strand
    (0 means the cut precedes the first base). Unknown enzyme names are
    reported with the list of supported enzymes.

    Args:
        sequence: DNA sequence; case-insensitive, U is treated as T.
        enzymes: Enzyme names to scan for (e.g. ['EcoRI', 'BamHI']); case is
            ignored.

    Returns:
        Dict with per-enzyme occurrence lists, cut coordinates, overhang class
        and a summary count.
    """
    seq = _clean(sequence)
    if not seq:
        return {"status": "error", "message": "empty sequence after cleaning"}
    if not enzymes:
        return {"status": "error", "message": "no enzymes requested"}
    results: List[Dict[str, Any]] = []
    total_sites = 0
    for name in enzymes:
        key = name.strip().upper().replace(" ", "").replace("-", "")
        entry = ENZYMES.get(key)
        if entry is None:
            results.append(
                {
                    "enzyme": name,
                    "status": "unknown_enzyme",
                    "message": "enzyme not in the curated table",
                    "supported_enzymes": sorted(ENZYMES),
                }
            )
            continue
        occurrences = _find_occurrences(seq, key)
        total_sites += len(occurrences)
        results.append(
            {
                "enzyme": key,
                "status": "success",
                "recognition": entry["recognition"],
                "cut_notation": _cut_notation(entry["recognition"], entry["cut_offset"]),
                "overhang": entry["overhang"],
                "total_sites": len(occurrences),
                "occurrences": occurrences,
            }
        )
    return {
        "status": "success",
        "sequence_length": len(seq),
        "total_sites": total_sites,
        "results": results,
        "coordinate_convention": "cut_top_after/cut_bottom_after = bases preceding the cut on that strand (0-based)",
    }


@mcp.tool
@return_as_dict
def digest_sequence(sequence: str, enzymes: List[str]) -> Dict[str, Any]:
    """Predict the fragment sizes of a restriction digest.

    Collects the top-strand cut position of every recognition site of the
    requested enzymes (both strands scanned), then splits the linear sequence
    at the deduplicated, sorted cut points. Fragment sizes are reported in
    nucleotides in molecule order; fragments migrate in that order on a gel.

    Args:
        sequence: Linear DNA sequence; case-insensitive, U is treated as T.
        enzymes: Enzymes to digest with (e.g. ['EcoRI', 'HindIII']); case is
            ignored.

    Returns:
        Dict with fragment sizes in nt, fragment count, cut positions and the
        enzymes actually used.
    """
    seq = _clean(sequence)
    if not seq:
        return {"status": "error", "message": "empty sequence after cleaning"}
    if not enzymes:
        return {"status": "error", "message": "no enzymes requested"}
    cut_positions: List[int] = []
    enzymes_used: List[str] = []
    unknown: List[str] = []
    for name in enzymes:
        key = name.strip().upper().replace(" ", "").replace("-", "")
        if key not in ENZYMES:
            unknown.append(name)
            continue
        enzymes_used.append(key)
        for occ in _find_occurrences(seq, key):
            cut_positions.append(occ["cut_top_after"])
    cuts = sorted(set(cut_positions))
    fragments: List[int] = []
    previous = 0
    for cut in cuts:
        fragments.append(cut - previous)
        previous = cut
    fragments.append(len(seq) - previous)
    warnings = []
    if unknown:
        warnings.append(f"unknown enzymes skipped: {unknown}")
    if not enzymes_used:
        return {"status": "error", "message": "none of the requested enzymes are supported",
                "unknown_enzymes": unknown, "supported_enzymes": sorted(ENZYMES)}
    warnings.append("sequence assumed linear; circular molecules yield one additional fragment joining the ends")
    return {
        "status": "success",
        "enzymes_used": enzymes_used,
        "unknown_enzymes": unknown,
        "sequence_length_nt": len(seq),
        "cut_positions_top_strand": cuts,
        "total_cuts": len(cuts),
        "fragment_sizes_nt": fragments,
        "fragment_count": len(fragments),
        "largest_fragment_nt": max(fragments),
        "smallest_fragment_nt": min(fragments),
        "size_sum_check": sum(fragments) == len(seq),
        "warnings": warnings,
    }


@mcp.tool
@return_as_dict
def enzyme_info(enzyme: str) -> Dict[str, Any]:
    """Return annotation for a restriction enzyme from the curated table.

    Reports the recognition sequence, top-strand cut position in caret
    notation (e.g. G^AATTC), the overhang class (5', 3' or blunt) with its
    length, palindromy, supplier hint and any methylation notes.

    Args:
        enzyme: Enzyme name (e.g. 'EcoRI', 'HindIII'); case is ignored.

    Returns:
        Dict with recognition sequence, cut position, overhang, supplier hint
        and notes, or the supported enzyme list when the name is unknown.
    """
    key = enzyme.strip().upper().replace(" ", "").replace("-", "")
    entry = ENZYMES.get(key)
    if entry is None:
        return {
            "status": "unknown_enzyme",
            "message": f"enzyme '{enzyme}' not in the curated table",
            "supported_enzymes": sorted(ENZYMES),
        }
    site = entry["recognition"]
    offset = entry["cut_offset"]
    overhang_len = abs(len(site) - 2 * offset)
    return {
        "status": "success",
        "enzyme": key,
        "recognition": site,
        "site_length": len(site),
        "cut_notation": _cut_notation(site, offset),
        "cut_offset": offset,
        "overhang": entry["overhang"],
        "overhang_length_nt": overhang_len,
        "palindromic": _revcomp(site) == site,
        "supplier_hint": entry["supplier_hint"],
        "note": entry.get("note", ""),
    }


print("Starting Restriction Enzyme Mapper MCP server with streamable-http transport...")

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
