// Copyright (c) 2026, Framras AS-Izmir and contributors
// For license information, please see license.txt

frappe.listview_settings["TR GIB Gelen e-Belge"] = {
	get_indicator(doc) {
		const color = { Alındı: "blue", Okunamadı: "red", "Yanıt Kuyrukta": "orange", "Kabul Edildi": "green", Reddedildi: "gray", Yanıtlandı: "green" };
		return [__(doc.status), color[doc.status] || "blue", `status,=,${doc.status}`];
	},
	onload(listview) {
		listview.page.add_inner_button(__("Gelen e-Belgeleri Al"), () => {
			frappe.prompt(
				{
					fieldname: "company",
					fieldtype: "Link",
					options: "Company",
					label: __("Şirket"),
					reqd: 1,
					default: frappe.defaults.get_user_default("Company"),
				},
				({ company }) =>
					frappe
						.xcall("trebelge.received.fetch_now", { company })
						.then(() => frappe.show_alert({ message: __("Gelen e-Belgeler alınıyor."), indicator: "blue" })),
				__("Gelen e-Belgeleri Al"),
				__("Al")
			);
		});
	},
};
