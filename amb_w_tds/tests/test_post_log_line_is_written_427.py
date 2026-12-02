"""TASKS-427 site defect 4 (item B.6), DB-free: the one log line of a post that is not sent IS written at a site's
default configuration.

`certificate_posts.not_posted` logged with `.warning(...)`. Frappe's logger is set to ERROR unless a log level is
configured or the process is the development server (`frappe/utils/logger.py`: `default_log_level`, and
`logger.setLevel(frappe.log_level or default_log_level)` in `get_logger`), so the line was dropped and nothing at all
recorded a post that was not sent. It is logged at ERROR now.

The framework's REAL logger is used here: `frappe.logger` needs no site and no database, only a folder `../logs`
beside the working directory (a bench's `sites` folder and its `logs`). Each test makes that pair in a temporary
folder, lets the framework build its logger there with its own level and handler, and reads the log file."""

import ast
import inspect
import logging
import os
import shutil
import tempfile
import unittest
from unittest import mock

import frappe
from frappe.utils import logger as frappe_logger

from amb_w_tds import certificate_posts as posts
from amb_w_tds.tests import test_certificate_posts_427 as posts_tests

LOG_FILE = f"{posts.LOG}.log"


class WithTheFrameworksLogger(unittest.TestCase):
	"""A bench in a temporary folder: `sites` (the working directory) and `logs`. No site is set, no log level is
	configured, and the framework's cache of loggers is empty, so the logger is built here by `get_logger`."""

	def setUp(self):
		if frappe_logger.stream_logging:
			self.skipTest("FRAPPE_STREAM_LOGGING is set: the framework logs to the stream, not to a file")
		self.bench = tempfile.mkdtemp(prefix="t427-log-")
		os.makedirs(os.path.join(self.bench, "sites"))
		os.makedirs(os.path.join(self.bench, "logs"))
		self.cwd = os.getcwd()
		os.chdir(os.path.join(self.bench, "sites"))
		for patch in (
			mock.patch.dict(frappe.loggers, clear=True),
			mock.patch.object(frappe, "log_level", None),  # no log level configured
			mock.patch.object(frappe.local, "site", None, create=True),
		):
			patch.start()
			self.addCleanup(patch.stop)
		self.addCleanup(self.leave)

	def leave(self):
		for built in list(frappe.loggers.values()):
			for handler in list(built.handlers):
				handler.close()
				built.removeHandler(handler)
		os.chdir(self.cwd)
		shutil.rmtree(self.bench, ignore_errors=True)

	def lines(self):
		path = os.path.join(self.bench, "logs", LOG_FILE)
		if not os.path.exists(path):
			return None
		with open(path, encoding="utf8") as f:
			return f.read().splitlines()


