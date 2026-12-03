"""TASKS-427 item B.6 (decision 470), DB-free, with the Raven API stood in for: the share post, and the short post
at each lot release and each withdrawal by a certificate.

The module is run as the framework runs it: its doc events with the document (they only queue a job for after the
commit), then the stand-in site commits and runs the job (`certificate_posts.send`), which finds the channel and
the bot and sends through the bot's `send_message`."""

import contextlib
import csv
import importlib
import inspect
import json
import os
import types
import unittest
from unittest import mock

import frappe

from amb_w_tds import certificate_posts as posts
from amb_w_tds import certificate_rules as rules

PKG = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
BOTH = ("COA AMB", "COA AMB2")
USER = "user-17"  # the session user's id; no post may carry it
WORKFLOW = {
	"COA AMB": [
		("Pending Supervisor", "Approve", "Approved", "Quality Manager"),
		("Approved", "Reject", "Draft", "Quality Manager"),
		("Approved", "Submit for Sales Approval", "Certificate Shared", "Sales Manager"),
		("Approved", "Submit for Sales Approval", "Certificate Shared", "Marketing Manager"),
		("Approved", "Submit for Sales Approval", "Certificate Shared", "Quality Manager"),
		("Certificate Shared", "Cancel", "Cancelled", "Quality Manager"),
	],
	"COA AMB2": [
		("Pending Supervisor", "Approve", "Approved", "Quality Manager"),
		("Approved", "Reject", "Draft", "Quality Manager"),
	],
}


class Certificate(dict):
	def __init__(self, before=None, new=False, **values):
		super().__init__(values)
		self._before, self._new = before, new

	def __getattr__(self, key):
		try:
			return self[key]
		except KeyError:
			raise AttributeError(key)

	def is_new(self):
		return self._new

	def get_doc_before_save(self):
		return self._before


def certificate(doctype="COA AMB", state="Approved", before="Pending Supervisor", docstatus=0, **kw):
	values = dict(
		doctype=doctype,
		name="CERT-1",
		docstatus=docstatus,
		product_item="P-0307",
		item_name=None,
		batch_reference="LOT-1",
		overall_result="Pass",
		approval_date="2026-11-30",  # TASKS-438 item E.6: the share post says it
	)
	values.update(kw)
	stored = None
	if before:
		stored = Certificate(**dict(values, docstatus=1 if before == "Certificate Shared" else 0))
		stored[rules.STATE_FIELD[doctype]] = before
	doc = Certificate(before=stored, **values)
	doc[rules.STATE_FIELD[doctype]] = state
	return doc


class Bot:
	def __init__(self, name, fails=None):
		self.name, self.fails, self.sent = name, fails, []

	def send_message(self, **kw):
		if self.fails:
			raise self.fails
		self.sent.append(kw)
		return "message-id"


class Unread:
	"""The site's configuration file on a stand-in site that sets no key: reading it at all is a failure."""

	def __getattr__(self, key):
		raise AssertionError(f"site_config is read: {key}")


