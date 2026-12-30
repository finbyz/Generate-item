from multiprocessing import parent_process

import frappe
from frappe.utils import nowdate
from frappe import _
from erpnext.controllers.status_updater import StatusUpdater
from frappe.utils import flt,cint

@frappe.whitelist()
def create_item_generator_doc(item_code: str | None = None, is_create_with_sales_order: int = 1):
    """Create an Item Generator and return the generated Item code.

    Args:
        item_code: Optional seed/entered code to put on Item Generator.
        is_create_with_sales_order: Marker flag set by SO flow.

    Returns:
        dict: { "item_code": <created_item_code>, "item_generator": <ig_name> }
    """

    # Prepare doc payload
    ig_doc = {
        "doctype": "Item Generator",
        "is_create_with_sales_order": is_create_with_sales_order,
    }
    if item_code:
        # Only set if field exists to avoid schema errors in case of customization
        try:
            if frappe.get_meta("Item Generator").has_field("item_code"):
                ig_doc["item_code"] = item_code
        except Exception:
            # Meta lookup issues should not block creation
            pass

    ig = frappe.get_doc(ig_doc).insert(ignore_permissions=True)

    # Expect Item Generator's own logic to populate created_item_code
    ig.reload()
    created_item_code = getattr(ig, "created_item_code", None)
    if not created_item_code:
        frappe.throw("Item Generator did not generate an Item Code yet.")

    return {
        "item_code": created_item_code,
        "item_generator": ig.name,
    }


# def before_save(doc, method=None):
#     for i in doc.items:
#         if i.rate == 0:
#             frappe.msgprint(
#                 (f"Please enter a valid rate for item in line No. {i.idx}. The rate cannot be 0."),
#                 title=("Invalid Value"),
#                 raise_exception=True
#                 )
#         if i.is_free_item:
#             i.rate = 0;
#             if i.qty == 0:
#                 frappe.throw("Quantity cannot be 0 for free items.")

    

def validate(doc, method):
    for i in doc.items:
        if not i.branch:
            i.branch = doc.branch
        if i.bom_no:
            i.bom_no = ""
    # validate_duplicate_so(doc, method)
    check_warranty(doc)
    validate_retention_percentage(doc)
    validate_commercial_values(doc)
    validate_bank_guarantee_terms(doc)
    from generate_item.utils.bank_guarantee import sync_bank_guarantee
    sync_bank_guarantee(doc)
    from generate_item.utils.manufacturing_clearance import validate_clearance
    validate_clearance(doc)


def validate_retention_percentage(doc):
    """Retention Percentage must be a plain number (0 to 100), no % sign or text.
    SO Approval TAT multiplies the net total by this value."""
    value = next((str(r.value or "").strip() for r in (doc.get("commercial") or [])
                  if r.label == "Retention Percentage"), "")
    if not value:
        # Not mandatory: the Commercial T&C fields may be left blank
        return
    import re
    if not re.fullmatch(r"\d+(\.\d+)?", value) or float(value) > 100:
        frappe.throw(
            frappe._("Retention Percentage must be a number between 0 and 100 without the % sign, for example 5."),
            title=frappe._("Invalid Retention Percentage"),
        )

# Commercial table rows whose value depends on another row, so they are checked separately.
COMMERCIAL_CONDITIONAL = ("Retention Percentage", "ABG Percentage", "PBG Percentage")


def validate_commercial_values(doc):
    """Every Commercial table row needs a value. Exceptions: Retention Percentage is needed only when
    MRB Documents Required is Yes, and ABG / PBG Percentage are handled by validate_bank_guarantee_terms."""
    rows = [r for r in (doc.get("commercial") or []) if r.label]
    by_label = {r.label: r for r in rows}
    missing = [r.label for r in rows
               if r.label not in COMMERCIAL_CONDITIONAL and not str(r.value or "").strip()]
    mrb = by_label.get("MRB Documents Required")
    ret = by_label.get("Retention Percentage")
    mrb_value = str(mrb.value or "").strip() if mrb else ""
    if mrb_value:
        if mrb_value.lower() not in ("yes", "no"):
            frappe.throw(
                frappe._("MRB Documents Required accepts only Yes or No."),
                title=frappe._("Invalid MRB Documents Required"),
            )
        mrb.value = "Yes" if mrb_value.lower() == "yes" else "No"
    if mrb and str(mrb.value or "").strip().lower() == "yes" and ret and not str(ret.value or "").strip():
        missing.append("Retention Percentage (needed when MRB Documents Required is Yes)")
    if missing:
        frappe.throw(
            frappe._("Value is mandatory in the Commercial table for: {0}").format("<br>" + "<br>".join(missing)),
            title=frappe._("Commercial Values Required"),
        )


