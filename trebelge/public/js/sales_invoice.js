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
		frappe.db
			.get_value("TR GIB eBelge Company Settings", { company: frm.doc.company }, ["integrator", "direct_efatura"])
			.then((r) => {
				const settings = r.message || {};
				if (settings.direct_efatura) {
					frm.add_custom_button(
						__("GİB'e Doğrudan Gönder"),
						() =>
							frappe
								.xcall("trebelge.direct.send_sales_invoice", { sales_invoice: frm.doc.name })
								.then((record) => {
									frappe.show_alert({ message: __("Kuyruğa alındı: {0}", [record]), indicator: "green" });
									frm.reload_doc();
								}),
						__("e-Belge")
					);
				} else if (settings.integrator === "gib_portal") {
					frm.add_custom_button(
						__("GİB Portal Paketi"),
						() =>
							frappe
								.xcall("trebelge.portal.portal_package", { sales_invoice: frm.doc.name })
								.then((r) => {
									window.open(r.file_url);
									frm.reload_doc();
								}),
						__("e-Belge")
					);
				}
			});
	},
});
