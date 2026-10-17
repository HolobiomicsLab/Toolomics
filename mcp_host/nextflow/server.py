#!/usr/bin/env python3
"""
Nextflow MCP Server - Methylation Analysis Pipeline
Streamlined server for processing raw methylation sequencing data.
"""

import asyncio
import glob
import os
import re
import sys
import json
import logging
import subprocess
import csv
import shlex
import shutil
import requests
from pathlib import Path
from typing import Any, Dict, List, Optional, Union
from datetime import datetime
from fastmcp import FastMCP
from dotenv import load_dotenv

project_root = Path(__file__).resolve().parent.parent.parent
sys.path.append(str(project_root))
from shared import return_as_dict, get_workspace_path

# ============================================================================
# CONFIGURATION
# ============================================================================

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

WORKSPACE_DIR = get_workspace_path()

# Load environment variables from .env file
env_file = WORKSPACE_DIR / ".env"
if env_file.exists():
    load_dotenv(env_file)
    logger.info(f"✓ Loaded environment variables from {env_file}")
else:
    logger.warning(f"⚠️  No .env file found at {env_file}")

# Load Seqera configuration from environment (NO HARDCODED VALUES)
SEQERA_WORKSPACE_ID = os.environ.get("SEQERA_WORKSPACE_ID")
SEQERA_COMPUTE_ENV_ID = os.environ.get("SEQERA_COMPUTE_ENV_ID")
SEQERA_API_TOKEN = os.environ.get("TOWER_ACCESS_TOKEN")
SEQERA_API_URL = os.environ.get("TOWER_API_ENDPOINT", "https://api.cloud.seqera.io")

if SEQERA_WORKSPACE_ID:
    logger.info(f"✓ Seqera Workspace ID loaded from environment")
if SEQERA_COMPUTE_ENV_ID:
    logger.info(f"✓ Seqera Compute Env ID loaded from environment")
if SEQERA_API_TOKEN:
    logger.info(f"✓ Seqera API Token loaded from environment")

# Workspace directories
CONFIGS_DIR = WORKSPACE_DIR / "configs"
LOGS_DIR = WORKSPACE_DIR / "logs"
PIPELINES_DIR = WORKSPACE_DIR / "pipelines"
NXF_SINGULARITY_CACHEDIR = WORKSPACE_DIR / "singularity_images"

# Create directories
CONFIGS_DIR.mkdir(exist_ok=True)
LOGS_DIR.mkdir(exist_ok=True)

# Initialize FastMCP server
mcp = FastMCP("nextflow-methylseq")

# ============================================================================
# HELPER FUNCTIONS
# ============================================================================

def get_relative_path(path: Path) -> str:
    """Convert absolute path to relative path from workspace."""
    try:
        return str(path.relative_to(WORKSPACE_DIR))
    except ValueError:
        return str(path)

def validate_path_exists(path: Path, description: str) -> Dict[str, Any]:
    """Validate that a path exists, return error dict if not."""
    if not path.exists():
        return {"status": "error", "error": f"{description} not found: {path}"}
    return {"status": "ok"}

def generate_timestamp() -> str:
    """Generate timestamp for unique file naming."""
    return datetime.now().strftime("%Y%m%d_%H%M%S")

def run_subprocess(cmd: List[str], timeout: int = 30, cwd: Optional[Path] = None) -> Dict[str, Any]:
    """Run subprocess with consistent error handling (synchronous)."""
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout,
            cwd=str(cwd) if cwd else None
        )
        return {
            "success": result.returncode == 0,
            "returncode": result.returncode,
            "stdout": result.stdout.strip(),
            "stderr": result.stderr.strip()
        }
    except subprocess.TimeoutExpired:
        return {"success": False, "error": f"Command timed out after {timeout}s"}
    except Exception as e:
        return {"success": False, "error": str(e)}

async def async_run_subprocess(cmd: List[str], timeout: int = 30, cwd: Optional[Path] = None, env: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """Run subprocess without blocking the async event loop."""
    try:
        process = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=str(cwd) if cwd else None,
            env=env,
        )
        try:
            stdout_bytes, stderr_bytes = await asyncio.wait_for(
                process.communicate(), timeout=timeout
            )
        except asyncio.TimeoutError:
            process.kill()
            await process.wait()
            return {"success": False, "error": f"Command timed out after {timeout}s"}
        stdout = stdout_bytes.decode(errors="replace").strip()
        stderr = stderr_bytes.decode(errors="replace").strip()
        return {
            "success": process.returncode == 0,
            "returncode": process.returncode,
            "stdout": stdout,
            "stderr": stderr,
        }
    except Exception as e:
        return {"success": False, "error": str(e)}

def check_nextflow_installed() -> Dict[str, Any]:
    """Verify Nextflow is installed and get version."""
    result = run_subprocess(["nextflow", "-version"], timeout=10)
    if result["success"]:
        return {"status": "ok", "version": result["stdout"]}
    return {"status": "error", "error": result.get("error", "Nextflow not found")}

def check_singularity_installed() -> Dict[str, Any]:
    """Verify Singularity/Apptainer is installed."""
    for cmd in ["singularity", "apptainer"]:
        result = run_subprocess([cmd, "--version"], timeout=10)
        if result["success"]:
            return {"status": "ok", "command": cmd, "version": result["stdout"]}
    return {"status": "error", "error": "Neither Singularity nor Apptainer found"}

def validate_seqera_config(workspace_id: Optional[int] = None, 
                          compute_env_id: Optional[str] = None) -> Dict[str, Any]:
    """Validate Seqera configuration before making API calls."""
    final_workspace = workspace_id or (int(SEQERA_WORKSPACE_ID) if SEQERA_WORKSPACE_ID else None)
    final_compute = compute_env_id or SEQERA_COMPUTE_ENV_ID
    
    errors = []
    if not final_workspace:
        errors.append("workspace_id not provided and SEQERA_WORKSPACE_ID environment variable not set")
    if not final_compute:
        errors.append("compute_env_id not provided and SEQERA_COMPUTE_ENV_ID environment variable not set")
    
    if errors:
        return {
            "valid": False,
            "errors": errors,
            "solution": "Set environment variables in .env file or pass parameters explicitly"
        }
    
    return {
        "valid": True,
        "workspace_id": final_workspace,
        "compute_env_id": final_compute
    }

# ============================================================================
# SEQERA CLIENT
# ============================================================================

class SeqeraClient:
    """Client for interacting with Seqera Platform API."""
    
    def __init__(self, api_token: Optional[str] = None, api_url: Optional[str] = None):
        self.api_token = api_token or os.environ.get("TOWER_ACCESS_TOKEN")
        self.api_url = api_url or os.environ.get("TOWER_API_ENDPOINT", "https://api.cloud.seqera.io")
        
        if not self.api_token:
            raise ValueError("Seqera API token required. Set TOWER_ACCESS_TOKEN or pass api_token parameter")
        
        self.headers = {
            "Authorization": f"Bearer {self.api_token}",
            "Content-Type": "application/json"
        }
    
    def _request(self, method: str, endpoint: str, **kwargs) -> Dict[str, Any]:
        """Make API request with error handling."""
        url = f"{self.api_url}{endpoint}"
        try:
            response = requests.request(method, url, headers=self.headers, timeout=30, **kwargs)
            response.raise_for_status()
            return response.json() if response.status_code != 204 else {"status": "success"}
        except requests.exceptions.HTTPError as e:
            raise Exception(f"Seqera API error: HTTP {e.response.status_code}: {e.response.text}")
        except requests.exceptions.RequestException as e:
            raise Exception(f"Request failed: {str(e)}")
    
    def get_workspaces(self) -> List[Dict[str, Any]]:
        """List all accessible workspaces."""
        # First, get user info to extract user ID
        user_info_response = self._request("GET", "/user-info")
        user_id = user_info_response.get("user", {}).get("id")
        
        if not user_id:
            logger.warning("Could not extract user ID from /user-info response")
            return []
        
        # Now fetch workspaces for this user
        workspaces_response = self._request("GET", f"/user/{user_id}/workspaces")
        return workspaces_response.get("orgsAndWorkspaces", [])

    def get_compute_envs(self, workspace_id: int) -> List[Dict[str, Any]]:
        """List compute environments in a workspace."""
        return self._request("GET", f"/compute-envs?workspaceId={workspace_id}").get("computeEnvs", [])
    
    def launch_pipeline(self, workspace_id: int, compute_env_id: str, pipeline: str, 
                       params: Dict[str, Any], work_dir: str, **kwargs) -> Dict[str, Any]:
        """Launch a pipeline run on Seqera Platform."""
        payload = {
            "launch": {
                "computeEnvId": compute_env_id,
                "pipeline": pipeline,
                "workDir": work_dir,
                "params": params,
                **{k: v for k, v in kwargs.items() if v is not None}
            }
        }
        return self._request("POST", f"/workflow/launch?workspaceId={workspace_id}", json=payload)
    
    def get_workflow_status(self, workflow_id: str, workspace_id: int) -> Dict[str, Any]:
        """Get status of a workflow run."""
        return self._request("GET", f"/workflow/{workflow_id}?workspaceId={workspace_id}").get("workflow", {})
        
    def cancel_workflow(self, workflow_id: str, workspace_id: int) -> Dict[str, Any]:
        """Cancel a running workflow."""
        return self._request("DELETE", f"/workflow/{workflow_id}?workspaceId={workspace_id}")

