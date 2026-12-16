"""Core bundle stages compose without importing Ranger or using its clipboard UI."""

import binascii

from integ import archive


def test_tar_compress_encrypt_pipeline_round_trip(tmp_path):
    source = tmp_path / "source.txt"
    source.write_bytes(b"plugin core payload\x00" * 12)
    destination = tmp_path / "out"
    destination.mkdir()

    tar_bytes = archive._tar_archive([source])
    compressed = archive._compress(tar_bytes, "gzip", 6)
    encrypted = archive._encrypt(compressed, "passphrase", "none")
    recovered_tar = archive._decompress(archive._decrypt(encrypted, "passphrase"))
    names = archive._tar_extract(recovered_tar, destination)

    assert names == ["source.txt"]
    assert (destination / "source.txt").read_bytes() == source.read_bytes()


def test_transport_encoding_round_trip_and_rejects_invalid_base64():
    encoded = archive.encode_transport(b"binary\x00payload")

    assert archive.decode_transport(encoded) == b"binary\x00payload"
    try:
        archive.decode_transport(b"not base64!")
    except binascii.Error:
        pass
    else:
        raise AssertionError("invalid transport data must be rejected")
