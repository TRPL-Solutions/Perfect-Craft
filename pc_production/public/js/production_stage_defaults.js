// Copyright (c) 2026, TRPL Solutions and contributors
// For license information, please see license.txt

// Production Stage on BOM, Work Order and Stock Entry (server: pc_production/production_stage.py).
//
// BOM          Production Stage is mandatory on new / draft BOMs; only enabled stages with a
//              Defaults per Company row for the BOM's Company can be selected.
// Work Order   Production Stage comes from the selected BOM (still editable). Selecting a stage (or
//              changing Company) fills the warehouses from the stage's row for the Company.
// Stock Entry  of a Work Order for manufacturing: Production Stage from the Work Order, Cost Center
//              (Accounting Dimensions) from that stage; the warehouses come from the Work Order.
//              Other Stock Entries: the stage fills warehouses and Cost Center by purpose.
// Pre-selections only:
//   - a value the USER picked (typed / chosen in the field) is never replaced; it is listed in a
//     message instead; a stage the user picked is not replaced by the BOM's / Work Order's;
//   - values filled by ERPNext or by an earlier stage are replaced (stage beats company defaults);
//   - saved documents are never changed on opening: only a BOM / stage / company / purpose change;
//   - a default that is invalid (other company, group, disabled) is skipped with a message;
//   - Work Order: a warehouse the new stage has no default for is kept (Item / Company default or
//     manual); Target / Scrap Warehouse: the stage replaces values filled from the item's Item
//     Defaults (work_order.js), which only apply where the stage has no default.
// After a Company change, values belonging to another company are cleared.

frappe.provide("pc_stage");

pc_stage.FIELD = "custom_production_stage";
pc_stage.FIELDS = {
	"Stock Entry": ["from_warehouse", "to_warehouse", "cost_center"],
	"Work Order": ["source_warehouse", "wip_warehouse", "fg_warehouse", "scrap_warehouse"],
};
pc_stage.MANUFACTURING_PURPOSES = [
	"Material Transfer for Manufacture",
	"Material Consumption for Manufacture",
	"Manufacture",
];

pc_stage.is_work_order_manufacturing_entry = function (frm) {
	return (
		frm.doctype === "Stock Entry" &&
		!!frm.doc.work_order &&
		pc_stage.MANUFACTURING_PURPOSES.includes(frm.doc.purpose)
	);
};

// Fields the stage fills on this form: a Work Order's manufacturing entry takes its warehouses from
// the Work Order, so only its Cost Center comes from the stage.
pc_stage.fields = function (frm) {
	return pc_stage.is_work_order_manufacturing_entry(frm) ? ["cost_center"] : pc_stage.FIELDS[frm.doctype];
};

// Per-document state (the form object is reused for other documents of the doctype):
// auto = values the stage filled, user = fields the user picked, values = the stage's defaults,
// stage = the stage taken from the BOM / Work Order (replaced when that source changes).
pc_stage.state = function (frm) {
	if (!frm.__pc_state || frm.__pc_state.name !== frm.doc.name) {
		frm.__pc_state = { name: frm.doc.name, auto: {}, user: {}, values: {}, stage: null };
	}
	return frm.__pc_state;
};

// Only enabled stages with a Defaults per Company row for the document's Company.
pc_stage.stage_query = function (frm) {
	frm.set_query(pc_stage.FIELD, () => {
		const filters = [["Production Stage", "disabled", "=", 0]];
		if (frm.doc.company) filters.push(["Production Stage Default", "company", "=", frm.doc.company]);
		return { filters };
	});
};

pc_stage.track_user_input = function (frm) {
	// Mark a field as chosen by the user on real input (typing, selecting from the dropdown);
	// set_value from code does not fire these DOM events.
	for (const fieldname of [pc_stage.FIELD, ...pc_stage.FIELDS[frm.doctype]]) {
		const field = frm.fields_dict[fieldname];
		if (!field || !field.$input || field.$input.data("pc-stage-tracked")) continue;
		field.$input.data("pc-stage-tracked", 1);
		field.$input.on("input awesomplete-selectcomplete", () => {
			const state = pc_stage.state(frm);
			if (fieldname === pc_stage.FIELD) {
				state.stage = null; // the user's stage: not replaced by the BOM's / Work Order's
				return;
			}
			state.user[fieldname] = true;
			delete state.auto[fieldname];
		});
	}
};

// The form's source document: the BOM of a Work Order, the Work Order of a Stock Entry.
pc_stage.source = function (frm) {
	if (frm.doctype === "Work Order") return frm.doc.bom_no || null;
	return pc_stage.is_work_order_manufacturing_entry(frm) ? frm.doc.work_order : null;
};

// Production Stage of the source (an older Work Order without one: its BOM's).
pc_stage.source_stage = async function (frm) {
	const source = pc_stage.source(frm);
	if (!source) return null;
	if (frm.doctype === "Work Order") {
		const r = await frappe.db.get_value("BOM", source, pc_stage.FIELD);
		return (r && r.message && r.message[pc_stage.FIELD]) || null;
	}
	const r = await frappe.call({
		method: "pc_production.production_stage.get_work_order_stage",
		args: { work_order: source },
	});
	return (r && r.message) || null;
};

// BOM / Work Order selected: take its stage, unless the user chose another one.
pc_stage.inherit = async function (frm) {
	if (frm.doc.docstatus !== 0) return;
	const state = pc_stage.state(frm);
	const name = frm.doc.name;
	const source = pc_stage.source(frm);
	const stage = await pc_stage.source_stage(frm);
	// Work Order: ERPNext reloads the document from the BOM (get_items_and_operations_from_bom);
	// set the stage after that, or the reload would drop it.
	await frappe.after_ajax();
	if (frm.doc.name !== name || pc_stage.source(frm) !== source) return; // a newer change won

	const current = frm.doc[pc_stage.FIELD] || "";
	if (current && current !== state.stage) return; // the user's (or a saved) choice stays
	state.stage = stage;
	if ((stage || "") !== current) await frm.set_value(pc_stage.FIELD, stage || "");
};

