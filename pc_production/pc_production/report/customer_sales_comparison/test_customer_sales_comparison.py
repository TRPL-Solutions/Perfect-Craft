# Copyright (c) 2026, TRPL Solutions and contributors
# For license information, please see license.txt

"""Tests of the sales comparison reports and monthly targets:
Customer Sales Comparison (REPORT 1-3), Interior Sindh City Wise Sales (REPORT 5), Year Wise Sale
Summary (REPORT 4: brand shares), Sales Person Target Achievement + Monthly Sales Target (REPORT 6),
report_utils (continuous range, dependent filter options, company access) and Sales Report
Settings defaults.

All fixtures are created inside one transaction and rolled back by FrappeTestCase; a
before_commit guard makes any accidental commit fail. Dates are Nov 2098 - Feb 2099 so real data
never overlaps.

Fixture (cartons; every figure below is computed by hand):
  Items      SCT-PK10  brand PK, SKU 10#, Sub-Category A, stock Nos, Carton = 20 Nos
             SCT-PW10  brand PW, SKU 10#, Sub-Category A, stock Nos, Carton = 25 Nos
             SCT-PB12  brand PB, SKU 12#, Sub-Category B, stock UOM Carton (fractions allowed)
             SCT-LOOSE brand PK, no Carton UOM (never counted, listed in the notes)
  Customers  A Karachi / South, B Lahore / North, C no territory / no address (N/A)
  Invoices   Nov-98  A  PK10 200 Nos = 10                    Ali 100%
             Dec-98  (nothing: zero month)
             Jan-99  A  PW10  50 Nos = 2  (+ LOOSE 7 Nos)    Ali 100%
             Jan-99  B  PK10   3 Carton = 3                  Ali 60% / Bilal 40%
             Jan-99  C  PB12 2.5 Carton = 2.5                no Sales Team (Unassigned)
             Feb-99  B  PK10 400 Nos = 20                    Bilal 100%
             Feb-99  return of the Jan A invoice: PW10 -25 Nos = -1 (Ali, copied team)
             Draft and cancelled invoices are never counted.
  Months     Nov-98 10 | Dec-98 0 | Jan-99 7.5 | Feb-99 19 = 36.5 (4 months, average 9.125)
  Customers  A 11 (PK 10, PW 1), B 23 (PK 23), C 2.5 (PB 2.5)
  Officers   Ali 10 + 2 + 1.8 - 1 = 12.8, Bilal 1.2 + 20 = 21.2, Unassigned 2.5 (= 36.5)
"""

from unittest import mock

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import flt, getdate

from pc_production.pc_production.report.customer_sales_comparison.customer_sales_comparison import (
	execute as run_comparison,
)
from pc_production.pc_production.report.interior_sindh_city_wise_sales import (
	interior_sindh_city_wise_sales as city_report,
)
from pc_production.pc_production.report.sales_person_target_achievement import (
	sales_person_target_achievement as target_report,
)
from pc_production.pc_production.report.year_wise_sale_summary.year_wise_sale_summary import (
	execute as run_brand_report,
)
from pc_production.pc_production import report_utils
from pc_production.pc_production.doctype.city.test_city import make_city

PREFIX = "SCT"
PERIOD = {"from_month": "November", "from_year": 2098, "to_month": "February", "to_year": 2099}


def _block_commit():
	raise AssertionError("Sales comparison tests must never commit")


