"""TASKS-500 item A4: a released formula makes its own draft Mix Work Order, behind its own switch.

SWITCH: the Check `release_creates_mix_work_order` on Formulation Settings ("Release makes the Mix Work Order"),
default 0. With it off (or on a site whose Formulation Settings has no such field yet) `make_mix_order` reads the
switch and nothing else: no right is asked, no record is read or written, no message is printed, the formula's
"Work Order" field is not touched. The release then does exactly what it did before (release.py).

WITH IT ON, on the transition Autorizado -> Liberado, after release.py has built (or reused) the BOM:

1. THE RELEASE RIGHT is asked first, for the session user, on the formula: write on the formula
   (`frappe.has_permission`, the framework's own question) AND a role that the active BOM Formula workflow allows on
   a transition Autorizado -> Liberado. Without an active workflow, write on the formula is the right. The user
   needs no right on Work Order: the app inserts the order for them (`ignore_permissions`) only after this check,
   and says so in a comment on both documents. Without the right: no order, a comment on the formula.
2. REUSE: the order already recorded in the formula's "Work Order" field is kept only when it is still a draft of
   THIS release: docstatus 0, its BOM the released one and its item the formula's. Any other recorded order (another
   BOM or item, submitted, cancelled, gone) is not reused: a new one is made and the formula says why the recorded one
   did not match. The field is "no copy", so a duplicated formula starts without one.
3. THE QUANTITY is the formula's lot size, "Batch Size (Kg)" (`batch_size_kg`, the field the Mix tab's Σkg check
   compares the inputs with). With no lot size: no order, a comment on the formula.
4. AN OPEN ORDER MADE BY A PLAN: when the formula names a Sales Order and the item already has a Work Order made by a
   Production Plan (`production_plan` set) for that Sales Order that is not cancelled, completed or closed, no
   second order is made: a comment on the formula names the open orders and leaves the decision to Planning; the
   formula's "Work Order" field stays empty.
5. THE ORDER: one Work Order, docstatus 0 (draft): item = the formula's product, quantity = the lot size, BOM = the
   released one, company = the BOM's, plant = Mix (`set_mix_plant`).
   - SALES ORDER: the formula's, only when ERPNext's `WorkOrder.validate_sales_order` would accept it
     (`sales_order_takes`, the same rule read at ERPNext 16.17.0): the order is not Closed or On Hold, is submitted,
     does not skip delivery, and has the item as a line, as an item of a line's Product Bundle, or as a Packed Item
     of one of its lines. A Mix intermediate is usually none of these: the order is then made without a Sales Order
     and the formula names the Sales Order and why.
   - PLANT DEFAULTS: the warehouse app's public function `apply_plant_defaults(work_order, reason, plant_code=...)`
     is called on the NEW order before it is inserted, through a guarded import, with the plant code "Mix" (the
     Item "Plant Code" word its table rows are keyed by): warehouses, project and "Skip Material Transfer" come from
     its Mix row. It is NOT called when no single Production Plant AMB record of the Mix plant is found (no guess),
     nor when the app is not installed or the function is missing; the formula then says what was and was not
     set. An older function without the `plant_code` argument (read from its signature) is called without it, and
     the formula says its row was chosen by the item's Plant Code.
   The order is inserted (ERPNext's own Work Order validation runs) and recorded in the formula's "Work Order" field.
   It is never submitted and never scheduled: Planning does that.
6. A FAILURE of the insert is rolled back to a savepoint, its messages are taken back, and the formula says why no
   order was made; the release itself stands (the BOM is the release, the order is a convenience behind a switch).
   Caught: the framework's refusals that a Work Order insert can raise, from ERPNext's validation or from another
   app's hook: ValidationError and every subclass (LinkValidationError, MandatoryError, DoesNotExistError, ...),
   NameError (DuplicateEntryError) and PermissionError. Not caught, so the whole release fails as any save would:
   a database deadlock or lock timeout (the database has already rolled the transaction back and the savepoint is
   gone) and any programming error.
"""

import importlib
import inspect

import frappe
from frappe import _
from frappe.utils import cint, flt

