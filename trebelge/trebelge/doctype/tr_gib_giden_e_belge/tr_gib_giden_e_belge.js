// Copyright (c) 2026, Framras AS-Izmir and contributors
// For license information, please see license.txt

frappe.ui.form.on("TR GIB Giden e-Belge", {
	refresh(frm) {
		if (frm.is_new() || ["gib_portal", "eslestir"].includes(frm.doc.integrator)) return;
		const open = ["Gönderildi", "Tamamlandı"].includes(frm.doc.status);
		if (open) {
			frm.add_custom_button(__("Durumu Sorgula"), () =>
				frappe.xcall("trebelge.sending.refresh_status", { record: frm.doc.name }).then(() => {
					frappe.show_alert({ message: __("Durum entegratörden soruluyor."), indicator: "blue" });
					setTimeout(() => frm.reload_doc(), 3000);
				})
			);
		}
		if (open && frm.doc.document_type === "e-Arşiv" && frm.perm[0]?.write) {
			frm.add_custom_button(__("e-Arşiv İptal"), () =>
				frappe.prompt(
					{ fieldname: "note", fieldtype: "Small Text", label: __("İptal Gerekçesi") },
					({ note }) =>
						frappe.xcall("trebelge.sending.cancel_earchive", { record: frm.doc.name, note }).then(() => frm.reload_doc()),
					__("{0} e-Arşiv faturasını iptal et", [frm.doc.invoice_number]),
					__("İptal Et")
				)
			);
		}
	},
});
