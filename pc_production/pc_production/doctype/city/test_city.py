# Copyright (c) 2026, TRPL Solutions and contributors
# For license information, please see license.txt

"""City master: one record per city regardless of capitalisation and spacing, the City Links that
use it, and the migration of the free-text cities. Every test is rolled back; nothing is committed.
Test cities are named "_Test PC City ..." so they cannot meet real ones."""

import frappe
from frappe.model.rename_doc import rename_doc
from frappe.tests.utils import FrappeTestCase

from pc_production.city import (
	CITY_FIELDS,
	cities_to_review,
	find_city,
	link_web_form_city_fields,
	migrate_city_values,
	normalize_city_name,
	preferred_spelling,
)
from pc_production.pc_production import report_utils

PREFIX = "_Test PC City"


def make_city(name):
	"""The City `name` (any spelling of an existing one), created when missing. For tests."""
	return find_city(name) or frappe.get_doc({"doctype": "City", "city_name": name}).insert().name


def make_address(city, title=f"{PREFIX} Address"):
	return frappe.get_doc(
		{
			"doctype": "Address",
			"address_title": title,
			"address_type": "Billing",
			"address_line1": "Test Street",
			"city": city,
			"country": frappe.db.get_value("Country", "Pakistan") or frappe.db.get_value("Country", {}),
		}
	).insert()


def _block_commit():
	raise AssertionError("City tests must never commit")


