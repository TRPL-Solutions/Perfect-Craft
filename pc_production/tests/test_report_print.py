# Copyright (c) 2026, TRPL Solutions and contributors
# For license information, please see license.txt

"""Server side of the shared report print engine (pc_production/report_print.py).

The Company logo is read through mocks, so no File is written to disk or to the database.
"""

import base64
from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from pc_production.pc_production import report_print

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


def fake_file(content=PNG, file_name="logo.png", is_private=0, downloadable=True):
	return SimpleNamespace(
		file_name=file_name,
		is_private=is_private,
		is_downloadable=lambda: downloadable,
		get_content=lambda: content,
	)


class TestCompanyLogo(FrappeTestCase):
	def logo(self, url="/files/logo.png", file=None, error=None):
		def get_doc(*args, **kwargs):
			if error:
				raise error
			return file or fake_file()

		with (
			patch.object(report_print.frappe, "get_cached_value", return_value=url),
			patch.object(report_print.frappe, "get_doc", side_effect=get_doc),
		):
			return report_print.get_company_logo("Any Company")

	def test_no_logo(self):
		self.assertIsNone(self.logo(url=None))

	def test_image_becomes_data_uri(self):
		self.assertEqual(self.logo(), "data:image/png;base64," + base64.b64encode(PNG).decode())

	def test_missing_file_is_skipped(self):
		self.assertIsNone(self.logo(error=frappe.DoesNotExistError("File")))

	def test_private_file_the_user_cannot_read_is_skipped(self):
		self.assertIsNone(self.logo(file=fake_file(is_private=1, downloadable=False)))
		self.assertIsNotNone(self.logo(file=fake_file(is_private=1, downloadable=True)))

	def test_non_image_is_skipped(self):
		self.assertIsNone(self.logo(file=fake_file(content=b"%PDF-1.4", file_name="logo.pdf")))

	def test_oversized_image_is_skipped(self):
		big = PNG + b"\x00" * report_print.LOGO_MAX_BYTES
		self.assertIsNone(self.logo(file=fake_file(content=big)))


class TestPrintHeader(FrappeTestCase):
	def test_invalid_company(self):
		with self.assertRaises(frappe.ValidationError):
			report_print.get_print_header("No Such Company 4c1f")

	def test_header_carries_company_and_logo(self):
		company = frappe.get_all("Company", pluck="name", limit=1)
		if not company:
			self.skipTest("no Company on this site")
		with patch.object(report_print, "get_company_logo", return_value="data:image/png;base64,AA=="):
			header = report_print.get_print_header(company[0], "2026-01-01", "2026-12-31")
		self.assertEqual(header["company_logo"], "data:image/png;base64,AA==")
		self.assertTrue(header.get("company_name"))


class TestPdfHelpers(FrappeTestCase):
	def test_filename(self):
		self.assertEqual(report_print.get_filename("Sales: Report/2026", "X"), "Sales Report 2026.pdf")
		self.assertEqual(report_print.get_filename(None, "Recovery Report"), "Recovery Report.pdf")
		self.assertEqual(report_print.get_filename("a.PDF", "X"), "a.PDF")

	def test_margins_are_clamped(self):
		self.assertEqual(report_print.clamp(None, report_print.MARGIN_TOP_RANGE_MM, 40), 40)
		self.assertEqual(report_print.clamp("200", report_print.MARGIN_TOP_RANGE_MM, 40), 90)
		self.assertEqual(report_print.clamp("2", report_print.MARGIN_BOTTOM_RANGE_MM, 12), 5)
		self.assertEqual(report_print.clamp("33.37", report_print.MARGIN_TOP_RANGE_MM, 40), 33.4)

	def test_font_faces_go_into_head(self):
		html, fonts_dir = report_print.add_font_faces("<html><head></head><body>x</body></html>")
		self.assertIn("<head><style>@font-face", html)
		self.assertIn("LiberationSans-Bold.ttf", html)
		self.assertTrue(fonts_dir.endswith("fonts"))
