(function () {
    if (!erpnext || !erpnext.utils || erpnext.utils.__gi_so_child_update_patched) {
        return;
    }

    const original_update_child_items = erpnext.utils.update_child_items;

    const applySalesOrderPatch = function (opts) {
        const frm = opts.frm;
        const cannot_add_row = typeof opts.cannot_add_row === "undefined" ? true : opts.cannot_add_row;
        const child_docname = typeof opts.cannot_add_row === "undefined" ? "items" : opts.child_docname;
        const child_meta = frappe.get_meta(`${frm.doc.doctype} Item`);
        const has_reserved_stock = opts.has_reserved_stock ? true : false;
        const table_fieldname = opts.child_docname || child_docname;
        const custom_fields = ["po_line_no", "tag_no", "line_remark", "description", "custom_shipping_address", "item_name", "line_status"];
        const get_precision = (fieldname) => {
            const meta_fields = (child_meta && child_meta.fields) || [];
            const field = meta_fields.find((f) => f.fieldname === fieldname);
            return field ? field.precision : undefined;
        };

        const source_rows = frm.doc[table_fieldname] || [];
        const source_data = source_rows.map((d) => ({
            docname: d.name,
            name: d.name,
            item_name: d.item_name,
            item_code: d.item_code,
            delivery_date: d.delivery_date,
            conversion_factor: d.conversion_factor,
            qty: d.qty,
            rate: d.rate,
            uom: d.uom,
            po_line_no: d.po_line_no || "",
            tag_no: d.tag_no,
            line_remark: d.line_remark || "",
            description: d.description,
            custom_shipping_address: d.custom_shipping_address,
            custom_batch_no: d.custom_batch_no,
            batch_no: d.batch_no,
            line_status: d.line_status || "",
        }));

        const fields = [
            {
                fieldtype: "Data",
                fieldname: "docname",
                read_only: 1,
                hidden: 1,
            },
            {
                fieldtype: "Data",
                fieldname: "item_name",
                label: __("Item Name"),
                in_list_view: 1,
                read_only: 1,
            },
            {
                fieldtype: "Link",
                fieldname: "item_code",
                options: "Item",
                in_list_view: 1,
                read_only: 0,
                disabled: 0,
                label: __("Item Code"),
                get_query: function () {
                    return {
                        query: "erpnext.controllers.queries.item_query",
                        filters: { is_sales_item: 1 },
                    };
                },
                onchange: function () {
                    const me = this;

                    frm.call({
                        method: "erpnext.stock.get_item_details.get_item_details",
                        args: {
                            doc: frm.doc,
                            args: {
                                item_code: this.value,
                                set_warehouse: frm.doc.set_warehouse,
                                customer: frm.doc.customer || frm.doc.party_name,
                                quotation_to: frm.doc.quotation_to,
                                supplier: frm.doc.supplier,
                                currency: frm.doc.currency,
                                is_internal_supplier: frm.doc.is_internal_supplier,
                                is_internal_customer: frm.doc.is_internal_customer,
                                conversion_rate: frm.doc.conversion_rate,
                                price_list: frm.doc.selling_price_list || frm.doc.buying_price_list,
                                price_list_currency: frm.doc.price_list_currency,
                                plc_conversion_rate: frm.doc.plc_conversion_rate,
                                company: frm.doc.company,
                                order_type: frm.doc.order_type,
                                is_pos: cint(frm.doc.is_pos),
                                is_return: cint(frm.doc.is_return),
                                is_subcontracted: frm.doc.is_subcontracted,
                                ignore_pricing_rule: frm.doc.ignore_pricing_rule,
                                doctype: frm.doc.doctype,
                                name: frm.doc.name,
                                qty: me.doc.qty || 1,
                                uom: me.doc.uom,
                                pos_profile: cint(frm.doc.is_pos) ? frm.doc.pos_profile : "",
                                tax_category: frm.doc.tax_category,
                                child_doctype: frm.doc.doctype + " Item",
                                is_old_subcontracting_flow: frm.doc.is_old_subcontracting_flow,
                            },
                        },
                        callback: function (r) {
                            if (r.message) {
                                const { qty, price_list_rate: rate, uom, conversion_factor, bom_no } = r.message;

                                const row = dialog.fields_dict.trans_items.df.data.find(
                                    (doc) => doc.idx == me.doc.idx
                                );
                                if (row) {
                                    Object.assign(row, {
                                        conversion_factor: me.doc.conversion_factor || conversion_factor,
                                        uom: me.doc.uom || uom,
                                        qty: me.doc.qty || qty,
                                        rate: me.doc.rate || rate,
                                        bom_no: bom_no,
                                    });
                                    dialog.fields_dict.trans_items.grid.refresh();
                                }
                            }
                        },
                    });
                },
            },
            {
                fieldtype: "Link",
                fieldname: "uom",
                options: "UOM",
                read_only: 0,
                label: __("UOM"),
                reqd: 1,
                onchange: function () {
                    frappe.call({
                        method: "erpnext.stock.get_item_details.get_conversion_factor",
                        args: { item_code: this.doc.item_code, uom: this.value },
                        callback: (r) => {
                            if (!r.exc) {
                                if (this.doc.conversion_factor == r.message.conversion_factor) return;

                                const docname = this.doc.docname;
                                dialog.fields_dict.trans_items.df.data.some((doc) => {
                                    if (doc.docname == docname) {
                                        doc.conversion_factor = r.message.conversion_factor;
                                        dialog.fields_dict.trans_items.grid.refresh();
                                        return true;
                                    }
                                });
                            }
                        },
                    });
                },
            },
            {
                fieldtype: "Float",
                fieldname: "qty",
                default: 0,
                read_only: 0,
                in_list_view: 1,
                precision: 2,
                label: __("Qty"),
                precision: get_precision("qty"),
            },
            {
                fieldtype: "Currency",
                fieldname: "rate",
                options: "currency",
                default: 0,
                read_only: 0,
                in_list_view: 1,
                label: __("Rate"),
                precision: get_precision("rate"),
            },
            {
                fieldtype: "Data",
                fieldname: "po_line_no",
                label: __("PO Line No"),
                in_list_view: 1,
                reqd: 0,
            },
            {
                fieldtype: "Data",
                fieldname: "tag_no",
                label: __("Tag No"),
                in_list_view: 1,
            },
            {
                fieldtype: "Small Text",
                fieldname: "line_remark",
                label: __("Line Remark"),
                in_list_view: 1,
                reqd: 0,
            },
            {
                fieldtype: "Small Text",
                fieldname: "description",
                label: __("Description"),
            },
            {
                fieldtype: "Link",
                fieldname: "custom_shipping_address",
                options: "Address",
                label: __("Custom Shipping Address"),
                in_list_view: 1,
                get_query: () => {

                    return {
                        query: "generate_item.utils.sales_order.get_linked_addresses",
                        filters: {
                            link_doctype: "Customer",
                            link_name: frm.doc.customer
                        }
                        // filters: [
                        //     ['Address', 'link_doctype', '=', 'Customer'],
                        //     ['Address', 'link_name', '=', frm.doc.customer]
                        // ]
                    };
                },
            },
            {
                fieldtype: "Select",
                fieldname: "line_status",
                label: __("Line Status"),
                in_list_view: 1,
                options: "\nHold\nModified\nCancelled\nDelivered\nPartial Delivered",
            },
        ];

        fields.splice(2, 0, {
            fieldtype: "Date",
            fieldname: "delivery_date",
            in_list_view: 1,
            label: __("Delivery Date"),
            reqd: 1,
        });
        fields.splice(3, 0, {
            fieldtype: "Float",
            fieldname: "conversion_factor",
            label: __("Conversion Factor"),
            precision: 2,
        });

        const dialog = new frappe.ui.Dialog({
            title: __("Update Items"),
            size: "extra-large",
            fields: [
                {
                    fieldname: "trans_items",
                    fieldtype: "Table",
                    label: "Items",
                    cannot_add_rows: cannot_add_row,
                    in_place_edit: false,
                    reqd: 1,
                    data: source_data,
                    get_data: () => source_data,
                    fields: fields,
                },
            ],
            primary_action: function () {
                const dialogInstance = this;
                const run_batch_creation = () => {
                    // Explicitly reload the form to ensure items are updated, then create batches
                    frm.reload_doc().then(() => {
                        // Wait a moment for form to be fully ready
                        setTimeout(() => {
                            frm.refresh_field('items');
                            // Ensure form data is fresh before creating batches
                            if (!frm.doc.items || frm.doc.items.length === 0) {
                                console.warn("No items found after reload, skipping batch creation");
                                remove_bom_no_from_items(frm).catch(() => { });
                                return;
                            }
                            // Now create batches with the updated form data
                            make_batch(frm).then(() => {
                                return remove_bom_no_from_items(frm);
                            }).catch((error) => {
                                // Log error but continue
                                console.error("Error creating batches:", error);
                                return remove_bom_no_from_items(frm);
                            }).catch(() => { }); // Catch any errors from remove_bom_no
                        }, 500);
                    }).catch((error) => {
                        console.error("Error reloading document:", error);
                        // Try to create batches anyway after a delay
                        setTimeout(() => {
                            make_batch(frm).then(() => {
                                return remove_bom_no_from_items(frm);
                            }).catch(() => {
                                return remove_bom_no_from_items(frm);
                            }).catch(() => { }); // Catch any errors from remove_bom_no
                        }, 500);
                    });
                };

                if (has_reserved_stock) {
                    this.hide();
                    frappe.confirm(
                        __("The reserved stock will be released when you update items. Are you certain you wish to proceed?"),
                        () => {
                            dialogInstance.update_items().then(() => {
                                run_batch_creation();
                            }).catch((error) => {
                                console.error("Error updating items:", error);
                            });
                        }
                    );
                } else {
                    dialogInstance.update_items().then(() => {
                        run_batch_creation();
                    }).catch((error) => {
                        console.error("Error updating items:", error);
                    });
                }
            },
            update_items: function () {
                return new Promise((resolve, reject) => {
                    const dialogInstance = this;
                    const trans_items = dialogInstance
                        .get_values()["trans_items"]
                        .filter((item) => !!item.item_code);

                    const missing_required = trans_items.find(
                        (row) => !(row.po_line_no && row.line_remark)
                    );

                    // if (missing_required) {
                    //     frappe.msgprint(
                    //         __("Please fill PO Line No and Line Remark for all items before updating.")
                    //     );
                    //     reject(__("Missing mandatory child fields"));
                    //     return;
                    // }

                    // Find deleted items by comparing source_data with trans_items
                    const deleted_items = source_data.filter((original_item) => {
                        const docname = original_item.docname || original_item.name;
                        return !trans_items.some((updated_item) => {
                            const updated_docname = updated_item.docname || updated_item.name;
                            return updated_docname === docname;
                        });
                    });

                    // Delete batches for deleted items
                    const delete_batches_promise = delete_batches_for_items(deleted_items, frm);

                    const run_standard_update = () => {
                        frappe.call({
                            method: "erpnext.controllers.accounts_controller.update_child_qty_rate",
                            freeze: true,
                            args: {
                                parent_doctype: frm.doc.doctype,
                                trans_items: trans_items,
                                parent_doctype_name: frm.doc.name,
                                child_docname: table_fieldname,
                            },
                            callback: function (r) {
                                if (r.exc) {
                                    reject(r.exc);
                                    return;
                                }
                                // Wait for batch deletion to complete before reloading
                                delete_batches_promise.then(() => {
                                    frm.reload_doc().then(() => {
                                        refresh_field(table_fieldname);
                                        dialogInstance.hide();
                                        resolve();
                                    }).catch(reject);
                                }).catch((error) => {
                                    // Continue even if batch deletion fails
                                    console.error("Error deleting batches:", error);
                                    frm.reload_doc().then(() => {
                                        refresh_field(table_fieldname);
                                        dialogInstance.hide();
                                        resolve();
                                    }).catch(reject);
                                });
                            },
                        });
                    };

                    const custom_payload = trans_items
                        .map((row) => {
                            const docname = row.docname || row.name;
                            if (!docname) {
                                return null;
                            }
                            const filtered = { docname };
                            let hasCustom = false;
                            custom_fields.forEach((field) => {
                                if (row[field] !== undefined) {
                                    filtered[field] = row[field];
                                    hasCustom = true;
                                }
                            });
                            return hasCustom ? filtered : null;
                        })
                        .filter(Boolean);

                    if (custom_payload.length) {
                        frappe.call({
                            method: "generate_item.utils.sales_order.update_sales_order_child_custom_fields",
                            args: {
                                parent: frm.doc.name,
                                items: custom_payload,
                                child_table: table_fieldname,
                            },
                            callback: function (r) {
                                if (r.exc) {
                                    reject(r.exc);
                                    return;
                                }
                                run_standard_update();
                            },
                        });
                    } else {
                        run_standard_update();
                    }
                });
            },
            primary_action_label: __("Update"),
        });

        dialog.show();
    };

    erpnext.utils.update_child_items = function (opts) {
        if (opts && opts.frm && opts.frm.doc && opts.frm.doc.doctype === "Sales Order") {
            return applySalesOrderPatch(opts);
        }
        return original_update_child_items.apply(this, arguments);
    };

    erpnext.utils.__gi_so_child_update_patched = true;
})();