# ABG / PBG commercial terms: (Required row label, Percentage row label) in the Commercial table.
BG_TERMS = (
    ("ABG Required", "ABG Percentage", "ABG"),
    ("PBG Required", "PBG Percentage", "PBG"),
)


def validate_bank_guarantee_terms(doc):
    """ABG / PBG rows of the Commercial table.
    Required must be Yes or No. When Yes, the percentage is mandatory (more than 0, up to 100,
    plain number). When No or blank, the percentage must be blank. Step 3 (Bank Guarantee table)
    and the BG alerts read these values."""
    import re
    rows = {r.label: r for r in (doc.get("commercial") or []) if r.label}
    for req_label, pct_label, short in BG_TERMS:
        req_row, pct_row = rows.get(req_label), rows.get(pct_label)
        req = str(req_row.value or "").strip() if req_row else ""
        pct = str(pct_row.value or "").strip() if pct_row else ""
        if req and req.lower() not in ("yes", "no"):
            frappe.throw(frappe._("{0} must be Yes or No.").format(req_label), title=frappe._("Invalid {0} Term").format(short))
        if req:
            req_row.value = "Yes" if req.lower() == "yes" else "No"
        if req.lower() == "yes":
            if not re.fullmatch(r"\d+(\.\d+)?", pct) or not (0 < float(pct) <= 100):
                frappe.throw(
                    frappe._("{0} is required when {1} is Yes. Enter a number above 0 and up to 100 without the % sign, for example 10.").format(pct_label, req_label),
                    title=frappe._("{0} Percentage Required").format(short),
                )
        elif pct:
            frappe.throw(
                frappe._("{0} must be blank unless {1} is Yes.").format(pct_label, req_label),
                title=frappe._("{0} Percentage Not Allowed").format(short),
            )


def before_update_after_submit(doc, method=None):
    """Frappe does not run `validate` when an approved Sales Order is edited, so the rules that must also
    hold after approval run here: Bank Guarantee (Finance-only changes, status history) and GAD / QAP clearance."""
    from generate_item.utils.bank_guarantee import sync_bank_guarantee
    from generate_item.utils.manufacturing_clearance import validate_clearance
    sync_bank_guarantee(doc)
    validate_clearance(doc)


def on_update(doc, method):
    for i in doc.items:
        if not i.branch:
            i.branch = doc.branch
        if i.bom_no:
            i.bom_no = ""

def before_save(doc, method=None):
    for i in doc.items:
        if i.is_free_item or i.line_status == "Cancelled":
            i.rate = 0

            if not i.qty or i.qty == 0:
                frappe.throw(f"Quantity cannot be 0 for free item in line No. {i.idx}")

            if i.bom_no:
                i.bom_no = ""

            # Validate that component_of is specified
            # if not i.component_of:
            #     frappe.throw(f"'Component Of' must be set for free item in line No. {i.idx}")
        else:
            # For non-free items, rate must be > 0
            if i.rate == 0:
                frappe.throw(
                    f"Please enter a valid rate for item in line No. {i.idx}. The rate cannot be 0.",
                    title="Invalid Value"
                )


