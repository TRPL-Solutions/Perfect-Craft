# Copyright (c) 2026, TRPL Solutions and contributors
# For license information, please see license.txt

"""Sales Person Target Achievement: the client's "SALES OFFICER TARGET ACHIEVEMENT" sheet.

Per Sales Officer, Region or overall: one row per month of ONE continuous range (From Month +
Year to To Month + Year, Jan-25 and Jan-26 apart) with Target, Achieved, Achievement %, Excess /
Shortfall and Status, then TOTAL and AVERAGE PER MONTH.

Target     Monthly Sales Target (Company, Sales Officer, Region, Month, Year). An officer's
           targets in a month never overlap (see the DocType), so summing them never counts a
           target twice. Region Wise: the targets whose Region lies in the block's region; targets
           without a Region show under "N/A" (they cannot be placed in a region).
Achieved   Submitted Sales Invoices of the month (credit notes negative), in cartons (the item's
           "Carton" UOM; items without one are never counted, listed in the data check), split
           over the invoice's Sales Team by allocated % (report_utils.get_invoice_lines: an invoice
           is never counted twice, the part not allocated is "Unassigned"). Region = the
           customer's Territory.
           Sales Officer Wise: the officer's share. Region Wise: the sales of the region's
           customers (with a Sales Officer filter: those officers' shares). Overall: all sales in
           the filters.
Month      Achievement % = Achieved / Target x 100, Excess / Shortfall = Achieved - Target,
           Status Achieved (Achieved >= Target) / Not Achieved, only when the month has a positive
           target; otherwise % and Excess stay empty and Status is "Target Not Set" (never 100%).
TOTAL      Target and Achieved summed. Achievement % and Excess / Shortfall over the months WITH a
           target only (Achieved in those months / their target), so untargeted sales never inflate
           the percentage; the Status then says how many months had a target.
AVERAGE    Target / Achieved / Excess per month = TOTAL / months in the range; % as TOTAL (never
           an average of the monthly percentages).
Blocks     Region Wise without a Region filter: the top-most regions that have targets (each sale
           belongs to exactly one block, the rest under "Other Regions"); with the filter: the
           selected regions.
"""

import calendar
from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import flt, getdate

from pc_production.pc_production.report.sales_report.sales_report import (
	NOT_AVAILABLE,
	UNASSIGNED,
	get_descendants,
)

CARTON = "Carton"


# ============================================================
# SHARED WITH OTHER REPORTS (Recovery Report, Print Customer List, Ageing Report Single
# Account, report_utils): unchanged.
# ============================================================


FILTER_DOCTYPES = ("Sales Person", "Territory", "Fiscal Year")



@frappe.whitelist()
def get_filter_options(doctype, txt="", **kwargs):
	if doctype not in FILTER_DOCTYPES:
		frappe.throw(_("Not allowed"), frappe.PermissionError)

	conditions = {"name": ["like", f"%{txt or ''}%"]}
	if doctype == "Fiscal Year":
		conditions["disabled"] = 0
		order_by = "year_start_date desc"
	elif doctype == "Sales Person":
		conditions["enabled"] = 1
		order_by = "lft asc"
	else:
		order_by = "lft asc"

	return frappe.get_all(doctype, filters=conditions, order_by=order_by, limit=50, pluck="name")



@frappe.whitelist()
def get_fiscal_year_dates(fiscal_year):
	dates = frappe.db.get_value(
		"Fiscal Year", fiscal_year, ["year_start_date", "year_end_date"], as_dict=True
	)
	return dates or {}



def get_fiscal_years(filters):
	"""Fiscal years of the company that overlap the date range: {name: (start, end)}."""
	years = frappe.db.sql(
		"""
		select fy.name, fy.year_start_date, fy.year_end_date
		from `tabFiscal Year` fy
		where fy.disabled = 0
			and fy.year_start_date <= %(to_date)s and fy.year_end_date >= %(from_date)s
			and (
				not exists (select 1 from `tabFiscal Year Company` fyc where fyc.parent = fy.name)
				or exists (
					select 1 from `tabFiscal Year Company` fyc
					where fyc.parent = fy.name and fyc.company = %(company)s
				)
			)
		""",
		{"from_date": filters.from_date, "to_date": filters.to_date, "company": filters.company},
		as_dict=True,
	)

	if filters.fiscal_year:
		years = [fy for fy in years if fy.name == filters.fiscal_year]

	return {fy.name: (getdate(fy.year_start_date), getdate(fy.year_end_date)) for fy in years}



