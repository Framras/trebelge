// Copyright (c) 2019, Framras AS-Izmir and contributors
// For license information, please see license.txt

frappe.ui.form.on("TR GIB eBelge Company Settings", {
	setup(frm) {
		frm.set_query("template", "series", (doc, cdt, cdn) => ({
			filters: { document_type: locals[cdt][cdn].document_type, docstatus: 1 },
		}));
		frappe.realtime.on("trebelge_company_details", (data) => {
			if (data.settings === frm.doc.name) show_company_details(data);
		});
		frappe.realtime.on("trebelge_sender_aliases", (data) => {
			if (data.settings !== frm.doc.name) return;
			frappe.msgprint({ title: __("Gönderici Etiketleri"), message: data.messages.map(frappe.utils.escape_html).join("<br>") });
			frm.reload_doc();
		});
	},
	onload(frm) {
		// The integrators come from the installed apps' hooks (trebelge.integrators).
		// Stored is the id (e.g. "izibiz"); shown is the label (e.g. "İzibiz").
		frappe.xcall("trebelge.integrators.integrator_options").then((options) => {
			const known = options.some((o) => o.value === frm.doc.integrator);
			const current = frm.doc.integrator && !known ? [{ value: frm.doc.integrator, label: frm.doc.integrator }] : [];
			frm.set_df_property("integrator", "options", [{ value: "", label: "" }, ...options, ...current]);
		});
	},
	refresh(frm) {
		if (!frm.is_new() && frm.doc.company) {
			frm.add_custom_button(__("GİB Listesinde Firmamız"), () =>
				frappe
					.xcall("trebelge.aliases.company_details", { settings: frm.doc.name })
					.then((message) => frappe.show_alert({ message, indicator: "blue" }))
			);
			if (frm.doc.server_signing) {
				frm.add_custom_button(__("Sunucu İmzasını Dene"), () =>
					frappe
						.xcall("trebelge.signing.test_server_signature", { settings: frm.doc.name })
						.then((d) => show_signature_test(d))
				);
			}
			frm.add_custom_button(__("Gönderici Etiketlerini Doldur"), () =>
				frappe
					.xcall("trebelge.sender_aliases.fill_sender_aliases", { settings: frm.doc.name })
					.then((message) => frappe.show_alert({ message, indicator: "blue" }))
			);
			if (frm.doc.integrator) {
				frm.add_custom_button(__("Gelen e-Belgeleri Yeniden Al"), () => refetch_dialog(frm));
				frm.add_custom_button(__("Red Durumlarını Sorgula"), () => rejection_dialog(frm));
			}
		}
	},
	initiate_ebelge_parties: function (frm) {
		frappe
			.xcall("trebelge.api.check_all_ebelge_parties", { settings: frm.doc.name })
			.then((message) => frappe.show_alert({ message: message, indicator: "blue" }));
	},
});

function show_company_details(data) {
	const esc = frappe.utils.escape_html;
	const when = (value) => (value ? esc(frappe.datetime.str_to_user(value.replace("T", " "))) : "");
	let html;
	if (!data.details) {
		html = `<p>${esc(__("{0} ({1}) GİB listesinde bulunamadı.", [data.company, data.tax_id]))}</p>`;
	} else {
		const d = data.details;
		const rows = d.mailboxes
			.map(
				(m) => `<tr class="${m.active ? "" : "text-muted"}">
					<td>${esc(m.document_type || "")}</td><td>${esc(m.alias || "")}</td>
					<td>${when(m.creation_time)}</td><td>${when(m.deletion_time)}</td>
					<td>${m.active ? __("Aktif") : __("Kapalı")}</td></tr>`
			)
			.join("");
		html = `<table class="table table-bordered table-sm">
				<tr><th>${__("VKN / TCKN")}</th><td>${esc(d.identifier || "")}</td></tr>
				<tr><th>${__("Unvan")}</th><td>${esc(d.title || "")}</td></tr>
				<tr><th>${__("Tür")}</th><td>${esc(d.type || "")}</td></tr>
				<tr><th>${__("Hesap Türü")}</th><td>${esc(d.account_type || "")}</td></tr>
				<tr><th>${__("İlk Kayıt")}</th><td>${when(d.first_creation_time)}</td></tr>
			</table>
			<table class="table table-bordered table-sm">
				<thead><tr><th>${__("Belge")}</th><th>${__("Posta Kutusu")}</th><th>${__("Açılış")}</th>
				<th>${__("Kapanış")}</th><th>${__("Durum")}</th></tr></thead><tbody>${rows}</tbody>
			</table>`;
	}
	if (data.list_date) {
		html += `<p class="text-muted small">${esc(__("GİB listesi tarihi: {0}", [data.list_date]))}</p>`;
	}
	new frappe.ui.Dialog({ title: __("GİB Listesinde Firmamız"), size: "large", fields: [{ fieldtype: "HTML", options: html }] }).show();
}

