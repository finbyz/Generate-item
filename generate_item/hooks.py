app_name = "generate_item"
app_title = "Generate Item"
app_publisher = "Finbyz"
app_description = "Item"
app_email = "info@finbyz.tech"
app_license = "mit"


# Apps
# ------------------

# required_apps = []

# Each item in the list will be shown as an app in the apps page
# add_to_apps_screen = [
# 	{
# 		"name": "generate_item",
# 		"logo": "/assets/generate_item/logo.png",
# 		"title": "Generate Item",
# 		"route": "/generate_item",
# 		"has_permission": "generate_item.api.permission.has_app_permission"
# 	}
# ]

# Includes in <head>
# ------------------

# Export/import fixtures for this app
# fixtures = [
#     {"doctype": "Custom Field", "filters": [["module", "=", "Generate Item"]]},
#     {"doctype": "Property Setter", "filters": [["module", "=", "Generate Item"]]},
# ]

app_include_js = [
    "/assets/generate_item/js/report_export.js?v=6.2",
    "/assets/generate_item/js/login_redirect.js?v=1.4",
    "/assets/generate_item/js/hide_title.js",
    "/assets/generate_item/js/hide_grid_upload.js?v=1.2",
]
# --- Login Redirect feature --------------------------------------------------

# Adds login_redirect_enabled / login_redirect_route to frappe.boot for the
# current user (see overrides/boot.py). Runs on every boot request.

boot_session = "generate_item.overrides.boot.boot_session"




# include js, css files in header of desk.html
# app_include_css = "/assets/generate_item/css/generate_item.css"
# app_include_js = "/assets/generate_item/js/generate_item.js"

# include js, css files in header of web template
# web_include_css = "/assets/generate_item/css/generate_item.css"
# web_include_js = "/assets/generate_item/js/generate_item.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "generate_item/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
doctype_js = {"Item" : "public/js/item.js",
              "Sales Order" : "public/js/sales_order.js",
              "BOM" : "public/js/bom.js",
              "BOM Creator" : "public/js/bom_creator.js",
              "Material Request" : ["public/js/material_request.js","public/js/scenario_workflow.js"],
              "Purchase Receipt" : "public/js/purchase_receipt.js",
              "Payment Entry" : "public/js/payment_entry_branch_series.js",
              "Production Plan" : "public/js/production_plan.js",
              "Purchase Order" : ["public/js/purchase_order.js","public/js/purchase_order_pattern_set.js"],
              "Purchase Invoice" : "public/js/purchase_invoice.js",
              "Stock Entry" : ["public/js/stock_entry.js","public/js/scenario_workflow.js","public/js/stock_entry_warehouse_filter.js","public/js/stock_entry_branch_series.js"],
              "Subcontracting Order" : "public/js/subcontracting_order.js",
              "Delivery Note" : ["public/js/delivery_note.js","public/js/delivery_note_internal_transfer.js"],
              "Sales Invoice" : "public/js/sales_invoice.js",
              "Quality Inspection" : "public/js/quality_inspection.js",
              "Work Order" : "public/js/work_order.js",
              "Customer" : "public/js/customer_supplier_workflow.js",
              "Supplier" : "public/js/customer_supplier_workflow.js",
              "Issue": "public/js/issue.js",
              "Employee":"public/js/employee.js",
              "User": "public/js/user.js",
              "Serial No": "public/js/serial_no.js"
    
              }

doctype_list_js = {
    "Item Generator" : "public/js/item_generator_list.js",
    "Work Order" : "public/js/work_order_list.js",
    "Item" : "public/js/item_list.js",
}



# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "generate_item/public/icons.svg"

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
# 	"methods": "generate_item.utils.jinja_methods",
# 	"filters": "generate_item.utils.jinja_filters"
# }

# Installation
# ------------

# before_install = "generate_item.install.before_install"
# after_install = "generate_item.install.after_install"
after_migrate = [
    "generate_item.mould_set_management.setup.setup_mould_set_management",
    "generate_item.customer_complaint.setup.setup_customer_complaint",
]


# Uninstallation
# ------------

# before_uninstall = "generate_item.uninstall.before_uninstall"
# after_uninstall = "generate_item.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "generate_item.utils.before_app_install"
# after_app_install = "generate_item.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "generate_item.utils.before_app_uninstall"
# after_app_uninstall = "generate_item.utils.after_app_uninstall"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "generate_item.notifications.get_notification_config"

# Permissions
# -----------
# Permissions evaluated in scripted ways

# permission_query_conditions = {
# 	"Event": "frappe.desk.doctype.event.event.get_permission_query_conditions",
# }
#
# has_permission = {
# 	"Event": "frappe.desk.doctype.event.event.has_permission",
# }

