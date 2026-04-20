# Visualization Script

Daily pipeline that downloads IMOS ocean data, generates WebGL atlas chunks, and uploads results to S3.

## Overview

Each run processes one date and produces:

- **SSTA** (sea surface temperature anomaly) — LOD1/2/3 PNG chunks + `data.json` + manifest
- **GSLA** (sea level anomaly + ocean current) — LOD1 PNG chunks + `data.json` + manifest per layer

Output is written to `generated-images/{product}/{YY-MM-DD}/` and optionally uploaded to S3.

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
```

S3 settings are configured via `.env` in the project root:

```env
S3_BUCKET=my-bucket
S3_PREFIX=ocean-data
AWS_PROFILE=your-aws-profile  # optional, defaults to [default] profile
```

All files generated for that date are uploaded, mirroring the local structure:

```
s3://{S3_BUCKET}/{S3_PREFIX}/{product}/{YY-MM-DD}/manifest.json
s3://{S3_BUCKET}/{S3_PREFIX}/{product}/{YY-MM-DD}/data.json
s3://{S3_BUCKET}/{S3_PREFIX}/{product}/{YY-MM-DD}/{lod}_{cx}_{cy}.png
```

If `S3_BUCKET` is not set, the upload step is skipped.

## Logs

Logs are written to `logs/pipeline_YYYY-MM-DD.log` (one file per day). Each line includes a timestamp, level, and module name:

```
2026-04-19 18:36:48 INFO     imos_live_visualization.gsla_chunking - Generating chunks ...
2026-04-19 18:36:49 ERROR    imos_live_visualization.gsla_chunking - GSLA chunking failed: ...
```

To check the latest log:
```bash
cat logs/pipeline_$(date +%Y-%m-%d).log
```

To watch it live while running:
```bash
tail -f logs/pipeline_$(date +%Y-%m-%d).log
```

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
pyproject.toml       — dependencies and project metadata
```

## Output layout

Each product owns its own timeline, so products with different temporal resolution (daily, hourly, etc.) can coexist independently.

```
generated-images/
  {SSTA}/
    YY-MM-DD/
      manifest.json
      data.json
      {lod}_{cx}_{cy}.png
  {OCEAN_CURRENT}/
    YY-MM-DD/
      manifest.json
      data.json       — speed/direction per grid cell
      {lod}_{cx}_{cy}.png
  {SEA_LEVEL_ANOMALY}/
    YY-MM-DD/
      manifest.json
      data.json       — gsla value per grid cell
      {lod}_{cx}_{cy}.png
```

Where `{SSTA}`, `{OCEAN_CURRENT}`, and `{SEA_LEVEL_ANOMALY}` are the constants defined in each chunking module.
