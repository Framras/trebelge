"""Received addresses whose country was given by name only (no IdentificationCode, as in GİB's own
samples) were kept without a country, and answering them (İrsaliye Yanıtı) failed. The reader now
finds the country by its name; the received documents are read again from their XML on the
background runner (trebelge.background "reread"), never inside migrate."""


def execute() -> None:
    from trebelge.background import add

    add("reread")
