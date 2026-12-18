"""Opt-in staging inventory verification. Never grants identity or grade authority."""
import hashlib
import io
import json
import os
import re
import zipfile
from PIL import Image

LIBRARY_VERSION = 'recovery_v3'
INVENTORY_SHA256 = 'd4aa479975596acb4aee6780749ec1c257a75fe8eb0ee8cb5d65741a7ff9f5c2'
IMAGE_COUNT = 325
MAX_ENTRIES = 400
MAX_IMAGE = 24 * 1024 * 1024
MAX_PIXELS = 40_000_000
FORMATS = {'jpg': 'JPEG', 'jpeg': 'JPEG', 'png': 'PNG', 'webp': 'WEBP'}


def inventory_digest(names, rows):
    inventory = {'entries': sorted(names), 'images': {r['path']: r['sha256'] for r in rows}}
    return hashlib.sha256(json.dumps(inventory, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def read_manifest_library(file, approved_ids=(), *, expected_sha256):
    from routes.recovered_library_loader import verify_archive
    if os.getenv('RAILWAY_ENVIRONMENT_NAME') != 'staging' or os.getenv('BOARD_SENSE_ENV', '').lower() == 'production':
        raise RuntimeError('Staging library access only')
    ids = tuple(approved_ids)
    if len(ids) != len(set(ids)):
        raise ValueError('Duplicate approval')
    verify_archive(file, expected_sha256)
    records = []
    seen = set()
    approved = set(ids)
    with zipfile.ZipFile(file) as archive:
        names = archive.namelist()
        if len(names) != len(set(names)) or len(names) > MAX_ENTRIES:
            raise ValueError('Unexpected archive entries')
        info = archive.getinfo('library_index.json')
        if info.file_size > 2 * 1024 * 1024:
            raise ValueError('Index too large')
        rows = json.loads(archive.read(info))
        if not isinstance(rows, list) or len(rows) != IMAGE_COUNT:
            raise ValueError('Unexpected inventory count')
        if inventory_digest(names, rows) != INVENTORY_SHA256:
            raise ValueError('Trusted inventory mismatch')
        if {n for n in names if n.startswith('images/')} != {r['path'] for r in rows}:
            raise ValueError('Unexpected image entries')
        for row in rows:
            digest, path = row['sha256'], row['path']
            if (not re.fullmatch(r'[a-f0-9]{64}', digest) or digest in seen
                or not re.fullmatch(r'images/' + digest + r'\.(jpg|jpeg|png|webp)', path)):
                raise ValueError('Unexpected reference')
            seen.add(digest)
            info = archive.getinfo(path)
            if info.file_size > MAX_IMAGE:
                raise ValueError('Image too large')
            raw = archive.read(info)
            if hashlib.sha256(raw).hexdigest() != digest:
                raise ValueError('Image integrity mismatch')
            with Image.open(io.BytesIO(raw)) as image:
                if image.format != FORMATS[path.rsplit('.', 1)[1]] or image.width * image.height > MAX_PIXELS or getattr(image, 'n_frames', 1) != 1:
                    raise ValueError('Invalid image format or dimensions')
                image.verify()
            with Image.open(io.BytesIO(raw)) as image:
                image.load()
            if digest in approved:
                records.append(dict(id=digest, bytes=raw, sha256=digest, approved=True, authorized=True))
    if not approved <= seen or len(records) != len(ids):
        raise ValueError('Unknown approved reference')
    return dict(verified_count=len(seen), approved_count=len(records), records=records)

