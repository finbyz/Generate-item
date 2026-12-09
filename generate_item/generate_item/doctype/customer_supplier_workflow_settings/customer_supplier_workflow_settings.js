// Copyright (c) 2026, Finbyz and contributors
// For license information, please see license.txt

frappe.ui.form.on("Customer Supplier Workflow Settings", {
	refresh(frm) {
		frm.trigger("toggle_old_customer_flow");
	},
	reenable_old_customer_approval(frm) {
		frm.trigger("toggle_old_customer_flow");
	},
	toggle_old_customer_flow(frm) {
		// While retired, the old Customer settings below have no effect.
		const retired = !frm.doc.reenable_old_customer_approval;
		frm.set_df_property("enable_customer_approval", "read_only", retired ? 1 : 0);
	},
});
