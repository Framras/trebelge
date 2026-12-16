// Copyright (c) 2026, Framras AS-Izmir and Contributors
// See license.txt

// e-Belge Serisi: offers the company's series of the document's kind (default first); empty means
// the default. "e-Belge → PDF Önizle": the e-document as it would be sent, with its series' template.
["Sales Invoice", "Purchase Invoice", "Delivery Note"].forEach((doctype) => {
	const load_series = (frm) => {
		if (!frm.fields_dict.ebelge_series || !frm.doc.company) return;
		frappe
			.xcall("trebelge.series.get_series_options", { doctype, company: frm.doc.company })
			.then((options) => frm.set_df_property("ebelge_series", "options", options));
	};
	frappe.ui.form.on(doctype, {
		refresh(frm) {
			load_series(frm);
			// Sent: the e-Belge fields are fixed (the server refuses a change: trebelge.sent).
			if (frm.doc.__onload && frm.doc.__onload.ebelge_sent) {
				// The number fields too: they hold the number the document was sent with (trebelge.portal.NUMBER_FIELDS).
				["efatura_alias", "eirsaliye_alias", "ebelge_series", "ebelge_send_lots", "efatura_scenario", "eirsaliye_scenario", "eirsaliye_type", "printed_despatch_no", "printed_despatch_date", "ebelge_closed", "fatura_no", "custom_irsaliye_no"].forEach((field) => {
					if (frm.fields_dict[field]) frm.set_df_property(field, "read_only", 1);
				});
			}
			const sendable = frm.doc.docstatus === 1 && (doctype !== "Purchase Invoice" || frm.doc.is_return);
			if (sendable) {
				frm.add_custom_button(
					__("PDF Önizle"),
					() => {
						const query = new URLSearchParams({ doctype, name: frm.doc.name }).toString();
						window.open(frappe.urllib.get_full_url(`/api/method/trebelge.series.preview_pdf?${query}`));
					},
					doctype === "Delivery Note" ? __("e-İrsaliye") : __("e-Belge")
				);
			}
		},
		company: load_series,
	});
});
