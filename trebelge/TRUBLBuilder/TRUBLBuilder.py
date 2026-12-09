from abc import ABC, abstractmethod
from typing import Any


class TRUBLBuilder(ABC):
    """
    The Builder interface specifies methods for creating the different parts of
    the Product objects.
    """

    # rebuild: build the document in memory only (not inserted or saved), to read a stored
    # document again from its XML; see trebelge.reread.
    rebuild: bool = False

    @abstractmethod
    def reset(self) -> None:
        pass

    @abstractmethod
    def build_issuetime(self) -> None:
        pass

    @abstractmethod
    def build_note(self) -> None:
        pass

    @abstractmethod
    def build_invoiceperiod(self) -> None:
        pass

    @abstractmethod
    def build_discrepancyresponse(self) -> None:
        pass

    @abstractmethod
    def build_orderreference(self) -> None:
        pass

    @abstractmethod
    def build_billingreference(self) -> None:
        pass

    @abstractmethod
    def build_despatchdocumentreference(self) -> None:
        pass

    @abstractmethod
    def build_receiptdocumentreference(self) -> None:
        pass

    @abstractmethod
    def build_originatordocumentreference(self) -> None:
        pass

    @abstractmethod
    def build_contractdocumentreference(self) -> None:
        pass

    @abstractmethod
    def build_additionaldocumentreference(self) -> None:
        pass

    @abstractmethod
    def build_statementdocumentreference(self) -> None:
        pass

    @abstractmethod
    def build_accountingsupplierparty(self) -> None:
        pass

    @abstractmethod
    def build_despatchsupplierparty(self) -> None:
        pass

    @abstractmethod
    def build_accountingcustomerparty(self) -> None:
        pass

    @abstractmethod
    def build_deliverycustomerparty(self) -> None:
        pass

    @abstractmethod
    def build_payeeparty(self) -> None:
        pass

    @abstractmethod
    def build_buyercustomerparty(self) -> None:
        pass

    @abstractmethod
    def build_sellersupplierparty(self) -> None:
        pass

    @abstractmethod
    def build_originatorcustomerparty(self) -> None:
        pass

    @abstractmethod
    def build_taxrepresentativeparty(self) -> None:
        pass

    @abstractmethod
    def build_delivery(self) -> None:
        pass

    @abstractmethod
    def build_deliveryterms(self) -> None:
        pass

    @abstractmethod
    def build_shipment(self) -> None:
        pass

    @abstractmethod
    def build_paymentmeans(self) -> None:
        pass

    @abstractmethod
    def build_paymentterms(self) -> None:
        pass

    @abstractmethod
    def build_allowancecharge(self) -> None:
        pass

    @abstractmethod
    def build_taxexchangerate(self) -> None:
        pass

    @abstractmethod
    def build_pricingexchangerate(self) -> None:
        pass

    @abstractmethod
    def build_paymentexchangerate(self) -> None:
        pass

    @abstractmethod
    def build_paymentalternativeexchangerate(self) -> None:
        pass

    @abstractmethod
    def build_taxtotal(self) -> None:
        pass

    @abstractmethod
    def build_withholdingtaxtotal(self) -> None:
        pass

    @abstractmethod
    def build_prepaidpayment(self) -> None:
        pass

    @abstractmethod
    def build_legalmonetarytotal(self) -> None:
        pass

    @abstractmethod
    def build_invoiceline(self) -> None:
        pass

    @abstractmethod
    def build_despatchline(self) -> None:
        pass

    @abstractmethod
    def build_receiptline(self) -> None:
        pass

    @abstractmethod
    def build_creditnoteline(self) -> None:
        pass

    @abstractmethod
    def build_senderparty(self) -> None:
        pass

    @abstractmethod
    def build_receiverparty(self) -> None:
        pass

    @abstractmethod
    def build_documentresponse(self) -> None:
        pass

    @abstractmethod
    def get_document(self) -> Any:
        pass

    # A supplier party carries its contact as DespatchContact, a customer party as DeliveryContact
    # (UBL-TR SupplierPartyType / CustomerPartyType), whatever its role in the document.
    PARTY_CONTACTS = {"SupplierParty": "DespatchContact", "CustomerParty": "DeliveryContact"}

    def read_party_contacts(self) -> None:
        """Each party role's contact into the document's <role>contact field (e.g.
        AccountingSupplierParty/DespatchContact -> accountingsuppliercontact), where the model has it."""
        from trebelge.TRUBLCommonElementsStrategy.TRUBLContact import TRUBLContact

        meta = self._product.meta
        for role in self.root:
            tag = role.tag.split("}")[-1]
            suffix = next((s for s in self.PARTY_CONTACTS if tag.endswith(s)), None)
            if suffix is None:
                continue
            field = tag[: -len("Party")].lower() + "contact"
            contact = role.find("./" + self._cac_ns + self.PARTY_CONTACTS[suffix])
            if contact is None or not meta.has_field(field):
                continue
            document = TRUBLContact().process_element(contact, self._cbc_ns, self._cac_ns)
            if document is not None:
                self._product.set(field, document.name)
