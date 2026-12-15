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

BOM -> Work Order -> Stock Entry
  BOM          Production Stage is mandatory on new / draft BOMs (validate_bom_stage): enabled, with
               a Defaults per Company row for the BOM's Company. Submitted BOMs made before the field
               existed stay usable; the stage can be set on them later (Update after Submit).
  Work Order   Production Stage (optional) comes from its own BOM (inherit_bom_stage; the form does
               it when the BOM is selected). A stage the user changed stays; a BOM change replaces
               only the stage of the previous BOM. Work Orders of a Production Plan / Sales Order:
               the stage's warehouses also replace the company / item / BOM defaults those tools
               put in (a different warehouse chosen in the plan stays).
  Stock Entry  of a Work Order for manufacturing (Transfer / Consumption for Manufacture,
               Manufacture): Production Stage = the Work Order's (else its BOM's, for older Work
               Orders); Cost Center (Accounting Dimensions) from that stage by purpose, as above,
               when empty; warehouses come from the Work Order (ERPNext), never from the stage.
               The header Cost Center then goes to every item row (stock_entry.py).
"""

import frappe
from frappe import _

from pc_production.pc_production.doctype.production_stage.production_stage import check_record

STAGE_FIELD = "custom_production_stage"
MANUFACTURING_PURPOSES = (
	"Material Transfer for Manufacture",
	"Material Consumption for Manufacture",
	"Manufacture",
)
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


class MigrationRequiredError(frappe.ValidationError):
	pass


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


def stage_error(stage, company):
	"""Why stage cannot be used for company (None when it can)."""
	if frappe.db.get_value("Production Stage", stage, "disabled"):
		return _("Production Stage {0} is disabled; select an enabled stage.").format(frappe.bold(stage))
	if not frappe.db.exists(
		"Production Stage Default", {"parent": stage, "parenttype": "Production Stage", "company": company}
	):
		return _("Production Stage {0} has no Defaults per Company row for Company {1}.").format(
			frappe.bold(stage), frappe.bold(company)
		)
	return None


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


# ------------------------------------------------------------------
# BOM
# ------------------------------------------------------------------


def bom_stage_installed():
	"""Is BOM.custom_production_stage in the site's metadata and database (custom/bom.json)?"""
	return frappe.get_meta("BOM").has_field(STAGE_FIELD) and frappe.db.has_column("BOM", STAGE_FIELD)


def get_bom_stage(bom_no):
	"""The BOM's Production Stage (None on a site whose BOM field is not migrated yet)."""
	if not bom_no or not bom_stage_installed():
		return None
	return frappe.db.get_value("BOM", bom_no, STAGE_FIELD)


def validate_bom_stage(doc, method=None):
	"""BOM before_validate / before_update_after_submit: Production Stage mandatory and usable.

	New and draft BOMs (save, submit, amend, duplicate, BOM Creator, API) need an enabled stage with
	a Defaults per Company row for the BOM's Company. A submitted BOM made before the field existed
	stays usable without one, and can get one through Update after Submit; a stage once set cannot be
	removed."""
	if doc.docstatus == 2:
		return
	if not bom_stage_installed():
		frappe.throw(
			_("The Production Stage field of BOM is not installed on this site. Ask the administrator to run: bench --site {0} migrate").format(
				frappe.local.site
			),
			MigrationRequiredError,
			title=_("Migration required"),
		)

	stage = doc.get(STAGE_FIELD)
	before = None if doc.is_new() else doc.get_doc_before_save()
	submitted_update = doc.docstatus == 1 and before is not None and before.docstatus == 1

	if not stage:
		if submitted_update and not before.get(STAGE_FIELD):
			return  # submitted before the field existed
		frappe.throw(
			_("Production Stage cannot be removed from a submitted BOM.")
			if submitted_update
			else _("Production Stage is mandatory on BOM."),
			frappe.MandatoryError,
			title=_("Missing Production Stage"),
		)

	if submitted_update and before.get(STAGE_FIELD) == stage and before.company == doc.company:
		return  # unchanged
	error = stage_error(stage, doc.company)
	if error:
		frappe.throw(error, title=_("Invalid Production Stage"))


# ------------------------------------------------------------------
# Work Order
# ------------------------------------------------------------------


