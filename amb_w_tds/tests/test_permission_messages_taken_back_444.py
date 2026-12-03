"""TASKS-444, second read (findings 1, 2 and 12), DB-free but with the REAL framework: Frappe's own
`frappe.has_permission`, `frappe.permissions.has_permission` (and its decorator `print_has_permission_check_logs`),
`frappe.throw`, `frappe.msgprint` and the response's message log. Only the database reads are stubbed (the
documents, the meta, the role and document permissions, the shares), as the second reader's probes did.

- Finding 1 (item N5): a certificate name the user may not read and a name that does not exist get the same
  exception, the same sentence AND the same message log. When the record-level check fails, the framework asks the
  doctype-level question again with `print_logs=True` and prints "does not have doctype access…" for a user without
  role read on the type; that message is taken back.
- Finding 2 (item A1): a successful preview for a user who may read the certificate and not the lot record carries
  no framework message; nor does one for a lot record that does not exist.
- Finding 12: under `frappe.flags.mute_messages` (where `msgprint` adds nothing) an earlier, unrelated message of
  the response is kept: what is taken back is exactly what the question added, not "the last message"."""

import unittest
from unittest import mock

import frappe
import frappe.permissions as perms

from amb_w_tds import certificate_rules as rules
from amb_w_tds.api import release_preview as api

BOTH = ("COA AMB", "COA AMB2")
LOT_SENTENCE = "Your user may not read lot record LOT-1, so this dialog cannot show what changes there."
EARLIER = {"message": "an earlier message of the same response"}
_MISSING = object()


def same(s, *args, **kwargs):
	return s


class RealFramework:
	"""The framework's permission and message functions over stand-in database reads. `read` maps a doctype to the
	role read the user holds on it (the same answer for every record of it); `stored` maps a name to its record."""

	def __init__(self, read, stored):
		self.read, self.stored = read, stored

	def get_doc(self, doctype, name, *args, **kwargs):
		doc = self.stored.get(name)
		if doc is None or doc.doctype != doctype:
			# as `Document.load_from_db` does for a name with no row
			frappe.throw(f"{doctype} {name} not found", frappe.DoesNotExistError(doctype=doctype))
		return doc

	def __enter__(self):
		self.saved = {
			key: getattr(frappe.local, key, _MISSING) for key in ("flags", "message_log", "session", "lang")
		}
		frappe.local.flags = frappe._dict()
		frappe.local.message_log = []
		frappe.local.session = frappe._dict(user="clerk.c")
		frappe.local.lang = "en"
		read = self.read
		self.patches = [
			mock.patch.object(
				frappe,
				"get_meta",
				side_effect=lambda dt, *a, **k: frappe._dict(name=dt, issingle=0, istable=0),
			),
			mock.patch.object(frappe, "is_table", return_value=False),
			mock.patch.object(frappe, "get_doc", side_effect=self.get_doc),
			mock.patch.object(frappe, "get_lazy_doc", side_effect=self.get_doc),
			mock.patch.object(frappe, "get_system_settings", return_value=0),
			mock.patch.object(
				perms, "get_doc_permissions", side_effect=lambda doc, **k: {"read": read.get(doc.doctype, 0)}
			),
			mock.patch.object(
				perms, "get_role_permissions", side_effect=lambda meta, **k: {"read": read.get(meta.name, 0)}
			),
			mock.patch.object(perms, "get_doctype_ptype_map", return_value={}),
			mock.patch("frappe.share.get_shared", return_value=[]),
			# translations and HTML cleaning read the site; the text is kept as written
			mock.patch.object(perms, "_", side_effect=same),
			mock.patch("frappe.utils.messages._", side_effect=same),
			mock.patch("frappe.utils.html_utils.clean_html", side_effect=lambda s: s),
			mock.patch.object(api, "_", side_effect=same),
			mock.patch.object(rules, "_", side_effect=same),
			# the certificate's own facts, read from the database
			mock.patch.object(rules, "held_rows", return_value=[]),
			mock.patch.object(rules, "approval_refused_for", return_value=None),
			mock.patch.object(api, "product_name", return_value=None),
		]
		for p in self.patches:
			p.start()
		return self

	def __exit__(self, *exc):
		for p in reversed(self.patches):
			p.stop()
		for key, value in self.saved.items():
			if value is _MISSING:
				if hasattr(frappe.local, key):
					delattr(frappe.local, key)
			else:
				setattr(frappe.local, key, value)


def certificate(doctype, name="COA-1", lot="LOT-1"):
	return frappe._dict(
		doctype=doctype,
		name=name,
		owner="author.a",
		docstatus=0,
		batch_reference=lot,
		overall_result="Pass",
		flags=frappe._dict(),
	)


LOT = frappe._dict(doctype=rules.LOT_DOCTYPE, name="LOT-1", owner="author.a", flags=frappe._dict())


def outcome(call):
	"""(exception type, its text, the message log's texts) of one call."""
	try:
		call()
	except Exception as e:
		return type(e), str(e), [m.get("message") for m in frappe.local.message_log]
	return None, None, [m.get("message") for m in frappe.local.message_log]


class TestTheFrameworkPrintsWithoutThrow(unittest.TestCase):
	"""The premise, against the real functions: a record-level read refused to a user without role read on the type
	puts a message in the log even when asked without `throw` (so a taking back is needed at all)."""

	def test_has_permission_without_throw_prints(self):
		with RealFramework({}, {"LOT-1": LOT}):
			self.assertFalse(frappe.has_permission(rules.LOT_DOCTYPE, "read", "LOT-1"))
			self.assertEqual(len(frappe.local.message_log), 1)
			self.assertIn("does not have doctype access", frappe.local.message_log[0]["message"])


