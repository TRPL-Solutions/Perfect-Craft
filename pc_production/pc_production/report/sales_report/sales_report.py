# Copyright (c) 2026, TRPL Solutions and contributors
# For license information, please see license.txt

from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import flt, getdate

UNASSIGNED = "Unassigned"
NOT_AVAILABLE = "N/A"
# Internal sales basis (not offered in this report's filter), used by Sales Vs Recovery Report.
GRAND_TOTAL_BASIS = "Grand Total"


def execute(filters=None):
	filters = frappe._dict(filters or {})
	validate_filters(filters)

	currency = frappe.get_cached_value("Company", filters.company, "default_currency")
	items = get_invoice_items(filters)

	if filters.report_type == "Detail":
		return get_detail_columns(currency), get_detail_data(items, filters, currency)

	return get_summary_columns(currency), get_summary_data(items, filters, currency)


def validate_filters(filters):
	for fieldname, label in (("company", "Company"), ("from_date", "Date From"), ("to_date", "Date To")):
		if not filters.get(fieldname):
			frappe.throw(_("{0} is mandatory").format(_(label)))

	if getdate(filters.from_date) > getdate(filters.to_date):
		frappe.throw(_("Date From cannot be after Date To"))

	filters.report_type = filters.report_type or "Summary"
	filters.sort_by = filters.sort_by or "Name"
	filters.sort_order = filters.sort_order or "Ascending"
	filters.sales_basis = filters.sales_basis or "Net Sales"
	# The desk drops falsy filter values, so the UI sends "Yes"/"No"; 0 is accepted for API callers.
	filters.include_returns = 0 if filters.get("include_returns") in ("No", 0, "0", False) else 1
	# Brand: a multi-select (list, or JSON / a plain string from the API); empty = every brand.
	filters.brand = get_brand_list(filters.get("brand"))


def get_brand_list(value):
	if not value:
		return []
	if isinstance(value, str):
		value = frappe.parse_json(value) if value.lstrip().startswith("[") else [value]
	return [v for v in value if v]


# ============================================================
# DATA COLLECTION
# ============================================================


def get_invoice_items(filters):
	"""One row per submitted invoice item, carrying its salesperson shares.

	`shares` is a list of (sales_person, factor) where the factors of an
	unfiltered row always add up to 1, so summary and detail reconcile.
	"""
	conditions = ["si.docstatus = 1", "si.company = %(company)s", "si.posting_date between %(from_date)s and %(to_date)s"]
	values = {"company": filters.company, "from_date": filters.from_date, "to_date": filters.to_date}

	if not filters.include_returns:
		conditions.append("si.is_return = 0")

	if filters.control_account:
		values["accounts"] = get_descendants("Account", filters.control_account)
		conditions.append("si.debit_to in %(accounts)s")

	if filters.customer:
		values["customer"] = filters.customer
		conditions.append("si.customer = %(customer)s")

	if filters.territory:
		values["territories"] = get_descendants("Territory", filters.territory)
		conditions.append("cust.territory in %(territories)s")

	if filters.get("brand"):
		values["brands"] = filters.brand
		conditions.append("item.brand in %(brands)s")

	if filters.sales_basis == GRAND_TOTAL_BASIS:
		# Invoice grand total (with taxes) spread over its lines by net amount; equal
		# shares when the net total is zero.
		amount_field = """case when si.base_net_total <> 0
			then sii.base_net_amount * si.base_grand_total / si.base_net_total
			else si.base_grand_total / (
				select count(*) from `tabSales Invoice Item` x
				where x.parent = si.name and x.parenttype = 'Sales Invoice')
			end"""
		rate_field = "sii.base_net_rate"
	elif filters.sales_basis == "Gross Sales":
		amount_field, rate_field = "sii.base_amount", "sii.base_rate"
	else:
		amount_field, rate_field = "sii.base_net_amount", "sii.base_net_rate"

	items = frappe.db.sql(
		f"""
		select
			si.name as invoice, si.posting_date, si.posting_time, si.customer,
			coalesce(nullif(cust.customer_name, ''), si.customer_name, si.customer) as customer_name,
			cust.territory, cust.customer_primary_address,
			sii.idx, sii.item_code, sii.item_name, sii.qty, sii.stock_qty,
			nullif(item.brand, '') as brand, nullif(item.custom_sku, '') as sku,
			{rate_field} as rate, {amount_field} as amount
		from `tabSales Invoice` si
		inner join `tabSales Invoice Item` sii on sii.parent = si.name and sii.parenttype = 'Sales Invoice'
		left join `tabItem` item on item.name = sii.item_code
		left join `tabCustomer` cust on cust.name = si.customer
		where {" and ".join(conditions)}
		order by si.posting_date, si.posting_time, si.name, sii.idx
		""",
		values,
		as_dict=True,
	)

	if not items:
		return []

	set_customer_geography(items)
	items = [row for row in items if matches_geography(row, filters)]
	set_sales_person_shares(items, filters)

	return [row for row in items if row.shares]


