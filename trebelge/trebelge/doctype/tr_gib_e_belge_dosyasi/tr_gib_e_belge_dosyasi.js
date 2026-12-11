// Copyright (c) 2026, Framras AS-Izmir and Contributors
// See license.txt

// An uploaded e-Belge file (trebelge.ebelge_files): an unmatched one shows the candidate documents
// of its party beside what its XML says; the user picks one, or tries the file again later.
frappe.ui.form.on("TR GIB e-Belge Dosyasi", {
	refresh(frm) {
		if (["Eşleşmedi", "Atlandı", "Hata"].includes(frm.doc.status)) {
			frm.add_custom_button(__("Yeniden Dene"), () =>
				frappe.xcall("trebelge.ebelge_files.retry", { name: frm.doc.name }).then((message) => {
					frappe.show_alert({ message, indicator: "blue" });
					frm.reload_doc();
				})
			);
		}
		render_candidates(frm);
	},
});

function render_candidates(frm) {
	const field = frm.get_field("candidates_html");
	if (!field) return;
	const rows = frm.doc.status === "Eşleşmedi" ? JSON.parse(frm.doc.candidates || "[]") : [];
	if (!rows.length) {
		field.$wrapper.html(
			frm.doc.status === "Eşleşmedi"
				? `<p class="text-muted">${__("Bu karşı tarafın eşleşmemiş onaylı belgesi yok. Belgeyi girip Yeniden Dene'ye basın.")}</p>`
				: ""
		);
		return;
	}
	const esc = frappe.utils.escape_html;
	const money = (value) => format_currency(value, frm.doc.currency || undefined);
	const body = rows
		.map(
			(row, i) => `<tr>
				<td><a href="/app/${frappe.router.slug(row.doctype)}/${encodeURIComponent(row.name)}">${esc(row.name)}</a><br><small>${esc(__(row.doctype))}</small></td>
				<td>${esc(row.number || "-")}</td>
				<td>${esc(row.date ? frappe.datetime.str_to_user(row.date) : "-")}</td>
				<td class="text-right">${money(row.amount)}</td>
				<td>${esc(row.party || "")}</td>
				<td><button class="btn btn-xs btn-default" data-row="${i}">${__("Seç")}</button></td>
			</tr>`
		)
		.join("");
	field.$wrapper.html(`
		<p>${__("XML: {0}, {1}, {2}", [
			esc(frm.doc.number || "-"),
			esc(frm.doc.issue_date ? frappe.datetime.str_to_user(frm.doc.issue_date) : "-"),
			money(frm.doc.amount),
		])}</p>
		<div class="table-responsive"><table class="table table-bordered table-condensed">
			<thead><tr><th>${__("Belge")}</th><th>${__("No")}</th><th>${__("Tarih")}</th><th class="text-right">${__("Tutar")}</th><th>${__("Karşı Taraf")}</th><th></th></tr></thead>
			<tbody>${body}</tbody>
		</table></div>
		<p class="text-muted small">${__("Tarih ve tutar kendiliğinden eşleştirmez; seçim sizin, belgeye yorum olarak yazılır.")}</p>`);
	field.$wrapper.find("button[data-row]").on("click", (event) => {
		const row = rows[cint($(event.currentTarget).attr("data-row"))];
		frappe.confirm(__("{0} bu dosyayla eşleştirilsin mi? Belge gönderilmiş sayılır ve e-Belge gönderimine kapanır.", [esc(row.name)]), () =>
			frappe
				.xcall("trebelge.ebelge_files.choose", { name: frm.doc.name, doctype: row.doctype, docname: row.name })
				.then((message) => {
					frappe.show_alert({ message, indicator: "green" });
					frm.reload_doc();
				})
		);
	});
}
