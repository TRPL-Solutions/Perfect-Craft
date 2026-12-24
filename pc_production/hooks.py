# app_name = "pc_production"
# app_title = "PC Production"
# app_publisher = "TRPL Solutions"
# app_description = "Perfect Craft Production Costing"
# app_email = "jaweriabibi098@gmail.com"
# app_license = "mit"


# auto_cancel_exempted_doctypes = [
#     "Purchase Invoice"
# ]


# fixtures = [

#     {
#         "dt": "Custom Field",
#         "filters": [
#             [
#                 "dt",
#                 "in",
#                 [
#                     "Stock Reconciliation",
#                     "Stock Reconciliation Item",
#                     "Delivery Trip",
#                 ],
#             ],
#             [
#                 "fieldname",
#                 "in",
#                 [
#                     "custom_expected_per_qty_amount",
#                     "custom_actual_qty",
#                     "custom_adjustment_per_qty",
#                     "custom_production_expenses",
#                     "custom_item_valuation_rate",
#                     "custom_transporter",
#                     "custom_supplier_name",
#                     "custom_address",
#                     "custom_gate_pass_date",
#                     "custom_remarks",
#                     "custom_delivery_charges",
#                     "custom_purchase_invoice",
#                 ],
#             ],
#         ],
#     },


#     # --------------------------------------------------------
#     # Purchase Invoice -> Gate Pass reference
#     # --------------------------------------------------------

#     {
#         "dt": "Custom Field",
#         "filters": [
#             [
#                 "dt",
#                 "=",
#                 "Purchase Invoice",
#             ],
#             [
#                 "fieldname",
#                 "=",
#                 "custom_gate_pass",
#             ],
#         ],
#     },


#     {
#         "dt": "Property Setter",
#         "filters": [
#             [
#                 "doc_type",
#                 "=",
#                 "Stock Reconciliation Item",
#             ],
#             [
#                 "field_name",
#                 "=",
#                 "valuation_rate",
#             ],
#             [
#                 "property",
#                 "=",
#                 "label",
#             ],
#         ],
#     },

# ]


# # ============================================================
# # DOCTYPE JS
# # ============================================================

# doctype_js = {

#     "Stock Entry":
#         "public/js/stock_entry.js",

#     "Stock Reconciliation":
#         "public/js/stock_reconciliation.js",

#     "BOM":
#         "pc_production/doctype/bom/bom.js",

#     # Same file contains both Delivery Note calculation
#     # and Delivery Trip total calculation.
#     "Delivery Note":
#         "pc_production/doctype/delivery_note/delivery_note.js",

#     "Delivery Trip":
#         "pc_production/doctype/delivery_note/delivery_note.js",

# }


# # ============================================================
# # OVERRIDE DOCTYPE CLASS
# # ============================================================

# override_doctype_class = {

#     "Stock Entry":
#         "pc_production.stock_entry.CustomStockEntry",

# }


# # ============================================================
# # DOCUMENT EVENTS
# # ============================================================

# doc_events = {


#     # --------------------------------------------------------
#     # Delivery Note
#     # --------------------------------------------------------

#     "Delivery Note": {

#         "before_validate":
#             "pc_production.pc_production.doctype.delivery_note.delivery_note.calculate_delivery_note_amount",

#         "before_update_after_submit":
#             "pc_production.pc_production.doctype.delivery_note.delivery_note.calculate_delivery_note_amount",

#     },


#     # --------------------------------------------------------
#     # Delivery Trip
#     # --------------------------------------------------------

#     "Delivery Trip": {

#         # Delivery Charges =
#         # sum of linked Delivery Note calculated amounts
#         "before_validate":
#             "pc_production.pc_production.doctype.delivery_note.delivery_note.calculate_delivery_trip_charges",


#         # Existing Purchase Invoice automation
#         "on_submit":
#             "pc_production.delivery_trip.create_purchase_invoice",

#         "on_cancel":
#             "pc_production.delivery_trip.cancel_purchase_invoice",

#         "on_trash":
#             "pc_production.delivery_trip.delete_purchase_invoice",

#     },


