// Copyright (c) 2026, Framras AS-Izmir and Contributors
// See license.txt

// "Entegratör Ayarları": the settings of the integrator each company has chosen on e-Belge Ayarları
// (trebelge.integrators.integrator_settings). With one company it goes straight to that record;
// coming Back from that record shows the list instead, so Back never loops.
frappe.pages["entegrator-ayarlari"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Entegratör Ayarları"), single_column: true });
	page.set_secondary_action(__("e-Belge Ayarları"), () => frappe.set_route("List", "TR GIB eBelge Company Settings"));
	wrapper.trebelge_body = $('<div class="frappe-card p-4"></div>').appendTo(page.main);
};

frappe.pages["entegrator-ayarlari"].on_page_show = function (wrapper) {
	const history = frappe.route_history || [];
	const previous = history.length > 1 ? history[history.length - 2] : [];
	frappe.xcall("trebelge.integrators.integrator_settings").then((rows) => {
		const usable = rows.filter((row) => row.doctype);
		const back = usable.length === 1 && previous[0] === "Form" && previous[1] === usable[0].doctype;
		if (usable.length === 1 && !back) {
			open_settings(usable[0]);
			return;
		}
		render(wrapper.trebelge_body, rows);
	});
};

function open_settings(row) {
	if (row.exists) {
		frappe.set_route("Form", row.doctype, row.company);
	} else {
		frappe.new_doc(row.doctype, { company: row.company });
	}
}

function render($body, rows) {
	const esc = frappe.utils.escape_html;
	if (!rows.length) {
		$body.html(`<p class="text-muted">${esc(__("Hiçbir şirkette entegratör seçilmemiş. Entegratörü e-Belge Ayarlarında seçin."))}</p>`);
		return;
	}
	$body.html(`<table class="table table-bordered"><thead><tr>
		<th>${esc(__("Şirket"))}</th><th>${esc(__("Entegratör"))}</th><th></th></tr></thead><tbody></tbody></table>`);
	const $rows = $body.find("tbody");
	rows.forEach((row) => {
		const $tr = $(`<tr><td>${esc(row.company)}</td><td>${esc(row.integrator)}</td><td></td></tr>`).appendTo($rows);
		if (!row.doctype) {
			$tr.find("td:last").text(__("Bu entegratörün ayar sayfası yok."));
			return;
		}
		$(`<button class="btn btn-default btn-xs"></button>`)
			.text(row.exists ? __("Ayarları Aç") : __("Ayarları Oluştur"))
			.on("click", () => open_settings(row))
			.appendTo($tr.find("td:last"));
	});
}
