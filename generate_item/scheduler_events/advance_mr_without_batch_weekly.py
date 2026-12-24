# Weekly Scheduled Script for Advance MR without Batch Report

import frappe


# ------------------------------------------------------------------
# Recipients are NOT hard-coded. They come from Report Email Master
# (Desk > Generate Item > Report Email Master):
#   - the Master whose Source is Dashboard and Page Name is
#     "pending-advance-mate" (document name "Dashboard-pending-advance-mate"),
#   - and the Group records listed in that Master's Email Group table.
#     Each Group's Receipts are the To users and its CC table the CC users.
# Add or remove users in the Group records; no code change or deploy needed.
# ------------------------------------------------------------------
MASTER_SOURCE_TYPE = "Dashboard"
MASTER_SOURCE_NAME = "pending-advance-mate"
NO_RECIPIENTS_TITLE = "Advance MR Weekly Report: no recipients"


def get_recipients():
    """Resolve To and CC from the Report Email Master for this report.

    Returns {"to": [...], "cc": [...], "reason": <text when "to" is empty>}.
    Disabled users and users without an email are skipped, an address that is
    in both To and CC stays in To only (rules of Report Email Master).
    """
    from generate_item.utils.report_email_scheduler import get_report_email_master_config
    from generate_item.generate_item.doctype.report_email_master.report_email_master import (
        get_resolved_recipients,
    )

    master = get_report_email_master_config(MASTER_SOURCE_TYPE, MASTER_SOURCE_NAME)
    if not master:
        return {
            "to": [],
            "cc": [],
            "reason": (
                f"No Report Email Master found with Source '{MASTER_SOURCE_TYPE}' and "
                f"Page Name '{MASTER_SOURCE_NAME}'. Create it under Generate Item > "
                f"Report Email Master (type Master) and add at least one Group."
            ),
        }

    res = get_resolved_recipients(master.name)
    to_list = res.get("to") or []
    cc_list = res.get("cc") or []
    reason = ""
    if not to_list:
        reason = (
            f"Report Email Master '{master.name}' has no valid To recipient. Check that its "
            f"Group records have enabled users with an email address in Receipts."
        )
    return {"to": to_list, "cc": cc_list, "reason": reason}


def process_advance_mr_without_batch():
    """
    Weekly scheduled job to find Advance MRs with items missing batch numbers
    and send ONE consolidated email to the To and CC users of the Report Email
    Master for the 'pending-advance-mate' dashboard.
    """

    # Get all Advance MRs that are not cancelled
    advance_mrs = frappe.get_all(
        "Material Request",
        filters={
            "advance_mr": 1,
            "docstatus": ["!=", 2],  # Not cancelled
            "status": ["!=", "Stopped"]
        },
        fields=["name", "owner", "creation", "transaction_date"]
    )

    all_items_without_batch = []
    total_mrs_processed = 0

    # Process each MR
    for mr in advance_mrs:
        items_without_batch = frappe.get_all(
            "Material Request Item",
            filters={
                "parent": mr.name,
                "custom_batch_no": ["in", ["", None]]
            },
            fields=["item_code", "item_name", "parent", "qty"]
        )

        if not items_without_batch:
            continue

        for item in items_without_batch:
            all_items_without_batch.append({
                "mr_name": mr.name,
                "transaction_date": mr.transaction_date,
                "item_code": item.item_code,
                "item_name": item.item_name,
                "qty": item.qty,
            })

        total_mrs_processed += 1

    if not all_items_without_batch:
        frappe.logger().info(
            "No Advance MR items without batch numbers found. No email sent."
        )
        return

    rec = get_recipients()
    to_list = rec["to"]
    cc_list = rec["cc"]

    if not to_list:
        # Visible failure: an Error Log entry, not only a line in the log file.
        frappe.log_error(
            title=NO_RECIPIENTS_TITLE,
            message=(
                f"{rec['reason']}\n\n"
                f"{len(all_items_without_batch)} items without batch from "
                f"{total_mrs_processed} Material Requests were found, "
                f"but the weekly email was not sent."
            ),
        )
        return

    try:
        send_notification_email(
            recipients=to_list,
            items_data=all_items_without_batch,
            cc=cc_list,
        )

        frappe.logger().info(
            f"Consolidated email sent to {', '.join(to_list)} "
            f"(CC: {', '.join(cc_list) or 'none'}) "
            f"({len(all_items_without_batch)} items from {total_mrs_processed} MRs)"
        )
    except Exception as e:

        frappe.log_error(
            message=f"Failed to send email to {', '.join(to_list)}: {str(e)}",
            title="Advance MR Weekly Report Error"
        )


