#!/usr/bin/env python3

"""
Protein Translator MCP Server

Nucleotide-to-protein translation and back: codon translation under the standard
and vertebrate mitochondrial genetic codes, deterministic back-translation with
organism codon preferences, monoisotopic molecular weights, and isoelectric
point estimation by bisection over the Henderson-Hasselbalch charge model.

Author: Toolomics - Protein Translator Tool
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
Protein Translator MCP Server provides tools for nucleotide-protein sequence conversion:
DNA translation under the standard (NCBI table 1) and vertebrate mitochondrial (table 2) genetic codes,
organism-aware back-translation using codon-preference tables for E. coli, human and yeast,
monoisotopic protein molecular weights, and isoelectric point estimation from a curated pKa set.
"""

mcp = FastMCP(
    name="Protein Translator MCP",
    instructions=description,
)

# --- Genetic code tables (DNA codons) ---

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

MITOCHONDRIAL_TABLE = dict(CODON_TABLE)
MITOCHONDRIAL_TABLE.update({"TGA": "W", "AGA": "*", "AGG": "*", "ATA": "M"})

TRANSLATION_TABLES: Dict[int, Dict[str, str]] = {
    1: CODON_TABLE,
    2: MITOCHONDRIAL_TABLE,
}

# --- Organism codon preference (preferred codon per amino acid) ---

PREFERRED_CODONS = {
    "e_coli": "A>GCG R>CGT N>AAC D>GAT C>TGC Q>CAG E>GAA G>GGC H>CAC I>ATC "
              "L>CTG K>AAA M>ATG F>TTC P>CCG S>AGC T>ACC W>TGG Y>TTC V>GTG X>NNN *>TAA",
    "human": "A>GCC R>CGG N>AAC D>GAC C>TGC Q>CAG E>GAG G>GGC H>CAC I>ATC "
             "L>CTG K>AAG M>ATG F>TTC P>CCC S>AGC T>ACC W>TGG Y>TAC V>GTG X>NNN *>TGA",
    "yeast": "A>GCT R>AGA N>AAT D>GAT C>TGT Q>CAA E>GAA G>GGT H>CAC I>ATT "
             "L>TTG K>AAA M>ATG F>TTT P>CCT S>TCT T>ACT W>TGG Y>TAT V>GTT X>NNN *>TAA",
}

ORGANISM_ALIASES = {
    "e_coli": "e_coli", "e. coli": "e_coli", "escherichia_coli": "e_coli",
    "human": "human", "h_sapiens": "human", "homo_sapiens": "human",
    "yeast": "yeast", "s_cerevisiae": "yeast", "saccharomyces_cerevisiae": "yeast",
}

# --- Free amino-acid monoisotopic masses (daltons) ---

FREE_AA_MASS: Dict[str, float] = {
    "G": 75.03203, "A": 89.04768, "S": 105.04259, "P": 115.06333,
    "V": 117.07898, "T": 119.05824, "C": 121.01975, "L": 131.09463,
    "I": 131.09463, "N": 132.05349, "D": 133.03751, "Q": 146.06914,
    "K": 146.10553, "E": 147.05316, "M": 149.05105, "H": 155.06948,
    "F": 165.07898, "R": 174.11167, "Y": 181.07389, "W": 204.08988,
    "U": 168.96342,  # selenocysteine
    "X": 128.06000,  # average over the 20 standard residues
}

WATER_LOSS_PER_BOND = 18.015  # daltons, one water eliminated per peptide bond

# --- Ionisable group pKa values (EMBOSS/ExPASy-style compilation) ---

PKA_TABLE = {
    "n_terminus": 9.69,
    "c_terminus": 2.34,
    "D": 3.65, "E": 4.25, "C": 8.18, "Y": 10.07,
    "H": 6.00, "K": 10.53, "R": 12.48,
}


def _clean_dna(sequence: str) -> str:
    """Uppercase, convert U to T, and keep nucleotide letters only."""
    return "".join(ch for ch in sequence.upper() if ch.isalpha()).replace("U", "T")



def _resolve_organism(organism: str) -> str:
    """Normalise an organism name to a supported preference-table key."""
    key = organism.strip().lower().replace(" ", "_")
    return ORGANISM_ALIASES.get(key, "")


def _parse_preferences(spec: str) -> Dict[str, str]:
    """Parse 'A>GCG R>CGT ...' pair lists into a residue->codon mapping."""
    return {pair.split(">")[0]: pair.split(">")[1] for pair in spec.split()}


PREFERENCE_MAPS = {name: _parse_preferences(spec) for name, spec in PREFERRED_CODONS.items()}


