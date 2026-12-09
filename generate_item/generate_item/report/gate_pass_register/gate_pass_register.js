function resolve_gp_period(preset) {
    const today = frappe.datetime.get_today();
    const todayDate = frappe.datetime.str_to_obj(today);

    const fmt = (d) => frappe.datetime.obj_to_str(d);
    const add = (d, n) => { const x = new Date(d); x.setDate(x.getDate() + n); return x; };
    const subMonths = (d, n) => { const x = new Date(d); x.setMonth(x.getMonth() - n); return x; };
    const dow = todayDate.getDay();
    const daysToMon = (dow === 0 ? -6 : 1 - dow);

    switch (preset) {
        case "Today":
            return { from_date: today, to_date: today };
        case "This Week": {
            const mon = add(todayDate, daysToMon);
            return { from_date: fmt(mon), to_date: today };
        }
        case "Last Week": {
            const lastMon = add(todayDate, daysToMon - 7);
            const lastSun = add(lastMon, 6);
            return { from_date: fmt(lastMon), to_date: fmt(lastSun) };
        }
        case "This Month": {
            const first = new Date(todayDate.getFullYear(), todayDate.getMonth(), 1);
            return { from_date: fmt(first), to_date: today };
        }
        case "Last Month": {
            const first = new Date(todayDate.getFullYear(), todayDate.getMonth() - 1, 1);
            const last = new Date(todayDate.getFullYear(), todayDate.getMonth(), 0);
            return { from_date: fmt(first), to_date: fmt(last) };
        }
        case "This Quarter": {
            const start = subMonths(todayDate, 3);
            return { from_date: fmt(start), to_date: today };
        }
        case "Last Quarter": {
            const thisQStart = subMonths(todayDate, 3);
            const lastQEnd = add(thisQStart, -1);
            const lastQStart = subMonths(thisQStart, 3);
            return { from_date: fmt(lastQStart), to_date: fmt(lastQEnd) };
        }
        case "This Year": {
            const first = new Date(todayDate.getFullYear(), 0, 1);
            return { from_date: fmt(first), to_date: today };
        }
        case "Last Year": {
            const first = new Date(todayDate.getFullYear() - 1, 0, 1);
            const last = new Date(todayDate.getFullYear() - 1, 11, 31);
            return { from_date: fmt(first), to_date: fmt(last) };
        }
        default:
            return { from_date: today, to_date: today };
    }
}

