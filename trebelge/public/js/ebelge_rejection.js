// Copyright (c) 2026, Framras AS-Izmir and Contributors
// See license.txt

// A rejected e-Belge whose ERPNext document could not be cancelled, or is a draft (trebelge.rejections):
// a red note on the document, with a link to its e-Belge record.
["Sales Invoice", "Purchase Invoice", "Purchase Receipt", "Delivery Note", "Stock Entry"].forEach((doctype) => {
	frappe.ui.form.on(doctype, {
		refresh(frm) {
			(frm.doc.__onload?.ebelge_rejection || []).forEach((row) => {
				const link = `<a href="/app/${frappe.router.slug(row.doctype)}/${encodeURIComponent(row.name)}">${frappe.utils.escape_html(row.name)}</a>`;
				frm.dashboard.add_comment(
					`${__("e-Belgesi reddedildi; {0}.", [__(row.action)])} ${frappe.utils.escape_html(row.note || "")} (${link})`,
					"red",
					true
				);
			});
		},
	});
});
