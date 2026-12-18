// ============================================================
// PERFECT CRAFT - DELIVERY NOTE (shown as "Gate Pass")
//
// Qty x Carton -> Carton Amount (custom_carton_amount)
// Sum Carton Amount -> Transportation Delivery Charges (custom_delivery_charges)
// (custom_carton is labelled "Transportation Charges")
//
// Server recalculates the same values on validate:
// pc_production.pc_production.doctype.delivery_note.delivery_note
// ============================================================


// ============================================================
// DELIVERY CHARGES TOTAL
// ============================================================

function pc_calculate_dn_delivery_charges(frm) {

    let total = 0;

    (frm.doc.items || []).forEach((row) => {
        total += flt(row.custom_carton_amount);
    });

    total = flt(
        total,
        precision("custom_delivery_charges")
    );

    if (flt(frm.doc.custom_delivery_charges) !== total) {
        frm.set_value("custom_delivery_charges", total);
    }
}


// ============================================================
// ROW AMOUNT
// ============================================================

function pc_get_dn_row_amount(row) {

    return flt(
        flt(row.qty) * flt(row.custom_carton),
        precision("custom_carton_amount", row)
    );
}


function pc_calculate_dn_row_amount(row) {

    const amount = pc_get_dn_row_amount(row);

    // Set directly: the field has no handler, and the total is
    // recalculated by the caller once for all affected rows.
    if (flt(row.custom_carton_amount) !== amount) {
        row.custom_carton_amount = amount;
        return true;
    }

    return false;
}


function pc_refresh_dn_delivery_charges(frm) {

    let changed = false;

    (frm.doc.items || []).forEach((row) => {
        changed = pc_calculate_dn_row_amount(row) || changed;
    });

    if (changed) {
        frm.refresh_field("items");
        frm.dirty();
    }

    pc_calculate_dn_delivery_charges(frm);
}


// ============================================================
// CARTON CHARGE FROM TRANSPORTER RATE
//
// When Transporter or Area changes, the Transportation Charges of the
// matching Transporter Rate (pc_production Transporter Rate) fill
// the Carton charge of every row. The value stays editable, and a
// saved Gate Pass keeps its Carton charges: nothing is fetched
// again on load, save or submit, only on a Transporter/Area change
// (and for rows that are added later with an empty Carton).
// ============================================================

const PC_TRANSPORTER_RATE_METHOD =
    "pc_production.pc_production.doctype.transporter_rate.transporter_rate.get_transporter_rate";


function pc_rate_key(frm) {
    return JSON.stringify([frm.doc.transporter || "", frm.doc.custom_area || ""]);
}


function pc_cached_rate(frm) {
    // The rate looked up for the current Transporter and Area, or null.
    const cache = frm._pc_transporter_rate;
    if (!cache || cache.key !== pc_rate_key(frm)) {
        return null;
    }
    return cache.rate;
}


function pc_carton_not_entered(row) {
    // New rows start with Carton 0 (or empty).
    return !flt(row.custom_carton);
}


function pc_set_carton_charges(frm, rate, only_empty) {
    // rate null: clear the Carton charge (no rate for this combination).
    // only_empty: fill only rows without a Carton charge yet.
    if (frm.doc.is_return || (only_empty && rate === null)) {
        return;
    }

    let changed = false;

    (frm.doc.items || []).forEach((row) => {
        if (only_empty && !pc_carton_not_entered(row)) {
            return;
        }
        if (row.custom_carton !== rate) {
            row.custom_carton = rate;
            changed = true;
        }
    });

    if (changed) {
        frm.refresh_field("items");
        pc_refresh_dn_delivery_charges(frm);
        frm.dirty();
    }
}