frappe.query_reports["Gate Pass Register"] = {

    /* ───────────────────────────────────────────────────────────────────────
       FILTERS
    ─────────────────────────────────────────────────────────────────────── */
    filters: [
        {
            fieldname: "period",
            label: __("Period"),
            fieldtype: "Select",
            options: [
                "Today",
                "This Week",
                "Last Week",
                "This Month",
                "Last Month",
                "This Quarter",
                "Last Quarter",
                "This Year",
                "Last Year",
                "Custom",
            ],
            default: "This Quarter",
            on_change: function () {
                let period = frappe.query_report.get_filter_value("period");
                if (period && period !== "Custom") {
                    let dates = resolve_gp_period(period);
                    if (dates) {
                        frappe.query_report.set_filter_value("from_date", dates.from_date);
                        frappe.query_report.set_filter_value("to_date", dates.to_date);
                    }
                }
            },
        },
        {
            fieldname: "from_date",
            label: __("From Date"),
            fieldtype: "Date",
            default: resolve_gp_period("This Quarter").from_date,
            reqd: 0,
            on_change: function () {
                let period = frappe.query_report.get_filter_value("period");
                if (period && period !== "Custom") {
                    let expected = resolve_gp_period(period);
                    if (expected && expected.from_date !== frappe.query_report.get_filter_value("from_date")) {
                        frappe.query_report.set_filter_value("period", "Custom");
                    }
                }
            },
        },
        {
            fieldname: "to_date",
            label: __("To Date"),
            fieldtype: "Date",
            default: resolve_gp_period("This Quarter").to_date,
            reqd: 0,
            on_change: function () {
                let period = frappe.query_report.get_filter_value("period");
                if (period && period !== "Custom") {
                    let expected = resolve_gp_period(period);
                    if (expected && expected.to_date !== frappe.query_report.get_filter_value("to_date")) {
                        frappe.query_report.set_filter_value("period", "Custom");
                    }
                }
            },
        },
        {
            fieldname: "branch",
            label: __("Branch"),
            fieldtype: "Link",
            options: "Branch",
            reqd: 0,
        },
        {
            fieldname: "party_type",
            label: __("Party Type"),
            fieldtype: "Select",
            options: "\nSupplier\nCustomer",
            on_change: function () {
                frappe.query_report.set_filter_value("party_name", "");
                let party_type = frappe.query_report.get_filter_value("party_type");
                let party_filter = frappe.query_report.get_filter("party_name");
                if (party_type === "Supplier") {
                    party_filter.df.options = "Supplier";
                } else if (party_type === "Customer") {
                    party_filter.df.options = "Customer";
                }
                party_filter.refresh();
            }
        },
        {
            fieldname: "party_name",
            label: __("Party Name"),
            fieldtype: "Link",
            options: "Supplier"  // default
        },
        {
            fieldname: "gate_pass_outward",
            label: __("Gate Pass Outward"),
            fieldtype: "Link",
            options: "Gate Pass Outward",
            reqd: 0,
        },
        {
            fieldname: "returnable",
            label: __("Returnable"),
            fieldtype: "Select",
            options: "\nYes\nNo",
            reqd: 0,
        },
        {
            fieldname: "sub_component",
            label: __("Sub Component"),
            fieldtype: "Link",
            options: "Gatepass Component",
            reqd: 0,
        },
    ],

    /* ───────────────────────────────────────────────────────────────────────
       ONLOAD — initialize a single shared state object
    ─────────────────────────────────────────────────────────────────────── */
    onload(report) {
        const KEY = "Gate Pass Register";
        frappe.query_reports[KEY]._report = report;
        frappe.query_reports[KEY]._state = {
            view_mode: "detail",       // "detail" | "gp_wise" | "party"
            status_filter: "Open",     // "all" | "Open" | "Partial" | "Closed" | "Non-Returnable" | "pending" | "critical"
            aging_bucket: "all",       // "all" | "0-30" | "30-60" | "60-90" | "90+"
            search_text: "",
            sort: { field: "pending_qty", dir: "desc" },
        };

        // Add Print and Export buttons to the report's page menu

        report.page.add_inner_button(__("Export Gate Pass Wise (CSV)"), () => gp_export_gp_wise_csv());
        report.page.add_inner_button(__("Export Party Summary (CSV)"), () => gp_export_party_csv());
    },

    /* ───────────────────────────────────────────────────────────────────────
       FORMATTER
    ─────────────────────────────────────────────────────────────────────── */
    formatter(value, row, column, data, default_formatter) {
        value = default_formatter(value, row, column, data);
        if (!data) return value;

        if (column.fieldname === "gp_status") {
            const cfg = {
                "Open": { bg: "#fff3cd", color: "#856404", border: "#ffc107" },
                "Partial": { bg: "#cce5ff", color: "#004085", border: "#b8daff" },
                "Closed": { bg: "#d4edda", color: "#155724", border: "#c3e6cb" },
                "Non-Returnable": { bg: "#f8d7da", color: "#721c24", border: "#f5c6cb" },
            };
            const s = cfg[data.gp_status] || { bg: "#f1f1f1", color: "#333", border: "#ccc" };
            return `<span style="
                background:${s.bg};color:${s.color};border:1px solid ${s.border};
                padding:2px 10px;border-radius:12px;font-size:11px;font-weight:600;
                display:inline-block;min-width:96px;text-align:center;letter-spacing:.3px;
            ">${data.gp_status || "—"}</span>`;
        }

        if (column.fieldname === "party_type") {
            if (data.party_type === "Customer") {
                return `<span style="background:#d1ecf1;color:#0c5460;border:1px solid #bee5eb;
                    padding:2px 10px;border-radius:12px;font-size:11px;font-weight:600;">
                    👤 Customer</span>`;
            } else if (data.party_type === "Supplier") {
                return `<span style="background:#d4edda;color:#155724;border:1px solid #c3e6cb;
                    padding:2px 10px;border-radius:12px;font-size:11px;font-weight:600;">
                    🏭 Supplier</span>`;
            }
        }

        if (column.fieldname === "returnable") {
            if (data.returnable === "Yes") {
                return `<span style="background:#d1ecf1;color:#0c5460;border:1px solid #bee5eb;
                    padding:2px 10px;border-radius:12px;font-size:11px;font-weight:600;">
                    ↩ Yes</span>`;
            } else if (data.returnable === "No") {
                return `<span style="background:#f8d7da;color:#721c24;border:1px solid #f5c6cb;
                    padding:2px 10px;border-radius:12px;font-size:11px;font-weight:600;">
                    ✕ No</span>`;
            }
        }

        if (column.fieldname === "component_status") {
            const cfg = {
                "In Service": { bg: "#d4edda", color: "#155724", icon: "✔" },
                "Sent Out": { bg: "#fff3cd", color: "#856404", icon: "📤" },
                "Scrapped": { bg: "#f8d7da", color: "#721c24", icon: "✖" },
                "Sold": { bg: "#e2d9f3", color: "#4a1ca8", icon: "💰" },
            };
            const s = cfg[data.component_status] || { bg: "#f1f1f1", color: "#555", icon: "?" };
            return `<span style="background:${s.bg};color:${s.color};
                padding:2px 9px;border-radius:12px;font-size:11px;font-weight:600;">
                ${s.icon} ${data.component_status || "—"}</span>`;
        }

        if (column.fieldname === "docstatus") {
            const cfg = {
                "Draft": { bg: "#f1f1f1", color: "#555", icon: "📝" },
                "Submitted": { bg: "#d4edda", color: "#155724", icon: "✓" },
                "Cancelled": { bg: "#f8d7da", color: "#721c24", icon: "✕" },
            };
            const s = cfg[data.docstatus] || { bg: "#f1f1f1", color: "#555", icon: "?" };
            return `<span style="background:${s.bg};color:${s.color};
                padding:2px 9px;border-radius:12px;font-size:11px;font-weight:600;">
                ${s.icon} ${data.docstatus || "—"}</span>`;
        }

        if (column.fieldname === "aging_days") {
            if (data.returnable !== "Yes" || data.gp_status === "Closed") {
                return `<span style="color:#aaa;">—</span>`;
            }
            const days = parseInt(data.aging_days) || 0;
            let color = "#155724", bg = "#d4edda";
            if (days > 60) { color = "#721c24"; bg = "#f8d7da"; }
            else if (days > 30) { color = "#856404"; bg = "#fff3cd"; }
            return `<span style="background:${bg};color:${color};font-weight:600;
                padding:2px 9px;border-radius:12px;font-size:11px;">
                ${days}d</span>`;
        }

        if (column.fieldname === "outward_se_type" || column.fieldname === "inward_se_type") {
            if (!value || value === "—") return `<span style="color:#aaa;">—</span>`;
            return `<span style="background:#e2d9f3;color:#4a1ca8;border:1px solid #c9b8ef;
                padding:2px 9px;border-radius:12px;font-size:11px;font-weight:600;">
                📦 ${data[column.fieldname]}</span>`;
        }

        if (column.fieldname === "outward_se_ref" || column.fieldname === "inward_se_ref") {
            const ref = data[column.fieldname];
            if (!ref || ref === "—") return `<span style="color:#aaa;">—</span>`;
            const links = ref.split(",").map(r => {
                const name = r.trim();
                return `<a href="/app/stock-entry/${name}" target="_blank"
                    style="color:#5e64ff;font-weight:600;text-decoration:none;">${name}</a>`;
            });
            return links.join(", ");
        }

        if (column.fieldname === "inward_refs") {
            const ref = data.inward_refs;
            if (!ref || ref === "—") return `<span style="color:#aaa;">—</span>`;
            const links = ref.split(",").map(r => {
                const name = r.trim();
                return `<a href="/app/gate-pass-inward/${name}" target="_blank"
                    style="color:#2ecc71;font-weight:600;text-decoration:none;">${name}</a>`;
            });
            return links.join("<br>");
        }

        if (column.fieldname === "billing_status") {
            if (data.billing_status === "Without Bill") {
                return `<span style="background:#fff3cd;color:#856404;border:1px solid #ffc107;
                    padding:2px 9px;border-radius:12px;font-size:11px;font-weight:600;">
                    ⚠ Without Bill</span>`;
            } else if (data.billing_status === "With Bill") {
                return `<span style="background:#d4edda;color:#155724;border:1px solid #c3e6cb;
                    padding:2px 9px;border-radius:12px;font-size:11px;font-weight:600;">
                    ✔ With Bill</span>`;
            }
        }

        if (column.fieldname === "pending_qty") {
            if (data.returnable === "No" || data.gp_status === "Non-Returnable") {
                return `<span style="color:#aaa;">—</span>`;
            }
            const qty = flt(data.pending_qty);
            if (qty > 0) {
                return `<span style="color:#dc3545;font-weight:700;">${qty}</span>`;
            }
            return `<span style="color:#28a745;font-weight:600;">${qty}</span>`;
        }

        if (column.fieldname === "outward_no") {
            return `<a href="/app/gate-pass-outward/${data.outward_no}" target="_blank"
                style="color:#5e64ff;font-weight:700;text-decoration:none;">
                ${data.outward_no}</a>`;
        }

        if (column.fieldname === "sub_component") {
            const sc = data.sub_component;
            if (!sc || sc === "—") return `<span style="color:#aaa;">—</span>`;
            const comps = String(sc).split(",").map(c => c.trim()).filter(Boolean);
            if (comps.length > 0) {
                return comps.map(c => {
                    const isItem = data.item_table_type === "Detail" || (data.is_stock_item && data.item_table_type !== "Item");
                    const dt = isItem ? "item" : "gatepass-component";
                    return `<a href="/app/${dt}/${encodeURIComponent(c)}" target="_blank"
                        style="color:#5e64ff;font-weight:600;text-decoration:none;">${c}</a>`;
                }).join(", ");
            }
            return sc;
        }

        if (column.fieldname === "rate") {
            if (data.rate === null || data.rate === undefined || data.rate === "" || data.rate === "—") {
                return `<span style="color:#aaa;">—</span>`;
            }
        }

        return value;
    },

    /* ───────────────────────────────────────────────────────────────────────
       GET DATATABLE OPTIONS
    ─────────────────────────────────────────────────────────────────────── */
    get_datatable_options(options) {
        return Object.assign(options, {
            checkboxColumn: true,
        });
    },

    /* ───────────────────────────────────────────────────────────────────────
       AFTER RENDER CALLBACK — fires after every report.refresh() / filter
       change / datatable.refresh(). This is the ONE place that rebuilds the
       toolbar; gp_render() below is the ONE place that decides what's visible.
    ─────────────────────────────────────────────────────────────────────── */
    after_datatable_render(datatable) {
        inject_kpi_and_toolbar(datatable);
    },
};