def validate_duplicate_so(doc, method):
    """Prevent duplicate draft Sales Orders for same customer, branch, item, qty, rate, order_type, and taxes_and_charges."""
    
    # Skip validation for cancelled or submitted docs
    if doc.docstatus != 0:
        return

    # Get potential duplicate SOs first (outside item loop for efficiency)
    duplicates = frappe.db.get_all(
        "Sales Order",
        filters={
            "customer": doc.customer,
            "branch": doc.branch or "",
            "order_type": doc.order_type,
            "taxes_and_charges": doc.taxes_and_charges or "",
            "docstatus": 0,  # Only Draft
            "name": ["!=", doc.name],  # Exclude current
        },
        fields=["name"]
    )

    if not duplicates:
        return

    # Collect all violations
    violations = []
    for item in doc.items:
        for d in duplicates:
            duplicate_items = frappe.db.get_all(
                "Sales Order Item",
                filters={
                    "parent": d.name,
                    "item_code": item.item_code,
                    # Removed qty check to restrict even on qty differences
                    "rate": item.rate,
                },
                fields=["item_code", "qty", "rate"]
            )
            if duplicate_items:
                violations.append({
                    "doc_name": d.name,
                    "item_code": item.item_code,
                    "qty": item.qty,
                    "rate": item.rate,
                    "existing_qty": duplicate_items[0].qty if duplicate_items else 'N/A'  # For message
                })

    if violations:
        error_msg = "<b>Multiple Duplicate Sales Orders Found:</b><br><br>"
        seen_docs = {}
        for v in violations:
            doc_key = v["doc_name"]
            if doc_key not in seen_docs:
                seen_docs[doc_key] = []
            seen_docs[doc_key].append(f"- Item <b>{v['item_code']}</b> (Your Qty: <b>{v['qty']}</b>, Existing Qty: <b>{v['existing_qty']}</b>, Rate: <b>{v['rate']}</b>)")
        
        for doc_name, items_list in seen_docs.items():
            error_msg += f"Existing Draft Sales Order: <b><a href='/app/sales-order/{doc_name}'>{doc_name}</a></b><br>"
            error_msg += f"(Customer: <b>{doc.customer}</b>, Branch: <b>{doc.branch or 'N/A'}</b>, Order Type: <b>{doc.order_type}</b>, Commercial TC: <b>{doc.taxes_and_charges or 'N/A'}</b>)<br><br>"
            error_msg += "<br>".join(items_list)
            error_msg += "<br><br>"
        
        frappe.throw(_(error_msg))


@frappe.whitelist()
def update_sales_order_child_custom_fields(parent: str, items: list | str, child_table: str | None = None):
    """Persist custom fields edited via Update Items dialog for Sales Order rows."""
    if not parent or not items:
        return

    if isinstance(items, str):
        items = frappe.parse_json(items)

    if not isinstance(items, (list, tuple)):
        return

    allowed_fields = {"po_line_no", "tag_no", "line_remark", "description", "custom_shipping_address","line_status"}
    line_status_changed = False

    for row in items:
        if not isinstance(row, dict):
            continue
        docname = row.get("docname") or row.get("name")
        if not docname:
            continue
        if not frappe.db.exists("Sales Order Item", {"name": docname, "parent": parent}):
            continue

        updates = {}
        for field in allowed_fields:
            if field in row:
                updates[field] = row.get(field)

        if updates:
            frappe.db.set_value("Sales Order Item", docname, updates)
            if "line_status" in updates:
                line_status_changed = True

    if line_status_changed:
        from generate_item.utils.bom_tat import after_line_status_change
        after_line_status_change(parent, reason="Line status updated via Update Items")


@frappe.whitelist()
def remove_bom_no_from_sales_order(sales_order_name):
    """
    Remove bom_no from all items in a Sales Order and set branch from parent
    """
    try:
        # Get the Sales Order document
        doc = frappe.get_doc('Sales Order', sales_order_name)
        
        # Count items with bom_no and branch updates
        items_updated = 0
        branch_updated = 0
        
        # Get parent branch
        parent_branch = doc.get('branch')
        
        # Clear bom_no and set branch for all items
        for item in doc.items:
            # Remove bom_no
            if item.bom_no:
                item.bom_no = ''
                items_updated += 1
            
            # Set branch from parent if not already set
            if parent_branch and not item.get('branch'):
                item.branch = parent_branch
                branch_updated += 1
        
        # Save the document
        if items_updated > 0 or branch_updated > 0:
            doc.save(ignore_permissions=False)

        
        # Build message
        messages = []
        if items_updated > 0:
            messages.append(f'Removed bom_no from {items_updated} items')
        if branch_updated > 0:
            messages.append(f'Updated branch for {branch_updated} items')
        
        message = ' and '.join(messages) if messages else 'No changes made'
        
        return {
            'success': True,
            'items_updated': items_updated,
            'branch_updated': branch_updated,
            'message': f'Successfully {message}'
        }
    
    except Exception as e:
        frappe.log_error(f'Error removing bom_no: {str(e)}')
        return {
            'success': False,
            'message': str(e)
        }
        
