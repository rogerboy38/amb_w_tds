"""TASKS-422 item C (tds), DB-free: decision 431, lot and product must agree.

A certificate (COA AMB and COA AMB2) names a lot only when the lot's item is the certificate's product or belongs to
the same template. The lot's item is read from BOTH `current_item_code` and `item_to_manufacture` (the Work Order's production item):
a record whose two items are not of one template is refused; the record's `item_code` (fetched from the record's specification) is not read. A lot
record without an item is refused. Judged on every save, so at each workflow step; not in the save that takes a
stored certificate back to Draft.

The controllers' real `validate` runs on documents built without a database, as in `test_certificate_links_b2`."""

import unittest

import frappe

from amb_w_tds import certificate_rules as rules
from amb_w_tds.tests.test_certificate_links_b2 import Db, cert, save, site

BOTH = (("COA AMB", "MIX-1"), ("COA AMB2", "POWDER-1"))
LOT = "LOTE-1"
# Two templates and their variants (invented codes). MIX-1 and POWDER-1 are the Items of the B2 stand-in site.
TEMPLATES = {
	"MIX-1": "TEMPLATE-A",
	"MIX-1-LAB": "TEMPLATE-A",
	"POWDER-1": "TEMPLATE-B",
	"POWDER-1-LAB": "TEMPLATE-B",
}
ANOTHER = {"MIX-1": "POWDER-1-LAB", "POWDER-1": "MIX-1-LAB"}
NO_ITEM = "names no item (its Current Item Code and its Item to Manufacture are both empty)"


def lot(item, **kw):
	return {
		LOT: dict({"work_order_ref": "WO-1", "item_to_manufacture": item, "custom_batch_level": "1"}, **kw)
	}


def db(item, **kw):
	return Db(lots=lot(item, **kw), templates=dict(TEMPLATES))


def another(product, item):
	return (
		f"lot {LOT} is of item {item}; this certificate is for product {product}, "
		"which is neither that item nor of the same template."
	)


def stored_in(doctype, product, state, to, **kw):
	"""A stored certificate of `product` on the lot, in `state`, sent with the state `to`."""
	d = cert(
		doctype, product, new=False, batch_reference=LOT, before={rules.STATE_FIELD[doctype]: state}, **kw
	)
	d.__dict__[rules.STATE_FIELD[doctype]] = to
	return d


class TestTheLotIsOfTheCertificatesProduct(unittest.TestCase):
	def test_the_same_item_is_accepted(self):
		for doctype, product in BOTH:
			with self.subTest(doctype=doctype):
				self.assertIsNone(save(cert(doctype, product, batch_reference=LOT), db=db(product))[0])

	def test_an_item_of_the_same_template_is_accepted(self):
		"""Both variants of one template; the lot's item the template of the product; the product the template of the
		lot's item."""
		for doctype, product in BOTH:
			template = TEMPLATES[product]
			for lot_item, certified in (
				(f"{product}-LAB", product),
				(template, product),
				(product, template),
			):
				with self.subTest(doctype=doctype, lot_item=lot_item, product=certified):
					d = cert(doctype, product, batch_reference=LOT)
					d.product_item = certified
					with site(db=db(lot_item)):
						rules.refuse_lot_of_another_product(d)

	def test_an_item_of_another_template_is_refused_at_save_with_lot_item_and_product_named(self):
		for doctype, product in BOTH:
			for lot_item in (ANOTHER[product], TEMPLATES[ANOTHER[product]], "NOT-AN-ITEM"):
				with self.subTest(doctype=doctype, lot_item=lot_item):
					new = cert(doctype, product, batch_reference=LOT)
					refusal = save(new, db=db(lot_item))[0]
					self.assertEqual(
						refusal,
						f"{doctype} COA-1: {another(product, lot_item)} Nothing was saved. "
						"Choose a lot of this product, or make the certificate for the lot's item.",
					)

	def test_a_certificate_stored_before_the_rule_is_refused_at_every_save_and_step(self):
		"""Neither the lot nor the product changes in these saves: the rule does not wait for a change."""
		for doctype, product in BOTH:
			for state, to in (
				("Draft", "Draft"),
				("Draft", "Validated"),
				("Validated", "Validated"),
				("Validated", "Pending Supervisor"),
				("Pending Supervisor", "Pending Supervisor"),
				("Pending Supervisor", "Approved"),
			):
				with self.subTest(doctype=doctype, state=state, to=to):
					d = stored_in(doctype, product, state, to)
					self.assertIn(
						another(product, ANOTHER[product]), save(d, db=db(ANOTHER[product]))[0] or ""
					)
					agreed = stored_in(doctype, product, state, to)
					self.assertNotIn("is of item", save(agreed, db=db(product))[0] or "")

	def test_the_share_of_a_certificate_on_a_lot_of_another_product_is_refused(self):
		d = stored_in("COA AMB", "MIX-1", "Approved", "Certificate Shared", docstatus=1)
		with site(db=db("POWDER-1-LAB")):
			with self.assertRaises(frappe.ValidationError) as refused:
				rules.refuse_lot_of_another_product(d)
		self.assertIn(another("MIX-1", "POWDER-1-LAB"), str(refused.exception))

	def test_the_way_back_to_draft_is_not_judged(self):
		"""Reject (from Approved or Pending Supervisor), Return for correction, Reopen: the state becomes Draft. It
		withdraws a release, or reaches the state in which the lot and the product can be corrected."""
		for doctype, product in BOTH:
			for state in ("Approved", "Pending Supervisor", "Auto Approved"):
				with self.subTest(doctype=doctype, state=state):
					d = stored_in(doctype, product, state, "Draft")
					fake_db = db(ANOTHER[product])
					with site(db=fake_db):
						rules.refuse_lot_of_another_product(d)
					self.assertNotIn(("Batch AMB", LOT), fake_db.asked)

	def test_in_draft_the_save_that_corrects_it_passes(self):
		for doctype, product in BOTH:
			with self.subTest(doctype=doctype):
				corrected = cert(
					doctype, product, new=False, batch_reference=LOT, before={"batch_reference": "LOTE-0"}
				)
				self.assertIsNone(save(corrected, db=db(product))[0])

	def test_a_certificate_without_a_lot_or_without_a_product_reads_nothing(self):
		for doctype, product in BOTH:
			for values in ({"batch_reference": None}, {"batch_reference": LOT, "product_item": None}):
				with self.subTest(doctype=doctype, values=values):
					d = cert(doctype, product, **values)
					fake_db = db(ANOTHER[product])
					with site(db=fake_db):
						rules.refuse_lot_of_another_product(d)
					self.assertEqual(fake_db.asked, [])

	def test_a_lot_that_cannot_be_read_is_not_judged_here(self):
		"""`validate_batch_reference` of both controllers, which runs before, refuses a lot that does not exist."""
		d = cert("COA AMB", "MIX-1", batch_reference="GONE")
		with site(db=db("POWDER-1")):
			rules.refuse_lot_of_another_product(d)


