# Copyright (c) 2026, TRPL Solutions and contributors
# For license information, please see license.txt

"""City-wise Monthly Sales Targets and the Sales Person Target Achievement "City Wise" view.

All fixtures live in one transaction rolled back by FrappeTestCase (a before_commit guard makes
an accidental commit fail); each test runs in its own savepoint. Dates Nov 2097 - Jan 2098, so no
real data and no other test's window overlaps.

Fixture (cartons; computed by hand):
  Regions    CWT Sindh (cities Hyderabad, Sukkur, Larkana, Nawabshah, Ghotki), CWT Punjab (Multan)
  Customers  H1 Hyderabad / CWT Latifabad, H2 Hyderabad / CWT Qasimabad, S1 Sukkur, L1 Larkana,
             N1 Nawabshah, G1 Ghotki (no sales), M1 Multan (Punjab), X Sindh without address (N/A)
  Items      CWT-PK10 stock Nos, Carton = 20 Nos; CWT-CTN stock Carton; CWT-LOOSE no Carton UOM
  Nov-97     Fayyaz: H1 2000 Nos = 100 (+ LOOSE 7 Nos, never counted), H2 50, S1 250 then a
             return of 10 (= 240), L1 90, N1 100, M1 60, X 20; Tariq: N1 40.
             L1 cancelled 500 and draft 100: never counted.
  Dec-97     Fayyaz: H1 30.   Jan-98  Fayyaz: S1 10.
  Targets    Fayyaz Nov-97 Sindh, cities Hyderabad 200, Sukkur 300, Larkana 150, Nawabshah 100
             (= 750); Tariq Nov-97 Sindh, Nawabshah 30; Fayyaz Dec-97 Sindh 100 (no cities).
  Nov-97     Fayyaz  Hyderabad 200/150 (Latifabad 100, Qasimabad 50) = 75%, Sukkur 300/240 = 80%,
             Larkana 150/90 = 60%, Nawabshah 100/100 = 100%; TOTAL 750/580, remaining 170,
             77.33% (580 / 750, not the mean of the city %); without a target Multan 60, N/A 20,
             ALL SALES 660.  Tariq Nawabshah 30/40 = 133.33%, remaining -10.
"""

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import flt

from pc_production.pc_production.doctype.monthly_sales_target.monthly_sales_target import get_region_cities
from pc_production.pc_production.report.customer_sales_comparison.test_customer_sales_comparison import (
	make_item_group,
	make_tree,
	make_user,
)
from pc_production.pc_production.report.sales_person_target_achievement import (
	sales_person_target_achievement as target_report,
)
from pc_production.pc_production.doctype.city.test_city import make_city

PREFIX = "CWT"
NOV = {"from_month": "November", "from_year": 2097, "to_month": "November", "to_year": 2097}
NOV_JAN = {"from_month": "November", "from_year": 2097, "to_month": "January", "to_year": 2098}


def _block_commit():
	raise AssertionError("City-wise target tests must never commit")