SETTINGS = "Formulation Settings"
SWITCH = "release_creates_mix_work_order"
FORMULA = "BOM Formula"
WORK_ORDER = "Work Order"
FROM_STATE = "Autorizado"
RELEASED = "Liberado"
#: the warehouse app (A3) and its public function
WAREHOUSE_APP = "rnd_warehouse_management"
PLANT_DEFAULTS_MODULE = "rnd_warehouse_management.rnd_warehouse_management.plan_defaults"
PLANT_DEFAULTS_FUNCTION = "apply_plant_defaults"
#: Work Order statuses that are no longer open
CLOSED_STATUSES = ("Completed", "Closed", "Cancelled")
#: the Mix plant: its digit in the lot number (golden number "P", 1 = Mix)
MIX_DIGIT = "1"
MIX_WORD = "mix"
#: the plant code passed to the warehouse app: the Item "Plant Code" word for Mix, the key of its table rows
MIX_PLANT_CODE = "Mix"
#: Sales Order statuses ERPNext refuses for a Work Order (`check_sales_order_on_hold_or_close`)
SO_REFUSED_STATUSES = ("Closed", "On Hold")
#: the framework's refusals a Work Order insert can raise; a deadlock or lock timeout is not among them
INSERT_REFUSALS = (frappe.ValidationError, frappe.NameError, frappe.PermissionError)
#: the two plant fields the lot app reads on a Work Order (batch_amb.py, the plant of the lot number): the Link to
#: Production Plant AMB (a site field no app ships) and the Data "Plant Code" (shipped as a Custom Field by the lot and
#: warehouse apps' fixtures). Each is set only where the site's Work Order has it.
PLANT_LINK_FIELD = "production_plant_amb"
PLANT_CODE_FIELD = "custom_plant_code"
PLANT_DOCTYPE = "Production Plant AMB"


def switch_on():
	"""True only when Formulation Settings has the switch field and it is ticked."""
	if not frappe.get_meta(SETTINGS).has_field(SWITCH):
		return False
	return bool(cint(frappe.db.get_single_value(SETTINGS, SWITCH)))


def holds_release_right(formula, user=None):
	"""Write on the formula, and a role the active workflow allows from Autorizado to Liberado."""
	user = user or frappe.session.user
	if not frappe.has_permission(FORMULA, "write", doc=formula, user=user):
		return False
	from frappe.model.workflow import get_workflow_name

	workflow_name = get_workflow_name(FORMULA)
	if not workflow_name:
		return True
	roles = set(frappe.get_roles(user))
	workflow = frappe.get_cached_doc("Workflow", workflow_name)
	return any(
		row.state == FROM_STATE and row.next_state == RELEASED and row.allowed in roles
		for row in workflow.transitions
	)


def recorded_order(formula, bom):
	"""(the order recorded on the formula, None) when it is a draft of this release (its BOM `bom`, its item the
	formula's); (None, why) when an order is recorded but does not match; (None, None) when none is recorded."""
	name = formula.get("work_order")
	if not name:
		return None, None
	row = frappe.db.get_value(WORK_ORDER, name, ["docstatus", "bom_no", "production_item"], as_dict=True)
	if not row:
		return None, _("it does not exist")
	if cint(row.docstatus) != 0:
		return None, _("it is not a draft")
	if row.bom_no != bom:
		return None, _("its BOM is {0}, not the released {1}").format(row.bom_no, bom)
	if row.production_item != formula.get("product_sku"):
		return None, _("its item is {0}, not the formula's {1}").format(
			row.production_item, formula.get("product_sku")
		)
	return name, None


def sales_order_takes(item, sales_order):
	"""(True, None) when ERPNext's `WorkOrder.validate_sales_order` (16.17.0) accepts `sales_order` on a Work Order
	of `item`, else (False, why). Its rule: not Closed or On Hold; submitted; not "skip delivery note"; and the item
	is a line of the order, or an item of the Product Bundle of one of its lines, or a Packed Item whose parent item
	is one of its lines."""
	so = frappe.db.get_value(
		"Sales Order", sales_order, ["docstatus", "skip_delivery_note", "status"], as_dict=True
	)
	if not so:
		return False, _("it does not exist")
	if so.status in SO_REFUSED_STATUSES:
		return False, _("it is {0}").format(_(so.status))
	if cint(so.docstatus) != 1 or cint(so.skip_delivery_note):
		return False, _("it is not a submitted order with delivery")
	lines = [r[0] for r in frappe.db.get_values("Sales Order Item", {"parent": sales_order}, "item_code")]
	if item in lines:
		return True, None
	if lines and frappe.db.get_values(
		"Product Bundle Item", {"parent": ["in", lines], "item_code": item}, "name"
	):
		return True, None
	packed = frappe.db.get_values("Packed Item", {"parent": sales_order, "item_code": item}, "parent_item")
	if any(r[0] in lines for r in packed):
		return True, None
	return False, _("item {0} is not a line or a packed item of it").format(item)


def open_plan_orders(item, sales_order):
	"""Open Work Orders made by a Production Plan for this item and Sales Order (none without a Sales Order)."""
	if not sales_order:
		return []
	return frappe.get_all(
		WORK_ORDER,
		filters={
			"production_item": item,
			"sales_order": sales_order,
			"production_plan": ["is", "set"],
			"docstatus": ["<", 2],
			"status": ["not in", list(CLOSED_STATUSES)],
		},
		pluck="name",
		order_by="creation asc",
	)


