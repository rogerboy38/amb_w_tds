"""Review of TASKS-433, finding 3 (item C.8), DB-free: a result or customers row saved by itself reads the stored
filler rows UNDER A LOCK, after the certificate's own row lock.

Two requests that fill the same certificate for the first time at once: the second waits for the certificate's row
lock. On a site without snapshot isolation a plain read then answers from the view the transaction opened earlier,
without the row the first request committed, so the second wrote a second row for the same user or a row with the
same `idx`. A locking read answers with what is committed now. Here the database is a stand-in whose plain read is
stale and whose locking read is current."""

import inspect
import unittest
from unittest import mock

import frappe

from amb_w_tds import certificate_rules as rules
from amb_w_tds import filler_role
from amb_w_tds.tests.test_certificate_rules_b1 import NOW, filler_rows_of, site

A, B = "first.a", "second.b"
BOTH = ("COA AMB", "COA AMB2")


def second_request(doctype, user, committed, stored_filler=None, seen_before=()):
	"""The request that waited: `committed` are the filler rows in the database when it gets the lock;
	`seen_before` is what a plain read of this transaction would still answer. -> (rows inserted, the calls in
	their order)."""
	calls = []
	with site(user=user, stored_filler_rows={(doctype, "COA-1"): committed}) as fake:

		def get_value(dt, name, fields, as_dict=False, for_update=False):
			calls.append(("certificate", dt, name, for_update))
			return frappe._dict(name=name, filled_by=stored_filler)

		locked = fake.db.get_values

		def get_values(dt, *a, **k):
			calls.append(("filler rows", dt, k.get("for_update")))
			return locked(dt, *a, **k)

		def plain(dt, **k):
			calls.append(("plain read", dt))
			return [frappe._dict(r) for r in seen_before]

		fake.db.get_value, fake.db.get_values, fake.get_all = get_value, get_values, plain
		fake.db.set_value = lambda *a, **k: calls.append(("write", *a))
		with mock.patch.object(filler_role, "held_now", lambda dt: "Quality User"):
			rules._note_filler_on_stored(doctype, "COA-1")
		return [(v["idx"], v["user"]) for v in fake.filler_rows_inserted], calls


class TestTwoFirstFillsAtOnce(unittest.TestCase):
	def test_the_same_user_twice_gets_one_row(self):
		"""The first request committed this user's row while the second waited: the second inserts nothing."""
		for doctype in BOTH:
			with self.subTest(doctype=doctype):
				inserted, _calls = second_request(doctype, A, filler_rows_of(A))
				self.assertEqual(inserted, [])

	def test_another_user_gets_the_next_idx(self):
		for doctype in BOTH:
			with self.subTest(doctype=doctype):
				inserted, _calls = second_request(doctype, B, filler_rows_of(A))
				self.assertEqual(inserted, [(2, B)])

	def test_the_stored_last_filler_whom_the_first_request_listed_gets_no_second_row(self):
		inserted, _calls = second_request("COA AMB", B, filler_rows_of("third.c", A), stored_filler=A)
		self.assertEqual(inserted, [(3, B)])

	def test_the_rows_are_read_under_a_lock_after_the_certificates_and_before_any_write(self):
		inserted, calls = second_request("COA AMB", B, filler_rows_of(A))
		self.assertEqual(
			calls,
			[
				("certificate", "COA AMB", "COA-1", True),
				("filler rows", "COA Filler", True),
				("write", "COA AMB", "COA-1", {"filled_by": B}),
			],
		)
		self.assertEqual(inserted, [(2, B)])
		src = inspect.getsource(rules._note_filler_on_stored)
		self.assertNotIn("get_all", src)
		self.assertEqual(src.count("for_update=True"), 2)

	def test_the_locking_read_asks_for_this_certificates_rows_in_their_order(self):
		with site(user=A) as fake:
			fake.db.get_value = lambda *a, **k: frappe._dict(name="COA-1", filled_by=None)
			fake.db.get_values = mock.Mock(return_value=[])
			with mock.patch.object(filler_role, "held_now", lambda dt: None):
				rules._note_filler_on_stored("COA AMB2", "COA-1")
		fake.db.get_values.assert_called_once_with(
			"COA Filler",
			{"parent": "COA-1", "parenttype": "COA AMB2", "parentfield": "fillers"},
			["user", "idx"],
			as_dict=True,
			order_by="idx asc",
			for_update=True,
		)
		self.assertEqual(
			[(v["idx"], v["user"], v["filled_on"]) for v in fake.filler_rows_inserted], [(1, A, NOW)]
		)

	def test_a_certificate_that_is_not_stored_reads_no_rows(self):
		with site(user=A) as fake:
			fake.db.get_value = lambda *a, **k: None
			fake.db.get_values = mock.Mock()
			rules._note_filler_on_stored("COA AMB", "COA-404")
		fake.db.get_values.assert_not_called()
		self.assertEqual(fake.filler_rows_locked, [])


if __name__ == "__main__":
	unittest.main()
