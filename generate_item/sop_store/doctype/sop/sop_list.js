// Copyright (c) 2026, Finbyz and contributors
// For license information, please see license.txt

frappe.listview_settings["SOP"] = {
	onload(listview) {
		if (!frappe.model.can_write("SOP")) {
			// Frappe offers Edit, Assign and Tags to readers too, although the server refuses the edit
			listview.toggle_actions_menu_button = () => {};
		}
		frappe.call({
			method: "generate_item.sop_store.browser.is_browser_allowed",
			type: "GET",
			callback({ message: allowed }) {
				if (allowed) return;
				listview.$frappe_list.hide();
				listview.page.clear_actions();
				$(`<div class="text-muted text-center p-5"></div>`)
					.text(
						__(
							"This browser is not authorised to open SOPs. Please use Chrome, Edge, Safari or Firefox."
						)
					)
					.insertAfter(listview.$frappe_list);
			},
		});
	},
};