# ============================================================================
# FASTQ PAIRING HELPERS
# ============================================================================

_FASTQ_EXT_RE = re.compile(r"\.(?:fastq|fq)(?:\.gz)?$", re.IGNORECASE)

# Only recognize read markers at the END of the filename stem.
# Supported examples:
#   sample_R1.fastq.gz / sample_R2.fastq.gz
#   sample.r1.fastq.gz / sample.r2.fastq.gz
#   sample_1.fastq.gz  / sample_2.fastq.gz
_READ_SUFFIX_RE = re.compile(
    r"^(?P<sample>.+?)(?:[._-](?:R)?(?P<read>[12]))$",
    re.IGNORECASE,
)


def strip_fastq_extensions(filename: str) -> str:
    """Remove .fastq/.fq and optional .gz."""
    return _FASTQ_EXT_RE.sub("", filename)


def parse_fastq_pair(filename: str) -> tuple[str, Optional[int]]:
    """
    Return (sample_name, read_number).

    Examples:
        control_1_R1.fastq.gz -> ("control_1", 1)
        control_1_R2.fastq.gz -> ("control_1", 2)
        sample_R1.fq.gz       -> ("sample", 1)
        sample_1.fastq.gz     -> ("sample", 1)

    Files without a recognizable terminal R1/R2 suffix return:
        (stem, None)
    """
    stem = strip_fastq_extensions(Path(filename).name)

    match = _READ_SUFFIX_RE.match(stem)
    if not match:
        return stem, None

    sample = match.group("sample").strip("._-")
    read = int(match.group("read"))

    return sample, read


def build_fastq_pairs(
    fastq_files: List[str],
    paired_end: bool = True,
) -> tuple[Dict[str, Dict[str, str]], List[str]]:
    """
    Build validated sample -> R1/R2 mapping.

    Returns:
        pairs:
            {
                "control_1": {"r1": "...", "r2": "..."},
                ...
            }

        errors:
            List of validation errors.
    """
    pairs: Dict[str, Dict[str, str]] = {}
    errors: List[str] = []

    for fq_path in sorted(fastq_files):
        filename = Path(fq_path).name
        sample, read = parse_fastq_pair(filename)

        if paired_end:
            if read is None:
                errors.append(
                    f"Cannot determine R1/R2 for paired-end FASTQ: {filename}"
                )
                continue

            if sample not in pairs:
                pairs[sample] = {}

            key = f"r{read}"

            if key in pairs[sample]:
                errors.append(
                    f"Duplicate R{read} detected for sample '{sample}': "
                    f"{pairs[sample][key]} and {fq_path}"
                )
                continue

            pairs[sample][key] = fq_path

        else:
            if sample in pairs:
                errors.append(
                    f"Duplicate single-end sample '{sample}': {filename}"
                )
            else:
                pairs[sample] = {"r1": fq_path}

    if paired_end:
        for sample, reads in sorted(pairs.items()):
            missing = [read for read in ("r1", "r2") if read not in reads]

            if missing:
                errors.append(
                    f"Sample '{sample}' is missing "
                    + ", ".join(read.upper() for read in missing)
                )

    return pairs, errors

# ============================================================================
# TOOL 1: PREPARE METHYLSEQ INPUTS
# ============================================================================

@mcp.tool
@return_as_dict
async def prepare_methylseq_inputs(
    source_type: str,
    source: Union[str, List[str]],
    output_type: str = "local",
    output_path: Optional[str] = None,
    paired_end: bool = True,
    sample_naming: str = "auto",
    auto_upload_to_s3: bool = False,
    s3_bucket: Optional[str] = None
) -> Dict[str, Any]:
    """
    Universal samplesheet preparation for methylseq pipeline.
    
    Handles three input types:
    1. Local FASTQ files (pattern or list)
    2. S3 bucket paths (creates cloud-ready samplesheet)
    3. SRA accession IDs (returns template info)
    
    Args:
        source_type: Type of input data
            - "local_files": FASTQ files on local filesystem
            - "s3_bucket": Files already in S3
            - "sra_ids": List of SRA accession IDs (returns info for fetch_sra_data)
        
        source: Input specification
            - For local_files: glob pattern (e.g., "*.fastq.gz") or list of paths
            - For s3_bucket: s3://bucket/prefix/
            - For sra_ids: list or comma-separated string
        
        output_type: Where samplesheet will be used
            - "local": Generates local paths (for local execution)
            - "cloud": Generates S3 paths (for Seqera execution)
        
        output_path: Where to save samplesheet (optional, defaults to workspace)
        paired_end: True for paired-end, False for single-end
        sample_naming: "auto", "filename", or "directory"
        auto_upload_to_s3: Auto-upload local files to S3 (requires s3_bucket)
        s3_bucket: Target S3 bucket for uploads (e.g., "s3://my-bucket/data")
    
    Returns:
        Dict with samplesheet_path, sample_count, ready_for execution mode
    
    Example 1: Local files for local execution
        prepare_methylseq_inputs(
            source_type="local_files",
            source="data/*.fastq.gz",
            output_type="local"
        )
    
    Example 2: Local files for cloud execution (with upload)
        prepare_methylseq_inputs(
            source_type="local_files",
            source="data/*.fastq.gz",
            output_type="cloud",
            auto_upload_to_s3=True,
            s3_bucket="s3://my-bucket/methylseq-data"
        )
    
    Example 3: Files already in S3
        prepare_methylseq_inputs(
            source_type="s3_bucket",
            source="s3://my-bucket/raw-data/",
            output_type="cloud"
        )
    """
    try:
        if source_type == "sra_ids":
            # SRA IDs - return info for using fetch_sra_data
            if isinstance(source, str):
                acc_list = [acc.strip() for acc in source.split(',') if acc.strip()]
            else:
                acc_list = source
            
            return {
                "status": "info",
                "message": "For SRA accessions, use fetch_sra_data tool instead",
                "accession_ids": acc_list,
                "next_step": f"Call fetch_sra_data(accession_ids={acc_list}, execution_mode='cloud', output_location='s3://...')"
            }
        
        elif source_type == "local_files":
            # Handle local FASTQ files
            if isinstance(source, list):
                logger.info(f"🔍 Using {len(source)} explicit file paths")
                fastq_files = []
                for file_path in source:
                    abs_path = file_path if file_path.startswith('/') else str(WORKSPACE_DIR / file_path)
                    if Path(abs_path).exists():
                        fastq_files.append(abs_path)
                fastq_files = sorted(fastq_files)
            else:
                search_pattern = source if source.startswith('/') else str(WORKSPACE_DIR / source)
                logger.info(f"🔍 Searching for FASTQ files: {search_pattern}")
                fastq_files = sorted(glob.glob(search_pattern))
            
            if not fastq_files:
                return {"status": "error", "error": f"No FASTQ files found matching pattern: {source}"}
            
            logger.info(f"✅ Found {len(fastq_files)} FASTQ files")
            
            # Upload to S3 if requested
            if auto_upload_to_s3:
                if not s3_bucket:
                    return {"status": "error", "error": "s3_bucket required when auto_upload_to_s3=True"}
                
                # Use upload_to_cloud to upload files
                upload_result = await upload_to_cloud(
                    files=fastq_files,
                    destination=s3_bucket,
                    make_public=False
                )
                
                if upload_result["status"] != "success":
                    return {"status": "error", "error": "Failed to upload files to S3", "details": upload_result}
                
                # Build S3 file mapping
                s3_file_map = {}
                for detail in upload_result["details"]:
                    if detail["status"] == "success":
                        local_path = detail["file"]
                        s3_path = detail["s3_dest"]
                        s3_file_map[local_path] = s3_path
                
                fastq_files = [s3_file_map.get(f, f) for f in fastq_files]
                logger.info(f"✅ Uploaded {len(s3_file_map)} files to S3")
            

        
        elif source_type == "s3_bucket":
            # Handle S3 bucket listing
            try:
                import boto3
                from urllib.parse import urlparse
            except ImportError:
                return {"status": "error", "error": "boto3 not installed", "solution": "Run: pip install boto3"}
            
            if not source.startswith("s3://"):
                return {"status": "error", "error": "source must be an S3 path (s3://bucket/prefix/)"}
            
            parsed = urlparse(source)
            bucket = parsed.netloc
            prefix = parsed.path.strip('/')
            
            try:
                s3_client = boto3.client('s3')
                paginator = s3_client.get_paginator('list_objects_v2')
                
                fastq_files = []
                for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
                    for obj in page.get('Contents', []):
                        key = obj['Key']
                        if key.endswith(('.fastq.gz', '.fq.gz', '.fastq', '.fq')):
                            fastq_files.append(f"s3://{bucket}/{key}")
                
                if not fastq_files:
                    return {"status": "error", "error": f"No FASTQ files found in {source}"}
                
                logger.info(f"✅ Found {len(fastq_files)} FASTQ files in S3")
                

                
            except Exception as e:
                return {"status": "error", "error": f"Failed to list S3 bucket: {str(e)}"}
        
        else:
            return {"status": "error", "error": f"Invalid source_type: {source_type}"}
        
        # Group files into validated sample pairs
        pairs, pairing_errors = build_fastq_pairs(
            fastq_files,
            paired_end=paired_end,
        )

        if pairing_errors:
            return {
                "status": "error",
                "error": "FASTQ pairing validation failed",
                "pairing_errors": pairing_errors,
                "found_files": fastq_files,
                "solution": (
                    "Ensure paired-end files use a recognizable terminal "
                    "R1/R2 naming convention, e.g. sample_R1.fastq.gz and "
                    "sample_R2.fastq.gz."
                ),
            }

        # Write samplesheet
        if output_path:
            samplesheet_path = Path(output_path) if output_path.startswith('/') else WORKSPACE_DIR / output_path
        else:
            samplesheet_path = WORKSPACE_DIR / f"samplesheet_{generate_timestamp()}.csv"
        
        samplesheet_path.parent.mkdir(parents=True, exist_ok=True)
        
        with open(samplesheet_path, "w", newline="") as csvfile:
            writer = csv.writer(csvfile)

            if paired_end:
                writer.writerow(["sample", "fastq_1", "fastq_2"])

                for sample_name, reads in sorted(pairs.items()):
                    writer.writerow([
                        sample_name,
                        reads["r1"],
                        reads["r2"],
                    ])

            else:
                writer.writerow(["sample", "fastq_1"])

                for sample_name, reads in sorted(pairs.items()):
                    writer.writerow([
                        sample_name,
                        reads["r1"],
                    ])
        
        logger.info(f"📝 Generated samplesheet: {samplesheet_path}")
        
        return {
            "status": "success",
            "samplesheet_path": str(samplesheet_path),
            "total_samples": len(pairs),
            "paired_end_mode": paired_end,
            "samples": [
                {
                    "sample": sample,
                    "fastq_1": reads.get("r1"),
                    "fastq_2": reads.get("r2"),
                }
                for sample, reads in sorted(pairs.items())
            ],
            "ready_for": (
                "cloud_execution"
                if (
                    output_type == "cloud"
                    or auto_upload_to_s3
                    or source_type == "s3_bucket"
                )
                else "local_execution"
            ),
        }
    
    except Exception as e:
        logger.error(f"Error in prepare_methylseq_inputs: {e}", exc_info=True)
        return {"status": "error", "error": str(e)}

