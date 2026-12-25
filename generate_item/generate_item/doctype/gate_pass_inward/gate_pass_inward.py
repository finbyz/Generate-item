
import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import defaultdict, flt, nowdate
from collections import defaultdict

from generate_item.generate_item.doctype.gate_pass_outward.gate_pass_outward import (
    cancel_linked_stock_entry,
    get_user_branches,
)


class GatePassInward(Document):

    def validate(self):
        if get_transfer_outward(self):
            self.validate_branch_transfer()

    def validate_branch_transfer(self):
        gpo = frappe.get_doc("Gate Pass Outward", self.gate_pass_outward)
        if gpo.docstatus != 1:
            frappe.throw(_("Gate Pass Outward {0} is not submitted.").format(gpo.name))
        if self.branch != gpo.target_branch:
            frappe.throw(
                _("{0} is sent to {1}. Only that branch can receive it.").format(
                    gpo.name, gpo.target_branch
                )
            )

        self.is_stock_item = gpo.is_stock_item
        is_stock = bool(gpo.is_stock_item)
        sent = {d.name: d for d in (gpo.item_detail if is_stock else gpo.items)}
        link = "gate_pass_outward_detail" if is_stock else "gate_pass_outward_item"
        key = "item" if is_stock else "sub_component"
        rows = self.item_detail if is_stock else self.items
        if not rows:
            frappe.throw(_("Add at least one item received from {0}.").format(gpo.name))

        # insert() fills empty Warehouse fields with the sender's own defaults.
        # The receiving branch picks the warehouse itself.
        if self.flags.from_outward:
            self.default_target_warehouse = None
            for row in self.item_detail:
                row.source_warehouse = row.target_warehouse = None

        receiving = defaultdict(float)
        for row in rows:
            source = sent.get(row.get(link))
            if not source or source.get(key) != row.get(key):
                frappe.throw(
                    _("Row {0}: this item is not part of {1}.").format(row.idx, gpo.name)
                )
            qty = flt(row.qty if is_stock else row.sent_qty)
            if qty <= 0:
                frappe.throw(_("Row {0}: Quantity must be greater than zero.").format(row.idx))
            receiving[source.name] += qty
            if receiving[source.name] > flt(source.pending_qty):
                frappe.throw(
                    _("Row {0}: only {1} is pending in {2}.").format(
                        row.idx, flt(source.pending_qty), gpo.name
                    )
                )
            if is_stock:
                # Material Receipt has no source warehouse.
                row.source_warehouse = None
                self._check_target_warehouse(row.idx, row.target_warehouse)

        if is_stock:
            self._check_target_warehouse(None, self.default_target_warehouse)

    def _check_target_warehouse(self, idx, warehouse):
        if not warehouse:
            return
        branch = frappe.db.get_value("Warehouse", warehouse, "branch")
        if branch and branch != self.branch:
            label = _("Row {0}").format(idx) if idx else _("Default Target Warehouse")
            frappe.throw(
                _("{0}: warehouse {1} belongs to {2}, not {3}.").format(
                    label, warehouse, branch, self.branch
                )
            )

    def before_submit(self):
        create_stock_entry(self)

    def on_submit(self):
        self.update_outward_quantities()

    def on_cancel(self):
        
        self.update_outward_quantities(cancel=True)
        if get_transfer_outward(self):
            cancel_linked_stock_entry(self)

    # ------------------------------------------------------------------ #
    #  GPO qty sync                                                        #
    # ------------------------------------------------------------------ #

    def update_outward_quantities(self, cancel=False):
        if not self.gate_pass_outward:
            return

        if frappe.flags.get("cancelling_gpo") == self.gate_pass_outward:
            return

        gpo      = frappe.get_doc("Gate Pass Outward", self.gate_pass_outward)
        is_stock = bool(gpo.is_stock_item)

        if is_stock:
            self._update_stock_item_qtys(gpo, cancel)
        else:
            self._update_sub_component_qtys(gpo, cancel)

        gpo.reload()
        child_rows    = gpo.item_detail if is_stock else gpo.items
        total_pending = sum((r.pending_qty or 0) for r in child_rows)
        new_status    = "Closed" if total_pending == 0 else "Open"

        frappe.db.set_value(
            "Gate Pass Outward", self.gate_pass_outward, "status", new_status
        )
        frappe.msgprint(
            f"Updated quantities in <b>{self.gate_pass_outward}</b>. "
            f"Status: <b>{new_status}</b>",
            alert=True, indicator="green"
        )

    

    def _update_stock_item_qtys(self, gpo, cancel):
        outward_map_by_name = {row.name: row for row in gpo.item_detail}

        outward_rows_by_item = defaultdict(list)
        for row in gpo.item_detail:
            outward_rows_by_item[row.item].append(row)
        for rows in outward_rows_by_item.values():
            rows.sort(key=lambda r: r.idx)

        for gpi_row in self.item_detail:
            item_code    = gpi_row.item
            gpo_row_name = gpi_row.get("gate_pass_outward_detail")
            qty_change   = gpi_row.qty or 0

            if gpo_row_name and gpo_row_name in outward_map_by_name:
                target_rows = [outward_map_by_name[gpo_row_name]]
            elif item_code in outward_rows_by_item:
                target_rows = outward_rows_by_item[item_code]
            else:
                frappe.throw(
                    _(f"Item <b>{item_code}</b> not found in "
                    f"Gate Pass Outward {self.gate_pass_outward}")
                )

            remaining = qty_change
            for gpo_row in target_rows:
                if remaining <= 0:
                    break

                if cancel:
                    capacity = gpo_row.received_qty or 0
                    if capacity <= 0:
                        continue
                    consume = min(remaining, capacity)
                    gpo_row.received_qty = (gpo_row.received_qty or 0) - consume
                else:
                    capacity = (gpo_row.qty or 0) - (gpo_row.received_qty or 0)
                    if capacity <= 0:
                        continue
                    consume = min(remaining, capacity)
                    gpo_row.received_qty = (gpo_row.received_qty or 0) + consume

                gpo_row.pending_qty = (gpo_row.qty or 0) - (gpo_row.received_qty or 0)
                frappe.db.set_value(
                    "Gate Pass Outward Detail", gpo_row.name,
                    {
                        "received_qty": gpo_row.received_qty,
                        "pending_qty" : gpo_row.pending_qty,
                    }
                )
                remaining -= consume

            if remaining > 0 and not cancel:
                frappe.throw(
                    _(f"Receiving qty for <b>{item_code}</b> exceeds sent qty "
                    f"in {self.gate_pass_outward}. "
                    f"(Requested: {qty_change}, could not allocate: {remaining})")
                )


    def _update_sub_component_qtys(self, gpo, cancel):
        outward_map_by_name = {row.name: row for row in gpo.items}

        outward_rows_by_sc = defaultdict(list)
        for row in gpo.items:
            outward_rows_by_sc[row.sub_component].append(row)
        for rows in outward_rows_by_sc.values():
            rows.sort(key=lambda r: r.idx)

        for gpi_row in self.items:
            sc           = gpi_row.sub_component
            gpo_row_name = gpi_row.get("gate_pass_outward_item")
            qty_change   = gpi_row.sent_qty or 0

            if gpo_row_name and gpo_row_name in outward_map_by_name:
                target_rows = [outward_map_by_name[gpo_row_name]]
            elif sc in outward_rows_by_sc:
                target_rows = outward_rows_by_sc[sc]
            else:
                frappe.throw(
                    _(f"Sub Component <b>{sc}</b> not found in "
                    f"Gate Pass Outward {self.gate_pass_outward}")
                )

            remaining = qty_change
            for gpo_row in target_rows:
                if remaining <= 0:
                    break

                if cancel:
                    capacity = gpo_row.received_qty or 0
                    if capacity <= 0:
                        continue
                    consume = min(remaining, capacity)
                    gpo_row.received_qty = (gpo_row.received_qty or 0) - consume
                else:
                    capacity = (gpo_row.qty or 0) - (gpo_row.received_qty or 0)
                    if capacity <= 0:
                        continue
                    consume = min(remaining, capacity)
                    gpo_row.received_qty = (gpo_row.received_qty or 0) + consume

                gpo_row.pending_qty = (gpo_row.qty or 0) - (gpo_row.received_qty or 0)
                frappe.db.set_value(
                    "Gate Pass Outward Item", gpo_row.name,
                    {
                        "received_qty": gpo_row.received_qty,
                        "pending_qty" : gpo_row.pending_qty,
                    }
                )
                remaining -= consume

            if remaining > 0 and not cancel:
                frappe.throw(
                    _(f"Receiving qty for <b>{sc}</b> exceeds sent qty "
                    f"in {self.gate_pass_outward}. "
                    f"(Requested: {qty_change}, could not allocate: {remaining})")
                )
            
            
