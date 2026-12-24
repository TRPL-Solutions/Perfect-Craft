# Copyright (c) 2026, TRPL Solutions and contributors
# For license information, please see license.txt

"""Production Stage from BOM to Work Order to Stock Entry (pc_production/production_stage.py):
mandatory BOM stage (new, amended, duplicated BOMs; older submitted BOMs), the Work Order's stage
from its own BOM with the stage's warehouses (form-less: API, Production Plan, Sales Order,
multi-level), manual overrides, the Stock Entries of the Work Order (stage, Cost Center by purpose,
warehouses, GL), older Work Orders and the removed Work Order Cost Center field.

All fixtures are created inside one transaction and rolled back (a savepoint per test); a
before_commit guard makes any accidental commit fail.
"""

import json
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, nowdate, now_datetime

from erpnext.manufacturing.doctype.work_order.work_order import make_stock_entry

from pc_production import production_stage

PREFIX = "BPS"
PROCESSES = ("Drawing", "Cutting", "Mixture Preparation", "Plant / Oven", "Packing")
STAGE = production_stage.STAGE_FIELD
IGNORE_TEST_RECORD_DEPENDENCIES = ["Company", "Cost Center", "Warehouse"]


def _block_commit():
	raise AssertionError("BOM Production Stage tests must never commit")


