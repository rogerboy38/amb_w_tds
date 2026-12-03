"""TASKS-449 (decision 588): the Property Setter export filter of `hooks.py` leaves out the field-order setter of
every DocType whose layout this app's own JSON decides (decision 575), so a future `bench export-fixtures` on a site
where someone saved a COA AMB, COA AMB2 or TDS Product Specification layout cannot ship it again. The guard is narrow,
by name: the field-order setters shipped for Frappe/ERPNext DocTypes stay exportable (decision 587).

Read from `hooks.py` itself, and judged with Frappe's own filter semantics for "in" / "not in" on plain records."""

import json
import os
import unittest

from amb_w_tds import hooks

PKG = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
JSON_DECIDES = ("COA AMB", "COA AMB2", "TDS Product Specification")


def property_setter_entry():
	found = [e for e in hooks.fixtures if isinstance(e, dict) and e.get("doctype") == "Property Setter"]
	assert len(found) == 1, found
	return found[0]


def exported(record, entry):
	"""True when `record` passes every filter of `entry` (the AND of Frappe's `filters` list)."""
	for field, op, value in entry.get("filters") or []:
		if op == "in" and record.get(field) not in value:
			return False
		if op == "not in" and record.get(field) in value:
			return False
		if op == "!=" and record.get(field) == value:
			return False
		if op not in ("in", "not in", "!="):
			raise AssertionError(f"operator {op} not modelled")
	return True


def setter(doctype, prop="field_order"):
	return {"name": f"{doctype}-main-{prop}", "doc_type": doctype, "property": prop}


class TestTheExportFilterGuard(unittest.TestCase):
	def test_no_saved_layout_of_a_json_decided_doctype_is_exported(self):
		entry = property_setter_entry()
		for doctype in JSON_DECIDES:
			with self.subTest(doctype):
				self.assertIn(doctype, hooks._AMB_W_TDS_DOCTYPES)
				self.assertFalse(exported(setter(doctype), entry))

	def test_other_properties_of_those_doctypes_are_still_exported(self):
		entry = property_setter_entry()
		for doctype in JSON_DECIDES:
			with self.subTest(doctype):
				self.assertTrue(
					exported(setter(doctype, "reqd") | {"name": f"{doctype}-linked_tds-reqd"}, entry)
				)

	def test_every_field_order_setter_the_app_ships_stays_exportable(self):
		"""Decision 587: the shipped field-order setters of Frappe/ERPNext DocTypes stay; the guard drops none."""
		entry = property_setter_entry()
		with open(os.path.join(PKG, "fixtures", "property_setter.json"), encoding="utf8") as f:
			shipped = [r for r in json.load(f) if r.get("property") == "field_order"]
		self.assertTrue(shipped)
		for record in shipped:
			with self.subTest(record["name"]):
				self.assertNotIn(record["doc_type"], JSON_DECIDES)
				self.assertTrue(exported(record, entry))

	def test_the_guard_is_by_name_and_names_exactly_these_setters(self):
		entry = property_setter_entry()
		self.assertIn(["name", "not in", hooks._JSON_DECIDES_FIELD_ORDER_SETTERS], entry["filters"])
		self.assertEqual(
			sorted(hooks._JSON_DECIDES_FIELD_ORDER_SETTERS),
			sorted(f"{dt}-main-field_order" for dt in JSON_DECIDES),
		)


if __name__ == "__main__":
	unittest.main()