class TestSalesComparisonReports(FrappeTestCase):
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
			{"company": cls.company, "docstatus": 1, "posting_date": ["between", ["2098-11-01", "2099-02-28"]]},
		)
		if existing:
			raise AssertionError(f"Test window already contains {existing} real invoices")

		for year in (2098, 2099):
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

	def setUp(self):
		# Every test starts from the class fixtures: what a test adds is rolled back after it.
		frappe.set_user("Administrator")
		frappe.db.savepoint("sct_test")

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback(save_point="sct_test")
		frappe.clear_document_cache("Sales Report Settings", "Sales Report Settings")

	# ------------------------------------------------------------
	# fixtures
	# ------------------------------------------------------------

	@classmethod
	def make_masters(cls):
		if not frappe.db.exists("UOM", "Carton"):
			frappe.get_doc({"doctype": "UOM", "uom_name": "Carton", "must_be_whole_number": 0}).insert()
		else:
			frappe.db.set_value("UOM", "Carton", "must_be_whole_number", 0)

		cls.region = make_tree("Territory", f"{PREFIX} Region", "All Territories", is_group=1)
		cls.south = make_tree("Territory", f"{PREFIX} South", cls.region)
		cls.north = make_tree("Territory", f"{PREFIX} North", cls.region)

		root_sp = frappe.db.get_value("Sales Person", {"parent_sales_person": ["in", ["", None]]}, "name")
		cls.sp_group = make_tree("Sales Person", f"{PREFIX} Officers", root_sp, is_group=1)
		cls.ali = make_tree("Sales Person", f"{PREFIX} Ali", cls.sp_group)
		cls.bilal = make_tree("Sales Person", f"{PREFIX} Bilal", cls.sp_group)

		cls.pk = make_brand(f"{PREFIX} Perfect King", "PK", 1)
		cls.pw = make_brand(f"{PREFIX} Perfect Weld", "PW", 2)
		cls.pb = make_brand(f"{PREFIX} Perfect Bridge", "PB", 3)

		cls.sub_a = make_item_group(f"{PREFIX} Sub-Category A")
		cls.sub_b = make_item_group(f"{PREFIX} Sub-Category B")
		cls.sku10 = frappe.get_doc({"doctype": "SKU", "sku_name": f"{PREFIX} 10#", "item_group": cls.sub_a}).insert().name
		cls.sku12 = frappe.get_doc({"doctype": "SKU", "sku_name": f"{PREFIX} 12#", "item_group": cls.sub_b}).insert().name

		cls.pk10 = make_item(cls, f"{PREFIX}-PK10", cls.pk, cls.sku10, cls.sub_a, "Nos", 20)
		cls.pw10 = make_item(cls, f"{PREFIX}-PW10", cls.pw, cls.sku10, cls.sub_a, "Nos", 25)
		cls.pb12 = make_item(cls, f"{PREFIX}-PB12", cls.pb, cls.sku12, cls.sub_b, "Carton", None)
		cls.loose = make_item(cls, f"{PREFIX}-LOOSE", cls.pk, cls.sku10, cls.sub_a, "Nos", None)

		group = frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
		cls.cust_a = make_customer(f"{PREFIX} Abid Traders", cls.south, group)
		cls.cust_b = make_customer(f"{PREFIX} Bashir Hardware", cls.north, group)
		cls.cust_c = make_customer(f"{PREFIX} Chaudhry Store", None, group)
		# ERPNext gives a new customer the default territory: clear it (a customer without Region).
		frappe.db.set_value("Customer", cls.cust_c, "territory", None)
		frappe.db.set_value("Customer", cls.cust_a, "customer_primary_address", make_address(cls.cust_a, "Karachi"))
		frappe.db.set_value("Customer", cls.cust_b, "customer_primary_address", make_address(cls.cust_b, "Lahore"))

	@classmethod
	def make_invoices(cls):
		inv = cls.make_invoice
		inv(cls.cust_a, [(cls.pk10, 200, "Nos", 1)], "2098-11-15", [(cls.ali, 100)])
		cls.jan_a = inv(cls.cust_a, [(cls.pw10, 50, "Nos", 1), (cls.loose, 7, "Nos", 1)], "2099-01-10", [(cls.ali, 100)])
		inv(cls.cust_b, [(cls.pk10, 3, "Carton", 20)], "2099-01-12", [(cls.ali, 60), (cls.bilal, 40)])
		inv(cls.cust_c, [(cls.pb12, 2.5, "Carton", 1)], "2099-01-20")
		inv(cls.cust_b, [(cls.pk10, 400, "Nos", 1)], "2099-02-05", [(cls.bilal, 100)])
		cls.make_return(cls.jan_a, "2099-02-10", {cls.pw10: -25})
		# Never counted.
		inv(cls.cust_a, [(cls.pk10, 1000, "Nos", 1)], "2099-01-15", [(cls.ali, 100)], submit=False)
		cancelled = inv(cls.cust_b, [(cls.pk10, 1000, "Nos", 1)], "2099-01-16", [(cls.bilal, 100)])
		frappe.get_doc("Sales Invoice", cancelled).cancel()

	@classmethod
	def make_invoice(cls, customer, items, posting_date, team=None, submit=True):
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
		for sales_person, pct in team or []:
			si.append("sales_team", {"sales_person": sales_person, "allocated_percentage": pct})
		si.insert()
		if submit:
			si.submit()
		return si.name

	@classmethod
	def make_return(cls, against, posting_date, qty_map):
		from erpnext.controllers.sales_and_purchase_return import make_return_doc

		ret = make_return_doc("Sales Invoice", against)
		ret.set_posting_time = 1
		ret.posting_date = ret.due_date = posting_date
		ret.items = [row for row in ret.items if row.item_code in qty_map]
		for row in ret.items:
			row.qty = qty_map[row.item_code]
		ret.insert()
		ret.submit()
		return ret.name

	# ------------------------------------------------------------
	# helpers
	# ------------------------------------------------------------

	def filters(self, **kwargs):
		return {"company": self.company, **PERIOD, **kwargs}

	def comparison(self, **kwargs):
		columns, data = run_comparison(self.filters(**kwargs))
		return columns, data

	@staticmethod
	def row(data, label):
		return next(r for r in data if r.get("month") == label or r.get("name") == label)

	@staticmethod
	def col(columns, label):
		return next(c["fieldname"] for c in columns if c["label"] == label)

	def assertQty(self, actual, expected, msg=None):
		self.assertAlmostEqual(flt(actual), expected, places=4, msg=msg)

	# ------------------------------------------------------------
	# report_utils: continuous range, validation, options, company access
	# ------------------------------------------------------------

	def test_month_range_cross_year(self):
		f = frappe._dict(**PERIOD)
		months = report_utils.get_month_range(f)
		self.assertEqual([m.label for m in months], ["Nov-98", "Dec-98", "Jan-99", "Feb-99"])
		self.assertEqual((f.from_date, f.to_date), (getdate("2098-11-01"), getdate("2099-02-28")))

	def test_month_range_same_month_names_different_years(self):
		f = frappe._dict(from_month="January", from_year=2098, to_month="January", to_year=2099)
		labels = [m.label for m in report_utils.get_month_range(f)]
		self.assertEqual(len(labels), 13)
		self.assertEqual((labels[0], labels[-1]), ("Jan-98", "Jan-99"))

	def test_month_range_single_month_and_full_year(self):
		single = frappe._dict(from_month="March", from_year=2099, to_month="March", to_year=2099)
		self.assertEqual(len(report_utils.get_month_range(single)), 1)
		self.assertEqual((single.from_date, single.to_date), (getdate("2099-03-01"), getdate("2099-03-31")))
		year = frappe._dict(from_month="January", from_year=2099, to_month="December", to_year=2099)
		self.assertEqual(len(report_utils.get_month_range(year)), 12)

	def test_month_range_leap_year(self):
		f = frappe._dict(from_month="February", from_year=2096, to_month="February", to_year=2096)
		report_utils.get_month_range(f)
		self.assertEqual(f.to_date, getdate("2096-02-29"))
		f = frappe._dict(from_month="February", from_year=2099, to_month="February", to_year=2099)
		report_utils.get_month_range(f)
		self.assertEqual(f.to_date, getdate("2099-02-28"))

	def test_invalid_period_and_filters(self):
		with self.assertRaises(frappe.ValidationError):
			run_comparison(self.filters(from_month="March", from_year=2099, to_month="January", to_year=2099))
		with self.assertRaises(frappe.ValidationError):
			run_comparison(self.filters(from_month="Smarch"))
		with self.assertRaises(frappe.ValidationError):
			run_comparison({**PERIOD})
		with self.assertRaises(frappe.ValidationError):
			run_comparison(self.filters(company=f"{PREFIX} No Such Company"))

	def test_unauthorized_company(self):
		denied = {"Company": [{"doc": f"{PREFIX} Some Other Company"}]}
		with mock.patch("frappe.permissions.get_user_permissions", return_value=denied):
			for run in (run_comparison, city_report.execute, target_report.execute, run_brand_report):
				with self.assertRaises(frappe.PermissionError):
					run(self.filters())

	def test_dependent_filter_options(self):
		options = report_utils.get_sales_filter_options
		self.assertEqual(options("City", territory=[self.south], all=1), ["Karachi"])
		self.assertIn("Lahore", options("City", territory=[self.region], all=1))
		# Only this test's customers: the site may have real customers in Lahore too.
		customers = [o["value"] for o in options("Customer", city=["Lahore"], all=1) if o["value"].startswith(PREFIX)]
		self.assertEqual(customers, [self.cust_b])
		customers = [o["value"] for o in options("Customer", territory=[self.south], all=1)]
		self.assertEqual(customers, [self.cust_a])
		skus = [o["value"] for o in options("SKU", brand=[self.pb], all=1)]
		self.assertEqual(skus, [self.sku12])
		skus = [o["value"] for o in options("SKU", item_group=[self.sub_a], all=1)]
		self.assertEqual(skus, [self.sku10])
		with self.assertRaises(frappe.PermissionError):
			options("User")

	# ------------------------------------------------------------
	# REPORT 1: Customer Wise
	# ------------------------------------------------------------

	def test_customer_wise_all_customers(self):
		columns, data = self.comparison(report_view="Customer Wise")
		labels = [c["label"] for c in columns]
		self.assertEqual(labels[1:4], [f"{PREFIX} Bashir Hardware", f"{PREFIX} Abid Traders", f"{PREFIX} Chaudhry Store"])
		a, b, c = (self.col(columns, f"{PREFIX} {n}") for n in ("Abid Traders", "Bashir Hardware", "Chaudhry Store"))
		months = [r for r in data if r["row_type"] == "line"]
		self.assertEqual([r["month"] for r in months], ["Nov-98", "Dec-98", "Jan-99", "Feb-99"])
		self.assertEqual([r["total"] for r in months], [10, 0, 7.5, 19])
		dec = self.row(data, "Dec-98")
		self.assertEqual((dec[a], dec[b], dec[c]), (0, 0, 0))
		total = self.row(data, "TOTAL CTN")
		self.assertQty(total[a], 11)
		self.assertQty(total[b], 23)
		self.assertQty(total[c], 2.5)
		self.assertQty(total["total"], 36.5)
		average = self.row(data, "AVERAGE PER MONTH")
		self.assertQty(average["total"], 9.125)
		self.assertQty(average[b], 5.75)
		self.assertIn("no Carton UOM", total["quality_notes"])
		self.assertIn(f"{PREFIX}-LOOSE", total["quality_notes"])
		self.assertIn("NOV 2098 TO FEB 2099", total["report_title"])

	def test_customer_wise_single_and_multiple(self):
		columns, data = self.comparison(customer=[self.cust_c])
		self.assertEqual([c["label"] for c in columns][1:-1], [f"{PREFIX} Chaudhry Store"])
		self.assertQty(self.row(data, "TOTAL CTN")["total"], 2.5)

		columns, data = self.comparison(customer=[self.cust_a, self.cust_b])
		self.assertEqual(len(columns), 4)
		self.assertQty(self.row(data, "TOTAL CTN")["total"], 34)

	def test_customer_wise_selected_customer_without_sales(self):
		group = frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
		idle = make_customer(f"{PREFIX} Idle Customer", self.south, group)
		columns, data = self.comparison(customer=[idle, self.cust_a])
		field = self.col(columns, f"{PREFIX} Idle Customer")
		self.assertEqual(self.row(data, "TOTAL CTN")[field], 0)

	def test_filters_brand_subcategory_sku_region_city_officer(self):
		cases = [
			({"brand": [self.pk]}, 33),
			({"brand": [self.pk, self.pw]}, 34),
			({"item_group": [self.sub_b]}, 2.5),
			({"sku": [self.sku10]}, 34),
			({"territory": [self.south]}, 11),
			({"territory": [self.region]}, 34),
			({"city": ["Lahore"]}, 23),
			({"sales_person": [self.ali]}, 12.8),
			({"sales_person": [self.bilal]}, 21.2),
			({"sales_person": [self.sp_group]}, 34),
			({"territory": [self.north], "brand": [self.pk], "sales_person": [self.bilal]}, 21.2),
			({"territory": [self.south], "brand": [self.pb]}, 0),
		]
		for kwargs, expected in cases:
			_columns, data = self.comparison(**kwargs)
			self.assertQty(self.row(data, "TOTAL CTN")["total"], expected, kwargs)

	def test_brand_and_subcategory_intersection(self):
		cases = [
			({"brand": [self.pk], "item_group": [self.sub_a]}, 33),  # PK items are all Sub-Category A
			({"brand": [self.pk], "item_group": [self.sub_b]}, 0),  # no PK item in B: empty intersection
			({"brand": [self.pb], "item_group": [self.sub_b]}, 2.5),
			({"brand": [self.pk, self.pb], "item_group": [self.sub_b]}, 2.5),
			({"brand": [self.pw], "item_group": [self.sub_a], "sku": [self.sku10]}, 1),
		]
		for kwargs, expected in cases:
			_columns, data = self.comparison(**kwargs)
			self.assertQty(self.row(data, "TOTAL CTN")["total"], expected, kwargs)
		options = report_utils.get_sales_filter_options
		both = [o["value"] for o in options("SKU", brand=[self.pk], item_group=[self.sub_a], all=1)]
		self.assertEqual(both, [self.sku10])
		self.assertEqual(options("SKU", brand=[self.pk], item_group=[self.sub_b], all=1), [])

	def test_officer_split_never_duplicates(self):
		ali = self.row(self.comparison(sales_person=[self.ali])[1], "TOTAL CTN")["total"]
		bilal = self.row(self.comparison(sales_person=[self.bilal])[1], "TOTAL CTN")["total"]
		everyone = self.row(self.comparison()[1], "TOTAL CTN")["total"]
		unassigned = 2.5
		self.assertQty(ali + bilal + unassigned, everyone)

	# ------------------------------------------------------------
	# REPORT 2: Customer & Brand Wise
	# ------------------------------------------------------------

	def test_customer_brand_wise(self):
		columns, data = self.comparison(report_view="Customer & Brand Wise")
		labels = [c["label"] for c in columns]
		self.assertEqual(labels[-1], "Grand Total")
		total = self.row(data, "TOTAL CTN")
		get = lambda label: total[self.col(columns, label)]  # noqa: E731
		self.assertQty(get(f"{PREFIX} Abid Traders – PK"), 10)
		self.assertQty(get(f"{PREFIX} Abid Traders – PW"), 1)
		self.assertQty(get(f"{PREFIX} Abid Traders – Total"), 11)
		self.assertQty(get(f"{PREFIX} Bashir Hardware – PK"), 23)
		self.assertQty(get(f"{PREFIX} Bashir Hardware – Total"), 23)
		self.assertQty(get(f"{PREFIX} Chaudhry Store – PB"), 2.5)
		self.assertQty(total["total"], 36.5)
		subtotals = sum(total[c["fieldname"]] for c in columns if c.get("subtotal"))
		self.assertQty(subtotals, total["total"])
		# Grouped print headers: customer over brand.
		pk = next(c for c in columns if c["label"] == f"{PREFIX} Abid Traders – PK")
		self.assertEqual((pk["group_label"], pk["sub_label"]), (f"{PREFIX} Abid Traders", "PK"))
		for row in data:
			if row["row_type"] == "line":
				self.assertQty(sum(row[c["fieldname"]] for c in columns if c.get("subtotal")), row["total"])

	def test_customer_brand_wise_selected_brands(self):
		columns, data = self.comparison(report_view="Customer & Brand Wise", brand=[self.pk, self.pb])
		labels = [c["label"] for c in columns]
		self.assertIn(f"{PREFIX} Abid Traders – PB", labels)  # selected brand shown for every customer
		self.assertNotIn(f"{PREFIX} Abid Traders – PW", labels)
		self.assertQty(self.row(data, "TOTAL CTN")["total"], 35.5)

	# ------------------------------------------------------------
	# REPORT 3: Region Customer Performance
	# ------------------------------------------------------------

	def test_region_customer_performance(self):
		columns, data = self.comparison(report_view="Region Customer Performance", territory=[self.region])
		labels = [c["label"] for c in columns]
		self.assertEqual(labels[1:3], [f"{PREFIX} Bashir Hardware (Lahore)", f"{PREFIX} Abid Traders (Karachi)"])
		self.assertEqual(columns[1]["group_label"], self.north)
		total = self.row(data, "TOTAL CTN")
		self.assertTrue(total["report_title"].startswith(f"{PREFIX} REGION CUSTOMER PERFORMANCE"))
		self.assertIn("NOV 2098 TO FEB 2099", total["report_title"])
		self.assertQty(total["total"], 34)

		columns, data = self.comparison(report_view="Region Customer Performance")
		self.assertTrue(self.row(data, "TOTAL CTN")["report_title"].startswith("ALL REGIONS CUSTOMER PERFORMANCE"))
		self.assertEqual(columns[-2]["label"], f"{PREFIX} Chaudhry Store (N/A)")  # N/A region last

	# ------------------------------------------------------------
	# REPORT 5: Region / City / Sales Officer wise
	# ------------------------------------------------------------

	def run_city(self, view, **kwargs):
		return city_report.execute(self.filters(report_view=view, **kwargs))

	def test_city_wise(self):
		columns, data = self.run_city("City Wise")
		lines = [r for r in data if r["row_type"] == "line"]
		self.assertEqual([(r["rank"], r["name"]) for r in lines], [(1, "Lahore"), (2, "Karachi"), (3, "N/A")])
		self.assertQty(lines[0]["total"], 23)
		self.assertQty(lines[1]["avg"], 11 / 4)
		self.assertEqual([c["label"] for c in columns][2:6], ["Nov-98", "Dec-98", "Jan-99", "Feb-99"])
		month_total = self.row(data, "MONTH WISE SALE TOTAL")
		self.assertNotIn("rank", month_total)
		self.assertQty(month_total["total"], 36.5)
		self.assertQty(month_total["avg"], 36.5 / 4)
		self.assertQty(month_total["m_2099_01"], 7.5)
		average = self.row(data, "MONTHLY AVERAGE")
		self.assertQty(average["m_2099_02"], 19 / 4)  # client convention: month total / months
		self.assertQty(average["total"], 36.5 / 4)
		self.assertQty(sum(r["total"] for r in lines), month_total["total"])

	def test_city_wise_selected_city_without_sales(self):
		_columns, data = self.run_city("City Wise", city=["Lahore", "Quetta"])
		names = [r["name"] for r in data if r["row_type"] == "line"]
		self.assertEqual(names, ["Lahore", "Quetta"])

	def test_region_wise_and_officer_wise(self):
		_columns, data = self.run_city("Region Wise")
		lines = {r["name"]: r["total"] for r in data if r["row_type"] == "line"}
		self.assertEqual(set(lines), {self.north, self.south, "N/A"})
		self.assertQty(lines[self.north], 23)

		_columns, data = self.run_city("Sales Officer Wise")
		lines = {r["name"]: r["total"] for r in data if r["row_type"] == "line"}
		self.assertQty(lines[self.ali], 12.8)
		self.assertQty(lines[self.bilal], 21.2)
		self.assertQty(lines["Unassigned"], 2.5)
		self.assertQty(sum(lines.values()), 36.5)
		self.assertEqual([r["name"] for r in data if r["row_type"] == "line"][0], self.bilal)

		_columns, data = self.run_city("Sales Officer Wise", sales_person=[self.ali])
		lines = {r["name"]: r["total"] for r in data if r["row_type"] == "line"}
		self.assertEqual(set(lines), {self.ali})
		self.assertQty(lines[self.ali], 12.8)

	def test_ranking_ties_by_name(self):
		months = report_utils.get_month_range(frappe._dict(from_month="January", from_year=2099, to_month="January", to_year=2099))
		groups = {"Zeta": {(2099, 1): 5}, "Alpha": {(2099, 1): 5}, "Mid": {(2099, 1): 9}}
		data = city_report.get_data(groups, months, frappe._dict(title="", period="", scope=""), "")
		self.assertEqual([(r["rank"], r["name"]) for r in data if r["row_type"] == "line"], [(1, "Mid"), (2, "Alpha"), (3, "Zeta")])

	# ------------------------------------------------------------
	# REPORT 4: Brand shares (Year Wise Sale Summary)
	# ------------------------------------------------------------

	def test_brand_shares(self):
		columns, data = run_brand_report(self.filters())
		field = {c["label"]: c["fieldname"] for c in columns}
		pk, pw, pb = field[f"{PREFIX} Perfect King"], field[f"{PREFIX} Perfect Weld"], field[f"{PREFIX} Perfect Bridge"]
		pk_pct = next(c["fieldname"] for c in columns if c["label"] == "% PK")
		pw_pct = next(c["fieldname"] for c in columns if c["label"] == "% PW")
		self.assertEqual([r["month"] for r in data[:4]], ["Nov-98", "Dec-98", "Jan-99", "Feb-99"])

		jan = self.row(data, "Jan-99")
		self.assertQty(jan[pk], 3)
		self.assertQty(jan[pw], 2)
		self.assertQty(jan[pb], 2.5)
		self.assertQty(jan[pk_pct], 40)
		self.assertIsNone(self.row(data, "Dec-98")[pk_pct])  # zero month: no share

		total = self.row(data, "TOTAL CTN")
		self.assertQty(total[pk], 33)
		self.assertQty(total[pk_pct], 33 / 36.5 * 100)  # weighted, never a sum of monthly %
		average = self.row(data, "AVERAGE PER MONTH")
		self.assertQty(average[pk], 33 / 4)
		monthly_pk = [100, 40, 20 / 19 * 100]  # Nov, Jan, Feb (Dec: no sales)
		self.assertQty(average[pk_pct], sum(monthly_pk) / 3)
		self.assertQty(self.row(data, "MAX CTN")[pk], 20)
		self.assertQty(self.row(data, "MIN CTN")[pk], 0)  # Dec counts as a zero month
		self.assertQty(self.row(data, "MAX CTN")[pk_pct], 20 / 19 * 100)
		self.assertQty(self.row(data, "MIN CTN")[pk_pct], 40)
		self.assertQty(self.row(data, "Feb-99")[pw_pct], -1 / 19 * 100)

	def test_brand_shares_negative_month(self):
		columns, data = run_brand_report(self.filters(brand=[self.pw]))
		pct = next(c["fieldname"] for c in columns if c["label"] == "% PW")
		self.assertQty(self.row(data, "Feb-99")["total"], -1)
		self.assertIsNone(self.row(data, "Feb-99")[pct])  # net-negative month: no misleading share
		self.assertQty(self.row(data, "Jan-99")[pct], 100)

	def test_brand_report_three_brands_and_customers(self):
		columns, data = run_brand_report(self.filters(brand=[self.pk, self.pw, self.pb]))
		self.assertEqual(len([c for c in columns if c["fieldtype"] == "Percent"]), 3)
		columns, data = run_brand_report(self.filters(customer=[self.cust_a, self.cust_c]))
		self.assertQty(self.row(data, "TOTAL CTN")["total"], 13.5)

	# ------------------------------------------------------------
	# Monthly Sales Target
	# ------------------------------------------------------------

	def make_target(self, sales_person, month, year, qty, territory=None):
		return frappe.get_doc(
			{
				"doctype": "Monthly Sales Target",
				"company": self.company,
				"sales_person": sales_person,
				"territory": territory,
				"month": month,
				"year": str(year),
				"target_qty": qty,
			}
		).insert()

	def make_standard_targets(self):
		self.make_target(self.ali, "November", 2098, 8, self.south)
		self.make_target(self.ali, "January", 2099, 5, self.south)
		self.make_target(self.bilal, "January", 2099, 1.2, self.north)
		self.make_target(self.bilal, "February", 2099, 25, self.north)

	def test_target_validation(self):
		target = self.make_target(self.ali, "March", 2099, 10, self.south)
		with self.assertRaises(frappe.DuplicateEntryError):
			self.make_target(self.ali, "March", 2099, 3, self.south)
		with self.assertRaises(frappe.DuplicateEntryError):
			self.make_target(self.ali, "March", 2099, 3, self.region)  # parent region overlaps
		with self.assertRaises(frappe.DuplicateEntryError):
			self.make_target(self.ali, "March", 2099, 3)  # all regions overlaps
		self.make_target(self.ali, "March", 2099, 4, self.north)  # other region: fine
		self.make_target(self.bilal, "March", 2099, 4, self.south)  # other officer: fine
		with self.assertRaises(frappe.ValidationError):
			self.make_target(self.ali, "April", 2099, -5, self.south)
		with self.assertRaises(frappe.ValidationError):
			self.make_target(self.sp_group, "April", 2099, 5, self.south)  # group sales person

		# Frappe skips versions in tests (insert / save default ignore_version to
		# frappe.flags.in_test); a real save keeps the history through track_changes.
		target.target_qty = 12
		target.save(ignore_version=False)
		self.assertEqual(frappe.db.get_value("Monthly Sales Target", target.name, "target_qty"), 12)
		self.assertTrue(frappe.db.exists("Version", {"ref_doctype": "Monthly Sales Target", "docname": target.name}))

	def test_target_report_officer_wise(self):
		self.make_standard_targets()
		_columns, data = target_report.execute(self.filters(report_view="Sales Officer Wise"))[:2]
		blocks = self.blocks(data)
		ali = blocks[f"S/O {self.ali}".upper()]
		nov, dec, jan, feb = ali["lines"]
		self.assertEqual((nov["target"], nov["achieved"], nov["status"]), (8, 10, "Achieved"))
		self.assertQty(nov["achievement_pct"], 125)
		self.assertQty(nov["excess"], 2)
		self.assertEqual(dec["status"], "Target Not Set")
		self.assertIsNone(dec["achievement_pct"])  # never 100% without a target
		self.assertQty(jan["achieved"], 3.8)
		self.assertQty(jan["achievement_pct"], 76)
		self.assertEqual(jan["status"], "Not Achieved")
		self.assertEqual(feb["status"], "Target Not Set")

		total = ali["total"]
		self.assertQty(total["target"], 13)
		self.assertQty(total["achieved"], 12.8)
		self.assertQty(total["achievement_pct"], 13.8 / 13 * 100)  # targeted months only
		self.assertQty(total["excess"], 0.8)
		self.assertIn("2 of 4 months targeted", total["status"])
		average = ali["average"]
		self.assertQty(average["target"], 13 / 4)
		self.assertQty(average["achieved"], 12.8 / 4)
		self.assertQty(average["achievement_pct"], total["achievement_pct"])  # never a mean of monthly %

		bilal = blocks[f"S/O {self.bilal}".upper()]
		jan, feb = bilal["lines"][2], bilal["lines"][3]
		self.assertEqual(jan["status"], "Achieved")  # exactly on target
		self.assertQty(jan["achievement_pct"], 100)
		self.assertQty(feb["excess"], -5)
		self.assertEqual(feb["status"], "Not Achieved")
		self.assertIn("UNASSIGNED", " ".join(blocks))
		achieved = sum(b["total"]["achieved"] for b in blocks.values())
		self.assertQty(achieved, 36.5)  # every carton once over the officers

	def test_target_report_region_and_overall(self):
		self.make_standard_targets()
		_columns, data = target_report.execute(self.filters(report_view="Region Wise"))[:2]
		blocks = self.blocks(data)
		south = blocks[f"REGION: {self.south}".upper()]["total"]
		north = blocks[f"REGION: {self.north}".upper()]["total"]
		self.assertQty(south["target"], 13)
		self.assertQty(south["achieved"], 11)
		self.assertQty(north["target"], 26.2)
		self.assertQty(north["achieved"], 23)
		self.assertQty(sum(b["total"]["achieved"] for b in blocks.values()), 36.5)
		self.assertQty(sum(b["total"]["target"] for b in blocks.values()), 39.2)  # no target counted twice

		_columns, data = target_report.execute(self.filters(report_view="Region Wise", territory=[self.region]))[:2]
		blocks = self.blocks(data)
		self.assertEqual(len(blocks), 1)
		self.assertQty(next(iter(blocks.values()))["total"]["target"], 39.2)

		_columns, data = target_report.execute(self.filters(report_view="Overall"))[:2]
		overall = next(iter(self.blocks(data).values()))["total"]
		self.assertQty(overall["target"], 39.2)
		self.assertQty(overall["achieved"], 36.5)

	def test_target_report_no_targets(self):
		_columns, data = target_report.execute(self.filters(report_view="Overall"))[:2]
		total = next(iter(self.blocks(data).values()))["total"]
		self.assertEqual(total["status"], "Target Not Set")
		self.assertIsNone(total["achievement_pct"])

	def test_target_entry_from_report(self):
		save = target_report.save_month_targets
		rows = [{"year": "2099", "month": "January", "target_qty": 7}, {"year": "2099", "month": "February", "target_qty": ""}]
		result = save(self.company, self.ali, frappe.as_json(rows), self.south)
		self.assertEqual(result, {"created": 1, "updated": 0})
		rows[0]["target_qty"] = 9
		self.assertEqual(save(self.company, self.ali, frappe.as_json(rows), self.south), {"created": 0, "updated": 1})
		months = target_report.get_month_targets(self.company, self.ali, "January", 2099, "February", 2099, self.south)
		self.assertEqual([(m["month"], m["target_qty"]) for m in months], [("January", 9), ("February", None)])

	def test_unauthorized_target_modification(self):
		user = make_user(f"{PREFIX.lower()}-reader@example.com", ["Sales User"])
		frappe.set_user(user)
		try:
			with self.assertRaises(frappe.PermissionError):
				target_report.save_month_targets(
					self.company, self.ali, frappe.as_json([{"year": "2099", "month": "May", "target_qty": 5}])
				)
			with self.assertRaises(frappe.PermissionError):
				self.make_target(self.ali, "May", 2099, 5)
		finally:
			frappe.set_user("Administrator")

	def test_direct_api_permissions(self):
		"""Server-side checks, independent of the report JavaScript."""
		from frappe.desk.query_report import run as run_report

		from pc_production.production_stage import get_stage_defaults

		nobody = make_user(f"{PREFIX.lower()}-nobody@example.com", [])
		frappe.set_user(nobody)
		try:
			with self.assertRaises(frappe.PermissionError):
				run_report("Customer Sales Comparison", filters=self.filters())
			with self.assertRaises(frappe.PermissionError):
				target_report.get_month_targets(self.company, self.ali, "January", 2099, "February", 2099)
			with self.assertRaises(frappe.PermissionError):
				target_report.save_month_targets(self.company, self.ali, frappe.as_json([{"year": "2099", "month": "June", "target_qty": 5}]))
			with self.assertRaises(frappe.PermissionError):
				get_stage_defaults("any", self.company, "Stock Entry")
		finally:
			frappe.set_user("Administrator")
		self.assertFalse(frappe.db.exists("Monthly Sales Target", {"sales_person": self.ali, "month": "June"}))

	@staticmethod
	def blocks(data):
		blocks, current = {}, None
		for row in data:
			if row["row_type"] == "heading":
				current = blocks.setdefault(row["month"], {"lines": []})
			elif row["row_type"] == "line":
				current["lines"].append(row)
			else:
				current[row["row_type"]] = row
		return blocks

	# ------------------------------------------------------------
	# Sales Report Settings defaults
	# ------------------------------------------------------------

	def test_report_defaults(self):
		gone = make_brand(f"{PREFIX} Retired Brand", "RB", 9)
		settings = frappe.get_doc("Sales Report Settings")
		settings.set("defaults", [])
		settings.append("defaults", {"filter_doctype": "Brand", "value": self.pk})
		settings.append("defaults", {"filter_doctype": "Brand", "value": gone})
		settings.append("defaults", {"filter_doctype": "Territory", "value": self.south})
		settings.save()
		frappe.clear_document_cache("Sales Report Settings", "Sales Report Settings")
		defaults = report_utils.get_report_defaults()
		self.assertEqual(defaults.brand, [self.pk, gone])
		self.assertEqual(defaults.territory, [self.south])
		self.assertEqual(defaults.sales_person, [])  # nothing configured: all

		frappe.delete_doc("Brand", gone, force=1)
		frappe.clear_document_cache("Sales Report Settings", "Sales Report Settings")
		self.assertEqual(report_utils.get_report_defaults().brand, [self.pk])  # deleted record skipped

		settings = frappe.get_doc("Sales Report Settings")
		settings.append("defaults", {"filter_doctype": "Territory", "value": self.south})
		with self.assertRaises(frappe.ValidationError):
			settings.save()  # listed twice

	def test_report_defaults_permission(self):
		user = make_user(f"{PREFIX.lower()}-viewer@example.com", ["Sales User"])
		frappe.set_user(user)
		try:
			settings = frappe.get_doc("Sales Report Settings")
			settings.append("defaults", {"filter_doctype": "Brand", "value": self.pk})
			with self.assertRaises(frappe.PermissionError):
				settings.save()
		finally:
			frappe.set_user("Administrator")