# DocType Class
# ---------------
# Override standard doctype classes

# override_doctype_class = {
# 	"ToDo": "custom_app.overrides.CustomToDo"
# }
extend_doctype_class = {
    "File": "generate_item.sop_store.file.SOPFileDownload",
}

override_doctype_class = {
    "Item": "generate_item.overrides.custom_item.CustomItem",
    "BOM": "generate_item.overrides.custombom.CustomBOM",
    "BOM Creator": "generate_item.overrides.custom_bom_creator.BOMCreator",
    "Production Plan": "generate_item.overrides.production_plan.ProductionPlan",
    "Work Order": "generate_item.overrides.customWorkorder.WorkOrder",
    "Sales Order": "generate_item.overrides.custom_sales_order.CustomSalesOrder",
    "Purchase Order": "generate_item.overrides.purchase_order.CustomPurchaseOrder",
    "Purchase Receipt": "generate_item.overrides.purchase_receipt.CustomPurchaseReceipt",
}

# Document Events
# ---------------
# Hook on document methods and events

doc_events = {
    "Item": {
        "on_update": "generate_item.mould_set_management.engineering_change.on_item_update",
    },
    "Issue": {
        "validate": "generate_item.customer_complaint.issue.validate_issue",
        "before_save": "generate_item.customer_complaint.issue.before_save_issue",
    },
    "Purchase Order": {
        "before_insert": "generate_item.utils.purchase_order.before_insert",
        "validate": ["generate_item.utils.purchase_order.validate", "generate_item.utils.po_approval.validate"],
        "before_save": "generate_item.utils.purchase_order.before_save",
        "on_submit": [
            "generate_item.utils.purchase_order.on_submit",
            # PT 08-Dec-2026: draft Pattern Set Transfer when the pattern set is not at the PO supplier
            "generate_item.mould_set_management.po_pattern_set_transfer.create_pending_transfers_for_po",
        ],
        "on_cancel": "generate_item.utils.purchase_order.on_cancel"
    },
    # "Address":{
    #     "validate":"generate_item.utils.address.validate",
    # },

    "Supplier Scorecard Period": {
        "before_validate": ["generate_item.utils.supplier_scorecard.import_file"],
    },
    
    "Purchase Receipt": {
        "before_save": "generate_item.utils.purchase_receipt.before_save",
        "before_submit": [
            # Pattern usage counter disabled (24-Dec-2026): no Pattern Sets on live yet, it blocked GRN submit
            # "generate_item.mould_set_management.pattern_usage.before_submit",
            "generate_item.utils.pattern_serial.create_pattern_serials",
        ],
        "validate": [
            "generate_item.utils.purchase_receipt.validate",
            "generate_item.mould_set_management.stock_guards.validate_serial_movement_in_generic_stock_doc",
        ],
        "on_submit": [
            "generate_item.utils.purchase_receipt.update_received_qty_stock_uom",
            # "generate_item.mould_set_management.pattern_usage.on_submit",
        ],
        "on_cancel": [
            "generate_item.utils.purchase_receipt.update_received_qty_stock_uom",
            # "generate_item.mould_set_management.pattern_usage.on_cancel",
        ],
 
    },  
    "Stock Entry": {
        "before_insert": "generate_item.utils.stock_entry.before_insert",
        "validate": "generate_item.mould_set_management.stock_guards.validate_stock_entry",
        "on_submit":"generate_item.utils.stock_entry.on_submit",

        "onload": "generate_item.utils.scenario_workflow.set_submit_control_onload",
       
        "before_submit": "generate_item.utils.scenario_workflow.validate_stock_entry_submit",
   
        "before_cancel": [
            "generate_item.generate_item.doctype.serial_number.serial_number.before_cancel_stock_entry",
            "generate_item.mould_set_management.stock_guards.validate_stock_entry_cancel",
        ],
        "on_trash": "generate_item.mould_set_management.stock_guards.validate_stock_entry_delete",
    },
    "Sales Order": {
        "before_save": "generate_item.utils.sales_order.before_save",
        "after_insert": "generate_item.utils.crm_notes.on_sales_order_insert",
        "validate": "generate_item.utils.sales_order.validate",
        "before_validate": ["generate_item.utils.sales_order.before_validate", "generate_item.utils.sales_order.zero_free_item_rates"],
        "on_submit": ["generate_item.generate_item.doctype.crm_notes.crm_notes.submit_draft_crm_notes", "generate_item.utils.bank_guarantee_alerts.on_submit_notify"],
        # "on_cancel": "generate_item.generate_item.doctype.serial_number.serial_number.on_cancel_sales_order",
         "on_cancel": [
        "generate_item.generate_item.doctype.serial_number.serial_number.on_cancel_sales_order",
        "generate_item.generate_item.doctype.valve_spare_serial.valve_spare_serial.cancel_valve_spare_serials_for_so",
    ],
        "before_cancel": "generate_item.generate_item.doctype.serial_number.serial_number.before_cancel_sales_order",
         "on_update_after_submit": "generate_item.generate_item.doctype.serial_number.serial_number.on_update_sales_order",
        "before_update_after_submit": "generate_item.utils.sales_order.before_update_after_submit",
    },
        #     "before_save": "generate_item.utils.sales_order.before_save",
        # "validate": "generate_item.utils.sales_order.validate",
        # "before_validate":"generate_item.utils.sales_order.before_validate",
        # "on_update":"generate_item.generate_item.doctype.workflow_email_send.workflow_email_send.send_email_on_workflow_change" 
    "Subcontracting Order": {
        "before_insert": "generate_item.utils.subcontracting_order.before_insert",
        "before_validate":"generate_item.utils.subcontracting_order.before_validate",
        "validate": "generate_item.utils.subcontracting_order.validate",
        "before_save": "generate_item.utils.subcontracting_order.before_save",
        "after_save": "generate_item.utils.subcontracting_order.after_save"
    },
    "Material Request":{
       "before_insert":"generate_item.utils.material_request.before_insert",
  "onload": "generate_item.utils.scenario_workflow.set_submit_control_onload",
            "before_submit": "generate_item.utils.scenario_workflow.validate_material_request_submit",
        "validate":"generate_item.utils.material_request.validate",
        "on_submit":"generate_item.utils.material_request.on_submit",
    },
    "Sales Invoice": {
        "before_insert": "generate_item.utils.sales_invoice.before_insert",
        "after_insert": "generate_item.utils.sales_invoice.after_insert",
        "validate": [
            "generate_item.utils.sales_invoice.validate",
            "generate_item.mould_set_management.stock_guards.validate_serial_movement_in_generic_stock_doc",
        ],
        "on_submit": "generate_item.utils.sales_invoice.on_submit_update_warranty"
    
    },
    "Production Plan":{
        "before_save": "generate_item.utils.production_plan.before_save",
        "on_submit": "generate_item.utils.production_plan.on_submit"
    },
    "Work Order":{
        "before_save":"generate_item.utils.work_order.before_save",
        "before_insert": "generate_item.utils.work_order.before_insert",
        "on_trash": "generate_item.utils.work_order.remove_modification_task_link"
    },
    "Delivery Note": {
        "before_validate": "generate_item.utils.internal_transfer.set_target_warehouse",
        "after_insert": "generate_item.utils.delivery_note.after_insert",
        "validate": [
            "generate_item.utils.delivery_note.validate",
            "generate_item.mould_set_management.stock_guards.validate_serial_movement_in_generic_stock_doc",
        ],
        "before_save":"generate_item.utils.delivery_note.before_save",
        "before_submit":"generate_item.utils.delivery_note.handle_free_issue_item",
        "on_submit": "generate_item.utils.internal_transfer.create_internal_purchase_receipt",
    },
    "Purchase Invoice": {
        "validate": [
            "generate_item.utils.purchase_invoice.validate",
            "generate_item.mould_set_management.stock_guards.validate_serial_movement_in_generic_stock_doc",
        ],
    },
     "BOM":{
        "before_validate": "generate_item.utils.bom.before_validate",
        "before_insert": "generate_item.utils.bom.before_insert",
        "before_save": "generate_item.utils.bom.before_save",
        "before_cancel": "generate_item.utils.bom.ignore_bom_modification_request_links",
        "on_cancel": "generate_item.utils.bom.clear_custom_fields_on_cancel",
        "on_submit": [
            "generate_item.utils.bom.on_submit",
            "generate_item.utils.bom_tat.on_bom_submit",
        ],
        "on_trash" : "generate_item.utils.bom.on_trash"
    },
    "Order Modification Request": {
        "validate": "generate_item.utils.omr_progress_validation.validate_revise_item_progress",
        "on_submit": "generate_item.utils.bom_tat.on_omr_submit",
    },
    "Bom Modification Request": {
        "on_submit": "generate_item.utils.bom_tat.on_bmr_submit",
    },
    "BOM Creator": {
        "validate": "generate_item.utils.bom_creator.validate"
    },
    "Quality Inspection": {
        "on_submit":"generate_item.utils.quality_inspection.on_submit",
        "before_save": "generate_item.utils.quality_inspection.before_save",
        "validate":"generate_item.utils.quality_inspection.validate_heat_no_qty"
    },
    "Subcontracting Receipt": {
        "before_save": "generate_item.utils.subcontracting_receipt.before_save",
        "after_save": "generate_item.utils.subcontracting_receipt.after_save",
        "validate": [
            "generate_item.utils.subcontracting_receipt.validate",
            "generate_item.mould_set_management.stock_guards.validate_serial_movement_in_generic_stock_doc",
        ],
    },
    "Stock Reconciliation": {
        "validate": "generate_item.mould_set_management.stock_guards.validate_serial_movement_in_generic_stock_doc",
    },
    "Serial No": {
        "validate": "generate_item.mould_set_management.stock_guards.validate_serial_no_change",
        "on_trash": "generate_item.mould_set_management.stock_guards.validate_serial_no_delete",
    },
    "Customer": {
        "validate": [
            "generate_item.utils.customer.validate",
            # "generate_item.utils.customer_supplier_workflow.validate_customer",
        ],
        # "onload": "generate_item.utils.customer_supplier_workflow.set_cs_onload",
    },
    "Supplier": {
        "validate": [
            "generate_item.utils.customer.supplier_validate",
            "generate_item.utils.customer_supplier_workflow.validate_supplier",
        ],
        "onload": "generate_item.utils.customer_supplier_workflow.set_cs_onload",
    },
    
    "Batch": {
        "after_insert": "generate_item.generate_item.doctype.valve_spare_serial.valve_spare_serial.after_insert_batch",
        # "before_validate": "generate_item.utils.serial_no.update_warranty_expiry_date",
        "before_save": [
            "generate_item.utils.batch.before_save",
            # "generate_item.utils.serial_no.update_warranty_period",
        ],
    },
    "User Permission": {
        "on_update": "generate_item.generate_item.page.purchase_user.purchase_user.clear_user_hierarchy_cache",
        "on_trash": "generate_item.generate_item.page.purchase_user.purchase_user.clear_user_hierarchy_cache",
    },
    "User": {
        "on_update": "generate_item.generate_item.page.purchase_user.purchase_user.clear_user_hierarchy_cache",
    },
}
# 	"*": {
# 		"on_update": "method",
# 		"on_cancel": "method",
# 		"on_trash": "method"
# 	}
# }

