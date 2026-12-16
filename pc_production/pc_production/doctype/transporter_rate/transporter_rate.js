// Copyright (c) 2026, TRPL Solutions and contributors
// For license information, please see license.txt

frappe.ui.form.on("Transporter Rate", {
	setup(frm) {
		// Same Transporter list as the Gate Pass (Delivery Note): any active Supplier.
		frm.set_query("transporter", () => ({
			filters: { disabled: 0 },
		}));
	},
});
