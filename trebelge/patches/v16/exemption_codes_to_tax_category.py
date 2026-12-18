"""The exemption code, and with it the invoice type, comes from the document's Tax Category, no longer from
the lines' Item Tax Templates: the bindings move on the background runner
(trebelge.bindings.move_exemptions_to_categories), never inside migrate."""


def execute():
    from trebelge.background import add

    add("exemption_categories")