# Scheduled Tasks
# ---------------

scheduler_events = {
	# "all": [
	# 	"generate_item.tasks.all"
	# ],
	"daily": [
		"generate_item.scheduler_events.daily_material_request_update.update_material_request_with_production_plan",
        "generate_item.scheduler_events.auto_linking_pp_with_mr.auto_link_production_plan",
		"generate_item.utils.bank_guarantee_alerts.run_daily",
		"generate_item.utils.so_approval_delay_alerts.run_daily",
		"generate_item.utils.report_email_scheduler.execute_weekly_report_email_scheduler",
		"generate_item.sop_store.cleanup.delete_abandoned_uploads",
	],
	"hourly": [
		"generate_item.utils.bom_tat.reconcile",
	],
	"weekly": [
		"generate_item.scheduler_events.advance_mr_without_batch_weekly.process_advance_mr_without_batch",
		# "generate_item.utils.report_email_scheduler.execute_weekly_report_email_scheduler"
	],
	

    "monthly": [
        "generate_item.scheduler_events.send_monthly_dashboard_email.send_monthly_dashboard_email"
    ],


    "daily_long": [
        "generate_item.generate_item.doctype.serial_number.serial_number.process_sales_orders_for_serial_creation"
    ],

    "cron": {
        "0 */4 * * *": [
            "generate_item.utils.currency_exchange.sync_exchange_rates"
        ],
         "*/5 * * * *": [
            "generate_item.utils.repot_email_schedule.process_scheduled_reports"
        ],
        # Pending Pattern Set Transfer email: own scheduler, every morning at 9:00. The function sends
        # to each branch group only when 3 days passed since that group's last email.
        "0 9 * * *": [
            "generate_item.mould_set_management.report.pending_pattern_set_transfer.pending_pattern_set_transfer.scheduled_email"
        ]
    }

    #  "cron": {
    #     "*/5 * * * *": [
    #         "generate_item.generate_item.doctype.serial_number.serial_number.process_sales_orders_for_serial_creation"
    #     ]
    # }
}

