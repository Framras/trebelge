// Copyright (c) 2026, Framras AS-Izmir and Contributors
// See license.txt

// A row drafted from an e-document keeps the sender's price and quantity (e-Belge Birim Fiyatı,
// e-Belge Miktarı): when the user picks the ERPNext item, ERPNext refills the row from the item
// master; the e-document's values are put back once that is done.
["Purchase Invoice Item", "Purchase Receipt Item"].forEach((doctype) => {
	frappe.ui.form.on(doctype, {
		item_code(frm, cdt, cdn) {
			const row = locals[cdt][cdn];
			if (!row.ebelge_item) return;
			frappe.after_ajax(() => {
				const values = {};
				if (row.ebelge_qty && doctype === "Purchase Invoice Item") values.qty = row.ebelge_qty;
				if (row.ebelge_rate) values.rate = row.ebelge_rate;
				if (Object.keys(values).length) frappe.model.set_value(cdt, cdn, values);
			});
		},
	});
});

// "e-Belge Kalemi" (what the sender wrote) stands next to the item on a document drafted from an
// e-document, also for users whose own column layout leaves it out. Their saved layout is not changed.
const EBELGE_COLUMN_WIDTH = 300;

["Purchase Invoice", "Purchase Receipt"].forEach((doctype) => {
	frappe.ui.form.on(doctype, {
		setup(frm) {
			const grid = frm.fields_dict.items.grid;
			const setup_user_defined_columns = grid.setup_user_defined_columns;
			grid.setup_user_defined_columns = function () {
				setup_user_defined_columns.call(this);
				const columns = this.user_defined_columns;
				if (!has_ebelge_items(frm) || !columns.length || columns.some((df) => df.fieldname === "ebelge_item")) return;
				const column = this.docfields.find((df) => df.fieldname === "ebelge_item");
				if (!column) return;
				column.in_list_view = 1;
				column.width = EBELGE_COLUMN_WIDTH;
				const item = columns.findIndex((df) => df.fieldname === "item_code");
				columns.splice(item + 1, 0, column);
			};
		},
		refresh(frm) {
			// The form is reused for the next document: lay the columns out again when this one differs.
			const shown = has_ebelge_items(frm);
			if (shown === Boolean(frm.ebelge_column_shown)) return;
			frm.ebelge_column_shown = shown;
			frm.fields_dict.items.grid.reset_grid();
		},
	});
});

function has_ebelge_items(frm) {
	return (frm.doc?.items || []).some((row) => row.ebelge_item);
}