def get_descendants(doctype, name):
	lft, rgt = frappe.db.get_value(doctype, name, ["lft", "rgt"]) or (None, None)
	if lft is None:
		return [name]

	return frappe.get_all(doctype, filters={"lft": [">=", lft], "rgt": ["<=", rgt]}, pluck="name")


def set_customer_geography(items):
	customers = {row.customer for row in items}
	address_map = get_customer_address_map(customers, items)
	has_area = frappe.get_meta("Address").has_field("custom_area")

	fields = ["name", "city"] + (["custom_area"] if has_area else [])
	addresses = {
		d.name: d
		for d in frappe.get_all(
			"Address", filters={"name": ["in", list(set(address_map.values()))]}, fields=fields
		)
	} if address_map else {}

	for row in items:
		address = addresses.get(address_map.get(row.customer)) or {}
		row.region = row.territory or NOT_AVAILABLE
		row.city = (address.get("city") or "").strip() or NOT_AVAILABLE
		row.area = (address.get("custom_area") or "").strip() or NOT_AVAILABLE


def get_customer_address_map(customers, items):
	"""Customer primary address, falling back to a linked primary/any address."""
	address_map = {row.customer: row.customer_primary_address for row in items if row.customer_primary_address}

	missing = [c for c in customers if c not in address_map]
	if missing:
		linked = frappe.db.sql(
			"""
			select dl.link_name, addr.name
			from `tabDynamic Link` dl
			inner join `tabAddress` addr on addr.name = dl.parent
			where dl.parenttype = 'Address' and dl.link_doctype = 'Customer'
				and dl.link_name in %(customers)s and addr.disabled = 0
			order by addr.is_primary_address desc, addr.creation
			""",
			{"customers": missing},
		)
		for customer, address in linked:
			address_map.setdefault(customer, address)

	return address_map


def matches_geography(row, filters):
	if filters.city and row.city.lower() != filters.city.strip().lower():
		return False

	if filters.area and row.area.lower() != filters.area.strip().lower():
		return False

	return True


def set_sales_person_shares(items, filters):
	invoices = list({row.invoice for row in items})
	team_map = defaultdict(list)

	for d in frappe.get_all(
		"Sales Team",
		filters={"parenttype": "Sales Invoice", "parent": ["in", invoices]},
		fields=["parent", "sales_person", "allocated_percentage"],
		order_by="idx asc",
	):
		team_map[d.parent].append((d.sales_person, flt(d.allocated_percentage)))

	allowed = set(get_descendants("Sales Person", filters.sales_person)) if filters.sales_person else None
	share_cache = {}

	for row in items:
		if row.invoice not in share_cache:
			shares = get_shares(team_map.get(row.invoice, []))
			if allowed is not None:
				shares = [(sp, factor) for sp, factor in shares if sp in allowed]
			share_cache[row.invoice] = shares

		row.shares = share_cache[row.invoice]


def get_shares(team):
	team = [(sp, pct) for sp, pct in team if pct > 0]
	total = sum(pct for _sp, pct in team)

	if total > 100:
		# Corrupt allocations: scale down so the invoice is never counted twice.
		team = [(sp, pct * 100 / total) for sp, pct in team]
		total = 100

	shares = [(sp, pct / 100) for sp, pct in team]
	if 100 - total > 0.0001:
		shares.append((UNASSIGNED, (100 - total) / 100))

	return shares


# ============================================================
# DETAIL REPORT
# ============================================================


