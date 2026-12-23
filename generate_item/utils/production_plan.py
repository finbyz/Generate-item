from pydoc import doc

import frappe
from frappe import _

from generate_item.generate_item.modification_task_utils.modification_task import create_wo_po_tasks_on_gate_update
from erpnext.manufacturing.doctype.production_plan.production_plan import get_exploded_items

def before_save(doc, method):
    # Handle po_items
    if hasattr(doc, "po_items") and doc.po_items:
        for row in doc.po_items:
            _populate_production_plan_item_from_sales_order(doc, row)
    
    # Handle sub_assembly_items
    if hasattr(doc, "sub_assembly_items") and doc.sub_assembly_items:
        for row in doc.sub_assembly_items:
            _populate_subassembly_item_from_sales_order(doc, row)

def _populate_production_plan_item_from_sales_order(doc, row):
    """Populate production plan item with values from Sales Order Items"""
    try:
        sales_order = getattr(row, "sales_order", None)
        sales_order_item = getattr(row, "sales_order_item", None)
        item_code = getattr(row, "item_code", None)

        # Fallback: if items were combined, SO link is in prod_plan_references
        if not sales_order and hasattr(doc, "prod_plan_references") and doc.prod_plan_references:
            for ref in doc.prod_plan_references:
                if getattr(ref, "item_reference", None) == getattr(row, "name", None):
                    sales_order = getattr(ref, "sales_order", None)
                    sales_order_item = getattr(ref, "sales_order_item", None)
                    if sales_order:
                        break
        if not sales_order:
            return

        # Prefer exact Sales Order Item link; fallback to first matching by item_code in SO
        soi_filters = {"parent": sales_order}
        if sales_order_item:
            soi_filters["name"] = sales_order_item
        elif item_code:
            soi_filters["item_code"] = item_code

        soi = frappe.get_all(
            "Sales Order Item",
            filters=soi_filters,
            fields=["name", "custom_batch_no", "bom_no", "idx", "branch"],
            order_by="idx asc",
            limit=1,
        )

        if not soi:
            return

        soi = soi[0]

        # Force-set from Sales Order Item only
        row.custom_batch_no = soi.get("custom_batch_no") or None
        # Ensure branch propagates into po_items for downstream logic
        if hasattr(row, "branch"):
            row.branch = soi.get("branch") or None

        # Set BOM only if BOM matches Sales Order and custom_batch_no; accept active or default BOMs
        selected_bom = None
        if item_code and sales_order and row.custom_batch_no:
            try:
                bom_candidate = frappe.get_all(
                    "BOM",
                    filters={
                        "item": item_code,
                        "sales_order": sales_order,
                        "custom_batch_no": row.custom_batch_no,
                    },
                    or_filters=[{"is_active": 1}, {"is_default": 1}],
                    fields=["name"],
                    order_by="modified desc",
                    limit=1,
                )
                if bom_candidate:
                    selected_bom = bom_candidate[0]["name"]
            except Exception:
                selected_bom = None

        if selected_bom:
            row.bom_no = selected_bom
        # If no matching BOM is found, keep the existing bom_no intact

    except Exception as e:
        frappe.log_error(
            message=_(
                "Failed to sync batch/BOM from Sales Order for Production Plan {0} row {1}: {2}"
            ).format(doc.name, getattr(row, "name", ""), str(e)),
            title=_("Production Plan SO Sync Error"),
        )

def _populate_subassembly_item_from_sales_order(doc, row):
    """Populate subassembly item with values from Sales Order Items"""
    try:
        # Get the production plan item that this subassembly item is related to
        production_plan_item = None
        if hasattr(row, 'production_plan_item') and row.production_plan_item:
            production_plan_item = frappe.get_doc("Production Plan Item", row.production_plan_item)
        else:
            # Try to find the production plan item by item_code
            pp_items = frappe.get_all(
                "Production Plan Item",
                filters={"parent": doc.name, "item_code": row.production_item},
                fields=["name", "sales_order", "sales_order_item"],
                limit=1
            )
            if pp_items:
                production_plan_item = frappe.get_doc("Production Plan Item", pp_items[0].name)

        if not production_plan_item:
            return

        sales_order = getattr(production_plan_item, "sales_order", None)
        sales_order_item = getattr(production_plan_item, "sales_order_item", None)
        item_code = getattr(production_plan_item, "item_code", None)

        if not sales_order:
            return

        # Prefer exact Sales Order Item link; fallback to first matching by item_code in SO
        soi_filters = {"parent": sales_order}
        if sales_order_item:
            soi_filters["name"] = sales_order_item
        elif item_code:
            soi_filters["item_code"] = item_code

        soi = frappe.get_all(
            "Sales Order Item",
            filters=soi_filters,
            fields=["name", "custom_batch_no", "bom_no", "idx", "branch"],
            order_by="idx asc",
            limit=1,
        )

        if not soi:
            return

        soi = soi[0]

        # Set custom fields from Sales Order Item
        if hasattr(row, 'custom_batch_no'):
            row.custom_batch_no = soi.get("custom_batch_no") or None
        if hasattr(row, 'branch'):
            row.branch = soi.get("branch") or None

    except Exception as e:
        frappe.log_error(
            message=_(
                "Failed to sync batch/branch from Sales Order for Production Plan {0} subassembly item {1}: {2}"
            ).format(doc.name, getattr(row, "name", ""), str(e)),
            title=_("Production Plan Subassembly SO Sync Error"),
        )


@frappe.whitelist()
def set_actual_qty_for_child_row(cdt, cdn):
    # Fetch the planned_qty value from the child row
    planned_qty = frappe.db.get_value(cdt, cdn, 'planned_qty') or 0

    # Get the current actual_qty value
    actual_qty = frappe.db.get_value(cdt, cdn, 'actual_qty') or 0

    # Set actual_qty = planned_qty only if actual_qty is 0 or None
    if not actual_qty:
        frappe.db.set_value(cdt, cdn, 'actual_qty', planned_qty)



import frappe
from erpnext.manufacturing.doctype.production_plan.production_plan import (
    get_items_for_material_requests,
)
from collections import defaultdict
from frappe.utils import flt, cint


def _validate_schema_match(source_doctype, target_doctype):
    """Ensure target tracking DocType exists and log warnings if any substantive data fields are missing."""
    if not frappe.db.exists("DocType", target_doctype):
        frappe.throw(
            _("Target tracking DocType '{0}' does not exist.").format(target_doctype)
        )

    skip = {
        "name", "parent", "parentfield", "parenttype", "doctype",
        "owner", "creation", "modified", "modified_by", "idx"
    }

    no_val_types = getattr(frappe.model, "no_value_fields", ())
    source_fields = {
        df.fieldname for df in frappe.get_meta(source_doctype).fields
        if df.fieldname not in skip and df.fieldtype not in no_val_types
    }
    target_fields = {
        df.fieldname for df in frappe.get_meta(target_doctype).fields
        if df.fieldname not in skip and df.fieldtype not in no_val_types
    }

    missing = source_fields - target_fields
    if missing:
        frappe.log_error(
            title=f"Tracking DocType {target_doctype} missing fields",
            message=f"DocType '{target_doctype}' is missing field(s) present on source '{source_doctype}': {', '.join(sorted(missing))}"
        )


def _copy_child_table(pp, source_fieldname, target_fieldname):
    source_rows = pp.get(source_fieldname) or []
    if not source_rows:
        return

    parent_meta = frappe.get_meta(pp.doctype)
    source_field = parent_meta.get_field(source_fieldname)
    target_field = parent_meta.get_field(target_fieldname)

    if not source_field or not target_field:
        return

    source_doctype = source_field.options
    target_doctype = target_field.options

    _validate_schema_match(source_doctype, target_doctype)

    system_fields = {
        "name", "idx", "parent", "parentfield", "parenttype",
        "doctype", "owner", "creation", "modified", "modified_by"
    }

    target_meta = frappe.get_meta(target_doctype)
    no_val_types = getattr(frappe.model, "no_value_fields", ())
    target_fields = {
        df.fieldname for df in target_meta.fields
        if df.fieldname not in system_fields and df.fieldtype not in no_val_types
    }

    # append() only builds in-memory objects — no DB hit per row.
    for row in source_rows:
        row_dict = row.as_dict() if hasattr(row, "as_dict") else dict(row)
        cleaned = {k: v for k, v in row_dict.items() if k in target_fields}
        cleaned["doctype"] = target_doctype
        pp.append(target_fieldname, cleaned)


