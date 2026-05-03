#!/usr/bin/env python3
# python:3.11  source visualization-venv/bin/activate
"""
Daily pipeline: generate SSTA, GSLA, and Marine Heatwave chunks for a given date,
then upload the results to an S3 bucket.

Usage:
    imos-live-visualization                                  # process 3 days ago
    imos-live-visualization --date 2026-04-15                # single date
    imos-live-visualization --date-range 2026-04-01 2026-04-15  # inclusive range
    imos-live-visualization --dates 2026-04-01 2026-04-05 2026-04-10  # explicit list

For multi-date runs, chunking failures are logged and skipped; only successful dates
are uploaded. The process exits with code 1 if any date fails.

Configuration (.env or environment variables):
    S3_BUCKET        — target S3 bucket name
    S3_PREFIX        — optional key prefix inside the bucket (default: "")
    NETCDF_TMP_DIR   — directory for temporary NetCDF downloads (default: ./tmp)

AWS credentials must be configured (via ~/.aws/credentials, env vars, or IAM role).
"""

import argparse
import datetime
import json
import logging
import os
import sys
from pathlib import Path
from typing import Any

import boto3
from botocore.exceptions import BotoCoreError, ClientError
from dotenv import load_dotenv

load_dotenv()

from .constants import (  # noqa: E402
    MARINE_HEATWAVE_DHD_MOSAIC,
    MARINE_HEATWAVE_SSTA_MOSAIC,
    OCEAN_CURRENT,
    SEA_LEVEL_ANOMALY,
    SST_ANOM_MOSAIC,
    Product,
)
from .gsla_chunking import create_chunks_for_date as create_gsla_chunks_for_date  # noqa: E402
from .marine_heatwave_chunking import (  # noqa: E402
    create_chunks_for_date as create_mhw_chunks_for_date,
)
from .ssta_chunking import create_chunks_for_date as create_ssta_chunks_for_date  # noqa: E402

BASE_DIR = Path(__file__).parent.parent.parent / "generated-images"
LOG_DIR = Path(__file__).parent.parent.parent / "logs"


def _setup_logging() -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_file = LOG_DIR / f"pipeline_{datetime.date.today()}.log"
    fmt = "%(asctime)s %(levelname)-8s %(name)s - %(message)s"
    datefmt = "%Y-%m-%d %H:%M:%S"
    logging.basicConfig(
        level=logging.INFO,
        format=fmt,
        datefmt=datefmt,
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler(log_file),
        ],
    )


_setup_logging()
logger = logging.getLogger(__name__)


# ── S3 upload ─────────────────────────────────────────────────────────────────


def upload_dir_to_s3(local_dir: Path, bucket: str, prefix: str, s3: Any = None) -> int:
    """
    Upload every file under local_dir to s3://bucket/prefix/<relative-path>.
    Returns the number of files uploaded.
    """
    if s3 is None:
        s3 = boto3.client("s3")
    uploaded = 0

    for file_path in sorted(local_dir.rglob("*")):
        if not file_path.is_file():
            continue

        relative = file_path.relative_to(local_dir)
        s3_key = f"{prefix}/{relative}" if prefix else str(relative)
        # Normalise Windows separators just in case
        s3_key = s3_key.replace("\\", "/")

        content_type = "image/png" if file_path.suffix == ".png" else "application/json"
        logger.info("  s3://%s/%s", bucket, s3_key)
        s3.upload_file(
            str(file_path),
            bucket,
            s3_key,
            ExtraArgs={"ContentType": content_type},
        )
        uploaded += 1

    return uploaded


def _discover_dates_from_s3(
    s3: Any, bucket: str, prefix: str, products: list[Product]
) -> dict[str, list[str]]:
    """
    Scan S3 to find all existing date folders per product.
    Used to bootstrap the catalog when it doesn't exist yet.
    """
    discovered = {}
    for product in products:
        product_prefix = f"{prefix}/{product.id}/" if prefix else f"{product.id}/"
        dates = []
        paginator = s3.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=bucket, Prefix=product_prefix, Delimiter="/"):
            for cp in page.get("CommonPrefixes", []):
                # cp["Prefix"] looks like "imos-live-data/ocean_current_gsla_ucur_vcur/26-04-21/"
                date_folder = cp["Prefix"].rstrip("/").split("/")[-1]
                dates.append(date_folder)
        discovered[product.id] = sorted(dates)
    return discovered


def update_s3_catalog(
    s3: Any, bucket: str, prefix: str, products: list[Product], date_str: str
) -> None:
    """
    Read-modify-write the top-level manifest.json at {prefix}/manifest.json.
    Accumulates available dates per product across pipeline runs.
    """
    catalog_key = f"{prefix}/manifest.json" if prefix else "manifest.json"

    try:
        obj = s3.get_object(Bucket=bucket, Key=catalog_key)
        catalog = json.loads(obj["Body"].read())
    except s3.exceptions.NoSuchKey:
        logger.info("No existing catalog found — scanning S3 to discover existing dates.")
        existing = _discover_dates_from_s3(s3, bucket, prefix, products)
        catalog = {
            "products": {
                product_id: {"available_dates": dates, "latest_date": dates[-1]}
                for product_id, dates in existing.items()
                if dates
            }
        }

    for product in products:
        entry = catalog["products"].setdefault(product.id, {"available_dates": []})
        dates = set(entry["available_dates"])
        dates.add(date_str)
        entry["available_dates"] = sorted(dates)
        entry["latest_date"] = entry["available_dates"][-1]

    catalog["updated_at"] = datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    s3.put_object(
        Bucket=bucket,
        Key=catalog_key,
        Body=json.dumps(catalog, indent=2),
        ContentType="application/json",
    )
    logger.info("Updated catalog: s3://%s/%s", bucket, catalog_key)


