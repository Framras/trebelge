"""Our answers are kept as outgoing e-Belge (trebelge.sent_answers): the İrsaliye Yanıtı sent before
get their records on the background runner (trebelge.background), never inside migrate."""


def execute():
    from trebelge.background import add

    add("earlier_answers")