def _cleanup_legacy_tracking_rows(pp_name):
    """Safeguard: permanently purge legacy tracking rows from standard ERPNext child tables."""
    if not pp_name:
        return
    frappe.db.delete("Material Request Plan Item", {
        "parent": pp_name,
        "parentfield": "tracking_raw_materials",
    })
    frappe.db.delete("Production Plan Item", {
        "parent": pp_name,
        "parentfield": "tracking_assembly_items",
    })
    frappe.db.delete("Production Plan Sub Assembly Item", {
        "parent": pp_name,
        "parentfield": "tracking_sub_assembly_items",
    })


def _capture_original_data_if_needed(pp):
    _cleanup_legacy_tracking_rows(pp.name)

    if pp.get("original_data"):
        return False

    pp.set("tracking_assembly_items", [])
    pp.set("tracking_sub_assembly_items", [])
    pp.set("tracking_raw_materials", [])

    _copy_child_table(pp, "po_items", "tracking_assembly_items")
    _copy_child_table(pp, "sub_assembly_items", "tracking_sub_assembly_items")
    _copy_child_table(pp, "mr_items", "tracking_raw_materials")

    pp.original_data = 1
    return True


def _get_qty_planned_in_other_plans(pp_name, so_item_names):
    """Qty already planned per Sales Order line in other Draft / Submitted plans.
    Matched by line, not item_code, as the item can change on the line."""
    rows = frappe.db.sql(
        """
        SELECT ppi.sales_order_item, SUM(ppi.planned_qty) AS planned_qty
        FROM `tabProduction Plan Item` ppi
        INNER JOIN `tabProduction Plan` pp ON pp.name = ppi.parent
        WHERE ppi.sales_order_item IN %(so_items)s
        AND IFNULL(ppi.product_bundle_item, '') = ''
        AND pp.docstatus IN (0, 1)
        AND pp.name != %(pp_name)s
        GROUP BY ppi.sales_order_item
        """,
        {"so_items": tuple(so_item_names), "pp_name": pp_name},
        as_dict=True,
    )
    covered = {row.sales_order_item: flt(row.planned_qty) for row in rows}

    # Work Orders already made for the line (also those whose plan is cancelled or
    # missing) must not be planned again. Work Orders of this plan are its own qty.
    wo_rows = frappe.db.sql(
        """
        SELECT sales_order_item, SUM(qty) AS qty
        FROM `tabWork Order`
        WHERE sales_order_item IN %(so_items)s
        AND docstatus = 1
        AND status != 'Cancelled'
        AND IFNULL(production_plan_sub_assembly_item, '') = ''
        AND IFNULL(production_plan, '') != %(pp_name)s
        GROUP BY sales_order_item
        """,
        {"so_items": tuple(so_item_names), "pp_name": pp_name or ""},
        as_dict=True,
    )
    for row in wo_rows:
        # Plan rows and their Work Orders are the same pieces, so take the larger, not the sum
        covered[row.sales_order_item] = max(covered.get(row.sales_order_item, 0), flt(row.qty))
    return covered


def _sync_planned_qty_from_sales_orders(pp):
    """Batch-fetch all Sales Order Item data in a single query instead of
    one query per po_item row (fixes N+1), and propagate FG exchanges
    (item_code change on the SO) into the Production Plan row's
    item_code/description/stock_uom. BOM is intentionally left untouched.

    Planned qty is the Sales Order qty less what other plans already cover."""

    so_item_names = [d.sales_order_item for d in pp.po_items if d.sales_order_item]
    if not so_item_names:
        return False

    other_planned = _get_qty_planned_in_other_plans(pp.name, so_item_names)

    so_item_data = frappe.get_all(
        "Sales Order Item",
        filters={"name": ["in", so_item_names]},
        fields=["name", "qty", "item_code"],
    )
    so_map = {row.name: row for row in so_item_data}

    desc_cache = {}
    changed = False

    for item in pp.po_items:
        so_row = so_map.get(item.sales_order_item)
        if not so_row or not so_row.qty:
            continue

        # --- 1. Quantity sync: SO qty less qty in other plans for this line ---
        target_qty = flt(flt(so_row.qty) - other_planned.get(item.sales_order_item, 0), 6)
        if target_qty <= 0:
            # A 0 qty is ignored by the Work Order sync, so stop here instead
            frappe.throw(
                _(
                    "Row {0}: Sales Order line for Item <b>{1}</b> (Batch: {2}) is already fully covered by other Production Plans. Sales Order Qty: {3}, planned in other plans: {4}. Please cancel this Production Plan if it is not needed."
                ).format(
                    item.idx,
                    so_row.item_code,
                    item.get("custom_batch_no") or "-",
                    flt(so_row.qty),
                    other_planned.get(item.sales_order_item, 0),
                ),
                title=_("Nothing Left to Plan"),
            )

        if flt(item.planned_qty) != target_qty:
            item.planned_qty = target_qty
            item.actual_qty = target_qty
            item.pending_qty = target_qty
            changed = True

        # --- 2. FG exchange sync: item_code changed on the SO ---
        new_item_code = so_row.item_code
        if new_item_code and new_item_code != item.item_code:
            item.item_code = new_item_code


            if new_item_code not in desc_cache:
                desc_cache[new_item_code] = frappe.db.get_value(
                    "Item", new_item_code, "description"
                )
            if desc_cache[new_item_code]:
                item.description = desc_cache[new_item_code]

            changed = True

    return changed


def _get_default_transfer_warehouses(pp):
    if not pp.branch:
        return []
    store_wh = frappe.db.get_value(
        "Warehouse",
        {"branch": pp.branch, "store_warehouse": 1, "disabled": 0, "is_group": 0},
        "name",
    )
    return [{"warehouse": store_wh}] if store_wh else []
# working method 

# ---------------------------------------------------------------------------
# Phase 2: keep Draft Material Requests in step with the updated plan
# ---------------------------------------------------------------------------

_MR_LINE_REF_TABLES = (
    "Purchase Order Item",
    "Supplier Quotation Item",
    "Request for Quotation Item",
    "Stock Entry Detail",
)


def _uom_ratio(line_uom, line_cf, plan_uom, plan_cf):
    """Multiply a Material Request line qty by this to get qty in plan-row UOM."""
    if (line_uom or "") == (plan_uom or ""):
        return 1.0
    return (flt(line_cf) or 1.0) / (flt(plan_cf) or 1.0)


def _round_for_uom(qty, uom, up=True):
    """Whole-number UOMs get a whole qty (rounded up so the need stays covered)."""
    import math

    if uom and frappe.get_cached_value("UOM", uom, "must_be_whole_number"):
        return float(math.ceil(flt(qty, 6) - 1e-9)) if up else float(math.floor(flt(qty, 6) + 1e-9))
    return flt(qty, 6)


def _mr_workflow_blocks_edit(doc):
    """True if Material Request has an active Workflow and doc is past its initial state."""
    wf = frappe.db.get_value(
        "Workflow",
        {"document_type": "Material Request", "is_active": 1},
        ["name", "workflow_state_field"],
        as_dict=True,
    )
    if not wf:
        return False
    state = doc.get(wf.workflow_state_field)
    initial = frappe.db.get_value(
        "Workflow Document State", {"parent": wf.name}, "state", order_by="idx asc"
    )
    return bool(state) and state != initial


def _mr_line_is_referenced(line_name):
    for dt in _MR_LINE_REF_TABLES:
        if frappe.db.exists(dt, {"material_request_item": line_name, "docstatus": ["<", 2]}):
            return dt
    return None


def _sync_draft_material_requests(pp):
    """
    Bring Draft Material Request lines of this plan in line with pp.mr_items.
    Never deletes or cancels an MR, never touches a submitted MR or a line
    without a `production_plan` link. Returns a list of warning strings.
    Matching key: (item_code, warehouse, sales_order, material_request_type);
    `material_request_plan_item` is not trusted.
    """
    warnings = []
    lock_key = f"pp_mr_create_lock::{pp.name}"
    if frappe.cache().get_value(lock_key):
        return [_("Material Request creation is in progress for this Production Plan, Draft Material Requests were not updated.")]
    frappe.cache().set_value(lock_key, 1, expires_in_sec=60)
    try:
        _sync_draft_material_requests_locked(pp, warnings)
    except Exception:
        frappe.log_error(
            title=f"Draft MR sync failed for {pp.name}", message=frappe.get_traceback()
        )
        warnings.append(_("Draft Material Requests could not be updated, see Error Log."))
    finally:
        frappe.cache().delete_value(lock_key)
    return warnings