# ─────────────────────────────────────────────────────────────────────────────
# STOCK ENTRY — exact same pattern as GPO working code
# ─────────────────────────────────────────────────────────────────────────────

def create_stock_entry(doc):
    """
    Smart Stock Entry lifecycle tied to GPI submission.
    Always Material Transfer (items returning from job work).

    ┌──────────────────────┬─────────────────────────────────────────────────┐
    │ stock_entry field    │ Behaviour                                       │
    ├──────────────────────┼─────────────────────────────────────────────────┤
    │ Empty                │ Create new SE → try submit                      │
    │                      │  ✓ success → GPI proceeds (ref saved via doc)  │
    │                      │  ✗ error   → rollback to draft, ref saved, STOP│
    ├──────────────────────┼─────────────────────────────────────────────────┤
    │ Has ref (draft SE)   │ Update existing SE → try submit                 │
    │                      │  ✓ success → GPI proceeds                      │
    │                      │  ✗ error   → keep draft updated, STOP          │
    ├──────────────────────┼─────────────────────────────────────────────────┤
    │ Has ref (submitted)  │ Already done — skip entirely                    │
    └──────────────────────┴─────────────────────────────────────────────────┘
    """
    if not doc.is_stock_item:
        return

    if not doc.item_detail:
        frappe.throw(
            _("No items found in Gate Pass Inward {0}").format(doc.name)
        )

    transfer_outward = get_transfer_outward(doc)
    purpose = "Material Receipt" if transfer_outward else "Material Transfer"
    # Receive at the value the source branch issued, so stock value is unchanged.
    rates = _get_issue_rates(transfer_outward) if transfer_outward else {}

    # ── 1. Pre-flight validation ───────────────────────────────────────────
    _validate_item_rows(doc, purpose)

    # ── 2. Resolve: new SE or update existing draft ───────────────────────
    se, is_new = _resolve_stock_entry(doc, purpose, doc.get("stock_entry"))

    if se is None:
        return   # already submitted — skip

    # ── 3. Rebuild items from current GPI item_detail ─────────────────────
    se.items = []
    for row in doc.item_detail:
        args = {
            "item_code"                : row.item,
            "qty"                      : row.qty,
            "s_warehouse"              : row.source_warehouse,
            "t_warehouse"              : row.target_warehouse or doc.get("default_target_warehouse"),
            "basic_rate"               : row.rate or 0,
            "allow_zero_valuation_rate": 1 if not row.rate else 0,
            "branch"                   : doc.branch,
            "use_serial_batch_fields"  : 1,
            "serial_no"                : row.get("serial_no") or "",
            "batch_no"                 : row.get("batch_no") or "",
        }
        if transfer_outward:
            rate = rates.get(row.gate_pass_outward_detail, 0)
            args.update({
                "s_warehouse": None,
                "basic_rate": rate,
                "set_basic_rate_manually": 1,
                "allow_zero_valuation_rate": 0 if rate else 1,
            })
        se.append("items", args)

    # ── 4. Persist SE (insert new or save existing draft) ─────────────────
    if is_new:
        se.insert(ignore_permissions=True)
    else:
        se.save(ignore_permissions=True)

    # ── 5. Store reference on in-memory doc object ────────────────────────
    doc.stock_entry = se.name

    # ── 6. Attempt SE submission using a savepoint ────────────────────────
    SAVEPOINT = "gpi_se_submit"
    frappe.db.savepoint(SAVEPOINT)

    try:
        se.submit()
        frappe.msgprint(
            _("Stock Entry {0} ({1}) submitted successfully.").format(
                frappe.bold(se.name), purpose
            ),
            indicator="green",
            alert=True,
        )

    except Exception as e:
        frappe.db.rollback(save_point=SAVEPOINT)

        frappe.db.sql(
            """UPDATE `tabGate Pass Inward`
               SET stock_entry = %s
               WHERE name = %s""",
            (se.name, doc.name)
        )


        _throw_se_error(se.name, str(e))




