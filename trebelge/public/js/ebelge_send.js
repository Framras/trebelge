// Copyright (c) 2026, Framras AS-Izmir and Contributors
// See license.txt

// "e-Belge" group on the documents sent through the company's Entegratör (trebelge.sending): the
// newest sending record, and "Entegratöre Gönder" while the document is not at GİB.
const TREBELGE_SEND = {
	"Sales Invoice": "trebelge.sending.send_sales_invoice",
	"Purchase Invoice": "trebelge.sending.send_purchase_return",
	"Delivery Note": "trebelge.sending.send_delivery_note",
	"Stock Entry": "trebelge.sending.send_stock_entry",
};
const TREBELGE_LINK = {
	"Sales Invoice": "sales_invoice",
	"Purchase Invoice": "purchase_invoice",
	"Delivery Note": "delivery_note",
	"Stock Entry": "stock_entry",
};

Object.keys(TREBELGE_SEND).forEach((doctype) => {
	frappe.ui.form.on(doctype, {
		refresh(frm) {
			if (frm.doc.docstatus !== 1 || frm.is_new()) return;
			if (doctype === "Purchase Invoice" && !frm.doc.is_return) return;
			if (doctype === "Stock Entry" && frm.doc.purpose !== "Material Transfer") return;
			// Closed to e-document sending (trebelge.closed; opening invoices always are, their returns not).
			const closed = frm.doc.ebelge_closed || (frm.doc.is_opening === "Yes" && !frm.doc.is_return);
			frappe.db
				.get_list("TR GIB Giden e-Belge", {
					filters: { [TREBELGE_LINK[doctype]]: frm.doc.name },
					fields: ["name", "status", "invoice_number"],
					order_by: "creation desc",
					limit: 1,
				})
				.then((records) => {
					const record = records[0];
					if (record) {
						frm.add_custom_button(
							__("e-Belge: {0}", [record.invoice_number || __(record.status)]),
							() => frappe.set_route("Form", "TR GIB Giden e-Belge", record.name),
							__("e-Belge")
						);
					}
					if (closed || (record && record.status !== "Hata")) return;
					frappe.xcall("trebelge.sending.sends", { company: frm.doc.company, doctype }).then((sends) => {
						if (!sends) return;
						frm.add_custom_button(__("Entegratöre Gönder"), () => send(frm), __("e-Belge"));
					});
				});
		},
	});

	function send(frm) {
		frappe
			.xcall("trebelge.scenarios.send_warnings", { doctype, name: frm.doc.name })
			.then((warnings) => {
				warnings = warnings || [];
				let message = __("{0} entegratöre gönderilsin mi? GİB'e giden belge iptal edilemez.", [frm.doc.name]);
				if (warnings.length) {
					message =
						`<p>${__("e-Belge uyarıları:")}</p><ul>` +
						warnings.map((w) => `<li>${frappe.utils.escape_html(w)}</li>`).join("") +
						`</ul><p>${message} ${__("Uyarılara rağmen gönderirseniz bu, belgeye not edilir.")}</p>`;
				}
				frappe.confirm(message, () =>
					frappe.xcall(TREBELGE_SEND[doctype], { [frappe.scrub(doctype)]: frm.doc.name }).then((record) => {
						frappe.show_alert({ message: __("Kuyruğa alındı: {0}", [record]), indicator: "green" });
						const logged = warnings.length
							? frappe.xcall("trebelge.scenarios.log_sent_warnings", {
									doctype,
									name: frm.doc.name,
									record,
									messages: warnings,
							  })
							: Promise.resolve();
						logged.finally(() => frm.reload_doc());
					})
				);
			});
	}
});
