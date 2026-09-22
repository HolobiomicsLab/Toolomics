#!/usr/bin/env python3

"""
Sequence Utilities MCP Server

Nucleotide sequence quality control and characterisation: GC content with full
IUPAC ambiguity handling, reverse complementation for DNA and RNA, primer
melting-temperature estimation under three established models, and sequence
sanitising with a complete change report.

Author: Toolomics - Sequence Utilities Tool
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
Sequence Utilities MCP Server provides tools for nucleotide-sequence quality control and characterisation:
GC-content quantification with IUPAC ambiguity handling, reverse complementation of DNA and RNA,
multi-model melting-temperature estimation (Wallace, GC-percentage and salt-adjusted), and sequence
sanitising with per-character-class change reporting.
"""

mcp = FastMCP(
    name="Sequence Utilities MCP",
    instructions=description,
)

# --- IUPAC nucleotide code tables (single-letter codes, upper case) ---

IUPAC_CODES = "ACGTURYSWKMBDHVN"
AMBIGUOUS_CODES = "RYSWKMBDHVN"

DNA_COMPLEMENT = {
    "A": "T", "T": "A", "G": "C", "C": "G", "U": "A",
    "R": "Y", "Y": "R", "S": "S", "W": "W", "K": "M", "M": "K",
    "B": "V", "V": "B", "D": "H", "H": "D", "N": "N",
}

RNA_COMPLEMENT = {
    "A": "U", "U": "A", "G": "C", "C": "G", "T": "A",
    "R": "Y", "Y": "R", "S": "S", "W": "W", "K": "M", "M": "K",
    "B": "V", "V": "B", "D": "H", "H": "D", "N": "N",
}


def _clean(sequence: str) -> str:
    """Uppercase a sequence and drop whitespace, digits and non-letter symbols."""
    return "".join(ch for ch in sequence.upper() if ch.isalpha())


@mcp.tool
@return_as_dict
def gc_content(sequence: str, strict: bool = False) -> Dict[str, Any]:
    """Compute the GC content of a nucleotide sequence with IUPAC ambiguity support.

    GC content is reported as the percentage of unambiguous bases (A, C, G, T or
    U) that are G or C. Ambiguous IUPAC codes (R, Y, S, W, K, M, B, D, H, V, N)
    are tallied separately and excluded from the denominator. When `strict` is
    set, any ambiguous or invalid character aborts the computation instead.

    Args:
        sequence: DNA or RNA sequence; case-insensitive, whitespace/digits/gap
            characters are ignored before counting.
        strict: If True, reject sequences containing ambiguous IUPAC codes or
            invalid characters rather than excluding them from the denominator.

    Returns:
        Dict with gc_content (percent, 2 dp), sequence length, per-base counts,
        ambiguity statistics and invalid-character report.
    """
    seq = _clean(sequence)
    if not seq:
        return {"status": "error", "message": "empty sequence after cleaning"}
    counts = {b: seq.count(b) for b in "ACGTU"}
    ambiguous = {code: seq.count(code) for code in AMBIGUOUS_CODES if seq.count(code)}
    invalid = sorted(ch for ch in set(seq) if ch not in IUPAC_CODES)
    if strict and (ambiguous or invalid):
        return {
            "status": "error",
            "message": "strict mode: ambiguous IUPAC codes or invalid characters present",
            "ambiguous_codes": ambiguous,
            "invalid_characters": invalid,
        }
    denominator = sum(counts.values())
    gc_count = counts["G"] + counts["C"]
    percent = round(100.0 * gc_count / denominator, 2) if denominator else 0.0
    warnings = []
    if ambiguous:
        warnings.append(
            f"{sum(ambiguous.values())} ambiguous IUPAC bases excluded from the denominator"
        )
    if invalid:
        warnings.append(f"invalid characters ignored for GC counting: {invalid}")
    return {
        "status": "success",
        "gc_content": percent,
        "units": "percent",
        "length": len(seq),
        "base_counts": counts,
        "gc_count": gc_count,
        "at_count": counts["A"] + counts["T"] + counts["U"],
        "denominator": denominator,
        "denominator_note": "unambiguous A/C/G/T/U bases only",
        "ambiguous_codes": ambiguous,
        "invalid_characters": invalid,
        "warnings": warnings,
    }