# ============================================================================
# TOOL 2: FETCH SRA DATA
# ============================================================================

@mcp.tool
@return_as_dict
async def fetch_sra_data(
    accession_ids: Union[str, List[str]],
    output_location: str,
    execution_mode: str = "cloud",
    workspace_id: Optional[int] = None,
    compute_env_id: Optional[str] = None,
    download_method: str = "ftp",
    auto_create_samplesheet: bool = True,
    wait_for_completion: bool = False
) -> Dict[str, Any]:
    """
    Download SRA data using nf-core/fetchngs.
    
    CLOUD MODE (recommended for large datasets):
    - Downloads directly from SRA to S3 bucket
    - No local bandwidth bottleneck
    - Uses Seqera Platform
    - Fast and scalable
    
    LOCAL MODE (for testing only):
    - Downloads to local filesystem
    - Slow for large datasets
    - Requires Nextflow/Singularity installed
    - Limited by local disk space
    
    Args:
        accession_ids: SRA IDs (e.g., "SRR11605097" or ["SRR11605097", "SRR11605098"])
        execution_mode: "cloud" (recommended) or "local"
        output_location: 
            - For cloud: S3 path (e.g., "s3://bucket/sra-data")
            - For local: directory path (e.g., "sra_downloads")
        workspace_id: Seqera workspace (for cloud mode, optional if env var set)
        compute_env_id: Compute environment (for cloud mode, optional if env var set)
        download_method: "ftp", "sratools", or "aspera"
        auto_create_samplesheet: Generate methylseq samplesheet after download
        wait_for_completion: Block until download completes (cloud mode only)
    
    Returns:
        Dict with workflow_id, output_location, samplesheet_path, status
    """
    try:
        # Parse accession IDs
        if isinstance(accession_ids, str):
            acc_list = [acc.strip() for acc in accession_ids.split(',') if acc.strip()]
        else:
            acc_list = [str(acc).strip() for acc in accession_ids]
        
        if not acc_list:
            return {"status": "error", "error": "No accession IDs provided"}
        
        # Validate IDs
        valid_prefixes = ['SRR', 'ERR', 'DRR', 'SRX', 'ERX', 'DRX', 'GSM', 'GSE', 
                         'SRS', 'ERS', 'DRS', 'SAMN', 'SAMEA', 'SAMD', 'SRP', 
                         'ERP', 'DRP', 'SRA', 'ERA', 'DRA', 'PRJNA', 'PRJEB', 'PRJDB']
        
        for acc_id in acc_list:
            if not any(acc_id.upper().startswith(prefix) for prefix in valid_prefixes):
                return {"status": "error", "error": f"Invalid accession ID: {acc_id}"}
        
        logger.info(f"Validated {len(acc_list)} SRA accession IDs")
        
        if execution_mode == "cloud":
            # Cloud execution via Seqera
            config = validate_seqera_config(workspace_id, compute_env_id)
            if not config["valid"]:
                return {"status": "error", **config}
            
            if not output_location.startswith("s3://"):
                return {"status": "error", "error": "output_location must be S3 path for cloud mode"}
            
            # Import boto3 for S3 upload
            try:
                import boto3
                from urllib.parse import urlparse
            except ImportError:
                return {"status": "error", "error": "boto3 required for cloud mode", "solution": "pip install boto3"}
            
            # Create and upload input CSV
            timestamp = generate_timestamp()
            csv_filename = f"sra_ids_{timestamp}.csv"
            local_csv = WORKSPACE_DIR / csv_filename
            
            with open(local_csv, 'w') as f:
                for acc_id in acc_list:
                    f.write(f"{acc_id}\n")
            
            # Upload to S3
            parsed = urlparse(output_location)
            bucket = parsed.netloc
            prefix = parsed.path.strip('/')
            csv_s3_key = f"{prefix}/input/{csv_filename}" if prefix else f"input/{csv_filename}"
            csv_s3_path = f"s3://{bucket}/{csv_s3_key}"
            
            try:
                s3_client = boto3.client('s3')
                s3_client.upload_file(str(local_csv), bucket, csv_s3_key)
                logger.info(f"✅ Uploaded input CSV to {csv_s3_path}")
            except Exception as e:
                return {"status": "error", "error": f"Failed to upload CSV to S3: {str(e)}"}
            
            # Launch fetchngs on Seqera
            try:
                client = SeqeraClient()
                
                run_name = f"fetchngs_sra_{timestamp}"
                
                fetchngs_params = {
                    "input": csv_s3_path,
                    "outdir": output_location,
                    "download_method": download_method
                }
                
                launch_config = {
                    "computeEnvId": config["compute_env_id"],
                    "pipeline": "nf-core/fetchngs",
                    "revision": "1.12.0",
                    "runName": run_name,
                    "workDir": output_location.rstrip('/') + "/work",
                    "configProfiles": [],
                    "paramsText": json.dumps(fetchngs_params, indent=2)
                }
                
                response = client._request(
                    "POST",
                    f"/workflow/launch?workspaceId={config['workspace_id']}",
                    json={"launch": launch_config}
                )
                
                workflow_id = response.get("workflowId")
                if not workflow_id:
                    return {"status": "error", "error": "No workflow ID returned"}
                
                monitor_url = f"https://cloud.seqera.io/orgs/{config['workspace_id']}/watch/{workflow_id}"
                expected_samplesheet = f"{output_location.rstrip('/')}/samplesheet/samplesheet.csv"
                
                result = {
                    "status": "success",
                    "message": "✅ SRA download launched on Seqera Platform",
                    "workflow_id": workflow_id,
                    "run_name": run_name,
                    "monitor_url": monitor_url,
                    "accession_ids": acc_list,
                    "accession_count": len(acc_list),
                    "output_location": output_location,
                    "expected_samplesheet": expected_samplesheet,
                    "execution_mode": "cloud"
                }
                
                # Wait for completion if requested
                if wait_for_completion:
                    logger.info("⏳ Waiting for fetchngs to complete...")
                    import time
                    while True:
                        status_result = await get_pipeline_status(
                            workflow_id=workflow_id,
                            workspace_id=config["workspace_id"]
                        )
                        
                        workflow_status = status_result.get("workflow_status")
                        if workflow_status in ["SUCCEEDED", "FAILED", "CANCELLED"]:
                            result["final_status"] = workflow_status
                            break
                        
                        time.sleep(30)
                
                return result
                
            except Exception as e:
                return {"status": "error", "error": f"Failed to launch on Seqera: {str(e)}"}
        
        else:
            # Local execution
            nf_check = check_nextflow_installed()
            if nf_check["status"] != "ok":
                return {"status": "error", "error": "Nextflow not installed"}
            
            # Create input CSV
            timestamp = generate_timestamp()
            input_csv = WORKSPACE_DIR / f"sra_ids_{timestamp}.csv"
            with open(input_csv, 'w') as f:
                for acc_id in acc_list:
                    f.write(f"{acc_id}\n")
            
            # Prepare output directory
            output_path = WORKSPACE_DIR / output_location
            output_path.mkdir(parents=True, exist_ok=True)
            
            # Run fetchngs locally
            logger.info(f"Running fetchngs for {len(acc_list)} accession(s) locally...")
            cmd = [
                "nextflow", "run", "nf-core/fetchngs",
                "-profile", "singularity",
                "--input", str(input_csv),
                "--outdir", str(output_path),
                "--download_method", download_method
            ]
            
            result = await async_run_subprocess(cmd, timeout=7200, cwd=WORKSPACE_DIR)
            
            if not result["success"]:
                return {
                    "status": "error",
                    "error": f"Fetchngs failed: {result.get('stderr', 'Unknown error')}"
                }
            
            # Find samplesheet
            samplesheet_path = output_path / "samplesheet" / "samplesheet.csv"
            if not samplesheet_path.exists():
                alt_paths = list(output_path.rglob("samplesheet.csv"))
                samplesheet_path = alt_paths[0] if alt_paths else None
            
            if not samplesheet_path:
                return {
                    "status": "error",
                    "error": "Samplesheet not found in output"
                }
            
            return {
                "status": "success",
                "message": f"✅ Successfully fetched {len(acc_list)} SRA accession(s)",
                "accession_ids": acc_list,
                "output_location": get_relative_path(output_path),
                "samplesheet_path": get_relative_path(samplesheet_path),
                "execution_mode": "local"
            }
    
    except Exception as e:
        logger.error(f"Error in fetch_sra_data: {e}", exc_info=True)
        return {"status": "error", "error": str(e)}

