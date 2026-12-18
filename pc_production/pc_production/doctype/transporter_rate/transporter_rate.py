# Copyright (c) 2026, TRPL Solutions and contributors
# For license information, please see license.txt

"""Transporter Rate: the Transportation Charges (per carton) of one Transporter (Supplier) for one Area.

The Gate Pass (Delivery Note) form looks the rate up when its Transporter or Area changes and
fills the Transportation Charges (Delivery Note Item.custom_carton) of its rows; see delivery_note.js.
The rate is only a default: Gate Passes keep whatever Carton charge they were saved with.
"""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt


class TransporterRate(Document):
	def validate(self):
		if flt(self.per_carton_charges) < 0:
			frappe.throw(_("Transportation Charges cannot be negative."))
		self.validate_duplicate()

	def validate_duplicate(self):
		existing = frappe.db.get_value(
			"Transporter Rate",
			{"transporter": self.transporter, "area": self.area, "name": ["!=", self.name]},
			"name",
			for_update=True,
		)
		if existing:
			frappe.throw(
				_("Transporter Rate {0} already exists for Transporter {1} and Area {2}. Update that rate instead.").format(
					frappe.utils.get_link_to_form("Transporter Rate", existing),
					frappe.bold(self.transporter),
					frappe.bold(self.area),
				),
				frappe.DuplicateEntryError,
			)


def on_doctype_update():
	# One rate per Transporter and Area, also when two users save at the same time.
	frappe.db.add_unique("Transporter Rate", ["transporter", "area"], constraint_name="unique_transporter_area")


@frappe.whitelist()
def get_transporter_rate(transporter: str, area: str):
	"""Transportation Charges configured for the Transporter and Area, or None if there is none."""
	if not (
		frappe.has_permission("Transporter Rate", "read")
		or frappe.has_permission("Delivery Note", "write")
		or frappe.has_permission("Delivery Note", "create")
	):
		frappe.throw(_("Not permitted to read Transporter Rates."), frappe.PermissionError)

	if not transporter or not area:
		return None

	return frappe.db.get_value("Transporter Rate", {"transporter": transporter, "area": area}, "per_carton_charges")