def _sync_draft_material_requests_locked(pp, warnings):
    def k4(item_code, warehouse, sales_order, mr_type):
        return (_mr_item_key(item_code, warehouse, sales_order), mr_type or "")

    # ---- required qty per key (plan-row UOM) ----
    required = defaultdict(float)
    plan_row = {}
    for d in pp.mr_items or []:
        key = k4(d.item_code, d.warehouse, d.sales_order, _plan_row_mr_type(d))
        required[key] += flt(d.quantity)
        plan_row.setdefault(key, d)

    # ---- existing MR lines of this plan (never lines without production_plan) ----
    lines = frappe.db.sql(
        """
        select mri.name, mri.parent, mri.idx, mri.docstatus, mri.item_code, mri.warehouse,
            mri.sales_order, mri.qty, mri.uom, mri.conversion_factor,
            mr.material_request_type, mr.customer, mr.creation as mr_creation
        from `tabMaterial Request Item` mri
        inner join `tabMaterial Request` mr on mr.name = mri.parent
        where mri.production_plan = %s and mri.docstatus < 2
        order by mr.creation desc, mri.idx desc
        """,
        (pp.name,),
        as_dict=True,
    )
    if not lines and not required:
        return

    submitted = defaultdict(float)
    drafts = defaultdict(list)
    for ln in lines:
        key = k4(ln.item_code, ln.warehouse, ln.sales_order, ln.material_request_type)
        row = plan_row.get(key)
        ratio = _uom_ratio(ln.uom, ln.conversion_factor,
                           row.uom if row else ln.uom, row.conversion_factor if row else ln.conversion_factor)
        ln.ratio = ratio
        ln.plan_qty = flt(ln.qty) * ratio
        if ln.docstatus == 1:
            submitted[key] += ln.plan_qty
        else:
            drafts[key].append(ln)

    # ---- submitted MRs: same type first, then leftover of other types (warn) ----
    excess = {}
    for key in set(required) | set(submitted):
        ex = flt(submitted.get(key, 0) - required.get(key, 0), 6)
        if ex > 0:
            excess[key] = ex
    applied = defaultdict(float)
    for key in sorted(required, key=str):
        deficit = flt(required[key] - submitted.get(key, 0), 6)
        if deficit <= 0:
            continue
        for okey in list(excess):
            if okey[0] != key[0] or okey[1] == key[1] or excess[okey] <= 0:
                continue
            take = min(deficit, excess[okey])
            excess[okey] -= take
            deficit -= take
            applied[key] += take
            warnings.append(
                _("{0}: {1} of {2} already requested on a submitted {3} Material Request is counted against the {4} requirement.").format(
                    key[0][0], flt(take, 3), key[0][0], okey[1] or "-", key[1] or "-")
            )
            if deficit <= 0:
                break
    for okey, ex in excess.items():
        if ex > 0:
            warnings.append(
                _("{0} ({1}): submitted Material Requests exceed the plan by {2}. Reported only, nothing changed.").format(
                    okey[0][0], okey[1] or "-", flt(ex, 3))
            )

    # ---- per key: what the drafts should add up to ----
    changes = defaultdict(list)  # MR name -> list of ops
    for key in set(required) | set(drafts):
        target = max(flt(required.get(key, 0) - submitted.get(key, 0) - applied.get(key, 0), 6), 0)
        dl = drafts.get(key, [])
        current = flt(sum(l.plan_qty for l in dl), 6)
        if flt(current - target, 6) > 0:
            over = current - target
            for ln in dl:  # newest MR first
                if over <= 0:
                    break
                cut = min(ln.plan_qty, over)
                over -= cut
                new_plan = ln.plan_qty - cut
                if flt(new_plan, 6) <= 0:
                    changes[ln.parent].append({"op": "remove", "line": ln})
                else:
                    new_qty = _round_for_uom(new_plan / ln.ratio, ln.uom, up=True)
                    changes[ln.parent].append({"op": "set", "line": ln, "qty": new_qty})
        elif flt(target - current, 6) > 0:
            need = target - current
            if dl:
                ln = dl[0]
                new_qty = _round_for_uom((ln.plan_qty + need) / ln.ratio, ln.uom, up=True)
                changes[ln.parent].append({"op": "set", "line": ln, "qty": new_qty})
            else:
                row = plan_row.get(key)
                mr_name = _find_matching_draft_mr(pp, key, row) if row else None
                if mr_name:
                    changes[mr_name].append({"op": "add", "row": row, "qty": _round_for_uom(need, row.uom, up=True)})
                # else: left pending so the Create > Material Request button shows

    # ---- apply per MR, each inside a savepoint ----
    # Save Drafts that only lose qty first, then the ones that gain qty.
    def _gains(ops):
        return any(o["op"] == "add" or (o["op"] == "set" and flt(o["qty"]) > flt(o["line"].qty)) for o in ops)

    ordered = sorted(changes.items(), key=lambda kv: _gains(kv[1]))
    for i, (mr_name, ops) in enumerate(ordered):
        _apply_draft_mr_changes(pp, mr_name, ops, warnings, f"pp_mr_sync_{i}")


def _find_matching_draft_mr(pp, key, row):
    (item_code, warehouse, sales_order), mr_type = key[0], key[1]
    customer = frappe.get_cached_value("Item", row.item_code, "customer") or ""
    rows = frappe.db.sql(
        """
        select distinct mr.name, mr.creation
        from `tabMaterial Request Item` mri
        inner join `tabMaterial Request` mr on mr.name = mri.parent
        where mri.production_plan = %s and mr.docstatus = 0
            and mr.material_request_type = %s and ifnull(mr.customer, '') = %s
            and ifnull(mri.sales_order, '') = %s
        order by mr.creation desc
        """,
        (pp.name, mr_type, customer, sales_order or ""),
    )
    return rows[0][0] if rows else None


def _apply_draft_mr_changes(pp, mr_name, ops, warnings, savepoint):
    try:
        doc = frappe.get_doc("Material Request", mr_name)
        if doc.docstatus != 0:
            warnings.append(_("{0} is not a Draft, skipped.").format(mr_name))
            return
        if _mr_workflow_blocks_edit(doc):
            warnings.append(_("{0} is not in the initial workflow state, skipped.").format(mr_name))
            return

        removed = [o for o in ops if o["op"] == "remove"]
        for o in removed:
            ref = _mr_line_is_referenced(o["line"].name)
            if ref:
                warnings.append(_("{0}: line {1} is used in {2}, so {0} was not changed.").format(
                    mr_name, o["line"].item_code, ref))
                return
        if removed and len(removed) >= len(doc.items):
            doc.add_comment("Comment", _("Production Plan {0} update: every line of this Draft would be removed. Not changed, please review and delete it manually if it is no longer needed.").format(pp.name))
            warnings.append(_("{0}: all lines are no longer needed by the plan. The Draft was kept, please review it.").format(mr_name))
            return

        notes = []
        for o in ops:
            if o["op"] == "set":
                child = next((c for c in doc.items if c.name == o["line"].name), None)
                if not child:
                    continue
                old = flt(child.qty)
                child.qty = o["qty"]
                child.stock_qty = flt(o["qty"]) * (flt(child.conversion_factor) or 1)
                notes.append(f"{child.item_code}: {flt(old, 3)} -> {flt(o['qty'], 3)}")
            elif o["op"] == "remove":
                child = next((c for c in doc.items if c.name == o["line"].name), None)
                if child:
                    notes.append(f"{child.item_code}: {flt(child.qty, 3)} -> removed")
                    doc.remove(child)
            elif o["op"] == "add":
                doc.append("items", _new_mr_line(pp, o["row"], doc.material_request_type, o["qty"]))
                notes.append(f"{o['row'].item_code}: added {flt(o['qty'], 3)}")
        if not notes:
            return

        frappe.db.savepoint(savepoint)
        try:
            doc.flags.ignore_permissions = True
            doc.flags.pp_draft_mr_sync = True
            if any(o["op"] == "add" for o in ops):
                doc.run_method("set_missing_values")
            doc.save()
            doc.add_comment(
                "Comment",
                _("Updated by Production Plan {0} (Get Update): {1}").format(pp.name, "; ".join(notes)),
            )
        except Exception:
            frappe.db.rollback(save_point=savepoint)
            frappe.log_error(title=f"Draft MR sync failed for {mr_name}", message=frappe.get_traceback())
            warnings.append(_("{0} could not be updated, see Error Log.").format(mr_name))
    except Exception:
        frappe.log_error(title=f"Draft MR sync failed for {mr_name}", message=frappe.get_traceback())
        warnings.append(_("{0} could not be updated, see Error Log.").format(mr_name))


