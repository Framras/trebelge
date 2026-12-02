// Copyright (c) 2026, Framras AS-Izmir and contributors
// For license information, please see license.txt

frappe.ui.form.on("TR GIB Gelen Irsaliye", {
	refresh(frm) {
		const call = (method, args) =>
			frappe.xcall(`trebelge.incoming_direct.${method}`, { name: frm.doc.name, ...args });

		if (frm.doc.status === "Alındı") {
			frm.add_custom_button(__("İrsaliye Yanıtı Gönder"), async () => {
				if (frm.is_dirty()) {
					await frm.save();
				}
				frappe.confirm(__("Satırlardaki miktarlarla irsaliye yanıtı GİB üzerinden gönderilecek. Devam edilsin mi?"), () =>
					call("send_receipt").then(() => frm.reload_doc())
				);
			});
		}
		if (!frm.doc.purchase_receipt) {
			frm.add_custom_button(__("Alış İrsaliyesi Taslağı"), () => {
				const make = (rejected_warehouse) =>
					call("make_purchase_receipt", { rejected_warehouse }).then((name) =>
						frappe.set_route("Form", "Purchase Receipt", name)
					);
				if (!(frm.doc.lines || []).some((line) => line.rejected_qty)) {
					make();
					return;
				}
				frappe.prompt(
					{ fieldname: "warehouse", fieldtype: "Link", options: "Warehouse", label: __("Red Deposu"), reqd: 1 },
					({ warehouse }) => make(warehouse),
					__("Reddedilen Miktarlar")
				);
			});
		}
	},
});
