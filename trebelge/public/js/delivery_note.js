// Copyright (c) 2026, Framras AS-Izmir and Contributors
// See license.txt

frappe.ui.form.on("Delivery Note", {
	refresh(frm) {
		if (frm.doc.docstatus !== 1 || frm.doc.is_return) {
			return;
		}
		frm.add_custom_button(
			__("XML Önizle"),
			() =>
				frappe
					.xcall("trebelge.outgoing.preview.preview_delivery_note_xml", { delivery_note: frm.doc.name })
					.then((r) => trebelge.show_xml_preview(r)),
			__("e-İrsaliye")
		);
		frappe.db
			.get_value("TR GIB eBelge Company Settings", { company: frm.doc.company }, "direct_eirsaliye")
			.then(({ message }) => {
				if (!message?.direct_eirsaliye) {
					return;
				}
				frm.add_custom_button(
					__("GİB'e Doğrudan Gönder"),
					() =>
						frappe
							.xcall("trebelge.direct.send_delivery_note", { delivery_note: frm.doc.name })
							.then(() => {
								frappe.show_alert({ message: __("Kuyruğa alındı"), indicator: "green" });
								frm.reload_doc();
							}),
					__("e-İrsaliye")
				);
			});
	},
});
