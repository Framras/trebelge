# Copyright (c) 2026, Framras AS-Izmir and Contributors
# See license.txt

"""Doğrudan Entegrasyon: the company sends its e-Fatura and e-İrsaliye to GİB's Merkez itself, and
issues its e-Arşiv invoices itself.

It is built into trebelge and is not an Entegratör: it is switched on per document type on
"TR GIB eBelge Company Settings" (section "Doğrudan Entegrasyon"), and the types left off keep
going through the chosen Entegratör (e.g. e-Fatura direct, e-Arşiv with İzibiz).

Sending (Entegrasyon Kılavuzu v1.10, Ek-3 Yazılım Standartları v1.4):

- "GİB'e Doğrudan Gönder" on a submitted e-Fatura (Sales Invoice) or e-İrsaliye (Delivery Note)
  gives it its number (same rule as the GİB Portal: after the highest of its series and year in
  "Fatura No" / "İrsaliye No") and an ETTN, both kept for every later attempt, and queues it.
  The same zarf and web service carry both (Ek-1 v1.5); an e-İrsaliye to a customer who is not
  an e-İrsaliye user goes to GİB's virtual receiver.
- The background job builds the UBL-TR XML, checks it against GİB's XSD and schematron, signs
  it with the company's mali mühür (Sunucu İmzası), puts it in a zarf (trebelge.zarf) and calls
  Merkez's ``sendDocument``. The zarf ID is kept until GİB answers for it, so a send whose answer
  was lost is recognised (fault 2001) rather than sent twice.
- Every 10 minutes ``check_open`` asks Merkez (``getApplicationResponse``) for the status of the
  sent zarfs: 1300 completes it; a failure code (Ek-2 §4) lets it be sent again with the same
  number and ETTN in a new zarf.

e-Arşiv (e-Arşiv Teknik Kılavuzu v1.20): the same button numbers and signs the invoice; it is
not sent to Merkez but kept ("Düzenlendi"), e-mailed to the buyer when it is electronic (the
signed XML and a PDF), and reported to GİB in the daily e-Arşiv report.

Merkez accepts calls only from the static IPs given in GİB's Test/Canlı Tanım Formu.
"""

from __future__ import annotations

import base64
import uuid

import frappe
import requests
from frappe import _
from frappe.utils import cint, now_datetime
from lxml import etree

from trebelge.integrators import SETTINGS_DOCTYPE

RECORD = "TR GIB Dogrudan Gonderim"
EFATURA = "e-Fatura"
EIRSALIYE = "e-İrsaliye"
EARSIV = "e-Arşiv"
ISSUED = "Düzenlendi"  # an e-Arşiv invoice signed and kept, not yet reported
# Which settings switch sends which document type, made from which doctype.
DIRECT = {
    (EFATURA, "Sales Invoice"): "direct_efatura",
    (EIRSALIYE, "Delivery Note"): "direct_eirsaliye",
    (EARSIV, "Sales Invoice"): "direct_earsiv",
}
# The gönderici birimi (GB) and posta kutusu (PK) aliases each switch needs.
ALIASES = {
    "direct_efatura": ("efatura_sender_alias", "efatura_postbox_alias"),
    "direct_eirsaliye": ("eirsaliye_sender_alias", "eirsaliye_postbox_alias"),
    "direct_earsiv": (),  # no mailbox: the buyer gets it by e-mail
}
# GİB's virtual receiver of e-İrsaliye to customers outside the e-İrsaliye system.
VIRTUAL_RECEIVER = ("urn:mail:irsaliyepk@gib.gov.tr", "3900892152")
PLACEHOLDER_TAX_IDS = ("11111111111", "2222222222", "5555555555")
MERKEZ = {
    "Test": "https://merkeztest.efatura.gov.tr/EFaturaMerkez/services/EFatura",
    "Canlı": "https://merkez.efatura.gov.tr/EFaturaMerkez/services/EFatura",
}
SOAP = "http://www.w3.org/2003/05/soap-envelope"
EF = "http://gib.gov.tr/vedop3/eFatura"
TIMEOUT = 120
FAULT_ALREADY_RECEIVED = 2001  # ZARF ID SISTEMDE MEVCUT
COMPLETED = {1300, 1235}  # delivered; 1235: delivered, then made subject to cancellation


