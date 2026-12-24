import frappe

from pc_production.city import migrate_city_values, print_migration_report


def execute():
	"""City master: create a City for every city already used (Address, Area, Gate Pass, Monthly
	Sales Target), one per city whatever its capitalisation or spacing, and store every City value
	in that City's spelling. Safe to run again: existing cities are reused, nothing is duplicated.
	The City fields become Links to the master through the DocType / customisation sync."""
	frappe.reload_doc("pc_production", "doctype", "city")
	print_migration_report(migrate_city_values())