# ─────────────────────────────────────────────────────────────────────────────
# Helpers — same structure as GPO
# ─────────────────────────────────────────────────────────────────────────────

def get_transfer_outward(doc):
    """The linked outward, only when it is a Branch Transfer with a Target Branch."""
    if not doc.gate_pass_outward:
        return None
    gpo = frappe.db.get_value(
        "Gate Pass Outward",
        doc.gate_pass_outward,
        ["name", "purpose", "target_branch", "stock_entry"],
        as_dict=True,
    )
    if gpo and gpo.purpose == "Branch Transfer" and gpo.target_branch:
        return gpo
    return None


def _get_issue_rates(gpo):
    """{outward row name: valuation rate of its Material Issue row}"""
    outward_rows = frappe.get_all(
        "Gate Pass Outward Detail",
        filters={"parent": gpo.name, "parenttype": "Gate Pass Outward"},
        order_by="idx",
        pluck="name",
    )
    issued = frappe.get_all(
        "Stock Entry Detail",
        filters={"parent": gpo.stock_entry, "docstatus": 1},
        fields=["idx", "valuation_rate"],
        order_by="idx",
    )
    # The Material Issue rows are built one for one from the outward rows.
    if len(issued) != len(outward_rows):
        frappe.throw(
            _("Material Issue {0} does not match Gate Pass Outward {1}.").format(
                gpo.stock_entry, gpo.name
            )
        )
    return {name: flt(row.valuation_rate) for name, row in zip(outward_rows, issued)}


