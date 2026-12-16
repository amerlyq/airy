"""Ranger collision suffix policy stays at the adapter boundary."""

from plugins.pasteflow import predict_moves


def test_ranger_safe_paths_include_batch_reservations(tmp_path):
    (tmp_path / "same.txt").touch()

    moves = predict_moves(
        ["/first/same.txt", "/second/same.txt"], str(tmp_path), overwrite=False
    )

    assert list(moves.values()) == [
        str(tmp_path / "same.txt_"),
        str(tmp_path / "same.txt_0"),
    ]
