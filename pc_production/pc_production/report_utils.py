# Copyright (c) 2026, TRPL Solutions and contributors
# For license information, please see license.txt

"""Shared logic for the carton sales reports (City Wise Sales Report, SKU Wise Sales Analysis,
Customer Wise Discount Report, Sales Summary Report Brand Wise).

Period    From/To Year and From/To Month, like the client's Excel. Each year from From Year to
          To Year starts one period:
            From Month <= To Month: those months of that year (2025-2026, Jan-Feb = Jan+Feb 2025,
            Jan+Feb 2026).
            From Month >  To Month: a season over the year end (2025-2026, Jul-Feb = Jul 2025-
            Feb 2026 and Jul 2026-Feb 2027).
          Reports show one column/row per month NAME, summing that month over all periods.
Lines     Submitted Sales Invoice items in the period (or a plain date range); credit notes count
          negative. Cartons = stock_qty / the item's "Carton" UOM factor; items without one keep
          their stock qty in unconverted_qty.
Packing   Item "Packing Type" (custom_packing_type): Old (Hash) / New (Red) packing of the same
          brand and size as separate items; the Packing filter keeps only items of that packing.
Layout    get_brand_sku_layout: brands and SKUs to show, in Brand / SKU Sort Order (SKUs
          optionally descending, e.g. 14# to 6#).
Officers  The invoice's Sales Team. Quantities are split by allocated_percentage only when the
          Sales Officer filter is used; otherwise every line keeps its full quantity.
Options   get_filter_options: whitelisted filter suggestions for every desk user (the reports have
          no roles), instead of permission-checked link searches.
"""

import calendar

import frappe
from frappe import _
from frappe.utils import cint, flt, get_last_day, getdate

from pc_production.pc_production.report.recovery_report.recovery_report import (
	get_filter_options as get_recovery_filter_options,
)
from pc_production.pc_production.report.recovery_report.recovery_report import get_teams
from pc_production.pc_production.report.sales_person_target_achievement.sales_person_target_achievement import (
	get_carton_factors,
)
from pc_production.pc_production.report.sales_report.sales_report import (
	NOT_AVAILABLE,
	UNASSIGNED,
	get_descendants,
	get_shares,
	set_customer_geography,
)

MAX_YEARS = 10
MONTHS = list(calendar.month_name)[1:]
QTY_TOLERANCE = 0.0005
EN_DASH, TIMES, DIVIDE = "\u2013", "\u00d7", "\u00f7"
# Multi-select filters understood by get_invoice_lines.
LINE_FILTERS = ("city", "territory", "area", "sales_person", "brand", "sku", "item_group", "customer")
# Item "Packing Type" options (get_invoice_lines: filters.packing).
PACKING_TYPES = ("Old (Hash)", "New (Red)")
NO_BRAND = "(No Brand)"
NO_SKU = "(No SKU)"


# ============================================================
# FILTERS AND PERIOD
# ============================================================


def validate_period_filters(filters, multi_filters=LINE_FILTERS):
	if not filters.company:
		frappe.throw(_("Company is mandatory"))

	filters.from_year, filters.to_year = get_year(filters, "from_year"), get_year(filters, "to_year")
	if filters.from_year > filters.to_year:
		frappe.throw(_("From Year cannot be after To Year"))
	if filters.to_year - filters.from_year + 1 > MAX_YEARS:
		frappe.throw(_("Select at most {0} years").format(MAX_YEARS))

	filters.from_month_no = get_month(filters, "from_month")
	filters.to_month_no = get_month(filters, "to_month")

	for fieldname in multi_filters:
		filters[fieldname] = get_list(filters.get(fieldname))


def get_year(filters, fieldname):
	year = cint(filters.get(fieldname))
	if not 1900 < year < 3000:
		frappe.throw(_("{0} is mandatory").format(_(frappe.unscrub(fieldname))))
	return year


def get_month(filters, fieldname):
	value = filters.get(fieldname)
	if value in MONTHS:
		return MONTHS.index(value) + 1
	if 1 <= cint(value) <= 12:
		return cint(value)
	frappe.throw(_("{0} is mandatory").format(_(frappe.unscrub(fieldname))))


def get_list(value):
	"""MultiSelectList values arrive as a list, or as JSON / a plain string from the API."""
	if not value:
		return []
	if isinstance(value, str):
		value = frappe.parse_json(value) if value.lstrip().startswith("[") else [value]
	return [v for v in value if v]