# ============================================================================
# TOOL 3: UPLOAD TO CLOUD
# ============================================================================

@mcp.tool
@return_as_dict
async def upload_to_cloud(
    files: Union[str, List[str]],
    destination: str,
    make_public: bool = False
) -> Dict[str, Any]:
    """
    Upload files to cloud storage (S3 or GCS).
    
    Auto-detects destination type from URL prefix:
    - s3://... → AWS S3
    - gs://... → Google Cloud Storage
    
    Args:
        files: Single file path or list of paths
            - Can be individual files or directories (directories are expanded)
            - Paths relative to workspace or absolute
        destination: Cloud storage path
            - S3: "s3://bucket/path/"
            - GCS: "gs://bucket/path/"
        make_public: Make uploaded files publicly readable (default: False)
    
    Returns:
        Dict with status, uploaded_count, file details
    
    Example:
        upload_to_cloud(
            files=["data/sample1_R1.fastq.gz", "data/sample1_R2.fastq.gz"],
            destination="s3://my-bucket/methylseq-data/"
        )
    """
    try:
        # Determine storage type
        if destination.startswith("s3://"):
            storage_type = "s3"
        elif destination.startswith("gs://"):
            storage_type = "gcs"
        else:
            return {"status": "error", "error": "destination must start with s3:// or gs://"}
        
        # Normalize files to list
        file_list = [files] if isinstance(files, str) else files
        
        # Expand directories
        expanded_files = []
        for path_str in file_list:
            local_path = WORKSPACE_DIR / path_str if not Path(path_str).is_absolute() else Path(path_str)
            if local_path.is_dir():
                expanded_files.extend([str(p) for p in local_path.rglob('*') if p.is_file()])
            else:
                expanded_files.append(path_str)
        
        if not expanded_files:
            return {"status": "error", "error": "No files provided"}
        
        if storage_type == "s3":
            # S3 upload
            try:
                import boto3
                from urllib.parse import urlparse
            except ImportError:
                return {"status": "error", "error": "boto3 not installed", "solution": "pip install boto3"}
            
            parsed = urlparse(destination)
            bucket_name = parsed.netloc
            base_key_prefix = parsed.path.lstrip('/')
            
            s3_client = boto3.client('s3')
            extra_args = {'ACL': 'public-read'} if make_public else None
            
            results = []
            uploaded_count = 0
            total_size_mb = 0.0
            
            for local_path_str in expanded_files:
                local_file = WORKSPACE_DIR / local_path_str if not Path(local_path_str).is_absolute() else Path(local_path_str)
                
                if not local_file.exists():
                    results.append({"file": local_path_str, "status": "failed", "error": "File not found"})
                    continue
                
                # Determine S3 key
                is_directory_upload = len(expanded_files) > 1 or destination.endswith('/')
                if is_directory_upload:
                    clean_prefix = base_key_prefix.rstrip('/')
                    key = f"{clean_prefix}/{local_file.name}" if clean_prefix else local_file.name
                else:
                    key = base_key_prefix
                
                try:
                    s3_client.upload_file(str(local_file), bucket_name, key, ExtraArgs=extra_args)
                    size_mb = local_file.stat().st_size / (1024 * 1024)
                    total_size_mb += size_mb
                    uploaded_count += 1
                    
                    results.append({
                        "file": local_path_str,
                        "s3_dest": f"s3://{bucket_name}/{key}",
                        "status": "success",
                        "size_mb": round(size_mb, 2)
                    })
                except Exception as e:
                    results.append({"file": local_path_str, "status": "failed", "error": str(e)})
            
            status = "success" if uploaded_count == len(expanded_files) else "partial_success" if uploaded_count > 0 else "error"
            
            return {
                "status": status,
                "storage_type": "s3",
                "uploaded_count": uploaded_count,
                "failed_count": len(expanded_files) - uploaded_count,
                "total_size_mb": round(total_size_mb, 2),
                "destination_bucket": bucket_name,
                "public": make_public,
                "details": results
            }
        
        else:
            # GCS upload
            try:
                from google.cloud import storage
                from urllib.parse import urlparse
            except ImportError:
                return {"status": "error", "error": "google-cloud-storage not installed", "solution": "pip install google-cloud-storage"}
            
            parsed = urlparse(destination)
            bucket_name = parsed.netloc
            base_blob_prefix = parsed.path.lstrip('/')
            
            client = storage.Client()
            bucket = client.bucket(bucket_name)
            
            results = []
            uploaded_count = 0
            total_size_mb = 0.0
            
            for local_path_str in expanded_files:
                local_file = WORKSPACE_DIR / local_path_str if not Path(local_path_str).is_absolute() else Path(local_path_str)
                
                if not local_file.exists():
                    results.append({"file": local_path_str, "status": "failed", "error": "File not found"})
                    continue
                
                is_directory_upload = len(expanded_files) > 1 or destination.endswith('/')
                if is_directory_upload:
                    clean_prefix = base_blob_prefix.rstrip('/')
                    blob_name = f"{clean_prefix}/{local_file.name}" if clean_prefix else local_file.name
                else:
                    blob_name = base_blob_prefix
                
                try:
                    blob = bucket.blob(blob_name)
                    blob.upload_from_filename(str(local_file))
                    
                    if make_public:
                        blob.make_public()
                    
                    size_mb = local_file.stat().st_size / (1024 * 1024)
                    total_size_mb += size_mb
                    uploaded_count += 1
                    
                    results.append({
                        "file": local_path_str,
                        "gcs_dest": f"gs://{bucket_name}/{blob_name}",
                        "status": "success",
                        "size_mb": round(size_mb, 2)
                    })
                except Exception as e:
                    results.append({"file": local_path_str, "status": "failed", "error": str(e)})
            
            status = "success" if uploaded_count == len(expanded_files) else "partial_success" if uploaded_count > 0 else "error"
            
            return {
                "status": status,
                "storage_type": "gcs",
                "uploaded_count": uploaded_count,
                "failed_count": len(expanded_files) - uploaded_count,
                "total_size_mb": round(total_size_mb, 2),
                "destination_bucket": bucket_name,
                "public": make_public,
                "details": results
            }
    
    except Exception as e:
        logger.error(f"Error in upload_to_cloud: {e}", exc_info=True)
        return {"status": "error", "error": str(e)}

