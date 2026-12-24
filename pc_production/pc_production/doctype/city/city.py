# Copyright (c) 2026, TRPL Solutions and contributors
# For license information, please see license.txt

"""City master: one record per city, named by its City Name.

Names are compared without regard to capitalisation or spacing: "Lahore", "lahore", "LAHORE" and
" Lahore " are the same city. City Name is trimmed and inner runs of spaces are collapsed before
the record is named, so the stored name is always the clean spelling. A second spelling of an
existing city is refused on insert (form, Data Import, REST / frappe.client) and on rename (a merge
into the existing city stays possible).
"""

import frappe
from frappe import _
from frappe.model.document import Document

from pc_production.city import find_city, normalize_city_name


class City(Document):
	def before_naming(self):
		self.city_name = normalize_city_name(self.city_name)

	def validate(self):
		self.city_name = normalize_city_name(self.city_name)
		if not self.city_name:
			frappe.throw(_("City Name is mandatory"), frappe.MandatoryError)

		existing = find_city(self.city_name, exclude=None if self.is_new() else self.name)
		if existing:
			frappe.throw(
				_("City {0} already exists as {1}.").format(
					frappe.bold(self.city_name), frappe.get_desk_link("City", existing)
				),
				frappe.DuplicateEntryError,
				title=_("Duplicate City"),
			)

		if not self.is_new() and self.city_name != self.name:
			# City Name is the record's name: change it with Rename (it updates every link).
			frappe.throw(_("Use Rename to change the City Name of {0}.").format(frappe.bold(self.name)))

	def before_rename(self, old, new, merge=False):
		new = normalize_city_name(new)
		if not new:
			frappe.throw(_("City Name is mandatory"), frappe.MandatoryError)
		existing = find_city(new, exclude=old)
		if existing and not merge:
			frappe.throw(
				_("City {0} already exists as {1}. Tick Merge with existing to combine them.").format(
					frappe.bold(new), frappe.bold(existing)
				),
				frappe.DuplicateEntryError,
				title=_("Duplicate City"),
			)
		# A merge goes into the stored spelling of the existing city.
		return existing if (existing and merge) else new
