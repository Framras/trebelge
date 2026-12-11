# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""IBANs as written to an e-Belge and compared: without spaces, in capitals."""

from __future__ import annotations


def clean_iban(value: str | None) -> str:
    return "".join((value or "").split()).upper()