class GibFault(Exception):
    """An EFaturaFault from GİB's web service (Ek-3 §8)."""

    def __init__(self, code: int, message: str):
        self.code = code
        super().__init__(f"{code} {message}")


# Settings ---------------------------------------------------------------------------------------


def sends_directly(company: str, document_type: str, doctype: str = "Sales Invoice") -> bool:
    """Does ``company`` send ``document_type`` made from ``doctype`` by Doğrudan Entegrasyon (not
    by its Entegratör)? e-Fatura from Sales Invoices and e-İrsaliye from Delivery Notes; purchase
    returns and e-İrsaliye from Stock Entries still go through the Entegratör."""
    switch = DIRECT.get((document_type, doctype))
    return bool(switch and cint(frappe.db.get_value(SETTINGS_DOCTYPE, {"company": company}, switch)))


def validate_direct(settings) -> None:
    """Company settings: Doğrudan Entegrasyon needs the company's own signature and, per document
    type, its gönderici birimi (GB) and posta kutusu (PK)."""
    switches = [switch for switch in ALIASES if settings.get(switch)]
    if not switches:
        return
    if not settings.get("server_signing"):
        frappe.throw(_("Doğrudan Entegrasyon için Sunucu İmzası (mali mühür) gerekir."), title=_("Doğrudan Entegrasyon"))
    meta = frappe.get_meta(settings.doctype)
    for switch in switches:
        for field in ALIASES[switch]:
            if not (settings.get(field) or "").strip():
                frappe.throw(
                    _("Doğrudan Entegrasyon için {0} gerekir.").format(_(meta.get_label(field))), title=_("Doğrudan Entegrasyon")
                )


def outcome(code: int | None) -> str:
    """The record's status for a zarf status code."""
    if code in COMPLETED:
        return "Tamamlandı"
    if code is not None and (1110 <= code < 1200 or code in (1215, 1230)):
        return "Hata"
    return "Gönderildi"


# Sending ----------------------------------------------------------------------------------------


@frappe.whitelist(methods=["POST"])
def send_sales_invoice(sales_invoice: str) -> str:
    """"GİB'e Doğrudan Gönder" on an e-Fatura or e-Arşiv invoice: number it (first time) and queue
    it; returns the record."""
    from trebelge import series

    si = frappe.get_doc("Sales Invoice", sales_invoice)
    document_type = series.document_type(si)
    _may_queue(si, document_type)
    return _queue(si, document_type, "sales_invoice")


@frappe.whitelist(methods=["POST"])
def send_delivery_note(delivery_note: str) -> str:
    """"GİB'e Doğrudan Gönder" on a Delivery Note's e-İrsaliye; returns the record."""
    dn = frappe.get_doc("Delivery Note", delivery_note)
    _may_queue(dn, EIRSALIYE)
    if dn.is_return:
        frappe.throw(_("İade irsaliyesi e-İrsaliye olarak gönderilmez."), title=_("Doğrudan Entegrasyon"))
    return _queue(dn, EIRSALIYE, "delivery_note")


def _may_queue(source, document_type: str) -> None:
    source.check_permission("submit")
    if source.docstatus != 1:
        frappe.throw(_("Yalnız onaylanmış belgeler gönderilebilir."), title=_("Doğrudan Entegrasyon"))
    if not sends_directly(source.company, document_type, source.doctype):
        frappe.throw(
            _("{0} {1} belgelerini Doğrudan Entegrasyonla göndermiyor.").format(source.company, document_type),
            title=_("Doğrudan Entegrasyon"),
        )


