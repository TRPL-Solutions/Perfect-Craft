// Copyright (c) 2026, TRPL Solutions and contributors
// For license information, please see license.txt

// pc_sf_link (Link filters on the masters; a Customer outside a newly selected Region is
// removed) comes from here:
// {% include "pc_production/pc_production/report/sales_filters_common.js" %}

frappe.query_reports["Sales Vs Recovery Report"] = {
	filters: [
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
			default: frappe.defaults.get_user_default("Company"),
			reqd: 1,
		},
		{
			fieldname: "from_date",
			label: __("From Date"),
			fieldtype: "Date",
			default: frappe.datetime.month_start(),
			reqd: 1,
		},
		{
			fieldname: "to_date",
			label: __("To Date"),
			fieldtype: "Date",
			default: frappe.datetime.month_end(),
			reqd: 1,
		},
		// Native Links on the masters (open, Advanced Search, Create a new by permission); the
		// options stay visible to report users who cannot read the masters (report_utils.
		// get_link_filter_options). Customer: searchable by A/C Code, only the Region's customers.
		pc_sf_link("sales_person", __("Sales Man"), "Sales Person"),
		pc_sf_link("territory", __("Region"), "Territory"),
		pc_sf_link("customer", __("Customer"), "Customer"),
		pc_sf_link("debtors_account", __("Debtors A/c."), "Account", {
			// Receivable accounts (and their groups) of the selected company.
			link_filters: () => {
				const company = frappe.query_report.get_filter_value("company");
				return company ? { company } : {};
			},
		}),
	],

	onload(report) {
		pc_sf_dropdowns(report);
		// Print preview / PDF of the rows and filters on screen (public/js/pc_report_print.bundle.js,
		// table: recovery_print_layout.html).
		pc_report_print.setup(report, {
			title: __("Sales Vs Recovery Report"),
			orientation: "Portrait",
			font_size: 8,
			filters: [
				["sales_person", "Sales Man"],
				["territory", "Region"],
				["customer", "Customer"],
				["debtors_account", "Debtors A/c."],
			],
		});
	},

	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (!data) return value;

		if (data.row_type === "sales_person" && column.fieldname === "customer_name") {
			return `<b style="color: var(--blue-600); text-decoration: underline;">${value}</b>`;
		}
		if (data.bold) {
			return `<b>${value}</b>`;
		}
		return value;
	},
};