def _new_mr_line(pp, item, material_request_type, qty):
    from frappe.utils import add_days, getdate, nowdate

    item_doc = frappe.get_cached_doc("Item", item.item_code)
    return {
        "item_code": item.item_code,
        "from_warehouse": item.from_warehouse if material_request_type == "Material Transfer" else None,
        "qty": qty,
        "schedule_date": getdate(item.schedule_date or add_days(nowdate(), cint(item_doc.lead_time_days))),
        "warehouse": item.warehouse,
        "sales_order": item.sales_order,
        "production_plan": pp.name,
        "material_request_plan_item": item.name,
        "custom_drawing_no": item.custom_drawing_no,
        "custom_drawing_rev_no": item.custom_drawing_rev_no,
        "custom_pattern_drawing_no": item.custom_pattern_drawing_no,
        "custom_pattern_drawing_rev_no": item.custom_pattern_drawing_rev_no,
        "custom_purchase_specification_no": item.custom_purchase_specification_no,
        "custom_purchase_specification_rev_no": item.custom_purchase_specification_rev_no,
        "project": frappe.db.get_value("Sales Order", item.sales_order, "project") if item.sales_order else None,
    }


@frappe.whitelist()
def get_update_for_submitted_pp(docname):
    status = frappe.db.get_value("Production Plan", docname, "status")
    if status == "Completed":
        frappe.throw(_("Cannot update a Completed Production Plan."))

    pp = frappe.get_doc("Production Plan", docname)
    pp.check_permission("write")
    warnings = []
    validate_work_orders_before_update(pp.name)
    was_submitted = pp.docstatus == 1

    # Track all existing bins before update to ensure removed items are recalculated
    old_bins = set()
    for d in (pp.mr_items or []):
        if getattr(d, "item_code", None) and getattr(d, "warehouse", None):
            old_bins.add((d.item_code, d.warehouse))
    for d in (pp.sub_assembly_items or []):
        if getattr(d, "production_item", None) and getattr(d, "fg_warehouse", None):
            old_bins.add((d.production_item, d.fg_warehouse))
    for d in (pp.po_items or []):
        if getattr(d, "item_code", None) and getattr(d, "warehouse", None):
            old_bins.add((d.item_code, d.warehouse))

    # --- Step 2 & 3: Set status Close / Docstatus 0 ---
    if was_submitted:
        pp.set_status(close=True, update_bin=True)
        pp.db_set("docstatus", 0, update_modified=False)
        pp.reload()
        pp.flags.ignore_validate = True
        pp.flags.ignore_validate_update_after_submit = True
        pp.flags.ignore_permissions = True

    # All in-memory mutations happen first — nothing is written to DB yet.
    captured = _capture_original_data_if_needed(pp)

    # --- Step 4: Fetch Assembly Update (FG qty/item_code sync from SO) ---
    changed = _sync_planned_qty_from_sales_orders(pp)

    # --- Step 5: Uncheck "Consider Projected Qty" checkboxes for
    # Sub Assembly (skip_available_sub_assembly_item) and Raw Material
    # (ignore_existing_ordered_qty), caching originals so we can restore
    # them exactly — including None, so don't coerce with `or 0` here. ---
    checkbox_cache = {
        "skip_available_sub_assembly_item": pp.get("skip_available_sub_assembly_item"),
        "ignore_existing_ordered_qty": pp.get("ignore_existing_ordered_qty"),
    }
    pp.skip_available_sub_assembly_item = 0
    pp.ignore_existing_ordered_qty = 1

    # --- Step 6: Fetch Sub Assembly updates (unfiltered by projected qty) ---
    pp.get_sub_assembly_items()

    # --- Step 7: Fetch Raw Material updates (unfiltered by existing ordered qty) ---
    warehouses = _get_default_transfer_warehouses(pp)
    items = get_items_for_material_requests(pp.as_json(), warehouses=warehouses or None)
    pp.set("mr_items", [])
    for d in items:
        pp.append("mr_items", d)

    # --- Step 8: Revert checkbox state from cache ---
    pp.skip_available_sub_assembly_item = checkbox_cache["skip_available_sub_assembly_item"]
    pp.ignore_existing_ordered_qty = checkbox_cache["ignore_existing_ordered_qty"]

    # Clear both modification flags in a single UPDATE instead of two.
    pp.production_plan_updated = 1
    pp.work_order_updated = 1
    frappe.db.set_value(
        "Production Plan", pp.name,
        {"bom_modification": "", "sales_order_modification": ""},
        update_modified=False,
    )
    pp.bom_modification = ""
    pp.sales_order_modification = ""

    # --- Step 9: Save (persists the reverted checkbox values, not the
    # temporary 0/0 used for fetching) ---
    pp.calculate_total_planned_qty()
    pp.calculate_total_produced_qty()
    pp.save(ignore_permissions=True)

    _flag_work_orders_for_update(pp.name)

    # --- Step 10: Submit ---
    if was_submitted:
        pp.submit()
        create_wo_po_tasks_on_gate_update(pp)

    # --- Step 11: Set status Re-open ---
    pp.set_status(close=False, update_bin=True)

    # Recalculate values for all affected bins (both old and new)
    from erpnext.stock.utils import get_bin
    new_bins = set()
    for d in (pp.mr_items or []):
        if getattr(d, "item_code", None) and getattr(d, "warehouse", None):
            new_bins.add((d.item_code, d.warehouse))
    for d in (pp.sub_assembly_items or []):
        if getattr(d, "production_item", None) and getattr(d, "fg_warehouse", None):
            new_bins.add((d.production_item, d.fg_warehouse))
    for d in (pp.po_items or []):
        if getattr(d, "item_code", None) and getattr(d, "warehouse", None):
            new_bins.add((d.item_code, d.warehouse))

    for item_code, warehouse in (old_bins | new_bins):
        try:
            stock_bin = get_bin(item_code, warehouse)
            if stock_bin:
                stock_bin.recalculate_values()
        except Exception:
            frappe.log_error(
                title=f"Failed to recalculate bin for {item_code} in {warehouse}",
                message=frappe.get_traceback(),
            )
    
    # --- Step 12: Update new mr_items ref in Material Request Items ---
    relinked = 0
    try:
        pp.reload()  # final child row names after save/submit
        relinked = _update_mri_ref_in_material_requests(pp)
    except Exception:
        frappe.log_error(
            title=f"MRI ref update failed for {pp.name}",
            message=frappe.get_traceback(),
        )
        warnings.append(_("Material Request links could not be refreshed, see Error Log."))

    # --- Step 12b: update Draft Material Requests (qty, new / removed items) ---
    warnings.extend(_sync_draft_material_requests(pp))

    # --- Step 13: Propagate drawing updates to Material Requests and flag POs ---
    try:
        _propagate_drawings_from_pp_to_mr_and_po(pp)
    except Exception:
        frappe.log_error(
            title=f"Drawing propagation to MR and PO failed for {pp.name}",
            message=frappe.get_traceback(),
        )
        warnings.append(_("Drawing updates could not be passed to Material Requests / Purchase Orders, see Error Log."))

    # frappe.db.commit()
    return {
        "success": True,
        "planned_qty_updated": changed,
        "original_data_captured_now": captured,
        "mr_items_relinked": relinked,
        "warnings": warnings,
    }


def _update_mri_ref_in_material_requests(pp):
    """
    After the PP update, re-point Material Request Item.material_request_plan_item
    to the fresh pp.mr_items rows.

    Pass 1: production_plan + item_code + MR type (so Purchase and
            Material Transfer rows of the same item don't get mixed up).
    Pass 2: any MR item whose ref is still stale (no matching row in the PP,
            e.g. the Transfer row no longer exists after the update) falls
            back to the same item_code, any type, so every ref stays valid
            and the MR can be cancelled.
    """
    updated = 0
    rows = pp.get("mr_items") or []
    valid = {r.name: r for r in rows}

    # ---------- Pass 1: item_code + MR type ----------
    for row in rows:
        if not row.item_code:
            continue

        mr_items = frappe.get_all(
            "Material Request Item",
            filters={
                "production_plan": pp.name,
                "item_code": row.item_code,
                "docstatus": ["<", 2],
            },
            fields=["name", "parent", "material_request_plan_item"],
        )
        if not mr_items:
            continue

        # MR type of each parent MR, to separate Purchase / Transfer rows
        types = {
            d.name: d.material_request_type
            for d in frappe.get_all(
                "Material Request",
                filters={"name": ["in", list({m.parent for m in mr_items})]},
                fields=["name", "material_request_type"],
            )
        }

        for m in mr_items:
            if row.get("material_request_type") and types.get(m.parent) != row.material_request_type:
                continue
            if m.material_request_plan_item == row.name:
                continue  # already correct

            frappe.db.set_value(
                "Material Request Item",
                m.name,
                "material_request_plan_item",
                row.name,
                update_modified=False,
            )
            updated += 1

    # ---------- Pass 2: stale refs -> same item_code, any type ----------
    stale = frappe.get_all(
        "Material Request Item",
        filters={"production_plan": pp.name, "docstatus": ["<", 2]},
        fields=["name", "item_code", "material_request_plan_item"],
    )
    for m in stale:
        if m.material_request_plan_item in valid:
            continue  # already points to a live row

        candidates = [r for r in rows if r.item_code == m.item_code]
        if not candidates:
            continue  # item not in the PP anymore, leave as is

        frappe.db.set_value(
            "Material Request Item",
            m.name,
            "material_request_plan_item",
            candidates[0].name,
            update_modified=False,
        )
        updated += 1

    return updated