function refresh_row_warranty_field(frm, cdn) {
    const grid = frm.fields_dict.items && frm.fields_dict.items.grid;
    if (!grid || !grid.grid_rows_by_docname) {
        return;
    }

    const grid_row = grid.grid_rows_by_docname[cdn];
    if (grid_row && grid_row.grid_form) {
        grid_row.grid_form.refresh_field("warranty_period");
    }
}

function sync_row_warranty_period(frm, cdt, cdn, force_from_parent) {
    const row = locals[cdt][cdn];
    if (!row) {
        return;
    }

    const parent_warranty = cint(frm.doc.warranty_period);

    if (force_from_parent || parent_warranty) {
        row.warranty_period = parent_warranty;
        frappe.model.set_value(cdt, cdn, "warranty_period", parent_warranty).then(() => {
            refresh_row_warranty_field(frm, cdn);
        });
        return;
    }

    if (cint(row.warranty_period)) {
        return;
    }

    if (row.item_code) {
        frappe.db.get_value("Item", row.item_code, "warranty_period").then((r) => {
            const warranty = cint(r.message && r.message.warranty_period) || 0;
            frappe.model.set_value(cdt, cdn, "warranty_period", warranty).then(() => {
                refresh_row_warranty_field(frm, cdn);
            });
        });
        return;
    }

    row.warranty_period = 0;
    frappe.model.set_value(cdt, cdn, "warranty_period", 0).then(() => {
        refresh_row_warranty_field(frm, cdn);
    });
}

frappe.ui.form.on('Sales Order', {
    refresh: function (frm) {

        frm.add_custom_button(__('Proforma Invoice'),function() {frm.trigger('create_proforma_invoice')}, __('Create'));
	
         // Defer so this runs after ERPNext core's refresh handler has added its buttons
        setTimeout(() => {
            frm.remove_custom_button("Update Items");
        }, 0);


        frm.fields_dict["items"].grid.get_field("component_of").get_query = function (doc, cdt, cdn) {

            let current_row = locals[cdt][cdn];

            // Get item_codes where:
            // 1. item_code exists
            // 2. not the current row item
            // 3. amount > 0
            const item_codes = (doc.items || [])
                .filter(row =>
                    row.item_code &&
                    row.item_code !== current_row.item_code &&
                    flt(row.amount) > 0
                )
                .map(row => row.item_code);

            return {
                filters: [
                    ["name", "in", item_codes]
                ]
            };
        };

        if (!frm.doc.__islocal) {
            frm.add_custom_button(__('BOM'), function () {
                let so_items = frm.doc.items || [];

                let d = new frappe.ui.Dialog({
                    title: 'Create BOM',
                    fields: [
                        {
                            label: 'Item',
                            fieldname: 'item',
                            fieldtype: 'Link',
                            options: 'Item',
                            reqd: 1,
                            get_query: () => {
                                return {
                                    filters: {
                                        name: ['in', so_items.map(i => i.item_code)],
                                    }
                                };
                            }
                        }
                    ],
                    primary_action_label: 'Create',
                    primary_action(values) {
                        if (!values.item) {
                            frappe.msgprint(__('Please select an Item'));
                            return;
                        }

                        // Find selected row from Sales Order child table
                        let so_item = so_items.find(r => r.item_code === values.item);

                        if (!so_item) {
                            frappe.msgprint(__('No matching Sales Order Item found.'));
                            return;
                        }

                        // Create BOM with Raw Material child row
                        frappe.call({
                            method: "frappe.client.insert",
                            args: {
                                doc: {
                                    doctype: "BOM",
                                    item: values.item,
                                    custom_batch_no: so_item.custom_batch_no,   // from SO child table
                                    quantity: so_item.qty || 1,
                                    sales_order: frm.doc.name,
                                    branch: frm.doc.branch,
                                    items: [
                                        {
                                            item_code: values.item,
                                            qty: so_item.qty || 1,
                                            uom: so_item.uom || "Nos",
                                            branch: so_item.branch,
                                            sales_order: frm.doc.name,
                                        }
                                    ]
                                }
                            },
                            callback: function (r) {
                                if (!r.exc && r.message) {
                                    const bom_doc = r.message;
                                    const bom_name = bom_doc.name;
                                    frappe.msgprint(__(' {0} created', [bom_name], 'BOM Created'));
                                    try {
                                        if (so_item && so_item.name) {
                                            frappe.model.set_value(so_item.doctype, so_item.name, 'bom_no', bom_name);
                                        }
                                    } catch (e) { }
                                    d.hide();
                                    frm.save()
                                        .then(() => { try { frm.reload_doc(); } catch (e) { } })
                                        .catch(() => { try { frm.reload_doc(); } catch (e) { } });
                                }
                            }
                        });
                    }
                });

                d.show();
            }, __('Create'));
        }

        const isDraft = frm.doc.docstatus === 0;
        const isDirty = (typeof frm.is_dirty === 'function' ? frm.is_dirty() : !!frm.doc.__unsaved);

        if (isDraft && isDirty) {
            if (!frm.page.btn_primary?.is(':visible')) {
                frm.enable_save();
                frm.page.set_primary_action(__('Save'), () => frm.save());
            }
        } else if (isDraft && !isDirty) {
            // Only clear primary actions for draft documents that are not dirty
            // This allows the standard Amend button to appear for canceled documents
            if (frm.page && frm.page.clear_primary_action) {
                frm.page.clear_primary_action();
            }
            if (frm.page && frm.page.btn_primary && frm.page.btn_primary.is(':visible')) {
                frm.page.btn_primary.hide();
            }
        }
        if (!frm.is_new()) {
            frm.add_custom_button(__('Batch'), function () {
                make_batch(frm);
            }, __('Create'));
        }
        if (!frm.is_new()) {
            frm.add_custom_button(__('Serial Number'), function () {
                make_serial_number(frm);
            }, __('Create'));
        }
        if (!frm.is_new()) {
            frm.add_custom_button(__('Add To CRM'), function () {
                frappe.call({
                    method: "generate_item.utils.sales_order.create_crm_note_from_sales_order",
                    args: {
                        sales_order: frm.doc.name
                    },
                    callback: function (r) {
                        if (r.message) {
                            const note = r.message.name || r.message;
                            frappe.show_alert({
                                message: r.message.created === false
                                    ? __('CRM Note {0} already exists', [note])
                                    : __('CRM Note {0} created', [note]),
                                indicator: 'green'
                            });
                            frappe.set_route('Form', 'CRM Notes', note);
                        }
                    }
                });
            }, __('Create'));
        }
        // && frm.doc.docstatus ===1

        frm.set_query("company_address", () => {
            return {
                query: "generate_item.utils.sales_order.get_linked_addresses",
                filters: {
                    link_doctype: "Company",
                    link_name: frm.doc.company
                }
            };
        });

        frm.set_query('shipping_address_name', function () {
            return {
                query: "generate_item.utils.sales_order.get_linked_addresses",
                filters: {
                    link_doctype: "Customer",
                    link_name: frm.doc.customer
                }
            };
        });

        frm.add_custom_button("Open Item Generator List", function () {
            try {
                const item_codes = (frm.doc.items || [])
                    .map(d => (d && d.item_code ? String(d.item_code).trim() : ""))
                    .filter(code => !!code);

                const unique_item_codes = Array.from(new Set(item_codes));

                if (unique_item_codes.length > 0) {
                    frappe.route_options = {
                        "created_item": ["in", unique_item_codes]
                    };
                } else {
                    frappe.route_options = {
                        "created_item": ["is", "set"]
                    };
                }
            } catch (e) { }
            frappe.set_route("List", "Item Generator", "List");
        });

        frm.fields_dict["items"].grid.get_field("custom_shipping_address").get_query = function (doc, cdt, cdn) {
            return {
                query: "generate_item.utils.sales_order.get_linked_addresses",
                filters: {
                    link_doctype: "Customer",
                    link_name: frm.doc.customer
                }
            };
        };

        let last_entered_item_codes = {};

        const observer = new MutationObserver(function (mutations) {
            mutations.forEach(function (mutation) {
                if (mutation.addedNodes.length) {
                    $(mutation.addedNodes).find('input[data-fieldname="item_code"]').each(function () {
                        let input = $(this);
                        let row = input.closest('.grid-row').data('name');

                        input.off('input.custom').on('input.custom', function () {
                            last_entered_item_codes[row] = input.val();
                        });
                    });
                }
            });
        });

        observer.observe(frm.fields_dict.items.grid.wrapper[0], {
            childList: true,
            subtree: true
        });

        frm.last_entered_item_codes = last_entered_item_codes;

        handle_item_generator_return(frm);
    },
    onload: function (frm) {
        handle_item_generator_return(frm);
    },

    create_proforma_invoice: function(frm){
        frappe.model.open_mapped_doc({
            method: "generate_item.generate_item.doctype.proforma_invoice.proforma_invoice.create_proforma_invoice",
            frm: frm
        })
    },
    validate: function (frm) {
        const parent_branch = frm.doc.branch || '';
        const rows = frm.doc.items || [];

        rows.forEach(row => {
            if (!row.branch) {  // If branch is not set on child row
                frappe.model.set_value(row.doctype, row.name, 'branch', parent_branch);
            }
        });

        frm.refresh_field('items');

        const exempt_order_types = ["Free Issue Domestic", "Free Issue Export"];
        if (!exempt_order_types.includes(frm.doc.order_type)) {
            for (let row of rows) {
                if (row.is_free_item && !row.component_of) {
                    frappe.msgprint({
                        title: __('Validation Error'),
                        message: __('Component Of is mandatory for Free Items unless Order Type is Free Issue Domestic or Free Issue Exports.'),
                        indicator: 'red'
                    });
                    frappe.validated = false;
                    return false;
                }
            }
        }
    },
    branch: function (frm) {
        const branch_value = frm.doc.branch || '';
        const rows = frm.doc.items || [];

        rows.forEach(row => {
            frappe.model.set_value(row.doctype, row.name, 'branch', branch_value);
        });
        frm.refresh_field('items');
    },
    warranty_period: function (frm) {
        if (frm.doc.warranty_period) {
            (frm.doc.items || []).forEach((row) => {
                sync_row_warranty_period(frm, row.doctype, row.name, true);
            });
        }
    },
    items_add: function (frm, cdt, cdn) {
        if (frm.doc.warranty_period) {
            sync_row_warranty_period(frm, cdt, cdn, true);
        }
        setTimeout(() => refresh_row_warranty_field(frm, cdn), 0);
    },
    // items_on_form_rendered: function (frm, cdt, cdn) {
    //     sync_row_warranty_period(frm, cdt, cdn, true);
    //     refresh_row_warranty_field(frm, cdn);
    // },
    after_save: function (frm) {
        if (frm.doc.amended_from) {
            update_batch_links(frm);
        }
    },
    before_save: function (frm) {

        let promises = [];

        for (let item of frm.doc.items) {
            if (item.item_code) {
                if (!item.item_name || !item.uom) {
                    promises.push(
                        frappe.db.get_value('Item', item.item_code, ['item_name', 'stock_uom'])
                            .then(r => {
                                if (r.message) {
                                    let updates = {};
                                    if (!item.item_name && r.message.item_name) {
                                        updates.item_name = r.message.item_name;
                                    }
                                    if (!item.uom && r.message.stock_uom) {
                                        updates.uom = r.message.stock_uom;
                                    }
                                    if (Object.keys(updates).length > 0) {
                                        return frappe.model.set_value(item.doctype, item.name, updates);
                                    }
                                }
                            })
                    );
                }
            }
        }

        if (promises.length > 0) {
            return Promise.all(promises).then(() => {
                frm.refresh_field("items");
            });
        } else {
            frm.refresh_field("items");
        }
    },
    // before_workflow_action: function (frm) {
    //     const action = (frm.selected_workflow_action || "").toLowerCase();
    //     if (action.includes("reject")) {
    //         return show_rejection_dialog(frm);
    //     }

    //     // Only enforce for approve-like actions
    //     if (!action.includes("approve")) {
    //         return;
    //     }

    //     // Determine if any item still needs a batch
    //     const needs_batches = (frm.doc.items || []).some(d => {
    //         if (!d || !d.item_code) return false;
    //         // If this is an amended document, only consider custom_batch_no for decision
    //         if (frm.doc.amended_from) {
    //             return !d.custom_batch_no;
    //         }
    //         return !d.custom_batch_no && !d.batch_no;
    //     });
    //     if (!needs_batches) {
    //         return; // nothing to do
    //     }

    //     if (frm.__creating_batches) {
    //         frappe.msgprint({
    //             title: __("Please Wait"),
    //             message: __("Batch creation is already in progress."),
    //             indicator: "orange"
    //         });
    //         return Promise.reject("Batch creation already in progress");
    //     }

    //     try { frappe.dom.freeze(__('Creating batches...')); } catch (e) { }
    //     return make_batch(frm)
    //         .then(() => {
    //             try { frappe.dom.unfreeze(); } catch (e) { }
    //         })
    //         .catch(error => {
    //             try { frappe.dom.unfreeze(); } catch (e) { }
    //             frappe.msgprint({
    //                 title: __("Batch Creation Failed"),
    //                 message: __("Error during batch creation: {0}", [error?.message || error]),
    //                 indicator: "red"
    //             });
    //             return Promise.reject(error);
    //         });
    // },
    before_workflow_action: function (frm) {
        const action = (frm.selected_workflow_action || "").toLowerCase();

        if (action.includes("reject")) {
            return show_rejection_dialog(frm);
        }

        // Only enforce for approve-like actions
        if (!action.includes("approve")) {
            return;
        }

        // Only verify and update batch item codes for amended Sales Orders
        const verification_promise = frm.doc.amended_from
            ? verify_and_update_batch_items(frm)
            : Promise.resolve();

        return verification_promise
            .then(() => {
                // Then check if batches need to be created
                const needs_batches = (frm.doc.items || []).some(d => {
                    if (!d || !d.item_code) return false;
                    if (frm.doc.amended_from) {
                        return !d.custom_batch_no;
                    }
                    return !d.custom_batch_no && !d.batch_no;
                });

                if (!needs_batches) {
                    return Promise.resolve();
                }

                if (frm.__creating_batches) {
                    frappe.msgprint({
                        title: __("Please Wait"),
                        message: __("Batch creation is already in progress."),
                        indicator: "orange"
                    });
                    return Promise.reject("Batch creation already in progress");
                }

                try { frappe.dom.freeze(__('Creating batches...')); } catch (e) { }

                return make_batch(frm)
                    .then(() => {
                        try {
                            frappe.dom.unfreeze();
                            // const valid_items = (frm.doc.items || []).filter(r => (r.qty || 0) > 0);
                            // if (!valid_items.length) {
                            //     frappe.msgprint({
                            //         title: __("No Items"),
                            //         message: __("This Sales Order has no items with a valid quantity."),
                            //         indicator: "red",
                            //     });             
                            //     return;
                            // }

                            // const total_qty = valid_items.reduce((s, r) => s + (r.qty || 0), 0);
                            // _call_generate(frm, total_qty);
                        } catch (e) { }
                    })
                    .catch(error => {
                        try { frappe.dom.unfreeze(); } catch (e) { }
                        frappe.msgprint({
                            title: __("Batch Creation Failed"),
                            message: __("Error during batch creation: {0}", [error?.message || error]),
                            indicator: "red"
                        });
                        return Promise.reject(error);
                    });
            })
            .catch(error => {
                console.error("Error in batch verification/creation:", error);
                frappe.msgprint({
                    title: __("Error"),
                    message: __("Failed to verify/update batches: {0}", [error?.message || error]),
                    indicator: "red"
                });
                return Promise.reject(error);
            });
    },
    custom_rejection_reason_2: function (frm) {
        update_all_reasons(frm);
    },
    custom_rejection_reason_3: function (frm) {
        update_all_reasons(frm);
    },
    customer: function (frm) {
        frm.set_query('shipping_address_name', function () {
            return {
                query: "generate_item.utils.sales_order.get_linked_addresses",
                filters: {
                    link_doctype: "Customer",
                    link_name: frm.doc.customer
                }
                // filters: [
                //     ['Address', 'link_doctype', '=', 'Customer'],
                //     ['Address', 'link_name', '=', frm.doc.customer],
                // ]
            };
        });
    },
});

