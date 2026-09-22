#!/usr/bin/env python3

"""
SMILES Validator MCP Server

Static parser and validator for SMILES strings covering the common organic
subset (B, C, N, O, P, S, F, I plus Cl/Br/Si/Se/As, aromatic lowercase atoms,
bracket atoms, ring closures and bond symbols). Performs character
whitelisting, bracket balancing, ring-closure bookkeeping, bond-symbol
placement checks and a crude valence check without a full chemistry toolkit.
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

description = """SMILES Validator MCP Server provides tools for static validation and analysis of SMILES notation.
It checks syntax (character whitelist, balanced brackets, ring-closure pairs, bond-symbol placement, crude valence),
computes atom/element statistics, and tokenizes SMILES strings into atom, bond, bracket and ring tokens.
"""

mcp = FastMCP(
    name="SMILES Validator MCP",
    instructions=description,
)

_ORGANIC = set("BCNOPSFI")
_AROMATIC = set("bcnops")
_TWO_LETTER = ("Cl", "Br", "Si", "Se", "As")
_BONDS = set("-=#:/\\~")
_MAX_VALENCE = {"B": 3, "C": 4, "N": 3, "O": 2, "P": 5, "S": 6, "F": 1,
                "Cl": 1, "Br": 1, "I": 1, "Si": 4, "Se": 2, "As": 3}


def _tokenize(smiles: str) -> List[str]:
    """Split SMILES into atom, bracket, bond, ring-closure and branch tokens."""
    tokens = []
    i, n = 0, len(smiles)
    while i < n:
        c = smiles[i]
        if c == "[":
            j = smiles.find("]", i + 1)
            if j == -1:
                tokens.append(smiles[i:])
                i = n
            else:
                tokens.append(smiles[i:j + 1])
                i = j + 1
        elif c == "%":
            tokens.append(smiles[i:i + 3])
            i += 3
        elif smiles[i:i + 2] in _TWO_LETTER:
            tokens.append(smiles[i:i + 2])
            i += 2
        else:
            tokens.append(c)
            i += 1
    return tokens


def _is_atom_token(tok: str) -> bool:
    if tok.startswith("[") or tok in ("(", ")", ".", "%"):
        return False
    if tok in _BONDS or tok.isdigit() or (tok[0] == "%" and tok[1:].isdigit()):
        return False
    return tok[0].isalpha()


def _bracket_symbol(tok: str) -> str:
    """Extract the element symbol from a bracket atom token such as [NH4+]."""
    body = tok[1:-1] if tok.endswith("]") else tok[1:]
    i = 0
    while i < len(body) and body[i].isdigit():
        i += 1
    if i >= len(body):
        return "?"
    if body[i:i + 2] in _TWO_LETTER:
        return body[i:i + 2]
    return body[i]


def _atom_degrees(tokens: List[str]) -> List[List]:
    """Crude bond-order-weighted degree per atom token (organic subset only).

    Returns a list of [symbol, degree] pairs; bracket atoms are included with
    the symbol extracted from the bracket body. Ring closures contribute one
    bond-order unit each.
    """
    atoms: List[List] = []
    stack = []
    prev = None  # index of previous atom in the current chain
    order_next = 1
    for tok in tokens:
        if tok == "(":
            stack.append(prev)
        elif tok == ")":
            prev = stack.pop() if stack else None
        elif tok == ".":
            prev = None
            stack = []
        elif tok in _BONDS:
            order_next = {"=": 2, "#": 3}.get(tok, 1)
            continue
        elif tok[0] == "%" or tok.isdigit():
            if prev is not None:
                atoms[prev][1] += 1
            continue
        else:
            if tok.startswith("["):
                sym = _bracket_symbol(tok)
            elif tok in _TWO_LETTER:
                sym = tok
            else:
                sym = tok[0].upper()
            atoms.append([sym, 0])
            if prev is not None:
                atoms[prev][1] += order_next
                atoms[-1][1] += order_next
            prev = len(atoms) - 1
        order_next = 1
    return atoms


@mcp.tool
@return_as_dict
def validate_smiles(smiles: str) -> Dict[str, Any]:
    """Validate a SMILES string against the organic-subset grammar.

    Checks performed: character whitelist (organic atoms B/C/N/O/P/S/F/I,
    aromatic b/c/n/o/p/s, two-letter Cl/Br/Si/Se/As, bond symbols - = # : / \\ ~,
    ring digits and %nn labels, branch parentheses, dot disconnections and
    bracket atoms), balanced [...] brackets, every ring-closure label appearing
    exactly twice, bond symbols placed strictly between two atoms, and a crude
    valence check (degree-weighted: C<=4, N<=3, O<=2, halogens<=1, S<=6, P<=5).

    Args:
        smiles: Input molecule in SMILES notation.

    Returns:
        Dict with valid flag, error list, warning list, atom_count and
        bond_count (bond orders included, so '=' counts as two bonds).
    """
    errors: List[str] = []
    warnings: List[str] = []
    if not smiles or not smiles.strip():
        return {"valid": False, "errors": ["empty input string"], "warnings": [],
                "atom_count": 0, "bond_count": 0}

    s = smiles.strip()

    # 1) character whitelist and bracket bookkeeping
    in_bracket = False
    paren_depth = 0
    i, n = 0, len(s)
    while i < n:
        c = s[i]
        if in_bracket:
            if c == "]":
                in_bracket = False
            elif c == "[":
                errors.append(f"nested '[' inside brackets at position {i}")
            elif not (c.isalnum() or c in "+-@"):
                errors.append(f"invalid character {c!r} inside brackets at position {i}")
            i += 1
            continue
        if c == "[":
            in_bracket = True
            i += 1
            continue
        if s[i:i + 2] in _TWO_LETTER:
            i += 2
            continue
        if c == "(":
            paren_depth += 1
            i += 1
            continue
        if c == ")":
            paren_depth -= 1
            if paren_depth < 0:
                errors.append(f"unbalanced ')' at position {i}")
                paren_depth = 0
            i += 1
            continue
        if c in _ORGANIC or c in _AROMATIC or c in _BONDS or c.isdigit() or c in ".%":
            i += 1
            continue
        errors.append(f"invalid character {c!r} at position {i}")
        i += 1
    if in_bracket:
        errors.append("unterminated '[' bracket")
    if paren_depth != 0:
        errors.append(f"{paren_depth} unclosed '(' branch bracket(s)")

    tokens = _tokenize(s)

    # 2) ring-closure labels must each appear exactly twice
    ring_tokens = [t for t in tokens if t.isdigit() or (t[0] == "%" and len(t) == 3 and t[1:].isdigit())]
    counts: Dict[str, int] = {}
    for t in ring_tokens:
        counts[t] = counts.get(t, 0) + 1
    for label, cnt in sorted(counts.items()):
        if cnt == 1 or cnt % 2 == 1:
            errors.append(f"ring-closure label {label} used {cnt} time(s) (expected an even count, "
                          f"each ring bond uses a label exactly twice)")
        elif cnt > 2:
            warnings.append(f"ring-closure label {label} reused {cnt // 2} times "
                            f"(legal but hurts readability)")
    # 3) bond-symbol placement
    for idx, tok in enumerate(tokens):
        if tok not in _BONDS:
            continue
        if idx == 0 or idx == len(tokens) - 1:
            errors.append(f"bond symbol {tok!r} at token {idx} is not between two atoms")
            continue
        if tokens[idx - 1] in _BONDS or tokens[idx + 1] in _BONDS:
            errors.append(f"consecutive bond symbols around token {idx} ({tok!r})")
            continue
        back = idx - 1
        while back >= 0:
            btok = tokens[back]
            if btok == "(" or btok.isdigit() or (btok[0] == "%" and btok[1:].isdigit()):
                back -= 1
            elif btok == ")":
                depth_b = 0
                while back >= 0:
                    if tokens[back] == ")":
                        depth_b += 1
                    elif tokens[back] == "(":
                        depth_b -= 1
                        if depth_b == 0:
                            break
                    back -= 1
                back -= 1
            else:
                break
        if back < 0 or not _is_atom_token(tokens[back]):
            errors.append(f"bond symbol {tok!r} at token {idx} not preceded by an atom")
        if not _is_atom_token(tokens[idx + 1]):
            errors.append(f"bond symbol {tok!r} at token {idx} not followed by an atom")

    # 4) crude valence check on organic atoms
    atoms = _atom_degrees(tokens)
    for i, (sym, deg) in enumerate(atoms):
        limit = _MAX_VALENCE.get(sym)
        if limit is not None and deg > limit:
            errors.append(f"atom {sym} (atom index {i}) exceeds typical valence: "
                          f"weighted degree {deg} > {limit}")
        if sym == "?" :
            warnings.append(f"atom index {i}: could not identify element in bracket token")

    if len(s) > 4000:
        warnings.append("unusually long SMILES string (>4000 characters)")
    if s.count(".") > 3:
        warnings.append(f"multi-fragment SMILES ({s.count('.') + 1} components)")

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "atom_count": len(atoms),
        "bond_count": sum(deg for _, deg in atoms) // 2,
        "checks_performed": ["character_whitelist", "bracket_balance", "ring_closures",
                             "bond_placement", "crude_valence"],
    }


@mcp.tool
@return_as_dict
def smiles_statistics(smiles: str) -> Dict[str, Any]:
    """Compute structural statistics of a SMILES string.

    Counts heavy atoms per element (bracket atoms included), ring-closure
    bonds (each ring label pair counts as one bond), aromatic atoms (lowercase
    atoms and lowercase symbols inside brackets), stereocenters (@/@@ markers)
    and total formal charge (parsed from bracket charges such as [NH4+],
    [O-], [Fe+2], [Fe++]).

    Args:
        smiles: Input molecule in SMILES notation.

    Returns:
        Dict with element_counts, heavy_atom_count, aromatic_atom_count,
        ring_closure_bonds, stereocenters, formal_charge and token_count.
    """
    tokens = _tokenize(smiles.strip())
    elements: Dict[str, int] = {}
    aromatic = 0
    stereo = 0
    charge = 0
    ring_labels = set()
    h_explicit = 0

    for tok in tokens:
        if tok.startswith("["):
            body = tok[1:-1]
            i = 0
            while i < len(body) and body[i].isdigit():
                i += 1
            if i < len(body):
                sym = body[i:i + 2] if body[i:i + 2] in _TWO_LETTER else body[i].upper()
                if body[i].islower():
                    aromatic += 1
                elements[sym] = elements.get(sym, 0) + 1
            # explicit hydrogens attached inside brackets ([nH], [NH4+])
            j = body.find("H")
            if j > i:
                k = j + 1
                num = ""
                while k < len(body) and body[k].isdigit():
                    num += body[k]
                    k += 1
                h_explicit += int(num) if num else 1
            # charge
            sign = 0
            m = 0
            while m < len(body):
                if body[m] in "+-":
                    sign = 1 if body[m] == "+" else -1
                    run = 0
                    while m < len(body) and body[m] in "+-" and (body[m] == "+" if sign > 0 else body[m] == "-"):
                        run += 1
                        m += 1
                    mult = 1
                    if m < len(body) and body[m].isdigit():
                        mult = int(body[m])
                        run = mult
                    charge += sign * run
                else:
                    m += 1
            stereo += body.count("@")
        elif tok[0].isalpha():
            if tok in _TWO_LETTER:
                elements[tok] = elements.get(tok, 0) + 1
            else:
                sym = tok[0].upper()
                if tok[0].islower():
                    aromatic += 1
                elements[sym] = elements.get(sym, 0) + 1
        elif tok.isdigit() or (tok[0] == "%" and len(tok) == 3):
            ring_labels.add(tok)
    if h_explicit:
        elements["H"] = elements.get("H", 0) + h_explicit

    heavy = sum(n for e, n in elements.items() if e != "H")
    return {
        "element_counts": dict(sorted(elements.items())),
        "heavy_atom_count": heavy,
        "aromatic_atom_count": aromatic,
        "ring_closure_bonds": len(ring_labels),
        "stereocenters": stereo,
        "formal_charge": charge,
        "token_count": len(tokens),
        "units": {"formal_charge": "elementary charge units", "counts": "atoms/bonds"},
    }


@mcp.tool
@return_as_dict
def tokenize_smiles(smiles: str) -> Dict[str, Any]:
    """Tokenize a SMILES string into its grammar tokens.

    Splits the string into atom tokens (organic subset and two-letter symbols),
    bracket-atom tokens ([...] kept whole), bond symbols (- = # : / \\ ~),
    ring-closure labels (single digits or %nn), branch parentheses and the
    disconnection dot. Useful as a preprocessing step for downstream parsers.

    Args:
        smiles: Input molecule in SMILES notation.

    Returns:
        Dict with the ordered token list and the token count.
    """
    tokens = _tokenize(smiles.strip())
    kinds = []
    for t in tokens:
        if t.startswith("["):
            kinds.append("bracket_atom")
        elif t in _BONDS:
            kinds.append("bond")
        elif t in ("(", ")"):
            kinds.append("branch")
        elif t == ".":
            kinds.append("disconnection")
        elif t.isdigit() or (t[0] == "%" and t[1:].isdigit()):
            kinds.append("ring_closure")
        else:
            kinds.append("atom")
    return {
        "tokens": tokens,
        "token_kinds": kinds,
        "token_count": len(tokens),
        "atom_tokens": sum(1 for k in kinds if k in ("atom", "bracket_atom")),
    }


print("Starting SMILES Validator MCP server with streamable-http transport...")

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
