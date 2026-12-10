// Copyright (c) 2026, Framras AS-Izmir and Contributors
// See license.txt

// Purchase Invoice: booking a commercial e-Fatura (TICARIFATURA) that is not accepted — unanswered,
// rejected or past its 8 days — is the user's decision. Before submit the facts are shown; "Devam Et"
// records the decision on the received e-Belge and as a comment on both (trebelge.answers).
frappe.ui.form.on("Purchase Invoice", {
	before_submit(frm) {
		return frappe
			.xcall("trebelge.answers.decision_for_purchase_invoice", { name: frm.doc.name })
			.then(
				(question) =>
					question &&
					new Promise((resolve) => {
						frappe.confirm(
							`${frappe.utils.escape_html(question.message)}<br><br>${__(
								"Faturayı yine de kaydetmek istiyor musunuz? Kararınız ve bu durum faturaya ve e-belge kaydına yorum olarak yazılır."
							)}`,
							() =>
								frappe
									.xcall("trebelge.answers.record_decision", {
										record: question.record,
										purchase_invoice: frm.doc.name,
									})
									.then(resolve, () => {
										frappe.validated = false;
										resolve();
									}),
							() => {
								frappe.validated = false;
								resolve();
							},
							__("Devam Et"),
							__("Vazgeç")
						);
					})
			);
	},
});
