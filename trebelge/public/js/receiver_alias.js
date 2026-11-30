// Copyright (c) 2026, Framras AS-Izmir and Contributors
// See license.txt

// Receiver mailbox (e-Fatura / e-İrsaliye Posta Kutusu): offers only the party's active mailboxes
// from GİB's list, default first; the server fills the default and refuses any other value.
const RECEIVER_ALIAS = {
	"Sales Invoice": ["customer", "efatura_alias"],
	"Purchase Invoice": ["supplier", "efatura_alias"],
	"Delivery Note": ["customer", "eirsaliye_alias"],
};

Object.entries(RECEIVER_ALIAS).forEach(([doctype, [party_field, alias_field]]) => {
	const load = (frm) => {
		if (!frm.fields_dict[alias_field]) return;
		const party = frm.doc[party_field];
		if (!party) {
			frm.set_df_property(alias_field, "options", []);
			return;
		}
		frappe.xcall("trebelge.aliases.get_party_aliases", { doctype, party }).then((aliases) => {
			frm.set_df_property(alias_field, "options", aliases);
			if (frm.doc.docstatus === 0 && !frm.doc[alias_field] && aliases.length === 1) {
				frm.set_value(alias_field, aliases[0]);
			}
		});
	};
	frappe.ui.form.on(doctype, {
		refresh: load,
		[party_field](frm) {
			if (frm.doc.docstatus === 0) frm.set_value(alias_field, null);
			load(frm);
		},
	});
});