/* ─────────────────────────────────────────────────────────────────────────
   STATE HELPERS
───────────────────────────────────────────────────────────────────────── */
function gp_state() {
    return frappe.query_reports["Gate Pass Register"]._state;
}
function gp_report() {
    return frappe.query_reports["Gate Pass Register"]._report;
}

let _is_refreshing_dt = false;
function safe_refresh_datatable(report, rows, columns) {
    if (_is_refreshing_dt || !report || !report.datatable) return;
    _is_refreshing_dt = true;
    try {
        report.datatable.refresh(rows, columns);
    } finally {
        _is_refreshing_dt = false;
    }
}

function filter_rows(rows, state) {
    let result = rows || [];

    // Status / KPI-card filter
    if (state.status_filter === "pending") {
        result = result.filter(r => r.returnable === "Yes" && flt(r.pending_qty) > 0);
    } else if (state.status_filter === "returnable") {
        result = result.filter(r => r.returnable === "Yes");
    } else if (state.status_filter === "critical") {
        result = result.filter(r => r.returnable === "Yes" && parseInt(r.aging_days) > 60 && ["Open", "Partial"].includes(r.gp_status));
    } else if (state.status_filter !== "all") {
        result = result.filter(r => r.gp_status === state.status_filter);
    }

    // Aging bucket filter (Returnable only, still pending: Open / Partial)
    if (state.aging_bucket !== "all") {
        result = result.filter(r => {
            if (r.returnable !== "Yes" || !["Open", "Partial"].includes(r.gp_status)) return false;
            const d = parseInt(r.aging_days) || 0;
            if (state.aging_bucket === "0-30") return d <= 30;
            if (state.aging_bucket === "30-60") return d > 30 && d <= 60;
            if (state.aging_bucket === "60-90") return d > 60 && d <= 90;
            if (state.aging_bucket === "90+") return d > 90;
            return true;
        });
    }

    // Search text — matches party name, outward #, description, sub component
    if (state.search_text) {
        const q = state.search_text.toLowerCase();
        result = result.filter(r =>
            (r.party_name || "").toLowerCase().includes(q) ||
            (r.outward_no || "").toLowerCase().includes(q) ||
            (r.description || "").toLowerCase().includes(q) ||
            (r.sub_component || "").toLowerCase().includes(q) ||
            (r.vehicle_no || "").toLowerCase().includes(q) ||
            (r.lr_no || "").toLowerCase().includes(q)
        );
    }

    return result;
}

/* Single source of truth for filtered raw items */
function gp_filtered_data() {
    const report = gp_report();
    const state = gp_state();
    return filter_rows((report && report.data) || [], state);
}

/* Rows to show in datatable depending on current view_mode */
function get_display_rows() {
    const report = gp_report();
    const state = gp_state();
    const raw_data = (report && report.data) || [];

    if (state.view_mode === "gp_wise") {
        return filter_rows(build_gate_pass_wise_rows(raw_data), state);
    }
    return filter_rows(raw_data, state);
}

/* THE single render function. Every user action (filter click, view toggle,
   search keystroke, sort click) ends by calling this — nothing else is
   allowed to touch visibility directly. */
function gp_render() {
    const report = gp_report();
    const state = gp_state();
    if (!report || !report.datatable) return;

    const dtWrapper = $(report.datatable.wrapper);
    const summaryRoot = document.getElementById("gp-party-summary-root");

    if (state.view_mode === "party") {
        dtWrapper.css("display", "none");
        if (summaryRoot) {
            summaryRoot.style.display = "block";
            render_party_summary(gp_filtered_data());
        }
    } else {
        dtWrapper.css("display", "");
        if (summaryRoot) {
            summaryRoot.style.display = "none";
        }
        const rows = get_display_rows();
        safe_refresh_datatable(report, rows, report.columns);
    }

    // Sync all toolbar control states (buttons/pills/search box) to match
    sync_toolbar_controls();
}