class Site:
	"""A site with Raven, as the module asks it."""

	def __init__(
		self,
		installed=True,
		settings=None,
		notifications=(),
		roles=("Quality Manager",),
		language="en",
		conf=None,
	):
		self.installed, self.roles, self.language = installed, list(roles), language
		# TASKS-433 item C.7 (decision 495): the bot and the channels are fields of TDS Settings, as stored in the
		# Single's rows; `conf` is the site's site_config.json, which is no longer read
		self.settings = dict(settings or {})
		self.conf = Unread() if conf is None else frappe._dict(conf)
		self.notifications = [frappe._dict(n) for n in notifications]
		self.channels = {"raven-quality": "quality", "raven-sales": "sales", "raven-other": "other"}
		self.bots = {"quality-bot": Bot("quality-bot"), "site-bot": Bot("site-bot")}
		self.lot_status = {"LOT-1": "Passed"}
		self.gave = {"LOT-0": (rules.RELEASED, "Passed"), "LOT-1": (rules.RELEASED, "Passed")}
		self.item_names = {"P-0307": "Powder 200X"}
		self.callbacks, self.jobs, self.lines = [], [], []
		self.log_error, self.msgprint, self.throw = mock.Mock(), mock.Mock(), mock.Mock()
		self.enqueue_fails = None
		self.session = frappe._dict(user=USER)
		self.db = types.SimpleNamespace(
			get_value=self.get_value,
			get_single_value=lambda doctype, field: self.language,
			get_singles_dict=self.get_singles_dict,
			exists=self.exists,
			after_commit=types.SimpleNamespace(add=self.callbacks.append),
			rollback=mock.Mock(),
		)

	# the framework, as far as the module uses it
	def exists(self, doctype, name):
		# review of TASKS-433, finding 8: a bot named in the settings is looked up before it is used
		assert doctype in (posts.CHANNEL_DOCTYPE, posts.BOT_DOCTYPE), doctype
		return name in (self.channels if doctype == posts.CHANNEL_DOCTYPE else self.bots)

	def get_installed_apps(self):
		return ["frappe", "erpnext", "amb_w_tds"] + ([posts.RAVEN_APP] if self.installed else [])

	def get_roles(self, user=None):
		return list(self.roles)

	def get_singles_dict(self, doctype):
		assert doctype == posts.SETTINGS == "TDS Settings", doctype
		return frappe._dict(self.settings)

	def get_value(self, doctype, name, field=None, **kw):
		if doctype == "Workflow":
			return name["document_type"]
		if doctype == "Item":
			return self.item_names.get(name)
		if doctype == rules.LOT_DOCTYPE:
			assert field == posts.LOT_STATUS_FIELD, field
			return self.lot_status.get(name)
		raise AssertionError((doctype, name, field))

	def get_cached_doc(self, doctype, name):
		assert doctype == "Workflow", doctype
		return frappe._dict(
			transitions=[
				frappe._dict(state=s, action=a, next_state=n, allowed=r) for s, a, n, r in WORKFLOW[name]
			]
		)

	def get_all(self, doctype, filters=None, fields=None, pluck=None, **kw):
		if doctype == posts.NOTIFICATION:
			return [
				frappe._dict({f: n.get(f) for f in fields})
				for n in self.notifications
				if all(n.get(k) == v for k, v in filters.items())
			]
		if doctype == posts.NOTIFICATION_RECIPIENTS:
			record = next(n for n in self.notifications if n.name == filters["parent"])
			return [
				r["value"]
				for r in record.get("recipients", [])
				if (r["channel_type"], r["variable_type"])
				== (filters["channel_type"], filters["variable_type"])
			]
		if doctype == posts.CHANNEL_DOCTYPE:
			return [c for c, name in self.channels.items() if name == filters["channel_name"]]
		raise AssertionError(doctype)

	def get_doc(self, doctype, name):
		assert doctype == posts.BOT_DOCTYPE, doctype
		return self.bots[name]

	def enqueue(self, method, queue=None, **kwargs):
		if self.enqueue_fails:
			raise self.enqueue_fails
		self.jobs.append((method, queue, kwargs))

	def logger(self, name):
		assert name == posts.LOG, name
		# only `error`: a line at a lower level is not written at a site's default configuration (site defect 4,
		# tests/test_post_log_line_is_written_427.py), and here it would be an AttributeError, so no line
		return types.SimpleNamespace(error=self.lines.append)

	# what the tests do
	@contextlib.contextmanager
	def running(self):
		# TASKS-438 item E.6: the site's date format, here day/month/year
		with (
			mock.patch.multiple(
				posts, frappe=self, _=lambda text, lang=None, context=None: text, formatdate=site_date
			),
			# review of TASKS-438, finding 1: what the lot record says of the certificate, when the withdrawal kept
			# no answer of its own on the document (`posts.withdrawal_found`); here, it had released it
			mock.patch.object(rules, "what_it_gave", self.what_it_gave),
		):
			yield

	def what_it_gave(self, doc, lot):
		return self.gave.get(lot, (None, None)) if lot else (None, None)

	def event(self, name, doc):
		with self.running():
			return getattr(posts, name)(doc, name)

	def commit(self):
		with self.running():
			for callback in self.callbacks:
				callback()
		self.callbacks.clear()

	def work(self):
		"""Run the queued jobs as the worker does. -> the messages sent, as (bot, channel, text)."""
		with self.running():
			for method, _queue, kwargs in self.jobs:
				assert method == posts.SEND
				posts.send(**kwargs)
		self.jobs.clear()
		return self.sent()

	def sent(self):
		return [(bot.name, m["channel_id"], m["text"]) for bot in self.bots.values() for m in bot.sent]

	def posted(self, name, doc):
		self.event(name, doc)
		self.commit()
		return self.work()


def site_date(value):
	"""`frappe.utils.formatdate` on a site whose date format is dd/mm/yyyy (no site here)."""
	year, month, day = str(value).split("-")
	return f"{day}/{month}/{year}"


CONFIGURED = {
	posts.BOT_FIELD: "quality-bot",
	"coa_quality_raven_channel": "raven-quality",
	"coa_share_raven_channel": "raven-sales",
}


def site_notification(enabled=1, channels=("raven-quality",), **kw):
	"""The site's own share post, as Raven stores it."""
	record = dict(
		name="NOTIFICATION-1",
		document_type="COA AMB",
		send_alert_on="Submit",
		enabled=enabled,
		sender="site-bot",
		modified="2026-11-01 10:00:00",
		recipients=[dict(channel_type="Channel", variable_type="Static", value=c) for c in channels],
	)
	record.update(kw)
	return record


SHARE_TEXT = "<p>Certificate shared: COA AMB CERT-1</p><p>Product: P-0307 (Powder 200X)</p><p>Lot record: LOT-1</p><p>Result: Pass</p><p>Release date: 30/11/2026</p>"
RELEASE_TEXT = "Lot record LOT-1: quality status Passed, by the approval of {0} CERT-1 (result Pass). Approved by the role Quality Manager."
WITHDRAWAL_TEXT = "Lot record LOT-1: quality status Pending, after the release by {0} CERT-1 was withdrawn. Withdrawn by the role Quality Manager."


