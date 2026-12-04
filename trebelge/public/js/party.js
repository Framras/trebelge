// Copyright (c) 2026, Framras AS-Izmir and Contributors
// See license.txt

// e-Fatura / e-İrsaliye user flags: kept current from GİB's user list; a System Manager may
// change them by hand (the server refuses anyone else: trebelge.party.guard_ebelge_flags).
// Mailboxes (e-Belge Posta Kutuları): rows come from GİB's list; only Varsayılan and Adres are editable,
// by Sales Manager (customers) / Purchase Manager (suppliers) / System Manager.
const DEFAULT_ROLES = { Customer: ["Sales Manager", "System Manager"], Supplier: ["Purchase Manager", "System Manager"] };

["Customer", "Supplier"].forEach((doctype) => {
	frappe.ui.form.on(doctype, {
		setup(frm) {
			frappe.realtime.on("trebelge_party_lookup", (data) => {
				if (data.doctype === frm.doctype && data.name === frm.doc.name) {
					frm.reload_doc();
					frappe.show_alert({ message: data.message, indicator: "blue" }, 8);
				}
			});
		},
		refresh(frm) {
			const editable = frappe.user.has_role("System Manager") ? 0 : 1;
			["is_efatura_user", "is_eirsaliye_user"].forEach((field) => {
				if (frm.fields_dict[field]) {
					frm.set_df_property(field, "read_only", editable);
				}
			});
			const grid = frm.fields_dict.ebelge_aliases && frm.fields_dict.ebelge_aliases.grid;
			if (grid) {
				const manager = DEFAULT_ROLES[doctype].some((role) => frappe.user.has_role(role));
				grid.cannot_add_rows = true;
				grid.cannot_delete_rows = true;
				["is_default", "address"].forEach((field) =>
					grid.update_docfield_property(field, "read_only", manager ? 0 : 1)
				);
				frm.set_query("address", "ebelge_aliases", () => ({
					query: "frappe.contacts.doctype.address.address.address_query",
					filters: { link_doctype: frm.doctype, link_name: frm.doc.name },
				}));
				grid.refresh();
			}
			if (!frm.is_new() && frm.doc.tax_id) {
				frm.add_custom_button(
					__("GİB Listesinde Ara"),
					() =>
						frappe
							.xcall("trebelge.aliases.lookup_party", { doctype: frm.doctype, name: frm.doc.name })
							.then((message) => frappe.show_alert({ message, indicator: "blue" })),
					__("e-Belge")
				);
			}
		},
	});
});
