"""TASKS-447 (decision 575), DB-free: the shipped field-order Property Setters are gone from the fixture, the DocType
JSON holds every field in the form's order, and the post_model_sync patch deletes the stored setters once.

The site is a stand-in that holds Property Setter records in a dict and knows only the calls the patch makes
(`db.exists`, `db.get_value`, `db.delete`, `clear_cache`): any other call fails the test as an unknown attribute."""

import glob
import json
import os
import types
import unittest
from unittest import mock

from amb_w_tds.patches import t447_drop_shipped_field_order_setters as patch

PKG = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DOCTYPE_DIR = os.path.join(PKG, "amb_w_tds", "doctype")
PATCH_LINE = "amb_w_tds.patches.t447_drop_shipped_field_order_setters"
# the certificate DocTypes whose layout the DocType JSON alone decides (decision 575)
JSON_DECIDES = {"COA AMB": "coa_amb", "COA AMB2": "coa_amb2"}
BREAKS = ("Section Break", "Tab Break")


def setter(name, doc_type, prop, value):
	return {"name": name, "doc_type": doc_type, "property": prop, "value": value}


class Site:
	def __init__(self, *records):
		self.records = {r["name"]: dict(r) for r in records}
		self.deletes, self.cleared = [], []

	def _match(self, doctype, filters):
		assert doctype == "Property Setter", doctype
		return [r for r in self.records.values() if all(r.get(k) == v for k, v in filters.items())]

	def exists(self, doctype, filters):
		found = self._match(doctype, filters)
		return found[0]["name"] if found else None

	def get_value(self, doctype, filters, fieldname):
		found = self._match(doctype, filters)
		return found[0][fieldname] if found else None

	def delete(self, doctype, filters):
		for r in self._match(doctype, filters):
			del self.records[r["name"]]
			self.deletes.append(r["name"])

	def clear_cache(self, doctype=None):
		self.cleared.append(doctype)

	def run(self):
		ns = types.SimpleNamespace(
			db=types.SimpleNamespace(exists=self.exists, get_value=self.get_value, delete=self.delete),
			clear_cache=self.clear_cache,
		)
		said = []
		with (
			mock.patch.object(patch, "frappe", ns),
			mock.patch("builtins.print", lambda *a: said.append(" ".join(map(str, a)))),
		):
			result = patch.execute()
		return result, said


def shipped(doctype):
	return setter(
		f"{doctype}-main-field_order", doctype, "field_order", json.dumps(["naming_series", "item_code"])
	)


OTHERS = (
	setter("COA AMB-batch_reference-reqd", "COA AMB", "reqd", "1"),
	setter("Customer-main-field_order", "Customer", "field_order", json.dumps(["customer_name"])),
)


def doctype_json(folder):
	with open(os.path.join(DOCTYPE_DIR, folder, f"{folder}.json"), encoding="utf8") as f:
		return json.load(f)


def fixture_records():
	for path in sorted(glob.glob(os.path.join(PKG, "fixtures", "*.json"))):
		with open(path, encoding="utf8") as f:
			data = json.load(f)
		if isinstance(data, list):
			yield from ((os.path.basename(path), r) for r in data)


class TestPatch(unittest.TestCase):
	def test_first_run_deletes_each_shipped_setter_prints_it_and_clears_its_cache(self):
		site = Site(*(shipped(dt) for dt in JSON_DECIDES), *OTHERS)
		result, said = site.run()
		names = [name for name, _dt in patch.SETTERS]
		self.assertEqual(sorted(site.deletes), sorted(names))
		self.assertEqual([name for name, _dt in result], names)
		for other in OTHERS:
			self.assertIn(other["name"], site.records)
		for name, doctype in patch.SETTERS:
			self.assertIn(
				f"{patch.NAME}: deleted Property Setter {name} ({doctype}, field_order); its stored list was: "
				'["naming_series", "item_code"]',
				said,
			)
			self.assertIn(f"{patch.NAME}: cache cleared for {doctype}", said)
		self.assertEqual(site.cleared, list(dict.fromkeys(dt for _n, dt in patch.SETTERS)))

	def test_second_run_deletes_nothing_and_says_so(self):
		site = Site(*(shipped(dt) for dt in JSON_DECIDES), *OTHERS)
		site.run()
		site.deletes, site.cleared = [], []
		result, said = site.run()
		self.assertEqual((result, site.deletes, site.cleared), ([], [], []))
		self.assertEqual(said, [f"{patch.NAME}: nothing to delete"])

	def test_a_site_without_them_deletes_nothing(self):
		site = Site(*OTHERS)
		result, said = site.run()
		self.assertEqual((result, site.deletes, site.cleared), ([], [], []))
		self.assertEqual(said, [f"{patch.NAME}: nothing to delete"])

	def test_only_the_field_order_setter_of_that_doctype_matches(self):
		name, doctype = patch.SETTERS[0]
		site = Site(setter(name, doctype, "hidden", "1"))
		site.run()
		self.assertEqual(site.deletes, [])

	def test_a_setter_of_the_same_doctype_and_property_under_another_name_is_kept(self):
		"""Second read, finding 2: the name is part of the filter, not only the DocType and the property."""
		name, doctype = patch.SETTERS[0]
		other = setter(f"{name}-kept", doctype, "field_order", json.dumps(["naming_series"]))
		site = Site(other)
		result, said = site.run()
		self.assertEqual((result, site.deletes), ([], []))
		self.assertIn(other["name"], site.records)
		self.assertEqual(said, [f"{patch.NAME}: nothing to delete"])

	def test_it_deletes_exactly_the_certificates_setters(self):
		self.assertEqual(sorted(patch.SETTERS), sorted((f"{dt}-main-field_order", dt) for dt in JSON_DECIDES))

	def test_it_is_registered_once_after_the_model_sync(self):
		with open(os.path.join(PKG, "patches.txt"), encoding="utf8") as f:
			lines = [line.strip() for line in f]
		self.assertEqual(lines.count("[post_model_sync]"), 1)
		self.assertEqual(lines.count("[pre_model_sync]"), 1)
		self.assertEqual(lines.count(PATCH_LINE), 1)
		self.assertGreater(lines.index(PATCH_LINE), lines.index("[post_model_sync]"))
		patches = [line for line in lines if line and not line.startswith(("#", "["))]
		self.assertEqual(len(patches), len(set(patches)))


