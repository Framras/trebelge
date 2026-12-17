// Copyright (c) 2026, Framras AS-Izmir and contributors
// For license information, please see license.txt

frappe.query_reports["Reddedilen Faturalarin Irsaliyeleri"] = {
	filters: [
		{ fieldname: "company", label: __("Şirket"), fieldtype: "Link", options: "Company", default: frappe.defaults.get_user_default("Company") },
		{ fieldname: "from_date", label: __("Red Sorgusu Başlangıcı"), fieldtype: "Date" },
		{ fieldname: "open_only", label: __("Yalnız Sistem Yöneticisinde / İptal Edilemeyenler"), fieldtype: "Check" },
	],
};