async function pc_lookup_transporter_rate(frm, { apply }) {

    const key = pc_rate_key(frm);
    const transporter = frm.doc.transporter;
    const area = frm.doc.custom_area;

    // Every call supersedes the earlier ones: only the latest answer is used.
    const request = (frm._pc_rate_request = (frm._pc_rate_request || 0) + 1);

    if (!transporter || !area) {
        frm._pc_transporter_rate = null;
        if (apply) {
            // Never keep the charge of the previous combination.
            pc_set_carton_charges(frm, null, false);
        }
        return;
    }

    let rate = null;
    try {
        const r = await frappe.call({
            method: PC_TRANSPORTER_RATE_METHOD,
            args: { transporter, area },
        });
        rate = r.message === null || r.message === undefined ? null : flt(r.message);
    } catch (e) {
        if (request === frm._pc_rate_request && apply) {
            pc_set_carton_charges(frm, null, false);
        }
        return;
    }

    // Stale: Transporter/Area changed (or the form moved on) meanwhile.
    if (request !== frm._pc_rate_request || key !== pc_rate_key(frm) || frm.doc.docstatus !== 0) {
        return;
    }

    frm._pc_transporter_rate = { key, rate };

    if (!apply) {
        // Reopened draft: only remember the rate for rows added later.
        return;
    }

    pc_set_carton_charges(frm, rate, false);

    if (rate === null) {
        frappe.show_alert({
            message: __(
                "No Transporter Rate for Transporter {0} and Area {1}. Enter the Transportation Charges manually.",
                [frappe.utils.escape_html(transporter), frappe.utils.escape_html(area)]
            ),
            indicator: "orange",
        }, 10);
    }
}


function pc_on_transporter_or_area_change(frm) {
    if (frm.doc.docstatus !== 0) {
        return;
    }
    pc_lookup_transporter_rate(frm, { apply: true });
}


// ============================================================
// DELIVERY NOTE
// ============================================================

frappe.ui.form.on("Delivery Note", {

    transporter: pc_on_transporter_or_area_change,

    custom_area: pc_on_transporter_or_area_change,

    onload_post_render(frm) {
        // Remember the configured rate of a draft for rows added
        // later. Existing Carton charges are never changed here.
        if (frm.doc.docstatus === 0 && frm.doc.transporter && frm.doc.custom_area) {
            pc_lookup_transporter_rate(frm, { apply: false }).then(() => {
                if (frm.is_new()) {
                    // New Gate Pass opened with Transporter and Area
                    // already set: fill the rows that have no Carton.
                    pc_set_carton_charges(frm, pc_cached_rate(frm), true);
                }
            });
        }
    },

    setup(frm) {
        // ERPNext core limits Transporter to suppliers with
        // "Is Transporter" ticked. Perfect Craft selects any active
        // Supplier, same as Delivery Trip's Transporter field.
        frm.set_query("transporter", () => ({
            filters: { disabled: 0 },
        }));

        // ERPNext core limits Driver to the selected Transporter's
        // drivers. Perfect Craft lists every active Driver.
        frm.set_query("driver", () => ({
            filters: { status: "Active" },
        }));
    },

    refresh(frm) {
        if (frm.doc.docstatus === 0) {
            pc_refresh_dn_delivery_charges(frm);
        }
    },

    validate(frm) {
        pc_refresh_dn_delivery_charges(frm);
    },

});


// ============================================================
// DELIVERY NOTE ITEM
// ============================================================

async function pc_on_dn_item_change(frm, cdt, cdn) {

    const row = locals[cdt][cdn];

    if (!row) {
        return;
    }

    const amount = pc_get_dn_row_amount(row);

    if (flt(row.custom_carton_amount) !== amount) {
        await frappe.model.set_value(cdt, cdn, "custom_carton_amount", amount);
    }

    pc_calculate_dn_delivery_charges(frm);
}


frappe.ui.form.on("Delivery Note Item", {

    qty: pc_on_dn_item_change,

    custom_carton(frm, cdt, cdn) {

        const row = locals[cdt][cdn];

        if (row && flt(row.custom_carton) < 0) {
            frappe.model.set_value(cdt, cdn, "custom_carton", 0);
            frappe.msgprint(__("Transportation Charges cannot be negative."));
            return;
        }

        pc_on_dn_item_change(frm, cdt, cdn);
    },

    items_add(frm, cdt, cdn) {
        const row = locals[cdt][cdn];
        const rate = pc_cached_rate(frm);

        // A new row gets the configured rate of the current
        // Transporter and Area (still editable).
        if (row && !frm.doc.is_return && rate !== null && pc_carton_not_entered(row)) {
            row.custom_carton = rate;
        }

        return pc_on_dn_item_change(frm, cdt, cdn);
    },

    // Row add/remove events are triggered against the child DocType.
    items_remove(frm) {
        pc_calculate_dn_delivery_charges(frm);
    },

    // "Delete all rows" only triggers items_delete.
    items_delete(frm) {
        pc_calculate_dn_delivery_charges(frm);
    },

});
