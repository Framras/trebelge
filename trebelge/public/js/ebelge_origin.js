// Copyright (c) 2026, Framras AS-Izmir and contributors
// For license information, please see license.txt

// "Kaynak e-Belge": the received e-Belge an ERPNext document was made from (number, ETTN, answer),
// shown at the top of the form with a link to the record. The full list is under Connections → e-Belge.
const TREBELGE_ORIGIN_FIELD = {
	"Purchase Invoice": "purchase_invoice",
	"Purchase Receipt": "purchase_receipt",
	"Sales Invoice": "sales_invoice",
};

Object.keys(TREBELGE_ORIGIN_FIELD).forEach((doctype) => {
	frappe.ui.form.on(doctype, {
		refresh(frm) {
			if (frm.is_new()) return;
			frappe.db
				.get_list("TR GIB Gelen e-Belge", {
					filters: { [TREBELGE_ORIGIN_FIELD[doctype]]: frm.doc.name },
					fields: ["name", "document_type", "invoice_number", "uuid", "answer_state", "answer", "status"],
					order_by: "creation desc",
					limit: 1,
				})
				.then((records) => {
					const record = records[0];
					if (!record) return;
					const answer = record.answer || record.answer_state;
					const text = __("Kaynak e-Belge: {0} {1} (ETTN {2}){3}", [
						__(record.document_type),
						frappe.utils.escape_html(record.invoice_number || ""),
						frappe.utils.escape_html(record.uuid || record.name),
						answer ? " · " + __("Yanıt: {0}", [__(answer)]) : "",
					]);
					frm.dashboard.add_comment(
						`<a href="/app/tr-gib-gelen-e-belge/${encodeURIComponent(record.name)}">${text}</a>`,
						"blue",
						true
					);
				});
		},
	});
});