# Testing
# -------

# before_tests = "generate_item.install.before_tests"

# Overriding Methods
# ------------------------------
override_whitelisted_methods = {
    # Include Draft Purchase Orders in pending qty calculation when creating PO from MR
    "erpnext.stock.doctype.material_request.material_request.make_purchase_order": "generate_item.utils.material_request.make_purchase_order",
    # Map custom_batch_no from Purchase Order Item to Purchase Receipt Item.batch_no
    "erpnext.buying.doctype.purchase_order.purchase_order.make_purchase_receipt": "generate_item.utils.purchase_receipt.make_purchase_receipt",
    # Ensure Delivery Note mapping uses remaining qty excluding Draft DNs
    "erpnext.selling.doctype.sales_order.sales_order.make_delivery_note": "generate_item.utils.delivery_note.make_delivery_note",
    # Ensure Sales Invoice mapping from Delivery Note excludes Draft SI qty
    "erpnext.stock.doctype.delivery_note.delivery_note.make_sales_invoice": "generate_item.utils.sales_invoice.make_sales_invoice",
    # "erpnext.stock.get_item_details.get_item_details": "generate_item.utils.purchase_order.get_item_details",
    # Ensure Production Plan Get Items for MR returns BOM and drawing
    "erpnext.manufacturing.doctype.production_plan.production_plan.get_items_for_material_requests": "generate_item.overrides.production_plan.get_items_for_material_requests_patched",
    "erpnext.controllers.accounts_controller.update_child_qty_rate": "generate_item.overrides.accounts_controller.update_child_qty_rate",
    "erpnext.controllers.stock_controller.make_quality_inspections": "generate_item.utils.purchase_receipt.make_quality_inspections",
    "erpnext.buying.doctype.purchase_order.purchase_order.make_subcontracting_order":"generate_item.utils.purchase_order.custom_make_subcontracting_order",
    "erpnext.subcontracting.doctype.subcontracting_order.subcontracting_order.make_subcontracting_receipt":"generate_item.utils.subcontracting_order.custom_make_subcontracting_receipt",
    "erpnext.controllers.subcontracting_controller.make_rm_stock_entry":"generate_item.utils.subcontracting_order.custom_make_rm_stock_entry",
    # Carry Branch from Work Order to the Stock Entry it creates
    "erpnext.manufacturing.doctype.work_order.work_order.make_stock_entry": "generate_item.utils.stock_entry.make_stock_entry_from_work_order",
}

