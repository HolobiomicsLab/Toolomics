FROM bioconductor/bioconductor_docker:RELEASE_3_19

# ── System deps + Python ─────────────────────────────────────────────────────
RUN apt-get update && apt-get install -y --no-install-recommends \
        python3-pip \
        curl \
        ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# bioconductor/bioconductor_docker:RELEASE_3_19 is Ubuntu 22.04 with pip 22.x
# (no PEP 668 enforcement), so --break-system-packages is not needed and
# would error on this pip. Upgrade pip first, then install fastmcp.
RUN python3 -m pip install --upgrade pip \
 && pip3 install fastmcp

# ── R / Bioconductor packages (methylKit, genomation, GenomicRanges, ...) ────
COPY mcp_host/methylation/install_packages.R /tmp/install_packages.R
RUN Rscript /tmp/install_packages.R

# ── Pre-bundled hg38 / mm10 annotation BEDs ──────────────────────────────────
# Runs *after* install_packages.R because the GTF -> BED12 conversion uses
# GenomicFeatures and rtracklayer (Bioconductor) which are installed above.
COPY mcp_host/methylation/fetch_annotations.sh /tmp/fetch_annotations.sh
RUN chmod +x /tmp/fetch_annotations.sh && bash /tmp/fetch_annotations.sh /opt/annotations

# ── Server code ──────────────────────────────────────────────────────────────
COPY shared.py /app/shared.py
COPY mcp_host/methylation/server.py /app/server.py
COPY mcp_host/methylation/r_scripts /app/r_scripts

WORKDIR /app/workspace

ENV PYTHONPATH="/app:$PYTHONPATH"
ENV METHYLATION_ANNOTATIONS_DIR=/opt/annotations
ENV METHYLATION_R_SCRIPTS_DIR=/app/r_scripts

EXPOSE 5000-5200

CMD ["python3", "/app/server.py"]