#     # --------------------------------------------------------
#     # Stock Entry
#     # --------------------------------------------------------

#     "Stock Entry": {

#         "before_validate":
#             "pc_production.stock_entry.apply_monthly_production_overhead"

#     },


#     # --------------------------------------------------------
#     # Stock Reconciliation
#     # --------------------------------------------------------

#     "Stock Reconciliation": {

#         "before_validate":
#             "pc_production.stock_reconciliation.apply_stock_reconciliation_calculation",

#         "before_submit":
#             "pc_production.stock_reconciliation.validate_stock_reconciliation",

#     },


#     # --------------------------------------------------------
#     # BOM
#     # --------------------------------------------------------

#     "BOM": {

#         "before_validate":
#             "pc_production.pc_production.doctype.bom.bom.sync_raw_material_and_scrap"

#     },

# }


# # ============================================================
# # PRINT FORMATS
# # ============================================================

# jinja = {

#     "methods": [

#         "pc_production.print_utils.get_sales_order_print_context",

#         "pc_production.print_utils.get_delivery_trip_print_context",

#         "pc_production.print_utils.get_gate_pass_print_context",

#         "pc_production.sales_invoice_print.get_sales_invoice_print_context",

#     ]

# }


# # ============================================================
# # AFTER MIGRATE
# # ============================================================

# after_migrate = [

#     # BOM schema
#     "pc_production.pc_production.doctype.bom.bom.after_migrate",

#     # Remove previous incorrect Delivery Stop customization
#     "pc_production.pc_production.doctype.delivery_note.delivery_note.after_migrate",

#     # Existing print formats
#     "pc_production.print_utils.ensure_sales_order_print_format",

#     "pc_production.print_utils.ensure_delivery_trip_print_format",

#     "pc_production.print_utils.ensure_gate_pass_print_format",

#     "pc_production.sales_invoice_print.ensure_sales_invoice_print_format",

# ]











app_name = "pc_production"
app_title = "PC Production"
app_publisher = "TRPL Solutions"
app_description = "Perfect Craft Production Costing"
app_email = "jaweriabibi098@gmail.com"
app_license = "mit"


auto_cancel_exempted_doctypes = [
    "Purchase Invoice"
]


fixtures = [
    {
        "dt": "Custom Field",
        "filters": [
            [
                "dt",
                "in",
                [
                    "Stock Reconciliation",
                    "Stock Reconciliation Item",
                    "Delivery Trip",
                ],
            ],
            [
                "fieldname",
                "in",
                [
                    "custom_expected_per_qty_amount",
                    "custom_actual_qty",
                    "custom_adjustment_per_qty",
                    "custom_production_expenses",
                    "custom_item_valuation_rate",
                    "custom_transporter",
                    "custom_supplier_name",
                    "custom_address",
                    "custom_gate_pass_date",
                    "custom_remarks",
                    "custom_delivery_charges",
                    "custom_purchase_invoice",
                ],
            ],
        ],
    },

    {
        "dt": "Custom Field",
        "filters": [
            ["dt", "=", "Purchase Invoice"],
            ["fieldname", "=", "custom_gate_pass"],
        ],
    },

    {
        "dt": "Custom Field",
        "filters": [
            ["dt", "=", "Landed Cost Voucher"],
            [
                "fieldname",
                "in",
                [
                    "custom_production",
                    "custom_production_section",
                    "custom_production_month",
                    "custom_production_column",
                    "custom_production_year",
                    "custom_production_section_2",
                    "custom_production_cost_center",
                    "custom_production_column_2",
                    # Read-only totals below the Vouchers and Receipt Items tables
                    "custom_vouchers_totals_section",
                    "custom_total_grand_total",
                    "custom_vouchers_totals_column",
                    "custom_vouchers_totals_column_2",
                    "custom_items_totals_section",
                    "custom_total_qty",
                    "custom_items_totals_column",
                    "custom_total_amount",
                    "custom_items_totals_column_2",
                    "custom_total_applicable_charges",
                ],
            ],
        ],
    },

    {
        "dt": "Property Setter",
        "filters": [
            ["doc_type", "=", "Stock Reconciliation Item"],
            ["field_name", "=", "valuation_rate"],
            ["property", "=", "label"],
        ],
    },
]


