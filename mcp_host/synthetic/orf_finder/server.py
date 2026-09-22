#!/usr/bin/env python3

"""
ORF Finder MCP Server

Open reading frame discovery in nucleotide sequences: exhaustive six-frame
scanning for start-to-stop ORFs using the standard genetic code, with
coordinate mapping back to the input strand, longest-ORF extraction and
per-frame summary statistics.

Author: Toolomics - ORF Finder Tool
"""

import os
import sys
from pathlib import Path
from typing import Dict, Any, List

project_root = Path(__file__).resolve().parents[3]
sys.path.append(str(project_root))
from shared import return_as_dict

from fastmcp import FastMCP

description = """
ORF Finder MCP Server provides tools for open reading frame (ORF) discovery in nucleotide sequences:
exhaustive six-frame scanning (three forward and three reverse frames) using the standard genetic code,
longest-ORF extraction, and per-frame ORF counts. Coordinates are reported on the original input strand.
"""

mcp = FastMCP(
    name="ORF Finder MCP",
    instructions=description,
)

# --- Standard genetic code (NCBI translation table 1, DNA codons) ---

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

COMPLEMENT = {
    "A": "T", "T": "A", "G": "C", "C": "G", "U": "A",
    "R": "Y", "Y": "R", "S": "S", "W": "W", "K": "M", "M": "K",
    "B": "V", "V": "B", "D": "H", "H": "D", "N": "N",
}


def _clean(sequence: str) -> str:
    """Uppercase, convert U to T, and keep nucleotide letters only."""
    return "".join(ch for ch in sequence.upper() if ch.isalpha()).replace("U", "T")


def _revcomp(seq: str) -> str:
    """Reverse complement using the IUPAC table; unknowns become N."""
    return "".join(COMPLEMENT.get(ch, "N") for ch in reversed(seq))


def _scan_strand(seq: str, strand: str, starts: List[str], min_aa: int, include_partial: bool) -> List[Dict[str, Any]]:
    """Scan one strand (seq already oriented 5'->3') across its three frames."""
    orfs: List[Dict[str, Any]] = []
    n = len(seq)
    for offset in range(3):
        frame = f"{strand}{offset + 1}"
        for i in range(offset, n - 2, 3):
            if seq[i:i + 3] not in starts:
                continue
            residues: List[str] = []
            j = i
            stopped = False
            while j + 3 <= n:
                aa = CODON_TABLE.get(seq[j:j + 3], "X")
                if aa == "*":
                    stopped = True
                    break
                residues.append(aa)
                j += 3
            protein = "".join(residues)
            if len(protein) < min_aa:
                continue
            if not stopped and not include_partial:
                continue
            length_nt = (j + 3 - i) if stopped else len(protein) * 3
            if strand == "+":
                start_nt, end_nt = i + 1, i + length_nt
            else:
                # seq is the reverse complement: map rc coordinates back to the
                # forward strand (1-based, start_nt <= end_nt).
                start_nt, end_nt = n - (i + length_nt) + 1, n - i
            orfs.append(
                {
                    "frame": frame,
                    "strand": strand,
                    "start_nt": start_nt,
                    "end_nt": end_nt,
                    "length_nt": length_nt,
                    "protein_length_aa": len(protein),
                    "protein": protein,
                    "contains_stop_codon": stopped,
                    "start_codon": seq[i:i + 3],
                }
            )
    return orfs


def _find_all(sequence: str, min_aa: int, starts: List[str], include_partial: bool) -> List[Dict[str, Any]]:
    """Run the scanner on both strands of a cleaned sequence."""
    fwd = _clean(sequence)
    orfs = _scan_strand(fwd, "+", starts, min_aa, include_partial)
    orfs.extend(_scan_strand(_revcomp(fwd), "-", starts, min_aa, include_partial))
    return sorted(orfs, key=lambda o: (o["start_nt"], o["strand"], -o["length_nt"]))


