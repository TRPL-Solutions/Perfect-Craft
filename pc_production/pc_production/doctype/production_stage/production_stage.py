# Copyright (c) 2026, TRPL Solutions and contributors
# For license information, please see license.txt

"""Production Stage (team): per-company default warehouses and cost centers for Stock Entry and
Work Order (pc_production.production_stage). Defaults are pre-selections, never locks."""

import frappe
from frappe import _
from frappe.model.document import Document

WAREHOUSE_FIELDS = ("source_warehouse", "target_warehouse", "wip_warehouse", "scrap_warehouse")
COST_CENTER_FIELDS = ("cost_center", "material_cost_center")


class ProductionStage(Document):
	def validate(self):
		companies = set()
		for row in self.defaults:
			if row.company in companies:
				frappe.throw(
					_("Row {0}: Company {1} is listed twice; keep one row per Company").format(row.idx, frappe.bold(row.company))
				)
			companies.add(row.company)
			for fieldname in WAREHOUSE_FIELDS + COST_CENTER_FIELDS:
				error = check_record(row, fieldname)
				if error:
					frappe.throw(_("Row {0}: {1}").format(row.idx, error))
			if row.source_warehouse and row.source_warehouse == row.target_warehouse:
				frappe.throw(_("Row {0}: Source and Target Warehouse cannot be the same").format(row.idx))


def check_record(row, fieldname):
	"""Why the warehouse / cost center in row.fieldname cannot be a default (None when it can)."""
	name = row.get(fieldname)
	if not name:
		return None
	doctype = "Warehouse" if fieldname in WAREHOUSE_FIELDS else "Cost Center"
	label = frappe.unscrub(fieldname)
	record = frappe.db.get_value(doctype, name, ["company", "is_group", "disabled"], as_dict=True)
	if not record:
		return _("{0} {1} does not exist").format(label, frappe.bold(name))
	if record.company != row.company:
		return _("{0} {1} belongs to Company {2}, not {3}").format(
			label, frappe.bold(name), record.company, row.company
		)
	if record.is_group:
		return _("{0} {1} is a group; select a ledger {2}").format(label, frappe.bold(name), _(doctype))
	if record.disabled:
		return _("{0} {1} is disabled").format(label, frappe.bold(name))
	return None