@frappe.whitelist()
def get_so_items(sales_order):
    return frappe.db.get_list(
        "Sales Order Item",
        filters={
            "parent": sales_order,
            "bom_no": ["is", "set"]
        },
        fields=["name", "bom_no", "item_code"]
    )

@frappe.whitelist()
def update_sales_order_item_batches(sales_order, batch_updates):
    """
    Update batch_no and custom_batch_no for multiple Sales Order Items atomically.
    This avoids timestamp mismatch errors when updating multiple items.
    
    Args:
        sales_order: Name of the Sales Order
        batch_updates: List of dicts with keys: name, batch_no, custom_batch_no
    """
    import json
    
    # Parse batch_updates if it's a JSON string
    if isinstance(batch_updates, str):
        batch_updates = json.loads(batch_updates)
    
    if not batch_updates:
        return {"success": True, "updated_count": 0}
    
    # Update each item directly using db.set_value to avoid triggering hooks
    updated_count = 0
    for update in batch_updates:
        item_name = update.get("name")
        custom_batch_no = update.get("custom_batch_no")
        
        if item_name and ( custom_batch_no):
            # Verify the item belongs to this sales order
            if frappe.db.exists("Sales Order Item", {"name": item_name, "parent": sales_order}):
                frappe.db.set_value(
                    "Sales Order Item",
                    item_name,
                    {
                        "custom_batch_no": custom_batch_no
                    },
                    update_modified=False
                )
                updated_count += 1
    
    return {
        "success": True,
        "updated_count": updated_count,
        "message": f"Updated {updated_count} items with batch information"
    }
    
    
@frappe.whitelist()
def create_crm_note_from_sales_order(sales_order):
    """Add To CRM button: open the existing CRM Note, or create a Draft one."""
    from generate_item.utils.crm_notes import create_crm_note_for_sales_order

    so = frappe.get_doc("Sales Order", sales_order)
    so.check_permission("read")
    name, created = create_crm_note_for_sales_order(so)
    return {"name": name, "created": created}




def before_validate(doc, method=None):
    validate_free_items_component(doc)



def zero_free_item_rates(doc, method=None):
    """Free item lines never carry a price. ERPNext prices a row from its price list rate, so the rate
    alone is not enough: clear the price list rate, margin and discount too, before the totals are
    calculated (before_validate). Otherwise the row keeps an amount and adds to the order total."""
    for i in doc.get("items") or []:
        if not i.get("is_free_item"):
            continue
        i.price_list_rate = 0
        i.base_price_list_rate = 0
        i.rate_with_margin = 0
        i.base_rate_with_margin = 0
        i.margin_type = ""
        i.margin_rate_or_amount = 0
        i.discount_percentage = 0
        i.discount_amount = 0
        i.rate = 0


def validate_free_items_component(doc, method=None):

    if not doc.items:
        return

    # =========================================
    # STEP 1️⃣ Detect Removal / Change FIRST
    # =========================================
    if not doc.is_new():

        old_doc = doc.get_doc_before_save()
        if old_doc:

            old_items = {d.name: d for d in old_doc.items}
            new_row_names = {d.name for d in doc.items}

            #  Detect removal of valued item
            for old_row_name, old_item in old_items.items():

                if old_row_name not in new_row_names and not old_item.is_free_item:

                    linked_free = [
                        d.item_code for d in old_doc.items
                        if d.is_free_item and d.component_of == old_item.item_code
                    ]

                    if linked_free:
                        frappe.throw(
                            _("Cannot remove valued item <b>{0}</b> because it has linked free items: {1}")
                            .format(old_item.item_code, ", ".join(linked_free))
                        )

            
            # Detect valued item_code change
            for item in doc.items:

                if item.name in old_items:

                    old_item = old_items[item.name]

                    if (
                        not old_item.is_free_item
                        and old_item.item_code != item.item_code
                    ):

                        # Find linked free items
                        for free_item in doc.items:
                            if (
                                free_item.is_free_item
                                and free_item.component_of == old_item.item_code
                            ):
                                #  Auto update to new item code
                                free_item.component_of = item.item_code

                        frappe.msgprint(
                            _("Valued item <b>{0}</b> was changed. Linked free items updated automatically.")
                            .format(old_item.item_code),
                            indicator="orange"
                        )

            

    # =========================================
    # STEP 2️⃣ Strict Free Item Validation
    # =========================================

    skip_validation_for = ["Free Issue Domestic", "Free Issue Export"]

    #  Skip complete validation for specific order types
    if doc.order_type in skip_validation_for:
        return

    item_map = {d.item_code: d for d in doc.items if d.item_code}

    for item in doc.items:

        if item.is_free_item:

            if not item.component_of:
                frappe.throw(
                    _("Component Of is mandatory for Free Items unless Order Type is Free Issue Domestic or Free Issue Exports.")
                )

            parent_item = item_map.get(item.component_of)

            if not parent_item:
                frappe.throw(
                    _("Row {0}: Linked valued item <b>{1}</b> not found in Sales Order.")
                    .format(item.idx, item.component_of)
                )

            if parent_item.is_free_item:
                frappe.throw(
                    _("Row {0}: Free item <b>{1}</b> cannot be linked to another free item <b>{2}</b>.")
                    .format(item.idx, item.item_code, parent_item.item_code)
                )