frappe.ui.form.on('Sales Order Item', {
    component_of: function (frm, cdt, cdn) {
        frm.refresh_field("items"); // Ensures UI & backend sync
    },
    is_free_item: function (frm, cdt, cdn) {
        let row = locals[cdt][cdn];
        if (row.is_free_item) {
            frappe.model.set_value(cdt, cdn, 'rate', 0);
        }
    },
    item_code: function (frm, cdt, cdn) {
        let row = locals[cdt][cdn];
        let entered_item_code = frm.last_entered_item_codes ? frm.last_entered_item_codes[cdn] : null;
        if (entered_item_code) {
            frappe.db.get_value('Item', entered_item_code, 'item_group')
                .then(r => {
                    if (r.message && r.message.item_group === "Services") {
                        frappe.model.set_value(cdt, cdn, 'qty', 1);
                        row.is_service_item = true;
                    } else {
                        row.is_service_item = false;
                    }

                    // Refresh the field
                    frm.refresh_field('items');
                });
        }



        if (!row.item_code && entered_item_code && entered_item_code.trim() !== '') {
            frappe.db.exists('Item', entered_item_code).then(exists => {
                if (!exists) {
                    frappe.confirm(
                        `Item "${entered_item_code}" does not exist. Create it using Item Generator?`,
                        function () {
                            open_item_generator_doc(frm, cdn);
                        },
                        function () {
                            delete frm.last_entered_item_codes[cdn];
                        }
                    );
                }
            });
        }
    },
    qty: function (frm, cdt, cdn) {
        let row = locals[cdt][cdn];

        // Check if it's a service item and qty is not provided
        if (row.is_service_item && (!row.qty || row.qty <= 0)) {
            frappe.msgprint(__('Service items require quantity greater than 0.'));
            frappe.model.set_value(cdt, cdn, 'qty', 1);
            frm.refresh_field('items');
        }
    },

    custom_item_generator: async function (frm, cdt, cdn) {
        try {
            let row = locals[cdt][cdn];

            if (!row) {
                frappe.show_alert({
                    message: __('Row not found'),
                    indicator: 'red'
                }, 5);
                return;
            }

            if (!row.item_code) {
                open_item_generator_doc(frm, cdn);
                return;
            }

            const exists = await frappe.db.exists('Item', row.item_code);

            if (!exists) {
                open_item_generator_doc(frm, cdn);
            } else {
                frappe.show_alert({
                    message: __('Item "{0}" already exists.', [row.item_code]),
                    indicator: 'green'
                }, 5);
            }

        } catch (error) {
            console.error('Error in custom_item_generator:', error);
            frappe.show_alert({
                message: __('Error: {0}', [error.message]),
                indicator: 'red'
            }, 5);
        }
    },
});

function open_item_generator_doc(frm, cdn) {
    try {
        const row = frm.doc.items.find(item => item.name === cdn);
        const context = {
            so_name: frm.doc.name,
            cdn: cdn,
            row_index: frm.doc.items.findIndex(item => item.name === cdn),
            temp_id: row ? row.temp_id || `temp_${Date.now()}_${Math.random().toString(36).substr(2, 9)}` : null
        };

        if (row && !row.temp_id) {
            frappe.model.set_value(row.doctype, row.name, 'temp_id', context.temp_id);
        }

        sessionStorage.setItem('ig_return_context', JSON.stringify(context));
        console.log("Setting ig_return_context in sessionStorage:", context);
    } catch (e) {
        console.error("Error setting ig_return_context:", e);
        frappe.msgprint({
            title: __("Error"),
            message: __("Failed to set context for Item Generator: " + e.message),
            indicator: "red"
        });
    }

    let new_doc = frappe.model.get_new_doc('Item Generator');
    new_doc.is_create_with_sales_order = 1;
    frappe.set_route('Form', 'Item Generator', new_doc.name);
}

function show_rejection_dialog(frm) {
    return new Promise((resolve, reject) => {
        let settled = false;

        try { frappe.dom.unfreeze(); } catch (e) { }

        let d = new frappe.ui.Dialog({
            title: "Rejection Reason",
            fields: [
                {
                    label: "Reason",
                    fieldname: "reason",
                    fieldtype: "Small Text",
                    reqd: 1
                }
            ],
            primary_action_label: "Submit",
            primary_action(values) {
                const reason = (values && values.reason ? String(values.reason) : "").trim();
                if (!reason) {
                    frappe.msgprint({
                        title: __("Validation"),
                        message: __("Please enter a rejection reason."),
                        indicator: "orange"
                    });
                    return;
                }

                let targetField = null;
                if (!frm.doc.custom_rejection_reason) {
                    targetField = "custom_rejection_reason";
                } else if (!frm.doc.custom_rejection_reason_2) {
                    targetField = "custom_rejection_reason_2";
                } else if (!frm.doc.custom_rejection_reason_3) {
                    targetField = "custom_rejection_reason_3";
                } else {
                    frappe.msgprint({
                        title: __("Maximum Rejections Reached"),
                        message: __("You have already given 3 rejection reasons. Please contact to Manager."),
                        indicator: "red"
                    });
                    return;
                }

                const persistAndProceed = async () => {
                    try {
                        await frm.set_value(targetField, reason);
                        try { update_all_reasons(frm); } catch (e) { }
                        await frm.save();
                    } catch (e) {
                        frappe.msgprint({
                            title: __("Error"),
                            message: e.message || e,
                            indicator: "red"
                        });
                        return;
                    }

                    d.hide();
                    if (!settled) { settled = true; resolve(); }
                };

                persistAndProceed();
            },
            secondary_action_label: "Cancel",
            secondary_action() {
                d.hide();
                try { frappe.dom.unfreeze(); } catch (e) { }
                if (!settled) { settled = true; reject(); }
            }
        });

        d.$wrapper.on('hidden.bs.modal', function () {
            if (!settled) {
                try { frappe.dom.unfreeze(); } catch (e) { }
                settled = true;
                reject();
            }
        });

        d.show();
    });
}

