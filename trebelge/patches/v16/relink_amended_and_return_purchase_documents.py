"""Purchase documents are linked again to received records by number, amended and return ones included.

Only recorded as pending: it runs on a worker after the update (trebelge.background), never here."""


def execute():
    from trebelge.background import add

    add("relink")
