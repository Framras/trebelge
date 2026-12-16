// Copyright (c) 2026, Framras AS-Izmir and contributors
// For license information, please see license.txt

// "Ağaç Görünümü" on an e-Belge record: its attached XML as a tree, read when asked for and not stored.
(() => {
	// Frappe's tree, its nodes taken from the document fetched once instead of a call per node.
	const tree_class = () =>
		class extends frappe.ui.Tree {
			get_nodes(value) {
				return Promise.resolve(this.document_nodes.filter((node) => node.parent === value));
			}
		};

	function show_tree(nodes) {
		const root = nodes[0];
		const dialog = new frappe.ui.Dialog({ title: root.title, size: "extra-large" });
		new (tree_class())({
			parent: dialog.$body,
			document_nodes: nodes,
			args: {}, // read by Frappe's tree for every node
			label: root.value,
			expandable: true,
			row_style: true,
			get_label: (node) => frappe.utils.escape_html(node.is_root ? root.title : node.title),
			on_render(node) {
				if (!node.data?.attributes) return;
				$(`<span class="text-muted small" style="margin-left: 12px;"></span>`)
					.text(node.data.attributes)
					.insertBefore(node.$ul);
			},
		});
		dialog.show();
	}

	// Each form loads this file again; one handler per DocType.
	if (frappe.trebelge_tree_view) return;
	frappe.trebelge_tree_view = true;
	[
		"TR GIB Gelen e-Belge",
		"TR GIB Giden e-Belge",
		"UBL TR Invoice",
		"UBL TR Despatch Advice",
		"UBL TR Receipt Advice",
		"UBL TR Credit Note",
		"UBL TR Application Response",
	].forEach((doctype) =>
		frappe.ui.form.on(doctype, {
			refresh(frm) {
				const files = frm.is_new() ? [] : frm.attachments.get_attachments();
				if (!files.some((file) => (file.file_name || "").toLowerCase().endsWith(".xml"))) return;
				frm.add_custom_button(__("Ağaç Görünümü"), () =>
					frappe
						.xcall("trebelge.ubl_tree.document_tree", { doctype: frm.doctype, name: frm.doc.name })
						.then(show_tree)
				);
			},
		})
	);
})();
