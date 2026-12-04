// Copyright (c) 2026, Framras AS-Izmir and Contributors
// See license.txt

// A row drafted from an e-document keeps the sender's price and quantity (e-Belge Birim Fiyatı,
// e-Belge Miktarı): when the user picks the ERPNext item, ERPNext refills the row from the item
// master; the e-document's values and the row's KDV template are put back once that is done.
["Purchase Invoice Item", "Purchase Receipt Item"].forEach((doctype) => {
	frappe.ui.form.on(doctype, {
		item_code(frm, cdt, cdn) {
			const row = locals[cdt][cdn];
			if (!row.ebelge_item) return;
			const item_tax_template = row.item_tax_template;
			frappe.after_ajax(() => {
				const values = {};
				if (row.ebelge_qty && doctype === "Purchase Invoice Item") values.qty = row.ebelge_qty;
				if (row.ebelge_rate) values.rate = row.ebelge_rate;
				if (item_tax_template) values.item_tax_template = item_tax_template;
				if (Object.keys(values).length) frappe.model.set_value(cdt, cdn, values);
			});
		},
	});
});

// What the sender wrote stands next to the item ("e-Belge Kalemi") and the tax account ("e-Belge
// Vergisi") on a document drafted from an e-document, also for users whose own column layout leaves
// it out. Their saved layout is not changed.
const EBELGE_COLUMN_WIDTH = 300;
const EBELGE_COLUMNS = {
	items: { field: "ebelge_item", after: "item_code" },
	taxes: { field: "ebelge_tax", after: "account_head" },
};

["Purchase Invoice", "Purchase Receipt"].forEach((doctype) => {
	frappe.ui.form.on(doctype, {
		setup(frm) {
			for (const [table, { field, after }] of Object.entries(EBELGE_COLUMNS)) {
				const grid = frm.fields_dict[table].grid;
				const setup_user_defined_columns = grid.setup_user_defined_columns;
				grid.setup_user_defined_columns = function () {
					setup_user_defined_columns.call(this);
					const column = this.docfields.find((df) => df.fieldname === field);
					if (!column) return;
					const columns = this.user_defined_columns;
					const shown = has_ebelge_rows(frm, table);
					if (!columns.length) {
						const standard = frappe.meta.get_docfield(this.doctype, field);
						column.in_list_view = shown ? 1 : standard.in_list_view;
					} else if (shown && !columns.some((df) => df.fieldname === field)) {
						column.in_list_view = 1;
						column.width = EBELGE_COLUMN_WIDTH;
						columns.splice(columns.findIndex((df) => df.fieldname === after) + 1, 0, column);
					}
				};
			}
		},
		refresh(frm) {
			// The form is reused for the next document: lay the columns out again when this one differs.
			frm.ebelge_columns_shown = frm.ebelge_columns_shown || {};
			for (const table of Object.keys(EBELGE_COLUMNS)) {
				const shown = has_ebelge_rows(frm, table);
				if (shown === Boolean(frm.ebelge_columns_shown[table])) continue;
				frm.ebelge_columns_shown[table] = shown;
				frm.fields_dict[table].grid.reset_grid();
			}
		},
	});
});

function has_ebelge_rows(frm, table) {
	return (frm.doc?.[table] || []).some((row) => row[EBELGE_COLUMNS[table].field]);
}
