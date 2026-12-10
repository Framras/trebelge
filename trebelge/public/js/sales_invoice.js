// Copyright (c) 2026, Framras AS-Izmir and Contributors
// See license.txt

frappe.ui.form.on("Sales Invoice", {
	// The new customer's or series' scenario is filled in on save.
	customer: clear_scenario,
	ebelge_series: clear_scenario,
	setup(frm) {
		// Only the company's own bank accounts carry the IBAN the invoice is paid into.
		frm.set_query("ebelge_bank_account", (doc) => ({
			filters: { company: doc.company, is_company_account: 1, disabled: 0 },
		}));
		// Only the types nothing on the invoice derives (scenarios.json → chosen), that trebelge produces.
		frm.set_query("ebelge_invoice_type", () => ({ filters: { chosen_on_invoice: 1, trebelge_supported: 1 } }));
	},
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