function sync_toolbar_controls() {
    const state = gp_state();
    document.querySelectorAll(".gp-filter-btn").forEach(el => {
        el.classList.toggle("active", el.dataset.status === state.status_filter);
    });
    document.querySelectorAll(".gp-kpi-card").forEach(el => {
        el.classList.toggle("active", el.dataset.status === state.status_filter);
    });
    document.querySelectorAll(".gp-view-btn").forEach(el => {
        el.classList.toggle("active", el.dataset.view === state.view_mode);
    });
    document.querySelectorAll(".gp-aging-btn").forEach(el => {
        el.classList.toggle("active", el.dataset.bucket === state.aging_bucket);
    });
    const searchInput = document.getElementById("gp-search-input");
    if (searchInput && searchInput.value !== state.search_text) {
        searchInput.value = state.search_text;
    }
}

/* ─────────────────────────────────────────────────────────────────────────
   HELPER — KPI Cards + Toolbar (filters, view toggle, search, aging)
───────────────────────────────────────────────────────────────────────── */
function inject_kpi_and_toolbar(datatable) {
    const report = gp_report();
    if (!report || !report.data || !report.data.length) return;

    const data = report.data;
    const state = gp_state();

    // ── Compute KPIs and filter button counts ─────────
    const gpRows = build_gate_pass_wise_rows(data);
    const totalGatePasses = gpRows.length;
    const totalReturnable = gpRows.filter(r => r.returnable === "Yes").length;
    const totalOpen = gpRows.filter(r => r.gp_status === "Open").length;
    const totalClosed = gpRows.filter(r => r.gp_status === "Closed").length;
    const totalPartial = gpRows.filter(r => r.gp_status === "Partial").length;
    const totalNonReturnable = gpRows.filter(r => r.gp_status === "Non-Returnable").length;

    const is_gp_wise = state.view_mode === "gp_wise";
    const statusData = is_gp_wise ? gpRows : data;

    const allCount = statusData.length;
    const returnableCount = statusData.filter(r => r.returnable === "Yes").length;
    const openCount = statusData.filter(r => r.gp_status === "Open").length;
    const partialCount = statusData.filter(r => r.gp_status === "Partial").length;
    const closedCount = statusData.filter(r => r.gp_status === "Closed").length;
    const nrCount = statusData.filter(r => r.gp_status === "Non-Returnable").length;

    // Aging bucket counts: unique gate passes (same in every view), Returnable and
    // still pending (Open / Partial) only. Closed passes do not age.
    const returnableStatusData = gpRows.filter(r => r.returnable === "Yes" && ["Open", "Partial"].includes(r.gp_status));
    const b0_30 = returnableStatusData.filter(r => (parseInt(r.aging_days) || 0) <= 30).length;
    const b30_60 = returnableStatusData.filter(r => { const d = parseInt(r.aging_days) || 0; return d > 30 && d <= 60; }).length;
    const b60_90 = returnableStatusData.filter(r => { const d = parseInt(r.aging_days) || 0; return d > 60 && d <= 90; }).length;
    const b90p = returnableStatusData.filter(r => (parseInt(r.aging_days) || 0) > 90).length;

    const inner_html = `
<div class="gp-kpi-wrapper">
    <div class="gp-kpi-card gp-kpi-clickable" data-status="all" onclick="gp_quick_filter('all')">
        <div class="gp-kpi-label">Total Gate pass</div>
        <div class="gp-kpi-value" style="color:#5e64ff;">${totalGatePasses}</div>
        <div class="gp-kpi-sub">all gate passes</div>
    </div>
    <div class="gp-kpi-card gp-kpi-clickable" data-status="returnable" onclick="gp_quick_filter('returnable')">
        <div class="gp-kpi-label">Total Returnable</div>
        <div class="gp-kpi-value" style="color:#17a2b8;">${totalReturnable}</div>
        <div class="gp-kpi-sub">returnable passes</div>
    </div>
    <div class="gp-kpi-card gp-kpi-clickable" data-status="Non-Returnable" onclick="gp_quick_filter('Non-Returnable')">
        <div class="gp-kpi-label">Non Returnable</div>
        <div class="gp-kpi-value" style="color:#dc2626;">${totalNonReturnable}</div>
        <div class="gp-kpi-sub">not to be returned</div>
    </div>
    <div class="gp-kpi-card gp-kpi-clickable" data-status="Open" onclick="gp_quick_filter('Open')">
        <div class="gp-kpi-label">Open</div>
        <div class="gp-kpi-value" style="color:#f39c12;">${totalOpen}</div>
        <div class="gp-kpi-sub">awaiting return</div>
    </div>
    <div class="gp-kpi-card gp-kpi-clickable" data-status="Partial" onclick="gp_quick_filter('Partial')">
        <div class="gp-kpi-label">Partial</div>
        <div class="gp-kpi-value" style="color:#e67e22;">${totalPartial}</div>
        <div class="gp-kpi-sub">partly returned</div>
    </div>
    <div class="gp-kpi-card gp-kpi-clickable" data-status="Closed" onclick="gp_quick_filter('Closed')">
        <div class="gp-kpi-label">Closed</div>
        <div class="gp-kpi-value" style="color:#27ae60;">${totalClosed}</div>
        <div class="gp-kpi-sub">fully returned</div>
    </div>
</div>

<div class="gp-toolbar-row">
    <div class="gp-status-toolbar">
        <label>STATUS:</label>
        <button class="gp-filter-btn" data-status="all" onclick="gp_quick_filter('all')">All (${allCount})</button>
        <button class="gp-filter-btn" data-status="returnable" onclick="gp_quick_filter('returnable')">Returnable (${returnableCount})</button>
        <button class="gp-filter-btn" data-status="Open" onclick="gp_quick_filter('Open')">Open (${openCount})</button>
        <button class="gp-filter-btn" data-status="Partial" onclick="gp_quick_filter('Partial')">Partial (${partialCount})</button>
        <button class="gp-filter-btn" data-status="Closed" onclick="gp_quick_filter('Closed')">Closed (${closedCount})</button>
        <button class="gp-filter-btn" data-status="Non-Returnable" onclick="gp_quick_filter('Non-Returnable')">Non-Returnable (${nrCount})</button>
    </div>
    <div class="gp-view-toggle">
        <label>VIEW:</label>
        <button class="gp-view-btn" data-view="detail" onclick="gp_set_view_mode('detail')">📋 Item Wise Detail</button>
        <button class="gp-view-btn" data-view="gp_wise" onclick="gp_set_view_mode('gp_wise')">📦 Gate Pass Wise</button>
        <button class="gp-view-btn" data-view="party" onclick="gp_set_view_mode('party')">👥 Party-wise Summary</button>
    </div>
</div>

<div class="gp-toolbar-row">
    <div class="gp-aging-toolbar">
        <label>AGING:(Returnable)</label>
        <button class="gp-aging-btn" data-bucket="all" onclick="gp_set_aging_bucket('all')">All</button>
        <button class="gp-aging-btn" data-bucket="0-30" onclick="gp_set_aging_bucket('0-30')">0–30d (${b0_30})</button>
        <button class="gp-aging-btn" data-bucket="30-60" onclick="gp_set_aging_bucket('30-60')">30–60d (${b30_60})</button>
        <button class="gp-aging-btn" data-bucket="60-90" onclick="gp_set_aging_bucket('60-90')">60–90d (${b60_90})</button>
        <button class="gp-aging-btn" data-bucket="90+" onclick="gp_set_aging_bucket('90+')">90d+ (${b90p})</button>
    </div>
    <div class="gp-search-box">
        <span class="gp-search-icon">🔍</span>
        <input id="gp-search-input" type="text" placeholder="Search party, outward #, description..." oninput="gp_set_search(this.value)" />
    </div>
</div>

<div id="gp-party-summary-root"></div>
`;

    if (!document.getElementById("gp-kpi-style")) {
        const style = document.createElement("style");
        style.id = "gp-kpi-style";
        style.textContent = `
.gp-kpi-wrapper {
    display:flex;flex-wrap:wrap;gap:10px;padding:14px 0 6px 0;margin-bottom:6px;
}
.gp-kpi-card {
    flex:1 1 130px;min-width:120px;max-width:175px;
    border-radius:10px;padding:12px 16px;
    border:1px solid rgba(0,0,0,.08);
    background:#fff;box-shadow:0 1px 4px rgba(0,0,0,.07);
    transition:box-shadow .2s, transform .15s;
}
.gp-kpi-clickable { cursor:pointer; user-select:none; }
.gp-kpi-card:hover { box-shadow:0 4px 14px rgba(0,0,0,.13); }
.gp-kpi-clickable:hover { transform:translateY(-2px); }
.gp-kpi-clickable:active { transform:translateY(0); }
.gp-kpi-label { font-size:11px;font-weight:600;color:#888;letter-spacing:.5px;text-transform:uppercase; }
.gp-kpi-value { font-size:22px;font-weight:700;margin-top:4px; }
.gp-kpi-sub { font-size:11px;color:#aaa;margin-top:2px; }

.gp-toolbar-row {
    display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;
    gap:10px;padding:6px 0;
}
.gp-status-toolbar, .gp-view-toggle, .gp-aging-toolbar {
    display:flex;flex-wrap:wrap;gap:8px;align-items:center;
}
.gp-status-toolbar label, .gp-view-toggle label, .gp-aging-toolbar label {
    font-size:12px;color:#8c8c8c;font-weight:600;margin-right:4px;letter-spacing:.3px;
}
.gp-filter-btn, .gp-view-btn, .gp-aging-btn {
    padding:5px 15px;border-radius:20px;font-size:12px;font-weight:500;
    cursor:pointer;border:none;outline:none;
    transition:all .15s ease;background:#f2f3f5;color:#333;
}
.gp-filter-btn:hover, .gp-view-btn:hover, .gp-aging-btn:hover {
    background:#e5e7eb;color:#111;
}
.gp-filter-btn.active, .gp-filter-btn[data-status="all"].active {
    background:#4f46e5;color:#fff;font-weight:600;
}
.gp-filter-btn[data-status="Open"].active { background:#eab308;color:#fff;font-weight:600; }
.gp-filter-btn[data-status="Partial"].active { background:#3b82f6;color:#fff;font-weight:600; }
.gp-filter-btn[data-status="Closed"].active { background:#16a34a;color:#fff;font-weight:600; }
.gp-filter-btn[data-status="Non-Returnable"].active { background:#dc2626;color:#fff;font-weight:600; }
.gp-view-btn.active { background:#2b3947;color:#fff;font-weight:600; }
.gp-aging-btn.active { background:#2b3947;color:#fff;font-weight:600; }
.aging-critical { background:#fff5f5 !important; }
.gp-kpi-card.active { border-color:#4f46e5;box-shadow:0 0 0 2px rgba(79,70,229,0.25);background:#f8f9ff; }

.gp-search-box {
    display:flex;align-items:center;gap:6px;
    background:#fff;border:1px solid #d1d5db;border-radius:20px;
    padding:4px 14px;min-width:280px;box-shadow:0 1px 2px rgba(0,0,0,.03);
}
.gp-search-icon { font-size:12px;opacity:.6; }
.gp-search-box input {
    border:none;outline:none;font-size:12px;flex:1;background:transparent;color:#374151;
}
.gp-search-box input::placeholder { color:#9ca3af; }

/* Party-wise summary table */
.gp-party-summary {
    margin:10px 0 18px 0;border:1px solid #e8e8e8;border-radius:10px;overflow:hidden;
    box-shadow:0 1px 4px rgba(0,0,0,.06);
}
.gp-party-summary table { width:100%;border-collapse:collapse;font-size:13px; }
.gp-party-summary thead th {
    background:#f8f9fb;color:#555;font-weight:700;text-align:left;
    padding:10px 14px;font-size:11px;text-transform:uppercase;letter-spacing:.4px;
    border-bottom:2px solid #eee;cursor:pointer;white-space:nowrap;
}
.gp-party-summary thead th:hover { background:#f0f1f5; }
.gp-party-summary thead th .sort-arrow { font-size:9px;color:#aaa;margin-left:3px; }
.gp-party-summary tbody td {
    padding:9px 14px;border-bottom:1px solid #f2f2f2;
}
.gp-party-summary tbody tr:hover { background:#fafbfd; }
.gp-party-summary tbody tr:last-child td { border-bottom:none; }
.gp-party-summary .num-cell { text-align:right;font-variant-numeric:tabular-nums; }
.gp-party-summary .party-link { color:#5e64ff;font-weight:600;cursor:pointer;text-decoration:none; }
.gp-party-summary .party-link:hover { text-decoration:underline; }
.gp-party-summary .pending-badge {
    display:inline-block;padding:1px 9px;border-radius:10px;font-size:11px;font-weight:700;
}
.gp-party-summary .pending-high { background:#f8d7da;color:#721c24; }
.gp-party-summary .pending-zero { background:#d4edda;color:#155724; }
.gp-summary-footer-row td {
    background:#f8f9fb;font-weight:700;border-top:2px solid #eee;
}
.gp-empty-state {
    padding:36px 20px;text-align:center;color:#999;
    background:#fff;border:1px dashed #ddd;border-radius:10px;margin:10px 0;
}
.gp-empty-state .gp-empty-icon { font-size:28px;margin-bottom:8px; }

@media print {
    .gp-status-toolbar, .gp-view-toggle, .gp-aging-toolbar, .gp-search-box,
    .page-head, .page-actions, .standard-filter-section, .report-summary {
        display:none !important;
    }
    .gp-kpi-card:hover, .gp-kpi-clickable:hover { transform:none;box-shadow:none; }
}
        `;
        document.head.appendChild(style);
    }

    const dtWrapper = $(datatable.wrapper);
    const parentEl = dtWrapper.parent();
    let root = document.getElementById("gp-kpi-root");

    if (!root) {
        root = document.createElement("div");
        root.id = "gp-kpi-root";
        parentEl[0].insertBefore(root, dtWrapper[0]);
    }

    root.innerHTML = inner_html;

    // After (re)building the toolbar DOM, reconcile visibility + control state.
    // We do NOT call report.datatable.refresh() here (would cause infinite
    // recursion via after_datatable_render) — only show/hide + repaint summary.
    const summaryRoot = document.getElementById("gp-party-summary-root");
    if (state.view_mode === "party") {
        dtWrapper.css("display", "none");
        if (summaryRoot) {
            summaryRoot.style.display = "block";
            render_party_summary(gp_filtered_data());
        }
    } else {
        dtWrapper.css("display", "");
        if (summaryRoot) summaryRoot.style.display = "none";
        safe_refresh_datatable(report, get_display_rows(), report.columns);
    }
    sync_toolbar_controls();
}

