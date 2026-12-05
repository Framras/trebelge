// Copyright (c) 2026, Framras AS-Izmir and Contributors
// See license.txt

// Lists of the documents sent as e-documents: close the chosen ones to e-document sending (entered
// when the system went live, or sent from another system), or open them again (trebelge.closed).
// Added to the list's own settings, which other apps also set: this file runs after them each
// time one of the doctypes is loaded, and adds its actions only once.
["Sales Invoice", "Purchase Invoice", "Delivery Note", "Stock Entry"].forEach((doctype) => {
	const settings = (frappe.listview_settings[doctype] = frappe.listview_settings[doctype] || {});
	if (settings.trebelge_closed) return;
	settings.trebelge_closed = true;
	const onload = settings.onload;

	const set_closed = (listview, closed) => {
		const names = listview.get_checked_items(true);
		if (!names.length) {
			frappe.msgprint(__("Önce belgeleri seçin."));
			return;
		}
		const question = closed
			? __("{0} belge e-belge gönderimine kapatılsın mı? Kapalı belge e-belge olarak gönderilmez.", [names.length])
			: __("{0} belge e-belge gönderimine açılsın mı? Açılış faturaları kapalı kalır.", [names.length]);
		frappe.confirm(question, () =>
			frappe
				.xcall("trebelge.closed.set_closed", { doctype: listview.doctype, names, closed: closed ? 1 : 0 })
				.then((result) => {
					if (result.queued) {
						frappe.show_alert({ message: __("{0} belge arka planda işleniyor; bitince bildirilir.", [result.queued]), indicator: "blue" });
						return;
					}
					const lines = [__("{0} belge değişti, {1} belge zaten öyleydi.", [result.changed.length, result.unchanged.length])];
					Object.entries(result.failed).forEach(([name, error]) => lines.push(`${frappe.utils.escape_html(name)}: ${frappe.utils.escape_html(error)}`));
					frappe.msgprint({ title: __("e-Belge"), message: lines.join("<br>"), indicator: Object.keys(result.failed).length ? "orange" : "green" });
					listview.refresh();
				})
		);
	};

	settings.onload = function (listview) {
		if (onload) onload.apply(this, arguments);
		if (!frappe.model.can_write(listview.doctype)) return;
		listview.page.add_actions_menu_item(__("e-Belge Gönderimine Kapat"), () => set_closed(listview, true), false);
		listview.page.add_actions_menu_item(__("e-Belge Gönderimine Aç"), () => set_closed(listview, false), false);
	};
});
