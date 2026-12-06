// Copyright (c) 2026, Framras AS-Izmir and Contributors
// See license.txt

// "e-Belge Notları" (trebelge.notes): automatic rows are built from the document on every save and
// cannot be edited or deleted here; the user's own rows ("Elle") can. A sent document's notes are fixed.
["Sales Invoice", "Purchase Invoice", "Delivery Note"].forEach((doctype) => {
	const AUTOMATIC = "Otomatik";

	const lock_automatic_rows = (frm) => {
		const field = frm.fields_dict.ebelge_notes;
		if (!field) return;
		const sent = Boolean(frm.doc.__onload && frm.doc.__onload.ebelge_sent);
		frm.set_df_property("ebelge_notes", "read_only", sent ? 1 : 0);
		const grid = field.grid;
		(grid.grid_rows || []).forEach((row) => {
			const automatic = row.doc.source === AUTOMATIC;
			row.toggle_editable("note", !automatic && !sent);
			if (automatic && row.row_check) row.row_check.toggle(false);
		});
	};

	frappe.ui.form.on(doctype, {
		refresh: lock_automatic_rows,
	});
	frappe.ui.form.on("TR GIB eBelge Note", {
		before_ebelge_notes_remove(frm, cdt, cdn) {
			if (locals[cdt][cdn].source === AUTOMATIC) {
				frappe.throw(__("Otomatik notlar belgeden oluşturulur; silinemez."));
			}
		},
		ebelge_notes_add(frm, cdt, cdn) {
			frappe.model.set_value(cdt, cdn, "source", "Elle");
		},
	});
});