def mix_plant_record():
	"""The one Production Plant AMB record of the Mix plant (plant id starting with 1, or "Mix" in its name);
	None when there is none or more than one."""
	found = []
	for row in frappe.get_all(PLANT_DOCTYPE, fields=["name", "production_plant_id", "production_plant_name"]):
		plant_id = str(row.get("production_plant_id") or "").strip()
		words = f"{row.get('name') or ''} {row.get('production_plant_name') or ''}".lower()
		if plant_id[:1] == MIX_DIGIT or MIX_WORD in words:
			found.append(row.name)
	return found[0] if len(found) == 1 else None


def set_mix_plant(work_order):
	"""Set plant Mix on the fields the Work Order has. Returns (the Mix plant record or None, fields set, what could
	not be set)."""
	meta = frappe.get_meta(WORK_ORDER)
	plant = mix_plant_record()
	done, missing = [], []
	if not plant:
		missing.append(_("no single {0} record of the Mix plant").format(_(PLANT_DOCTYPE)))
	if meta.has_field(PLANT_LINK_FIELD) and plant:
		work_order.set(PLANT_LINK_FIELD, plant)
		done.append(PLANT_LINK_FIELD)
	if meta.has_field(PLANT_CODE_FIELD):
		work_order.set(PLANT_CODE_FIELD, MIX_DIGIT)
		done.append(PLANT_CODE_FIELD)
	if not meta.has_field(PLANT_LINK_FIELD) and not meta.has_field(PLANT_CODE_FIELD):
		missing.append(_("the Work Order has no plant field"))
	return plant, done, missing


def takes_plant_code(function):
	"""Whether the warehouse app's function accepts the keyword `plant_code` (read from its signature, so an error
	raised INSIDE the function is never taken for a missing argument and the function is never run twice)."""
	try:
		params = inspect.signature(function).parameters
	except (TypeError, ValueError):
		return False
	return "plant_code" in params or any(p.kind == p.VAR_KEYWORD for p in params.values())


def plant_defaults_function():
	"""(the warehouse app's apply_plant_defaults, None) or (None, why it is not there)."""
	if WAREHOUSE_APP not in frappe.get_installed_apps():
		return None, _("the warehouse app is not installed on this site")
	try:
		module = importlib.import_module(PLANT_DEFAULTS_MODULE)
	except ImportError:
		return None, _("the warehouse app has no plant defaults module")
	function = getattr(module, PLANT_DEFAULTS_FUNCTION, None)
	if not callable(function):
		return None, _("the warehouse app has no function {0}").format(PLANT_DEFAULTS_FUNCTION)
	return function, None


def _comment(doctype, name, text):
	from amb_w_tds.formulation.release import _comment as comment

	comment(doctype, name, text)


def _say(formula, text, indicator="orange"):
	"""One comment on the formula and the same sentence to the user."""
	_comment(FORMULA, formula.name, text)
	frappe.msgprint(text, indicator=indicator)


def build_order(formula, bom, qty, reason):
	"""The new, unsaved Work Order and the notes to give: (doc, plant fields, defaults fields, notes, why no Sales
	Order is set or None)."""
	work_order = frappe.new_doc(WORK_ORDER)
	work_order.update(
		{
			"production_item": formula.get("product_sku"),
			"bom_no": bom,
			"qty": qty,
			"company": frappe.db.get_value("BOM", bom, "company"),
		}
	)
	notes = []
	sales_order = formula.get("sales_order")
	no_sales_order = _("the formula names none")
	if sales_order:
		takes, why = sales_order_takes(formula.get("product_sku"), sales_order)
		if takes:
			work_order.sales_order = sales_order
			no_sales_order = None
		else:
			no_sales_order = _("Sales Order {0} of the formula: {1}").format(sales_order, why)
			notes.append(
				_(
					"Sales Order {0} of the formula is not set on the order: {1} (ERPNext would refuse it)"
				).format(sales_order, why)
			)
	plant, plant_fields, plant_missing = set_mix_plant(work_order)
	if plant_missing:
		notes.append(
			_("plant Mix not fully set: {0}; set: {1}").format(
				"; ".join(plant_missing), ", ".join(plant_fields) or _("nothing")
			)
		)
	defaults_fields = None
	not_set = _("warehouses, project and Skip Material Transfer are not set by the plant defaults")
	if not plant:
		notes.append(_("{0}: they are not asked without the Mix plant record").format(not_set))
	else:
		function, why = plant_defaults_function()
		if function is None:
			notes.append(f"{not_set}: {why}")
		elif takes_plant_code(function):
			defaults_fields = list(function(work_order, reason, plant_code=MIX_PLANT_CODE) or [])
		else:
			defaults_fields = list(function(work_order, reason) or [])
			notes.append(
				_(
					"the warehouse app's {0} takes no plant code: its row was chosen by the item's Plant Code, not by Mix"
				).format(PLANT_DEFAULTS_FUNCTION)
			)
	return work_order, plant_fields, defaults_fields, notes, no_sales_order