# ============================================================================
# TOOL 4: RUN METHYLSEQ PIPELINE
# ============================================================================

@mcp.tool
@return_as_dict
async def run_methylseq_pipeline(
    samplesheet: str,
    output_dir: str,
    execution_mode: str = "cloud",
    genome: Optional[str] = None,
    fasta: Optional[str] = None,
    aligner: str = "bismark",
    non_directional: bool = False,
    library_type: Optional[str] = None,
    clip_r1: int = 0,
    clip_r2: int = 0,
    three_prime_clip_r1: int = 0,
    three_prime_clip_r2: int = 0,
    skip_trimming: bool = False,
    ignore_r1: int = 0,
    ignore_r2: int = 2,
    ignore_3prime_r1: int = 0,
    ignore_3prime_r2: int = 2,
    comprehensive: bool = False,
    cytosine_report: bool = True,
    min_depth: int = 0,
    workspace_id: Optional[int] = None,
    compute_env_id: Optional[str] = None,
    work_dir: Optional[str] = None,
    max_cpus: Optional[int] = None,
    max_memory: Optional[str] = None,
    run_name: Optional[str] = None,
    resume: bool = False,
    session_id: Optional[str] = None,
    revision: Optional[str] = "4.2.0"
) -> Dict[str, Any]:
    """
    Run nf-core/methylseq pipeline in cloud or locally.
    
    CLOUD MODE (recommended):
    - Runs on Seqera Platform (AWS Batch)
    - Scalable compute resources
    - Handles large datasets efficiently
    - Requires: samplesheet with S3 paths, output_dir as S3 path
    
    LOCAL MODE:
    - Runs on local machine with Singularity
    - For testing or small datasets only
    - Requires: Nextflow and Singularity installed
    
    Args:
        samplesheet: Path to samplesheet CSV
        execution_mode: "cloud" (recommended) or "local"
        output_dir: Output directory (S3 path for cloud, local path for local)
        genome: iGenomes reference (e.g., "GRCh38", "GRCm39")
        fasta: Custom reference FASTA
        aligner: "bismark" (default), "bwameth", or "bismark_hisat"
        non_directional: True for non-directional libraries
        library_type: "rrbs", "pbat", "em_seq", "single_cell", "accel", "zymo"
        clip_r1/r2: Bases to clip from 5' end
        three_prime_clip_r1/r2: Bases to clip from 3' end
        skip_trimming: Skip adapter trimming
        ignore_r1/r2: Ignore methylation in first N bases (M-bias correction)
        ignore_3prime_r1/r2: Ignore methylation in last N bases
        comprehensive: Generate comprehensive reports
        cytosine_report: Generate per-cytosine reports
        min_depth: Minimum coverage for reporting
        workspace_id: Seqera workspace (cloud mode, optional if env var set)
        compute_env_id: Compute environment (cloud mode, optional if env var set)
        work_dir: Scratch directory (cloud mode)
        max_cpus: Maximum CPUs (local mode)
        max_memory: Maximum memory (local mode, e.g., "128.GB")
        run_name: Custom run name
        resume: Resume from previous run
        session_id: Session ID to resume from (get from get_pipeline_status)
        revision: Nextflow pipeline revision to run (e.g., "4.2.0")
    
    Returns:
        Dict with workflow_id, status, monitor_url (cloud) or log_file (local)
    """
    try:
        if genome and fasta:
            return {
                "status": "error",
                "error": "Provide either genome or fasta, not both.",
            }
        
        if not genome and not fasta:
            return {
                "status": "error",
                "error": "A reference is required: provide genome or fasta.",
            }

        if execution_mode == "cloud":
            # Cloud execution via Seqera
            config = validate_seqera_config(workspace_id, compute_env_id)
            if not config["valid"]:
                return {"status": "error", **config}
            
            # Validate samplesheet exists
            samplesheet_path = Path(samplesheet) if not samplesheet.startswith("s3://") else None
            if samplesheet_path and not samplesheet_path.exists():
                return {"status": "error", "error": f"Samplesheet not found: {samplesheet}"}
            
            # Build parameters
            params = {}
            
            if samplesheet.startswith("s3://"):
                params["input"] = samplesheet
            else:
                # Upload samplesheet to S3 if it's local
                if not output_dir.startswith("s3://"):
                    return {"status": "error", "error": "output_dir must be S3 path for cloud execution"}
                
                upload_result = await upload_to_cloud(files=[samplesheet], destination=output_dir + "/input/")
                if upload_result["status"] != "success":
                    return {"status": "error", "error": "Failed to upload samplesheet"}
                params["input"] = upload_result["details"][0]["s3_dest"]
            
            params["outdir"] = output_dir
            
            if genome:
                params["genome"] = genome
            if fasta:
                params["fasta"] = fasta
                params["igenomes_ignore"] = True
                params["igenomes_base"] = "./"
            if aligner != "bismark":
                params["aligner"] = aligner
            if non_directional:
                params["non_directional"] = True
            if library_type:
                params[library_type] = True
            
            # Trimming parameters
            if clip_r1 > 0:
                params["clip_r1"] = clip_r1
            if clip_r2 > 0:
                params["clip_r2"] = clip_r2
            if three_prime_clip_r1 > 0:
                params["three_prime_clip_r1"] = three_prime_clip_r1
            if three_prime_clip_r2 > 0:
                params["three_prime_clip_r2"] = three_prime_clip_r2
            if skip_trimming:
                params["skip_trimming"] = True
            
            # M-bias correction
            if ignore_r1 > 0:
                params["ignore_r1"] = ignore_r1
            if ignore_r2 != 2:
                params["ignore_r2"] = ignore_r2
            if ignore_3prime_r1 > 0:
                params["ignore_3prime_r1"] = ignore_3prime_r1
            if ignore_3prime_r2 != 2:
                params["ignore_3prime_r2"] = ignore_3prime_r2
            
            # Output options
            if comprehensive:
                params["comprehensive"] = True
            if not cytosine_report:
                params["cytosine_report"] = False
            if min_depth > 0:
                params["min_depth"] = min_depth
            
            # Resource limits
            if max_memory:
                params["max_memory"] = max_memory
            if max_cpus:
                params["max_cpus"] = max_cpus
            
            # Launch configuration
            timestamp = generate_timestamp()
            run_name = run_name or f"methylseq_{timestamp}"
            
            launch_config = {
                "computeEnvId": config["compute_env_id"],
                "pipeline": "nf-core/methylseq",
                "revision": revision or "2.6.0",
                "runName": run_name,
                "workDir": work_dir or (output_dir.rstrip('/') + "/work"),
                "configProfiles": [],
                "paramsText": json.dumps(params, indent=2)
            }
            
            if resume and session_id:
                launch_config["resume"] = True
                launch_config["sessionId"] = session_id
            elif resume:
                launch_config["resume"] = True
            
            try:
                client = SeqeraClient()
                response = client._request(
                    "POST",
                    f"/workflow/launch?workspaceId={config['workspace_id']}",
                    json={"launch": launch_config}
                )
                
                workflow_id = response.get("workflowId")
                if not workflow_id:
                    return {"status": "error", "error": "No workflow ID returned"}
                
                monitor_url = f"https://cloud.seqera.io/orgs/{config['workspace_id']}/watch/{workflow_id}"
                
                return {
                    "status": "success",
                    "message": "✅ Pipeline launched successfully on Seqera Platform",
                    "workflow_id": workflow_id,
                    "run_name": run_name,
                    "workspace_id": config["workspace_id"],
                    "monitor_url": monitor_url,
                    "output_directory": output_dir,
                    "execution_mode": "cloud",
                    "next_steps": [
                        f"Monitor at: {monitor_url}",
                        f"Check status: get_pipeline_status(workflow_id='{workflow_id}')"
                    ]
                }
            
            except Exception as e:
                return {"status": "error", "error": f"Failed to launch pipeline: {str(e)}"}
        
        else:
            # Local execution
            nf_check = check_nextflow_installed()
            if nf_check["status"] != "ok":
                return {"status": "error", "error": "Nextflow not installed", "solution": "Install: curl -s https://get.nextflow.io | bash"}
            
            sing_check = check_singularity_installed()
            if sing_check["status"] != "ok":
                return {"status": "error", "error": "Singularity/Apptainer not installed"}
            
            # Validate samplesheet
            samplesheet_path = WORKSPACE_DIR / samplesheet if not Path(samplesheet).is_absolute() else Path(samplesheet)
            if not samplesheet_path.exists():
                return {"status": "error", "error": f"Samplesheet not found: {samplesheet}"}
            
            # Setup configuration
            timestamp = generate_timestamp()
            output_path = WORKSPACE_DIR / output_dir
            output_path.mkdir(parents=True, exist_ok=True)
            
            run_config_dir = CONFIGS_DIR / f"run_{timestamp}"
            run_config_dir.mkdir(parents=True, exist_ok=True)
            
            # Build parameters for params.json
            params = {
                "input": str(samplesheet_path),
                "outdir": str(output_path),
                "aligner": aligner
            }
            
            if genome:
                params["genome"] = genome
            if fasta:
                params["fasta"] = fasta
                params["igenomes_ignore"] = True
                params["igenomes_base"] = "./"
            if non_directional:
                params["non_directional"] = True
            if library_type:
                params[library_type] = True
            
            # Trimming parameters
            if clip_r1 > 0:
                params["clip_r1"] = clip_r1
            if clip_r2 > 0:
                params["clip_r2"] = clip_r2
            if three_prime_clip_r1 > 0:
                params["three_prime_clip_r1"] = three_prime_clip_r1
            if three_prime_clip_r2 > 0:
                params["three_prime_clip_r2"] = three_prime_clip_r2
            if skip_trimming:
                params["skip_trimming"] = True
            
            # M-bias correction
            if ignore_r1 > 0:
                params["ignore_r1"] = ignore_r1
            if ignore_r2 != 2:
                params["ignore_r2"] = ignore_r2
            if ignore_3prime_r1 > 0:
                params["ignore_3prime_r1"] = ignore_3prime_r1
            if ignore_3prime_r2 != 2:
                params["ignore_3prime_r2"] = ignore_3prime_r2
            
            # Output options
            if comprehensive:
                params["comprehensive"] = True
            if not cytosine_report:
                params["cytosine_report"] = False
            if min_depth > 0:
                params["min_depth"] = min_depth
            
            # Write parameters file
            params_file = run_config_dir / "params.json"
            with open(params_file, 'w') as f:
                json.dump(params, f, indent=2)
            
            logger.info(f"✓ Parameters file: {params_file}")
            
            # Create Nextflow config with proper resource limits
            # Set defaults if not provided
            mem_limit = max_memory or "128.GB"
            cpu_limit = max_cpus or 16
            
            nextflow_config = run_config_dir / "nextflow.config"
            config_content = f"""
// Nextflow configuration for local execution
workflow.containerEngine = 'singularity'

// Nextflow 24.04+ resourceLimits directive
// This enforces absolute maximum resources at the process level
process {{
    resourceLimits = [
        memory: '{mem_limit}',
        cpus: {cpu_limit},
        time: '24.h'
    ]
    
    // Override process labels with fixed resource limits
    withLabel: 'process_low' {{
        cpus   = {{ Math.min(2, {cpu_limit}) }}
        memory = {{ 12.GB }}
        time   = {{ 4.h }}
    }}
    withLabel: 'process_medium' {{
        cpus   = {{ Math.min(6, {cpu_limit}) }}
        memory = {{ '{mem_limit}' }}
        time   = {{ 8.h }}
    }}
    withLabel: 'process_high' {{
        cpus   = {{ {cpu_limit} }}
        memory = {{ '{mem_limit}' }}
        time   = {{ 16.h }}
    }}
    withLabel: 'process_long' {{
        time   = {{ 20.h }}
    }}
}}
"""
            
            with open(nextflow_config, 'w') as f:
                f.write(config_content)
            
            logger.info(f"✓ Nextflow config: {nextflow_config}")
            
            log_file = LOGS_DIR / f"methylseq_{timestamp}.log"
            work_dir = WORKSPACE_DIR / "work" / "methylseq"
            work_dir.mkdir(parents=True, exist_ok=True)
            
            cmd = [
                "nextflow", "run", "nf-core/methylseq",
                "-params-file", str(params_file),
                "-c", str(nextflow_config),
                "-profile", "singularity",
                "-w", str(work_dir)
            ]
            
            if revision:
                cmd.extend(["-r", revision])
            
            if resume:
                cmd.append("-resume")
            
            logger.info("⚡ Running methylseq pipeline locally")
            logger.info(f"Command: {' '.join(cmd)}")
            
            # Run pipeline (async to avoid blocking the event loop)
            nxf_env = {**os.environ, "NXF_SINGULARITY_CACHEDIR": str(NXF_SINGULARITY_CACHEDIR)}
            with open(log_file, 'w') as log_fh:
                log_fh.write(f"Methylseq Pipeline Execution\n")
                log_fh.write(f"Started: {datetime.now().isoformat()}\n")
                log_fh.write(f"Command: {' '.join(cmd)}\n")
                log_fh.write("=" * 80 + "\n\n")
                log_fh.flush()

            process = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                cwd=str(WORKSPACE_DIR),
                env=nxf_env,
            )

            with open(log_file, 'a') as log_fh:
                async for raw_line in process.stdout:
                    line = raw_line.decode(errors="replace")
                    log_fh.write(line)
                    log_fh.flush()
                    if any(x in line for x in ["ERROR", "WARN", "Completed", "Failed"]):
                        logger.info(line.rstrip())

            return_code = await process.wait()

            with open(log_file, 'a') as log_fh:
                log_fh.write("\n" + "=" * 80 + "\n")
                log_fh.write(f"Finished: {datetime.now().isoformat()}\n")
                log_fh.write(f"Exit code: {return_code}\n")
            
            if return_code == 0:
                return {
                    "status": "success",
                    "message": "Pipeline completed successfully",
                    "output_directory": get_relative_path(output_path),
                    "log_file": get_relative_path(log_file),
                    "config_directory": get_relative_path(run_config_dir),
                    "execution_mode": "local",
                    "exit_code": return_code,
                    "timestamp": timestamp
                }
            else:
                return {
                    "status": "failed",
                    "message": f"Pipeline failed with exit code {return_code}",
                    "log_file": get_relative_path(log_file),
                    "config_directory": get_relative_path(run_config_dir),
                    "execution_mode": "local",
                    "exit_code": return_code,
                    "timestamp": timestamp,
                    "hint": "Check the log file for detailed error messages"
                }
    
    except Exception as e:
        logger.error(f"Error in run_methylseq_pipeline: {e}", exc_info=True)
        return {"status": "error", "error": str(e)}

