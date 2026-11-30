# Copyright (c) 2026, TRPL Solutions and contributors
# For license information, please see license.txt

"""Production Stage defaults on Stock Entry and Work Order (field custom_production_stage).

A stage (team: Drawing, Cutting, Plant/Oven, Packing ...) holds per-company default warehouses and
cost centers (Production Stage > Defaults). They are PRE-SELECTIONS, never locks:

Priority   1. what the user selected,  2. the stage's defaults for the document's Company,
           3. Work Order: the production item's Item Defaults (Target / Scrap Warehouse; only
           where the stage has no default), 4. ERPNext / company defaults already on the form,
           5. empty (manual selection). Without a stage nothing changes.
Form       public/js/production_stage_defaults.js: selecting a stage (or changing Company /
           Purpose) fills the fields the user has not chosen; a value the user picked stays (and
           is listed in a message); saved documents are never changed when opened.
Server     apply_stage_defaults (before_validate): for documents created by API / Data Import,
           fills only EMPTY fields of NEW documents.
Validity   A default that is missing, of another company, a group or disabled is skipped (never
           filled); the normal Stock Entry / Work Order validations still apply to every value.

Stock Entry mapping by purpose (Source / Target / WIP of the stage):
  Material Issue                     From = Source
  Material Receipt                   To = Target
  Material Transfer for Manufacture  From = Source, To = WIP (else Target)
  Manufacture                        From = WIP (else Source), To = Target
  others (Material Transfer, Repack) From = Source, To = Target
  Cost Center: the stage's Material Cost Center for material movements (Material Issue / Receipt /
  Transfer / Transfer for Manufacture) when set, else its Cost Center.
Work Order: Source Warehouse = Source, WIP Warehouse = WIP, Target Warehouse = Target, Scrap
  Warehouse = Scrap.
"""

import frappe
from frappe import _

from pc_production.pc_production.doctype.production_stage.production_stage import check_record

STAGE_FIELD = "custom_production_stage"
MATERIAL_PURPOSES = (
	"Material Issue",
	"Material Receipt",
	"Material Transfer",
	"Material Transfer for Manufacture",
)
FORM_FIELDS = {
	"Stock Entry": ("from_warehouse", "to_warehouse", "cost_center"),
	"Work Order": ("source_warehouse", "wip_warehouse", "fg_warehouse", "scrap_warehouse"),
}


def get_stage_row(stage, company):
	"""The stage's valid defaults for the company: (values {stage field: name}, skipped [reasons])."""
	if not stage or not company:
		return {}, []
	if frappe.db.get_value("Production Stage", stage, "disabled"):
		return {}, [_("Production Stage {0} is disabled").format(frappe.bold(stage))]

	row = frappe.db.get_value(
		"Production Stage Default",
		{"parent": stage, "parenttype": "Production Stage", "company": company},
		[
			"company",
			"source_warehouse",
			"target_warehouse",
			"wip_warehouse",
			"scrap_warehouse",
			"cost_center",
			"material_cost_center",
		],
		as_dict=True,
	)
	if not row:
		return {}, []

	values, skipped = {}, []
	for fieldname, value in row.items():
		if fieldname == "company" or not value:
			continue
		error = check_record(row, fieldname)
		if error:
			skipped.append(error)
		else:
			values[fieldname] = value
	return values, skipped


def map_to_form(doctype, values, purpose=None):
	"""Stage defaults -> {form field: value} (see the module docstring)."""
	if doctype == "Work Order":
		return {
			"source_warehouse": values.get("source_warehouse"),
			"wip_warehouse": values.get("wip_warehouse"),
			"fg_warehouse": values.get("target_warehouse"),
			"scrap_warehouse": values.get("scrap_warehouse"),
		}

	source, target, wip = values.get("source_warehouse"), values.get("target_warehouse"), values.get("wip_warehouse")
	if purpose == "Material Issue":
		from_wh, to_wh = source, None
	elif purpose == "Material Receipt":
		from_wh, to_wh = None, target
	elif purpose == "Material Transfer for Manufacture":
		from_wh, to_wh = source, wip or target
	elif purpose == "Manufacture":
		from_wh, to_wh = wip or source, target
	else:
		from_wh, to_wh = source, target

	cost_center = values.get("cost_center")
	if purpose in MATERIAL_PURPOSES and values.get("material_cost_center"):
		cost_center = values.get("material_cost_center")
	return {"from_warehouse": from_wh, "to_warehouse": to_wh, "cost_center": cost_center}


@frappe.whitelist()
def get_stage_defaults(stage, company, doctype, purpose=None, current=None):
	"""For the form: {values {form field: default or None}, skipped [reasons], incompatible
	{form field: reason}} (current: the form's values, checked against the company)."""
	if doctype not in FORM_FIELDS:
		frappe.throw(_("Not allowed"), frappe.PermissionError)
	frappe.has_permission(doctype, "read", throw=True)

	values, skipped = get_stage_row(stage, company)
	mapped = map_to_form(doctype, values, purpose) if values else {f: None for f in FORM_FIELDS[doctype]}

	incompatible = {}
	# current arrives as "" over HTTP when the form sends nothing: no values to check then.
	current = frappe.parse_json(current) if current else {}
	for fieldname, name in (current or {}).items():
		if fieldname in FORM_FIELDS[doctype] and name:
			linked = "Cost Center" if fieldname == "cost_center" else "Warehouse"
			owner = frappe.db.get_value(linked, name, "company")
			if owner and owner != company:
				incompatible[fieldname] = _("{0} belongs to Company {1}").format(name, owner)
	return {"values": mapped, "skipped": skipped, "incompatible": incompatible}


def apply_stage_defaults(doc, method=None):
	"""before_validate of Stock Entry / Work Order: fill EMPTY fields of a NEW document from its
	Production Stage (API / Data Import; the form does it while editing)."""
	stage = doc.get(STAGE_FIELD)
	if not stage or not doc.is_new() or doc.doctype not in FORM_FIELDS:
		return

	values, _skipped = get_stage_row(stage, doc.company)
	if not values:
		return
	for fieldname, value in map_to_form(doc.doctype, values, doc.get("purpose")).items():
		if value and not doc.get(fieldname):
			doc.set(fieldname, value)

	if doc.doctype == "Stock Entry" and doc.cost_center:
		for row in doc.get("items") or []:
			if not row.cost_center:
				row.cost_center = doc.cost_center
