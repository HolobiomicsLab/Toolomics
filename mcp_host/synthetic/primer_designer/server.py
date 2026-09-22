#!/usr/bin/env python3

"""
Primer Designer MCP Server

PCR primer pair design around a target region: candidate windows are scored
with Tm, GC, 3'-clamp and homopolymer filters; self- and cross-dimer risks are
quantified by sliding self-complementarity analysis of the 3' ends.

Author: Toolomics - Primer Designer Tool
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
Primer Designer MCP Server provides tools for PCR primer design and QC: primer-pair generation
flanking a target region with Tm/GC/3'-clamp/homopolymer filtering, melting-temperature estimation
under Wallace and salt-adjusted models, hairpin (self-complementarity) risk analysis, and
forward/reverse primer-dimer 3'-end complementarity scoring.
"""

mcp = FastMCP(
    name="Primer Designer MCP",
    instructions=description,
)

COMPLEMENT = {"A": "T", "T": "A", "G": "C", "C": "G", "U": "A", "N": "N"}

TM_MIN, TM_MAX = 58.0, 62.0
GC_MIN, GC_MAX = 40.0, 60.0
LEN_MIN, LEN_MAX = 18, 25


def _clean(sequence: str) -> str:
    """Uppercase, convert U to T, keep A/C/G/T/N only."""
    return "".join(ch for ch in sequence.upper() if ch in COMPLEMENT).replace("U", "T")


def _revcomp(seq: str) -> str:
    """Reverse complement of a DNA string."""
    return "".join(COMPLEMENT.get(ch, "N") for ch in reversed(seq))


def _tm_gc(primer: str) -> float:
    """Empirical GC-content Tm formula (degC), valid for oligos >= 14 nt."""
    n = len(primer)
    gc = primer.count("G") + primer.count("C")
    return 64.9 + 41.0 * (gc - 16.4) / n


def _gc_percent(primer: str) -> float:
    """GC percentage of a primer."""
    return 100.0 * (primer.count("G") + primer.count("C")) / len(primer)


def _longest_homopolymer(primer: str) -> int:
    """Longest single-base run in a primer."""
    best = run = 1
    for i in range(1, len(primer)):
        run = run + 1 if primer[i] == primer[i - 1] else 1
        best = max(best, run)
    return best


def _primer_rejections(primer: str) -> List[str]:
    """Evaluate all design filters for one candidate primer; empty means pass."""
    reasons = []
    if not (LEN_MIN <= len(primer) <= LEN_MAX):
        reasons.append(f"length {len(primer)} outside {LEN_MIN}-{LEN_MAX}")
    tm = _tm_gc(primer)
    if not (TM_MIN <= tm <= TM_MAX):
        reasons.append(f"tm {tm:.1f} degC outside {TM_MIN:.0f}-{TM_MAX:.0f}")
    gc = _gc_percent(primer)
    if not (GC_MIN <= gc <= GC_MAX):
        reasons.append(f"gc {gc:.1f}% outside {GC_MIN:.0f}-{GC_MAX:.0f}%")
    if not any(primer[-k] in "GC" for k in (1, 2, 3, 4, 5)):
        reasons.append("no G/C in the 3'-terminal 5 nt (missing GC clamp)")
    if _longest_homopolymer(primer) >= 4:
        reasons.append(f"homopolymer run >= 4 (max {_longest_homopolymer(primer)})")
    return reasons


