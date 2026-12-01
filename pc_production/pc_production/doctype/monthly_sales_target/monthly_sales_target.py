# Copyright (c) 2026, TRPL Solutions and contributors
# For license information, please see license.txt

"""Monthly Sales Target: cartons a Sales Officer should sell in one month, optionally for one
Region (Territory). Read by Sales Person Target Achievement.

One target per Company + Sales Officer + Month + Year + Region, and an officer's targets in one
month never overlap: not the same Region twice, not a Region and one of its sub-regions, not a
Region and an all-regions (empty Region) target. So a sale is matched to at most one target and
region totals never count an officer's target twice. Changes are kept in the document's version
history (track changes).

City-wise targets (optional, table Cities): the target split over cities of the Region, one row
per city with its own Target Cartons (> 0). A city is valid when a customer of the Region (or of
any region when Region is empty) has it as the City of its primary address, as the reports place
sales; its spelling is taken from there. Target Cartons is then the total of the rows, so the
document still holds one target for its scope and a city's target is never counted on top of
the Region's (the overlap rule above applies to the whole document). Without rows the target
covers the whole Region as before.
"""

import calendar

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt

MONTHS = list(calendar.month_name)[1:]


class MonthlySalesTarget(Document):
	def validate(self):
		self.validate_period()
		self.validate_sales_person()
		self.validate_cities()
		self.validate_target()
		self.validate_overlap()

	def validate_period(self):
		if self.month not in MONTHS:
			frappe.throw(_("Month must be one of {0}").format(", ".join(MONTHS)))
		if not 1900 < cint(self.year) < 3000:
			frappe.throw(_("Year {0} is not valid").format(frappe.bold(self.year)))

	def validate_sales_person(self):
		is_group, enabled = frappe.db.get_value("Sales Person", self.sales_person, ["is_group", "enabled"]) or (0, 0)
		if is_group:
			frappe.throw(
				_("{0} is a group: set targets on the Sales Officers themselves").format(frappe.bold(self.sales_person))
			)
		if not enabled and self.is_new():
			frappe.throw(_("Sales Officer {0} is disabled").format(frappe.bold(self.sales_person)))

	def validate_cities(self):
		if not self.get("cities"):
			return
		valid = {city.lower(): city for city in region_cities(self.territory)}
		seen = {}
		for row in self.cities:
			city = (row.city or "").strip()
			if not city:
				frappe.throw(_("Row {0}: City is mandatory").format(row.idx), title=_("City-wise Targets"))
			if city.lower() not in valid:
				frappe.throw(
					_("Row {0}: {1} is not a city of {2} (no customer of the region has an address in it)").format(
						row.idx, frappe.bold(city), frappe.bold(self.territory) if self.territory else _("any region")
					),
					title=_("City-wise Targets"),
				)
			row.city = valid[city.lower()]
			if row.city.lower() in seen:
				frappe.throw(
					_("Row {0}: {1} is already in row {2}").format(row.idx, frappe.bold(row.city), seen[row.city.lower()]),
					frappe.DuplicateEntryError,
					title=_("Duplicate City"),
				)
			seen[row.city.lower()] = row.idx
			if flt(row.target_qty) <= 0:
				frappe.throw(
					_("Row {0}: Target Cartons for {1} must be greater than zero").format(row.idx, frappe.bold(row.city)),
					title=_("City-wise Targets"),
				)
		self.target_qty = sum(flt(row.target_qty) for row in self.cities)

	def validate_target(self):
		if flt(self.target_qty) < 0:
			frappe.throw(_("Target Cartons cannot be negative"))

	def validate_overlap(self):
		others = frappe.get_all(
			"Monthly Sales Target",
			filters={
				"company": self.company,
				"sales_person": self.sales_person,
				"year": self.year,
				"month": self.month,
				"name": ["!=", self.name or ""],
			},
			fields=["name", "territory"],
		)
		for other in others:
			if overlaps(self.territory, other.territory):
				frappe.throw(
					_("{0} already has target {1} for {2} {3} ({4}), which overlaps this one. Change that target instead.").format(
						frappe.bold(self.sales_person),
						frappe.get_desk_link("Monthly Sales Target", other.name),
						self.month,
						self.year,
						other.territory or _("all regions"),
					),
					frappe.DuplicateEntryError,
					title=_("Duplicate Target"),
				)


def overlaps(territory, other):
	"""Same region, one inside the other, or either for all regions (empty)."""
	if not territory or not other or territory == other:
		return True
	a = frappe.db.get_value("Territory", territory, ["lft", "rgt"])
	b = frappe.db.get_value("Territory", other, ["lft", "rgt"])
	if not a or not b:
		return False
	return (a[0] <= b[0] and b[1] <= a[1]) or (b[0] <= a[0] and a[1] <= b[1])


@frappe.whitelist()
def get_region_cities(territory=None):
	"""For the form's City options (see region_cities)."""
	frappe.has_permission("Monthly Sales Target", "read", throw=True)
	return region_cities(territory)


def region_cities(territory=None):
	"""Cities of the Region's customers (primary address City, as the reports use), sorted; every
	customer's city without a Region."""
	from pc_production.pc_production.report.sales_report.sales_report import NOT_AVAILABLE, get_descendants
	from pc_production.pc_production.report_utils import get_customer_cities

	territories = get_descendants("Territory", territory) if territory else None
	cities = {}
	for city in get_customer_cities(territories=territories).values():
		if city and city != NOT_AVAILABLE:
			cities.setdefault(city.lower(), city)
	return sorted(cities.values(), key=str.lower)


@frappe.whitelist()
def get_defaults():
	"""Opening values of a new target: default Company, current month and year."""
	today = frappe.utils.getdate()
	year = str(today.year)
	return {
		"company": frappe.defaults.get_user_default("Company") or frappe.defaults.get_global_default("company"),
		"month": MONTHS[today.month - 1],
		"year": year if frappe.db.exists("Year", year) else None,
	}