def inherit_bom_stage(doc, method=None):
	"""Work Order before_validate: Production Stage from the Work Order's own BOM.

	New Work Order (form, BOM, Production Plan, Sales Order, API): an empty stage takes the BOM's.
	Saved draft whose BOM changed: the stage follows the new BOM unless the user chose another one
	(a stage that is neither empty nor the previous BOM's)."""
	if doc.docstatus != 0 or not doc.get("bom_no"):
		return
	stage = doc.get(STAGE_FIELD)
	if doc.is_new():
		if not stage:
			doc.set(STAGE_FIELD, get_bom_stage(doc.bom_no))
		return

	before = doc.get_doc_before_save()
	if not before or before.bom_no == doc.bom_no or before.get(STAGE_FIELD) != stage:
		return  # BOM unchanged, or the stage was changed in this save (the user's choice)
	if not stage or stage == get_bom_stage(before.bom_no):
		doc.set(STAGE_FIELD, get_bom_stage(doc.bom_no))


def system_warehouse_defaults(doc):
	"""Warehouses ERPNext / the planning tools put on a new Work Order by default (Company, BOM and
	Item defaults): {form field: {names}}. A stage default has priority over them."""
	company = frappe.get_cached_value(
		"Company", doc.company, ["default_wip_warehouse", "default_fg_warehouse", "default_scrap_warehouse"], as_dict=True
	) or {}
	bom = (
		frappe.db.get_value("BOM", doc.bom_no, ["default_source_warehouse", "default_target_warehouse"], as_dict=True)
		if doc.get("bom_no")
		else None
	) or {}
	item = (
		frappe.db.get_value(
			"Item Default",
			{"parent": doc.production_item, "parenttype": "Item", "company": doc.company},
			["default_warehouse", "custom_scrap_warehouse"],
			as_dict=True,
		)
		if doc.get("production_item")
		else None
	) or {}
	defaults = {
		"source_warehouse": {bom.get("default_source_warehouse")},
		"wip_warehouse": {company.get("default_wip_warehouse")},
		"fg_warehouse": {company.get("default_fg_warehouse"), bom.get("default_target_warehouse"), item.get("default_warehouse")},
		"scrap_warehouse": {company.get("default_scrap_warehouse"), item.get("custom_scrap_warehouse")},
	}
	return {f: names - {None, ""} for f, names in defaults.items()}


def is_work_order_manufacturing_entry(doc):
	"""A Stock Entry of a Work Order for manufacturing: warehouses from the Work Order."""
	return doc.doctype == "Stock Entry" and bool(doc.get("work_order")) and doc.get("purpose") in MANUFACTURING_PURPOSES


def apply_stage_defaults(doc, method=None):
	"""before_validate of Stock Entry / Work Order: fill EMPTY fields of a NEW document from its
	Production Stage (API / Data Import; the form does it while editing). Work Orders of a Production
	Plan / Sales Order: also replace the system defaults those tools filled. Work Order drafts: a
	stage or company change replaces what the previous stage gave. Stock Entries of a Work Order for
	manufacturing: stage and Cost Center only (set_work_order_entry_stage)."""
	if doc.doctype not in FORM_FIELDS or doc.docstatus != 0:
		return
	if is_work_order_manufacturing_entry(doc):
		set_work_order_entry_stage(doc)
		return

	stage = doc.get(STAGE_FIELD)
	if doc.is_new():
		values, _skipped = get_stage_row(stage, doc.company)
		if not values:
			return
		replaceable = {}
		if doc.doctype == "Work Order" and (doc.get("production_plan") or doc.get("sales_order")):
			replaceable = system_warehouse_defaults(doc)
		for fieldname, value in map_to_form(doc.doctype, values, doc.get("purpose")).items():
			current = doc.get(fieldname)
			if value and (not current or current in replaceable.get(fieldname, ())):
				doc.set(fieldname, value)
	elif doc.doctype == "Work Order":
		follow_stage_change(doc)
		return
	else:
		return

	if doc.doctype == "Stock Entry" and doc.cost_center:
		for row in doc.get("items") or []:
			if not row.cost_center:
				row.cost_center = doc.cost_center