def send_notification_email(recipients, items_data, cc=None):
    """
    Send ONE formatted consolidated email with a table of items missing batch numbers.
    Columns: Sr No, Material Request Name, Transaction Date, Item Code, Qty

    recipients: list of To email addresses (from Report Email Master).
    cc: list of CC email addresses (from Report Email Master), optional.
    """

    # Build table rows
    table_rows = ""
    for idx, item in enumerate(items_data, start=1):
        row_style = (
            'style="background-color: #ffffff;"'
            if idx % 2 == 0
            else 'style="background-color: #f9f9f9;"'
        )
        table_rows += f"""
        <tr {row_style}>
            <td style="padding: 8px; border: 1px solid #ddd; text-align: center;">{idx}</td>
            <td style="padding: 8px; border: 1px solid #ddd;">{item['mr_name']}</td>
            <td style="padding: 8px; border: 1px solid #ddd; text-align: center;">{item['transaction_date']}</td>
            <td style="padding: 8px; border: 1px solid #ddd; font-family: monospace;">{item['item_code']}</td>
            <td style="padding: 8px; border: 1px solid #ddd; text-align: center;">{item['qty']}</td>
        </tr>"""

    total_items = len(items_data)
    unique_mrs = len(set(item['mr_name'] for item in items_data))

    html_content = f"""
    <!DOCTYPE html>
    <html>
    <head>
        <meta charset="UTF-8">
        <style>
            body {{ font-family: 'Segoe UI', Arial, sans-serif; }}
            .container {{ max-width: 900px; margin: 0 auto; }}
        </style>
    </head>
    <body>
        <div class="container">
            <div style="background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
                        color: white; padding: 20px; border-radius: 10px 10px 0 0;">
                <h2 style="margin: 0;color: #000000">🔔 Weekly Report: Advance Material Request Items Without Batch Numbers</h2>
                <p style="color: #000000;margin: 5px 0 0 0; opacity: 0.9;">
                    Generated: {frappe.utils.now_datetime().strftime('%B %d, %Y at %I:%M %p')}
                </p>
            </div>

            <div style="padding: 20px; background-color: #ffffff;
                        border: 1px solid #dee2e6; border-top: none;">
                <p>This is the weekly consolidated report of Advance Material Request items
                that are <strong style="color: #dc3545;">missing batch numbers</strong>.</p>

                <div style="background-color: #fff3cd; border: 1px solid #ffc107;
                            padding: 12px; border-radius: 5px; margin: 15px 0;">
                    <strong>📊 Summary:</strong><br>
                    • Total Material Request requiring attention: <strong>{unique_mrs}</strong><br>
                    • Total items without batch: <strong>{total_items}</strong>
                </div>

                <table style="width: 100%; border-collapse: collapse; margin-top: 20px;
                              box-shadow: 0 2px 4px rgba(0,0,0,0.1);">
                    <thead>
                        <tr style="background-color: #007bff; color: white;">
                            <th style="padding: 12px; border: 1px solid #0056b3;
                                       text-align: center; width: 8%;">Sr No</th>
                            <th style="padding: 12px; border: 1px solid #0056b3;
                                       text-align: left; width: 27%;">Material Request Name</th>
                            <th style="padding: 12px; border: 1px solid #0056b3;
                                       text-align: center; width: 20%;">Transaction Date</th>
                            <th style="padding: 12px; border: 1px solid #0056b3;
                                       text-align: left; width: 27%;">Item Code</th>
                            <th style="padding: 12px; border: 1px solid #0056b3;
                                       text-align: center; width: 18%;">Qty</th>
                        </tr>
                    </thead>
                    <tbody>
                        {table_rows}
                    </tbody>
                </table>
            </div>

            <div style="padding: 15px; background-color: #f8f9fa;
                        border-radius: 0 0 10px 10px; text-align: center;
                        border: 1px solid #dee2e6; border-top: none;">
                <p style="margin: 0; color: #6c757d; font-size: 12px;">
                    This is an automated consolidated weekly report.<br>
                    For any queries, please contact the system administrator.
                </p>
            </div>
        </div>
    </body>
    </html>
    """

    frappe.sendmail(
        recipients=recipients,
        cc=cc or [],
        subject=(
            f"Weekly Report: Advance Material Request Items Without Batch - "
            f"{frappe.utils.now_datetime().strftime('%Y-%m-%d')}"
        ),
        message=html_content,
        delayed=False,
        reference_doctype="Material Request",
        reference_name=None
    )