function update_all_reasons(frm) {
    let reasons = [];

    if (frm.doc.custom_rejection_reason) {
        reasons.push("Rejection Reason 1 = " + frm.doc.custom_rejection_reason);
    }
    if (frm.doc.custom_rejection_reason_2) {
        reasons.push("Rejection Reason 2 = " + frm.doc.custom_rejection_reason_2);
    }
    if (frm.doc.custom_rejection_reason_3) {
        reasons.push("Rejection Reason 3 = " + frm.doc.custom_rejection_reason_3);
    }

    frm.set_value("custom_rejection_reason_all", reasons.join("\n"));
}

function remove_bom_no_from_items(frm) {
    // Remove bom_no from all items in the items table at database level
    return new Promise((resolve) => {
        // Ensure we have a valid form and Sales Order name
        if (!frm || !frm.doc || !frm.doc.name) {
            resolve();
            return;
        }

        const sales_order_name = frm.doc.name;

        // Query database directly to find all Sales Order Items with bom_no for this Sales Order
        frappe.call({
            method: "generate_item.utils.sales_order.get_so_items",  // update the path
            args: {
                sales_order: sales_order_name
            },
            callback: function (r) {
                console.log("Fetched Sales Order Items for bom_no removal:", r);
                const items_with_bom = (r.message || []).filter(item =>
                    item && item.name && item.bom_no
                );

                if (!items_with_bom.length) {
                    resolve();
                    return;
                }

                console.log(`Removing bom_no from ${items_with_bom.length} items`);

                const update_promises = items_with_bom.map(item => {
                    return frappe.db.set_value("Sales Order Item", item.name, {
                        bom_no: ""
                    }).catch(err => {
                        console.error(`Error removing bom_no from ${item.name}:`, err);
                    });
                });

                Promise.all(update_promises).then(() => {
                    console.log("Successfully removed bom_no from all items");
                    frm.reload_doc().then(resolve).catch(resolve);
                });
            }
        });

    });
}

function delete_batches_for_items(deleted_items, frm) {
    // Delete batch documents for deleted items
    if (!deleted_items || deleted_items.length === 0) {
        return Promise.resolve();
    }

    if (!frm || !frm.doc) {
        return Promise.resolve();
    }

    const delete_promises = [];

    deleted_items.forEach((item) => {
        const batch_id = item.custom_batch_no || item.batch_no;
        if (batch_id) {
            // Find batch by batch_id field (not document name)
            const delete_promise = new Promise((resolve) => {
                frappe.call({
                    method: 'frappe.client.get_list',
                    args: {
                        doctype: 'Batch',
                        filters: {
                            batch_id: batch_id,
                            reference_doctype: 'Sales Order',
                            reference_name: frm.doc.name
                        },
                        fields: ['name', 'batch_id', 'reference_doctype', 'reference_name'],
                        limit_page_length: 100
                    },
                    callback: function (r) {
                        if (r.exc) {
                            console.error(`Error finding batch with batch_id ${batch_id}:`, r.exc);
                            resolve();
                            return;
                        }

                        const batches = r.message || [];
                        if (batches && batches.length > 0) {
                            // Delete each batch found (should be only one)
                            const batch_delete_promises = batches.map((batch) => {
                                return frappe.call({
                                    method: 'frappe.client.delete',
                                    args: {
                                        doctype: 'Batch',
                                        name: batch.name
                                    },
                                    silent: true
                                }).catch((error) => {
                                    console.error(`Error deleting batch ${batch.name} (batch_id: ${batch_id}):`, error);
                                    // Don't throw, just log the error
                                    return Promise.resolve();
                                });
                            });
                            Promise.all(batch_delete_promises).then(() => resolve()).catch(() => resolve());
                        } else {
                            resolve();
                        }
                    }
                });
            });

            delete_promises.push(delete_promise);
        }
    });

    return Promise.all(delete_promises);
}



// ── Main button handler ──────────────────────────────────────────────────────
function make_serial_number(frm) {
    if (!frm.doc.branch) {
        frappe.msgprint({
            title: __("Missing Branch"),
            message: __("Please set the Branch on this Sales Order before generating serial numbers."),
            indicator: "red",
        });
        return;
    }

    const valid_items = (frm.doc.items || []).filter(r => (r.qty || 0) > 0);
    if (!valid_items.length) {
        frappe.msgprint({
            title: __("No Items"),
            message: __("This Sales Order has no items with a valid quantity."),
            indicator: "red",
        });
        return;
    }

    const total_qty = valid_items.reduce((s, r) => s + (r.qty || 0), 0);



    frappe.confirm(
        `<p style="margin-bottom:8px">
            Branch: <b>${frm.doc.branch}</b>
            &nbsp;|&nbsp; Total serials to generate: <b>${total_qty}</b>
         </p>
         <p style="color:#888;font-size:12px">
             Batches that already have serial numbers will be skipped automatically.
         </p>`,
        () => _call_generate(frm, total_qty),
        () => { }
    );
}


// ── Progress dialog + server call ────────────────────────────────────────────
function _call_generate(frm, total_qty) {

    // Build progress dialog


    // Real-time progress events pushed from the server


    // Server call — synchronous on server side, result has timing stats
    frappe.call({
        method: "generate_item.generate_item.doctype.serial_number.serial_number.create_serial_numbers_for_sales_order",

        args: { sales_order_name: frm.doc.name },

        callback(r) {


            if (r.exc) {
                frappe.msgprint({
                    title: __("Generation Failed"),
                    message: r.exc,
                    indicator: "red",
                });
                return;
            }

            const d = r.message || {};

            // Nothing generated (all already existed)
            if (d.total === 0) {
                frappe.msgprint({
                    title: __("Nothing to Generate"),
                    message: __("All batches already have serial numbers."),
                    indicator: "orange",
                });
                return;
            }

            // ── Timing popup ─────────────────────────────────────────────────
            const elapsed = d.elapsed_sec || 0;
            const rate = elapsed > 0 ? Math.round(d.total / elapsed) : "—";
            const skipped_row = d.skipped
                ? `<tr><td>Batches skipped (already existed)</td>
                       <td style="text-align:right"><b>${d.skipped}</b></td></tr>`
                : "";

            frappe.msgprint({
                title: __("Serial Numbers Generated"),
                message: `
                    <table class="table table-bordered" style="font-size:13px;margin-bottom:0">
                        <tbody>
                            <tr>
                                <td>Branch</td>
                                <td style="text-align:right"><b>${d.branch || frm.doc.branch}</b></td>
                            </tr>
                            <tr>
                                <td>Total generated</td>
                                <td style="text-align:right">
                                    <b style="color:#28a745">${(d.total || 0).toLocaleString()}</b>
                                </td>
                            </tr>
                            ${skipped_row}
                            <tr>
                                <td>First serial number</td>
                                <td style="text-align:right">
                                    <b style="font-family:monospace">${d.first_serial || "—"}</b>
                                </td>
                            </tr>
                            <tr>
                                <td>Time taken</td>
                                <td style="text-align:right"><b>${elapsed} seconds</b></td>
                            </tr>
                            <tr>
                                <td>Throughput</td>
                                <td style="text-align:right"><b>${rate} serials / sec</b></td>
                            </tr>
                        </tbody>
                    </table>`,
                indicator: "green",
            });

            frm.reload_doc();
        },

        error() {

            frappe.msgprint({
                title: __("Error"),
                message: __("An unexpected error occurred. Please check the Error Log."),
                indicator: "red",
            });
        },
    });
}

function make_batch(frm) {
    return new Promise((resolve, reject) => {
        if (!frm.doc.items || frm.doc.items.length === 0) {
            frappe.msgprint({
                title: __("Validation"),
                message: __("Please add items to create batches."),
                indicator: "red"
            });
            frm.__creating_batches = false;
            reject("No items to process");
            return;
        }

        // If this is an amended Sales Order, and all rows already have custom_batch_no,
        // skip creating new batches.
        if (frm.doc.amended_from) {
            const rows_needing_batch = (frm.doc.items || []).filter(d => d && d.item_code && !d.custom_batch_no);
            if (rows_needing_batch.length === 0) {
                frappe.msgprint({
                    title: __("Info"),
                    message: __("All items already have a Custom Batch on this amended order. No new batches were created."),
                    indicator: "blue"
                });
                frm.__creating_batches = false;
                resolve();
                return;
            }
        }

        if (frm.__creating_batches) {
            reject("Batch creation already in progress");
            return;
        }
        frm.__creating_batches = true;

        let created_batches = [];
        let errors = [];
        let processed = 0;
        const total = frm.doc.items.length;

        frm.doc.items.forEach(function (item, index) {
            // Skip if item doesn't have item_code
            if (!item.item_code) {
                processed++;
                if (processed === total) {
                    finalize_batch_process(frm, created_batches, errors).then(resolve).catch(reject);
                }
                return;
            }

            // If item already has a batch, skip it
            if (item.custom_batch_no) {
                processed++;
                if (processed === total) {
                    finalize_batch_process(frm, created_batches, errors).then(resolve).catch(reject);
                }
                return;
            }

            // Check if item is batch-enabled
            frappe.db.get_value('Item', item.item_code, 'has_batch_no')
                .then(r => {
                    if (r.message.has_batch_no) {
                        create_batch_for_item(frm, item, index)
                            .then((batch_data) => {
                                created_batches.push(batch_data);
                                processed++;
                                if (processed === total) {
                                    finalize_batch_process(frm, created_batches, errors).then(resolve).catch(reject);
                                }
                            })
                            .catch(error => {
                                // Format error message for better display
                                let error_msg = '';
                                if (error && error.message) {
                                    error_msg = error.message;
                                } else if (typeof error === 'string') {
                                    error_msg = error;
                                } else if (error && error.toString) {
                                    error_msg = error.toString();
                                } else {
                                    error_msg = 'Unknown error';
                                }

                                // Check if it's a duplicate error
                                if (error_msg.includes('Duplicate') || error_msg.includes('DuplicateEntryError')) {
                                    error_msg = `Duplicate batch ID (batch may already exist)`;
                                }

                                errors.push({ item: item.item_code, error: error_msg });
                                processed++;
                                if (processed === total) {
                                    finalize_batch_process(frm, created_batches, errors).then(resolve).catch(reject);
                                }
                            });
                    } else {
                        errors.push({ item: item.item_code, error: 'Item not batch-enabled' });
                        processed++;
                        if (processed === total) {
                            finalize_batch_process(frm, created_batches, errors).then(resolve).catch(reject);
                        }
                    }
                })
                .catch(error => {
                    errors.push({ item: item.item_code, error: 'Item not found' });
                    processed++;
                    if (processed === total) {
                        finalize_batch_process(frm, created_batches, errors).then(resolve).catch(reject);
                    }
                });
        });
    });
}

