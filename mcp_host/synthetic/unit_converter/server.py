#!/usr/bin/env python3

"""
Unit Converter MCP Server

Physical unit conversion across length, mass, energy, pressure, volume,
concentration, time, angle, frequency, area and velocity, plus temperature
scales with offset formulas and full SI prefix arithmetic. Exact factor tables
with round-trip verification on every conversion.

Author: Toolomics - Unit Converter Tool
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
Unit Converter MCP Server provides tools for exact factor-based unit conversion
across twelve physical categories, temperature conversion with offset formulas,
unit category discovery, and SI prefix scaling with scientific notation output.
"""

mcp = FastMCP(
    name="Unit Converter MCP",
    instructions=description,
)


def _seed(*parts) -> int:
    """Deterministic seed derived from inputs so results are reproducible."""
    digest = hashlib.md5("::".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


# Category -> unit -> factor to the category SI base.
CATEGORIES: Dict[str, Dict[str, float]] = {
    "length": {"m": 1.0, "km": 1e3, "cm": 1e-2, "mm": 1e-3, "um": 1e-6, "nm": 1e-9,
               "pm": 1e-12, "angstrom": 1e-10, "au": 5.29177210903e-11,
               "ft": 0.3048, "in": 0.0254, "mi": 1609.344, "ly": 9.4607304726e15,
               "pc": 3.0856775815e16},
    "mass": {"kg": 1.0, "g": 1e-3, "mg": 1e-6, "ug": 1e-9, "t": 1e3,
             "lb": 0.45359237, "oz": 0.028349523125, "amu": 1.66053906660e-27},
    "energy": {"J": 1.0, "kJ": 1e3, "MJ": 1e6, "mJ": 1e-3, "erg": 1e-7,
               "eV": 1.602176634e-19, "keV": 1.602176634e-16, "MeV": 1.602176634e-13,
               "Ha": 4.3597447222071e-18, "Ry": 2.1798743621135e-18,
               "cal": 4.184, "kcal": 4184.0, "kcal_mol": 4184.0 / 6.02214076e23,
               "kJ_mol": 1000.0 / 6.02214076e23, "Wh": 3600.0, "kWh": 3.6e6,
               "BTU": 1055.05585262},
    "pressure": {"Pa": 1.0, "kPa": 1e3, "MPa": 1e6, "GPa": 1e9, "bar": 1e5,
                 "mbar": 1e2, "atm": 101325.0, "torr": 133.32236842105263,
                 "mTorr": 0.13332236842105263, "psi": 6894.757293168,
                 "mmHg": 133.322387415},
    "volume": {"m3": 1.0, "L": 1e-3, "mL": 1e-6, "uL": 1e-9, "nL": 1e-12,
               "gal": 0.003785411784, "qt": 0.000946352946, "pt": 0.000473176473,
               "ft3": 0.028316846592, "cc": 1e-6},
    "concentration": {"M": 1.0, "mM": 1e-3, "uM": 1e-6, "nM": 1e-9, "pM": 1e-12,
                      "fM": 1e-15},
    "time": {"s": 1.0, "ms": 1e-3, "us": 1e-6, "ns": 1e-9, "ps": 1e-12,
             "fs": 1e-15, "min": 60.0, "h": 3600.0, "day": 86400.0,
             "week": 604800.0, "yr": 3.1556952e7},
    "angle": {"rad": 1.0, "deg": math.pi / 180.0, "grad": math.pi / 200.0,
              "turn": 2.0 * math.pi, "arcmin": math.pi / 10800.0,
              "arcsec": math.pi / 648000.0},
    "frequency": {"Hz": 1.0, "mHz": 1e-3, "kHz": 1e3, "MHz": 1e6, "GHz": 1e9,
                  "THz": 1e12, "rpm": 1.0 / 60.0},
    "area": {"m2": 1.0, "cm2": 1e-4, "mm2": 1e-6, "km2": 1e6, "hectare": 1e4,
             "acre": 4046.8564224, "ft2": 0.09290304, "barn": 1e-28},
    "velocity": {"m_per_s": 1.0, "km_per_h": 1.0 / 3.6, "mph": 0.44704,
                 "knot": 0.514444444444, "ft_per_s": 0.3048,
                 "c": 299792458.0, "mach": 340.29},
}

TEMPERATURE_UNITS = {"k", "kelvin", "degc", "celsius", "degf", "fahrenheit",
                     "degr", "rankine"}

PREFIXES: Dict[str, float] = {
    "yocto": 1e-24, "zepto": 1e-21, "atto": 1e-18, "femto": 1e-15, "pico": 1e-12,
    "nano": 1e-9, "micro": 1e-6, "milli": 1e-3, "centi": 1e-2, "deci": 1e-1,
    "deca": 1e1, "deka": 1e1, "hecto": 1e2, "kilo": 1e3, "mega": 1e6,
    "giga": 1e9, "tera": 1e12, "peta": 1e15, "exa": 1e18, "zetta": 1e21,
    "yotta": 1e24,
}
PREFIX_SYMBOLS = {"y": 1e-24, "z": 1e-21, "a": 1e-18, "f": 1e-15, "p": 1e-12,
                  "n": 1e-9, "u": 1e-6, "m": 1e-3, "c": 1e-2, "d": 1e-1,
                  "da": 1e1, "h": 1e2, "k": 1e3, "M": 1e6, "G": 1e9,
                  "T": 1e12, "P": 1e15, "E": 1e18, "Z": 1e21, "Y": 1e24}

CATEGORY_BASE = {"length": "m", "mass": "kg", "energy": "J", "pressure": "Pa",
                 "volume": "m3", "concentration": "M", "time": "s",
                 "angle": "rad", "frequency": "Hz", "area": "m2",
                 "velocity": "m_per_s"}


def _norm(unit: str) -> str:
    """Normalize a unit string toward its table key, preserving case."""
    u = unit.strip().replace(" ", "").replace("·", "")
    u = u.replace("µ", "u").replace("°", "deg").replace("/", "_per_")
    exact = {"C": "degc", "F": "degf", "K": "k", "R": "degr"}
    if u in exact:
        return exact[u]
    aliases = {"kcal_per_mol": "kcal_mol", "kj_per_mol": "kJ_mol",
               "mol_per_l": "M", "hertz": "hz", "second": "s", "sec": "s",
               "meter": "m", "meters": "m", "gram": "g", "grams": "g",
               "angstroms": "angstrom", "atomicunit": "au", "bohr": "au",
               "hartree": "Ha", "rydberg": "Ry", "hour": "h", "hours": "h",
               "day": "day", "days": "day", "year": "yr", "degree": "deg",
               "degrees": "deg", "radian": "rad", "radians": "rad",
               "celsius": "degc", "fahrenheit": "degf", "rankine": "degr",
               "kelvin": "k"}
    return aliases.get(u.lower(), u)


def _find_category(unit: str) -> Optional[str]:
    """Locate a unit's category: exact case first, then case-insensitive."""
    for cat, units in CATEGORIES.items():
        if unit in units:
            return cat
    lowered = unit.lower()
    for cat, units in CATEGORIES.items():
        for key in units:
            if key.lower() == lowered:
                return cat
    return None


def _to_kelvin(value: float, unit: str) -> float:
    if unit in ("k", "kelvin"):
        return value
    if unit in ("degc", "celsius"):
        return value + 273.15
    if unit in ("degf", "fahrenheit"):
        return (value - 32.0) * 5.0 / 9.0 + 273.15
    if unit in ("degr", "rankine"):
        return value * 5.0 / 9.0
    raise ValueError(f"Unknown temperature unit {unit!r}")


def _from_kelvin(k: float, unit: str) -> float:
    if unit in ("k", "kelvin"):
        return k
    if unit in ("degc", "celsius"):
        return k - 273.15
    if unit in ("degf", "fahrenheit"):
        return (k - 273.15) * 9.0 / 5.0 + 32.0
    if unit in ("degr", "rankine"):
        return k * 9.0 / 5.0
    raise ValueError(f"Unknown temperature unit {unit!r}")


@mcp.tool
@return_as_dict
def convert(value: float, from_unit: str, to_unit: str) -> Dict[str, Any]:
    """Convert a value between units of the same physical category.

    Uses exact factor tables; every result is round-trip verified to within
    1e-9 relative error and reported to 12 significant figures. Temperature
    scales (K, degC, degF, degR) are converted with offset formulas rather
    than plain factors.

    Args:
        value: Numeric value to convert.
        from_unit: Source unit symbol, e.g. 'eV', 'atm', 'angstrom', 'degC'.
        to_unit: Target unit symbol in the same category.

    Returns:
        Dict with converted value, category, factors, round-trip check, and
        12-significant-figure representation.
    """
    src, dst = _norm(from_unit), _norm(to_unit)
    src_l, dst_l = src.lower(), dst.lower()
    if src_l in TEMPERATURE_UNITS or dst_l in TEMPERATURE_UNITS:
        if src_l not in TEMPERATURE_UNITS or dst_l not in TEMPERATURE_UNITS:
            raise ValueError(
                f"Cannot mix temperature and non-temperature units ({from_unit!r} -> {to_unit!r})")
        result = _from_kelvin(_to_kelvin(value, src_l), dst_l)
        back = _to_kelvin(_from_kelvin(result, dst_l), src_l)
        return {
            "value": value, "from_unit": src, "to_unit": dst,
            "category": "temperature", "result": result,
            "result_12sf": f"{result:.12g}",
            "method": "offset formula via kelvin",
            "round_trip_value": back,
            "round_trip_ok": abs(back - value) < 1e-9 * max(abs(value), 1e-300),
        }

    cat_from, cat_to = _find_category(src), _find_category(dst)
    if cat_from is None:
        raise ValueError(f"Unknown unit {from_unit!r}; call list_categories for supported units")
    if cat_to is None:
        raise ValueError(f"Unknown unit {to_unit!r}; call list_categories for supported units")
    if cat_from != cat_to:
        raise ValueError(
            f"Cross-category conversion not allowed: {from_unit!r} is {cat_from}, {to_unit!r} is {cat_to}")

    f_from = CATEGORIES[cat_from][src]
    f_to = CATEGORIES[cat_from][dst]
    result = value * f_from / f_to
    round_trip = result * f_to / f_from
    rel_err = abs(round_trip - value) / max(abs(value), 1e-300)
    return {
        "value": value,
        "from_unit": src,
        "to_unit": dst,
        "category": cat_from,
        "factor": f_from / f_to,
        "result": result,
        "result_12sf": f"{result:.12g}",
        "method": "exact factor table",
        "round_trip_value": round_trip,
        "round_trip_ok": rel_err < 1e-9,
        "round_trip_relative_error": rel_err,
    }


@mcp.tool
@return_as_dict
def list_categories() -> Dict[str, Any]:
    """List every conversion category with its SI base and supported units.

    Args:

    Returns:
        Dict mapping each category to its SI base unit and sorted unit symbols,
        including the special-cased temperature scales.
    """
    table: Dict[str, Any] = {
        cat: {"si_base_unit": CATEGORY_BASE[cat], "n_units": len(units),
              "units": sorted(units)}
        for cat, units in sorted(CATEGORIES.items())
    }
    table["temperature"] = {
        "si_base_unit": "K",
        "n_units": len(TEMPERATURE_UNITS),
        "units": sorted(TEMPERATURE_UNITS),
        "note": "offset formulas, not factors",
    }
    return {"n_categories": len(table), "categories": table}


@mcp.tool
@return_as_dict
def apply_si_prefix(value: float, prefix: str) -> Dict[str, Any]:
    """Scale a value by an SI prefix, from yocto (1e-24) to yotta (1e24).

    Args:
        value: Numeric value in the unprefixed (base) unit.
        prefix: Full prefix name ('micro', 'kilo', ...) or symbol ('u', 'k',
            'M', ...). Symbols are case-sensitive: 'm' is milli, 'M' is mega.

    Returns:
        Dict with the decimal factor, scaled value, and scientific notation.
    """
    p = prefix.strip()
    if p in PREFIX_SYMBOLS:
        factor = PREFIX_SYMBOLS[p]
    else:
        factor = PREFIXES.get(p.lower())
    if factor is None:
        raise ValueError(
            f"Unknown SI prefix {prefix!r}; supported: {sorted(PREFIXES)} and symbols {sorted(PREFIX_SYMBOLS)}")
    scaled = value * factor
    return {
        "value": value,
        "prefix": p,
        "factor": factor,
        "scaled_value": scaled,
        "scaled_value_12sf": f"{scaled:.12g}",
        "scientific_notation": f"{scaled:.6e}",
    }


print("Starting Unit Converter MCP server with streamable-http transport...")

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
