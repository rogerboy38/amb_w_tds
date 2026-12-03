"""TASKS-447 (decision 575): the stored field-order Property Setters this app used to ship are deleted once, so the
DocType JSON alone decides the layout of the form.

WHY: until 13.12.41 the Property Setter fixture shipped a `field_order` setter for the certificates. The fixture sync
(`frappe.migrate.SiteMigration.post_schema_updates` -> `frappe.utils.fixtures.sync_fixtures` -> `import_doc(...,
force=True)`) writes every shipped record back by its name at every migrate, and a "Customize Form" save names its
own field-order setter the same way (`<DocType>-main-field_order`), so each migrate wrote the shipped list over a
layout a user had saved; and the shipped list left out fields the DocType has since gained. The fixture no longer
ships these setters, but the framework never deletes a stored record because it left a fixture file: this patch
does, once.

WHAT IT DELETES: only the setters named in SETTERS, and each only when the stored record is that DocType's
`field_order` setter (name, DocType and property all match). Nothing else is read or written. It runs in
`[post_model_sync]`, which `run_schema_updates` runs before `post_schema_updates` (the fixture sync), and the
fixture no longer holds these names, so nothing writes them back.

WHAT IT PRINTS: for each deleted setter one line with its name, its DocType and the stored list it held (fieldnames
only: a record of the layout that was there); then one line per DocType whose cache it cleared. With nothing stored,
one line: "nothing to delete".

RUN AGAIN: nothing is stored under these names any more; it prints "nothing to delete" and clears no cache.

A layout saved from now on by "Customize Form" writes a new `<DocType>-main-field_order` setter, which no fixture
holds, so no later migrate overwrites or deletes it.
"""

import frappe

NAME = "t447_drop_shipped_field_order_setters"
DOCTYPE = "Property Setter"
PROPERTY = "field_order"
# (stored name, DocType) of every field-order setter this app shipped and no longer ships
SETTERS = (("COA AMB-main-field_order", "COA AMB"), ("COA AMB2-main-field_order", "COA AMB2"))


def execute():
	deleted = []
	for name, doctype in SETTERS:
		filters = {"name": name, "doc_type": doctype, "property": PROPERTY}
		if not frappe.db.exists(DOCTYPE, filters):
			continue
		value = frappe.db.get_value(DOCTYPE, filters, "value")
		frappe.db.delete(DOCTYPE, filters)
		deleted.append((name, doctype))
		print(f"{NAME}: deleted {DOCTYPE} {name} ({doctype}, {PROPERTY}); its stored list was: {value}")
	if not deleted:
		print(f"{NAME}: nothing to delete")
		return deleted
	for doctype in dict.fromkeys(doctype for _name, doctype in deleted):
		frappe.clear_cache(doctype=doctype)
		print(f"{NAME}: cache cleared for {doctype}")
	return deleted