function create_batch_for_item(frm, item, index) {
    return new Promise((resolve, reject) => {
        const batch_id = generate_batch_id_sequential(frm, item, index);
        const manufacturing_date = frm.doc.transaction_date || frappe.datetime.get_today();

        // First check if batch already exists
        frappe.call({
            method: 'frappe.client.get_list',
            args: {
                doctype: 'Batch',
                filters: { batch_id: batch_id },
                fields: ['name', 'batch_id', 'item', 'reference_doctype', 'reference_name'],
                limit_page_length: 1
            },
            callback: function (r) {
                if (r.exc) {
                    // Error checking, try to create anyway
                    create_new_batch();
                    return;
                }

                const existing_batches = r.message || [];
                if (existing_batches && existing_batches.length > 0) {
                    // Batch already exists, delete it and create a new one
                    const existing_batch = existing_batches[0];
                    frappe.call({
                        method: 'frappe.client.delete',
                        args: {
                            doctype: 'Batch',
                            name: existing_batch.name
                        },
                        callback: function (delete_r) {
                            if (delete_r.exc) {
                                console.error('Error deleting existing batch:', delete_r.exc);
                                // Continue to create new batch anyway
                            }
                            // Create new batch after deleting the existing one
                            create_new_batch();
                        }
                    });
                } else {
                    // Batch doesn't exist, create new one
                    create_new_batch();
                }
            }
        });

        function create_new_batch() {
            let batch_doc = {
                'doctype': 'Batch',
                'item': item.item_code,
                'batch_id': batch_id,
                'branch': item.branch,
                'stock_uom': item.uom,
                'manufacturing_date': manufacturing_date,
                'expiry_date': null,
                'reference_doctype': 'Sales Order',
                'reference_name': frm.doc.name,
                'supplier': frm.doc.supplier || null,
                'customer': frm.doc.customer || null
            };

            console.log('🔨 Creating batch for item:', {
                item_code: item.item_code,
                batch_id: batch_id,
                item_name: item.name,
                branch: item.branch,
                uom: item.uom
            });

            frappe.call({
                method: 'frappe.client.insert',
                args: {
                    doc: batch_doc
                },
                callback: function (r) {
                    if (!r.exc) {
                        console.log('✅ Batch created successfully:', {
                            batch_id: batch_id,
                            document_name: r.message.name,
                            item_code: item.item_code
                        });

                        console.log('📝 Batch info will be set after all batches are created to avoid timestamp conflicts');

                        // Don't update database here - will be done in finalize_batch_process
                        // to avoid timestamp mismatch errors when creating multiple batches
                        resolve({
                            batch_id: batch_id,
                            document_name: r.message.name,
                            item_code: item.item_code,
                            row_name: item.name,
                            success: true,
                            created: true
                        });
                    } else {
                        // Handle duplicate error - delete existing batch and create new one
                        const error_msg = r.exc.toString() || '';
                        if (error_msg.includes('Duplicate') || error_msg.includes('DuplicateEntryError')) {
                            // Try to find the batch that was created
                            frappe.call({
                                method: 'frappe.client.get_list',
                                args: {
                                    doctype: 'Batch',
                                    filters: { batch_id: batch_id },
                                    fields: ['name', 'batch_id'],
                                    limit_page_length: 1
                                },
                                callback: function (r2) {
                                    if (!r2.exc && r2.message && r2.message.length > 0) {
                                        // Delete the existing batch
                                        const existing_batch_name = r2.message[0].name;
                                        frappe.call({
                                            method: 'frappe.client.delete',
                                            args: {
                                                doctype: 'Batch',
                                                name: existing_batch_name
                                            },
                                            callback: function (delete_r) {
                                                if (delete_r.exc) {
                                                    console.error('Error deleting existing batch:', delete_r.exc);
                                                    // Continue to create new batch anyway
                                                }
                                                // Create new batch after deleting the existing one
                                                create_new_batch();
                                            }
                                        });
                                    } else {
                                        // Batch doesn't exist, try to create anyway
                                        create_new_batch();
                                    }
                                }
                            });
                        } else {
                            // Other error, reject normally
                            reject(r.exc);
                        }
                    }
                }
            });
        }
    });
}

function update_bom_batch_no(frm, item, batch_id) {
    if (!item.bom_no) {
        return;
    }
    // Only set if BOM.custom_batch_no is empty
    frappe.db.get_value('BOM', item.bom_no, ['custom_batch_no', 'is_active']).then(r => {
        const data = r && r.message ? r.message : null;
        if (data && data.is_active) {
            // Only update if active and custom_batch_no is not already set
            if (!data.custom_batch_no) {
                frappe.db.set_value('BOM', item.bom_no, 'custom_batch_no', batch_id);
            }
        }
    });

}

function generate_batch_id_sequential(frm, item, index) {
    if (frm.doc.amended_from) {
        so_name = frm.doc.amended_from;
    } else {
        so_name = frm.doc.name;
    }
    so_name = so_name.replace(/-\d+$/, "");
    const item_number = (index + 1).toString().padStart(3, '0');
    return `${so_name}-${item_number}`;
}

function show_results_with_doc_names(created_batches, errors) {
    let message = '';

    const newly_created = created_batches.filter(b => b.created);
    const linked_existing = created_batches.filter(b => !b.created);

    if (newly_created.length > 0) {
        message += __('<b>Successfully created {0} batches:</b>', [newly_created.length]);
        newly_created.forEach(batch => {
            const url = `#/app/batch/${batch.batch_id}`;
            const linkBtn = `<button class="btn btn-link p-0" onclick="window.open('${url}', '_blank')">${batch.batch_id}</button>`;
            message += `<br>• ${linkBtn} - For item: ${batch.item_code} - Document: ${batch.document_name}`;
        });
    }

    if (linked_existing.length > 0) {
        if (message) message += '<br><br>';
        message += __('<b>Linked to existing batches ({0}):</b>', [linked_existing.length]);
        linked_existing.forEach(batch => {
            const url = `#/app/batch/${batch.batch_id}`;
            const linkBtn = `<button class="btn btn-link p-0" onclick="window.open('${url}', '_blank')">${batch.batch_id}</button>`;
            message += `<br>• ${linkBtn} - For item: ${batch.item_code}`;
        });
    }

    if (errors.length > 0) {
        if (created_batches.length > 0) {
            message += '<br><br>';
        }
        message += __('<b>Errors ({0}):</b>', [errors.length]);
        errors.forEach(error => {
            message += `<br>• ${error.item}: ${error.error}`;
        });
    }

    if (created_batches.length === 0 && errors.length === 0) {
        message = __('No batches were created. Please check if items are batch-enabled.');
    }

    // Show results if there are batches created or errors
    if (created_batches.length > 0 || errors.length > 0) {
        frappe.msgprint({
            title: __('Batch Creation Results'),
            message: message,
            indicator: errors.length > 0 ? 'orange' : 'green',
            wide: true
        });
    }
}

function finalize_batch_process(frm, created_batches, errors) {
    return new Promise((resolve, reject) => {
        console.log('🏁 Finalizing batch process:', {
            created_batches_count: created_batches.length,
            errors_count: errors.length,
            created_batches: created_batches
        });

        // Show results immediately
        try {
            show_results_with_doc_names(created_batches, errors);
        } catch (e) {
            console.error('Error showing results:', e);
        }

        const persist = async (retry = false) => {
            try {
                if (created_batches.length > 0) {
                    console.log('� Updating all batch values in Sales Order Items...');

                    // Prepare batch updates
                    const batch_updates = created_batches.map(b => ({
                        name: b.row_name,
                        batch_no: b.batch_id,
                        custom_batch_no: b.batch_id
                    }));

                    console.log('📦 Batch updates to apply:', batch_updates);

                    // Update all items in a single server call to avoid timestamp conflicts
                    await frappe.call({
                        method: 'generate_item.utils.sales_order.update_sales_order_item_batches',
                        args: {
                            sales_order: frm.doc.name,
                            batch_updates: batch_updates
                        }
                    });

                    console.log('✅ All batch values updated successfully');

                    console.log('🔄 Reloading document to fetch updated batch values...');
                    await frm.reload_doc();
                    console.log('✅ Document reloaded successfully');

                    // Refresh the items field to ensure UI is updated
                    frm.refresh_field('items');
                    console.log('✅ Items field refreshed');
                }
                resolve();
            } catch (e) {
                console.error('❌ Error in persist function:', e);
                reject(e);
            } finally {
                frm.__creating_batches = false;
                try { frappe.dom.unfreeze(); } catch (e) { }
            }
        };


        persist(false);
    });
}

function handle_item_generator_return(frm) {
    try {
        const raw = sessionStorage.getItem('ig_return_result');
        console.log("🔍 Checking for return result:", raw ? "Found" : "Not found");
        if (!raw) {
            return;
        }

        const result = JSON.parse(raw);
        console.log("📦 Processing return from Item Generator:", result);

        if (!result.so_name || !result.cdn || !result.item_code) {
            console.log("⚠️ Incomplete return result");
            sessionStorage.removeItem('ig_return_result');
            return;
        }

        if (frm.doc.name !== result.so_name) {
            console.log("⚠️ Return result is for different Sales Order");
            return;
        }

        let target_row = null;

        if (result.temp_id) {
            target_row = frm.doc.items.find(item => item.temp_id === result.temp_id);
            console.log("🔍 Looking for row by temp_id:", result.temp_id, target_row ? "Found" : "Not found");
        }

        if (!target_row && result.cdn) {
            target_row = frm.doc.items.find(item => item.name === result.cdn);
            console.log("🔍 Looking for row by cdn:", result.cdn, target_row ? "Found" : "Not found");
        }

        if (!target_row && result.row_index !== undefined) {
            target_row = frm.doc.items[result.row_index];
            console.log("🔍 Looking for row by index:", result.row_index, target_row ? "Found" : "Not found");
        }

        if (!target_row) {
            console.log("⚠️ Target row not found with any method. Available rows:", frm.doc.items.map(item => ({ name: item.name, temp_id: item.temp_id })));
            sessionStorage.removeItem('ig_return_result');
            return;
        }

        frappe.model.set_value(target_row.doctype, target_row.name, 'item_code', result.item_code);

        frappe.db.get_value('Item', result.item_code, ['item_name', 'stock_uom', 'item_group', 'brand'])
            .then(r => {
                if (r.message) {
                    if (r.message.item_name) {
                        frappe.model.set_value(target_row.doctype, target_row.name, 'item_name', r.message.item_name);
                    }
                    if (r.message.stock_uom) {
                        frappe.model.set_value(target_row.doctype, target_row.name, 'uom', r.message.stock_uom);
                    }
                    if (r.message.item_group) {
                        frappe.model.set_value(target_row.doctype, target_row.name, 'item_group', r.message.item_group);
                    }
                    if (r.message.brand) {
                        frappe.model.set_value(target_row.doctype, target_row.name, 'brand', r.message.brand);
                    }
                }

                frm.refresh_field('items');

                sessionStorage.removeItem('ig_return_result');

                if (frm.events.cal_total) {
                    frm.events.cal_total(frm);
                }

                frappe.show_alert({
                    message: __("Item {0} has been added to the Sales Order.", [result.item_code]),
                    indicator: "green"
                }, 3);
            })
            .catch(err => {
                console.error("Error fetching item details:", err);
                frappe.show_alert({
                    message: __("Item {0} added but some details could not be loaded.", [result.item_code]),
                    indicator: "orange"
                }, 3);
                sessionStorage.removeItem('ig_return_result');
            });

    } catch (e) {
        console.error("Error in handle_item_generator_return:", e);
        sessionStorage.removeItem('ig_return_result');
    }
}


function update_batch_links(frm) {
    const items = frm.doc.items || [];
    const promises = [];

    items.forEach(item => {
        if (item.custom_batch_no) {
            promises.push(
                new Promise((resolve, reject) => {
                    frappe.db.get_value('Batch', item.custom_batch_no, ['reference_name'])
                        .then(r => {
                            if (r.message) {
                                const batch_ref_name = r.message.reference_name;

                                if (batch_ref_name === frm.doc.name) {
                                    // match, skip
                                    resolve();
                                } else {
                                    // update reference_name
                                    frappe.db.set_value('Batch', item.custom_batch_no, {
                                        'reference_name': frm.doc.name,

                                    })
                                        .then(() => {
                                            resolve();
                                        })
                                        .catch(reject);
                                }
                            } else {
                                // batch does not exist, skip or handle error
                                console.warn(`Batch ${item.custom_batch_no} does not exist.`);
                                resolve();
                            }
                        })
                        .catch(reject);
                })
            );
        }
    });

    return Promise.all(promises);
}


