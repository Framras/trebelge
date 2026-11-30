class EbelgeUsers:  # The target object of the parser
    """SAX-style target for ``xml.etree.ElementTree.XMLParser``.

    Streams the GIB registered-users list (``newUserPkList.xml``) and records, per tax id, the
    party's active mailboxes (posta kutusu, PK alias) per document type and whether it is an
    e-Fatura and/or e-Irsaliye user (it is when it has at least one active mailbox of that type).

    A mailbox (``Alias``) is active while it has no ``DeletionTime``; GİB lists every mailbox a
    user ever had, each with its ``CreationTime`` and, once closed, its ``DeletionTime``.

    The parser itself builds no tree, so memory stays flat no matter how large the file grows --
    provided the caller also streams the file in chunks (see ``trebelge.api.get_ebelge_users``)
    instead of reading it whole.

    Only the users the caller actually needs are kept: pass the tax ids of your own
    Customers/Suppliers as ``wanted`` and every other user is parsed and discarded. The list holds
    every registered user in Turkey (well over a million), while a company has at most a few
    thousand parties. ``wanted=None`` keeps every user.
    """

    # GİB's document types -> the flag they set and the label used on the parties' mailbox rows.
    DOCUMENT_TYPES = {
        "Invoice": ("is_efatura_user", "e-Fatura"),
        "DespatchAdvice": ("is_eirsaliye_user", "e-İrsaliye"),
    }
    TEXT_TAGS = ("Identifier", "Name", "CreationTime")

    def __init__(self, wanted=None):
        self.wanted = wanted
        self.return_data: dict[str, dict] = {}
        self.setup()

    @staticmethod
    def _local(tag):
        # Tolerate namespaced documents: "{uri}Identifier" -> "Identifier".
        return tag.rsplit("}", 1)[-1] if "}" in tag else tag

    def start(self, tag, attrib):  # Called for each opening tag.
        tag = self._local(tag)
        if tag in self.TEXT_TAGS:
            self._text_tag, self._parts = tag, []
        elif tag == "Document":
            self.document_type = self.DOCUMENT_TYPES.get(attrib.get("type"))
        elif tag == "Alias":
            self.alias = {"name": "", "creation": "", "deleted": False}

    def end(self, tag):  # Called for each closing tag.
        tag = self._local(tag)
        if tag in self.TEXT_TAGS and self._text_tag == tag:
            # Character data may arrive in several pieces (expat splits text at chunk boundaries).
            text = "".join(self._parts).strip()
            self._text_tag, self._parts = None, []
            if tag == "Identifier":
                self.tax_id = text
            elif self.alias is not None:
                self.alias["name" if tag == "Name" else "creation"] = text
        elif tag == "DeletionTime" and self.alias is not None:
            self.alias["deleted"] = True
        elif tag == "Alias":
            if self.alias and self.document_type and self.alias["name"] and not self.alias["deleted"]:
                flag, label = self.document_type
                self.flags[flag] = True
                self.aliases.append((label, self.alias["name"], self.alias["creation"] or None))
            self.alias = None
        elif tag == "Document":
            self.document_type = None
        elif tag == "User":
            if self.tax_id and (self.wanted is None or self.tax_id in self.wanted):
                self.return_data[self.tax_id] = {**self.flags, "aliases": self.aliases}
            self.setup()

    def data(self, data):
        if self._text_tag:
            self._parts.append(data)

    def close(self):  # Called when all data has been parsed.
        return self.return_data

    def setup(self):
        self.tax_id = ""
        self._text_tag = None
        self._parts = []
        self.document_type = None
        self.alias = None
        self.flags = {"is_efatura_user": False, "is_eirsaliye_user": False}
        self.aliases: list[tuple[str, str, str | None]] = []
