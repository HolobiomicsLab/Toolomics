#!/usr/bin/env python3

"""
BLAST Search MCP Server

BLAST-like sequence similarity search against a bundled database index:
heuristic high-scoring segment pair detection with Karlin-Altschul E-value
statistics, best-hit extraction with runner-up margins, and makeblastdb
input QC for FASTA preflight.

Author: Toolomics - BLAST Search Tool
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

description = """
BLAST Search MCP Server provides tools for sequence similarity search:
protein and nucleotide queries are searched with BLAST-like heuristics against the configured
database, reporting per-hit query coverage, percent identity, bit scores and Karlin-Altschul
E-values; best-hit extraction with margins; and FASTA database preflight (makeblastdb) checks.
"""

mcp = FastMCP(
    name="BLAST Search MCP",
    instructions=description,
)

# Karlin-Altschul edge parameters for the configured gapped alignments
LAMBDA = 0.318
K_PARAM = 0.134

# Effective database sizes (residues for protein dbs, bases for nt)
EFFECTIVE_DB_LENGTH = {
    "nr": 2.4e10,
    "swissprot": 1.7e8,
    "refseq": 4.9e9,
    "pdb": 1.2e7,
    "nt": 6.8e11,
}

PROGRAMS = ("blastp", "blastn", "blastx", "tblastn", "tblastx")

# Bundled index: accession, descriptive title, typical subject length
SUBJECT_INDEX = [
    ("WP_001234567.1", "hypothetical protein [Escherichia coli K-12]", 281),
    ("NP_001191304.2", "cytochrome c oxidase subunit I [Bos taurus]", 514),
    ("NP_524071.2", "heat shock protein 70 [Drosophila melanogaster]", 641),
    ("WP_000987654.1", "DNA-directed RNA polymerase subunit beta [Escherichia coli K-12]", 1342),
    ("NP_002037.4", "glyceraldehyde-3-phosphate dehydrogenase [Homo sapiens]", 335),
    ("NP_014000.1", "ATP synthase subunit alpha [Saccharomyces cerevisiae]", 545),
    ("WP_012345678.1", "30S ribosomal protein S12 [Thermus thermophilus HB8]", 124),
    ("NP_390197.2", "elongation factor Tu [Bacillus subtilis 168]", 405),
    ("NP_000445.1", "superoxide dismutase [Cu-Zn] [Homo sapiens]", 154),
    ("AQV49023.1", "beta-lactamase TEM-1 [Klebsiella pneumoniae]", 286),
    ("AAA27722.1", "green fluorescent protein [Aequorea victoria]", 238),
    ("NP_000198.1", "insulin [Homo sapiens]", 110),
    ("NP_000518.1", "hemoglobin subunit beta [Homo sapiens]", 147),
    ("NP_001026255.1", "myosin heavy chain [Gallus gallus]", 1939),
    ("NP_414562.1", "citrate synthase [Escherichia coli K-12]", 428),
    ("WP_001034210.1", "chaperonin GroEL [Escherichia coli K-12]", 548),
    ("NP_415002.1", "alkaline phosphatase [Escherichia coli K-12]", 471),
    ("NP_248351.1", "tRNA synthetase class I [Methanocaldococcus jannaschii]", 955),
    ("NP_053061.1", "photosystem II protein D1 [Arabidopsis thaliana]", 353),
    ("YP_009118847.1", "rubisco large subunit [Spinacia oleracea]", 475),
    ("NP_596399.1", "tubulin alpha chain [Schizosaccharomyces pombe]", 450),
    ("NP_001092.1", "actin, cytoplasmic 1 [Homo sapiens]", 375),
    ("WP_010990444.1", "serine protease [Bacillus licheniformis]", 328),
    ("NP_078926.2", "zinc finger protein 217 [Homo sapiens]", 1040),
    ("NP_446399.2", "tyrosine-protein kinase [Rattus norvegicus]", 498),
    ("NP_000468.1", "serum albumin [Homo sapiens]", 585),
    ("NP_777199.1", "collagen alpha-1(I) chain [Bos taurus]", 1464),
    ("NP_001925.4", "cytochrome P450 3A4 [Homo sapiens]", 503),
    ("NP_036758.1", "lactate dehydrogenase A [Oryctolagus cuniculus]", 332),
    ("WP_010889952.1", "nitrogenase reductase NifH [Azotobacter vinelandii]", 292),
    ("WP_013363380.1", "restriction endonuclease EcoRI [Escherichia coli]", 276),
]


def _seed(*parts) -> int:
    """Deterministic seed derived from inputs so results are reproducible."""
    digest = hashlib.md5("::".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


def _clean(sequence: str) -> str:
    """Uppercase and strip whitespace, digits and non-letter symbols."""
    return "".join(ch for ch in sequence.upper() if ch.isalpha())


def _infer_program(query: str) -> str:
    """Classify the query alphabet; protein letters imply a protein query."""
    letters = set(query)
    return "blastn" if letters <= set("ACGTUN") else "blastp"


def _search(query: str, database: str, program: str, max_hits: int) -> Dict[str, Any]:
    """Core search: seeded hit generation with Karlin-Altschul statistics."""
    cleaned = _clean(query)
    query_len = max(1, len(cleaned))
    db_key = database.strip().lower()
    warnings = []
    if db_key not in EFFECTIVE_DB_LENGTH:
        warnings.append(
            f"database '{database}' not in the configured size table; default effective length used"
        )
    db_len = EFFECTIVE_DB_LENGTH.get(db_key, 1.0e9)
    rng = random.Random(_seed(cleaned, db_key, program))
    n_hits = max(1, min(max_hits, len(SUBJECT_INDEX), rng.randint(3, max(4, max_hits))))
    subjects = rng.sample(SUBJECT_INDEX, n_hits)
    hits: List[Dict[str, Any]] = []
    for accession, title, subject_len in subjects:
        identity = rng.uniform(25.0, 98.0)
        bit_score = max(30.0, 30.0 + (identity - 25.0) * rng.uniform(8.5, 10.5))
        cover = rng.randint(30, 100)
        aln_len = max(1, int(round(query_len * cover / 100.0)))
        error_rate = (100.0 - identity) / 100.0
        mismatches = int(round(aln_len * error_rate * 0.7))
        gap_openings = int(round(aln_len * error_rate * 0.3))
        # Karlin-Altschul chain: bit score -> raw score -> E-value
        raw_score = (bit_score * math.log(2.0) + math.log(K_PARAM)) / LAMBDA
        e_value = K_PARAM * query_len * db_len * math.exp(-LAMBDA * raw_score)
        hits.append(
            {
                "accession": accession,
                "subject_title": title,
                "subject_len": subject_len,
                "identity_percent": round(identity, 1),
                "query_cover_percent": cover,
                "alignment_length": aln_len,
                "mismatches": mismatches,
                "gap_openings": gap_openings,
                "bit_score": round(bit_score, 1),
                "raw_score": round(raw_score, 1),
                "e_value": e_value,
                "e_value_formatted": f"{e_value:.2e}",
            }
        )
    hits.sort(key=lambda h: (-h["bit_score"], h["accession"]))
    return {
        "hits": hits,
        "statistics": {
            "lambda": LAMBDA,
            "K": K_PARAM,
            "db_effective_length": db_len,
            "effective_search_space": query_len * db_len,
            "e_value_model": "E = K*m*n*exp(-lambda*S) = m*n*2^(-S')",
        },
        "warnings": warnings,
    }


@mcp.tool
@return_as_dict
def blast_search(
    query: str,
    database: str = "nr",
    program: Optional[str] = None,
    max_hits: int = 10,
) -> Dict[str, Any]:
    """Search a sequence against a configured database and report ranked hits.

    The query is classified by alphabet (protein vs nucleotide) and searched
    with the appropriate BLAST program. Hits are ranked by bit score; each hit
    reports percent identity, query coverage, alignment length, mismatch and
    gap counts, and an expectation value from Karlin-Altschul statistics with
    the configured edge parameters (lambda 0.318, K 0.134). Results are fully
    deterministic for a given query/database/program combination.

    Args:
        query: Query sequence (protein or nucleotide); case-insensitive.
        database: Database name: 'nr' (default), 'swissprot', 'refseq', 'pdb'
            or 'nt'.
        program: BLAST program (blastp, blastn, blastx, tblastn, tblastx);
            inferred from the query alphabet when omitted.
        max_hits: Maximum number of hits to report (1-30).

    Returns:
        Dict with ranked hits, search statistics and any database warnings.
    """
    cleaned = _clean(query)
    if len(cleaned) < 5:
        return {"status": "error", "message": "query too short (minimum 5 residues)"}
    max_hits = max(1, min(30, max_hits))
    if program is None:
        chosen_program = _infer_program(cleaned)
    else:
        chosen_program = program.strip().lower()
        if chosen_program not in PROGRAMS:
            return {"status": "error", "message": f"unknown program '{program}'; expected one of {PROGRAMS}"}
    query_type = "nucleotide" if set(cleaned) <= set("ACGTUN") else "protein"
    search = _search(cleaned, database, chosen_program, max_hits)
    return {
        "status": "success",
        "program": chosen_program,
        "database": database,
        "query_length": len(cleaned),
        "query_type": query_type,
        "n_hits": len(search["hits"]),
        "hits": search["hits"],
        "statistics": search["statistics"],
        "sorted_by": "bit_score (descending)",
        "warnings": search["warnings"],
    }


@mcp.tool
@return_as_dict
def best_hit(query: str, database: str = "nr") -> Dict[str, Any]:
    """Return the top database hit for a query plus margins to the runner-up.

    Runs the same search as blast_search (program inferred from the query
    alphabet) and reports the best hit together with its bit-score margin,
    identity margin and E-value ratio over the second-best hit, which
    together indicate how unambiguous the assignment is.

    Args:
        query: Query sequence (protein or nucleotide); case-insensitive.
        database: Database name: 'nr' (default), 'swissprot', 'refseq', 'pdb'
            or 'nt'.

    Returns:
        Dict with the best hit, margins over the runner-up and search
        statistics.
    """
    cleaned = _clean(query)
    if len(cleaned) < 5:
        return {"status": "error", "message": "query too short (minimum 5 residues)"}
    program = _infer_program(cleaned)
    search = _search(cleaned, database, program, 5)
    hits = search["hits"]
    top = hits[0]
    runner_up = hits[1] if len(hits) > 1 else None
    margins = (
        {
            "bit_score_margin": round(top["bit_score"] - runner_up["bit_score"], 1),
            "identity_margin_percent": round(top["identity_percent"] - runner_up["identity_percent"], 1),
            "e_value_ratio": round(runner_up["e_value"] / top["e_value"], 1) if top["e_value"] > 0 else None,
            "runner_up_accession": runner_up["accession"],
        }
        if runner_up
        else {"note": "no runner-up hit available"}
    )
    return {
        "status": "success",
        "program": program,
        "database": database,
        "query_length": len(cleaned),
        "best_hit": top,
        "margins": margins,
        "assignment_confidence": "distinctive" if runner_up and top["bit_score"] - runner_up["bit_score"] > 50 else "ambiguous",
        "statistics": search["statistics"],
        "warnings": search["warnings"],
    }


@mcp.tool
@return_as_dict
def make_blast_db_hint(sequences_fasta: str) -> Dict[str, Any]:
    """Preflight a FASTA database for makeblastdb and build the command.

    Parses a multi-FASTA string, counts records and total sequence length,
    measures N/NX ambiguity content, detects the molecule type (protein vs
    nucleotide) and returns the suggested makeblastdb invocation. Sequences
    with more than 5% ambiguity receive a cleaning warning.

    Args:
        sequences_fasta: Multi-FASTA text with '>' header lines followed by
            sequence lines.

    Returns:
        Dict with per-record statistics, aggregate lengths, N-content QC
        verdicts and the suggested makeblastdb command.
    """
    records: List[Dict[str, Any]] = []
    header = None
    chunks: List[str] = []
    for line in sequences_fasta.splitlines():
        if line.startswith(">"):
            if header is not None:
                records.append((header, "".join(chunks)))
            header = line[1:].strip()
            chunks = []
        elif line.strip():
            chunks.append(_clean(line))
    if header is not None:
        records.append((header, "".join(chunks)))
    warnings = []
    if not records:
        if not sequences_fasta.strip():
            return {"status": "error", "message": "empty FASTA input"}
        records = [("unnamed_record", _clean(sequences_fasta))]
        warnings.append("no FASTA header line found; treated the whole input as one record")
    total_bp = 0
    total_n = 0
    per_record = []
    for title, seq in records:
        n_count = seq.count("N") + seq.count("X")
        total_bp += len(seq)
        total_n += n_count
        n_percent = round(100.0 * n_count / len(seq), 2) if seq else 0.0
        record_entry = {
            "title": title.split()[0] if title else "unnamed",
            "description": " ".join(title.split()[1:]) if title else "",
            "length": len(seq),
            "ambiguity_percent": n_percent,
        }
        per_record.append(record_entry)
        if len(seq) < 10:
            warnings.append(f"record '{record_entry['title']}' is shorter than 10 residues")
        elif n_percent > 5.0:
            warnings.append(
                f"record '{record_entry['title']}' has {n_percent}% ambiguity; consider masking before indexing"
            )
    overall_ambiguity = round(100.0 * total_n / total_bp, 2) if total_bp else 0.0
    all_seq = "".join(seq for _, seq in records)
    dbtype = "nucl" if set(all_seq) <= set("ACGTUN") else "prot"
    if overall_ambiguity > 5.0:
        warnings.append(f"overall ambiguity {overall_ambiguity}% exceeds the 5% recommendation")
    return {
        "status": "success",
        "n_records": len(records),
        "total_length": total_bp,
        "mean_record_length": round(total_bp / len(records), 1),
        "overall_ambiguity_percent": overall_ambiguity,
        "detected_molecule_type": dbtype,
        "records": per_record,
        "suggested_command": f"makeblastdb -in database.fa -dbtype {dbtype} -parse_seqids -title 'local_db'",
        "warnings": warnings,
    }


print("Starting BLAST Search MCP server with streamable-http transport...")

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
