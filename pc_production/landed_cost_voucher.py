import calendar
import re

import frappe
from frappe import _
from frappe.utils import cint, flt

MONTHS = [
	"January",
	"February",
	"March",
	"April",
	"May",
	"June",
	"July",
	"August",
	"September",
	"October",
	"November",
	"December",
]


@frappe.whitelist()
def get_production_stock_entries(company: str, month: str, year: str, cost_center: str):
	"""Submitted Manufacture Stock Entries of a Cost Center in the given month,
	shaped as Landed Cost Voucher "Vouchers" rows."""
	frappe.has_permission("Stock Entry", "select", throw=True)

	if month not in MONTHS:
		frappe.throw(_("Invalid Month: {0}").format(month))

	year = cint(year)
	if not 1900 <= year <= 9999:
		frappe.throw(_("Year must be a 4 digit year"))

	month_no = MONTHS.index(month) + 1
	from_date = f"{year}-{month_no:02d}-01"
	to_date = f"{year}-{month_no:02d}-{calendar.monthrange(year, month_no)[1]:02d}"

	return frappe.get_all(
		"Stock Entry",
		filters={
			"docstatus": 1,
			"purpose": "Manufacture",
			"company": company,
			"cost_center": cost_center,
			"posting_date": ["between", [from_date, to_date]],
		},
		fields=["name", "posting_date", "total_incoming_value as grand_total"],
		order_by="posting_date asc, posting_time asc, name asc",
	)


# Read-only totals shown below the Vouchers and Receipt Items tables: {field: (table, column)}
TOTAL_FIELDS = {
	"custom_total_grand_total": ("purchase_receipts", "grand_total"),
	"custom_total_qty": ("items", "qty"),
	"custom_total_amount": ("items", "amount"),
	"custom_total_applicable_charges": ("items", "applicable_charges"),
}


def set_totals(doc, method=None):
	"""validate: sum the child table columns into the total fields, so the saved totals never
	depend on the browser. Runs after ERPNext's validate has distributed the charges."""
	for field, (table, column) in TOTAL_FIELDS.items():
		if doc.meta.has_field(field):
			doc.set(field, flt(sum(flt(row.get(column)) for row in doc.get(table)), doc.precision(field)))


# ---------------------------------------------------------------------------------------------
# Production mode: Expense Accounts of the selected Cost Center for the Landed Cost charges table
# ---------------------------------------------------------------------------------------------
# No mapping is stored anywhere: the Cost Center's own name is matched, by whole words, against
# the names of the company's Expense group accounts ("Drawing" -> "Drawing Department"), and the
# enabled ledgers under the matched group (nested groups included) are offered as charge rows.


# Account Types the Landed Cost charges table offers in its Expense Account dropdown: the same list
# as ERPNext's erpnext/public/js/utils/landed_taxes_and_charges_common.js (set_query on
# expense_account). Rows are only filled with accounts a user could also select by hand.
CHARGE_ACCOUNT_TYPES = (
	"Tax",
	"Chargeable",
	"Income Account",
	"Expenses Included In Valuation",
	"Expenses Included In Asset Valuation",
	"Expense Account",
	"Direct Expense",
	"Indirect Expense",
	"Stock Received But Not Billed",
)


def normalize_name(text):
	"""Lower case words of a name: "Plant / Oven" -> ("plant", "oven")."""
	return tuple(re.findall(r"[0-9a-z]+", (text or "").casefold()))


def strip_abbr(name, abbr):
	"""'Drawing - PC' -> 'Drawing' (the company abbreviation is not part of the name)."""
	name = (name or "").strip()
	suffix = f" - {abbr}" if abbr else None
	if suffix and name.endswith(suffix):
		name = name[: -len(suffix)].strip()
	return name


def _contains_phrase(words, phrase):
	n = len(phrase)
	return any(words[i : i + n] == phrase for i in range(len(words) - n + 1))


def match_expense_groups(cost_center_name, groups):
	"""Pick the Expense group account that belongs to a Cost Center by name.

	groups: dicts with name, account_name, lft, rgt (enabled Expense groups of one company).
	Returns (status, matched_groups), status being "matched", "ambiguous" or "none":
	  1. groups whose name equals the Cost Center name win (case and punctuation ignored);
	  2. otherwise groups whose name contains the whole Cost Center name as consecutive whole
	     words ("Drawing" -> "Drawing Department", never "Withdrawing Charges").
	A group inside another matched group adds nothing (its ledgers are already included), so it
	is dropped; if more than one unrelated group is left, none is chosen."""
	phrase = normalize_name(cost_center_name)
	if not phrase:
		return "none", []

	exact, partial = [], []
	for group in groups:
		words = normalize_name(group.get("account_name"))
		if words == phrase:
			exact.append(group)
		elif _contains_phrase(words, phrase):
			partial.append(group)

	candidates = exact or partial
	outermost = [
		g
		for g in candidates
		if not any(o is not g and o["lft"] < g["lft"] and g["rgt"] < o["rgt"] for o in candidates)
	]
	outermost.sort(key=lambda g: g["lft"])

	if not outermost:
		return "none", []
	if len(outermost) > 1:
		return "ambiguous", outermost
	return "matched", outermost


@frappe.whitelist()
def get_cost_center_expense_accounts(company: str, cost_center: str):
	"""Ledger Expense Accounts of the group named after a Cost Center, for the charges table of a
	draft Production Landed Cost Voucher. Reads only what the user may read; changes nothing."""
	if not (
		frappe.has_permission("Landed Cost Voucher", "write")
		or frappe.has_permission("Landed Cost Voucher", "create")
	):
		frappe.throw(_("Not permitted"), frappe.PermissionError)

	result = {
		"status": "none",
		"cost_center_name": "",
		"group": None,
		"groups": [],
		"accounts": [],
		"skipped": [],
	}
	if not (company and cost_center):
		return result

	cc = frappe.get_list(
		"Cost Center",
		filters={"name": cost_center, "company": company},
		fields=["name", "cost_center_name"],
		limit_page_length=1,
	)
	if not cc:
		return result

	abbr = frappe.get_cached_value("Company", company, "abbr")
	cc_name = strip_abbr(cc[0].cost_center_name or cc[0].name, abbr)
	result["cost_center_name"] = cc_name

	groups = frappe.get_list(
		"Account",
		filters={"company": company, "root_type": "Expense", "is_group": 1, "disabled": 0},
		fields=["name", "account_name", "lft", "rgt"],
		order_by="lft asc",
		limit_page_length=0,
	)
	status, matched = match_expense_groups(cc_name, groups)
	result["status"] = status
	result["groups"] = [g["name"] for g in matched]
	if status != "matched":
		return result

	group = matched[0]
	result["group"] = group["name"]
	# Every enabled ledger under the group, whatever its balance, that could also be picked by
	# hand: the Expense Account dropdown of the charges table only offers CHARGE_ACCOUNT_TYPES, and
	# the voucher's own validation refuses group and Stock accounts and other companies' accounts.
	ledgers = frappe.get_list(
		"Account",
		filters={
			"company": company,
			"is_group": 0,
			"disabled": 0,
			"lft": [">", group["lft"]],
			"rgt": ["<", group["rgt"]],
		},
		fields=["name", "account_name", "account_currency", "account_type"],
		order_by="lft asc",
		limit_page_length=0,
	)
	for a in ledgers:
		if a.account_type in CHARGE_ACCOUNT_TYPES:
			result["accounts"].append(
				{"name": a.name, "account_name": a.account_name, "account_currency": a.account_currency}
			)
		else:
			result["skipped"].append({"name": a.name, "account_type": a.account_type or ""})
	return result
