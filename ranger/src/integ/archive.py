"""Reusable compression, encryption, and tar bundle operations for fmops."""

from __future__ import annotations

import base64
import gzip
import io
import lzma
import os
import shutil
import subprocess
import tarfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

# ---------------------------------------------------------------------------
# Configuration — env-based (avoids ranger settings crash)
# ---------------------------------------------------------------------------

# DIAGNOSIS: ranger.container.settings.Settings.__getattr__ calls types_of()
# which fails with IndexError on unregistered setting names. Using os.environ
# is crash-proof and works identically across ranger versions.


def _get_config() -> dict[str, str | int]:
    """Read ENCA_* config from environment. Returns dict with defaults."""
    return {
        "compressor": os.environ.get("ENCA_COMPRESSOR", "lzma").lower(),
        "comp_level": int(os.environ.get("ENCA_COMP_LEVEL", "6")),
        "encryptor": os.environ.get("ENCA_ENCRYPTOR", "auto").lower(),
    }


# ---------------------------------------------------------------------------
# Configuration — encryption backend auto-detection
# ---------------------------------------------------------------------------

# WHY auto-detect: `age` is preferred (purpose-built, audited) but not
# packaged on Ubuntu 24.04. `openssl` is universally available.
# EXTENSIBILITY: add new backends by extending _ENCRYPTORS and _detect_encryptor.


def _detect_encryptor() -> str:
    """Return best available encryptor: 'age' > 'openssl' > 'none'.

    ALGORITHM: check PATH via shutil.which; first hit wins.
    Cached after first call via module-level global.
    """
    global _DETECTED_ENCRYPTOR
    if _DETECTED_ENCRYPTOR is not None:
        return _DETECTED_ENCRYPTOR

    if shutil.which("age"):
        _DETECTED_ENCRYPTOR = "age"
    elif shutil.which("openssl"):
        _DETECTED_ENCRYPTOR = "openssl"
    else:
        _DETECTED_ENCRYPTOR = "none"
    return _DETECTED_ENCRYPTOR


_DETECTED_ENCRYPTOR: str | None = None


def encode_transport(data: bytes) -> bytes:
    """Base64-encode a payload for clipboard-safe transfer."""
    return base64.b64encode(data)


def decode_transport(data: bytes) -> bytes:
    """Decode and validate a base64 clipboard transport payload."""
    return base64.b64decode(data, validate=True)


def _resolve_encryptor(cfg_value: str) -> str:
    """Resolve 'auto' to detected backend, or validate explicit choice."""
    if cfg_value == "auto":
        return _detect_encryptor()
    if cfg_value in ("age", "openssl", "none"):
        return cfg_value
    raise ValueError(f"unknown ENCA_ENCRYPTOR: {cfg_value!r}")


# ---------------------------------------------------------------------------
# Helpers — encryption backends
# ---------------------------------------------------------------------------

# --- age backend ---
# WHY age: simpler CLI, no keyring state, passphrase-only mode fits the
# ephemeral-timestamp use case. Single binary, auditable.
# DIAGNOSIS: AGE_PASSPHRASE env var requires age >= 1.1.0.


def _age_encrypt(data: bytes, passphrase: str) -> bytes:
    """Encrypt *data* with age symmetric passphrase. Returns ASCII-armored."""
    env = {**os.environ, "AGE_PASSPHRASE": passphrase}
    proc = subprocess.run(
        ["age", "-p", "-a"],  # -a = armor (ASCII safe for base64 chain)
        input=data,
        capture_output=True,
        env=env,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"age encrypt failed: {proc.stderr.decode().strip()}")
    return proc.stdout


def _age_decrypt(data: bytes, passphrase: str) -> bytes:
    """Decrypt *data* with age symmetric passphrase."""
    env = {**os.environ, "AGE_PASSPHRASE": passphrase}
    proc = subprocess.run(
        ["age", "-d"],
        input=data,
        capture_output=True,
        env=env,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"age decrypt failed (wrong timestamp?): {proc.stderr.decode().strip()}"
        )
    return proc.stdout


