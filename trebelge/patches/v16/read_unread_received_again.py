"""Received e-Belge that could not be read are read again from their own XML.

Only recorded as pending: it runs on a worker after the update (trebelge.background), never here."""


def execute():
    from trebelge.background import add

    add("read_unread")