# ── Main ──────────────────────────────────────────────────────────────────────

PRODUCTS = [
    SST_ANOM_MOSAIC,
    OCEAN_CURRENT,
    SEA_LEVEL_ANOMALY,
    MARINE_HEATWAVE_DHD_MOSAIC,
    MARINE_HEATWAVE_SSTA_MOSAIC,
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Daily SSTA + GSLA + Marine Heatwave chunk pipeline"
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--date",
        metavar="DATE",
        help="Single date to process (YYYY-MM-DD). Default: 3 days ago.",
    )
    group.add_argument(
        "--date-range",
        nargs=2,
        metavar=("START", "END"),
        help="Inclusive date range to process (YYYY-MM-DD YYYY-MM-DD).",
    )
    group.add_argument(
        "--dates",
        nargs="+",
        metavar="DATE",
        help="Explicit list of dates to process (YYYY-MM-DD ...).",
    )
    return parser.parse_args()


def _resolve_dates(args: argparse.Namespace) -> list[datetime.datetime]:
    if args.date:
        return [datetime.datetime.strptime(args.date, "%Y-%m-%d")]
    if args.date_range:
        start = datetime.datetime.strptime(args.date_range[0], "%Y-%m-%d")
        end = datetime.datetime.strptime(args.date_range[1], "%Y-%m-%d")
        if start > end:
            raise ValueError(
                f"--date-range: start {args.date_range[0]} is after end {args.date_range[1]}"
            )
        dates, current = [], start
        while current <= end:
            dates.append(current)
            current += datetime.timedelta(days=1)
        return dates
    if args.dates:
        return [datetime.datetime.strptime(d, "%Y-%m-%d") for d in args.dates]
    return [datetime.datetime.now(datetime.UTC) - datetime.timedelta(days=3)]


def _run_chunking(date: datetime.datetime) -> bool:
    """Run all three chunking steps for one date. Returns True on success."""
    date_str = date.strftime("%Y-%m-%d")
    logger.info("--- SSTA chunking ---")
    try:
        create_ssta_chunks_for_date(date, BASE_DIR)
    except Exception as exc:
        logger.error("SSTA chunking failed for %s: %s", date_str, exc)
        return False

    logger.info("--- GSLA chunking ---")
    try:
        create_gsla_chunks_for_date(date, BASE_DIR)
    except Exception as exc:
        logger.error("GSLA chunking failed for %s: %s", date_str, exc)
        return False

    logger.info("--- Marine Heatwave chunking ---")
    try:
        create_mhw_chunks_for_date(date, BASE_DIR)
    except Exception as exc:
        logger.error("Marine Heatwave chunking failed for %s: %s", date_str, exc)
        return False

    return True


def _upload_date(s3: Any, bucket: str, prefix: str, date_str: str) -> int:
    """Upload all products for one date. Returns number of files uploaded."""
    total = 0
    for product in PRODUCTS:
        local_dir = BASE_DIR / product.id / date_str
        s3_prefix = f"{prefix}/{product.id}/{date_str}" if prefix else f"{product.id}/{date_str}"
        total += upload_dir_to_s3(local_dir, bucket, s3_prefix, s3)
    return total


def main() -> None:
    args = parse_args()

    try:
        dates = _resolve_dates(args)
    except ValueError as exc:
        logger.error("%s", exc)
        sys.exit(1)

    logger.info("=== Pipeline: %d date(s) to process ===", len(dates))

    # ── 1. Generate chunks ────────────────────────────────────────────────────
    failed_chunking: list[str] = []
    succeeded_dates: list[datetime.datetime] = []
    for date in dates:
        date_str = date.strftime("%Y-%m-%d")
        logger.info("--- Processing %s ---", date_str)
        if _run_chunking(date):
            succeeded_dates.append(date)
        else:
            failed_chunking.append(date_str)

    if failed_chunking:
        logger.error("Chunking failed for: %s", ", ".join(failed_chunking))

    # ── 2. Upload to S3 ───────────────────────────────────────────────────────
    s3_bucket = os.environ.get("S3_BUCKET")
    s3_prefix = os.environ.get("S3_PREFIX", "")

    if not s3_bucket:
        logger.info("No S3_BUCKET set in .env. Skipping upload.")
        if failed_chunking:
            sys.exit(1)
        return

    if not succeeded_dates:
        logger.info("No dates succeeded chunking; skipping upload.")
        sys.exit(1)

    logger.info("--- Uploading to s3://%s/ ---", s3_bucket)
    try:
        s3 = boto3.client("s3")
        total = 0
        for date in succeeded_dates:
            date_str = date.strftime("%Y-%m-%d")
            count = _upload_date(s3, s3_bucket, s3_prefix, date_str)
            total += count
            logger.info("  %s: %d files uploaded", date_str, count)
        logger.info("Uploaded %d files total.", total)
        for date in succeeded_dates:
            update_s3_catalog(s3, s3_bucket, s3_prefix, PRODUCTS, date.strftime("%Y-%m-%d"))
    except (BotoCoreError, ClientError) as exc:
        logger.error("S3 upload failed: %s", exc)
        sys.exit(1)

    if failed_chunking:
        sys.exit(1)
    logger.info("All done.")


if __name__ == "__main__":
    main()