class TestWhichFieldOfTheLotIsItsItem(unittest.TestCase):
	def test_a_lot_without_an_item_is_refused(self):
		for doctype, product in BOTH:
			for empty in (None, "", "  "):
				with self.subTest(doctype=doctype, empty=empty):
					refusal = save(cert(doctype, product, batch_reference=LOT), db=db(empty))[0]
					self.assertIn(f"{doctype} COA-1: lot {LOT} {NO_ITEM}", refusal or "")
					self.assertIn(f"a lot of product {product}", refusal)

	def test_either_field_alone_is_the_lots_item(self):
		for doctype, product in BOTH:
			with self.subTest(doctype=doctype):
				only_current = db(None, current_item_code=product)
				self.assertIsNone(save(cert(doctype, product, batch_reference=LOT), db=only_current)[0])
				wrong_current = db("", current_item_code=ANOTHER[product])
				self.assertIn(
					another(product, ANOTHER[product]),
					save(cert(doctype, product, batch_reference=LOT), db=wrong_current)[0] or "",
				)
				only_work_order_item = db(product, current_item_code=None)
				self.assertIsNone(
					save(cert(doctype, product, batch_reference=LOT), db=only_work_order_item)[0]
				)

	def test_two_items_of_different_templates_on_the_lot_are_refused_naming_both_fields(self):
		"""Review finding 2: the lot app reads the current item first, this app read the Work Order's item first;
		neither is guessed. Whichever of the two is the product, the record is refused."""
		for doctype, product in BOTH:
			for wo_item, current in ((ANOTHER[product], product), (product, ANOTHER[product])):
				with self.subTest(doctype=doctype, wo_item=wo_item):
					both = db(wo_item, current_item_code=current)
					said = save(cert(doctype, product, batch_reference=LOT), db=both)[0] or ""
					self.assertIn("names two items that are not of one template", said)
					self.assertIn(f"Current Item Code {current} and Item to Manufacture {wo_item}", said)
					self.assertIn(f"product {product}", said)

	def test_two_items_of_one_template_on_the_lot_are_one_family_and_judged_as_such(self):
		for doctype, product in BOTH:
			with self.subTest(doctype=doctype):
				same = db(product, current_item_code=product)
				self.assertIsNone(save(cert(doctype, product, batch_reference=LOT), db=same)[0])

	def test_the_specifications_item_code_on_the_lot_is_not_read(self):
		for doctype, product in BOTH:
			with self.subTest(doctype=doctype):
				by_item_code = db(None, item_code=product)
				self.assertIn(
					NO_ITEM, save(cert(doctype, product, batch_reference=LOT), db=by_item_code)[0] or ""
				)

	def test_the_fields_read_of_the_lot_record(self):
		"""`item_to_manufacture`, and `current_item_code` on a site whose lot records have it."""
		for has_field, fields in (
			(True, [rules.LOT_ITEM_FIELD, rules.LOT_CURRENT_ITEM_FIELD]),
			(False, [rules.LOT_ITEM_FIELD]),
		):
			with self.subTest(has_field=has_field):
				asked = []

				class Recording(Db):
					def get_value(self, doctype, name, fields, as_dict=False):
						asked.append((doctype, fields))
						return super().get_value(doctype, name, fields, as_dict=as_dict)

				with site(db=Recording(lots=lot("MIX-1")), level_field=has_field):
					self.assertEqual(rules.lot_items(LOT), ["MIX-1"])
				self.assertEqual(asked, [("Batch AMB", fields)])
		self.assertEqual(
			(rules.LOT_ITEM_FIELD, rules.LOT_CURRENT_ITEM_FIELD, rules.ITEM_TEMPLATE_FIELD),
			("item_to_manufacture", "current_item_code", "variant_of"),
		)


if __name__ == "__main__":
	unittest.main()
