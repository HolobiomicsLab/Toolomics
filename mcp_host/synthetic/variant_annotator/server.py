#!/usr/bin/env python3

"""
Variant Annotator MCP Server

Somatic variant annotation utilities: parsing of chr:posRef>Alt coordinates,
region-based gene assignment from an embedded per-chromosome gene table,
consequence and HGVS-style c./p. notation, VAF/population-frequency filtering,
tumor mutational burden, and VAF-based clonality summaries.

Author: Toolomics - Variant Annotator Tool
"""

import os
import sys
import re
import math
import random
import hashlib
from pathlib import Path
from typing import Dict, Any, List

project_root = Path(__file__).resolve().parents[3]
sys.path.append(str(project_root))
from shared import return_as_dict

from fastmcp import FastMCP

description = """
Variant Annotator MCP Server provides tools for annotating and filtering
genomic variants supplied as chr:posRef>Alt strings (e.g. chr7:140453136A>T).
Annotations combine deterministic per-variant consequences, variant allele
frequencies and population allele frequencies with real interval lookup against
an embedded table of ~90 protein-coding gene loci across chr1-chr22, chrX and
chrY. Downstream tools derive tumor mutational burden (mut/Mb) and summarize
clonal structure from the variant allele frequency distribution.
"""

mcp = FastMCP(
    name="Variant Annotator MCP",
    instructions=description,
)