def _propagate_drawings_from_pp_to_mr_and_po(pp):
    """
    Propagate the 6 drawing/specification fields from updated Production Plan mr_items
    to linked Material Request Items, and flag downstream Purchase Orders (bom_modification = 1).
    """
    DRAWING_FIELDS = (
        "custom_drawing_no",
        "custom_drawing_rev_no",
        "custom_pattern_drawing_no",
        "custom_pattern_drawing_rev_no",
        "custom_purchase_specification_no",
        "custom_purchase_specification_rev_no",
    )
    rows = pp.get("mr_items") or []
    if not rows:
        return

    # Map fresh PP mr_items by name and by item_code
    pp_rows_by_name = {r.name: r for r in rows}
    pp_rows_by_item = {}
    for r in rows:
        if r.item_code and r.item_code not in pp_rows_by_item:
            pp_rows_by_item[r.item_code] = r

    # Fetch all active Material Request Items linked to this Production Plan
    mr_items = frappe.get_all(
        "Material Request Item",
        filters={
            "production_plan": pp.name,
            "docstatus": ["<", 2],
        },
        fields=["name", "parent", "item_code", "material_request_plan_item", *DRAWING_FIELDS],
    )
    if not mr_items:
        return

    updated_mri_names = []
    touched_mr_parents = set()

    for m in mr_items:
        # Match by material_request_plan_item if possible, fallback to item_code
        source_row = pp_rows_by_name.get(m.material_request_plan_item) or pp_rows_by_item.get(m.item_code)
        if not source_row:
            continue

        updates = {}
        for f in DRAWING_FIELDS:
            new_val = source_row.get(f)
            curr_val = m.get(f)
            if new_val is not None and (curr_val or "") != (new_val or ""):
                updates[f] = new_val

        if updates:
            frappe.db.set_value("Material Request Item", m.name, updates, update_modified=False)
            updated_mri_names.append(m.name)
            touched_mr_parents.add(m.parent)

    # For touched MR parents, add timeline comment and bump modified
    for mr_name in touched_mr_parents:
        frappe.db.set_value("Material Request", mr_name, "modified", frappe.utils.now(), update_modified=False)
        try:
            mr_doc = frappe.get_doc("Material Request", mr_name)
            mr_doc.add_comment("Info", _("Drawing and specification fields updated from Production Plan {0}").format(pp.name))
        except Exception:
            pass

    # Flag downstream Purchase Orders linked to these updated Material Request Items
    if updated_mri_names:
        po_items = frappe.get_all(
            "Purchase Order Item",
            filters={
                "material_request_item": ["in", updated_mri_names],
                "docstatus": ["<", 2],
            },
            fields=["parent"],
            distinct=True,
        )
        for poi in po_items:
            po_name = poi.parent
            frappe.db.set_value("Purchase Order", po_name, "bom_modification", 1, update_modified=False)
            frappe.db.set_value("Purchase Order", po_name, "modified", frappe.utils.now(), update_modified=False)
            try:
                po_doc = frappe.get_doc("Purchase Order", po_name)
                po_doc.add_comment(
                    "Info",
                    _("Flagged for BOM drawing update (Get Update) following Production Plan {0} update.").format(pp.name)
                )
            except Exception:
                pass

# @frappe.whitelist()
# def get_update_for_submitted_pp(docname):
#     pp = frappe.get_doc("Production Plan", docname)
#     validate_work_orders_before_update(pp.name)
#     was_submitted = pp.docstatus == 1

#     if was_submitted:
#         pp.db_set("docstatus", 0, update_modified=False)
#         pp.reload()

#         pp.flags.ignore_permissions = True

#     captured = _capture_original_data_if_needed(pp)
#     changed = _sync_planned_qty_from_sales_orders(pp)

#     # get_sub_assembly_items() reads pp.po_items in memory — no save needed first.
#     pp.get_sub_assembly_items()

#     # Clear both modification flags in a single UPDATE instead of two.
#     pp.production_plan_updated = 1
#     frappe.db.set_value(
#         "Production Plan", pp.name,
#         {"bom_modification": "", "sales_order_modification": ""},
#         update_modified=False,
#     )
#     pp.bom_modification = ""
#     pp.sales_order_modification = ""

#     warehouses = _get_default_transfer_warehouses(pp)
#     items = get_items_for_material_requests(pp.as_json(), warehouses=warehouses or None)

#     # Merge instead of wipe-and-rebuild: existing rows keep their original
#     # `name` (and therefore stay correctly linked to any Material Request
#     # already created against them). See _merge_mr_items() for details.
#     _merge_mr_items(pp, items)

#     pp.save(ignore_permissions=True)

#     # flag all non-cancelled linked Work Orders for update
#     _flag_work_orders_for_update(pp.name)

#     if was_submitted:
#         pp.submit()
#         create_wo_po_tasks_on_gate_update(pp)

#     # Auto-creation of Material Requests has been intentionally removed from
#     # this flow. MR creation now happens ONLY via the explicit "Create
#     # Material Request" button -> create_material_request_for_pending_items().

#     return {
#         "success": True,
#         "planned_qty_updated": changed,
#         "original_data_captured_now": captured,
#     }




# Fields we never overwrite when updating an existing mr_items row in place —
# these are either system-managed or identity fields, and must be left alone.
_MR_ITEM_PROTECTED_FIELDS = {
    "name", "idx", "doctype", "parent", "parentfield", "parenttype",
    "owner", "creation", "modified", "modified_by", "docstatus",
    "material_request_plan_item",
}


def _merge_mr_items(pp, new_items):
    """
    Merge freshly recomputed mr_items into pp.mr_items WITHOUT wiping the
    table. This replaces the old "pp.set('mr_items', []) + re-append"
    approach, which destroyed and recreated every row on every call —
    handing each row a brand-new `name` and silently orphaning the link to
    any Material Request already created against it (root cause of the
    duplicate-MR bug).

    Matching key: (item_code, warehouse) — same key used by
    _get_pending_mr_rows() / _get_already_requested_keys().

    Rules:
    1. Existing row, still needed (key present in new_items)
       -> update its fields IN PLACE. Same object, same `name`, so any
          existing Material Request link stays valid.
    2. Existing row, no longer needed, NO Material Request created yet
       -> safe to drop.
    3. Existing row, no longer needed, but a Material Request WAS already
       created against it
       -> keep the row untouched. We never delete a row that a live MR
          still references, even if recompute says it's no longer required —
          that MR is a real document already in the system.
    4. Genuinely new item (key not in existing rows)
       -> appended as a new row (this is the only case where a new `name`
          is expected/correct, because there was nothing to preserve).
    """
    already_requested_keys = _get_already_requested_keys(pp)

    existing_rows = list(pp.mr_items or [])
    existing_by_key = {}
    for row in existing_rows:
        existing_by_key.setdefault(_mr_item_key(row), []).append(row)

    new_by_key = {}
    for d in new_items:
        key = (d.get("item_code"), d.get("warehouse"), d.get("sales_order"),d.get("parent"))
        new_by_key.setdefault(key, []).append(d)

    kept_rows = []
    dropped_with_live_mr = []  # for an optional heads-up message to the user

    for key, rows in existing_by_key.items():
        new_matches = new_by_key.pop(key, [])

        for i, row in enumerate(rows):
            if i < len(new_matches):
                # Rule 1: still needed -> update in place, same `name`.
                new_data = new_matches[i]
                for fieldname, value in new_data.items():
                    if fieldname not in _MR_ITEM_PROTECTED_FIELDS:
                        row.set(fieldname, value)
                kept_rows.append(row)
            elif key in already_requested_keys:
                # Rule 3: no longer needed but MR already exists -> keep as-is.
                kept_rows.append(row)
                dropped_with_live_mr.append(row.item_code)
            # else Rule 2: no longer needed, no MR yet -> drop (don't append).

    # Rule 4: anything left in new_by_key is genuinely new.
    remaining_new = [d for items_ in new_by_key.values() for d in items_]

    pp.set("mr_items", kept_rows)
    for d in remaining_new:
        pp.append("mr_items", d)

    # Renumber idx cleanly since rows may have been dropped/reordered.
    for i, row in enumerate(pp.mr_items, start=1):
        row.idx = i

    if dropped_with_live_mr:
        frappe.msgprint(
            _(
                "Note: {0} no longer appear required by the current plan, "
                "but a Material Request already exists for them, so they "
                "were kept as-is."
            ).format(", ".join(dropped_with_live_mr)),
            indicator="orange",
            alert=True,
        )