@mcp.tool
@return_as_dict
def reverse_complement(sequence: str) -> Dict[str, Any]:
    """Return the reverse complement of a DNA or RNA sequence.

    The molecule type is auto-detected: a sequence containing U (and no T) is
    treated as RNA and complemented in the RNA alphabet (A<->U, G<->C);
    otherwise DNA rules apply (A<->T, G<->C). The full IUPAC ambiguity table is
    honoured, so codes such as R<->Y, S<->S and N<->N complement correctly.
    Characters outside the IUPAC nucleotide alphabet are carried through
    unchanged and reported.

    Args:
        sequence: DNA or RNA sequence; case-insensitive, whitespace/digits/gap
            characters are ignored.

    Returns:
        Dict with the reverse-complemented sequence, detected molecule type,
        strand length and any non-IUPAC characters encountered.
    """
    seq = _clean(sequence)
    if not seq:
        return {"status": "error", "message": "empty sequence after cleaning"}
    is_rna = "U" in seq and "T" not in seq
    table = RNA_COMPLEMENT if is_rna else DNA_COMPLEMENT
    unknown = sorted(ch for ch in set(seq) if ch not in table)
    revcomp = "".join(table.get(ch, ch) for ch in reversed(seq))
    warnings = []
    if "U" in seq and "T" in seq:
        warnings.append("sequence mixes T and U; DNA complementation rules applied")
    if unknown:
        warnings.append(f"non-IUPAC characters passed through unmodified: {unknown}")
    return {
        "status": "success",
        "sequence": seq,
        "reverse_complement": revcomp,
        "molecule_type": "RNA" if is_rna else "DNA",
        "length": len(seq),
        "alphabet": "IUPAC nucleotide",
        "unknown_characters": unknown,
        "warnings": warnings,
    }


