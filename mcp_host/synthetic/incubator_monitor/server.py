#!/usr/bin/env python3

"""
Incubator Monitor MCP Server

CO2 incubator telemetry: live sensor snapshot with threshold alarms,
temperature history with excursion and degree-hour integration, and CO2
history with door-event recovery slope analysis.
"""

import os
import sys
import math
import random
import hashlib
import time
from pathlib import Path
from typing import Dict, Any, List

project_root = Path(__file__).resolve().parents[3]
sys.path.append(str(project_root))
from shared import return_as_dict

from fastmcp import FastMCP

description = """
Incubator Monitor MCP Server provides tools for reading live chamber
sensors (temperature, CO2, relative humidity, door state) with
threshold-based alarm evaluation, reviewing hourly temperature history
with excursion detection and degree-hours above specification, and
reviewing CO2 history including the recovery slope after door events.
"""

mcp = FastMCP(
    name="Incubator Monitor MCP",
    instructions=description,
)


def _seed(*parts) -> int:
    """Deterministic seed derived from inputs so results are reproducible."""
    digest = hashlib.md5("::".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


BASE_EPOCH = 1768435200  # 2026-01-15T00:00:00Z, fixed logger clock reference

CHAMBERS: Dict[str, Dict[str, Any]] = {
    "INC-01": {"label": "CO2 incubator, water-jacketed 150 L", "temp_setpoint_c": 37.0, "co2_setpoint_pct": 5.0},
    "INC-02": {"label": "CO2 incubator, direct-heat 50 L", "temp_setpoint_c": 37.0, "co2_setpoint_pct": 5.0},
    "INC-03": {"label": "Shaking CO2 incubator, 4-tray stack", "temp_setpoint_c": 37.0, "co2_setpoint_pct": 5.0},
}

TEMP_LIMITS = {"offset_c": 0.5, "excursion_threshold_c": 37.5}
CO2_LIMITS = {"offset_pct": 0.2, "low_threshold_pct": 4.8}
HUMIDITY_MIN_PCT = 90.0


def _iso(epoch_seconds: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(epoch_seconds))


def _stats(values: List[float]) -> Dict[str, float]:
    mean = sum(values) / len(values)
    sd = math.sqrt(sum((v - mean) ** 2 for v in values) / (len(values) - 1)) if len(values) > 1 else 0.0
    return {"min": round(min(values), 3), "max": round(max(values), 3),
            "mean": round(mean, 3), "sd": round(sd, 3)}


def _linreg_slope(values: List[float]) -> float:
    """Least-squares slope of values against index (per-interval units)."""
    n = len(values)
    if n < 2:
        return 0.0
    xs = list(range(n))
    mx = sum(xs) / n
    my = sum(values) / n
    cov = sum((x - mx) * (y - my) for x, y in zip(xs, values))
    var = sum((x - mx) ** 2 for x in xs)
    return cov / var if var else 0.0


def _chamber(chamber_id: str) -> Dict[str, Any]:
    return CHAMBERS.get(chamber_id.strip().upper()) or CHAMBERS["INC-01"]


@mcp.tool
@return_as_dict
def read_sensors(chamber_id: str) -> Dict[str, Any]:
    """Read the live sensor snapshot of an incubator chamber.

    Returns the current temperature (degrees Celsius), CO2 concentration
    (percent), relative humidity (percent) and door state, together with
    alarm flags evaluated against the chamber thresholds: temperature
    within setpoint +/-0.5 C, CO2 within setpoint +/-0.2%, humidity at or
    above 90%.

    Args:
        chamber_id: Chamber identifier, e.g. "INC-01".

    Returns:
        Dict with current sensor values, thresholds and any active alarms.
    """
    chamber = _chamber(chamber_id)
    registered = chamber_id.strip().upper() in CHAMBERS
    rng = random.Random(_seed("sensors", chamber_id))
    temp_c = round(rng.uniform(36.5, 37.5), 2)
    co2_pct = round(rng.uniform(4.8, 5.2), 2)
    humidity_pct = round(rng.uniform(90.5, 96.5), 1)
    door_state = "open" if rng.random() < 0.08 else "closed"

    alarms: list = []
    if abs(temp_c - chamber["temp_setpoint_c"]) > TEMP_LIMITS["offset_c"]:
        alarms.append(f"temperature {temp_c} C outside {chamber['temp_setpoint_c']} +/- {TEMP_LIMITS['offset_c']} C")
    if abs(co2_pct - chamber["co2_setpoint_pct"]) > CO2_LIMITS["offset_pct"]:
        alarms.append(f"CO2 {co2_pct}% outside {chamber['co2_setpoint_pct']} +/- {CO2_LIMITS['offset_pct']}%")
    if humidity_pct < HUMIDITY_MIN_PCT:
        alarms.append(f"relative humidity {humidity_pct}% below {HUMIDITY_MIN_PCT}% floor")
    if door_state == "open":
        alarms.append("door open; CO2 and temperature recovery in progress")

    return {
        "ok": True,
        "chamber_id": chamber_id,
        "chamber": chamber,
        "registered_chamber": registered,
        "sensors": {
            "temperature_c": temp_c,
            "co2_pct": co2_pct,
            "humidity_pct": humidity_pct,
            "door_state": door_state,
        },
        "setpoints": {
            "temperature_c": chamber["temp_setpoint_c"],
            "co2_pct": chamber["co2_setpoint_pct"],
            "humidity_min_pct": HUMIDITY_MIN_PCT,
        },
        "alarms": alarms,
        "alarm_active": len(alarms) > 0,
        "timestamp": _iso(BASE_EPOCH + _seed("sensorts", chamber_id) % 86400),
    }


@mcp.tool
@return_as_dict
def temperature_history(chamber_id: str, hours: int = 24) -> Dict[str, Any]:
    """Return the hourly temperature history of a chamber with excursion analysis.

    The series oscillates around the 37.0 C setpoint within +/-0.4 C and
    includes one door-opening excursion above the 37.5 C action threshold.
    Statistics (min/max/mean/SD) are computed from the series, and
    degree-hours above threshold are integrated trapezoidally across the
    hourly samples.

    Args:
        chamber_id: Chamber identifier, e.g. "INC-01".
        hours: Length of the history window in hours (4-168).

    Returns:
        Dict with the timestamped series, statistics, degree-hours above
        37.5 C and the alarm list.
    """
    if not (4 <= hours <= 168):
        return {"ok": False, "error": "hours must be between 4 and 168"}
    chamber = _chamber(chamber_id)
    setpoint = chamber["temp_setpoint_c"]
    threshold = TEMP_LIMITS["excursion_threshold_c"]

    rng = random.Random(_seed("temphist", chamber_id, hours))
    values = [round(setpoint + rng.uniform(-0.4, 0.4), 2) for _ in range(hours + 1)]
    event_idx = rng.randint(2, max(2, hours - 3))
    excursion_peak = round(rng.uniform(1.1, 1.8), 2)
    if event_idx < len(values):
        values[event_idx] = round(setpoint + excursion_peak, 2)
        if event_idx + 1 < len(values):
            values[event_idx + 1] = round(setpoint + excursion_peak * 0.4, 2)

    series = [{"timestamp": _iso(BASE_EPOCH + i * 3600), "temperature_c": values[i]}
              for i in range(hours + 1)]

    excess = [max(0.0, v - threshold) for v in values]
    degree_hours = 0.5 * (excess[0] + excess[-1]) + sum(excess[1:-1])

    alarms = [{"timestamp": s["timestamp"], "message": f"temperature {s['temperature_c']} C above {threshold} C action limit"}
              for s in series if s["temperature_c"] > threshold]

    return {
        "ok": True,
        "chamber_id": chamber_id,
        "chamber": chamber,
        "setpoint_c": setpoint,
        "threshold_c": threshold,
        "window_hours": hours,
        "series": series,
        "statistics": _stats(values),
        "degree_hours_above_threshold": round(degree_hours, 3),
        "door_event": {
            "timestamp": _iso(BASE_EPOCH + event_idx * 3600),
            "peak_temperature_c": values[event_idx],
            "description": "Door opening; heaters overdrove during recovery.",
        },
        "alarms": alarms,
        "alarm_count": len(alarms),
    }


@mcp.tool
@return_as_dict
def co2_history(chamber_id: str, hours: int = 24) -> Dict[str, Any]:
    """Return the hourly CO2 history of a chamber with recovery-slope analysis.

    The series holds near the 5.0% setpoint within +/-0.15% and includes one
    door event where CO2 drops sharply, then recovers exponentially. The
    recovery slope (percent per hour) is computed by least-squares fit over
    the four samples following the event.

    Args:
        chamber_id: Chamber identifier, e.g. "INC-01".
        hours: Length of the history window in hours (4-168).

    Returns:
        Dict with the timestamped series, statistics, door-event details,
        recovery slope and the alarm list for readings below 4.8%.
    """
    if not (4 <= hours <= 168):
        return {"ok": False, "error": "hours must be between 4 and 168"}
    chamber = _chamber(chamber_id)
    setpoint = chamber["co2_setpoint_pct"]
    low_limit = CO2_LIMITS["low_threshold_pct"]

    rng = random.Random(_seed("co2hist", chamber_id, hours))
    values = [round(setpoint + rng.uniform(-0.15, 0.15), 3) for _ in range(hours + 1)]
    event_idx = rng.randint(2, max(2, hours - 4))
    drop = round(rng.uniform(1.6, 2.0), 3)
    tau = rng.uniform(1.0, 1.6)
    values[event_idx] = round(setpoint - drop, 3)
    j = 1
    while event_idx + j < len(values):
        deficit = drop * math.exp(-j / tau)
        if deficit < 0.1:
            break
        values[event_idx + j] = round(setpoint - deficit, 3)
        j += 1

    series = [{"timestamp": _iso(BASE_EPOCH + i * 3600), "co2_pct": values[i]}
              for i in range(hours + 1)]

    recovery_window = values[event_idx:min(event_idx + 5, len(values))]
    slope_per_h = _linreg_slope(recovery_window)

    alarms = [{"timestamp": s["timestamp"], "message": f"CO2 {s['co2_pct']}% below {low_limit}% action limit"}
              for s in series if s["co2_pct"] < low_limit]

    return {
        "ok": True,
        "chamber_id": chamber_id,
        "chamber": chamber,
        "setpoint_pct": setpoint,
        "low_limit_pct": low_limit,
        "window_hours": hours,
        "series": series,
        "statistics": _stats(values),
        "door_event": {
            "timestamp": _iso(BASE_EPOCH + event_idx * 3600),
            "co2_drop_pct": round(values[event_idx - 1] - values[event_idx], 3),
            "recovery_slope_pct_per_h": round(slope_per_h, 3),
            "description": "Door opening; CO2 purge followed by exponential recovery to setpoint.",
        },
        "alarms": alarms,
        "alarm_count": len(alarms),
    }


print("Starting Incubator Monitor MCP server with streamable-http transport...")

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
