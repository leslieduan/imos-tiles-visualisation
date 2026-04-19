# Visualization Script

Daily pipeline that downloads IMOS ocean data, generates WebGL atlas chunks, and uploads results to S3.

## Overview

Each run processes one date and produces:

- **SSTA** (sea surface temperature anomaly) — LOD1/2/3 PNG chunks + `ssta_data.json` + manifest
- **GSLA** (sea level anomaly + ocean current) — LOD1 PNG chunks + `gsla_data.json` + manifest

Output is written to `generated-images/YY-MM-DD/` and optionally uploaded to S3.

## Requirements

- Python 3.11+
- [uv](https://docs.astral.sh/uv/)
- AWS credentials configured (for S3 upload)

## Setup

```bash
uv sync
```

> **Note:** No need to activate a virtual environment. `uv run` automatically uses the `.venv` it manages,
> directly invoking the correct Python interpreter without requiring `source .venv/bin/activate` first.
> The venv still exists — uv just handles it for you.

## Usage

```bash
# Process 3 days ago (default)
uv run imos-live-visualization

# Process a specific date
uv run imos-live-visualization --date 2026-04-15

# With S3 upload
uv run imos-live-visualization --date 2026-04-15 --s3-bucket my-bucket --s3-prefix ocean-data
```

S3 settings can also be set via environment variables:

```bash
export S3_BUCKET=my-bucket
export S3_PREFIX=ocean-data
uv run imos-live-visualization
```

## Run via shell script

```bash
./run_daily.sh
```

Logs are written to `logs/pipeline_YYYY-MM-DD.log`.

## Run individual chunking scripts

```bash
uv run -m imos_live_visualization.gsla_chunking   # processes 3 days ago
uv run -m imos_live_visualization.ssta_chunking   # processes 3 days ago
```

## Project structure

```
src/imos_live_visualization/
  daily_pipeline.py  — entry point; orchestrates SSTA + GSLA chunking and S3 upload
  gsla_chunking.py   — downloads GSLA data, generates ocean current + sea level anomaly chunks
  ssta_chunking.py   — downloads SSTA data, generates sea surface temperature anomaly chunks
run_daily.sh         — shell wrapper for cron or manual runs
pyproject.toml       — dependencies and project metadata
```

## Output layout

```
generated-images/
  YY-MM-DD/
    ssta/
      manifest.json
      ssta_{lod}_{cx}_{cy}.png
      ssta_data.json
    ocean_current/
      manifest.json
      ocean_current_{lod}_{cx}_{cy}.png
    sea_level_anomaly/
      manifest.json
      sea_level_anomaly_{lod}_{cx}_{cy}.png
      gsla_data.json
```
