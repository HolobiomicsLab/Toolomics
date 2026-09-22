#!/usr/bin/env python3

"""
Monte Carlo Methods MCP Server

Random-sampling estimators: pi by rejection sampling on the unit square, 1D
definite integrals by uniform sampling with closed-form cross-checks, and
nonparametric bootstrap confidence intervals for the mean. All streams are
seeded deterministically from the inputs so every estimate is reproducible.

Author: Toolomics - Monte Carlo Methods Tool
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
Monte Carlo Methods MCP Server provides tools for estimating pi by rejection
sampling, computing 1D definite integrals by uniform Monte Carlo sampling with
exact closed-form comparison, and constructing bootstrap percentile confidence
intervals for sample means.
"""

mcp = FastMCP(
    name="Monte Carlo Methods MCP",
    instructions=description,
)


def _seed(*parts) -> int:
    """Deterministic seed derived from inputs so results are reproducible."""
    digest = hashlib.md5("::".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


MAX_SAMPLES = 2_000_000

# Whitelisted integrands with antiderivatives for exact cross-checks.
INTEGRANDS: Dict[str, Dict[str, Any]] = {
    "sin": {"f": math.sin, "F": lambda a, b: math.cos(a) - math.cos(b),
            "domain": "all reals"},
    "cos": {"f": math.cos, "F": lambda a, b: math.sin(b) - math.sin(a),
            "domain": "all reals"},
    "exp": {"f": math.exp, "F": lambda a, b: math.exp(b) - math.exp(a),
            "domain": "upper bound below ~700 to avoid overflow"},
    "sqrt": {"f": math.sqrt, "F": lambda a, b: 2.0 / 3.0 * (b ** 1.5 - a ** 1.5),
             "domain": "lower bound >= 0"},
    "log": {"f": math.log, "F": lambda a, b: (b * math.log(b) - b) - (a * math.log(a) - a),
            "domain": "lower bound > 0"},
    "square": {"f": lambda x: x * x, "F": lambda a, b: (b ** 3 - a ** 3) / 3.0,
               "domain": "all reals"},
    "inverse": {"f": lambda x: 1.0 / x, "F": lambda a, b: math.log(b / a),
                "domain": "lower bound > 0"},
}


@mcp.tool
@return_as_dict
def estimate_pi(n_samples: int = 100000) -> Dict[str, Any]:
    """Estimate pi by rejection sampling on the unit square.

    Uniform points are drawn in [0, 1]^2 and the fraction falling inside the
    unit quarter circle approximates pi/4. The absolute error is compared with
    the O(1/sqrt(n)) Monte Carlo convergence law.

    Args:
        n_samples: Number of random points (1 to 2,000,000).

    Returns:
        Dict with the estimate, absolute error, points accepted, and the
        theoretical 1/sqrt(n) error scale.
    """
    if not 1 <= n_samples <= MAX_SAMPLES:
        raise ValueError(f"n_samples must be between 1 and {MAX_SAMPLES}")
    rng = random.Random(_seed("pi", n_samples))
    inside = 0
    for _ in range(n_samples):
        x = rng.random()
        y = rng.random()
        if x * x + y * y <= 1.0:
            inside += 1
    estimate = 4.0 * inside / n_samples
    error = abs(estimate - math.pi)
    theoretical = 1.0 / math.sqrt(n_samples)
    return {
        "n_samples": n_samples,
        "points_inside_quarter_circle": inside,
        "pi_estimate": estimate,
        "pi_reference": math.pi,
        "absolute_error": error,
        "theoretical_error_scale_1_over_sqrt_n": theoretical,
        "error_over_theoretical": error / theoretical,
        "method": "rejection sampling, quarter circle in the unit square",
        "convergence": "Monte Carlo error falls as O(1/sqrt(n))",
    }


@mcp.tool
@return_as_dict
def integrate_1d(function_name: str, lower: float, upper: float,
                 n_samples: int = 100000) -> Dict[str, Any]:
    """Compute a 1D definite integral by uniform Monte Carlo sampling.

    The integrand is selected from a fixed whitelist (sin, cos, exp, sqrt,
    log, square, inverse); the estimator is the sample mean of f multiplied by
    the interval width. Where the closed-form antiderivative applies on the
    requested domain, the exact value and the estimator error are reported.

    Args:
        function_name: One of 'sin', 'cos', 'exp', 'sqrt', 'log', 'square',
            'inverse'.
        lower: Lower integration bound.
        upper: Upper integration bound (must exceed lower).
        n_samples: Number of uniform samples (1 to 2,000,000).

    Returns:
        Dict with the Monte Carlo estimate, its standard error, and the exact
        closed-form value when available.
    """
    key = function_name.strip().lower()
    if key not in INTEGRANDS:
        raise ValueError(f"Unknown function {function_name!r}; choose from {sorted(INTEGRANDS)}")
    if not lower < upper:
        raise ValueError("lower bound must be strictly less than upper bound")
    if not 1 <= n_samples <= MAX_SAMPLES:
        raise ValueError(f"n_samples must be between 1 and {MAX_SAMPLES}")

    entry = INTEGRANDS[key]
    f = entry["f"]
    if key in ("sqrt",) and lower < 0:
        raise ValueError("sqrt requires lower >= 0")
    if key in ("log", "inverse") and lower <= 0:
        raise ValueError(f"{key} requires lower > 0")
    if key == "exp" and upper > 700.0:
        raise ValueError("exp overflows above x = 700")

    rng = random.Random(_seed("integral", key, lower, upper, n_samples))
    width = upper - lower
    total = 0.0
    total_sq = 0.0
    for _ in range(n_samples):
        fx = f(lower + rng.random() * width)
        total += fx
        total_sq += fx * fx
    mean = total / n_samples
    estimate = mean * width
    variance = max(0.0, total_sq / n_samples - mean * mean)
    std_error = math.sqrt(variance / n_samples) * width

    exact = None
    warnings = []
    try:
        exact = entry["F"](lower, upper)
    except (ValueError, OverflowError, ZeroDivisionError):
        warnings.append("closed form not evaluable on this interval")

    result: Dict[str, Any] = {
        "function": key,
        "lower": lower,
        "upper": upper,
        "n_samples": n_samples,
        "mc_estimate": estimate,
        "mc_standard_error": std_error,
        "domain": entry["domain"],
        "method": "uniform sampling, mean f(x) * interval width",
    }
    if exact is not None:
        result["exact_value"] = exact
        result["absolute_error"] = abs(estimate - exact)
        result["within_2_standard_errors"] = abs(estimate - exact) <= 2.0 * std_error
    result["warnings"] = warnings
    return result


@mcp.tool
@return_as_dict
def bootstrap_mean_ci(values: List[float], n_resamples: int = 2000,
                      confidence: float = 0.95) -> Dict[str, Any]:
    """Nonparametric bootstrap percentile confidence interval for the mean.

    Resamples the data with replacement n_resamples times, recomputes the mean
    of each draw, and reads the (1-alpha)/2 and 1-(1-alpha)/2 percentiles off
    the sorted bootstrap distribution.

    Args:
        values: Observed sample (at least 2 numeric values).
        n_resamples: Number of bootstrap resamples (>= 100 recommended).
        confidence: Confidence level, e.g. 0.95 for a 95% interval.

    Returns:
        Dict with the original mean/SD, percentile CI bounds, and bootstrap
        distribution spread.
    """
    if len(values) < 2:
        raise ValueError("values must contain at least 2 numbers")
    if n_resamples < 10:
        raise ValueError("n_resamples must be >= 10")
    if not 0.5 < confidence < 1.0:
        raise ValueError("confidence must be in (0.5, 1)")

    n = len(values)
    rng = random.Random(_seed("bootstrap", tuple(values), n_resamples, confidence))
    warnings = []
    if n_resamples < 100:
        warnings.append("fewer than 100 resamples gives a coarse percentile interval")

    draws = []
    for _ in range(n_resamples):
        draws.append(sum(rng.choices(values, k=n)) / n)
    draws.sort()

    alpha = 1.0 - confidence
    lo_idx = max(0, int(round(alpha / 2.0 * n_resamples)) - 1)
    hi_idx = min(n_resamples - 1, int(round((1.0 - alpha / 2.0) * n_resamples)) - 1)
    ci_low, ci_high = draws[lo_idx], draws[hi_idx]

    mean = sum(values) / n
    var = sum((v - mean) ** 2 for v in values) / (n - 1)
    sd = math.sqrt(var)
    boot_mean = sum(draws) / n_resamples
    boot_sd = math.sqrt(sum((d - boot_mean) ** 2 for d in draws) / (n_resamples - 1))
    return {
        "n_observations": n,
        "n_resamples": n_resamples,
        "confidence": confidence,
        "original_mean": mean,
        "original_sd": sd,
        "ci_low": ci_low,
        "ci_high": ci_high,
        "ci_level_percent": round(confidence * 100.0, 1),
        "bootstrap_mean": boot_mean,
        "bootstrap_sd": boot_sd,
        "method": "percentile bootstrap of the mean with replacement",
        "warnings": warnings,
    }


print("Starting Monte Carlo Methods MCP server with streamable-http transport...")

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
