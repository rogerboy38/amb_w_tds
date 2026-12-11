"""TASKS-500 item A5 (owner's ruling 5): the customer certificate (COA AMB) gets the two rights rows that decision 494
assumes (`sales_only_shares.py`): Sales Manager and Marketing Manager, level 0, Read, Write and Submit, nothing else.

WHERE SUCH ROWS LIVE: a row "added by hand" in the Role Permission Manager is a Custom DocPerm.
`frappe.core.page.permission_manager.permission_manager.add` calls `frappe.permissions.add_permission`, which first
calls `setup_custom_perms(doctype)`: when the DocType has no Custom DocPerm yet, `copy_perms` copies every standard
DocPerm row into Custom DocPerm; then the new row is inserted as a Custom DocPerm (with Read, and the field defaults:
Export is 1 by default) and its other boxes are ticked by `update`, one Custom DocPerm save each.

WHY A COPY FIRST: Custom DocPerm REPLACES the standard rights of a DocType, it does not add to them.
`frappe.permissions.get_valid_perms` keeps a standard DocPerm row only for a DocType with no Custom DocPerm at all
("if p.parent not in doctypes_with_custom_perms"), and `Meta.set_custom_permissions` sets the DocType's permissions
to its Custom DocPerm rows whenever there is one. A first Custom DocPerm of COA AMB written alone would leave the
two new roles as the ONLY rights on the certificate. So, exactly as the Role Permission Manager does, when COA AMB has
no Custom DocPerm the standard rows are copied first with the framework's own `setup_custom_perms`.

WHAT IT DOES, for each of the two roles:
- a Custom DocPerm row of COA AMB for that role at level 0, not "only if creator", is already there (the key the
  framework's `add_permission` uses): it is left exactly as it is, whatever it ticks; one line says so;
- the Role does not exist on the site: nothing is added; one line says so;
- else one Custom DocPerm row is inserted: level 0, Read, Write and Submit ticked and every other box 0 (Export
  included, which the field default would tick).
No other row is read for change, changed or deleted; "Restore Original Permissions" (`reset_perms`) is not called.

WHAT IT PRINTS: one line per standard row copied, one line per role (kept, no role, added), the cache line when
something was written, and a total line.

RUN AGAIN: both rows are there; it prints two "already there" lines and a total of 0 added.

A PATCH, NOT A FIXTURE: a Custom DocPerm fixture is imported by name at every migrate (`sync_fixtures` ->
`import_doc(..., force)`), so it would overwrite a row a site changed by hand and could not ship "add only where
missing"; a site whose hand-made row has another name would get a second row for the same role (a duplicate, which
the Role Permission Manager then refuses to validate); and on a site with no Custom DocPerm for COA AMB, the fixture
row alone would REPLACE the standard rights.
"""

import frappe
from frappe.permissions import setup_custom_perms

NAME = "t500_coa_amb_sales_rights"
DOCTYPE = "COA AMB"
CUSTOM = "Custom DocPerm"
STANDARD = "DocPerm"
ROLES = ("Sales Manager", "Marketing Manager")
#: the boxes of a rights row; the shipped rows tick these and only these
GRANTED = ("read", "write", "submit")
BOXES = (
	"read",
	"write",
	"create",
	"delete",
	"submit",
	"cancel",
	"amend",
	"report",
	"export",
	"import",
	"share",
	"print",
	"email",
	"select",
	"mask",
)


def ticked(row):
	return ", ".join(box for box in BOXES if row.get(box)) or "nothing"


def execute():
	kept, missing_role, to_add, copied = [], [], [], []
	for role in ROLES:
		row = frappe.db.get_value(
			CUSTOM,
			{"parent": DOCTYPE, "role": role, "permlevel": 0, "if_owner": 0},
			["name", *BOXES],
			as_dict=True,
		)
		if row:
			kept.append(role)
			print(
				f"{NAME}: {DOCTYPE} {role} level 0 is already there ({row.name}: {ticked(row)}); left as it is"
			)
		elif not frappe.db.exists("Role", role):
			missing_role.append(role)
			print(f"{NAME}: role {role} does not exist on this site; no row added for it")
		else:
			to_add.append(role)

	if to_add and not frappe.db.exists(CUSTOM, {"parent": DOCTYPE}):
		standard = frappe.get_all(
			STANDARD, filters={"parent": DOCTYPE}, fields=["role", "permlevel", "if_owner", *BOXES]
		)
		setup_custom_perms(DOCTYPE)
		for row in standard:
			copied.append(row.role)
			print(
				f"{NAME}: {DOCTYPE} had no Custom DocPerm; standard row copied first: {row.role} level "
				f"{row.permlevel or 0}{' (only if creator)' if row.if_owner else ''}: {ticked(row)}"
			)

	for role in to_add:
		row = {
			"doctype": CUSTOM,
			"parent": DOCTYPE,
			"parenttype": "DocType",
			"parentfield": "permissions",
			"role": role,
			"permlevel": 0,
			"if_owner": 0,
		}
		row.update({box: 1 if box in GRANTED else 0 for box in BOXES})
		doc = frappe.get_doc(row).insert(ignore_permissions=True)
		print(f"{NAME}: {DOCTYPE} {role} level 0 added ({doc.name}: {', '.join(GRANTED)})")

	if to_add or copied:
		frappe.clear_cache(doctype=DOCTYPE)
		print(f"{NAME}: cache cleared for {DOCTYPE}")
	print(
		f"{NAME}: total {len(to_add)} added, {len(copied)} standard rows copied first, {len(kept)} already there, "
		f"{len(missing_role)} roles missing"
	)
	return {"added": to_add, "copied": copied, "kept": kept, "missing_role": missing_role}