@mcp.tool
@return_as_dict
def design_primers(
    sequence: str,
    target_start: int,
    target_end: int,
    product_size_min: int = 300,
    product_size_max: int = 900,
) -> Dict[str, Any]:
    """Design a PCR primer pair flanking a target region of a template.

    The forward primer is placed upstream of the target (its 3' end at or
    before target_start) and the reverse primer binds the reverse strand
    downstream of the target, so the amplicon always contains the full target.
    Candidates of 18-25 nt are filtered on Tm 58-62 degC (GC formula), GC
    40-60%, at least one G/C within the 3'-terminal 5 nt, and no homopolymer
    run of 4 or more. Pairs are ranked by closeness of both Tms to 60 degC,
    Tm balance and product size centrality; the best pair plus up to three
    alternates are returned.

    Args:
        sequence: Template DNA sequence (5'->3'); case-insensitive.
        target_start: 1-based inclusive first nucleotide of the target region.
        target_end: 1-based inclusive last nucleotide of the target region.
        product_size_min: Minimum acceptable amplicon size in bp.
        product_size_max: Maximum acceptable amplicon size in bp.

    Returns:
        Dict with the best primer pair (sequences, positions, Tms, GC),
        alternates, product size, or explicit failure reasons.
    """
    seq = _clean(sequence)
    n = len(seq)
    if n < 60:
        return {"status": "error", "message": f"template too short ({n} nt); at least 60 nt required"}
    if not (1 <= target_start <= target_end <= n):
        return {"status": "error", "message": f"target interval 1..{n} violated by {target_start}-{target_end}"}
    if product_size_min > product_size_max:
        return {"status": "error", "message": "product_size_min exceeds product_size_max"}

    # Forward candidates: 3' end at or before target_start.
    forward = []
    for length in range(LEN_MIN, LEN_MAX + 1):
        lo = max(1, target_start - product_size_max + 1)
        for start in range(lo, target_start - length + 2):
            window = seq[start - 1:start - 1 + length]
            if "N" in window:
                continue
            reasons = _primer_rejections(window)
            if not reasons:
                forward.append({"seq": window, "start": start, "end": start + length - 1, "tm": _tm_gc(window)})

    # Reverse candidates: window start at or after target_end; primer is the
    # reverse complement of the template window.
    reverse = []
    for length in range(LEN_MIN, LEN_MAX + 1):
        hi = min(n - length + 1, target_end + product_size_max)
        for start in range(target_end, hi + 1):
            window = seq[start - 1:start - 1 + length]
            if "N" in window:
                continue
            primer = _revcomp(window)
            reasons = _primer_rejections(primer)
            if not reasons:
                reverse.append({"seq": primer, "bind_start": start, "bind_end": start + length - 1,
                                "tm": _tm_gc(primer)})

    if not forward or not reverse:
        return {
            "status": "no_primers_found",
            "message": "no candidate passed the design filters",
            "failure_reasons": (
                ["no forward primer candidate of 18-25 nt passed filters upstream of the target"]
                if not forward
                else []
            )
            + (
                ["no reverse primer candidate of 18-25 nt passed filters downstream of the target"]
                if not reverse
                else []
            ),
            "filters": {"tm_range_celsius": [TM_MIN, TM_MAX], "gc_percent": [GC_MIN, GC_MAX],
                        "length_nt": [LEN_MIN, LEN_MAX], "gc_clamp": ">=1 G/C in last 5 nt",
                        "max_homopolymer": 3},
        }

    target_mid = (product_size_min + product_size_max) / 2.0
    scored = []
    for fwd in forward:
        for rev in reverse:
            product = rev["bind_end"] - fwd["start"] + 1
            if not (product_size_min <= product <= product_size_max):
                continue
            score = (
                abs(fwd["tm"] - 60.0)
                + abs(rev["tm"] - 60.0)
                + abs(fwd["tm"] - rev["tm"])
                + abs(product - target_mid) / 100.0
            )
            scored.append((score, fwd, rev, product))
    if not scored:
        return {
            "status": "no_primers_found",
            "message": f"no passing pair yields a product of {product_size_min}-{product_size_max} bp",
            "forward_candidates": len(forward),
            "reverse_candidates": len(reverse),
            "hint": "widen product_size_min/product_size_max or relax the Tm window",
        }
    scored.sort(key=lambda t: (t[0], t[1]["start"], t[2]["bind_start"]))
    best_score, fwd, rev, product = scored[0]
    alternates = [
        {
            "forward_primer": f["seq"], "forward_tm": round(f["tm"], 2),
            "reverse_primer": r["seq"], "reverse_tm": round(r["tm"], 2),
            "product_size_bp": p, "pair_score": round(s, 3),
        }
        for s, f, r, p in scored[1:4]
    ]
    return {
        "status": "success",
        "forward_primer": fwd["seq"],
        "forward_position": [fwd["start"], fwd["end"]],
        "forward_tm": round(fwd["tm"], 2),
        "forward_gc_percent": round(_gc_percent(fwd["seq"]), 1),
        "reverse_primer": rev["seq"],
        "reverse_bind_position": [rev["bind_start"], rev["bind_end"]],
        "reverse_tm": round(rev["tm"], 2),
        "reverse_gc_percent": round(_gc_percent(rev["seq"]), 1),
        "product_size_bp": product,
        "product_contains_target": fwd["start"] <= target_start and rev["bind_end"] >= target_end,
        "tm_difference": round(abs(fwd["tm"] - rev["tm"]), 2),
        "pair_score": round(best_score, 3),
        "alternates": alternates,
        "filters": {"tm_range_celsius": [TM_MIN, TM_MAX], "gc_percent": [GC_MIN, GC_MAX],
                    "length_nt": [LEN_MIN, LEN_MAX], "gc_clamp": ">=1 G/C in last 5 nt",
                    "max_homopolymer": 3},
        "units": {"tm": "degrees Celsius", "positions": "1-based inclusive on template strand"},
    }


