// Copyright (c) 2026, Framras AS-Izmir and contributors
// For license information, please see license.txt

const SEVERITY_COLOURS = { "Hata": "red", "Uyarı": "orange", "Bilgi": "blue" };
const STATE_COLOURS = {
	"Hata": "red", "Reddedildi": "red", "Yok": "red", "İptal": "red", "İptal Edildi": "red",
	"Kuyrukta": "orange", "Gönderildi": "blue", "Taslak": "orange",
	"Tamamlandı": "green", "Başka Yoldan Gönderildi": "green", "Kabul Edildi": "green", "Onaylı": "green",
};

frappe.query_reports["Giden e-Belge Durumu"] = {
	filters: [
		{
			fieldname: "company", label: __("Şirket"), fieldtype: "Link", options: "Company",
			default: frappe.defaults.get_user_default("Company"),
		},
		{ fieldname: "from_date", label: __("Başlangıç Tarihi"), fieldtype: "Date", default: frappe.datetime.add_months(frappe.datetime.get_today(), -1) },
		{ fieldname: "to_date", label: __("Bitiş Tarihi"), fieldtype: "Date", default: frappe.datetime.get_today() },
		{ fieldname: "erp_doctype", label: __("ERPNext Türü"), fieldtype: "Select", options: "\nSales Invoice\nPurchase Invoice\nDelivery Note\nStock Entry" },
		{ fieldname: "ebelge_status", label: __("e-Belge Durumu"), fieldtype: "Select", options: "\nGönderilmedi\nKuyrukta\nGönderildi\nTamamlandı\nKabul Edildi\nBaşka Yoldan Gönderildi\nReddedildi\nHata\nİptal Edildi" },
		{ fieldname: "severity", label: __("En Az Önem"), fieldtype: "Select", options: "\nBilgi\nUyarı\nHata" },
		{ fieldname: "only_open", label: __("Yalnız Yapılacağı Olanlar"), fieldtype: "Check", default: 1 },
		{ fieldname: "include_closed", label: __("Gönderime Kapalıları da Göster"), fieldtype: "Check", default: 0 },
	],

	formatter(value, row, column, data, default_formatter) {
		const formatted = default_formatter(value, row, column, data);
		if (!data) return formatted;
		if (column.fieldname === "severity" && value) {
			return `<span class="indicator-pill ${SEVERITY_COLOURS[value] || "gray"}">${__(value)}</span>`;
		}
		if (column.fieldname === "ebelge_status") {
			const shown = value || (data.doc_state === __("Onaylı") ? __("Gönderilmedi") : "");
			return shown ? `<span class="indicator-pill ${STATE_COLOURS[value] || "gray"}">${__(shown)}</span>` : "";
		}
		if (column.fieldname === "doc_state" && value) {
			return `<span class="indicator-pill ${STATE_COLOURS[value] || "gray"}">${__(value)}</span>`;
		}
		if (column.fieldname === "findings" && value) {
			return `<span title="${frappe.utils.escape_html(value)}">${frappe.utils.escape_html(value).replace(/\n/g, " · ")}</span>`;
		}
		return formatted;
	},
};