@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def get_linked_addresses(doctype, txt, searchfield, start, page_len, filters):

    return frappe.db.sql("""
        SELECT DISTINCT addr.name
        FROM `tabAddress` addr
        INNER JOIN `tabDynamic Link` dl
            ON dl.parent = addr.name
        WHERE dl.parenttype = 'Address'
            AND dl.link_doctype = %(link_doctype)s
            AND dl.link_name = %(link_name)s
            AND addr.name LIKE %(txt)s
        ORDER BY addr.name
        LIMIT %(start)s, %(page_len)s
    """, {
        "link_doctype": filters.get("link_doctype"),
        "link_name": filters.get("link_name"),
        "txt": f"%{txt}%",
        "start": start,
        "page_len": page_len,
    })
    
def check_warranty(doc):
    parent_warranty = doc.warranty_period
    for item in doc.items:
        if not item.warranty_period:
            if parent_warranty:
                item.warranty_period = parent_warranty
            else:
                wp = frappe.db.get_value("Item", item.item_code, "warranty_period")
                item.warranty_period = wp or 0
                
                

def update_proforma_details(docname,action):
    doc = frappe.get_doc("Proforma Invoice",docname)
    if doc.payment_percentage:
        if action == "submit":
            if doc.payment_percentage > 100:
                frappe.throw("Payment Percentage cannot be more than 100%")

            sales_order_list = []

            for item in doc.items:
                # Rows added by hand (not mapped from a Sales Order) have nothing to update.
                if not (item.sales_order and item.sales_order_item):
                    continue
                proforma_query = frappe.db.sql("""
                    select sum(poi.payment_amount) as payment_amount,soi.net_amount
                    from `tabProforma Invoice Item` as poi
                    JOIN `tabProforma Invoice` as pi on pi.name = poi.parent
                    JOIN `tabSales Order Item` as soi on soi.name = poi.sales_order_item
                    where poi.sales_order = '{}' and poi.sales_order_item = '{}'
                    and pi.name != '{}' and pi.docstatus=1
                """.format(item.sales_order,item.sales_order_item,doc.name))
 
                sales_order_list.append(item.sales_order)

                update_value = False
                if proforma_query:
                    proforma_amount = proforma_query[0][0]
                    net_amount = proforma_query[0][1] 
                    if proforma_amount:
                        proforma_percentage = (flt(proforma_amount) + flt(item.payment_amount)) / flt(net_amount) * 100 if flt(net_amount) else 0
                        if cint(proforma_percentage) > 100:
                            frappe.throw("<b>Row {}</b>: Proforma Invoice has already been raised".format(item.idx))

                        frappe.db.set_value("Sales Order Item",{"name":item.sales_order_item,"parent":item.sales_order},\
                            'proforma_amount',flt(proforma_amount) + flt(item.payment_amount))
                        frappe.db.set_value("Sales Order Item",{"name":item.sales_order_item,"parent":item.sales_order},\
                            'proforma_percentage',proforma_percentage)
                        update_value = True
  
                if not update_value:
                    frappe.db.set_value("Sales Order Item",{"name":item.sales_order_item,"parent":item.sales_order},\
                        'proforma_amount',item.payment_amount)
                    proforma_percentage = frappe.db.get_value("Sales Order Item", {"name":item.sales_order_item,"parent":item.sales_order}, 'net_amount') or 0
                    frappe.db.set_value("Sales Order Item",{"name":item.sales_order_item,"parent":item.sales_order},\
                        'proforma_percentage',((flt(item.payment_amount) / flt(proforma_percentage)) * 100) if flt(proforma_percentage) else 0)
            sales_order_list = list(set(sales_order_list))
            for so in sales_order_list:
                if so:
                    so_doc = frappe.get_doc("Sales Order",so)
                    so_doc.db_set("proforma_amount",flt(doc.payment_due_amount) + flt(so_doc.proforma_amount))
                    if so_doc.disable_rounded_total:
                        so_doc.db_set("proforma_percentage",flt(so_doc.proforma_amount) / flt(so_doc.grand_total) * 100 if flt(so_doc.grand_total) else 0)
                    else:
                        so_doc.db_set("proforma_percentage",flt(so_doc.proforma_amount) / flt(so_doc.rounded_total) * 100 if flt(so_doc.rounded_total) else 0)

                    change_sales_order_status(so_doc)

        elif action == "cancel":
            sales_order_list = []
            for item in doc.items:
                # Rows added by hand (not mapped from a Sales Order) have nothing to update.
                if not (item.sales_order and item.sales_order_item):
                    continue
                proforma_query = frappe.db.sql("""
                    select sum(poi.payment_amount) as payment_amount,soi.net_amount
                    from `tabProforma Invoice Item` as poi
                    JOIN `tabProforma Invoice` as pi on pi.name = poi.parent
                    JOIN `tabSales Order Item` as soi on soi.name = poi.sales_order_item
                    where poi.sales_order = '{}' and poi.sales_order_item = '{}'
                    and pi.name != '{}' and pi.docstatus=1
                """.format(item.sales_order,item.sales_order_item,doc.name))

                sales_order_list.append(item.sales_order)

                update_value = False
                if proforma_query:
                    proforma_amount = proforma_query[0][0]
                    net_amount = proforma_query[0][1] 
                    if proforma_amount and net_amount:
                        proforma_percentage = flt(proforma_amount) / flt(net_amount) * 100

                    if proforma_amount:
                        frappe.db.set_value("Sales Order Item",{"name":item.sales_order_item,"parent":item.sales_order},\
                            'proforma_amount',proforma_amount)
                        frappe.db.set_value("Sales Order Item",{"name":item.sales_order_item,"parent":item.sales_order},\
                            'proforma_percentage',proforma_percentage)
                        update_value = True

                if not update_value:
                    frappe.db.set_value("Sales Order Item",{"name":item.sales_order_item,"parent":item.sales_order},\
                        'proforma_amount',0)                    
                    frappe.db.set_value("Sales Order Item",{"name":item.sales_order_item,"parent":item.sales_order},\
                        'proforma_percentage',0)

            sales_order_list = list(set(sales_order_list))
            for so in sales_order_list:
                if so:
                    so_doc  = frappe.get_doc("Sales Order",so)
    
                    so_doc.db_set("proforma_amount",flt(so_doc.proforma_amount) - flt(doc.payment_due_amount))
                    so_doc.db_set("proforma_percentage",flt(so_doc.proforma_amount) / flt(so_doc.rounded_total) * 100 if flt(so_doc.rounded_total) else 0)
                    change_sales_order_status(so_doc)

def change_sales_order_status(so_doc, update_modified= True):
    pi_status = frappe.db.sql("""select pi.status
        from `tabProforma Invoice` as pi
        JOIN `tabProforma Invoice Item` as pii on pii.parent = pi.name
        where pii.sales_order = '{}' and pi.docstatus=1
    """.format(so_doc.name),as_dict=1)
    status_list = list(set(status.status for status in pi_status))
    if ("Unpaid" in status_list or "Partially Paid" in status_list) and so_doc.docstatus == 1:
        so_doc.db_set("status","Proforma Raised", update_modified= update_modified)
    elif so_doc.get('docstatus') == 1:
        StatusUpdater.set_status(so_doc,update=True, update_modified=update_modified)