def get_carton_factors(item_codes):
	"""{item_code: stock units per Carton} for items that have a Carton UOM."""
	if not item_codes:
		return {}

	factors = {
		d.parent: flt(d.conversion_factor)
		for d in frappe.get_all(
			"UOM Conversion Detail",
			filters={"parenttype": "Item", "parent": ["in", list(item_codes)], "uom": CARTON},
			fields=["parent", "conversion_factor"],
		)
		if flt(d.conversion_factor) > 0
	}
	for item_code in frappe.get_all(
		"Item", filters={"name": ["in", list(item_codes)], "stock_uom": CARTON}, pluck="name"
	):
		factors[item_code] = 1

	return factors


def ru():
	"""report_utils, imported when first used: it imports this module back (get_carton_factors,
	and get_filter_options through Recovery Report), so a module level import would be circular."""
	from pc_production.pc_production import report_utils

	return report_utils

QTY_TOLERANCE = 0.0005  # = report_utils.QTY_TOLERANCE
OFFICER_WISE, REGION_WISE, OVERALL = "Sales Officer Wise", "Region Wise", "Overall"
VIEWS = (OFFICER_WISE, REGION_WISE, OVERALL)
ACHIEVED, NOT_ACHIEVED, TARGET_NOT_SET = "Achieved", "Not Achieved", "Target Not Set"
OTHER_REGIONS = "Other Regions"
MONTHS = tuple(calendar.month_name)[1:]


def execute(filters=None):
	filters = frappe._dict(filters or {})
	months = ru().validate_range_filters(filters, ("sales_person", "territory"))
	view = filters.get("report_view") if filters.get("report_view") in VIEWS else OFFICER_WISE

	targets = get_targets(filters, months)
	lines = ru().get_invoice_lines(filters)
	quality = ru().get_quality_notes(lines, _("no Carton UOM (not counted)")) if lines else ""
	lines = [line for line in lines if not line.unconverted_qty]

	blocks = get_blocks(view, filters, targets, lines)
	data = get_data(blocks, months, filters, view, quality)
	return get_columns(), data


# ============================================================
# TARGETS
# ============================================================


def get_targets(filters, months):
	"""[{sales_person, territory, key (year, month), target_qty}] of the range and filters."""
	periods = {(str(m.year), MONTHS[m.month - 1]): m.key for m in months}
	conditions = {
		"company": filters.company,
		"year": ["in", list({year for year, _month in periods})],
	}
	if filters.sales_person:
		conditions["sales_person"] = ["in", list({d for sp in filters.sales_person for d in get_descendants("Sales Person", sp)})]
	rows = frappe.get_all(
		"Monthly Sales Target",
		filters=conditions,
		fields=["name", "sales_person", "territory", "year", "month", "target_qty"],
	)

	in_scope = region_scope(filters)
	targets = []
	for row in rows:
		key = periods.get((str(row.year), row.month))
		if key is None:
			continue
		if in_scope is not None and row.territory not in in_scope:
			# A Region filter cannot place targets of other regions (or without a region).
			continue
		row.key = key
		targets.append(row)
	return targets


def region_scope(filters):
	if not filters.territory:
		return None
	return {d for name in filters.territory for d in get_descendants("Territory", name)}


# ============================================================
# BLOCKS
# ============================================================


def get_blocks(view, filters, targets, lines):
	"""[{label, heading, target {month: qty}, achieved {month: qty}, officers_without_target}]."""
	if view == OVERALL:
		block = new_block(
			_("OVERALL ({0})").format(ru().selection_label(filters.territory, _("ALL REGIONS")).upper()), ""
		)
		for t in targets:
			block.target[t.key] += flt(t.target_qty)
		for line in lines:
			for _sp, share in line.shares:
				block.achieved[ru().month_key(line)] += flt(line.cartons) * flt(share)
		return [block]

	if view == OFFICER_WISE:
		return get_officer_blocks(filters, targets, lines)
	return get_region_blocks(filters, targets, lines)


def new_block(heading, label):
	return frappe._dict(
		heading=heading, label=label, target=defaultdict(float), achieved=defaultdict(float)
	)


def get_officer_blocks(filters, targets, lines):
	blocks = {}

	def block(sales_person):
		if sales_person not in blocks:
			blocks[sales_person] = new_block(_("S/O {0}").format(sales_person).upper(), sales_person)
		return blocks[sales_person]

	for sp in filters.sales_person:
		if not frappe.db.get_value("Sales Person", sp, "is_group"):
			block(sp)
	for t in targets:
		block(t.sales_person).target[t.key] += flt(t.target_qty)
	for line in lines:
		for sp, share in line.shares:
			block(sp or UNASSIGNED).achieved[ru().month_key(line)] += flt(line.cartons) * flt(share)

	def order(b):
		return (b.label == UNASSIGNED, b.label.lower())

	return sorted(
		(b for b in blocks.values() if b.target or any(abs(v) >= QTY_TOLERANCE for v in b.achieved.values()) or b.label in filters.sales_person),
		key=order,
	)


