# Copyright (c) 2026, TRPL Solutions and contributors
# For license information, please see license.txt

"""Production Stage defaults (pc_production/production_stage.py).

All fixtures are created inside one transaction and rolled back by FrappeTestCase (a savepoint
per test); a before_commit guard makes any accidental commit fail.
"""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from pc_production.production_stage import apply_stage_defaults, get_stage_defaults

PREFIX = "PST"
# The fixtures are built in setUpClass: no generic ERPNext test records needed (those for
# Stock Entry etc. would fail this app's own rules, e.g. Cost Center mandatory on Stock Entry).
IGNORE_TEST_RECORD_DEPENDENCIES = ["Company", "Cost Center", "Warehouse"]


def _block_commit():
	raise AssertionError("Production Stage tests must never commit")


class TestProductionStage(FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.db.before_commit.add(_block_commit)
		cls.addClassCleanup(lambda: frappe.db.before_commit._functions.clear())
		frappe.set_user("Administrator")

		cls.company = frappe.db.get_single_value("Global Defaults", "default_company") or frappe.get_all("Company", pluck="name")[0]
		cls.other_company = frappe.db.get_value("Company", {"name": ["!=", cls.company]})
		parent_wh = frappe.db.get_value("Warehouse", {"company": cls.company, "is_group": 1})
		parent_cc = frappe.db.get_value("Cost Center", {"company": cls.company, "is_group": 1})

		def warehouse(name, **extra):
			return frappe.get_doc(
				{"doctype": "Warehouse", "warehouse_name": f"{PREFIX} {name}", "company": cls.company, "parent_warehouse": parent_wh, **extra}
			).insert().name

		def cost_center(name, **extra):
			return frappe.get_doc(
				{"doctype": "Cost Center", "cost_center_name": f"{PREFIX} {name}", "company": cls.company, "parent_cost_center": parent_cc, **extra}
			).insert().name

		cls.src = warehouse("Drawing Source")
		cls.tgt = warehouse("Drawing Target")
		cls.wip = warehouse("Drawing WIP")
		cls.scrap = warehouse("Scrap")
		cls.manual = warehouse("Manual Pick")
		cls.disabled_wh = warehouse("Disabled", disabled=1)
		cls.group_wh = warehouse("Group", is_group=1)
		cls.cc = cost_center("Drawing")
		cls.material_cc = cost_center("Drawing Material")
		cls.group_cc = cost_center("Group", is_group=1)
		cls.other_wh = frappe.db.get_value("Warehouse", {"company": cls.other_company, "is_group": 0})

		cls.stage = cls.make_stage(
			"Drawing",
			source_warehouse=cls.src,
			target_warehouse=cls.tgt,
			wip_warehouse=cls.wip,
			scrap_warehouse=cls.scrap,
			cost_center=cls.cc,
			material_cost_center=cls.material_cc,
		)
		cls.empty_stage = cls.make_stage("Packing")  # no defaults for the company

	def setUp(self):
		frappe.set_user("Administrator")
		frappe.db.savepoint("pst_test")

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback(save_point="pst_test")

	@classmethod
	def make_stage(cls, name, **defaults):
		doc = frappe.get_doc({"doctype": "Production Stage", "stage_name": f"{PREFIX} {name}"})
		if defaults:
			doc.append("defaults", {"company": cls.company, **defaults})
		return doc.insert().name

	def defaults(self, doctype="Stock Entry", purpose=None, stage=None, current=None):
		return get_stage_defaults(stage or self.stage, self.company, doctype, purpose, current)

	# ------------------------------------------------------------
	# configuration validation
	# ------------------------------------------------------------

	def test_invalid_configuration_rejected(self):
		invalid = [
			{"source_warehouse": self.group_wh},  # group warehouse
			{"source_warehouse": self.disabled_wh},  # disabled
			{"source_warehouse": self.other_wh},  # other company
			{"cost_center": self.group_cc},  # group cost center
			{"source_warehouse": self.src, "target_warehouse": self.src},  # same source and target
		]
		for row in invalid:
			doc = frappe.get_doc({"doctype": "Production Stage", "stage_name": f"{PREFIX} Invalid"})
			doc.append("defaults", {"company": self.company, **row})
			with self.assertRaises(frappe.ValidationError, msg=row):
				doc.insert()

		doc = frappe.get_doc({"doctype": "Production Stage", "stage_name": f"{PREFIX} Twice"})
		doc.append("defaults", {"company": self.company, "source_warehouse": self.src})
		doc.append("defaults", {"company": self.company, "source_warehouse": self.tgt})
		with self.assertRaises(frappe.ValidationError):
			doc.insert()  # one row per company: no ambiguous mapping

	def test_unauthorized_configuration_change(self):
		email = f"{PREFIX.lower()}-stock@example.com"
		if not frappe.db.exists("User", email):
			user = frappe.get_doc({"doctype": "User", "email": email, "first_name": "PST", "send_welcome_email": 0})
			user.append("roles", {"role": "Stock User"})
			user.insert(ignore_permissions=True)
		frappe.set_user(email)
		doc = frappe.get_doc("Production Stage", self.stage)
		doc.description = "changed"
		with self.assertRaises(frappe.PermissionError):
			doc.save()

	# ------------------------------------------------------------
	# mapping
	# ------------------------------------------------------------

	def test_stock_entry_mapping_by_purpose(self):
		cases = {
			"Material Issue": (self.src, None, self.material_cc),
			"Material Receipt": (None, self.tgt, self.material_cc),
			"Material Transfer": (self.src, self.tgt, self.material_cc),
			"Material Transfer for Manufacture": (self.src, self.wip, self.material_cc),
			"Manufacture": (self.wip, self.tgt, self.cc),
			"Repack": (self.src, self.tgt, self.cc),
		}
		for purpose, (from_wh, to_wh, cost_center) in cases.items():
			values = self.defaults(purpose=purpose)["values"]
			self.assertEqual(
				(values["from_warehouse"], values["to_warehouse"], values["cost_center"]),
				(from_wh, to_wh, cost_center),
				purpose,
			)

	def test_material_cost_center_falls_back(self):
		stage = self.make_stage("Cutting", source_warehouse=self.src, cost_center=self.cc)
		values = self.defaults(purpose="Material Transfer", stage=stage)["values"]
		self.assertEqual(values["cost_center"], self.cc)

	def test_work_order_mapping(self):
		values = self.defaults("Work Order")["values"]
		self.assertEqual(
			values,
			{"source_warehouse": self.src, "wip_warehouse": self.wip, "fg_warehouse": self.tgt, "scrap_warehouse": self.scrap},
		)

	def test_missing_configuration_is_not_an_error(self):
		result = self.defaults(stage=self.empty_stage, purpose="Material Transfer")
		self.assertEqual(result["values"], {"from_warehouse": None, "to_warehouse": None, "cost_center": None})
		self.assertEqual(result["skipped"], [])
		result = get_stage_defaults(self.stage, self.other_company, "Stock Entry", "Material Transfer")
		self.assertEqual(set(result["values"].values()), {None})

	def test_invalid_default_never_selected(self):
		frappe.db.set_value("Warehouse", self.tgt, "disabled", 1)
		result = self.defaults(purpose="Material Transfer")
		self.assertIsNone(result["values"]["to_warehouse"])
		self.assertEqual(result["values"]["from_warehouse"], self.src)
		self.assertTrue(any("disabled" in reason for reason in result["skipped"]))

		frappe.db.set_value("Production Stage", self.stage, "disabled", 1)
		result = self.defaults(purpose="Material Transfer")
		self.assertEqual(set(result["values"].values()), {None})

	def test_company_change_flags_incompatible_values(self):
		result = self.defaults(purpose="Material Transfer", current={"from_warehouse": self.other_wh, "to_warehouse": self.manual})
		self.assertIn("from_warehouse", result["incompatible"])
		self.assertNotIn("to_warehouse", result["incompatible"])

	def test_empty_current_from_http(self):
		# The form sends no "current" except after a Company change; over HTTP it can arrive as "".
		result = get_stage_defaults(self.stage, self.company, "Work Order", None, "")
		self.assertEqual(result["values"]["source_warehouse"], self.src)
		self.assertEqual(result["incompatible"], {})

	def test_only_allowed_doctypes(self):
		with self.assertRaises(frappe.PermissionError):
			get_stage_defaults(self.stage, self.company, "Sales Invoice")

	# ------------------------------------------------------------
	# server fill (API / Data Import)
	# ------------------------------------------------------------

	def test_new_stock_entry_fills_only_empty_fields(self):
		doc = frappe.new_doc("Stock Entry")
		doc.update(
			{
				"company": self.company,
				"purpose": "Material Transfer",
				"stock_entry_type": "Material Transfer",
				"custom_production_stage": self.stage,
				"from_warehouse": self.manual,  # the user's choice
			}
		)
		doc.append("items", {"item_code": "x", "qty": 1})
		apply_stage_defaults(doc)
		self.assertEqual(doc.from_warehouse, self.manual)  # kept
		self.assertEqual(doc.to_warehouse, self.tgt)
		self.assertEqual(doc.cost_center, self.material_cc)
		self.assertEqual(doc.items[0].cost_center, self.material_cc)

	def test_new_work_order_keeps_item_defaults(self):
		doc = frappe.new_doc("Work Order")
		doc.update({"company": self.company, "custom_production_stage": self.stage, "fg_warehouse": self.manual})
		apply_stage_defaults(doc)
		self.assertEqual(doc.fg_warehouse, self.manual)  # e.g. from Item Defaults: kept
		self.assertEqual((doc.source_warehouse, doc.wip_warehouse, doc.scrap_warehouse), (self.src, self.wip, self.scrap))

	def test_existing_documents_untouched(self):
		doc = frappe.new_doc("Stock Entry")
		doc.update({"company": self.company, "purpose": "Material Transfer", "custom_production_stage": self.stage})
		with patch.object(type(doc), "is_new", return_value=False):
			apply_stage_defaults(doc)
		self.assertEqual((doc.from_warehouse, doc.to_warehouse), (None, None))

	def test_no_stage_no_change(self):
		doc = frappe.new_doc("Stock Entry")
		doc.update({"company": self.company, "purpose": "Material Transfer"})
		apply_stage_defaults(doc)
		self.assertEqual((doc.from_warehouse, doc.to_warehouse), (None, None))

	def test_real_insert_passes_erpnext_validation(self):
		item = frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": f"{PREFIX}-RAW",
				"item_name": f"{PREFIX} Raw",
				"item_group": frappe.db.get_value("Item Group", {"is_group": 0}),
				"stock_uom": "Nos",
				"is_stock_item": 1,
			}
		).insert()
		doc = frappe.new_doc("Stock Entry")
		doc.update(
			{
				"company": self.company,
				"stock_entry_type": "Material Receipt",
				"purpose": "Material Receipt",
				"custom_production_stage": self.stage,
				"set_posting_time": 1,
				"posting_date": "2099-01-15",
			}
		)
		doc.append("items", {"item_code": item.name, "qty": 5, "basic_rate": 10, "uom": "Nos", "conversion_factor": 1})
		doc.insert()
		self.assertEqual(doc.to_warehouse, self.tgt)
		self.assertEqual(doc.items[0].t_warehouse, self.tgt)
		self.assertEqual(doc.cost_center, self.material_cc)
		self.assertEqual(doc.items[0].cost_center, self.material_cc)
		saved = frappe.get_doc("Stock Entry", doc.name)
		self.assertEqual(saved.custom_production_stage, self.stage)