def get_period(filters):
	"""Selected months in display order, the periods' (year, month) pairs and labels.

	Sets filters.from_date / to_date to the first and last day covered (used by the header).
	"""
	start, end = filters.from_month_no, filters.to_month_no
	wraps = start > end
	numbers = [*range(start, 13), *range(1, end + 1)] if wraps else list(range(start, end + 1))
	years = list(range(filters.from_year, filters.to_year + 1))

	year_months = [
		(year + 1 if wraps and month < start else year, month) for year in years for month in numbers
	]
	first, last = year_months[0], year_months[-1]
	filters.from_date = getdate(f"{first[0]}-{first[1]:02d}-01")
	filters.to_date = get_last_day(f"{last[0]}-{last[1]:02d}-01")

	return frappe._dict(
		months=[
			frappe._dict(
				number=n,
				fieldname=f"m_{n:02d}",
				label=calendar.month_abbr[n],
				full_label=calendar.month_name[n],
			)
			for n in numbers
		],
		numbers=numbers,
		years=years,
		wraps=wraps,
		year_months=year_months,
		count=len(year_months),
		label=get_period_label(numbers, years, wraps),
	)


def get_period_label(numbers, years, wraps=False):
	"""e.g. "Jul-Nov, 2025-2026", "Aug, 2026", "Jul 2025-Feb 2026",
	"Jul-Feb, seasons 2025-26 to 2026-27" (with en dashes)."""
	first, last = calendar.month_abbr[numbers[0]], calendar.month_abbr[numbers[-1]]
	if wraps:
		if len(years) == 1:
			return f"{first} {years[0]} {EN_DASH} {last} {years[0] + 1}"
		return _("{0}{1}{2}, seasons {3} to {4}").format(
			first, EN_DASH, last, season_label(years[0]), season_label(years[-1])
		)

	month_part = first if first == last else f"{first}{EN_DASH}{last}"
	year_part = str(years[0]) if len(years) == 1 else f"{years[0]}{EN_DASH}{years[-1]}"
	return f"{month_part}, {year_part}"


def count_months(from_date, to_date):
	"""Calendar months the date range touches: 1-30 Nov = 1, 15 Oct-14 Nov = 2, Jul-Nov = 5."""
	start, end = getdate(from_date), getdate(to_date)
	return max((end.year - start.year) * 12 + end.month - start.month + 1, 1)


def season_label(year):
	return f"{year}-{str(year + 1)[2:]}"


def plural(count, singular, plural_form):
	return _(singular) if count == 1 else _(plural_form)


# ============================================================
# INVOICE LINES
# ============================================================


def get_invoice_lines(filters, period=None):
	"""Submitted invoice items in the period with geography, brand/SKU, cartons and officers.

	period: the months from get_period; without it, every date from filters.from_date to
	filters.to_date (date range reports such as Customer Wise Discount Report).
	filters.packing: one of PACKING_TYPES keeps only items of that Packing Type.

	Each line: invoice, posting_date, month (number), customer, customer_name, region, city,
	area, item_code, item_name, item_group, brand, sku, cartons, unconverted_qty, factor
	(share counted, 1 without a Sales Officer filter) and officers. Also the invoice line's
	prices and amounts in company currency (item_row, is_return, sales_invoice_item, qty, uom,
	base_price_list_rate, margin_type, base_rate_with_margin, base_rate, base_amount,
	base_net_amount, pricing_rules), unscaled by factor.
	"""
	conditions = [
		"si.docstatus = 1",
		"si.company = %(company)s",
		"si.posting_date between %(from_date)s and %(to_date)s",
	]
	values = {
		"company": filters.company,
		"from_date": filters.from_date,
		"to_date": filters.to_date,
	}
	if period:
		conditions.append("(year(si.posting_date) * 100 + month(si.posting_date)) in %(year_months)s")
		values["year_months"] = [year * 100 + month for year, month in period.year_months]

	if filters.customer:
		values["customers"] = filters.customer
		conditions.append("si.customer in %(customers)s")

	if filters.territory:
		values["territories"] = descendants_of("Territory", filters.territory)
		conditions.append("cust.territory in %(territories)s")

	if filters.brand:
		values["brands"] = filters.brand
		conditions.append("item.brand in %(brands)s")

	if filters.sku:
		values["skus"] = filters.sku
		conditions.append("item.custom_sku in %(skus)s")

	if filters.item_group:
		values["item_groups"] = descendants_of("Item Group", filters.item_group)
		conditions.append("item.item_group in %(item_groups)s")

	if filters.get("packing") in PACKING_TYPES:
		values["packing"] = filters.packing
		conditions.append("item.custom_packing_type = %(packing)s")

	lines = frappe.db.sql(
		f"""
		select
			si.name as invoice, si.posting_date, si.customer,
			coalesce(nullif(cust.customer_name, ''), si.customer_name, si.customer) as customer_name,
			cust.territory, cust.customer_primary_address,
			sii.item_code, coalesce(item.item_name, sii.item_name) as item_name, item.item_group,
			nullif(item.brand, '') as brand, nullif(item.custom_sku, '') as sku, sii.stock_qty,
			sii.name as item_row, si.is_return, sii.sales_invoice_item, sii.qty, sii.uom,
			sii.base_price_list_rate, sii.margin_type, sii.base_rate_with_margin, sii.base_rate,
			sii.base_amount, sii.base_net_amount, sii.pricing_rules
		from `tabSales Invoice` si
		inner join `tabSales Invoice Item` sii on sii.parent = si.name and sii.parenttype = 'Sales Invoice'
		left join `tabItem` item on item.name = sii.item_code
		left join `tabCustomer` cust on cust.name = si.customer
		where {" and ".join(conditions)}
		""",
		values,
		as_dict=True,
	)
	if not lines:
		return []

	set_customer_geography(lines)
	lines = [line for line in lines if matches_geography(line, filters)]
	if not lines:
		return []

	factors = get_carton_factors({line.item_code for line in lines})
	for line in lines:
		line.month = getdate(line.posting_date).month
		factor = factors.get(line.item_code)
		line.cartons = flt(line.stock_qty) / factor if factor else 0
		line.unconverted_qty = 0 if factor else flt(line.stock_qty)

	set_sales_officers(lines, filters)
	return [line for line in lines if line.factor]