def get_region_blocks(filters, targets, lines):
	"""Each sale and each target in exactly one block."""
	if filters.territory:
		roots = list(dict.fromkeys(filters.territory))
		# A selected region inside another selected one is covered by the outer one.
		roots = [r for r in roots if not any(o != r and is_inside(r, o) for o in roots)]
		other = None
	else:
		roots = top_most({t.territory for t in targets if t.territory})
		other = OTHER_REGIONS

	members = {root: set(get_descendants("Territory", root)) for root in roots}

	def root_of(territory):
		for root, names in members.items():
			if territory in names:
				return root
		return None

	blocks = {root: new_block(_("REGION: {0}").format(root).upper(), root) for root in roots}
	extra = {}

	def other_block(label):
		if label not in extra:
			extra[label] = new_block(_("REGION: {0}").format(_(label)).upper(), label)
		return extra[label]

	for t in targets:
		root = root_of(t.territory) if t.territory else None
		if root:
			blocks[root].target[t.key] += flt(t.target_qty)
		elif not t.territory:
			other_block(NOT_AVAILABLE).target[t.key] += flt(t.target_qty)
		elif other:
			other_block(other).target[t.key] += flt(t.target_qty)

	for line in lines:
		root = root_of(line.territory)
		qty = flt(line.cartons) * sum(flt(share) for _sp, share in line.shares)
		if root:
			blocks[root].achieved[ru().month_key(line)] += qty
		elif other:
			other_block(other if line.territory else NOT_AVAILABLE).achieved[ru().month_key(line)] += qty

	return list(blocks.values()) + sorted(extra.values(), key=lambda b: b.label)


def is_inside(name, ancestor):
	return name in get_descendants("Territory", ancestor)


def top_most(territories):
	return sorted(
		t for t in territories if not any(o != t and is_inside(t, o) for o in territories)
	)


# ============================================================
# DATA
# ============================================================


def month_values(target, achieved):
	target, achieved = flt(target), flt(achieved)
	if target > QTY_TOLERANCE:
		return {
			"target": target,
			"achieved": achieved,
			"achievement_pct": achieved / target * 100,
			"excess": achieved - target,
			"status": ACHIEVED if achieved >= target - QTY_TOLERANCE else NOT_ACHIEVED,
		}
	return {
		"target": target if target else None,
		"achieved": achieved,
		"achievement_pct": None,
		"excess": None,
		"status": TARGET_NOT_SET,
	}


def get_data(blocks, months, filters, view, quality):
	title = _("SALES OFFICER TARGET ACHIEVEMENT ({0})").format(ru().range_label(months))
	count = len(months)
	data = []
	totals = []

	for idx, block in enumerate(blocks):
		data.append({"row_type": "heading", "month": block.heading, "bold": 1, "block": idx})
		targeted_target = targeted_achieved = 0.0
		targeted_months = 0
		for m in months:
			values = month_values(block.target.get(m.key), block.achieved.get(m.key))
			if values["status"] != TARGET_NOT_SET:
				targeted_target += values["target"]
				targeted_achieved += values["achieved"]
				targeted_months += 1
			data.append({"row_type": "line", "month": m.label, "block": idx, **round_values(values)})

		total_target = sum(flt(block.target.get(m.key)) for m in months)
		total_achieved = sum(flt(block.achieved.get(m.key)) for m in months)
		if targeted_months:
			pct = targeted_achieved / targeted_target * 100
			excess = targeted_achieved - targeted_target
			status = ACHIEVED if targeted_achieved >= targeted_target - QTY_TOLERANCE else NOT_ACHIEVED
			coverage = (
				_("{0} of {1} months targeted").format(targeted_months, count) if targeted_months < count else ""
			)
		else:
			pct = excess = None
			status, coverage = TARGET_NOT_SET, ""

		total_row = {
			"row_type": "total",
			"month": _("TOTAL"),
			"bold": 1,
			"block": idx,
			"target": total_target,
			"achieved": total_achieved,
			"achievement_pct": pct,
			"excess": excess,
			"status": f"{_(status)} ({coverage})" if coverage else _(status),
			"coverage": coverage,
		}
		average_row = {
			"row_type": "average",
			"month": _("Average Per Month Sales"),
			"bold": 1,
			"block": idx,
			"target": total_target / count,
			"achieved": total_achieved / count,
			"achievement_pct": pct,
			"excess": excess / count if excess is not None else None,
			"status": total_row["status"],
		}
		data += [round_values(total_row), round_values(average_row)]
		totals.append(total_row)

	if data:
		heading = data[0]
		heading.update(
			{
				# Read by the print: title, period and notes.
				"report_title": title,
				"period_label": ru().range_label(months),
				"quality_notes": quality,
				"coverage_note": coverage_note(totals),
				"report_view": view,
			}
		)
	return data


