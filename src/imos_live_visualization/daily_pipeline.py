#!/usr/bin/env python3
# python:3.11  source visualization-venv/bin/activate
"""
Daily pipeline: generate SSTA and GSLA chunks for a given date, then upload
the results to an S3 bucket.

Usage:
    python daily_pipeline.py                         # process yesterday
    python daily_pipeline.py --date 2026-04-15      # process a specific date
    python daily_pipeline.py --date 2026-04-15 --s3-bucket my-bucket --s3-prefix ocean-data

Environment variables (alternative to CLI flags):
    S3_BUCKET   — target S3 bucket name
    S3_PREFIX   — optional key prefix inside the bucket (default: "")
    AWS_PROFILE — AWS profile to use (optional)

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

from .ssta_chunking import create_ssta_chunks_for_date
from .gsla_chunking import create_chunks_for_date


BASE_DIR = Path(__file__).parent.parent.parent / "generated-images"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-8s %(name)s - %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    stream=sys.stdout,
)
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
        help="Date to process in YYYY-MM-DD format (default: yesterday)",
    )
    parser.add_argument(
        "--s3-bucket",
        default=os.environ.get("S3_BUCKET"),
        help="S3 bucket to upload results to (or set S3_BUCKET env var)",
    )
    parser.add_argument(
        "--s3-prefix",
        default=os.environ.get("S3_PREFIX", ""),
        help="Key prefix inside the S3 bucket (default: empty)",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    # Resolve date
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
    if not args.s3_bucket:
        logger.info("No S3 bucket specified (--s3-bucket / S3_BUCKET). Skipping upload.")
        return

    local_dir = BASE_DIR / date.strftime("%y-%m-%d")
    prefix = f"{args.s3_prefix}/{date.strftime('%y-%m-%d')}" if args.s3_prefix else date.strftime("%y-%m-%d")

    logger.info("--- Uploading to s3://%s/%s/ ---", args.s3_bucket, prefix)
    try:
        count = upload_dir_to_s3(local_dir, args.s3_bucket, prefix)
        logger.info("Uploaded %d files.", count)
    except (BotoCoreError, ClientError) as exc:
        logger.error("S3 upload failed: %s", exc)
        sys.exit(1)

    logger.info("All done.")


if __name__ == "__main__":
    main()