/* ─────────────────────────────────────────────────────────────────────────
   USER ACTIONS — all funnel into gp_render()
───────────────────────────────────────────────────────────────────────── */
window.gp_quick_filter = function (status) {
    if (gp_state().status_filter === status && status !== "all") {
        gp_state().status_filter = "all";
    } else {
        gp_state().status_filter = status;
    }
    gp_render();
};

window.gp_set_view_mode = function (mode) {
    gp_state().view_mode = mode;
    const report = gp_report();
    if (report && report.datatable) {
        inject_kpi_and_toolbar(report.datatable);
    }
    gp_render();
};

window.gp_set_aging_bucket = function (bucket) {
    gp_state().aging_bucket = bucket;
    gp_render();
};

window.gp_set_search = function (value) {
    gp_state().search_text = value;
    clearTimeout(window._gp_search_timer);
    window._gp_search_timer = setTimeout(() => {
        gp_render();
        // Restore focus + cursor position to the search box after re-render,
        // since gp_render() rebuilds the toolbar's innerHTML.
        const input = document.getElementById("gp-search-input");
        if (input) {
            input.focus();
            const v = input.value;
            input.value = "";
            input.value = v;
        }
    }, 250);
};

window.gp_drill_party = function (party_name) {
    gp_state().view_mode = "detail";
    gp_state().status_filter = "all";
    gp_state().aging_bucket = "all";
    gp_state().search_text = party_name;
    const report = gp_report();
    if (report && report.datatable) {
        inject_kpi_and_toolbar(report.datatable);
    }
    gp_render();
};

