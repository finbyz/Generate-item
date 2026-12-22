# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: GNU General Public License v3. See license.txt
#
# Stock Balance with Batch and Serial No
# Copied from erpnext/stock/report/stock_balance/stock_balance.py (ERPNext version-16, commit 76df2a3f07)
# and extended to show the balance per batch, and optionally per serial no. Changes from the core
# report are marked with "Batch/Serial:" comments. Compare against that commit when ERPNext updates.


import json
from operator import itemgetter
from typing import Any, TypedDict

import frappe
from frappe import _
from frappe.query_builder import Tuple
from frappe.query_builder.functions import Coalesce, Count
from frappe.utils import add_days, cint, date_diff, flt, getdate
from frappe.utils.nestedset import get_descendants_of
from pypika import Order
from pypika.analytics import RowNumber

import erpnext
from erpnext.accounts.report.utils import validate_date_range
from erpnext.stock.doctype.inventory_dimension.inventory_dimension import get_inventory_dimensions
from erpnext.stock.doctype.stock_closing_entry.stock_closing_entry import StockClosing
from erpnext.stock.doctype.warehouse.warehouse import apply_warehouse_filter
from erpnext.stock.report.stock_ageing.stock_ageing import (
	FIFOSlots,
	get_average_age,
	normalize_fifo_queue,
)
from erpnext.stock.utils import add_additional_uom_columns
from erpnext.stock.valuation_adjustment import AdjustmentNetting


class StockBalanceFilter(TypedDict):
	company: str | None
	from_date: str
	to_date: str
	item_group: str | None
	item: list[str] | None
	warehouse: list[str] | None
	warehouse_type: str | None
	include_uom: str | None  # include extra info in converted UOM
	show_stock_ageing_data: bool
	show_variant_attributes: bool
	show_alt_uom_balance: bool
	# Batch/Serial: extra filters
	batch_no: str | None
	serial_no: str | None
	group_by: str | None  # "Batch" or "Batch and Serial No"


SLEntry = dict[str, Any]

# Batch/Serial: row fields that hold text, which filter_items_with_no_transactions must not round
LOT_FIELDS = (
	"batch_no",
	"serial_no",
	"serial_nos",
	"manufacturing_date",
	"expiry_date",
	"is_lot_row",
	"_serial_qty",
	"batch_age",
)


def execute(filters: StockBalanceFilter | None = None):
	validate_date_range(filters)

	return StockBalanceReport(filters).run()


# Batch/Serial: the core snapshot variant (execute_snapshot_report) is left out; this report always
# reads the Stock Ledger Entries.


