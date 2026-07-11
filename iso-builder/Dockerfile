# NOVA OS ISO Builder — Dockerfile
# Reproducible build environment for remastering Ubuntu 26.04 → NOVA OS
#
# Build: docker build -t nova-os-builder:latest -f Dockerfile .
# Run:   docker run --rm --privileged -v $(PWD)/output:/output nova-os-builder:latest

FROM ubuntu:26.04

LABEL maintainer="Arrnaya <arrnaya@github.com>"
LABEL description="NOVA OS ISO remaster build environment"

ENV DEBIAN_FRONTEND=noninteractive
ENV NOVA_VERSION=1.0.0
ENV NOVA_ARCH=amd64

# ─── Install Build Dependencies ───────────────────────────────────────────────

RUN apt-get update && apt-get install -y --no-install-recommends \
    # ISO tools
    xorriso squashfs-tools genisoimage isolinux \
    # System tools
    rsync cpio gzip wget curl git \
    # Python
    python3.13 python3.13-venv python3-pip \
    # Chroot requirements
    qemu-user-static binfmt-support \
    # Validation
    md5deep \
    # General
    ca-certificates gnupg \
    && rm -rf /var/lib/apt/lists/*

# ─── Install uv (fast Python package manager) ─────────────────────────────────

RUN curl -LsSf https://astral.sh/uv/install.sh | UV_INSTALL_DIR=/usr/local/bin sh

# ─── Working Directory ────────────────────────────────────────────────────────

WORKDIR /workspace

# ─── Copy Source ──────────────────────────────────────────────────────────────

COPY . /workspace/

# ─── Default Command ──────────────────────────────────────────────────────────

CMD ["make", "help"]