def descendants_of(doctype, names):
	return list({d for name in names for d in get_descendants(doctype, name)})


def matches_geography(line, filters):
	if filters.city and line.city.lower() not in {c.strip().lower() for c in filters.city}:
		return False
	if filters.area and line.area.lower() not in {a.strip().lower() for a in filters.area}:
		return False
	return True


def set_sales_officers(lines, filters):
	"""line.officers: sales persons on the invoice; line.factor: share of the qty counted."""
	teams = get_teams("Sales Invoice", {line.invoice for line in lines})
	allowed = set(descendants_of("Sales Person", filters.sales_person)) if filters.sales_person else None

	for line in lines:
		shares = get_shares(teams.get(line.invoice, []))
		if allowed is None:
			line.factor = 1
			line.officers = [sp for sp, _factor in shares if sp != UNASSIGNED]
			# Every share, Unassigned included: they add up to the whole line (officer views).
			line.shares = shares
		else:
			kept = [(sp, factor) for sp, factor in shares if sp in allowed]
			line.factor = sum(factor for _sp, factor in kept)
			line.officers = [sp for sp, _factor in kept]
			line.shares = kept


def get_quality_notes(lines, no_carton_label=None):
	"""Items in the result that are missing a brand, SKU or Carton UOM (listed, never hidden).

	no_carton_label: what the report does with items without a Carton UOM.
	"""
	missing = {
		_("no Brand"): {line.item_code for line in lines if not line.brand},
		_("no SKU"): {line.item_code for line in lines if not line.sku},
		no_carton_label or _("no Carton UOM (shown in stock UOM)"): {
			line.item_code for line in lines if line.unconverted_qty
		},
	}
	notes = [
		_("{0} {1} {2}: {3}").format(
			len(items), plural(len(items), "item has", "items have"), label, ", ".join(sorted(items))
		)
		for label, items in missing.items()
		if items
	]
	return "; ".join(notes)


# ============================================================
# BRAND / SKU LAYOUT
# ============================================================


def get_brand_sku_layout(lines, filters, descending_skus=False):
	"""Brands and SKUs to show, in Brand / SKU Sort Order (blank Sort Order, then (No Brand) /
	(No SKU) last).

	Brands: the ticked ones, else those that sold. SKUs: the ticked ones, else those that sold.
	descending_skus: SKUs from the highest Sort Order down within each Item Group (14# to 6#,
	then Wire 14 No to Wire 10 No); the groups keep their order.
	Sets line.brand_key / line.sku_key (NO_BRAND / NO_SKU when missing). Only lines with cartons
	(a Carton UOM) count as sold.

	Returns brands, skus (names), brand_info ({name: brand with short_name}), brand_labels
	({name: short name, else name}) and sold_pairs ({(brand_key, sku_key)}).
	"""
	brand_info = {d.name: d for d in get_ordered_brands()}
	brand_order = {name: idx for idx, name in enumerate(brand_info)}
	sku_order = get_sku_order(descending_skus)

	def ordered(names, order, missing_label):
		return sorted(names, key=lambda n: (n == missing_label, order.get(n, len(order)), n.lower()))

	for line in lines:
		line.brand_key = line.brand or NO_BRAND
		line.sku_key = line.sku or NO_SKU

	sold_pairs = {(line.brand_key, line.sku_key) for line in lines if not line.unconverted_qty}
	brands = ordered(
		set(filters.brand) if filters.brand else {brand for brand, _sku in sold_pairs}, brand_order, NO_BRAND
	)
	skus = ordered(
		set(filters.sku) if filters.sku else {sku for _brand, sku in sold_pairs}, sku_order, NO_SKU
	)

	return frappe._dict(
		brands=brands,
		skus=skus,
		brand_info=brand_info,
		brand_labels={
			brand: (brand_info.get(brand) or frappe._dict()).short_name or brand for brand in brands
		},
		sold_pairs=sold_pairs,
	)


