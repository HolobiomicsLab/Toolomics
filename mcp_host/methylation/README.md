# Methylation Analysis MCP Server

An MCP (Model Context Protocol) server providing an execution environment pre-configured with the **methylKit** / **DSS** / **bsseq** / **genomation** / **GenomicRanges** stack for WGBS (whole-genome bisulfite sequencing) methylation analysis (e.g., nf-core/methylseq Bismark `.cov` / `.cov.gz` outputs).

This server is designed as an **execute-only** MCP: the agent authors a complete R script in the workspace (using its file-writing capabilities) and executes it directly via the server in a pre-configured container environment.

---

## Features

- **Pre-installed R / Bioconductor Stack**:
  - `methylKit` — per-CpG Fisher/logistic regression differential methylation tests and tiling DMRs.
  - `DSS` & `bsseq` — beta-binomial model with dispersion shrinkage and spatial smoothing (`DMLtest`, `callDML`, `callDMR`, `DMLfit.multiFactor`).
  - `genomation` & `GenomicRanges` — genomic intervals, feature annotation, and overlap analyses.
  - **Tidyverse & Data**: `matrixStats`, `data.table`, `dplyr`, `ggplot2`, `jsonlite`, `optparse`, `BiocManager`.
  - **Functional Enrichment**: `clusterProfiler`, `org.Hs.eg.db` (human), `org.Mm.eg.db` (mouse), `enrichplot`.
- **Pre-bundled Genomic Annotations**: UCSC RefSeq transcripts and CpG islands for `hg38` and `mm10` pre-downloaded under `/opt/annotations/`.
- **Workspace Integration**: The R script executes with the workspace directory as its working directory, allowing straightforward relative-path I/O.

---

## Available MCP Tools

This server intentionally exposes only the following tools:

| Tool | Parameters | Description |
|---|---|---|
| `execute_r_script_file` | `filename: str` | **Primary tool.** Executes a saved R script in the workspace using `Rscript`. Execution timeout is configured server-side (default: 7200s). Stdout and stderr are captured and returned (truncated to 4000 characters). |
| `list_workspace_files` | *(none)* | Lists files present in the workspace directory (non-recursive). Helper for verifying scripts and inputs before running execution. |

---

## Bundled Annotations

Pre-bundled annotation files are located in `/opt/annotations/`:

```
hg38_refseq_genes.bed     # BED12 transcripts built from ncbiRefSeq GTF
hg38_cpg_islands.bed      # BED4 (chrom, start, end, name) from cpgIslandExt
mm10_refseq_genes.bed
mm10_cpg_islands.bed
```

For compatibility with alternative naming styles, convenience symlinks are also created:
- `hg38_refseq.bed`, `hg38_genes.bed` → `hg38_refseq_genes.bed`
- `mm10_refseq.bed`, `mm10_genes.bed` → `mm10_refseq_genes.bed`

Custom assemblies (e.g. hg19, mm9, custom reference genomes) should provide custom BED files in the workspace.

---

## Usage Example

### 1. Write the R Script

Create an R script (e.g. `differential_methylation.R`) inside the workspace:

```r
library(DSS)
library(bsseq)

# Load bismark coverage files
files <- c("sample1.cov.gz", "sample2.cov.gz", "sample3.cov.gz", "sample4.cov.gz")
sample_ids <- c("ctrl_1", "ctrl_2", "treat_1", "treat_2")
groups <- c("ctrl", "ctrl", "treat", "treat")

bsobj <- read.bismark(
  files = files,
  colData = DataFrame(row.names = sample_ids, Type = groups),
  rmZeroCov = TRUE,
  strandCollapse = FALSE
)

# Test differential methylation
dmlTest <- DMLtest(bsobj, group1 = c("ctrl_1", "ctrl_2"), group2 = c("treat_1", "treat_2"), smoothing = TRUE)
dmls <- callDML(dmlTest, delta = 0.10, p.threshold = 0.001)
dmrs <- callDMR(dmlTest, delta = 0.10, p.threshold = 0.01, minCG = 3)

write.csv(dmls, file = "dml_results.csv", row.names = FALSE)
write.csv(dmrs, file = "dmr_results.csv", row.names = FALSE)
```

### 2. Run via MCP

Call `execute_r_script_file`:

```json
{
  "filename": "differential_methylation.R"
}
```

---

## Configuration & Environment Variables

- `WORKSPACE_PATH` / `WORKSPACE_DIR`: Directory where scripts and data reside. Mounted as `/app/workspace` in Docker.
- `METHYLATION_ANNOTATIONS_DIR`: Directory containing annotation BED files (default: `/opt/annotations`).
- `DEFAULT_TIMEOUT`: Script execution timeout in seconds (default: `7200`).
- `MCP_PORT` / `FASTMCP_PORT`: Port on which the streamable-http MCP server listens.

---

