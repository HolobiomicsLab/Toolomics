# Nextflow MCP Server


## Overview

The Nextflow MCP Server is a streamlined Model Context Protocol (MCP) server designed for DNA methylation sequencing analysis workflows (`nf-core/methylseq` and `nf-core/fetchngs`). It provides an integrated suite of tools enabling AI assistants and MCP clients to validate environments, fetch public datasets, prepare samplesheets, upload data to cloud storage, execute pipelines locally or on Seqera Platform (AWS Batch), monitor progress, and manage resources.

## Key Features

- **Pre-Flight Environment Validation**: Comprehensive verification of local (Nextflow, Singularity) and cloud (Seqera, AWS) execution environments.
- **SRA Data Retrieval**: Automated SRA downloading via `nf-core/fetchngs` in cloud (direct to S3) or local mode with optional auto-samplesheet generation.
- **Flexible Samplesheet Generation**: Universal input preparation supporting local FASTQ files (globs/lists), S3 paths, or SRA accession IDs with optional direct-to-S3 uploading.
- **Multi-Cloud Storage Support**: Unified file and folder upload to AWS S3 (`s3://`) and Google Cloud Storage (`gs://`) with public sharing options.
- **Hybrid Pipeline Execution**: Run `nf-core/methylseq` either locally (using Singularity) or scaled in the cloud via Seqera Platform with comprehensive parameter controls (aligners, trimming, M-bias clipping, cytosine reporting).
- **Execution Monitoring & Resume Support**: Track workflow state, fetch session IDs for pipeline resumption, and monitor local processes.
- **Resource & Pipeline Management**: List organizations, workspaces, and compute environments; cancel active Seqera workflows or prune local Nextflow work/cache directories.

## Available Tools (8 Tools)

The server exposes 8 focused, high-level tools:

### 1. `validate_environment`
- **Description**: Comprehensive pre-flight check before launching workflows.
- **Capabilities**:
  - Checks local Nextflow and Singularity/Apptainer installations.
  - Verifies Seqera Platform credentials (`TOWER_ACCESS_TOKEN`, `TOWER_API_ENDPOINT`, workspace, compute environment).
  - Verifies AWS credentials and S3 access.
  - Returns `ready`, `partial`, or `not_ready` status alongside actionable recommendations.

### 2. `prepare_methylseq_inputs`
- **Description**: Universal samplesheet preparation for the methylation pipeline.
- **Capabilities**:
  - Supports `source_type`: `"local_files"`, `"s3_bucket"`, or `"sra_ids"`.
  - Automatically identifies paired-end (`_R1`/`_R2`, `_1`/`_2`) or single-end reads.
  - Configurable sample naming schemes (`auto`, `filename`, `directory`).
  - Generates local paths (`output_type="local"`) or S3 URIs (`output_type="cloud"`).
  - Can automatically upload local FASTQ files to an S3 bucket (`auto_upload_to_s3=True`).

### 3. `fetch_sra_data`
- **Description**: Download SRA accession datasets using `nf-core/fetchngs`.
- **Capabilities**:
  - Supports single accession or lists of IDs (e.g. `SRR11605097`).
  - **Cloud mode** (recommended): Streams downloads directly into S3 via Seqera Platform without local bandwidth bottlenecks.
  - **Local mode**: Runs locally via Nextflow/Singularity into a local target directory.
  - Configurable download methods (`ftp`, `sratools`, `aspera`).
  - Option to automatically generate a `nf-core/methylseq` compatible samplesheet upon completion (`auto_create_samplesheet=True`).

### 4. `upload_to_cloud`
- **Description**: Upload files and directories to cloud storage.
- **Capabilities**:
  - Auto-detects cloud target based on URL prefix:
    - `s3://...` → AWS S3 (via `boto3`)
    - `gs://...` → Google Cloud Storage (via `google-cloud-storage`)
  - Supports individual file paths, lists of files, or directory trees (automatically expanded).
  - Optional public access setting (`make_public=True`).

### 5. `run_methylseq_pipeline`
- **Description**: Execute `nf-core/methylseq` in the cloud or locally.
- **Capabilities**:
  - **Cloud execution**: Launches workflow on Seqera Platform with AWS Batch compute environments.
  - **Local execution**: Runs Nextflow locally using Singularity/Apptainer.
  - Full pipeline parameterization:
    - References: iGenomes (`genome="GRCh38"`, etc.) or custom FASTA (`fasta`).
    - Aligners: `bismark` (default), `bwameth`, or `bismark_hisat`.
    - Library properties: `non_directional`, `library_type` (`rrbs`, `em_seq`, `pbat`, etc.).
    - Trimming & clipping: `clip_r1`, `clip_r2`, `three_prime_clip_r1`, `three_prime_clip_r2`, `skip_trimming`.
    - M-bias correction: `ignore_r1`, `ignore_r2`, `ignore_3prime_r1`, `ignore_3prime_r2`.
    - Methylation extraction: `cytosine_report`, `comprehensive`, `min_depth`.
  - Workflow controls: custom run names, max CPU/memory limits, pipeline revision selection (default `4.2.0`), and resume support via `session_id`.

