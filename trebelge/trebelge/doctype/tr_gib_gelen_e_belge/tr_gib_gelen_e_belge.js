// Copyright (c) 2026, Framras AS-Izmir and contributors
// For license information, please see license.txt

frappe.ui.form.on("TR GIB Gelen e-Belge", {
	setup(frm) {
		// The templates whose GİB tax codes and rates are the line's; all the company's when none is.
		frm.set_query("item_tax_template", "lines", (doc, cdt, cdn) => ({
			query: "trebelge.incoming_taxes.template_query",
			filters: { company: doc.company, ubl_line: locals[cdt][cdn].ubl_line },
		}));
		// The earlier documents a line can be billed or received against: the supplier's open ones.
		for (const table of ["lines", "despatch_lines"]) {
			frm.set_query("against_name", table, (doc, cdt, cdn) => ({
				filters: {
					supplier: doc.supplier,
					company: doc.company,
					docstatus: 1,
					status: ["not in", ["Closed", "On Hold", "Completed", "Return Issued"]],
				},
			}));
		}
	},
	refresh(frm) {
		for (const table of ["lines", "despatch_lines", "receipt_lines"]) {
			const grid = frm.fields_dict[table].grid;
			grid.cannot_add_rows = true;
			grid.cannot_delete_rows = true;
			grid.refresh();
		}
		if (frm.is_new()) return;
		show_answer_deadline(frm);
		// Answered outside ERPNext (the integrator's portal)? Ask the integrator it came by.
		if (["Yanıt Bekliyor", "Süre Doldu"].includes(frm.doc.answer_state) && frm.perm[0]?.write) {
			frm.add_custom_button(
				__("Yanıtı Entegratörden Sorgula"),
				() =>
					frappe.xcall("trebelge.answer_check.check_answer", { name: frm.doc.name }).then((message) => {
						frappe.msgprint({ message, title: __("e-Belge Yanıtı"), indicator: "blue" });
						frm.reload_doc();
					}),
				__("Yanıt")
			);
		}

		frm.add_custom_button(__("Görüntüle (PDF)"), () => {
			const query = new URLSearchParams({ name: frm.doc.name }).toString();
			window.open(frappe.urllib.get_full_url(`/api/method/trebelge.received.view?${query}`));
		});

		if (frm.doc.document_type === "İrsaliye Yanıtı") return;
		const is_return = ["IADE", "TEVKIFATIADE"].includes(frm.doc.invoice_type_code);
		if (!frm.doc.supplier && frm.doc.sender_vkn && !is_return && frappe.model.can_create("Supplier")) {
			// No supplier has the sender's tax number: the standard form opens filled in from the
			// document; once it is saved, the document is connected to it (trebelge.received).
			frm.add_custom_button(__("Tedarikçi Oluştur"), () =>
				frappe.xcall("trebelge.received.new_supplier_values", { name: frm.doc.name }).then(open_new_supplier)
			).addClass("btn-primary");
		}
		if (frm.doc.document_type === "e-Fatura" && frm.doc.ubl_invoice && !is_return && frm.perm[0]?.write) {
			frm.add_custom_button(__("Kurulumu Kontrol Et"), () =>
				frappe.xcall("trebelge.received.check_setup", { name: frm.doc.name }).then((found) => {
					frappe.show_alert({
						message: found ? __("Kurulumda eksikler var.") : __("Kurulum tamam."),
						indicator: found ? "orange" : "green",
					});
					frm.reload_doc();
				})
			);
		}
		const open_to_match = frm.doc.document_type === "e-İrsaliye" ? !frm.doc.purchase_receipt : !frm.doc.purchase_invoice && !is_return;
		if (frm.doc.supplier && open_to_match && frm.perm[0]?.write) {
			frm.add_custom_button(__("Önceki Belgelerle Eşleştir"), () => {
				if (frm.is_dirty()) {
					frappe.msgprint(__("Önce satırlardaki değişiklikleri kaydedin."));
					return;
				}
				frappe.xcall("trebelge.received.match_earlier_documents", { name: frm.doc.name }).then((linked) => {
					frappe.show_alert({
						message: linked
							? __("{0} satır önceki belgelerle eşleşti.", [linked])
							: __("Eşleşen açık sipariş ya da alış irsaliyesi satırı bulunamadı."),
						indicator: linked ? "green" : "orange",
					});
					frm.reload_doc();
				});
			});
		}
		if (frm.doc.document_type === "e-İrsaliye") {
			despatch_buttons(frm);
			return;
		}
		show_supplier_iban(frm);
		if (is_return && frm.doc.sales_invoice) {
			frm.add_custom_button(__("Satış İadesi: {0}", [frm.doc.sales_invoice]), () =>
				frappe.set_route("Form", "Sales Invoice", frm.doc.sales_invoice)
			);
		} else if (is_return && frm.doc.ubl_invoice && frappe.model.can_create("Sales Invoice")) {
			frm.add_custom_button(__("Satış İadesi Oluştur"), () =>
				frappe
					.xcall("trebelge.received.make_sales_return", { name: frm.doc.name })
					.then((name) => frappe.set_route("Form", "Sales Invoice", name))
			);
		} else if (frm.doc.purchase_invoice) {
			frm.add_custom_button(__("Alış Faturası: {0}", [frm.doc.purchase_invoice]), () =>
				frappe.set_route("Form", "Purchase Invoice", frm.doc.purchase_invoice)
			);
		} else if (!is_return && frm.doc.supplier && frm.doc.ubl_invoice && frappe.model.can_create("Purchase Invoice")) {
			frm.add_custom_button(__("Alış Faturası Oluştur"), () => {
				if (frm.is_dirty()) {
					frappe.msgprint(__("Önce satırlardaki değişiklikleri kaydedin."));
					return;
				}
				// A commercial invoice not accepted: the user decides whether to book it (trebelge.answers).
				frappe.xcall("trebelge.answers.decision_for_received", { name: frm.doc.name }).then((question) => {
					const make = () =>
						frappe
							.xcall("trebelge.received.make_purchase_invoice", { name: frm.doc.name })
							.then((name) => frappe.set_route("Form", "Purchase Invoice", name));
					if (!question) return make();
					ask_booking_decision(question, () =>
						frappe.xcall("trebelge.answers.record_decision", { record: question.record }).then(make)
					);
				});
			});
		}

		const answerable =
			frm.doc.profile_id === "TICARIFATURA" && ["Alındı", "Okunamadı"].includes(frm.doc.status) && frm.perm[0]?.write;
		if (!answerable) return;
		const send = (answer, description) =>
			frappe.xcall("trebelge.received.answer_invoice", { name: frm.doc.name, answer, description }).then(() => {
				frappe.show_alert({ message: __("Yanıt entegratöre gönderiliyor."), indicator: "blue" });
				frm.reload_doc();
			});
		frm.add_custom_button(
			__("Kabul Et"),
			() => frappe.confirm(__("{0} faturasını kabul etmek istiyor musunuz?", [frm.doc.invoice_number]), () => send("KABUL")),
			__("Yanıt")
		);
		frm.add_custom_button(
			__("Reddet"),
			() =>
				frappe.prompt(
					{ fieldname: "description", fieldtype: "Small Text", label: __("Red Gerekçesi"), reqd: 1 },
					({ description }) => send("RED", description),
					__("{0} faturasını reddet", [frm.doc.invoice_number]),
					__("Reddet")
				),
			__("Yanıt")
		);
	},
});

