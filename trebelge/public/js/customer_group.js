// Copyright (c) 2026, Framras AS-Izmir and Contributors
// See license.txt

// The e-Fatura scenario per company: a column of the accounts table here only, as other parties'
// accounts use the same table.
frappe.ui.form.on("Customer Group", {
	refresh(frm) {
		const grid = frm.fields_dict.accounts.grid;
		grid.update_docfield_property("efatura_scenario", "in_list_view", 1);
		grid.reset_grid();
	},
});