class TestTheTexts(unittest.TestCase):
	def test_the_share_post_shows_certificate_product_code_and_name_lot_and_result(self):
		site = Site(settings=CONFIGURED, roles=("Sales Manager",))
		share = certificate(state="Certificate Shared", before="Approved", docstatus=1)
		self.assertEqual(site.posted("on_submit", share), [("quality-bot", "raven-sales", SHARE_TEXT)])

	def test_the_products_name_is_the_items_and_the_certificates_copy_only_without_it(self):
		site = Site(settings=CONFIGURED)
		site.item_names.clear()
		share = certificate(
			state="Certificate Shared", before="Approved", docstatus=1, item_name="Copied name"
		)
		self.assertIn("<p>Product: P-0307 (Copied name)</p>", site.posted("on_submit", share)[0][2])
		share = certificate(state="Certificate Shared", before="Approved", docstatus=1)
		self.assertIn("<p>Product: P-0307</p>", site.posted("on_submit", share)[1][2])

	def test_a_share_without_a_lot_or_a_product_says_none(self):
		site = Site(settings=CONFIGURED)
		share = certificate(
			state="Certificate Shared",
			before="Approved",
			docstatus=1,
			batch_reference=None,
			product_item=None,
		)
		self.assertEqual(
			site.posted("on_submit", share)[0][2],
			"<p>Certificate shared: COA AMB CERT-1</p><p>Product: none</p><p>Lot record: none</p><p>Result: Pass</p>"
			"<p>Release date: 30/11/2026</p>",
		)

	def test_a_lot_release_says_lot_new_status_certificate_and_the_role(self):
		for doctype in BOTH:
			site = Site(settings=CONFIGURED)
			sent = site.posted("on_update", certificate(doctype))
			self.assertEqual(sent, [("quality-bot", "raven-quality", RELEASE_TEXT.format(doctype))])

	def test_the_status_is_the_lots_after_the_lot_app_wrote_it(self):
		"""Worst result wins in the lot app: the post says what the lot record holds, not what this result maps to."""
		site = Site(settings=CONFIGURED)
		site.lot_status["LOT-1"] = "Hold"
		text = site.posted("on_update", certificate())[0][2]
		self.assertIn("quality status Hold,", text)
		self.assertIn("(result Pass)", text)

	def test_a_withdrawal_by_reject_and_by_cancel_say_the_lot_is_back(self):
		for doctype in BOTH:
			site = Site(settings=CONFIGURED)
			site.lot_status["LOT-1"] = "Pending"
			reject = certificate(doctype, state="Draft", before="Approved")
			self.assertEqual(
				site.posted("on_update", reject),
				[("quality-bot", "raven-quality", WITHDRAWAL_TEXT.format(doctype))],
			)
		site = Site(settings=CONFIGURED)
		site.lot_status["LOT-1"] = "Pending"
		cancel = certificate(state="Cancelled", before="Certificate Shared", docstatus=2)
		self.assertEqual(
			site.posted("on_cancel", cancel),
			[("quality-bot", "raven-quality", WITHDRAWAL_TEXT.format("COA AMB"))],
		)

	def test_the_withdrawal_names_the_lot_the_certificate_named_when_it_was_approved(self):
		site = Site(settings=CONFIGURED)
		site.lot_status["LOT-0"] = "Pending"
		reject = certificate(state="Draft", before="Approved")
		reject._before["batch_reference"] = "LOT-0"
		self.assertIn("Lot record LOT-0: quality status Pending,", site.posted("on_update", reject)[0][2])

	def test_every_value_is_escaped(self):
		site = Site(settings=CONFIGURED)
		site.item_names["P-0307"] = "<b>Powder</b> & more"
		share = certificate(state="Certificate Shared", before="Approved", docstatus=1, name="CERT-<1>")
		text = site.posted("on_submit", share)[0][2]
		self.assertIn("COA AMB CERT-&lt;1&gt;</p>", text)
		self.assertIn("(&lt;b&gt;Powder&lt;/b&gt; &amp; more)", text)
		self.assertEqual(text.count("<"), 10)  # the five paragraphs of the post itself, opened and closed

	def test_the_message_is_linked_to_the_certificate(self):
		site = Site(settings=CONFIGURED)
		site.posted("on_update", certificate("COA AMB2"))
		message = site.bots["quality-bot"].sent[0]
		self.assertEqual((message["link_doctype"], message["link_document"]), ("COA AMB2", "CERT-1"))

	def test_the_texts_are_in_spanish_in_the_sites_language(self):
		with open(os.path.join(PKG, "translations", "es.csv"), encoding="utf8", newline="") as f:
			spanish = {line[0]: line[1] for line in csv.reader(f) if len(line) > 1}
		asked = []

		def translate(text, lang=None, context=None):
			asked.append(lang)
			return spanish.get(text, text)

		facts = dict(
			doctype="COA AMB",
			name="CERT-1",
			product="P-0307",
			product_name="Polvo",
			lot="LOT-1",
			result="Pass",
			approval_date="2026-11-30",
		)
		with mock.patch.object(posts, "_", translate), mock.patch.object(posts, "formatdate", site_date):
			share = posts.text_of(dict(facts, kind=posts.SHARED), "es")
			release = posts.text_of(dict(facts, kind=posts.RELEASED, status="Passed", role=None), "es")
			withdrawal = posts.text_of(
				dict(facts, kind=posts.WITHDRAWN, status=None, role="Quality Manager"), "es"
			)
		self.assertEqual(
			share,
			"<p>Certificado compartido: COA AMB CERT-1</p><p>Producto: P-0307 (Polvo)</p><p>Registro de lote: LOT-1</p><p>Resultado: Pass</p>"
			"<p>Fecha de liberación: 30/11/2026</p>",
		)
		self.assertEqual(
			release,
			"Registro de lote LOT-1: estado de calidad Passed, por la aprobación de COA AMB CERT-1 (resultado Pass). Aprobado por el rol un rol fuera del flujo de trabajo.",
		)
		self.assertEqual(
			withdrawal,
			"Registro de lote LOT-1: estado de calidad desconocido, tras retirarse la liberación dada por COA AMB CERT-1. Retirada por el rol Quality Manager.",
		)
		self.assertEqual(set(asked), {"es"})

	def test_the_job_asks_the_sites_language(self):
		site = Site(settings=CONFIGURED, language="es")
		site.event("on_update", certificate())
		site.commit()
		with mock.patch.object(posts, "text_of", mock.Mock(return_value="text")) as text_of:
			site.work()
		self.assertEqual(text_of.call_args.args[1], "es")