def coverage_note(totals):
	partial = [t["coverage"] for t in totals if t.get("coverage")]
	if not partial:
		return ""
	return _(
		"Some months have no target: TOTAL Achievement % and Excess / Shortfall cover only the months with a target."
	)


def round_values(row):
	for key, value in row.items():
		if isinstance(value, float) and abs(value) < QTY_TOLERANCE:
			row[key] = 0.0
	return row


def get_columns():
	return [
		{"label": _("Month"), "fieldname": "month", "fieldtype": "Data", "width": 220},
		{"label": _("Target Cartons"), "fieldname": "target", "fieldtype": "Float", "precision": 0, "width": 120},
		{"label": _("Achieved (Cartons)"), "fieldname": "achieved", "fieldtype": "Float", "precision": 0, "width": 130},
		{
			"label": _("Achievement (%)"),
			"fieldname": "achievement_pct",
			"fieldtype": "Percent",
			"precision": 2,
			"width": 120,
			"description": _("Achieved / Target x 100 (TOTAL: months with a target only)"),
		},
		{
			"label": _("+ Excess / (-) Shortfall"),
			"fieldname": "excess",
			"fieldtype": "Float",
			"precision": 0,
			"width": 140,
			"description": _("Achieved - Target"),
		},
		{"label": _("Status"), "fieldname": "status", "fieldtype": "Data", "width": 300},
	]


# ============================================================
# TARGET ENTRY FROM THE REPORT (permission-checked: normal document insert / save)
# ============================================================


@frappe.whitelist()
def get_month_targets(company, sales_person, from_month, from_year, to_month, to_year, territory=None):
	"""[{year, month, label, name, target_qty}] for every month of the range (name None: not set)."""
	frappe.has_permission("Monthly Sales Target", "read", throw=True)
	filters = frappe._dict(
		company=company, from_month=from_month, from_year=from_year, to_month=to_month, to_year=to_year
	)
	months = ru().validate_range_filters(filters, ())
	existing = {
		(str(d.year), d.month): d
		for d in frappe.get_all(
			"Monthly Sales Target",
			filters={
				"company": company,
				"sales_person": sales_person,
				"territory": territory or ["is", "not set"],
				"year": ["in", list({str(m.year) for m in months})],
			},
			fields=["name", "year", "month", "target_qty"],
		)
	}
	result = []
	for m in months:
		d = existing.get((str(m.year), MONTHS[m.month - 1]))
		result.append(
			{
				"year": str(m.year),
				"month": MONTHS[m.month - 1],
				"label": m.full_label,
				"name": d.name if d else None,
				"target_qty": flt(d.target_qty) if d else None,
			}
		)
	return result


@frappe.whitelist(methods=["POST"])
def save_month_targets(company, sales_person, rows, territory=None):
	"""Create or update the officer's monthly targets: rows [{year, month, target_qty}]; a blank
	target leaves that month unchanged. Normal document insert / save: permissions and validation
	(duplicates, overlaps, negative targets) apply."""
	rows = frappe.parse_json(rows) or []
	created = updated = 0
	for row in rows:
		row = frappe._dict(row)
		if row.get("target_qty") in (None, ""):
			continue
		name = frappe.db.get_value(
			"Monthly Sales Target",
			{
				"company": company,
				"sales_person": sales_person,
				"territory": territory or ["is", "not set"],
				"year": str(row.year),
				"month": row.month,
			},
		)
		if name:
			doc = frappe.get_doc("Monthly Sales Target", name)
			if flt(doc.target_qty) == flt(row.target_qty):
				continue
			doc.target_qty = flt(row.target_qty)
			doc.save()
			updated += 1
		else:
			if not frappe.db.exists("Year", str(row.year)):
				frappe.throw(_("Year {0} does not exist: create it in the Year list first").format(row.year))
			frappe.get_doc(
				{
					"doctype": "Monthly Sales Target",
					"company": company,
					"sales_person": sales_person,
					"territory": territory or None,
					"year": str(row.year),
					"month": row.month,
					"target_qty": flt(row.target_qty),
				}
			).insert()
			created += 1
	return {"created": created, "updated": updated}