def make_mix_order(formula, bom):
	"""Called by the formula's controller on the transition to Liberado, after the BOM. Returns {"path": ...}:
	off, refused, reused, no_quantity, plan_order_open, failed or created."""
	if not switch_on():
		return {"path": "off"}
	user = frappe.session.user
	if not holds_release_right(formula, user):
		_say(
			formula,
			_(
				"Release of {0}: no Work Order was made. User {1} does not hold the release right on the formula."
			).format(formula.name, user),
		)
		return {"path": "refused"}
	kept, mismatch = recorded_order(formula, bom)
	if kept:
		_comment(
			FORMULA,
			formula.name,
			_(
				"Release of {0}: the Work Order {1} recorded on the formula is kept; no new order was made."
			).format(formula.name, kept),
		)
		return {"path": "reused", "work_order": kept}
	qty = flt(formula.get("batch_size_kg"))
	if qty <= 0:
		_say(
			formula,
			_(
				"Release of {0}: no Work Order was made. The formula has no lot size (Batch Size (Kg))."
			).format(formula.name),
		)
		return {"path": "no_quantity"}
	item = formula.get("product_sku")
	open_orders = open_plan_orders(item, formula.get("sales_order"))
	if open_orders:
		_say(
			formula,
			_(
				"Release of {0}: no Work Order was made. Item {1} already has an open Work Order made by a Production "
				"Plan for Sales Order {2}: {3}. Planning decides whether it should use the released BOM {4}."
			).format(formula.name, item, formula.get("sales_order"), ", ".join(open_orders), bom),
		)
		return {"path": "plan_order_open", "open_orders": open_orders}
	if mismatch:
		_say(
			formula,
			_(
				"Release of {0}: the Work Order {1} recorded on the formula is not reused: {2}. A new draft order is made."
			).format(formula.name, formula.get("work_order"), mismatch),
		)

	reason = _("release of {0} {1}").format(_(FORMULA), formula.name)
	frappe.db.savepoint("mix_order_insert")
	mark = len(frappe.message_log)
	try:
		work_order, plant_fields, defaults_fields, notes, no_sales_order = build_order(
			formula, bom, qty, reason
		)
		work_order.flags.ignore_permissions = True
		work_order.insert()
	except INSERT_REFUSALS as e:
		frappe.db.rollback(save_point="mix_order_insert")
		del frappe.message_log[mark:]
		# a PermissionError carries its sentence in frappe.flags.error_message (Document.raise_no_permission_to)
		error = str(e) or frappe.flags.pop("error_message", None) or type(e).__name__
		_say(
			formula,
			_("Release of {0}: the Work Order could not be made: {1}. The release itself stands.").format(
				formula.name, frappe.utils.strip_html(error)
			),
		)
		return {"path": "failed", "error": error}

	formula.work_order = work_order.name
	# the Sales Order the ORDER carries, never only the formula's (F3 may have left it off)
	if work_order.get("sales_order"):
		sales_order_text = _("Sales Order {0}").format(work_order.sales_order)
	else:
		sales_order_text = _("no Sales Order set ({0})").format(no_sales_order)
	text = _(
		"Release of {0}: draft Work Order {1} made by the app for {2}, after checking the release right of {2} on "
		"the formula. Item {3}, BOM {4}, quantity {5} Kg, {6}. It is not submitted or scheduled: "
		"Planning does that."
	).format(formula.name, work_order.name, user, item, bom, qty, sales_order_text)
	_comment(FORMULA, formula.name, text)
	set_fields = plant_fields + (defaults_fields or [])
	_comment(
		WORK_ORDER,
		work_order.name,
		text
		+ " "
		+ _("Fields set: {0}.").format(", ".join(set_fields) if set_fields else _("none"))
		+ "".join(" " + note + "." for note in notes),
	)
	for note in notes:
		_say(formula, _("Release of {0}, Work Order {1}: {2}.").format(formula.name, work_order.name, note))
	frappe.msgprint(text, indicator="green", alert=True)
	return {
		"path": "created",
		"work_order": work_order.name,
		"plant_fields": plant_fields,
		"defaults_fields": defaults_fields,
		"notes": notes,
		"no_sales_order": no_sales_order,
	}
