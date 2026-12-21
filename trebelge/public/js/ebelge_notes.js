// Copyright (c) 2026, Framras AS-Izmir and Contributors
// See license.txt

// "e-Belge Notları" (trebelge.notes): automatic rows are built from the document on every save until
// the user edits or deletes one; the server then ticks "Notlar Elle Düzenlendi" and keeps the rows as
// they are. A sent document's notes are fixed.
["Sales Invoice", "Purchase Invoice", "Delivery Note"].forEach((doctype) => {
	frappe.ui.form.on(doctype, {
		refresh(frm) {
			const sent = Boolean(frm.doc.__onload && frm.doc.__onload.ebelge_sent);
			["ebelge_notes", "ebelge_notes_edited"].forEach((field) => {
				if (frm.fields_dict[field]) frm.set_df_property(field, "read_only", sent ? 1 : 0);
			});
		},
	});
	frappe.ui.form.on("TR GIB eBelge Note", {
		ebelge_notes_add(frm, cdt, cdn) {
			frappe.model.set_value(cdt, cdn, "source", "Elle");
		},
	});
});
