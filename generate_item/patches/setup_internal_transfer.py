import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

from generate_item.utils.internal_transfer import AUTO_RECEIPT_FIELD, TRANSIT_WAREHOUSE_FIELD

WAREHOUSE_NAME = "Good In Transit"


def execute():
	"""TASK43285: fields for internal Delivery Notes, and one common transit warehouse for all branches."""
	create_custom_fields(
		{
			"Stock Settings": [
				{
					"fieldname": TRANSIT_WAREHOUSE_FIELD,
					"label": "Transit Warehouse",
					"fieldtype": "Link",
					"options": "Warehouse",
					"insert_after": "stock_uom",
					"link_filters": '[["Warehouse","is_group","=",0]]',
					"description": "Target Warehouse of internal Delivery Notes",
					"module": "Generate Item",
				}
			],
			"Delivery Note": [
				{
					"fieldname": AUTO_RECEIPT_FIELD,
					"label": "Auto Create Internal Purchase Receipt",
					"fieldtype": "Check",
					"default": "1",
					"insert_after": "set_target_warehouse",
					"depends_on": "eval:doc.is_internal_customer && !doc.is_return",
					"description": "Creates the draft Purchase Receipt of the receiving branch on submit",
					"print_hide": 1,
					"module": "Generate Item",
				}
			],
		}
	)

	if frappe.db.get_single_value("Stock Settings", TRANSIT_WAREHOUSE_FIELD):
		return

	warehouse = get_or_create_transit_warehouse()
	if warehouse:
		frappe.db.set_single_value("Stock Settings", TRANSIT_WAREHOUSE_FIELD, warehouse)


def get_or_create_transit_warehouse():
	company = frappe.db.get_single_value("Global Defaults", "default_company")
	if not company:
		return None

	warehouse = frappe.db.get_value(
		"Warehouse", {"warehouse_name": WAREHOUSE_NAME, "company": company, "is_group": 0}
	)
	if warehouse:
		return warehouse

	# No branch: the stock is in transit between branches
	doc = frappe.new_doc("Warehouse")
	doc.warehouse_name = WAREHOUSE_NAME
	doc.company = company
	doc.parent_warehouse = frappe.db.get_value(
		"Warehouse", {"warehouse_name": "All Warehouses", "company": company, "is_group": 1}
	)
	if frappe.db.exists("Warehouse Type", "Transit"):
		doc.warehouse_type = "Transit"
	doc.insert(ignore_permissions=True)
	return doc.name
