// Copyright (c) 2026, Framras AS-Izmir and contributors
// For license information, please see license.txt

frappe.ui.form.on("TR GIB Gelen Fatura", {
	refresh(frm) {
		const call = (method, args) =>
			frappe.xcall(`trebelge.incoming_direct.${method}`, { name: frm.doc.name, ...args });

		if (frm.doc.profile_id === "TICARIFATURA" && frm.doc.status === "Alındı") {
			frm.add_custom_button(__("Kabul Et"), () =>
				frappe.confirm(__("Fatura GİB üzerinden KABUL edilecek. Devam edilsin mi?"), () =>
					call("answer_invoice", { answer: "KABUL" }).then(() => frm.reload_doc())
				), __("Yanıt"));
			frm.add_custom_button(__("Reddet"), () => {
				const dialog = new frappe.ui.Dialog({
					title: __("Faturayı Reddet"),
					fields: [{ fieldname: "description", fieldtype: "Small Text", label: __("Gerekçe"), reqd: 1 }],
					primary_action_label: __("Reddet"),
					primary_action({ description }) {
						dialog.hide();
						call("answer_invoice", { answer: "RED", description }).then(() => frm.reload_doc());
					},
				});
				dialog.show();
			}, __("Yanıt"));
		}
		if (!frm.doc.purchase_invoice) {
			frm.add_custom_button(__("Alış Faturası Taslağı"), () =>
				call("make_purchase_invoice").then((name) => frappe.set_route("Form", "Purchase Invoice", name))
			);
		}
	},
});