def get_detail_columns(currency):
	return [
		{"label": _("Inv. Date"), "fieldname": "posting_date", "fieldtype": "Date", "width": 100},
		{"label": _("Inv. No."), "fieldname": "invoice", "fieldtype": "Link", "options": "Sales Invoice", "width": 160},
		{"label": _("Customer Name"), "fieldname": "customer_name", "fieldtype": "Data", "width": 240},
		{"label": _("Sales Man"), "fieldname": "sales_person", "fieldtype": "Data", "width": 140},
		{"label": _("Region"), "fieldname": "region", "fieldtype": "Data", "width": 130},
		{"label": _("City Name"), "fieldname": "city", "fieldtype": "Data", "width": 120},
		{"label": _("Item Description"), "fieldname": "item_name", "fieldtype": "Data", "width": 250},
		{"label": _("Qty"), "fieldname": "qty", "fieldtype": "Float", "precision": 2, "width": 90},
		{"label": _("Price"), "fieldname": "rate", "fieldtype": "Currency", "options": "currency", "width": 110},
		{"label": _("Amount"), "fieldname": "amount", "fieldtype": "Currency", "options": "currency", "width": 130},
	]


def get_detail_data(items, filters, currency):
	invoices = {}
	for row in items:
		factor = sum(f for _sp, f in row.shares)
		row.qty = flt(row.qty) * factor
		row.amount = flt(row.amount) * factor

		invoice = invoices.setdefault(row.invoice, frappe._dict(rows=[], qty=0, amount=0, first=row))
		invoice.rows.append(row)
		invoice.qty += row.qty
		invoice.amount += row.amount

	ordered = sort_records(
		list(invoices.values()),
		filters,
		name_key=lambda inv: (inv.first.customer_name or "").lower(),
		amount_key=lambda inv: inv.amount,
		date_key=lambda inv: (inv.first.posting_date, str(inv.first.posting_time), inv.first.invoice),
	)

	data, total_qty, total_amount = [], 0, 0
	for invoice in ordered:
		first = invoice.first
		for i, row in enumerate(invoice.rows):
			line = {
				"row_type": "item",
				"invoice_ref": row.invoice,
				"item_code": row.item_code,
				"item_name": row.item_name,
				"qty": row.qty,
				"rate": row.rate,
				"amount": row.amount,
				"currency": currency,
			}
			if i == 0:
				line.update(
					{
						"posting_date": first.posting_date,
						"invoice": first.invoice,
						"customer": first.customer,
						"customer_name": first.customer_name,
						"sales_person": format_sales_persons(first.shares),
						"region": first.region,
						"city": first.city,
						"area": first.area,
					}
				)
			data.append(line)

		data.append(
			{
				"row_type": "invoice_total",
				"invoice_ref": invoice.first.invoice,
				"item_name": _("Invoice Total:"),
				"qty": invoice.qty,
				"amount": invoice.amount,
				"currency": currency,
				"bold": 1,
			}
		)
		total_qty += invoice.qty
		total_amount += invoice.amount

	if data:
		data.append(
			{
				"row_type": "grand_total",
				"item_name": _("Grand Total:"),
				"qty": total_qty,
				"amount": total_amount,
				"currency": currency,
				"bold": 1,
			}
		)

	return data


def format_sales_persons(shares):
	if len(shares) == 1:
		return shares[0][0]

	return ", ".join(f"{sp} ({flt(factor * 100, 2):g}%)" for sp, factor in shares)


# ============================================================
# SUMMARY REPORT
# ============================================================


def get_summary_columns(currency):
	return [
		{"label": _("S. #"), "fieldname": "sno", "fieldtype": "Data", "width": 60},
		{"label": _("A/c. Title"), "fieldname": "customer_name", "fieldtype": "Data", "width": 280},
		{"label": _("Region"), "fieldname": "region", "fieldtype": "Data", "width": 140},
		{"label": _("City"), "fieldname": "city", "fieldtype": "Data", "width": 130},
		{"label": _("Area"), "fieldname": "area", "fieldtype": "Data", "width": 130},
		{"label": _("Total Quantity"), "fieldname": "qty", "fieldtype": "Float", "precision": 2, "width": 120},
		{
			"label": _("Total Sales Amount"),
			"fieldname": "amount",
			"fieldtype": "Currency",
			"options": "currency",
			"width": 150,
		},
		{"label": _("%age of Sales"), "fieldname": "percentage", "fieldtype": "Percent", "width": 110},
	]


