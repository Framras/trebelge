// Copyright (c) 2026, Framras AS-Izmir and Contributors
// See license.txt

frappe.ui.form.on("Sales Invoice", {
	refresh(frm) {
		if (frm.doc.docstatus !== 1) {
			return;
		}
		frm.add_custom_button(
			__("XML Önizle"),
			() => {
				frappe
					.xcall("trebelge.outgoing.preview.preview_sales_invoice_xml", {
						sales_invoice: frm.doc.name,
					})
					.then((r) => show_preview(r));
			},
			__("e-Belge")
		);
	},
});

function show_preview(r) {
	const escape = frappe.utils.escape_html;
	const findings = r.errors.length
		? `<div class="text-danger"><b>${__("GİB doğrulama hataları")}</b><ul>${r.errors
				.map((e) => `<li>${escape(e.message)} <small class="text-muted">${escape(e.location)}</small></li>`)
				.join("")}</ul></div>`
		: `<div class="text-success"><b>${__("GİB XSD ve şematron doğrulamasından geçti.")}</b></div>`;
	const notes = r.expected.map((note) => `<div class="text-muted">${escape(note)}</div>`).join("");
	const dialog = new frappe.ui.Dialog({
		title: __("UBL-TR XML ({0}, taslak numara {1})", [r.profile, r.invoice_id]),
		size: "extra-large",
		fields: [{ fieldtype: "HTML", fieldname: "preview" }],
	});
	dialog.fields_dict.preview.$wrapper.html(
		`${findings}${notes}<pre style="max-height: 60vh; overflow: auto; margin-top: 1em;">${escape(r.xml)}</pre>`
	);
	dialog.show();
}