class StockBalanceReport:
	def __init__(self, filters: StockBalanceFilter | None) -> None:
		self.filters = filters
		self.from_date = getdate(filters.get("from_date"))
		self.to_date = getdate(filters.get("to_date"))

		self.start_from = None
		self.data = []
		self.columns = []
		self.sle_entries: list[SLEntry] = []
		self.item_warehouse_balances = {}
		self.latest_valuation_rates = {}
		# Batch/Serial: one row per serial no too, instead of a list of serial nos on the batch row
		self.group_by_serial = filters.get("group_by") == "Batch and Serial No"
		self.set_company_currency()

	def set_company_currency(self) -> None:
		if self.filters.get("company"):
			self.company_currency = erpnext.get_company_currency(self.filters.get("company"))
		else:
			self.company_currency = frappe.db.get_single_value("Global Defaults", "default_currency")

	def run(self):
		self.float_precision = cint(frappe.db.get_default("float_precision")) or 3

		self.item_warehouse_map = frappe._dict({})
		self.inventory_dimensions = self.get_inventory_dimension_fields()
		self.prepare_opening_stock()
		self.prepare_sle_query()
		self.prepare_item_warehouse_map_for_current_period()
		self.set_pool_rate_on_dimension_rows()
		self.set_lot_details()  # Batch/Serial
		self.prepare_new_data()
		self.add_client_details()  # Batch/Serial

		if not self.columns:
			self.columns = self.get_columns()

		self.add_additional_uom_columns()
		self.add_alt_uom_columns()

		# Batch/Serial: summary cards above the table
		return self.columns, self.data, None, None, self.get_report_summary()

	# Batch/Serial: SteelStrong details. A batch is made for a Sales Order line (custom_batch_no on
	# Sales Order Item, or the Batch's reference), warehouses belong to a branch, and Item Location
	# holds where an item sits in a warehouse.
	def add_client_details(self) -> None:
		if self.filters.get("only_lot_items"):
			# by the item's settings, so stock of a serial item from before it had serial nos stays
			lot_items = set()
			for chunk in create_chunks(list({row.item_code for row in self.data})):
				lot_items.update(
					frappe.get_all(
						"Item",
						filters={"name": ("in", chunk)},
						or_filters={"has_batch_no": 1, "has_serial_no": 1},
						pluck="name",
					)
				)
			self.data = [row for row in self.data if row.item_code in lot_items]

		branches = dict(frappe.get_all("Warehouse", fields=["name", "branch"], as_list=True))
		for row in self.data:
			row.branch = branches.get(row.warehouse) or ""

		if branch := self.filters.get("branch"):
			self.data = [row for row in self.data if row.branch == branch]

		locations = get_item_locations({row.item_code for row in self.data})
		for row in self.data:
			row.location = find_location(locations, row.item_code, row.warehouse, row.branch)

		orders = self.get_sales_order_details({row.batch_no for row in self.data if row.get("batch_no")})
		pending_shown = set()
		for row in self.data:
			if not (order := orders.get(row.get("batch_no"))):
				continue

			row.update({key: value for key, value in order.items() if key != "pending_qty"})
			# what is left to deliver belongs to the batch, so it is shown once per batch
			if row.batch_no not in pending_shown:
				row.so_pending_qty = order.pending_qty
				pending_shown.add(row.batch_no)

		if sales_order := self.filters.get("sales_order"):
			self.data = [row for row in self.data if row.get("sales_order") == sales_order]

		if customer := self.filters.get("customer"):
			self.data = [row for row in self.data if row.get("customer") == customer]

		if self.group_by_serial:
			self.add_serial_register_details()

		self.data.sort(
			key=lambda row: (
				row.item_code or "",
				row.warehouse or "",
				row.get("batch_no") or "",
				row.get("serial_no") or "",
			)
		)

	def get_sales_order_details(self, batch_nos: set) -> dict:
		if not batch_nos:
			return {}

		orders = {}
		soi = frappe.qb.DocType("Sales Order Item")
		so = frappe.qb.DocType("Sales Order")
		for chunk in create_chunks(list(batch_nos)):
			lines = (
				frappe.qb.from_(soi)
				.inner_join(so)
				.on(so.name == soi.parent)
				.select(
					soi.custom_batch_no.as_("batch_no"),
					so.name.as_("sales_order"),
					so.customer,
					so.customer_name,
					so.status.as_("so_status"),
					soi.delivery_date.as_("so_delivery_date"),
					soi.stock_qty,
					(soi.delivered_qty * soi.conversion_factor).as_("delivered_stock_qty"),
				)
				.where((so.docstatus == 1) & soi.custom_batch_no.isin(chunk))
			).run(as_dict=True)

			for line in lines:
				order = orders.get(line.batch_no)
				if not order:
					order = orders[line.batch_no] = frappe._dict(
						sales_order=line.sales_order,
						customer=line.customer,
						customer_name=line.customer_name,
						so_status=line.so_status,
						so_delivery_date=line.so_delivery_date,
						pending_qty=0.0,
					)
				order.pending_qty += max(flt(line.stock_qty) - flt(line.delivered_stock_qty), 0.0)

		# batches whose Sales Order line has no custom_batch_no, but which name it as reference
		missing = {
			batch.reference_name: name
			for name, batch in self.batch_details.items()
			if name in batch_nos
			and name not in orders
			and batch.reference_doctype == "Sales Order"
			and batch.reference_name
		}
		if missing:
			for order in frappe.get_all(
				"Sales Order",
				filters={"name": ("in", list(missing)), "docstatus": 1},
				fields=["name", "customer", "customer_name", "status", "delivery_date"],
			):
				orders[missing[order.name]] = frappe._dict(
					sales_order=order.name,
					customer=order.customer,
					customer_name=order.customer_name,
					so_status=order.status,
					so_delivery_date=order.delivery_date,
					pending_qty=None,
				)

		return orders

	def add_serial_register_details(self) -> None:
		"""Mfg type and warranty of each serial no, from the Serial Number register."""
		serial_nos = {row.serial_no for row in self.data if row.get("serial_no")}
		register = {}
		for chunk in create_chunks(list(serial_nos)):
			for entry in frappe.get_all(
				"Serial Number",
				filters={"serial_number": ("in", chunk), "docstatus": ("<", 2)},
				fields=["serial_number", "mfg_type", "warranty_expiry_date"],
			):
				register[entry.serial_number] = entry

		for row in self.data:
			if entry := register.get(row.get("serial_no")):
				row.mfg_type = entry.mfg_type
				row.warranty_expiry_date = entry.warranty_expiry_date

	def get_report_summary(self) -> list:
		# a batch or serial no is in stock when its own total is, whatever rows it is spread over
		batch_qty, serial_qty = {}, {}
		for row in self.data:
			if row.get("batch_no"):
				batch_qty[row.batch_no] = batch_qty.get(row.batch_no, 0.0) + flt(row.bal_qty)
			if row.get("serial_no"):
				serial_qty[row.serial_no] = serial_qty.get(row.serial_no, 0.0) + flt(row.bal_qty)
			for serial_no in split_serial_nos(row.get("serial_nos")):
				serial_qty[serial_no] = 1.0

		batches = {batch for batch, qty in batch_qty.items() if flt(qty, self.float_precision) > 0}
		serial_count = sum(1 for qty in serial_qty.values() if flt(qty, self.float_precision) > 0)
		lots = [row for row in self.data if row.get("batch_no") in batches]

		expired = {
			row.batch_no
			for row in lots
			if row.get("expiry_date") and getdate(row.expiry_date) < self.to_date
		}

		summary = [
			{
				"value": sum(flt(row.bal_val) for row in self.data),
				"label": _("Balance Value"),
				"datatype": "Currency",
				"currency": self.company_currency,
				"indicator": "Blue",
			},
			{"value": len(batches), "label": _("Batches in Stock"), "datatype": "Int", "indicator": "Green"},
			{"value": serial_count, "label": _("Serial Nos in Stock"), "datatype": "Int", "indicator": "Green"},
			{
				"value": len({row.sales_order for row in lots if row.get("sales_order")}),
				"label": _("Sales Orders with Stock"),
				"datatype": "Int",
				"indicator": "Blue",
			},
		]
		if expired:
			summary.append(
				{"value": len(expired), "label": _("Expired Batches"), "datatype": "Int", "indicator": "Red"}
			)

		return summary

	def prepare_opening_stock(self) -> None:
		opening_entries = self.get_entries_from_stock_closing_balance()

		for entry in opening_entries:
			key = self.get_group_by_key(entry)

			self.item_warehouse_map[key] = frappe._dict(
				{
					"item_code": entry.item_code,
					"warehouse": entry.warehouse,
					"item_group": entry.item_group,
					"company": entry.company,
					"currency": self.company_currency,
					"stock_uom": entry.stock_uom,
					"item_name": entry.item_name,
					"opening_qty": entry.actual_qty,
					"opening_val": entry.stock_value_difference,
					"in_qty": 0.0,
					"in_val": 0.0,
					"out_qty": 0.0,
					"out_val": 0.0,
					"bal_qty": entry.actual_qty,
					"bal_val": entry.stock_value_difference,
					"val_rate": flt(entry.stock_value_difference / entry.actual_qty)
					if entry.actual_qty
					else 0.0,
				}
			)

	def get_entries_from_stock_closing_balance(self) -> list:
		# The SLE query then starts from the very first entry, so loading the closing balance as
		# opening too would count everything up to the closing date twice.
		if self.filters.get("ignore_closing_balance"):
			return []

		# Dimension-wise rows need the balance of each combination of dimension values, including
		# stock with none. The closing balance keeps only item-warehouse and per-dimension totals,
		# so the SLE query starts from the very first entry instead.
		if self.filters.get("show_dimension_wise_stock"):
			return []

		# Batch/Serial: the closing balance has no reliable row per batch and serial no, so the SLE
		# query always starts from the very first entry, as for dimension-wise rows above.
		return []

		stk_cl_obj = StockClosing(self.filters.company, self.from_date, self.from_date)
		if not stk_cl_obj.last_closing_balance:
			return []

		self.start_from = add_days(stk_cl_obj.last_closing_balance.to_date, 1)

		closing_entry = stk_cl_obj.last_closing_balance.name
		opening_entries = self.get_closing_balance_query(closing_entry).run(as_dict=True)

		# Batch wise rows carry no inventory dimension key either, but they share the item and
		# warehouse group key with the item level row and would overwrite its opening.
		return [d for d in opening_entries if not d.batch_no]

	def get_closing_balance_query(self, stock_closing_entry):
		closing = frappe.qb.DocType("Stock Closing Balance")
		item_table = frappe.qb.DocType("Item")

		query = (
			frappe.qb.from_(closing)
			.inner_join(item_table)
			.on(closing.item_code == item_table.name)
			.select(closing.star)
			.where(closing.stock_closing_entry == stock_closing_entry)
		)

		query = self.apply_closing_dimension_filters(query, closing)
		query = self.apply_warehouse_filters(query, closing)
		return self.apply_items_filters(query, item_table)

	def apply_closing_dimension_filters(self, query, closing):
		dimension_keys = []
		for field in self.inventory_dimensions:
			if values := self.filters.get(field):
				dimension_keys.append(field)
				query = query.where(closing[field].isin(values if isinstance(values, list) else [values]))

		if dimension_keys:
			return query.where(
				closing.inventory_dimension_key == json.dumps(("item_code", "warehouse", *dimension_keys))
			)

		return query.where(closing.inventory_dimension_key.isnull() | (closing.inventory_dimension_key == ""))

	def prepare_sle_query(self):
		sle = frappe.qb.DocType("Stock Ledger Entry")
		item_table = frappe.qb.DocType("Item")
		# Batch/Serial: one result row per Serial and Batch Entry of the entry's bundle, which
		# get_sle_entries folds back into one entry per SLE that carries its lots
		sbe = frappe.qb.DocType("Serial and Batch Entry")

		query = (
			frappe.qb.from_(sle)
			.inner_join(item_table)
			.on(sle.item_code == item_table.name)
			.left_join(sbe)
			.on(sbe.parent == sle.serial_and_batch_bundle)
			.select(
				sle.name.as_("sle_name"),
				item_table.has_batch_no,
				sbe.batch_no.as_("lot_batch_no"),
				sbe.serial_no.as_("lot_serial_no"),
				sbe.qty.as_("lot_qty"),
				sbe.stock_value_difference.as_("lot_value"),
			)
			.select(
				sle.item_code,
				sle.warehouse,
				sle.posting_date,
				sle.actual_qty,
				sle.valuation_rate,
				sle.company,
				sle.voucher_type,
				sle.qty_after_transaction,
				sle.stock_value_difference,
				sle.item_code.as_("name"),
				sle.voucher_no,
				sle.stock_value,
				sle.batch_no,
				sle.serial_no,
				sle.serial_and_batch_bundle,
				sle.has_serial_no,
				sle.voucher_detail_no,
				sle.is_adjustment_entry,
				item_table.item_group,
				item_table.stock_uom,
				item_table.item_name,
			)
			.where((sle.docstatus < 2) & (sle.is_cancelled == 0))
			.orderby(sle.posting_datetime)
			.orderby(sle.creation)
			# Batch/Serial: keep the lot rows of one SLE next to each other
			.orderby(sle.name)
			.orderby(sbe.idx)
		)

		# Batch/Serial: a batch belongs to one item, so read only that item's entries
		if batch_no := self.filters.get("batch_no"):
			if batch_item := frappe.db.get_value("Batch", batch_no, "item"):
				query = query.where(sle.item_code == batch_item)

		if serial_no := self.filters.get("serial_no"):
			if serial_item := frappe.db.get_value("Serial No", serial_no, "item_code"):
				query = query.where(sle.item_code == serial_item)

		query = self.apply_inventory_dimensions_filters(query, sle)
		query = self.apply_warehouse_filters(query, sle)
		query = self.apply_items_filters(query, item_table)
		query = self.apply_date_filters(query, sle)

		if self.filters.get("company"):
			query = query.where(sle.company == self.filters.get("company"))

		self.sle_query = query

	def prepare_item_warehouse_map_for_current_period(self):
		self.opening_vouchers = self.get_opening_vouchers()

		if self.filters.get("show_stock_ageing_data"):
			self.sle_entries = self.sle_query.run(as_dict=True)

		self.prepare_stock_reco_voucher_wise_count()

		# HACK: This is required to avoid causing db query in flt
		_system_settings = frappe.get_cached_doc("System Settings")
		# Batch/Serial: by_lot=True so an Adjustment Entry is netted per batch and serial no
		self.adjustment_netting = AdjustmentNetting(by_lot=True)
		track_rates = self.shows_whole_pools
		with frappe.db.unbuffered_cursor():
			if not self.filters.get("show_stock_ageing_data"):
				self.sle_entries = self.sle_query.run(as_dict=True, as_iterator=True)

			# Batch/Serial: fold the lot rows back into one entry per SLE, net Adjustment Entries
			# by lot, then split every entry into one entry per batch / serial no
			entries = self.adjustment_netting.net_by_lot(fold_lot_rows(self.sle_entries))
			for sle_entry in entries:
				for entry in self.split_into_lots(sle_entry):
					group_by_key = self.get_group_by_key(entry)
					if group_by_key not in self.item_warehouse_map:
						self.initialize_data(group_by_key, entry)

					self.prepare_item_warehouse_map(entry, group_by_key)
					self.track_serial_nos(entry, group_by_key)
				if track_rates:
					self.latest_valuation_rates[sle_entry.item_code, sle_entry.warehouse] = (
						sle_entry.valuation_rate
					)

		self.item_warehouse_map = filter_items_with_no_transactions(
			self.item_warehouse_map, self.float_precision, self.inventory_dimensions
		)

	def set_pool_rate_on_dimension_rows(self):
		if not (self.filters.get("show_dimension_wise_stock") or self.has_dimension_filter):
			return

		items = self.get_pool_valuation_details({row.item_code for row in self.item_warehouse_map.values()})
		rows = [row for row in self.item_warehouse_map.values() if self.is_valued_in_pool(row, items)]
		rates = self.latest_valuation_rates
		rates.update(
			self.get_latest_valuation_rates(
				[row for row in rows if (row.item_code, row.warehouse) not in rates]
			)
		)
		pools = self.get_pool_balances(rows)
		for row in rows:
			row.val_rate = rates.get((row.item_code, row.warehouse), 0.0)
			row.bal_val = row.bal_qty * row.val_rate

		self.add_stranded_pool_values(pools, rates)

	def get_pool_balances(self, rows) -> dict:
		"""Whole item and warehouse balances, read before the rows are revalued."""
		if not self.shows_whole_pools:
			return {}

		pools = {}
		for row in rows:
			key = (row.item_code, row.warehouse)
			if key not in pools:
				balance = self.item_warehouse_balances.get(key, row)
				pools[key] = frappe._dict(row=row, bal_qty=balance.bal_qty, bal_val=balance.bal_val)

		return pools

	def add_stranded_pool_values(self, pools, rates):
		"""Keep pool value its qty does not carry, like a residue at zero qty, on the row without dimensions."""
		for key, pool in pools.items():
			stranded_value = flt(pool.bal_val) - flt(pool.bal_qty) * rates.get(key, 0.0)
			if not flt(stranded_value, self.float_precision):
				continue

			if key not in self.item_warehouse_map:
				self.initialize_data(key, pool.row)

			self.item_warehouse_map[key].bal_val += stranded_value

	@property
	def has_dimension_filter(self) -> bool:
		return any(self.filters.get(field) for field in self.inventory_dimensions)

	@property
	def shows_whole_pools(self) -> bool:
		return bool(self.filters.get("show_dimension_wise_stock")) and not self.has_dimension_filter

	def get_pool_valuation_details(self, item_codes: set) -> dict:
		if not item_codes:
			return {}

		items = frappe.get_all(
			"Item",
			filters={"name": ("in", list(item_codes))},
			fields=[
				"name",
				"has_batch_no",
				"has_serial_no",
				"use_serial_no_wise_valuation",
				"valuation_method",
			],
		)
		return {item.name: item for item in items}

	def is_valued_in_pool(self, row, items: dict) -> bool:
		item = items[row.item_code]
		if item.has_serial_no:
			return not item.use_serial_no_wise_valuation

		if item.has_batch_no:
			valuation_method = item.valuation_method or frappe.get_cached_value(
				"Company", row.company, "valuation_method"
			)
			return valuation_method == "Moving Average" and bool(
				frappe.get_single_value("Stock Settings", "do_not_use_batchwise_valuation")
			)

		return True

	def get_latest_valuation_rates(self, rows) -> dict:
		if not rows:
			return {}

		sle = frappe.qb.DocType("Stock Ledger Entry")
		ranked = (
			frappe.qb.from_(sle)
			.select(
				sle.item_code,
				sle.warehouse,
				sle.valuation_rate,
				RowNumber()
				.over(sle.item_code, sle.warehouse)
				.orderby(sle.posting_datetime, sle.creation, sle.name, order=Order.desc)
				.as_("row_no"),
			)
			.where(
				(sle.is_cancelled == 0)
				& (sle.posting_date <= self.to_date)
				& Tuple(sle.item_code, sle.warehouse).isin({(row.item_code, row.warehouse) for row in rows})
			)
		).as_("ranked")
		entries = (
			frappe.qb.from_(ranked)
			.select(ranked.item_code, ranked.warehouse, ranked.valuation_rate)
			.where(ranked.row_no == 1)
			.run(as_dict=True)
		)
		return {(entry.item_code, entry.warehouse): flt(entry.valuation_rate) for entry in entries}

	def prepare_stock_reco_voucher_wise_count(self):
		self.stock_reco_voucher_wise_count = frappe._dict()

		doctype = frappe.qb.DocType("Stock Ledger Entry")
		item = frappe.qb.DocType("Item")

		query = (
			frappe.qb.from_(doctype)
			.inner_join(item)
			.on(doctype.item_code == item.name)
			.select(doctype.voucher_detail_no, Count(doctype.name).as_("count"))
			.where(
				(doctype.voucher_type == "Stock Reconciliation")
				& (doctype.docstatus < 2)
				& (doctype.is_cancelled == 0)
				& (item.has_serial_no == 1)
			)
			.groupby(doctype.voucher_detail_no)
		)

		if items := self.filters.item_code:
			if isinstance(items, str):
				items = [items]

			query = query.where(item.name.isin(items))

		if self.filters.item_group:
			childrens = []
			childrens.append(self.filters.item_group)
			if item_group_childrens := get_descendants_of(
				"Item Group", self.filters.item_group, ignore_permissions=True
			):
				childrens.extend(item_group_childrens)

			if childrens:
				query = query.where(item.item_group.isin(childrens))

		if warehouses := self.filters.get("warehouse"):
			if isinstance(warehouses, str):
				warehouses = [warehouses]

			childrens = []
			for warehouse in warehouses:
				childrens.append(warehouse)
				if warehouse_childrens := get_descendants_of("Warehouse", warehouse, ignore_permissions=True):
					childrens.extend(warehouse_childrens)

			if childrens:
				query = query.where(doctype.warehouse.isin(childrens))

		voucher_detail_nos = [row.voucher_detail_no for row in query.run(as_dict=True) if row.count == 1]
		if not voucher_detail_nos:
			return

		for sr_item in frappe.get_all(
			"Stock Reconciliation Item",
			filters={"name": ("in", voucher_detail_nos)},
			fields=["name", "current_qty", "qty"],
		):
			if sr_item.qty and sr_item.current_qty:
				self.stock_reco_voucher_wise_count[sr_item.name] = sr_item.current_qty

	def prepare_new_data(self):
		if self.filters.get("show_stock_ageing_data"):
			self.filters["show_warehouse_wise_stock"] = True
			item_wise_fifo_queue = FIFOSlots(self.filters).generate()

		del self.sle_entries

		sre_details = self.get_sre_reserved_qty_details()

		variant_values = {}
		if self.filters.get("show_variant_attributes"):
			variant_values = self.get_variant_values_for()

		reserved_shown = set()  # Batch/Serial
		for _key, report_data in self.item_warehouse_map.items():
			if variant_data := variant_values.get(report_data.item_code):
				report_data.update(variant_data)

			if self.filters.get("show_stock_ageing_data"):
				report_data.update(self.get_row_stock_ageing_data(report_data, item_wise_fifo_queue))

			# Batch/Serial: reservations are per item and warehouse, so they are shown on only one of
			# its batch rows, which keeps the total right
			item_warehouse = (report_data.item_code, report_data.warehouse)
			report_data.update(
				{
					"reserved_stock": sre_details.get(item_warehouse, 0.0)
					if item_warehouse not in reserved_shown
					else 0.0
				}
			)
			reserved_shown.add(item_warehouse)

			if (
				not self.filters.get("include_zero_stock_items")
				and report_data
				and report_data.bal_qty == 0
				and report_data.bal_val == 0
			):
				continue

			self.data.append(report_data)

	def get_sre_reserved_qty_details(self) -> dict:
		from erpnext.stock.doctype.stock_reservation_entry.stock_reservation_entry import (
			get_sre_reserved_qty_for_items_and_warehouses as get_reserved_qty_details,
		)

		item_code_list, warehouse_list = [], []
		for d in self.item_warehouse_map:
			item_code_list.append(d[0])
			warehouse_list.append(d[1])

		return get_reserved_qty_details(item_code_list, warehouse_list)

	def prepare_item_warehouse_map(self, entry, group_by_key):
		qty_dict = self.item_warehouse_map[group_by_key]
		balance = self.get_item_warehouse_balance(entry, qty_dict)
		for field in self.inventory_dimensions:
			qty_dict[field] = entry.get(field)

		if (
			entry.voucher_type == "Stock Reconciliation"
			and self.is_reconciled_balance(entry)
			and (not entry.batch_no or entry.serial_no or entry.serial_and_batch_bundle)
			and len(group_by_key) == 2
		):
			if entry.serial_no and entry.voucher_detail_no in self.stock_reco_voucher_wise_count:
				qty_dict.opening_qty -= self.stock_reco_voucher_wise_count.get(entry.voucher_detail_no, 0)
				qty_dict.bal_qty = 0.0
				balance.bal_qty = 0.0
				qty_diff = flt(entry.actual_qty)
				value_diff = flt(entry.stock_value_difference)
			else:
				qty_diff = flt(entry.qty_after_transaction) - flt(balance.bal_qty)
				value_diff = flt(entry.stock_value) - flt(balance.bal_val)
		else:
			qty_diff = flt(entry.actual_qty)
			value_diff = flt(entry.stock_value_difference)

		if entry.posting_date < self.from_date or entry.voucher_no in self.opening_vouchers.get(
			entry.voucher_type, []
		):
			qty_dict.opening_qty += qty_diff
			qty_dict.opening_val += value_diff

		elif entry.posting_date >= self.from_date and entry.posting_date <= self.to_date:
			if flt(qty_diff, self.float_precision) >= 0:
				qty_dict.in_qty += qty_diff
			else:
				qty_dict.out_qty += abs(qty_diff)

			if flt(value_diff, self.float_precision) >= 0:
				qty_dict.in_val += value_diff
			else:
				qty_dict.out_val += abs(value_diff)

		qty_dict.val_rate = entry.valuation_rate
		qty_dict.bal_qty += qty_diff
		qty_dict.bal_val += value_diff
		self.add_to_item_warehouse_balance(balance, qty_dict, qty_diff, value_diff)

	def is_reconciled_balance(self, entry) -> bool:
		"""A write-off of stranded value moves nothing, so it is a plain delta. An Adjustment Entry
		resets the item and warehouse to the stock its rows hold, so its balance is the new balance."""
		if entry.is_adjustment_entry:
			return self.adjustment_netting.is_adjustment(entry)

		return True

	def get_item_warehouse_balance(self, entry, qty_dict) -> frappe._dict:
		"""Balance of the whole item and warehouse, which a dimension-wise row holds only part of."""
		if not self.filters.get("show_dimension_wise_stock"):
			return qty_dict

		key = (entry.item_code, entry.warehouse)
		if key not in self.item_warehouse_balances:
			opening = self.item_warehouse_map.get(key) or frappe._dict(bal_qty=0.0, bal_val=0.0)
			self.item_warehouse_balances[key] = frappe._dict(bal_qty=opening.bal_qty, bal_val=opening.bal_val)

		return self.item_warehouse_balances[key]

	def add_to_item_warehouse_balance(self, balance, qty_dict, qty_diff, value_diff):
		if balance is not qty_dict:
			balance.bal_qty += qty_diff
			balance.bal_val += value_diff

	def initialize_data(self, group_by_key, entry):
		self.item_warehouse_map[group_by_key] = frappe._dict(
			{
				"item_code": entry.item_code,
				"warehouse": entry.warehouse,
				"item_group": entry.item_group,
				"company": entry.company,
				"currency": self.company_currency,
				"stock_uom": entry.stock_uom,
				"item_name": entry.item_name,
				"opening_qty": 0.0,
				"opening_val": 0.0,
				"in_qty": 0.0,
				"in_val": 0.0,
				"out_qty": 0.0,
				"out_val": 0.0,
				"bal_qty": 0.0,
				"bal_val": 0.0,
				"val_rate": 0.0,
			}
		)

		# Batch/Serial: lot fields of the row
		if is_lot_tracked(entry):
			row = self.item_warehouse_map[group_by_key]
			row.is_lot_row = 1
			row.batch_no = entry.batch_no or ""
			if self.group_by_serial:
				row.serial_no = entry.serial_no or ""
			else:
				row._serial_qty = {}

	# Batch/Serial: split an SLE into one entry per batch / serial no
	def split_into_lots(self, entry):
		if not is_lot_tracked(entry):
			# items without batch or serial nos have no row when a batch or serial no is filtered
			if not (self.filters.get("batch_no") or self.filters.get("serial_no")):
				yield entry
			return

		qty = flt(entry.actual_qty)
		value = flt(entry.stock_value_difference)
		lots = entry.get("_lots") or []

		# An Adjustment Entry that net_by_lot did not split holds the lots of only one of its
		# entries, so its qty is left without a lot rather than put on the wrong one.
		if entry.serial_and_batch_bundle and lots and not self.adjustment_netting.is_adjustment(entry):
			lot_qty = sum(lot.qty for lot in lots)
			lot_value = sum(lot.value for lot in lots)
			# The bundle's own values are kept when they add up to the SLE's value; otherwise
			# (pooled valuation, older entries) the SLE's value is spread by qty.
			use_lot_value = abs(lot_value - value) < 0.01

			parts = []
			for lot in lots:
				if use_lot_value:
					share = lot.value
				else:
					share = value * lot.qty / lot_qty if lot_qty else 0.0

				parts.append([lot.qty, share, lot.batch_no, lot.serial_no])

			# Whatever qty the bundle does not hold stays without a lot; a value left over with no
			# qty (rounding in the bundle) goes to the last lot, so every rupee of the SLE is kept.
			left_qty = qty - sum(part[0] for part in parts)
			left_value = value - sum(part[1] for part in parts)
			if abs(left_qty) >= 1e-6:
				parts.append([left_qty, left_value, None, None])
			elif left_value:
				parts[-1][1] += left_value

			for part_qty, part_value, batch_no, serial_no in parts:
				yield from self.lot_entries(entry, part_qty, part_value, batch_no, serial_no)
			return

		# No bundle: entries from before bundles, value-only entries, and lots net_by_lot made
		yield from self.lot_entries(entry, qty, value, entry.batch_no, entry.serial_no)

	def lot_entries(self, entry, qty, value, batch_no, serial_no):
		serial_nos = split_serial_nos(serial_no)
		if self.group_by_serial and len(serial_nos) > 1 and abs(abs(qty) - len(serial_nos)) < 1e-6:
			sign = 1 if qty > 0 else -1
			per_serial = value / len(serial_nos)
			for serial in serial_nos:
				yield from self.lot_entries(entry, sign, per_serial, batch_no, serial)
			return

		if batch_filter := self.filters.get("batch_no"):
			if batch_no != batch_filter:
				return

		if serial_filter := self.filters.get("serial_no"):
			if serial_filter not in serial_nos:
				return
			if len(serial_nos) > 1:
				sign = 1 if qty > 0 else -1
				value, qty, serial_no = value / len(serial_nos), sign, serial_filter

		yield frappe._dict(
			entry,
			actual_qty=qty,
			stock_value_difference=value,
			batch_no=batch_no,
			serial_no=serial_no,
		)

	def track_serial_nos(self, entry, group_by_key) -> None:
		"""Batch/Serial: on a batch row, count each serial no in and out to list those in stock."""
		row = self.item_warehouse_map[group_by_key]
		if row.get("_serial_qty") is None or not entry.serial_no:
			return

		sign = 1 if flt(entry.actual_qty) > 0 else -1
		for serial_no in split_serial_nos(entry.serial_no):
			row._serial_qty[serial_no] = row._serial_qty.get(serial_no, 0) + sign

	def set_lot_details(self) -> None:
		"""Batch/Serial: batch dates, serial nos in stock and the rate of each lot row."""
		batch_nos = {row.batch_no for row in self.item_warehouse_map.values() if row.get("batch_no")}
		batches = {}
		if batch_nos:
			batches = {
				batch.name: batch
				for batch in frappe.get_all(
					"Batch",
					filters={"name": ("in", list(batch_nos))},
					fields=[
						"name",
						"manufacturing_date",
						"expiry_date",
						"creation",
						"reference_doctype",
						"reference_name",
					],
				)
			}
		self.batch_details = batches

		for row in self.item_warehouse_map.values():
			if not row.get("is_lot_row"):
				continue

			if batch := batches.get(row.batch_no):
				row.manufacturing_date = batch.manufacturing_date
				row.expiry_date = batch.expiry_date
				# age from the manufacturing date, or from when the batch was made
				if start := batch.manufacturing_date or getdate(batch.creation):
					row.batch_age = max(date_diff(self.to_date, start), 0)

			serial_qty = row.pop("_serial_qty", None)
			if serial_qty:
				row.serial_nos = "\n".join(sorted(serial for serial, qty in serial_qty.items() if qty > 0))

			row.val_rate = flt(row.bal_val / row.bal_qty) if flt(row.bal_qty, self.float_precision) else 0.0

	def get_group_by_key(self, row) -> tuple:
		group_by_key = [row.item_code, row.warehouse]

		# Batch/Serial: rows of batch and serial items always carry the lot in their key, so the key
		# is longer than two and prepare_item_warehouse_map reads every entry as a change in qty,
		# never as the item-warehouse balance a Stock Reconciliation sets
		if is_lot_tracked(row):
			group_by_key.append(row.batch_no or "")
			if self.group_by_serial:
				group_by_key.append(row.serial_no or "")

		for fieldname in self.inventory_dimensions:
			if not row.get(fieldname):
				continue

			if self.filters.get(fieldname) or self.filters.get("show_dimension_wise_stock"):
				group_by_key.append(row.get(fieldname))

		return tuple(group_by_key)

	def apply_inventory_dimensions_filters(self, query, sle) -> str:
		inventory_dimension_fields = self.get_inventory_dimension_fields()
		if inventory_dimension_fields:
			for fieldname in inventory_dimension_fields:
				query = query.select(fieldname)
				if self.filters.get(fieldname):
					query = query.where(sle[fieldname].isin(self.filters.get(fieldname)))

		return query

	def apply_warehouse_filters(self, query, sle) -> str:
		warehouse_table = frappe.qb.DocType("Warehouse")

		if self.filters.get("warehouse"):
			query = apply_warehouse_filter(query, sle, self.filters)

		if warehouse_type := self.filters.get("warehouse_type"):
			query = query.where(
				sle.warehouse.isin(
					frappe.qb.from_(warehouse_table)
					.select(warehouse_table.name)
					.where(warehouse_table.warehouse_type == warehouse_type)
				)
			)

		return query

	def apply_items_filters(self, query, item_table) -> str:
		if item_group := self.filters.get("item_group"):
			children = get_descendants_of("Item Group", item_group, ignore_permissions=True)
			query = query.where(item_table.item_group.isin([*children, item_group]))

		if item_codes := self.filters.get("item_code"):
			query = query.where(item_table.name.isin(item_codes))

		if brand := self.filters.get("brand"):
			query = query.where(item_table.brand == brand)

		return query

	def apply_date_filters(self, query, sle) -> str:
		if not self.filters.ignore_closing_balance and self.start_from:
			query = query.where(sle.posting_date >= self.start_from)

		if self.to_date:
			query = query.where(sle.posting_date <= self.to_date)

		return query

	def get_columns(self):
		columns = [
			{
				"label": _("Item"),
				"fieldname": "item_code",
				"fieldtype": "Link",
				"options": "Item",
				"width": 100,
			},
			{"label": _("Item Name"), "fieldname": "item_name", "width": 150},
			{
				"label": _("Item Group"),
				"fieldname": "item_group",
				"fieldtype": "Link",
				"options": "Item Group",
				"width": 100,
			},
			{
				"label": _("Warehouse"),
				"fieldname": "warehouse",
				"fieldtype": "Link",
				"options": "Warehouse",
				"width": 100,
			},
			# Batch/Serial: where the stock is, and which lot and order it belongs to
			{"label": _("Branch"), "fieldname": "branch", "fieldtype": "Link", "options": "Branch", "width": 90},
			{"label": _("Location"), "fieldname": "location", "fieldtype": "Data", "width": 100},
			{
				"label": _("Batch No"),
				"fieldname": "batch_no",
				"fieldtype": "Link",
				"options": "Batch",
				"width": 120,
			},
		]

		if self.group_by_serial:
			columns.append(
				{
					"label": _("Serial No"),
					"fieldname": "serial_no",
					"fieldtype": "Link",
					"options": "Serial No",
					"width": 120,
				}
			)
			columns.extend(
				[
					{"label": _("Mfg Type"), "fieldname": "mfg_type", "fieldtype": "Data", "width": 110},
					{
						"label": _("Warranty Expiry"),
						"fieldname": "warranty_expiry_date",
						"fieldtype": "Date",
						"width": 105,
					},
				]
			)
		else:
			columns.append(
				{"label": _("Serial Nos in Stock"), "fieldname": "serial_nos", "fieldtype": "Small Text", "width": 150}
			)

		columns.extend(
			[
				{
					"label": _("Sales Order"),
					"fieldname": "sales_order",
					"fieldtype": "Link",
					"options": "Sales Order",
					"width": 110,
				},
				{"label": _("Customer"), "fieldname": "customer_name", "fieldtype": "Data", "width": 160},
				{"label": _("SO Delivery Date"), "fieldname": "so_delivery_date", "fieldtype": "Date", "width": 105},
				{"label": _("Manufacturing Date"), "fieldname": "manufacturing_date", "fieldtype": "Date", "width": 110},
				{"label": _("Expiry Date"), "fieldname": "expiry_date", "fieldtype": "Date", "width": 100},
				{"label": _("Batch Age (Days)"), "fieldname": "batch_age", "fieldtype": "Int", "width": 90, "disable_total": 1},
			]
		)

		if self.filters.get("show_dimension_wise_stock"):
			for dimension in get_inventory_dimensions():
				columns.append(
					{
						"label": _(dimension.doctype),
						"fieldname": dimension.fieldname,
						"fieldtype": "Link",
						"options": dimension.doctype,
						"width": 110,
					}
				)

		columns.extend(
			[
				{
					"label": _("Stock UOM"),
					"fieldname": "stock_uom",
					"fieldtype": "Link",
					"options": "UOM",
					"width": 90,
				},
				{
					"label": _("Balance Qty"),
					"fieldname": "bal_qty",
					"fieldtype": "Float",
					"width": 100,
					"convertible": "qty",
				},
				{
					"label": _("Balance Value"),
					"fieldname": "bal_val",
					"fieldtype": "Currency",
					"width": 100,
					"options": "Company:company:default_currency",
				},
				{
					"label": _("Opening Qty"),
					"fieldname": "opening_qty",
					"fieldtype": "Float",
					"width": 100,
					"convertible": "qty",
				},
				{
					"label": _("Opening Value"),
					"fieldname": "opening_val",
					"fieldtype": "Currency",
					"width": 110,
					"options": "Company:company:default_currency",
				},
				{
					"label": _("In Qty"),
					"fieldname": "in_qty",
					"fieldtype": "Float",
					"width": 80,
					"convertible": "qty",
				},
				{"label": _("In Value"), "fieldname": "in_val", "fieldtype": "Float", "width": 80},
				{
					"label": _("Out Qty"),
					"fieldname": "out_qty",
					"fieldtype": "Float",
					"width": 80,
					"convertible": "qty",
				},
				{"label": _("Out Value"), "fieldname": "out_val", "fieldtype": "Float", "width": 80},
				{
					"label": _("Valuation Rate"),
					"fieldname": "val_rate",
					"fieldtype": self.filters.valuation_field_type or "Currency",
					"width": 90,
					"convertible": "rate",
					"options": "Company:company:default_currency"
					if self.filters.valuation_field_type == "Currency"
					else None,
				},
				{
					"label": _("Reserved Stock"),
					"fieldname": "reserved_stock",
					"fieldtype": "Float",
					"width": 80,
					"convertible": "qty",
				},
				# Batch/Serial: what the batch's Sales Order still has to deliver, in stock UOM
				{
					"label": _("SO Pending Qty"),
					"fieldname": "so_pending_qty",
					"fieldtype": "Float",
					"width": 100,
					"convertible": "qty",
				},
				{"label": _("SO Status"), "fieldname": "so_status", "fieldtype": "Data", "width": 110},
				{
					"label": _("Company"),
					"fieldname": "company",
					"fieldtype": "Link",
					"options": "Company",
					"width": 100,
				},
			]
		)

		if self.filters.get("show_stock_ageing_data"):
			columns += [
				{"label": _("Average Age"), "fieldname": "average_age", "width": 100},
				{"label": _("Earliest Age"), "fieldname": "earliest_age", "width": 100},
				{"label": _("Latest Age"), "fieldname": "latest_age", "width": 100},
			]

		if self.filters.get("show_variant_attributes"):
			columns += [
				{"label": att_name, "fieldname": att_name, "width": 100}
				for att_name in get_variants_attributes()
			]

		return columns

	def add_additional_uom_columns(self):
		if not self.filters.get("include_uom"):
			return

		conversion_factors = self.get_itemwise_conversion_factor()
		add_additional_uom_columns(self.columns, self.data, self.filters.include_uom, conversion_factors)

	def add_alt_uom_columns(self) -> None:
		"""Add an alternate UOM balance column after the Balance Qty column."""
		if not self.filters.get("show_alt_uom_balance"):
			return

		item_alt_uom_map = self.get_item_alt_uom_map()
		if not item_alt_uom_map:
			return

		bal_qty_idx = next(
			(
				i
				for i, col in enumerate(self.columns)
				if isinstance(col, dict) and col.get("fieldname") == "bal_qty"
			),
			None,
		)
		if bal_qty_idx is None:
			return

		# Insert in reverse so "Alt UOM" name column appears before qty column
		self.columns.insert(
			bal_qty_idx + 1,
			{
				"label": _("Balance Qty (Alt UOM)"),
				"fieldname": "alt_uom_bal_qty",
				"fieldtype": "Float",
				"width": 140,
			},
		)
		self.columns.insert(
			bal_qty_idx + 1,
			{
				"label": _("Alt UOM"),
				"fieldname": "alt_uom",
				"fieldtype": "Data",
				"width": 90,
			},
		)

		for row in self.data:
			alt_uoms = item_alt_uom_map.get(row.item_code, [])
			if alt_uoms:
				uom, factor = alt_uoms[0]["uom"], flt(alt_uoms[0]["conversion_factor"])
				row["alt_uom"] = uom
				row["alt_uom_bal_qty"] = flt(row.get("bal_qty", 0)) / factor if factor else 0.0
			else:
				row["alt_uom"] = ""
				row["alt_uom_bal_qty"] = 0.0

	def get_item_alt_uom_map(self) -> dict:
		"""Return {item_code: [{uom, conversion_factor}, ...]} for alternate UOMs (excluding stock UOM)."""
		item_codes = list({d["item_code"] for d in self.data})
		if not item_codes:
			return {}

		uom_detail = frappe.qb.DocType("UOM Conversion Detail")
		item_table = frappe.qb.DocType("Item")

		rows = (
			frappe.qb.from_(uom_detail)
			.join(item_table)
			.on(uom_detail.parent == item_table.name)
			.select(uom_detail.parent, uom_detail.uom, uom_detail.conversion_factor)
			.where(
				(uom_detail.parenttype == "Item")
				& (uom_detail.parent.isin(item_codes))
				& (uom_detail.uom != item_table.stock_uom)
			)
			.orderby(uom_detail.parent)
			.orderby(uom_detail.idx)
		).run(as_dict=True)

		result: dict = {}
		for row in rows:
			result.setdefault(row.parent, [])
			if not result[row.parent]:  # keep only the first alternate UOM (lowest idx)
				result[row.parent].append({"uom": row.uom, "conversion_factor": row.conversion_factor})

		return result

	def get_itemwise_conversion_factor(self):
		items = []
		if self.filters.item_code or self.filters.item_group:
			items = [d.item_code for d in self.data]

		table = frappe.qb.DocType("UOM Conversion Detail")
		query = (
			frappe.qb.from_(table)
			.select(
				table.conversion_factor,
				table.parent,
			)
			.where((table.parenttype == "Item") & (table.uom == self.filters.include_uom))
		)

		if items:
			query = query.where(table.parent.isin(items))

		result = query.run(as_dict=1)
		if not result:
			return {}

		return {d.parent: d.conversion_factor for d in result}

	def get_variant_values_for(self):
		"""Returns variant values for items."""
		attribute_map = {}
		items = []
		if self.filters.item_code or self.filters.item_group:
			items = [d.item_code for d in self.data]

		filters = {}
		if items:
			filters = {"parent": ("in", items)}

		attribute_info = frappe.get_all(
			"Item Variant Attribute",
			fields=["parent", "attribute", "attribute_value"],
			filters=filters,
		)

		for attr in attribute_info:
			attribute_map.setdefault(attr["parent"], {})
			attribute_map[attr["parent"]].update({attr["attribute"]: attr["attribute_value"]})

		return attribute_map

	def get_opening_vouchers(self):
		opening_vouchers = {"Stock Entry": [], "Stock Reconciliation": []}

		se = frappe.qb.DocType("Stock Entry")
		sr = frappe.qb.DocType("Stock Reconciliation")

		vouchers_data = (
			frappe.qb.from_(
				(
					frappe.qb.from_(se)
					.select(se.name, Coalesce("Stock Entry").as_("voucher_type"))
					.where((se.docstatus == 1) & (se.posting_date <= self.to_date) & (se.is_opening == "Yes"))
				)
				+ (
					frappe.qb.from_(sr)
					.select(sr.name, Coalesce("Stock Reconciliation").as_("voucher_type"))
					.where(
						(sr.docstatus == 1)
						& (sr.posting_date <= self.to_date)
						& (sr.purpose == "Opening Stock")
					)
				)
			).select("voucher_type", "name")
		).run(as_dict=True)

		if vouchers_data:
			for d in vouchers_data:
				opening_vouchers[d.voucher_type].append(d.name)

		return opening_vouchers

	@staticmethod
	def get_inventory_dimension_fields():
		return [dimension.fieldname for dimension in get_inventory_dimensions()]

	def get_row_stock_ageing_data(self, report_data, item_wise_fifo_queue):
		fifo_queue = (item_wise_fifo_queue.get((report_data.item_code, report_data.warehouse)) or {}).get(
			"fifo_queue"
		)

		stock_ageing_data = {"average_age": 0, "earliest_age": 0, "latest_age": 0}
		if fifo_queue:
			stock_ageing_data.update(get_stock_ageing_data(fifo_queue, self.to_date))

		return stock_ageing_data


