// Copyright (c) 2026, Framras AS-Izmir and Contributors
// See license.txt

// "Gelen e-Belgeleri Yeniden Al" on the Purchase Invoice and Purchase Receipt lists: the company's
// integrator lists its received e-Fatura or e-İrsaliye again from a date, and those the system does
// not hold are stored (trebelge.incoming_refetch). Added to the list's own settings, once.
[
	["Purchase Invoice", "e-Fatura"],
	["Purchase Receipt", "e-İrsaliye"],
].forEach(([doctype, default_type]) => {
	const settings = (frappe.listview_settings[doctype] = frappe.listview_settings[doctype] || {});
	if (settings.trebelge_refetch) return;
	settings.trebelge_refetch = true;
	const onload = settings.onload;

	const open_dialog = () => {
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
				{
					fieldname: "company",
					fieldtype: "Link",
					options: "Company",
					label: __("Şirket"),
					reqd: 1,
					default: frappe.defaults.get_user_default("Company"),
					onchange: () => load_types(),
				},
				{ fieldname: "document_type", fieldtype: "Select", label: __("e-Belge Türü"), reqd: 1 },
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
				frappe.xcall("trebelge.incoming_refetch.refetch", values).then((message) => {
					dialog.hide();
					frappe.show_alert({ message, indicator: "blue" }, 10);
				}),
		});
		const load_types = () => {
			const company = dialog.get_value("company");
			if (!company) return;
			frappe.xcall("trebelge.incoming_refetch.document_types", { company }).then((types) => {
				const field = dialog.get_field("document_type");
				field.df.options = types.join("\n");
				field.refresh();
				dialog.set_value("document_type", types.includes(default_type) ? default_type : types[0] || "");
				if (!types.length) frappe.msgprint(__("{0} şirketinin entegratörü gelen belgeleri yeniden alamıyor.", [company]));
			});
		};
		dialog.show();
		load_types();
	};

	settings.onload = function (listview) {
		if (onload) onload.apply(this, arguments);
		if (frappe.user.has_role(["System Manager", "Accounts Manager"])) {
			listview.page.add_inner_button(__("Gelen e-Belgeleri Yeniden Al"), open_dialog);
		}
	};
});
