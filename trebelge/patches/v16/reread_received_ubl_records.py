"""UBL records stored by the older reader are rebuilt from their XML, in place (trebelge.reread).

Only recorded as pending: it runs on a worker after the update (trebelge.background), never here."""


def execute():
    from trebelge.background import add

    add("reread")