class TestTheLineIsWritten(WithTheFrameworksLogger):
	def test_the_framework_builds_its_logger_here(self):
		"""The instrument: the real `get_logger`, its default level, one file handler in this folder."""
		built = frappe.logger(posts.LOG)
		self.assertIs(frappe.loggers[f"{posts.LOG}-all"], built)
		self.assertEqual(built.level, frappe_logger.default_log_level)
		self.assertEqual(
			[os.path.realpath(h.baseFilename) for h in built.handlers],
			[os.path.realpath(os.path.join(self.bench, "logs", LOG_FILE))],
		)
		self.assertEqual(self.lines(), [])

	def test_a_post_not_sent_writes_one_line(self):
		posts.not_posted("released COA AMB CERT-1: no Raven bot or channel is configured")
		lines = self.lines()
		self.assertEqual(len(lines), 1)
		self.assertTrue(
			lines[0].endswith(
				f" ERROR {posts.LOG} certificate post not sent: "
				"released COA AMB CERT-1: no Raven bot or channel is configured"
			),
			lines[0],
		)

	def test_one_line_for_each_post_not_sent(self):
		for n in (1, 2, 3):
			posts.not_posted(f"shared COA AMB CERT-{n}: RuntimeError('Raven said no')")
		lines = self.lines()
		self.assertEqual(len(lines), 3)
		self.assertEqual([line.split("CERT-")[1][0] for line in lines], ["1", "2", "3"])

	@unittest.skipIf(frappe._dev_server, "the development server writes WARNING too")
	def test_a_warning_is_dropped_at_the_default_configuration(self):
		"""The defect, measured: what the code did before leaves the file empty."""
		built = frappe.logger(posts.LOG)
		self.assertEqual(built.level, logging.ERROR)
		self.assertFalse(built.isEnabledFor(logging.WARNING))
		built.warning("certificate post not sent: as it was logged before")
		self.assertEqual(self.lines(), [])
		built.error("certificate post not sent: as it is logged now")
		self.assertEqual(len(self.lines()), 1)

	def test_the_job_with_nothing_configured_writes_its_line(self):
		"""Through the module's own path (the doc event, the commit, the job `send`), with the site stood in for
		and the logger real: a release on a site with no bot and no channel."""
		site = posts_tests.Site()
		site.logger = frappe.logger
		self.assertEqual(site.posted("on_update", posts_tests.certificate()), [])
		lines = self.lines()
		self.assertEqual(len(lines), 1)
		self.assertIn("released COA AMB CERT-1: no Raven bot or channel is configured", lines[0])
		site.log_error.assert_not_called()
		site.msgprint.assert_not_called()

	def test_a_send_that_raises_writes_its_line_and_blocks_nothing(self):
		site = posts_tests.Site(settings=posts_tests.CONFIGURED)
		site.logger = frappe.logger
		site.bots["quality-bot"].fails = RuntimeError("Raven said no")
		self.assertEqual(site.posted("on_submit", posts_tests.certificate(state="Certificate Shared")), [])
		lines = self.lines()
		self.assertEqual(len(lines), 1)
		self.assertIn("shared COA AMB CERT-1: RuntimeError('Raven said no')", lines[0])
		site.log_error.assert_not_called()

	def test_a_post_that_is_sent_writes_no_line(self):
		site = posts_tests.Site(settings=posts_tests.CONFIGURED)
		site.logger = frappe.logger
		self.assertEqual(len(site.posted("on_update", posts_tests.certificate())), 1)
		self.assertIn(self.lines(), (None, []))


class TestItNeverRaises(unittest.TestCase):
	def test_no_logs_folder(self):
		"""The real framework cannot open its log file (no `../logs` here): `not_posted` returns, nothing raised."""
		bench = tempfile.mkdtemp(prefix="t427-nolog-")
		cwd = os.getcwd()
		os.makedirs(os.path.join(bench, "sites"))
		try:
			os.chdir(os.path.join(bench, "sites"))
			with (
				mock.patch.dict(frappe.loggers, clear=True),
				mock.patch.object(frappe.local, "site", None, create=True),
			):
				with self.assertRaises(FileNotFoundError):
					frappe.logger(posts.LOG)  # the instrument: the framework does raise here
				self.assertIsNone(posts.not_posted("released COA AMB CERT-1: nowhere to write"))
		finally:
			os.chdir(cwd)
			shutil.rmtree(bench, ignore_errors=True)


class TestTheLevelOfTheCall(unittest.TestCase):
	def test_the_frameworks_default_level(self):
		"""Frappe, as read: ERROR unless the development server, and a configured level wins."""
		source = inspect.getsource(frappe_logger)
		self.assertIn("default_log_level = logging.WARNING if frappe._dev_server else logging.ERROR", source)
		self.assertIn("logger.setLevel(frappe.log_level or default_log_level)", source)
		self.assertGreaterEqual(logging.ERROR, frappe_logger.default_log_level)

	def test_a_log_line_is_a_file_line_and_no_error_log_row(self):
		"""The framework's logger has file (or stream) handlers only; an Error Log row is `frappe.log_error`'s."""
		source = inspect.getsource(frappe_logger.create_handler)
		self.assertIn("RotatingFileHandler", source)
		for never in ("log_error", "Error Log", "frappe.db", "get_doc"):
			self.assertNotIn(never, inspect.getsource(frappe_logger.get_logger) + source)

	def test_every_logger_call_of_the_module_is_at_error(self):
		"""Every method called on `frappe.logger(...)` in the module is `error`; there is exactly one such call."""
		levels = [
			node.func.attr
			for node in ast.walk(ast.parse(inspect.getsource(posts)))
			if isinstance(node, ast.Call)
			and isinstance(node.func, ast.Attribute)
			and isinstance(node.func.value, ast.Call)
			and isinstance(node.func.value.func, ast.Attribute)
			and node.func.value.func.attr == "logger"
		]
		self.assertEqual(levels, ["error"])
		self.assertGreaterEqual(getattr(logging, levels[0].upper()), frappe_logger.default_log_level)


if __name__ == "__main__":
	unittest.main()
