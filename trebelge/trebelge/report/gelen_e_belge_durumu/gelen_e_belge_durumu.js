// Copyright (c) 2026, Framras AS-Izmir and contributors
// For license information, please see license.txt

const SEVERITY_COLOURS = { "Hata": "red", "Uyarı": "orange", "Bilgi": "blue" };
const STATE_COLOURS = {
	"Okunamadı": "red", "Reddedildi": "red", "Yok": "red", "İptal": "red",
	"Taslak": "orange", "İşlenmedi": "orange", "Yanıt Kuyrukta": "orange",
	"Gönderildi": "green", "İşlendi": "green", "Kabul Edildi": "green", "Alındı": "blue",
};

frappe.query_reports["Gelen e-Belge Durumu"] = {
	filters: [
		{
			fieldname: "company", label: __("Şirket"), fieldtype: "Link", options: "Company",
			default: frappe.defaults.get_user_default("Company"),
		},
		{ fieldname: "from_date", label: __("Başlangıç Tarihi"), fieldtype: "Date", default: frappe.datetime.add_months(frappe.datetime.get_today(), -1) },
		{ fieldname: "to_date", label: __("Bitiş Tarihi"), fieldtype: "Date", default: frappe.datetime.get_today() },
		{ fieldname: "document_type", label: __("Tür"), fieldtype: "Select", options: "\ne-Fatura\ne-İrsaliye\nİrsaliye Yanıtı" },
		{ fieldname: "status", label: __("e-Belge Durumu"), fieldtype: "Select", options: "\nAlındı\nOkunamadı\nYanıt Kuyrukta\nKabul Edildi\nReddedildi" },
		{ fieldname: "erp_status", label: __("ERPNext Durumu"), fieldtype: "Select", options: "\nİşlenmedi\nTaslak\nİşlendi" },
		{ fieldname: "supplier", label: __("Tedarikçi"), fieldtype: "Link", options: "Supplier" },
		{ fieldname: "severity", label: __("En Az Önem"), fieldtype: "Select", options: "\nBilgi\nUyarı\nHata" },
		{ fieldname: "only_open", label: __("Yalnız Yapılacağı Olanlar"), fieldtype: "Check", default: 1 },
	],

	formatter(value, row, column, data, default_formatter) {
		const formatted = default_formatter(value, row, column, data);
		if (!data) return formatted;
		if (column.fieldname === "severity" && value) {
			return `<span class="indicator-pill ${SEVERITY_COLOURS[value] || "gray"}">${__(value)}</span>`;
		}
		if (["status", "erp_status", "erp_state"].includes(column.fieldname) && value) {
			return `<span class="indicator-pill ${STATE_COLOURS[value] || "gray"}">${__(value)}</span>`;
		}
		if (column.fieldname === "findings" && value) {
			return `<span title="${frappe.utils.escape_html(value)}">${frappe.utils.escape_html(value).replace(/\n/g, " · ")}</span>`;
		}
		if (column.fieldname === "difference" && value) {
			return `<span style="color: var(--red-600)">${formatted}</span>`;
		}
		return formatted;
	},
};