def _queue(source, document_type: str, link_field: str) -> str:
    """Number the document (first time; the number and ETTN are kept for every later attempt),
    give it a zarf ID when it needs a new one, and queue it."""
    from trebelge import portal, series

    name = frappe.db.get_value(RECORD, {link_field: source.name})
    record = frappe.get_doc(RECORD, name) if name else frappe.new_doc(RECORD)
    if name and record.status != "Hata":
        frappe.throw(_("{0} zaten gönderimde: {1}.").format(source.name, _(record.status)), title=_("Doğrudan Entegrasyon"))

    if not record.invoice_number:
        number_field = portal.NUMBER_FIELDS[source.doctype]
        if (source.get(number_field) or "").strip():
            frappe.throw(
                _("Bu belgenin numarası zaten var ({0}); başka yoldan gönderilmiş olabilir.").format(source.get(number_field).strip()),
                title=_("Doğrudan Entegrasyon"),
            )
        # One number at a time per company: lock its settings until this request ends.
        frappe.db.get_value(SETTINGS_DOCTYPE, {"company": source.company}, "name", for_update=True)
        year = cint(str(source.posting_date)[:4])
        record.invoice_number = portal.next_number(source.company, series.document_series(source), year, source.doctype)
        record.ettn = str(uuid.uuid4()).upper()
        source.db_set(number_field, record.invoice_number)
    if not record.envelope_id or outcome(record.status_code) == "Hata":
        # A zarf GİB refused is not sent again; a zarf whose fate is unknown is (GİB tells).
        record.envelope_id, record.status_code, record.status_description = str(uuid.uuid4()), None, None
    record.update(
        {
            link_field: source.name,
            "document_type": document_type,
            "company": source.company,
            "customer": source.customer,
            "status": "Kuyrukta",
            "error": None,
        }
    )
    record.save(ignore_permissions=True)
    frappe.enqueue("trebelge.direct.process", queue="long", record=record.name, enqueue_after_commit=True)
    return record.name


def process(record: str) -> None:
    """Build, sign and send one queued e-Fatura or e-İrsaliye (background job)."""
    doc = frappe.get_doc(RECORD, record)
    if doc.status != "Kuyrukta":
        return
    savepoint = "trebelge_direct_send"
    frappe.db.savepoint(savepoint)
    try:
        _send(doc)
    except GibFault as fault:
        frappe.db.rollback(save_point=savepoint)
        doc.reload()
        if fault.code == FAULT_ALREADY_RECEIVED:
            # GİB already holds this zarf (an earlier answer was lost): follow it.
            environment = frappe.db.get_value(SETTINGS_DOCTYPE, {"company": doc.company}, "direct_environment")
            doc.update({"status": "Gönderildi", "environment": environment, "error": None})
        else:
            doc.update({"status": "Hata", "error": str(fault)})
        doc.save(ignore_permissions=True)
    except Exception as e:
        frappe.db.rollback(save_point=savepoint)
        frappe.log_error(title=_("Doğrudan Entegrasyon: {0}").format(doc.name))
        doc.reload()
        doc.update({"status": "Hata", "error": str(e) or type(e).__name__})
        doc.save(ignore_permissions=True)


