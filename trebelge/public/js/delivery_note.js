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
	},
});
