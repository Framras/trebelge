"""Received documents may have been answered outside ERPNext (the integrator's portal): ask the
integrators about every one still waiting, on the background runner (trebelge.answer_check), never
inside migrate."""


def execute():
    from trebelge.background import add

    add("check_answers")
