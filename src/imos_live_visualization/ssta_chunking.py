# python:3.11  source visualization-venv/bin/activate
"""
SSTA Atlas chunk generator for IMOS sea-surface temperature anomaly data.

Produces per-LOD PNG chunks and a data JSON file consumed by the WebGL Atlas renderer.

Output layout:
  {base_dir}/{SST_ANOM_MOSAIC.id}/{YYYY-MM-DD}/manifest.json
  {base_dir}/{SST_ANOM_MOSAIC.id}/{YYYY-MM-DD}/{lod}/{cx}/{cy}.png
  {base_dir}/{SST_ANOM_MOSAIC.id}/{YYYY-MM-DD}/data.json

PNG channel encoding:
  R = bits 23-16 of 24-bit normalised value
  G = bits 15-8  of 24-bit normalised value
  B = bits  7-0  of 24-bit normalised value
  A = ocean mask (255 = valid ocean, 0 = land / no-data); RGB zeroed where A=0

data.json encoding:
  sst_anom_mosaic — [[value], ...]  (°C anomaly, north→south row order)

Chunk coordinate system:
  cx = 0 is the westernmost column
  cy = 0 is the northernmost row
  This matches image-space convention (origin top-left).
"""

import datetime
import json
import logging
from pathlib import Path

import numpy as np
import xarray as xr
from PIL import Image

from .constants import SST_ANOM_MOSAIC, Product, download_s3_netcdf

logger = logging.getLogger(__name__)

# ── Data loading ──────────────────────────────────────────────────────────────


def get_dataset(date: datetime.datetime) -> tuple[xr.Dataset, Path]:
    local_path, s3_path = download_s3_netcdf(SST_ANOM_MOSAIC.source_path, date)
    logger.info("Downloaded %s", s3_path)
    ds = xr.open_dataset(local_path)
    return ds.sel(time=date.strftime("%Y-%m-%d")), local_path


# ── Core helpers ──────────────────────────────────────────────────────────────


def _get_bounds(ds: xr.Dataset) -> tuple[float, float, float, float]:
    """Return (lon_min, lon_max, lat_min, lat_max) from the dataset's actual coordinates."""
    return (
        float(ds.lon.min().values),
        float(ds.lon.max().values),
        float(ds.lat.min().values),
        float(ds.lat.max().values),
    )


def _resample_to_grid(ds: xr.Dataset, total_w: int, total_h: int) -> xr.Dataset:
    """
    Resample dataset to (total_w × total_h) on a regular lat/lon grid.
    Latitudes run north→south (row 0 = lat_max) to match image-space cy=0 being northernmost.
    """
    lon_min, lon_max, lat_min, lat_max = _get_bounds(ds)
    target_lons = np.linspace(lon_min, lon_max, total_w)
    target_lats = np.linspace(lat_max, lat_min, total_h)  # north → south
    return ds.interp(lon=target_lons, lat=target_lats, method="linear")


def _extract_chunk(
    arr: np.ndarray,
    cx: int,
    cy: int,
    total_w: int,
    total_h: int,
    chunk_px: tuple[int, int],
    padding: int,
) -> np.ndarray:
    """
    Slice a (total_h, total_w) array into a chunk with padding-pixel overlap.

    Interior chunks borrow 1 real pixel from each neighbouring chunk.
    Edge chunks replicate the boundary pixel (np.pad 'edge' mode).
    Always returns an array of shape (chunk_px[1] + 2*padding, chunk_px[0] + 2*padding).
    """
    cw, ch = chunk_px

    row_s = cy * ch
    col_s = cx * cw

    p_row_s = max(row_s - padding, 0)
    p_row_e = min(row_s + ch + padding, total_h)
    p_col_s = max(col_s - padding, 0)
    p_col_e = min(col_s + cw + padding, total_w)

    chunk = arr[p_row_s:p_row_e, p_col_s:p_col_e]

    pad_top = padding if row_s == 0 else 0
    pad_bottom = padding if row_s + ch == total_h else 0
    pad_left = padding if col_s == 0 else 0
    pad_right = padding if col_s + cw == total_w else 0

    if pad_top or pad_bottom or pad_left or pad_right:
        chunk = np.pad(chunk, ((pad_top, pad_bottom), (pad_left, pad_right)), mode="edge")

    return chunk  # shape: (ch + 2*padding, cw + 2*padding)


# ── Shared scalar generators ──────────────────────────────────────────────────


def _to_data(product: Product, dataset_in: xr.Dataset, base_dir: Path, date_str: str) -> None:
    assert isinstance(product.variable, str)
    out_path = base_dir / product.id / date_str / "data.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        lat_min, lat_max = float(dataset_in.lat.min().values), float(dataset_in.lat.max().values)
        lat_offset = 0.5 * (lat_max - lat_min) / len(dataset_in.lat)
        lon_min, lon_max = float(dataset_in.lon.min().values), float(dataset_in.lon.max().values)
        lon_offset = 0.5 * (lon_max - lon_min) / len(dataset_in.lon)

        ds = dataset_in.squeeze()
        # Sort north→south so data[0] = northernmost row, matching PNG chunk orientation.
        # sortby is used instead of reversed() because it produces a guaranteed order
        # regardless of whether the source file's lat is ascending or descending.
        ds = ds.sortby("lat", ascending=False)

        values = ds[product.variable].fillna(0.0).values
        rounded = [[round(float(v), 2) for v in row] for row in values]

        output = {
            "width": ds.sizes["lon"],
            "height": ds.sizes["lat"],
            "latRange": [lat_min - lat_offset, lat_max + lat_offset],
            "lonRange": [lon_min - lon_offset, lon_max + lon_offset],
            "data": rounded,
        }

        with open(out_path, "w") as f:
            json.dump(output, f, separators=(",", ":"))

        logger.info("  json value: %s", out_path)

    except Exception as e:
        logger.error("Error creating data JSON %s: %s", out_path, e)
        raise