def get_stock_ageing_data(fifo_queue: list, to_date: str) -> dict:
	stock_ageing_data = {"average_age": 0, "earliest_age": 0, "latest_age": 0}
	fifo_queue = sorted(filter(itemgetter(1), normalize_fifo_queue(fifo_queue)), key=itemgetter(1))

	if not fifo_queue:
		return stock_ageing_data

	stock_ageing_data["average_age"] = get_average_age(fifo_queue, to_date)
	stock_ageing_data["earliest_age"] = date_diff(to_date, fifo_queue[0][1])
	stock_ageing_data["latest_age"] = date_diff(to_date, fifo_queue[-1][1])
	stock_ageing_data["fifo_queue"] = fifo_queue

	return stock_ageing_data


def filter_items_with_no_transactions(
	iwb_map, float_precision: float, inventory_dimensions: list | None = None
):
	pop_keys = []
	for group_by_key in iwb_map:
		qty_dict = iwb_map[group_by_key]

		no_transactions = True
		for key, val in qty_dict.items():
			if inventory_dimensions and key in inventory_dimensions:
				continue

			if key in [
				"item_code",
				"warehouse",
				"item_name",
				"item_group",
				"project",
				"stock_uom",
				"company",
				*LOT_FIELDS,  # Batch/Serial
			]:
				continue

			val = flt(val, float_precision)
			qty_dict[key] = val
			if key != "val_rate" and val:
				no_transactions = False

		# Batch/Serial: a row that still lists serial nos in stock is kept, even when its qty nets
		# to zero (a serial no that came in, while its qty left without one)
		if any(qty > 0 for qty in (qty_dict.get("_serial_qty") or {}).values()):
			no_transactions = False

		if no_transactions:
			pop_keys.append(group_by_key)

	for key in pop_keys:
		iwb_map.pop(key)

	return iwb_map


