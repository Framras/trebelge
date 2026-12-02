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
			.get_value("TR GIB eBelge Company Settings", { company: frm.doc.company }, ["integrator", "direct_efatura", "direct_earsiv"])
			.then((r) => {
				const settings = r.message || {};
				// The server tells e-Fatura from e-Arşiv and refuses a type that does not go direct.
				if (settings.direct_efatura || settings.direct_earsiv) {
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
				}
				if (settings.integrator && !(settings.direct_efatura && settings.direct_earsiv)) {
					frappe.xcall("trebelge.sending.sends", { company: frm.doc.company }).then((sends) => {
						if (!sends) {
							return;
						}
						frm.add_custom_button(
							__("Entegratöre Gönder"),
							() =>
								frappe
									.xcall("trebelge.sending.send_sales_invoice", { sales_invoice: frm.doc.name })
									.then((record) => {
										frappe.show_alert({ message: __("Kuyruğa alındı: {0}", [record]), indicator: "green" });
										frm.reload_doc();
									}),
							__("e-Belge")
						);
					});
				}
				if (settings.integrator === "gib_portal" && !(settings.direct_efatura && settings.direct_earsiv)) {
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
