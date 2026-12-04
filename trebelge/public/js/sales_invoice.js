// Copyright (c) 2026, Framras AS-Izmir and Contributors
// See license.txt

frappe.ui.form.on("Sales Invoice", {
	// The new customer's or series' scenario is filled in on save.
	customer: clear_scenario,
	ebelge_series: clear_scenario,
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
			.get_value("TR GIB eBelge Company Settings", { company: frm.doc.company }, "integrator")
			.then((r) => {
				const settings = r.message || {};
				if (settings.integrator) {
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
				if (settings.integrator === "gib_portal") {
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

function clear_scenario(frm) {
	if (frm.doc.docstatus === 0 && frm.fields_dict.efatura_scenario) frm.set_value("efatura_scenario", null);
}