# Shared "Print Report" preview / PDF engine of the script reports. A bundle: bench build gives it
# a content-hashed file name, so browsers load the new version after every build.
app_include_js = [
    "pc_report_print.bundle.js",
    # City master: Link fields on City clean their spacing; Customer / Supplier quick entry City
    # picked from the master
    "pc_city.bundle.js",
]


doctype_js = {
    "Stock Entry": [
        "public/js/stock_entry.js",
        # Production Stage defaults (warehouses / cost center), also on Work Order
        "public/js/production_stage_defaults.js",
    ],
    "Stock Reconciliation": "public/js/stock_reconciliation.js",
    "BOM": [
        "pc_production/doctype/bom/bom.js",
        # Production Stage dropdown (enabled stages of the BOM's Company)
        "public/js/production_stage_defaults.js",
    ],

    "Delivery Note": [
        "pc_production/doctype/delivery_note/delivery_note.js",
        "public/js/uom_pricing_rule_fix.js",
    ],
    # Removes a row's UOM-specific Pricing Rule discount when its UOM changes
    "Quotation": "public/js/uom_pricing_rule_fix.js",
    "Sales Order": "public/js/uom_pricing_rule_fix.js",
    "Sales Invoice": "public/js/uom_pricing_rule_fix.js",
    "Delivery Trip":
        "pc_production/doctype/delivery_trip/delivery_trip.js",
    "Work Order": [
        "pc_production/doctype/work_order/work_order.js",
        "public/js/production_stage_defaults.js",
    ],
    # Production mode: fetches the month's Manufacture Stock Entries of a Cost Center
    "Landed Cost Voucher": "public/js/landed_cost_voucher.js",
}


override_doctype_class = {
    "Stock Entry":
        "pc_production.stock_entry.CustomStockEntry",
}

# Mixin on ERPNext's Item controller (not a replacement): keeps the auto Item
# Code as the name when Item Naming By = Naming Series
extend_doctype_class = {
    "Item": "pc_production.item_code.AutoItemCodeNaming",
    # City fields: clean spacing and the City master's spelling of an existing city before
    # Frappe's link check, which runs ahead of every document hook (pc_production/city.py)
    "Address": "pc_production.city.CityLinkNormalizer",
    "Area": "pc_production.city.CityLinkNormalizer",
    "Delivery Note": "pc_production.city.CityLinkNormalizer",
    "Monthly Sales Target": "pc_production.city.CityLinkNormalizer",
    "Lead": "pc_production.city.CityLinkNormalizer",
    "Opportunity": "pc_production.city.CityLinkNormalizer",
    "Warehouse": "pc_production.city.CityLinkNormalizer",
    "Tax Rule": "pc_production.city.CityLinkNormalizer",
}


