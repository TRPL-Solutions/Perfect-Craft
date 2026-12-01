// Production mode: with Production ticked and Month / Year / Cost Center filled,
// fill Vouchers with the month's submitted Manufacture Stock Entries of that
// Cost Center, then their items into Receipt Items (the standard "Get Items").

// ERPNext's Landed Cost Voucher controller runs this.trigger("set_applicable_charges_for_item") in
// items_remove, but the controller (frappe.ui.form.Controller) has no trigger() method. Removing a
// Receipt Items row threw "this.trigger is not a function", and the Applicable Charges were not
// redistributed over the remaining rows until the next save. Call that same ERPNext method directly
// (this file is loaded right after ERPNext's form script, and cscript inherits this prototype).
if (
	erpnext.stock.LandedCostVoucher &&
	typeof erpnext.stock.LandedCostVoucher.prototype.trigger !== "function"
) {
	erpnext.stock.LandedCostVoucher.prototype.items_remove = function () {
		this.set_applicable_charges_for_item();
	};
}

frappe.ui.form.on("Landed Cost Voucher", {
	setup(frm) {
		frm.set_query("custom_production_cost_center", () => ({
			filters: { company: frm.doc.company, is_group: 0 },
		}));
	},

	refresh(frm) {
		// Rows change without a field event too (Get Items, the charges being redistributed,
		// refresh_field): every grid refresh ends with wrapper.trigger("change")
		Object.keys(PC_LCV_TOTAL_TABLES).forEach((table) => {
			const grid = frm.fields_dict[table] && frm.fields_dict[table].grid;
			if (!grid || !grid.wrapper) return;
			grid.wrapper.off("change.pc_lcv_totals").on("change.pc_lcv_totals", () => {
				pc_schedule_lcv_totals(frm);
			});
		});
		pc_set_lcv_totals(frm);
	},

	validate: pc_set_lcv_totals,
	distribute_charges_based_on: pc_schedule_lcv_totals,

	custom_production(frm) {
		if (frm.doc.custom_production && !frm.doc.custom_production_year) {
			// Setting the year triggers its own handler, which fetches if ready
			frm.set_value("custom_production_year", String(new Date().getFullYear()));
			return;
		}
		pc_fetch_production_entries(frm);
	},
	custom_production_month: pc_fetch_production_entries,
	custom_production_year: pc_fetch_production_entries,
	custom_production_cost_center: pc_fetch_production_entries,
});

// Read-only totals below the Vouchers and Receipt Items tables: {field: [table, column]}.
// The server sets the same totals on save (pc_production.landed_cost_voucher.set_totals).
const PC_LCV_TOTALS = {
	custom_total_grand_total: ["purchase_receipts", "grand_total"],
	custom_total_qty: ["items", "qty"],
	custom_total_amount: ["items", "amount"],
	custom_total_applicable_charges: ["items", "applicable_charges"],
};
const PC_LCV_TOTAL_TABLES = { purchase_receipts: 1, items: 1 };

frappe.ui.form.on("Landed Cost Purchase Receipt", {
	grand_total: pc_schedule_lcv_totals,
	purchase_receipts_add: pc_schedule_lcv_totals,
	purchase_receipts_remove: pc_schedule_lcv_totals,
});

frappe.ui.form.on("Landed Cost Item", {
	qty: pc_schedule_lcv_totals,
	amount: pc_schedule_lcv_totals,
	applicable_charges: pc_schedule_lcv_totals,
	items_add: pc_schedule_lcv_totals,
	items_remove: pc_schedule_lcv_totals,
});

function pc_schedule_lcv_totals(frm) {
	clearTimeout(frm._pc_lcv_totals_timer);
	frm._pc_lcv_totals_timer = setTimeout(() => pc_set_lcv_totals(frm), 50);
}

function pc_set_lcv_totals(frm) {
	// A submitted voucher keeps its saved totals
	if (frm.doc.docstatus !== 0) return;

	const values = {};
	Object.entries(PC_LCV_TOTALS).forEach(([field, [table, column]]) => {
		if (!frm.fields_dict[field]) return;
		let total = 0;
		(frm.doc[table] || []).forEach((row) => (total += flt(row[column])));
		total = flt(total, precision(field, frm.doc));
		// Also when empty, so an empty table shows 0 instead of a hidden read-only field
		if (frm.doc[field] == null || flt(frm.doc[field], precision(field, frm.doc)) !== total) {
			values[field] = total;
		}
	});
	if (Object.keys(values).length) frm.set_value(values);
}

function pc_fetch_production_entries(frm) {
	const d = frm.doc;
	if (d.docstatus !== 0 || !d.custom_production) return;
	if (!d.custom_production_month || !d.custom_production_year || !d.custom_production_cost_center) {
		return;
	}
	if (!/^\d{4}$/.test(String(d.custom_production_year).trim())) {
		frappe.msgprint(__("Please enter Year as a 4 digit number, e.g. 2026."));
		return;
	}
	if (!d.company) {
		frappe.msgprint(__("Please select Company first."));
		return;
	}

	frappe.call({
		method: "pc_production.landed_cost_voucher.get_production_stock_entries",
		args: {
			company: d.company,
			month: d.custom_production_month,
			year: String(d.custom_production_year).trim(),
			cost_center: d.custom_production_cost_center,
		},
		freeze: true,
		freeze_message: __("Fetching Manufacture Stock Entries..."),
		callback(r) {
			const entries = r.message || [];

			frm.clear_table("purchase_receipts");
			frm.clear_table("items");

			if (!entries.length) {
				frm.refresh_field("purchase_receipts");
				frm.refresh_field("items");
				frappe.msgprint({
					title: __("No Stock Entries Found"),
					indicator: "orange",
					message: __(
						"No submitted Manufacture Stock Entries found for Cost Center {0} in {1} {2}.",
						[
							frappe.utils.escape_html(d.custom_production_cost_center).bold(),
							__(d.custom_production_month),
							d.custom_production_year,
						]
					),
				});
				return;
			}

			entries.forEach((se) => {
				frm.add_child("purchase_receipts", {
					receipt_document_type: "Stock Entry",
					receipt_document: se.name,
					posting_date: se.posting_date,
					grand_total: se.grand_total,
				});
			});
			frm.refresh_field("purchase_receipts");

			// Same as clicking the standard "Get Items" button
			frm.script_manager.trigger("get_items_from_purchase_receipts");

			frappe.show_alert({
				message: __("{0} Manufacture Stock Entries added", [entries.length]),
				indicator: "green",
			});
		},
	});
}