def _resolve_stock_entry(doc, purpose, existing_se_name):
    if existing_se_name and frappe.db.exists("Stock Entry", existing_se_name):
        se = frappe.get_doc("Stock Entry", existing_se_name)

        if se.docstatus == 1:
            return None, False

        if se.docstatus == 2:
            frappe.msgprint(
                _("Previous Stock Entry {0} was cancelled. Creating a new one.").format(
                    frappe.bold(existing_se_name)
                ),
                indicator="orange", alert=True,
            )
            return _build_new_se(doc, purpose), True

        # docstatus == 0 — update draft in place
        se.stock_entry_type = purpose
        se.purpose          = purpose
        se.posting_date     = doc.date or nowdate()
        se.branch           = doc.branch
        se.remarks          = _("Auto-created via Gate Pass Inward: {0}").format(doc.name)
        return se, False

    return _build_new_se(doc, purpose), True


def _build_new_se(doc, purpose):
    se = frappe.new_doc("Stock Entry")
    se.stock_entry_type = purpose
    se.purpose          = purpose
    se.branch           = doc.branch
    se.posting_date     = doc.date or nowdate()
    se.company          = frappe.defaults.get_user_default("Company")
    se.remarks          = _("Auto-created via Gate Pass Inward: {0}").format(doc.name)
    return se


