// ============================================================
// PERFECT CRAFT - WORK ORDER
//
// Production Item Item Defaults:
//
// Default Warehouse
//      -> Target Warehouse
//
// Scrap Warehouse
//      -> Work Order Scrap Warehouse
// ============================================================


// ============================================================
// FETCH ITEM WAREHOUSE DEFAULTS
// ============================================================

// Warehouses this script filled, for the current document only (the
// form object is reused for other Work Orders).
function pc_work_order_auto_warehouses(frm) {

    if (
        !frm.__pc_wh_auto ||
        frm.__pc_wh_auto.name !== frm.doc.name
    ) {
        frm.__pc_wh_auto = {
            name: frm.doc.name,
            values: {}
        };
    }

    return frm.__pc_wh_auto.values;
}


async function pc_fetch_work_order_warehouses(
    frm,
    force = false
) {

    if (
        !frm.doc.production_item ||
        !frm.doc.company
    ) {
        return;
    }


    try {

        const response = await frappe.call({
            method:
                "pc_production.pc_production.doctype.work_order.work_order.get_item_warehouse_defaults",

            args: {
                item_code:
                    frm.doc.production_item,

                company:
                    frm.doc.company
            }
        });


        const defaults =
            response.message || {};


        // A selected Production Stage's default first
        // (public/js/production_stage_defaults.js), else the Item
        // Default. A warehouse the user picked is never replaced.
        const stage_value = (fieldname) =>
            (window.pc_stage && pc_stage.suggested(frm, fieldname)) || "";

        const user_picked = (fieldname) =>
            !!(window.pc_stage && pc_stage.user_picked(frm, fieldname));

        // Set only a real change. A blank warehouse is null in a saved
        // document, and setting it to "" again marked the form dirty on
        // every refresh (after Save the form stayed "Not Saved", no Submit).
        const set_if_changed = async (fieldname, value) => {
            if ((frm.doc[fieldname] || "") !== (value || "")) {
                await frm.set_value(fieldname, value || "");
            }
        };

        const target_warehouse =
            stage_value("fg_warehouse") || defaults.target_warehouse || "";


        // Scrap: stage, Item Default, else the Company's Default Scrap
        // Warehouse (as ERPNext fills it on a new Work Order).
        const scrap_warehouse =
            stage_value("scrap_warehouse") ||
            defaults.scrap_warehouse ||
            defaults.company_scrap_warehouse ||
            "";


        // Without any default a warehouse is cleared only when this
        // script filled it (e.g. the previous item's default); a value
        // from ERPNext / Company defaults or the user stays. Clearing it
        // unconditionally emptied the Company Default Scrap Warehouse
        // ("Scrap Warehouse is required" for BOMs with scrap items).
        const auto = pc_work_order_auto_warehouses(frm);

        const fill = async (fieldname, value) => {
            const current = frm.doc[fieldname] || "";

            if (value) {
                await set_if_changed(fieldname, value);
                auto[fieldname] = value;
            } else if (current && current === auto[fieldname]) {
                await set_if_changed(fieldname, "");
                delete auto[fieldname];
            }
        };


        // ====================================================
        // TARGET WAREHOUSE
        //
        // Item Default.default_warehouse
        //      -> Work Order.fg_warehouse
        // ====================================================

        if (
            (force || !frm.doc.fg_warehouse) &&
            !user_picked("fg_warehouse")
        ) {

            await fill(
                "fg_warehouse",
                target_warehouse
            );
        }


        // ====================================================
        // SCRAP WAREHOUSE
        //
        // Item Default.custom_scrap_warehouse
        //      -> Work Order.scrap_warehouse
        // ====================================================

        if (
            (force || !frm.doc.scrap_warehouse) &&
            !user_picked("scrap_warehouse")
        ) {

            await fill(
                "scrap_warehouse",
                scrap_warehouse
            );
        }


    } catch (error) {

        console.error(
            "Perfect Craft: unable to fetch Work Order warehouses",
            error
        );
    }
}


// ============================================================
// WORK ORDER EVENTS
// ============================================================

frappe.ui.form.on(
    "Work Order",
    {

        // ----------------------------------------------------
        // Refresh
        // ----------------------------------------------------

        async refresh(frm) {

            if (
                frm.doc.docstatus !== 0
            ) {
                return;
            }


            if (
                !frm.doc.production_item ||
                !frm.doc.company
            ) {
                return;
            }


            /*
             * New Work Order:
             * Always use selected Item defaults.
             *
             * Existing Draft:
             * Only fill blank values.
             */
            await pc_fetch_work_order_warehouses(
                frm,
                frm.is_new()
            );
        },


        // ----------------------------------------------------
        // Production Item changed
        // ----------------------------------------------------

        async production_item(frm) {

            if (
                !frm.doc.production_item
            ) {

                await frm.set_value(
                    "fg_warehouse",
                    ""
                );

                await frm.set_value(
                    "scrap_warehouse",
                    ""
                );

                return;
            }


            /*
             * Item changed, therefore previous warehouses
             * must not remain.
             */
            await pc_fetch_work_order_warehouses(
                frm,
                true
            );
        },


        // ----------------------------------------------------
        // Company changed
        // ----------------------------------------------------

        async company(frm) {

            if (
                !frm.doc.production_item ||
                !frm.doc.company
            ) {
                return;
            }


            /*
             * Item Defaults are company-specific.
             */
            await pc_fetch_work_order_warehouses(
                frm,
                true
            );
        }

    }
);