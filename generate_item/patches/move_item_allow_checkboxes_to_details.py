"""Move "Allow Purchase" and "Allow Sales" on Item back to the Details tab.

On this site a custom field order (Property Setter `Item-main-field_order`) put the two checkboxes
inside the Purchasing and Sales tabs. Those tabs only show while their checkbox is ticked, so
unticking the box hid the tab and the box with it, and it could not be ticked again.

The checkboxes go in the second column of the Details tab (standard ERPNext keeps them in Details).
Nothing else in the field order is changed.

* Safe to re-run: if both checkboxes are already in the Details tab, nothing is changed.
* Does nothing on a site without that Property Setter (standard order is already correct).
* Never breaks `bench migrate`: any problem is logged and the patch ends normally.
"""
import json

import frappe

PROPERTY_SETTER = "Item-main-field_order"
MOVE = ["is_purchase_item", "is_sales_item"]
# Details tab ends where the next tab starts
NEXT_TAB = "dashboard_tab"
# Preferred place: right after the column break that starts the second column of Details
AFTER = ["column_break_kpmi", "is_stock_item"]


def execute():
	try:
		move_checkboxes()
	except Exception:
		frappe.log_error(title="move_item_allow_checkboxes_to_details failed", message=frappe.get_traceback())


def move_checkboxes():
	if not frappe.db.exists("Property Setter", PROPERTY_SETTER):
		return

	order = json.loads(frappe.db.get_value("Property Setter", PROPERTY_SETTER, "value"))
	if NEXT_TAB not in order or any(f not in order for f in MOVE):
		return

	end_of_details = order.index(NEXT_TAB)
	if all(order.index(f) < end_of_details for f in MOVE):
		return  # already in Details

	order = [f for f in order if f not in MOVE]
	anchor = next((a for a in AFTER if a in order and order.index(a) < order.index(NEXT_TAB)), None)
	if not anchor:
		return
	at = order.index(anchor) + 1
	order[at:at] = MOVE

	frappe.db.set_value("Property Setter", PROPERTY_SETTER, "value", json.dumps(order), update_modified=False)
	frappe.clear_cache(doctype="Item")