@mcp.tool
@return_as_dict
def translate(sequence: str, frame: int = 1, table_id: int = 1) -> Dict[str, Any]:
    """Translate a DNA sequence into a protein sequence.

    Codons are read in the requested forward frame (1, 2 or 3) and translated
    with the selected genetic code: table 1 is the standard code, table 2 the
    vertebrate mitochondrial code (UGA->W, AUA->M, AGA/AGG->stop). Stop codons
    are rendered as '*'; codons containing ambiguous bases translate as 'X'. A
    trailing partial codon is ignored with a warning.

    Args:
        sequence: DNA sequence; case-insensitive, U is treated as T,
            whitespace/digits/gaps are ignored.
        frame: Reading frame offset, 1, 2 or 3.
        table_id: NCBI genetic code table id, 1 (standard) or 2 (vertebrate
            mitochondrial).

    Returns:
        Dict with the translated protein, codon counts, stop codons and
        ambiguity warnings.
    """
    if table_id not in TRANSLATION_TABLES:
        return {"status": "error", "message": f"unsupported table_id {table_id}; expected 1 or 2"}
    if frame not in (1, 2, 3):
        return {"status": "error", "message": f"frame must be 1, 2 or 3; got {frame}"}
    table = TRANSLATION_TABLES[table_id]
    seq = _clean_dna(sequence)
    offset = frame - 1
    protein_chars: List[str] = []
    stop_codons = 0
    ambiguous = 0
    for i in range(offset, len(seq) - 2, 3):
        aa = table.get(seq[i:i + 3], "X")
        if aa == "*":
            stop_codons += 1
        if aa == "X":
            ambiguous += 1
        protein_chars.append(aa)
    protein = "".join(protein_chars)
    remainder = (len(seq) - offset) % 3
    warnings = []
    if remainder:
        warnings.append(f"3'-terminal partial codon ({remainder} nt) ignored")
    if ambiguous:
        warnings.append(f"{ambiguous} codon(s) with ambiguous bases translated as X")
    return {
        "status": "success",
        "protein": protein,
        "frame": frame,
        "table_id": table_id,
        "table_name": "standard" if table_id == 1 else "vertebrate mitochondrial",
        "n_codons": len(protein_chars),
        "stop_codons": stop_codons,
        "ambiguous_codons": ambiguous,
        "input_length_nt": len(seq),
        "partial_three_prime_codon": bool(remainder),
        "warnings": warnings,
    }


@mcp.tool
@return_as_dict
def back_translate(protein: str, organism: str = "e_coli") -> Dict[str, Any]:
    """Back-translate a protein sequence to DNA using organism codon preferences.

    Protein sequences cannot be uniquely reverse-translated (most amino acids
    are encoded by several synonymous codons). This tool resolves the
    degeneracy deterministically by choosing each organism's most preferred
    (highest-frequency) codon from curated preference tables for E. coli,
    human and yeast. Ambiguity codes are resolved as B->N, Z->Q, J->L and
    X->NNN; '*' yields the organism's preferred stop codon.

    Args:
        protein: Protein sequence in one-letter code; case-insensitive,
            whitespace/digits/gaps are ignored.
        organism: One of 'e_coli', 'human', 'yeast' (aliases accepted).

    Returns:
        Dict with the back-translated DNA and RNA coding sequences, the
        preference table used and any ambiguity resolutions performed.
    """
    key = _resolve_organism(organism)
    if not key:
        return {
            "status": "error",
            "message": f"unsupported organism '{organism}'; supported: e_coli, human, yeast",
        }
    residues = [ch for ch in protein.upper() if ch.isalpha() or ch == "*"]
    resolutions: Dict[str, int] = {}
    lookup = {"B": "N", "Z": "Q", "J": "L"}
    codons: List[str] = []
    for ch in residues:
        aa = lookup.get(ch, ch)
        if ch in lookup:
            resolutions[f"{ch}->{aa}"] = resolutions.get(f"{ch}->{aa}", 0) + 1
        if aa not in PREFERENCE_MAPS[key]:
            codons.append("NNN")
            resolutions["unknown->NNN"] = resolutions.get("unknown->NNN", 0) + 1
        else:
            codons.append(PREFERENCE_MAPS[key][aa])
    dna = "".join(codons)
    rna = dna.replace("T", "U")
    warnings = []
    if resolutions:
        warnings.append(f"ambiguous residues resolved: {resolutions}")
    warnings.append("codon choice is deterministic (most preferred per residue); synonymous variants are not enumerated")
    return {
        "status": "success",
        "organism": key,
        "dna": dna,
        "rna": rna,
        "protein_length": len(residues),
        "codon_count": len(codons),
        "preference_note": "most preferred codon per amino acid for the selected organism",
        "ambiguity_resolutions": resolutions,
        "warnings": warnings,
    }


