// Copyright (c) 2026, TRPL Solutions and contributors
// For license information, please see license.txt

frappe.ui.form.on("Monthly Sales Target", {
	setup(frm) {
		frm.set_query("sales_person", () => ({ filters: { is_group: 0, enabled: 1 } }));
	},

	onload(frm) {
		// Default Company, current month and year on a new target; every value stays editable.
		if (!frm.is_new()) return;
		frappe
			.call("pc_production.pc_production.doctype.monthly_sales_target.monthly_sales_target.get_defaults")
			.then((r) => {
				const defaults = r.message || {};
				for (const fieldname of ["company", "month", "year"]) {
					if (!frm.doc[fieldname] && defaults[fieldname]) frm.set_value(fieldname, defaults[fieldname]);
				}
			});
	},
});