class TestCityWiseTargets(FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.db.before_commit.add(_block_commit)
		cls.addClassCleanup(lambda: frappe.db.before_commit._functions.clear())
		frappe.set_user("Administrator")

		cls.company = frappe.db.get_single_value("Global Defaults", "default_company") or frappe.get_all("Company", pluck="name")[0]
		company = frappe.get_cached_doc("Company", cls.company)
		cls.income_account = company.default_income_account
		cls.cost_center = company.cost_center
		cls.receivable = company.default_receivable_account

		existing = frappe.db.count(
			"Sales Invoice",
			{"company": cls.company, "docstatus": 1, "posting_date": ["between", ["2097-11-01", "2098-01-31"]]},
		)
		if existing:
			raise AssertionError(f"Test window already contains {existing} real invoices")

		for year in (2097, 2098):
			if not frappe.db.get_value(
				"Fiscal Year", {"year_start_date": ["<=", f"{year}-01-01"], "year_end_date": [">=", f"{year}-12-31"]}
			):
				frappe.get_doc(
					{
						"doctype": "Fiscal Year",
						"year": f"{PREFIX} {year}",
						"year_start_date": f"{year}-01-01",
						"year_end_date": f"{year}-12-31",
					}
				).insert()
			if not frappe.db.exists("Year", str(year)):
				frappe.get_doc({"doctype": "Year", "year": str(year)}).insert()

		cls.make_masters()
		cls.make_invoices()
		cls.make_targets()

	def setUp(self):
		frappe.set_user("Administrator")
		frappe.db.savepoint("cwt_test")

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback(save_point="cwt_test")

	# ------------------------------------------------------------
	# fixtures
	# ------------------------------------------------------------

	@classmethod
	def make_masters(cls):
		if not frappe.db.exists("UOM", "Carton"):
			frappe.get_doc({"doctype": "UOM", "uom_name": "Carton", "must_be_whole_number": 0}).insert()
		else:
			frappe.db.set_value("UOM", "Carton", "must_be_whole_number", 0)

		cls.region = make_tree("Territory", f"{PREFIX} Pakistan", "All Territories", is_group=1)
		cls.sindh = make_tree("Territory", f"{PREFIX} Sindh", cls.region)
		cls.punjab = make_tree("Territory", f"{PREFIX} Punjab", cls.region)

		root_sp = frappe.db.get_value("Sales Person", {"parent_sales_person": ["in", ["", None]]}, "name")
		group = make_tree("Sales Person", f"{PREFIX} Officers", root_sp, is_group=1)
		cls.fayyaz = make_tree("Sales Person", f"{PREFIX} Fayyaz", group)
		cls.tariq = make_tree("Sales Person", f"{PREFIX} Tariq", group)

		make_city("Hyderabad")
		cls.latifabad = frappe.get_doc({"doctype": "Area", "area_name": f"{PREFIX} Latifabad", "city": "Hyderabad"}).insert().name
		cls.qasimabad = frappe.get_doc({"doctype": "Area", "area_name": f"{PREFIX} Qasimabad", "city": "Hyderabad"}).insert().name

		item_group = make_item_group(f"{PREFIX} Items")
		cls.pk10 = make_item(cls, f"{PREFIX}-PK10", item_group, "Nos", 20)
		cls.ctn = make_item(cls, f"{PREFIX}-CTN", item_group, "Carton", None)
		cls.loose = make_item(cls, f"{PREFIX}-LOOSE", item_group, "Nos", None)

		customer_group = frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
		cls.h1 = make_customer(f"{PREFIX} H1", cls.sindh, customer_group, "Hyderabad", cls.latifabad)
		cls.h2 = make_customer(f"{PREFIX} H2", cls.sindh, customer_group, "Hyderabad", cls.qasimabad)
		cls.s1 = make_customer(f"{PREFIX} S1", cls.sindh, customer_group, "Sukkur")
		cls.l1 = make_customer(f"{PREFIX} L1", cls.sindh, customer_group, "Larkana")
		cls.n1 = make_customer(f"{PREFIX} N1", cls.sindh, customer_group, "Nawabshah")
		cls.g1 = make_customer(f"{PREFIX} G1", cls.sindh, customer_group, "Ghotki")
		cls.m1 = make_customer(f"{PREFIX} M1", cls.punjab, customer_group, "Multan")
		cls.x = make_customer(f"{PREFIX} X", cls.sindh, customer_group, None)

	@classmethod
	def make_invoices(cls):
		inv, f, t = cls.make_invoice, [(cls.fayyaz, 100)], [(cls.tariq, 100)]
		inv(cls.h1, [(cls.pk10, 2000, "Nos", 1), (cls.loose, 7, "Nos", 1)], "2097-11-05", f)
		inv(cls.h2, [(cls.ctn, 50, "Carton", 1)], "2097-11-06", f)
		sukkur = inv(cls.s1, [(cls.ctn, 250, "Carton", 1)], "2097-11-07", f)
		cls.make_return(sukkur, "2097-11-20", -10)
		inv(cls.l1, [(cls.ctn, 90, "Carton", 1)], "2097-11-08", f)
		inv(cls.n1, [(cls.ctn, 100, "Carton", 1)], "2097-11-09", f)
		inv(cls.n1, [(cls.ctn, 40, "Carton", 1)], "2097-11-10", t)
		inv(cls.m1, [(cls.ctn, 60, "Carton", 1)], "2097-11-11", f)
		inv(cls.x, [(cls.ctn, 20, "Carton", 1)], "2097-11-12", f)
		inv(cls.l1, [(cls.ctn, 100, "Carton", 1)], "2097-11-13", f, submit=False)
		cancelled = inv(cls.l1, [(cls.ctn, 500, "Carton", 1)], "2097-11-14", f)
		frappe.get_doc("Sales Invoice", cancelled).cancel()
		inv(cls.h1, [(cls.ctn, 30, "Carton", 1)], "2097-12-05", f)
		inv(cls.s1, [(cls.ctn, 10, "Carton", 1)], "2098-01-05", f)

	@classmethod
	def make_targets(cls):
		cls.fayyaz_nov = make_target(
			cls.company, cls.fayyaz, "November", 2097, cls.sindh,
			[("Hyderabad", 200), ("Sukkur", 300), ("Larkana", 150), ("Nawabshah", 100)],
		).name
		make_target(cls.company, cls.tariq, "November", 2097, cls.sindh, [("Nawabshah", 30)])
		cls.fayyaz_dec = make_target(cls.company, cls.fayyaz, "December", 2097, cls.sindh, qty=100).name

	@classmethod
	def make_invoice(cls, customer, items, posting_date, team, submit=True):
		si = frappe.new_doc("Sales Invoice")
		si.update(
			{
				"company": cls.company,
				"customer": customer,
				"set_posting_time": 1,
				"posting_date": posting_date,
				"due_date": posting_date,
				"debit_to": cls.receivable,
				"ignore_pricing_rule": 1,
			}
		)
		for item_code, qty, uom, factor in items:
			si.append(
				"items",
				{
					"item_code": item_code,
					"qty": qty,
					"uom": uom,
					"conversion_factor": factor,
					"rate": 100,
					"income_account": cls.income_account,
					"cost_center": cls.cost_center,
				},
			)
		for sales_person, pct in team:
			si.append("sales_team", {"sales_person": sales_person, "allocated_percentage": pct})
		si.insert()
		if submit:
			si.submit()
		return si.name

	@classmethod
	def make_return(cls, against, posting_date, qty):
		from erpnext.controllers.sales_and_purchase_return import make_return_doc

		ret = make_return_doc("Sales Invoice", against)
		ret.set_posting_time = 1
		ret.posting_date = ret.due_date = posting_date
		ret.items[0].qty = qty
		ret.insert()
		ret.submit()

	# ------------------------------------------------------------
	# helpers
	# ------------------------------------------------------------

	def run_report(self, period=NOV, **kwargs):
		return target_report.execute({"company": self.company, **period, **kwargs})

	def city_rows(self, period=NOV, **kwargs):
		_columns, data, message = self.run_report(period, report_view="City Wise", **kwargs)
		blocks, current = {}, None
		for row in data:
			if row["row_type"] == "heading":
				current = blocks.setdefault(row["sales_person"], {"cities": {}, "areas": [], "rows": []})
			elif row["row_type"] == "line":
				current["cities"][row["city"]] = row
				current["rows"].append(row)
			elif row["row_type"] == "area":
				current["areas"].append(row)
			elif current is not None:
				current[row["row_type"]] = row
		return blocks, data, message

	def assertQty(self, actual, expected, msg=None):
		self.assertAlmostEqual(flt(actual), expected, places=3, msg=msg)

	def officer(self, blocks, sales_person):
		return blocks[f"S/O {sales_person}".upper()]

	# ------------------------------------------------------------
	# Monthly Sales Target: city-wise entry and validation
	# ------------------------------------------------------------

	def test_multi_city_total_is_calculated(self):
		doc = frappe.get_doc("Monthly Sales Target", self.fayyaz_nov)
		self.assertEqual(flt(doc.target_qty), 750)
		self.assertEqual([(r.city, flt(r.target_qty)) for r in doc.cities], [("Hyderabad", 200), ("Sukkur", 300), ("Larkana", 150), ("Nawabshah", 100)])
		# A typed total is replaced by the cities' total.
		doc.target_qty = 1
		doc.cities[0].target_qty = 250
		doc.save()
		self.assertEqual(flt(frappe.db.get_value("Monthly Sales Target", doc.name, "target_qty")), 800)

	def test_single_city_and_canonical_spelling(self):
		doc = make_target(self.company, self.fayyaz, "February", 2098, self.sindh, [("  hyderabad ", 75)])
		self.assertEqual(doc.cities[0].city, "Hyderabad")
		self.assertEqual(flt(doc.target_qty), 75)

	def test_duplicate_city_rejected(self):
		with self.assertRaises(frappe.DuplicateEntryError):
			make_target(self.company, self.fayyaz, "February", 2098, self.sindh, [("Hyderabad", 10), ("HYDERABAD", 20)])

	def test_zero_and_negative_city_target_rejected(self):
		for qty in (0, -5):
			with self.assertRaises(frappe.ValidationError, msg=qty):
				make_target(self.company, self.fayyaz, "February", 2098, self.sindh, [("Hyderabad", 10), ("Sukkur", qty)])

	def test_city_outside_region_rejected(self):
		with self.assertRaises(frappe.ValidationError):
			make_target(self.company, self.fayyaz, "February", 2098, self.sindh, [("Multan", 10)])
		with self.assertRaises(frappe.ValidationError):
			make_target(self.company, self.fayyaz, "February", 2098, self.sindh, [("Nowhere City", 10)])
		# Without a Region every customer's city is valid.
		doc = make_target(self.company, self.fayyaz, "February", 2098, None, [("Multan", 10), ("Sukkur", 5)])
		self.assertEqual(flt(doc.target_qty), 15)

	def test_region_cities_options(self):
		self.assertEqual(
			[c for c in get_region_cities(self.sindh)],
			["Ghotki", "Hyderabad", "Larkana", "Nawabshah", "Sukkur"],
		)
		self.assertEqual(get_region_cities(self.punjab), ["Multan"])
		self.assertTrue({"Multan", "Hyderabad"} <= set(get_region_cities()))

	def test_overlapping_region_and_city_targets_rejected(self):
		# Fayyaz already has a city-wise Sindh target for Nov-97: neither a Region target nor another
		# city-wise one may cover the same sales (no double counting).
		with self.assertRaises(frappe.DuplicateEntryError):
			make_target(self.company, self.fayyaz, "November", 2097, self.sindh, qty=50)
		with self.assertRaises(frappe.DuplicateEntryError):
			make_target(self.company, self.fayyaz, "November", 2097, self.sindh, [("Ghotki", 5)])
		with self.assertRaises(frappe.DuplicateEntryError):
			make_target(self.company, self.fayyaz, "November", 2097, None, [("Multan", 5)])
		# Another region, another officer (same city) and another month / year are fine.
		make_target(self.company, self.fayyaz, "November", 2097, self.punjab, [("Multan", 5)])
		make_target(self.company, self.tariq, "December", 2097, self.sindh, [("Hyderabad", 5)])
		make_target(self.company, self.fayyaz, "November", 2098, self.sindh, [("Hyderabad", 5)])

	def test_existing_target_without_cities_still_works(self):
		doc = frappe.get_doc("Monthly Sales Target", self.fayyaz_dec)
		self.assertFalse(doc.cities)
		doc.target_qty = 120
		doc.save()
		self.assertEqual(flt(frappe.db.get_value("Monthly Sales Target", doc.name, "target_qty")), 120)
		# Splitting it by city later.
		doc.append("cities", {"city": "Hyderabad", "target_qty": 70})
		doc.append("cities", {"city": "Ghotki", "target_qty": 30})
		doc.save()
		self.assertEqual(flt(frappe.db.get_value("Monthly Sales Target", doc.name, "target_qty")), 100)

	def test_report_dialog_cannot_overwrite_city_total(self):
		save = target_report.save_month_targets
		rows = [{"year": "2097", "month": "November", "target_qty": 999}]
		with self.assertRaises(frappe.ValidationError):
			save(self.company, self.fayyaz, frappe.as_json(rows), self.sindh)
		# The unchanged total passes (nothing to save).
		rows[0]["target_qty"] = 750
		self.assertEqual(save(self.company, self.fayyaz, frappe.as_json(rows), self.sindh), {"created": 0, "updated": 0})
		months = target_report.get_month_targets(self.company, self.fayyaz, "November", 2097, "December", 2097, self.sindh)
		self.assertEqual([(m["month"], m["city_wise"]) for m in months], [("November", 1), ("December", 0)])

	def test_city_targets_need_write_permission(self):
		user = make_user(f"{PREFIX.lower()}-reader@example.com", ["Sales User"])
		frappe.set_user(user)
		try:
			with self.assertRaises(frappe.PermissionError):
				make_target(self.company, self.fayyaz, "March", 2098, self.sindh, [("Hyderabad", 5)])
			self.assertIn("Hyderabad", get_region_cities(self.sindh))  # read is enough for the options
		finally:
			frappe.set_user("Administrator")
		nobody = make_user(f"{PREFIX.lower()}-nobody@example.com", [])
		frappe.set_user(nobody)
		try:
			with self.assertRaises(frappe.PermissionError):
				get_region_cities(self.sindh)
		finally:
			frappe.set_user("Administrator")

	# ------------------------------------------------------------
	# Report: City Wise
	# ------------------------------------------------------------

	def test_city_wise_achievement(self):
		blocks, _data, message = self.city_rows()
		self.assertIsNone(message)
		fayyaz = self.officer(blocks, self.fayyaz)
		expected = {"Hyderabad": (200, 150, 50, 75), "Sukkur": (300, 240, 60, 80), "Larkana": (150, 90, 60, 60), "Nawabshah": (100, 100, 0, 100)}
		for city, (target, actual, remaining, pct) in expected.items():
			row = fayyaz["cities"][city]
			self.assertQty(row["target"], target, city)
			self.assertQty(row["achieved"], actual, city)
			self.assertQty(row["remaining"], remaining, city)
			self.assertQty(row["achievement_pct"], pct, city)
			self.assertEqual(row["region"], self.sindh)
		self.assertEqual(fayyaz["cities"]["Nawabshah"]["status"], "Achieved")
		self.assertEqual(fayyaz["cities"]["Larkana"]["status"], "Not Achieved")
		# Target rows first, by city; the sales without a target after them.
		self.assertEqual([r["city"] for r in fayyaz["rows"]], ["Hyderabad", "Larkana", "Nawabshah", "Sukkur", "Multan", "N/A"])

		total = fayyaz["total"]
		self.assertQty(total["target"], 750)
		self.assertQty(total["achieved"], 580)
		self.assertQty(total["remaining"], 170)
		self.assertQty(total["achievement_pct"], 77.33)  # 580 / 750, not the mean of 75/80/60/100 (78.75)
		self.assertQty(fayyaz["average"]["achieved"], 660)  # + Multan 60 + N/A 20 without a target
		for city in ("Multan", "N/A"):
			self.assertIsNone(fayyaz["cities"][city]["target"])
			self.assertIsNone(fayyaz["cities"][city]["achievement_pct"])
			self.assertEqual(fayyaz["cities"][city]["status"], "Target Not Set")

	def test_city_with_multiple_areas_keeps_one_target(self):
		blocks, _data, _message = self.city_rows()
		fayyaz = self.officer(blocks, self.fayyaz)
		hyderabad = [r for r in fayyaz["areas"] if r["city"] == "Hyderabad"]
		self.assertEqual([(r["area"], flt(r["achieved"])) for r in hyderabad], [(self.latifabad, 100), (self.qasimabad, 50)])
		self.assertTrue(all(r.get("target") is None and r.get("remaining") is None for r in hyderabad))
		self.assertQty(sum(r["achieved"] for r in hyderabad), fayyaz["cities"]["Hyderabad"]["achieved"])
		# The area rows add up to the city rows: no carton shown twice in a total.
		self.assertQty(sum(r["achieved"] for r in fayyaz["areas"]), fayyaz["average"]["achieved"])

	def test_overachievement_and_same_city_for_two_officers(self):
		blocks, _data, _message = self.city_rows()
		nawabshah = self.officer(blocks, self.tariq)["cities"]["Nawabshah"]
		self.assertQty(nawabshah["target"], 30)
		self.assertQty(nawabshah["achieved"], 40)
		self.assertQty(nawabshah["remaining"], -10)
		self.assertQty(nawabshah["achievement_pct"], 133.33)
		self.assertEqual(nawabshah["status"], "Achieved")
		self.assertQty(self.officer(blocks, self.fayyaz)["cities"]["Nawabshah"]["achieved"], 100)

	def test_zero_sales_city(self):
		make_target(self.company, self.fayyaz, "January", 2098, self.sindh, [("Ghotki", 50), ("Sukkur", 10)])
		blocks, _data, _message = self.city_rows(
			{"from_month": "January", "from_year": 2098, "to_month": "January", "to_year": 2098}
		)
		fayyaz = self.officer(blocks, self.fayyaz)
		ghotki = fayyaz["cities"]["Ghotki"]
		self.assertEqual((flt(ghotki["target"]), flt(ghotki["achieved"]), flt(ghotki["remaining"])), (50, 0, 50))
		self.assertQty(ghotki["achievement_pct"], 0)
		self.assertQty(fayyaz["cities"]["Sukkur"]["achievement_pct"], 100)
		self.assertQty(fayyaz["total"]["achievement_pct"], 16.67)  # 10 / 60 x 100, shown to 2 decimals

	def test_range_with_region_target_and_untargeted_month(self):
		blocks, _data, _message = self.city_rows(NOV_JAN)
		fayyaz = self.officer(blocks, self.fayyaz)
		# Dec-97: Region target without cities -> one "All Cities" row with its sales by city / area.
		all_cities = fayyaz["cities"]["All Cities"]
		self.assertEqual((flt(all_cities["target"]), flt(all_cities["achieved"])), (100, 30))
		# Jan-98: no target -> Sukkur again, as a separate row without a target (never inflates the %).
		sukkur_rows = [r for r in fayyaz["rows"] if r["city"] == "Sukkur"]
		self.assertEqual([(r["target"], flt(r["achieved"])) for r in sukkur_rows], [(300, 240), (None, 10)])
		self.assertQty(fayyaz["total"]["target"], 850)
		self.assertQty(fayyaz["total"]["achieved"], 610)
		self.assertQty(fayyaz["average"]["achieved"], 700)

	def test_no_double_counting_against_other_views(self):
		_blocks, data, _message = self.city_rows(NOV_JAN)
		grand = [r for r in data if r.get("city") in ("GRAND TOTAL", "ALL SALES (incl. without target)") and not r["sales_person"]]
		_columns, overall, _message = self.run_report(NOV_JAN, report_view="Overall")
		overall_total = next(r for r in overall if r["row_type"] == "total")
		self.assertQty(grand[0]["target"], overall_total["target"])  # 750 + 30 + 100
		self.assertQty(grand[0]["target"], 880)
		self.assertQty(grand[1]["achieved"], overall_total["achieved"])  # every carton once
		self.assertQty(overall_total["achieved"], 740)
		# Officer Wise: the same targets month by month.
		_columns, officer, _message = self.run_report(NOV, report_view="Sales Officer Wise")
		fayyaz_nov = next(r for r in officer if r["row_type"] == "line" and r["block"] == 0)
		self.assertQty(fayyaz_nov["target"], 750)
		self.assertQty(fayyaz_nov["achieved"], 660)

	def test_filters(self):
		# Sales Person
		blocks, _data, _message = self.city_rows(sales_person=[self.tariq])
		self.assertEqual(list(blocks), [f"S/O {self.tariq}".upper()])
		# City: only those cities' targets and sales.
		blocks, _data, message = self.city_rows(city=["Hyderabad"])
		fayyaz = self.officer(blocks, self.fayyaz)
		self.assertEqual(list(fayyaz["cities"]), ["Hyderabad"])
		self.assertQty(fayyaz["total"]["target"], 200)
		self.assertQty(fayyaz["total"]["achieved"], 150)
		self.assertIn("City filter", message)
		# City + Area: the area's sales against the whole city target (never split by area).
		blocks, _data, message = self.city_rows(city=["Hyderabad"], area=[self.latifabad])
		hyderabad = self.officer(blocks, self.fayyaz)["cities"]["Hyderabad"]
		self.assertEqual((flt(hyderabad["target"]), flt(hyderabad["achieved"])), (200, 100))
		self.assertIn("Area filter", message)
		# Region: Punjab has no target; its sales stay visible without one.
		blocks, _data, _message = self.city_rows(territory=[self.punjab])
		fayyaz = self.officer(blocks, self.fayyaz)
		self.assertEqual(list(fayyaz["cities"]), ["Multan"])
		self.assertIsNone(fayyaz["cities"]["Multan"]["target"])
		self.assertEqual(fayyaz["total"]["status"], "Target Not Set")
		self.assertQty(fayyaz["total"]["achieved"], 60)
		# All together.
		blocks, _data, _message = self.city_rows(
			sales_person=[self.fayyaz], territory=[self.sindh], city=["Sukkur"], area=[]
		)
		self.assertEqual(list(self.officer(blocks, self.fayyaz)["cities"]), ["Sukkur"])

	def test_city_filter_in_month_views(self):
		_columns, data, _message = self.run_report(NOV, report_view="Overall", city=["Hyderabad", "Sukkur"])
		nov = next(r for r in data if r["row_type"] == "line")
		self.assertQty(nov["target"], 500)  # 200 + 300 (Tariq has no target in these cities)
		self.assertQty(nov["achieved"], 390)  # 150 + 240

	def test_quality_note_and_unchanged_carton_logic(self):
		_columns, data, _message = self.run_report(NOV, report_view="City Wise")
		self.assertIn(f"{PREFIX}-LOOSE", data[0]["quality_notes"])


def make_target(company, sales_person, month, year, territory, cities=None, qty=None):
	return frappe.get_doc(
		{
			"doctype": "Monthly Sales Target",
			"company": company,
			"sales_person": sales_person,
			"territory": territory,
			"month": month,
			"year": str(year),
			"target_qty": qty if qty is not None else 0,
			"cities": [{"city": city, "target_qty": target} for city, target in cities or []],
		}
	).insert()


def make_item(cls, code, item_group, stock_uom, carton_factor):
	item = frappe.get_doc(
		{
			"doctype": "Item",
			"item_code": code,
			"item_name": code,
			"item_group": item_group,
			"stock_uom": stock_uom,
			"is_stock_item": 0,
			"item_defaults": [
				{"company": cls.company, "buying_cost_center": cls.cost_center, "selling_cost_center": cls.cost_center}
			],
		}
	)
	if carton_factor:
		item.append("uoms", {"uom": "Carton", "conversion_factor": carton_factor})
	return item.insert().name


def make_customer(name, territory, customer_group, city, area=None):
	customer = frappe.get_doc(
		{"doctype": "Customer", "customer_name": name, "customer_group": customer_group, "territory": territory}
	).insert().name
	if city:
		make_city(city)
		address = frappe.get_doc(
			{
				"doctype": "Address",
				"address_title": name,
				"address_type": "Billing",
				"address_line1": "Main Road",
				"city": city,
				"custom_area": area,
				"country": frappe.db.get_value("Country", "Pakistan") or frappe.db.get_value("Country", {}),
				"is_primary_address": 1,
				"links": [{"link_doctype": "Customer", "link_name": customer}],
			}
		).insert()
		frappe.db.set_value("Customer", customer, "customer_primary_address", address.name)
	return customer
