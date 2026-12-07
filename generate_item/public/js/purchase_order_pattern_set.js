// Pattern association for Purchase Order lines (view-only, TASK40942).
// For each Purchase Order Item row the Pattern Drawing No and Pattern Drawing Rev No are used
// to find the OTHER items in the Item master with the same drawing no and revision (items that
// are on the Purchase Order itself are left out). For each of those items the serial nos are
// found, and for each serial no the Pattern Set, its status and its warehouse.
// Rendered below the Items table as collapsible sections:
//   Purchase Order > Casting item (PO row) > Different item > Pattern Set / Serial No / Warehouse
// Nothing is saved.

(() => {
	const METHOD = "generate_item.mould_set_management.po_pattern_set_association.get_pattern_set_info";
	const DEBOUNCE_MS = 300;
	const WRAPPER_CLASS = "pattern-set-association";
	const P = "psa"; // css class prefix

	const esc = (v) => frappe.utils.escape_html(v === undefined || v === null ? "" : String(v));

	const STYLE = `
	.${P}-root { margin-top: var(--margin-lg); }
	.${P}-root details > summary { list-style: none; cursor: pointer; }
	.${P}-root details > summary::-webkit-details-marker { display: none; }
	.${P}-sum { display: flex; align-items: center; gap: 10px; padding: 10px 14px; min-height: 44px; }
	.${P}-sum:focus-visible { outline: 2px solid var(--primary); outline-offset: -2px; border-radius: var(--border-radius-md); }
	.${P}-chev { flex: none; width: 16px; height: 16px; color: var(--text-muted); transition: transform .15s ease; }
	details[open] > summary .${P}-chev { transform: rotate(90deg); }
	.${P}-title { flex: 1 1 auto; min-width: 0; display: flex; flex-wrap: wrap; align-items: baseline; gap: 2px 10px; }
	.${P}-code { font-weight: 600; color: var(--text-color); }
	.${P}-name { color: var(--text-muted); font-size: var(--text-sm); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 100%; }
	.${P}-tag { font-size: var(--text-xs); color: var(--text-muted); background: var(--control-bg); border-radius: 4px; padding: 1px 6px; white-space: nowrap; }
	.${P}-chips { flex: none; display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 6px; }
	.${P}-chip { font-size: var(--text-xs); border-radius: 10px; padding: 2px 9px; white-space: nowrap; background: var(--control-bg); color: var(--text-muted); }
	.${P}-chip.ok { background: var(--bg-green); color: var(--text-on-green); }
	.${P}-chip.warn { background: var(--bg-orange); color: var(--text-on-orange); }
	.${P}-chip.none { background: transparent; border: 1px dashed var(--border-color); }
	.${P}-po { border: 1px solid var(--border-color); border-radius: var(--border-radius-lg); background: var(--card-bg); overflow: hidden; }
	.${P}-po > summary { background: var(--subtle-fg); border-bottom: 1px solid transparent; }
	.${P}-po[open] > summary { border-bottom-color: var(--border-color); }
	.${P}-bar { display: flex; align-items: center; gap: 8px; padding: 8px 14px; border-bottom: 1px solid var(--border-color); }
	.${P}-bar .spacer { flex: 1; }
	.${P}-body { padding: 8px 12px 12px; display: flex; flex-direction: column; gap: 8px; }
	.${P}-cast { border: 1px solid var(--border-color); border-left: 3px solid var(--primary); border-radius: var(--border-radius-md); background: var(--card-bg); }
	.${P}-cast.empty { border-left-color: var(--gray-400, #adb5bd); }
	.${P}-cast > summary:hover, .${P}-item > summary:hover { background: var(--subtle-fg); }
	.${P}-cast-body { padding: 0 10px 10px 26px; display: flex; flex-direction: column; gap: 6px; }
	.${P}-item { border: 1px solid var(--border-color); border-radius: var(--border-radius-md); }
	.${P}-item-body { padding: 0 12px 10px; }
	.${P}-flat { display: flex; align-items: center; gap: 10px; padding: 10px 14px; }
	.${P}-flat .${P}-chev { visibility: hidden; }
	.${P}-muted { color: var(--text-muted); font-size: var(--text-sm); }
	.${P}-table { width: 100%; border-collapse: collapse; font-size: var(--text-sm); }
	.${P}-table th { text-align: left; font-weight: 500; color: var(--text-muted); font-size: var(--text-xs); text-transform: uppercase; letter-spacing: .03em; padding: 6px 10px; border-bottom: 1px solid var(--border-color); }
	.${P}-table td { padding: 7px 10px; vertical-align: top; }
	.${P}-table tr.first td { border-top: 1px solid var(--border-color); }
	.${P}-table tbody tr:first-child td { border-top: 0; }
	.${P}-table td.set { min-width: 180px; }
	.${P}-note { margin-top: 8px; }
	`;

	function ensure_style() {
		if (!document.getElementById(`${P}-style`)) {
			$(`<style id="${P}-style">`).text(STYLE).appendTo(document.head);
		}
	}

	const CHEVRON = `<svg class="${P}-chev" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6"
		stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 3.5L10.5 8L6 12.5"/></svg>`;

	function get_state(frm) {
		if (!frm.__psa) frm.__psa = { request_id: 0, timer: null, signature: null, data: null, open: {} };
		return frm.__psa;
	}

	function get_items(frm) {
		return (frm.doc.items || [])
			.filter((row) => row.item_code)
			.map((row) => ({
				row: row.name,
				idx: row.idx,
				item_code: row.item_code,
				item_name: row.item_name,
				pattern_drawing_no: row.custom_pattern_drawing_no || "",
				pattern_drawing_rev_no: row.custom_pattern_drawing_rev_no || "",
			}));
	}

	function get_wrapper(frm) {
		const items_field = frm.fields_dict.items;
		if (!items_field || !items_field.wrapper) return null;
		ensure_style();

		const $items = $(items_field.wrapper);
		let $wrapper = $items.next(`.${WRAPPER_CLASS}`);
		if (!$wrapper.length) {
			$wrapper = $(`<div class="${WRAPPER_CLASS} frappe-control ${P}-root" style="display: none;"><div class="${WRAPPER_CLASS}-body"></div></div>`);
			$items.after($wrapper);
			$wrapper.on("toggle", "details[data-key]", function () {
				get_state(frm).open[this.dataset.key] = this.open;
			});
			$wrapper.on("click", `[data-psa-action]`, function (e) {
				e.preventDefault();
				e.stopPropagation();
				const action = this.dataset.psaAction;
				if (action === "refresh") return load(frm, { force: true });
				const open = action === "expand";
				$wrapper.find("details[data-key]").each(function () {
					this.open = open;
				});
			});
		}
		return $wrapper.find(`.${WRAPPER_CLASS}-body`);
	}

	function box(message, extra_class = "") {
		return `<div class="text-muted small ${extra_class}"
				style="padding: var(--padding-md); border: 1px dashed var(--border-color);
				border-radius: var(--border-radius-md); text-align: center;">${message}</div>`;
	}

	// Show or hide the whole section. With nothing to show (for example no Castings item on the
	// Purchase Order) the section is hidden completely, with no message and no empty box.
	function toggle_section(frm, visible) {
		const $body = get_wrapper(frm);
		$body && $body.closest(`.${WRAPPER_CLASS}`).toggle(visible);
		return $body;
	}

	function render_message(frm, message, extra_class) {
		const $body = toggle_section(frm, true);
		$body && $body.html(box(message, extra_class));
	}

	function link(doctype, name) {
		if (!name) return `<span class="text-muted">-</span>`;
		const route = frappe.router.slug(doctype);
		return frappe.model.can_read(doctype)
			? `<a href="/app/${route}/${encodeURIComponent(name)}">${esc(name)}</a>`
			: esc(name);
	}

	function pill(text, color) {
		return `<span class="indicator-pill ${color}">${esc(text)}</span>`;
	}

	function status_pill(status) {
		if (!status) return `<span class="text-muted">-</span>`;
		const color = { Complete: "green", Incomplete: "orange", Draft: "gray", Disabled: "red", Cancelled: "red" }[status];
		return pill(status, color || "blue");
	}

	const chip = (text, cls = "") => `<span class="${P}-chip ${cls}">${esc(text)}</span>`;
	const tag = (text) => `<span class="${P}-tag">${esc(text)}</span>`;

	// <details> block. `key` keeps the open/closed state across re-renders.
	function section(frm, { key, cls, summary, chips, body, default_open }) {
		const state = get_state(frm);
		const is_open = key in state.open ? state.open[key] : default_open;
		return `<details class="${cls}" data-key="${esc(key)}" ${is_open ? "open" : ""}>
			<summary class="${P}-sum">${CHEVRON}
				<div class="${P}-title">${summary}</div>
				<div class="${P}-chips">${chips || ""}</div>
			</summary>
			${body}
		</details>`;
	}

	function count_sets(item) {
		const sets = item.sets || [];
		const complete = sets.filter((s) => s.completeness_status === "Complete").length;
		return { total: sets.length, complete, incomplete: sets.length - complete };
	}

	function item_chips(item) {
		const c = count_sets(item);
		const out = [];
		if (c.complete) out.push(chip(__("{0} complete", [c.complete]), "ok"));
		if (c.incomplete) out.push(chip(__("{0} incomplete", [c.incomplete]), "warn"));
		if (!c.total) out.push(chip(__("No pattern set"), "none"));
		if (item.serials_without_set) out.push(chip(__("{0} serial(s) not in a set", [item.serials_without_set])));
		return out.join("");
	}

	function sets_table(item) {
		const sets = item.sets || [];
		const unassigned = item.unassigned_serials || [];
		if (!sets.length && !unassigned.length) {
			return `<div class="${P}-muted ${P}-note">${__("No serial no found for this item.")}</div>`;
		}

		const lines = [];
		sets.forEach((ps) => {
			(ps.serials || []).forEach((s, i) => {
				lines.push(`<tr class="${i === 0 ? "first" : ""}">
					<td class="set">${i === 0 ? link("Pattern Set", ps.pattern_set) : ""}</td>
					<td>${i === 0 ? status_pill(ps.status) : ""}</td>
					<td>${link("Serial No", s.serial_no)}</td>
					<td>${link("Warehouse", s.warehouse)}</td>
				</tr>`);
			});
		});

		// serial nos that are not in any Pattern Set: Pattern Set and Status stay empty
		unassigned.forEach((s, i) => {
			lines.push(`<tr class="${i === 0 && sets.length ? "first" : ""}">
				<td class="set"><span class="${P}-muted">-</span></td>
				<td><span class="${P}-muted">-</span></td>
				<td>${link("Serial No", s.serial_no)}</td>
				<td>${link("Warehouse", s.warehouse)}</td>
			</tr>`);
		});
		const hidden = (item.serials_without_set || 0) - unassigned.length;
		const more = hidden > 0
			? `<div class="${P}-muted ${P}-note">${__("and {0} more serial no(s) not in a Pattern Set", [hidden])}</div>`
			: "";

		return `<div class="table-responsive">
				<table class="${P}-table">
					<thead>
						<tr>
							<th>${__("Pattern Set")}</th>
							<th>${__("Status")}</th>
							<th>${__("Serial No")}</th>
							<th>${__("Warehouse")}</th>
						</tr>
					</thead>
					<tbody>${lines.join("")}</tbody>
				</table>
			</div>${more}`;
	}

	function toolbar() {
		return `<div class="${P}-bar">
			<span class="${P}-muted">${__("Patterns with the same drawing no and revision as each casting")}</span>
			<span class="spacer"></span>
			<button type="button" class="btn btn-xs btn-default" data-psa-action="expand">${__("Expand all")}</button>
			<button type="button" class="btn btn-xs btn-default" data-psa-action="collapse">${__("Collapse all")}</button>
			<button type="button" class="btn btn-xs btn-default" data-psa-action="refresh">${__("Refresh")}</button>
		</div>`;
	}

	function render(frm) {
		const $body = get_wrapper(frm);
		if (!$body) return;

		const data = get_state(frm).data || { rows: [] };
		const rows = data.rows || [];
		if (!rows.length) {
			toggle_section(frm, false);
			return;
		}
		toggle_section(frm, true);

		const po_name = frm.is_new() ? __("New Purchase Order") : frm.doc.name;
		const po_key = "po";

		// totals for the Purchase Order header
		let n_items = 0,
			n_complete = 0,
			n_incomplete = 0,
			n_cast_match = 0;
		rows.forEach((r) => {
			if ((r.items || []).length) n_cast_match++;
			(r.items || []).forEach((it) => {
				n_items++;
				const c = count_sets(it);
				n_complete += c.complete;
				n_incomplete += c.incomplete;
			});
		});
		const open_items_by_default = n_items <= 4; // few items: show the tables straight away

		const casting_html = rows
			.map((r) => {
				const items = r.items || [];
				const row_key = `${po_key}/${r.row}`;
				const title = `<span class="${P}-tag">#${esc(r.idx)}</span>
					<span class="${P}-code">${esc(r.item_code)}</span>
					<span class="${P}-name">${esc(r.item_name)}</span>
					${tag(`${__("Drg")} ${r.pattern_drawing_no}`)}${tag(`${__("Rev")} ${r.pattern_drawing_rev_no || "-"}`)}`;

				if (!items.length) {
					return `<div class="${P}-cast empty"><div class="${P}-flat">${CHEVRON}
						<div class="${P}-title">${title}</div>
						<div class="${P}-chips">${chip(__("No different item with this drawing and revision"), "none")}</div>
					</div></div>`;
				}

				const items_html = items
					.map((item) =>
						section(frm, {
							key: `${row_key}/${item.item_code}`,
							cls: `${P}-item`,
							default_open: open_items_by_default,
							summary: `<span class="${P}-code">${esc(item.item_code)}</span>
								<span class="${P}-name">${esc(item.item_name)}</span>`,
							chips: item_chips(item),
							body: `<div class="${P}-item-body">${sets_table(item)}</div>`,
						})
					)
					.join("");

				return section(frm, {
					key: row_key,
					cls: `${P}-cast`,
					default_open: true,
					summary: title,
					chips: chip(__("{0} different item(s)", [items.length]), "ok"),
					body: `<div class="${P}-cast-body">${items_html}</div>`,
				});
			})
			.join("");

		const po_chips = [
			chip(__("{0} of {1} castings matched", [n_cast_match, rows.length])),
			n_complete ? chip(__("{0} complete", [n_complete]), "ok") : "",
			n_incomplete ? chip(__("{0} incomplete", [n_incomplete]), "warn") : "",
		].join("");

		$body.html(
			section(frm, {
				key: po_key,
				cls: `${P}-po`,
				default_open: true,
				summary: `<span class="${P}-muted">${__("Purchase Order")}</span>
					<span class="${P}-code">${esc(po_name)}</span>
					<span class="${P}-muted">${__("Pattern Association")}</span>`,
				chips: po_chips,
				body: `${toolbar()}<div class="${P}-body">${casting_html}</div>`,
			})
		);
	}

	function load(frm, { force = false } = {}) {
		const state = get_state(frm);
		clearTimeout(state.timer);
		state.timer = null;

		const items = get_items(frm);
		const signature = JSON.stringify([frm.doc.name, items]);
		const request_id = ++state.request_id; // any request still in flight becomes stale

		if (!items.length) {
			state.signature = signature;
			state.data = { rows: [] };
			toggle_section(frm, false);
			return;
		}
		if (!force && state.signature === signature && state.data) {
			render(frm);
			return;
		}

		// no "loading" box: a Purchase Order without Castings items must show nothing at all
		frappe.call({
			method: METHOD,
			args: {
				items: items,
				purchase_order: frm.is_new() ? null : frm.doc.name,
			},
			callback: (r) => {
				if (request_id !== state.request_id) return;
				state.signature = signature;
				state.data = r.message || { rows: [] };
				render(frm);
			},
			error: () => {
				if (request_id !== state.request_id) return;
				state.signature = null;
				render_message(frm, __("Could not load pattern association"), "text-danger");
			},
		});
	}

	function schedule_load(frm) {
		const state = get_state(frm);
		clearTimeout(state.timer);
		state.timer = setTimeout(() => load(frm), DEBOUNCE_MS);
	}

	frappe.ui.form.on("Purchase Order", {
		refresh(frm) {
			load(frm, { force: true });
		},
		onload_post_render: schedule_load,
	});

	frappe.ui.form.on("Purchase Order Item", {
		item_code: schedule_load,
		custom_pattern_drawing_no: schedule_load,
		custom_pattern_drawing_rev_no: schedule_load,
		items_add: schedule_load,
		items_remove: schedule_load,
		items_delete: schedule_load,
	});
})();
