# Copyright (c) 2026, TRPL Solutions and contributors
# For license information, please see license.txt

"""Interior Sindh City Wise Sales: the client's "CITY WISE SALES" sheets (REPORT 5), for any
Region, City or Sales Officer (the name stays for existing links; nothing is fixed to Interior
Sindh: the title follows the filters).

Cartons sold per month over ONE continuous range (From Month + Year to To Month + Year; Jan-25 and
Jan-26 apart), from submitted Sales Invoices (credit notes negative). Lines, cartons and geography
come from report_utils.get_invoice_lines.

Report View  Region Wise (the customer's Territory), City Wise (city of the customer's primary
             address) or Sales Officer Wise (the invoice's Sales Team, split by allocation: the
             officers' rows add up to the invoice; the part not allocated shows as "Unassigned").
             Customers without a Region / City show as "N/A": nothing is left out, and the totals
             reconcile with the invoices. With a Sales Officer filter every quantity is the
             selected officers' share.
Rows         Every group that sold in the range, and the selected Cities / Sales Officers / Regions
             (non-group) of the view's own filter even without sales. Ranked by Total CTN, highest
             first; equal totals by name.
Per Month    Avg Sale = the row's Total CTN / months in the range (zero months included).
Footer       MONTH WISE SALE TOTAL: each month summed over the rows; Total = grand total; Per
             Month Avg = grand total / months.
             MONTHLY AVERAGE: the client sheet's convention, each month's total / months in the
             range (JAN 2,224 / 7 = 318), Total = grand total / months (15,578 / 7 = 2,225). This is
             NOT the average per row (that is the Per Month Avg Sale column).
             No rank on footer rows.
Not shown    Items without a Carton UOM (pieces are never counted as cartons): listed in the data
             check under the table.
"""

from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import flt

from pc_production.pc_production.report.sales_report.sales_report import NOT_AVAILABLE, UNASSIGNED
from pc_production.pc_production.report_utils import (
	EN_DASH,
	QTY_TOLERANCE,
	get_invoice_lines,
	get_quality_notes,
	month_key,
	range_label,
	selection_label,
	validate_range_filters,
)

REGION_WISE = "Region Wise"
CITY_WISE = "City Wise"
OFFICER_WISE = "Sales Officer Wise"
VIEWS = (REGION_WISE, CITY_WISE, OFFICER_WISE)
GROUP_LABEL = {REGION_WISE: "Region", CITY_WISE: "City", OFFICER_WISE: "Sales Officer"}


def execute(filters=None):
	filters = frappe._dict(filters or {})
	months = validate_range_filters(filters)
	view = filters.get("report_view") if filters.get("report_view") in VIEWS else CITY_WISE

	lines = get_invoice_lines(filters)
	quality = get_quality_notes(lines, _("no Carton UOM (not counted)")) if lines else ""
	lines = [line for line in lines if not line.unconverted_qty]

	groups = get_group_values(lines, view)
	add_selected_groups(groups, filters, view)
	heading = get_heading(filters, months, view)
	return get_columns(months, view), get_data(groups, months, heading, quality)


def get_group_values(lines, view):
	"""{group name: {(year, month): cartons}}."""
	groups = defaultdict(lambda: defaultdict(float))
	for line in lines:
		key = month_key(line)
		cartons = flt(line.cartons)
		if view == OFFICER_WISE:
			for sales_person, share in line.shares:
				groups[sales_person or UNASSIGNED][key] += cartons * flt(share)
		else:
			name = (line.region if view == REGION_WISE else line.city) or NOT_AVAILABLE
			groups[name][key] += cartons * flt(line.factor)
	return groups


def add_selected_groups(groups, filters, view):
	"""The view's own selections show even without sales (not Region groups: their sales are on
	their sub-regions' rows)."""
	if view == CITY_WISE:
		selected = filters.city
	elif view == OFFICER_WISE:
		selected = filters.sales_person
	else:
		selected = [
			name
			for name in filters.territory
			if not frappe.db.get_value("Territory", name, "is_group")
		] if filters.territory else []

	existing = {name.lower(): name for name in groups}
	for name in selected:
		if name.strip().lower() not in existing:
			groups[name.strip()]  # noqa: B018 (defaultdict: an empty row)


def get_heading(filters, months, view):
	scope = selection_label(filters.territory, "").upper() if filters.territory else ""
	if not scope and filters.city:
		scope = selection_label(filters.city, "").upper()
	if not scope and filters.area:
		scope = selection_label(filters.area, "").upper()
	what = {REGION_WISE: _("REGION WISE SALES"), CITY_WISE: _("CITY WISE SALES"), OFFICER_WISE: _("SALES OFFICER WISE SALES")}[view]
	title = f"{what} ({range_label(months)})"
	if scope:
		title = f"{scope} {EN_DASH} {title}"

	details = []
	if filters.sales_person:
		details.append(_("S/O: {0}").format(selection_label(filters.sales_person, "")))
	if filters.brand:
		details.append(_("Brand: {0}").format(selection_label(filters.brand, "")))
	return frappe._dict(title=title, period=range_label(months), scope="  ·  ".join(details))


def get_data(groups, months, heading, quality):
	count = len(months)
	rows = []
	for name, values in groups.items():
		row = {"name": name, "row_type": "line"}
		total = 0.0
		for m in months:
			row[m.fieldname] = round_tiny(values.get(m.key, 0))
			total += row[m.fieldname]
		row["total"] = round_tiny(total)
		row["avg"] = round_tiny(total / count)
		has_sales = any(abs(row[m.fieldname]) >= QTY_TOLERANCE for m in months)
		rows.append((row, has_sales))

	# Groups that sold (any month), plus the selected ones added empty.
	rows = [row for row, has_sales in rows if has_sales or not groups[row["name"]]]
	rows.sort(key=lambda r: (-round(r["total"], 6), r["name"].lower()))
	for rank, row in enumerate(rows, 1):
		row["rank"] = rank

	month_total = {m.fieldname: round_tiny(sum(r[m.fieldname] for r in rows)) for m in months}
	grand = round_tiny(sum(month_total.values()))
	data = rows + [
		{
			"row_type": "total",
			"name": _("MONTH WISE SALE TOTAL"),
			"bold": 1,
			**month_total,
			"total": grand,
			"avg": round_tiny(grand / count),
			# Read by the print: title, period, scope and notes.
			"report_title": heading.title,
			"period_label": heading.period,
			"scope": heading.scope,
			"quality_notes": quality,
		},
		{
			"row_type": "average",
			"name": _("MONTHLY AVERAGE"),
			"bold": 1,
			**{field: round_tiny(value / count) for field, value in month_total.items()},
			"total": round_tiny(grand / count),
		},
	]
	return data


def round_tiny(value):
	value = flt(value)
	return 0.0 if abs(value) < QTY_TOLERANCE else value


def get_columns(months, view):
	def qty(label, fieldname, width=90, description=None):
		column = {"label": label, "fieldname": fieldname, "fieldtype": "Float", "precision": 0, "width": width}
		if description:
			column["description"] = description
		return column

	return [
		{"label": _("Rank"), "fieldname": "rank", "fieldtype": "Int", "width": 60},
		{"label": _(GROUP_LABEL[view]), "fieldname": "name", "fieldtype": "Data", "width": 200},
		*[qty(m.label, m.fieldname, description=m.full_label) for m in months],
		qty(_("Total CTN"), "total", 100),
		qty(
			_("Per Month Avg Sale"),
			"avg",
			110,
			_("Total CTN / months in the range ({0})").format(len(months)),
		),
	]
