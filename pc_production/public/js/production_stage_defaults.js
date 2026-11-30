// Copyright (c) 2026, TRPL Solutions and contributors
// For license information, please see license.txt

// Production Stage defaults on Stock Entry and Work Order (server: pc_production/production_stage.py).
//
// Selecting a Production Stage (or changing Company / Purpose) fills the warehouses and cost center
// from the stage's defaults for the Company. Pre-selections only:
//   - a value the USER picked (typed / chosen in the field) is never replaced; it is listed in a
//     message instead;
//   - values filled by ERPNext or by an earlier stage are replaced (stage beats company defaults);
//   - saved documents are never changed on opening: only a stage / company / purpose change does it;
//   - a default that is invalid (other company, group, disabled) is skipped with a message;
//   - Work Order Target / Scrap Warehouse: the stage replaces values filled from the item's Item
//     Defaults (work_order.js), which only apply where the stage has no default.
// After a Company change, values belonging to another company are cleared.

frappe.provide("pc_stage");

pc_stage.FIELDS = {
	"Stock Entry": ["from_warehouse", "to_warehouse", "cost_center"],
	"Work Order": ["source_warehouse", "wip_warehouse", "fg_warehouse", "scrap_warehouse"],
};
// Fields the stage fills only when empty (none: a stage default replaces any value the user did
// not pick, including Item Defaults).
pc_stage.FILL_ONLY = {};

pc_stage.track_user_input = function (frm) {
	// Mark a field as chosen by the user on real input (typing, selecting from the dropdown);
	// set_value from code does not fire these DOM events.
	frm.__pc_user = frm.__pc_user || {};
	for (const fieldname of pc_stage.FIELDS[frm.doctype]) {
		const field = frm.fields_dict[fieldname];
		if (!field || !field.$input || field.$input.data("pc-stage-tracked")) continue;
		field.$input.data("pc-stage-tracked", 1);
		field.$input.on("input awesomplete-selectcomplete", () => {
			frm.__pc_user[fieldname] = true;
		});
	}
};

pc_stage.apply = async function (frm, reason) {
	const fields = pc_stage.FIELDS[frm.doctype];
	const fill_only = pc_stage.FILL_ONLY[frm.doctype] || [];
	frm.__pc_auto = frm.__pc_auto || {};
	frm.__pc_user = frm.__pc_user || {};
	if (frm.doc.docstatus !== 0) return;

	const current = {};
	for (const f of fields) current[f] = frm.doc[f] || "";

	if (!frm.doc.custom_production_stage || !frm.doc.company) {
		// Stage removed: take back only what the stage itself filled.
		for (const f of fields) {
			if (frm.__pc_auto[f] && current[f] === frm.__pc_auto[f]) await frm.set_value(f, "");
		}
		frm.__pc_auto = {};
		frm.__pc_stage_values = {};
		return;
	}

	const args = {
		stage: frm.doc.custom_production_stage,
		company: frm.doc.company,
		doctype: frm.doctype,
	};
	if (frm.doc.purpose) args.purpose = frm.doc.purpose;
	// After a Company change: the current values, to clear those of another company.
	if (reason === "company") args.current = current;
	const r = await frappe.call({ method: "pc_production.production_stage.get_stage_defaults", args });
	const result = r.message || {};
	const values = result.values || {};
	frm.__pc_stage_values = values;
	const kept = [];

	// Company changed: values of another company cannot stay.
	for (const [f, why] of Object.entries(result.incompatible || {})) {
		await frm.set_value(f, "");
		current[f] = "";
		frm.__pc_user[f] = false;
		frappe.show_alert({ message: __("{0} cleared: {1}", [__(frappe.meta.get_label(frm.doctype, f)), why]), indicator: "orange" });
	}

	for (const f of fields) {
		const next = values[f] || "";
		const was_auto = frm.__pc_auto[f] && current[f] === frm.__pc_auto[f];
		let replaceable;
		if (fill_only.includes(f)) {
			replaceable = !current[f] || was_auto;
		} else if (frm.is_new()) {
			replaceable = !current[f] || was_auto || !frm.__pc_user[f];
		} else {
			// Saved document: only empty fields and what this stage selection filled.
			replaceable = !current[f] || was_auto;
		}

		if (replaceable) {
			if (next && next !== current[f]) {
				await frm.set_value(f, next);
				frm.__pc_auto[f] = next;
			} else if (!next && was_auto) {
				// The new stage has no default here: drop the old stage's value.
				await frm.set_value(f, "");
				delete frm.__pc_auto[f];
			}
		} else if (next && next !== current[f]) {
			kept.push(`${__(frappe.meta.get_label(frm.doctype, f))}: ${current[f]}`);
		}
	}

	if (kept.length) {
		frappe.show_alert({
			message: __("Kept your selection ({0}); stage default not applied", [kept.join(", ")]),
			indicator: "blue",
		});
	}
	for (const reason_text of result.skipped || []) {
		frappe.show_alert({ message: __("Stage default skipped: {0}", [reason_text]), indicator: "orange" });
	}
};

// Value the stage suggests for a field (Work Order: fallback when the item has no default).
pc_stage.suggested = function (frm, fieldname) {
	return (frm.__pc_stage_values || {})[fieldname] || "";
};

for (const doctype of Object.keys(pc_stage.FIELDS)) {
	frappe.ui.form.on(doctype, {
		onload(frm) {
			// A new document that already has a stage (duplicate, route options): fill what is empty.
			if (frm.is_new() && frm.doc.custom_production_stage) pc_stage.apply(frm, "load");
		},
		refresh(frm) {
			pc_stage.track_user_input(frm);
		},
		custom_production_stage(frm) {
			pc_stage.apply(frm, "stage");
		},
		company(frm) {
			if (frm.doc.custom_production_stage) pc_stage.apply(frm, "company");
		},
		purpose(frm) {
			if (frm.doctype === "Stock Entry" && frm.doc.custom_production_stage) pc_stage.apply(frm, "purpose");
		},
	});
}
