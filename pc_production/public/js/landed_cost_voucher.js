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
		// The Cost Center the charges rows were last filled for (saved value on load / save)
		frm._pc_lcv_cost_center = frm.doc.custom_production_cost_center || null;
	},

	validate: pc_set_lcv_totals,
	distribute_charges_based_on: pc_schedule_lcv_totals,

	// A new draft is renamed on its first save: keep its record of auto-filled rows
	before_save(frm) {
		frm._pc_lcv_saving = frm.doc.name;
	},
	after_save(frm) {
		const from = frm._pc_lcv_saving;
		const store = frm._pc_lcv_auto;
		if (store && from && from !== frm.doc.name && store[from]) {
			store[frm.doc.name] = store[from];
			delete store[from];
		}
	},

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
	custom_production_cost_center(frm) {
		pc_fetch_production_entries(frm);
		pc_set_cost_center_expenses(frm);
	},
});

frappe.ui.form.on("Landed Cost Taxes and Charges", {
	// Production mode: one row per Expense Account
	expense_account(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (frm.doc.docstatus !== 0 || !frm.doc.custom_production || !row.expense_account) return;
		const twin = (frm.doc.taxes || []).find(
			(r) => r.name !== row.name && r.expense_account === row.expense_account
		);
		if (!twin) {
			// Chosen by hand: never removed by a Cost Center change
			delete pc_lcv_auto_rows(frm)[row.expense_account];
			return;
		}
		frappe.show_alert({
			message: __("Expense Account {0} is already in row {1}.", [
				frappe.utils.escape_html(row.expense_account).bold(),
				twin.idx,
			]),
			indicator: "orange",
		});
		frappe.model.set_value(cdt, cdn, "expense_account", "");
	},

	// ERPNext recalculates the charges only when an Amount is edited: a removed (or added) row
	// left Total Landed Cost and the distribution stale until the voucher was saved
	taxes_remove: pc_lcv_recalculate_charges,
	taxes_add: pc_lcv_recalculate_charges,
});

// The same ERPNext form methods an Amount edit runs (server validate repeats them on save)
function pc_lcv_recalculate_charges(frm) {
	if (frm.doc.docstatus !== 0) return;
	const cscript = frm.cscript;
	if (cscript.set_total_taxes_and_charges) cscript.set_total_taxes_and_charges();
	if ((frm.doc.taxes || []).length) {
		if (cscript.set_applicable_charges_for_item) cscript.set_applicable_charges_for_item();
	} else if (frm.doc.distribute_charges_based_on !== "Distribute Manually") {
		// ERPNext skips the distribution without charges: nothing is left to distribute
		(frm.doc.items || []).forEach((item) => (item.applicable_charges = 0));
		frm.refresh_field("items");
	}
	pc_schedule_lcv_totals(frm);
}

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

// Production mode: selecting a Cost Center adds the Expense Accounts of the group account named
// after it (pc_production.landed_cost_voucher.get_cost_center_expense_accounts) to the charges
// table, Amount 0 and Description = account name. Rows stay ordinary editable rows. Only on a
// user change of the Cost Center in a draft: never on load, refresh or save.
//
// Which rows were filled automatically is kept in the browser only (no field is stored), per
// voucher: {expense_account: {description, cost_center}}. Only those rows can be replaced by a
// later Cost Center change; a row the user added or re-selected is never in it. After the form is
// reopened the record is empty, so every existing row is then kept.
function pc_lcv_auto_rows(frm) {
	const store = (frm._pc_lcv_auto = frm._pc_lcv_auto || {});
	return (store[frm.doc.name] = store[frm.doc.name] || {});
}

function pc_set_cost_center_expenses(frm) {
	const d = frm.doc;
	const previous = frm._pc_lcv_cost_center || null;
	const current = d.custom_production_cost_center || null;
	frm._pc_lcv_cost_center = current;

	if (d.docstatus !== 0 || !d.custom_production || !d.company || !current) return;
	if (current === previous) return;

	const token = (frm._pc_lcv_expense_token = (frm._pc_lcv_expense_token || 0) + 1);
	frappe
		.call({
			method: "pc_production.landed_cost_voucher.get_cost_center_expense_accounts",
			args: { company: d.company, cost_center: current },
		})
		.then((r) => {
			// A newer selection (or a submitted / reloaded form) wins
			if (token !== frm._pc_lcv_expense_token || frm.doc.docstatus !== 0) return;
			if (frm.doc.custom_production_cost_center !== current) return;
			pc_apply_cost_center_expenses(frm, current, r.message || {});
		});
}

