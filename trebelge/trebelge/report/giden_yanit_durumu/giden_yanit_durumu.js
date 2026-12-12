// Copyright (c) 2026, Framras AS-Izmir and contributors
// For license information, please see license.txt

const ANSWER_RESULT_COLOURS = {
	"Gönderildi": "green", "Kuyrukta": "orange", "Hata": "red", "Bekliyor": "orange", "Süre Doldu": "grey",
};

frappe.query_reports["Giden Yanit Durumu"] = {
	filters: [
		{
			fieldname: "company", label: __("Şirket"), fieldtype: "Link", options: "Company",
			default: frappe.defaults.get_user_default("Company"),
		},
		{ fieldname: "from_date", label: __("Başlangıç Tarihi"), fieldtype: "Date", default: frappe.datetime.add_months(frappe.datetime.get_today(), -1) },
		{ fieldname: "to_date", label: __("Bitiş Tarihi"), fieldtype: "Date", default: frappe.datetime.get_today() },
		{ fieldname: "document_type", label: __("Tür"), fieldtype: "Select", options: "\ne-Fatura\ne-İrsaliye" },
		{ fieldname: "result", label: __("Sonuç"), fieldtype: "Select", options: "\nGönderildi\nKuyrukta\nHata\nBekliyor\nSüre Doldu" },
	],
	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (column.fieldname === "result" && data && ANSWER_RESULT_COLOURS[data.result]) {
			return `<span class="indicator-pill ${ANSWER_RESULT_COLOURS[data.result]}">${value}</span>`;
		}
		return value;
	},
};
