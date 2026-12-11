// Copyright (c) 2021, Framras AS-Izmir and contributors
// For license information, please see license.txt

// e-Belge files of every kind: taken apart and matched on a worker (trebelge.ebelge_files).
frappe.ui.form.on("UBL TR Process Files", {
	refresh(frm) {
		frm.add_custom_button(__("Eşleşmeyen Dosyalar"), () =>
			frappe.set_route("List", "TR GIB e-Belge Dosyasi", { status: "Eşleşmedi" })
		);
		frm.add_custom_button(__("Tüm Dosyalar"), () => frappe.set_route("List", "TR GIB e-Belge Dosyasi"));
	},
	assign_sent(frm) {
		const run = () => frappe.xcall("trebelge.ebelge_files.upload").then((message) => frappe.msgprint(message));
		if (frm.is_dirty()) frm.save().then(run);
		else run();
	},
});
