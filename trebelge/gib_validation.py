"""Validate UBL-TR documents against GİB's XSD and schematron.

Files live in ``trebelge/gib`` (see its README for sources and versions):

- ``xsd/``: UBL 2.1 schemas from GİB's UBL-TR 1.2.1 package.
- ``schematron/``: GİB's UBL-TR schematron from e-FaturaPaketi.
- ``compiled/UBL-TR_Main_Schematron.xsl``: the schematron compiled to XSLT 2 with the ISO
  Schematron skeleton in ``iso-schematron/``. Rebuild it with ``compile_schematron()`` after
  replacing the files in ``schematron/``.

GİB's schematron uses XPath 2.0, which lxml (XSLT 1.0) cannot run, so it runs on SaxonC-HE
(``saxonche``, open-source edition, no licence key). XSD validation uses lxml.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from frappe import _
from lxml import etree

GIB_DIR = Path(__file__).parent / "gib"
SCHEMATRON_SOURCE = GIB_DIR / "schematron" / "UBL-TR_Main_Schematron.xml"
COMPILED_SCHEMATRON = GIB_DIR / "compiled" / "UBL-TR_Main_Schematron.xsl"
ISO_STEPS = ("iso_dsdl_include.xsl", "iso_abstract_expand.xsl", "iso_svrl_for_xslt2.xsl")

# Root element (local name) -> main XSD.
MAIN_XSD = {
    "Invoice": "UBL-Invoice-2.1.xsd",
    "CreditNote": "UBL-CreditNote-2.1.xsd",
    "DespatchAdvice": "UBL-DespatchAdvice-2.1.xsd",
    "ReceiptAdvice": "UBL-ReceiptAdvice-2.1.xsd",
    "ApplicationResponse": "UBL-ApplicationResponse-2.1.xsd",
}

SVRL = "{http://purl.oclc.org/dsdl/svrl}"

# Never fetch external entities or DTDs from documents we validate.
_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)


@dataclass(frozen=True)
class Finding:
    location: str
    message: str


def _parse(xml: bytes) -> etree._ElementTree:
    return etree.ElementTree(etree.fromstring(xml, _PARSER))


@cache
def _xsd(root_name: str) -> etree.XMLSchema:
    return etree.XMLSchema(etree.parse(str(GIB_DIR / "xsd" / "maindoc" / MAIN_XSD[root_name])))


def validate_xsd(xml: bytes) -> list[Finding]:
    """XSD errors of a UBL-TR document; an empty list means it is valid."""
    doc = _parse(xml)
    root_name = etree.QName(doc.getroot()).localname
    if root_name not in MAIN_XSD:
        return [Finding("/", _("Desteklenmeyen belge türü: {0}").format(root_name))]
    schema = _xsd(root_name)
    if schema.validate(doc):
        return []
    return [Finding(f"satır {e.line}", e.message) for e in schema.error_log]


# Saxon -------------------------------------------------------------------------------------

_saxon_lock = threading.Lock()


@cache
def _saxon():
    from saxonche import PySaxonProcessor

    # license=False: open-source SaxonC-HE.
    processor = PySaxonProcessor(license=False)
    return processor, processor.new_xslt30_processor()


@cache
def _schematron_executable():
    _processor, xslt = _saxon()
    return xslt.compile_stylesheet(stylesheet_file=str(COMPILED_SCHEMATRON))


def validate_schematron(xml: bytes, earchive: bool = False) -> list[Finding]:
    """GİB schematron failures; an empty list means it passed.

    ``earchive``: GİB's ``type='earchive'`` parameter, required for e-Arşiv invoices
    (ProfileID EARSIVFATURA); see ``gib/schematron/Aciklamalar.txt``.
    """
    _parse(xml)  # refuse entities/DTDs before handing the text to Saxon
    with _saxon_lock:
        processor, _xslt = _saxon()
        executable = _schematron_executable()
        executable.clear_parameters()
        if earchive:
            executable.set_parameter("type", processor.make_string_value("earchive"))
        node = processor.parse_xml(xml_text=xml.decode("utf-8"))
        report = executable.transform_to_string(xdm_node=node)
    svrl = etree.fromstring(report.encode("utf-8"), _PARSER)
    return [
        Finding(failure.get("location", ""), " ".join((failure.findtext(f"{SVRL}text") or "").split()))
        for failure in svrl.iter(f"{SVRL}failed-assert", f"{SVRL}successful-report")
    ]


def compile_schematron() -> str:
    """Rebuild ``compiled/UBL-TR_Main_Schematron.xsl`` from ``schematron/``.

    Run after replacing GİB's schematron files:
    ``bench execute trebelge.gib_validation.compile_schematron``
    """
    _processor, xslt = _saxon()
    source = SCHEMATRON_SOURCE
    intermediates: list[Path] = []
    for index, step in enumerate(ISO_STEPS):
        stylesheet = xslt.compile_stylesheet(stylesheet_file=str(GIB_DIR / "iso-schematron" / step))
        last = index == len(ISO_STEPS) - 1
        target = COMPILED_SCHEMATRON if last else COMPILED_SCHEMATRON.with_suffix(f".step{index}.xml")
        stylesheet.transform_to_file(source_file=str(source), output_file=str(target))
        if not last:
            intermediates.append(target)
        source = target
    for path in intermediates:
        path.unlink()
    _schematron_executable.cache_clear()
    return str(COMPILED_SCHEMATRON)
