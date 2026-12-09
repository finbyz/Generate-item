// Copyright (c) 2026, Finbyz and contributors
// For license information, please see license.txt

function resolve_period_dates(preset) {
	const today = frappe.datetime.get_today();
	const todayDate = frappe.datetime.str_to_obj(today);

	const fmt = (d) => frappe.datetime.obj_to_str(d);
	const add = (d, n) => { const x = new Date(d); x.setDate(x.getDate() + n); return x; };
	const subMonths = (d, n) => { const x = new Date(d); x.setMonth(x.getMonth() - n); return x; };
	const dow = todayDate.getDay();
	const daysToMon = (dow === 0 ? -6 : 1 - dow);

	switch (preset) {
		case "Today":
			return { from_date: today, to_date: today };
		case "This Week": {
			const mon = add(todayDate, daysToMon);
			return { from_date: fmt(mon), to_date: today };
		}
		case "Last Week": {
			const lastMon = add(todayDate, daysToMon - 7);
			const lastSun = add(lastMon, 6);
			return { from_date: fmt(lastMon), to_date: fmt(lastSun) };
		}
		case "This Month": {
			const first = new Date(todayDate.getFullYear(), todayDate.getMonth(), 1);
			return { from_date: fmt(first), to_date: today };
		}
		case "Last Month": {
			const first = new Date(todayDate.getFullYear(), todayDate.getMonth() - 1, 1);
			const last = new Date(todayDate.getFullYear(), todayDate.getMonth(), 0);
			return { from_date: fmt(first), to_date: fmt(last) };
		}
		case "This Quarter": {
			const start = subMonths(todayDate, 3);
			return { from_date: fmt(start), to_date: today };
		}
		case "Last Quarter": {
			const thisQStart = subMonths(todayDate, 3);
			const lastQEnd = add(thisQStart, -1);
			const lastQStart = subMonths(thisQStart, 3);
			return { from_date: fmt(lastQStart), to_date: fmt(lastQEnd) };
		}
		case "This Year": {
			const first = new Date(todayDate.getFullYear(), 0, 1);
			return { from_date: fmt(first), to_date: today };
		}
		case "Last Year": {
			const first = new Date(todayDate.getFullYear() - 1, 0, 1);
			const last = new Date(todayDate.getFullYear() - 1, 11, 31);
			return { from_date: fmt(first), to_date: fmt(last) };
		}
		default:
			return null;
	}
}

const BOM_TAT_STATUSES = [
	"Pending Creation",
	"On Hold",
	"Draft",
	"Approved",
	"Modification Pending",
	"Modification Completed",
];

const BOM_TAT_STATUS_COLORS = {
	"Pending Creation": "orange",
	"On Hold": "red",
	Draft: "orange",
	Approved: "green",
	"Modification Pending": "red",
	"Modification Completed": "green",
};

function bom_tat_date_change(field) {
	let period = frappe.query_report.get_filter_value("period");
	let from_date = frappe.query_report.get_filter_value("from_date");
	let to_date = frappe.query_report.get_filter_value("to_date");
	if (!from_date && !to_date) {
		if (period === "Custom") frappe.query_report.set_filter_value("period", "");
	} else if (period && period !== "Custom") {
		let expected = resolve_period_dates(period);
		let value = field === "from_date" ? from_date : to_date;
		if (expected && expected[field] !== value) {
			frappe.query_report.set_filter_value("period", "Custom");
		}
	} else if (!period && (from_date || to_date)) {
		frappe.query_report.set_filter_value("period", "Custom");
	}
	frappe.query_report.refresh();
}

