// Stock Entry: set the naming series from the selected Branch.
//   Sanand    -> MSES.fiscal.#####
//   Rabale    -> MSER.fiscal.#####
//   Nandikoor -> MSEN.fiscal.#####
// Only applies to new, draft documents. Other branches keep the series as selected.

(function () {
	const BRANCH_SERIES_MAP = {
		"Sanand": "MSES.fiscal.#####",
		"Rabale": "MSER.fiscal.#####",
		"Nandikoor": "MSEN.fiscal.#####",
	};

	function set_stock_entry_series_from_branch(frm) {
		if (!frm.is_new() || frm.doc.docstatus !== 0) return;

		const series = BRANCH_SERIES_MAP[frm.doc.branch];
		if (series && frm.doc.naming_series !== series) {
			frm.set_value("naming_series", series);
		}
	}

	frappe.ui.form.on("Stock Entry", {
		onload: function (frm) {
			set_stock_entry_series_from_branch(frm);
		},
		refresh: function (frm) {
			set_stock_entry_series_from_branch(frm);
		},
		branch: function (frm) {
			set_stock_entry_series_from_branch(frm);
		},
	});
})();