function verify_and_update_batch_items(frm) {
    return new Promise((resolve, reject) => {
        const items = frm.doc.items || [];
        const items_with_batches = items.filter(item =>
            item.item_code && (item.custom_batch_no || item.batch_no)
        );

        if (items_with_batches.length === 0) {
            resolve();
            return;
        }

        let mismatched_batches = [];
        let processed = 0;
        const total = items_with_batches.length;

        items_with_batches.forEach(item => {
            const batch_id = item.custom_batch_no || item.batch_no;

            frappe.db.get_value('Batch', batch_id, ['item', 'name'])
                .then(r => {
                    if (r.message) {
                        const batch_item = r.message.item;
                        const batch_name = r.message.name;

                        // Check if item codes match
                        if (batch_item !== item.item_code) {
                            mismatched_batches.push({
                                batch_id: batch_id,
                                batch_name: batch_name,
                                old_item: batch_item,
                                new_item: item.item_code,
                                row_name: item.name
                            });
                        }
                    }

                    processed++;
                    if (processed === total) {
                        if (mismatched_batches.length > 0) {
                            update_mismatched_batches(frm, mismatched_batches)
                                .then(resolve)
                                .catch(reject);
                        } else {
                            resolve();
                        }
                    }
                })
                .catch(error => {
                    console.error(`Error checking batch ${batch_id}:`, error);
                    processed++;
                    if (processed === total) {
                        if (mismatched_batches.length > 0) {
                            update_mismatched_batches(frm, mismatched_batches)
                                .then(resolve)
                                .catch(reject);
                        } else {
                            resolve();
                        }
                    }
                });
        });
    });
}

function update_mismatched_batches(frm, mismatched_batches) {
    return new Promise((resolve, reject) => {
        if (!mismatched_batches || mismatched_batches.length === 0) {
            resolve();
            return;
        }

        console.log(`Found ${mismatched_batches.length} batches with mismatched item codes`);

        const update_promises = mismatched_batches.map(mismatch => {
            return frappe.db.set_value('Batch', mismatch.batch_name, {
                'item': mismatch.new_item
            })
                .then(() => {
                    console.log(`Updated batch ${mismatch.batch_id}: ${mismatch.old_item} → ${mismatch.new_item}`);
                    return {
                        success: true,
                        batch_id: mismatch.batch_id,
                        old_item: mismatch.old_item,
                        new_item: mismatch.new_item
                    };
                })
                .catch(error => {
                    console.error(`Error updating batch ${mismatch.batch_id}:`, error);
                    return {
                        success: false,
                        batch_id: mismatch.batch_id,
                        error: error.message || error
                    };
                });
        });

        Promise.all(update_promises)
            .then(results => {
                const successful = results.filter(r => r.success);
                const failed = results.filter(r => !r.success);

                let message = '';
                if (successful.length > 0) {
                    message += `<b>Updated ${successful.length} batch(es) with new item codes:</b><br>`;
                    successful.forEach(result => {
                        message += `• Batch ${result.batch_id}: ${result.old_item} → ${result.new_item}<br>`;
                    });
                }

                if (failed.length > 0) {
                    if (message) message += '<br>';
                    message += `<b>Failed to update ${failed.length} batch(es):</b><br>`;
                    failed.forEach(result => {
                        message += `• Batch ${result.batch_id}: ${result.error}<br>`;
                    });
                }

                if (message) {
                    frappe.msgprint({
                        title: __('Batch Item Code Update'),
                        message: message,
                        indicator: failed.length > 0 ? 'orange' : 'blue'
                    });
                }

                resolve();
            })
            .catch(reject);
    });
}




function handle_component_of_change(frm, cdt, cdn) {
    const row = locals[cdt][cdn];

    // Only trigger for free items with component_of value
    if (!row.is_free_item || !row.component_of) {
        clear_component_fields(frm, cdt, cdn);
        return;
    }

    // Debounce to prevent multiple rapid calls
    if (row._component_timeout) {
        clearTimeout(row._component_timeout);
    }

    row._component_timeout = setTimeout(() => {
        process_component_selection(frm, cdt, cdn);
    }, 300);
}

function process_component_selection(frm, cdt, cdn) {
    const row = locals[cdt][cdn];

    // Find all matching non-free items with same item_code
    const matching_items = frm.doc.items.filter(item =>
        item.name !== row.name &&
        !item.is_free_item &&
        item.item_code === row.component_of
    );

    if (matching_items.length === 0) {
        handle_no_match(frm, cdt, cdn);
        return;
    }

    if (matching_items.length === 1) {
        handle_single_match(frm, cdt, cdn, matching_items[0]);
        return;
    }

    // Multiple matches - show selection dialog
    show_component_selection_dialog(frm, cdt, cdn, row, matching_items);
}

function handle_no_match(frm, cdt, cdn) {
    const row = locals[cdt][cdn];

    clear_component_fields(frm, cdt, cdn);

    frappe.show_alert({
        message: __('No matching item found for <b>{0}</b> in this order', [row.component_of]),
        indicator: 'orange'
    }, 5);

    // Reset component_of after delay
    setTimeout(() => {
        const current_row = locals[cdt][cdn];
        if (current_row.component_of && !current_row.main_item_id) {
            frappe.model.set_value(cdt, cdn, 'component_of', '');
        }
    }, 2000);
}

function handle_single_match(frm, cdt, cdn, matched_item) {
    set_component_fields(frm, cdt, cdn, matched_item);

    frappe.show_alert({
        message: __('Associated with Row #{0} - {1}', [matched_item.idx, matched_item.item_name || matched_item.item_code]),
        indicator: 'green'
    }, 3);
}

// ── One-time global style injection. Frappe HTML fields insert their
//    `options` string directly into the page DOM, so a <style> tag placed
//    inside build_selection_table()'s returned HTML is NOT scoped to the
//    dialog — its selectors apply globally to the whole page for as long
//    as the dialog markup exists in the DOM. That's what previously let
//    ".row-check" leak onto Frappe's own grid row-checkbox column.
//    Fix: (1) namespace every custom class with a "cos-" (Component Of
//    Selection) prefix so it can never collide with Frappe's own class
//    names, and (2) inject the <style> block exactly once, ever, via JS
//    keyed by an id — not re-inserted into the DOM on every dialog open. ──
function ensure_component_selection_styles() {
    if (document.getElementById('cos-dialog-styles')) return;

    const style = document.createElement('style');
    style.id = 'cos-dialog-styles';
    style.textContent = `
        /* Reliably widen the modal itself, not just the table — reapplied
           on 'shown.bs.modal' in JS in case Bootstrap resets it */
        .cos-dialog .modal-dialog {
            max-width: 1200px !important;
            width: 95vw !important;
        }

        .cos-table-wrap {
            max-height: 420px;
            overflow-y: auto;
            overflow-x: auto;   /* horizontal scrollbar restored */
            border: 1px solid var(--border-color);
            border-radius: var(--border-radius);
        }
        .cos-table-wrap table {
            margin: 0;
            width: 100%;
            min-width: 950px;   /* keeps columns from squishing; scrolls on narrower viewports */
            table-layout: fixed;
        }
        .cos-table-wrap th {
            font-weight: 600 !important;
            color: var(--text-color) !important;
            background: var(--bg-color);
            position: sticky;
            top: 0;
            z-index: 1;
            border-bottom: 2px solid var(--border-color) !important;
            white-space: nowrap;
            padding: 10px 8px !important;
            font-size: 12px;
            text-transform: uppercase;
            letter-spacing: 0.3px;
        }
        .cos-row {
            cursor: pointer;
            transition: background-color 0.15s ease;
        }
        .cos-row:hover {
            background-color: var(--control-bg) !important;
        }
        .cos-row.cos-selected {
            background-color: var(--yellow-highlight-color, #fffce7) !important;
        }
        .cos-row:focus {
            outline: 2px solid var(--primary);
            outline-offset: -2px;
        }
        .cos-row td {
            padding: 12px 8px !important;
            border-bottom: 1px solid var(--border-color) !important;
        }
        .cos-filter-empty {
            display: none;
            text-align: center;
            padding: 24px;
            color: var(--text-muted);
            font-size: 13px;
        }

        /* Single check indicator — a plain span, no <input>, so there's no
           native checkbox/radio rendering for any browser/OS/theme to get
           wrong. One circle with an SVG tick when selected. Namespaced as
           "cos-check" specifically so it can never collide with Frappe's
           own grid row-checkbox class. */
        .cos-check {
            display: inline-flex;
            align-items: center;
            justify-content: center;
            width: 18px;
            height: 18px;
            border-radius: 50%;
            border: 1.5px solid #b8c4ce;
            background: #fff;
            box-sizing: border-box;
            transition: all 0.15s ease;
        }
        .cos-check .cos-check-mark {
            opacity: 0;
            transform: scale(0.6);
            transition: all 0.15s ease;
        }
        .cos-row:hover .cos-check {
            border-color: var(--primary);
        }
        .cos-row.cos-selected .cos-check {
            border-color: var(--primary);
            background: var(--primary);
        }
        .cos-row.cos-selected .cos-check .cos-check-mark {
            opacity: 1;
            transform: scale(1);
        }
    `;
    document.head.appendChild(style);
}

function show_component_selection_dialog(frm, cdt, cdn, row, matching_items) {
    if (!matching_items || !matching_items.length) {
        frappe.msgprint({
            title: __('No Matches Found'),
            message: __('No main item rows found for component <b>{0}</b>.', [row.component_of]),
            indicator: 'orange'
        });
        return;
    }

    ensure_component_selection_styles();

    const dialog = new frappe.ui.Dialog({
        title: __('Select Main Item Row'),
        size: 'extra-large',
        fields: [
            {
                fieldtype: 'HTML',
                fieldname: 'info_section',
                options: `
                    <div class="alert alert-info" style="display: flex; align-items: center; gap: 12px; padding: 12px 16px; margin-bottom: 16px;">
                        <div style="font-size: 20px;">📎</div>
                        <div style="line-height: 1.6;">
                            <div>
                                <span class="text-muted">${__('Free Item')}</span>
                                <span class="text-bold">${frappe.utils.escape_html(row.item_code)}</span>
                                ${row.item_name ? `<span class="text-muted">— ${frappe.utils.escape_html(row.item_name)}</span>` : ''}
                            </div>
                            <div>
                                <span class="text-muted">${__('Component of')}</span>
                                <span class="text-bold">${frappe.utils.escape_html(row.component_of)}</span>
                                <span class="badge badge-info" style="margin-left: 6px;">${matching_items.length} ${__('rows')}</span>
                            </div>
                        </div>
                    </div>
                `
            },
            {
                fieldtype: 'Int',
                fieldname: 'row_filter',
                label: __('Filter by Row #'),
                description: __('Type a row number to isolate and auto-select that row')
            },
            {
                fieldtype: 'HTML',
                fieldname: 'items_table',
                options: build_selection_table(matching_items)
            }
        ],
        primary_action_label: __('Associate'),
        secondary_action_label: __('Cancel'),
        primary_action(values) {
            const selected_name = dialog.$wrapper.find('.cos-row.cos-selected').data('item-name');

            if (!selected_name) {
                frappe.show_alert({
                    message: __('Please select a row first'),
                    indicator: 'orange'
                }, 3);
                return;
            }

            const selected = matching_items.find(item => item.name === selected_name);
            if (selected) {
                set_component_fields(frm, cdt, cdn, selected);
                dialog.hide();

                frappe.show_alert({
                    message: __('Associated with Row #{0} — {1}', [
                        selected.idx,
                        frappe.utils.escape_html(selected.item_name || selected.item_code)
                    ]),
                    indicator: 'green'
                }, 4);
            }
        },
        secondary_action() {
            dialog.hide();
        }
    });

    // ── Force extra-wide dialog (reapplied on every show, since Frappe/Bootstrap
    //    recalculates modal sizing/position when the modal is actually shown,
    //    which can clobber inline styles set before that point) ──
    dialog.$wrapper.addClass('cos-dialog');

    const apply_wide_layout = () => {
        dialog.$wrapper.find('.modal-dialog').css({
            'max-width': '1200px',
            'width': '95vw',
            'margin': '30px auto'
        });
        dialog.$wrapper.find('.modal-content').css('overflow', 'visible');
    };
    apply_wide_layout();
    dialog.$wrapper.on('shown.bs.modal', apply_wide_layout);

    // ── Row Click Selection (no native input at all — avoids inconsistent
    //    browser/theme rendering of radio/checkbox controls entirely) ──
    dialog.$wrapper.on('click', '.cos-row', function() {
        select_row(dialog, $(this).data('item-name'));
    });

    // ── Double-Click Quick Select ──
    dialog.$wrapper.on('dblclick', '.cos-row', function() {
        const item_name = $(this).data('item-name');
        const selected = matching_items.find(item => item.name === item_name);
        if (selected) {
            set_component_fields(frm, cdt, cdn, selected);
            dialog.hide();

            frappe.show_alert({
                message: __('Associated with Row #{0} — {1}', [
                    selected.idx,
                    frappe.utils.escape_html(selected.item_name || selected.item_code)
                ]),
                indicator: 'green'
            }, 4);
        }
    });

    // ── Keyboard Navigation (only among currently visible/filtered rows) ──
    dialog.$wrapper.on('keydown', function(e) {
        const $rows = dialog.$wrapper.find('.cos-row:visible');
        let index = $rows.index($rows.filter('.cos-selected'));

        if (e.key === 'ArrowDown') {
            e.preventDefault();
            index = Math.min(index + 1, $rows.length - 1);
            select_row(dialog, $rows.eq(index).data('item-name'));
            $rows.eq(index)[0]?.scrollIntoView({ block: 'nearest' });
        }
        else if (e.key === 'ArrowUp') {
            e.preventDefault();
            index = Math.max(index - 1, 0);
            select_row(dialog, $rows.eq(index).data('item-name'));
            $rows.eq(index)[0]?.scrollIntoView({ block: 'nearest' });
        }
        else if (e.key === 'Enter' && $rows.filter('.cos-selected').length) {
            e.preventDefault();
            dialog.get_primary_btn().trigger('click');
        }
    });

    // ── Row-number filter: isolates the matching row and auto-selects it ──
    dialog.fields_dict.row_filter.$input.on('input', function() {
        filter_by_row_number(dialog, $(this).val());
    });

    dialog.show();

    // Focus the filter box for fast keyboard-first use
    setTimeout(() => dialog.fields_dict.row_filter.$input.trigger('focus'), 150);
}