# ============================================================================
# TOOL 5: GET PIPELINE STATUS
# ============================================================================

@mcp.tool
@return_as_dict
async def get_pipeline_status(
    workflow_id: Optional[str] = None,
    workspace_id: Optional[int] = None,
    api_token: Optional[str] = None,
    api_url: Optional[str] = None,
    check_local: bool = False
) -> Dict[str, Any]:
    """
    Get comprehensive status of pipeline execution (cloud or local).
    
    For cloud workflows: Returns detailed Seqera workflow status including
    session_id needed for resume operations.
    
    For local environment: Returns Nextflow and Singularity installation status.
    
    Args:
        workflow_id: Seqera workflow ID (required for cloud status)
        workspace_id: Workspace ID (optional if env var set)
        api_token: API token (optional if env var set)
        api_url: API URL (optional if env var set)
        check_local: Check local environment instead of workflow status
    
    Returns:
        Dict with comprehensive workflow or environment status
    """
    try:
        if check_local:
            # Check local environment
            nf_status = check_nextflow_installed()
            sing_status = check_singularity_installed()
            
            pipelines = []
            if PIPELINES_DIR.exists():
                for pipeline_dir in PIPELINES_DIR.iterdir():
                    if pipeline_dir.is_dir() and (pipeline_dir / "main.nf").exists():
                        pipelines.append(pipeline_dir.name)
            
            disk_info = shutil.disk_usage(WORKSPACE_DIR)
            
            return {
                "status": "success",
                "environment_type": "local",
                "workspace": str(WORKSPACE_DIR),
                "nextflow": nf_status,
                "singularity": sing_status,
                "available_pipelines": pipelines,
                "disk_space_gb": {
                    "free": round(disk_info.free / (1024**3), 2),
                    "total": round(disk_info.total / (1024**3), 2)
                }
            }
        
        # Check cloud workflow status
        if not workflow_id:
            return {"status": "error", "error": "workflow_id required for cloud status check"}
        
        config = validate_seqera_config(workspace_id)
        if not config["valid"]:
            return {"status": "error", **config}
        
        try:
            client = SeqeraClient(api_token=api_token, api_url=api_url)
            workflow = client.get_workflow_status(workflow_id, config["workspace_id"])
            
            return {
                "status": "success",
                "workflow_id": workflow_id,
                "run_name": workflow.get("runName"),
                "workflow_status": workflow.get("status"),
                "progress": workflow.get("progress", 0),
                
                # Timing
                "start_time": workflow.get("start"),
                "submit_time": workflow.get("submit"),
                "complete_time": workflow.get("complete"),
                "duration": workflow.get("duration"),
                
                # Critical for resume
                "session_id": workflow.get("sessionId"),
                "nextflow_id": workflow.get("sessionId"),
                
                # Environment
                "compute_env_id": workflow.get("computeEnv", {}).get("id"),
                "compute_env_name": workflow.get("computeEnv", {}).get("name"),
                
                # Exit status and errors
                "exit_status": workflow.get("exitStatus"),
                "error_message": workflow.get("errorMessage"),
                "error_report": workflow.get("errorReport"),
                
                # Directories
                "work_dir": workflow.get("workDir"),
                "project_dir": workflow.get("projectDir"),
                "launch_dir": workflow.get("launchDir"),
                
                # Pipeline info
                "pipeline": workflow.get("pipeline"),
                "revision": workflow.get("revision"),
                "config_profiles": workflow.get("configProfiles", []),
                
                # Resumability
                "can_resume": workflow.get("sessionId") is not None,
                "resume_hint": f"Use session_id='{workflow.get('sessionId')}' to resume this run" if workflow.get("sessionId") else None
            }
        except Exception as e:
            return {"status": "error", "error": str(e)}
    
    except Exception as e:
        logger.error(f"Error in get_pipeline_status: {e}", exc_info=True)
        return {"status": "error", "error": str(e)}

