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
