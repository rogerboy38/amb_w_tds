"""TASKS-500 item A5 (owner's ruling 5): the customer certificate (COA AMB) gives Sales Manager and Marketing Manager
the rights decision 494 assumes (`sales_only_shares.py`): level 0, Read, Write and Submit, nothing else.

TWO PARTS, because a DocType's rights live in one of two tables:

1. THE MODEL. The two rows are STANDARD permission rows of `coa_amb.json` (DocPerm). A site with NO Custom DocPerm
   for COA AMB runs on the standard rows, so it gets them from the model sync of `bench migrate` and of
   `bench install-app` (which marks this patch done without running it). The sync also creates a missing Role of a
   standard row (`frappe.core.doctype.doctype.doctype.make_module_and_roles`).

2. THIS PATCH, for a site that HAS Custom DocPerm for COA AMB (any row, at any level): there Custom DocPerm REPLACES
   the standard rights (`frappe.permissions.get_valid_perms` keeps a standard row only for a DocType with no Custom
   DocPerm at all; `Meta.set_custom_permissions` swaps the Custom rows in), so the model's two rows do not count and
   the rows must be Custom DocPerm rows, as a row "added by hand" in the Role Permission Manager is
   (`permission_manager.add` -> `permissions.add_permission`). For each of the two roles:
   - a Custom DocPerm row of COA AMB for the role at level 0, not "only if creator" (the key `add_permission` uses),
     is already there: it is left exactly as it is, whatever it ticks; one line says so;
   - the Role does not exist on the site: nothing is added; one line says so. Only a direct `execute()` can reach
     this: in a migrate the model sync has already created the Role;
   - else one Custom DocPerm row: level 0, Read, Write and Submit ticked, every other box 0 (Export included, which
     the field default would tick).
   With no Custom DocPerm for COA AMB it writes nothing and says the model's rows apply: it never writes the first
   Custom DocPerm of COA AMB, which would freeze the certificate's rights at today's copy and leave the model's
   later rows without effect.

No other row is changed or deleted; "Restore Original Permissions" (`reset_perms`) is not called.

WHAT IT PRINTS: one line per role (kept, no role, added) or the one "model's rows apply" line, the cache line when it
wrote, and a total line. RUN AGAIN: nothing is added.

A PATCH, NOT A FIXTURE: a Custom DocPerm fixture is imported by name at every migrate (`sync_fixtures` ->
`import_doc(..., force)`): it would overwrite a row a site changed by hand, could not ship "add only where missing",
would put a second row beside a hand-made row of another name, and on a site with no Custom DocPerm for COA AMB it
would be the first one and REPLACE the standard rights.
"""

import frappe

NAME = "t500_coa_amb_sales_rights"
DOCTYPE = "COA AMB"
CUSTOM = "Custom DocPerm"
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
	if not frappe.db.exists(CUSTOM, {"parent": DOCTYPE}):
		print(
			f"{NAME}: {DOCTYPE} has no Custom DocPerm; its standard rows apply, the model gives "
			f"{', '.join(ROLES)} level 0 {', '.join(GRANTED)}; nothing written"
		)
		print(f"{NAME}: total 0 added, 0 already there, 0 roles missing")
		return {"added": [], "kept": [], "missing_role": [], "custom": False}

	kept, missing_role, to_add = [], [], []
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
			# a guard for a direct execute(): in a migrate the model sync of coa_amb.json runs first and creates a
			# missing Role of its standard rows (make_module_and_roles), so this branch is not reached there
			missing_role.append(role)
			print(f"{NAME}: role {role} does not exist on this site; no row added for it")
		else:
			to_add.append(role)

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

	if to_add:
		frappe.clear_cache(doctype=DOCTYPE)
		print(f"{NAME}: cache cleared for {DOCTYPE}")
	print(f"{NAME}: total {len(to_add)} added, {len(kept)} already there, {len(missing_role)} roles missing")
	return {"added": to_add, "kept": kept, "missing_role": missing_role, "custom": True}