doc_events = {

    # Auto Item Code: <Parent Group Abbr>-<Item Group Abbr>[-<Brand Short Name>]-<n>
    # (Brand segment left out without a Brand; added by a rename once one is set)
    "Item": {
        "before_insert": "pc_production.item_code.set_auto_item_code",
        "validate": "pc_production.item_code.validate_brand_in_item_code",
        "on_change": "pc_production.item_code.update_brand_in_item_code",
        "after_rename": "pc_production.item_code.clear_auto_flag_on_manual_rename",
    },
    "Item Group": {
        "validate": "pc_production.item_code.validate_item_group_abbreviation",
    },

    # Gate Pass: carton Delivery Charges + transport Purchase Invoice
    "Delivery Note": {
        "before_validate":
            "pc_production.pc_production.doctype.delivery_note.delivery_note.validate_carton_required",
        "validate": [
            "pc_production.pc_production.doctype.delivery_note.delivery_note.calculate_delivery_charges",
            "pc_production.pc_production.doctype.delivery_note.delivery_note.validate_transport_details",
        ],

        # Transport Purchase Invoice for Delivery Charges
        "before_submit":
            "pc_production.pc_production.doctype.delivery_note.delivery_note.validate_transport_invoice",
        "on_submit":
            "pc_production.pc_production.doctype.delivery_note.delivery_note.create_transport_purchase_invoice",
        "on_cancel":
            "pc_production.pc_production.doctype.delivery_note.delivery_note.cancel_transport_purchase_invoice",
        "on_trash":
            "pc_production.pc_production.doctype.delivery_note.delivery_note.delete_transport_purchase_invoice",
    },

    "Delivery Trip": {

        "before_validate":
            "pc_production.pc_production.doctype.delivery_trip.delivery_trip.calculate_delivery_charges",

        # Existing PI automation - unchanged
        "on_submit":
            "pc_production.delivery_trip.create_purchase_invoice",

        "on_cancel":
            "pc_production.delivery_trip.cancel_purchase_invoice",

        "on_trash":
            "pc_production.delivery_trip.delete_purchase_invoice",
    },

    # Production Stage (pc_production/production_stage.py): BOM -> Work Order -> Stock
    # Entry. BOM: stage mandatory (see "BOM" below). Work Order: stage from its BOM,
    # then the stage's warehouses before the Item Defaults (with a stage they only fill
    # what is still empty). Stock Entry: stage / Cost Center of the Work Order's stage,
    # before the overhead (which syncs the item rows).
    "Work Order": {
        "before_validate": [
            "pc_production.production_stage.inherit_bom_stage",
            "pc_production.production_stage.apply_stage_defaults",
            "pc_production.pc_production.doctype.work_order.work_order.set_work_order_warehouses",
            # A selected stage: enabled and configured for the Company
            "pc_production.production_stage.validate_work_order_stage",
        ],
    },

    "Stock Entry": {
        "before_validate": [
            "pc_production.production_stage.apply_stage_defaults",
            # A selected Cost Center: a ledger of the entry's Company
            "pc_production.production_stage.validate_stock_entry_cost_center",
            "pc_production.stock_entry.apply_monthly_production_overhead",
        ],
    },


    "Stock Reconciliation": {
        "before_validate":
            "pc_production.stock_reconciliation.apply_stock_reconciliation_calculation",

        "before_submit":
            "pc_production.stock_reconciliation.validate_stock_reconciliation",
    },


    "BOM": {
        "before_validate": [
            "pc_production.pc_production.doctype.bom.bom.sync_raw_material_and_scrap",
            # Production Stage mandatory (a submitted BOM made before the field may
            # get it by Update after Submit)
            "pc_production.production_stage.validate_bom_stage",
        ],
        "before_update_after_submit": "pc_production.production_stage.validate_bom_stage",
    },


    # Read-only totals of the Vouchers and Receipt Items tables (after ERPNext's
    # validate has distributed the charges)
    "Landed Cost Voucher": {
        "validate": "pc_production.landed_cost_voucher.set_totals",
    },
}


jinja = {
    "methods": [
        "pc_production.print_utils.get_sales_order_print_context",
        "pc_production.print_utils.get_delivery_trip_print_context",
        "pc_production.print_utils.get_gate_pass_print_context",
        "pc_production.sales_invoice_print.get_sales_invoice_print_context",
    ]
}


after_migrate = [

    # Portal "addresses" Web Form: City as a Link to the City master (re-applied after an
    # ERPNext update re-syncs the form)
    "pc_production.city.link_web_form_city_fields",

    # "pc_production.pc_production.doctype.bom.bom.after_migrate",

    "pc_production.pc_production.doctype.delivery_trip.delivery_trip.after_migrate",

    "pc_production.print_utils.ensure_sales_order_print_format",

    "pc_production.print_utils.ensure_delivery_trip_print_format",

    # "pc_production.print_utils.ensure_gate_pass_print_format",

    "pc_production.sales_invoice_print.ensure_sales_invoice_print_format",

    # Year master: 2020 up to next year
    "pc_production.pc_production.doctype.year.year.ensure_years",
]


# Adds next year to the Year master (idempotent, so a missed run is caught up)
scheduler_events = {
    "daily": [
        "pc_production.pc_production.doctype.year.year.ensure_years",
    ],
}