// Copyright (c) 2026, TRPL Solutions and contributors
// For license information, please see license.txt

// pc_cws_years comes from here; the dependent multi-select filters, defaults and "Reset to
// Defaults" from sales_filters_common.js (pc_sf_*).
{% include "pc_production/pc_production/report/city_wise_sales_report/city_wise_common.js" %}
// {% include "pc_production/pc_production/report/sales_filters_common.js" %}

const PC_YWS_MONTHS = [
	"January",
	"February",
	"March",
	"April",
	"May",
	"June",
	"July",
	"August",
	"September",
	"October",
	"November",
	"December",
];

frappe.query_reports["Year Wise Sale Summary"] = {
	filters: [
		// One continuous range: From Year + Month to To Year + Month (e.g. Jul 2025 - Jul 2026).
		{
			fieldname: "from_year",
			label: __("From Year"),
			fieldtype: "Select",
			options: pc_cws_years(),
			default: String(moment().subtract(1, "year").year()),
			reqd: 1,
		},
		{
			fieldname: "from_month",
			label: __("From Month"),
			fieldtype: "Select",
			options: PC_YWS_MONTHS,
			default: PC_YWS_MONTHS[moment().month()],
			reqd: 1,
		},
		{
			fieldname: "to_year",
			label: __("To Year"),
			fieldtype: "Select",
			options: pc_cws_years(),
			default: String(moment().year()),
			reqd: 1,
		},
		{
			fieldname: "to_month",
			label: __("To Month"),
			fieldtype: "Select",
			options: PC_YWS_MONTHS,
			default: PC_YWS_MONTHS[moment().month()],
			reqd: 1,
		},
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
			default: frappe.defaults.get_user_default("Company"),
			reqd: 1,
		},
		// One, several or all customers (searchable by A/C Code); Region -> City -> Customer and
		// Brand / Sub-Category -> SKU narrow each other.
		...pc_sf_common_multi(),
		// Dependent on Region / City like the other location filters.
		pc_sf_multi("area", __("Area"), "Area"),
	],

	onload(report) {
		pc_sf_dropdowns(report);
		pc_sf_setup(report, {
			fields: ["brand", "territory", "sales_person", "item_group"],
			// Same month last year to the current month, as the filters open.
			period_defaults: () => ({
				from_year: String(moment().subtract(1, "year").year()),
				from_month: PC_YWS_MONTHS[moment().month()],
				to_year: String(moment().year()),
				to_month: PC_YWS_MONTHS[moment().month()],
			}),
		});
		// Print preview / PDF of the rows and filters on screen (public/js/pc_report_print.bundle.js,
		// table: year_wise_sale_summary.html). Title, sales person and period come from the
		// TOTAL CTN row.
		const info = (ctx) => (ctx.data || []).find((r) => r && r.row_type === "total") || {};
		pc_report_print.setup(report, {
			title: (ctx) => info(ctx).report_title || __("BRAND WISE SALES"),
			// A Cartons and a % column per brand: Portrait for a few brands, else Landscape.
			orientation: "Auto",
			font_size: 8,
			subtitle: (ctx) => {
				const sp = info(ctx).sales_person;
				return [__("Cartons"), sp ? __("S/O: {0}", [sp]) : ""].filter(Boolean).join("  ·  ");
			},
			period: (filters, data) => {
				const row = (data || []).find((r) => r && r.row_type === "total") || {};
				const month = (name) => Math.max(PC_YWS_MONTHS.indexOf(name), 0);
				const from = moment({ year: cint(filters.from_year), month: month(filters.from_month), day: 1 });
				const to = moment({ year: cint(filters.to_year), month: month(filters.to_month), day: 1 }).endOf(
					"month"
				);
				return {
					from_date: from.format("YYYY-MM-DD"),
					to_date: to.format("YYYY-MM-DD"),
					label: row.period_label || `${from.format("MMM YYYY")} – ${to.format("MMM YYYY")}`,
				};
			},
			filters: [...pc_sf_print_filters(), ["area", "Area"]],
		});
	},

	formatter(value, row, column, data, default_formatter) {
		if (column.fieldtype === "Float" && value != null && value !== "") {
			// Whole cartons, averages included (a Float column never formats with 0 decimals).
			value = `<div style="text-align: right">${format_number(value, null, 0)}</div>`;
		} else {
			value = default_formatter(value, row, column, data);
		}
		if (data && data.bold) {
			value = `<b>${value}</b>`;
		}
		if (data && data.row_type && data.row_type !== "month") {
			value = `<span class="pc-sf-${data.row_type}">${value}</span>`;
		}
		return value;
	},

	after_datatable_render() {
		pc_sf_add_styles();
	},
};
