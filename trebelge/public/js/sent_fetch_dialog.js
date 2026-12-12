// Copyright (c) 2026, Framras AS-Izmir and Contributors
// See license.txt

// "Gönderilmiş e-Belgeleri Al ve Eşleştir" (trebelge.sent_fetch), opened from an integrator app's
// own company settings: frappe.require("/assets/trebelge/js/sent_fetch_dialog.js", () =>
// trebelge_sent_fetch_dialog(frm.doc.company, "<integrator id>")). The integrator lists what the
// company sent in a period; each document is matched to its ERPNext document or left for the user.
function trebelge_sent_fetch_dialog(company, integrator) {
	frappe.xcall("trebelge.sent_fetch.document_types", { company, integrator }).then((types) => {
		if (!types.length) {
			frappe.msgprint(__("Bu entegratör gönderilmiş belgeleri veremiyor."));
			return;
		}
		const today = frappe.datetime.get_today();
		const dialog = new frappe.ui.Dialog({
			title: __("Gönderilmiş e-Belgeleri Al ve Eşleştir"),
			fields: [
				{
					fieldname: "help",
					fieldtype: "HTML",
					options: `<p class="text-muted">${__(
						"Entegratör, şirketin seçilen dönemde gönderdiği belgeleri (portalda kesilenler dahil) verir. Sistemde olanlar değişmez; aynı numara ve müşterideki tek belgeyle eşleşenler ona bağlanır ve gönderime kapanır; eşleşmeyenler e-Belge Dosyaları listesinde sizin seçiminize kalır."
					)}</p>`,
				},
				{ fieldname: "document_type", fieldtype: "Select", label: __("e-Belge Türü"), reqd: 1, options: types.join("\n"), default: types[0] },
				{ fieldname: "start_date", fieldtype: "Date", label: __("Başlangıç Tarihi"), reqd: 1, default: frappe.datetime.add_days(today, -30) },
				{ fieldname: "end_date", fieldtype: "Date", label: __("Bitiş Tarihi"), reqd: 1, default: today },
			],
			primary_action_label: __("Al ve Eşleştir"),
			primary_action: (values) =>
				frappe.xcall("trebelge.sent_fetch.fetch", { company, integrator, ...values }).then((message) => {
					dialog.hide();
					frappe.show_alert({ message, indicator: "blue" }, 10);
				}),
		});
		dialog.show();
	});
}
