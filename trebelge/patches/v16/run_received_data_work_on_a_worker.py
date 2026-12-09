"""The received-record work of the previous release ran inside migrate and on workers that were
restarted under it: reading unread records again stopped at the first despatch, re-reading stored
records was cut off. Queue all of it again on the background runner (trebelge.background); it can
run again safely."""


def execute():
    from trebelge.background import add

    for work in ("read_unread", "reread", "relink"):
        add(work)