permission_query_conditions = {
    "Modification Task":
"generate_item.generate_item.modification_task_utils.modification_task_permission.get_permission_query_conditions"

}

has_permission = {
    "Modification Task":
"generate_item.generate_item.modification_task_utils.modification_task_permission.has_permission",
    "File": "generate_item.sop_store.file_permission.has_permission",
}

#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "generate_item.task.get_dashboard_data"
# }


# from erpnext.stock.report.stock_balance import stock_balance
# from generate_item.override_report.stock_balance import custom_execute as custom_stock_balance_execute

# stock_balance.execute = custom_stock_balance_execute

# #endregion

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]
# Pattern Set Transfer is never cancelled together with a linked document (for example its Purchase Order):
# the two are independent transactions (PT 08-Dec-2026).
auto_cancel_exempted_doctypes = ["Pattern Set Transfer"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
# before_request = ["generate_item.utils.before_request"]
# after_request = ["generate_item.utils.after_request"]

# Job Events
# ----------
# before_job = ["generate_item.utils.before_job"]
# after_job = ["generate_item.utils.after_job"]

# User Data Protection
# --------------------
queries = {
    "Delivery Note.sales_order": "generate_item.utils.delivery_note.get_dispatchable_sales_orders",
}
# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

fixtures = [
    # {
    #     "doctype": "Custom Field",
    #     "filters": [
    #         ["dt", "=", "Work Order"],
    #         ["fieldname", "in", ["wo_remarks", "format", "additional_info"]]
    #     ]
    # }
    {
        "dt": "Custom Field",
        "filters": [
            ["module", "in", ["Generate Item", "Mould Set Management"]]
        ]
    },
    {
        "dt": "Property Setter",
        "filters": [
            ["module", "in", ["Generate Item", "Mould Set Management"]]
        ]
    },
    {
        "dt": "Role",
        "filters": [
            ["name", "in", ["Pattern Master", "Stores User", "Stores Manager"]]
        ]
    },
    {
        "dt": "Workflow",
        "filters": [
            ["name", "in", [
                "PO Modification Request",
                "BOM Modification"
            ]]
        ]
    },
    {
        "dt": "Custom HTML Block",
        "filters": [["name", "in", ["Pattern Set Overview"]]]
    }

]


 

fields_for_group_similar_items = [
    "stock_qty"  
]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"generate_item.auth.validate"
# ]

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }