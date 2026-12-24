# Copyright (c) 2026, TRPL Solutions and contributors
# For license information, please see license.txt

"""Transporter Rate (Transporter + Area -> Transportation Charges) and its use on the Gate Pass
(Delivery Note): configuration rules, the rate lookup, and that Gate Passes keep the Carton
charge they were saved/submitted with, which the existing transport Purchase Invoice bills.

All fixtures are created inside one transaction and rolled back (a savepoint per test); a
before_commit guard makes any accidental commit fail.
"""

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import flt, nowdate

from pc_production.pc_production.doctype.delivery_note.delivery_note import TRANSPORT_ITEM_CODE
from pc_production.pc_production.doctype.transporter_rate.transporter_rate import get_transporter_rate
from pc_production.pc_production.doctype.city.test_city import make_city

PREFIX = "TRRT"
# Fixtures are created by the test itself
IGNORE_TEST_RECORD_DEPENDENCIES = ["Supplier", "Area"]


def _block_commit():
	raise AssertionError("Transporter Rate tests must never commit")


class TestTransporterRate(FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.db.before_commit.add(_block_commit)
		cls.addClassCleanup(lambda: frappe.db.before_commit._functions.clear())
		frappe.set_user("Administrator")

		cls.company = frappe.db.get_single_value("Global Defaults", "default_company") or frappe.get_all("Company", pluck="name")[0]
		supplier_group = frappe.db.get_value("Supplier Group", {"is_group": 0}) or frappe.db.get_value("Supplier Group", {})

		def supplier(name):
			return frappe.get_doc(
				{"doctype": "Supplier", "supplier_name": f"{PREFIX} {name}", "supplier_group": supplier_group}
			).insert().name

		def area(name):
			make_city("Karachi")
			return frappe.get_doc({"doctype": "Area", "area_name": f"{PREFIX} {name}", "city": "Karachi"}).insert().name

		cls.t1, cls.t2 = supplier("Swift Cargo"), supplier("Hilal Goods")
		cls.a1, cls.a2, cls.a3 = area("Clifton"), area("Saddar"), area("Korangi")

		cls.customer = frappe.get_doc(
			{
				"doctype": "Customer",
				"customer_name": f"{PREFIX} Customer",
				"customer_group": frappe.db.get_value("Customer Group", {"is_group": 0}),
				"territory": frappe.db.get_value("Territory", {"is_group": 0}),
			}
		).insert().name
		cls.item = frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": f"{PREFIX}-SERVICE",
				"item_name": f"{PREFIX} Service",
				"item_group": frappe.db.get_value("Item Group", {"is_group": 0}),
				"stock_uom": "Nos",
				"is_stock_item": 0,
			}
		).insert().name
		if not frappe.db.exists("Item", TRANSPORT_ITEM_CODE):
			frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": TRANSPORT_ITEM_CODE,
					"item_name": TRANSPORT_ITEM_CODE,
					"item_group": frappe.db.get_value("Item Group", {"is_group": 0}),
					"stock_uom": "Nos",
					"is_stock_item": 0,
					"is_purchase_item": 1,
				}
			).insert()
		cls.driver = frappe.get_doc({"doctype": "Driver", "full_name": f"{PREFIX} Driver", "status": "Active"}).insert().name
		cls.vehicle = frappe.get_doc(
			{
				"doctype": "Vehicle",
				"license_plate": f"{PREFIX}-001",
				"make": "Test",
				"model": "Test",
				"last_odometer": 1,
				"fuel_type": "Diesel",
				"uom": frappe.db.get_value("UOM", "Litre") or "Nos",
			}
		).insert().name

	def setUp(self):
		frappe.set_user("Administrator")
		frappe.db.savepoint("transporter_rate_test")

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback(save_point="transporter_rate_test")

	def rate(self, transporter, area, charges):
		return frappe.get_doc(
			{"doctype": "Transporter Rate", "transporter": transporter, "area": area, "per_carton_charges": charges}
		).insert()

	def gate_pass(self, carton, qty=10, **extra):
		doc = frappe.get_doc(
			{
				"doctype": "Delivery Note",
				"company": self.company,
				"customer": self.customer,
				"posting_date": nowdate(),
				"transporter": self.t1,
				"custom_area": self.a1,
				"driver": self.driver,
				"vehicle_no": self.vehicle,
				"lr_date": nowdate(),
				"items": [{"item_code": self.item, "qty": qty, "rate": 100, "custom_carton": carton}],
				**extra,
			}
		)
		return doc.insert()

	# ------------------------------------------------------------------ configuration

	def test_has_exactly_the_three_mandatory_fields(self):
		meta = frappe.get_meta("Transporter Rate")
		fields = [(df.fieldname, df.fieldtype, df.options, df.reqd) for df in meta.fields]
		self.assertEqual(
			fields,
			[
				("transporter", "Link", "Supplier", 1),
				("area", "Link", "Area", 1),
				("per_carton_charges", "Currency", None, 1),
			],
		)
		# Same masters as the Gate Pass fields
		self.assertEqual(frappe.get_meta("Delivery Note").get_field("transporter").options, "Supplier")
		self.assertEqual(frappe.get_meta("Delivery Note").get_field("custom_area").options, "Area")

	def test_all_fields_required(self):
		for missing in ("transporter", "area", "per_carton_charges"):
			values = {"transporter": self.t1, "area": self.a1, "per_carton_charges": 10}
			values[missing] = None
			with self.assertRaises(frappe.MandatoryError):
				frappe.get_doc({"doctype": "Transporter Rate", **values}).insert()

	def test_duplicate_transporter_and_area_rejected(self):
		self.rate(self.t1, self.a1, 10)
		with self.assertRaises(frappe.DuplicateEntryError):
			self.rate(self.t1, self.a1, 12)
		# Same Transporter for another Area, and another Transporter for the same Area are fine
		self.rate(self.t1, self.a2, 15)
		self.rate(self.t2, self.a1, 11)

	def test_duplicate_rejected_on_update(self):
		self.rate(self.t1, self.a1, 10)
		other = self.rate(self.t1, self.a2, 15)
		other.area = self.a1
		with self.assertRaises(frappe.DuplicateEntryError):
			other.save()

	def test_unique_index_on_transporter_and_area(self):
		indexes = frappe.db.sql("show index from `tabTransporter Rate` where Key_name='unique_transporter_area'", as_dict=True)
		self.assertEqual([i.Column_name for i in indexes], ["transporter", "area"])
		self.assertTrue(all(not i.Non_unique for i in indexes))

	def test_negative_rate_rejected(self):
		with self.assertRaises(frappe.ValidationError):
			self.rate(self.t1, self.a1, -1)
		# zero is allowed (free delivery)
		self.assertEqual(self.rate(self.t1, self.a1, 0).per_carton_charges, 0)

	def test_rate_can_be_updated(self):
		doc = self.rate(self.t1, self.a1, 10)
		doc.per_carton_charges = 13.5
		doc.save()
		self.assertEqual(flt(get_transporter_rate(self.t1, self.a1)), 13.5)

	# ------------------------------------------------------------------ lookup

	def test_lookup_by_transporter_and_area(self):
		self.rate(self.t1, self.a1, 10)
		self.rate(self.t1, self.a2, 15)
		self.rate(self.t2, self.a1, 11)
		self.assertEqual(flt(get_transporter_rate(self.t1, self.a1)), 10)
		self.assertEqual(flt(get_transporter_rate(self.t1, self.a2)), 15)
		self.assertEqual(flt(get_transporter_rate(self.t2, self.a1)), 11)

	def test_lookup_without_configuration_returns_none(self):
		self.rate(self.t1, self.a1, 10)
		self.assertIsNone(get_transporter_rate(self.t2, self.a3))
		self.assertIsNone(get_transporter_rate(self.t1, ""))
		self.assertIsNone(get_transporter_rate("", self.a1))

	def test_lookup_permission(self):
		self.rate(self.t1, self.a1, 10)
		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			get_transporter_rate(self.t1, self.a1)

	# ------------------------------------------------------------------ Gate Pass

	def test_gate_pass_keeps_its_carton_charge(self):
		config = self.rate(self.t1, self.a1, 10)
		manual = self.gate_pass(carton=7.5)  # overridden rate
		fetched = self.gate_pass(carton=10)  # configured rate

		config.per_carton_charges = 20
		config.save()

		for name, carton in ((manual.name, 7.5), (fetched.name, 10)):
			doc = frappe.get_doc("Delivery Note", name)
			doc.save()  # re-save after the configuration changed
			self.assertEqual(flt(doc.items[0].custom_carton), carton)
			self.assertEqual(flt(doc.custom_delivery_charges), carton * 10)

	def test_carton_still_required_without_configuration(self):
		with self.assertRaises(frappe.MandatoryError):
			self.gate_pass(carton=None, custom_area=self.a3)

	def test_submitted_gate_pass_bills_its_own_carton_charge(self):
		self.rate(self.t1, self.a1, 10)
		doc = self.gate_pass(carton=7.5, qty=4)
		doc.submit()

		invoice = frappe.get_doc("Purchase Invoice", {"custom_delivery_note": doc.name})
		self.assertEqual(invoice.supplier, self.t1)
		self.assertEqual(invoice.docstatus, 1)
		self.assertEqual(flt(invoice.items[0].rate), 30)
		self.assertEqual(flt(doc.custom_delivery_charges), 30)

		# Changing the configuration afterwards does not touch the submitted Gate Pass
		frappe.db.set_value("Transporter Rate", {"transporter": self.t1, "area": self.a1}, "per_carton_charges", 99)
		doc.reload()
		self.assertEqual(flt(doc.items[0].custom_carton), 7.5)
		self.assertEqual(flt(frappe.db.get_value("Purchase Invoice", invoice.name, "grand_total")), flt(invoice.grand_total))

	# ------------------------------------------------------------------ labels and Driver

	def test_gate_pass_labels(self):
		dn = frappe.get_meta("Delivery Note")
		dni = frappe.get_meta("Delivery Note Item")
		self.assertEqual(dni.get_label("custom_carton"), "Transportation Charges")
		self.assertEqual(dni.get_label("custom_carton_amount"), "Carton Amount")  # unchanged
		self.assertEqual(dn.get_label("custom_delivery_charges"), "Transportation Delivery Charges")
		self.assertEqual(dn.get_label("lr_no"), "Bulti Receipt No")
		self.assertEqual(frappe.get_meta("Transporter Rate").get_label("per_carton_charges"), "Transportation Charges")

	def test_driver_is_optional(self):
		dn = frappe.get_meta("Delivery Note")
		self.assertFalse(dn.get_field("driver").mandatory_depends_on)
		self.assertFalse(dn.get_field("driver_name").mandatory_depends_on)
		self.assertFalse(dn.get_field("driver").reqd)
		# still required with a Transporter
		self.assertEqual(dn.get_field("vehicle_no").mandatory_depends_on, "eval:doc.transporter")
		self.assertEqual(dn.get_field("lr_date").mandatory_depends_on, "eval:doc.transporter")

	def test_submit_and_cancel_without_driver(self):
		self.rate(self.t1, self.a1, 10)
		doc = self.gate_pass(carton=10, qty=6, driver=None)
		self.assertFalse(doc.driver)
		doc.submit()

		invoice = frappe.get_doc("Purchase Invoice", {"custom_delivery_note": doc.name})
		self.assertEqual(invoice.docstatus, 1)
		self.assertEqual(flt(invoice.grand_total), 60)
		self.assertEqual(doc.custom_transport_purchase_invoice, invoice.name)

		doc.reload()
		doc.cancel()
		self.assertEqual(frappe.db.get_value("Purchase Invoice", invoice.name, "docstatus"), 2)

	def test_vehicle_still_required_with_transporter(self):
		with self.assertRaises(frappe.MandatoryError):
			self.gate_pass(carton=10, driver=None, vehicle_no=None)

	def test_transportation_charges_messages(self):
		with self.assertRaisesRegex(frappe.MandatoryError, "Transportation Charges is required"):
			self.gate_pass(carton=None)
		with self.assertRaisesRegex(frappe.ValidationError, "Transportation Charges cannot be negative"):
			self.gate_pass(carton=-1)
