// Copyright (c) 2026, Framras AS-Izmir and Contributors
// See license.txt

// "Yazdır" in the e-Belge menu of a document with a signed e-Belge (trebelge.signed_print): the
// signed PDF opens in the browser's print dialog, printed on the user's machine.
["Sales Invoice", "Delivery Note", "Purchase Invoice", "Stock Entry"].forEach((doctype) => {
	frappe.ui.form.on(doctype, {
		refresh(frm) {
			if (frm.doc.docstatus !== 1) return;
			frappe.xcall("trebelge.signed_print.has_signed", { doctype, name: frm.doc.name }).then((signed) => {
				if (signed) frm.add_custom_button(__("Yazdır"), () => trebelge_print_signed(doctype, frm.doc.name), __("e-Belge"));
			});
		},
	});
});

function trebelge_print_signed(doctype, name) {
	const url = `/api/method/trebelge.signed_print.signed_pdf?${new URLSearchParams({ doctype, name })}`;
	const frame = document.createElement("iframe");
	frame.style.display = "none";
	frame.src = url;
	frame.onload = () => {
		try {
			frame.contentWindow.focus();
			frame.contentWindow.print();
		} catch (e) {
			// A browser that will not print a PDF from a frame: open it, the user prints from there.
			window.open(url);
		}
		setTimeout(() => frame.remove(), 60000);
	};
	document.body.appendChild(frame);
}
