// Extends ERPNext's Item list settings (loaded before this file).
// Adds an "Item Search" filter that searches by item code, item name and
// description, the same way the Sales Order item field does.
(() => {
	const settings = (frappe.listview_settings["Item"] = frappe.listview_settings["Item"] || {});
	const base_refresh = settings.refresh;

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

	// Place the filter right after the "Variant Of" filter
	settings.refresh = function (listview) {
		if (base_refresh) base_refresh.apply(this, arguments);

		const fields = listview.page.fields_dict || {};
		const search = fields.item_code && fields.item_code.$wrapper;
		const variant = fields.variant_of && fields.variant_of.$wrapper;
		if (search && variant && !variant.next().is(search)) {
			search.insertAfter(variant);
		}
	};
})();