class TestTheShareTextKeepsItsFourLinesInRaven(unittest.TestCase):
	"""Seen on a site with the real Raven: it removes every empty `br` or `p` at the end of a message until it
	meets a tag with content. A text whose only tags are line breaks loses all of them and arrives as one
	run-on line. The rule is applied here as Raven applies it (the tags walked from the end)."""

	@staticmethod
	def as_raven_stores_it(text):
		from bs4 import BeautifulSoup

		soup = BeautifulSoup(text, "html.parser")
		tags = soup.find_all(True)
		tags.reverse()
		for tag in tags:
			if tag.name in ["br", "p"] and not tag.contents:
				tag.extract()
			else:
				break
		return soup

	def test_four_parts_four_paragraphs_after_the_cleaning(self):
		stored = self.as_raven_stores_it(SHARE_TEXT)
		self.assertEqual(
			[p.get_text() for p in stored.find_all("p")],
			[
				"Certificate shared: COA AMB CERT-1",
				"Product: P-0307 (Powder 200X)",
				"Lot record: LOT-1",
				"Result: Pass",
				"Release date: 30/11/2026",
			],
		)
		self.assertEqual(str(stored), SHARE_TEXT)

	def test_the_rule_is_the_one_that_ate_line_breaks(self):
		joined = "Certificate shared: X<br>Product: Y<br>Lot record: Z<br>Result: Pass"
		self.assertNotIn("<br", str(self.as_raven_stores_it(joined)))

	def test_no_part_is_joined_by_a_line_break(self):
		self.assertNotIn("<br", SHARE_TEXT)
		self.assertEqual(SHARE_TEXT.count("<p>"), 5)


class TestByWhomIsARole(unittest.TestCase):
	def role(self, roles, doc=None):
		site = Site(settings=CONFIGURED, roles=roles)
		site.event("on_update", doc or certificate())
		site.commit()
		return site.jobs[0][2]["facts"]["role"], site.work()[0][2]

	def test_the_role_of_the_workflow_step_that_the_user_holds(self):
		role, text = self.role(("Employee", "Quality Manager", "System Manager"))
		self.assertEqual(role, "Quality Manager")
		self.assertTrue(text.endswith("Approved by the role Quality Manager."))

	def test_the_first_of_the_steps_roles_in_the_workflows_order(self):
		site = Site(settings=CONFIGURED, roles=("Quality Manager", "Marketing Manager"))
		site.event("on_submit", certificate(state="Certificate Shared", before="Approved", docstatus=1))
		site.commit()
		self.assertEqual(site.jobs[0][2]["facts"]["role"], "Marketing Manager")

	def test_without_a_role_of_the_step_a_known_role_then_no_role(self):
		self.assertEqual(self.role(("Employee", "System Manager", "Quality User"))[0], "Quality User")
		self.assertEqual(self.role(("Employee", "System Manager"))[0], "System Manager")
		role, text = self.role(("Employee",))
		self.assertIsNone(role)
		self.assertTrue(text.endswith("Approved by the role a role outside the workflow."))

	def test_no_post_carries_the_users_id_or_reads_a_name(self):
		site = Site(settings=CONFIGURED)
		for name, doc in (
			("on_update", certificate()),
			("on_update", certificate(state="Draft", before="Approved")),
			("on_submit", certificate(state="Certificate Shared", before="Approved", docstatus=1)),
			("on_cancel", certificate(state="Cancelled", before="Certificate Shared", docstatus=2)),
		):
			doc.update(approved_by=USER, filled_by=USER, owner=USER, modified_by=USER, signed_by=USER)
			site.event(name, doc)
		site.commit()
		self.assertEqual(len(site.jobs), 4)
		for _method, _queue, kwargs in site.jobs:
			self.assertNotIn(USER, [str(v) for v in kwargs["facts"].values()])
		for _bot, _channel, text in site.work():
			self.assertNotIn(USER, text)
		source = inspect.getsource(posts)
		for reads_a_person in (
			"session.user",
			"full_name",
			"approved_by",
			"filled_by",
			"modified_by",
			"owner",
		):
			self.assertNotIn(reads_a_person, source.split('"""', 2)[2], reads_a_person)


class TestWhichSavesPost(unittest.TestCase):
	def queued(self, name, doc, **kw):
		site = Site(settings=CONFIGURED, **kw)
		site.event(name, doc)
		before_commit = (len(site.jobs), len(site.callbacks))
		site.commit()
		return before_commit, [job[2]["facts"]["kind"] for job in site.jobs]

	def test_nothing_is_queued_before_the_commit(self):
		before_commit, kinds = self.queued("on_update", certificate())
		self.assertEqual(before_commit, (0, 1))
		self.assertEqual(kinds, [posts.RELEASED])

	def test_the_job_goes_to_the_short_queue_with_the_facts_only(self):
		site = Site(settings=CONFIGURED)
		site.event("on_update", certificate())
		site.commit()
		method, queue, kwargs = site.jobs[0]
		self.assertEqual(
			(method, queue, list(kwargs)), ("amb_w_tds.certificate_posts.send", "short", ["facts"])
		)
		self.assertEqual(
			kwargs["facts"],
			{
				"kind": "released",
				"doctype": "COA AMB",
				"name": "CERT-1",
				"product": "P-0307",
				"product_name": "Powder 200X",
				"lot": "LOT-1",
				"status": "Passed",
				"result": "Pass",
				"role": "Quality Manager",
				"approval_date": "2026-11-30",  # TASKS-438 item E.6: as text
			},
		)

	def test_a_save_that_neither_approves_nor_withdraws_posts_nothing(self):
		for doctype in BOTH:
			for state, before in (
				("Draft", "Draft"),
				("Pending Supervisor", "Validated"),
				("Approved", "Approved"),
				("Draft", "Pending Supervisor"),
			):
				self.assertEqual(
					self.queued("on_update", certificate(doctype, state=state, before=before))[1], []
				)
		share = certificate(state="Certificate Shared", before="Approved", docstatus=1)
		self.assertEqual(self.queued("on_update", share)[1], [])  # the share's own post is `on_submit`'s

	def test_a_certificate_without_a_lot_has_no_lot_post(self):
		for doctype in BOTH:
			self.assertEqual(self.queued("on_update", certificate(doctype, batch_reference=None))[1], [])
			reject = certificate(doctype, state="Draft", before="Approved", batch_reference=None)
			self.assertEqual(self.queued("on_update", reject)[1], [])
		cancel = certificate(
			state="Cancelled", before="Certificate Shared", docstatus=2, batch_reference=None
		)
		self.assertEqual(self.queued("on_cancel", cancel)[1], [])

	def test_a_new_certificate_saved_as_approved_is_a_release(self):
		new = certificate(before=None)
		new._new = True
		self.assertEqual(self.queued("on_update", new)[1], [posts.RELEASED])

	def test_another_document_type_posts_nothing(self):
		other = Certificate(doctype="Batch AMB", name="LOT-1", docstatus=0, batch_reference="LOT-1")
		for name in ("on_update", "on_cancel", "on_submit"):
			site = Site(settings=CONFIGURED)
			site.event(name, other)
			# not judged at all: nothing queued, and no "not sent" line either
			self.assertEqual((site.callbacks, site.lines), ([], []), name)
		internal = certificate("COA AMB2", state="Approved", before="Approved")
		for name in ("on_cancel", "on_submit"):
			self.assertEqual(self.queued(name, internal)[1], [], name)

	def test_the_events_are_registered(self):
		hooks = importlib.import_module("amb_w_tds.hooks")
		events = hooks.doc_events
		for name in ("on_update", "on_cancel", "on_submit"):
			self.assertIn(f"amb_w_tds.certificate_posts.{name}", events["COA AMB"][name])
		self.assertEqual(events["COA AMB2"]["on_update"], ["amb_w_tds.certificate_posts.on_update"])
		# after the app's own steps of the same event: the lot and the Item are written first
		for name in ("on_update", "on_cancel", "on_submit"):
			self.assertEqual(events["COA AMB"][name][-1], f"amb_w_tds.certificate_posts.{name}")