# --- openssl backend ---
# WHY openssl: universally available on Linux (Ubuntu, Arch, Alpine, macOS).
# Uses aes-256-cbc with pbkdf2 key derivation — good enough for ephemeral
# timestamp-based passphrases.
# DIAGNOSIS: `-pbkdf2` requires openssl >= 1.1.1 (Ubuntu 20.04+, Arch always).
# The `-iter 100000` is fast enough for minute-resolution passphrases.

_OPENSSL_CIPHER = "aes-256-cbc"
_OPENSSL_ITER = "100000"


def _openssl_encrypt(data: bytes, passphrase: str) -> bytes:
    """Encrypt *data* with openssl symmetric passphrase."""
    proc = subprocess.run(
        [
            "openssl",
            "enc",
            f"-{_OPENSSL_CIPHER}",
            "-pbkdf2",
            "-iter",
            _OPENSSL_ITER,
            "-pass",
            f"pass:{passphrase}",
            "-a",  # base64-armor output (like age -a)
        ],
        input=data,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"openssl encrypt failed: {proc.stderr.decode().strip()}")
    return proc.stdout


def _openssl_decrypt(data: bytes, passphrase: str) -> bytes:
    """Decrypt *data* with openssl symmetric passphrase."""
    proc = subprocess.run(
        [
            "openssl",
            "enc",
            f"-{_OPENSSL_CIPHER}",
            "-d",
            "-pbkdf2",
            "-iter",
            _OPENSSL_ITER,
            "-pass",
            f"pass:{passphrase}",
            "-a",  # input is base64-armored
        ],
        input=data,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"openssl decrypt failed (wrong timestamp?): {proc.stderr.decode().strip()}"
        )
    return proc.stdout


# --- dispatch ---

# Magic prefix so :deca auto-detects which backend was used for encryption.
# FORMAT: 2-byte backend tag + encrypted data
_ENC_TAG_AGE = b"EA"
_ENC_TAG_OPENSSL = b"EO"
_ENC_TAG_NONE = b"E0"
_ENC_TAG_LEN = 2


def _encrypt(data: bytes, passphrase: str, backend: str) -> bytes:
    """Encrypt *data* with the specified backend. Prepends backend tag."""
    if backend == "age":
        return _ENC_TAG_AGE + _age_encrypt(data, passphrase)
    elif backend == "openssl":
        return _ENC_TAG_OPENSSL + _openssl_encrypt(data, passphrase)
    elif backend == "none":
        return _ENC_TAG_NONE + data
    else:
        raise ValueError(f"unknown encryptor backend: {backend!r}")


def _decrypt(payload: bytes, passphrase: str) -> bytes:
    """Auto-detect encryption backend from tag and decrypt.

    ALGORITHM: read 2-byte prefix to select backend; strip prefix before
    passing to backend-specific decryptor.
    DIAGNOSIS: if tag is unrecognized, assume legacy age format (no tag).
    """
    if len(payload) < _ENC_TAG_LEN:
        raise ValueError("payload too short — missing encryption tag")

    tag = payload[:_ENC_TAG_LEN]
    body = payload[_ENC_TAG_LEN:]

    if tag == _ENC_TAG_AGE:
        return _age_decrypt(body, passphrase)
    elif tag == _ENC_TAG_OPENSSL:
        return _openssl_decrypt(body, passphrase)
    elif tag == _ENC_TAG_NONE:
        return body
    else:
        # FALLBACK: assume legacy format (raw age, no tag) for backward compat
        return _age_decrypt(payload, passphrase)


# ---------------------------------------------------------------------------
# Helpers — compressor selection
# ---------------------------------------------------------------------------

# WHY pluggable compressor: different use-cases favour different tradeoffs —
#   lzma: best ratio, slow (default, good for clipboard-size payloads)
#   gzip: fast, universally available
#   zstd: best speed/ratio, requires pyzstd
#   bzip2: middle ground, stdlib only
#   none: skip compression (already-compressed or speed-critical)
# EXTENSIBILITY: add new compressor by adding branch to _compress/_decompress.

# Magic bytes prefixed to compressed payload so :deca auto-detects compressor
# without needing config on the receiving side.
# FORMAT: 4-byte tag + compressed data
_TAG_LZMA = b"EL\x01\x00"
_TAG_GZIP = b"EG\x01\x00"
_TAG_ZSTD = b"EZ\x01\x00"
_TAG_BZ2 = b"EB\x01\x00"
_TAG_NONE = b"EN\x01\x00"
_TAG_LEN = 4