def _send(doc) -> None:
    from trebelge import zarf

    if doc.document_type == EARSIV:
        _issue_earchive(doc)
        return
    if doc.delivery_note:
        source = frappe.get_doc("Delivery Note", doc.delivery_note)
        signed, receiver, sender_alias = _signed_despatch(source, doc.invoice_number, doc.ettn), _despatch_receiver(source), "eirsaliye_sender_alias"
    else:
        source = frappe.get_doc("Sales Invoice", doc.sales_invoice)
        signed, receiver, sender_alias = _signed_invoice(source, doc.invoice_number, doc.ettn), _receiver(source), "efatura_sender_alias"
    settings = frappe.get_doc(SETTINGS_DOCTYPE, frappe.db.get_value(SETTINGS_DOCTYPE, {"company": source.company}))
    company = frappe.get_cached_value("Company", source.company, ["tax_id", "company_name"], as_dict=True)
    built = zarf.build(
        [signed],
        zarf.SENDER,
        zarf.Party(settings.get(sender_alias).strip(), (company.tax_id or "").strip(), company.company_name),
        receiver,
        instance_id=doc.envelope_id,
    )
    file_name, data, md5 = zarf.package(built)
    send_document(MERKEZ[settings.direct_environment], file_name, data, md5)
    doc.update(
        {
            "status": "Gönderildi",
            "receiver_alias": receiver.alias,
            "environment": settings.direct_environment,
            "sent_at": now_datetime(),
            "error": None,
        }
    )
    doc.save(ignore_permissions=True)
    _keep(doc, f"{doc.invoice_number}.xml", signed)


def _issue_earchive(doc) -> None:
    """e-Arşiv: sign and keep the invoice; e-mail it to the buyer when it goes electronically."""
    from trebelge.outgoing.sales_invoice import ELECTRONIC, buyer_contact, sending_type

    si = frappe.get_doc("Sales Invoice", doc.sales_invoice)
    signed = _signed_invoice(si, doc.invoice_number, doc.ettn)
    email = buyer_contact(si)[0] if sending_type(si) == ELECTRONIC else None
    doc.update({"status": ISSUED, "sent_at": now_datetime(), "email_to": email, "emailed_at": None, "error": None})
    doc.save(ignore_permissions=True)
    _keep(doc, f"{doc.invoice_number}.xml", signed)
    if email:
        frappe.enqueue("trebelge.direct.email_earchive", queue="long", record=doc.name, enqueue_after_commit=True)


def email_earchive(record: str) -> None:
    """Worker: e-mail a signed e-Arşiv invoice to its buyer, with how to view and verify it (e-Arşiv
    Teknik Kılavuzu §6)."""
    from trebelge import visual

    doc = frappe.get_doc(RECORD, record)
    if not doc.email_to or doc.emailed_at or doc.status != ISSUED:
        return
    xml = _kept(doc, f"{doc.invoice_number}.xml")
    frappe.sendmail(
        recipients=[doc.email_to],
        subject=_("e-Arşiv Fatura {0}").format(doc.invoice_number),
        message=_(
            "Sayın {0},<br><br>{1} numaralı e-Arşiv faturanız ektedir: PDF görüntüsü ve mali mühürle "
            "imzalı UBL-TR XML dosyası.<br><br>XML dosyasını Gelir İdaresi Başkanlığının "
            "ebelge.gib.gov.tr adresindeki e-Fatura Görüntüleyici ile görüntüleyebilir, imzasını "
            "doğrulayabilir ve kağıt çıktısını alabilirsiniz. Fatura, düzenlendiği günü izleyen günün "
            "sonuna kadar GİB'e raporlanır; raporlandıktan sonra GİB sistemlerinden sorgulanabilir."
        ).format(frappe.utils.escape_html(frappe.db.get_value("Sales Invoice", doc.sales_invoice, "customer_name") or ""), doc.invoice_number),
        attachments=[
            {"fname": f"{doc.invoice_number}.pdf", "fcontent": visual.pdf(visual.render_received(xml))},
            {"fname": f"{doc.invoice_number}.xml", "fcontent": xml},
        ],
        reference_doctype="Sales Invoice",
        reference_name=doc.sales_invoice,
    )
    doc.db_set("emailed_at", now_datetime())


def _kept(doc, file_name: str) -> bytes:
    name = frappe.db.get_value("File", {"attached_to_doctype": RECORD, "attached_to_name": doc.name, "file_name": file_name})
    content = frappe.get_doc("File", name).get_content()
    return content.encode() if isinstance(content, str) else content  # Frappe decodes text files


