# Copyright (c) 2024, AMB and contributors
# For license information, please see license.txt

import frappe
from frappe import _

LOT_DOCTYPE = "Batch AMB"


def readable_lot_records(**query):
    """TASKS-446 item B.7 (decision 573 a): the lot records (Batch AMB) of `query` that the user may read, through
    the framework's permission-aware list query `frappe.get_list` (role read or select, if-owner, user permissions,
    permission query conditions of hooks and server scripts, shares), where `frappe.get_all` read every record.

    A user who may read no lot record at all (no role read or select, nothing shared) is refused by `get_list` with a
    PermissionError: here that is the empty list, and every message the refused query put in the response's message
    log is taken back, so a widget that polls gets no message box and writes no Error Log for it."""
    mark = len(frappe.message_log)
    try:
        return frappe.get_list(LOT_DOCTYPE, **query)
    except frappe.PermissionError:
        del frappe.message_log[mark:]
        return []


@frappe.whitelist()
def get_running_batch_announcements(include_companies=True, include_plants=True, include_quality=True):
    """
    Get running batch announcements for widget display

    TASKS-446 item B.7 (decision 573 a): only the lot records the user may read (`readable_lot_records`).
    """
    try:
        # Get running batches
        batches = readable_lot_records(
            filters={
                'docstatus': ['!=', 2],  # Not cancelled
                'batch_status': ['in', ['Draft', 'In Progress', 'Running']]
            },
            fields=[
                'name', 'batch_number', 'item_to_manufacture', 'item_name',
                'batch_status', 'company', 'production_start_date', 
                'produced_qty', 'uom', 'modified', 'creation'
            ],
            order_by='modified desc',
            limit=50
        )
        
        if not batches:
            return {
                'success': True,
                'message': 'No active batches found',
                'announcements': [],
                'grouped_announcements': {},
                'stats': {'total': 0}
            }
        
        # Format announcements
        announcements = []
        grouped = {}
        stats = {
            'total': len(batches),
            'high_priority': 0,
            'quality_check': 0,
            'container_level': 0
        }
        
        for batch in batches:
            # Create announcement object
            announcement = {
                'name': batch.name,
                'title': batch.batch_number or batch.name,
                'batch_code': batch.batch_number,
                'item_code': batch.item_to_manufacture,
                'status': batch.batch_status,
                'company': batch.company or 'Unknown',
                'level': 'Batch',
                'priority': 'medium',
                'quality_status': 'Pending',
                'content': f"Item: {batch.item_name}\nQty: {batch.produced_qty or 0} {batch.uom or ''}",
                'message': f"Batch in progress",
                'modified': batch.modified,
                'creation': batch.creation
            }
            
            announcements.append(announcement)
            
            # Group by company and plant
            if include_companies:
                company = batch.company or 'Unknown'
                plant = '1'  # Default plant
                
                if company not in grouped:
                    grouped[company] = {}
                
                if plant not in grouped[company]:
                    grouped[company][plant] = []
                
                grouped[company][plant].append(announcement)
        
        return {
            'success': True,
            'announcements': announcements,
            'grouped_announcements': grouped,
            'stats': stats
        }
        
    except Exception as e:
        frappe.log_error(f"Error in get_running_batch_announcements: {str(e)}")
        return {
            'success': False,
            'error': str(e),
            'message': 'Failed to load batch data'
        }