pc_stage.fetch = async function (frm, current) {
	const args = {
		stage: frm.doc[pc_stage.FIELD],
		company: frm.doc.company,
		doctype: frm.doctype,
	};
	if (frm.doc.purpose) args.purpose = frm.doc.purpose;
	if (current) args.current = current;
	const r = await frappe.call({ method: "pc_production.production_stage.get_stage_defaults", args });
	return r.message || {};
};

pc_stage.apply = async function (frm, reason) {
	if (frm.doc.docstatus !== 0) return;
	const fields = pc_stage.fields(frm);
	const state = pc_stage.state(frm);
	const name = frm.doc.name;

	const current = {};
	for (const f of fields) current[f] = frm.doc[f] || "";

	if (!frm.doc[pc_stage.FIELD] || !frm.doc.company) {
		// Stage removed: take back only what the stage itself filled.
		for (const f of fields) {
			if (state.auto[f] && current[f] === state.auto[f]) await frm.set_value(f, "");
		}
		state.auto = {};
		state.values = {};
		return;
	}

	// After a Company change: the current values, to clear those of another company.
	const token = (frm.__pc_stage_token = (frm.__pc_stage_token || 0) + 1);
	const result = await pc_stage.fetch(frm, reason === "company" ? current : null);
	if (token !== frm.__pc_stage_token || frm.doc.name !== name) return; // a newer change won
	const values = result.values || {};
	state.values = values;
	const kept = [];

	// Company changed: values of another company cannot stay.
	for (const [f, why] of Object.entries(result.incompatible || {})) {
		if (!fields.includes(f)) continue;
		await frm.set_value(f, "");
		current[f] = "";
		state.user[f] = false;
		frappe.show_alert({ message: __("{0} cleared: {1}", [__(frappe.meta.get_label(frm.doctype, f)), why]), indicator: "orange" });
	}

	for (const f of fields) {
		const next = values[f] || "";
		const was_auto = state.auto[f] && current[f] === state.auto[f];
		let replaceable;
		if (frm.is_new()) {
			replaceable = !current[f] || was_auto || !state.user[f];
		} else {
			// Saved document: only empty fields and what the stage filled.
			replaceable = !current[f] || was_auto;
		}

		if (replaceable) {
			if (next && next !== current[f]) {
				await frm.set_value(f, next);
				state.auto[f] = next;
			} else if (next) {
				state.auto[f] = next;
			} else if (was_auto && frm.doctype === "Work Order") {
				// No default on this stage: the warehouse stays (still editable).
				delete state.auto[f];
			} else if (was_auto) {
				// The new stage has no default here: drop the old stage's value.
				await frm.set_value(f, "");
				delete state.auto[f];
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

// Saved draft: remember which values still equal the stage's defaults, and whether its stage is
// still the BOM's / Work Order's (so a change of those replaces them), without changing anything.
pc_stage.remember = async function (frm) {
	if (frm.is_new() || frm.doc.docstatus !== 0 || !frm.doc[pc_stage.FIELD] || !frm.doc.company) return;
	const name = frm.doc.name;
	const [result, source_stage] = await Promise.all([pc_stage.fetch(frm), pc_stage.source_stage(frm)]);
	if (frm.doc.name !== name) return;
	const state = pc_stage.state(frm);
	state.values = result.values || {};
	if (source_stage && source_stage === frm.doc[pc_stage.FIELD]) state.stage = source_stage;
	for (const f of pc_stage.fields(frm)) {
		if (state.values[f] && frm.doc[f] === state.values[f] && !state.user[f]) state.auto[f] = frm.doc[f];
	}
};

// Value the stage suggests for a field (Work Order: fallback when the item has no default).
pc_stage.suggested = function (frm, fieldname) {
	return pc_stage.state(frm).values[fieldname] || "";
};

pc_stage.user_picked = function (frm, fieldname) {
	return !!pc_stage.state(frm).user[fieldname];
};

frappe.ui.form.on("BOM", {
	setup(frm) {
		pc_stage.stage_query(frm);
	},
});

for (const doctype of Object.keys(pc_stage.FIELDS)) {
	frappe.ui.form.on(doctype, {
		setup(frm) {
			pc_stage.stage_query(frm);
		},
		onload(frm) {
			if (!frm.is_new()) return;
			if (frm.doc[pc_stage.FIELD]) {
				// A new document that already has a stage (duplicate, route options): fill what is empty.
				pc_stage.apply(frm, "load");
			} else if (pc_stage.source(frm)) {
				// Made from a BOM / Work Order: take its stage.
				pc_stage.inherit(frm);
			}
		},
		refresh(frm) {
			pc_stage.track_user_input(frm);
			pc_stage.remember(frm);
		},
		custom_production_stage(frm) {
			pc_stage.apply(frm, "stage");
		},
		company(frm) {
			if (frm.doc[pc_stage.FIELD]) pc_stage.apply(frm, "company");
		},
		purpose(frm) {
			if (doctype !== "Stock Entry") return;
			if (frm.doc[pc_stage.FIELD]) pc_stage.apply(frm, "purpose");
			else if (pc_stage.source(frm)) pc_stage.inherit(frm);
		},
		bom_no(frm) {
			if (doctype === "Work Order") pc_stage.inherit(frm);
		},
		work_order(frm) {
			if (doctype === "Stock Entry") pc_stage.inherit(frm);
		},
	});
}