def _normalize(value):
    """
    Treat None, False, and blank identically, and strip whitespace, so key
    matching can't silently break just because one side has None and the
    other has "" for the same logical value.
    """
    return (value or "").strip()


def _mr_item_key(item_code, warehouse,sales_order):
    """
    Match key linking a Production Plan required-item row to Material
    
    """
    return (_normalize(item_code), _normalize(warehouse),_normalize(sales_order))


def _pp_has_draft_mr(pp_name):
    return bool(
        frappe.db.exists(
            "Material Request Item", {"production_plan": pp_name, "docstatus": 0}
        )
    )


def _is_pp_in_scope(pp):
    """
    True only for submitted plans that were updated (original_data /
    production_plan_updated) or that have a linked Draft MR line. Any other
    plan keeps the standard ERPNext Material Request behaviour.
    """
    if cint(pp.docstatus) != 1:
        return False
    if cint(pp.get("original_data")) or cint(pp.get("production_plan_updated")):
        return True
    return _pp_has_draft_mr(pp.name)


def _plan_row_mr_type(d):
    """Same type rule as make_material_request: row type, else item default."""
    mr_type = d.get("material_request_type")
    if not mr_type and d.get("item_code"):
        mr_type = frappe.get_cached_value(
            "Item", d.item_code, "default_material_request_type"
        )
    return mr_type or ""


def _get_requested_qty_pools(pp, in_scope):
    """
    Returns (submitted_pools, draft_pools), each a dict
    ((item_code, warehouse, sales_order), material_request_type) -> qty on
    non-cancelled Material Request Items linked to this plan, plus legacy
    lines (no production_plan, matched by sales order) when the plan is in
    scope.
    """
    pools = defaultdict(float)
    draft_pools = defaultdict(float)

    rows = frappe.db.sql(
        """
        select mri.item_code, mri.warehouse, mri.sales_order, mri.qty, mri.docstatus,
            mr.material_request_type
        from `tabMaterial Request Item` mri
        inner join `tabMaterial Request` mr on mr.name = mri.parent
        where mri.production_plan = %s and mri.docstatus != 2
        """,
        (pp.name,),
        as_dict=True,
    )

    # Fallback for legacy data where production_plan wasn't stamped on the MR Item.
    sales_orders = {d.get("sales_order") for d in (pp.mr_items or []) if d.get("sales_order")}
    if in_scope and sales_orders:
        rows += frappe.db.sql(
            """
            select mri.item_code, mri.warehouse, mri.sales_order, mri.qty, mri.docstatus,
                mr.material_request_type
            from `tabMaterial Request Item` mri
            inner join `tabMaterial Request` mr on mr.name = mri.parent
            where mri.sales_order in %s
                and (mri.production_plan is null or mri.production_plan = '')
                and mri.docstatus != 2
            """,
            (tuple(sales_orders),),
            as_dict=True,
        )

    for r in rows:
        key = _mr_item_key(r.item_code, r.warehouse, r.sales_order)
        target = draft_pools if r.docstatus == 0 else pools
        target[(key, r.material_request_type or "")] += flt(r.qty)
    return pools, draft_pools


def _get_pending_mr_rows(pp):
    """
    Return mr_items rows still pending, with `quantity` overridden to the
    *remaining* qty only.

    Qty is matched in two passes per (item, warehouse, sales order): first
    against requested qty of the same Material Request type, then leftover
    qty of other types against rows still pending, so a type change does not
    create a duplicate.

    NOTE: pp.mr_items is Material Request Plan Item, whose qty field is
    named `quantity` (not `qty`).
    """
    if not pp.mr_items:
        return []

    pools, draft_pools = _get_requested_qty_pools(pp, _is_pp_in_scope(pp))
    precision = 6  # tolerance for float rounding noise
    rows = list(pp.mr_items)
    keys = [_mr_item_key(d.item_code, d.warehouse, d.sales_order) for d in rows]
    remaining = [flt(d.quantity) for d in rows]
    consumed = [0.0] * len(rows)

    # Pass 1: same type, submitted first, then Draft (Draft qty counts only
    # against the same type, Get Update keeps Drafts in step with the plan)
    for i, d in enumerate(rows):
        pool_key = (keys[i], _plan_row_mr_type(d))
        for src in (pools, draft_pools):
            take = min(remaining[i], src.get(pool_key, 0))
            if take > 0:
                src[pool_key] -= take
                remaining[i] -= take
                consumed[i] += take

    # Pass 2: leftover of other types (submitted Material Requests only)
    for i, d in enumerate(rows):
        if flt(remaining[i], precision) <= 0:
            continue
        for pool_key in list(pools):
            if pool_key[0] != keys[i] or pools[pool_key] <= 0:
                continue
            take = min(remaining[i], pools[pool_key])
            pools[pool_key] -= take
            remaining[i] -= take
            consumed[i] += take
            if flt(remaining[i], precision) <= 0:
                break

    pending_rows = []
    for i, d in enumerate(rows):
        pending_qty = flt(remaining[i], precision)
        if pending_qty > 0:
            pending_row = frappe._dict(d.as_dict())
            pending_row.quantity = pending_qty
            pending_row.total_required_qty = d.quantity
            pending_row.already_requested_qty = consumed[i]
            pending_rows.append(pending_row)

    return pending_rows

@frappe.whitelist()
def get_pending_mr_items(docname):
    """
    Used by the client script on refresh to decide whether to show the
    Create > Material Request button, and to show accurate pending qty.
    `in_scope` tells the client whether the new flow applies to this plan.
    """
    pp = frappe.get_doc("Production Plan", docname)
    pending_rows = _get_pending_mr_rows(pp)

    return {
        "pending_count": len(pending_rows),
        "pending_items": [
            f"{d.item_code} ({d.quantity})" for d in pending_rows
        ],
        "in_scope": 1 if _is_pp_in_scope(pp) else 0,
    }