@mcp.tool
@return_as_dict
def protein_molecular_weight(protein: str) -> Dict[str, Any]:
    """Compute the monoisotopic molecular weight of a protein sequence.

    Sums the free monoisotopic masses of the constituent amino acids and
    subtracts one water (18.015 Da) per peptide bond. The average residue mass
    is used for unknown (X) residues and the selenocysteine mass for U. A
    terminal stop symbol '*' is ignored.

    Args:
        protein: Protein sequence in one-letter code; case-insensitive,
            whitespace/digits/gaps are ignored.

    Returns:
        Dict with the molecular weight in daltons, residue and bond counts,
        and composition warnings.
    """
    residues = [ch for ch in protein.upper() if ch.isalpha()]
    if not residues:
        return {"status": "error", "message": "empty protein sequence after cleaning"}
    n_stops = residues.count("*")
    residues = [ch for ch in residues if ch != "*"]
    if not residues:
        return {"status": "error", "message": "sequence contains no amino-acid residues"}
    unknown = sorted({ch for ch in residues if ch not in FREE_AA_MASS})
    total = sum(FREE_AA_MASS.get(ch, FREE_AA_MASS["X"]) for ch in residues)
    bonds = len(residues) - 1
    weight = total - WATER_LOSS_PER_BOND * bonds
    warnings = []
    if n_stops:
        warnings.append(f"{n_stops} terminal stop symbol(s) '*' ignored")
    if unknown:
        warnings.append(f"unknown residue symbols scored with the average residue mass (X): {unknown}")
    return {
        "status": "success",
        "molecular_weight": round(weight, 2),
        "units": "daltons",
        "method": "sum of free monoisotopic residue masses minus 18.015 Da per peptide bond",
        "residues": len(residues),
        "peptide_bonds": bonds,
        "unknown_residues": unknown,
        "warnings": warnings,
    }


@mcp.tool
@return_as_dict
def isoelectric_point(protein: str) -> Dict[str, Any]:
    """Estimate the isoelectric point (pI) of a protein sequence.

    The net charge is modelled with the Henderson-Hasselbalch equation over the
    N-terminus (pKa 9.69), C-terminus (pKa 2.34) and the ionisable side chains
    (D 3.65, E 4.25, C 8.18, Y 10.07, H 6.00, K 10.53, R 12.48). The pI is the
    pH where the net charge crosses zero, located by bisection over pH 0-14.

    Args:
        protein: Protein sequence in one-letter code; case-insensitive,
            whitespace/digits/gaps are ignored.

    Returns:
        Dict with the pI, the residual net charge at the pI, charged-residue
        composition and the pKa set used.
    """
    residues = [ch for ch in protein.upper() if ch.isalpha() and ch != "*"]
    if not residues:
        return {"status": "error", "message": "empty protein sequence after cleaning"}

    def net_charge(ph: float) -> float:
        charge = 1.0 / (1.0 + 10.0 ** (ph - PKA_TABLE["n_terminus"]))
        charge -= 1.0 / (1.0 + 10.0 ** (PKA_TABLE["c_terminus"] - ph))
        for aa in residues:
            if aa in ("K", "R", "H"):
                charge += 1.0 / (1.0 + 10.0 ** (ph - PKA_TABLE[aa]))
            elif aa in ("D", "E", "C", "Y"):
                charge -= 1.0 / (1.0 + 10.0 ** (PKA_TABLE[aa] - ph))
        return charge

    low, high = 0.0, 14.0
    for _ in range(200):
        mid = (low + high) / 2.0
        if net_charge(mid) > 0.0:
            low = mid
        else:
            high = mid
    pi = round((low + high) / 2.0, 2)
    composition = {aa: residues.count(aa) for aa in ("D", "E", "C", "Y", "H", "K", "R") if residues.count(aa)}
    return {
        "status": "success",
        "isoelectric_point": pi,
        "units": "pH",
        "net_charge_at_pi": round(net_charge(pi), 4),
        "method": "bisection (200 iterations) on the Henderson-Hasselbalch net-charge model",
        "charged_residues": composition,
        "pka_table": PKA_TABLE,
        "warnings": [] if composition else ["no ionisable side chains; pI driven by termini only"],
    }


print("Starting Protein Translator MCP server with streamable-http transport...")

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
