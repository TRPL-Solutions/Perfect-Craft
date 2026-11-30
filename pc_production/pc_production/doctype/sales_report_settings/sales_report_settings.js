// Copyright (c) 2026, TRPL Solutions and contributors
// For license information, please see license.txt

frappe.ui.form.on("Sales Report Settings", {
	setup(frm) {
		frm.set_query("value", "defaults", (doc, cdt, cdn) => {
			const row = locals[cdt][cdn];
			if (row.filter_doctype === "Sales Person") return { filters: { enabled: 1 } };
			return {};
		});
	},
});