@frappe.whitelist()
def create_material_request_for_pending_items(docname, submit_material_request=1):
    """
    Explicit button action: check every raw material row in mr_items,
    and create one Material Request covering only the genuinely pending
    quantity — not the full row qty.

    Qty-aware: if a row's required qty was increased by a BOM modification
    after a partial MR was already created (e.g. required qty 5 -> 10,
    MR already exists for 5), only the remaining shortfall (5) is requested
    here. `_get_pending_mr_rows()` is responsible for that qty math; this
    function just trusts the `.qty` it returns on each row and passes it
    straight through to make_material_request().

    Guarded against double-click / concurrent-request races with a
    short-lived cache lock per Production Plan.
    """
    submit_material_request = cint(submit_material_request) if submit_material_request is not None else 1
    lock_key = f"pp_mr_create_lock::{docname}"

    if frappe.cache().get_value(lock_key):
        frappe.throw(_("Material Request creation is already in progress for this Production Plan. Please wait."))

    frappe.cache().set_value(lock_key, 1, expires_in_sec=60)

    try:
        pp = frappe.get_doc("Production Plan", docname)

        if pp.status in ("Closed", "Completed", "Cancelled"):
            frappe.throw(_("Cannot create Material Request for a {0} Production Plan.").format(pp.status))
        if pp.get("bom_modification") or pp.get("sales_order_modification"):
            frappe.throw(_("A BOM or Sales Order modification is pending. Please use Get Update first."))

        # Re-fetch pending rows fresh inside the lock, not from any
        # earlier client-side snapshot, so a concurrent update to mr_items
        # (or an MR created by someone else moments ago) is reflected here.
        pending_rows = _get_pending_mr_rows(pp)
        if not pending_rows:
            return {
                "created": False,
                "items": [],
                "message": _("Material Request has already been created for all items."),
            }

        original_mr_items = pp.mr_items

        try:
            # pending_rows already has `.qty` overridden to the remaining
            # (shortfall) qty by _get_pending_mr_rows() — e.g. required 10,
            # already requested 5 -> qty here is 5, not 10. We swap mr_items
            # to just these rows and reuse the standard make_material_request()
            # flow — same one the stock "Create > Material Request" button
            # calls — so it requests exactly the shortfall qty per row.
            pp.set("mr_items", pending_rows)
            pp.submit_material_request = submit_material_request
            pp.flags.pending_mr_flow = True  # stops make_material_request re-routing here
            pp.make_material_request()
            
        except Exception as e:
            frappe.log_error(
                "Manual MR Creation Error",
                f"Error creating MR for pending items in PP {pp.name}: {str(e)}"
            )
            frappe.throw(_("Could not create Material Request: {0}").format(str(e)))
        finally:
            # Restore full mr_items in memory; nothing else needs re-saving on
            # pp itself since make_material_request() persists the new MR
            # document separately. pp itself is never saved in this flow.
            pp.set("mr_items", original_mr_items)

        # Report actual requested qty per item, not just item codes, so the
        # success message reflects the real (possibly partial) quantities.
        created_items = [
            f"{d.item_code} ({d.quantity})" for d in pending_rows if d.item_code
        ]
        # Check if all pending MR rows have been fulfilled; if so, clear production_plan_updated flag
        remaining_pending = _get_pending_mr_rows(pp)
        if not remaining_pending:
            frappe.db.set_value("Production Plan", pp.name, "production_plan_updated", 0, update_modified=False)

        action_label = _("created and submitted") if submit_material_request else _("created")

        return {
            "created": True,
            "items": created_items,
            "message": _("Material Request {0} for: {1}").format(action_label, ", ".join(created_items)),
        }
    finally:
        frappe.cache().delete_value(lock_key)

def _flag_work_orders_for_update(production_plan):
    """Mark linked Work Orders as needing a sync, in a single bulk UPDATE."""
    work_orders = frappe.get_all(
        "Work Order",
        filters={"production_plan": production_plan, "docstatus": ["!=", 2]},
        pluck="name",
    )
    if not work_orders:
        return

    frappe.db.set_value(
        "Work Order",
        {"name": ["in", work_orders]},
        "modification_status",
        "Yes",
        update_modified=False,
    )
def validate_work_orders_before_update(production_plan):
    """
    Allow updating a Production Plan (via Get Items/Update) only if every
    linked Work Order is still in Draft or Not Started status.

    Allowed:
        - Draft
        - Not Started

    Blocked:
        - Any other status (Started, In Process, Completed, Stopped, Closed, etc.)
    """

    allowed_statuses = ("Draft", "Not Started")

    work_order = frappe.db.get_value(
        "Work Order",
        {
            "production_plan": production_plan,
            "docstatus": ("!=", 2),
            "status": ("not in", allowed_statuses),
        },
        ["name", "status"],
        as_dict=True,
    )

    if work_order:
        frappe.throw(
            _(
                "Production Plan cannot be updated because Work Order <b>{0}</b> is in <b>{1}</b> status."
            ).format(work_order.name, work_order.status),
            title=_("Update Not Allowed"),
        )
# =============================================================================
# Control Tower Dashboard — Modification Status Summary
# =============================================================================

@frappe.whitelist()
def get_modification_status_summary(branch=None, status=None, limit=200):
    """
    Returns one row per non-cancelled Production Plan with its overall
    modification status plus rollup counts for linked Work Orders and MRs.

    Supports branch filter (respects Branch User Permission) and status
    filter matching one of the five overall_status values.
    """
    user = frappe.session.user

    # --- Branch Permission ---
    from generate_item.generate_item.modification_task_utils.modification_task_permission import get_user_branches
    user_branches = get_user_branches(user)

    pp_filters = {"docstatus": ["!=", 2]}  # not cancelled

    if branch:
        pp_filters["branch"] = branch
    elif user_branches:
        pp_filters["branch"] = ["in", user_branches]

    pp_fields = [
        "name", "branch", "sales_order_modification", "bom_modification",
        "production_plan_updated", "original_data", "modified",
    ]

    # Pull all Production Plans in one query
    pp_list = frappe.get_all(
        "Production Plan",
        filters=pp_filters,
        fields=pp_fields,
        limit=limit,
        order_by="modified desc",
    )

    if not pp_list:
        return []

    pp_names = [p.name for p in pp_list]

    # --- Find the primary Sales Order for each PP ---
    pp_so_map = _get_pp_primary_sales_order(pp_names)

    # --- Pull Work Order counts in one grouped query ---
    wo_raw = frappe.db.get_all(
        "Work Order",
        filters={
            "production_plan": ["in", pp_names],
            "docstatus": ["!=", 2],
        },
        fields=["production_plan", "modification_status", "name"],
    )

    # Aggregate WO counts per PP
    wo_counts = {}  # {pp_name: {"total": N, "pending": N}}
    for w in wo_raw:
        pp_name = w.production_plan
        if pp_name not in wo_counts:
            wo_counts[pp_name] = {"total": 0, "pending": 0}
        wo_counts[pp_name]["total"] += 1
        if w.modification_status == "Yes":
            wo_counts[pp_name]["pending"] += 1

    # --- Build rows ---
    result = []
    status_counts = {}  # for summary strip on client side if needed

    for pp in pp_list:
        pp_name = pp.name
        wo = wo_counts.get(pp_name, {"total": 0, "pending": 0})
        wo_total = wo["total"]
        wo_pending = wo["pending"]
        wo_synced = wo_total - wo_pending

        # Compute overall_status per priority rules
        overall_status = _compute_overall_status(pp, wo_pending)

        # If no higher-priority flags, compute MR pending count
        pending_mr_count = 0
        if overall_status in ("Up To Date", "WO Sync Pending"):
            try:
                mr_pending = get_pending_mr_items(pp_name)
                pending_mr_count = mr_pending.get("pending_count", 0) if mr_pending else 0
                if pending_mr_count > 0 and overall_status == "Up To Date":
                    overall_status = "MR Pending"
            except Exception:
                pending_mr_count = 0

        row = {
            "production_plan": pp_name,
            "sales_order": pp_so_map.get(pp_name, ""),
            "branch": pp.branch or "",
            "sales_order_modification": pp.sales_order_modification or "",
            "bom_modification": pp.bom_modification or "",
            "production_plan_updated": pp.production_plan_updated or 0,
            "overall_status": overall_status,
            "wo_total": wo_total,
            "wo_pending": wo_pending,
            "wo_synced": wo_synced,
            "pending_mr_count": pending_mr_count,
            "modified": str(pp.modified) if pp.modified else "",
        }
        result.append(row)

        # Track status counts
        status_counts[overall_status] = status_counts.get(overall_status, 0) + 1

    # --- Server-side status filter ---
    if status and status != "All":
        result = [r for r in result if r["overall_status"] == status]

    return result


@frappe.whitelist()
def get_single_pp_status(docname):
    """
    Lightweight single-row variant for re-fetching one PP's row after
    an action button update. Returns the same shape as one element of
    get_modification_status_summary's list.
    """
    pp = frappe.get_doc("Production Plan", docname)
    if pp.docstatus == 2:
        frappe.throw(_("Cannot fetch status for a cancelled Production Plan."))

    wo_total = frappe.db.count("Work Order", {
        "production_plan": docname,
        "docstatus": ["!=", 2],
    })
    wo_pending = frappe.db.count("Work Order", {
        "production_plan": docname,
        "docstatus": ["!=", 2],
        "modification_status": "Yes",
    })
    wo_synced = wo_total - wo_pending

    overall_status = _compute_overall_status(pp, wo_pending)

    pending_mr_count = 0
    if overall_status in ("Up To Date", "WO Sync Pending"):
        try:
            mr_pending = get_pending_mr_items(docname)
            pending_mr_count = mr_pending.get("pending_count", 0) if mr_pending else 0
            if pending_mr_count > 0 and overall_status == "Up To Date":
                overall_status = "MR Pending"
        except Exception:
            pending_mr_count = 0

    pp_so_map = _get_pp_primary_sales_order([docname])

    return {
        "production_plan": docname,
        "sales_order": pp_so_map.get(docname, ""),
        "branch": pp.branch or "",
        "sales_order_modification": pp.sales_order_modification or "",
        "bom_modification": pp.bom_modification or "",
        "production_plan_updated": pp.production_plan_updated or 0,
        "overall_status": overall_status,
        "wo_total": wo_total,
        "wo_pending": wo_pending,
        "wo_synced": wo_synced,
        "pending_mr_count": pending_mr_count,
        "modified": str(pp.modified) if pp.modified else "",
    }