@mcp.tool
@return_as_dict
def find_orfs(
    sequence: str,
    min_aa: int = 30,
    start_codons: str = "ATG",
    include_partial: bool = False,
) -> Dict[str, Any]:
    """Find all open reading frames in a nucleotide sequence across six frames.

    Both strands are scanned in all three frames. An ORF begins at any start
    codon (ATG by default; alternative starts such as GTG or TTG can be given as
    a comma-separated list) and extends to the first in-frame stop codon
    (TAA/TAG/TGA) using the standard genetic code. Coordinates are 1-based on
    the input (forward) strand, with the reading frame labelled +1..+3 or
    -1..-3. Nested ORFs (internal start codons) are reported independently.

    Args:
        sequence: DNA sequence; case-insensitive, U is treated as T,
            whitespace/digits/gaps are ignored.
        min_aa: Minimum protein length in amino acids for an ORF to be reported.
        start_codons: Comma-separated start codons (e.g. 'ATG' or 'ATG,GTG,TTG').
        include_partial: If True, also report ORFs running off the sequence end
            without an in-frame stop codon.

    Returns:
        Dict with all ORFs found, per-frame counts, and the parameters used.
    """
    starts = [c.strip().upper().replace("U", "T") for c in start_codons.split(",") if len(c.strip()) == 3]
    if not starts:
        return {"status": "error", "message": "no valid 3-nt start codons supplied"}
    orfs = _find_all(sequence, min_aa, starts, include_partial)
    frame_summary = {f"{s}{k}": 0 for s in ("+", "-") for k in (1, 2, 3)}
    for orf in orfs:
        frame_summary[orf["frame"]] += 1
    warnings = []
    if "N" in _clean(sequence):
        warnings.append("ambiguous bases present; codons containing N translate as X")
    if not include_partial:
        warnings.append("ORFs lacking an in-frame stop codon were skipped (set include_partial=True to include)")
    return {
        "status": "success",
        "sequence_length": len(_clean(sequence)),
        "parameters": {"min_aa": min_aa, "start_codons": starts, "include_partial": include_partial},
        "total_orfs": len(orfs),
        "frame_summary": frame_summary,
        "orfs": orfs,
        "genetic_code": "NCBI translation table 1 (standard)",
        "warnings": warnings,
    }


@mcp.tool
@return_as_dict
def longest_orf(sequence: str) -> Dict[str, Any]:
    """Return the longest open reading frame found on either strand.

    Runs the same six-frame scan as find_orfs (min_aa=30, ATG starts, complete
    ORFs only) and returns the single longest ORF by nucleotide length, with its
    protein product, frame and coordinates. Ties are broken by earliest start.

    Args:
        sequence: DNA sequence; case-insensitive, U is treated as T.

    Returns:
        Dict with the longest ORF details and the total number of ORFs scanned.
    """
    orfs = _find_all(sequence, 30, ["ATG"], False)
    if not orfs:
        return {
            "status": "no_orfs_found",
            "message": "no ORF of at least 30 aa with ATG start and in-frame stop codon",
            "hint": "lower min_aa or set include_partial=True in find_orfs",
        }
    best = max(orfs, key=lambda o: (o["length_nt"], -o["start_nt"]))
    return {
        "status": "success",
        "longest_orf": best,
        "length_nt": best["length_nt"],
        "protein_length_aa": best["protein_length_aa"],
        "total_orfs_scanned": len(orfs),
        "genetic_code": "NCBI translation table 1 (standard)",
    }


@mcp.tool
@return_as_dict
def count_orfs(sequence: str) -> Dict[str, Any]:
    """Count open reading frames per reading frame across all six frames.

    Convenience summary over the six-frame scan (ATG starts, minimum 30 amino
    acids, complete ORFs only): ORF counts for each of frames +1..+3 and
    -1..-3, the total count, and total coding nucleotides covered.

    Args:
        sequence: DNA sequence; case-insensitive, U is treated as T.

    Returns:
        Dict with per-frame ORF counts, total ORFs and coding statistics.
    """
    orfs = _find_all(sequence, 30, ["ATG"], False)
    counts = {f"{s}{k}": 0 for s in ("+", "-") for k in (1, 2, 3)}
    for orf in orfs:
        counts[orf["frame"]] += 1
    return {
        "status": "success",
        "frame_counts": counts,
        "total_orfs": len(orfs),
        "total_coding_nt": sum(o["length_nt"] for o in orfs),
        "sequence_length": len(_clean(sequence)),
        "parameters": {"min_aa": 30, "start_codons": ["ATG"], "complete_only": True},
        "genetic_code": "NCBI translation table 1 (standard)",
    }


print("Starting ORF Finder MCP server with streamable-http transport...")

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