def get_sku_order(descending=False):
	"""{SKU: position}: Sort Order, or (descending) highest first within each Item Group."""
	skus = get_ordered_skus()
	if descending:
		group_rank = {}
		for d in skus:
			group_rank.setdefault(d.item_group or "", len(group_rank))
		skus = [
			d
			for _rank, block in sorted(
				(rank, [d for d in skus if (d.item_group or "") == group])
				for group, rank in group_rank.items()
			)
			for d in reversed(block)
		]
	return {d.name: idx for idx, d in enumerate(skus)}


# ============================================================
# CUSTOMER DETAILS
# ============================================================


def set_customer_details(rows):
	"""rows: dicts with customer and officers (set of sales persons from the invoices).

	Sets ac_code (Customer "A/C Code", else the customer ID) and sales_person (the officers,
	else the customer's own Sales Team when its invoices had none).
	"""
	if not rows:
		return

	customers = list({row.customer for row in rows})
	codes = dict(
		frappe.get_all(
			"Customer", filters={"name": ["in", customers]}, fields=["name", "custom_ac_code"], as_list=True
		)
	)
	teams = get_teams("Customer", {row.customer for row in rows if not row.officers})

	for row in rows:
		row.ac_code = (codes.get(row.customer) or "").strip() or row.customer
		if not row.officers:
			row.officers = {sp for sp, _f in get_shares(teams.get(row.customer, [])) if sp != UNASSIGNED}
		row.sales_person = ", ".join(sorted(row.officers, key=str.lower))


def get_primary_contact_names(customers):
	"""{customer: full name of its Primary Contact} (customers without one are left out)."""
	if not customers:
		return {}
	contacts = frappe.db.sql(
		"""
		select cust.name, ct.full_name, ct.first_name, ct.middle_name, ct.last_name
		from `tabCustomer` cust
		inner join `tabContact` ct on ct.name = cust.customer_primary_contact
		where cust.name in %(customers)s
		""",
		{"customers": list(customers)},
		as_dict=True,
	)
	names = {}
	for d in contacts:
		name = (d.full_name or "").strip() or " ".join(
			p.strip() for p in (d.first_name, d.middle_name, d.last_name) if p and p.strip()
		)
		if name:
			names[d.name] = name
	return names


# ============================================================
# FILTER OPTIONS
# ============================================================


@frappe.whitelist()
def get_filter_options(doctype, txt="", company=None, item_group=None, **kwargs):
	txt = (txt or "").strip()

	if doctype == "City":
		return get_address_cities(txt, 50)

	if doctype == "SKU":
		return get_sku_options(txt, item_group)

	if doctype == "Brand":
		return [{"value": d.name, "label": d.short_name or ""} for d in get_ordered_brands(txt)]

	if doctype == "Area":
		return frappe.get_all(
			doctype, filters={"name": ["like", f"%{txt}%"]}, pluck="name", order_by="name asc", limit=50
		)

	if doctype == "Item Group":
		return frappe.get_all(
			"Item Group", filters={"name": ["like", f"%{txt}%"]}, pluck="name", order_by="lft asc", limit=50
		)

	return get_recovery_filter_options(doctype, txt, company=company, **kwargs)


def get_address_cities(txt, limit):
	"""Cities of the customer addresses the user may read (there is no City master:
	Address.city is free text), trimmed, one entry per spelling regardless of case."""
	rows = frappe.get_list(
		"Address",
		filters=[
			["Dynamic Link", "link_doctype", "=", "Customer"],
			["Address", "disabled", "=", 0],
			["Address", "city", "like", f"%{txt}%"],
		],
		fields=["city"],
		distinct=True,
		limit_page_length=0,
	)
	cities = {}
	for row in rows:
		city = (row.city or "").strip()
		if city:
			cities.setdefault(city.lower(), city)
	return sorted(cities.values(), key=str.lower)[: cint(limit)]


