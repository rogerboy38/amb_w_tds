"""
Batch API Methods for AMB W TDS
API endpoints for batch-related operations
"""

import frappe
from frappe import _

@frappe.whitelist()
def get_running_batch_announcements(include_companies=True):
    """
    Get running batch announcements for navbar widget

    TASKS-446 item B.7 (decision 573 a): an announcement that names a lot record (`batch_reference`) is listed only
    when the user may read that record (`amb_w_tds.api.batch_api.readable_lot_records`, the permission-aware
    `frappe.get_list`); one that names none is listed as before.
    """
    try:
        # Get announcements from Batch Announcement doctype
        announcements = frappe.get_all(
            'Batch Announcement',
            filters={
                'status': 'Running',
                'start_date': ['<=', frappe.utils.nowdate()],
                'end_date': ['>=', frappe.utils.nowdate()]
            },
            fields=['title', 'message', 'batch_reference', 'priority', 'company'],
            order_by='priority desc, creation desc'
        )
        announcements = only_readable_lots(announcements)
        
        # If include_companies is False, remove company field
        if not include_companies:
            for announcement in announcements:
                if 'company' in announcement:
                    del announcement['company']
        
        return announcements
        
    except Exception as e:
        frappe.log_error(f"Error in get_running_batch_announcements: {str(e)}")
        return []

def only_readable_lots(announcements):
    """TASKS-446 item B.7: the announcements whose lot record (`batch_reference`) the user may read, or that name
    none, in their order."""
    from amb_w_tds.api.batch_api import readable_lot_records

    named = sorted({a.get('batch_reference') for a in announcements if a.get('batch_reference')})
    readable = set(readable_lot_records(filters={'name': ['in', named]}, pluck='name')) if named else set()
    return [a for a in announcements if not a.get('batch_reference') or a.get('batch_reference') in readable]

@frappe.whitelist()
def get_batch_dashboard_data():
    """
    Get comprehensive batch data for dashboard
    """
    try:
        return {
            'total_batches': frappe.db.count('Batch AMB', {'docstatus': ['<', 2]}),
            'active_announcements': frappe.db.count('Batch Announcement', {'status': 'Running'}),
            'recent_batches': frappe.get_all('Batch AMB', 
                fields=['name', 'title', 'custom_batch_level', 'quality_status', 'creation'],
                order_by='creation desc',
                limit=5
            )
        }
    except Exception as e:
        frappe.log_error(f"Error in get_batch_dashboard_data: {str(e)}")
        return {}