### 6. `get_pipeline_status`
- **Description**: Monitor pipeline runs and inspect system state.
- **Capabilities**:
  - For cloud runs: Queries Seqera Platform for status, progress, start/finish times, error messages, and execution `session_id` (used for resuming runs).
  - For local runs: Checks Nextflow and Singularity runtime availability and local task processes.

### 7. `list_available_resources`
- **Description**: Discover available cloud compute infrastructure on Seqera Platform.
- **Capabilities**:
  - Lists accessible organizations and associated workspaces.
  - Queries active compute environments within workspaces.
  - Reports current server environment configuration status.

### 8. `manage_pipeline`
- **Description**: Perform lifecycle and cleanup operations.
- **Capabilities**:
  - `action="cancel"`: Cancels active workflow runs on Seqera Platform using `workflow_id`.
  - `action="clean"`: Prunes Nextflow work and cache directories, with optional date filtering (`before_date`).


## Configuration

Configuration variables can be defined in a `.env` file in the workspace or exported into your shell:

| Environment Variable | Description |
|---|---|
| `WORKSPACE_PATH` | Path to the workspace directory (defaults to shared workspace locator) |
| `TOWER_ACCESS_TOKEN` | Seqera Platform API access token |
| `TOWER_API_ENDPOINT` | Seqera API endpoint (defaults to `https://api.cloud.seqera.io`) |
| `SEQERA_WORKSPACE_ID` | Default Seqera workspace ID |
| `SEQERA_COMPUTE_ENV_ID` | Default Seqera compute environment ID |
| `AWS_ACCESS_KEY_ID` | AWS access key for S3 uploads and batch execution |
| `AWS_SECRET_ACCESS_KEY` | AWS secret key |
| `AWS_DEFAULT_REGION` | AWS region (e.g. `us-east-1`, `eu-west-1`) |

## Usage Examples

### 1. Environment Pre-Flight Check
```python
# Check local and cloud readiness
env_status = validate_environment(check_local=True, check_cloud=True, verbose=True)
```

### 2. Prepare Samplesheet from Local FASTQs (and upload to S3)
```python
# Create samplesheet and upload reads directly to S3
sheet = prepare_methylseq_inputs(
    source_type="local_files",
    source="data/*_R{1,2}.fastq.gz",
    output_type="cloud",
    auto_upload_to_s3=True,
    s3_bucket="s3://my-seqera-bucket/inputs/"
)
```

### 3. Fetch SRA Data Directly in Cloud
```python
# Download SRA reads in Seqera cloud directly to S3 and generate samplesheet
sra_job = fetch_sra_data(
    accession_ids=["SRR11605097"],
    execution_mode="cloud",
    output_location="s3://my-seqera-bucket/sra-data",
    auto_create_samplesheet=True
)
```

### 4. Launch nf-core/methylseq on Seqera Platform
```python
# Run pipeline on Seqera Platform
run = run_methylseq_pipeline(
    samplesheet="s3://my-seqera-bucket/inputs/samplesheet.csv",
    output_dir="s3://my-seqera-bucket/results/methylseq",
    execution_mode="cloud",
    genome="GRCh38",
    aligner="bismark",
    cytosine_report=True
)
```

### 5. Check Workflow Status & Resume
```python
# Monitor workflow
status = get_pipeline_status(workflow_id=run["workflow_id"])

# If needed, resume using previous session_id
resumed_run = run_methylseq_pipeline(
    samplesheet="s3://my-seqera-bucket/inputs/samplesheet.csv",
    output_dir="s3://my-seqera-bucket/results/methylseq",
    execution_mode="cloud",
    genome="GRCh38",
    resume=True,
    session_id=status["session_id"]
)
```

### 6. Cancel or Clean Workflow Runs
```python
# Cancel running cloud workflow
manage_pipeline(action="cancel", workflow_id="workflow-id-123")

# Clean local Nextflow work directory cache
manage_pipeline(action="clean")
```
- S3/GCS uploads require appropriate cloud credentials and SDK installation