# ============================================================================
# TOOL 6: LIST AVAILABLE RESOURCES
# ============================================================================

@mcp.tool
@return_as_dict
async def list_available_resources(
    api_token: Optional[str] = None,
    api_url: Optional[str] = None
) -> Dict[str, Any]:
    """
    List all available Seqera Platform resources organized by organization.
    
    Shows:
    - All organizations with their workspaces
    - Compute environments in each workspace
    - Current environment variable configuration
    
    Args:
        api_token: API token (optional if TOWER_ACCESS_TOKEN env var set)
        api_url: API URL (optional if TOWER_API_ENDPOINT env var set)
    
    Returns:
        Dict with organizations, workspaces, compute environments, and configuration status
    """
    try:
        client = SeqeraClient(api_token=api_token, api_url=api_url)
        
        # Get all raw workspace data
        raw_list = client.get_workspaces()
        
        # Build organizations dictionary keyed by orgName
        organizations = {}
        total_workspaces = 0
        
        for item in raw_list:
            org_name = item.get("orgName")
            workspace_id = item.get("workspaceId")
            
            # Initialize organization if not exists
            if org_name not in organizations:
                organizations[org_name] = {
                    "org_id": item.get("orgId"),
                    "org_type": item.get("orgType"),
                    "org_logo_url": item.get("orgLogoUrl"),
                    "roles": item.get("roles", []),
                    "workspaces": []
                }
            
            # Only process items with workspaceId (filter out org-only entries)
            if workspace_id:
                ws_info = {
                    "id": workspace_id,
                    "name": item.get("workspaceName"),
                    "full_name": item.get("workspaceFullName"),
                    "visibility": item.get("visibility"),
                    "compute_envs": []
                }
                
                # Get compute environments for this workspace
                try:
                    compute_envs = client.get_compute_envs(workspace_id)
                    ws_info["compute_envs"] = [
                        {
                            "id": env.get("id"),
                            "name": env.get("name"),
                            "platform": env.get("platform"),
                            "status": env.get("status"),
                            "primary": env.get("primary", False)
                        }
                        for env in compute_envs
                    ]
                except Exception as e:
                    ws_info["compute_envs_error"] = str(e)
                    logger.error(f"Failed to fetch compute envs for workspace {workspace_id}: {str(e)}")
                
                organizations[org_name]["workspaces"].append(ws_info)
                total_workspaces += 1
        
        # Check environment configuration
        env_config = {
            "workspace_id_set": bool(SEQERA_WORKSPACE_ID),
            "workspace_id_value": SEQERA_WORKSPACE_ID,
            "compute_env_id_set": bool(SEQERA_COMPUTE_ENV_ID),
            "compute_env_id_value": SEQERA_COMPUTE_ENV_ID,
            "api_token_set": bool(SEQERA_API_TOKEN)
        }
        
        return {
            "status": "success",
            "organization_count": len(organizations),
            "total_workspaces": total_workspaces,
            "organizations": organizations,
            "environment_configuration": env_config,
            "help": "Set SEQERA_WORKSPACE_ID and SEQERA_COMPUTE_ENV_ID in .env to use as defaults"
        }
    
    except Exception as e:
        return {"status": "error", "error": str(e)}

# ============================================================================
# TOOL 7: MANAGE PIPELINE
# ============================================================================

@mcp.tool
@return_as_dict
async def manage_pipeline(
    action: str,
    workflow_id: Optional[str] = None,
    workspace_id: Optional[int] = None,
    before_date: Optional[str] = None,
    api_token: Optional[str] = None,
    api_url: Optional[str] = None
) -> Dict[str, Any]:
    """
    Manage pipeline operations: cancel workflows or clean Nextflow cache.
    
    Actions:
    - "cancel": Cancel a running Seqera workflow
    - "clean": Clean Nextflow work and cache directories
    
    Args:
        action: Operation to perform ("cancel" or "clean")
        workflow_id: Workflow ID (required for cancel)
        workspace_id: Workspace ID (required for cancel, optional if env var set)
        before_date: Clean files before this date (optional, for clean action)
        api_token: API token (optional)
        api_url: API URL (optional)
    
    Returns:
        Dict with operation status and details
    
    Examples:
        # Cancel a workflow
        manage_pipeline(action="cancel", workflow_id="abc123")
        
        # Clean Nextflow cache
        manage_pipeline(action="clean")
        
        # Clean files before specific date
        manage_pipeline(action="clean", before_date="2024-01-01")
    """
    try:
        if action == "cancel":
            if not workflow_id:
                return {"status": "error", "error": "workflow_id required for cancel action"}
            
            config = validate_seqera_config(workspace_id)
            if not config["valid"]:
                return {"status": "error", **config}
            
            try:
                client = SeqeraClient(api_token=api_token, api_url=api_url)
                client.cancel_workflow(workflow_id, config["workspace_id"])
                return {
                    "status": "success",
                    "action": "cancel",
                    "message": f"Workflow {workflow_id} cancelled",
                    "workflow_id": workflow_id
                }
            except Exception as e:
                return {"status": "error", "action": "cancel", "error": str(e)}
        
        elif action == "clean":
            # Check if Nextflow is installed
            nf_check = check_nextflow_installed()
            if nf_check["status"] != "ok":
                return {"status": "error", "error": "Nextflow not installed"}
            
            cmd = ["nextflow", "clean", "-f"]
            if before_date:
                cmd.extend(["-before", before_date])
            
            result = await async_run_subprocess(cmd, timeout=60, cwd=WORKSPACE_DIR)
            
            return {
                "status": "success" if result["success"] else "failed",
                "action": "clean",
                "details": result.get("stdout", ""),
                "exit_code": result.get("returncode", -1)
            }
        
        else:
            return {"status": "error", "error": f"Invalid action: {action}. Use 'cancel' or 'clean'"}
    
    except Exception as e:
        logger.error(f"Error in manage_pipeline: {e}", exc_info=True)
        return {"status": "error", "error": str(e)}