def _compress(data: bytes, name: str, level: int) -> bytes:
    """Compress *data* using the named compressor. Returns tag + compressed bytes."""
    if name == "lzma":
        return _TAG_LZMA + lzma.compress(data, preset=min(level, 9))
    elif name == "gzip":
        return _TAG_GZIP + gzip.compress(data, compresslevel=min(level, 9))
    elif name == "bzip2":
        import bz2

        return _TAG_BZ2 + bz2.compress(data, compresslevel=min(level, 9))
    elif name == "zstd":
        # REQUIRES: pip install pyzstd
        try:
            import pyzstd
        except ImportError as exc:
            raise RuntimeError("zstd compressor requires `pyzstd` package") from exc
        return _TAG_ZSTD + pyzstd.compress(data, level_or_option=min(level, 22))
    elif name == "none":
        return _TAG_NONE + data
    else:
        raise ValueError(f"unsupported compressor: {name!r}")


def _decompress(payload: bytes) -> bytes:
    """Auto-detect compressor from tag prefix and decompress."""
    if len(payload) < _TAG_LEN:
        raise ValueError("payload too short — missing compressor tag")

    tag = payload[:_TAG_LEN]
    body = payload[_TAG_LEN:]

    if tag == _TAG_LZMA:
        return lzma.decompress(body)
    elif tag == _TAG_GZIP:
        return gzip.decompress(body)
    elif tag == _TAG_BZ2:
        import bz2

        return bz2.decompress(body)
    elif tag == _TAG_ZSTD:
        try:
            import pyzstd
        except ImportError as exc:
            raise RuntimeError("zstd decompressor requires `pyzstd` package") from exc
        return pyzstd.decompress(body)
    elif tag == _TAG_NONE:
        return body
    else:
        # FALLBACK: assume legacy format (raw lzma, no tag) for backward compat
        return lzma.decompress(payload)


# ---------------------------------------------------------------------------
# Helpers — passphrase
# ---------------------------------------------------------------------------

# WHY minute-resolution UTC: deterministic shared secret between sender/receiver
# within the same minute window without any key exchange.
# DIAGNOSIS: if decrypt fails, most likely the minute rolled over between
# enca and deca — pass explicit ts to :deca to compensate.

_ROLLOVER_THRESHOLD_S = 30  # seconds remaining before minute boundary


def _ts_passphrase() -> str:
    """Generate a deterministic passphrase from the current UTC minute.

    ROLLOVER FIX: if fewer than _ROLLOVER_THRESHOLD_S seconds remain in the
    current minute, round UP to the next minute. This gives the receiver a
    full ≥30s window instead of a near-zero one.
    ALGORITHM: check seconds component; if >= (60 - threshold), add 60s to
    the timestamp before truncating to minute.
    DIAGNOSIS: if sender rounded up but receiver calls :deca in the "old"
    minute, the auto-ts won't match — pass explicit ts.
    """
    now = datetime.now(timezone.utc)
    seconds_left = 60 - now.second
    if seconds_left <= _ROLLOVER_THRESHOLD_S:
        # Round up: advance to next minute
        now = now + timedelta(seconds=seconds_left)
    return now.strftime("%Y-%m-%dT%H:%M")


# ---------------------------------------------------------------------------
# Helpers — tar archiving
# ---------------------------------------------------------------------------


def _tar_archive(paths: list[Path]) -> bytes:
    """Create an in-memory .tar (uncompressed) archive from *paths*.

    WHY separate from compression: compression is now pluggable via
    _compress/_decompress, so tar is always raw here.
    """
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for p in paths:
            # arcname=p.name strips parent dirs → flat archive
            tar.add(str(p), arcname=p.name)
    return buf.getvalue()


def _tar_extract(data: bytes, dest: Path) -> list[str]:
    """Extract a .tar archive from *data* into *dest*. Return member names."""
    buf = io.BytesIO(data)
    with tarfile.open(fileobj=buf, mode="r") as tar:
        names = tar.getnames()
        # filter="data" (safe extraction) available py3.12+; we require 3.12
        tar.extractall(path=str(dest), filter="data")
    return names