class TestBOMProductionStage(FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.db.before_commit.add(_block_commit)
		cls.addClassCleanup(lambda: frappe.db.before_commit._functions.clear())
		frappe.set_user("Administrator")

		cls.company = frappe.db.get_single_value("Global Defaults", "default_company") or frappe.get_all("Company", pluck="name")[0]
		cls.other_company = frappe.db.get_value("Company", {"name": ["!=", cls.company]})
		cls.other_cc = frappe.db.get_value("Cost Center", {"company": cls.other_company, "is_group": 0})
		parent_wh = frappe.db.get_value("Warehouse", {"company": cls.company, "is_group": 1})
		parent_cc = frappe.db.get_value("Cost Center", {"company": cls.company, "is_group": 1})

		def warehouse(name):
			return frappe.get_doc(
				{"doctype": "Warehouse", "warehouse_name": f"{PREFIX} {name}", "company": cls.company, "parent_warehouse": parent_wh}
			).insert().name

		def cost_center(name, **extra):
			return frappe.get_doc(
				{"doctype": "Cost Center", "cost_center_name": f"{PREFIX} {name}", "company": cls.company,
				 "parent_cost_center": parent_cc, **extra}
			).insert().name

		# Per process: Source / WIP / Target / Scrap Warehouse and Cost Center
		cls.cfg = {}
		for p in PROCESSES:
			cls.cfg[p] = {
				"source_warehouse": warehouse(f"{p} Source"),
				"wip_warehouse": warehouse(f"{p} WIP"),
				"target_warehouse": warehouse(f"{p} Target"),
				"scrap_warehouse": warehouse(f"{p} Scrap"),
				"cost_center": cost_center(p),
			}
		cls.material_cc = cost_center("Raw Material")
		cls.cfg["Drawing"]["material_cost_center"] = cls.material_cc
		cls.manual_wh, cls.item_scrap_wh, cls.company_scrap_wh = warehouse("Manual"), warehouse("Item Scrap"), warehouse("Company Scrap")

		def stage(name, rows, **extra):
			doc = frappe.get_doc({"doctype": "Production Stage", "stage_name": f"{PREFIX} {name}", **extra})
			for row in rows:
				doc.append("defaults", row)
			return doc.insert().name

		cls.stage = {p: stage(p, [{"company": cls.company, **cls.cfg[p]}]) for p in PROCESSES}
		# A stage without Target / Scrap Warehouse / Cost Center defaults, one for another company
		# only, a disabled one
		cls.partial_stage = stage("Partial", [{"company": cls.company, "source_warehouse": cls.cfg["Cutting"]["source_warehouse"],
											   "wip_warehouse": cls.cfg["Cutting"]["wip_warehouse"]}])
		cls.foreign_stage = stage("Foreign", [{"company": cls.other_company, "cost_center": cls.other_cc}])
		cls.disabled_stage = stage("Disabled", [{"company": cls.company, **cls.cfg["Packing"]}], disabled=1)

		group = frappe.db.get_value("Item Group", {"is_group": 0})

		def item(code, **extra):
			return frappe.get_doc(
				{"doctype": "Item", "item_code": f"{PREFIX}-{code}", "item_name": f"{PREFIX} {code}", "item_group": group,
				 "stock_uom": "Nos", "is_stock_item": 1, **extra}
			).insert().name

		cls.raw = item("WIRE-ROD", valuation_rate=10)
		cls.scrap_item = item("SCRAP", valuation_rate=1)
		cls.drawn = item("DRAWN")
		cls.cut = item("CUT")
		cls.packed = item("PACKED")
		cls.legacy_fg = item("LEGACY")
		cls.drawn_bom = cls.make_bom(cls.drawn, [cls.raw], "Drawing")
		cls.cut_bom = cls.make_bom(cls.cut, [cls.drawn], "Cutting")
		cls.packed_bom = cls.make_bom(cls.packed, [cls.cut], "Packing")
		cls.scrap_fg = item("SCRAP-FG")
		cls.scrap_bom = cls.make_bom(cls.scrap_fg, [cls.raw], "Drawing", secondary_items=[
			{"item_code": cls.scrap_item, "secondary_item_type": "Scrap", "qty": 1, "valuation_type": "Valuation Rate"}])
		# A BOM submitted before the Production Stage field existed
		cls.legacy_bom = cls.make_bom(cls.legacy_fg, [cls.raw], "Drawing")
		frappe.db.set_value("BOM", cls.legacy_bom, STAGE, None)

		# Raw material in every stage's Source Warehouse (and the manual one)
		receipt = frappe.get_doc(
			{"doctype": "Stock Entry", "company": cls.company, "stock_entry_type": "Material Receipt", "purpose": "Material Receipt",
			 "cost_center": cls.material_cc,
			 "items": [{"item_code": cls.raw, "qty": 100, "basic_rate": 10, "t_warehouse": wh}
					   for wh in [c["source_warehouse"] for c in cls.cfg.values()] + [cls.manual_wh]]}
		).insert()
		receipt.submit()

	@classmethod
	def make_bom(cls, fg, raws, process=None, submit=True, **extra):
		doc = frappe.get_doc(
			{"doctype": "BOM", "item": fg, "company": cls.company, "quantity": 1, "rm_cost_as_per": "Valuation Rate",
			 STAGE: cls.stage[process] if process else None,
			 "items": [{"item_code": r, "qty": 1, "rate": 10} for r in raws], **extra}
		)
		doc.insert()
		if submit:
			doc.submit()
		return doc.name

	def setUp(self):
		frappe.set_user("Administrator")
		frappe.db.savepoint("bps_test")

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback(save_point="bps_test")

	# ------------------------------------------------------------------
	# helpers
	# ------------------------------------------------------------------

	def work_order(self, insert=True, **extra):
		values = {"doctype": "Work Order", "company": self.company, "production_item": self.drawn, "bom_no": self.drawn_bom,
				  "qty": 5, "skip_transfer": 0}
		values.update(extra)
		doc = frappe.get_doc(values)
		return doc.insert() if insert else doc

	@staticmethod
	def warehouses(wo):
		return (wo.source_warehouse, wo.wip_warehouse, wo.fg_warehouse, wo.scrap_warehouse)

	def expected(self, process):
		c = self.cfg[process]
		return (c["source_warehouse"], c["wip_warehouse"], c["target_warehouse"], c["scrap_warehouse"])

	def entry(self, wo, purpose, qty=5, **extra):
		doc = frappe.get_doc(make_stock_entry(wo, purpose, qty))
		doc.update(extra)
		return doc

	# ------------------------------------------------------------------
	# BOM
	# ------------------------------------------------------------------

	def test_bom_field(self):
		field = frappe.get_meta("BOM").get_field(STAGE)
		self.assertEqual((field.fieldtype, field.options, field.label), ("Link", "Production Stage", "Production Stage"))
		self.assertEqual(field.mandatory_depends_on, "eval:doc.docstatus==0")  # mandatory on new / draft BOMs
		self.assertTrue(field.allow_on_submit)  # can be set on older submitted BOMs
		self.assertFalse(field.hidden or field.read_only or field.description)
		# The only custom field of BOM: no Cost Center / Warehouse fields
		self.assertEqual(frappe.get_all("Custom Field", filters={"dt": "BOM"}, pluck="fieldname"), [STAGE])

	def test_bom_stage_mandatory(self):
		with self.assertRaises(frappe.MandatoryError) as error:
			self.make_bom(self.drawn, [self.raw], process=None, submit=False)
		self.assertIn("Production Stage is mandatory", str(error.exception))
		# Created and submitted in one call (API), and the BOM Creator way (new_doc, insert, submit)
		bom = frappe.new_doc("BOM")
		bom.update({"item": self.drawn, "company": self.company, "quantity": 1, "docstatus": 1,
					"items": [{"item_code": self.raw, "qty": 1, "rate": 10}]})
		bom.flags.ignore_permissions = True
		self.assertRaises(frappe.MandatoryError, bom.insert)

	def test_bom_stage_must_be_enabled_and_configured(self):
		for stage, text in ((self.disabled_stage, "disabled"), (self.foreign_stage, "no Defaults per Company row")):
			with self.subTest(stage=stage):
				doc = frappe.get_doc(
					{"doctype": "BOM", "item": self.drawn, "company": self.company, "quantity": 1, STAGE: stage,
					 "items": [{"item_code": self.raw, "qty": 1, "rate": 10}]}
				)
				with self.assertRaises(frappe.ValidationError) as error:
					doc.insert()
				self.assertIn(text, str(error.exception))

	def test_bom_duplicate_and_amend(self):
		copy = frappe.copy_doc(frappe.get_doc("BOM", self.cut_bom))
		copy.insert()
		self.assertEqual(copy.get(STAGE), self.stage["Cutting"])  # duplicated with its stage

		bom = frappe.get_doc("BOM", self.make_bom(self.drawn, [self.raw], "Drawing"))
		bom.cancel()
		amended = frappe.copy_doc(bom)
		amended.update({"docstatus": 0, "amended_from": bom.name})
		amended.insert()
		self.assertEqual(amended.get(STAGE), self.stage["Drawing"])

		legacy = frappe.copy_doc(frappe.get_doc("BOM", self.legacy_bom))  # copying an older BOM: stage needed
		self.assertRaises(frappe.MandatoryError, legacy.insert)

	def test_older_submitted_bom(self):
		bom = frappe.get_doc("BOM", self.legacy_bom)
		bom.is_default = 0  # an unrelated Update after Submit is not blocked by the missing stage
		bom.save()

		bom.set(STAGE, self.disabled_stage)
		self.assertRaises(frappe.ValidationError, bom.save)
		bom.reload()
		bom.set(STAGE, self.stage["Cutting"])  # assigned without cancel / amend
		bom.save()
		self.assertEqual(frappe.db.get_value("BOM", bom.name, STAGE), self.stage["Cutting"])
		self.assertEqual(bom.docstatus, 1)

		bom.set(STAGE, None)
		with self.assertRaises(frappe.MandatoryError) as error:
			bom.save()
		self.assertIn("cannot be removed", str(error.exception))

	def test_bom_field_not_migrated(self):
		with patch.object(production_stage, "bom_stage_installed", return_value=False):
			self.assertIsNone(production_stage.get_bom_stage(self.drawn_bom))  # no database error
			with self.assertRaises(production_stage.MigrationRequiredError) as error:
				self.make_bom(self.drawn, [self.raw], "Drawing", submit=False)
			self.assertIn("migrate", str(error.exception))

	# ------------------------------------------------------------------
	# Work Order: stage from its BOM, warehouses from the stage
	# ------------------------------------------------------------------

	def test_work_order_stage_optional_and_cost_center_field_removed(self):
		meta = frappe.get_meta("Work Order")
		self.assertFalse(meta.get_field(STAGE).reqd)
		self.assertFalse(meta.has_field("custom_cost_center"))
		self.assertFalse(frappe.db.exists("Custom Field", "Work Order-custom_cost_center"))
		wo = self.work_order(production_item=self.legacy_fg, bom_no=self.legacy_bom, fg_warehouse=self.manual_wh,
							 source_warehouse=self.manual_wh, wip_warehouse=self.cfg["Drawing"]["wip_warehouse"])
		self.assertFalse(wo.get(STAGE))  # no stage is guessed
		wo.submit()

	def test_work_order_inherits_bom_stage(self):
		for fg, bom, process in ((self.drawn, self.drawn_bom, "Drawing"), (self.cut, self.cut_bom, "Cutting"),
								 (self.packed, self.packed_bom, "Packing")):
			with self.subTest(process=process):
				wo = self.work_order(production_item=fg, bom_no=bom)
				self.assertEqual(wo.get(STAGE), self.stage[process])
				self.assertEqual(self.warehouses(wo), self.expected(process))

	def test_each_stage_fills_all_warehouses(self):
		for process in PROCESSES:
			with self.subTest(process=process):
				wo = self.work_order(**{STAGE: self.stage[process]})  # chosen instead of the BOM's
				self.assertEqual(wo.get(STAGE), self.stage[process])
				self.assertEqual(self.warehouses(wo), self.expected(process))

	def test_invalid_work_order_stage_rejected(self):
		for stage in (self.disabled_stage, self.foreign_stage):
			wo = self.work_order(insert=False, **{STAGE: stage})
			self.assertRaises(frappe.ValidationError, wo.insert)

	def test_manual_overrides_persist(self):
		wo = self.work_order(fg_warehouse=self.manual_wh)
		self.assertEqual(wo.fg_warehouse, self.manual_wh)
		self.assertEqual(wo.source_warehouse, self.cfg["Drawing"]["source_warehouse"])  # the rest from the stage
		wo.qty = 7
		wo.save()
		wo.reload()
		self.assertEqual((wo.fg_warehouse, wo.get(STAGE)), (self.manual_wh, self.stage["Drawing"]))

	def test_bom_change_on_draft(self):
		wo = self.work_order(fg_warehouse=self.manual_wh)
		wo.production_item, wo.bom_no = self.cut, self.cut_bom
		wo.save()
		self.assertEqual(wo.get(STAGE), self.stage["Cutting"])  # follows the new BOM
		c = self.cfg["Cutting"]
		self.assertEqual((wo.source_warehouse, wo.wip_warehouse, wo.scrap_warehouse),
						 (c["source_warehouse"], c["wip_warehouse"], c["scrap_warehouse"]))
		self.assertEqual(wo.fg_warehouse, self.manual_wh)  # manual value kept

		wo = self.work_order()
		wo.set(STAGE, self.stage["Packing"])  # the user's stage ...
		wo.save()
		self.assertEqual(self.warehouses(wo), self.expected("Packing"))
		wo.production_item, wo.bom_no = self.cut, self.cut_bom
		wo.save()
		self.assertEqual(wo.get(STAGE), self.stage["Packing"])  # ... is not replaced by a BOM change

	def test_partial_stage_keeps_warehouses(self):
		wo = self.work_order()
		wo.set(STAGE, self.partial_stage)  # no Target / Scrap defaults
		wo.save()
		self.assertEqual(wo.source_warehouse, self.cfg["Cutting"]["source_warehouse"])
		self.assertEqual((wo.fg_warehouse, wo.scrap_warehouse),
						 (self.cfg["Drawing"]["target_warehouse"], self.cfg["Drawing"]["scrap_warehouse"]))

	def test_scrap_warehouse_priority(self):
		wo = self.work_order(production_item=self.scrap_fg, bom_no=self.scrap_bom)
		self.assertEqual(wo.scrap_warehouse, self.cfg["Drawing"]["scrap_warehouse"])  # stage first

		partial = {STAGE: self.partial_stage, "production_item": self.scrap_fg, "bom_no": self.scrap_bom}
		self.assertFalse(self.work_order(**partial).scrap_warehouse)  # nothing configured: nothing invented

		frappe.db.set_value("Company", self.company, "default_scrap_warehouse", self.company_scrap_wh)
		frappe.clear_document_cache("Company", self.company)
		self.assertEqual(self.work_order(**partial).scrap_warehouse, self.company_scrap_wh)  # Company default

		item = frappe.get_doc("Item", self.scrap_fg)
		item.append("item_defaults", {"company": self.company, "custom_scrap_warehouse": self.item_scrap_wh})
		item.save()
		self.assertEqual(self.work_order(**partial).scrap_warehouse, self.item_scrap_wh)  # Item Default before Company

	def test_production_plan_work_orders(self):
		frappe.db.set_value("Company", self.company, "default_wip_warehouse", self.manual_wh)
		frappe.clear_document_cache("Company", self.company)
		plan = frappe.new_doc("Production Plan")
		plan.company = self.company
		plan.posting_date = now_datetime().date()
		plan.sub_assembly_warehouse = self.manual_wh
		plan.append("po_items", {"item_code": self.packed, "bom_no": self.packed_bom, "planned_qty": 2,
								  "warehouse": self.manual_wh, "stock_uom": "Nos", "planned_start_date": now_datetime()})
		plan.get_sub_assembly_items("In House")
		plan.insert()
		plan.submit()
		plan.make_work_order()

		made = frappe.get_all("Work Order", filters={"production_plan": plan.name}, pluck="name")
		by_item = {d.production_item: d for d in (frappe.get_doc("Work Order", n) for n in made)}
		self.assertEqual(set(by_item), {self.packed, self.cut, self.drawn})
		for item_code, process in ((self.packed, "Packing"), (self.cut, "Cutting"), (self.drawn, "Drawing")):
			with self.subTest(process=process):
				wo = by_item[item_code]
				self.assertEqual(wo.get(STAGE), self.stage[process])  # its own BOM's stage, not the parent's
				c = self.cfg[process]
				# the stage replaces the company default WIP; the planner's warehouse stays
				self.assertEqual((wo.source_warehouse, wo.wip_warehouse, wo.scrap_warehouse),
								 (c["source_warehouse"], c["wip_warehouse"], c["scrap_warehouse"]))
				self.assertEqual(wo.fg_warehouse, self.manual_wh)
		by_item[self.drawn].submit()

	def test_sales_order_work_orders(self):
		from erpnext.selling.doctype.sales_order.sales_order import make_work_orders

		customer = frappe.db.get_value("Customer", {"disabled": 0}) or frappe.get_doc(
			{"doctype": "Customer", "customer_name": f"{PREFIX} Customer", "customer_type": "Company"}
		).insert().name
		so = frappe.get_doc(
			{"doctype": "Sales Order", "company": self.company, "customer": customer, "transaction_date": nowdate(),
			 "delivery_date": add_days(nowdate(), 7), "set_warehouse": self.manual_wh,
			 "items": [{"item_code": self.cut, "qty": 3, "rate": 100, "warehouse": self.manual_wh,
						"delivery_date": add_days(nowdate(), 7)}]}
		).insert()
		so.submit()
		row = so.items[0]
		names = make_work_orders(
			json.dumps({"items": [{"item_code": self.cut, "bom": self.cut_bom, "pending_qty": 3, "sales_order_item": row.name,
								   "warehouse": row.warehouse, "description": row.description}]}),
			so.name, self.company,
		)
		wo = frappe.get_doc("Work Order", names[0])
		self.assertEqual(wo.get(STAGE), self.stage["Cutting"])
		c = self.cfg["Cutting"]
		# Skip Material Transfer (site default) without Backflush from WIP: ERPNext clears the WIP
		wip = None if wo.skip_transfer and not wo.from_wip_warehouse else c["wip_warehouse"]
		self.assertEqual((wo.source_warehouse, wo.wip_warehouse, wo.scrap_warehouse),
						 (c["source_warehouse"], wip, c["scrap_warehouse"]))
		self.assertEqual(wo.fg_warehouse, self.manual_wh)  # the order's warehouse stays

	# ------------------------------------------------------------------
	# Stock Entries of the Work Order
	# ------------------------------------------------------------------

	def test_stock_entries_follow_the_work_order_stage(self):
		frappe.db.set_single_value("Manufacturing Settings", "material_consumption", 1)
		wo = self.work_order(production_item=self.scrap_fg, bom_no=self.scrap_bom, source_warehouse=self.manual_wh)
		self.assertEqual(wo.get(STAGE), self.stage["Drawing"])  # from the BOM
		wo.set(STAGE, self.stage["Cutting"])  # changed on the Work Order: the entries follow it
		wo.save()
		wo.submit()
		c = self.cfg["Cutting"]
		cutting_cc = c["cost_center"]

		transfer = self.entry(wo.name, "Material Transfer for Manufacture").insert()
		transfer.submit()
		self.assertEqual({(r.s_warehouse, r.t_warehouse) for r in transfer.items}, {(self.manual_wh, c["wip_warehouse"])})

		consumption = self.entry(wo.name, "Material Consumption for Manufacture", 2).insert()
		consumption.submit()
		self.assertEqual({r.s_warehouse for r in consumption.items}, {c["wip_warehouse"]})

		manufacture = self.entry(wo.name, "Manufacture")
		expense = frappe.db.get_value("Account", {"company": self.company, "root_type": "Expense", "is_group": 0, "account_type": ["!=", "Stock"]})
		manufacture.append("additional_costs", {"expense_account": expense, "description": "Power", "amount": 50})
		manufacture.insert()
		manufacture.submit()
		fg = [r for r in manufacture.items if r.is_finished_item]
		scrap = [r for r in manufacture.items if r.item_code == self.scrap_item]
		self.assertEqual({r.t_warehouse for r in fg}, {c["target_warehouse"]})
		self.assertEqual({r.t_warehouse for r in scrap}, {c["scrap_warehouse"]})

		for entry in (transfer, consumption, manufacture):
			with self.subTest(purpose=entry.purpose):
				self.assertEqual(entry.get(STAGE), self.stage["Cutting"])
				self.assertEqual(entry.cost_center, cutting_cc)  # Cutting has no Material Cost Center
				self.assertEqual({r.cost_center for r in entry.items}, {cutting_cc})

		if frappe.get_cached_value("Company", self.company, "enable_perpetual_inventory"):
			gl = frappe.get_all("GL Entry", filters={"voucher_no": manufacture.name, "is_cancelled": 0}, fields=["cost_center", "debit", "credit"])
			self.assertTrue(gl)
			self.assertEqual({g.cost_center for g in gl}, {cutting_cc})
			self.assertAlmostEqual(sum(g.debit for g in gl), sum(g.credit for g in gl), 2)

		manufacture.cancel()
		consumption.cancel()
		transfer.cancel()

	def test_material_cost_center_by_purpose(self):
		wo = self.work_order()  # Drawing: Cost Center and Material Cost Center
		wo.submit()
		drawing_cc = self.cfg["Drawing"]["cost_center"]
		expected = {
			"Material Transfer for Manufacture": self.material_cc,  # material movement
			"Material Consumption for Manufacture": drawing_cc,
			"Manufacture": drawing_cc,
		}
		for purpose, cost_center in expected.items():
			with self.subTest(purpose=purpose):
				entry = self.entry(wo.name, purpose)
				production_stage.apply_stage_defaults(entry)
				self.assertEqual((entry.get(STAGE), entry.cost_center), (self.stage["Drawing"], cost_center))

	def test_stock_entry_manual_cost_center(self):
		wo = self.work_order()
		wo.submit()
		packing_cc = self.cfg["Packing"]["cost_center"]
		entry = self.entry(wo.name, "Material Transfer for Manufacture", cost_center=packing_cc).insert()
		entry.save()
		entry.reload()
		self.assertEqual((entry.cost_center, {r.cost_center for r in entry.items}), (packing_cc, {packing_cc}))
		self.assertEqual(entry.get(STAGE), self.stage["Drawing"])

		entry = self.entry(wo.name, "Material Transfer for Manufacture", cost_center=self.other_cc)
		self.assertRaises(frappe.ValidationError, entry.insert)  # another company's Cost Center

	def test_skip_material_transfer(self):
		wo = self.work_order(production_item=self.cut, bom_no=self.cut_bom, skip_transfer=1,
							 source_warehouse=self.cfg["Drawing"]["source_warehouse"])
		wo.submit()
		raws = frappe.get_doc({"doctype": "Stock Entry", "company": self.company, "purpose": "Material Receipt",
							   "stock_entry_type": "Material Receipt", "cost_center": self.material_cc,
							   "items": [{"item_code": self.drawn, "qty": 5, "basic_rate": 10,
										  "t_warehouse": self.cfg["Drawing"]["source_warehouse"]}]}).insert()
		raws.submit()
		manufacture = self.entry(wo.name, "Manufacture").insert()
		raw = [r for r in manufacture.items if not r.is_finished_item]
		self.assertEqual({r.s_warehouse for r in raw}, {self.cfg["Drawing"]["source_warehouse"]})  # straight from Source
		self.assertEqual(manufacture.cost_center, self.cfg["Cutting"]["cost_center"])

	def test_multi_level_bom(self):
		wo = self.work_order(production_item=self.packed, bom_no=self.packed_bom, use_multi_level_bom=1,
							 source_warehouse=self.manual_wh)
		self.assertEqual(wo.get(STAGE), self.stage["Packing"])
		wo.submit()
		entry = self.entry(wo.name, "Material Transfer for Manufacture").insert()
		self.assertIn(self.raw, {r.item_code for r in entry.items})
		self.assertEqual(entry.cost_center, self.cfg["Packing"]["cost_center"])

	def test_older_work_orders(self):
		# Made before the BOM stage: no stage on the Work Order, its BOM has one now
		wo = self.work_order(fg_warehouse=self.manual_wh)
		wo.submit()
		wo.db_set(STAGE, None)
		entry = self.entry(wo.name, "Manufacture").insert()
		self.assertEqual((entry.get(STAGE), entry.cost_center), (self.stage["Drawing"], self.cfg["Drawing"]["cost_center"]))

		# Neither the Work Order nor its BOM has a stage: the Cost Center is selected manually
		wo = self.work_order(production_item=self.legacy_fg, bom_no=self.legacy_bom, fg_warehouse=self.manual_wh,
							 source_warehouse=self.manual_wh, wip_warehouse=self.cfg["Drawing"]["wip_warehouse"])
		wo.submit()
		self.assertIsNone(production_stage.get_work_order_stage(wo.name))
		entry = self.entry(wo.name, "Material Transfer for Manufacture")
		with self.assertRaises(frappe.ValidationError) as error:
			entry.insert()
		self.assertIn(wo.name, str(error.exception))
		entry = self.entry(wo.name, "Material Transfer for Manufacture", cost_center=self.material_cc).insert()
		self.assertEqual({r.cost_center for r in entry.items}, {self.material_cc})

	def test_direct_stock_entry(self):
		direct = frappe.get_doc(
			{"doctype": "Stock Entry", "company": self.company, "purpose": "Material Transfer", "stock_entry_type": "Material Transfer",
			 STAGE: self.stage["Drawing"], "items": [{"item_code": self.raw, "qty": 1}]}
		).insert()
		self.assertEqual(direct.cost_center, self.material_cc)
		self.assertEqual((direct.items[0].s_warehouse, direct.items[0].t_warehouse),
						 (self.cfg["Drawing"]["source_warehouse"], self.cfg["Drawing"]["target_warehouse"]))