def _compute_overall_status(pp, wo_pending):
    """Priority-ordered status computation (section 2 of build spec)."""
    if pp.sales_order_modification == "YES":
        return "Update Required — Sales Order"
    if pp.bom_modification == "YES":
        return "Update Required — BOM"
    if wo_pending > 0:
        return "WO Sync Pending"
    return "Up To Date"  # MR Pending may override this in caller


def _get_pp_primary_sales_order(pp_names):
    """
    Resolve the primary Sales Order for each Production Plan by looking
    at po_items. Returns a dict {pp_name: sales_order}.
    """
    if not pp_names:
        return {}

    ppi = frappe.get_all(
        "Production Plan Item",
        filters={"parent": ["in", pp_names]},
        fields=["parent", "sales_order"],
        order_by="idx asc",
    )

    so_map = {}
    for row in ppi:
        if row.sales_order and row.parent not in so_map:
            so_map[row.parent] = row.sales_order

    return so_map


def on_submit(doc, method=None):
    """
    Hooked to Production Plan on_submit.
    Automatically creates and submits required Work Orders on initial submission.
    """
    auto_create_and_submit_work_orders(doc)


def auto_create_and_submit_work_orders(doc):
    """
    Creates Work Orders for finished goods and sub-assemblies via core make_work_order,
    then automatically submits each newly created Work Order.
    If any creation or submission fails, provides a clear error identifying the affected
    item/Work Order, logs the error, and raises frappe.throw to roll back the entire transaction.
    """
    if not (getattr(doc, "po_items", None) or getattr(doc, "sub_assembly_items", None)):
        return

    # 1. Pre-validation: check that BOM exists and is active for all planned items
    for row in (doc.po_items or []):
        if not getattr(row, "item_code", None):
            continue
        if not getattr(row, "bom_no", None):
            frappe.throw(
                _("Work Order could not be created because required BOM is missing for item {0}.").format(
                    frappe.bold(row.item_code)
                ),
                title=_("Missing BOM")
            )
        bom_active = frappe.db.get_value("BOM", row.bom_no, "is_active")
        if not bom_active:
            frappe.throw(
                _("Work Order could not be created because BOM {0} for item {1} is inactive.").format(
                    frappe.bold(row.bom_no),
                    frappe.bold(row.item_code)
                ),
                title=_("Inactive BOM")
            )

    for row in (doc.sub_assembly_items or []):
        if not getattr(row, "production_item", None):
            continue
        mfg_type = getattr(row, "type_of_manufacturing", None) or "In House"
        if mfg_type not in ("Subcontract", "Material Request"):
            if not getattr(row, "bom_no", None):
                frappe.throw(
                    _("Work Order could not be created because required BOM is missing for sub-assembly item {0}.").format(
                        frappe.bold(row.production_item)
                    ),
                    title=_("Missing BOM")
                )
            bom_active = frappe.db.get_value("BOM", row.bom_no, "is_active")
            if not bom_active:
                frappe.throw(
                    _("Work Order could not be created because BOM {0} for sub-assembly item {1} is inactive.").format(
                        frappe.bold(row.bom_no),
                        frappe.bold(row.production_item)
                    ),
                    title=_("Inactive BOM")
                )

    # 2. Check if all required Work Orders already exist
    existing_wos = frappe.get_all(
        "Work Order",
        filters={"production_plan": doc.name, "docstatus": ["in", [0, 1]]},
        fields=["name", "docstatus", "production_plan_item", "production_plan_sub_assembly_item"]
    )
    existing_fg_refs = {wo.production_plan_item for wo in existing_wos if wo.production_plan_item and not wo.production_plan_sub_assembly_item}
    existing_sa_refs = {wo.production_plan_sub_assembly_item for wo in existing_wos if wo.production_plan_sub_assembly_item}

    fg_covered = all(
        getattr(item, "name", None) in existing_fg_refs
        for item in (doc.po_items or [])
    )
    sa_covered = all(
        getattr(item, "name", None) in existing_sa_refs
        for item in (doc.sub_assembly_items or [])
    )

    # If all items already have Work Orders and all are submitted, nothing to do
    if fg_covered and sa_covered and all(w.docstatus == 1 for w in existing_wos):
        return

    # Ensure doc is the full ProductionPlan instance
    if not hasattr(doc, "make_work_order"):
        doc = frappe.get_doc("Production Plan", doc.name)

    # 3. Create missing Work Orders using existing core method (if not already fully covered)
    if not (fg_covered and sa_covered):
        try:
            doc.make_work_order()
        except Exception as e:
            err_msg = str(e)
            if "All Work Orders already exist" in err_msg:
                pass
            else:
                frappe.log_error(
                    title=f"Work Order Creation Failed: PP {doc.name}",
                    message=frappe.get_traceback()
                )
                reason = _extract_clean_error(e)
                frappe.throw(
                    _("Work Order creation failed for Production Plan {0}. Reason: {1}").format(
                        frappe.bold(doc.name),
                        reason
                    ),
                    title=_("Work Order Creation Failed")
                )

    # 4. Fetch all Work Orders in draft for this Production Plan
    draft_wos = frappe.get_all(
        "Work Order",
        filters={
            "production_plan": doc.name,
            "docstatus": 0
        },
        fields=["name", "production_item", "production_plan_sub_assembly_item"],
        order_by="creation asc"
    )

    if not draft_wos:
        return

    # Sort sub-assembly work orders before finished goods so components submit first
    draft_wos.sort(key=lambda w: 0 if w.production_plan_sub_assembly_item else 1)

    # 5. Automatically submit each draft Work Order
    submitted_wos = []
    for wo_info in draft_wos:
        wo_name = wo_info.name
        prod_item = wo_info.production_item or _("Unknown Item")
        try:
            wo = frappe.get_doc("Work Order", wo_name)
            # Ensure sub-assembly work orders do NOT have production_plan_item set
            if getattr(wo, "production_plan_sub_assembly_item", None) and getattr(wo, "production_plan_item", None):
                wo.production_plan_item = None
                wo.db_set("production_plan_item", None, update_modified=False)
            if not getattr(wo, "wip_warehouse", None) or not getattr(wo, "fg_warehouse", None) or not getattr(wo, "source_warehouse", None):
                from generate_item.utils.work_order import set_work_order_warehouses_by_branch
                set_work_order_warehouses_by_branch(wo)
                wo.save()
            wo.submit()
            submitted_wos.append(wo_name)
        except Exception as e:
            frappe.log_error(
                title=f"Work Order Submission Failed: {wo_name} (PP {doc.name})",
                message=frappe.get_traceback()
            )
            reason = _extract_clean_error(e)
            frappe.throw(
                _("Work Order {0} could not be submitted for item {1}. Reason: {2}").format(
                    frappe.bold(wo_name),
                    frappe.bold(prod_item),
                    reason
                ),
                title=_("Work Order Submission Failed")
            )

    # 6. Inform user of successful creation and submission
    if submitted_wos:
        frappe.msgprint(
            _("Work Orders created and submitted successfully: {0}").format(
                ", ".join([frappe.bold(w) for w in submitted_wos])
            ),
            indicator="green",
            alert=True
        )


def _extract_clean_error(e):
    """
    Extract a user-friendly error reason from an exception and frappe.message_log.
    Clears message_log to prevent duplicate message dialogs.
    """
    import json
    from frappe.utils import strip_html

    msg_text = None
    if getattr(frappe, "message_log", None):
        try:
            last_msg = frappe.message_log[-1]
            if isinstance(last_msg, dict):
                msg_text = last_msg.get("message")
            elif isinstance(last_msg, str):
                try:
                    parsed = json.loads(last_msg)
                    if isinstance(parsed, dict) and "message" in parsed:
                        msg_text = parsed.get("message")
                    else:
                        msg_text = last_msg
                except Exception:
                    msg_text = last_msg
            frappe.message_log.clear()
        except Exception:
            pass

    if not msg_text:
        msg_text = str(e)

    if msg_text:
        return strip_html(str(msg_text)).strip()
    return _("An unexpected validation error occurred.")
