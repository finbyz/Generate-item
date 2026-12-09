// Copyright (c) 2026, Finbyz and contributors
// For license information, please see license.txt

// PT 08-Dec-2026: Pending Pattern Set Transfer, draft transfers only, with aging.
frappe.query_reports["Pending Pattern Set Transfer"] = {
	filters: [
		{
			fieldname: "view",
			label: __("View"),
			fieldtype: "Select",
			options: "Transfer Wise\nPO Wise\nSupplier Wise",
			default: "Transfer Wise",
		},
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
			default: frappe.defaults.get_user_default("Company"),
		},
		{
			// Branch comes from the Purchase Order of the transfer. Transfers without a PO have no
			// branch, so they are hidden when a branch is selected and shown when it is empty.
			fieldname: "branch",
			label: __("Branch"),
			fieldtype: "Link",
			options: "Branch",
		},
		{ fieldname: "from_date", label: __("Created From"), fieldtype: "Date" },
		{ fieldname: "to_date", label: __("Created To"), fieldtype: "Date" },
		{
			fieldname: "transfer_type",
			label: __("Transfer Type"),
			fieldtype: "Select",
			options: "\nCompany to Supplier\nSupplier to Supplier\nSupplier to Company",
		},
		{ fieldname: "source_supplier", label: __("From Supplier"), fieldtype: "Link", options: "Supplier" },
		{ fieldname: "target_supplier", label: __("To Supplier"), fieldtype: "Link", options: "Supplier" },
		{ fieldname: "pattern_set", label: __("Pattern Set"), fieldtype: "Link", options: "Pattern Set" },
		{
			fieldname: "purchase_order",
			label: __("Purchase Order"),
			fieldtype: "Link",
			options: "Purchase Order",
			// Submitted and cancelled POs: drafts on a cancelled PO must be found too (to delete them).
			get_query: () => ({ filters: { docstatus: ["!=", 0] } }),
		},
		{
			// Checked: only transfers that have no Purchase Order. Unchecked: all transfers.
			fieldname: "without_purchase_order",
			label: __("Without Purchase Order"),
			fieldtype: "Check",
		},
		{ fieldname: "owner", label: __("Created By"), fieldtype: "Link", options: "User" },
		{
			fieldname: "aging",
			label: __("Aging"),
			fieldtype: "Select",
			options: "\n0-7 Days\n8-15 Days\n16-30 Days\n30+ Days",
		},
		{ fieldname: "needs_attention", label: __("Only Need Attention"), fieldtype: "Check" },
	],

	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (!data) return value;
		// Same pill as Gate Pass Register: up to 7 days fine, 8-30 days amber, above 30 days red.
		if (column.fieldname === "aging_days") {
			const days = parseInt(data.aging_days) || 0;
			let color = "#155724", bg = "#d4edda";
			if (days > 30) { color = "#721c24"; bg = "#f8d7da"; }
			else if (days > 7) { color = "#856404"; bg = "#fff3cd"; }
			return `<span style="background:${bg};color:${color};font-weight:600;
				padding:2px 9px;border-radius:12px;font-size:11px;">${days}d</span>`;
		}
		if (column.fieldname === "action") {
			if (!data.action) return value;
			const ok = data.action === __("Ready to submit");
			return `<span class="indicator-pill ${ok ? "blue" : "orange"}">${value}</span>`;
		}
		// PO Due In: below 0 the PO date has passed (casting late), 0-7 days chase now.
		if (column.fieldname === "days_to_required" && data.days_to_required != null) {
			const d = parseInt(data.days_to_required);
			let color = "#155724", bg = "#d4edda", text = __("in {0}d", [d]);
			if (d < 0) { color = "#721c24"; bg = "#f8d7da"; text = __("{0}d late", [-d]); }
			else if (d <= 7) { color = "#856404"; bg = "#fff3cd"; text = d === 0 ? __("today") : text; }
			return `<span style="background:${bg};color:${color};font-weight:600;
				padding:2px 9px;border-radius:12px;font-size:11px;">${text}</span>`;
		}
		return value;
	},
};
