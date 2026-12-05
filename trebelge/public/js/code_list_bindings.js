// GİB code lists: offer only the ERPNext doctypes the list binds (trebelge.bindings.BOUND).
(() => {
	const BOUND = {
		"UBL TR Unitcodes": ["UOM"],
		"UBL TR Paymentmeanscode": ["Mode of Payment"],
		"UBL TR TaxExemptionReasonCode": ["Item Tax Template"],
		"UBL TR Withholdingtaxcode": ["Item Tax Template"],
	};
	for (const [doctype, allowed] of Object.entries(BOUND)) {
		frappe.ui.form.on(doctype, {
			setup(frm) {
				frm.set_query("reference_doctype", "erpnext_records", () => ({ filters: { name: ["in", allowed] } }));
			},
		});
	}
})();
