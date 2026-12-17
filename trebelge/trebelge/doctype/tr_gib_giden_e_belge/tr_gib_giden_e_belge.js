// Copyright (c) 2026, Framras AS-Izmir and contributors
// For license information, please see license.txt

frappe.ui.form.on("TR GIB Giden e-Belge", {
	refresh(frm) {
		if (frm.is_new() || ["gib_portal", "eslestir"].includes(frm.doc.integrator)) return;
		const open = ["Gönderildi", "Tamamlandı"].includes(frm.doc.status);
		if (open) {
			frm.add_custom_button(__("Durumu Sorgula"), () =>
				frappe.xcall("trebelge.sending.refresh_status", { record: frm.doc.name }).then(() => {
					frappe.show_alert({ message: __("Durum entegratörden soruluyor."), indicator: "blue" });
					setTimeout(() => frm.reload_doc(), 3000);
				})
			);
		}
		if (open && frm.doc.document_type === "e-Arşiv" && frm.perm[0]?.write) {
			frm.add_custom_button(__("e-Arşiv İptal"), () =>
				frappe.prompt(
					{ fieldname: "note", fieldtype: "Small Text", label: __("İptal Gerekçesi") },
					({ note }) =>
						frappe.xcall("trebelge.sending.cancel_earchive", { record: frm.doc.name, note }).then(() => frm.reload_doc()),
					__("{0} e-Arşiv faturasını iptal et", [frm.doc.invoice_number]),
					__("İptal Et")
				)
			);
		}
	},
});

// A rejected e-Belge whose ERPNext document could not be cancelled (trebelge.rejections): try again
// once what stood in the way (a payment, a return) is removed.
frappe.ui.form.on("TR GIB Giden e-Belge", {
	refresh(frm) {
		if (!["İptal Edilemedi", "Taslak"].includes(frm.doc.rejection_action)) return;
		frm.add_custom_button(__("İptal Etmeyi Yeniden Dene"), () =>
			frappe
				.xcall("trebelge.rejections.retry", { doctype: frm.doctype, name: frm.doc.name })
				.then((message) => {
					frappe.show_alert({ message, indicator: frm.doc.rejection_action === "İptal Edildi" ? "green" : "orange" }, 10);
					frm.reload_doc();
				})
		);
	},
});

// An e-Belge whose ERPNext document was deleted (trebelge.deleting): "Belgeye Bağla" links it to the
// document that holds it now (submitted, the record's company and party).
frappe.ui.form.on("TR GIB Giden e-Belge", {
	refresh(frm) {
		const documents = { "e-Fatura": ["Sales Invoice", "Purchase Invoice"], "e-Arşiv": ["Sales Invoice", "Purchase Invoice"], "e-İrsaliye": ["Delivery Note", "Stock Entry"] }[frm.doc.document_type];
		const linked = ["sales_invoice", "purchase_invoice", "delivery_note", "stock_entry"].some((field) => frm.doc[field]);
		if (frm.is_new() || linked || !documents || !frm.perm[0]?.write) return;
		frm.add_custom_button(__("Belgeye Bağla"), () => {
			const dialog = new frappe.ui.Dialog({
				title: __("e-Belgeyi Belgeye Bağla"),
				fields: [
					{ fieldname: "doctype", fieldtype: "Select", label: __("Belge Türü"), options: documents, default: documents[0], reqd: 1,
						onchange: () => dialog.set_value("name", "") },
					{ fieldname: "name", fieldtype: "Dynamic Link", label: __("Belge"), options: "doctype", reqd: 1,
						get_query: () => {
							const doctype = dialog.get_value("doctype");
							const filters = { company: frm.doc.company, docstatus: 1, ebelge_ettn: ["is", "not set"] };
							if (doctype === "Purchase Invoice") filters.is_return = 1;
							const party = { "Sales Invoice": "customer", "Delivery Note": "customer", "Purchase Invoice": "supplier" }[doctype];
							if (party && frm.doc[party]) filters[party] = frm.doc[party];
							return { filters };
						} },
				],
				primary_action_label: __("Bağla"),
				primary_action: ({ doctype, name }) =>
					frappe.xcall("trebelge.deleting.relink", { record: frm.doc.name, doctype, name }).then((message) => {
						dialog.hide();
						frappe.show_alert({ message, indicator: "green" }, 10);
						frm.reload_doc();
					}),
			});
			dialog.show();
		});
	},
});