def get_sku_options(txt, item_group=None):
	"""SKUs labelled with their Item Group, in SKU order; typing "Wire" finds the wire SKUs.

	With item_group (one or several, e.g. the report's Item Group filter), only SKUs of those
	groups (or their sub-groups) and SKUs without a group.
	"""
	selected = get_list(item_group)
	groups = descendants_of("Item Group", selected) if selected else None
	txt = txt.lower()
	return [
		{"value": d.name, "label": d.item_group or ""}
		for d in get_ordered_skus()
		if (txt in d.name.lower() or txt in (d.item_group or "").lower())
		and (groups is None or not d.item_group or d.item_group in groups)
	][:50]


def get_ordered_skus():
	"""All SKUs by Sort Order (blank last), then name."""
	skus = frappe.get_all("SKU", fields=["name", "item_group", "sort_order"])
	return sorted(skus, key=lambda d: (not cint(d.sort_order), cint(d.sort_order), d.name.lower()))


def get_ordered_brands(txt=""):
	"""Brands by Sort Order (blank last), then name, with their short names."""
	has_fields = frappe.get_meta("Brand").has_field("custom_sort_order")
	fields = ["name"] + (
		["custom_short_name as short_name", "custom_sort_order as sort_order"] if has_fields else []
	)
	brands = frappe.get_all("Brand", filters={"name": ["like", f"%{txt}%"]}, fields=fields)
	return sorted(brands, key=lambda d: (not cint(d.sort_order), cint(d.sort_order), d.name.lower()))


# ============================================================
# CONTINUOUS MONTH RANGE (Customer Sales Comparison, Interior Sindh City Wise Sales, Year Wise
# Sale Summary, Sales Person Target Achievement)
#
# From Month + From Year to To Month + To Year as ONE range: Jul 2025 - Jul 2026 = 13 months,
# Jan-25 and Jan-26 separate. (get_period above is the season model of the other reports.)
# ============================================================

# Multi-select filters of the sales comparison reports. "territory" is the Region filter (the
# customer's Territory, sub-territories included), "item_group" the Sub-Category filter (Item
# Group, sub-groups included), "city" the city of the customer's primary address, "area" the Area
# of that address (get_invoice_lines -> matches_geography).
SALES_FILTERS = ("customer", "territory", "city", "area", "sales_person", "brand", "sku", "item_group")


def validate_range_filters(filters, multi_filters=SALES_FILTERS):
	"""Company (mandatory, existing, allowed), the multi-select lists and the continuous range.

	Returns the months of the range (see get_month_range).
	"""
	check_company(filters.get("company"))
	for fieldname in multi_filters:
		filters[fieldname] = get_list(filters.get(fieldname))
	return get_month_range(filters)


def check_company(company):
	"""Company is mandatory, must exist and be allowed by the user's Company User Permissions."""
	if not company:
		frappe.throw(_("{0} is mandatory").format(_("Company")))
	if not frappe.db.exists("Company", company):
		frappe.throw(_("Company {0} does not exist").format(frappe.bold(company)))

	from frappe.permissions import get_user_permissions

	allowed = get_user_permissions(frappe.session.user).get("Company")
	if allowed and company not in {d.get("doc") for d in allowed}:
		frappe.throw(
			_("You are not permitted to view reports of Company {0}").format(frappe.bold(company)),
			frappe.PermissionError,
		)


def get_month_range(filters):
	"""The continuous range's months: [{year, month, key (year, month), fieldname, label "Jan-25",
	full_label "January 2025"}].

	Sets filters.from_date / to_date to the first and last day of the range (whole months).
	"""
	start = (get_year(filters, "from_year"), get_month(filters, "from_month"))
	end = (get_year(filters, "to_year"), get_month(filters, "to_month"))
	if start > end:
		frappe.throw(
			_("{0} cannot be before {1}").format(
				f"{calendar.month_name[end[1]]} {end[0]}", f"{calendar.month_name[start[1]]} {start[0]}"
			),
			title=_("Invalid Period"),
		)

	months = []
	year, month = start
	while (year, month) <= end:
		months.append(
			frappe._dict(
				year=year,
				month=month,
				key=(year, month),
				fieldname=f"m_{year}_{month:02d}",
				label=f"{calendar.month_abbr[month]}-{str(year)[2:]}",
				full_label=f"{calendar.month_name[month]} {year}",
			)
		)
		year, month = (year + 1, 1) if month == 12 else (year, month + 1)
		if len(months) > MAX_YEARS * 12:
			frappe.throw(_("Select at most {0} years").format(MAX_YEARS))

	filters.from_date = getdate(f"{start[0]}-{start[1]:02d}-01")
	filters.to_date = get_last_day(f"{end[0]}-{end[1]:02d}-01")
	return months


