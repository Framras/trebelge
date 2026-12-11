// Copyright (c) 2026, Framras AS-Izmir and contributors
// For license information, please see license.txt

frappe.query_reports["e-Belge Kurulum Kontrolu"] = {
	filters: [
		{
			fieldname: "company", label: __("Şirket"), fieldtype: "Link", options: "Company",
			default: frappe.defaults.get_user_default("Company"),
		},
	],
};
