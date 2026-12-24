import frappe

from pc_production.city import link_web_form_city_fields, migrate_city_values, print_migration_report


def execute():
	"""City master, second step: Lead, Opportunity, Warehouse and Tax Rule (billing / shipping)
	cities join the master. Creates the missing cities from their values and stores each value in
	the City's spelling (migrate_city_values covers every City field, so it is a no-op where
	create_city_master already ran with them). The portal address Web Form's City becomes a Link.
	Names in another script or that only look alike are listed for review, never merged."""
	frappe.reload_doc("pc_production", "doctype", "city")
	print_migration_report(migrate_city_values())
	link_web_form_city_fields()