// The answer deadline at the top: time left, or that it passed (trebelge.answers).
function show_answer_deadline(frm) {
	const { answer_state: state, answer_deadline: deadline } = frm.doc;
	if (!state || !deadline) return;
	const when = frappe.datetime.str_to_user(deadline);
	if (state === "Yanıtlandı") return;
	if (state === "Süre Doldu" || frappe.datetime.str_to_obj(deadline) < new Date()) {
		const note =
			frm.doc.document_type === "e-Fatura"
				? __("Türk Ticaret Kanunu 21/2 gereği fatura kabul edilmiş sayılır; sistem üzerinden yanıt verilemez.")
				: __("Sistem üzerinden yanıt verilemez.");
		frm.set_intro(__("Yanıt süresi {0} tarihinde doldu. {1}", [when, note]), "red");
		return;
	}
	const hours = Math.floor((frappe.datetime.str_to_obj(deadline) - new Date()) / 36e5);
	const left = hours >= 24 ? __("{0} gün {1} saat kaldı", [Math.floor(hours / 24), hours % 24]) : __("{0} saat kaldı", [hours]);
	frm.set_intro(__("Yanıt için son: {0} ({1}).", [when, left]), hours < 48 ? "orange" : "blue");
}

// Booking a commercial invoice that is not accepted: the facts, and the user's choice.
function ask_booking_decision(question, proceed) {
	frappe.confirm(
		`${frappe.utils.escape_html(question.message)}<br><br>${__(
			"Faturayı yine de kaydetmek istiyor musunuz? Kararınız ve bu durum faturaya ve e-belge kaydına yorum olarak yazılır."
		)}`,
		proceed,
		null,
		__("Devam Et"),
		__("Vazgeç")
	);
}