# ============================================================================
# TOOL 8: VALIDATE ENVIRONMENT
# ============================================================================

@mcp.tool
@return_as_dict
async def validate_environment(
    check_local: bool = True,
    check_cloud: bool = True,
    verbose: bool = False
) -> Dict[str, Any]:
    """
    Comprehensive pre-flight checks for methylation pipeline execution.
    
    Validates all dependencies and credentials needed for running pipelines.
    Use this BEFORE attempting to run pipelines to catch configuration issues early.
    
    Args:
        check_local: Check local execution requirements (Nextflow, Singularity)
        check_cloud: Check cloud execution requirements (Seqera, AWS)
        verbose: Include detailed diagnostic information
    
    Returns:
        Dict with:
        - overall_status: "ready", "partial", or "not_ready"
        - local_execution: Local environment status
        - cloud_execution: Cloud environment status
        - recommendations: List of actions to fix issues
        - environment_summary: What execution modes are available
    """
    try:
        results = {
            "overall_status": "checking",
            "local_execution": {},
            "cloud_execution": {},
            "recommendations": [],
            "timestamp": datetime.now().isoformat()
        }
        
        if check_local:
            # Check Nextflow
            nf_status = check_nextflow_installed()
            results["local_execution"]["nextflow"] = {
                "available": nf_status["status"] == "ok",
                "version": nf_status.get("version"),
                "error": nf_status.get("error")
            }
            
            # Check Singularity/Apptainer
            sing_status = check_singularity_installed()
            results["local_execution"]["container_runtime"] = {
                "available": sing_status["status"] == "ok",
                "command": sing_status.get("command"),
                "version": sing_status.get("version"),
                "error": sing_status.get("error")
            }
            
            # Check disk space
            disk_info = shutil.disk_usage(WORKSPACE_DIR)
            results["local_execution"]["disk_space"] = {
                "free_gb": round(disk_info.free / (1024**3), 2),
                "total_gb": round(disk_info.total / (1024**3), 2),
                "sufficient": disk_info.free > 50 * 1024**3
            }
            
            if not results["local_execution"]["nextflow"]["available"]:
                results["recommendations"].append({
                    "issue": "Nextflow not installed",
                    "action": "Install Nextflow: curl -s https://get.nextflow.io | bash",
                    "priority": "high"
                })
            
            if not results["local_execution"]["container_runtime"]["available"]:
                results["recommendations"].append({
                    "issue": "Singularity/Apptainer not installed",
                    "action": "Install Singularity or Apptainer for containerized execution",
                    "priority": "high",
                    "docs": "https://apptainer.org/docs/admin/main/installation.html"
                })
            
            if not results["local_execution"]["disk_space"]["sufficient"]:
                results["recommendations"].append({
                    "issue": "Low disk space",
                    "action": f"Free up disk space. Current: {results['local_execution']['disk_space']['free_gb']}GB, Recommended: >50GB",
                    "priority": "medium"
                })
        
        if check_cloud:
            # Check Seqera credentials
            seqera_token = os.environ.get("TOWER_ACCESS_TOKEN")
            seqera_workspace = os.environ.get("SEQERA_WORKSPACE_ID")
            seqera_compute = os.environ.get("SEQERA_COMPUTE_ENV_ID")
            
            results["cloud_execution"]["seqera"] = {
                "api_token_set": bool(seqera_token),
                "workspace_id_set": bool(seqera_workspace),
                "compute_env_id_set": bool(seqera_compute),
                "fully_configured": all([seqera_token, seqera_workspace, seqera_compute])
            }
            
            # Check AWS credentials
            aws_access = os.environ.get("AWS_ACCESS_KEY_ID")
            aws_secret = os.environ.get("AWS_SECRET_ACCESS_KEY")
            
            results["cloud_execution"]["aws"] = {
                "credentials_set": bool(aws_access and aws_secret),
                "access_key_set": bool(aws_access),
                "secret_key_set": bool(aws_secret)
            }
            
            # Test Seqera connection if configured
            if results["cloud_execution"]["seqera"]["fully_configured"]:
                try:
                    client = SeqeraClient()
                    workspaces = client.get_workspaces()
                    results["cloud_execution"]["seqera"]["connection_test"] = {
                        "status": "success",
                        "workspace_count": len(workspaces)
                    }
                except Exception as e:
                    results["cloud_execution"]["seqera"]["connection_test"] = {
                        "status": "failed",
                        "error": str(e)
                    }
                    results["recommendations"].append({
                        "issue": "Cannot connect to Seqera Platform",
                        "action": "Check TOWER_ACCESS_TOKEN is valid",
                        "priority": "high",
                        "error": str(e)
                    })
            else:
                missing_vars = []
                if not seqera_token:
                    missing_vars.append("TOWER_ACCESS_TOKEN")
                if not seqera_workspace:
                    missing_vars.append("SEQERA_WORKSPACE_ID")
                if not seqera_compute:
                    missing_vars.append("SEQERA_COMPUTE_ENV_ID")
                
                results["recommendations"].append({
                    "issue": "Seqera Platform not configured",
                    "action": f"Set environment variables: {', '.join(missing_vars)}",
                    "priority": "high",
                    "docs": "Add to .env file in workspace directory"
                })
            
            if not results["cloud_execution"]["aws"]["credentials_set"]:
                results["recommendations"].append({
                    "issue": "AWS credentials not configured",
                    "action": "Set AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY environment variables",
                    "priority": "medium",
                    "note": "Required for S3 file uploads and some Seqera compute environments"
                })
        
        # Determine overall status
        local_ready = (check_local and 
                      results["local_execution"].get("nextflow", {}).get("available") and
                      results["local_execution"].get("container_runtime", {}).get("available"))
        
        cloud_ready = (check_cloud and 
                      results["cloud_execution"].get("seqera", {}).get("fully_configured"))
        
        if local_ready and cloud_ready:
            results["overall_status"] = "ready"
            results["environment_summary"] = "✅ Both local and cloud execution available"
        elif local_ready or cloud_ready:
            results["overall_status"] = "partial"
            if local_ready:
                results["environment_summary"] = "✅ Local execution available, ⚠️ cloud needs configuration"
            else:
                results["environment_summary"] = "✅ Cloud execution available, ⚠️ local needs dependencies"
        else:
            results["overall_status"] = "not_ready"
            results["environment_summary"] = "❌ Neither local nor cloud execution configured"
            results["recommendations"].insert(0, {
                "issue": "No execution environment available",
                "action": "Configure either local dependencies or Seqera Platform credentials",
                "priority": "critical"
            })
        
        return results
    
    except Exception as e:
        logger.error(f"Error in validate_environment: {e}", exc_info=True)
        return {"status": "error", "error": str(e)}

# ============================================================================
# SERVER STARTUP
# ============================================================================

if __name__ == "__main__":
    port = None
    if "MCP_PORT" in os.environ:
        port = int(os.environ["MCP_PORT"])
    elif "FASTMCP_PORT" in os.environ:
        port = int(os.environ["FASTMCP_PORT"])
    elif len(sys.argv) == 2:
        port = int(sys.argv[1])
    else:
        logger.error("No port specified")
        sys.exit(1)
    
    logger.info(f"Starting Nextflow Methylseq MCP Server on port {port}")
    logger.info(f"Tools available: 8 core tools for methylation analysis")
    mcp.run(transport="streamable-http", host="0.0.0.0", port=port, path="/mcp")
