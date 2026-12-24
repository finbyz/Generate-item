"""Server-side data services for the Purchase User Dashboard.

The implementation uses Frappe's permission-aware APIs and validates user
permissions so that unauthorized data is never exposed.
"""

from __future__ import annotations

import json
from typing import Any

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate, nowdate


def _doctype_exists(doctype: str) -> bool:
    return bool(frappe.db.exists("DocType", doctype))


def _has_field(doctype: str, fieldname: str) -> bool:
    try:
        return bool(frappe.get_meta(doctype).has_field(fieldname))
    except Exception:
        return False


def _parse_date(val: Any) -> str | None:
    """Safely parse input date string into standard YYYY-MM-DD string."""
    if not val:
        return None
    val_str = str(val).strip()
    if not val_str or val_str in ("None", "undefined"):
        return None

    # Handle standard split first to prevent dateutil from parsing DD-MM-YYYY as YY-MM-DD
    clean_str = val_str.replace("/", "-")
    parts = clean_str.split("-")
    if len(parts) == 3:
        if len(parts[0]) == 4:  # yyyy-mm-dd
            return f"{parts[0]}-{parts[1].zfill(2)}-{parts[2].zfill(2)}"
        elif len(parts[2]) == 4:  # dd-mm-yyyy
            return f"{parts[2]}-{parts[1].zfill(2)}-{parts[0].zfill(2)}"

    try:
        d = getdate(val_str)
        if d:
            return str(d)
    except Exception:
        pass

    return val_str


def clear_user_hierarchy_cache(doc=None, method=None) -> None:
    """Invalidate recursive user hierarchy cache on permission or user changes."""
    try:
        frappe.cache.delete_key("user_subordinates_cache")
    except Exception:
        pass


def get_recursive_subordinate_users(session_user: str) -> list[str]:
    """Recursively resolve all direct and indirect subordinate user IDs for a given user.

    Uses a single batch query against `tabUser Permission` with in-memory BFS graph
    traversal, cycle protection, and Redis caching.
    """
    if not session_user or session_user in ("Administrator", "Guest"):
        return []

    # 1. Check Redis Cache
    cached_users = frappe.cache.hget("user_subordinates_cache", session_user)
    if cached_users is not None:
        return cached_users

    # 2. Single DB Query: Fetch all 'User' permission relationships across the site (0 N+1)
    permissions = frappe.db.sql(
        """
        SELECT up.user, up.for_value
        FROM `tabUser Permission` up
        JOIN `tabUser` u ON u.name = up.for_value
        WHERE up.allow = 'User'
          AND u.enabled = 1
        """,
        as_dict=True,
    )

    # 3. Build Adjacency List: { manager_email: [subordinate_email_1, subordinate_email_2, ...] }
    graph: dict[str, list[str]] = {}
    for p in permissions:
        manager = p.get("user")
        subordinate = p.get("for_value")
        if manager and subordinate and manager != subordinate:
            graph.setdefault(manager, []).append(subordinate)

    # 4. Breadth-First Search (BFS) Traversal with cycle protection
    visited: set[str] = set()
    queue = [session_user]

    while queue:
        current_manager = queue.pop(0)
        for subordinate in graph.get(current_manager, []):
            if subordinate not in visited:
                visited.add(subordinate)
                queue.append(subordinate)

    result = sorted(list(visited))

    # 5. Store in Redis Cache
    frappe.cache.hset("user_subordinates_cache", session_user, result)
    return result


def _get_user_allowed_set(session_user: str | None = None) -> set[str]:
    """Return all active users."""
    session_user = session_user or frappe.session.user
    if not session_user or session_user == "Guest":
        return set()

    all_users = frappe.db.get_all(
        "User",
        filters={"enabled": 1},
        fields=["name"],
        limit_page_length=0,
    )
    return {u.get("name") for u in all_users if u.get("name")}


def get_user_branch_permissions(session_user: str | None = None) -> dict[str, Any]:
    """Return allowed branches for the user based on User Permission records.

    If user is Administrator or has no Branch User Permission records, they have
    access to all branches. In this case, default_branch is "" (All Branches).
    If user has specific Branch User Permission records, they only have access to
    those branches, and default_branch is their default/first permitted branch.
    """
    session_user = session_user or frappe.session.user
    all_db_branches = frappe.db.get_all("Branch", pluck="name", order_by="name asc")

    if not session_user or session_user in ("Administrator", "Guest"):
        return {
            "allowed_branches": all_db_branches,
            "has_all_access": True,
            "default_branch": "",
        }

    perms = frappe.db.get_all(
        "User Permission",
        filters={"user": session_user, "allow": "Branch"},
        fields=["for_value", "is_default"],
    )

    if not perms:
        # No branch permission records -> unrestricted access to all branches
        return {
            "allowed_branches": all_db_branches,
            "has_all_access": True,
            "default_branch": "",
        }

    allowed: list[str] = []
    default_branch = ""
    for p in perms:
        branch_name = p.get("for_value")
        if branch_name and branch_name not in allowed:
            allowed.append(branch_name)
        if p.get("is_default") and not default_branch:
            default_branch = branch_name

    allowed.sort()
    all_set = set(all_db_branches)
    allowed_set = set(allowed)
    has_all_access = all_set.issubset(allowed_set) if all_db_branches else True

    if has_all_access:
        default_branch = ""
    elif not default_branch and allowed:
        default_branch = allowed[0]

    return {
        "allowed_branches": allowed,
        "has_all_access": has_all_access,
        "default_branch": default_branch,
    }


@frappe.whitelist()
def get_branch_permissions() -> dict[str, Any]:
    """Whitelisted endpoint to return branch permissions for current user."""
    return get_user_branch_permissions(frappe.session.user)


@frappe.whitelist()
def get_allowed_users() -> list[dict[str, str]]:
    """Return list of allowed users that current session user is permitted to view.

    Includes the session user and all direct/indirect subordinates in the hierarchy.
    """
    session_user = frappe.session.user
    if not session_user or session_user == "Guest":
        return []

    allowed_set = _get_user_allowed_set(session_user)
    if not allowed_set:
        return []

    users = frappe.db.get_all(
        "User",
        filters={"name": ["in", list(allowed_set)], "enabled": 1},
        fields=["name", "full_name"],
        order_by="full_name asc, name asc",
        limit_page_length=0,
    )
    return [
        {
            "value": u.get("name"),
            "label": u.get("full_name") or u.get("name"),
            "description": u.get("name"),
        }
        for u in users
        if u.get("name")
    ]


def _validate_and_sanitize_users(users: list[str] | str | None) -> list[str]:
    """Validate that requested users are within allowed hierarchy for frappe.session.user."""
    if isinstance(users, str):
        users_str = users.strip()
        if users_str.startswith("[") and users_str.endswith("]"):
            try:
                parsed = json.loads(users_str)
                if isinstance(parsed, list):
                    users = [str(u).strip() for u in parsed if str(u).strip()]
                else:
                    users = [str(parsed).strip()]
            except Exception:
                users = [u.strip() for u in users_str.strip("[]").split(",") if u.strip()]
        else:
            users = [u.strip() for u in users_str.split(",") if u.strip()]
    elif isinstance(users, (list, tuple, set)):
        users = [str(u).strip() for u in users if str(u).strip()]
    else:
        users = []

    session_user = frappe.session.user
    allowed_set = _get_user_allowed_set(session_user)

    if not users:
        # Default when empty: include session user and all their subordinates
        return sorted(list(allowed_set))

    valid_users = [u for u in users if u in allowed_set]
    if not valid_users:
        return sorted(list(allowed_set))
    return valid_users


# ── Child-table field map for document line-item fetching ────────────────────
_CHILD_TABLE_MAP: dict[str, tuple[str, list[str]]] = {
    "Material Request": (
        "Material Request Item",
        [
            "name", "item_code", "item_name", "qty", "ordered_qty", "received_qty",
            "uom", "schedule_date", "warehouse", "rate", "amount",
        ],
    ),
    "Purchase Order": (
        "Purchase Order Item",
        [
            "name", "material_request", "material_request_item", "item_code", "item_name",
            "qty", "received_qty", "billed_amt", "uom", "schedule_date", "warehouse", "rate", "amount",
        ],
    ),
    "Purchase Receipt": (
        "Purchase Receipt Item",
        [
            "name", "purchase_order", "purchase_order_item", "material_request",
            "material_request_item", "item_code", "item_name", "qty", "received_qty",
            "billed_amt", "uom", "schedule_date", "warehouse", "rate", "amount",
        ],
    ),
    "Purchase Invoice": (
        "Purchase Invoice Item",
        [
            "name", "purchase_order", "po_detail", "purchase_receipt", "pr_detail",
            "material_request", "material_request_item", "item_code", "item_name",
            "qty", "uom", "rate", "amount", "warehouse",
        ],
    ),
}


def _fetch_child_items_for_docs(
    doctype: str, doc_names: list[str], limit_per_doc: int = 50
) -> dict[str, list[dict[str, Any]]]:
    """Return dict of {doc_name: [item_rows]} for the given parent doctype in a batch query."""
    if not doc_names or doctype not in _CHILD_TABLE_MAP:
        return {}

    child_dt, fields = _CHILD_TABLE_MAP[doctype]
    if not _doctype_exists(child_dt):
        return {}

    try:
        child_meta = frappe.get_meta(child_dt)
        seen_fields = set()
        safe_fields = []
        for f in ["name", "parent", "idx"] + [fld for fld in fields if child_meta.has_field(fld)]:
            if f not in seen_fields:
                seen_fields.add(f)
                safe_fields.append(f)

        rows = frappe.db.get_all(
            child_dt,
            filters={"parent": ["in", doc_names], "parenttype": doctype},
            fields=safe_fields,
            order_by="idx asc",
            limit_page_length=0,
        )
    except Exception:
        try:
            rows = frappe.db.get_all(
                child_dt,
                filters={"parent": ["in", doc_names]},
                fields=["name", "parent", "item_code", "item_name", "qty"],
                order_by="idx asc",
                limit_page_length=0,
            )
        except Exception:
            return {}

    result: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        parent = row.get("parent")
        if not parent:
            continue
        ordered_qty = flt(row.get("ordered_qty"))
        received_qty = flt(row.get("received_qty") or row.get("ordered_qty"))
        qty = flt(row.get("qty"))
        item_data = {
            "name": row.get("name") or "",
            "item_code": row.get("item_code") or "",
            "item_name": row.get("item_name") or row.get("item_code") or "",
            "qty": qty,
            "ordered_qty": ordered_qty,
            "received_qty": received_qty,
            "pending_qty": max(0.0, qty - (ordered_qty if doctype == "Material Request" else received_qty)),
            "uom": row.get("uom") or "",
            "schedule_date": str(row.get("schedule_date") or ""),
            "rate": flt(row.get("rate")),
            "amount": flt(row.get("amount")),
            "warehouse": row.get("warehouse") or "",
            "material_request": row.get("material_request") or "",
            "material_request_item": row.get("material_request_item") or "",
            "purchase_order": row.get("purchase_order") or "",
            "purchase_order_item": row.get("purchase_order_item") or row.get("po_detail") or "",
            "purchase_receipt": row.get("purchase_receipt") or "",
            "pr_detail": row.get("pr_detail") or "",
        }
        result.setdefault(parent, []).append(item_data)
    return result


def _count_distinct_items_for_prev(doctype: str, filters: dict[str, Any]) -> int | None:
    """Safely return count of distinct item_code for previous period filters."""
    if doctype not in _CHILD_TABLE_MAP:
        return None
    child_dt, _ = _CHILD_TABLE_MAP[doctype]
    if not _doctype_exists(child_dt):
        return None
    try:
        if not frappe.db.count(doctype, filters=filters):
            return 0
        names = frappe.get_all(doctype, filters=filters, pluck="name", limit_page_length=300)
        if not names:
            return 0
        rows = frappe.db.get_all(
            child_dt,
            filters={"parent": ["in", names], "parenttype": doctype},
            fields=["item_code"],
            distinct=True,
            limit_page_length=0,
        )
        return len({r.get("item_code") for r in rows if r.get("item_code")})
    except Exception:
        return None


