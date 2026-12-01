import frappe
from frappe.utils.fixtures import sync_fixtures

from pc_production.landed_cost_voucher import TOTAL_FIELDS, set_totals


def execute():
	"""Fill the new read-only totals of the existing Landed Cost Vouchers (drafts and submitted).
	Only these total fields are written: no charges, valuation or ledger entries change."""

	# Fixtures are synced after the patches in a migrate: create the total fields first
	sync_fixtures("pc_production")
	frappe.clear_cache(doctype="Landed Cost Voucher")

	meta = frappe.get_meta("Landed Cost Voucher")
	if not all(meta.has_field(field) for field in TOTAL_FIELDS):
		return

	for name in frappe.get_all("Landed Cost Voucher", pluck="name"):
		doc = frappe.get_doc("Landed Cost Voucher", name)
		set_totals(doc)
		frappe.db.set_value(
			"Landed Cost Voucher",
			name,
			{field: doc.get(field) for field in TOTAL_FIELDS},
			update_modified=False,
		)