def _signed_despatch(dn, number: str, ettn: str) -> bytes:
    from trebelge import series, signing, xades
    from trebelge.outgoing.delivery_note import DESPATCH_PROFILE, make_ubl_despatch
    from trebelge.outgoing.despatch_xml import despatch_xml
    from trebelge.outgoing.invoice_xml import validate_unsigned

    if frappe.db.exists("UBL TR Despatch Advice", ettn):  # left from an earlier attempt
        frappe.delete_doc("UBL TR Despatch Advice", ettn, force=True, ignore_permissions=True)
    ubl = make_ubl_despatch(dn.name, number, ettn=ettn)
    xml = despatch_xml(ubl, xslt=series.series_template(series.document_series(dn)))
    problems, _expected = validate_unsigned(xml, DESPATCH_PROFILE)
    if problems:
        frappe.throw("<br>".join(frappe.utils.escape_html(f.message) for f in problems), title=_("GİB doğrulama hataları"))
    with signing.server_signer(dn.company) as signer:
        return xades.sign(xml, signer)


def _despatch_receiver(dn):
    """The customer's e-İrsaliye posta kutusu; GİB's virtual receiver for a customer outside the
    e-İrsaliye system."""
    from trebelge import aliases, zarf

    tax_id, registered = frappe.db.get_value("Customer", dn.customer, ["tax_id", "is_eirsaliye_user"])
    tax_id = (tax_id or "").strip()
    if not registered or tax_id in PLACEHOLDER_TAX_IDS:
        return zarf.Party(*VIRTUAL_RECEIVER)
    alias = aliases.receiver_alias(dn)
    if not alias:
        frappe.throw(_("{0} carisinin e-İrsaliye posta kutusu yok.").format(dn.customer), title=_("Posta Kutusu"))
    return zarf.Party(alias, tax_id, dn.customer_name)


def _signed_invoice(si, number: str, ettn: str) -> bytes:
    from trebelge import series, signing, xades
    from trebelge.outgoing.invoice_xml import invoice_xml, validate_unsigned
    from trebelge.outgoing.preview import invoice_profile
    from trebelge.outgoing.sales_invoice import make_ubl_invoice

    if frappe.db.exists("UBL TR Invoice", ettn):  # left from an earlier attempt
        frappe.delete_doc("UBL TR Invoice", ettn, force=True, ignore_permissions=True)
    original = _original_number(si) if si.is_return else None
    profile = invoice_profile(si)
    ubl = make_ubl_invoice(si.name, number, profile, original, ettn=ettn)
    xml = invoice_xml(ubl, xslt=series.series_template(series.document_series(si)))
    problems, _expected = validate_unsigned(xml, profile)  # e-Arşiv has GİB's own profile rules
    if problems:
        frappe.throw("<br>".join(frappe.utils.escape_html(f.message) for f in problems), title=_("GİB doğrulama hataları"))
    with signing.server_signer(si.company) as signer:
        return xades.sign(xml, signer)


def _original_number(si) -> str:
    from trebelge import portal

    number = (frappe.db.get_value("Sales Invoice", si.return_against, portal.NUMBER_FIELD) or "").strip()
    if not number:
        frappe.throw(_("İade edilen faturanın ({0}) GİB numarası yok.").format(si.return_against), title=_("Doğrudan Entegrasyon"))
    return number


def _receiver(si):
    from trebelge import aliases, zarf

    alias = aliases.receiver_alias(si)
    if not alias:
        frappe.throw(_("{0} carisinin e-Fatura posta kutusu yok.").format(si.customer), title=_("Posta Kutusu"))
    tax_id = (si.get("tax_id") or frappe.db.get_value("Customer", si.customer, "tax_id") or "").strip()
    return zarf.Party(alias, tax_id, si.customer_name)


