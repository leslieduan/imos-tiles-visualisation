#!/usr/bin/env python3
# python:3.11  source visualization-venv/bin/activate
"""
Daily pipeline: generate SSTA and GSLA chunks for a given date, then upload
the results to an S3 bucket.

Usage:
    imos-live-visualization                    # process 3 days ago
    imos-live-visualization --date 2026-04-15  # process a specific date

Configuration (.env or environment variables):
    S3_BUCKET   — target S3 bucket name
    S3_PREFIX   — optional key prefix inside the bucket (default: "")

AWS credentials must be configured (via ~/.aws/credentials, env vars, or IAM role).
"""

import argparse
import datetime
import json
import logging
import os
import sys
from pathlib import Path

import boto3
from botocore.exceptions import BotoCoreError, ClientError
from dotenv import load_dotenv

load_dotenv()

from .ssta_chunking import create_ssta_chunks_for_date
from .gsla_chunking import create_chunks_for_date
from .marine_heatwave_chunking import create_chunks_for_date as create_mhw_chunks_for_date
from .constants import Product, SST_ANOM_MOSAIC, OCEAN_CURRENT, SEA_LEVEL_ANOMALY, MARINE_HEATWAVE_DHD_MOSAIC, MARINE_HEATWAVE_SSTA_MOSAIC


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

def upload_dir_to_s3(local_dir: Path, bucket: str, prefix: str, s3=None) -> int:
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


def _discover_dates_from_s3(s3, bucket: str, prefix: str, products: list[Product]) -> dict[str, list[str]]:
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


def update_s3_catalog(s3, bucket: str, prefix: str, products: list[Product], date_str: str) -> None:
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

    catalog["updated_at"] = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    s3.put_object(
        Bucket=bucket,
        Key=catalog_key,
        Body=json.dumps(catalog, indent=2),
        ContentType="application/json",
    )
    logger.info("Updated catalog: s3://%s/%s", bucket, catalog_key)


# ── Main ──────────────────────────────────────────────────────────────────────

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Daily SSTA + GSLA chunk pipeline")
    parser.add_argument(
        "--date",
        default=None,
        help="Date to process in YYYY-MM-DD format (default: 3 days ago)",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    if args.date:
        date = datetime.datetime.strptime(args.date, "%Y-%m-%d")
    else:
        date = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=3)

    date_str = date.strftime("%Y-%m-%d")
    logger.info("=== Daily pipeline for %s ===", date_str)

    # ── 1. Generate chunks ────────────────────────────────────────────────────
    logger.info("--- SSTA chunking ---")
    try:
        create_ssta_chunks_for_date(date, BASE_DIR)
    except Exception as exc:
        logger.error("SSTA chunking failed: %s", exc)
        sys.exit(1)

    logger.info("--- GSLA chunking ---")
    try:
        create_chunks_for_date(date, BASE_DIR)
    except Exception as exc:
        logger.error("GSLA chunking failed: %s", exc)
        sys.exit(1)

    logger.info("--- Marine Heatwave chunking ---")
    try:
        create_mhw_chunks_for_date(date, BASE_DIR)
    except Exception as exc:
        logger.error("Marine Heatwave chunking failed: %s", exc)
        sys.exit(1)

    # ── 2. Upload to S3 ───────────────────────────────────────────────────────
    s3_bucket = os.environ.get("S3_BUCKET")
    s3_prefix = os.environ.get("S3_PREFIX", "")

    if not s3_bucket:
        logger.info("No S3_BUCKET set in .env. Skipping upload.")
        return

    date_str = date.strftime("%Y-%m-%d")
    products = [SST_ANOM_MOSAIC, OCEAN_CURRENT, SEA_LEVEL_ANOMALY, MARINE_HEATWAVE_DHD_MOSAIC, MARINE_HEATWAVE_SSTA_MOSAIC]

    logger.info("--- Uploading to s3://%s/ ---", s3_bucket)
    total = 0
    try:
        s3 = boto3.client("s3")
        for product in products:
            local_dir = BASE_DIR / product.id / date_str
            prefix = f"{s3_prefix}/{product.id}/{date_str}" if s3_prefix else f"{product.id}/{date_str}"
            count = upload_dir_to_s3(local_dir, s3_bucket, prefix, s3)
            total += count
        logger.info("Uploaded %d files.", total)
        update_s3_catalog(s3, s3_bucket, s3_prefix, products, date_str)
    except (BotoCoreError, ClientError) as exc:
        logger.error("S3 upload failed: %s", exc)
        sys.exit(1)

    logger.info("All done.")


if __name__ == "__main__":
    main()