class TestWhereThePostGoes(unittest.TestCase):
	def test_the_settings_name_the_bot_and_one_channel_per_kind(self):
		site = Site(settings=CONFIGURED)
		site.posted("on_update", certificate())
		site.posted("on_submit", certificate(state="Certificate Shared", before="Approved", docstatus=1))
		self.assertEqual(
			[(bot, channel) for bot, channel, _text in site.sent()],
			[("quality-bot", "raven-quality"), ("quality-bot", "raven-sales")],
		)

	def test_a_channel_may_be_named_by_its_channel_name(self):
		site = Site(settings=dict(CONFIGURED, coa_quality_raven_channel="quality"))
		self.assertEqual(site.posted("on_update", certificate())[0][1], "raven-quality")

	def test_without_settings_the_bot_and_channels_of_the_sites_share_notification(self):
		for enabled in (1, 0):
			site = Site(notifications=[site_notification(enabled, channels=("raven-quality", "raven-other"))])
			sent = site.posted("on_update", certificate())
			self.assertEqual(
				[(bot, channel) for bot, channel, _text in sent],
				[("site-bot", "raven-quality"), ("site-bot", "raven-other")],
				enabled,
			)

	def test_only_static_channel_recipients_of_the_submit_notification_of_coa_amb_count(self):
		notifications = [
			site_notification(name="N-update", send_alert_on="Update", channels=("raven-sales",)),
			site_notification(name="N-other", document_type="COA AMB2", channels=("raven-sales",)),
			site_notification(
				name="N-share",
				recipients=[
					dict(channel_type="User", variable_type="Static", value="raven-sales"),
					dict(channel_type="Channel", variable_type="DocField", value="owner"),
					dict(channel_type="Channel", variable_type="Jinja", value="{{ doc.name }}"),
					dict(channel_type="Channel", variable_type="Static", value="raven-other"),
				],
			),
		]
		site = Site(notifications=notifications)
		self.assertEqual(
			[m[:2] for m in site.posted("on_update", certificate())], [("site-bot", "raven-other")]
		)

	def test_the_enabled_notification_first_then_the_one_changed_last(self):
		notifications = [
			site_notification(0, name="N-off", channels=("raven-sales",), modified="2026-11-30 10:00:00"),
			site_notification(1, name="N-old", channels=("raven-other",), modified="2026-10-01 10:00:00"),
			site_notification(1, name="N-new", channels=("raven-quality",), modified="2026-11-01 10:00:00"),
		]
		site = Site(notifications=notifications)
		self.assertEqual([m[1] for m in site.posted("on_update", certificate())], ["raven-quality"])

	def test_a_field_wins_over_the_notification_each_by_itself(self):
		record = site_notification(0, channels=("raven-other",))
		site = Site(settings={"coa_quality_raven_channel": "raven-quality"}, notifications=[record])
		self.assertEqual(
			[m[:2] for m in site.posted("on_update", certificate())], [("site-bot", "raven-quality")]
		)
		site = Site(settings={posts.BOT_FIELD: "quality-bot"}, notifications=[record])
		self.assertEqual(
			[m[:2] for m in site.posted("on_update", certificate())], [("quality-bot", "raven-other")]
		)

	def test_the_share_channel_empty_and_the_quality_channel_set(self):
		"""Each field by itself: the share post does not go to the Quality channel. It goes to the channels of the
		site's (disabled) share notification, and nowhere when there is none (one log line)."""
		filled = {posts.BOT_FIELD: "quality-bot", "coa_quality_raven_channel": "raven-quality"}
		shared = dict(state="Certificate Shared", before="Approved", docstatus=1)
		site = Site(settings=filled, notifications=[site_notification(0, channels=("raven-other",))])
		self.assertEqual(
			[m[:2] for m in site.posted("on_submit", certificate(**shared))], [("quality-bot", "raven-other")]
		)
		site = Site(settings=filled)
		self.assertEqual(site.posted("on_submit", certificate(**shared)), [])
		self.assertEqual(len(site.lines), 1)
		self.assertIn(
			"TDS Settings coa_share_raven_channel is empty; no Raven Document Notification", site.lines[0]
		)
		self.assertIn("'bot': 'TDS Settings coa_raven_bot'", site.lines[0])
		# and the lot posts of that site go to the Quality channel
		self.assertEqual(
			[m[:2] for m in site.posted("on_update", certificate())], [("quality-bot", "raven-quality")]
		)

	def test_the_site_config_keys_are_no_longer_read(self):
		"""TASKS-433 item C.7 (decision 495): the keys set, TDS Settings empty: the keys are ignored."""
		keys = {
			"coa_raven_bot": "quality-bot",
			"coa_quality_raven_channel": "raven-quality",
			"coa_share_raven_channel": "raven-sales",
		}
		site = Site(conf=keys)
		self.assertEqual(site.posted("on_update", certificate()), [])
		shared = certificate(state="Certificate Shared", before="Approved", docstatus=1)
		self.assertEqual(site.posted("on_submit", shared), [])
		self.assertEqual(len(site.lines), 2)
		for line in site.lines:
			self.assertIn("no Raven bot or channel is configured", line)
		# with the notification of the site they fall back to it, not to the keys
		site = Site(conf=keys, notifications=[site_notification(0, channels=("raven-other",))])
		self.assertEqual(
			[m[:2] for m in site.posted("on_update", certificate())], [("site-bot", "raven-other")]
		)
		# nothing of the module reads the configuration file: every other test here runs on a stand-in site whose
		# file refuses to be read (`Unread`)
		with self.assertRaises(AssertionError):
			Unread().get("coa_raven_bot")
		self.assertNotIn("frappe.conf", inspect.getsource(posts))
		self.assertFalse(hasattr(posts, "BOT_KEY") or hasattr(posts, "CHANNEL_KEY"))

	def test_the_settings_are_read_as_stored_without_a_permission(self):
		site = Site(
			settings={posts.BOT_FIELD: " quality-bot ", "coa_quality_raven_channel": "", "other": "x"}
		)
		with site.running():
			self.assertEqual(
				posts.settings(),
				{
					"coa_raven_bot": "quality-bot",
					"coa_share_raven_channel": None,
					"coa_quality_raven_channel": None,
				},
			)
		src = inspect.getsource(posts.settings)
		self.assertIn("frappe.db.get_singles_dict(SETTINGS)", src)
		for word in ("get_doc", "get_single(", "get_cached_doc", "has_permission", "check_permission"):
			self.assertNotIn(word, src)

	def test_the_three_fields_are_data_fields_in_one_section_of_the_settings(self):
		"""Data, not Link: the settings are shipped to sites without Raven, where a Link to a Raven DocType has no
		target."""
		path = os.path.join(PKG, "amb_w_tds", "doctype", "tds_settings", "tds_settings.json")
		with open(path, encoding="utf-8") as f:
			meta = json.load(f)
		self.assertEqual(meta["issingle"], 1)
		fields = sorted(meta["fields"], key=lambda field: field["idx"])
		self.assertEqual([field["idx"] for field in fields], list(range(1, len(fields) + 1)))
		self.assertEqual(
			[(field["fieldname"], field["fieldtype"]) for field in fields[-4:]],
			[
				("coa_raven_section", "Section Break"),
				(posts.BOT_FIELD, "Data"),
				(posts.CHANNEL_FIELD[posts.RELEASED], "Data"),
				(posts.CHANNEL_FIELD[posts.SHARED], "Data"),
			],
		)
		self.assertEqual(posts.CHANNEL_FIELD[posts.WITHDRAWN], posts.CHANNEL_FIELD[posts.RELEASED])
		for field in fields[-4:]:
			self.assertTrue(field["label"] and field["description"], field["fieldname"])
			self.assertFalse(field["reqd"] or field["hidden"] or field["read_only"] or field["options"])
		for field in meta["fields"]:
			self.assertFalse(
				field["fieldtype"] == "Link" and str(field["options"]).startswith("Raven"), field["fieldname"]
			)

	def test_nothing_configured_nothing_posted_and_one_log_line(self):
		site = Site()
		self.assertEqual(site.posted("on_update", certificate()), [])
		self.assertEqual(len(site.lines), 1)
		self.assertIn("no Raven bot or channel is configured", site.lines[0])
		site.log_error.assert_not_called()

	def test_a_channel_that_does_not_exist_gets_no_post(self):
		site = Site(settings=dict(CONFIGURED, coa_quality_raven_channel="no-such-channel"))
		self.assertEqual(site.posted("on_update", certificate()), [])
		self.assertEqual(len(site.lines), 1)

	def test_a_filled_channel_that_resolves_to_nothing_does_not_fall_back_to_the_notification(self):
		"""Review of TASKS-433, finding 8: the field is the site's stated intent. Its mistyped value is not replaced
		by the channels of the site's share notification: no post, for each kind."""
		record = site_notification(0, channels=("raven-other",))
		shared = dict(state="Certificate Shared", before="Approved", docstatus=1)
		withdrawn = dict(state="Draft", before="Approved")
		for field, name, doc in (
			("coa_quality_raven_channel", "on_update", certificate()),
			("coa_quality_raven_channel", "on_update", certificate(**withdrawn)),
			("coa_share_raven_channel", "on_submit", certificate(**shared)),
		):
			with self.subTest(field=field, state=doc["workflow_state_1"]):
				site = Site(settings=dict(CONFIGURED, **{field: "no-such-channel"}), notifications=[record])
				self.assertEqual(site.posted(name, doc), [])
				self.assertEqual(len(site.lines), 1)
				with site.running():
					kind = posts.SHARED if name == "on_submit" else posts.RELEASED
					target = posts.where(kind, posts.share_notification())
				self.assertEqual((target["bot"], target["channels"]), ("quality-bot", []))
		# the same record IS the fallback while the field is empty
		site = Site(settings={posts.BOT_FIELD: "quality-bot"}, notifications=[record])
		self.assertEqual([m[1] for m in site.posted("on_update", certificate())], ["raven-other"])

	def test_a_channel_name_that_two_channels_have_resolves_to_nothing_and_does_not_fall_back(self):
		record = site_notification(0, channels=("raven-other",))
		site = Site(settings=dict(CONFIGURED, coa_quality_raven_channel="twice"), notifications=[record])
		site.channels.update({"raven-t1": "twice", "raven-t2": "twice"})
		self.assertEqual(site.posted("on_update", certificate()), [])
		self.assertIn("resolves to no Raven Channel", site.lines[0])

	def test_the_log_line_of_a_filled_channel_that_resolves_to_nothing_says_so_and_names_the_field(self):
		record = site_notification(0, channels=("raven-other",))
		for notifications in ([], [record]):
			site = Site(
				settings=dict(CONFIGURED, coa_share_raven_channel="no-such-channel"),
				notifications=notifications,
			)
			shared = certificate(state="Certificate Shared", before="Approved", docstatus=1)
			self.assertEqual(site.posted("on_submit", shared), [])
			self.assertEqual(len(site.lines), 1)
			line = site.lines[0]
			self.assertIn(
				"the value of TDS Settings coa_share_raven_channel resolves to no Raven Channel "
				"(neither a channel's id nor the channel name of exactly one channel)",
				line,
			)
			self.assertIn(
				"'channels': 'TDS Settings coa_share_raven_channel is filled, but its value names no record'",
				line,
			)
			self.assertIn("'bot': 'TDS Settings coa_raven_bot'", line)
			self.assertNotIn("no Raven bot or channel is configured", line)
			self.assertNotIn("is empty", line)
			self.assertNotIn("no-such-channel", line)  # the field is named; its value is read in the settings
			site.log_error.assert_not_called()

	def test_a_filled_bot_that_names_no_bot_gets_no_post_no_fallback_and_one_line_that_says_so(self):
		record = site_notification(0, channels=("raven-other",))  # its sender is a bot of the site
		for notifications in ([], [record]):
			site = Site(settings=dict(CONFIGURED, coa_raven_bot="no-such-bot"), notifications=notifications)
			self.assertEqual(site.posted("on_update", certificate()), [])
			self.assertEqual(len(site.lines), 1)
			line = site.lines[0]
			self.assertIn("the value of TDS Settings coa_raven_bot names no Raven Bot", line)
			self.assertIn(
				"'bot': 'TDS Settings coa_raven_bot is filled, but its value names no record'", line
			)
			self.assertIn("'channels': 'TDS Settings coa_quality_raven_channel'", line)
			self.assertNotIn("no Raven bot or channel is configured", line)
			self.assertNotIn("no-such-bot", line)
			site.db.rollback.assert_not_called()  # said before anything is tried: nothing failed
		# both mistyped: one line, both said
		site = Site(settings={"coa_raven_bot": "x", "coa_quality_raven_channel": "y"})
		self.assertEqual(site.posted("on_update", certificate()), [])
		self.assertEqual(len(site.lines), 1)
		self.assertIn(
			"names no Raven Bot; the value of TDS Settings coa_quality_raven_channel resolves", site.lines[0]
		)

	def test_an_empty_field_is_still_said_as_empty(self):
		site = Site()
		with site.running():
			target = posts.where(posts.RELEASED, {})
		self.assertEqual(target["unresolved"], [])
		self.assertEqual(site.posted("on_update", certificate()), [])
		self.assertIn("no Raven bot or channel is configured", site.lines[0])
		self.assertIn("TDS Settings coa_quality_raven_channel is empty", site.lines[0])

	def test_no_channel_and_no_bot_is_typed_into_the_code(self):
		"""On a site with nothing configured the code itself knows no bot and no channel."""
		site = Site()
		with site.running():
			for kind in (posts.SHARED, posts.RELEASED, posts.WITHDRAWN):
				target = posts.where(kind, posts.share_notification())
				self.assertEqual((target["bot"], target["channels"]), (None, []))