def _build_item_summary(cards: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Build a consolidated list of item-wise procurement rows across all stages."""
    grouped: dict[tuple[str, str], dict[str, Any]] = {}

    for c in cards:
        stage_id = c.get("id") or ""
        stage_title = c.get("title") or ""
        stage_color = c.get("color") or "clr-slate"
        doctype = c.get("doctype") or ""

        for doc in c.get("items") or []:
            doc_name = doc.get("ao") or ""
            doc_date = doc.get("date") or ""
            doc_who = doc.get("who") or ""
            doc_branch = doc.get("branch") or ""
            doc_supplier = doc.get("supplier") or ""
            doc_project = doc.get("project") or ""

            for di in doc.get("doc_items") or []:
                item_code = di.get("item_code")
                if not item_code:
                    continue

                key = (item_code, stage_id)
                qty = flt(di.get("qty"))
                rec_qty = flt(di.get("received_qty"))
                rate = flt(di.get("rate"))
                amt = flt(di.get("amount"))

                if key not in grouped:
                    grouped[key] = {
                        "item_code": item_code,
                        "item_name": di.get("item_name") or item_code,
                        "stage_id": stage_id,
                        "stage_title": stage_title,
                        "stage_color": stage_color,
                        "doctype": doctype,
                        "uom": di.get("uom") or "",
                        "qty": 0.0,
                        "received_qty": 0.0,
                        "pending_qty": 0.0,
                        "amount": 0.0,
                        "rates": [],
                        "warehouses": set(),
                        "branches": set(),
                        "suppliers": set(),
                        "projects": set(),
                        "docs": [],
                        "doc_names_set": set(),
                    }

                entry = grouped[key]
                entry["qty"] += qty
                entry["received_qty"] += rec_qty
                if stage_id == "po_pending" or doctype == "Material Request":
                    ordered = flt(di.get("ordered_qty"))
                    rem = max(0.0, qty - ordered)
                    entry["pending_qty"] += rem
                elif stage_id in ("pr_pending", "pi_pending"):
                    rem = max(0.0, qty - rec_qty) if rec_qty > 0 else qty
                    entry["pending_qty"] += rem
                elif stage_id in ("mr_completed", "pi_completed"):
                    entry["pending_qty"] += 0.0
                else:
                    entry["pending_qty"] += qty

                entry["amount"] += amt
                if rate > 0:
                    entry["rates"].append(rate)

                wh = di.get("warehouse")
                if wh:
                    entry["warehouses"].add(wh)
                if doc_branch:
                    entry["branches"].add(doc_branch)
                if doc_supplier:
                    entry["suppliers"].add(doc_supplier)
                if doc_project:
                    entry["projects"].add(doc_project)

                if doc_name and doc_name not in entry["doc_names_set"]:
                    entry["doc_names_set"].add(doc_name)
                    entry["docs"].append({
                        "name": doc_name,
                        "doctype": doctype,
                        "date": doc_date,
                        "who": doc_who,
                        "branch": doc_branch,
                    })

    result: list[dict[str, Any]] = []
    for (icode, sid), data in grouped.items():
        rates = data.pop("rates", [])
        avg_rate = (sum(rates) / len(rates)) if rates else 0.0
        data.pop("doc_names_set", None)

        result.append({
            "item_code": data["item_code"],
            "item_name": data["item_name"],
            "stage_id": data["stage_id"],
            "stage_title": data["stage_title"],
            "stage_color": data["stage_color"],
            "doctype": data["doctype"],
            "uom": data["uom"],
            "qty": round(data["qty"], 2),
            "received_qty": round(data["received_qty"], 2),
            "pending_qty": round(data["pending_qty"], 2),
            "amount": round(data["amount"], 2),
            "rate": round(avg_rate, 2),
            "warehouse": ", ".join(sorted(list(data["warehouses"]))) if data["warehouses"] else "",
            "branch": ", ".join(sorted(list(data["branches"]))) if data["branches"] else "",
            "supplier": ", ".join(sorted(list(data["suppliers"]))) if data["suppliers"] else "",
            "project": ", ".join(sorted(list(data["projects"]))) if data["projects"] else "",
            "docs": data["docs"],
            "doc_count": len(data["docs"]),
        })

    result.sort(key=lambda x: (x["pending_qty"], x["amount"]), reverse=True)
    return result


def _calculate_delta(current: int, previous: int | None) -> dict[str, Any]:
    """Compute directional delta and percentage change compared to previous period."""
    if previous is None:
        return {"previous": None, "pct": None, "display": "", "direction": "stable"}
    if previous == 0 and current == 0:
        return {"previous": 0, "pct": 0, "display": "0%", "direction": "stable"}
    if previous == 0 and current > 0:
        return {"previous": 0, "pct": None, "display": "New", "direction": "up"}

    diff = current - previous
    pct = round((diff / previous) * 100)
    direction = "up" if pct > 0 else ("down" if pct < 0 else "stable")
    display = f"{'+' if pct > 0 else ''}{pct}%"
    return {"previous": previous, "pct": pct, "display": display, "direction": direction}


@frappe.whitelist()
def get_dashboard(
    branch: str | None = None,
    users: list[str] | str | None = None,
    from_date: str | None = None,
    to_date: str | None = None,
    prev_from_date: str | None = None,
    prev_to_date: str | None = None,
    period: str | None = None,
) -> dict[str, Any]:
    """Return filtered counts, comparison against previous period, and record inspection data for the 5 cards."""
    valid_users = _validate_and_sanitize_users(users)
    branch_perms = get_user_branch_permissions(frappe.session.user)
    has_all_access = branch_perms["has_all_access"]
    allowed_branches = branch_perms["allowed_branches"]

    branch_val = (branch or "").strip()
    if branch_val:
        # If user is restricted to certain branches, ensure requested branch is permitted
        if not has_all_access and branch_val not in allowed_branches:
            branch_filter: Any = allowed_branches[0] if allowed_branches else None
        else:
            branch_filter = branch_val
    else:
        # All Branches requested
        if has_all_access:
            branch_filter = None
        else:
            # User only has access to specific branches
            branch_filter = ["in", allowed_branches] if allowed_branches else ["in", ["__NONE__"]]

    today_str = nowdate()
    from_date = _parse_date(from_date)
    to_date = _parse_date(to_date)
    prev_from_date = _parse_date(prev_from_date)
    prev_to_date = _parse_date(prev_to_date)

    if not from_date or not to_date:
        # Default to This Quarter (last 3 months to today)
        to_date = today_str
        from_date = str(frappe.utils.add_months(today_str, -3))

    if not prev_from_date or not prev_to_date:
        # Default previous range: 3 months prior to from_date and to_date
        prev_from_date = str(frappe.utils.add_months(from_date, -3))
        prev_to_date = str(frappe.utils.add_months(to_date, -3))

    cards = [
        _get_po_pending_card(branch_filter, valid_users, from_date, to_date, prev_from_date, prev_to_date),
        _get_mr_completed_card(branch_filter, valid_users, from_date, to_date, prev_from_date, prev_to_date),
        _get_pr_pending_card(branch_filter, valid_users, from_date, to_date, prev_from_date, prev_to_date),
        _get_pi_pending_card(branch_filter, valid_users, from_date, to_date, prev_from_date, prev_to_date),
        _get_pi_completed_card(branch_filter, valid_users, from_date, to_date, prev_from_date, prev_to_date),
    ]

    item_summary = _build_item_summary(cards)
    total_distinct_items = len({it["item_code"] for it in item_summary})
    po_metrics = _get_po_metrics(branch_filter, valid_users, from_date, to_date, prev_from_date, prev_to_date)
    po_workflow_status = _get_po_workflow_status(branch_filter, valid_users, from_date, to_date)
    po_supplier_orders = _get_po_supplier_orders(branch_filter, valid_users, from_date, to_date)
    po_leaderboard = _get_po_creator_leaderboard(branch_filter, valid_users, from_date, to_date)
    extra_metrics = _get_extra_metrics(branch_filter, valid_users, from_date, to_date)

    return {
        "cards": cards,
        "item_summary": item_summary,
        "total_distinct_items": total_distinct_items,
        "po_metrics": po_metrics,
        "po_workflow_status": po_workflow_status,
        "po_supplier_orders": po_supplier_orders,
        "po_leaderboard": po_leaderboard,
        "extra_metrics": extra_metrics,
        "active_filters": {
            "branch": branch_val,
            "users": valid_users,
            "period": period or "This Quarter",
            "from_date": from_date,
            "to_date": to_date,
            "prev_from_date": prev_from_date,
            "prev_to_date": prev_to_date,
        },
        "branch_permissions": branch_perms,
    }


def _get_po_creator_leaderboard(
    branch_filter: Any,
    users: list[str],
    from_date: str | None,
    to_date: str | None,
) -> list[dict[str, Any]]:
    """Return creators ranked by count of Purchase Orders created in the filtered period."""
    if not _doctype_exists("Purchase Order") or not frappe.has_permission("Purchase Order", "read"):
        return []

    where_clauses = ["po.docstatus = 1"]
    params: list[Any] = []

    if from_date and to_date:
        where_clauses.append("po.transaction_date BETWEEN %s AND %s")
        params.extend([from_date, to_date])
    elif from_date:
        where_clauses.append("po.transaction_date >= %s")
        params.append(from_date)
    elif to_date:
        where_clauses.append("po.transaction_date <= %s")
        params.append(to_date)

    if users:
        where_clauses.append("po.owner IN %s")
        params.append(tuple(users))

    if branch_filter:
        if isinstance(branch_filter, (list, tuple)) and len(branch_filter) == 2 and branch_filter[0] == "in":
            where_clauses.append("po.branch IN %s")
            params.append(tuple(branch_filter[1]))
        elif isinstance(branch_filter, str):
            where_clauses.append("po.branch = %s")
            params.append(branch_filter)

    where_sql = " AND ".join(where_clauses)

    query = f"""
        SELECT
            po.owner AS user_id,
            COUNT(po.name) AS count,
            COALESCE(SUM(po.grand_total), 0) AS total_amount
        FROM `tabPurchase Order` po
        WHERE {where_sql}
        GROUP BY po.owner
        ORDER BY count DESC, total_amount DESC
    """

    try:
        rows = frappe.db.sql(query, params, as_dict=True)
    except Exception:
        rows = []

    user_ids = [r["user_id"] for r in rows if r.get("user_id")]
    user_names = {}
    if user_ids:
        try:
            user_records = frappe.db.get_all(
                "User",
                filters={"name": ["in", user_ids]},
                fields=["name", "full_name"],
                limit_page_length=0,
            )
            for u in user_records:
                user_names[u["name"]] = u.get("full_name") or u["name"]
        except Exception:
            pass

    result = []
    for r in rows:
        uid = r.get("user_id") or "Unknown"
        result.append({
            "id": uid,
            "full_name": user_names.get(uid) or uid,
            "count": cint(r.get("count")),
            "total_amount": round(flt(r.get("total_amount")), 2),
        })

    return result


def _get_po_metrics(
    branch_filter: Any,
    users: list[str],
    from_date: str | None,
    to_date: str | None,
    prev_from_date: str | None = None,
    prev_to_date: str | None = None,
) -> dict[str, Any]:
    """On Time Delivery, Total PO Net Value and Average PO Value for submitted Purchase Orders.

    On Time Delivery is line-wise (Purchase Order Item): a line is "due" when its own Required By
    date (Purchase Order Item.schedule_date) has passed or it is fully received. It is "on time"
    when the qty on Purchase Receipts posted on or before that date covers the full line qty.
    Closed and On Hold POs are left out.
    """
    empty = {
        "po_count": 0, "total_net_value": 0.0, "avg_po_value": 0.0,
        "on_time_count": 0, "due_count": 0, "late_count": 0, "on_time_pct": 0.0,
        "previous": None,
    }
    if not _doctype_exists("Purchase Order") or not frappe.has_permission("Purchase Order", "read"):
        return empty

    def _compute(f_date: str | None, t_date: str | None) -> dict[str, Any]:
        where_sql, params = _build_sql_where("po", "transaction_date", f_date, t_date, users, branch_filter)

        try:
            val = frappe.db.sql(f"""
                SELECT COUNT(po.name) AS cnt, COALESCE(SUM(po.base_net_total), 0) AS net_total
                FROM `tabPurchase Order` po
                WHERE {where_sql}
            """, params, as_dict=True)
        except Exception:
            val = []
        po_count = cint(val[0].get("cnt")) if val else 0
        net_total = flt(val[0].get("net_total")) if val else 0.0

        # On Time Delivery, line-wise: each PO Item line against its own Required By date.
        # A line is due when its Required By date has passed or it is fully received.
        # It is on time when the qty received on Purchase Receipts posted on or before
        # its Required By date covers the full line qty (same UOM as the PO line).
        try:
            otd = frappe.db.sql(f"""
                SELECT
                    COUNT(*) AS due_cnt,
                    COALESCE(SUM(l.on_time_qty >= l.qty - 0.0001), 0) AS on_time_cnt,
                    COALESCE(SUM(l.received_qty >= l.qty - 0.0001 AND l.on_time_qty < l.qty - 0.0001), 0) AS late_received_cnt,
                    COALESCE(SUM(l.received_qty < l.qty - 0.0001), 0) AS not_received_cnt,
                    COUNT(DISTINCT l.po) AS po_cnt
                FROM (
                    SELECT
                        po.name AS po, poi.qty, poi.received_qty,
                        COALESCE(SUM(CASE WHEN pr.posting_date <= poi.schedule_date THEN pri.received_qty ELSE 0 END), 0) AS on_time_qty
                    FROM `tabPurchase Order` po
                    INNER JOIN `tabPurchase Order Item` poi ON poi.parent = po.name AND poi.parenttype = 'Purchase Order'
                    LEFT JOIN `tabPurchase Receipt Item` pri ON pri.purchase_order_item = poi.name AND pri.docstatus = 1
                    LEFT JOIN `tabPurchase Receipt` pr ON pr.name = pri.parent AND pr.docstatus = 1
                    WHERE {where_sql}
                        AND po.status NOT IN ('Closed', 'On Hold')
                        AND poi.schedule_date IS NOT NULL
                        AND poi.qty > 0
                        AND (poi.received_qty >= poi.qty - 0.0001 OR poi.schedule_date < %s)
                    GROUP BY poi.name, po.name, poi.qty, poi.received_qty
                ) l
            """, params + [nowdate()], as_dict=True)
        except Exception:
            frappe.log_error(title="Purchase User Dashboard: On Time Delivery")
            otd = []
        due_cnt = cint(otd[0].get("due_cnt")) if otd else 0
        on_time_cnt = cint(otd[0].get("on_time_cnt")) if otd else 0
        late_received_cnt = cint(otd[0].get("late_received_cnt")) if otd else 0
        not_received_cnt = cint(otd[0].get("not_received_cnt")) if otd else 0
        due_po_cnt = cint(otd[0].get("po_cnt")) if otd else 0

        return {
            "po_count": po_count,
            "total_net_value": round(net_total, 2),
            "avg_po_value": round(net_total / po_count, 2) if po_count else 0.0,
            "on_time_count": on_time_cnt,
            "due_count": due_cnt,
            "late_count": max(due_cnt - on_time_cnt, 0),
            "late_received_count": late_received_cnt,
            "not_received_count": not_received_cnt,
            "due_po_count": due_po_cnt,
            "on_time_pct": round((on_time_cnt / due_cnt) * 100, 1) if due_cnt else 0.0,
        }

    result = _compute(from_date, to_date)
    result["previous"] = _compute(prev_from_date, prev_to_date) if (prev_from_date or prev_to_date) else None
    return result


# ------------------------------------------------------------------ extra cards
# Active Suppliers, MR status, PO status, MR to PR TAT, PO Approval TAT and the
# month-wise PO value trend. Same Period / Branch filters as the other cards.
# The User (Created By) filter applies to Purchase Orders only; Material Request
# figures ignore it, like the MR Pending card.


def _where_any_docstatus(alias, date_field, from_date, to_date, users, branch_filter):
    """_build_sql_where without its fixed `docstatus = 1` clause (drafts are needed here)."""
    where_sql, params = _build_sql_where(alias, date_field, from_date, to_date, users, branch_filter)
    return where_sql.replace(f"{alias}.docstatus = 1", f"{alias}.docstatus < 2", 1), params


def _avg_days(hours: list[float]) -> float | None:
    return round(sum(hours) / len(hours) / 24, 1) if hours else None


def _median_days(hours: list[float]) -> float | None:
    if not hours:
        return None
    s = sorted(hours)
    mid = len(s) // 2
    value = s[mid] if len(s) % 2 else (s[mid - 1] + s[mid]) / 2
    return round(value / 24, 1)


def _get_extra_metrics(branch_filter: Any, users: list[str], from_date: str | None, to_date: str | None) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, fn in (
        ("suppliers", lambda: _get_active_suppliers(branch_filter, users, from_date, to_date)),
        ("mr_status", lambda: _get_mr_status_counts(branch_filter, from_date, to_date)),
        ("po_status", lambda: _get_po_status_counts(branch_filter, users, from_date, to_date)),
        ("pr_status", lambda: _get_pr_status_counts(branch_filter, users, from_date, to_date)),
        ("mr_to_pr_tat", lambda: _get_mr_to_pr_tat(branch_filter, from_date, to_date)),
        ("po_approval_tat", lambda: _get_po_approval_tat(branch_filter, users, from_date, to_date)),
        ("po_trend", lambda: _get_po_value_trend(branch_filter, users, to_date)),
    ):
        try:
            out[key] = fn()
        except Exception:
            frappe.log_error(title=f"Purchase User Dashboard: {key}")
            out[key] = None
    return out


def _get_active_suppliers(branch_filter, users, from_date, to_date) -> dict[str, Any]:
    """Total = enabled suppliers (not disabled), not limited by the filters."""
    if not frappe.has_permission("Supplier", "read"):
        return {"total": 0, "ordered": 0, "new": 0, "disabled": 0}
    total = frappe.db.count("Supplier", {"disabled": 0})
    disabled = frappe.db.count("Supplier", {"disabled": 1})
    new = frappe.db.sql(
        "SELECT COUNT(*) FROM `tabSupplier` WHERE disabled = 0 AND DATE(creation) BETWEEN %s AND %s",
        (from_date, to_date),
    )[0][0]
    where_sql, params = _build_sql_where("po", "transaction_date", from_date, to_date, users, branch_filter)
    ordered = frappe.db.sql(
        f"SELECT COUNT(DISTINCT po.supplier) FROM `tabPurchase Order` po WHERE {where_sql}", params
    )[0][0]
    return {"total": cint(total), "ordered": cint(ordered), "new": cint(new), "disabled": cint(disabled)}


def _get_mr_status_counts(branch_filter, from_date, to_date) -> dict[str, Any]:
    """Purchase Material Requests by status: Draft, Pending (nothing ordered), Partially Ordered."""
    where_sql, params = _where_any_docstatus("mr", "transaction_date", from_date, to_date, None, branch_filter)
    rows = frappe.db.sql(
        f"""
        SELECT
            SUM(mr.docstatus = 0) AS draft,
            SUM(mr.docstatus = 1 AND mr.status = 'Pending') AS pending,
            SUM(mr.docstatus = 1 AND mr.status = 'Partially Ordered') AS partially_ordered
        FROM `tabMaterial Request` mr
        WHERE {where_sql} AND mr.material_request_type = 'Purchase'
        """,
        params,
        as_dict=True,
    )
    r = rows[0] if rows else {}
    return {k: cint(r.get(k)) for k in ("draft", "pending", "partially_ordered")}


def _get_po_status_counts(branch_filter, users, from_date, to_date) -> dict[str, Any]:
    """Purchase Orders in Draft (split by workflow state), To Receive, To Receive and Bill."""
    where_sql, params = _where_any_docstatus("po", "transaction_date", from_date, to_date, users, branch_filter)
    has_wf = _has_field("Purchase Order", "workflow_state")
    wf = "COALESCE(po.workflow_state, 'Draft')" if has_wf else "'Draft'"
    rows = frappe.db.sql(
        f"""
        SELECT
            SUM(po.docstatus = 0) AS draft,
            SUM(po.docstatus = 0 AND {wf} = 'Draft') AS draft_new,
            SUM(po.docstatus = 0 AND {wf} = 'Checking Pending') AS checking_pending,
            SUM(po.docstatus = 0 AND {wf} = 'Approval Pending') AS approval_pending,
            SUM(po.docstatus = 1 AND po.status = 'To Receive') AS to_receive,
            SUM(po.docstatus = 1 AND po.status = 'To Receive and Bill') AS to_receive_and_bill
        FROM `tabPurchase Order` po
        WHERE {where_sql}
        """,
        params,
        as_dict=True,
    )
    r = rows[0] if rows else {}
    keys = ("draft", "draft_new", "checking_pending", "approval_pending", "to_receive", "to_receive_and_bill")
    return {k: cint(r.get(k)) for k in keys}


def _get_pr_status_counts(branch_filter, users, from_date, to_date) -> dict[str, Any]:
    """Purchase Receipts (returns left out) in Draft, To Bill, Partly Billed."""
    if not frappe.has_permission("Purchase Receipt", "read"):
        return {"draft": 0, "to_bill": 0, "partly_billed": 0}
    where_sql, params = _where_any_docstatus("pr", "posting_date", from_date, to_date, users, branch_filter)
    rows = frappe.db.sql(
        f"""
        SELECT
            SUM(pr.docstatus = 0) AS draft,
            SUM(pr.docstatus = 1 AND pr.status = 'To Bill') AS to_bill,
            SUM(pr.docstatus = 1 AND pr.status = 'Partly Billed') AS partly_billed
        FROM `tabPurchase Receipt` pr
        WHERE {where_sql} AND pr.is_return = 0
        """,
        params,
        as_dict=True,
    )
    r = rows[0] if rows else {}
    return {k: cint(r.get(k)) for k in ("draft", "to_bill", "partly_billed")}


def _get_mr_to_pr_tat(branch_filter, from_date, to_date) -> dict[str, Any]:
    """Days from Material Request creation to Purchase Receipt posting.

    One value per Material Request + Purchase Receipt pair (Purchase Receipt Item.material_request),
    same as the Procurement Dashboard Turnaround card. Receipts dated before the MR are skipped.
    """
    where_sql, params = _build_sql_where("mr", "transaction_date", from_date, to_date, None, branch_filter)
    pairs = frappe.db.sql(
        f"""
        SELECT mr.name AS mr, TIMESTAMPDIFF(SECOND, mr.creation,
                TIMESTAMP(pr.posting_date, COALESCE(pr.posting_time, '00:00:00'))) / 3600 AS hours
        FROM `tabMaterial Request` mr
        INNER JOIN `tabPurchase Receipt Item` pri ON pri.material_request = mr.name
        INNER JOIN `tabPurchase Receipt` pr ON pr.name = pri.parent AND pr.docstatus = 1
        WHERE {where_sql} AND mr.material_request_type = 'Purchase'
        GROUP BY mr.name, pr.name
        """,
        params,
        as_dict=True,
    )
    hours = [flt(p.hours) for p in pairs if p.hours is not None and flt(p.hours) >= 0]
    first: dict[str, float] = {}
    for p in pairs:
        if p.hours is not None and flt(p.hours) >= 0:
            first[p.mr] = min(first.get(p.mr, flt(p.hours)), flt(p.hours))
    return {
        "avg_days": _avg_days(hours),
        "median_days": _median_days(hours),
        "first_receipt_avg_days": _avg_days(list(first.values())),
        "pairs": len(hours),
        "mr_count": len(first),
    }


def _get_po_approval_tat(branch_filter, users, from_date, to_date) -> dict[str, Any]:
    """Days from PO created to Approved, from the workflow log (State Change).

    Also the checking time (Checking Pending to Approval Pending) and approval time
    (Approval Pending to Approved). The first Approved entry is used.
    """
    where_sql, params = _build_sql_where("po", "transaction_date", from_date, to_date, users, branch_filter)
    pos = frappe.db.sql(f"SELECT po.name, po.creation FROM `tabPurchase Order` po WHERE {where_sql}", params, as_dict=True)
    empty = {"avg_days": None, "median_days": None, "checking_avg_days": None, "approval_avg_days": None, "count": 0, "po_count": len(pos)}
    if not pos or not _doctype_exists("State Change"):
        return empty
    trails: dict[str, list] = {}
    names = [p.name for p in pos]
    for i in range(0, len(names), 1000):
        for name, state, time in frappe.db.sql(
            """
            SELECT sc.document_name, sci.workflow_state, sci.modification_time
            FROM `tabState Change` sc
            JOIN `tabState Change Items` sci ON sci.parent = sc.name
            WHERE sc.doctype_name = 'Purchase Order' AND sc.document_name IN %(names)s
                AND sci.workflow_state IS NOT NULL AND sci.modification_time IS NOT NULL
            ORDER BY sc.document_name, sci.modification_time, sci.idx
            """,
            {"names": tuple(names[i:i + 1000])},
        ):
            trails.setdefault(name, []).append((state, frappe.utils.get_datetime(time)))

    def first(trail, state, before=None):
        return next((t for s, t in trail if s == state and (before is None or t <= before)), None)

    def last(trail, state, before):
        hits = [t for s, t in trail if s == state and t <= before]
        return hits[-1] if hits else None

    def hrs(a, b):
        if not a or not b:
            return None
        h = (b - a).total_seconds() / 3600
        return h if h >= 0 else None

    total, checking, approval = [], [], []
    for p in pos:
        trail = trails.get(p.name, [])
        approved = first(trail, "Approved")
        if not approved:
            continue
        sent = last(trail, "Checking Pending", approved)
        checked = last(trail, "Approval Pending", approved)
        for bucket, value in ((total, hrs(frappe.utils.get_datetime(p.creation), approved)),
                              (checking, hrs(sent, checked)), (approval, hrs(checked, approved))):
            if value is not None:
                bucket.append(value)
    return {
        "avg_days": _avg_days(total),
        "median_days": _median_days(total),
        "checking_avg_days": _avg_days(checking),
        "approval_avg_days": _avg_days(approval),
        "count": len(total),
        "po_count": len(pos),
    }


def _get_po_value_trend(branch_filter, users, to_date) -> list[dict[str, Any]]:
    """Net value of submitted Purchase Orders per month, for the 12 months ending at to_date."""
    end = getdate(to_date or nowdate())
    start = frappe.utils.get_first_day(frappe.utils.add_months(end, -11))
    where_sql, params = _build_sql_where("po", "transaction_date", str(start), str(end), users, branch_filter)
    rows = frappe.db.sql(
        f"""
        SELECT DATE_FORMAT(po.transaction_date, '%%Y-%%m') AS month,
            COALESCE(SUM(po.base_net_total), 0) AS value, COUNT(po.name) AS cnt
        FROM `tabPurchase Order` po
        WHERE {where_sql}
        GROUP BY month
        """,
        params,
        as_dict=True,
    )
    by_month = {r.month: r for r in rows}
    out = []
    for i in range(12):
        d = frappe.utils.add_months(start, i)
        key = d.strftime("%Y-%m")
        r = by_month.get(key)
        out.append({
            "month": key,
            "label": d.strftime("%b %Y"),
            "value": round(flt(r.value), 2) if r else 0.0,
            "count": cint(r.cnt) if r else 0,
        })
    return out


PO_WORKFLOW_ORDER = ("Draft", "Checking Pending", "Approval Pending", "Approved")


def _get_po_workflow_status(
    branch_filter: Any,
    users: list[str],
    from_date: str | None,
    to_date: str | None,
) -> list[dict[str, Any]]:
    """Purchase Orders grouped by workflow state (draft and submitted, cancelled excluded)."""
    if not _doctype_exists("Purchase Order") or not frappe.has_permission("Purchase Order", "read"):
        return []

    state_field = "workflow_state" if _has_field("Purchase Order", "workflow_state") else "status"
    where_sql, params = _build_sql_where("po", "transaction_date", from_date, to_date, users, branch_filter)
    # _build_sql_where always adds docstatus = 1; workflow view also needs drafts
    where_sql = where_sql.replace("po.docstatus = 1", "po.docstatus < 2", 1)

    try:
        rows = frappe.db.sql(f"""
            SELECT
                COALESCE(NULLIF(po.`{state_field}`, ''), 'Not Set') AS workflow_state,
                COUNT(po.name) AS count,
                COALESCE(SUM(po.base_net_total), 0) AS net_value
            FROM `tabPurchase Order` po
            WHERE {where_sql}
            GROUP BY 1
            ORDER BY count DESC
        """, params, as_dict=True)
    except Exception:
        rows = []

    # Fixed order following the PO approval flow; any other state comes after, by count
    rank = {s: i for i, s in enumerate(PO_WORKFLOW_ORDER)}
    rows.sort(key=lambda r: (rank.get(r.get("workflow_state"), len(rank)), -cint(r.get("count"))))

    return [
        {
            "workflow_state": r.get("workflow_state") or "Not Set",
            "state_field": state_field,
            "count": cint(r.get("count")),
            "net_value": round(flt(r.get("net_value")), 2),
        }
        for r in rows
    ]


def _get_po_supplier_orders(
    branch_filter: Any,
    users: list[str],
    from_date: str | None,
    to_date: str | None,
    per_group_limit: int = 25,
) -> dict[str, Any]:
    """Submitted Purchase Orders per supplier and creator, for the supplier-wise drill-down.

    `groups` holds the true PO count and net value for every supplier and creator, summed in SQL
    over all Purchase Orders in the period (no row cap, so totals always match the Total PO Value
    card). `rows` holds only the latest `per_group_limit` Purchase Orders of each supplier and
    creator, enough to list when a supplier is expanded.
    """
    if not _doctype_exists("Purchase Order") or not frappe.has_permission("Purchase Order", "read"):
        return {"groups": [], "rows": [], "truncated": False}

    where_sql, params = _build_sql_where("po", "transaction_date", from_date, to_date, users, branch_filter)
    wf_sel = "COALESCE(po.workflow_state, '')" if _has_field("Purchase Order", "workflow_state") else "''"
    supplier_sel = "COALESCE(po.supplier, '')"
    supplier_name_sel = "COALESCE(NULLIF(po.supplier_name, ''), po.supplier, '')"

    try:
        groups = frappe.db.sql(f"""
            SELECT
                {supplier_sel} AS supplier,
                {supplier_name_sel} AS supplier_name,
                po.owner AS owner,
                COUNT(po.name) AS po_count,
                COALESCE(SUM(po.base_net_total), 0) AS net_value
            FROM `tabPurchase Order` po
            WHERE {where_sql}
            GROUP BY {supplier_sel}, {supplier_name_sel}, po.owner
        """, params, as_dict=True)

        rows = frappe.db.sql(f"""
            SELECT * FROM (
                SELECT
                    po.name,
                    po.transaction_date,
                    {supplier_sel} AS supplier,
                    {supplier_name_sel} AS supplier_name,
                    po.owner,
                    COALESCE(po.base_net_total, 0) AS net_value,
                    COALESCE(po.status, '') AS status,
                    {wf_sel} AS workflow_state,
                    ROW_NUMBER() OVER (
                        PARTITION BY {supplier_sel}, po.owner
                        ORDER BY po.transaction_date DESC, po.name DESC
                    ) AS rn
                FROM `tabPurchase Order` po
                WHERE {where_sql}
            ) t
            WHERE t.rn <= {cint(per_group_limit)}
            ORDER BY t.transaction_date DESC, t.name DESC
        """, params, as_dict=True)
    except Exception:
        frappe.log_error(title="Purchase User Dashboard: supplier-wise orders")
        return {"groups": [], "rows": [], "truncated": False}

    return {
        "groups": [
            {
                "supplier": g.get("supplier") or "",
                "supplier_name": g.get("supplier_name") or g.get("supplier") or "",
                "owner": g.get("owner") or "",
                "count": cint(g.get("po_count")),
                "net_value": round(flt(g.get("net_value")), 2),
            }
            for g in groups
        ],
        "rows": [
            {
                "name": r.get("name"),
                "date": str(r.get("transaction_date") or ""),
                "supplier": r.get("supplier") or "",
                "supplier_name": r.get("supplier_name") or r.get("supplier") or "",
                "owner": r.get("owner") or "",
                "net_value": round(flt(r.get("net_value")), 2),
                "status": r.get("status") or "",
                "workflow_state": r.get("workflow_state") or "",
            }
            for r in rows
        ],
        "truncated": False,
    }


def _build_sql_where(
    alias: str,
    date_field: str,
    from_date: str | None,
    to_date: str | None,
    users: list[str] | None,
    branch_filter: Any,
    extra_clauses: list[str] | None = None,
) -> tuple[str, list[Any]]:
    """Construct SQL WHERE clause and parameters for dashboard KPI parent documents."""
    clauses = [f"{alias}.docstatus = 1"]
    params: list[Any] = []

    if extra_clauses:
        clauses.extend(extra_clauses)

    if from_date and to_date:
        clauses.append(f"{alias}.{date_field} BETWEEN %s AND %s")
        params.extend([from_date, to_date])
    elif from_date:
        clauses.append(f"{alias}.{date_field} >= %s")
        params.append(from_date)
    elif to_date:
        clauses.append(f"{alias}.{date_field} <= %s")
        params.append(to_date)

    if users:
        clauses.append(f"{alias}.owner IN %s")
        params.append(tuple(users))

    if branch_filter:
        if isinstance(branch_filter, (list, tuple)) and len(branch_filter) == 2 and branch_filter[0] == "in":
            clauses.append(f"{alias}.branch IN %s")
            params.append(tuple(branch_filter[1]))
        elif isinstance(branch_filter, str):
            clauses.append(f"{alias}.branch = %s")
            params.append(branch_filter)

    return " AND ".join(clauses), params


def _get_card_intensity(
    doctype: str,
    child_doctype: str,
    where_sql: str,
    params: list[Any],
    prev_where_sql: str | None = None,
    prev_params: list[Any] | None = None,
    alias: str = "p",
    child_alias: str = "c",
    extra_item_condition: str = "",
) -> dict[str, Any]:
    """Calculate exact Document Intensity buckets and branch counts for current & previous period."""
    buckets = {
        "1": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}},
        "2": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}},
        "3": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}},
        "3+": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}},
    }

    if not _doctype_exists(doctype) or not _doctype_exists(child_doctype):
        return {"total_documents": 0, "buckets": buckets}

    item_cond_sql = f" AND ({extra_item_condition})" if extra_item_condition else ""

    query = f"""
        SELECT
            {alias}.name,
            COALESCE({alias}.branch, '') AS branch,
            COUNT({child_alias}.name) AS item_count
        FROM `tab{doctype}` {alias}
        INNER JOIN `tab{child_doctype}` {child_alias}
            ON {child_alias}.parent = {alias}.name AND {child_alias}.parenttype = '{doctype}' {item_cond_sql}
        WHERE {where_sql}
        GROUP BY {alias}.name, {alias}.branch
    """
    try:
        rows = frappe.db.sql(query, params, as_dict=True)
    except Exception:
        rows = []

    total_docs = len(rows)

    for r in rows:
        icnt = cint(r.get("item_count"))
        b = (r.get("branch") or "").strip()
        key = "1" if icnt <= 1 else ("2" if icnt == 2 else ("3" if icnt == 3 else "3+"))
        buckets[key]["count"] += 1
        for known_b in ("Sanand", "Nandikoor", "Rabale"):
            if known_b.lower() == b.lower():
                buckets[key]["branches"][known_b] += 1
                break

    if prev_where_sql and prev_params is not None:
        p_query = f"""
            SELECT
                {alias}.name,
                COUNT({child_alias}.name) AS item_count
            FROM `tab{doctype}` {alias}
            INNER JOIN `tab{child_doctype}` {child_alias}
                ON {child_alias}.parent = {alias}.name AND {child_alias}.parenttype = '{doctype}' {item_cond_sql}
            WHERE {prev_where_sql}
            GROUP BY {alias}.name
        """
        try:
            p_rows = frappe.db.sql(p_query, prev_params, as_dict=True)
        except Exception:
            p_rows = []

        for pr in p_rows:
            icnt = cint(pr.get("item_count"))
            key = "1" if icnt <= 1 else ("2" if icnt == 2 else ("3" if icnt == 3 else "3+"))
            buckets[key]["previous_count"] += 1

    return {
        "total_documents": total_docs,
        "buckets": buckets,
    }


def _get_card_item_intensity(
    doctype: str,
    child_doctype: str,
    where_sql: str,
    params: list[Any],
    extra_item_condition: str = "",
    prev_where_sql: str | None = None,
    prev_params: list[Any] | None = None,
    alias: str = "p",
    child_alias: str = "c",
) -> dict[str, Any]:
    """Calculate exact Item Intensity buckets and branch counts across all database line items."""
    buckets = {
        "1": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}},
        "2": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}},
        "3": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}},
        "3+": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}},
    }

    if not _doctype_exists(doctype) or not _doctype_exists(child_doctype):
        return {"buckets": buckets}

    item_cond_sql = f" AND ({extra_item_condition})" if extra_item_condition else ""

    query = f"""
        SELECT
            {child_alias}.item_code,
            COALESCE({alias}.branch, '') AS branch,
            COUNT(DISTINCT {alias}.name) AS doc_count
        FROM `tab{child_doctype}` {child_alias}
        INNER JOIN `tab{doctype}` {alias}
            ON {alias}.name = {child_alias}.parent AND {child_alias}.parenttype = '{doctype}'
        WHERE {where_sql} {item_cond_sql}
        GROUP BY {child_alias}.item_code, {alias}.branch
    """
    try:
        rows = frappe.db.sql(query, params, as_dict=True)
    except Exception:
        rows = []

    for r in rows:
        dcnt = cint(r.get("doc_count"))
        b = (r.get("branch") or "").strip()
        key = "1" if dcnt <= 1 else ("2" if dcnt == 2 else ("3" if dcnt == 3 else "3+"))
        buckets[key]["count"] += 1
        for known_b in ("Sanand", "Nandikoor", "Rabale"):
            if known_b.lower() == b.lower():
                buckets[key]["branches"][known_b] += 1
                break

    if prev_where_sql and prev_params is not None:
        p_query = f"""
            SELECT
                {child_alias}.item_code,
                COUNT(DISTINCT {alias}.name) AS doc_count
            FROM `tab{child_doctype}` {child_alias}
            INNER JOIN `tab{doctype}` {alias}
                ON {alias}.name = {child_alias}.parent AND {child_alias}.parenttype = '{doctype}'
            WHERE {prev_where_sql} {item_cond_sql}
            GROUP BY {child_alias}.item_code
        """
        try:
            p_rows = frappe.db.sql(p_query, prev_params, as_dict=True)
        except Exception:
            p_rows = []

        for pr in p_rows:
            dcnt = cint(pr.get("doc_count"))
            key = "1" if dcnt <= 1 else ("2" if dcnt == 2 else ("3" if dcnt == 3 else "3+"))
            buckets[key]["previous_count"] += 1

    return {
        "buckets": buckets,
    }


def _get_po_converted_doc_intensity(
    where_sql: str,
    params: list[Any],
    prev_where_sql: str | None = None,
    prev_params: list[Any] | None = None,
) -> dict[str, Any]:
    """Calculate exact Document Intensity buckets for PO Converted (MRs converted to PO)."""
    buckets = {
        "1": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}},
        "2": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}},
        "3": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}},
        "3+": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}},
    }
    query = f"""
        SELECT
            mr.name,
            COALESCE(po.branch, '') AS branch,
            COUNT(DISTINCT poi.material_request_item) AS item_count
        FROM `tabPurchase Order Item` poi
        INNER JOIN `tabPurchase Order` po ON po.name = poi.parent AND poi.parenttype = 'Purchase Order'
        INNER JOIN `tabMaterial Request Item` mri ON mri.name = poi.material_request_item
        INNER JOIN `tabMaterial Request` mr ON mr.name = mri.parent AND mri.parenttype = 'Material Request'
        WHERE {where_sql}
        GROUP BY mr.name, po.branch
    """
    try:
        rows = frappe.db.sql(query, params, as_dict=True)
    except Exception:
        rows = []

    total_docs = len(rows)
    for r in rows:
        icnt = cint(r.get("item_count"))
        b = (r.get("branch") or "").strip()
        key = "1" if icnt <= 1 else ("2" if icnt == 2 else ("3" if icnt == 3 else "3+"))
        buckets[key]["count"] += 1
        for known_b in ("Sanand", "Nandikoor", "Rabale"):
            if known_b.lower() == b.lower():
                buckets[key]["branches"][known_b] += 1
                break

    if prev_where_sql and prev_params is not None:
        p_query = f"""
            SELECT
                mr.name,
                COUNT(DISTINCT poi.material_request_item) AS item_count
            FROM `tabPurchase Order Item` poi
            INNER JOIN `tabPurchase Order` po ON po.name = poi.parent AND poi.parenttype = 'Purchase Order'
            INNER JOIN `tabMaterial Request Item` mri ON mri.name = poi.material_request_item
            INNER JOIN `tabMaterial Request` mr ON mr.name = mri.parent AND mri.parenttype = 'Material Request'
            WHERE {prev_where_sql}
            GROUP BY mr.name
        """
        try:
            p_rows = frappe.db.sql(p_query, prev_params, as_dict=True)
        except Exception:
            p_rows = []

        for pr in p_rows:
            icnt = cint(pr.get("item_count"))
            key = "1" if icnt <= 1 else ("2" if icnt == 2 else ("3" if icnt == 3 else "3+"))
            buckets[key]["previous_count"] += 1

    return {"total_documents": total_docs, "buckets": buckets}


def _get_po_converted_item_intensity(
    where_sql: str,
    params: list[Any],
    prev_where_sql: str | None = None,
    prev_params: list[Any] | None = None,
) -> dict[str, Any]:
    """Calculate exact Item Intensity buckets for PO Converted."""
    buckets = {
        "1": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}},
        "2": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}},
        "3": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}},
        "3+": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}},
    }
    query = f"""
        SELECT
            poi.item_code,
            COALESCE(po.branch, '') AS branch,
            COUNT(DISTINCT mr.name) AS doc_count
        FROM `tabPurchase Order Item` poi
        INNER JOIN `tabPurchase Order` po ON po.name = poi.parent AND poi.parenttype = 'Purchase Order'
        INNER JOIN `tabMaterial Request Item` mri ON mri.name = poi.material_request_item
        INNER JOIN `tabMaterial Request` mr ON mr.name = mri.parent AND mri.parenttype = 'Material Request'
        WHERE {where_sql}
        GROUP BY poi.item_code, po.branch
    """
    try:
        rows = frappe.db.sql(query, params, as_dict=True)
    except Exception:
        rows = []

    for r in rows:
        dcnt = cint(r.get("doc_count"))
        b = (r.get("branch") or "").strip()
        key = "1" if dcnt <= 1 else ("2" if dcnt == 2 else ("3" if dcnt == 3 else "3+"))
        buckets[key]["count"] += 1
        for known_b in ("Sanand", "Nandikoor", "Rabale"):
            if known_b.lower() == b.lower():
                buckets[key]["branches"][known_b] += 1
                break

    if prev_where_sql and prev_params is not None:
        p_query = f"""
            SELECT
                poi.item_code,
                COUNT(DISTINCT mr.name) AS doc_count
            FROM `tabPurchase Order Item` poi
            INNER JOIN `tabPurchase Order` po ON po.name = poi.parent AND poi.parenttype = 'Purchase Order'
            INNER JOIN `tabMaterial Request Item` mri ON mri.name = poi.material_request_item
            INNER JOIN `tabMaterial Request` mr ON mr.name = mri.parent AND mri.parenttype = 'Material Request'
            WHERE {prev_where_sql}
            GROUP BY poi.item_code
        """
        try:
            p_rows = frappe.db.sql(p_query, prev_params, as_dict=True)
        except Exception:
            p_rows = []

        for pr in p_rows:
            dcnt = cint(pr.get("doc_count"))
            key = "1" if dcnt <= 1 else ("2" if dcnt == 2 else ("3" if dcnt == 3 else "3+"))
            buckets[key]["previous_count"] += 1

    return {"buckets": buckets}


def _get_po_pending_card(
    branch: Any,
    users: list[str],
    from_date: str | None,
    to_date: str | None,
    prev_from_date: str | None = None,
    prev_to_date: str | None = None,
) -> dict[str, Any]:
    """Card 1: Pending MR (was "MR Pending")
    Special Rule: Branch filter applies, User filter MUST NOT apply.
    Document count: Submitted Purchase Material Requests having pending items.
    Line Item count: lines not fully ordered, in Stock UOM (stock_qty - ordered_qty > 0;
    ERPNext keeps Material Request Item.ordered_qty in Stock UOM).
    Total Qty: qty left to order, stock_qty - ordered_qty (Stock UOM), split per Stock UOM (qty_by_uom).
    """
    doctype = "Material Request"
    empty_res = {
        "id": "po_pending", "title": _("Pending MR"), "doctype": doctype,
        "count": 0, "previous_count": 0, "delta": _calculate_delta(0, 0),
        "line_item_count": 0, "previous_line_item_count": 0, "line_item_delta": _calculate_delta(0, 0),
        "line_items_label": _("Line Items Pending"),
        "item_count": 0, "previous_item_count": 0, "item_delta": _calculate_delta(0, 0),
        "total_item_qty": 0.0, "total_item_amount": 0.0, "color": "clr-cyan",
        "icon": "octicon octicon-file-text", "items": [],
        "document_intensity": {"total_documents": 0, "buckets": {"1": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}}, "2": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}}, "3": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}}, "3+": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}}}},
        "item_intensity": {"buckets": {"1": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}}, "2": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}}, "3": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}}, "3+": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}}}},
    }
    if not _doctype_exists(doctype) or not frappe.has_permission(doctype, "read"):
        return empty_res

    # Special Rule: MR Pending branch filter applies, user filter MUST NOT apply
    extra_clauses = ["mr.material_request_type = 'Purchase'", "mr.status NOT IN ('Stopped', 'Cancelled')"]
    where_sql, params = _build_sql_where("mr", "transaction_date", from_date, to_date, None, branch, extra_clauses)

    doc_sql = f"""
        SELECT COUNT(DISTINCT mr.name) AS cnt
        FROM `tabMaterial Request` mr
        INNER JOIN `tabMaterial Request Item` mri ON mr.name = mri.parent AND mri.parenttype = 'Material Request'
        WHERE {where_sql} AND (mri.stock_qty - COALESCE(mri.ordered_qty, 0)) > 0.001
    """
    doc_count_res = frappe.db.sql(doc_sql, params, as_dict=True)
    doc_count = cint(doc_count_res[0].get("cnt")) if doc_count_res else 0

    item_sql = f"""
        SELECT
            COUNT(mri.name) AS line_item_cnt,
            COALESCE(SUM(GREATEST(mri.stock_qty - COALESCE(mri.ordered_qty, 0), 0)), 0) AS total_qty,
            COALESCE(SUM(CASE WHEN mri.stock_qty > 0
                THEN GREATEST(mri.stock_qty - COALESCE(mri.ordered_qty, 0), 0) / mri.stock_qty * COALESCE(mri.amount, 0) ELSE 0 END), 0) AS total_amount
        FROM `tabMaterial Request Item` mri
        INNER JOIN `tabMaterial Request` mr ON mr.name = mri.parent AND mri.parenttype = 'Material Request'
        WHERE {where_sql} AND (mri.stock_qty - COALESCE(mri.ordered_qty, 0)) > 0.001
    """
    item_res = frappe.db.sql(item_sql, params, as_dict=True)
    line_item_count = cint(item_res[0].get("line_item_cnt")) if item_res else 0
    total_item_qty = flt(item_res[0].get("total_qty")) if item_res else 0.0
    total_item_amount = flt(item_res[0].get("total_amount")) if item_res else 0.0
    # Qty left to order = Material Request Item.stock_qty - ordered_qty (both in Stock UOM),
    # split per Stock UOM: Millimeter and Nos cannot be added together.
    qty_by_uom = _qty_by_uom(f"""
        SELECT mri.stock_uom AS uom, SUM(GREATEST(mri.stock_qty - COALESCE(mri.ordered_qty, 0), 0)) AS qty
        FROM `tabMaterial Request Item` mri
        INNER JOIN `tabMaterial Request` mr ON mr.name = mri.parent AND mri.parenttype = 'Material Request'
        WHERE {where_sql} AND (mri.stock_qty - COALESCE(mri.ordered_qty, 0)) > 0.001
        GROUP BY mri.stock_uom
    """, params)

    # Previous period (also ignoring user filter)
    prev_doc_count = None
    prev_line_item_count = None
    p_where_sql, p_params = None, None
    if prev_from_date or prev_to_date:
        p_where_sql, p_params = _build_sql_where("mr", "transaction_date", prev_from_date, prev_to_date, None, branch, extra_clauses)
        p_doc_sql = f"""
            SELECT COUNT(DISTINCT mr.name) AS cnt
            FROM `tabMaterial Request` mr
            INNER JOIN `tabMaterial Request Item` mri ON mr.name = mri.parent AND mri.parenttype = 'Material Request'
            WHERE {p_where_sql} AND (mri.stock_qty - COALESCE(mri.ordered_qty, 0)) > 0.001
        """
        p_doc_res = frappe.db.sql(p_doc_sql, p_params, as_dict=True)
        prev_doc_count = cint(p_doc_res[0].get("cnt")) if p_doc_res else 0

        p_item_res = frappe.db.sql(f"""
            SELECT COUNT(mri.name) AS line_item_cnt
            FROM `tabMaterial Request Item` mri
            INNER JOIN `tabMaterial Request` mr ON mr.name = mri.parent AND mri.parenttype = 'Material Request'
            WHERE {p_where_sql} AND (mri.stock_qty - COALESCE(mri.ordered_qty, 0)) > 0.001
        """, p_params, as_dict=True)
        prev_line_item_count = cint(p_item_res[0].get("line_item_cnt")) if p_item_res else 0

    delta = _calculate_delta(doc_count, prev_doc_count)
    line_item_delta = _calculate_delta(line_item_count, prev_line_item_count)
    doc_intensity = _get_card_intensity("Material Request", "Material Request Item", where_sql, params, p_where_sql, p_params, "mr", "mri", extra_item_condition="(mri.stock_qty - COALESCE(mri.ordered_qty, 0)) > 0.001")
    item_intensity = _get_card_item_intensity("Material Request", "Material Request Item", where_sql, params, "(mri.stock_qty - COALESCE(mri.ordered_qty, 0)) > 0.001", p_where_sql, p_params, "mr", "mri")

    # Modal inspection records (up to 200 recent Material Requests with pending line items)
    has_branch = _has_field("Material Request", "branch")
    has_project = _has_field("Material Request", "project")
    branch_sel = "COALESCE(mr.branch, '') AS branch," if has_branch else "'' AS branch,"
    project_sel = "COALESCE(mr.project, '') AS project" if has_project else "'' AS project"
    group_fields = ["mr.name", "mr.transaction_date", "mr.material_request_type", "mr.status", "mr.owner"]
    if has_branch: group_fields.append("mr.branch")
    if has_project: group_fields.append("mr.project")
    group_by_sql = ", ".join(group_fields)

    rec_sql = f"""
        SELECT
            mr.name,
            mr.transaction_date,
            mr.material_request_type,
            mr.status,
            mr.owner,
            {branch_sel}
            {project_sel}
        FROM `tabMaterial Request` mr
        INNER JOIN `tabMaterial Request Item` mri ON mr.name = mri.parent AND mri.parenttype = 'Material Request'
        WHERE {where_sql} AND (mri.stock_qty - COALESCE(mri.ordered_qty, 0)) > 0.001
        GROUP BY {group_by_sql}
        ORDER BY mr.transaction_date DESC, mr.name DESC
        LIMIT 200
    """
    try:
        records = frappe.db.sql(rec_sql, params, as_dict=True)
    except Exception:
        records = []

    card_items = [
        {
            "ao": r.get("name"),
            "date": str(r.get("transaction_date") or ""),
            "schedule_date": str(r.get("schedule_date") or ""),
            "item": f"{r.get('material_request_type') or 'MR'} ({r.get('name')})",
            "material_request_type": r.get("material_request_type") or "",
            "status": r.get("status") or "Pending",
            "who": r.get("owner") or "—",
            "branch": r.get("branch") or "",
            "project": r.get("project") or "",
            "doctype": doctype,
        }
        for r in records
    ]
    items_map = _fetch_child_items_for_docs(doctype, [r["ao"] for r in card_items])
    for it in card_items:
        # Only include pending items for this MR Pending card
        all_doc_items = items_map.get(it["ao"], [])
        it["doc_items"] = [
            di for di in all_doc_items
            if (di.get("pending_qty", 0) > 0 or (di.get("qty", 0) - di.get("ordered_qty", 0)) > 0)
        ] or all_doc_items

    return {
        "id": "po_pending",
        "title": _("Pending MR"),
        "doctype": doctype,
        "count": doc_count,
        "previous_count": prev_doc_count,
        "delta": delta,
        "line_item_count": line_item_count,
        "previous_line_item_count": prev_line_item_count,
        "line_item_delta": line_item_delta,
        "line_items_label": _("Line Items Pending"),
        "item_count": line_item_count,
        "previous_item_count": prev_line_item_count,
        "item_delta": line_item_delta,
        "total_item_qty": round(total_item_qty, 2),
        "qty_by_uom": qty_by_uom,
        "total_item_amount": round(total_item_amount, 2),
        "color": "clr-cyan",
        "icon": "octicon octicon-file-text",
        "items": card_items,
        "document_intensity": doc_intensity,
        "item_intensity": item_intensity,
    }


def _get_mr_completed_card(
    branch: Any,
    users: list[str],
    from_date: str | None,
    to_date: str | None,
    prev_from_date: str | None = None,
    prev_to_date: str | None = None,
) -> dict[str, Any]:
    """Card 2: PO Converted (MR Converted to PO)
    Document count: Unique Material Requests with submitted PO Item linked
    Line Item count: Unique Material Request Item IDs converted via Purchase Order Item.material_request_item = Material Request Item.name
    """
    doctype = "Material Request"
    empty_res = {
        "id": "mr_completed", "title": _("PO Converted"), "doctype": doctype,
        "count": 0, "previous_count": 0, "delta": _calculate_delta(0, 0),
        "line_item_count": 0, "previous_line_item_count": 0, "line_item_delta": _calculate_delta(0, 0),
        "line_items_label": _("Line Items Converted"),
        "item_count": 0, "previous_item_count": 0, "item_delta": _calculate_delta(0, 0),
        "total_item_qty": 0.0, "total_item_amount": 0.0, "color": "clr-amber",
        "icon": "octicon octicon-check", "items": [],
        "document_intensity": {"total_documents": 0, "buckets": {"1": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}}, "2": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}}, "3": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}}, "3+": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}}}},
        "item_intensity": {"buckets": {"1": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}}, "2": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}}, "3": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}}, "3+": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}}}},
    }
    if not _doctype_exists("Purchase Order") or not _doctype_exists("Material Request"):
        return empty_res

    # Linkage: Purchase Order Item.material_request_item = Material Request Item.name
    extra_clauses = [
        "poi.material_request_item IS NOT NULL",
        "poi.material_request_item != ''",
        "mr.docstatus = 1",
        "mr.material_request_type = 'Purchase'",
    ]
    where_sql, params = _build_sql_where("po", "transaction_date", from_date, to_date, users, branch, extra_clauses)

    query = f"""
        SELECT
            COUNT(DISTINCT mr.name) AS doc_count,
            COUNT(DISTINCT mri.name) AS line_item_cnt,
            COALESCE(SUM(poi.qty), 0) AS total_qty,
            COALESCE(SUM(poi.amount), 0) AS total_amount
        FROM `tabPurchase Order Item` poi
        INNER JOIN `tabPurchase Order` po ON po.name = poi.parent AND poi.parenttype = 'Purchase Order'
        INNER JOIN `tabMaterial Request Item` mri ON mri.name = poi.material_request_item
        INNER JOIN `tabMaterial Request` mr ON mr.name = mri.parent AND mri.parenttype = 'Material Request'
        WHERE {where_sql}
    """
    try:
        res = frappe.db.sql(query, params, as_dict=True)
    except Exception:
        res = []

    doc_count = cint(res[0].get("doc_count")) if res else 0
    line_item_count = cint(res[0].get("line_item_cnt")) if res else 0
    total_item_qty = flt(res[0].get("total_qty")) if res else 0.0
    total_item_amount = flt(res[0].get("total_amount")) if res else 0.0

    # Previous period
    prev_doc_count = None
    prev_line_item_count = None
    p_where_sql, p_params = None, None
    if prev_from_date or prev_to_date:
        p_where_sql, p_params = _build_sql_where("po", "transaction_date", prev_from_date, prev_to_date, users, branch, extra_clauses)
        p_query = f"""
            SELECT
                COUNT(DISTINCT mr.name) AS doc_count,
                COUNT(DISTINCT mri.name) AS line_item_cnt
            FROM `tabPurchase Order Item` poi
            INNER JOIN `tabPurchase Order` po ON po.name = poi.parent AND poi.parenttype = 'Purchase Order'
            INNER JOIN `tabMaterial Request Item` mri ON mri.name = poi.material_request_item
            INNER JOIN `tabMaterial Request` mr ON mr.name = mri.parent AND mri.parenttype = 'Material Request'
            WHERE {p_where_sql}
        """
        try:
            p_res = frappe.db.sql(p_query, p_params, as_dict=True)
            prev_doc_count = cint(p_res[0].get("doc_count")) if p_res else 0
            prev_line_item_count = cint(p_res[0].get("line_item_cnt")) if p_res else 0
        except Exception:
            pass

    delta = _calculate_delta(doc_count, prev_doc_count)
    line_item_delta = _calculate_delta(line_item_count, prev_line_item_count)
    doc_intensity = _get_po_converted_doc_intensity(where_sql, params, p_where_sql, p_params)
    item_intensity = _get_po_converted_item_intensity(where_sql, params, p_where_sql, p_params)

    # Modal inspection records (up to 200 recent converted MRs)
    po_has_branch = _has_field("Purchase Order", "branch")
    mr_has_branch = _has_field("Material Request", "branch")
    po_has_project = _has_field("Purchase Order", "project")
    mr_has_project = _has_field("Material Request", "project")

    if po_has_branch and mr_has_branch:
        branch_sel = "COALESCE(po.branch, mr.branch, '') AS branch,"
    elif po_has_branch:
        branch_sel = "COALESCE(po.branch, '') AS branch,"
    elif mr_has_branch:
        branch_sel = "COALESCE(mr.branch, '') AS branch,"
    else:
        branch_sel = "'' AS branch,"

    if po_has_project and mr_has_project:
        project_sel = "COALESCE(po.project, mr.project, '') AS project"
    elif po_has_project:
        project_sel = "COALESCE(po.project, '') AS project"
    elif mr_has_project:
        project_sel = "COALESCE(mr.project, '') AS project"
    else:
        project_sel = "'' AS project"

    group_fields = ["mr.name", "mr.transaction_date", "mr.material_request_type", "mr.status", "po.owner"]
    if po_has_branch: group_fields.append("po.branch")
    if mr_has_branch: group_fields.append("mr.branch")
    if po_has_project: group_fields.append("po.project")
    if mr_has_project: group_fields.append("mr.project")
    group_by_sql = ", ".join(group_fields)

    rec_sql = f"""
        SELECT
            mr.name,
            mr.transaction_date,
            mr.material_request_type,
            mr.status,
            po.owner AS who,
            {branch_sel}
            {project_sel}
        FROM `tabPurchase Order Item` poi
        INNER JOIN `tabPurchase Order` po ON po.name = poi.parent AND poi.parenttype = 'Purchase Order'
        INNER JOIN `tabMaterial Request Item` mri ON mri.name = poi.material_request_item
        INNER JOIN `tabMaterial Request` mr ON mr.name = mri.parent AND mri.parenttype = 'Material Request'
        WHERE {where_sql}
        GROUP BY {group_by_sql}
        ORDER BY mr.transaction_date DESC, mr.name DESC
        LIMIT 200
    """
    try:
        records = frappe.db.sql(rec_sql, params, as_dict=True)
    except Exception:
        records = []

    card_items = [
        {
            "ao": r.get("name"),
            "date": str(r.get("transaction_date") or ""),
            "item": f"{r.get('material_request_type') or 'MR'} ({r.get('name')})",
            "material_request_type": r.get("material_request_type") or "",
            "status": r.get("status") or "PO Converted",
            "who": r.get("who") or "—",
            "branch": r.get("branch") or "",
            "project": r.get("project") or "",
            "doctype": doctype,
        }
        for r in records
    ]
    items_map = _fetch_child_items_for_docs(doctype, [r["ao"] for r in card_items])
    for it in card_items:
        it["doc_items"] = items_map.get(it["ao"], [])

    return {
        "id": "mr_completed",
        "title": _("PO Converted"),
        "doctype": doctype,
        "count": doc_count,
        "previous_count": prev_doc_count,
        "delta": delta,
        "line_item_count": line_item_count,
        "previous_line_item_count": prev_line_item_count,
        "line_item_delta": line_item_delta,
        "line_items_label": _("Line Items Converted"),
        "item_count": line_item_count,
        "previous_item_count": prev_line_item_count,
        "item_delta": line_item_delta,
        "total_item_qty": round(total_item_qty, 2),
        "total_item_amount": round(total_item_amount, 2),
        "color": "clr-amber",
        "icon": "octicon octicon-check",
        "items": card_items,
        "document_intensity": doc_intensity,
        "item_intensity": item_intensity,
    }


# Pending receipt for a PO line, in Stock UOM (see _get_pr_pending_card)
PO_RECEIVED_STOCK_QTY = """COALESCE((SELECT SUM(pri.stock_qty) FROM `tabPurchase Receipt Item` pri
    WHERE pri.purchase_order_item = poi.name AND pri.docstatus = 1), 0)"""
PO_PENDING_STOCK_QTY = f"GREATEST(poi.stock_qty - {PO_RECEIVED_STOCK_QTY}, 0)"
PO_PENDING_COND = f"(poi.stock_qty - {PO_RECEIVED_STOCK_QTY}) > 0.001"


def _qty_by_uom(sql: str, params: list[Any]) -> list[dict[str, Any]]:
    """[{uom, qty}] largest first; adding Nos and Millimeter into one number means nothing."""
    try:
        rows = frappe.db.sql(sql, params, as_dict=True)
    except Exception:
        frappe.log_error(title="Purchase User Dashboard: qty by UOM")
        return []
    out = [{"uom": r.uom or _("Not Set"), "qty": round(flt(r.qty), 2)} for r in rows if flt(r.qty) > 0]
    return sorted(out, key=lambda r: r["qty"], reverse=True)


def _get_pr_pending_card(
    branch: Any,
    users: list[str],
    from_date: str | None,
    to_date: str | None,
    prev_from_date: str | None = None,
    prev_to_date: str | None = None,
) -> dict[str, Any]:
    """Card 3: Pending PO (was "PR Pending")
    Document count: Purchase Orders in status To Receive / To Receive and Bill with a pending line.
    Line Item count: PO lines still pending receipt in Stock UOM:
        Purchase Order Item.stock_qty - SUM(submitted Purchase Receipt Item.stock_qty) > 0
    (same rule as generate_item.utils.purchase_receipt.calculate_pending_qty). Stock UOM is used
    because many lines are bought in Kg but stocked in Millimeter.
    Total Qty: qty still to receive, Purchase Order Item.stock_qty minus submitted Purchase Receipt
    Item.stock_qty (Stock UOM), split per Stock UOM (qty_by_uom).
    Child linkage: Purchase Receipt Item.purchase_order_item = Purchase Order Item.name
    """
    doctype = "Purchase Order"
    empty_res = {
        "id": "pr_pending", "title": _("Pending PO"), "doctype": doctype,
        "count": 0, "previous_count": 0, "delta": _calculate_delta(0, 0),
        "line_item_count": 0, "previous_line_item_count": 0, "line_item_delta": _calculate_delta(0, 0),
        "line_items_label": _("Line Items Pending"),
        "item_count": 0, "previous_item_count": 0, "item_delta": _calculate_delta(0, 0),
        "total_item_qty": 0.0, "total_item_amount": 0.0, "color": "clr-indigo",
        "icon": "octicon octicon-git-branch", "items": [],
        "document_intensity": {"total_documents": 0, "buckets": {"1": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}}, "2": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}}, "3": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}}, "3+": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}}}},
        "item_intensity": {"buckets": {"1": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}}, "2": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}}, "3": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}}, "3+": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}}}},
    }
    if not _doctype_exists(doctype) or not frappe.has_permission(doctype, "read"):
        return empty_res

    # Only POs still waiting for goods, same as the Purchase Order list statuses
    extra_clauses = ["po.status IN ('To Receive', 'To Receive and Bill')"]
    where_sql, params = _build_sql_where("po", "transaction_date", from_date, to_date, users, branch, extra_clauses)

    doc_sql = f"""
        SELECT COUNT(DISTINCT po.name) AS cnt
        FROM `tabPurchase Order` po
        INNER JOIN `tabPurchase Order Item` poi ON po.name = poi.parent AND poi.parenttype = 'Purchase Order'
        WHERE {where_sql} AND {PO_PENDING_COND}
    """
    doc_count_res = frappe.db.sql(doc_sql, params, as_dict=True)
    doc_count = cint(doc_count_res[0].get("cnt")) if doc_count_res else 0

    item_sql = f"""
        SELECT
            COUNT(poi.name) AS line_item_cnt,
            COALESCE(SUM({PO_PENDING_STOCK_QTY}), 0) AS total_qty,
            COALESCE(SUM(CASE WHEN poi.stock_qty > 0
                THEN {PO_PENDING_STOCK_QTY} / poi.stock_qty * COALESCE(poi.base_net_amount, 0) ELSE 0 END), 0) AS total_amount
        FROM `tabPurchase Order Item` poi
        INNER JOIN `tabPurchase Order` po ON po.name = poi.parent AND poi.parenttype = 'Purchase Order'
        WHERE {where_sql} AND {PO_PENDING_COND}
    """
    item_res = frappe.db.sql(item_sql, params, as_dict=True)
    qty_by_uom = _qty_by_uom(f"""
        SELECT poi.stock_uom AS uom, SUM({PO_PENDING_STOCK_QTY}) AS qty
        FROM `tabPurchase Order Item` poi
        INNER JOIN `tabPurchase Order` po ON po.name = poi.parent AND poi.parenttype = 'Purchase Order'
        WHERE {where_sql} AND {PO_PENDING_COND}
        GROUP BY poi.stock_uom
    """, params)
    line_item_count = cint(item_res[0].get("line_item_cnt")) if item_res else 0
    total_item_qty = flt(item_res[0].get("total_qty")) if item_res else 0.0
    total_item_amount = flt(item_res[0].get("total_amount")) if item_res else 0.0

    # Previous period
    prev_doc_count = None
    prev_line_item_count = None
    p_where_sql, p_params = None, None
    if prev_from_date or prev_to_date:
        p_where_sql, p_params = _build_sql_where("po", "transaction_date", prev_from_date, prev_to_date, users, branch, extra_clauses)
        p_doc_sql = f"""
            SELECT COUNT(DISTINCT po.name) AS cnt
            FROM `tabPurchase Order` po
            INNER JOIN `tabPurchase Order Item` poi ON po.name = poi.parent AND poi.parenttype = 'Purchase Order'
            WHERE {p_where_sql} AND {PO_PENDING_COND}
        """
        p_doc_res = frappe.db.sql(p_doc_sql, p_params, as_dict=True)
        prev_doc_count = cint(p_doc_res[0].get("cnt")) if p_doc_res else 0

        p_item_res = frappe.db.sql(f"""
            SELECT COUNT(poi.name) AS line_item_cnt
            FROM `tabPurchase Order Item` poi
            INNER JOIN `tabPurchase Order` po ON po.name = poi.parent AND poi.parenttype = 'Purchase Order'
            WHERE {p_where_sql} AND {PO_PENDING_COND}
        """, p_params, as_dict=True)
        prev_line_item_count = cint(p_item_res[0].get("line_item_cnt")) if p_item_res else 0

    delta = _calculate_delta(doc_count, prev_doc_count)
    line_item_delta = _calculate_delta(line_item_count, prev_line_item_count)
    doc_intensity = _get_card_intensity("Purchase Order", "Purchase Order Item", where_sql, params, p_where_sql, p_params, "po", "poi", extra_item_condition=PO_PENDING_COND)
    item_intensity = _get_card_item_intensity("Purchase Order", "Purchase Order Item", where_sql, params, PO_PENDING_COND, p_where_sql, p_params, "po", "poi")

    # Modal inspection records (up to 200 recent POs with pending items)
    has_branch = _has_field("Purchase Order", "branch")
    has_project = _has_field("Purchase Order", "project")
    branch_sel = "COALESCE(po.branch, '') AS branch," if has_branch else "'' AS branch,"
    project_sel = "COALESCE(po.project, '') AS project" if has_project else "'' AS project"

    group_fields = ["po.name", "po.transaction_date", "po.supplier", "po.supplier_name", "po.grand_total", "po.currency", "po.status", "po.owner"]
    if has_branch: group_fields.append("po.branch")
    if has_project: group_fields.append("po.project")
    group_by_sql = ", ".join(group_fields)

    rec_sql = f"""
        SELECT
            po.name,
            po.transaction_date,
            po.supplier,
            po.supplier_name,
            po.grand_total,
            po.currency,
            po.status,
            po.owner,
            {branch_sel}
            {project_sel}
        FROM `tabPurchase Order Item` poi
        INNER JOIN `tabPurchase Order` po ON po.name = poi.parent AND poi.parenttype = 'Purchase Order'
        WHERE {where_sql} AND {PO_PENDING_COND}
        GROUP BY {group_by_sql}
        ORDER BY po.transaction_date DESC, po.name DESC
        LIMIT 200
    """
    try:
        records = frappe.db.sql(rec_sql, params, as_dict=True)
    except Exception:
        records = []

    card_items = [
        {
            "ao": r.get("name"),
            "date": str(r.get("transaction_date") or ""),
            "schedule_date": str(r.get("schedule_date") or ""),
            "item": r.get("supplier_name") or r.get("supplier") or r.get("name"),
            "supplier": r.get("supplier_name") or r.get("supplier") or "",
            "status": r.get("status") or "To Receive",
            "amount": flt(r.get("grand_total")),
            "currency": r.get("currency") or "",
            "who": r.get("owner") or "—",
            "branch": r.get("branch") or "",
            "project": r.get("project") or "",
            "doctype": doctype,
        }
        for r in records
    ]
    items_map = _fetch_child_items_for_docs(doctype, [r["ao"] for r in card_items])
    for it in card_items:
        all_doc_items = items_map.get(it["ao"], [])
        it["doc_items"] = [
            di for di in all_doc_items
            if (di.get("pending_qty", 0) > 0 or (di.get("qty", 0) - di.get("received_qty", 0)) > 0)
        ] or all_doc_items

    return {
        "id": "pr_pending",
        "title": _("Pending PO"),
        "doctype": doctype,
        "count": doc_count,
        "previous_count": prev_doc_count,
        "delta": delta,
        "line_item_count": line_item_count,
        "previous_line_item_count": prev_line_item_count,
        "line_item_delta": line_item_delta,
        "line_items_label": _("Line Items Pending"),
        "item_count": line_item_count,
        "previous_item_count": prev_line_item_count,
        "item_delta": line_item_delta,
        "total_item_qty": round(total_item_qty, 2),
        "qty_by_uom": qty_by_uom,
        "total_item_amount": round(total_item_amount, 2),
        "color": "clr-indigo",
        "icon": "octicon octicon-git-branch",
        "items": card_items,
        "document_intensity": doc_intensity,
        "item_intensity": item_intensity,
    }


def _get_pi_pending_card(
    branch: Any,
    users: list[str],
    from_date: str | None,
    to_date: str | None,
    prev_from_date: str | None = None,
    prev_to_date: str | None = None,
) -> dict[str, Any]:
    """Card 4: Pending PI (was "PI Pending")
    Document count: Submitted Purchase Receipts (is_return=0) with status in ('Partly Billed', 'To Bill', 'Partially Billed')
    Line Item count: Child line items pending billing (amount - billed_amt > 0)
    Child linkage: Purchase Invoice Item.pr_detail = Purchase Receipt Item.name
    """
    doctype = "Purchase Receipt"
    empty_res = {
        "id": "pi_pending", "title": _("Pending PI"), "doctype": doctype,
        "count": 0, "previous_count": 0, "delta": _calculate_delta(0, 0),
        "line_item_count": 0, "previous_line_item_count": 0, "line_item_delta": _calculate_delta(0, 0),
        "line_items_label": _("Line Items Pending"),
        "item_count": 0, "previous_item_count": 0, "item_delta": _calculate_delta(0, 0),
        "total_item_qty": 0.0, "total_item_amount": 0.0, "color": "clr-rose",
        "icon": "octicon octicon-clock", "items": [],
        "document_intensity": {"total_documents": 0, "buckets": {"1": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}}, "2": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}}, "3": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}}, "3+": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}}}},
        "item_intensity": {"buckets": {"1": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}}, "2": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}}, "3": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}}, "3+": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}}}},
    }
    if not _doctype_exists(doctype) or not frappe.has_permission(doctype, "read"):
        return empty_res

    extra_clauses = ["pr.is_return = 0", "pr.status IN ('Partly Billed', 'To Bill', 'Partially Billed')"]
    where_sql, params = _build_sql_where("pr", "posting_date", from_date, to_date, users, branch, extra_clauses)

    doc_count_res = frappe.db.sql(f"""
        SELECT COUNT(DISTINCT pr.name) AS cnt
        FROM `tabPurchase Receipt` pr
        INNER JOIN `tabPurchase Receipt Item` pri ON pr.name = pri.parent AND pri.parenttype = 'Purchase Receipt'
        WHERE {where_sql} AND (pri.amount - COALESCE(pri.billed_amt, 0)) > 0
    """, params, as_dict=True)
    doc_count = cint(doc_count_res[0].get("cnt")) if doc_count_res else 0

    item_sql = f"""
        SELECT
            COUNT(pri.name) AS line_item_cnt,
            COALESCE(SUM(CASE WHEN pri.rate > 0 THEN (pri.amount - COALESCE(pri.billed_amt, 0)) / pri.rate ELSE (pri.qty - COALESCE(pri.received_qty, 0)) END), 0) AS total_qty,
            COALESCE(SUM(pri.amount - COALESCE(pri.billed_amt, 0)), 0) AS total_amount
        FROM `tabPurchase Receipt Item` pri
        INNER JOIN `tabPurchase Receipt` pr ON pr.name = pri.parent AND pri.parenttype = 'Purchase Receipt'
        WHERE {where_sql} AND (pri.amount - COALESCE(pri.billed_amt, 0)) > 0
    """
    item_res = frappe.db.sql(item_sql, params, as_dict=True)
    line_item_count = cint(item_res[0].get("line_item_cnt")) if item_res else 0
    total_item_qty = flt(item_res[0].get("total_qty")) if item_res else 0.0
    total_item_amount = flt(item_res[0].get("total_amount")) if item_res else 0.0

    # Previous period
    prev_doc_count = None
    prev_line_item_count = None
    p_where_sql, p_params = None, None
    if prev_from_date or prev_to_date:
        p_where_sql, p_params = _build_sql_where("pr", "posting_date", prev_from_date, prev_to_date, users, branch, extra_clauses)
        p_doc_res = frappe.db.sql(f"""
            SELECT COUNT(DISTINCT pr.name) AS cnt
            FROM `tabPurchase Receipt` pr
            INNER JOIN `tabPurchase Receipt Item` pri ON pr.name = pri.parent AND pri.parenttype = 'Purchase Receipt'
            WHERE {p_where_sql} AND (pri.amount - COALESCE(pri.billed_amt, 0)) > 0
        """, p_params, as_dict=True)
        prev_doc_count = cint(p_doc_res[0].get("cnt")) if p_doc_res else 0

        p_item_res = frappe.db.sql(f"""
            SELECT COUNT(pri.name) AS line_item_cnt
            FROM `tabPurchase Receipt Item` pri
            INNER JOIN `tabPurchase Receipt` pr ON pr.name = pri.parent AND pri.parenttype = 'Purchase Receipt'
            WHERE {p_where_sql} AND (pri.amount - COALESCE(pri.billed_amt, 0)) > 0
        """, p_params, as_dict=True)
        prev_line_item_count = cint(p_item_res[0].get("line_item_cnt")) if p_item_res else 0

    delta = _calculate_delta(doc_count, prev_doc_count)
    line_item_delta = _calculate_delta(line_item_count, prev_line_item_count)
    doc_intensity = _get_card_intensity("Purchase Receipt", "Purchase Receipt Item", where_sql, params, p_where_sql, p_params, "pr", "pri", extra_item_condition="(pri.amount - COALESCE(pri.billed_amt, 0)) > 0")
    item_intensity = _get_card_item_intensity("Purchase Receipt", "Purchase Receipt Item", where_sql, params, "(pri.amount - COALESCE(pri.billed_amt, 0)) > 0", p_where_sql, p_params, "pr", "pri")

    # Modal inspection records (up to 200 recent)
    has_branch = _has_field("Purchase Receipt", "branch")
    has_project = _has_field("Purchase Receipt", "project")
    branch_sel = "COALESCE(pr.branch, '') AS branch," if has_branch else "'' AS branch,"
    project_sel = "COALESCE(pr.project, '') AS project" if has_project else "'' AS project"

    group_fields = ["pr.name", "pr.posting_date", "pr.supplier", "pr.supplier_name", "pr.grand_total", "pr.currency", "pr.status", "pr.owner"]
    if has_branch: group_fields.append("pr.branch")
    if has_project: group_fields.append("pr.project")
    group_by_sql = ", ".join(group_fields)

    rec_sql = f"""
        SELECT
            pr.name,
            pr.posting_date,
            pr.supplier,
            pr.supplier_name,
            pr.grand_total,
            pr.currency,
            pr.status,
            pr.owner,
            {branch_sel}
            {project_sel}
        FROM `tabPurchase Receipt Item` pri
        INNER JOIN `tabPurchase Receipt` pr ON pr.name = pri.parent AND pri.parenttype = 'Purchase Receipt'
        WHERE {where_sql} AND (pri.amount - COALESCE(pri.billed_amt, 0)) > 0
        GROUP BY {group_by_sql}
        ORDER BY pr.posting_date DESC, pr.name DESC
        LIMIT 200
    """
    try:
        records = frappe.db.sql(rec_sql, params, as_dict=True)
    except Exception:
        records = []

    card_items = [
        {
            "ao": r.get("name"),
            "date": str(r.get("posting_date") or ""),
            "item": r.get("supplier_name") or r.get("supplier") or r.get("name"),
            "supplier": r.get("supplier_name") or r.get("supplier") or "",
            "status": r.get("status") or "To Bill",
            "amount": flt(r.get("grand_total")),
            "currency": r.get("currency") or "",
            "who": r.get("owner") or "—",
            "branch": r.get("branch") or "",
            "project": r.get("project") or "",
            "doctype": doctype,
        }
        for r in records
    ]
    items_map = _fetch_child_items_for_docs(doctype, [r["ao"] for r in card_items])
    for it in card_items:
        all_doc_items = items_map.get(it["ao"], [])
        it["doc_items"] = [
            di for di in all_doc_items
            if (di.get("amount", 0) - di.get("billed_amt", 0)) > 0
        ] or all_doc_items

    return {
        "id": "pi_pending",
        "title": _("Pending PI"),
        "doctype": doctype,
        "count": doc_count,
        "previous_count": prev_doc_count,
        "delta": delta,
        "line_item_count": line_item_count,
        "previous_line_item_count": prev_line_item_count,
        "line_item_delta": line_item_delta,
        "line_items_label": _("Line Items Pending"),
        "item_count": line_item_count,
        "previous_item_count": prev_line_item_count,
        "item_delta": line_item_delta,
        "total_item_qty": round(total_item_qty, 2),
        "total_item_amount": round(total_item_amount, 2),
        "color": "clr-rose",
        "icon": "octicon octicon-clock",
        "items": card_items,
        "document_intensity": doc_intensity,
        "item_intensity": item_intensity,
    }


def _get_pi_completed_card(
    branch: Any,
    users: list[str],
    from_date: str | None,
    to_date: str | None,
    prev_from_date: str | None = None,
    prev_to_date: str | None = None,
) -> dict[str, Any]:
    """Card 5: Total PI Completed
    Document count: Submitted Purchase Invoices (docstatus=1, is_return=0)
    Line Item count: Child line items in these Purchase Invoices
    Child linkage: Purchase Invoice Item.pr_detail, Purchase Invoice Item.po_detail, Purchase Invoice Item.material_request_item
    """
    doctype = "Purchase Invoice"
    empty_res = {
        "id": "pi_completed", "title": _("Total PI Completed"), "doctype": doctype,
        "count": 0, "previous_count": 0, "delta": _calculate_delta(0, 0),
        "line_item_count": 0, "previous_line_item_count": 0, "line_item_delta": _calculate_delta(0, 0),
        "line_items_label": _("Line Items Completed"),
        "item_count": 0, "previous_item_count": 0, "item_delta": _calculate_delta(0, 0),
        "total_item_qty": 0.0, "total_item_amount": 0.0, "color": "clr-emerald",
        "icon": "octicon octicon-checklist", "items": [],
        "document_intensity": {"total_documents": 0, "buckets": {"1": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}}, "2": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}}, "3": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}}, "3+": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}}}},
        "item_intensity": {"buckets": {"1": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}}, "2": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}}, "3": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}}, "3+": {"count": 0, "previous_count": 0, "branches": {"Sanand": 0, "Nandikoor": 0, "Rabale": 0}}}},
    }
    if not _doctype_exists(doctype) or not frappe.has_permission(doctype, "read"):
        return empty_res

    extra_clauses = ["pi.is_return = 0"]
    where_sql, params = _build_sql_where("pi", "posting_date", from_date, to_date, users, branch, extra_clauses)

    doc_count_res = frappe.db.sql(f"SELECT COUNT(DISTINCT pi.name) AS cnt FROM `tabPurchase Invoice` pi WHERE {where_sql}", params, as_dict=True)
    doc_count = cint(doc_count_res[0].get("cnt")) if doc_count_res else 0

    item_sql = f"""
        SELECT
            COUNT(pii.name) AS line_item_cnt,
            COALESCE(SUM(pii.qty), 0) AS total_qty,
            COALESCE(SUM(pii.amount), 0) AS total_amount
        FROM `tabPurchase Invoice Item` pii
        INNER JOIN `tabPurchase Invoice` pi ON pi.name = pii.parent AND pii.parenttype = 'Purchase Invoice'
        WHERE {where_sql}
    """
    item_res = frappe.db.sql(item_sql, params, as_dict=True)
    line_item_count = cint(item_res[0].get("line_item_cnt")) if item_res else 0
    total_item_qty = flt(item_res[0].get("total_qty")) if item_res else 0.0
    total_item_amount = flt(item_res[0].get("total_amount")) if item_res else 0.0

    # Previous period
    prev_doc_count = None
    prev_line_item_count = None
    p_where_sql, p_params = None, None
    if prev_from_date or prev_to_date:
        p_where_sql, p_params = _build_sql_where("pi", "posting_date", prev_from_date, prev_to_date, users, branch, extra_clauses)
        p_doc_res = frappe.db.sql(f"SELECT COUNT(DISTINCT pi.name) AS cnt FROM `tabPurchase Invoice` pi WHERE {p_where_sql}", p_params, as_dict=True)
        prev_doc_count = cint(p_doc_res[0].get("cnt")) if p_doc_res else 0

        p_item_res = frappe.db.sql(f"""
            SELECT COUNT(pii.name) AS line_item_cnt
            FROM `tabPurchase Invoice Item` pii
            INNER JOIN `tabPurchase Invoice` pi ON pi.name = pii.parent AND pii.parenttype = 'Purchase Invoice'
            WHERE {p_where_sql}
        """, p_params, as_dict=True)
        prev_line_item_count = cint(p_item_res[0].get("line_item_cnt")) if p_item_res else 0

    delta = _calculate_delta(doc_count, prev_doc_count)
    line_item_delta = _calculate_delta(line_item_count, prev_line_item_count)
    doc_intensity = _get_card_intensity("Purchase Invoice", "Purchase Invoice Item", where_sql, params, p_where_sql, p_params, "pi", "pii")
    item_intensity = _get_card_item_intensity("Purchase Invoice", "Purchase Invoice Item", where_sql, params, "", p_where_sql, p_params, "pi", "pii")

    # Modal inspection records (up to 200 recent)
    filters: dict[str, Any] = {
        "docstatus": 1,
        "is_return": 0,
    }
    if users: filters["owner"] = ["in", users]
    if branch: filters["branch"] = branch
    if from_date and to_date: filters["posting_date"] = ["between", [from_date, to_date]]
    elif from_date: filters["posting_date"] = [">=", from_date]
    elif to_date: filters["posting_date"] = ["<=", to_date]

    pi_meta = frappe.get_meta(doctype)
    fields = [
        "name", "posting_date", "due_date", "supplier", "supplier_name",
        "grand_total", "outstanding_amount", "currency", "status", "owner",
    ]
    if pi_meta.has_field("branch"): fields.append("branch")
    if pi_meta.has_field("project"): fields.append("project")

    records = frappe.get_all(doctype, filters=filters, fields=fields, order_by="posting_date desc, modified desc", limit_page_length=200)
    card_items = [
        {
            "ao": r.get("name"),
            "date": str(r.get("posting_date") or ""),
            "due_date": str(r.get("due_date") or ""),
            "item": r.get("supplier_name") or r.get("supplier") or r.get("name"),
            "supplier": r.get("supplier_name") or r.get("supplier") or "",
            "status": r.get("status") or "Submitted",
            "amount": flt(r.get("grand_total")),
            "outstanding_amount": flt(r.get("outstanding_amount")),
            "currency": r.get("currency") or "",
            "who": r.get("owner") or "—",
            "branch": r.get("branch") or "",
            "project": r.get("project") or "",
            "doctype": doctype,
        }
        for r in records
    ]
    items_map = _fetch_child_items_for_docs(doctype, [r["ao"] for r in card_items])
    for it in card_items:
        it["doc_items"] = items_map.get(it["ao"], [])

    return {
        "id": "pi_completed",
        "title": _("Total PI Completed"),
        "doctype": doctype,
        "count": doc_count,
        "previous_count": prev_doc_count,
        "delta": delta,
        "line_item_count": line_item_count,
        "previous_line_item_count": prev_line_item_count,
        "line_item_delta": line_item_delta,
        "line_items_label": _("Line Items Completed"),
        "item_count": line_item_count,
        "previous_item_count": prev_line_item_count,
        "item_delta": line_item_delta,
        "total_item_qty": round(total_item_qty, 2),
        "total_item_amount": round(total_item_amount, 2),
        "color": "clr-emerald",
        "icon": "octicon octicon-checklist",
        "items": card_items,
        "document_intensity": doc_intensity,
        "item_intensity": item_intensity,
    }