function pc_apply_cost_center_expenses(frm, cost_center, found) {
	const auto = pc_lcv_auto_rows(frm);
	const wanted = {};
	(found.accounts || []).forEach((a) => (wanted[a.name] = 1));

	// Forget auto rows the user deleted or switched to another account
	const present = {};
	(frm.doc.taxes || []).forEach(
		(row) => row.expense_account && (present[row.expense_account] = 1)
	);
	Object.keys(auto).forEach((account) => present[account] || delete auto[account]);

	// Auto rows of an earlier Cost Center that the new one does not need: unchanged ones go,
	// rows with an amount or another description only after confirmation. All other rows stay.
	const blank = [];
	const untouched = [];
	const changed = [];
	(frm.doc.taxes || []).forEach((row) => {
		const mark = row.expense_account && auto[row.expense_account];
		if (!row.expense_account && !row.description && !flt(row.amount)) {
			blank.push(row);
		} else if (mark && !wanted[row.expense_account]) {
			const same = !flt(row.amount) && (row.description || "") === mark.description;
			(same ? untouched : changed).push(row);
		}
	});

	const finish = (remove, keep) => {
		keep.forEach((row) => delete auto[row.expense_account]); // kept on purpose: user's now
		pc_fill_cost_center_expenses(frm, cost_center, found, remove);
	};
	if (!changed.length) {
		finish(blank.concat(untouched), []);
		return;
	}

	const list = changed
		.map(
			(row) =>
				`<li>${__("Row {0}", [row.idx])}: ${frappe.utils.escape_html(
					row.expense_account
				)}` + ` &mdash; ${format_currency(row.amount, row.account_currency)}</li>`
		)
		.join("");
	frappe.confirm(
		__("These automatically added rows have amounts or descriptions you entered:") +
			`<ul>${list}</ul>` +
			__("Remove them too? Choose No to keep them."),
		() => finish(blank.concat(untouched, changed), []),
		() => finish(blank.concat(untouched), changed)
	);
}

function pc_fill_cost_center_expenses(frm, cost_center, found, remove) {
	if (frm.doc.docstatus !== 0 || frm.doc.custom_production_cost_center !== cost_center) return;
	const auto = pc_lcv_auto_rows(frm);

	// clear_doc drops the row from the table and renumbers the rest
	remove.forEach((row) => {
		if (row.expense_account) delete auto[row.expense_account];
		frappe.model.clear_doc(row.doctype, row.name);
	});

	const present = {};
	(frm.doc.taxes || []).forEach(
		(row) => row.expense_account && (present[row.expense_account] = 1)
	);
	const company_currency = frappe.get_doc(":Company", frm.doc.company)?.default_currency;
	const added = [];
	(found.accounts || []).forEach((account) => {
		if (present[account.name]) {
			// Already there: left as it is (an earlier auto row now belongs to this Cost Center)
			if (auto[account.name]) auto[account.name].cost_center = cost_center;
			return;
		}
		present[account.name] = 1;
		const same_currency =
			!account.account_currency || account.account_currency === company_currency;
		added.push(
			frm.add_child("taxes", {
				expense_account: account.name,
				description: account.account_name,
				amount: 0,
				base_amount: 0,
				account_currency: account.account_currency || company_currency,
				exchange_rate: same_currency ? 1 : 0,
			})
		);
		auto[account.name] = { description: account.account_name, cost_center };
	});

	frm.refresh_field("taxes");
	// Foreign currency accounts: the standard exchange rate lookup of the charges table
	added.forEach((row) => {
		if (row.account_currency !== company_currency && frm.events.set_exchange_rate) {
			frm.events.set_exchange_rate(frm, row.doctype, row.name);
		}
	});
	if (remove.length || added.length) {
		frm.dirty();
		// Removed rows may have carried amounts
		pc_lcv_recalculate_charges(frm);
	}

	const cc = frappe.utils.escape_html(found.cost_center_name || cost_center).bold();
	if (found.status === "matched") {
		const group = frappe.utils.escape_html(found.group).bold();
		const total = (found.accounts || []).length;
		const left_out = (found.skipped || []).length;
		const skipped = total - added.length;
		let message;
		if (!total) {
			message = __(
				"No account under {0} can be used for Landed Cost charges. Select Expense Accounts manually.",
				[group]
			);
		} else if (!added.length) {
			message = __("Expense Accounts of {0} are already in the table", [group]);
		} else {
			message =
				(added.length === 1
					? __("1 Expense Account of {0} added", [group])
					: __("{0} Expense Accounts of {1} added", [added.length, group])) +
				(skipped ? " " + __("({0} already present)", [skipped]) : "");
		}
		if (left_out) {
			message +=
				"<br>" +
				__(
					"{0} account(s) left out: their Account Type is not offered for Landed Cost charges.",
					[left_out]
				);
		}
		frappe.show_alert({ message, indicator: total ? "green" : "orange" }, left_out ? 10 : 7);
	} else if (found.status === "ambiguous") {
		frappe.msgprint({
			title: __("Select Expense Accounts"),
			indicator: "orange",
			message:
				__("More than one Expense Account group matches Cost Center {0}:", [cc]) +
				`<ul>${(found.groups || [])
					.map((g) => `<li>${frappe.utils.escape_html(g)}</li>`)
					.join("")}</ul>` +
				__("No accounts were added. Please select the Expense Accounts manually."),
		});
	} else {
		frappe.show_alert({
			message: __(
				"No Expense Account group matches Cost Center {0}. Select Expense Accounts manually.",
				[cc]
			),
			indicator: "orange",
		});
	}
}
