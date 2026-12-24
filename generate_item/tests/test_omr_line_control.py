"""TASK42858: Order Modification Request, field-wise control of each line by stage.

Test records are created straight in the database (no validation, no workflow, no email) and are
rolled back at the end. No client record is read or changed.

Run:  bench --site steelstrong.finbyz.com run-tests --app generate_item --module generate_item.tests.test_omr_line_control
"""
import frappe
from frappe.tests import IntegrationTestCase

from generate_item.utils import omr_progress_validation as v

P = "ZZT42858"  # prefix of every test record name


def _insert(doctype, **values):
	doc = frappe.get_doc({"doctype": doctype, **values})
	doc.set_user_and_timestamp()
	doc.db_insert()
	return doc


def make_line(key, qty=50, delivered=0, billed=0, plan_status=None, wo_status=None, dn=False, plan_qty=None):
	"""A Sales Order line, with a Production Plan (status plan_status) holding a Work Order
	(status wo_status) when asked. Returns the Sales Order Item name."""
	so, soi, batch = f"{P}-SO-{key}", f"{P}-SOI-{key}", f"{P}-B-{key}"
	_insert(
		"Sales Order Item", name=soi, parent=so, parenttype="Sales Order", parentfield="items", idx=1,
		item_code="ZZT-ITEM", qty=qty, delivered_qty=delivered, billed_amt=billed, custom_batch_no=batch,
	)
	if plan_status:
		plan, ppi = f"{P}-PP-{key}", f"{P}-PPI-{key}"
		_insert("Production Plan", name=plan, docstatus=1, status=plan_status)
		_insert(
			"Production Plan Item", name=ppi, parent=plan, parenttype="Production Plan", parentfield="po_items",
			idx=1, sales_order=so, sales_order_item=soi, custom_batch_no=batch, item_code="ZZT-ITEM",
			planned_qty=plan_qty or qty,
		)
		if wo_status:
			_insert(
				"Work Order", name=f"{P}-WO-{key}", docstatus=1, status=wo_status, production_plan=plan,
				production_plan_item=ppi, sales_order_item=soi, sales_order=so, custom_batch_no=batch,
				production_item="ZZT-ITEM", qty=plan_qty or qty,
			)
	if dn:
		_insert(
			"Delivery Note Item", name=f"{P}-DNI-{key}", parent=f"{P}-DN-{key}", parenttype="Delivery Note",
			parentfield="items", idx=1, docstatus=1, so_detail=soi, against_sales_order=so,
		)
	return soi


def row(soi, idx=1, qty=50, rate=100, **revised):
	"""An OMR row for a line. `revised` holds the rev_* values of the change."""
	values = frappe._dict(
		name=f"{P}-ROW-{soi}-{idx}", idx=idx, sales_order_item_name=soi, batch_no=soi.replace("SOI", "B"),
		item="ZZT-ITEM", qty=qty, rate=rate, po_line_no="10", tag_no="T1", line_remark="old remark",
		delivery_date="2027-01-01", shipping_address=None, line_status="", component_of=None,
		description="d", is_free_item=0, rev_item=None, rev_qty=0, rev_rate=0, rev_po_line_no=None,
		rev_tag_no=None, rev_line_remark=None, rev_delivery_date=None, rev_shipping_address=None,
		rev_line_status=None, rev_component_of=None, rev_description=None, rev_is_free_item=0,
		bom_update_request=None,
	)
	values.update(revised)
	return values


def omr(*rows):
	return frappe._dict(type="Sales Order", modification_type="Order Item Change", sales_order_item=list(rows))