// ── Filter helper: shows only the row(s) matching the typed idx, and
//    auto-selects when exactly one row remains visible ──
function filter_by_row_number(dialog, value) {
    const $rows = dialog.$wrapper.find('.cos-row');
    const $empty_state = dialog.$wrapper.find('.cos-filter-empty');
    const query = String(value || '').trim();

    if (!query) {
        $rows.show();
        $empty_state.hide();
        return;
    }

    let visible_count = 0;
    let last_visible_name = null;

    $rows.each(function() {
        const $row = $(this);
        const idx = String($row.data('row-idx'));
        const is_match = idx === query;
        $row.toggle(is_match);
        if (is_match) {
            visible_count++;
            last_visible_name = $row.data('item-name');
        }
    });

    $empty_state.toggle(visible_count === 0);

    if (visible_count === 1 && last_visible_name) {
        select_row(dialog, last_visible_name);
    } else {
        // Ambiguous or no match yet — clear stale selection
        dialog.$wrapper.find('.cos-row').removeClass('cos-selected');
    }
}

// ── Selection helper: toggles the "cos-selected" state and the check indicator ──
function select_row(dialog, item_name) {
    dialog.$wrapper.find('.cos-row').removeClass('cos-selected');
    dialog.$wrapper.find(`.cos-row[data-item-name="${css_escape(item_name)}"]`)
        .addClass('cos-selected');
}

