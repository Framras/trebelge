// Copyright (c) 2026, Framras AS-Izmir and contributors
// For license information, please see license.txt

// Tree view of UBL-TR documents: /desk/ubl-tr-node/view/tree
// Each document is a top-level node; aggregates (cac) open, basic elements (cbc) are leaves
// showing "prefix:Element = value", with their attributes (currencyID, schemeID, ...) beside them.
frappe.treeview_settings["UBL TR Node"] = {
	breadcrumb: "Trebelge",
	title: __("UBL-TR Belge Ağacı"),
	root_label: "UBL-TR",
	get_tree_root: false,
	get_tree_nodes: "trebelge.ubl_tree.get_children",
	disable_add_node: true,
	// Frappe's own label adds the node's name, the long ETTN, after every element.
	get_label: (node) => frappe.utils.escape_html(node.title || node.label),
	filters: [
		{
			fieldname: "document_uuid",
			fieldtype: "Data",
			label: __("Belge UUID"),
		},
	],
	// Frappe's default menu offers "Rebuild Tree": trebelge.ubl_tree numbers the nodes, not NestedSet.
	do_not_setup_menu: true,
	onload(treeview) {
		treeview.page.add_menu_item(__("Print"), () => treeview.print_tree());
		if (frappe.user.has_role("System Manager")) {
			treeview.page.add_menu_item(__("Örnek Temel Faturayı Yükle"), () => load_sample("TemelFaturaOrnegi.xml"));
			treeview.page.add_menu_item(__("Örnek e-İrsaliyeyi Yükle"), () => load_sample("IDIS_Irsaliye.xml"));
		}
		// Without a root to fetch, Frappe draws no tree until a filter changes.
		treeview.make_tree();
	},
	onrender(node) {
		const attributes = node.data && node.data.attributes;
		if (attributes) {
			$(`<span class="text-muted small" style="margin-left: 12px;"></span>`)
				.text(attributes)
				.insertBefore(node.$ul);
		}
	},
};

function load_sample(sample) {
	frappe.call({
		method: "trebelge.ubl_tree.load_sample",
		args: { sample },
		freeze: true,
		callback: (r) => {
			frappe.show_alert({ message: __("{0} düğüm yüklendi", [r.message.nodes]), indicator: "green" });
			frappe.views.trees["UBL TR Node"].make_tree();
		},
	});
}
