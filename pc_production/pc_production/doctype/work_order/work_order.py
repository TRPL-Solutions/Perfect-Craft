import frappe
from frappe import _


# ============================================================
# ITEM WAREHOUSE DEFAULTS
# ============================================================

@frappe.whitelist()
def get_item_warehouse_defaults(item_code=None, company=None):
    """
    Get Work Order warehouse defaults from Production Item.

    Item Default:
        default_warehouse
            -> Work Order Target Warehouse

        custom_scrap_warehouse
            -> Work Order Scrap Warehouse
    """

    if not item_code or not company:
        return {
            "target_warehouse": None,
            "scrap_warehouse": None,
            "company_scrap_warehouse": None,
        }

    # Form fallback for the Scrap Warehouse (not used by the
    # server hook below for Item Defaults).
    company_scrap_warehouse = get_company_scrap_warehouse(company)


    item_default = frappe.db.get_value(
        "Item Default",
        {
            "parent": item_code,
            "parenttype": "Item",
            "company": company,
        },
        [
            "default_warehouse",
            "custom_scrap_warehouse",
        ],
        as_dict=True,
    )


    if not item_default:
        return {
            "target_warehouse": None,
            "scrap_warehouse": None,
            "company_scrap_warehouse": company_scrap_warehouse,
        }


    return {
        "target_warehouse": item_default.default_warehouse,
        "scrap_warehouse": item_default.custom_scrap_warehouse,
        "company_scrap_warehouse": company_scrap_warehouse,
    }


def get_company_scrap_warehouse(company):
    """
    Company > Default Scrap Warehouse (ERPNext setting) when it is a
    usable warehouse of that company: not a group, not disabled.
    """

    warehouse = frappe.get_cached_value(
        "Company", company, "default_scrap_warehouse"
    )

    if not warehouse:
        return None

    record = frappe.db.get_value(
        "Warehouse",
        warehouse,
        ["company", "is_group", "disabled"],
        as_dict=True,
    )

    if (
        not record
        or record.company != company
        or record.is_group
        or record.disabled
    ):
        return None

    return warehouse


# ============================================================
# WORK ORDER AUTO FETCH
# ============================================================

def set_work_order_warehouses(doc, method=None):
    """
    Automatically set Target Warehouse and Scrap Warehouse
    from the selected Production Item's Item Defaults.

    On a new Work Order:
        Item Default.default_warehouse
            -> fg_warehouse

        Item Default.custom_scrap_warehouse
            -> scrap_warehouse

    On an existing Work Order:
        only fill a warehouse if it is blank, so an intentional
        manual override is not overwritten on every save.

    With a Production Stage (custom_production_stage):
        the stage's defaults come first (pc_production/production_stage.py
        runs before this hook) and Item Defaults only fill what is still
        blank, on new Work Orders too.
    """

    if not doc.production_item or not doc.company:
        return


    defaults = get_item_warehouse_defaults(
        item_code=doc.production_item,
        company=doc.company,
    )


    target_warehouse = defaults.get(
        "target_warehouse"
    )

    scrap_warehouse = defaults.get(
        "scrap_warehouse"
    )


    # ========================================================
    # TARGET WAREHOUSE
    # ========================================================

    has_stage = bool(doc.get("custom_production_stage"))

    if (doc.is_new() and not has_stage) or not doc.fg_warehouse:
        if target_warehouse:
            doc.fg_warehouse = target_warehouse


    # ========================================================
    # SCRAP WAREHOUSE
    # ========================================================

    if (doc.is_new() and not has_stage) or not doc.scrap_warehouse:
        if scrap_warehouse:
            doc.scrap_warehouse = scrap_warehouse


    # ========================================================
    # SCRAP WAREHOUSE FALLBACK
    #
    # A BOM with scrap items needs a Scrap Warehouse (the form
    # makes it mandatory). Still empty after the stage and Item
    # Defaults: the Company's Default Scrap Warehouse, as ERPNext
    # pre-fills it on a new Work Order form.
    # ========================================================

    if (
        not doc.scrap_warehouse
        and doc.docstatus == 0
        and doc.bom_no
        and bom_has_scrap_items(doc.bom_no)
    ):
        company_scrap_warehouse = get_company_scrap_warehouse(doc.company)

        if company_scrap_warehouse:
            doc.scrap_warehouse = company_scrap_warehouse


def bom_has_scrap_items(bom_no):
    """Same rule as ERPNext's check_if_scrap_warehouse_mandatory."""

    from erpnext.manufacturing.doctype.work_order.work_order import (
        check_if_scrap_warehouse_mandatory,
    )

    return check_if_scrap_warehouse_mandatory(bom_no).get(
        "set_scrap_wh_mandatory"
    )