# ------------------------------------------------------------
# fixture helpers
# ------------------------------------------------------------


def make_tree(doctype, name, parent, is_group=0):
	name_field = {"Territory": "territory_name", "Sales Person": "sales_person_name"}[doctype]
	parent_field = {"Territory": "parent_territory", "Sales Person": "parent_sales_person"}[doctype]
	return frappe.get_doc({"doctype": doctype, name_field: name, parent_field: parent, "is_group": is_group}).insert().name


def make_brand(name, short_name, sort_order):
	doc = frappe.get_doc({"doctype": "Brand", "brand": name})
	if doc.meta.has_field("custom_short_name"):
		doc.custom_short_name = short_name
	if doc.meta.has_field("custom_sort_order"):
		doc.custom_sort_order = sort_order
	return doc.insert().name


def make_item_group(name):
	return frappe.get_doc({"doctype": "Item Group", "item_group_name": name, "parent_item_group": "All Item Groups"}).insert().name


def make_item(cls, code, brand, sku, item_group, stock_uom, carton_factor):
	item = frappe.get_doc(
		{
			"doctype": "Item",
			"item_code": code,
			"item_name": code,
			"item_group": item_group,
			"brand": brand,
			"custom_sku": sku,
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


def make_customer(name, territory, customer_group):
	return frappe.get_doc(
		{"doctype": "Customer", "customer_name": name, "customer_group": customer_group, "territory": territory}
	).insert().name


def make_address(customer, city):
	make_city(city)
	return frappe.get_doc(
		{
			"doctype": "Address",
			"address_title": customer,
			"address_type": "Billing",
			"address_line1": "Test Street",
			"city": city,
			"country": frappe.db.get_value("Country", "Pakistan") or frappe.db.get_value("Country", {}),
			"is_primary_address": 1,
			"links": [{"link_doctype": "Customer", "link_name": customer}],
		}
	).insert().name


def make_user(email, roles):
	if frappe.db.exists("User", email):
		return email
	user = frappe.get_doc(
		{"doctype": "User", "email": email, "first_name": email.split("@")[0], "send_welcome_email": 0, "user_type": "System User"}
	)
	for role in roles:
		user.append("roles", {"role": role})
	return user.insert(ignore_permissions=True).name


class TestClientReferenceFigures(FrappeTestCase):
	"""The client's screenshot figures fed straight into the report calculations (no database
	fixtures). Totals are recalculated independently; the sheet's own errors are asserted as
	NOT reproduced (see the comments)."""

	BRAND_SHEET = [  # TALHA H/W MULTAN - BRAND WISE SALES (2025 JULY - 2026 JULY): (PK, PW)
		((2025, 7), 1425, 1125), ((2025, 8), 710, 700), ((2025, 9), 850, 650), ((2025, 10), 1350, 1150),
		((2025, 11), 1100, 900), ((2025, 12), 200, 100), ((2026, 1), 850, 1250), ((2026, 2), 700, 550),
		((2026, 3), 200, 900), ((2026, 4), 1010, 800), ((2026, 5), 525, 825), ((2026, 6), 1005, 800),
		((2026, 7), 1005, 125),
	]

	def test_brand_sheet(self):
		from pc_production.pc_production.report.year_wise_sale_summary.year_wise_sale_summary import get_data

		cols = [
			frappe._dict(key=("PK", None), fieldname="b_0", pct_fieldname="p_0", label="Perfect King", short="PK"),
			frappe._dict(key=("PW", None), fieldname="b_1", pct_fieldname="p_1", label="Perfect Weld", short="PW"),
		]
		lines = []
		for (year, month), pk, pw in self.BRAND_SHEET:
			for brand, qty in (("PK", pk), ("PW", pw)):
				lines.append(frappe._dict(posting_date=f"{year}-{month:02d}-15", cartons=qty, factor=1, brand_key=brand, packing=None, unconverted_qty=0))
		months = [key for key, _pk, _pw in self.BRAND_SHEET]
		data = get_data(lines, cols, months, frappe._dict(title="", sales_person="", period=""), "")
		row = {r["month"]: r for r in data}

		self.assertAlmostEqual(row["Jul-25"]["p_0"], 1425 / 2550 * 100, 6)  # 55.88% (sheet 56%)
		total = row["TOTAL CTN"]
		self.assertEqual((total["b_0"], total["b_1"]), (10930, 9875))
		self.assertEqual(total["total"], 20805)  # the sheet's 11,055 is wrong
		self.assertAlmostEqual(total["p_0"], 52.535448, 5)  # weighted share (sheet: 99%, wrong)
		self.assertAlmostEqual(total["p_0"] + total["p_1"], 100, 6)
		average = row["AVERAGE PER MONTH"]
		self.assertAlmostEqual(average["total"], 20805 / 13, 6)  # 1,600 as the sheet
		mean_pk = sum(pk / (pk + pw) * 100 for _m, pk, pw in self.BRAND_SHEET) / 13
		self.assertAlmostEqual(average["p_0"], mean_pk, 6)  # 53.27%: mean of monthly shares (sheet: 57%)
		self.assertEqual(row["MAX CTN"]["b_0"], 1425)
		self.assertEqual(row["MIN CTN"]["b_1"], 100)
		self.assertAlmostEqual(row["MAX CTN"]["p_0"], 1005 / 1130 * 100, 6)  # 88.94% (sheet: 99%, from its footer)
		self.assertAlmostEqual(row["MIN CTN"]["p_0"], 200 / 1100 * 100, 6)  # 18.18% as the sheet
		self.assertAlmostEqual(row["MAX CTN"]["p_1"], 900 / 1100 * 100, 6)  # 81.82% (sheet: 89%)

	def test_city_sheet(self):
		months = report_utils.get_month_range(
			frappe._dict(from_month="January", from_year=2026, to_month="July", to_year=2026)
		)
		sheet = {  # INTERIOR SINDH - CITY WISE SALES (JAN TO JULY 2026)
			"HYDERABAD": (1163, 967, 1152, 1063, 1103, 770, 1698),
			"SUKKUR": (505, 908, 974, 850, 840, 225, 525),
			"GHOTKI": (370, 116, 625, 265, 89, 290, 493),
			"UMERKOT": (140, 30, 10, 77, 10, 30, 0),
			"BADIN": (46, 30, 46, 54, 0, 59, 55),
		}
		groups = {name: {m.key: qty for m, qty in zip(months, values)} for name, values in sheet.items()}
		data = city_report.get_data(groups, months, frappe._dict(title="", period="", scope=""), "")
		row = {r["name"]: r for r in data}
		self.assertEqual([row[n]["total"] for n in sheet], [7916, 4827, 2248, 297, 290])
		self.assertEqual(round(row["HYDERABAD"]["avg"]), 1131)
		self.assertEqual(round(row["SUKKUR"]["avg"]), 690)
		self.assertEqual([row[n]["rank"] for n in sheet], [1, 2, 3, 4, 5])  # re-ranked within the selection
		self.assertEqual(row["MONTH WISE SALE TOTAL"]["m_2026_01"], 2224)
		self.assertEqual(row["MONTH WISE SALE TOTAL"]["total"], 15578)
		self.assertEqual(round(row["MONTHLY AVERAGE"]["m_2026_01"]), 318)  # client convention: / 7 months
		self.assertEqual(round(row["MONTHLY AVERAGE"]["total"]), 2225)

	def test_target_sheet(self):
		jan = target_report.month_values(1500, 1410)
		self.assertEqual((round(jan["achievement_pct"], 2), jan["excess"], jan["status"]), (94.0, -90, "Not Achieved"))
		mar = target_report.month_values(1500, 2028)
		self.assertEqual((round(mar["achievement_pct"], 2), mar["excess"], mar["status"]), (135.2, 528, "Achieved"))
		feb = target_report.month_values(1500, 964)
		self.assertEqual(round(feb["achievement_pct"], 2), 64.27)
		exact = target_report.month_values(1500, 1500)
		self.assertEqual(exact["status"], "Achieved")
		unset = target_report.month_values(0, 300)
		self.assertEqual((unset["achievement_pct"], unset["excess"], unset["status"]), (None, None, "Target Not Set"))

	def test_customer_sheets_report_1_and_2(self):
		from pc_production.pc_production.report.customer_sales_comparison.customer_sales_comparison import get_data

		def run(sheet, months_from, months_to, brand_view):
			months = report_utils.get_month_range(frappe._dict(from_month=months_from[0], from_year=months_from[1], to_month=months_to[0], to_year=months_to[1]))
			lines, columns = [], []
			for c_idx, (customer, brands) in enumerate(sheet.items()):
				for b_idx, (brand, values) in enumerate(brands.items()):
					for m, qty in zip(months, values):
						lines.append(frappe._dict(customer=customer, brand=brand, cartons=qty, factor=1, posting_date=f"{m.year}-{m.month:02d}-10"))
					if brand_view:
						columns.append(frappe._dict(fieldname=f"c_{c_idx}_{b_idx}", customer=customer, brand=brand, subtotal=0))
				columns.append(frappe._dict(fieldname=f"c_{c_idx}" + ("_t" if brand_view else ""), customer=customer, brand=None, subtotal=1 if brand_view else 0))
			data = get_data(lines, columns, months, frappe._dict(title="", period="", scope=""), "", "")
			return {r["month"]: r for r in data}

		# REPORT 1 (Jan-25 .. Jun-25): MN TRDERS, MOOSA TRADERS, SUPER RM
		r1 = run({
			"MN": {"PK": (572, 3351, 2526, 2076, 1328, 548)},
			"MOOSA": {"PK": (581, 1938, 1512, 1172, 795, 275)},
			"SUPER RM": {"PK": (0, 221, 210, 210, 210, 0)},
		}, ("January", 2025), ("June", 2025), False)
		self.assertEqual(r1["Mar-25"]["total"], 4248)  # 2,526 + 1,512 + 210 (the brief's 2,948 is a typo)
		self.assertEqual(r1["Jan-25"]["total"], 1153)
		self.assertEqual(r1["Feb-25"]["total"], 5510)
		total = r1["TOTAL CTN"]
		self.assertEqual((total["c_0"], total["c_1"], total["c_2"], total["total"]), (10401, 6273, 851, 17525))
		average = r1["AVERAGE PER MONTH"]
		self.assertEqual([round(average[f]) for f in ("c_0", "c_1", "c_2", "total")], [1734, 1046, 142, 2921])

		# REPORT 2 (Jan-26 .. Jun-26): TALHA H/W MULTAN (PK, PW), HAIDER TOOL (PB, PK)
		r2 = run({
			"TALHA": {"PK": (800, 700, 200, 1010, 525, 1005), "PW": (1250, 550, 900, 800, 825, 800)},
			"HAIDER": {"PB": (1750, 800, 1550, 1900, 1000, 1330), "PK": (3800, 2050, 2650, 3710, 2350, 3135)},
		}, ("January", 2026), ("June", 2026), True)
		total = r2["TOTAL CTN"]
		self.assertEqual((total["c_0_0"], total["c_0_1"], total["c_0_t"]), (4240, 5125, 9365))
		self.assertEqual((total["c_1_0"], total["c_1_1"], total["c_1_t"]), (8330, 17695, 26025))
		self.assertEqual(total["total"], 35390)  # grand = sum of customer totals, nothing counted twice
		self.assertEqual(r2["Jan-26"]["total"], 7600)
		average = r2["AVERAGE PER MONTH"]
		self.assertEqual([round(average[f]) for f in ("c_0_0", "c_0_1", "c_0_t", "c_1_0", "c_1_1", "c_1_t", "total")], [707, 854, 1561, 1388, 2949, 4338, 5898])
