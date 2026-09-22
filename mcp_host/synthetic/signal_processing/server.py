#!/usr/bin/env python3

"""
Signal Processing MCP Server

Frequency-domain and time-domain analysis of sampled scalar signals: an exact
O(n^2) discrete Fourier transform with amplitude spectrum and dominant tone
detection, power spectra with spectral centroid, local-maximum peak detection
with minimum-distance suppression, and edge-preserving moving averages.

Author: Toolomics - Signal Processing Tool
"""

import os
import sys
import math
import cmath
import random
import hashlib
from pathlib import Path
from typing import Dict, Any, List, Optional

project_root = Path(__file__).resolve().parents[3]
sys.path.append(str(project_root))
from shared import return_as_dict

from fastmcp import FastMCP

description = """
Signal Processing MCP Server provides tools for exact discrete Fourier
transforms with Nyquist-limited amplitude spectra and dominant frequency
detection, power spectra with total power and spectral centroid, thresholded
peak detection with inter-peak suppression, and centered moving averages with
edge-shrinking windows.
"""

mcp = FastMCP(
    name="Signal Processing MCP",
    instructions=description,
)


def _seed(*parts) -> int:
    """Deterministic seed derived from inputs so results are reproducible."""
    digest = hashlib.md5("::".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


MAX_SIGNAL_LENGTH = 4096


def _dft_bins(signal: List[float]) -> List[complex]:
    """Exact O(n^2) DFT for bins k = 0 .. n//2 (Hermitian symmetry covers the rest)."""
    n = len(signal)
    two_pi = 2.0 * math.pi
    return [sum(signal[j] * cmath.exp(-two_pi * 1j * j * k / n) for j in range(n))
            for k in range(n // 2 + 1)]


def _check_signal(signal: List[float]) -> None:
    if len(signal) < 2:
        raise ValueError("signal must contain at least 2 samples")
    if len(signal) > MAX_SIGNAL_LENGTH:
        raise ValueError(f"signal length {len(signal)} exceeds the {MAX_SIGNAL_LENGTH} sample cap")


@mcp.tool
@return_as_dict
def dft(signal: List[float], sample_rate: float = 1000.0) -> Dict[str, Any]:
    """Compute the discrete Fourier transform amplitude spectrum of a signal.

    Evaluates the exact DFT sum X_k = sum_j x_j * exp(-2*pi*i*j*k/n) for bins
    up to Nyquist. Amplitudes are 2*|X_k|/n for k > 0 (single-sided spectrum)
    and |X_0|/n for DC. The dominant frequency is the non-DC bin with the
    largest amplitude.

    Args:
        signal: Evenly sampled time-domain samples.
        sample_rate: Sampling rate in Hz (> 0); sets the frequency axis.

    Returns:
        Dict with frequencies (Hz), single-sided amplitudes, DC component,
        and the dominant frequency with its magnitude.
    """
    _check_signal(signal)
    if sample_rate <= 0:
        raise ValueError("sample_rate must be > 0")
    n = len(signal)
    bins = _dft_bins(signal)
    freqs = [k * sample_rate / n for k in range(n // 2 + 1)]
    amps = [abs(bins[0]) / n] + [2.0 * abs(bins[k]) / n for k in range(1, n // 2 + 1)]
    dom_k = max(range(1, len(amps)), key=lambda k: amps[k])
    return {
        "n_samples": n,
        "sample_rate_Hz": sample_rate,
        "nyquist_Hz": sample_rate / 2.0,
        "frequency_resolution_Hz": sample_rate / n,
        "frequencies_Hz": [round(f, 4) for f in freqs],
        "amplitudes": [round(a, 6) for a in amps],
        "dc_component": round(bins[0].real / n, 6),
        "dominant_frequency_Hz": round(freqs[dom_k], 4),
        "dominant_amplitude": round(amps[dom_k], 6),
        "dominant_bin": dom_k,
        "method": "exact O(n^2) DFT, single-sided amplitude spectrum",
    }


@mcp.tool
@return_as_dict
def power_spectrum(signal: List[float], sample_rate: float = 1000.0) -> Dict[str, Any]:
    """Power spectral density |X_k|^2 with total power and spectral centroid.

    Bin powers are the squared magnitudes of the DFT coefficients for k >= 1
    (DC excluded from the total). The spectral centroid
    sum(f_k * P_k) / sum(P_k) is the variance-weighted mean frequency, the
    standard timbre "brightness" descriptor.

    Args:
        signal: Evenly sampled time-domain samples.
        sample_rate: Sampling rate in Hz (> 0).

    Returns:
        Dict with frequency bins, bin powers, total power, and centroid.
    """
    _check_signal(signal)
    if sample_rate <= 0:
        raise ValueError("sample_rate must be > 0")
    n = len(signal)
    bins = _dft_bins(signal)
    freqs = [k * sample_rate / n for k in range(1, n // 2 + 1)]
    powers = [abs(bins[k]) ** 2 for k in range(1, n // 2 + 1)]
    total = sum(powers)
    if total > 0:
        centroid = sum(f * p for f, p in zip(freqs, powers)) / total
    else:
        centroid = 0.0
    peak_k = max(range(len(powers)), key=lambda k: powers[k]) if powers else None
    return {
        "n_samples": n,
        "sample_rate_Hz": sample_rate,
        "nyquist_Hz": sample_rate / 2.0,
        "frequencies_Hz": [round(f, 4) for f in freqs],
        "bin_powers": [round(p, 6) for p in powers],
        "total_power_excluding_DC": total,
        "spectral_centroid_Hz": round(centroid, 4),
        "peak_frequency_Hz": round(freqs[peak_k], 4) if peak_k is not None else None,
        "method": "|X_k|^2 bins from the exact DFT, DC excluded from totals",
    }


@mcp.tool
@return_as_dict
def detect_peaks(signal: List[float], threshold: float = 0.0,
                 min_distance: int = 1) -> Dict[str, Any]:
    """Detect local maxima with a height threshold and minimum spacing.

    A sample is a peak when it strictly exceeds both neighbors. Prominence is
    approximated by requiring the height to clear
    global_min + threshold * (global_max - global_min), so threshold is a
    fraction of the dynamic range (0 keeps every local maximum). Peaks are then
    kept greedily in descending height, dropping any peak closer than
    min_distance samples to an already-accepted one.

    Args:
        signal: Sampled values.
        threshold: Height cutoff as a fraction of the dynamic range in [0, 1].
        min_distance: Minimum sample spacing between kept peaks (>= 1).

    Returns:
        Dict with peak indices and heights, count, and detector parameters.
    """
    if len(signal) < 3:
        raise ValueError("signal must contain at least 3 samples")
    if not 0.0 <= threshold <= 1.0:
        raise ValueError("threshold must be a fraction in [0, 1]")
    if min_distance < 1:
        raise ValueError("min_distance must be >= 1")

    gmax, gmin = max(signal), min(signal)
    cutoff = gmin + threshold * (gmax - gmin)
    candidates = [(signal[i], i) for i in range(1, len(signal) - 1)
                  if signal[i] > signal[i - 1] and signal[i] >= signal[i + 1]
                  and signal[i] >= cutoff]
    candidates.sort(key=lambda c: (-c[0], c[1]))
    accepted: List[int] = []
    for height, idx in candidates:
        if all(abs(idx - kept) >= min_distance for kept in accepted):
            accepted.append(idx)
    accepted.sort()
    peaks = [{"index": i, "height": round(signal[i], 6)} for i in accepted]
    return {
        "n_samples": len(signal),
        "n_peaks": len(peaks),
        "peaks": peaks,
        "threshold_fraction": threshold,
        "height_cutoff": round(cutoff, 6),
        "global_max": gmax,
        "global_min": gmin,
        "min_distance_samples": min_distance,
        "method": "local maxima with dynamic-range cutoff and greedy min-distance suppression",
    }


@mcp.tool
@return_as_dict
def moving_average(signal: List[float], window: int = 5) -> Dict[str, Any]:
    """Centered moving average with window shrinking at the edges.

    Each output sample averages a symmetric neighborhood of +/- floor(window/2)
    samples, clipped at the array boundaries so the output length equals the
    input length (no padding artifacts). Smoothing performance is reported as
    the reduction in sample standard deviation.

    Args:
        signal: Sampled values (>= 1 sample).
        window: Window width in samples (>= 1); even values act as window+1.

    Returns:
        Dict with the smoothed series and noise-reduction statistics.
    """
    if len(signal) < 1:
        raise ValueError("signal must not be empty")
    if window < 1:
        raise ValueError("window must be >= 1")
    n = len(signal)
    half = window // 2
    smoothed = []
    for i in range(n):
        lo = max(0, i - half)
        hi = min(n, i + half + 1)
        segment = signal[lo:hi]
        smoothed.append(sum(segment) / len(segment))

    def sd(vals: List[float]) -> float:
        if len(vals) < 2:
            return 0.0
        m = sum(vals) / len(vals)
        return math.sqrt(sum((v - m) ** 2 for v in vals) / (len(vals) - 1))

    sd_orig, sd_smooth = sd(signal), sd(smoothed)
    reduction = (1.0 - sd_smooth / sd_orig) * 100.0 if sd_orig > 0 else 0.0
    return {
        "n_samples": n,
        "window": window,
        "effective_half_width": half,
        "edge_handling": "window shrinks symmetrically at both ends",
        "smoothed": [round(v, 6) for v in smoothed],
        "sd_original": round(sd_orig, 6),
        "sd_smoothed": round(sd_smooth, 6),
        "noise_reduction_percent": round(reduction, 3),
    }


print("Starting Signal Processing MCP server with streamable-http transport...")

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
