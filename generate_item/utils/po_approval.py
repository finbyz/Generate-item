# Copyright (c) 2026, Finbyz and contributors
# For license information, please see license.txt

"""Purchase Order approval driven only by the single doctype PO Approval Settings.

Nothing about roles, item groups or amounts is written in this file. Everything comes
from the settings rows. This file only does three jobs:

1. resolve(): pick the settings row for each item group on a PO and work out who may
   create, check and approve it. The answer is saved on the PO (read-only fields), so
   the workflow conditions stay short and the PO keeps a record of the rule it followed.
2. sync_workflow(): rebuild the role transitions of the chosen workflow from the rows,
   so a new role in a row works after Save, with no editing of the workflow.
3. refresh_pending_pos(): re-apply the rule to open POs after the settings change.

Rule for one PO:
- Amount is the PO total in company currency (base_grand_total).
- For each item group on the PO, the nearest matching row is used: the group itself,
  then its parent groups, then a row with a blank item group (All).
- Create and check: any role named by the matched rows.
- Approve: the Approved By role of the matched row with the highest To Amount, so the
  most senior limit decides when item groups need different approvers. On a tie, the
  row higher up in the table wins.
- A group with no matching row means nobody can proceed, and the PO says why.
"""

import frappe
from frappe import _
from frappe.utils import flt
from frappe.utils.nestedset import get_ancestors_of

SETTINGS = "PO Approval Settings"

# Fields saved on the Purchase Order (created by patches/po_approval_setup.py).
F_CREATE = "custom_po_create_roles"      # "|Role A|Role B|"
F_CHECK = "custom_po_checking_roles"     # "|Role A|Role B|"
F_APPROVER = "custom_po_approver_role"   # one role
F_NOTE = "custom_po_rule_note"           # which rows were used, for the audit record

def is_configured(settings=None):
	"""True only when a workflow is chosen and at least one row is enabled."""
	settings = settings or frappe.get_cached_doc(SETTINGS)
	return bool(settings.workflow) and any(r.enabled for r in settings.limits)


def _active_rows(settings):
	return sorted((r for r in settings.limits if r.enabled), key=lambda r: r.idx)


def _row_for(rows, item_group, amount):
	"""Nearest matching row: the item group, its parents, then the All row."""
	chain = []
	if item_group:
		chain = [item_group, *get_ancestors_of("Item Group", item_group)]
	chain.append("")
	for group in chain:
		for r in rows:
			if (r.item_group or "") == group and flt(r.from_amount) <= amount <= flt(r.to_amount):
				return r
	return None


def _unique(values):
	return list(dict.fromkeys(v for v in values if v))


def resolve(doc, settings=None):
	"""Return a dict: ok, create, check, approver, note."""
	settings = settings or frappe.get_cached_doc(SETTINGS)
	rows = _active_rows(settings)
	amount = flt(doc.get("base_grand_total")) or flt(doc.get("grand_total"))
	groups = sorted({i.get("item_group") for i in doc.get("items") or [] if i.get("item_group")}) or [""]

	matched, missing = [], []
	for group in groups:
		row = _row_for(rows, group, amount)
		(matched if row else missing).append(row or group or _("All"))

	if missing:
		return {
			"ok": False,
			"create": [],
			"check": [],
			"approver": "",
			"note": _("No row in PO Approval Settings for item group {0} at amount {1}. Nobody can proceed.").format(
				", ".join(missing), f"{amount:,.2f}"
			),
		}

	approvers = _unique(r.approver_role for r in matched)
	approver = max(matched, key=lambda r: (flt(r.to_amount), -r.idx)).approver_role or ""
	return {
		"ok": True,
		"create": _unique(r.create_role for r in matched),
		"check": _unique(r.checking_by for r in matched),
		"approver": approver,
		"note": _("Amount {0}. Item groups: {1}. Settings rows used: {2}. Approver: {3}{4}.").format(
			f"{amount:,.2f}",
			", ".join(g or _("All") for g in groups),
			", ".join(str(r.idx) for r in matched),
			approver,
			_(" (highest limit among the rows used)") if len(approvers) > 1 else "",
		),
	}


def apply(doc, settings=None):
	res = resolve(doc, settings)
	doc.set(F_CREATE, "|" + "|".join(res["create"]) + "|" if res["create"] else "")
	doc.set(F_CHECK, "|" + "|".join(res["check"]) + "|" if res["check"] else "")
	doc.set(F_APPROVER, res["approver"])
	doc.set(F_NOTE, res["note"])
	return res


def validate(doc, method=None):
	"""Purchase Order validate hook. Never blocks a save, it only records the rule."""
	if doc.docstatus != 0 or frappe.flags.in_import or frappe.flags.in_patch:
		return
	try:
		if not is_configured():
			return
		res = apply(doc)
		if not res["ok"]:
			frappe.msgprint(res["note"], title=_("No Approval Limit"), indicator="orange")
	except Exception:
		frappe.log_error(title="PO Approval rule failed", message=frappe.get_traceback())


def refresh_pending_pos():
	"""Re-apply the rule to POs that are not submitted, after the settings change."""
	settings = frappe.get_doc(SETTINGS)
	if not is_configured(settings):
		return
	for name in frappe.get_all("Purchase Order", filters={"docstatus": 0}, pluck="name"):
		doc = frappe.get_doc("Purchase Order", name)
		apply(doc, settings)
		doc.db_set(
			{k: doc.get(k) for k in (F_CREATE, F_CHECK, F_APPROVER, F_NOTE)},
			update_modified=False,
		)
	frappe.db.commit()


