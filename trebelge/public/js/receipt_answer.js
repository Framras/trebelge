// Copyright (c) 2026, Framras AS-Izmir and Contributors
// See license.txt

// The customer's İrsaliye Yanıtı on the Delivery Note / Stock Entry it answers: per line, how much
// was received, short, rejected or oversupplied, and why (trebelge.received.receipt_answer).
(() => {
	const show = (frm) => {
		if (frm.doc.docstatus !== 1) {
			return;
		}
		frappe
			.xcall("trebelge.received.receipt_answer", { doctype: frm.doctype, name: frm.doc.name })
			.then((answer) => {
				if (!answer || !answer.lines.length) {
					return;
				}
				const qty = (value) => (value ? frappe.format(value, { fieldtype: "Float" }) : "");
				const rows = answer.lines
					.map(
						(line) => `<tr>
							<td>${frappe.utils.escape_html(line.line_id || "")}</td>
							<td>${frappe.utils.escape_html(line.item_name || "")}</td>
							<td class="text-right">${qty(line.received_qty)}</td>
							<td class="text-right">${qty(line.short_qty)}</td>
							<td class="text-right">${qty(line.rejected_qty)}</td>
							<td class="text-right">${qty(line.oversupply_qty)}</td>
							<td>${frappe.utils.escape_html(line.unit || "")}</td>
							<td>${frappe.utils.escape_html(line.reject_reason || "")}</td>
						</tr>`
					)
					.join("");
				const link = `<a href="/app/tr-gib-gelen-e-belge/${encodeURIComponent(answer.receipt)}">${frappe.utils.escape_html(answer.receipt)}</a>`;
				frm.dashboard.add_section(
					`<p>${__("Müşterinin İrsaliye Yanıtı")}: <b>${frappe.utils.escape_html(__(answer.result || ""))}</b> (${link})</p>
					<table class="table table-bordered table-condensed">
						<thead><tr>
							<th>${__("Satır")}</th><th>${__("Kalem")}</th><th>${__("Kabul")}</th><th>${__("Eksik")}</th>
							<th>${__("Red")}</th><th>${__("Fazla")}</th><th>${__("Birim")}</th><th>${__("Red Nedeni")}</th>
						</tr></thead>
						<tbody>${rows}</tbody>
					</table>`,
					__("İrsaliye Yanıtı")
				);
			});
	};
	frappe.ui.form.on("Delivery Note", { refresh: show });
	frappe.ui.form.on("Stock Entry", { refresh: show });
})();