def follow_stage_change(doc):
	"""Saved draft Work Order whose stage / company changed: replace the previous stage's values;
	a warehouse the new stage has no default for stays."""
	before = doc.get_doc_before_save()
	if not before or (before.get(STAGE_FIELD) == doc.get(STAGE_FIELD) and before.company == doc.company):
		return

	old_values, _skipped = get_stage_row(before.get(STAGE_FIELD), before.company)
	new_values, _skipped = get_stage_row(doc.get(STAGE_FIELD), doc.company)
	old = map_to_form("Work Order", old_values) if old_values else {}
	new = map_to_form("Work Order", new_values) if new_values else {}
	for fieldname in FORM_FIELDS["Work Order"]:
		current = doc.get(fieldname)
		if current and current != old.get(fieldname):
			continue  # not the previous stage's value: the user's choice
		if new.get(fieldname):
			doc.set(fieldname, new[fieldname])


def validate_work_order_stage(doc, method=None):
	"""Work Order before_validate: a stage that is selected (optional) must be enabled and configured
	for the Company. Checked when it is set or changed, so older Work Orders stay usable."""
	stage = doc.get(STAGE_FIELD)
	if doc.docstatus == 2 or not stage:
		return
	before = None if doc.is_new() else doc.get_doc_before_save()
	if before and before.get(STAGE_FIELD) == stage and before.company == doc.company:
		return
	error = stage_error(stage, doc.company)
	if error:
		frappe.throw(error, title=_("Invalid Production Stage"))


# ------------------------------------------------------------------
# Stock Entry of a Work Order
# ------------------------------------------------------------------


@frappe.whitelist()
def get_work_order_stage(work_order):
	"""The Work Order's Production Stage; for an older Work Order without one, its BOM's."""
	if not work_order:
		return None
	frappe.has_permission("Work Order", "read", doc=work_order, throw=True)
	wo = frappe.db.get_value("Work Order", work_order, [STAGE_FIELD, "bom_no"], as_dict=True)
	if not wo:
		return None
	return wo.get(STAGE_FIELD) or get_bom_stage(wo.bom_no)


def set_work_order_entry_stage(doc):
	"""Stock Entry of a Work Order for manufacturing: an empty Production Stage comes from the Work
	Order, an empty Cost Center from that stage (Material Cost Center for Material Transfer for
	Manufacture when set). A Cost Center selected on the entry stays."""
	if not doc.get(STAGE_FIELD):
		stage = get_work_order_stage(doc.work_order)
		if stage:
			doc.set(STAGE_FIELD, stage)
	if doc.cost_center or not doc.get(STAGE_FIELD):
		return
	values, _skipped = get_stage_row(doc.get(STAGE_FIELD), doc.company)
	cost_center = map_to_form("Stock Entry", values, doc.purpose).get("cost_center") if values else None
	if cost_center:
		doc.cost_center = cost_center


def cost_center_error(cost_center, company):
	"""Why cost_center cannot be used for company (None when it can)."""
	if not cost_center:
		return None
	record = frappe.db.get_value("Cost Center", cost_center, ["company", "is_group", "disabled"], as_dict=True)
	if not record:
		return _("Cost Center {0} does not exist").format(frappe.bold(cost_center))
	if company and record.company != company:
		return _("Cost Center {0} belongs to Company {1}, not {2}").format(
			frappe.bold(cost_center), frappe.bold(record.company), frappe.bold(company)
		)
	if record.is_group:
		return _("Cost Center {0} is a group; select a ledger Cost Center").format(frappe.bold(cost_center))
	if record.disabled:
		return _("Cost Center {0} is disabled").format(frappe.bold(cost_center))
	return None


def validate_stock_entry_cost_center(doc, method=None):
	"""Stock Entry before_validate: a selected Cost Center must be a ledger of the entry's Company."""
	if doc.docstatus == 2:
		return
	error = cost_center_error(doc.cost_center, doc.company)
	if error:
		frappe.throw(error, title=_("Invalid Cost Center"))


def get_missing_cost_center_message(doc):
	"""Message for a Stock Entry without Cost Center (stock_entry.validate_cost_centers)."""
	message = _("Cost Center is mandatory on Stock Entry.")
	if doc.get("work_order") and doc.get("purpose") in MANUFACTURING_PURPOSES:
		stage = doc.get(STAGE_FIELD)
		if stage:
			message += " " + _("Production Stage {0} has no Cost Center for Company {1}: select one here.").format(
				frappe.bold(stage), frappe.bold(doc.company)
			)
		else:
			message += " " + _("Work Order {0} has no Production Stage: select a Cost Center here.").format(
				frappe.bold(doc.work_order)
			)
	return message
