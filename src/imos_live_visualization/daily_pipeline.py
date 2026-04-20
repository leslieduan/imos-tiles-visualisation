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
import logging
import os
import sys
from pathlib import Path

import boto3
from botocore.exceptions import BotoCoreError, ClientError
from dotenv import load_dotenv

load_dotenv()

from .ssta_chunking import create_ssta_chunks_for_date, SSTA
from .gsla_chunking import create_chunks_for_date, OCEAN_CURRENT, SEA_LEVEL_ANOMALY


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

def upload_dir_to_s3(local_dir: Path, bucket: str, prefix: str) -> int:
    """
    Upload every file under local_dir to s3://bucket/prefix/<relative-path>.
    Returns the number of files uploaded.
    """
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

    # ── 2. Upload to S3 ───────────────────────────────────────────────────────
    s3_bucket = os.environ.get("S3_BUCKET")
    s3_prefix = os.environ.get("S3_PREFIX", "")

    if not s3_bucket:
        logger.info("No S3_BUCKET set in .env. Skipping upload.")
        return

    date_str = date.strftime("%y-%m-%d")
    products = [SSTA, OCEAN_CURRENT, SEA_LEVEL_ANOMALY]

    logger.info("--- Uploading to s3://%s/ ---", s3_bucket)
    total = 0
    try:
        for product in products:
            local_dir = BASE_DIR / product / date_str
            prefix = f"{s3_prefix}/{product}/{date_str}" if s3_prefix else f"{product}/{date_str}"
            count = upload_dir_to_s3(local_dir, s3_bucket, prefix)
            total += count
        logger.info("Uploaded %d files.", total)
    except (BotoCoreError, ClientError) as exc:
        logger.error("S3 upload failed: %s", exc)
        sys.exit(1)

    logger.info("All done.")


if __name__ == "__main__":
    main()