class TestNeverTwoSharePosts(unittest.TestCase):
	def share(self, **kw):
		site = Site(**kw)
		return site, site.posted(
			"on_submit", certificate(state="Certificate Shared", before="Approved", docstatus=1)
		)

	def test_while_the_sites_own_share_post_is_enabled_this_app_sends_none(self):
		site, sent = self.share(notifications=[site_notification(1)])
		self.assertEqual(sent, [])
		self.assertEqual(site.lines, [])  # on purpose: nothing to log
		site, sent = self.share(settings=CONFIGURED, notifications=[site_notification(1)])
		self.assertEqual(sent, [])

	def test_when_it_is_disabled_the_text_of_this_app_is_the_share_post(self):
		site, sent = self.share(notifications=[site_notification(0)])
		self.assertEqual(sent, [("site-bot", "raven-quality", SHARE_TEXT)])

	def test_the_lot_posts_are_sent_whatever_the_sites_share_post_is(self):
		for enabled in (1, 0):
			site = Site(notifications=[site_notification(enabled)])
			self.assertEqual(len(site.posted("on_update", certificate())), 1)


class TestAPostNeverBlocks(unittest.TestCase):
	EVENTS = (
		("on_update", lambda: certificate()),
		("on_update", lambda: certificate("COA AMB2", state="Draft", before="Approved")),
		("on_submit", lambda: certificate(state="Certificate Shared", before="Approved", docstatus=1)),
		("on_cancel", lambda: certificate(state="Cancelled", before="Certificate Shared", docstatus=2)),
	)

	def quiet(self, site):
		site.log_error.assert_not_called()
		site.msgprint.assert_not_called()
		site.throw.assert_not_called()

	def test_raven_is_not_installed(self):
		for name, doc in self.EVENTS:
			site = Site(installed=False, settings=CONFIGURED)
			site.event(name, doc())
			self.assertEqual(site.callbacks, [], name)  # nothing waits for the commit: no job on such a site
			site.commit()
			self.assertEqual((site.work(), site.jobs, site.lines), ([], [], []))
			self.quiet(site)

	def test_raven_fails_to_send(self):
		for name, doc in self.EVENTS:
			site = Site(settings=CONFIGURED)
			site.bots["quality-bot"].fails = RuntimeError("Raven said no")
			self.assertEqual(site.posted(name, doc()), [])
			self.assertEqual(len(site.lines), 1, name)
			self.assertIn("Raven said no", site.lines[0])
			site.db.rollback.assert_called_once_with()
			self.quiet(site)

	def test_the_job_cannot_be_queued(self):
		for name, doc in self.EVENTS:
			site = Site(settings=CONFIGURED)
			site.enqueue_fails = ConnectionError("no queue")
			self.assertEqual(site.posted(name, doc()), [])
			self.assertEqual(len(site.lines), 1, name)
			self.quiet(site)

	def test_the_facts_cannot_be_read(self):
		for name, doc in self.EVENTS:
			site = Site(settings=CONFIGURED)
			site.get_roles = mock.Mock(side_effect=RuntimeError("no roles"))
			self.assertEqual(site.posted(name, doc()), [])
			self.assertEqual(len(site.lines), 1, name)
			self.quiet(site)

	def test_the_list_of_apps_cannot_be_read(self):
		for name, doc in self.EVENTS:
			site = Site(settings=CONFIGURED)
			site.get_installed_apps = mock.Mock(side_effect=RuntimeError("no apps"))
			self.assertEqual(site.posted(name, doc()), [])
			self.quiet(site)

	def test_a_document_the_rules_cannot_read(self):
		broken = Certificate(doctype="COA AMB", name="CERT-1", docstatus=0)
		broken.is_new = mock.Mock(side_effect=RuntimeError("not a document"))
		site = Site(settings=CONFIGURED)
		broken[rules.STATE_FIELD["COA AMB"]] = "Approved"
		self.assertEqual(site.posted("on_update", broken), [])
		self.assertEqual(len(site.lines), 1)
		self.quiet(site)

	def test_the_log_itself_fails(self):
		site = Site(settings=CONFIGURED)
		site.logger = mock.Mock(side_effect=RuntimeError("no log"))
		site.bots["quality-bot"].fails = RuntimeError("Raven said no")
		self.assertEqual(site.posted("on_update", certificate()), [])

	def test_the_job_without_raven_does_nothing(self):
		"""Raven uninstalled between the save and the job."""
		site = Site(settings=CONFIGURED)
		site.event("on_update", certificate())
		site.commit()
		site.installed = False
		self.assertEqual(site.work(), [])
		self.assertEqual(site.lines, [])

	def test_the_module_writes_no_error_log_and_no_message(self):
		source = inspect.getsource(posts).split('"""', 2)[2]
		for never in ("log_error", "msgprint", "frappe.throw", "sendmail"):
			self.assertNotIn(never, source, never)


if __name__ == "__main__":
	unittest.main()
