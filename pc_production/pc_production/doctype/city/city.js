// Copyright (c) 2026, TRPL Solutions and contributors
// For license information, please see license.txt

// City Name: extra spaces removed as it is typed out; a second spelling of an existing city
// (any capitalisation) is pointed out at once and refused on save. The server repeats both checks
// for Data Import and API requests (city.py).
frappe.ui.form.on("City", {
	city_name(frm) {
		const clean = pc_city_clean(frm.doc.city_name);
		if (clean !== frm.doc.city_name) frm.set_value("city_name", clean);
		else
			pc_city_find_duplicate(frm).then(
				(existing) => existing && pc_city_duplicate_message(frm, existing)
			);
	},
	validate(frm) {
		frm.doc.city_name = pc_city_clean(frm.doc.city_name);
		if (!frm.doc.city_name) frappe.throw(__("City Name is mandatory"));
		return pc_city_find_duplicate(frm).then((existing) => {
			if (!existing) return;
			frappe.validated = false;
			pc_city_duplicate_message(frm, existing);
		});
	},
});

function pc_city_clean(value) {
	return (value || "").replace(/\s+/g, " ").trim();
}

function pc_city_find_duplicate(frm) {
	if (!frm.doc.city_name) return Promise.resolve(null);
	return frappe
		.call({
			method: "pc_production.city.get_existing_city",
			args: { city_name: frm.doc.city_name, exclude: frm.is_new() ? null : frm.doc.name },
		})
		.then((r) => r.message || null);
}

function pc_city_duplicate_message(frm, existing) {
	frappe.msgprint({
		title: __("Duplicate City"),
		indicator: "red",
		message: __("City {0} already exists as {1}.", [
			frappe.utils.escape_html(frm.doc.city_name).bold(),
			frappe.utils.get_form_link("City", existing, true),
		]),
	});
}