def _validate_item_rows(doc, purpose):
    for row in doc.item_detail:
        if not row.qty or row.qty <= 0:
            frappe.throw(
                _("Row {0}: Quantity must be greater than zero "
                  "for item <b>{1}</b>.").format(row.idx, row.item)
            )
        if purpose == "Material Transfer" and not row.source_warehouse:
            frappe.throw(
                _("Row {0}: <b>Source Warehouse</b> is required "
                  "for item <b>{1}</b>.").format(row.idx, row.item)
            )
        if not row.get("target_warehouse") and not doc.get("default_target_warehouse"):
            frappe.throw(
                _("Row {0}: <b>Target Warehouse</b> is required "
                  "for item <b>{1}</b>.").format(row.idx, row.item)
            )

        has_serial = frappe.db.get_value("Item", row.item, "has_serial_no")
        has_batch  = frappe.db.get_value("Item", row.item, "has_batch_no")

        if has_serial and not row.get("serial_no"):
            frappe.throw(
                _("Row {0}: <b>Serial No</b> is required for item <b>{1}</b>. "
                  "Please fill it in the item table before submitting.").format(
                    row.idx, row.item
                )
            )
        if has_batch and not row.get("batch_no"):
            frappe.throw(
                _("Row {0}: <b>Batch No</b> is required for item <b>{1}</b>. "
                  "Please fill it in the item table before submitting.").format(
                    row.idx, row.item
                )
            )


def _throw_se_error(se_name, raw_error):
    clean_error = raw_error.replace("<br>", "\n").split("\n")[0].strip()
    frappe.throw(
        _(
            "Stock Entry {se} was saved as <b>Draft</b> — "
            "automatic submission failed.<br><br>"
            "<b>Reason:</b> {err}<br><br>"
            "<b>What to do next:</b><br>"
            "1. Fix the issue on this Gate Pass Inward "
            "(e.g., fill in <b>Serial / Batch No.</b> in the item table, "
            "correct warehouses, etc.).<br>"
            "2. Re-submit — the existing draft Stock Entry "
            "<b>{se}</b> will be updated automatically, not duplicated."
        ).format(se=se_name, err=clean_error),
        title=_("Stock Entry Draft Saved — Action Required")
    )


# ─────────────────────────────────────────────────────────────────────────────
# Shared whitelist utility
# ─────────────────────────────────────────────────────────────────────────────

@frappe.whitelist()
def get_draft_inward_info(gate_pass_outward):
    draft_entries = frappe.get_all(
        "Gate Pass Inward",
        filters={"gate_pass_outward": gate_pass_outward, "docstatus": 0},
        fields=["name"]
    )
    if not draft_entries:
        return {"has_draft": False}

    gpo      = frappe.get_doc("Gate Pass Outward", gate_pass_outward)
    is_stock = bool(gpo.is_stock_item)

    # if is_stock:
    #     pending_map = {row.item: (row.pending_qty or 0) for row in gpo.item_detail}
    # else:
    #     pending_map = {row.sub_component: (row.pending_qty or 0) for row in gpo.items}
    if is_stock:
        total_pending = sum((row.pending_qty or 0) for row in gpo.item_detail)
    else:
        total_pending = sum((row.pending_qty or 0) for row in gpo.items)

    # total_pending   = sum(pending_map.values())
    total_draft_qty = 0
    draft_names     = []

    for entry in draft_entries:
        gpi_doc    = frappe.get_doc("Gate Pass Inward", entry.name)
        draft_names.append(entry.name)
        child_rows = gpi_doc.item_detail if is_stock else gpi_doc.items
        for row in child_rows:
            total_draft_qty += (row.qty if is_stock else row.sent_qty) or 0

    return {
        "has_draft"      : True,
        "draft_names"    : draft_names,
        "total_pending"  : total_pending,
        "total_draft_qty": total_draft_qty,
        "fully_covered"  : total_draft_qty >= total_pending,
        "is_stock_item"  : is_stock,
    }


@frappe.whitelist()
def get_outward_for_inward(gate_pass_outward: str):
    """Outward data for the inward form.

    The receiving branch cannot read the sender's Gate Pass Outward, so a Branch
    Transfer is served here to users of its Target Branch only.
    """
    frappe.has_permission("Gate Pass Inward", "create", throw=True)
    gpo = frappe.get_doc("Gate Pass Outward", gate_pass_outward)

    if gpo.purpose == "Branch Transfer" and gpo.target_branch:
        branches = get_user_branches()
        if gpo.docstatus != 1 or (branches and gpo.target_branch not in branches):
            frappe.throw(_("You cannot receive {0}.").format(gpo.name), frappe.PermissionError)
    else:
        gpo.check_permission("read")

    return gpo.as_dict()