function despatch_buttons(frm) {
	if (frm.doc.purchase_receipt) {
		frm.add_custom_button(__("Alış İrsaliyesi: {0}", [frm.doc.purchase_receipt]), () =>
			frappe.set_route("Form", "Purchase Receipt", frm.doc.purchase_receipt)
		);
	} else if (frm.doc.supplier && frm.doc.ubl_despatch && frappe.model.can_create("Purchase Receipt")) {
		frm.add_custom_button(__("Alış İrsaliyesi Oluştur"), () => make_purchase_receipt(frm));
	}
	if (frm.doc.status !== "Alındı" || !frm.perm[0]?.write || !(frm.doc.despatch_lines || []).length) return;
	frm.add_custom_button(__("Yanıtı Gönder"), () => {
		if (frm.is_dirty()) {
			frappe.msgprint(__("Önce satırlardaki değişiklikleri kaydedin."));
			return;
		}
		frappe.confirm(
			__("{0} irsaliyesine satırlardaki miktarlarla yanıt gönderilsin mi? Gönderilen yanıt geri alınamaz.", [
				frm.doc.invoice_number,
			]),
			() =>
				frappe.xcall("trebelge.received.send_receipt_advice", { name: frm.doc.name }).then(() => {
					frappe.show_alert({ message: __("Yanıt entegratöre gönderiliyor."), indicator: "blue" });
					frm.reload_doc();
				})
		);
	});
}

function make_purchase_receipt(frm) {
	if (frm.is_dirty()) {
		frappe.msgprint(__("Önce satırlardaki değişiklikleri kaydedin."));
		return;
	}
	const create = (rejected_warehouse) =>
		frappe
			.xcall("trebelge.received.make_purchase_receipt", { name: frm.doc.name, rejected_warehouse })
			.then((name) => frappe.set_route("Form", "Purchase Receipt", name));
	if (!(frm.doc.despatch_lines || []).some((line) => line.rejected_qty > 0)) {
		create();
		return;
	}
	frappe.prompt(
		{
			fieldname: "rejected_warehouse",
			fieldtype: "Link",
			options: "Warehouse",
			label: __("Red Deposu"),
			reqd: 1,
			get_query: () => ({ filters: { company: frm.doc.company, is_group: 0 } }),
		},
		({ rejected_warehouse }) => create(rejected_warehouse),
		__("Reddedilen miktarlar"),
		__("Oluştur")
	);
}

// The IBAN the e-Fatura asks to be paid into; one the supplier has no Bank Account for is offered as
// a new Bank Account, filled in, for the user to complete (bank) and save.
function show_supplier_iban(frm) {
	if (!frm.doc.ubl_invoice) return;
	frappe.xcall("trebelge.received.supplier_iban", { name: frm.doc.name }).then(({ ibans }) => {
		for (const { iban, bank_account } of ibans) {
			const shown = frappe.utils.escape_html(iban);
			if (bank_account) {
				frm.dashboard.add_comment(
					__("e-Faturadaki IBAN {0}: tedarikçinin {1} banka hesabında kayıtlı.", [shown, frappe.utils.escape_html(bank_account)]),
					"blue",
					true
				);
				continue;
			}
			frm.dashboard.add_comment(__("e-Faturadaki IBAN {0} tedarikçinin banka hesaplarında yok.", [shown]), "yellow", true);
			if (frm.doc.supplier && frappe.model.can_create("Bank Account")) {
				frm.add_custom_button(__("IBAN'ı Tedarikçiye Ekle: {0}", [shown]), () =>
					frappe.new_doc("Bank Account", {
						account_name: `${frm.doc.supplier} ${iban.slice(-4)}`,
						party_type: "Supplier",
						party: frm.doc.supplier,
						iban,
					})
				);
			}
		}
	});
}

function open_new_supplier({ written_tax_office, ...values }) {
	frappe.model.with_doctype("Supplier", () => {
		const supplier = Object.assign(frappe.model.get_new_doc("Supplier"), values);
		frappe.route_hooks.after_load = (frm) => {
			// Scripts that derive fields from the name (e.g. for numbering) run as if it was typed.
			frm.trigger("supplier_name");
			if (written_tax_office) {
				frappe.msgprint(
					__("Belgedeki vergi dairesi bulunamadı: {0}. Vergi Dairesi alanından seçin.", [
						frappe.utils.escape_html(written_tax_office),
					])
				);
			}
		};
		frappe.set_route("Form", "Supplier", supplier.name);
	});
}

// A rejected e-Belge whose ERPNext document could not be cancelled (trebelge.rejections): try again
// once what stood in the way (a payment, a return) is removed.
frappe.ui.form.on("TR GIB Gelen e-Belge", {
	refresh(frm) {
		if (!["İptal Edilemedi", "Taslak"].includes(frm.doc.rejection_action)) return;
		frm.add_custom_button(__("İptal Etmeyi Yeniden Dene"), () =>
			frappe
				.xcall("trebelge.rejections.retry", { doctype: frm.doctype, name: frm.doc.name })
				.then((message) => {
					frappe.show_alert({ message, indicator: frm.doc.rejection_action === "İptal Edildi" ? "green" : "orange" }, 10);
					frm.reload_doc();
				})
		);
	},
});
