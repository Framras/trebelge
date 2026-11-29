// Copyright (c) 2019, Framras AS-Izmir and contributors
// For license information, please see license.txt

frappe.ui.form.on('TR GIB eBelge Company Settings', {
	initiate_ebelge_parties: function(frm) {
		frappe
			.xcall("trebelge.api.check_all_ebelge_parties", { settings: frm.doc.name })
			.then((message) => frappe.show_alert({ message: message, indicator: "blue" }));
	}
});