def get_summary_data(items, filters, currency):
	groups = {}
	for row in items:
		for sales_person, factor in row.shares:
			group = groups.setdefault(sales_person, frappe._dict(name=sales_person, customers={}, qty=0, amount=0))
			customer = group.customers.setdefault(
				row.customer,
				frappe._dict(
					customer=row.customer,
					customer_name=row.customer_name,
					region=row.region,
					city=row.city,
					area=row.area,
					first_date=row.posting_date,
					qty=0,
					amount=0,
				),
			)
			qty, amount = flt(row.qty) * factor, flt(row.amount) * factor
			customer.qty += qty
			customer.amount += amount
			group.qty += qty
			group.amount += amount

	grand_qty = sum(g.qty for g in groups.values())
	grand_amount = sum(g.amount for g in groups.values())

	def percentage(amount):
		return flt(amount * 100 / grand_amount, 2) if grand_amount else 0

	assigned = [g for name, g in groups.items() if name != UNASSIGNED]
	ordered_groups = sort_records(
		assigned,
		filters,
		name_key=lambda g: g.name.lower(),
		amount_key=lambda g: g.amount,
		date_key=lambda g: g.name.lower(),
	)
	if UNASSIGNED in groups:
		ordered_groups.append(groups[UNASSIGNED])

	data, sno = [], 0
	for group in ordered_groups:
		data.append({"row_type": "sales_person", "sales_person": group.name, "customer_name": group.name, "bold": 1})

		customers = sort_records(
			list(group.customers.values()),
			filters,
			name_key=lambda c: (c.customer_name or "").lower(),
			amount_key=lambda c: c.amount,
			date_key=lambda c: (c.first_date, (c.customer_name or "").lower()),
		)
		for customer in customers:
			sno += 1
			data.append(
				{
					"row_type": "customer",
					"sno": str(sno),
					"sales_person": group.name,
					"customer": customer.customer,
					"customer_name": customer.customer_name,
					"region": customer.region,
					"city": customer.city,
					"area": customer.area,
					"qty": customer.qty,
					"amount": customer.amount,
					"percentage": percentage(customer.amount),
					"currency": currency,
				}
			)

		data.append(
			{
				"row_type": "sales_person_total",
				"sales_person": group.name,
				"customer_name": _("{0} Total:").format(group.name),
				"qty": group.qty,
				"amount": group.amount,
				"percentage": percentage(group.amount),
				"currency": currency,
				"bold": 1,
			}
		)

	if data:
		data.append(
			{
				"row_type": "grand_total",
				"customer_name": _("Grand Total:"),
				"qty": grand_qty,
				"amount": grand_amount,
				"percentage": 100 if grand_amount else 0,
				"currency": currency,
				"bold": 1,
			}
		)

	return data


def sort_records(records, filters, name_key, amount_key, date_key):
	key = {"Amount": amount_key, "Date": date_key}.get(filters.sort_by, name_key)

	# Pre-sort by name so ties keep name order in either direction (sorted is stable).
	records = sorted(records, key=name_key)
	return sorted(records, key=key, reverse=filters.sort_order == "Descending")


# ============================================================
# PRINT: DAILY SALES SHEET (Detail print, sales_report.html)
# ============================================================

NO_BRAND = "(No Brand)"
NO_SKU = "(No Size)"