class TestOMRLineControl(IntegrationTestCase):
	@classmethod
	def tearDownClass(cls):
		frappe.db.rollback()
		super().tearDownClass()

	def errors(self, *rows):
		return v.get_line_errors(omr(*rows))

	# 1 -----------------------------------------------------------------------------------
	def test_1_work_order_not_started_everything_changes(self):
		for status in ("Draft", "Not Started"):
			soi = make_line(f"t1{status[:2]}", plan_status="In Process", wo_status=status)
			r = row(
				soi, rev_item="ZZT-OTHER", rev_qty=10, rev_rate=5, rev_po_line_no="20", rev_tag_no="T2",
				rev_line_remark="new", rev_delivery_date="2027-02-02", rev_line_status="Cancelled",
			)
			self.assertEqual(v.get_line_facts([r])[soi].stage, v.NOT_STARTED)
			self.assertEqual(self.errors(r), [])

	def test_1b_cancelled_work_order_is_ignored(self):
		soi = make_line("t1c", plan_status="In Process", wo_status="Cancelled")
		self.assertEqual(v.get_line_facts([row(soi, rev_item="X")])[soi].stage, v.NOT_STARTED)

	def test_1c_no_plan_at_all(self):
		soi = make_line("t1d")
		self.assertEqual(self.errors(row(soi, rev_item="ZZT-OTHER", rev_qty=5)), [])

	# 2 -----------------------------------------------------------------------------------
	def test_2_in_process_only_po_line_no(self):
		soi = make_line("t2", plan_status="In Process", wo_status="In Process")
		self.assertEqual(self.errors(row(soi, rev_po_line_no="99")), [])

	# 3 -----------------------------------------------------------------------------------
	def test_3_in_process_item_blocked_with_clear_message(self):
		soi = make_line("t3", plan_status="In Process", wo_status="In Process")
		errors = self.errors(row(soi, idx=4, rev_item="ZZT-OTHER"))
		self.assertEqual(len(errors), 1)
		msg = errors[0]
		for text in ("Row 4", f"{P}-B-t3", "Item", f"{P}-WO-t3", f"{P}-PP-t3", "In Process"):
			self.assertIn(text, msg)

	def test_3b_bom_update_counts_as_item_change(self):
		soi = make_line("t3b", plan_status="In Process", wo_status="In Process")
		self.assertEqual(len(self.errors(row(soi, bom_update_request="BOMREQ-1"))), 1)

	# 4 -----------------------------------------------------------------------------------
	def test_4_in_process_qty_increase_saves_and_new_plan_fetches_30(self):
		soi = make_line("t4", qty=50, plan_status="In Process", wo_status="In Process")
		self.assertEqual(self.errors(row(soi, rev_qty=80)), [])

		# the order is now 80: the existing plan and Work Order cover 50, a new plan must fetch 30
		frappe.db.set_value("Sales Order Item", soi, "qty", 80)
		pp = frappe.new_doc("Production Plan")
		pp.append(
			"po_items",
			{"sales_order_item": soi, "item_code": "ZZT-ITEM", "planned_qty": 80, "pending_qty": 80},
		)
		pp._recalculate_pending_qty_on_po_items()
		self.assertEqual([flt for flt in (d.planned_qty for d in pp.po_items)], [30])

	def test_4b_new_plan_counts_work_orders_whose_plan_is_cancelled(self):
		soi = make_line("t4b", qty=80, plan_status="In Process", wo_status="Completed", plan_qty=50)
		frappe.db.set_value("Production Plan", f"{P}-PP-t4b", "docstatus", 2)
		pp = frappe.new_doc("Production Plan")
		pp.append("po_items", {"sales_order_item": soi, "item_code": "ZZT-ITEM", "planned_qty": 80})
		pp._recalculate_pending_qty_on_po_items()
		self.assertEqual([d.planned_qty for d in pp.po_items], [30])

	# 5 -----------------------------------------------------------------------------------
	def test_5_in_process_qty_decrease_blocked(self):
		soi = make_line("t5", plan_status="In Process", wo_status="In Process")
		errors = self.errors(row(soi, rev_qty=40))
		self.assertEqual(len(errors), 1)
		self.assertIn("Qty decrease", errors[0])
		self.assertIn(f"{P}-WO-t5", errors[0])

	# 6 -----------------------------------------------------------------------------------
	def test_6_in_process_rate_changed_saves(self):
		soi = make_line("t6", plan_status="In Process", wo_status="In Process")
		self.assertEqual(self.errors(row(soi, rev_rate=250, rev_tag_no="T9", rev_line_remark="x")), [])

	# 7 -----------------------------------------------------------------------------------
	def test_7_production_completed_same_as_started(self):
		def line(key):
			return make_line(key, plan_status="Completed", wo_status="Completed")

		soi = line("t7a")
		self.assertEqual(v.get_line_facts([row(soi)])[soi].stage, v.COMPLETED)
		self.assertEqual(self.errors(row(line("t7b"), rev_po_line_no="99")), [])  # as 2
		self.assertEqual(len(self.errors(row(line("t7c"), rev_item="ZZT-OTHER"))), 1)  # as 3
		self.assertEqual(self.errors(row(line("t7d"), rev_qty=80)), [])  # as 4
		errors = self.errors(row(line("t7e"), rev_qty=40))  # as 5
		self.assertEqual(len(errors), 1)
		self.assertIn(f"{P}-PP-t7e", errors[0])
		self.assertIn("Completed", errors[0])
		self.assertEqual(self.errors(row(line("t7f"), rev_rate=250)), [])  # as 6

	# 8 -----------------------------------------------------------------------------------
	def test_8_fully_delivered_everything_blocked(self):
		soi = make_line("t8", qty=50, delivered=50, plan_status="Completed", wo_status="Completed", dn=True)
		self.assertEqual(v.get_line_facts([row(soi)])[soi].stage, v.DELIVERED)
		changes = {
			"Item": dict(rev_item="ZZT-OTHER"),
			"Qty increase": dict(rev_qty=80),
			"Qty decrease": dict(rev_qty=40),
			"Rate": dict(rev_rate=250),
			"PO Line No": dict(rev_po_line_no="99"),
			"Tag No": dict(rev_tag_no="T9"),
			"Line Remark": dict(rev_line_remark="x"),
			"Delivery Date": dict(rev_delivery_date="2027-05-05"),
			"Line Status": dict(rev_line_status="Cancelled"),
		}
		for label, revised in changes.items():
			errors = self.errors(row(soi, **revised))
			self.assertEqual(len(errors), 1, label)
			self.assertIn(label, errors[0])
			self.assertIn(f"{P}-DN-t8", errors[0])  # names the Delivery Note

	# 9 -----------------------------------------------------------------------------------
	def test_9_partly_delivered_qty_below_delivered_blocked(self):
		soi = make_line("t9", qty=50, delivered=20, dn=True)  # no production started: stage 1
		errors = self.errors(row(soi, rev_qty=10))
		self.assertEqual(len(errors), 1)
		self.assertIn("below the delivered qty", errors[0])
		self.assertIn(f"{P}-DN-t9", errors[0])
		self.assertEqual(self.errors(row(soi, rev_qty=30)), [])  # stage 1 allows a decrease above delivered
		self.assertEqual(self.errors(row(soi, rev_qty=70)), [])

	def test_9b_partly_delivered_uses_its_production_stage(self):
		soi = make_line("t9b", qty=50, delivered=20, plan_status="In Process", wo_status="In Process", dn=True)
		self.assertEqual(v.get_line_facts([row(soi)])[soi].stage, v.STARTED)
		self.assertEqual(len(self.errors(row(soi, rev_item="ZZT-OTHER"))), 1)
		self.assertEqual(len(self.errors(row(soi, rev_qty=30))), 1)  # decrease after start: blocked
		self.assertEqual(self.errors(row(soi, rev_rate=9, rev_qty=60)), [])

	def test_9c_invoiced_line_rate_locked(self):
		soi = make_line("t9c", billed=1000)
		errors = self.errors(row(soi, rev_rate=250))
		self.assertEqual(len(errors), 1)
		self.assertIn("invoiced", errors[0])

	# 10 ----------------------------------------------------------------------------------
	def test_10_only_the_locked_line_is_reported(self):
		free_line = make_line("t10a")  # free line, nothing started
		locked = make_line("t10b", plan_status="In Process", wo_status="In Process")
		free_row = row(free_line, idx=1, rev_is_free_item=0, is_free_item=1, component_of="ZZT-MAIN", rev_po_line_no="30.1")
		locked_row = row(locked, idx=2, rev_item="ZZT-OTHER")
		errors = self.errors(free_row, locked_row)
		self.assertEqual(len(errors), 1)
		self.assertIn("Row 2", errors[0])

	def test_10b_zero_rev_rate_on_a_free_line_is_no_change(self):
		soi = make_line("t10c", plan_status="In Process", wo_status="In Process")
		self.assertEqual(v.get_row_changes(row(soi, rev_rate=0, rev_qty=0)), set())

	# 11 ----------------------------------------------------------------------------------
	def test_11_same_item_two_lines_each_follows_own_stage(self):
		early = make_line("t11a")
		late = make_line("t11b", plan_status="In Process", wo_status="In Process")
		r_early = row(early, idx=1, rev_item="ZZT-OTHER")
		r_late = row(late, idx=2, rev_item="ZZT-OTHER")
		self.assertEqual(r_early.item, r_late.item)  # the same item on both lines
		facts = v.get_line_facts([r_early, r_late])
		self.assertEqual((facts[early].stage, facts[late].stage), (v.NOT_STARTED, v.STARTED))
		errors = self.errors(r_early, r_late)
		self.assertEqual(len(errors), 1)
		self.assertIn("Row 2", errors[0])

	# extras ------------------------------------------------------------------------------
	def test_new_rows_and_empty_fields_are_not_checked(self):
		new_row = row("", idx=3, rev_item="ZZT-NEW", rev_qty=5)
		new_row.sales_order_item_name = None
		self.assertEqual(self.errors(new_row), [])
		soi = make_line("tx", plan_status="In Process", wo_status="In Process")
		self.assertEqual(self.errors(row(soi)), [])

	def test_same_qty_or_value_is_no_change(self):
		soi = make_line("ty", plan_status="In Process", wo_status="In Process")
		self.assertEqual(v.get_row_changes(row(soi, rev_qty=50, rev_rate=100, rev_po_line_no="10")), set())

	def test_validate_hook_throws_once_with_title(self):
		soi = make_line("tz", plan_status="In Process", wo_status="In Process")
		with self.assertRaises(frappe.ValidationError):
			v.validate_revise_item_progress(omr(row(soi, rev_item="ZZT-OTHER")))
		v.validate_revise_item_progress(omr(row(soi, rev_po_line_no="99")))  # does not throw
