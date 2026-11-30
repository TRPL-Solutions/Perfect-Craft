// Copyright (c) 2026, TRPL Solutions and contributors
// For license information, please see license.txt

frappe.ui.form.on("Production Stage", {
	setup(frm) {
		// Ledger, enabled records of the row's company only.
		const by_company = (cdt, cdn) => {
			const row = locals[cdt][cdn];
			return { filters: { company: row.company, is_group: 0, disabled: 0 } };
		};
		for (const fieldname of ["source_warehouse", "target_warehouse", "wip_warehouse", "scrap_warehouse", "cost_center", "material_cost_center"]) {
			frm.set_query(fieldname, "defaults", (doc, cdt, cdn) => by_company(cdt, cdn));
		}
	},
});