function css_escape(value) {
    return window.CSS && CSS.escape ? CSS.escape(value) : String(value).replace(/["\\]/g, '\\$&');
}

// ── Table Builder. Markup only — all CSS lives in the one-time
//    ensure_component_selection_styles() injection above, keyed by
//    "cos-" prefixed classes so nothing here can ever bleed into
//    Frappe's own grid, list view, or any other page chrome. ──
function build_selection_table(items) {
    if (!items || !items.length) {
        return `<div class="text-muted text-center" style="padding: 40px 20px;">
            <div style="font-size: 32px; margin-bottom: 12px;">📭</div>
            <div>${__('No matching rows found')}</div>
        </div>`;
    }

    const check_svg = `
        <svg viewBox="0 0 16 16" width="11" height="11" class="cos-check-mark">
            <path d="M2 8.5 L6 12.5 L14 3" fill="none" stroke="#fff" stroke-width="2.4"
                  stroke-linecap="round" stroke-linejoin="round"/>
        </svg>`;

    const rows = items.map(item => `
        <tr class="cos-row" data-item-name="${frappe.utils.escape_html(item.name)}" data-row-idx="${item.idx}" tabindex="0">
            <td style="width: 40px; text-align: center; vertical-align: middle;">
                <span class="cos-check">${check_svg}</span>
            </td>
            <td style="width: 56px; text-align: center; vertical-align: middle;">
                <span class="text-bold">${item.idx}</span>
            </td>
            <td style="vertical-align: middle; min-width: 220px; max-width: 300px; word-break: break-all;">
                <div class="text-bold" style="font-size: 13px;">${frappe.utils.escape_html(item.item_code)}</div>
            </td>
            <td style="vertical-align: middle; min-width: 200px; max-width: 320px;">
                ${item.item_name ? `<div class="text-bold" style="font-size: 12px; line-height: 1.5;">${frappe.utils.escape_html(item.item_name)}</div>` : '<div class="text-muted" style="font-size: 12px;">—</div>'}
            </td>
            <td style="width: 100px; text-align: right; vertical-align: middle; white-space: nowrap;">
                <span class="text-bold">${format_number(item.qty)}</span>
                <span class="text-muted" style="font-size: 12px;">${frappe.utils.escape_html(item.uom || 'Nos')}</span>
            </td>
            <td style="width: 110px; text-align: right; vertical-align: middle; white-space: nowrap;">
                <span class="text-bold">${format_currency(item.rate, item.currency)}</span>
            </td>
            <td style="width: 120px; text-align: right; vertical-align: middle; white-space: nowrap;">
                <span class="text-bold">${format_currency(item.amount, item.currency)}</span>
            </td>
        </tr>
    `).join('');

    return `
        <div class="cos-table-wrap">
            <table class="table table-hover">
                <thead>
                    <tr>
                        <th style="width: 40px;"></th>
                        <th style="width: 56px; text-align: center;">${__('Row')}</th>
                        <th style="min-width: 220px;">${__('Item Code')}</th>
                        <th style="min-width: 200px;">${__('Item Name')}</th>
                        <th style="width: 100px; text-align: right;">${__('Quantity')}</th>
                        <th style="width: 110px; text-align: right;">${__('Rate')}</th>
                        <th style="width: 120px; text-align: right;">${__('Amount')}</th>
                    </tr>
                </thead>
                <tbody>
                    ${rows}
                </tbody>
            </table>
            <div class="cos-filter-empty">${__('No row matches that number')}</div>
        </div>
        <div class="text-muted" style="margin-top: 8px; font-size: 12px; text-align: center;">
            ${__('Tip: Double-click a row to select instantly, use ↑↓ to navigate, or type a Row # above to jump straight to it.')}
        </div>
    `;
}

function set_component_fields(frm, cdt, cdn, item) {
    frappe.model.set_value(cdt, cdn, 'main_item_id', item.name);
    frappe.model.set_value(cdt, cdn, 'main_item', item.item_code);
}

function clear_component_fields(frm, cdt, cdn) {
    const row = locals[cdt][cdn];

    if (row.main_item_id) {
        frappe.model.set_value(cdt, cdn, 'main_item_id', '');
    }
    if (row.main_item) {
        frappe.model.set_value(cdt, cdn, 'main_item', '');
    }
}

function format_currency_value(value) {
    if (!value) return '-';
    return frappe.format(value, { fieldtype: 'Currency' });
}



// Cleanup when item is removed from grid
frappe.ui.form.on('Sales Order Item', {
     component_of: function(frm, cdt, cdn) {
        handle_component_of_change(frm, cdt, cdn);
    },
    items_remove: function(frm, cdt, cdn) {
        const removed_row = locals[cdt][cdn];

        // If removed row was a main item, clean up associated free items
        if (!removed_row.is_free_item) {
            frm.doc.items.forEach(item => {
                if (item.main_item_id === removed_row.name) {
                    frappe.model.set_value(item.doctype, item.name, 'component_of', '');
                    frappe.model.set_value(item.doctype, item.name, 'main_item_id', '');
                    frappe.model.set_value(item.doctype, item.name, 'main_item', '');
                }
            });
        }
    }
});

// ---------------------------------------------------------------------------
// Commercial tab: fixed label/value table (child doctype "Commercial").
// Label = read-only Select, Value = optional. Rows are auto-added and cannot be
// added or deleted by the user. Every row is a plain Data value, and every row
// is always shown. The old individual fields are left untouched.
// ---------------------------------------------------------------------------
const COMMERCIAL_LABELS = [
    "Price Basis", "Validity", "Transit Insurance", "TPI Agency Charges",
    "Legal Requirement", "Bank Charges", "Packing and Forwarding",
    "Painting Specification", "Drawing Approval-QAP", "API Monogram", "E-Way Bill",
    "MRB Documents Required", "Retention Percentage",
    "ABG Required", "ABG Percentage", "PBG Required", "PBG Percentage", "Mode of Dispatch", "Freight Charges", "Delivery",
    "Inspection", "Test Certificate", "Liquidate Damage", "Packing Type", "QSL No.",
    "Manufacturing Clearance", "CE Marking", "Repeat Order Ref."
];
// Payment Terms and Bank Guaranty stay as normal Sales Order fields, not in this table.
const COMMERCIAL_EXCLUDED = ["Payment Terms", "Bank Guaranty"];

function commercial_inject_style() {
    if (document.getElementById("commercial-grid-style")) return;
    const style = document.createElement("style");
    style.id = "commercial-grid-style";
    // visibility (not display) for the checkbox keeps the column widths, so labels are not clipped.
    style.textContent = `
        [data-fieldname="commercial"] .grid-footer,
        [data-fieldname="commercial"] .grid-add-row,
        [data-fieldname="commercial"] .grid-remove-rows,
        [data-fieldname="commercial"] .grid-remove-all-rows { display: none !important; }
        [data-fieldname="commercial"] .grid-row-check,
        [data-fieldname="commercial"] .grid-heading-row .row-check { visibility: hidden; pointer-events: none; }
    `;
    document.head.appendChild(style);
}

function commercial_sync_rows(frm) {
    if (frm.doc.docstatus !== 0) return false;
    let rows = (frm.doc.commercial || []).slice();
    let changed = false;

    // Remove rows of excluded labels (left over from earlier drafts).
    const stale = rows.filter((r) => COMMERCIAL_EXCLUDED.includes(r.label));
    if (stale.length) {
        stale.forEach((r) => { if (locals[r.doctype]) delete locals[r.doctype][r.name]; });
        rows = rows.filter((r) => !COMMERCIAL_EXCLUDED.includes(r.label));
        changed = true;
    }
    frm.doc.commercial = rows;

    // Add any missing rows.
    COMMERCIAL_LABELS.forEach((label) => {
        if (!(frm.doc.commercial || []).find((r) => r.label === label)) {
            frm.add_child("commercial", { label: label });
            changed = true;
        }
    });

    // Keep the order of COMMERCIAL_LABELS and renumber.
    const order = (r) => {
        const i = COMMERCIAL_LABELS.indexOf(r.label);
        return i === -1 ? 999 : i;
    };
    frm.doc.commercial = (frm.doc.commercial || []).slice().sort((a, b) => order(a) - order(b));
    frm.doc.commercial.forEach((r, i) => { r.idx = i + 1; });

    if (changed) {
        frm.refresh_field("commercial");
        if (!frm.is_new()) frm.dirty();
    }
    return changed;
}

// Hint shown next to a label in the grid only. The saved label stays the same,
// so reports, alerts and prints that look for the plain label keep working.
const COMMERCIAL_LABEL_HINTS = {
    "MRB Documents Required": "MRB Documents Required (Yes / No)",
    "Retention Percentage": "Retention Percentage (Number only)",
};

function commercial_set_label_hints() {
    const map = frappe.meta.docfield_map && frappe.meta.docfield_map["Commercial"];
    if (!map || !map.label || map.label.__hints_set) return;
    map.label.formatter = (value) => COMMERCIAL_LABEL_HINTS[value] || value;
    map.label.__hints_set = true;
}

function commercial_refresh_ui(frm) {
    commercial_set_label_hints();
    commercial_inject_style();
    const grid = frm.fields_dict.commercial && frm.fields_dict.commercial.grid;
    if (grid) {
        grid.cannot_add_rows = true;
        grid.cannot_delete_rows = true;
    }
    frm.set_df_property("commercial", "cannot_add_rows", 1);
    frm.set_df_property("commercial", "cannot_delete_rows", 1);
}

frappe.ui.form.on("Sales Order", {
    onload(frm) {
        commercial_sync_rows(frm);
    },
    refresh(frm) {
        commercial_sync_rows(frm);
        commercial_refresh_ui(frm);
        // The grid may finish rendering after refresh, so apply once more.
        setTimeout(() => commercial_refresh_ui(frm), 300);
    },
    validate(frm) {
        (frm.doc.commercial || []).forEach((row) => {
            if (row.label === "Retention Percentage") {
                const v = String(row.value || "").trim();
                if (v && (!/^\d+(\.\d+)?$/.test(v) || parseFloat(v) > 100)) {
                    frappe.throw(__("Retention Percentage must be a number between 0 and 100 without the % sign."));
                }
            }
        });
    }
});

frappe.ui.form.on("Commercial", {
    value(frm, cdt, cdn) {
        const row = locals[cdt][cdn];
        if (row && row.label === "MRB Documents Required") {
            // MRB Documents Required takes Yes or No only. Anything else is cleared.
            const v = String(row.value || "").trim().toLowerCase();
            if (v && v !== "yes" && v !== "no") {
                frappe.show_alert({ message: __("MRB Documents Required: enter only Yes or No."), indicator: "orange" });
                frappe.model.set_value(cdt, cdn, "value", "");
            } else if (v) {
                const norm = v === "yes" ? "Yes" : "No";
                if (row.value !== norm) frappe.model.set_value(cdt, cdn, "value", norm);
            }
        }
        if (row && ["ABG Required", "PBG Required"].includes(row.label)) {
            // Bank guarantee Required rows take Yes or No only.
            const v = String(row.value || "").trim().toLowerCase();
            if (v && v !== "yes" && v !== "no") {
                frappe.show_alert({ message: __("{0}: enter Yes or No.", [row.label]), indicator: "orange" });
                frappe.model.set_value(cdt, cdn, "value", "");
            } else if (v) {
                const norm = v === "yes" ? "Yes" : "No";
                if (row.value !== norm) frappe.model.set_value(cdt, cdn, "value", norm);
            }
        }
        if (row && ["ABG Percentage", "PBG Percentage"].includes(row.label)) {
            // Same rule as Retention Percentage: numbers only, no % sign.
            const raw = String(row.value || "");
            const cleaned = raw.replace(/[^0-9.]/g, "").replace(/^(\d*\.\d*)\..*$/, "$1");
            if (raw && cleaned !== raw.trim()) {
                frappe.show_alert({ message: __("{0}: enter only a number (no % sign).", [row.label]), indicator: "orange" });
                frappe.model.set_value(cdt, cdn, "value", cleaned);
            }
        }
        if (row && row.label === "Retention Percentage") {
            // Same rule as the old Retention Percentage field: numbers only, no % sign.
            const raw = String(row.value || "");
            if (raw) {
                const cleaned = raw.replace(/[^0-9.]/g, "").replace(/^(\d*\.\d*)\..*$/, "$1");
                if (cleaned !== raw.trim()) {
                    frappe.show_alert({ message: __("Retention Percentage: enter only a number (no % sign)."), indicator: "orange" });
                    frappe.model.set_value(cdt, cdn, "value", cleaned);
                }
            }
        }
    }
});

// Bank Guarantee tables: rows are created by the system from the ABG / PBG commercial terms.
frappe.ui.form.on("Sales Order", {
    refresh(frm) {
        ["bank_guarantee", "bg_status_history"].forEach((fn) => {
            const grid = frm.fields_dict[fn] && frm.fields_dict[fn].grid;
            if (grid) { grid.cannot_add_rows = true; grid.cannot_delete_rows = true; }
        });
    }
});

// Finance updates the Bank Guarantee through a button, because Finance has no write permission on Sales Order.
frappe.ui.form.on("Sales Order", {
    refresh(frm) {
        const grid = frm.fields_dict.bank_guarantee && frm.fields_dict.bank_guarantee.grid;
        if (grid) {
            grid.update_docfield_property("bg_status", "read_only", 1);
            grid.update_docfield_property("bg_valid_till", "read_only", 1);
        }
        const rows = frm.doc.bank_guarantee || [];
        const is_finance = ["Accounts User", "Accounts Manager", "System Manager"].some((r) => frappe.user.has_role(r));
        if (frm.doc.docstatus !== 1 || !rows.length || !is_finance) return;
        frm.add_custom_button(__("Update Bank Guarantee"), () => {
            const by_type = {};
            rows.forEach((r) => { by_type[r.bg_type] = r; });
            const fill = (d) => {
                const r = by_type[d.get_value("bg_type")];
                if (!r) return;
                d.set_value("bg_status", r.below_threshold ? "" : (r.bg_status || "Form Pending"));
                d.set_value("bg_valid_till", r.bg_valid_till || "");
                d.set_value("payment_received", r.payment_received ? 1 : 0);
                d.set_value("below", r.below_threshold ? 1 : 0);
            };
            const d = new frappe.ui.Dialog({
                title: __("Update Bank Guarantee"),
                fields: [
                    { fieldname: "bg_type", label: __("BG Type"), fieldtype: "Select", options: Object.keys(by_type).join("\n"),
                      default: rows[0].bg_type, reqd: 1, change() { fill(d); } },
                    { fieldname: "below", fieldtype: "Check", hidden: 1 },
                    { fieldname: "below_note", fieldtype: "HTML", depends_on: "eval:doc.below",
                      options: "<p class='text-muted'>" + __("BG amount is below 25,000. The BG process is not carried out; only Payment Received can be updated.") + "</p>" },
                    { fieldname: "bg_status", label: __("BG Status"), fieldtype: "Select", options: "\nForm Pending\nForm Send\nBG Approved", depends_on: "eval:!doc.below" },
                    { fieldname: "bg_valid_till", label: __("BG Valid Till"), fieldtype: "Date", depends_on: "eval:!doc.below" },
                    { fieldname: "payment_received", label: __("Payment Received"), fieldtype: "Check" },
                ],
                primary_action_label: __("Update"),
                primary_action(values) {
                    const args = { sales_order: frm.doc.name, bg_type: values.bg_type, payment_received: values.payment_received ? 1 : 0 };
                    if (!values.below) {
                        if (!values.bg_status) { frappe.msgprint(__("Select BG Status.")); return; }
                        Object.assign(args, { bg_status: values.bg_status, bg_valid_till: values.bg_valid_till });
                    }
                    frappe.call({
                        method: "generate_item.utils.bank_guarantee.update_bank_guarantee", args, freeze: true,
                        callback() { d.hide(); frm.reload_doc(); },
                    });
                },
            });
            d.show();
            fill(d);
        }, __("Bank Guarantee"));
    }
});

// Manufacturing clearance: fixed GAD and QAP rows, added on a draft, cannot be added or deleted.
frappe.ui.form.on("Sales Order", {
    onload(frm) { clearance_sync_rows(frm); },
    refresh(frm) {
        clearance_sync_rows(frm);
        const grid = frm.fields_dict.doc_clearance && frm.fields_dict.doc_clearance.grid;
        if (grid) { grid.cannot_add_rows = true; grid.cannot_delete_rows = true; }
    }
});
function clearance_sync_rows(frm) {
    if (frm.doc.docstatus !== 0) return;
    let changed = false;
    ["GAD", "QAP"].forEach((t) => {
        if (!(frm.doc.doc_clearance || []).find((r) => r.doc_type === t)) {
            frm.add_child("doc_clearance", { doc_type: t, approval_required: "No" });
            changed = true;
        }
    });
    if (changed) { frm.refresh_field("doc_clearance"); if (!frm.is_new()) frm.dirty(); }
}

// Follow-up contacts after approval: the workflow keeps an approved order read-only for Sales,
// so Sales updates the contacts through this button.
frappe.ui.form.on("Sales Order", {
    refresh(frm) {
        const is_sales = ["Sales User", "Sales Manager", "System Manager"].some((r) => frappe.user.has_role(r));
        if (frm.doc.docstatus !== 1 || !is_sales) return;
        frm.add_custom_button(__("Update Follow-up Contacts"), () => {
            const d = new frappe.ui.Dialog({
                title: __("Update Follow-up Contacts"),
                size: "extra-large",
                fields: [{
                    fieldname: "contacts", fieldtype: "Table", label: __("Follow-up Responsible Persons"),
                    cannot_add_rows: false, in_place_edit: true,
                    data: (frm.doc.follow_up_contacts || []).map((r) => ({
                        transaction_type: r.transaction_type, person_name: r.person_name,
                        contact_no: r.contact_no, email_address: r.email_address,
                    })),
                    fields: [
                        { fieldname: "transaction_type", label: __("Transaction Type"), fieldtype: "Select", in_list_view: 1, reqd: 1,
                          options: "\nPBG / ABG\nDrawing Approval\nQAP Approval\nMRB Document\nPayment" },
                        { fieldname: "person_name", label: __("Person Name"), fieldtype: "Data", in_list_view: 1, reqd: 1 },
                        { fieldname: "contact_no", label: __("Contact No"), fieldtype: "Data", in_list_view: 1 },
                        { fieldname: "email_address", label: __("Email Address"), fieldtype: "Data", options: "Email", in_list_view: 1 },
                    ],
                }],
                primary_action_label: __("Update"),
                primary_action(values) {
                    frappe.call({
                        method: "generate_item.utils.follow_up_contacts.update_follow_up_contacts",
                        args: { sales_order: frm.doc.name, contacts: values.contacts || [] }, freeze: true,
                        callback() { d.hide(); frm.reload_doc(); frappe.show_alert({ message: __("Follow-up contacts updated"), indicator: "green" }); },
                    });
                },
            });
            d.show();
        });
    }
});


// Free item lines never take a price: whatever the price list or a pricing rule fetches is cleared,
// so the row keeps rate 0 and does not add to the order total.
function zero_free_item_price(frm, cdt, cdn) {
    const row = locals[cdt][cdn];
    if (!row || !row.is_free_item) return;
    ["price_list_rate", "rate", "discount_percentage", "discount_amount"].forEach((f) => {
        if (flt(row[f])) frappe.model.set_value(cdt, cdn, f, 0);
    });
}

frappe.ui.form.on("Sales Order Item", {
    is_free_item: zero_free_item_price,
    item_code(frm, cdt, cdn) { setTimeout(() => zero_free_item_price(frm, cdt, cdn), 800); },
    price_list_rate: zero_free_item_price,
    rate: zero_free_item_price,
});
