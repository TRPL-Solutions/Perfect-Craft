# Copyright (c) 2026, TRPL Solutions and contributors
# For license information, please see license.txt

"""Customer Sales Comparison: the client's workbook REPORT 1, 2 and 3.

Cartons sold per month and customer over ONE continuous range (From Month + Year to To Month +
Year: Jul 2025 - Jul 2026 = 13 months, Jan-25 and Jan-26 apart), from submitted Sales Invoices
(credit notes negative). Lines, cartons, geography and the Sales Officer split come from
report_utils.get_invoice_lines: with a Sales Officer filter every quantity is that officer's
share of the invoice (Sales Team allocation), so an invoice is never counted twice.

Report View
  Customer Wise                  REPORT 1: one column per customer.
  Customer & Brand Wise          REPORT 2: per customer one column per brand, then the customer's
                                 total; Grand Total = the customer totals.
  Region Customer Performance    REPORT 3: one column per customer labelled "<customer> (<city>)",
                                 customers grouped by region; title "<REGIONS> CUSTOMER
                                 PERFORMANCE - <PERIOD>".
Customers  The selected ones (always shown, also without sales); else every customer that sold
           in the filters. Ordered by Total CTN, highest first, ties by name (Region view: by
           region first).
Brands     The selected ones for every customer; else the brands each customer bought.
Rows       One per month of the range (months without sales show 0), then TOTAL CTN and
           AVERAGE PER MONTH (total / months in the range, zero months included).
Not shown  Items without a Carton UOM (pieces are never counted as cartons): listed in the
           data check under the table.
"""

from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import flt

from pc_production.pc_production.report_utils import (
	EN_DASH,
	NO_BRAND,
	QTY_TOLERANCE,
	get_customer_cities,
	get_invoice_lines,
	get_ordered_brands,
	get_quality_notes,
	month_key,
	range_label,
	selection_label,
	validate_range_filters,
)

CUSTOMER_WISE = "Customer Wise"
CUSTOMER_BRAND_WISE = "Customer & Brand Wise"
REGION_PERFORMANCE = "Region Customer Performance"
VIEWS = (CUSTOMER_WISE, CUSTOMER_BRAND_WISE, REGION_PERFORMANCE)


def execute(filters=None):
	filters = frappe._dict(filters or {})
	months = validate_range_filters(filters)
	view = filters.get("report_view") if filters.get("report_view") in VIEWS else CUSTOMER_WISE

	lines = get_invoice_lines(filters)
	quality = get_quality_notes(lines, _("no Carton UOM (not counted)")) if lines else ""
	lines = [line for line in lines if not line.unconverted_qty]

	customers = get_customers(lines, filters, view)
	columns = get_value_columns(lines, customers, filters, view)
	heading = get_heading(filters, months, view)
	data = get_data(lines, columns, months, heading, quality, view)
	return get_columns(columns), data


# ============================================================
# CUSTOMERS AND COLUMNS
# ============================================================


def line_qty(line):
	return flt(line.cartons) * flt(line.factor)


def get_customers(lines, filters, view):
	"""[{customer, name, city, region, total}] in column order."""
	info = {}
	totals = defaultdict(float)
	monthly = defaultdict(float)
	for line in lines:
		info.setdefault(
			line.customer,
			frappe._dict(customer=line.customer, name=line.customer_name, city=line.city, region=line.region),
		)
		totals[line.customer] += line_qty(line)
		monthly[(line.customer, month_key(line))] += line_qty(line)
	# Sold in at least one month (a sale returned in a later month nets to 0 but still shows).
	active = {customer for (customer, _m), qty in monthly.items() if abs(qty) >= QTY_TOLERANCE}

	if filters.customer:
		missing = [c for c in filters.customer if c not in info]
		if missing:
			names = dict(
				frappe.get_all(
					"Customer", filters={"name": ["in", missing]}, fields=["name", "customer_name"], as_list=True
				)
			)
			cities = get_customer_cities(customers=missing)
			regions = dict(
				frappe.get_all("Customer", filters={"name": ["in", missing]}, fields=["name", "territory"], as_list=True)
			)
			for customer in missing:
				info[customer] = frappe._dict(
					customer=customer,
					name=names.get(customer) or customer,
					city=cities.get(customer) or "N/A",
					region=regions.get(customer) or "N/A",
				)
		chosen = [info[c] for c in dict.fromkeys(filters.customer) if c in info]
	else:
		chosen = [c for c in info.values() if c.customer in active]

	for c in chosen:
		c.total = totals.get(c.customer, 0)

	def by_total(c):
		return (-round(c.total, 6), (c.name or c.customer).lower())

	if view == REGION_PERFORMANCE:
		region_total = defaultdict(float)
		for c in chosen:
			region_total[c.region] += c.total
		return sorted(chosen, key=lambda c: ((c.region == "N/A"), -round(region_total[c.region], 6), c.region.lower(), *by_total(c)))
	return sorted(chosen, key=by_total)


