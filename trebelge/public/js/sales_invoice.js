// Copyright (c) 2026, Framras AS-Izmir and Contributors
// See license.txt

frappe.ui.form.on("Sales Invoice", {
	refresh(frm) {
		if (frm.doc.docstatus !== 1) {
			return;
		}
		frm.add_custom_button(
			__("XML Önizle"),
			() =>
				frappe
					.xcall("trebelge.outgoing.preview.preview_sales_invoice_xml", { sales_invoice: frm.doc.name })
					.then((r) => trebelge.show_xml_preview(r)),
			__("e-Belge")
		);
	},
});
