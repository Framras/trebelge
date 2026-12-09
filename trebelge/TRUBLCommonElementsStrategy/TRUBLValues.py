"""Small readers shared by the line-level strategies: a value as written, with its unit or currency."""

from xml.etree.ElementTree import Element


def text(parent: Element, ns: str, tag: str) -> str | None:
    value = parent.findtext('./' + ns + tag)
    return value.strip() if value is not None and value.strip() else None


def texts(parent: Element, ns: str, tag: str) -> list[str]:
    return [e.text.strip() for e in parent.findall('./' + ns + tag) if (e.text or '').strip()]


def flag(parent: Element, ns: str, tag: str) -> int | None:
    value = text(parent, ns, tag)
    return None if value is None else int(value.lower() in ('true', '1'))


def measured(values: dict, parent: Element, ns: str, tag: str, field: str, attribute: str, suffix: str) -> None:
    """A quantity or amount into <field> and its unitCode / currencyID into <field><suffix>."""
    element = parent.find('./' + ns + tag)
    if element is not None and (element.text or '').strip():
        values[field] = element.text.strip()
        if element.attrib.get(attribute):
            values[field + suffix] = element.attrib[attribute].strip()


def quantity(values: dict, parent: Element, ns: str, tag: str, field: str) -> None:
    measured(values, parent, ns, tag, field, 'unitCode', 'unitcode')


def amount(values: dict, parent: Element, ns: str, tag: str, field: str) -> None:
    measured(values, parent, ns, tag, field, 'currencyID', 'currencyid')


def records(strategy, parent: Element, cbc: str, cac: str, tag: str) -> list:
    """The records a strategy reads from each element with this tag (none read are left out)."""
    found = [strategy().process_element(e, cbc, cac) for e in parent.findall('./' + cac + tag)]
    return [record for record in found if record is not None]