window.gp_sort_summary = function (field) {
    const s = gp_state().sort;
    if (s.field === field) {
        s.dir = s.dir === "asc" ? "desc" : "asc";
    } else {
        s.field = field;
        s.dir = "desc";
    }
    render_party_summary(gp_filtered_data());
};

/* ─────────────────────────────────────────────────────────────────────────
   GATE PASS WISE — aggregate items into one row per Gate Pass Outward
───────────────────────────────────────────────────────────────────────── */
function build_gate_pass_wise_rows(data) {
    if (!data || !data.length) return [];
    const map = new Map();

    data.forEach(row => {
        const key = row.outward_no || `row_${Math.random()}`;
        if (!map.has(key)) {
            map.set(key, {
                outward_no: row.outward_no,
                date: row.date,
                branch: row.branch,
                purpose: row.purpose,
                party_type: row.party_type,
                party_name: row.party_name,
                email_by: row.email_by,
                transporter_name: row.transporter_name,
                vehicle_no: row.vehicle_no,
                lr_no: row.lr_no,
                road_permit_no: row.road_permit_no,
                returnable: row.returnable,
                outward_remarks: row.outward_remarks,
                docstatus: row.docstatus,
                outward_se_ref: row.outward_se_ref,
                outward_se_type: row.outward_se_type,
                aging_days: row.aging_days,

                items: [],
                sent_qty: 0,
                total_amount: 0,
                total_received: 0,
                pending_qty: 0,
                bill_amount: 0,
                is_stock_item: row.is_stock_item,
                item_table_type: row.item_table_type,
            });
        }

        const entry = map.get(key);
        entry.items.push(row);
        entry.sent_qty += flt(row.sent_qty);
        entry.total_amount += flt(row.total_amount);
        entry.total_received += flt(row.total_received);
        if (row.returnable === "Yes") {
            entry.pending_qty += flt(row.pending_qty);
            entry.aging_days = Math.max(parseInt(entry.aging_days) || 0, parseInt(row.aging_days) || 0);
        }
    });

    const result = [];
    map.forEach(entry => {
        const items = entry.items;

        const sub_comps = [...new Set(items.map(i => i.sub_component).filter(x => x && x !== "—"))];
        const descriptions = [...new Set(items.map(i => i.description).filter(x => x && x !== "—"))];

        let sub_component_display = sub_comps.join(", ") || "—";
        let description_display = descriptions.join("; ") || "—";
        let rate_display = items.length === 1 ? flt(items[0].rate) : null;

        const inward_refs = [...new Set(items.flatMap(i => (i.inward_refs || "").split(",").map(s => s.trim())).filter(x => x && x !== "—"))];
        const inward_refs_display = inward_refs.length ? inward_refs.join(", ") : "—";

        const qualities = [...new Set(items.map(i => i.received_quality).filter(x => x && x !== "—"))];
        const quality_display = qualities.join(", ") || "—";

        const billing_statuses = [...new Set(items.map(i => i.billing_status).filter(x => x && x !== "—"))];
        const billing_display = billing_statuses.join(", ") || "—";

        const inward_remarks = [...new Set(items.map(i => i.inward_remarks).filter(x => x && x !== "—"))];
        const remarks_display = inward_remarks.join("; ") || "—";

        const comp_statuses = [...new Set(items.map(i => i.component_status).filter(x => x && x !== "—"))];
        const comp_status_display = comp_statuses.join(", ") || "—";

        const installed_dates = items.map(i => i.installed_date).filter(x => x && x !== "—").sort().reverse();
        const installed_date_display = installed_dates[0] || null;

        const inward_se_refs = [...new Set(items.flatMap(i => (i.inward_se_ref || "").split(",").map(s => s.trim())).filter(x => x && x !== "—"))];
        const inward_se_ref_display = inward_se_refs.length ? inward_se_refs.join(", ") : "—";
        const inward_se_type_display = items.some(i => i.inward_se_type && i.inward_se_type !== "—") ? "Material Transfer (Inward Reverse)" : "—";

        const received_dates = items.map(i => i.last_received_on).filter(x => x && x !== "—").sort().reverse();
        const last_received_on = received_dates[0] || null;

        const max_bill_amount = Math.max(...items.map(i => flt(i.bill_amount)), 0);

        let gp_status = "Open";
        const returnable = (entry.returnable || "").trim();
        if (returnable === "No") {
            gp_status = "Non-Returnable";
            entry.pending_qty = 0;
        } else if (entry.total_received === 0) {
            gp_status = "Open";
        } else if (entry.pending_qty === 0) {
            gp_status = "Closed";
        } else {
            gp_status = "Partial";
        }

        result.push({
            outward_no: entry.outward_no,
            date: entry.date,
            branch: entry.branch,
            purpose: entry.purpose,
            party_type: entry.party_type,
            party_name: entry.party_name,
            email_by: entry.email_by,
            transporter_name: entry.transporter_name,
            vehicle_no: entry.vehicle_no,
            lr_no: entry.lr_no,
            road_permit_no: entry.road_permit_no,
            returnable: entry.returnable,
            outward_remarks: entry.outward_remarks,

            sub_component: sub_component_display,
            description: description_display,
            rate: rate_display,
            sent_qty: entry.sent_qty,
            total_amount: entry.total_amount,

            total_received: entry.total_received,
            pending_qty: entry.pending_qty,
            last_received_on: last_received_on,
            inward_refs: inward_refs_display,
            received_quality: quality_display,
            billing_status: billing_display,
            bill_amount: max_bill_amount,
            inward_remarks: remarks_display,

            component_status: comp_status_display,
            installed_date: installed_date_display,
            component_remarks: "—",

            outward_se_ref: entry.outward_se_ref || "—",
            outward_se_type: entry.outward_se_type || "—",
            inward_se_ref: inward_se_ref_display,
            inward_se_type: inward_se_type_display,

            gp_status: gp_status,
            aging_days: entry.aging_days,
            docstatus: entry.docstatus,
            is_stock_item: entry.is_stock_item,
            item_table_type: entry.item_table_type,
        });
    });

    return result;
}