@mcp.tool
@return_as_dict
def primer_tmelting(sequence: str, na_mm: float = 50.0) -> Dict[str, Any]:
    """Estimate primer melting temperature under two models.

    Computes the Wallace rule (2 degC per A/T, 4 degC per G/C) and the
    salt-adjusted empirical formula
    81.5 + 16.6*log10[Na_M] + 0.41*(%GC) - 675/N, returning both plus a
    recommended value: Wallace for oligos shorter than 14 nt, otherwise the
    midpoint of the two estimates.

    Args:
        sequence: Primer sequence (5'->3'); case-insensitive, U is treated as T.
        na_mm: Sodium concentration in millimolar (mM) for the salt-adjusted
            model; standard PCR buffer is 50 mM.

    Returns:
        Dict with both Tm estimates in degrees Celsius and the recommended Tm.
    """
    primer = _clean(sequence)
    n = len(primer)
    if n == 0:
        return {"status": "error", "message": "empty primer sequence after cleaning"}
    if na_mm <= 0:
        return {"status": "error", "message": "na_mm must be positive (mM)"}
    a = primer.count("A")
    t = primer.count("T")
    g = primer.count("G")
    c = primer.count("C")
    tm_wallace = float(2 * (a + t) + 4 * (g + c))
    gc_percent = 100.0 * (g + c) / n
    tm_salt = 81.5 + 16.6 * math.log10(na_mm / 1000.0) + 0.41 * gc_percent - 675.0 / n
    recommended = tm_wallace if n < 14 else (tm_wallace + tm_salt) / 2.0
    return {
        "status": "success",
        "tm_wallace": round(tm_wallace, 2),
        "tm_salt_adjusted": round(tm_salt, 2),
        "tm_recommended": round(recommended, 2),
        "units": "degrees Celsius",
        "length_nt": n,
        "gc_percent": round(gc_percent, 1),
        "na_conc_mm": na_mm,
        "formulas": {"wallace": "2*(A+T) + 4*(G+C)",
                     "salt_adjusted": "81.5 + 16.6*log10[Na_M] + 0.41*(%GC) - 675/N"},
        "warnings": ["nearest-neighbour models refine these estimates by 1-3 degC for critical assays"]
        if n >= 14
        else ["Wallace rule selected: oligo shorter than 14 nt"],
    }


