#!/usr/bin/env python3
"""
ranger-fm plugin: :enca / :deca commands
Encrypt/compress and decrypt/decompress current or selected files/dirs.

Encode flow:  compress → encrypt (ts passphrase, minute-res) → base64 → xci
Decode flow:  xco | tr -d '\\r' → base64 -d → decrypt → decompress

Compatible: Python 3.12+  (targeted at 3.14+)
Dependencies: xci/xco clipboard wrappers
Optional: age (preferred if available), falls back to openssl enc

ARCHITECTURE: Each helper is a pure function (bytes→bytes or paths→bytes) so the
pipeline stages can be tested, swapped, or composed independently.

CONFIGURATION (environment variables — ranger settings not used, see DIAGNOSIS below):
    ENCA_COMPRESSOR   lzma|gzip|zstd|bzip2|none   (default: lzma)
    ENCA_COMP_LEVEL   0-9                          (default: 6)
    ENCA_ENCRYPTOR    age|openssl|none              (default: auto-detect)

DIAGNOSIS: ranger's Settings.__getattr__ raises on unknown setting names
(tuple index out of range in types_of()), so we use env vars instead of
`set enca_*` in rc.conf. Export in shell profile or ranger's rifle.conf.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ranger.api.commands import Command as _Base
else:
    from ranger.api.commands import Command as _Base


from integ import archive as _archive_core
from integ.clipboard import read_bytes as _clipboard_paste
from integ.clipboard import write_bytes as _clipboard_copy

_get_config = _archive_core._get_config
_detect_encryptor = _archive_core._detect_encryptor
_resolve_encryptor = _archive_core._resolve_encryptor
_age_encrypt = _archive_core._age_encrypt
_age_decrypt = _archive_core._age_decrypt
_openssl_encrypt = _archive_core._openssl_encrypt
_openssl_decrypt = _archive_core._openssl_decrypt
_encrypt = _archive_core._encrypt
_decrypt = _archive_core._decrypt
_compress = _archive_core._compress
_decompress = _archive_core._decompress
_ts_passphrase = _archive_core._ts_passphrase
_tar_archive = _archive_core._tar_archive
_tar_extract = _archive_core._tar_extract
_encode_transport = _archive_core.encode_transport
_decode_transport = _archive_core.decode_transport
_DETECTED_ENCRYPTOR = _archive_core._DETECTED_ENCRYPTOR
_ENC_TAG_AGE = _archive_core._ENC_TAG_AGE
_ENC_TAG_OPENSSL = _archive_core._ENC_TAG_OPENSSL
_ENC_TAG_NONE = _archive_core._ENC_TAG_NONE
_TAG_LZMA = _archive_core._TAG_LZMA
_TAG_GZIP = _archive_core._TAG_GZIP
_TAG_ZSTD = _archive_core._TAG_ZSTD
_TAG_BZ2 = _archive_core._TAG_BZ2
_TAG_NONE = _archive_core._TAG_NONE
# ---------------------------------------------------------------------------
# Helpers — ranger selection
# ---------------------------------------------------------------------------


def _selected_paths(cmd: _Base) -> list[Path]:
    """Return paths of selected files/dirs (or the current file if none marked).

    WHY fallback to thisfile: single-file operation is the common case;
    multi-select via `V`/space is the batch case. Covers both ergonomically.
    """
    tfile = cmd.fm.thisfile
    marked = cmd.fm.thistab.get_selection()
    paths = [Path(f.path) for f in marked] if marked else []
    if not paths and tfile:
        paths = [Path(tfile.path)]
    if not paths:
        cmd.fm.notify("No file or directory selected.", bad=True)
    return paths


# ---------------------------------------------------------------------------
# :enca  —  encode / encrypt → clipboard
# ---------------------------------------------------------------------------


class enca(_Base):
    """:enca

    Pipeline: selected files/dirs → tar → compress → encrypt (UTC-minute ts) → base64 → xci
    """

    def execute(self) -> None:
        paths = _selected_paths(self)
        if not paths:
            return

        cfg = _get_config()
        comp_name = cfg["compressor"]
        comp_level = cfg["comp_level"]
        enc_backend = _resolve_encryptor(cfg["encryptor"])

        try:
            # STEP 1: tar archive (uncompressed)
            self.fm.notify(f"Archiving {len(paths)} item(s)…")
            archive = _tar_archive(paths)

            # STEP 2: compress with selected compressor
            self.fm.notify(f"Compressing ({comp_name}, level={comp_level})…")
            compressed = _compress(archive, comp_name, comp_level)

            # STEP 3: encrypt with minute-resolution timestamp (rollover-safe)
            passphrase = _ts_passphrase()
            self.fm.notify(f"Encrypting ({enc_backend})…")
            encrypted = _encrypt(compressed, passphrase, enc_backend)

            # STEP 4: base64 encode (transport-safe)
            encoded = _encode_transport(encrypted)

            # STEP 5: copy to clipboard via xci
            _clipboard_copy(encoded)

            names = ", ".join(p.name for p in paths[:3])
            if len(paths) > 3:
                names += f" … (+{len(paths) - 3})"
            self.fm.notify(
                f"enca: {names} → clipboard  "
                f"(ts={passphrase}, {enc_backend}, {comp_name}/{comp_level}, "
                f"{len(encoded):,} bytes b64)"
            )
        except Exception as exc:
            self.fm.notify(f"enca error: {exc}", bad=True)


# ---------------------------------------------------------------------------
# :deca  —  clipboard → decode / decrypt → extract
# ---------------------------------------------------------------------------


class deca(_Base):
    """:deca [passphrase]

    Pipeline: xco | tr -d '\\r' → base64 -d → decrypt (auto-detect) → decompress (auto-detect) → un-tar → cwd

    Without arguments the current UTC minute is used as passphrase.
    Pass an explicit ISO-minute string to decrypt from a different minute:
        :deca 2026-10-26T14:05
    """

    def execute(self) -> None:
        passphrase = self.arg(1) if self.arg(1) else _ts_passphrase()
        dest = Path(self.fm.thisdir.path)

        try:
            # STEP 1: paste from clipboard via xco & strip \r (Windows line-endings)
            self.fm.notify("Reading clipboard…")
            raw = _clipboard_paste()
            raw = raw.replace(b"\r", b"")

            # STEP 2: base64 decode
            decoded = _decode_transport(raw)

            # STEP 3: decrypt (auto-detect backend from tag)
            self.fm.notify(f"Decrypting (ts={passphrase})…")
            decrypted = _decrypt(decoded, passphrase)

            # STEP 4: decompress (auto-detect from tag)
            self.fm.notify("Decompressing…")
            tar_data = _decompress(decrypted)

            # STEP 5: extract into current dir
            self.fm.notify("Extracting…")
            names = _tar_extract(tar_data, dest)

            self.fm.notify(f"deca: extracted {len(names)} item(s) → {dest}")
        except Exception as exc:
            self.fm.notify(f"deca error: {exc}", bad=True)
        finally:
            # REFRESH: ranger dir listing to show newly extracted files
            self.fm.thisdir.load_content()