frappe.query_reports["BOM Release TAT"] = {
	filters: [
		{
			fieldname: "view",
			label: __("View"),
			fieldtype: "Select",
			options: ["Batch Summary", "Modification History"],
			default: "Batch Summary",
			reqd: 1,
			on_change: () => frappe.query_report.refresh(),
		},
		{
			fieldname: "period",
			label: __("Period"),
			fieldtype: "Select",
			options: [
				"",
				"Today",
				"This Week",
				"Last Week",
				"This Month",
				"Last Month",
				"This Quarter",
				"Last Quarter",
				"This Year",
				"Last Year",
				"Custom",
			],
			default: "",
			description: __("Batch Summary: SO approval date. Modification History: receipt date."),
			on_change: function () {
				let period = frappe.query_report.get_filter_value("period");
				if (period && period !== "Custom") {
					let dates = resolve_period_dates(period);
					if (dates) {
						frappe.query_report.set_filter_value("from_date", dates.from_date);
						frappe.query_report.set_filter_value("to_date", dates.to_date);
					}
				} else if (!period) {
					frappe.query_report.set_filter_value("from_date", "");
					frappe.query_report.set_filter_value("to_date", "");
				}
				frappe.query_report.refresh();
			},
		},
		{
			fieldname: "from_date",
			label: __("From Date"),
			fieldtype: "Date",
			width: "100",
			on_change: () => bom_tat_date_change("from_date"),
		},
		{
			fieldname: "to_date",
			label: __("To Date"),
			fieldtype: "Date",
			width: "100",
			on_change: () => bom_tat_date_change("to_date"),
		},
		{
			fieldname: "sales_order",
			label: __("Sales Order"),
			fieldtype: "Link",
			options: "Sales Order",
			on_change: () => frappe.query_report.refresh(),
		},
		{
			fieldname: "batch",
			label: __("Batch"),
			fieldtype: "Link",
			options: "Batch",
			on_change: () => frappe.query_report.refresh(),
		},
		{
			fieldname: "item",
			label: __("Item Code"),
			fieldtype: "Link",
			options: "Item",
			on_change: () => frappe.query_report.refresh(),
		},
		{
			fieldname: "bom",
			label: __("BOM"),
			fieldtype: "Link",
			options: "BOM",
			on_change: () => frappe.query_report.refresh(),
		},
		{
			fieldname: "branch",
			label: __("Branch"),
			fieldtype: "Link",
			options: "Branch",
			on_change: () => frappe.query_report.refresh(),
		},
		{
			fieldname: "bom_status",
			label: __("BOM Status"),
			fieldtype: "Select",
			options: ["", "Not Created", "Draft", "Approved"],
			on_change: () => frappe.query_report.refresh(),
		},
		{
			fieldname: "modification_status",
			label: __("Modification Status"),
			fieldtype: "Select",
			options: ["", "No Modification", "Pending", "Completed", "Not Recorded"],
			on_change: () => frappe.query_report.refresh(),
		},
		{
			fieldname: "hold_status",
			label: __("Hold Status"),
			fieldtype: "Select",
			options: ["", "On Hold", "Released", "Never Held"],
			on_change: () => frappe.query_report.refresh(),
		},
		{
			fieldname: "current_status",
			label: __("Current Status"),
			fieldtype: "MultiSelectList",
			default: ["Pending Creation", "Draft"],
			description: __("Default: Pending Creation and Draft. Choose All to see every status."),
			get_data: () =>
				["All", ...BOM_TAT_STATUSES].map((status) => ({ value: status, label: __(status), description: "" })),
			on_change: () => frappe.query_report.refresh(),
		},
	],

	onload: function (report) {
		const me = frappe.query_reports["BOM Release TAT"];

		// A MultiSelectList does not apply an array default, so set it once when the report opens,
		// unless the user came with their own filters or a specific batch / order / BOM.
		const params = new URLSearchParams(location.search);
		const own = ["current_status", "batch", "sales_order", "bom"].some((k) => params.get(k));
		const current = report.get_filter_value("current_status");
		if (!own && !(current && current.length)) {
			report.set_filter_value("current_status", ["Pending Creation", "Draft"]);
		}
		report.$report.off("click.bom_release_tat").on("click.bom_release_tat", ".dt-cell", function () {
			const col_idx = parseInt($(this).attr("data-col-index"), 10);
			const row_idx = parseInt($(this).attr("data-row-index"), 10);
			const col = report.datatable ? report.datatable.getColumn(col_idx) : null;
			const row_data = (report.data || [])[row_idx];
			if (col && col.fieldname === "modification_count" && row_data && row_data.batch) {
				me._open_timeline(row_data.batch);
			}
		});
	},

	_open_timeline: function (batch) {
		const dialog = new frappe.ui.Dialog({
			title: __("Batch Timeline: {0}", [batch]),
			size: "large",
			fields: [{ fieldname: "timeline", fieldtype: "HTML" }],
		});
		const $wrapper = dialog.fields_dict.timeline.$wrapper;
		$wrapper.html(`<div class="text-muted">${__("Loading timeline…")}</div>`);
		dialog.show();
		frappe.call({
			method: "generate_item.generate_item.report.bom_release_tat.bom_release_tat.get_batch_timeline",
			args: { batch },
			callback: function (r) {
				const rows = r.message || [];
				if (!rows.length) {
					$wrapper.html(`<div class="text-muted">${__("No timeline entries found.")}</div>`);
					return;
				}
				const esc = (v) => frappe.utils.escape_html(v || "");
				const body = rows
					.map(
						(row) => `
					<tr>
						<td>${esc(row.event_date ? frappe.datetime.str_to_user(row.event_date) : __("Pending"))}</td>
						<td>${esc(row.event_type)}</td>
						<td>${esc(row.reference)}</td>
						<td>${esc(row.detail)}</td>
					</tr>`
					)
					.join("");
				$wrapper.html(`
					<div class="table-responsive">
						<table class="table table-bordered">
							<thead><tr>
								<th>${__("Date/Time")}</th><th>${__("Event")}</th>
								<th>${__("Reference")}</th><th>${__("Detail")}</th>
							</tr></thead>
							<tbody>${body}</tbody>
						</table>
					</div>
				`);
			},
			error: function () {
				$wrapper.html(`<div class="text-danger">${__("Could not load batch timeline.")}</div>`);
			},
		});
	},

	formatter: function (value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (!data) return value;

		const raw = data[column.fieldname];
		if (typeof raw === "string" && raw.endsWith(" (running)")) {
			return `<span style="color:var(--orange-600);font-weight:600">${value}</span>`;
		}
		if (column.fieldname === "current_status" || (column.fieldname === "status" && data.cycle_number)) {
			const color =
				BOM_TAT_STATUS_COLORS[raw] || { Pending: "red", Completed: "green" }[raw] || "gray";
			return `<span class="indicator-pill ${color}">${value}</span>`;
		}
		if (column.fieldname === "modification_count" && data.batch) {
			return `<a title="${__("Open batch timeline")}" style="cursor:pointer">${value}</a>`;
		}
		return value;
	},
};
