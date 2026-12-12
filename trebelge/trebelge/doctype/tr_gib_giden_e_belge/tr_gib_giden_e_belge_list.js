// Copyright (c) 2026, Framras AS-Izmir and contributors
// For license information, please see license.txt

const TREBELGE_OUTGOING_COLOURS = {
	"Kuyrukta": "orange",
	"Gönderildi": "blue",
	"Tamamlandı": "green",
	"Kabul Edildi": "green",
	"Reddedildi": "red",
	"Hata": "red",
	"İptal Edildi": "grey",
};

frappe.listview_settings["TR GIB Giden e-Belge"] = {
	add_fields: ["status", "document_type"],
	get_indicator(doc) {
		const colour = TREBELGE_OUTGOING_COLOURS[doc.status];
		if (colour) return [__(doc.status), colour, `status,=,${doc.status}`];
	},
};
