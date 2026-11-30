# Copyright (c) 2026, TRPL Solutions and contributors
# For license information, please see license.txt

"""Monthly Sales Target: cartons a Sales Officer should sell in one month, optionally for one
Region (Territory). Read by Sales Person Target Achievement.

One target per Company + Sales Officer + Month + Year + Region, and an officer's targets in one
month never overlap: not the same Region twice, not a Region and one of its sub-regions, not a
Region and an all-regions (empty Region) target. So a sale is matched to at most one target and
region totals never count an officer's target twice. Changes are kept in the document's version
history (track changes).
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
def get_defaults():
	"""Opening values of a new target: default Company, current month and year."""
	today = frappe.utils.getdate()
	year = str(today.year)
	return {
		"company": frappe.defaults.get_user_default("Company") or frappe.defaults.get_global_default("company"),
		"month": MONTHS[today.month - 1],
		"year": year if frappe.db.exists("Year", year) else None,
	}
