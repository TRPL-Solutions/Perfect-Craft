# Copyright (c) 2026, TRPL Solutions and contributors
# For license information, please see license.txt

"""Default filter values of the sales reports (report_utils.get_report_defaults).

Only pre-selections: users change or clear them in the report, "Reset to Defaults" restores them.
"""

import frappe
from frappe import _
from frappe.model.document import Document

# Child row Filter -> report filter fieldname.
FILTER_DOCTYPES = {
	"Brand": "brand",
	"Territory": "territory",
	"Sales Person": "sales_person",
	"Item Group": "item_group",
}


class SalesReportSettings(Document):
	def validate(self):
		seen = set()
		for row in self.defaults:
			if row.filter_doctype not in FILTER_DOCTYPES:
				frappe.throw(_("Row {0}: Filter {1} is not supported").format(row.idx, row.filter_doctype))
			key = (row.filter_doctype, row.value)
			if key in seen:
				frappe.throw(
					_("Row {0}: {1} {2} is listed twice").format(row.idx, _(row.filter_doctype), frappe.bold(row.value))
				)
			seen.add(key)
			if row.filter_doctype == "Sales Person" and not frappe.db.get_value("Sales Person", row.value, "enabled"):
				frappe.throw(_("Row {0}: Sales Person {1} is disabled").format(row.idx, frappe.bold(row.value)))


def get_valid_defaults(settings):
	"""{filter doctype: [values]} of the settings, without records that were deleted (or Sales
	Persons disabled) since they were saved."""
	values = {doctype: [] for doctype in FILTER_DOCTYPES}
	for row in settings.defaults:
		if row.filter_doctype in values and row.value not in values[row.filter_doctype]:
			values[row.filter_doctype].append(row.value)

	valid = {}
	for doctype, names in values.items():
		if not names:
			continue
		conditions = {"name": ["in", names]}
		if doctype == "Sales Person":
			conditions["enabled"] = 1
		existing = set(frappe.get_all(doctype, filters=conditions, pluck="name"))
		kept = [name for name in names if name in existing]
		if kept:
			valid[doctype] = kept
	return valid
