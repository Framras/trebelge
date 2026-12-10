"""e-Fatura Senaryosu became a link to GİB's scenario list: the stored Ticari / Temel become
TICARIFATURA / TEMELFATURA on the background runner (trebelge.scenarios.convert_legacy_values),
never inside migrate. Until then they are read as their codes."""


def execute():
    from trebelge.background import add

    add("scenario_values")