/* ─────────────────────────────────────────────────────────────────────────
   PARTY-WISE SUMMARY — aggregate filtered rows by party_name
───────────────────────────────────────────────────────────────────────── */
function build_party_summary_rows(data) {
    const map = {};

    data.forEach(r => {
        const key = `${r.party_type || "—"}::${r.party_name || "Unknown"}`;
        if (!map[key]) {
            map[key] = {
                party_type: r.party_type || "—",
                party_name: r.party_name || "Unknown",
                gp_count: new Set(),
                sent_qty: 0,
                received_qty: 0,
                pending_qty: 0,
                total_amount: 0,
                open_count: 0,
                partial_count: 0,
                closed_count: 0,
                max_aging: 0,
            };
        }
        const m = map[key];
        m.gp_count.add(r.outward_no);
        m.sent_qty += flt(r.sent_qty);
        m.received_qty += flt(r.total_received);
        if (r.returnable === "Yes") {
            m.pending_qty += flt(r.pending_qty);
        }
        m.total_amount += flt(r.total_amount);
        if (r.gp_status === "Open") m.open_count++;
        if (r.gp_status === "Partial") m.partial_count++;
        if (r.gp_status === "Closed") m.closed_count++;
        if (r.returnable === "Yes") {
            m.max_aging = Math.max(m.max_aging, parseInt(r.aging_days) || 0);
        }
    });

    return Object.values(map).map(m => ({
        party_type: m.party_type,
        party_name: m.party_name,
        gp_count: m.gp_count.size,
        sent_qty: m.sent_qty,
        received_qty: m.received_qty,
        pending_qty: m.pending_qty,
        total_amount: m.total_amount,
        open_count: m.open_count,
        partial_count: m.partial_count,
        closed_count: m.closed_count,
        max_aging: m.max_aging,
    }));
}