def set_state_roles(w, state, roles):
	"""Make the rows of one workflow state match the roles, keeping at least one row."""
	rows = [x for x in w.states if x.state == state]
	if not rows:
		return
	for i, role in enumerate(roles):
		if i < len(rows):
			rows[i].allow_edit = role
		else:
			w.append("states", {"state": state, "doc_status": rows[0].doc_status, "allow_edit": role})
	for extra in rows[max(len(roles), 1) :]:
		w.remove(extra)


def _has_right(role, right):
	for dt in ("Custom DocPerm", "DocPerm"):
		if frappe.db.get_value(dt, {"parent": "Purchase Order", "role": role, "permlevel": 0}, right):
			return True
	return False


def missing_permissions(create, check, approvers):
	"""Roles in the settings that lack a Purchase Order permission the workflow needs.

	Nothing is changed here. The settings page shows this list so an administrator can add
	the permissions in Role Permissions Manager.
	"""
	needs = {}
	for role in [*create, *check, *approvers]:
		needs.setdefault(role, {"read", "write"})
	for role in create:
		needs[role].add("create")
	for role in approvers:
		needs[role].update({"submit", "cancel"})
	out = {}
	for role, rights in needs.items():
		lacking = [r for r in ("read", "write", "create", "submit", "cancel") if r in rights and not _has_right(role, r)]
		if lacking:
			out[role] = lacking
	return out


def read_steps(w):
	"""Find the four steps in the workflow itself, so no state or action name is written in code.

	Rule: the first three states that are not submitted are the Create, Check and Approve
	stages, in table order. The first submitted state is the approved stage, the first
	cancelled state is the end. Each step keeps the action name and next state that the
	workflow already has for it.
	"""
	draft = []
	for st in w.states:
		if str(st.doc_status) == "0" and st.state not in draft:
			draft.append(st.state)
	submitted = next((st.state for st in w.states if str(st.doc_status) == "1"), None)
	cancelled = next((st.state for st in w.states if str(st.doc_status) == "2"), None)
	if len(draft) < 3 or not submitted or not cancelled:
		frappe.throw(
			_("Workflow {0} needs at least three states that are not submitted, one submitted state and one cancelled state.").format(w.name)
		)
	create_s, check_s, approve_s = draft[:3]

	def find(state, next_state=None, not_next=None):
		for t in w.transitions:
			if t.state == state and (next_state is None or t.next_state == next_state) and t.next_state != not_next:
				return t
		frappe.throw(
			_("Workflow {0} needs one transition from {1} to {2} to copy the action name from.").format(
				w.name, state, next_state or _("the previous state")
			)
		)

	return {
		"create": (create_s, find(create_s, check_s)),
		"check": (check_s, find(check_s, approve_s)),
		"check_reject": (check_s, find(check_s, not_next=approve_s)),
		"approve": (approve_s, find(approve_s, submitted)),
		"approve_reject": (approve_s, find(approve_s, not_next=submitted)),
		"cancel": (submitted, find(submitted, cancelled)),
		"states": [create_s, check_s, approve_s, submitted],
	}


def sync_workflow():
	"""Rebuild the role transitions of the chosen workflow from the settings rows."""
	settings = frappe.get_doc(SETTINGS)
	if not settings.workflow or not frappe.db.exists("Workflow", settings.workflow):
		return  # nothing chosen or the workflow is not on this site yet

	rows = _active_rows(settings)
	if not rows:
		return  # no rows yet, leave the workflow exactly as it is
	create = _unique(r.create_role for r in rows)
	check = _unique(r.checking_by for r in rows)
	approvers = _unique(r.approver_role for r in rows)

	w = frappe.get_doc("Workflow", settings.workflow)
	steps = read_steps(w)
	# copy what each step needs before the old rows are removed
	spec = {
		k: (v[0], v[1].action, v[1].next_state) for k, v in steps.items() if k != "states"
	}
	managed = {(v[0], v[2]) for v in spec.values()}
	w.set("transitions", [t for t in w.transitions if (t.state, t.next_state) not in managed])

	def q(role):
		return role.replace("\\", "\\\\").replace("'", "\\'")

	def add(step, role, condition=None):
		state, action, next_state = spec[step]
		w.append(
			"transitions",
			{
				"state": state,
				"action": action,
				"next_state": next_state,
				"allowed": role,
				"allow_self_approval": 1,
				"condition": condition,
			},
		)

	for role in create:
		add("create", role, f"'|{q(role)}|' in (doc.{F_CREATE} or '')")
	for role in check:
		cond = f"'|{q(role)}|' in (doc.{F_CHECK} or '')"
		add("check", role, cond)
		add("check_reject", role, cond)
	for role in approvers:
		cond = f"doc.{F_APPROVER} == '{q(role)}'"
		add("approve", role, cond)
		add("approve_reject", role, cond)
		# POs approved before this rule existed have no saved approver, any approver role may cancel them
		add("cancel", role, f"doc.{F_APPROVER} == '{q(role)}' or not doc.{F_APPROVER}")

	# Frappe lets only the roles listed as Allow Edit on the current state write to the PO,
	# so each step needs its roles listed on its state: one Workflow Document State row per role.
	for state, roles in zip(steps["states"], (create, check, approvers, approvers)):
		set_state_roles(w, state, roles)

	w.save(ignore_permissions=True)
	frappe.db.commit()
	return missing_permissions(create, check, approvers)