@frappe.whitelist()
def get_print_sheet(filters):
	"""Everything the Detail print needs, fetched by the print preview when it opens (config.load
	in sales_report.js), so the PDF never depends on what the report rows happen to carry.

	The invoices are the screen's (same filters, Sales Team shares and order). Returns:
	layout   [{brand, label, skus: [{sku, label, key}]}]: the brands sold (Brand filter applied) by
	         Brand Sort Order, each with the sizes (SKU) it sold by SKU Sort Order; a missing brand
	         or size is printed as NO_BRAND / NO_SKU, last
	rows     one per invoice: sno, invoice, posting_date, customer, customer_name, sales_person,
	         region, city and qty {key: cartons}
	totals   {key: cartons}
	issues   [{label, values}]: items without a Brand, SKU or Carton UOM and invoices without a
	         Region or City (printed under the table; nothing is left out)
	invoice_count, line_count
	"""
	filters = frappe._dict(frappe.parse_json(filters) if isinstance(filters, str) else (filters or {}))
	if not frappe.get_doc("Report", "Sales Report").is_permitted():
		frappe.throw(_("Not permitted to print {0}").format(_("Sales Report")), frappe.PermissionError)

	validate_filters(filters)
	items = get_invoice_items(filters)
	set_print_quantities(items)

	invoices = {}
	for row in items:
		factor = sum(f for _sp, f in row.shares)
		invoice = invoices.setdefault(row.invoice, frappe._dict(first=row, amount=0, qty={}))
		invoice.amount += flt(row.amount) * factor
		invoice.qty[row.print_key] = invoice.qty.get(row.print_key, 0) + row.print_qty * factor

	ordered = sort_records(
		list(invoices.values()),
		filters,
		name_key=lambda inv: (inv.first.customer_name or "").lower(),
		amount_key=lambda inv: inv.amount,
		date_key=lambda inv: (inv.first.posting_date, str(inv.first.posting_time), inv.first.invoice),
	)

	rows, totals = [], {}
	for sno, invoice in enumerate(ordered, 1):
		first = invoice.first
		qty = {key: flt(value, 3) for key, value in invoice.qty.items() if flt(value, 3)}
		for key, value in qty.items():
			totals[key] = totals.get(key, 0) + value
		rows.append(
			{
				"sno": sno,
				"invoice": first.invoice,
				"posting_date": first.posting_date,
				"customer": first.customer,
				"customer_name": first.customer_name,
				"sales_person": format_sales_persons(first.shares),
				"region": first.region,
				"city": first.city,
				"qty": qty,
			}
		)

	return {
		"layout": get_print_layout(items),
		"rows": rows,
		"totals": {key: flt(value, 3) for key, value in totals.items()},
		"issues": get_print_issues(items),
		"invoice_count": len(rows),
		"line_count": len(items),
	}


def set_print_quantities(items):
	"""row.print_qty: the line in cartons (stock qty / the item's Carton conversion, as in the
	brand / SKU reports), in stock units when the item has no Carton UOM (row.no_carton);
	row.brand_key / row.sku_key: its brand and size, NO_BRAND / NO_SKU when missing;
	row.print_key: "brand||size"."""
	# Imported here: that module imports this one.
	from pc_production.pc_production.report.sales_person_target_achievement.sales_person_target_achievement import (
		get_carton_factors,
	)

	factors = get_carton_factors({row.item_code for row in items if row.item_code})
	for row in items:
		factor = factors.get(row.item_code)
		stock_qty = flt(row.stock_qty) if row.stock_qty is not None else flt(row.qty)
		row.no_carton = not factor
		row.print_qty = stock_qty / factor if factor else stock_qty
		row.brand_key = row.brand or NO_BRAND
		row.sku_key = row.sku or NO_SKU
		row.print_key = f"{row.brand_key}||{row.sku_key}"


def get_print_layout(items):
	from pc_production.pc_production.report_utils import get_ordered_brands, get_sku_order

	brand_order = {d.name: idx for idx, d in enumerate(get_ordered_brands())}
	sku_order = get_sku_order()

	sold = defaultdict(set)
	for row in items:
		sold[row.brand_key].add(row.sku_key)

	def key(order, missing):
		return lambda name: (name == missing, order.get(name, len(order)), name.lower())

	return [
		{
			"brand": brand,
			"label": brand,
			"skus": [
				{"sku": sku, "label": sku, "key": f"{brand}||{sku}"}
				for sku in sorted(sold[brand], key=key(sku_order, NO_SKU))
			],
		}
		for brand in sorted(sold, key=key(brand_order, NO_BRAND))
	]


def get_print_issues(items):
	def codes(condition):
		return sorted({row.item_code for row in items if condition(row)})

	def invoices(field):
		return sorted({row.invoice for row in items if not row.get(field) or row.get(field) == NOT_AVAILABLE})

	checks = (
		(_("Items without a Brand (printed under {0})").format(NO_BRAND), codes(lambda r: not r.brand)),
		(_("Items without an SKU / size (printed under {0})").format(NO_SKU), codes(lambda r: not r.sku)),
		(_("Items without a Carton UOM (quantities in stock units)"), codes(lambda r: r.no_carton)),
		(_("Invoices whose customer has no Region"), invoices("region")),
		(_("Invoices whose customer has no City"), invoices("city")),
	)
	return [{"label": label, "values": values} for label, values in checks if values]
