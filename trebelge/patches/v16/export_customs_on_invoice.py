"""S2: an export invoice's customs declaration (GÇB Tescil No, Fiili İhracat Tarihi) is shown on the
Sales Invoice. Those GTB reported before are copied there on the background runner
(trebelge.ebelge_status.copy_reported_customs), never inside migrate."""


def execute() -> None:
    from trebelge.background import add

    add("export_customs")
