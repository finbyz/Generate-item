frappe.ui.form.on('Purchase Invoice Item', {
    item_code: function (frm, cdt, cdn) {
		let row = locals[cdt][cdn];

		// Item Tax Template
		 if (row.item_code) {
            frappe.db.get_doc("Item", row.item_code)
                .then(item => {

                    if (item.taxes && item.taxes.length > 0) {

                        // Get first Item Tax Template
                        let tax_template = item.taxes[0].item_tax_template;

                        // Set in Purchase Invoice Item
                        frappe.model.set_value(cdt, cdn, "item_tax_template", tax_template);
                    }
                });
        }
	}
	
});

// =============================================
// Purchase Invoice: set Series, Billing Address and Shipping Address from Branch
// (same idea as the Sales Order branch scripts). Runs automatically when the
// Branch changes, and when a new Purchase Invoice is opened with a Branch set.
//   Sanand    -> PIES.fiscal.#####, Steelstrong-Sanand
//   Rabale    -> PIER.fiscal.#####, Steelstrong-Rabale
//   Nandikoor -> PIEN.fiscal.#####, Steelstrong-Nandikoor
// Series is set on new documents only. Addresses are set on drafts only.
// =============================================
const PI_BRANCH_CONFIG = {
	"Sanand": { series: "PIES.fiscal.#####", address: "Steelstrong-Sanand" },
	"Rabale": { series: "PIER.fiscal.#####", address: "Steelstrong-Rabale" },
	"Nandikoor": { series: "PIEN.fiscal.#####", address: "Steelstrong-Nandikoor" },
};

function set_pi_series_and_address_from_branch(frm) {
	if (frm.doc.docstatus !== 0) return;

	const config = PI_BRANCH_CONFIG[frm.doc.branch];
	if (!config) return;

	if (frm.is_new() && frm.doc.naming_series !== config.series) {
		frm.set_value("naming_series", config.series);
	}
	if (frm.doc.billing_address !== config.address) {
		frm.set_value("billing_address", config.address);
	}
	if (frm.doc.shipping_address !== config.address) {
		frm.set_value("shipping_address", config.address);
	}
}

frappe.ui.form.on("Purchase Invoice", {
	branch: function (frm) {
		set_pi_series_and_address_from_branch(frm);
	},
	onload: function (frm) {
		if (frm.is_new()) set_pi_series_and_address_from_branch(frm);
	},
	refresh: function (frm) {
		if (frm.is_new()) set_pi_series_and_address_from_branch(frm);
	},
});
