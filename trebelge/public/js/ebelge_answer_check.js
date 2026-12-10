// Copyright (c) 2026, Framras AS-Izmir and Contributors
// See license.txt

// Purchase Invoice / Purchase Receipt made from a received e-Belge that asks for an answer (a
// commercial invoice, an e-İrsaliye): ask its integrator whether it has been answered, also outside
// ERPNext (trebelge.answer_check).
["Purchase Invoice", "Purchase Receipt"].forEach((doctype) => {
	frappe.ui.form.on(doctype, {
		refresh(frm) {
			if (frm.is_new() || !(frm.doc.bill_no || frm.doc.supplier_delivery_note || doctype === "Purchase Receipt")) return;
			frappe.xcall("trebelge.answer_check.record_of", { doctype, name: frm.doc.name }).then((record) => {
				if (!record) return;
				frm.add_custom_button(
					__("Yanıtı Entegratörden Sorgula"),
					() =>
						frappe
							.xcall("trebelge.answer_check.check_answer_of", { doctype, name: frm.doc.name })
							.then((message) => frappe.msgprint({ message, title: __("e-Belge Yanıtı"), indicator: "blue" })),
					__("e-Belge")
				);
			});
		},
	});
});
