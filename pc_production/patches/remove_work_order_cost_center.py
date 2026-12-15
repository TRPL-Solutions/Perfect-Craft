import json
import os

import frappe
from frappe.utils import now_datetime

CUSTOM_FIELD = "Work Order-custom_cost_center"
FIELDNAME = "custom_cost_center"


def execute():
	"""Remove the Work Order Cost Center custom field (replaced by the Production Stage of the BOM /
	Work Order, which gives the Stock Entry its Cost Center).

	The Work Orders' non-empty values are first exported to
	sites/<site>/private/backups/work_order_custom_cost_center_<timestamp>.json for audit and
	recovery. The Custom Field is deleted the supported way (its metadata); Frappe keeps the database
	column and its values, which no code reads any more. No Work Order, Stock Entry or GL Entry is
	changed."""
	if not frappe.db.exists("Custom Field", CUSTOM_FIELD):
		return

	if frappe.db.has_column("Work Order", FIELDNAME):
		rows = frappe.db.sql(
			f"""select name, docstatus, company, `{FIELDNAME}` as cost_center
			from `tabWork Order` where ifnull(`{FIELDNAME}`, '') != '' order by name""",
			as_dict=True,
		)
		if rows:
			path = frappe.get_site_path(
				"private", "backups", f"work_order_custom_cost_center_{now_datetime():%Y%m%d_%H%M%S}.json"
			)
			os.makedirs(os.path.dirname(path), exist_ok=True)
			with open(path, "w") as f:
				json.dump(rows, f, indent=1, default=str)
			print(f"Exported {len(rows)} Work Order Cost Center value(s) to {path}")

	frappe.delete_doc("Custom Field", CUSTOM_FIELD, ignore_permissions=True, force=True)
	frappe.clear_cache(doctype="Work Order")
