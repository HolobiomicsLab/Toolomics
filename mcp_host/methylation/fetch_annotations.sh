#!/usr/bin/env bash
# Download UCSC RefSeq and CpG island tracks for hg38 and mm10, convert into
# the BED12 / BED4 formats expected by genomation::readTranscriptFeatures and
# genomation::readFeatureFlank, and stage them under /opt/annotations.
#
# Implementation note: UCSC's ncbiRefSeq.txt.gz is a genePred-format tab table
# whose columns are essentially BED12 in a different order. A few lines of
# awk reformat it in seconds — no R packages required, no GTF parsing,
# no Bioconductor dependency tree to install.
#
# Schema of UCSC ncbiRefSeq.txt / refGene.txt (16 columns, tab-separated):
#   1 bin       2 name      3 chrom         4 strand        5 txStart
#   6 txEnd     7 cdsStart  8 cdsEnd        9 exonCount    10 exonStarts (csv)
#  11 exonEnds  12 score   13 name2        14 cdsStartStat 15 cdsEndStat
#  16 exonFrames
#
# BED12 schema produced:
#   chrom  chromStart  chromEnd  name  score  strand
#   thickStart  thickEnd  itemRgb  blockCount  blockSizes  blockStarts(relative)
#
# Usage: fetch_annotations.sh <target_dir>

set -euo pipefail

TARGET="${1:-/opt/annotations}"
mkdir -p "$TARGET"

fetch() {
  local url="$1"
  local out="$2"
  echo "Downloading: $url -> $out"
  curl -fsSL --retry 3 "$url" -o "$out"
}

# Convert a UCSC genePred .txt.gz table into BED12.
# Args: <gzipped_table> <out_bed>
genepred_to_bed12() {
  local table="$1"
  local out="$2"
  echo "Converting genePred -> BED12: $table -> $out"
  gunzip -c "$table" | awk 'BEGIN { OFS = "\t" }
  {
    chrom    = $3
    name     = $2
    strand   = $4
    txStart  = $5
    txEnd    = $6
    cdsStart = $7
    cdsEnd   = $8
    count    = $9

    # exonStarts / exonEnds are comma-separated with a trailing comma.
    split($10, starts, ",")
    split($11, ends,   ",")

    sizes = ""
    rel_starts = ""
    for (i = 1; i <= count; i++) {
      sizes      = sizes      (ends[i]   - starts[i])    ","
      rel_starts = rel_starts (starts[i] - txStart)      ","
    }

    print chrom, txStart, txEnd, name, 0, strand, \
          cdsStart, cdsEnd, 0, count, sizes, rel_starts
  }' > "$out"
  local n
  n=$(wc -l < "$out")
  echo "  wrote $n transcripts"
}

# Convert UCSC cpgIslandExt.txt.gz into BED4.
cpg_to_bed4() {
  local table="$1"
  local out="$2"
  echo "Converting cpgIslandExt -> BED4: $table -> $out"
  # cpgIslandExt columns: bin chrom chromStart chromEnd name length cpgNum
  #                       gcNum perCpg perGc obsExp
  gunzip -c "$table" | awk 'BEGIN { OFS = "\t" } { print $2, $3, $4, $5 }' \
    > "$out"
  local n
  n=$(wc -l < "$out")
  echo "  wrote $n CpG islands"
}

# ── hg38 ─────────────────────────────────────────────────────────────────────
fetch \
  "https://hgdownload.soe.ucsc.edu/goldenPath/hg38/database/ncbiRefSeq.txt.gz" \
  "$TARGET/hg38_ncbiRefSeq.txt.gz"
genepred_to_bed12 "$TARGET/hg38_ncbiRefSeq.txt.gz" "$TARGET/hg38_refseq_genes.bed"

fetch \
  "https://hgdownload.soe.ucsc.edu/goldenPath/hg38/database/cpgIslandExt.txt.gz" \
  "$TARGET/hg38_cpgIslandExt.txt.gz"
cpg_to_bed4 "$TARGET/hg38_cpgIslandExt.txt.gz" "$TARGET/hg38_cpg_islands.bed"

# ── mm10 ─────────────────────────────────────────────────────────────────────
fetch \
  "https://hgdownload.soe.ucsc.edu/goldenPath/mm10/database/ncbiRefSeq.txt.gz" \
  "$TARGET/mm10_ncbiRefSeq.txt.gz"
genepred_to_bed12 "$TARGET/mm10_ncbiRefSeq.txt.gz" "$TARGET/mm10_refseq_genes.bed"

fetch \
  "https://hgdownload.soe.ucsc.edu/goldenPath/mm10/database/cpgIslandExt.txt.gz" \
  "$TARGET/mm10_cpgIslandExt.txt.gz"
cpg_to_bed4 "$TARGET/mm10_cpgIslandExt.txt.gz" "$TARGET/mm10_cpg_islands.bed"

# Drop intermediate .txt.gz to keep the image lean.
rm -f \
  "$TARGET"/hg38_ncbiRefSeq.txt.gz \
  "$TARGET"/hg38_cpgIslandExt.txt.gz \
  "$TARGET"/mm10_ncbiRefSeq.txt.gz \
  "$TARGET"/mm10_cpgIslandExt.txt.gz

# Naming-drift fallbacks. Mimosa-generated R scripts sometimes pick
# plausible-but-non-canonical filenames (observed: hg38_refseq.bed in
# tools/run7_success/scripts/03_annotate.R:25). Symlink the most common
# variants to the canonical files so user-authored or LLM-generated
# scripts don't silently skip annotation on a name mismatch.
( cd "$TARGET" \
  && ln -sf hg38_refseq_genes.bed hg38_refseq.bed \
  && ln -sf hg38_refseq_genes.bed hg38_genes.bed \
  && ln -sf mm10_refseq_genes.bed mm10_refseq.bed \
  && ln -sf mm10_refseq_genes.bed mm10_genes.bed )

echo "Bundled annotations:"
ls -la "$TARGET"
