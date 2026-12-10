"""Received records get their answer deadline and state (trebelge.answers); those kept before are
filled on the background runner (trebelge.background), never inside migrate."""


def execute():
    from trebelge.background import add

    add("answer_states")
