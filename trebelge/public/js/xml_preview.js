// Copyright (c) 2026, Framras AS-Izmir and Contributors
// See license.txt

// Shared "XML Önizle" dialog for e-documents (Sales Invoice, Delivery Note).
frappe.provide("trebelge");

trebelge.show_xml_preview = function (r) {
	const escape = frappe.utils.escape_html;
	const findings = r.errors.length
		? `<div class="text-danger"><b>${__("GİB doğrulama hataları")}</b><ul>${r.errors
				.map((e) => `<li>${escape(e.message)} <small class="text-muted">${escape(e.location)}</small></li>`)
				.join("")}</ul></div>`
		: `<div class="text-success"><b>${__("GİB XSD ve şematron doğrulamasından geçti.")}</b></div>`;
	const series = r.series_problem
		? `<div class="text-danger"><b>${__("e-Belge Serisi")}</b>: ${escape(r.series_problem)}</div>`
		: "";
	const notes = r.expected.map((note) => `<div class="text-muted">${escape(note)}</div>`).join("");
	const dialog = new frappe.ui.Dialog({
		title: __("UBL-TR XML ({0}, taslak numara {1})", [r.profile, r.document_id]),
		size: "extra-large",
		fields: [{ fieldtype: "HTML", fieldname: "preview" }],
	});
	dialog.fields_dict.preview.$wrapper.html(
		`${series}${findings}${notes}<pre style="max-height: 60vh; overflow: auto; margin-top: 1em;">${escape(r.xml)}</pre>`
	);
	dialog.show();
};
