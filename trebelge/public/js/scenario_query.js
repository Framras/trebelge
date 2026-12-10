// Copyright (c) 2026, Framras AS-Izmir and Contributors
// See license.txt

// Scenario pickers offer only the GİB scenarios of their document kind (trebelge.scenarios).
const trebelge_scenario_kind = { efatura_scenario: "e-Fatura", eirsaliye_scenario: "e-İrsaliye" };

["Sales Invoice", "Delivery Note", "Customer"].forEach((doctype) => {
	frappe.ui.form.on(doctype, {
		setup(frm) {
			Object.entries(trebelge_scenario_kind).forEach(([field, kind]) => {
				if (frm.fields_dict[field]) frm.set_query(field, () => ({ filters: { document_kind: kind } }));
			});
		},
	});
});

frappe.ui.form.on("Customer Group", {
	setup(frm) {
		frm.set_query("efatura_scenario", "accounts", () => ({ filters: { document_kind: "e-Fatura" } }));
	},
});

frappe.ui.form.on("TR GIB eBelge Company Settings", {
	setup(frm) {
		frm.set_query("efatura_scenario", "series", (doc, cdt, cdn) => ({
			filters: { document_kind: locals[cdt][cdn].document_type === "e-İrsaliye" ? "e-İrsaliye" : "e-Fatura" },
		}));
	},
});