class TestProductionStageManufacturing(FrappeTestCase):
	"""Work Order priority (stage > Item Defaults) and the complete manufacturing flow with stage
	defaults: Material Receipt -> BOM -> Work Order -> Material Transfer for Manufacture ->
	Manufacture -> stock ledger, balances, GL -> cancellation. Rolled back after the class."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.db.before_commit.add(_block_commit)
		cls.addClassCleanup(lambda: frappe.db.before_commit._functions.clear())
		frappe.set_user("Administrator")
		cls.company = frappe.db.get_single_value("Global Defaults", "default_company") or frappe.get_all("Company", pluck="name")[0]
		parent_wh = frappe.db.get_value("Warehouse", {"company": cls.company, "is_group": 1})
		parent_cc = frappe.db.get_value("Cost Center", {"company": cls.company, "is_group": 1})

		def warehouse(name):
			return frappe.get_doc(
				{"doctype": "Warehouse", "warehouse_name": f"{PREFIX}M {name}", "company": cls.company, "parent_warehouse": parent_wh}
			).insert().name

		def cost_center(name):
			return frappe.get_doc(
				{"doctype": "Cost Center", "cost_center_name": f"{PREFIX}M {name}", "company": cls.company, "parent_cost_center": parent_cc}
			).insert().name

		cls.src, cls.wip, cls.tgt, cls.scrap = (warehouse(n) for n in ("Raw Store", "WIP", "Cut Goods", "Scrap"))
		cls.item_default_wh, cls.manual_wh = warehouse("Item Default FG"), warehouse("Manual FG")
		cls.cc, cls.material_cc = cost_center("Cutting"), cost_center("Material")
		stage = frappe.get_doc({"doctype": "Production Stage", "stage_name": f"{PREFIX}M Cutting"})
		stage.append(
			"defaults",
			{
				"company": cls.company,
				"source_warehouse": cls.src,
				"target_warehouse": cls.tgt,
				"wip_warehouse": cls.wip,
				"scrap_warehouse": cls.scrap,
				"cost_center": cls.cc,
				"material_cost_center": cls.material_cc,
			},
		)
		cls.stage = stage.insert().name

		group = frappe.db.get_value("Item Group", {"is_group": 0})

		def item(code, **extra):
			return frappe.get_doc(
				{"doctype": "Item", "item_code": f"{PREFIX}M-{code}", "item_name": f"{PREFIX}M {code}", "item_group": group,
				 "stock_uom": "Nos", "is_stock_item": 1, **extra}
			).insert().name

		cls.raw = item("RAW", valuation_rate=10)
		cls.fg = item("CUT", item_defaults=[{"company": cls.company, "default_warehouse": cls.item_default_wh}])
		bom = frappe.get_doc(
			{"doctype": "BOM", "item": cls.fg, "company": cls.company, "quantity": 1, "rm_cost_as_per": "Valuation Rate",
			 "custom_production_stage": cls.stage, "items": [{"item_code": cls.raw, "qty": 2, "rate": 10}]}
		).insert()
		bom.submit()
		cls.bom = bom.name

		receipt = frappe.get_doc(
			{"doctype": "Stock Entry", "company": cls.company, "stock_entry_type": "Material Receipt", "purpose": "Material Receipt",
			 "to_warehouse": cls.src, "cost_center": cls.material_cc,
			 "items": [{"item_code": cls.raw, "qty": 100, "basic_rate": 10, "t_warehouse": cls.src, "cost_center": cls.material_cc}]}
		).insert()
		receipt.submit()

	def setUp(self):
		frappe.set_user("Administrator")
		frappe.db.savepoint("pstm_test")

	def tearDown(self):
		frappe.db.rollback(save_point="pstm_test")

	def work_order(self, **extra):
		return frappe.get_doc(
			{"doctype": "Work Order", "company": self.company, "production_item": self.fg, "bom_no": self.bom, "qty": 5,
			 "skip_transfer": 0, **extra}
		).insert()

	def test_work_order_priority(self):
		# No stage given: the BOM's Production Stage (production_stage.inherit_bom_stage)
		with_stage = self.work_order()
		self.assertEqual(with_stage.custom_production_stage, self.stage)
		self.assertEqual(
			(with_stage.source_warehouse, with_stage.wip_warehouse, with_stage.fg_warehouse, with_stage.scrap_warehouse),
			(self.src, self.wip, self.tgt, self.scrap),
		)  # the stage beats the Item Default

		manual = self.work_order(custom_production_stage=self.stage, fg_warehouse=self.manual_wh)
		self.assertEqual(manual.fg_warehouse, self.manual_wh)  # the user's choice is kept
		manual.reload()
		self.assertEqual(manual.fg_warehouse, self.manual_wh)  # also after reopening

	def stock_entry_from(self, work_order, purpose, qty):
		from erpnext.manufacturing.doctype.work_order.work_order import make_stock_entry

		entry = frappe.get_doc(make_stock_entry(work_order, purpose, qty))
		entry.custom_production_stage = self.stage
		entry.insert()
		entry.submit()
		return entry

	@staticmethod
	def balance(item_code, warehouse):
		return frappe.db.get_value("Bin", {"item_code": item_code, "warehouse": warehouse}, "actual_qty") or 0

	def test_full_manufacturing_flow(self):
		wo = self.work_order(custom_production_stage=self.stage)
		wo.submit()

		transfer = self.stock_entry_from(wo.name, "Material Transfer for Manufacture", 5)
		# Warehouses from the Work Order (ERPNext sets the rows; the stage fills no warehouse here)
		self.assertEqual({(r.s_warehouse, r.t_warehouse) for r in transfer.items}, {(self.src, self.wip)})
		self.assertEqual(transfer.cost_center, self.material_cc)  # stage: material movement
		self.assertEqual(self.balance(self.raw, self.src), 90)
		self.assertEqual(self.balance(self.raw, self.wip), 10)

		manufacture = self.stock_entry_from(wo.name, "Manufacture", 5)
		self.assertEqual(manufacture.to_warehouse, self.tgt)
		self.assertEqual(manufacture.cost_center, self.cc)  # stage cost center for production
		self.assertEqual(self.balance(self.raw, self.wip), 0)
		self.assertEqual(self.balance(self.fg, self.tgt), 5)
		self.assertEqual(frappe.db.get_value("Work Order", wo.name, "produced_qty"), 5)

		ledger = frappe.get_all(
			"Stock Ledger Entry",
			filters={"voucher_no": manufacture.name, "is_cancelled": 0},
			fields=["item_code", "warehouse", "actual_qty", "stock_value_difference"],
		)
		moves = {(d.item_code, d.warehouse): d.actual_qty for d in ledger}
		self.assertEqual(moves, {(self.raw, self.wip): -10, (self.fg, self.tgt): 5})
		self.assertAlmostEqual(sum(d.stock_value_difference for d in ledger), 0, 2)  # 10 x 10 moved into 5 FG

		if frappe.get_cached_value("Company", self.company, "enable_perpetual_inventory"):
			# Raw and finished goods post to the same stock account here, so the Manufacture nets to
			# nothing in GL (ERPNext then writes no rows); whatever it writes must balance.
			gl = frappe.get_all("GL Entry", filters={"voucher_no": manufacture.name, "is_cancelled": 0}, fields=["debit", "credit", "cost_center"])
			self.assertAlmostEqual(sum(d.debit for d in gl), sum(d.credit for d in gl), 2)
			self.assertTrue(all(d.cost_center == self.cc for d in gl))

			# A stage-defaulted Material Receipt does post (stock vs stock adjustment): on the stage's
			# Material Cost Center, into the stage's Target Warehouse.
			receipt = frappe.get_doc(
				{"doctype": "Stock Entry", "company": self.company, "stock_entry_type": "Material Receipt", "purpose": "Material Receipt",
				 "custom_production_stage": self.stage, "items": [{"item_code": self.raw, "qty": 5, "basic_rate": 10}]}
			).insert()
			receipt.submit()
			self.assertEqual(receipt.items[0].t_warehouse, self.tgt)
			gl = frappe.get_all("GL Entry", filters={"voucher_no": receipt.name, "is_cancelled": 0}, fields=["debit", "credit", "cost_center"])
			self.assertTrue(gl)
			self.assertAlmostEqual(sum(d.debit for d in gl), 50, 2)
			self.assertAlmostEqual(sum(d.debit for d in gl), sum(d.credit for d in gl), 2)
			self.assertEqual({d.cost_center for d in gl}, {self.material_cc})
			receipt.cancel()

		manufacture.cancel()
		transfer.cancel()
		self.assertEqual((self.balance(self.raw, self.src), self.balance(self.raw, self.wip), self.balance(self.fg, self.tgt)), (100, 0, 0))
		self.assertEqual(frappe.db.get_value("Work Order", wo.name, "produced_qty"), 0)
