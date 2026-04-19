#!/usr/bin/env bash
# Daily pipeline runner. Designed to be called manually or by cron.
# S3 config is read from .env — see .env file in the project root.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# ── Configuration ─────────────────────────────────────────────────────────────
LOG_DIR="${SCRIPT_DIR}/logs"
LOG_FILE="${LOG_DIR}/pipeline_$(date +%Y-%m-%d).log"

# ── Setup ─────────────────────────────────────────────────────────────────────
mkdir -p "${LOG_DIR}"

echo "=== $(date '+%Y-%m-%d %H:%M:%S') starting ===" | tee -a "${LOG_FILE}"

# Run the pipeline (stdout + stderr both go to log and terminal)
uv run imos-live-visualization "$@" 2>&1 | tee -a "${LOG_FILE}"

echo "=== $(date '+%Y-%m-%d %H:%M:%S') finished ===" | tee -a "${LOG_FILE}"
