#!/usr/bin/env python3
"""
Methylation Analysis MCP Server — execute-only variant.

Exposes ONLY R script execution + a tiny workspace lister. The agent is
expected to author its R script outside this server (e.g. with its own
file-writing tools) and then invoke execute_r_script_file to run it
against the pre-built methylKit / genomation / GenomicRanges container.

No code-string execution, no script-writing, no typed atomic pipeline
tools are registered here — that's intentional, so the agent commits to
"write a real R script file, then run it" rather than reaching for
shortcuts.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from fastmcp import FastMCP

project_root = Path(__file__).resolve().parent.parent.parent
sys.path.append(str(project_root))
from shared import (  # noqa: E402  (import after sys.path manipulation)
    CommandResult,
    get_workspace_path,
    return_as_dict,
    run_bash_subprocess,
)

# ── Configuration ────────────────────────────────────────────────────────────

ANNOTATIONS_DIR = Path(
    os.environ.get("METHYLATION_ANNOTATIONS_DIR", "/opt/annotations")
)

# can even be hours so if there is timeout just increase it idk.
DEFAULT_TIMEOUT = 7200
# Cap stdout/stderr returned to the agent — full output is still on disk.
MAX_OUTPUT_CHARS = 4000

WORKSPACE_DIR = get_workspace_path()
print(f"Methylation MCP (execute-only) — workspace: {WORKSPACE_DIR}")
print(f"Methylation MCP (execute-only) — annotations: {ANNOTATIONS_DIR}")

description = """
Methylation Analysis MCP (execute-only) — an R environment with methylKit,
DSS, bsseq, genomation, GenomicRanges, matrixStats, data.table, dplyr,
ggplot2, jsonlite, optparse and BiocManager pre-installed for WGBS
methylation analysis. methylKit drives per-CpG Fisher/logistic tests and
tiling; DSS + bsseq drive the dispersion-shrinkage / smoothing DML test
(DMLtest, callDML, callDMR, DMLfit.multiFactor) preferred at low coverage
or few replicates.

USAGE: write your full R analysis script to a file in the workspace using
your own file-writing tools, then call execute_r_script_file to run it.
Relative paths in your script resolve against /app/workspace, which is
mounted from the user's host workspace. Pre-bundled annotation BEDs for
hg38 and mm10 live at /opt/annotations/.

This server intentionally exposes only execute_r_script_file (+ a workspace
lister). There are no inline-code, script-writing, or atomic pipeline tools
— write a real R script file and run it.
"""

mcp = FastMCP(name="Methylation R-Script Execute MCP", instructions=description)


# ── Internal helpers ─────────────────────────────────────────────────────────


def _truncate(s: str, limit: int = MAX_OUTPUT_CHARS) -> str:
    if s is None:
        return ""
    if len(s) <= limit:
        return s
    return s[:limit] + f"\n... (truncated to {limit} characters)"


def _run_rscript(script_path: Union[str, Path], timeout: int) -> CommandResult:
    """Run a saved R script via Rscript. Returns CommandResult with stdout/stderr
    truncated for context safety."""
    cmd = f"Rscript {script_path}"
    result = run_bash_subprocess(cmd, timeout=timeout)
    result.stdout = _truncate(result.stdout)
    result.stderr = _truncate(result.stderr)
    return result


# =============================================================================
# Tools
# =============================================================================


@mcp.tool
@return_as_dict
def execute_r_script_file(filename: str) -> Dict[str, Any]:
    """
    PRIMARY TOOL. Run an existing R script file in the workspace via Rscript.

    The R environment has the following packages pre-installed and importable:
    methylKit, DSS, bsseq, genomation, GenomicRanges, matrixStats,
    data.table, dplyr, ggplot2, jsonlite, optparse, clusterProfiler,
    org.Hs.eg.db, org.Mm.eg.db, enrichplot, BiocManager.

    The script runs with the workspace as its working directory, so relative
    paths inside the script resolve against /app/workspace (mounted from the
    user's host workspace). Author the script with your own file-writing
    tools before calling this. Execution timeout is set server-side via
    DEFAULT_TIMEOUT (default: 7200 seconds).

    Args:
        filename: Path to the R script (relative to the workspace).

    Returns:
        dict with keys: status ("success"/"error"), stdout, stderr,
        exit_code. stdout/stderr are truncated to 4000 chars.

    Example:
        >>> execute_r_script_file(filename="pipeline.R")
    """
    script_path = WORKSPACE_DIR / filename
    if not script_path.is_file():
        return CommandResult(
            status="error",
            stderr=f"File not found in workspace: {filename}",
            exit_code=-1,
        )
    return _run_rscript(script_path, timeout=DEFAULT_TIMEOUT)


@mcp.tool
def list_workspace_files() -> List[str]:
    """
    List all files in the workspace directory (non-recursive).

    Helper for sanity-checking which scripts and inputs are visible to the
    server before calling execute_r_script_file.

    Returns:
        A list of filenames in the workspace.
    """
    return sorted(f.name for f in WORKSPACE_DIR.iterdir() if f.is_file())


# ── Server entry point ──────────────────────────────────────────────────────


print("Starting Methylation R-Script Execute MCP server with streamable-http transport...")
if __name__ == "__main__":
    port: Optional[int] = None
    if "MCP_PORT" in os.environ:
        port = int(os.environ["MCP_PORT"])
        print(f"Using port from MCP_PORT: {port}")
    elif "FASTMCP_PORT" in os.environ:
        port = int(os.environ["FASTMCP_PORT"])
        print(f"Using port from FASTMCP_PORT: {port}")
    elif len(sys.argv) == 2:
        port = int(sys.argv[1])
        print(f"Using port from command line: {port}")
    else:
        print("Usage: python server_rscript_only.py <port>")
        print("Or set MCP_PORT / FASTMCP_PORT environment variable")
        sys.exit(1)

    print(f"Starting server on port {port}")
    mcp.run(transport="streamable-http", port=port, host="0.0.0.0")
