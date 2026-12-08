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
				if (action === "dialog") return open_dialog(frm);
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
			<button type="button" class="btn btn-xs btn-primary" data-psa-action="dialog">${__("Open Full View")}</button>
		</div>`;
	}

	function render(frm) {
		const $body = get_wrapper(frm);
		if (!$body) return;

		const data = get_state(frm).data || { rows: [] };
		const rows = data.rows || [];
		sync_button(frm, rows.length > 0);
		// Inline view below the Items table is switched off: only the "Pattern Association" button
		// (dialog + Excel) is used. To show it again, delete the two lines below and uncomment the rest.
		toggle_section(frm, false);
		return;

		// if (!rows.length) {
		// toggle_section(frm, false);
		// return;
		// }
		// toggle_section(frm, true);

		// const po_name = frm.is_new() ? __("New Purchase Order") : frm.doc.name;
		// const po_key = "po";

		// // totals for the Purchase Order header
		// let n_items = 0,
		// n_complete = 0,
		// n_incomplete = 0,
		// n_cast_match = 0;
		// rows.forEach((r) => {
		// if ((r.items || []).length) n_cast_match++;
		// (r.items || []).forEach((it) => {
		// n_items++;
		// const c = count_sets(it);
		// n_complete += c.complete;
		// n_incomplete += c.incomplete;
		// });
		// });
		// const open_items_by_default = n_items <= 4; // few items: show the tables straight away

		// const casting_html = rows
		// .map((r) => {
		// const items = r.items || [];
		// const row_key = `${po_key}/${r.row}`;
		// const title = `<span class="${P}-tag">#${esc(r.idx)}</span>
		// <span class="${P}-code">${esc(r.item_code)}</span>
		// <span class="${P}-name">${esc(r.item_name)}</span>
		// ${tag(`${__("Drg")} ${r.pattern_drawing_no}`)}${tag(`${__("Rev")} ${r.pattern_drawing_rev_no || "-"}`)}`;

		// if (!items.length) {
		// return `<div class="${P}-cast empty"><div class="${P}-flat">${CHEVRON}
		// <div class="${P}-title">${title}</div>
		// <div class="${P}-chips">${chip(__("No different item with this drawing and revision"), "none")}</div>
		// </div></div>`;
		// }

		// const items_html = items
		// .map((item) =>
		// section(frm, {
		// key: `${row_key}/${item.item_code}`,
		// cls: `${P}-item`,
		// default_open: open_items_by_default,
		// summary: `<span class="${P}-code">${esc(item.item_code)}</span>
		// <span class="${P}-name">${esc(item.item_name)}</span>`,
		// chips: item_chips(item),
		// body: `<div class="${P}-item-body">${sets_table(item)}</div>`,
		// })
		// )
		// .join("");

		// return section(frm, {
		// key: row_key,
		// cls: `${P}-cast`,
		// default_open: true,
		// summary: title,
		// chips: chip(__("{0} different item(s)", [items.length]), "ok"),
		// body: `<div class="${P}-cast-body">${items_html}</div>`,
		// });
		// })
		// .join("");

		// const po_chips = [
		// chip(__("{0} of {1} castings matched", [n_cast_match, rows.length])),
		// n_complete ? chip(__("{0} complete", [n_complete]), "ok") : "",
		// n_incomplete ? chip(__("{0} incomplete", [n_incomplete]), "warn") : "",
		// ].join("");

		// $body.html(
		// section(frm, {
		// key: po_key,
		// cls: `${P}-po`,
		// default_open: true,
		// summary: `<span class="${P}-muted">${__("Purchase Order")}</span>
		// <span class="${P}-code">${esc(po_name)}</span>
		// <span class="${P}-muted">${__("Pattern Association")}</span>`,
		// chips: po_chips,
		// body: `${toolbar()}<div class="${P}-body">${casting_html}</div>`,
		// })
		// );
	}

	// ------------------------------------------------------------------ toolbar button + dialog
	// For Purchase Orders with many castings the inline view gets long. The "Pattern Association"
	// button (next to "Get Items From") opens one searchable, filterable table in a dialog, with
	// an Excel download.

	const BUTTON_LABEL = __("Pattern Association");
	const EXCEL_METHOD =
		"generate_item.mould_set_management.po_pattern_set_association.download_pattern_association_excel";
	const D = "psd"; // dialog css class prefix

	const DIALOG_STYLE = `
	.${D}-kpis { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 10px; margin-bottom: 14px; }
	.${D}-kpi { text-align: left; border: 1px solid var(--border-color); border-radius: var(--border-radius-lg);
		background: var(--card-bg); padding: 10px 12px; cursor: pointer; transition: border-color .12s, box-shadow .12s; }
	.${D}-kpi:hover { border-color: var(--gray-500, #8d99a6); }
	.${D}-kpi:focus-visible { outline: 2px solid var(--primary); outline-offset: 1px; }
	.${D}-kpi.active { border-color: var(--primary); box-shadow: 0 0 0 1px var(--primary) inset; }
	.${D}-kpi .v { font-size: 22px; font-weight: 600; line-height: 1.2; color: var(--text-color); }
	.${D}-kpi .l { font-size: var(--text-xs); color: var(--text-muted); text-transform: uppercase; letter-spacing: .03em; }
	.${D}-kpi .s { font-size: var(--text-xs); color: var(--text-muted); margin-top: 2px; }
	.${D}-kpi.ok .v { color: var(--green-600, #2f9e44); }
	.${D}-kpi.warn .v { color: var(--orange-600, #e8590c); }
	.${D}-kpi.bad .v { color: var(--red-600, #e03131); }
	.${D}-bar { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-bottom: 10px; }
	.${D}-search { flex: 1 1 260px; max-width: 460px; }
	.${D}-count { color: var(--text-muted); font-size: var(--text-sm); }
	.${D}-scroll { max-height: calc(100vh - 380px); min-height: 220px; overflow: auto; }
	/* Excel-style grid: grey column header and casting headings, white detail rows, thin borders,
	   colour only in the Status column. Same colours as the Excel file. */
	.${D}-table { width: 100%; border-collapse: separate; border-spacing: 0; font-size: var(--text-sm);
		background: #fff; border-top: 1px solid var(--gray-400, #adb5bd); border-left: 1px solid var(--gray-400, #adb5bd); }
	.${D}-table th, .${D}-table td { background: #fff; color: var(--text-color);
		border-right: 1px solid var(--gray-400, #adb5bd); border-bottom: 1px solid var(--gray-400, #adb5bd);
		padding: 6px 10px; vertical-align: middle; }
	.${D}-table thead th { position: sticky; top: 0; z-index: 2; font-weight: 600; text-align: center; white-space: nowrap;
		background: #D9D9D9; color: #212529; }
	.${D}-table td.sr, .${D}-table td.st { text-align: center; white-space: nowrap; width: 1%; }
	.${D}-table tr.hd td { text-align: center; vertical-align: middle; font-weight: 600; padding: 9px 10px;
		background: #F2F2F2; color: #212529; }
	.${D}-table tr.hd .nm { font-weight: 400; color: var(--text-muted); margin-left: 6px; }
	.${D}-table .complete { color: var(--green-600, #2f9e44); font-weight: 600; }
	.${D}-table .incomplete { color: var(--orange-600, #e8590c); font-weight: 600; }
	.${D}-table .muted { color: var(--text-muted); }
	.${D}-table mark { padding: 0 1px; background: var(--yellow-100, #fff3bf); border-radius: 2px; }
	.${D}-empty { padding: 40px 12px; text-align: center; color: var(--text-muted);
		border: 1px solid var(--border-color); border-radius: var(--border-radius-md); }
	.${D}-legend { margin-top: 8px; color: var(--text-muted); font-size: var(--text-xs); }
	@media (max-width: 767px) {
		.${D}-kpis { grid-template-columns: repeat(2, minmax(0, 1fr)); }
		.${D}-scroll { max-height: none; }
	}
	`;

	function ensure_dialog_style() {
		if (!document.getElementById(`${D}-style`)) {
			$(`<style id="${D}-style">`).text(DIALOG_STYLE).appendTo(document.head);
		}
	}

	function sync_button(frm, visible) {
		const exists = !!(frm.custom_buttons && frm.custom_buttons[BUTTON_LABEL]);
		if (visible && !exists) {
			frm.add_custom_button(BUTTON_LABEL, () => open_dialog(frm));
		} else if (!visible && exists) {
			frm.remove_custom_button(BUTTON_LABEL);
		}
	}

	function totals_for(rows) {
		const t = { castings: rows.length, matched: 0, complete: 0, incomplete: 0, without_set: 0 };
		rows.forEach((r) => {
			if ((r.items || []).length) t.matched++;
			(r.items || []).forEach((it) => {
				const c = count_sets(it);
				t.complete += c.complete;
				t.incomplete += c.incomplete;
				t.without_set += it.serials_without_set || 0;
			});
		});
		return t;
	}

	function highlight(value, q) {
		const text = esc(value);
		if (!q) return text;
		const i = String(value || "").toLowerCase().indexOf(q);
		if (i < 0) return text;
		const raw = String(value);
		return `${esc(raw.slice(0, i))}<mark>${esc(raw.slice(i, i + q.length))}</mark>${esc(raw.slice(i + q.length))}`;
	}

	function link_hl(doctype, name, q) {
		if (!name) return "";
		const label = highlight(name, q);
		return frappe.model.can_read(doctype)
			? `<a href="/app/${frappe.router.slug(doctype)}/${encodeURIComponent(name)}" target="_blank">${label}</a>`
			: label;
	}

	// Groups come ready-made from the server (_report_groups), the same rows the Excel file uses.
	function get_groups(frm) {
		const groups = (get_state(frm).data || {}).groups || [];
		groups.forEach((g) => {
			if (g._text !== undefined) return;
			g._text = [g.heading, g.item_name].join(" ").toLowerCase();
			(g.lines || []).forEach((ln) => {
				ln._text = [ln.pattern_item, ln.pattern_item_name, ln.pattern_set, ln.status, ln.serial_no, ln.warehouse]
					.join(" ")
					.toLowerCase();
			});
		});
		return groups;
	}

	function open_dialog(frm) {
		ensure_style();
		ensure_dialog_style();

		const ui = { filter: "all", q: "" };
		const po_name = frm.is_new() ? __("New Purchase Order") : frm.doc.name;

		const dialog = new frappe.ui.Dialog({
			title: __("Pattern Association: {0}", [po_name]),
			size: "extra-large",
			fields: [{ fieldtype: "HTML", fieldname: "body" }],
			primary_action_label: __("Download Excel"),
			primary_action: () => download_excel(frm),
			secondary_action_label: __("Refresh"),
			secondary_action: () => load(frm, { force: true, after: () => draw_all() }),
		});
		const $body = dialog.fields_dict.body.$wrapper;

		$body.html(`
			<div class="${D}-kpis"></div>
			<div class="${D}-bar">
				<input type="search" class="form-control input-sm ${D}-search"
					placeholder="${__("Search casting, drawing no, pattern item, pattern set, serial no or warehouse")}">
				<span class="${D}-count"></span>
			</div>
			<div class="${D}-scroll"></div>
			<div class="${D}-legend">${__("Patterns and Die items with the same pattern drawing no and revision as each casting.")}</div>
		`);

		const draw_all = () => {
			draw_kpis();
			draw_table();
		};

		function draw_kpis() {
			const t = totals_for((get_state(frm).data || {}).rows || []);
			const tile = (filter, value, label, sub, cls = "") =>
				`<button type="button" class="${D}-kpi ${cls} ${ui.filter === filter ? "active" : ""}" data-filter="${filter}">
					<div class="v">${value}</div><div class="l">${label}</div>${sub ? `<div class="s">${sub}</div>` : ""}
				</button>`;
			$body.find(`.${D}-kpis`).html(
				tile("all", t.castings, __("Castings"), __("{0} matched", [t.matched])) +
					tile("nomatch", t.castings - t.matched, __("Not Matched"), __("no pattern item"), t.castings - t.matched ? "bad" : "") +
					tile("complete", t.complete, __("Complete Sets"), "", "ok") +
					tile("incomplete", t.incomplete, __("Incomplete Sets"), "", t.incomplete ? "warn" : "") +
					tile("noset", t.without_set, __("Not in a Set"), __("serial nos"))
			);
		}

		function status_cell(ln) {
			if (!ln.status) return "";
			const cls = ln.kind === "complete" || ln.kind === "incomplete" ? ln.kind : "muted";
			return `<span class="${cls}">${highlight(__(ln.status), ui.q)}</span>`;
		}

		function draw_table() {
			const groups = get_groups(frm);
			const q = ui.q;
			let shown = 0;

			const html = groups
				.map((g) => {
					const heading_hit = q && g._text.includes(q);
					const lines = (g.lines || []).filter((ln) => {
						if (ln.kind === "more") return ui.filter === "all" || ui.filter === "noset";
						if (ui.filter !== "all" && ln.kind !== ui.filter) return false;
						return !q || heading_hit || ln._text.includes(q);
					});
					if (!lines.some((ln) => ln.kind !== "more")) return "";
					shown++;

					const rows_html = lines
						.map((ln) => {
							if (ln.kind === "more") {
								return `<tr><td class="sr"></td><td colspan="5" class="muted">${__(
									"{0}: {1} more serial no(s) not in a Pattern Set. Download Excel for the full list.",
									[esc(ln.pattern_item), ln.hidden]
								)}</td></tr>`;
							}
							return `<tr>
								<td class="sr">${ln.sr}</td>
								<td title="${esc(ln.pattern_item_name || "")}">${ln.pattern_item ? highlight(ln.pattern_item, q) : ""}</td>
								<td>${link_hl("Pattern Set", ln.pattern_set, q)}</td>
								<td class="st">${status_cell(ln)}</td>
								<td>${link_hl("Serial No", ln.serial_no, q)}</td>
								<td>${ln.warehouse ? highlight(ln.warehouse, q) : ""}</td>
							</tr>`;
						})
						.join("");

					// casting heading: one cell across all six columns, centred (Excel: merged cell)
					return `<tbody>
						<tr class="hd"><td colspan="6" title="${esc(g.item_name || "")}">${highlight(g.heading, q)}</td></tr>
						${rows_html}
					</tbody>`;
				})
				.join("");

			$body.find(`.${D}-count`).text(__("Showing {0} of {1} castings", [shown, groups.length]));
			$body.find(`.${D}-scroll`).html(
				shown
					? `<table class="${D}-table">
						<thead><tr>
							<th>${__("Sr. No.")}</th><th>${__("Pattern Item")}</th><th>${__("Pattern Set")}</th>
							<th>${__("Status")}</th><th>${__("Serial No.")}</th><th>${__("Warehouse")}</th>
						</tr></thead>${html}</table>`
					: `<div class="${D}-empty">${__("Nothing matches the search or filter.")}</div>`
			);
		}

		let search_timer = null;
		$body.on("input", `.${D}-search`, function () {
			clearTimeout(search_timer);
			const value = this.value;
			search_timer = setTimeout(() => {
				ui.q = value.trim().toLowerCase();
				draw_table();
			}, 150);
		});
		$body.on("click", `.${D}-kpi`, function () {
			const f = this.dataset.filter;
			ui.filter = ui.filter === f ? "all" : f; // clicking the active card clears the filter
			draw_all();
		});

		draw_all();
		dialog.show();
		setTimeout(() => $body.find(`.${D}-search`).trigger("focus"), 300);
	}

	function download_excel(frm) {
		open_url_post(`/api/method/${EXCEL_METHOD}`, {
			items: JSON.stringify(get_items(frm)),
			purchase_order: frm.is_new() ? "" : frm.doc.name,
		});
		frappe.show_alert({ message: __("Preparing Excel file..."), indicator: "blue" });
	}

	function load(frm, { force = false, after = null } = {}) {
		const state = get_state(frm);
		clearTimeout(state.timer);
		state.timer = null;

		const items = get_items(frm);
		const signature = JSON.stringify([frm.doc.name, items]);
		const request_id = ++state.request_id; // any request still in flight becomes stale

		if (!items.length) {
			state.signature = signature;
			state.data = { rows: [] };
			sync_button(frm, false);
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
				after && after();
			},
			error: () => {
				if (request_id !== state.request_id) return;
				state.signature = null;
				// render_message(frm, __("Could not load pattern association"), "text-danger"); // inline view is off
				frappe.show_alert({ message: __("Could not load pattern association"), indicator: "red" });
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
