"""Date macro behavior."""

import time

from integ.ranger_macros import add_date_macros


def test_date_macros_add_local_spellings_without_replacing_existing_values():
    moment = time.strptime("2025-03-04", "%Y-%m-%d")
    macros = {"path": "/tmp/item"}

    result = add_date_macros(macros, moment)

    assert result is macros
    assert macros["path"] == "/tmp/item"
    assert macros["dt"] == "20250304"
    assert macros["date"] == "2025/03/04"
