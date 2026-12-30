// Internal Delivery Note: Target Warehouse comes from the Transit Warehouse of Stock Settings (TASK43285)

frappe.ui.form.on("Delivery Note", {
	onload_post_render(frm) {
		if (frm.is_new()) set_transit_warehouse(frm);
	},

	is_internal_customer(frm) {
		if (frm.doc.is_internal_customer) {
			set_transit_warehouse(frm);
		} else {
			clear_target_warehouse(frm);
		}
	},

	represents_company(frm) {
		set_transit_warehouse(frm);
	},

	set_target_warehouse(frm) {
		// ERPNext sets it from the In-Transit Warehouse of the Company, which may be empty
		if (!frm.doc.set_target_warehouse) set_transit_warehouse(frm);
	},
});

function needs_transit_warehouse(frm) {
	return (
		frm.doc.docstatus === 0 &&
		frm.doc.is_internal_customer &&
		frm.doc.company === frm.doc.represents_company &&
		!frm.doc.is_return &&
		!frm.doc.set_target_warehouse
	);
}

async function set_transit_warehouse(frm) {
	if (!needs_transit_warehouse(frm)) return;

	const { message: warehouse } = await frappe.call(
		"generate_item.utils.internal_transfer.get_transit_warehouse"
	);
	// the customer may have changed meanwhile
	if (warehouse && needs_transit_warehouse(frm)) {
		await frm.set_value("set_target_warehouse", warehouse);
	}
}

function clear_target_warehouse(frm) {
	if (frm.doc.docstatus !== 0) return;

	frm.set_value("set_target_warehouse", null);
	for (const row of [...(frm.doc.items || []), ...(frm.doc.packed_items || [])]) {
		if (row.target_warehouse) {
			frappe.model.set_value(row.doctype, row.name, "target_warehouse", null);
		}
	}
}