class TestCity(FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self._commit = frappe.db.commit
		frappe.db.commit = _block_commit

	def tearDown(self):
		frappe.db.commit = self._commit
		frappe.db.rollback()
		frappe.set_user("Administrator")

	# Master ---------------------------------------------------------

	def test_name_is_the_clean_city_name(self):
		city = frappe.get_doc({"doctype": "City", "city_name": f"  {PREFIX}   Kasur \t"}).insert()
		self.assertEqual((city.name, city.city_name), (f"{PREFIX} Kasur", f"{PREFIX} Kasur"))
		self.assertEqual(normalize_city_name("  Dera \u00a0 Ghazi   Khan "), "Dera Ghazi Khan")

	def test_duplicates_refused_whatever_the_case_or_spacing(self):
		make_city(f"{PREFIX} Lahore")
		for spelling in (f"{PREFIX} Lahore", f"{PREFIX} lahore".lower(), f"{PREFIX} LAHORE".upper(), f"  {PREFIX}  Lahore "):
			with self.subTest(spelling=spelling), self.assertRaises(frappe.DuplicateEntryError):
				frappe.get_doc({"doctype": "City", "city_name": spelling}).insert()
		self.assertEqual(frappe.db.count("City", {"name": ["like", f"{PREFIX} Lahore"]}), 1)

	def test_blank_city_name_refused(self):
		with self.assertRaises(frappe.ValidationError):
			frappe.get_doc({"doctype": "City", "city_name": "   "}).insert()

	def test_import_and_api_inserts_are_checked(self):
		make_city(f"{PREFIX} Quetta")
		# Data Import inserts with frappe.flags.in_import set
		frappe.flags.in_import = True
		try:
			with self.assertRaises(frappe.DuplicateEntryError):
				frappe.get_doc({"doctype": "City", "city_name": f"{PREFIX} QUETTA".upper()}).insert()
			created = frappe.get_doc({"doctype": "City", "city_name": f" {PREFIX}  Chaman "}).insert()
			self.assertEqual(created.name, f"{PREFIX} Chaman")
		finally:
			frappe.flags.in_import = False
		# REST / frappe.client
		from frappe.client import insert

		with self.assertRaises(frappe.DuplicateEntryError):
			insert({"doctype": "City", "city_name": f"{PREFIX} quetta".lower()})

	def test_city_name_changes_only_through_rename(self):
		city = frappe.get_doc("City", make_city(f"{PREFIX} Sialkot"))
		city.city_name = f"{PREFIX} Sialkot Cantt"
		with self.assertRaises(frappe.ValidationError):
			city.save()

	def test_rename_checks_duplicates_and_merge_updates_links(self):
		lahore = make_city(f"{PREFIX} Lahore")
		typo = make_city(f"{PREFIX} Lahor")
		address = make_address(typo)
		with self.assertRaises(frappe.DuplicateEntryError):
			rename_doc("City", typo, f"{PREFIX} LAHORE".upper())
		rename_doc("City", typo, f" {PREFIX} lahore ".lower(), merge=True)
		self.assertFalse(frappe.db.exists("City", typo))
		self.assertEqual(frappe.db.get_value("Address", address.name, "city"), lahore)
		# Plain rename: the name is cleaned and the links follow.
		renamed = rename_doc("City", lahore, f"{PREFIX}  Lahore  City")
		self.assertEqual(renamed, f"{PREFIX} Lahore City")
		self.assertEqual(frappe.db.get_value("City", renamed, "city_name"), renamed)
		self.assertEqual(frappe.db.get_value("Address", address.name, "city"), renamed)

	# Links ----------------------------------------------------------

	def test_city_fields_link_to_the_master(self):
		self.assertEqual(frappe.get_meta("Address").get_field("city").fieldtype, "Link")
		self.assertEqual(frappe.get_meta("Address").get_field("city").options, "City")
		for doctype, fieldname in (
			("Area", "city"),
			("Delivery Note", "custom_city"),
			("Monthly Sales Target City", "city"),
			("Lead", "city"),
			("Opportunity", "city"),
			("Warehouse", "city"),
			("Tax Rule", "billing_city"),
			("Tax Rule", "shipping_city"),
		):
			df = frappe.get_meta(doctype).get_field(fieldname)
			self.assertEqual((df.fieldtype, df.options), ("Link", "City"), doctype)

	def test_any_spelling_of_an_existing_city_is_stored_as_the_master(self):
		city = make_city(f"{PREFIX} Multan")
		address = make_address(f"  {PREFIX}   multan ".lower())
		self.assertEqual(address.city, city)
		area = frappe.get_doc({"doctype": "Area", "area_name": f"{PREFIX} Area Cantt", "city": city.upper()}).insert()
		self.assertEqual(area.city, city)

	def test_every_city_field_is_a_link(self):
		# Any field called / labelled City on any DocType (standard, custom or a child table) links
		# to the master, apart from the City Name itself and the website's Contact Us page.
		not_linked = []
		for doctype in frappe.get_all("DocType", filters={"istable": ["in", [0, 1]]}, pluck="name"):
			if doctype in ("City", "Contact Us Settings"):
				continue
			for df in frappe.get_meta(doctype).fields:
				if df.fieldtype in ("Data", "Autocomplete", "Small Text", "Select", "Link") and (
					"city" in df.fieldname.split("_") or (df.label or "").lower() in ("city", "city/town")
				):
					if (df.fieldtype, df.options) != ("Link", "City"):
						not_linked.append(f"{doctype}.{df.fieldname}")
		self.assertEqual(not_linked, [])

	def test_standard_doctypes_store_the_master_spelling(self):
		city = make_city(f"{PREFIX} Okara")
		lead = frappe.get_doc({"doctype": "Lead", "first_name": f"{PREFIX} Lead", "city": f" {PREFIX}  OKARA "}).insert()
		self.assertEqual(lead.city, city)
		company = frappe.db.get_value("Company", {}, "name")
		warehouse = frappe.get_doc(
			{"doctype": "Warehouse", "warehouse_name": f"{PREFIX} Store", "company": company, "city": city.lower()}
		).insert()
		self.assertEqual(warehouse.city, city)
		with self.assertRaises(frappe.LinkValidationError):
			frappe.get_doc({"doctype": "Lead", "first_name": f"{PREFIX} Lead 2", "city": f"{PREFIX} Nowhere"}).insert()

	def test_tax_rule_city_still_matches_the_address_city(self):
		from erpnext.accounts.doctype.tax_rule.tax_rule import get_tax_template

		template = frappe.db.get_value("Sales Taxes and Charges Template", {"disabled": 0}, ["name", "company"], as_dict=True)
		if not template:
			self.skipTest("no Sales Taxes and Charges Template on this site")
		city = make_city(f"{PREFIX} Sahiwal")
		rule = frappe.get_doc(
			{
				"doctype": "Tax Rule",
				"tax_type": "Sales",
				"sales_tax_template": template.name,
				"company": template.company,
				"billing_city": f"{PREFIX} SAHIWAL",
				"shipping_city": f"  {PREFIX} sahiwal",
				"priority": 99,
			}
		).insert()
		self.assertEqual((rule.billing_city, rule.shipping_city), (city, city))
		args = {"tax_type": "Sales", "company": template.company, "billing_city": city, "shipping_city": city}
		self.assertEqual(get_tax_template(None, args), template.name)

	def test_portal_address_web_form_city_is_a_link(self):
		link_web_form_city_fields()
		for field in frappe.get_all(
			"Web Form Field", filters={"parenttype": "Web Form", "fieldname": "city"}, fields=["parent", "fieldtype", "options"]
		):
			doctype = frappe.db.get_value("Web Form", field.parent, "doc_type")
			if "city" in CITY_FIELDS.get(doctype, ()):
				self.assertEqual((field.fieldtype, field.options), ("Link", "City"), field.parent)

	def test_unknown_city_refused(self):
		with self.assertRaises(frappe.LinkValidationError):
			make_address(f"{PREFIX} Nowhere")
		with self.assertRaises(frappe.LinkValidationError):
			frappe.get_doc({"doctype": "Area", "area_name": f"{PREFIX} Area X", "city": f"{PREFIX} Nowhere"}).insert()

	def test_new_city_is_offered_in_the_report_filters(self):
		city = make_city(f"{PREFIX} Turbat")
		options = report_utils.get_sales_filter_options("City", txt=PREFIX, all=1)
		self.assertIn(city, options)
		self.assertIn(city, report_utils.get_filter_options("City", txt=PREFIX))
		self.assertIn((city, ""), report_utils.get_link_filter_options("City", PREFIX, "name", 0, 20, {}))

	# Migration ------------------------------------------------------

	def test_preferred_spelling(self):
		self.assertEqual(preferred_spelling({"lahore": 3, "Lahore": 1}), "lahore")
		self.assertEqual(preferred_spelling({"lahore": 1, "LAHORE": 1, "Lahore": 1}), "Lahore")
		self.assertEqual(preferred_spelling({"LAHORE": 2, "lahore": 2}), "LAHORE")

	def test_migration_consolidates_spellings_and_is_idempotent(self):
		existing = make_city(f"{PREFIX} Sukkur")
		gwadar = f"{PREFIX} Gwadar"
		# Free-text values as they were before the City master (written without link checks).
		addresses = [make_address(existing, title=f"{PREFIX} {i}").name for i in range(5)]
		for name, value in zip(
			addresses,
			(f" {gwadar} ", gwadar.upper(), f"{PREFIX}  Gwadar", f"{PREFIX} sukkur".lower(), f"{PREFIX} SUKKUR "),
		):
			frappe.db.set_value("Address", name, "city", value, update_modified=False)
		area = frappe.get_doc({"doctype": "Area", "area_name": f"{PREFIX} Area G", "city": existing}).insert()
		frappe.db.set_value("Area", area.name, "city", gwadar.lower(), update_modified=False)
		modified = frappe.db.get_value("Address", addresses[0], "modified")

		result = migrate_city_values()
		self.assertIn(gwadar, result["created"])
		self.assertNotIn(existing, result["created"])
		self.assertEqual(frappe.db.count("City", {"name": ["like", f"{PREFIX} Gwadar"]}), 1)
		self.assertEqual(
			[frappe.db.get_value("Address", name, "city") for name in addresses],
			[gwadar, gwadar, gwadar, existing, existing],
		)
		self.assertEqual(frappe.db.get_value("Area", area.name, "city"), gwadar)
		self.assertEqual(frappe.db.get_value("Address", addresses[0], "modified"), modified)
		self.assertEqual(sorted(result["spellings"][gwadar]), sorted([gwadar.upper(), gwadar.lower()]))

		again = migrate_city_values()
		self.assertEqual((again["created"], again["updated"]), ([], {}))

	def test_migration_covers_lead_opportunity_warehouse_tax_rule(self):
		lead = frappe.get_doc({"doctype": "Lead", "first_name": f"{PREFIX} Lead M", "city": make_city(f"{PREFIX} Okara")}).insert()
		frappe.db.set_value("Lead", lead.name, "city", f"  {PREFIX} new   town ", update_modified=False)
		company = frappe.db.get_value("Company", {}, "name")
		warehouse = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"{PREFIX} Store M", "company": company}).insert()
		frappe.db.set_value("Warehouse", warehouse.name, "city", f"{PREFIX} NEW TOWN", update_modified=False)
		result = migrate_city_values()
		created = [c for c in result["created"] if c.casefold() == f"{PREFIX} new town".casefold()]
		self.assertEqual(len(created), 1)
		self.assertEqual(frappe.db.get_value("Lead", lead.name, "city"), created[0])
		self.assertEqual(frappe.db.get_value("Warehouse", warehouse.name, "city"), created[0])
		# One of the two spellings was already the chosen one: only the other row is rewritten.
		self.assertEqual(sum(result["updated"].get(k, 0) for k in ("Lead.city", "Warehouse.city")), 1)
		self.assertEqual(len(result["spellings"][created[0]]), 1)

	def test_other_scripts_and_look_alikes_are_reported_not_merged(self):
		urdu = make_city("لاہور _Test")
		make_city(f"{PREFIX} Lahore")
		make_city(f"{PREFIX} Mirpur Khas")
		make_city(f"{PREFIX} Mirpurkhas")
		result = migrate_city_values()
		self.assertIn(urdu, result["review"]["non_latin"])
		self.assertIn([f"{PREFIX} Mirpur Khas", f"{PREFIX} Mirpurkhas"], result["review"]["look_alike"])
		# Still separate records.
		for name in (urdu, f"{PREFIX} Lahore", f"{PREFIX} Mirpur Khas", f"{PREFIX} Mirpurkhas"):
			self.assertTrue(frappe.db.exists("City", name), name)
		self.assertEqual(cities_to_review(["Karachi", "D.G. Khan", "DG Khan"])["look_alike"], [["D.G. Khan", "DG Khan"]])
		self.assertEqual(cities_to_review(["Karachi", "کراچی"])["non_latin"], ["کراچی"])

	def test_dry_run_changes_nothing(self):
		address = make_address(make_city(f"{PREFIX} Hub"))
		frappe.db.set_value("Address", address.name, "city", f"{PREFIX} Zhob", update_modified=False)
		result = migrate_city_values(dry_run=True)
		self.assertIn(f"{PREFIX} Zhob", result["created"])
		self.assertFalse(frappe.db.exists("City", f"{PREFIX} Zhob"))
