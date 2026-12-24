// Copyright (c) 2026, TRPL Solutions and contributors
// For license information, please see license.txt

// City master in the desk, without changing Frappe / ERPNext files:
// - Link fields on City: what is typed is trimmed and inner runs of spaces are reduced to one
//   before the link is checked, so " Lahore " or "Dera  Ghazi Khan" finds the city (the server
//   does the same for API and Data Import requests, pc_production/city.py). Capitalisation is
//   already ignored by the check.
// - Customer / Supplier quick entry (ERPNext's ContactAddressQuickEntryForm): its "City" field
//   fills the primary Address, whose City links to the City master, so it becomes a Link on City.
$(document).on("app_ready", () => pc_city_patch());
pc_city_patch();

function pc_city_patch() {
	pc_city_patch_link_control();
	pc_city_patch_quick_entry();
}

function pc_city_patch_link_control() {
	const control = frappe.ui.form && frappe.ui.form.ControlLink;
	if (!control || control.prototype.__pc_city_patched) return;
	const parse = control.prototype.parse;
	control.prototype.parse = function (value) {
		value = parse.call(this, value);
		if (typeof value === "string" && this.df && this.df.options === "City") {
			value = value.replace(/\s+/g, " ").trim();
		}
		return value;
	};
	control.prototype.__pc_city_patched = true;
}

function pc_city_patch_quick_entry() {
	const form = frappe.ui.form && frappe.ui.form.ContactAddressQuickEntryForm;
	if (!form || form.prototype.__pc_city_patched) return;
	const get_variant_fields = form.prototype.get_variant_fields;
	form.prototype.get_variant_fields = function () {
		const fields = get_variant_fields.apply(this, arguments);
		for (const df of fields) {
			if (df.fieldname === "city") {
				df.fieldtype = "Link";
				df.options = "City";
			}
		}
		return fields;
	};
	form.prototype.__pc_city_patched = true;
}
