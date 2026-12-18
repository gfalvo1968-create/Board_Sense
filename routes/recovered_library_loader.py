"""Read the recovered library from a trusted local file or private staging S3.
No archive extraction, no public file serving, no automatic reference approval.
"""
import hashlib
import json
import os
import re
import tempfile
import zipfile

ARCHIVE_KEY = "SPIKE_reference_library_recovery_v3.zip"
ARCHIVE_SHA256 = "c79840293aab0a4ff1e81f8c1dcb1cbaf9bf8477de4d614dfc5fd344438f0fc4"
MAX_ARCHIVE = 220 * 1024 * 1024
MAX_IMAGE = 24 * 1024 * 1024

def verify_archive(file, expected_sha256=ARCHIVE_SHA256):
    file.seek(0)
    digest = hashlib.sha256()
    total = 0
    while True:
        chunk = file.read(1024 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > MAX_ARCHIVE:
            raise ValueError("Archive exceeds size limit")
        digest.update(chunk)
    if digest.hexdigest() != expected_sha256:
        raise ValueError("Archive integrity mismatch")
    file.seek(0)

def read_library(file, approved_ids=(), expected_sha256=ARCHIVE_SHA256):
    verify_archive(file, expected_sha256)
    approved = set(approved_ids)
    records = []
    seen = set()
    with zipfile.ZipFile(file) as archive:
        names = archive.namelist()
        if len(names) != len(set(names)) or len(names) > 400:
            raise ValueError("Unexpected archive entries")
        info = archive.getinfo("library_index.json")
        if info.file_size > 2 * 1024 * 1024:
            raise ValueError("Index too large")
        index = json.loads(archive.read(info))
        if not isinstance(index, list) or len(index) != 325:
            raise ValueError("Unexpected reference count")
        for row in index:
            digest, path = row["sha256"], row["path"]
            if not re.fullmatch(r"[a-f0-9]{64}", digest) or digest in seen:
                raise ValueError("Invalid or duplicate reference digest")
            if not re.fullmatch(r"images/" + digest + r"\.(jpg|jpeg|png|webp)", path):
                raise ValueError("Unexpected image path")
            seen.add(digest)
            info = archive.getinfo(path)
            if info.file_size > MAX_IMAGE:
                raise ValueError("Image too large")
            raw = archive.read(info)
            if hashlib.sha256(raw).hexdigest() != digest:
                raise ValueError("Image integrity mismatch")
            if digest in approved:
                records.append({"id": digest, "bytes": raw, "sha256": digest,
                                "approved": True, "authorized": True})
        if not approved <= seen:
            raise ValueError("Unknown approved reference")
    return {"verified_count": len(seen), "approved_count": len(records), "records": records}

def read_staging_bucket(approved_ids=()):
    from routes.reference_inspection_gate import staging_enabled
    if not staging_enabled():
        raise RuntimeError("Staging library access only")
    use_manifest = os.getenv("SPIKE_MANIFEST_LOADER_ENABLED") == "true"
    if use_manifest and os.getenv("BOARD_SENSE_ENV", "").lower() == "production":
        raise RuntimeError("Staging library access only")
    import boto3
    from botocore.config import Config
    client = boto3.client("s3",
        endpoint_url=os.environ["SPIKE_LIBRARY_ENDPOINT"],
        region_name=os.environ["SPIKE_LIBRARY_REGION"],
        aws_access_key_id=os.environ["SPIKE_LIBRARY_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["SPIKE_LIBRARY_SECRET_ACCESS_KEY"],
        config=Config(s3={"addressing_style": "virtual"}, connect_timeout=10,
                      read_timeout=60, retries={"max_attempts": 2}))
    response = client.get_object(Bucket=os.environ["SPIKE_LIBRARY_BUCKET"], Key=ARCHIVE_KEY)
    body = response["Body"]
    try:
        if response.get("ContentLength", MAX_ARCHIVE+1) > MAX_ARCHIVE:
            raise ValueError("Archive exceeds size limit")
        with tempfile.TemporaryFile() as file:
            total = 0
            for chunk in body.iter_chunks(chunk_size=1024*1024):
                total += len(chunk)
                if total > MAX_ARCHIVE:
                    raise ValueError("Archive exceeds size limit")
                file.write(chunk)
            if use_manifest:
                from routes.recovered_manifest_loader import read_manifest_library
                return read_manifest_library(file, approved_ids, expected_sha256=ARCHIVE_SHA256)
            return read_library(file, approved_ids)
    finally:
        body.close()