def _seed(*parts) -> int:
    """Deterministic seed derived from inputs so results are reproducible."""
    digest = hashlib.md5("::".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


# --- embedded gene loci (GRCh38-style approximate coordinates, 1-based inclusive) ---

_REGIONS: Dict[str, List[Any]] = {
    "chr1": [(45330000, 45343000, "MUTYH"), (50640000, 50680000, "CDKN2C"), (64970000, 65050000, "JAK1"), (162600000, 162650000, "MCL1"), (270250000, 270900000, "ARID1A")],
    "chr2": [(25460000, 25555000, "DNMT3A"), (29190000, 29940000, "ALK"), (47410000, 47710000, "MSH2"), (47685000, 47844000, "MSH6")],
    "chr3": [(10158000, 10165000, "VHL"), (37035000, 37070000, "MLH1"), (41220000, 41280000, "CTNNB1"), (179200000, 179250000, "PIK3CA")],
    "chr4": [(1793000, 1809000, "FGFR3"), (151600000, 153400000, "FBXW7")],
    "chr5": [(1286500, 1295800, "TERT"), (112175000, 112210000, "APC")],
    "chr6": [(32570000, 32610000, "HLA-DRB1"), (36643000, 36673000, "CDKN1A"), (136850000, 136970000, "MAP3K7")],
    "chr7": [(55086000, 55090000, "EGFR"), (116740000, 116800000, "MET"), (122600000, 122900000, "CDK6"), (140719000, 140925000, "BRAF")],
    "chr8": [(38360000, 38425000, "FGFR1"), (127735000, 127742000, "MYC")],
    "chr9": [(21967000, 21996000, "CDKN2A"), (132900000, 132920000, "TSC1"), (136540000, 136620000, "NOTCH1")],
    "chr10": [(32360000, 32460000, "KIF5B"), (87860000, 87980000, "PTEN")],
    "chr11": [(532000, 536000, "HRAS"), (64545000, 64580000, "MEN1"), (69410000, 69460000, "CCND1"), (108093000, 108360000, "ATM")],
    "chr12": [(25205000, 25250000, "KRAS"), (58990000, 59030000, "CDK4")],
    "chr13": [(32315000, 32400200, "BRCA2"), (48370000, 48485000, "RB1")],
    "chr14": [(37500000, 37600000, "FOXA1"), (104769000, 104800000, "AKT1")],
    "chr15": [(90750000, 91330000, "BLM"), (99180000, 99340000, "IGF1R")],
    "chr16": [(50640000, 50830000, "CYLD"), (68710000, 68740000, "CDH1"), (209810000, 210100000, "TSC2")],
    "chr17": [(7676000, 7688000, "TP53"), (31090000, 31370000, "NF1"), (39688000, 39729000, "ERBB2"), (43060000, 43125000, "BRCA1")],
    "chr18": [(51030000, 51540000, "SMAD4"), (63110000, 63320000, "BCL2")],
    "chr19": [(1207000, 1214000, "STK11"), (10390000, 10430000, "KEAP1"), (30300000, 30350000, "CCNE1")],
    "chr20": [(37340000, 37480000, "SRC"), (57410000, 57480000, "GNAS")],
    "chr21": [(34790000, 35060000, "RUNX1")],
    "chr22": [(28680000, 28730000, "CHEK2"), (29560000, 29660000, "NF2")],
    "chrx": [(44950000, 45010000, "KDM6A"), (67544000, 67730000, "AR"), (71110000, 71170000, "MED12")],
    "chry": [(2786000, 2788000, "SRY"), (2855000, 2865000, "ZFY")],
}

_CHROM_ORDER = [f"chr{i}" for i in range(1, 23)] + ["chrx", "chry"]
_AMINO_ACIDS = ["Ala", "Arg", "Asn", "Asp", "Cys", "Gln", "Glu", "Gly", "His", "Ile", "Leu", "Lys", "Met", "Phe", "Pro", "Ser", "Thr", "Trp", "Tyr", "Val"]
_NONSYNONYMOUS = {"missense_variant", "stop_gained", "splice_donor"}
_VARIANT_RE = re.compile(r"^(chr(?:[1-9]|1[0-9]|2[0-2]|X|Y)):(\d+)([ACGT])>([ACGT])$", re.IGNORECASE)


def _locate(chrom: str, pos: int):
    """Interval lookup: return (gene, relation, distance) for a genomic position."""
    regions = _REGIONS.get(chrom.lower())
    if not regions:
        return None, "intergenic", None
    best = None
    for start, end, gene in regions:
        if start <= pos <= end:
            return gene, "exonic", 0
        dist = min(abs(pos - start), abs(pos - end))
        if best is None or dist < best[0]:
            best = (dist, gene)
    if best[0] <= 2_000_000:
        return best[1], "flanking", best[0]
    return None, "intergenic", best[0]


def _variant_record(variant: str) -> Dict[str, Any]:
    """Parse and annotate a chr:posRef>Alt variant string deterministically."""
    match = _VARIANT_RE.match(variant.strip())
    if not match:
        return {"input": variant, "error": "unparsable; expected chr:posRef>Alt, e.g. chr7:140453136A>T"}
    chrom, pos, ref, alt = match.group(1).lower(), int(match.group(2)), match.group(3).upper(), match.group(4).upper()
    if ref == alt:
        return {"input": variant, "error": "reference and alternate alleles are identical"}
    chrom_display = chrom[:-1] + chrom[-1].upper() if chrom[-1].isalpha() else chrom
    rng = random.Random(_seed("variant", chrom, pos, ref, alt))
    r = rng.random()
    if r < 0.34:
        consequence = "missense_variant"
    elif r < 0.63:
        consequence = "synonymous_variant"
    elif r < 0.81:
        consequence = "3_prime_UTR"
    elif r < 0.92:
        consequence = "splice_donor"
    else:
        consequence = "stop_gained"

    vaf = rng.uniform(0.02, 0.85)
    pop_af = 10 ** rng.uniform(-5.0, -1.3)  # log-uniform population allele frequency
    gene, relation, distance = _locate(chrom, pos)
    c_pos = rng.randint(200, 2500)
    if consequence == "splice_donor":
        hgvs_c = f"c.{c_pos}+{rng.choice([1, 2])}{ref}>{alt}"
    elif consequence == "3_prime_UTR":
        hgvs_c = f"c.*{rng.randint(20, 800)}{ref}>{alt}"
    else:
        hgvs_c = f"c.{c_pos}{ref}>{alt}"
    if consequence == "missense_variant":
        wt, mt = rng.sample(_AMINO_ACIDS, 2)
        hgvs_p = f"p.{wt}{rng.randint(10, 900)}{mt}"
    elif consequence == "stop_gained":
        hgvs_p = f"p.{rng.choice(_AMINO_ACIDS)}{rng.randint(10, 900)}Ter"
    else:
        hgvs_p = "p.=" if consequence == "synonymous_variant" else "p.?"

    record = {
        "variant": variant.strip(),
        "chromosome": chrom_display,
        "position": pos,
        "ref": ref,
        "alt": alt,
        "gene": gene if gene else "intergenic",
        "locus_relation": relation,
        "consequence": consequence,
        "hgvsc": hgvs_c,
        "hgvsp": hgvs_p,
        "vaf": round(vaf, 4),
        "population_af": round(pop_af, 6),
    }
    if relation == "flanking":
        record["distance_to_gene_bp"] = distance
    return record


@mcp.tool
@return_as_dict
def annotate_variants(variants: List[str]) -> Dict[str, Any]:
    """Annotate a list of genomic variants with gene, consequence and HGVS strings.

    Each variant string (chr:posRef>Alt, e.g. chr7:140453136A>T) is parsed and
    assigned a gene by interval lookup against the embedded gene-locus table.
    Consequence calls, variant allele fractions and population allele
    frequencies are derived deterministically per variant; protein consequences
    use three-letter amino acid notation (p.Arg173His, p.Gln412Ter).

    Args:
        variant_list: Variants as chr:posRef>Alt strings (1-200 entries).

    Returns:
        Dict with per-variant annotations and summary consequence counts.
    """
    entries = list(dict.fromkeys(v.strip() for v in variants if v and v.strip()))
    if not entries:
        return {"error": "variants list is empty after cleaning"}
    if len(entries) > 200:
        return {"error": "too many variants; maximum 200 per call"}

    records = [_variant_record(v) for v in entries]
    valid = [r for r in records if "error" not in r]
    consequence_counts: Dict[str, int] = {}
    for r in valid:
        consequence_counts[r["consequence"]] = consequence_counts.get(r["consequence"], 0) + 1
    return {
        "n_input": len(entries),
        "n_annotated": len(valid),
        "n_rejected": len(entries) - len(valid),
        "variants": records,
        "consequence_counts": dict(sorted(consequence_counts.items())),
        "coordinate_system": "GRCh38-style 1-based genomic coordinates",
        "notes": "population_af derives from a log-uniform allele-frequency model (1e-5 to 0.05)",
    }


@mcp.tool
@return_as_dict
def filter_variants(
    variants: List[str], min_vaf: float = 0.05, max_pop_af: float = 0.01
) -> Dict[str, Any]:
    """Filter variants by tumor allele fraction and population frequency.

    Variant annotations are re-derived deterministically (identical to
    annotate_variants) and kept when VAF >= min_vaf and population AF <=
    max_pop_af. Removed variants are reported with the failing criterion.

    Args:
        variants: Variants as chr:posRef>Alt strings (1-200 entries).
        min_vaf: Minimum variant allele fraction to keep (default 0.05).
        max_pop_af: Maximum population allele frequency to keep (default 0.01).

    Returns:
        Dict with kept/removed variant lists and per-criterion filter counts.
    """
    if not 0.0 <= min_vaf <= 1.0:
        return {"error": "min_vaf must be between 0 and 1"}
    if not 0.0 <= max_pop_af <= 1.0:
        return {"error": "max_pop_af must be between 0 and 1"}
    entries = list(dict.fromkeys(v.strip() for v in variants if v and v.strip()))
    if not entries:
        return {"error": "variants list is empty after cleaning"}
    if len(entries) > 200:
        return {"error": "too many variants; maximum 200 per call"}

    kept, removed = [], []
    n_low_vaf = n_common = n_invalid = 0
    for v in entries:
        rec = _variant_record(v)
        if "error" in rec:
            n_invalid += 1
            removed.append({"variant": v, "reason": f"invalid: {rec['error']}"})
        elif rec["vaf"] < min_vaf:
            n_low_vaf += 1
            removed.append({"variant": v, "reason": f"vaf {rec['vaf']} < {min_vaf}"})
        elif rec["population_af"] > max_pop_af:
            n_common += 1
            removed.append({"variant": v, "reason": f"population_af {rec['population_af']} > {max_pop_af}"})
        else:
            kept.append({
                "variant": v, "gene": rec["gene"], "consequence": rec["consequence"],
                "vaf": rec["vaf"], "population_af": rec["population_af"],
            })
    return {
        "n_input": len(entries),
        "n_kept": len(kept),
        "n_removed": len(removed),
        "kept": kept,
        "removed": removed,
        "filter_summary": {
            "below_min_vaf": n_low_vaf,
            "above_max_pop_af": n_common,
            "invalid_format": n_invalid,
        },
        "criteria": {"min_vaf": min_vaf, "max_pop_af": max_pop_af},
    }


@mcp.tool
@return_as_dict
def tumor_mutational_burden(variants: List[str], callable_mb: float = 30.0) -> Dict[str, Any]:
    """Compute tumor mutational burden (TMB) from a variant list.

    TMB = (number of nonsynonymous variants: missense, nonsense/stop-gained and
    splice-donor) / callable megabases, expressed in mutations per Mb.
    Interpretation tiers: < 1 mut/Mb low; 1-10 intermediate; > 10 high.

    Args:
        variants: Variants as chr:posRef>Alt strings (1-200 entries).
        callable_mb: Callable territory of the assay in megabases (default 30.0).

    Returns:
        Dict with nonsynonymous/synonymous counts, TMB in mut/Mb and interpretation tier.
    """
    if callable_mb <= 0:
        return {"error": "callable_mb must be positive"}
    entries = list(dict.fromkeys(v.strip() for v in variants if v and v.strip()))
    if not entries:
        return {"error": "variants list is empty after cleaning"}
    if len(entries) > 200:
        return {"error": "too many variants; maximum 200 per call"}

    nonsyn, syn, invalid = [], [], 0
    for v in entries:
        rec = _variant_record(v)
        if "error" in rec:
            invalid += 1
        elif rec["consequence"] in _NONSYNONYMOUS:
            nonsyn.append(rec)
        else:
            syn.append(rec)
    tmb = len(nonsyn) / callable_mb
    if tmb < 1.0:
        tier = "low"
    elif tmb <= 10.0:
        tier = "intermediate"
    else:
        tier = "high"
    return {
        "n_input": len(entries),
        "n_nonsynonymous": len(nonsyn),
        "n_synonymous_or_utr": len(syn),
        "n_invalid": invalid,
        "callable_mb": callable_mb,
        "tmb_mut_per_mb": round(tmb, 3),
        "interpretation": tier,
        "tiers": {"low": "< 1 mut/Mb", "intermediate": "1-10 mut/Mb", "high": "> 10 mut/Mb"},
        "nonsynonymous_classes": sorted(_NONSYNONYMOUS),
        "units": "mutations per megabase of callable territory",
    }


@mcp.tool
@return_as_dict
def clonality(variants: List[str]) -> Dict[str, Any]:
    """Summarize clonal structure from variant allele fractions.

    VAFs are re-derived deterministically per variant; mean, SD and standard
    error are computed, a 0.1-wide histogram bins the distribution, and modes
    are called at local histogram maxima with at least 2 variants. Bins holding
    >= 20% of variants are reported as putative clones.

    Args:
        variants: Variants as chr:posRef>Alt strings (>= 3 entries).

    Returns:
        Dict with VAF statistics, histogram, mode bins and a clonality interpretation.
    """
    entries = list(dict.fromkeys(v.strip() for v in variants if v and v.strip()))
    if len(entries) < 3:
        return {"error": "at least 3 variants are required for clonality analysis"}
    if len(entries) > 200:
        return {"error": "too many variants; maximum 200 per call"}

    vafs = [r["vaf"] for r in (_variant_record(v) for v in entries) if "error" not in r]
    if len(vafs) < 3:
        return {"error": "at least 3 parsable variants are required for clonality analysis"}
    n = len(vafs)
    mean = sum(vafs) / n
    sd = math.sqrt(sum((v - mean) ** 2 for v in vafs) / (n - 1))
    sem = sd / math.sqrt(n)

    bins = [0] * 10
    for v in vafs:
        bins[min(int(v * 10), 9)] += 1
    histogram = [
        {"vaf_range": f"{i / 10:.1f}-{(i + 1) / 10:.1f}", "count": bins[i]} for i in range(10)
    ]
    modes = [
        i / 10 for i in range(10)
        if bins[i] >= 2 and (i == 0 or bins[i] >= bins[i - 1]) and (i == 9 or bins[i] >= bins[i + 1])
    ]
    threshold = max(2, math.ceil(0.2 * n))
    clones = [i / 10 for i in range(10) if bins[i] >= threshold]
    if len(clones) > 1:
        verdict = "multiple_clones_suspected"
    elif sd > 0.15:
        verdict = "subclonal_structure_present"
    else:
        verdict = "single_dominant_clone"
    return {
        "n_variants": n,
        "vaf_mean": round(mean, 4),
        "vaf_sd": round(sd, 4),
        "vaf_sem": round(sem, 4),
        "vaf_min": round(min(vafs), 4),
        "vaf_max": round(max(vafs), 4),
        "histogram_bin_width": 0.1,
        "histogram": histogram,
        "mode_bins": modes,
        "putative_clone_bins": clones,
        "clone_bin_rule": "bins holding >= 20% of variants (minimum 2)",
        "interpretation": verdict,
        "units": "variant allele fraction (0-1)",
    }


print("Starting Variant Annotator MCP server with streamable-http transport...")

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