def _to_chunk_png(
    product: Product, ds: xr.Dataset, base_dir: Path, date_str: str, lod: int
) -> None:
    assert isinstance(product.variable, str)
    grid_cols, grid_rows = product.lod_grids[lod]
    total_w = grid_cols * product.chunk_px[0]
    total_h = grid_rows * product.chunk_px[1]

    # Normalisation range from raw data, ignoring NaNs
    val_min = float(ds[product.variable].min(skipna=True).values)
    val_max = float(ds[product.variable].max(skipna=True).values)
    if val_max == val_min:
        val_max = val_min + 1.0
    val_range = val_max - val_min

    # Resample to LOD resolution; latitude runs north→south
    ds_r = _resample_to_grid(ds, total_w, total_h)
    raw = ds_r[product.variable].values.squeeze()  # shape: (total_h, total_w)

    # Ocean mask: valid where data exists after interpolation
    ocean = (~np.isnan(raw)).astype(np.uint8)

    # Normalise to 24-bit; fill NaN with 0 so land encodes as black
    filled = np.nan_to_num(raw, nan=0.0)
    val_24 = np.clip((filled - val_min) / val_range * 16777215, 0, 16777215).astype(np.uint32)

    saved = 0
    for cy in range(grid_rows):
        for cx in range(grid_cols):
            chunk_24 = _extract_chunk(
                val_24, cx, cy, total_w, total_h, product.chunk_px, product.padding
            )
            chunk_m = _extract_chunk(
                ocean, cx, cy, total_w, total_h, product.chunk_px, product.padding
            )

            h, w = chunk_24.shape
            img_array = np.zeros((h, w, 4), dtype=np.uint8)
            img_array[:, :, 0] = (chunk_24 >> 16) & 0xFF  # R = high byte
            img_array[:, :, 1] = (chunk_24 >> 8) & 0xFF  # G = mid byte
            img_array[:, :, 2] = chunk_24 & 0xFF  # B = low byte
            img_array[:, :, 3] = chunk_m * 255  # A = ocean mask

            # Premultiplied alpha: zero RGB where land/no-data
            img_array[chunk_m == 0, :3] = 0

            out_path = base_dir / product.id / date_str / str(lod) / str(cx) / f"{cy}.png"
            out_path.parent.mkdir(parents=True, exist_ok=True)
            # optimize=False: RGBA bytes must be written exactly as-is for shader decoding
            Image.fromarray(img_array, "RGBA").save(out_path, optimize=False)
            saved += 1

    logger.info(
        "  LOD%d: saved %d chunks (%d×%d) to %s",
        lod,
        saved,
        grid_cols,
        grid_rows,
        base_dir / product.id / date_str,
    )


def _to_manifest(product: Product, ds: xr.Dataset, base_dir: Path, date_str: str) -> None:
    assert isinstance(product.variable, str)
    val_min = float(ds[product.variable].min(skipna=True).values)
    val_max = float(ds[product.variable].max(skipna=True).values)

    lon_min, lon_max, lat_min, lat_max = _get_bounds(ds)
    manifest = {
        "bounds": {
            "lonMin": lon_min,
            "lonMax": lon_max,
            "latMin": lat_min,
            "latMax": lat_max,
        },
        "valueRange": [val_min, val_max],
        "lods": {
            str(lod): {
                "grid": list(product.lod_grids[lod]),
                "chunkPx": list(product.chunk_px),
                "storedPx": [
                    product.chunk_px[0] + 2 * product.padding,
                    product.chunk_px[1] + 2 * product.padding,
                ],
                "padding": product.padding,
                **(
                    {"zoomThreshold": product.lod_zoom_thresholds[lod]}
                    if lod in product.lod_zoom_thresholds
                    else {}
                ),
            }
            for lod in product.lod_grids
        },
    }

    out_path = base_dir / product.id / date_str / "manifest.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w") as f:
        json.dump(manifest, f, indent=2)

    logger.info("  manifest: %s", out_path)


# ── Entry point ───────────────────────────────────────────────────────────────


def create_chunks_for_date(date: datetime.datetime, base_dir: Path) -> None:
    """Generate all LOD chunk PNGs and manifest for a single date."""
    logger.info("Downloading SSTA dataset for %s ...", date.strftime("%Y-%m-%d"))
    ds, local_path = get_dataset(date)
    date_str = date.strftime("%Y-%m-%d")
    try:
        SST_ANOM_MOSAIC.update_lod_grids(ds.sizes["lon"], ds.sizes["lat"])

        logger.info("Generating chunks ...")
        for product in [SST_ANOM_MOSAIC]:
            for lod in product.lod_grids:
                _to_chunk_png(product, ds, base_dir, date_str, lod)
            _to_manifest(product, ds, base_dir, date_str)
            _to_data(product, ds, base_dir, date_str)
    finally:
        local_path.unlink(missing_ok=True)
        logger.info("Deleted temp file %s", local_path)

    logger.info("Done.")


if __name__ == "__main__":
    # this basicConfig is to enable logging when directly running this script;
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-8s %(name)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    create_chunks_for_date(
        date=datetime.datetime.now(datetime.UTC) - datetime.timedelta(days=3),
        base_dir=Path("./generated-images"),
    )