@mcp.tool
@return_as_dict
def hairpin_check(primer: str) -> Dict[str, Any]:
    """Assess hairpin (self-complementarity) risk of a primer.

    The primer is aligned against its own reverse complement at every offset
    that leaves a loop of at least 3 unpaired bases (no pseudoknots); the
    longest contiguous stem of Watson-Crick pairs is reported together with the
    risk band and whether the stem engages the 3' terminus (which competes
    directly with template annealing during extension).

    Args:
        primer: Primer sequence (5'->3'); case-insensitive.

    Returns:
        Dict with the maximal stem length, its position, 3'-engagement flag and
        a qualitative risk rating.
    """
    p = _clean(primer)
    n = len(p)
    if n < 8:
        return {"status": "error", "message": f"primer too short ({n} nt) for hairpin analysis"}
    rc = _revcomp(p)
    best_stem = 0
    best_offset = None
    best_end = None
    for offset in range(3, n):  # offset doubles as the minimum loop size
        run = best_run = 0
        run_end = -1
        for k in range(offset, n):
            if p[k] == rc[k - offset]:
                run += 1
                if run > best_run:
                    best_run, run_end = run, k
            else:
                run = 0
        if best_run > best_stem:
            best_stem, best_offset, best_end = best_run, offset, run_end
    three_prime_engaged = best_end == n - 1
    if best_stem >= 7:
        risk = "high"
    elif best_stem == 6:
        risk = "moderate"
    elif best_stem in (4, 5):
        risk = "low"
    else:
        risk = "negligible"
    if best_stem >= 6 and three_prime_engaged:
        risk = "high"
    return {
        "status": "success",
        "max_stem_length_nt": best_stem,
        "stem_start_index": (best_end - best_stem + 1) if best_stem else None,
        "loop_size_nt": best_offset if best_stem else None,
        "three_prime_engaged": three_prime_engaged,
        "risk": risk,
        "thresholds": {"high": ">= 6 paired nt (or >= 6 with 3' engagement)",
                       "moderate": "6 paired nt", "low": "4-5 paired nt",
                       "negligible": "<= 3 paired nt"},
        "method": "sliding self-alignment against the reverse complement; loop >= 3 nt; no pseudoknots",
    }


@mcp.tool
@return_as_dict
def primer_dimer_check(forward: str, reverse: str) -> Dict[str, Any]:
    """Score 3'-end complementarity between a forward and a reverse primer.

    The reverse primer is converted to its complement orientation and slid
    across the forward primer at every overlap. The report gives the longest
    contiguous paired stretch anywhere in the alignment and the longest
    stretch anchored at either 3' terminus - the extension-competent
    configuration - with a qualitative dimer risk.

    Args:
        forward: Forward primer sequence (5'->3').
        reverse: Reverse primer sequence (5'->3').

    Returns:
        Dict with maximum and 3'-anchored pairing lengths, which terminus is
        involved, and the dimer risk band.
    """
    f = _clean(forward)
    r = _clean(reverse)
    if not f or not r:
        return {"status": "error", "message": "both primers must be non-empty"}
    rc_rev = _revcomp(r)
    nf, nr = len(f), len(rc_rev)
    max_anywhere = 0
    max_3prime = 0
    site = None
    for offset in range(-(nr - 1), nf):  # rc_rev[j] aligns with f[j + offset]
        run = 0
        j = max(0, -offset)
        while j < nr and j + offset < nf:
            if rc_rev[j] == f[j + offset]:
                run += 1
                involves_f_3p = (j + offset == nf - 1)
                involves_r_3p = (j == 0)  # rc_rev[0] complements the reverse primer 3' end
                if run > max_anywhere:
                    max_anywhere = run
                if (involves_f_3p or involves_r_3p) and run > max_3prime:
                    max_3prime = run
                    site = "forward" if involves_f_3p else "reverse"
            else:
                run = 0
            j += 1
    if max_3prime >= 5:
        risk = "high"
    elif max_3prime >= 3:
        risk = "moderate"
    else:
        risk = "low"
    return {
        "status": "success",
        "max_pairing_nt": max_anywhere,
        "max_three_prime_pairing_nt": max_3prime,
        "three_prime_primer": site,
        "approx_dimer_dg_kcal_per_mol": round(-1.3 * max_3prime, 1) if max_3prime else 0.0,
        "risk": risk,
        "thresholds": {"high": "3'-anchored pairing >= 5 nt",
                       "moderate": "3'-anchored pairing 3-4 nt",
                       "low": "3'-anchored pairing <= 2 nt"},
        "method": "sliding overlap of the reverse-complemented reverse primer against the forward primer",
    }


print("Starting Primer Designer MCP server with streamable-http transport...")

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
