// A System Manager cancels by hand a document whose e-Belge was sent, after this warning
// (trebelge/sent_cancel.py). Everyone else gets trebelge's refusal from the standard cancel.
["Delivery Note", "Stock Entry", "Purchase Invoice"].forEach((doctype) => {
	frappe.ui.form.on(doctype, {
		before_cancel(frm) {
			if (!frappe.user.has_role("System Manager")) {
				return;
			}
			return frappe
				.xcall("trebelge.sent_cancel.find_sent", { doctype: frm.doctype, name: frm.doc.name })
				.then((sent) => {
					if (!sent) {
						return;
					}
					frappe.validated = false;
					frappe.warn(
						__("e-Belgesi gönderilmiş belge"),
						__(
							"{0} e-Belge olarak gönderildi ({1}). Bu işlem yalnızca ERPNext'teki belgeyi iptal eder; " +
								"entegratördeki ve GİB'deki e-Belge iptal OLMAZ. Yine de iptal edilsin mi?",
							[frappe.utils.escape_html(frm.doc.name).bold(), frappe.utils.escape_html(sent.invoice_number || sent.name)]
						),
						() =>
							frappe.call({
								method: "trebelge.sent_cancel.cancel_sent",
								args: { doctype: frm.doctype, name: frm.doc.name },
								freeze: true,
								callback: (r) => !r.exc && frm.reload_doc(),
							}),
						__("Yine de iptal et"),
						false,
						__("Vazgeç")
					);
				});
		},
	});
});
