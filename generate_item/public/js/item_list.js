// Extends ERPNext's Item list settings (loaded before this file).
// Adds an "Item Search" filter that searches by item code, item name and
// description, the same way the Sales Order item field does.
(() => {
	const settings = (frappe.listview_settings["Item"] = frappe.listview_settings["Item"] || {});

	settings.custom_filter_configs = [
		{
			fieldtype: "Link",
			fieldname: "item_code",
			label: __("Item Search"),
			options: "Item",
			condition: "=",
			is_filter: 1,
			get_query: () => ({
				query: "erpnext.controllers.queries.item_query",
			}),
		},
	];
	// Frappe places custom filters right after ID, before Item Name.
})();