def range_label(months):
	""""JAN TO JUL 2026", "JUL 2025 TO JUL 2026", "MAR 2026"."""
	first, last = months[0], months[-1]
	if first.key == last.key:
		return f"{calendar.month_abbr[first.month]} {first.year}".upper()
	if first.year == last.year:
		return f"{calendar.month_abbr[first.month]} TO {calendar.month_abbr[last.month]} {last.year}".upper()
	return f"{calendar.month_abbr[first.month]} {first.year} TO {calendar.month_abbr[last.month]} {last.year}".upper()


def month_key(line):
	posted = getdate(line.posting_date)
	return (posted.year, posted.month)


def selection_label(values, all_label, limit=3):
	"""Heading text for a multi-select filter: "ALL REGIONS", "SOUTH PUNJAB", "A, B +2 MORE"."""
	if not values:
		return all_label
	shown = ", ".join(values[:limit])
	return shown if len(values) <= limit else _("{0} +{1} more").format(shown, len(values) - limit)


# ============================================================
# SALES FILTER OPTIONS (dependent, with "all" for Select All)
# ============================================================

OPTION_LIMIT, ALL_LIMIT = 50, 5000
SALES_OPTION_DOCTYPES = ("Customer", "Territory", "City", "Area", "Sales Person", "Brand", "SKU", "Item Group")


@frappe.whitelist()
def get_sales_filter_options(
	doctype,
	txt="",
	all=0,
	territory=None,
	city=None,
	brand=None,
	item_group=None,
	description=0,
	**kwargs,
):
	"""Options of the sales reports' filters, narrowed by their parent filters:
	Region -> City -> Customer / Area, Brand / Sub-Category (Item Group) -> SKU.

	With the user's permissions: only records the user may read (get_list), so a user without
	read access to a master gets no options for it. all=1: every option (Select All,
	and the check that drops child selections no longer valid after a parent changed).
	description=1: for single-select (Autocomplete) filters, which show an option's label and
	description but not its value: {value, label: value, description: label}.
	"""
	options = get_sales_filter_option_list(doctype, txt, all, territory, city, brand, item_group)
	if not cint(description):
		return options
	return [
		{"value": o["value"], "label": o["value"], "description": o.get("label") or ""}
		if isinstance(o, dict)
		else o
		for o in options
	]


def get_sales_filter_option_list(doctype, txt, all, territory, city, brand, item_group):
	"""Options with the user's permissions: only records of masters the user may read (role
	permissions and User Permissions, via frappe.get_list), and only cities of addresses the
	user may read. A user without read access to a master gets no options for it."""
	if doctype not in SALES_OPTION_DOCTYPES:
		frappe.throw(_("Not allowed"), frappe.PermissionError)

	txt = (txt or "").strip()
	limit = ALL_LIMIT if cint(all) else OPTION_LIMIT
	territories = descendants_of("Territory", get_list(territory)) if get_list(territory) else None
	cities = {c.strip().lower() for c in get_list(city)} or None

	if doctype in ("Territory", "Sales Person", "Item Group"):
		conditions = {"name": ["like", f"%{txt}%"]}
		if doctype == "Sales Person":
			conditions["enabled"] = 1
		return frappe.get_list(
			doctype, filters=conditions, order_by="lft asc", pluck="name", limit_page_length=limit
		)

	if doctype == "Brand":
		txt = txt.lower()
		brands = [
			d
			for d in get_ordered_brands()
			if txt in d.name.lower() or txt in (d.get("short_name") or "").lower()
		]
		allowed = set(permitted("Brand", [d.name for d in brands]))
		options = [{"value": d.name, "label": d.get("short_name") or ""} for d in brands if d.name in allowed]
		return options[:limit]

	if doctype == "SKU":
		return get_dependent_sku_options(txt, get_list(brand), get_list(item_group), limit)

	if doctype == "City":
		return get_dependent_cities(txt, territories, limit)

	if doctype == "Area":
		return get_dependent_areas(txt, territories, cities, limit)

	return get_dependent_customers(txt, territories, cities, limit)


def permitted(doctype, names):
	"""Those of `names` the user may read (frappe.get_list: role permissions and User
	Permissions), in the given order."""
	names = list(dict.fromkeys(n for n in names if n))
	if not names:
		return []
	allowed = set(
		frappe.get_list(doctype, filters={"name": ["in", names]}, pluck="name", limit_page_length=0)
	)
	return [n for n in names if n in allowed]