function render_party_summary(filteredData) {
    const root = document.getElementById("gp-party-summary-root");
    if (!root) return;

    let rows = build_party_summary_rows(filteredData || []);

    const { field, dir } = gp_state().sort;
    rows.sort((a, b) => {
        let av = a[field], bv = b[field];
        if (typeof av === "string") {
            return dir === "asc" ? av.localeCompare(bv) : bv.localeCompare(av);
        }
        return dir === "asc" ? av - bv : bv - av;
    });

    if (!rows.length) {
        root.innerHTML = `<div class="gp-empty-state">
            <div class="gp-empty-icon">📭</div>
            <div>No gate passes match the current filters.</div>
        </div>`;
        return;
    }

    const fmt_num = n => parseFloat(n.toFixed(2)).toLocaleString();
    const fmt_cur = n => "₹ " + parseFloat(n.toFixed(2)).toLocaleString("en-IN");

    const col_def = [
        { field: "party_type", label: "Type", align: "left" },
        { field: "party_name", label: "Party Name", align: "left" },
        { field: "gp_count", label: "GP Count", align: "right" },
        { field: "sent_qty", label: "Sent Qty", align: "right" },
        { field: "received_qty", label: "Received Qty", align: "right" },
        { field: "pending_qty", label: "Pending Qty", align: "right" },
        { field: "total_amount", label: "Sent Value", align: "right" },
        { field: "open_count", label: "Open", align: "right" },
        { field: "partial_count", label: "Partial", align: "right" },
        { field: "max_aging", label: "Max Aging", align: "right" },
    ];

    const totals = rows.reduce((acc, r) => {
        acc.gp_count += r.gp_count;
        acc.sent_qty += r.sent_qty;
        acc.received_qty += r.received_qty;
        acc.pending_qty += r.pending_qty;
        acc.total_amount += r.total_amount;
        acc.open_count += r.open_count;
        acc.partial_count += r.partial_count;
        return acc;
    }, { gp_count: 0, sent_qty: 0, received_qty: 0, pending_qty: 0, total_amount: 0, open_count: 0, partial_count: 0 });

    const thead = col_def.map(c => {
        const arrow = gp_state().sort.field === c.field
            ? (gp_state().sort.dir === "asc" ? "▲" : "▼")
            : "";
        return `<th style="text-align:${c.align};" onclick="gp_sort_summary('${c.field}')">
            ${c.label} <span class="sort-arrow">${arrow}</span>
        </th>`;
    }).join("");

    const tbody = rows.map(r => {
        const pendingClass = r.pending_qty > 0 ? "pending-high" : "pending-zero";
        return `<tr>
            <td>${r.party_type}</td>
            <td><a class="party-link" onclick="gp_drill_party('${r.party_name.replace(/'/g, "\\'")}')">${r.party_name}</a></td>
            <td class="num-cell">${r.gp_count}</td>
            <td class="num-cell">${fmt_num(r.sent_qty)}</td>
            <td class="num-cell">${fmt_num(r.received_qty)}</td>
            <td class="num-cell"><span class="pending-badge ${pendingClass}">${fmt_num(r.pending_qty)}</span></td>
            <td class="num-cell">${fmt_cur(r.total_amount)}</td>
            <td class="num-cell">${r.open_count}</td>
            <td class="num-cell">${r.partial_count}</td>
            <td class="num-cell">${r.max_aging}d</td>
        </tr>`;
    }).join("");

    root.innerHTML = `
        <div class="gp-party-summary">
            <table>
                <thead><tr>${thead}</tr></thead>
                <tbody>${tbody}</tbody>
                <tfoot>
                    <tr class="gp-summary-footer-row">
                        <td colspan="2">TOTAL (${rows.length} parties)</td>
                        <td class="num-cell">${totals.gp_count}</td>
                        <td class="num-cell">${fmt_num(totals.sent_qty)}</td>
                        <td class="num-cell">${fmt_num(totals.received_qty)}</td>
                        <td class="num-cell">${fmt_num(totals.pending_qty)}</td>
                        <td class="num-cell">${fmt_cur(totals.total_amount)}</td>
                        <td class="num-cell">${totals.open_count}</td>
                        <td class="num-cell">${totals.partial_count}</td>
                        <td class="num-cell">—</td>
                    </tr>
                </tfoot>
            </table>
        </div>
    `;
}

/* ─────────────────────────────────────────────────────────────────────────
   EXPORT — Gate Pass Wise to CSV
───────────────────────────────────────────────────────────────────────── */
window.gp_export_gp_wise_csv = function () {
    const report = gp_report();
    const state = gp_state();
    const rows = filter_rows(build_gate_pass_wise_rows((report && report.data) || []), state);
    if (!rows.length) {
        frappe.msgprint(__("No data to export for the current filters."));
        return;
    }

    const headers = [
        "Outward #", "Date", "Branch", "Purpose", "Party Type", "Party Name",
        "Email By", "Transporter", "Vehicle No", "LR No", "Road Permit",
        "Returnable", "Outward Remarks", "Sub Component(s)", "Description",
        "Sent Qty", "Total Sent Amount", "Total Received", "Pending Qty",
        "Last Received On", "Inward Ref(s)", "Received Quality", "Billing Status",
        "Bill Amount", "Outward SE Ref", "Inward SE Ref", "GP Status", "Aging (Days)"
    ];

    const escape_csv = (val) => {
        const s = String(val ?? "");
        if (s.includes(",") || s.includes('"') || s.includes("\n")) {
            return `"${s.replace(/"/g, '""')}"`;
        }
        return s;
    };

    const lines = [headers.join(",")];
    rows.forEach(r => {
        lines.push([
            r.outward_no, r.date, r.branch, r.purpose, r.party_type, r.party_name,
            r.email_by, r.transporter_name, r.vehicle_no, r.lr_no, r.road_permit_no,
            r.returnable, r.outward_remarks, r.sub_component, r.description,
            r.sent_qty, r.total_amount, r.total_received, r.pending_qty,
            r.last_received_on, r.inward_refs, r.received_quality, r.billing_status,
            r.bill_amount, r.outward_se_ref, r.inward_se_ref, r.gp_status, r.aging_days
        ].map(escape_csv).join(","));
    });

    const csv_content = lines.join("\n");
    const blob = new Blob([csv_content], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `Gate_Pass_Wise_${frappe.datetime.get_today()}.csv`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
};

/* ─────────────────────────────────────────────────────────────────────────
   EXPORT — Party Summary to CSV
───────────────────────────────────────────────────────────────────────── */
function gp_export_party_csv() {
    const rows = build_party_summary_rows(gp_filtered_data());
    if (!rows.length) {
        frappe.msgprint(__("No data to export for the current filters."));
        return;
    }

    const headers = [
        "Party Type", "Party Name", "GP Count", "Sent Qty", "Received Qty",
        "Pending Qty", "Sent Value", "Open", "Partial", "Closed", "Max Aging (Days)"
    ];

    const escape_csv = (val) => {
        const s = String(val ?? "");
        if (s.includes(",") || s.includes('"') || s.includes("\n")) {
            return `"${s.replace(/"/g, '""')}"`;
        }
        return s;
    };

    const lines = [headers.join(",")];
    rows.forEach(r => {
        lines.push([
            r.party_type, r.party_name, r.gp_count, r.sent_qty, r.received_qty,
            r.pending_qty, r.total_amount, r.open_count, r.partial_count,
            r.closed_count, r.max_aging
        ].map(escape_csv).join(","));
    });

    const csv_content = lines.join("\n");
    const blob = new Blob([csv_content], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `Gate_Pass_Party_Summary_${frappe.datetime.get_today()}.csv`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
}


/* ─────────────────────────────────────────────────────────────────────────
   UTILITY
───────────────────────────────────────────────────────────────────────── */
function flt(val) {
    return parseFloat(val) || 0;
}