def get_value_columns(lines, customers, filters, view):
	"""[{fieldname, label, group_label, sub_label, customer, brand (None: all brands), subtotal}]."""
	if view != CUSTOMER_BRAND_WISE:
		columns = []
		for idx, c in enumerate(customers):
			label = c.name if view == CUSTOMER_WISE else f"{c.name} ({c.city})"
			columns.append(
				frappe._dict(
					fieldname=f"c_{idx}",
					label=label,
					group_label=c.region if view == REGION_PERFORMANCE else "",
					sub_label=label,
					customer=c.customer,
					brand=None,
				)
			)
		return columns

	brand_info = {d.name: d for d in get_ordered_brands()}
	brand_order = {name: idx for idx, name in enumerate(brand_info)}
	monthly = defaultdict(float)
	for line in lines:
		monthly[(line.customer, line.brand or NO_BRAND, month_key(line))] += line_qty(line)
	sold = defaultdict(set)  # {customer: brands with a non-zero month}
	for (customer, brand, _m), qty in monthly.items():
		if abs(qty) >= QTY_TOLERANCE:
			sold[customer].add(brand)

	def ordered(brands):
		return sorted(brands, key=lambda b: (b == NO_BRAND, brand_order.get(b, len(brand_order)), b.lower()))

	columns = []
	for idx, c in enumerate(customers):
		if filters.brand:
			brands = ordered(set(filters.brand))
		else:
			brands = ordered(sold[c.customer])
		for jdx, brand in enumerate(brands):
			short = (brand_info.get(brand) or frappe._dict()).short_name or (_(NO_BRAND) if brand == NO_BRAND else brand)
			columns.append(
				frappe._dict(
					fieldname=f"c_{idx}_{jdx}",
					label=f"{c.name} {EN_DASH} {short}",
					group_label=c.name,
					sub_label=short,
					customer=c.customer,
					brand=brand,
				)
			)
		columns.append(
			frappe._dict(
				fieldname=f"c_{idx}_t",
				label=f"{c.name} {EN_DASH} {_('Total')}",
				group_label=c.name,
				sub_label=_("Total"),
				customer=c.customer,
				brand=None,
				subtotal=1,
			)
		)
	return columns


# ============================================================
# HEADING
# ============================================================


def get_heading(filters, months, view):
	period = range_label(months)
	scope = []
	if filters.city:
		scope.append(selection_label(filters.city, "").upper())
	if filters.area:
		scope.append(selection_label(filters.area, "").upper())
	if filters.sales_person:
		scope.append(_("S/O: {0}").format(selection_label(filters.sales_person, "")).upper())

	if view == REGION_PERFORMANCE:
		regions = selection_label(filters.territory, _("ALL REGIONS")).upper()
		title = _("{0} CUSTOMER PERFORMANCE {1} {2}").format(regions, EN_DASH, period)
	elif view == CUSTOMER_BRAND_WISE:
		title = _("CUSTOMER & BRAND WISE SALE SUMMARY ({0})").format(period)
	else:
		title = _("CUSTOMER WISE SALES COMPARISON ({0})").format(period)
		if filters.territory:
			title = f"{selection_label(filters.territory, '').upper()} {EN_DASH} {title}"

	return frappe._dict(title=title, period=period, scope="  ·  ".join(s for s in scope if s))


# ============================================================
# DATA
# ============================================================


def get_data(lines, columns, months, heading, quality, view):
	by_customer = defaultdict(list)
	for col in columns:
		by_customer[col.customer].append(col)

	values = defaultdict(lambda: defaultdict(float))
	for line in lines:
		cols = by_customer.get(line.customer)
		if not cols:
			continue
		qty = line_qty(line)
		key = month_key(line)
		for col in cols:
			if col.brand is None or col.brand == (line.brand or NO_BRAND):
				values[key][col.fieldname] += qty
		# Grand total: every line of a shown customer exactly once (= the customer totals).
		values[key]["total"] += qty

	fields = [col.fieldname for col in columns] + ["total"]
	data = [
		{"row_type": "line", "month": m.label, **{f: round_tiny(values[m.key].get(f, 0)) for f in fields}}
		for m in months
	]

	sums = {f: round_tiny(sum(row[f] for row in data)) for f in fields}
	count = len(months)
	data.append(
		{
			"row_type": "total",
			"month": _("TOTAL CTN"),
			"bold": 1,
			**sums,
			# Read by the print: title, period, scope and notes.
			"report_title": heading.title,
			"period_label": heading.period,
			"scope": heading.scope,
			"quality_notes": quality,
			"report_view": view,
		}
	)
	data.append(
		{
			"row_type": "average",
			"month": _("AVERAGE PER MONTH"),
			"bold": 1,
			**{f: round_tiny(sums[f] / count) for f in fields},
		}
	)
	return data


def round_tiny(value):
	"""-0.0000001 cartons (a sale fully returned) shows as 0."""
	value = flt(value)
	return 0.0 if abs(value) < QTY_TOLERANCE else value


def get_columns(value_columns):
	columns = [{"label": _("Month"), "fieldname": "month", "fieldtype": "Data", "width": 150}]
	for col in value_columns:
		columns.append(
			{
				"label": col.label,
				"fieldname": col.fieldname,
				"fieldtype": "Float",
				"precision": 0,
				"width": 120 if col.subtotal else 140,
				"group_label": col.group_label,
				"sub_label": col.sub_label,
				"subtotal": col.subtotal or 0,
			}
		)
	columns.append(
		{
			"label": _("Grand Total") if any(c.subtotal for c in value_columns) else _("Total CTN"),
			"fieldname": "total",
			"fieldtype": "Float",
			"precision": 0,
			"width": 120,
		}
	)
	return columns
