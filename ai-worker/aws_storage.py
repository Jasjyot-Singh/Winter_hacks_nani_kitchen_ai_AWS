"""Safe optional Amazon S3 helper for Nani's Kitchen AI.

Only performs S3 calls when NANI_S3_BUCKET is set in the environment.
Never raises on S3 failures so local video workflows keep working cleanly.
"""

from __future__ import annotations

import os
import sys

_PY_DEPS = os.environ.get("NANI_PY_DEPS", r"D:\py_deps")
if os.path.isdir(_PY_DEPS) and _PY_DEPS not in sys.path:
    sys.path.append(_PY_DEPS)


def get_bucket_name() -> str:
    return os.environ.get("NANI_S3_BUCKET", "").strip()


def get_region_name() -> str:
    return os.environ.get("AWS_REGION", "ap-south-1").strip() or "ap-south-1"


def get_s3_client():
    import boto3

    return boto3.client("s3", region_name=get_region_name())


def upload_file_to_s3(local_path: str, s3_key: str, content_type: str | None = None) -> dict | None:
    """Upload a local file to NANI_S3_BUCKET and return metadata + 1-hour presigned GET URL."""
    bucket = get_bucket_name()
    if not bucket or not local_path or not os.path.exists(local_path):
        return None
    try:
        s3 = get_s3_client()
        extra_args = {"ContentType": content_type} if content_type else None
        if extra_args:
            s3.upload_file(local_path, bucket, s3_key, ExtraArgs=extra_args)
        else:
            s3.upload_file(local_path, bucket, s3_key)
        url = s3.generate_presigned_url(
            "get_object",
            Params={"Bucket": bucket, "Key": s3_key},
            ExpiresIn=3600,
        )
        return {
            "bucket": bucket,
            "region": get_region_name(),
            "s3Key": s3_key,
            "s3Uri": f"s3://{bucket}/{s3_key}",
            "presignedGetUrl": url,
        }
    except Exception as exc:  # noqa: BLE001
        print(f"[AWS S3] Non-fatal mirror skipped ({exc})", flush=True)
        return None


def generate_presigned_put_url(s3_key: str, expires_seconds: int = 900, content_type: str = "video/mp4") -> dict | None:
    """Generate a presigned PUT URL for direct upload into NANI_S3_BUCKET."""
    bucket = get_bucket_name()
    if not bucket:
        return None
    try:
        s3 = get_s3_client()
        url = s3.generate_presigned_url(
            "put_object",
            Params={"Bucket": bucket, "Key": s3_key, "ContentType": content_type},
            ExpiresIn=expires_seconds,
        )
        return {
            "bucket": bucket,
            "region": get_region_name(),
            "s3Key": s3_key,
            "uploadUrl": url,
            "expiresInSeconds": expires_seconds,
        }
    except Exception as exc:  # noqa: BLE001
        print(f"[AWS S3] Presign skipped ({exc})", flush=True)
        return None

