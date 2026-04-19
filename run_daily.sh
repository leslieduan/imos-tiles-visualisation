#!/usr/bin/env bash
# Daily pipeline runner — activate venv, then run daily_pipeline.py.
# Designed to be called by cron.
#
# Edit S3_BUCKET below (or export it in your shell / crontab before calling this script).

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# ── Configuration ─────────────────────────────────────────────────────────────
S3_BUCKET="${S3_BUCKET:-}"          # e.g. "my-ocean-data-bucket"
S3_PREFIX="${S3_PREFIX:-}"          # e.g. "chunks"  (leave empty for no prefix)
LOG_DIR="${SCRIPT_DIR}/logs"
LOG_FILE="${LOG_DIR}/pipeline_$(date +%Y-%m-%d).log"

# ── Setup ─────────────────────────────────────────────────────────────────────
mkdir -p "${LOG_DIR}"

echo "=== $(date '+%Y-%m-%d %H:%M:%S') starting ===" | tee -a "${LOG_FILE}"

# Activate virtualenv
# shellcheck source=/dev/null
source "${SCRIPT_DIR}/visualization-venv/bin/activate"

# Run the pipeline (stdout + stderr both go to log and terminal)
S3_BUCKET="${S3_BUCKET}" \
S3_PREFIX="${S3_PREFIX}" \
python "${SCRIPT_DIR}/daily_pipeline.py" "$@" 2>&1 | tee -a "${LOG_FILE}"

echo "=== $(date '+%Y-%m-%d %H:%M:%S') finished ===" | tee -a "${LOG_FILE}"