def _keep(doc, file_name: str, content: bytes) -> None:
    """The signed invoice as sent, attached to the record (the sender must keep it)."""
    frappe.get_doc(
        {
            "doctype": "File",
            "file_name": file_name,
            "attached_to_doctype": RECORD,
            "attached_to_name": doc.name,
            "is_private": 1,
            "content": content,
        }
    ).insert(ignore_permissions=True)


# Status -----------------------------------------------------------------------------------------


def check_open() -> None:
    """Scheduler: ask Merkez for the status of every sent, unfinished zarf."""
    for name in frappe.get_all(RECORD, filters={"status": "Gönderildi"}, pluck="name", limit=200):
        try:
            refresh(name)
        except Exception:
            frappe.log_error(title=_("Doğrudan Entegrasyon durum sorgusu: {0}").format(name))


def refresh(record: str) -> str:
    from trebelge import zarf

    doc = frappe.get_doc(RECORD, record)
    xml = application_response(MERKEZ[doc.environment], doc.envelope_id)
    lines = [line for line in zarf.responses(zarf.read(xml)) if line.envelope_id.lower() == doc.envelope_id.lower()]
    if lines:
        last = lines[-1]
        doc.update({"status_code": last.code, "status_description": last.description, "status": outcome(last.code)})
    doc.checked_at = now_datetime()
    doc.save(ignore_permissions=True)
    return doc.status


# GİB's web service (SOAP 1.2, EFatura.wsdl) -----------------------------------------------------


def send_document(url: str, file_name: str, data: bytes, md5: str) -> None:
    """``sendDocument``: hand the zipped zarf to Merkez; GİB answers with its own MD5 of it."""
    request = etree.Element(f"{{{EF}}}documentRequest", nsmap={"ef": EF})
    etree.SubElement(request, "fileName").text = file_name
    etree.SubElement(request, "binaryData").text = base64.b64encode(data).decode()
    etree.SubElement(request, "hash").text = md5
    answer = _call(url, "sendDocument", request)
    returned = (answer.findtext("hash") or "").strip().lower()
    if returned != md5.lower():
        raise GibFault(2000, f"OZET DEGERLER ESIT DEGIL ({returned or '-'})")


def application_response(url: str, instance_id: str) -> bytes:
    """``getApplicationResponse``: the system response zarf GİB holds for ``instance_id``."""
    request = etree.Element(f"{{{EF}}}getAppRespRequest", nsmap={"ef": EF})
    etree.SubElement(request, "instanceIdentifier").text = instance_id
    answer = _call(url, "getApplicationResponse", request)
    return (answer.findtext("applicationResponse") or "").encode()


def _call(url: str, action: str, request) -> etree._Element:
    envelope = etree.Element(f"{{{SOAP}}}Envelope", nsmap={"soap": SOAP})
    etree.SubElement(envelope, f"{{{SOAP}}}Body").append(request)
    response = requests.post(
        url,
        data=etree.tostring(envelope, xml_declaration=True, encoding="UTF-8"),
        headers={"Content-Type": f'application/soap+xml; charset=utf-8; action="{action}"'},
        timeout=TIMEOUT,
    )
    try:
        root = etree.fromstring(response.content)
    except etree.XMLSyntaxError:
        response.raise_for_status()
        raise GibFault(2005, f"SISTEM HATASI (HTTP {response.status_code})") from None
    fault = root.find(f".//{{{SOAP}}}Fault")
    if fault is not None:
        detail = fault.find(f".//{{{EF}}}EFaturaFault")
        if detail is not None:
            raise GibFault(cint(detail.findtext("code")), detail.findtext("msg") or "")
        raise GibFault(2005, "".join(fault.itertext()).strip())
    body = root.find(f"{{{SOAP}}}Body")
    if body is None or not len(body):
        raise GibFault(2005, "SISTEM HATASI (boş yanıt)")
    return body[0]
