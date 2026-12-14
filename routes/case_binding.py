"""Internal exact-content binding for a future bounded case retry.

Not an identity classifier or authorization token. Do not expose fingerprints
to clients. Call only after upload validation.
"""
from hashlib import sha256
from pathlib import Path


def case_fingerprint(paths):
    paths = list(paths)
    if not 2 <= len(paths) <= 6:
        raise ValueError("Expected two to six validated photographs")
    digests = []
    for path in paths:
        digest = sha256()
        with Path(path).open("rb") as stream:
            for chunk in iter(lambda: stream.read(65536), b""):
                digest.update(chunk)
        digests.append(digest.digest())
    return sha256(b"board-sense-case-v1\x00" + bytes([len(digests)]) +
                  b"".join(sorted(digests))).hexdigest()
