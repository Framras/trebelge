// Copyright (c) 2026, Framras AS-Izmir and Contributors
// See license.txt

// e-Fatura / e-İrsaliye user flags: kept current from GİB's user list; a System Manager may
// change them by hand (the server refuses anyone else: trebelge.party.guard_ebelge_flags).
["Customer", "Supplier"].forEach((doctype) => {
	frappe.ui.form.on(doctype, {
		refresh(frm) {
			const editable = frappe.user.has_role("System Manager") ? 0 : 1;
			["is_efatura_user", "is_eirsaliye_user"].forEach((field) => {
				if (frm.fields_dict[field]) {
					frm.set_df_property(field, "read_only", editable);
				}
			});
		},
	});
});