def get_customer_cities(customers=None, territories=None):
	"""{customer: city} of the customers' primary (or first) addresses, as the reports use."""
	conditions = {"disabled": 0}
	if customers is not None:
		conditions["name"] = ["in", list(customers) or [""]]
	if territories is not None:
		conditions["territory"] = ["in", territories or [""]]
	rows = frappe.get_all(
		"Customer", filters=conditions, fields=["name as customer", "territory", "customer_primary_address"]
	)
	if not rows:
		return {}
	set_customer_geography(rows)
	return {row.customer: row.city for row in rows}


def get_option_geography(territories=None):
	"""Customers the user may read (optionally of these Territories) with the region, city and
	area of their primary (or first) address, as the reports place sales."""
	conditions = {"disabled": 0}
	if territories is not None:
		conditions["territory"] = ["in", territories or [""]]
	rows = frappe.get_list(
		"Customer",
		filters=conditions,
		fields=["name as customer", "territory", "customer_primary_address"],
		limit_page_length=0,
	)
	if rows:
		set_customer_geography(rows)
	return rows


def get_dependent_cities(txt, territories, limit):
	if territories is None:
		# Every city of the customer addresses the user may read, up to `limit` (all=1 must see
		# them all: Select All, pruning child filters).
		return get_address_cities(txt, limit)
	cities = sorted(
		{row.city for row in get_option_geography(territories) if row.city != NOT_AVAILABLE},
		key=str.lower,
	)
	return [city for city in cities if txt.lower() in city.lower()][:limit]


def get_dependent_areas(txt, territories, cities, limit):
	"""Area records the user may read, searchable by name, city and province (the Area search
	fields), labelled "city, province".

	With a Region and / or City: an Area is valid when a customer there has it on the primary
	address (as the reports place sales) or when the Area record itself is in one of those
	cities (Area.city), so an Area of the city without customers yet is not left out. City
	without Region: that city; Region without City: the cities of the Region's customers."""
	areas = frappe.get_list(
		"Area", fields=["name", "city", "province"], order_by="name asc", limit_page_length=0
	)
	if territories is not None or cities is not None:
		rows = get_option_geography(territories)
		if cities is not None:
			rows = [row for row in rows if row.city.strip().lower() in cities]
		used = {row.area for row in rows if row.area != NOT_AVAILABLE}
		in_cities = cities if cities is not None else {row.city.strip().lower() for row in rows}
		areas = [a for a in areas if a.name in used or (a.city or "").strip().lower() in in_cities]

	txt = txt.lower()
	areas = [
		a
		for a in areas
		if txt in a.name.lower() or txt in (a.city or "").lower() or txt in (a.province or "").lower()
	]
	return [
		{"value": a.name, "label": ", ".join(part for part in (a.city, a.province) if part)}
		for a in areas
	][:limit]


def get_dependent_customers(txt, territories, cities, limit):
	"""Customers the user may read, searchable by ID, name and A/C Code."""
	conditions = {"disabled": 0}
	if territories is not None:
		conditions["territory"] = ["in", territories or [""]]
	if cities is not None:
		in_city = [
			row.customer
			for row in get_option_geography(territories)
			if row.city.strip().lower() in cities
		]
		conditions["name"] = ["in", in_city or [""]]

	customers = frappe.get_list(
		"Customer",
		filters=conditions,
		or_filters={
			"name": ["like", f"%{txt}%"],
			"customer_name": ["like", f"%{txt}%"],
			"custom_ac_code": ["like", f"%{txt}%"],
		}
		if txt
		else None,
		fields=["name", "customer_name", "custom_ac_code"],
		order_by="customer_name asc",
		limit_page_length=limit,
	)
	return [{"value": c.name, "label": link_description(c)} for c in customers]


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def get_customer_link_options(doctype, txt, searchfield, start, page_len, filters):
	"""Search query of the Sales Report's Customer (A/c. Code) Link filter. The standard Customer
	search does not look at the A/C Code; this one searches the ID, name and A/C Code, only
	customers of the selected Region (sub-regions included, as the report filters them), with the
	user's Customer permissions (frappe.get_list) like the standard search."""
	conditions = {"disabled": 0}
	territory = (filters or {}).get("territory")
	if territory:
		conditions["territory"] = ["in", descendants_of("Territory", [territory])]
	txt = (txt or "").strip()
	customers = frappe.get_list(
		"Customer",
		filters=conditions,
		or_filters={
			"name": ["like", f"%{txt}%"],
			"customer_name": ["like", f"%{txt}%"],
			"custom_ac_code": ["like", f"%{txt}%"],
		}
		if txt
		else None,
		fields=["name", "customer_name", "custom_ac_code"],
		order_by="customer_name asc",
		limit_start=start,
		limit_page_length=page_len,
	)
	return [(c.name, link_description(c)) for c in customers]


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def get_link_filter_options(doctype, txt, searchfield, start, page_len, filters, as_dict=False):
	"""Search query of the reports' master filters: the Link filters (sales_filters_common.js
	pc_sf_link; Frappe also validates the chosen value through it) and the Advanced Search
	dialog of the multi-select filters (pc_sf_multi). Customer, Region, Area, Sales Person,
	Brand, SKU, Item Group and the Recovery reports' Debtors A/c.

	The same options as the dropdowns (get_sales_filter_options), with the user's permissions,
	narrowed by the parent filters in `filters` (territory, city, brand, item_group: a value or
	a JSON list; Account: company)."""
	filters = frappe._dict(filters or {})
	if doctype == "Account":
		options = get_receivable_accounts(txt, filters.company)
	else:
		options = get_sales_filter_option_list(
			doctype, txt, 1, filters.territory, filters.city, filters.brand, filters.item_group
		)
	rows = [(o, "") if isinstance(o, str) else (o["value"], o.get("label") or "") for o in options]
	rows = rows[start : start + page_len]
	if as_dict:
		return [frappe._dict(name=name, description=label) for name, label in rows]
	return rows


