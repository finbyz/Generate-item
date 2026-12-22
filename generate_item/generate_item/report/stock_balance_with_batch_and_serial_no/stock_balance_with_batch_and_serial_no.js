// Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors and contributors
// Copied from erpnext/stock/report/stock_balance/stock_balance.js (version-16, commit 76df2a3f07).
// Batch/Serial: adds Batch No, Serial No, Group By, Branch, Sales Order, Customer and Only Batch and Serial Items filters.
// For license information, please see license.txt

frappe.query_reports["Stock Balance with Batch and Serial No"] = {
	filters: [
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			width: "80",
			options: "Company",
			default: frappe.defaults.get_default("company"),
		},
		{
			fieldname: "from_date",
			label: __("From Date"),
			fieldtype: "Date",
			width: "80",
			reqd: 1,
			default: frappe.datetime.add_months(frappe.datetime.get_today(), -1),
		},
		{
			fieldname: "to_date",
			label: __("To Date"),
			fieldtype: "Date",
			width: "80",
			reqd: 1,
			default: frappe.datetime.get_today(),
		},
		{
			fieldname: "item_group",
			label: __("Item Group"),
			fieldtype: "Link",
			width: "80",
			options: "Item Group",
		},
		{
			fieldname: "item_code",
			label: __("Items"),
			fieldtype: "MultiSelectList",
			width: "80",
			options: "Item",
			get_data: async function (txt) {
				let item_group = frappe.query_report.get_filter_value("item_group");

				let filters = {
					...(item_group && { item_group }),
					is_stock_item: 1,
				};

				let { message: data } = await frappe.call({
					method: "erpnext.controllers.queries.item_query",
					args: {
						doctype: "Item",
						txt: txt,
						searchfield: "name",
						start: 0,
						page_len: 10,
						filters: filters,
						as_dict: 1,
					},
				});

				data = data.map(({ name, ...rest }) => {
					return {
						value: name,
						description: Object.values(rest),
					};
				});

				return data || [];
			},
		},
		{
			fieldname: "warehouse",
			label: __("Warehouses"),
			fieldtype: "MultiSelectList",
			width: "80",
			options: "Warehouse",
			get_data: (txt) => {
				let warehouse_type = frappe.query_report.get_filter_value("warehouse_type");
				let company = frappe.query_report.get_filter_value("company");

				let filters = {
					...(warehouse_type && { warehouse_type }),
					...(company && { company }),
				};

				return frappe.db.get_link_options("Warehouse", txt, filters);
			},
		},
		{
			fieldname: "warehouse_type",
			label: __("Warehouse Type"),
			fieldtype: "Link",
			width: "80",
			options: "Warehouse Type",
		},
		// Batch/Serial: filters
		{
			fieldname: "batch_no",
			label: __("Batch No"),
			fieldtype: "Link",
			width: "80",
			options: "Batch",
			get_query: function () {
				let items = frappe.query_report.get_filter_value("item_code") || [];
				return items.length ? { filters: { item: ["in", items] } } : {};
			},
		},
		{
			fieldname: "serial_no",
			label: __("Serial No"),
			fieldtype: "Link",
			width: "80",
			options: "Serial No",
			get_query: function () {
				let items = frappe.query_report.get_filter_value("item_code") || [];
				return items.length ? { filters: { item_code: ["in", items] } } : {};
			},
		},
		{
			fieldname: "group_by",
			label: __("Group By"),
			fieldtype: "Select",
			width: "80",
			options: "Batch\nBatch and Serial No",
			default: "Batch",
		},
		{
			fieldname: "branch",
			label: __("Branch"),
			fieldtype: "Link",
			width: "80",
			options: "Branch",
		},
		{
			fieldname: "sales_order",
			label: __("Sales Order"),
			fieldtype: "Link",
			width: "80",
			options: "Sales Order",
			get_query: function () {
				let customer = frappe.query_report.get_filter_value("customer");
				return { filters: { docstatus: 1, ...(customer && { customer }) } };
			},
		},
		{
			fieldname: "customer",
			label: __("Customer"),
			fieldtype: "Link",
			width: "80",
			options: "Customer",
		},
		{
			fieldname: "only_lot_items",
			label: __("Only Batch and Serial Items"),
			fieldtype: "Check",
			default: 1,
		},
		{
			fieldname: "valuation_field_type",
			label: __("Valuation Field Type"),
			fieldtype: "Select",
			width: "80",
			options: "Currency\nFloat",
			default: "Currency",
		},
		{
			fieldname: "include_uom",
			label: __("Include UOM"),
			fieldtype: "Link",
			options: "UOM",
		},
		{
			fieldname: "show_alt_uom_balance",
			label: __("Show Alternate UOM Balance"),
			fieldtype: "Check",
			default: 0,
		},
		{
			fieldname: "show_variant_attributes",
			label: __("Show Variant Attributes"),
			fieldtype: "Check",
		},
		{
			fieldname: "show_stock_ageing_data",
			label: __("Show Stock Ageing Data"),
			fieldtype: "Check",
		},
		{
			fieldname: "ignore_closing_balance",
			label: __("Ignore Closing Balance"),
			fieldtype: "Check",
			default: 0,
		},
		{
			fieldname: "include_zero_stock_items",
			label: __("Include Zero Stock Items"),
			fieldtype: "Check",
			default: 1,
		},
		{
			fieldname: "show_dimension_wise_stock",
			label: __("Show Dimension Wise Stock"),
			fieldtype: "Check",
			default: 0,
		},
	],

	formatter: function (value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);

		if (column.fieldname == "out_qty" && data && data.out_qty > 0) {
			value = "<span style='color:red'>" + value + "</span>";
		} else if (column.fieldname == "in_qty" && data && data.in_qty > 0) {
			value = "<span style='color:green'>" + value + "</span>";
		}

		// Batch/Serial: expired batches in red, batches older than 180 days in orange,
		// and stock that its Sales Order is still waiting for in blue
		if (!data || data.is_total_row) {
			return value;
		}

		let to_date = frappe.query_report.get_filter_value("to_date");
		if (column.fieldname == "expiry_date" && data.expiry_date && data.expiry_date < to_date) {
			value = "<span style='color:var(--red-600);font-weight:600'>" + value + "</span>";
		} else if (column.fieldname == "batch_age" && data.batch_age > 180 && data.bal_qty > 0) {
			value = "<span style='color:var(--orange-600);font-weight:600'>" + value + "</span>";
		} else if (column.fieldname == "so_pending_qty" && data.so_pending_qty > 0) {
			value = "<span style='color:var(--blue-600);font-weight:600'>" + value + "</span>";
		}

		return value;
	},

	onload: function (report) {
		report.page.add_inner_button(__("View Stock Ledger"), function () {
			var filters = report.get_values();
			frappe.set_route("query-report", "Stock Ledger", filters);
		});
	},
};

erpnext.utils.add_inventory_dimensions("Stock Balance with Batch and Serial No", 15);
