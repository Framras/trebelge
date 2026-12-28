"""C3a: units are read through the code list's bindings, no longer from UOM.common_code
(trebelge.bindings.bind_units_by_common_code). A new install does the same on the worker."""

from trebelge.bindings import bind_units_by_common_code


def execute() -> None:
    bind_units_by_common_code()