class TestFixtureAndJson(unittest.TestCase):
	def test_no_fixture_ships_a_field_order_setter_of_these_doctypes(self):
		found = [
			(fname, r.get("name"))
			for fname, r in fixture_records()
			if r.get("doctype") == "Property Setter"
			and (
				(r.get("doc_type") in JSON_DECIDES and r.get("property") == "field_order")
				or r.get("name") in {name for name, _dt in patch.SETTERS}
			)
		]
		self.assertEqual(found, [])

	def test_the_lot_app_ships_no_field_order_setter_of_these_doctypes_either(self):
		"""Second read, finding 3: Frappe imports every installed app's fixtures, so the lot app must not ship one
		either. Skipped when the lot app is not on the path."""
		import importlib.util

		spec = importlib.util.find_spec("amb_w_spc")
		if spec is None or not spec.submodule_search_locations:
			self.skipTest("the lot app is not on the path")
		folder = os.path.join(next(iter(spec.submodule_search_locations)), "fixtures")
		found = []
		for path in sorted(glob.glob(os.path.join(folder, "*.json"))):
			with open(path, encoding="utf8") as f:
				data = json.load(f)
			for r in data if isinstance(data, list) else []:
				if r.get("doctype") == "Property Setter" and (
					(r.get("doc_type") in JSON_DECIDES and r.get("property") == "field_order")
					or r.get("name") in {name for name, _dt in patch.SETTERS}
				):
					found.append((os.path.basename(path), r.get("name")))
		self.assertEqual(found, [])

	def test_the_json_field_order_holds_every_field_once_in_the_fields_order(self):
		for doctype, folder in JSON_DECIDES.items():
			with self.subTest(doctype):
				d = doctype_json(folder)
				fields = [f["fieldname"] for f in d["fields"]]
				self.assertEqual(d["field_order"], fields)
				self.assertEqual(len(fields), len(set(fields)))
				for name in ("work_order", "filled_by", "fillers_since_draft", "fillers"):
					self.assertIn(name, d["field_order"])

	def test_fillers_stands_beside_filled_by_in_the_same_section(self):
		for doctype, folder in JSON_DECIDES.items():
			with self.subTest(doctype):
				d = doctype_json(folder)
				by_name = {f["fieldname"]: f for f in d["fields"]}
				order = d["field_order"]
				between = order[order.index("filled_by") + 1 : order.index("fillers")]
				self.assertEqual(between, ["fillers_since_draft"])
				self.assertTrue(by_name["fillers_since_draft"].get("hidden"))
				self.assertNotIn(by_name["fillers"]["fieldtype"], BREAKS)

	def test_signed_by_is_in_the_authorization_section_of_coa_amb(self):
		order = doctype_json("coa_amb")["field_order"]
		self.assertEqual(
			order[order.index("approval_section") : order.index("signed_by") + 1],
			["approval_section", "autorizacion", "signed_by"],
		)

	def test_every_shipped_custom_field_of_these_doctypes_has_an_anchor_on_the_form(self):
		for doctype, folder in JSON_DECIDES.items():
			fields = {f["fieldname"] for f in doctype_json(folder)["fields"]}
			custom = [
				r
				for _f, r in fixture_records()
				if r.get("doctype") == "Custom Field" and r.get("dt") == doctype
			]
			names = {r["fieldname"] for r in custom}
			for r in custom:
				with self.subTest(doctype=doctype, field=r["fieldname"]):
					anchor = r.get("insert_after")
					self.assertTrue(anchor is None or anchor in fields or anchor in names, anchor)