@mcp.tool
@return_as_dict
def melting_temperature(sequence: str, na_conc_mm: float = 50.0, method: str = "gc") -> Dict[str, Any]:
    """Estimate the duplex melting temperature (Tm) of a short nucleotide sequence.

    Three models are computed: the Wallace rule (2 degC per A/T pair and 4 degC
    per G/C pair, appropriate below 14 nt), the empirical GC formula
    64.9 + 41*(G+C-16.4)/N, and the salt-adjusted formula
    81.5 + 16.6*log10[Na] + 0.41*(%GC) - 675/N. The primary Tm follows `method`,
    except that the Wallace rule always takes precedence for sequences shorter
    than 14 nt.

    Args:
        sequence: DNA sequence; case-insensitive, whitespace/digits/gap
            characters are ignored. U is counted as T.
        na_conc_mm: Monovalent sodium concentration in millimolar (mM) used by
            the salt-adjusted model. Typical PCR buffer: 50 mM.
        method: Primary model selection: 'wallace', 'gc' or 'salt'.

    Returns:
        Dict with all three Tm estimates in degrees Celsius (2 dp), the chosen
        primary Tm, base composition and model applicability warnings.
    """
    if method not in ("wallace", "gc", "salt"):
        return {
            "status": "error",
            "message": f"unknown method '{method}'; expected one of wallace, gc, salt",
        }
    seq = _clean(sequence)
    a = seq.count("A")
    t = seq.count("T") + seq.count("U")
    g = seq.count("G")
    c = seq.count("C")
    n = a + t + g + c
    if n == 0:
        return {"status": "error", "message": "no unambiguous A/C/G/T/U bases in sequence"}
    if na_conc_mm <= 0:
        return {"status": "error", "message": "na_conc_mm must be positive (mM)"}
    tm_wallace = float(2 * (a + t) + 4 * (g + c))
    tm_gc = 64.9 + 41.0 * (g + c - 16.4) / n
    tm_salt = (
        81.5
        + 16.6 * math.log10(na_conc_mm / 1000.0)
        + 0.41 * (100.0 * (g + c) / n)
        - 675.0 / n
    )
    if n < 14:
        chosen_model = "wallace"
        chosen = tm_wallace
    else:
        chosen_model = method
        chosen = {"wallace": tm_wallace, "gc": tm_gc, "salt": tm_salt}[method]
    warnings = []
    if n < 14:
        warnings.append("sequence under 14 nt: Wallace rule used; longer oligos need nearest-neighbour models")
    else:
        warnings.append("Wallace rule shown for reference only; unreliable above 14 nt")
    if n > 60:
        warnings.append("formulas calibrated for oligos up to ~60 nt; long products melt above the estimate")
    return {
        "status": "success",
        "tm": round(chosen, 2),
        "units": "degrees Celsius",
        "chosen_model": chosen_model,
        "tm_wallace": round(tm_wallace, 2),
        "tm_gc_formula": round(tm_gc, 2),
        "tm_salt_adjusted": round(tm_salt, 2),
        "formulas": {
            "wallace": "2*(A+T) + 4*(G+C)",
            "gc": "64.9 + 41*(G+C-16.4)/N",
            "salt": "81.5 + 16.6*log10[Na_M] + 0.41*(%GC) - 675/N",
        },
        "na_conc_mm": na_conc_mm,
        "length_nt": n,
        "base_counts": {"A": a, "T": t, "G": g, "C": c},
        "gc_percent": round(100.0 * (g + c) / n, 2),
        "warnings": warnings,
    }


@mcp.tool
@return_as_dict
def sanitize_sequence(sequence: str) -> Dict[str, Any]:
    """Normalise a raw nucleotide sequence and report every change applied.

    Applies, in order: uppercasing, removal of all whitespace (spaces, tabs,
    newlines, pasted line numbers), removal of digits, removal of gap characters
    ('-', '.', '*', '_') and of any other non-alphabetic symbol. The report
    lists per-class removal counts and flags residual characters outside the
    IUPAC nucleotide alphabet.

    Args:
        sequence: Raw sequence text as pasted from a browser, editor or
            GenBank-style listing.

    Returns:
        Dict with the sanitized sequence, lengths before/after, per-class
        removal counts, and invalid residual characters.
    """
    removed = {"whitespace": 0, "digits": 0, "gap_characters": 0, "other_symbols": 0}
    kept: List[str] = []
    for ch in sequence:
        if ch.isspace():
            removed["whitespace"] += 1
        elif ch.isdigit():
            removed["digits"] += 1
        elif ch in "-.*_":
            removed["gap_characters"] += 1
        elif ch.isalpha():
            kept.append(ch.upper())
        else:
            removed["other_symbols"] += 1
    cleaned = "".join(kept)
    invalid = sorted(ch for ch in set(cleaned) if ch not in IUPAC_CODES)
    ambiguous = sorted(ch for ch in set(cleaned) if ch in AMBIGUOUS_CODES)
    warnings = []
    if invalid:
        warnings.append(f"residual non-IUPAC characters kept for inspection: {invalid}")
    if "U" in cleaned and "T" in cleaned:
        warnings.append("sequence mixes T and U; confirm molecule type before downstream analysis")
    return {
        "status": "success",
        "sanitized_sequence": cleaned,
        "original_length": len(sequence),
        "sanitized_length": len(cleaned),
        "total_removed": sum(removed.values()),
        "removed_counts": removed,
        "invalid_characters": invalid,
        "ambiguous_codes_present": ambiguous,
        "warnings": warnings,
    }


print("Starting Sequence Utilities MCP server with streamable-http transport...")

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