def get_receivable_accounts(txt, company=None):
	"""Receivable accounts and the groups above them (the report includes sub-accounts) that the
	user may read, of the company when given."""
	conditions = {"disabled": 0}
	if company:
		conditions["company"] = company
	accounts = frappe.get_list(
		"Account", filters=conditions, fields=["name", "lft", "rgt", "account_type"], limit_page_length=0
	)
	receivable = [a for a in accounts if a.account_type == "Receivable"]
	txt = (txt or "").lower()
	return [
		a.name
		for a in sorted(accounts, key=lambda a: a.lft)
		if txt in a.name.lower() and any(a.lft <= r.lft and r.rgt <= a.rgt for r in receivable)
	][:OPTION_LIMIT]


def link_description(customer):
	"""Shown under the customer in the Link dropdown: "A/C Code · name" (name only when not the ID)."""
	code = (customer.custom_ac_code or "").strip()
	name = customer.customer_name if customer.customer_name != customer.name else ""
	return " · ".join(part for part in (code, name) if part)


def get_dependent_sku_options(txt, brands, item_groups, limit):
	"""SKUs (labelled with their Item Group), only those of items of the selected Brands /
	Sub-Categories when they are set."""
	allowed = None
	if brands or item_groups:
		conditions = {"disabled": 0, "custom_sku": ["is", "set"]}
		if brands:
			conditions["brand"] = ["in", brands]
		if item_groups:
			conditions["item_group"] = ["in", descendants_of("Item Group", item_groups)]
		allowed = set(frappe.get_list("Item", filters=conditions, pluck="custom_sku", distinct=True))

	txt = txt.lower()
	skus = [
		d
		for d in get_ordered_skus()
		if (txt in d.name.lower() or txt in (d.item_group or "").lower())
		and (allowed is None or d.name in allowed)
	]
	readable = set(permitted("SKU", [d.name for d in skus]))
	return [{"value": d.name, "label": d.item_group or ""} for d in skus if d.name in readable][:limit]


# ============================================================
# REPORT DEFAULTS (Sales Report Settings)
# ============================================================


@frappe.whitelist()
def get_report_defaults():
	"""Configured filter defaults for the sales reports, validated: {company, brand, territory,
	sales_person, item_group}. Records that no longer exist, disabled Sales Persons and Brands
	are left out; nothing configured means "all" (empty lists)."""
	defaults = frappe._dict(
		company=frappe.defaults.get_user_default("Company") or frappe.defaults.get_global_default("company"),
		brand=[],
		territory=[],
		sales_person=[],
		item_group=[],
	)
	if defaults.company and not frappe.db.exists("Company", defaults.company):
		defaults.company = None

	if not frappe.db.exists("DocType", "Sales Report Settings"):
		return defaults

	from pc_production.pc_production.doctype.sales_report_settings.sales_report_settings import (
		FILTER_DOCTYPES,
		get_valid_defaults,
	)

	settings = frappe.get_cached_doc("Sales Report Settings")
	if settings.default_company and frappe.db.exists("Company", settings.default_company):
		defaults.company = settings.default_company
	for doctype, values in get_valid_defaults(settings).items():
		defaults[FILTER_DOCTYPES[doctype]] = values
	return defaults
