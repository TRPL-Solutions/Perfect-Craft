// Copyright (c) 2026, TRPL Solutions and contributors
// For license information, please see license.txt

// pc_sf_* (period, company, dependent multi-select filters, defaults, formatter, print helpers).
// {% include "pc_production/pc_production/report/sales_filters_common.js" %}

frappe.query_reports["Customer Sales Comparison"] = {
	filters: [
		...pc_sf_period_filters(),
		pc_sf_company_filter(),
		{
			fieldname: "report_view",
			label: __("Report View"),
			fieldtype: "Select",
			options: ["Customer Wise", "Customer & Brand Wise", "Region Customer Performance"],
			default: "Customer Wise",
			reqd: 1,
		},
		...pc_sf_all_multi(),
	],

	onload(report) {
		pc_sf_dropdowns(report);
		pc_sf_setup(report, { fields: ["brand", "territory", "sales_person", "item_group"] });
		// Print preview / PDF of the rows and filters on screen (public/js/pc_report_print.bundle.js,
		// table: customer_sales_comparison.html). Title, period and scope come from the TOTAL CTN row.
		const info = (ctx) => (ctx.data || []).find((r) => r && r.row_type === "total") || {};
		pc_report_print.setup(report, {
			title: (ctx) => info(ctx).report_title || __("Customer Sales Comparison"),
			// One column per customer / region: Portrait when they fit at 8pt, else Landscape
			// (and column parts with the Month column repeated when even that is too narrow).
			orientation: "Auto",
			font_size: 8,
			subtitle: (ctx) => [__("Cartons"), info(ctx).scope].filter(Boolean).join("  ·  "),
			period: pc_sf_print_period,
			filters: pc_sf_print_filters(),
		});
	},

	formatter: pc_sf_formatter,

	after_datatable_render() {
		pc_sf_add_styles();
	},
};
