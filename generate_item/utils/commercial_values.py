import frappe


def apply_commercial_values(rows, fields, name_key="name"):
	"""Overwrite old Sales Order Commercial fields on report rows with the values in the
	`commercial` child table. `fields` maps row key to table label; `name_key` is the row key
	that holds the Sales Order name."""
	names = [r[name_key] for r in rows]
	if not names:
		return rows

	values = {
		(c.parent, c.label): c.value
		for c in frappe.get_all(
			"Commercial",
			filters={
				"parenttype": "Sales Order",
				"parentfield": "commercial",
				"parent": ["in", names],
				"label": ["in", list(fields.values())],
			},
			fields=["parent", "label", "value"],
			limit_page_length=0,
		)
	}
	for r in rows:
		for key, label in fields.items():
			r[key] = values.get((r[name_key], label)) or ""
	return rows


def set_commercial_values(sales_order, values):
	"""Write {label: value} into the Sales Order `commercial` table without touching the order's
	modified time. A missing row is added."""
	if not values:
		return

	rows = frappe.get_all(
		"Commercial",
		filters={"parenttype": "Sales Order", "parentfield": "commercial", "parent": sales_order},
		fields=["name", "label", "idx"],
		limit_page_length=0,
	)
	by_label = {r.label: r.name for r in rows}
	idx = max([r.idx or 0 for r in rows], default=0)
	for label, value in values.items():
		if label in by_label:
			frappe.db.set_value("Commercial", by_label[label], "value", str(value), update_modified=False)
			continue
		idx += 1
		frappe.get_doc(
			{
				"doctype": "Commercial",
				"name": frappe.generate_hash(length=10),
				"parent": sales_order,
				"parenttype": "Sales Order",
				"parentfield": "commercial",
				"idx": idx,
				"label": label,
				"value": str(value),
			}
		).db_insert()
