// Copyright (c) 2026, TRPL Solutions and contributors
// For license information, please see license.txt

// Region / City / Sales Officer wise carton sales over a continuous month range, for any region
// (the report name stays for existing links). Filters: sales_filters_common.js (pc_sf_*).
// {% include "pc_production/pc_production/report/sales_filters_common.js" %}

frappe.query_reports["Interior Sindh City Wise Sales"] = {
	filters: [
		...pc_sf_period_filters(),
		pc_sf_company_filter(),
		{
			fieldname: "report_view",
			label: __("Report View"),
			fieldtype: "Select",
			options: ["City Wise", "Region Wise", "Sales Officer Wise"],
			default: "City Wise",
			reqd: 1,
		},
		...pc_sf_all_multi(),
	],

	onload(report) {
		pc_sf_dropdowns(report);
		pc_sf_setup(report, { fields: ["brand", "territory", "sales_person", "item_group"] });
		const info = (ctx) => (ctx.data || []).find((r) => r && r.row_type === "total") || {};
		pc_report_print.setup(report, {
			title: (ctx) => info(ctx).report_title || __("City Wise Sales"),
			orientation: "Landscape",
			font_size: 8,
			subtitle: (ctx) => [__("Cartons"), info(ctx).scope].filter(Boolean).join("  ·  "),
			period: pc_sf_print_period,
			filters: pc_sf_print_filters(),
		});
	},

	formatter(value, row, column, data, default_formatter) {
		value = pc_sf_formatter(value, row, column, data, default_formatter);
		if (data && column.fieldname === "rank") return `<span class="text-muted">${value}</span>`;
		return value;
	},

	after_datatable_render(datatable) {
		pc_sf_add_styles();
		for (const column of datatable.getColumns()) {
			if (column.description) {
				$(datatable.wrapper).find(`.dt-cell--header-${column.colIndex}`).attr("title", column.description);
			}
		}
	},
};