def get_variants_attributes() -> list[str]:
	"""Return all item variant attributes."""
	return frappe.get_all("Item Attribute", pluck="name")


# Batch/Serial: helpers


def create_chunks(values: list, size: int = 1000):
	for start in range(0, len(values), size):
		yield values[start : start + size]


def get_item_locations(item_codes: set) -> dict:
	"""Item Location rows by (item, warehouse), read in one go. Same matching as get_item_location
	in the Stock Balance With Location report: warehouse_1 or warehouse_2, and the warehouse's
	branch when it has one."""
	locations = {}
	if not item_codes or not frappe.db.table_exists("Item Location"):
		return locations

	for chunk in create_chunks(list(item_codes)):
		for entry in frappe.get_all(
			"Item Location",
			filters={"item": ("in", chunk)},
			fields=["item", "warehouse_1", "warehouse_2", "branch", "location"],
			order_by="creation asc",
		):
			for warehouse in {entry.warehouse_1, entry.warehouse_2}:
				if warehouse:
					locations.setdefault((entry.item, warehouse), []).append(entry)

	return locations


def find_location(locations: dict, item_code: str, warehouse: str, branch: str | None) -> str:
	for entry in locations.get((item_code, warehouse), []):
		if not branch or entry.branch == branch:
			return entry.location or ""

	return ""


def is_lot_tracked(row) -> bool:
	return bool(row.get("has_batch_no") or row.get("has_serial_no"))


def split_serial_nos(serial_no) -> list[str]:
	"""Serial nos held in one text, one per line or separated by commas. Reads no database, as it runs
	while the ledger is streamed."""
	if not serial_no:
		return []

	return [serial.strip() for serial in serial_no.replace(",", "\n").split("\n") if serial.strip()]


def fold_lot_rows(rows):
	"""The SLE query returns one row per Serial and Batch Entry of an entry's bundle. Yield one entry
	per SLE again, in the same order, with its lots in `_lots`."""
	current = None
	for row in rows:
		lot = None
		if row.get("lot_qty") is not None:
			lot = frappe._dict(
				batch_no=row.lot_batch_no,
				serial_no=row.lot_serial_no,
				qty=flt(row.lot_qty),
				value=flt(row.lot_value),
			)

		if current is not None and row.sle_name == current.sle_name:
			if lot:
				current._lots.append(lot)
			continue

		if current is not None:
			yield current

		current = frappe._dict(row)
		current._lots = [lot] if lot else []

	if current is not None:
		yield current
