# Visualization Script

Daily pipeline that downloads IMOS ocean data, generates WebGL atlas chunks, and uploads results to S3.

## Overview

Each run processes one date and produces:

- **SSTA** (sea surface temperature anomaly) — LOD1/2/3 PNG chunks + `data.json` + manifest
- **GSLA** (sea level anomaly + ocean current) — LOD1 PNG chunks + `data.json` + manifest per layer
- **Marine Heatwave** — two products (`dhd_mosaic` and `ssta_mosaic`), each LOD1/2/3 PNG chunks + `data.json` + manifest

Output is written to `generated-images/{product}/{YYYY-MM-DD}/` and optionally uploaded to S3.

Each source NetCDF file is downloaded to a local temp file before processing. NetCDF's format requires many small random reads to traverse its structure; over S3 each read is a separate HTTP request, making remote access very slow. Reading from a local file eliminates that overhead. Once all chunks for that product group and date are written, the temp file is deleted immediately — without waiting for other products or dates to finish.

## Requirements

- Python 3.11+
- [uv](https://docs.astral.sh/uv/)
- AWS credentials configured (for S3 upload)

## Setup

```bash
uv sync
```

For development (linting, type checking, tests):

```bash
uv sync --extra dev
uv run pre-commit install
uv run pre-commit install --hook-type commit-msg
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

# Process an inclusive date range
uv run imos-live-visualization --date-range 2026-04-01 2026-04-15

# Process an explicit list of dates
uv run imos-live-visualization --dates 2026-04-01 2026-04-05 2026-04-10
```

For multi-date runs, chunking failures are logged and skipped; only successfully chunked dates are uploaded to S3. The process exits with code 1 if any date fails.

S3 settings are configured via `.env` in the project root:

```env
S3_BUCKET=my-bucket
S3_PREFIX=ocean-data
AWS_PROFILE=your-aws-profile   # optional, defaults to [default] profile
NETCDF_TMP_DIR=./tmp           # optional, defaults to ./tmp in the project root
```

All files generated for that date are uploaded, mirroring the local structure:

```
s3://{S3_BUCKET}/{S3_PREFIX}/{product}/{YYYY-MM-DD}/manifest.json
s3://{S3_BUCKET}/{S3_PREFIX}/{product}/{YYYY-MM-DD}/data.json
s3://{S3_BUCKET}/{S3_PREFIX}/{product}/{YYYY-MM-DD}/{lod}/{cx}/{cy}.png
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
uv run -m imos_live_visualization.gsla_chunking              # processes 3 days ago
uv run -m imos_live_visualization.ssta_chunking              # processes 3 days ago
uv run -m imos_live_visualization.marine_heatwave_chunking   # processes 3 days ago
```

## Development

```bash
uv run ruff check .          # lint
uv run ruff format .         # format
uv run mypy .                # type check
uv run pytest                # tests
```

CI runs all four on every push to `main` and every pull request.

### Commit messages

Follow [Conventional Commits](https://www.conventionalcommits.org/):

```
<type>[optional scope]: <description>

Types: feat | fix | docs | chore | refactor | test | ci | perf | revert
```

Examples: `feat: add marine heatwave chunking`, `fix(pipeline): handle missing S3 key`

### Branch naming

```
<type>/<description>

Types: feature | fix | hotfix | chore | docs | release
```

Examples: `feature/add-gsla-product`, `fix/memory-leak-chunking`

## Project structure

```
src/imos_live_visualization/
  daily_pipeline.py             — entry point; orchestrates SSTA + GSLA + MHW chunking and S3 upload
  constants.py                  — Product dataclass, product constants, and download_s3_netcdf utility (shared by all chunking modules)
  gsla_chunking.py              — downloads GSLA data, generates ocean current + sea level anomaly chunks
  ssta_chunking.py              — downloads SSTA data, generates sea surface temperature anomaly chunks
  marine_heatwave_chunking.py   — downloads AusTemp Marine Heatwave data, generates dhd_mosaic + ssta_mosaic chunks
tests/                          — pytest tests for core logic (LOD computation, chunk extraction, date resolution)
pyproject.toml                  — dependencies, project metadata, and tool config (ruff, mypy, pytest)
```

## Output layout

Each product owns its own timeline, so products with different temporal resolution (daily, hourly, etc.) can coexist independently.

```
generated-images/
  {SST_ANOM_MOSAIC.id}/
    YYYY-MM-DD/
      manifest.json
      data.json
      {lod}/{cx}/{cy}.png
  {OCEAN_CURRENT.id}/
    YYYY-MM-DD/
      manifest.json
      data.json       — speed/direction per grid cell
      {lod}/{cx}/{cy}.png
  {SEA_LEVEL_ANOMALY.id}/
    YYYY-MM-DD/
      manifest.json
      data.json       — gsla value per grid cell
      {lod}/{cx}/{cy}.png
  {MARINE_HEATWAVE_DHD_MOSAIC.id}/
    YYYY-MM-DD/
      manifest.json
      data.json       — degree heating days per grid cell
      {lod}/{cx}/{cy}.png
  {MARINE_HEATWAVE_SSTA_MOSAIC.id}/
    YYYY-MM-DD/
      manifest.json
      data.json       — ssta value per grid cell
      {lod}/{cx}/{cy}.png
```

Product IDs are defined as frozen dataclass constants in `constants.py`.
