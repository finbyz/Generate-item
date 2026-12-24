// Copyright (c) 2026, Finbyz and contributors
// For license information, please see license.txt

frappe.ui.form.on("SOP File", {
	setup(frm) {
		// The server enforces both too. See sop_store/file.py.
		frm.set_df_property("file", "options", {
			restrictions: { allowed_file_types: [".pdf"] },
			allow_toggle_private: false,
			disable_file_browser: true,
		});
	},
});
