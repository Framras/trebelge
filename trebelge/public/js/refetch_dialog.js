// Copyright (c) 2026, Framras AS-Izmir and Contributors
// See license.txt

// "Gelen e-Belgeleri Yeniden Al" (trebelge.incoming_refetch), opened from an integrator app's own
// company settings: frappe.require("/assets/trebelge/js/refetch_dialog.js", () =>
// trebelge_refetch_dialog(frm.doc.company, "<integrator id>")). The integrator lists the received
// e-Fatura or e-İrsaliye again from a date; those the system does not hold are stored.
function trebelge_refetch_dialog(company, integrator) {
	frappe.xcall("trebelge.incoming_refetch.document_types", { company, integrator }).then((types) => {
		if (!types.length) {
			frappe.msgprint(__("Bu entegratör gelen belgeleri yeniden alamıyor."));
			return;
		}
		const dialog = new frappe.ui.Dialog({
			title: __("Gelen e-Belgeleri Yeniden Al"),
			fields: [
				{
					fieldname: "help",
					fieldtype: "HTML",
					options: `<p class="text-muted">${__(
						"Entegratör, seçilen tarihten bugüne gelen belgeleri yeniden listeler; sistemde olmayanlar eklenir, olanlar değişmez."
					)}</p>`,
				},
				{ fieldname: "document_type", fieldtype: "Select", label: __("e-Belge Türü"), reqd: 1, options: types.join("\n"), default: types[0] },
				{
					fieldname: "start_date",
					fieldtype: "Date",
					label: __("Başlangıç Tarihi"),
					reqd: 1,
					default: frappe.datetime.add_days(frappe.datetime.get_today(), -7),
				},
			],
			primary_action_label: __("Yeniden Al"),
			primary_action: (values) =>
				frappe.xcall("trebelge.incoming_refetch.refetch", { company, integrator, ...values }).then((message) => {
					dialog.hide();
					frappe.show_alert({ message, indicator: "blue" }, 10);
				}),
		});
		dialog.show();
	});
}