class TestCertificateNameSameLog(unittest.TestCase):
	"""Finding 1 (item N5): unreadable and missing answer alike, the message log included."""

	def test_unreadable_and_missing_same_log(self):
		for doctype in BOTH:
			for ask in (api.withdrawal, api.approval, api.for_action):
				with self.subTest(doctype=doctype, ask=ask.__name__):
					with RealFramework({}, {"COA-1": certificate(doctype)}):
						unreadable = outcome(lambda: ask(doctype, "COA-1"))
					with RealFramework({}, {"COA-1": certificate(doctype)}):
						missing = outcome(lambda: ask(doctype, "COA-9"))
					sentence = (
						f"{doctype} COA-1: your user may not read this certificate, or it does not exist."
					)
					self.assertEqual(unreadable, (frappe.PermissionError, sentence, [sentence]))
					self.assertEqual(
						missing, (unreadable[0], unreadable[1].replace("COA-1", "COA-9"), [missing[1]])
					)

	def test_under_mute_messages_an_earlier_message_is_kept(self):
		"""Finding 12: `msgprint` adds nothing when muted, so "take back the last message" took the earlier one."""
		for doctype in BOTH:
			for name in ("COA-1", "COA-9"):
				with (
					self.subTest(doctype=doctype, name=name),
					RealFramework({}, {"COA-1": certificate(doctype)}),
				):
					frappe.local.message_log.append(dict(EARLIER))
					frappe.flags.mute_messages = True
					self.assertRaises(frappe.PermissionError, api.withdrawal, doctype, name)
					self.assertEqual(frappe.local.message_log, [EARLIER])

	def test_a_readable_certificate_is_served_with_no_message(self):
		for doctype in BOTH:
			with self.subTest(doctype=doctype), RealFramework({doctype: 1}, {"COA-1": certificate(doctype)}):
				self.assertEqual(api._certificate(doctype, "COA-1").name, "COA-1")
				self.assertEqual(frappe.local.message_log, [])


class TestPreviewWithoutLotReadCarriesNoMessage(unittest.TestCase):
	"""Finding 2 (item A1): the successful previews of a user who may read the certificate and not the lot."""

	def test_unreadable_lot_no_message_both_actions_both_types(self):
		for doctype in BOTH:
			for ask in (api.withdrawal, api.approval):
				with (
					self.subTest(doctype=doctype, ask=ask.__name__),
					RealFramework({doctype: 1}, {"COA-1": certificate(doctype), "LOT-1": LOT}),
				):
					answer = ask(doctype, "COA-1")
					self.assertEqual(answer["lot_not_readable"], LOT_SENTENCE)
					self.assertEqual(answer["records"], [])
					self.assertEqual(frappe.local.message_log, [])

	def test_missing_lot_record_same_answer_no_message(self):
		for doctype in BOTH:
			for ask in (api.withdrawal, api.approval):
				with (
					self.subTest(doctype=doctype, ask=ask.__name__),
					RealFramework({doctype: 1}, {"COA-1": certificate(doctype)}),
				):
					answer = ask(doctype, "COA-1")
					self.assertEqual(answer["lot_not_readable"], LOT_SENTENCE)
					self.assertEqual(frappe.local.message_log, [])

	def test_an_earlier_message_is_kept_muted_or_not(self):
		for mute in (False, True):
			for stored in ({"LOT-1": LOT}, {}):
				with (
					self.subTest(mute=mute, lot_exists=bool(stored)),
					RealFramework({"COA AMB2": 1}, dict(stored, **{"COA-1": certificate("COA AMB2")})),
				):
					frappe.local.message_log.append(dict(EARLIER))
					frappe.flags.mute_messages = mute
					self.assertEqual(api.lot_not_readable("LOT-1"), LOT_SENTENCE)
					self.assertEqual(frappe.local.message_log, [EARLIER])

	def test_lot_readable_everything_as_before_no_message(self):
		preview = {"becomes": "Pending", "outcome": "o", "records": [{"record": "LOT-1", "level": 1}]}
		asked = []
		with (
			RealFramework(
				{"COA AMB2": 1, rules.LOT_DOCTYPE: 1}, {"COA-1": certificate("COA AMB2"), "LOT-1": LOT}
			),
			mock.patch.object(
				rules, "_find_spc", lambda f: ((lambda *a, **k: asked.append(f) or preview), None, None)
			),
			mock.patch.object(rules, "standing_certificates", return_value=[]),
			mock.patch.object(rules, "what_it_gave", return_value=(rules.RELEASED, "Passed")),
			mock.patch.object(rules, "withdrawal_effect", return_value="effect"),
		):
			answer = api.withdrawal("COA AMB2", "COA-1")
			self.assertIsNone(answer["lot_not_readable"])
			self.assertEqual(asked, [api.PREVIEW_WITHDRAWAL])
			self.assertEqual((answer["becomes"], answer["released"]), ("Pending", True))
			self.assertEqual(frappe.local.message_log, [])


class TestHoldsPrintsNothing(unittest.TestCase):
	"""`holds`, asked of a certificate the user cannot write and whose type the user holds no role read on (a user
	who reads it through a share, say): False, and nothing in the log."""

	def test_refused_without_a_message(self):
		with RealFramework({}, {"COA-1": certificate("COA AMB2")}):
			self.assertFalse(api.holds(certificate("COA AMB2"), "write"))
			self.assertEqual(frappe.local.message_log, [])