function show_signature_test(d) {
	const esc = frappe.utils.escape_html;
	const row = (label, value) => `<tr><th>${label}</th><td>${esc(value || "")}</td></tr>`;
	frappe.msgprint({
		title: __("Sunucu İmzası"),
		indicator: d.matches_company ? "green" : "orange",
		message: `<p>${
			d.matches_company
				? __("Test belgesi imzalandı ve doğrulandı; sertifika şirketin vergi numarasını taşıyor.")
				: __("Test belgesi imzalandı ve doğrulandı, ancak sertifikadaki vergi numarası şirketinkiyle aynı değil.")
		}</p><table class="table table-bordered table-sm">
			${row(__("Sertifika"), d.subject)}${row(__("VKN / TCKN"), d.tax_id)}${row(__("Yayıncı"), d.issuer)}
			${row(__("Seri No"), d.serial_number)}${row(__("Geçerlilik"), `${d.valid_from} – ${d.valid_until}`)}
		</table>`,
	});
}

// "Gelen e-Belgeleri Yeniden Al" (trebelge.incoming_refetch): the integrator lists the received
// e-Fatura or e-İrsaliye again from a date; those the system does not hold are stored.
function refetch_dialog(frm) {
	frappe.xcall("trebelge.incoming_refetch.document_types", { settings: frm.doc.name }).then((types) => {
		if (!types.length) {
			frappe.msgprint(__("Seçilen entegratör gelen belgeleri yeniden alamıyor."));
			return;
		}
		const dialog = new frappe.ui.Dialog({
			title: __("Gelen e-Belgeleri Yeniden Al"),
			fields: [
				{
					fieldname: "help",
					fieldtype: "HTML",
					options: `<p class="text-muted">${__(
						"Entegratör, seçilen tarihten bugüne gelen belgeleri yeniden listeler; sistemde olmayanlar eklenir, olanlar değişmez."
					)}</p>`,
				},
				{ fieldname: "document_type", fieldtype: "Select", label: __("e-Belge Türü"), reqd: 1, options: types.join("\n"), default: types[0] },
				{
					fieldname: "start_date",
					fieldtype: "Date",
					label: __("Başlangıç Tarihi"),
					reqd: 1,
					default: frappe.datetime.add_days(frappe.datetime.get_today(), -7),
				},
			],
			primary_action_label: __("Yeniden Al"),
			primary_action: (values) =>
				frappe.xcall("trebelge.incoming_refetch.refetch", { settings: frm.doc.name, ...values }).then((message) => {
					dialog.hide();
					frappe.show_alert({ message, indicator: "blue" }, 10);
				}),
		});
		dialog.show();
	});
}

// "Red Durumlarını Sorgula" (trebelge.rejection_query): every commercial e-Fatura since a date, sent
// and received, is asked about at the integrator; the invoices of the rejected ones are cancelled.
function rejection_dialog(frm) {
	const dialog = new frappe.ui.Dialog({
		title: __("Red Durumlarını Sorgula"),
		fields: [
			{
				fieldname: "help",
				fieldtype: "HTML",
				options: `<p class="text-muted">${__(
					"Seçilen tarihten bugüne gönderilen ve gelen ticari e-Faturaların red durumu entegratörden sorgulanır. Reddedilen her faturanın ERPNext faturası (Satış, Alış veya Satış İadesi) iptal edilir; iptal edilemeyenler belgelerine yorum olarak yazılır ve bildirilir."
				)}</p>`,
			},
			{
				fieldname: "start_date",
				fieldtype: "Date",
				label: __("Başlangıç Tarihi"),
				reqd: 1,
				default: frappe.datetime.add_months(frappe.datetime.get_today(), -1),
			},
		],
		primary_action_label: __("Sorgula"),
		primary_action: (values) =>
			frappe.confirm(
				__("{0} tarihinden bu yana reddedilmiş faturalar iptal edilecek. Devam edilsin mi?", [
					frappe.datetime.str_to_user(values.start_date),
				]),
				() =>
					frappe.xcall("trebelge.rejection_query.query", { settings: frm.doc.name, ...values }).then((message) => {
						dialog.hide();
						frappe.show_alert({ message, indicator: "blue" }, 10);
					})
			),
	});
	dialog.show();
}
