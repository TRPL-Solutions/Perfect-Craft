// Copyright (c) 2026, TRPL Solutions and contributors
// For license information, please see license.txt

// City-wise Targets: City links to the City master; its dropdown lists the cities of the selected
// Region's customers (server: get_region_cities); Target Cartons is the total of the rows.
// Duplicate cities and targets of zero or less are stopped here and again on the server.

const PC_MST_METHOD = "pc_production.pc_production.doctype.monthly_sales_target.monthly_sales_target";

frappe.ui.form.on("Monthly Sales Target", {
	setup(frm) {
		frm.set_query("sales_person", () => ({ filters: { is_group: 0, enabled: 1 } }));
		// Only the Region's cities (loaded by pc_mst_load_cities); none until they are loaded.
		frm.set_query("city", "cities", () => ({ filters: { name: ["in", frm.__pc_mst_cities || [""]] } }));
	},

	onload(frm) {
		// Default Company, current month and year on a new target; every value stays editable.
		if (!frm.is_new()) return;
		frappe.call(`${PC_MST_METHOD}.get_defaults`).then((r) => {
			const defaults = r.message || {};
			for (const fieldname of ["company", "month", "year"]) {
				if (!frm.doc[fieldname] && defaults[fieldname]) frm.set_value(fieldname, defaults[fieldname]);
			}
		});
	},

	refresh(frm) {
		pc_mst_load_cities(frm);
	},

	territory(frm) {
		pc_mst_load_cities(frm, true);
	},

	validate(frm) {
		const seen = {};
		for (const row of frm.doc.cities || []) {
			const city = (row.city || "").trim();
			if (!city) frappe.throw(__("Row {0}: City is mandatory", [row.idx]));
			const key = city.toLowerCase();
			if (seen[key]) frappe.throw(__("Row {0}: {1} is already in row {2}", [row.idx, city, seen[key]]));
			seen[key] = row.idx;
			if (!(flt(row.target_qty) > 0)) {
				frappe.throw(__("Row {0}: Target Cartons for {1} must be greater than zero", [row.idx, city]));
			}
		}
		pc_mst_set_total(frm);
	},

	cities_remove(frm) {
		pc_mst_set_total(frm);
	},
});

frappe.ui.form.on("Monthly Sales Target City", {
	target_qty(frm) {
		pc_mst_set_total(frm);
	},
	city(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		const city = (row.city || "").trim().toLowerCase();
		if (!city) return;
		const twice = (frm.doc.cities || []).find((r) => r.name !== cdn && (r.city || "").trim().toLowerCase() === city);
		if (twice) {
			frappe.show_alert({ message: __("{0} is already in row {1}", [row.city, twice.idx]), indicator: "orange" });
		}
	},
});

function pc_mst_set_total(frm) {
	const rows = frm.doc.cities || [];
	if (!rows.length) return;
	const total = rows.reduce((sum, r) => sum + flt(r.target_qty), 0);
	if (flt(frm.doc.target_qty) !== total) frm.set_value("target_qty", total);
}

// City options of the Region; after a Region change, rows whose city is not in it are flagged.
function pc_mst_load_cities(frm, region_changed) {
	frappe.call({ method: `${PC_MST_METHOD}.get_region_cities`, args: { territory: frm.doc.territory || null } }).then((r) => {
		const cities = r.message || [];
		frm.__pc_mst_cities = cities.length ? cities : [""];
		if (!region_changed) return;
		const valid = new Set(cities.map((c) => c.toLowerCase()));
		const outside = (frm.doc.cities || []).filter((row) => row.city && !valid.has(row.city.trim().toLowerCase()));
		if (outside.length) {
			frappe.msgprint({
				title: __("Cities outside the Region"),
				indicator: "orange",
				message: __("These cities are not in {0}: {1}. Change or remove them before saving.", [
					frm.doc.territory || __("any region"),
					outside.map((row) => `${__("Row")} ${row.idx}: ${frappe.utils.escape_html(row.city)}`).join(", "),
				]),
			});
		}
	});
}
