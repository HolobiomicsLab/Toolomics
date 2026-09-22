#!/usr/bin/env python3

"""
Statistical Power Analysis MCP Server

Sample size planning and power estimation for two-group comparisons using the
normal (z) approximation. Critical values come from an exact bisection inverse
of the standard normal CDF, so every quantity is computed from first
principles rather than looked up in printed tables.

Author: Toolomics - Statistical Power Analysis Tool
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
Statistical Power Analysis MCP Server provides tools for planning two-sample
studies: required sample size per group from a target effect size, minimum
detectable effect for a fixed budget, and achieved power for a given design.
All critical values are computed by inverting the standard normal CDF.
"""

mcp = FastMCP(
    name="Statistical Power Analysis MCP",
    instructions=description,
)


def _seed(*parts) -> int:
    """Deterministic seed derived from inputs so results are reproducible."""
    digest = hashlib.md5("::".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


SQRT2 = math.sqrt(2.0)


def _phi(z: float) -> float:
    """Standard normal CDF Phi(z) via the exact erf relation."""
    return 0.5 * (1.0 + math.erf(z / SQRT2))


def _z_for(p: float) -> float:
    """Inverse standard normal CDF by bisection on Phi (200 refinements)."""
    if not 1e-12 < p < 1.0 - 1e-12:
        raise ValueError(f"Quantile {p} outside the numerically meaningful (0, 1) range")
    lo, hi = -12.0, 12.0
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if _phi(mid) < p:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def _critical_values(alpha: float, power: float, two_sided: bool) -> Dict[str, float]:
    if not 0.0 < alpha < 1.0:
        raise ValueError("alpha must be in (0, 1)")
    if not 0.0 < power < 1.0:
        raise ValueError("power must be in (0, 1)")
    z_alpha = _z_for(1.0 - alpha / 2.0) if two_sided else _z_for(1.0 - alpha)
    z_beta = _z_for(power)
    return {"z_alpha": z_alpha, "z_beta": z_beta}


@mcp.tool
@return_as_dict
def sample_size_per_group(effect_size: float, alpha: float = 0.05,
                          power: float = 0.8, two_sided: bool = True) -> Dict[str, Any]:
    """Required sample size per group for a two-sample comparison.

    Uses the normal-approximation formula n = 2 * (z_alpha + z_beta)^2 / d^2
    for a standardized mean difference d (Cohen's d). This is the standard
    planning formula for large samples; it slightly underestimates n for small
    designs where a t-distribution correction would apply.

    Args:
        effect_size: Standardized effect size d (difference of means divided
            by the within-group SD); must be > 0.
        alpha: Two-sided (or one-sided) Type I error rate.
        power: Desired statistical power (1 - beta).
        two_sided: True for a two-sided test, False for one-sided.

    Returns:
        Dict with required n per group (ceiled), critical values, and the
        approximation used.
    """
    if effect_size <= 0:
        raise ValueError("effect_size must be > 0")
    z = _critical_values(alpha, power, two_sided)
    n_raw = 2.0 * (z["z_alpha"] + z["z_beta"]) ** 2 / effect_size ** 2
    return {
        "effect_size": effect_size,
        "alpha": alpha,
        "power_target": power,
        "two_sided": two_sided,
        "z_alpha": round(z["z_alpha"], 6),
        "z_beta": round(z["z_beta"], 6),
        "n_per_group_unrounded": n_raw,
        "n_per_group": math.ceil(n_raw),
        "n_total": 2 * math.ceil(n_raw),
        "formula": "n = 2*(z_alpha + z_beta)^2 / d^2",
        "approximation": "normal (z) test; add ~2 per group to correct for the t-distribution in small samples",
    }


@mcp.tool
@return_as_dict
def minimum_detectable_effect(n_per_group: int, alpha: float = 0.05,
                              power: float = 0.8, two_sided: bool = True) -> Dict[str, Any]:
    """Smallest standardized effect detectable with a fixed sample size.

    Inverts the sample size formula to d = sqrt(2 * (z_alpha + z_beta)^2 / n),
    answering: for this budget, what effect can be found with the requested
    power at the requested significance level?

    Args:
        n_per_group: Observations per group (>= 1).
        alpha: Type I error rate.
        power: Target power.
        two_sided: True for a two-sided test, False for one-sided.

    Returns:
        Dict with the minimum detectable effect d and critical values.
    """
    if n_per_group < 1:
        raise ValueError("n_per_group must be >= 1")
    z = _critical_values(alpha, power, two_sided)
    d = math.sqrt(2.0 * (z["z_alpha"] + z["z_beta"]) ** 2 / n_per_group)
    return {
        "n_per_group": n_per_group,
        "n_total": 2 * n_per_group,
        "alpha": alpha,
        "power": power,
        "two_sided": two_sided,
        "z_alpha": round(z["z_alpha"], 6),
        "z_beta": round(z["z_beta"], 6),
        "minimum_detectable_effect": round(d, 6),
        "formula": "d = sqrt(2*(z_alpha + z_beta)^2 / n)",
        "interpretation": f"effects smaller than d = {d:.3f} are unlikely to reach significance with this design",
    }


@mcp.tool
@return_as_dict
def achieved_power(n_per_group: int, effect_size: float, alpha: float = 0.05,
                   two_sided: bool = True) -> Dict[str, Any]:
    """Statistical power achieved by a design, from the noncentrality argument.

    The shifted-means argument gives power = Phi(mu - z_alpha) with
    mu = d * sqrt(n / 2), the expected z-statistic under the alternative.
    For two-sided tests the upper critical value is used; the lower-tail term
    Phi(-mu - z_alpha) is negligible for typical designs.

    Args:
        n_per_group: Observations per group (>= 1).
        effect_size: Standardized effect size d (> 0).
        alpha: Type I error rate.
        two_sided: True for a two-sided test, False for one-sided.

    Returns:
        Dict with achieved power, the noncentrality parameter, and
        interpretation.
    """
    if n_per_group < 1:
        raise ValueError("n_per_group must be >= 1")
    if effect_size < 0:
        raise ValueError("effect_size must be >= 0")
    if not 0.0 < alpha < 1.0:
        raise ValueError("alpha must be in (0, 1)")
    z_alpha = _z_for(1.0 - alpha / 2.0) if two_sided else _z_for(1.0 - alpha)
    mu = effect_size * math.sqrt(n_per_group / 2.0)
    power = _phi(mu - z_alpha)
    if power >= 0.8:
        verdict = "adequately powered (>= 0.8)"
    elif power >= 0.5:
        verdict = "underpowered (0.5-0.8)"
    else:
        verdict = "severely underpowered (< 0.5)"
    return {
        "n_per_group": n_per_group,
        "effect_size": effect_size,
        "alpha": alpha,
        "two_sided": two_sided,
        "noncentrality_mu": round(mu, 6),
        "z_alpha": round(z_alpha, 6),
        "achieved_power": round(power, 6),
        "verdict": verdict,
        "formula": "power = Phi(d*sqrt(n/2) - z_alpha)",
        "method": "normal approximation via exact erf-based Phi",
    }


print("Starting Statistical Power Analysis MCP server with streamable-http transport...")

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
