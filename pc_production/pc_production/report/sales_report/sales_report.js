// Copyright (c) 2026, TRPL Solutions and contributors
// For license information, please see license.txt

// Dependent Region -> City -> Area / Customer filters (pc_sf_link, pc_sf_on_change):
// {% include "pc_production/pc_production/report/sales_filters_common.js" %}

frappe.query_reports["Sales Report"] = {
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
			label: __("Date From"),
			fieldtype: "Date",
			default: frappe.datetime.month_start(),
			reqd: 1,
		},
		{
			fieldname: "to_date",
			label: __("Date To"),
			fieldtype: "Date",
			default: frappe.datetime.get_today(),
			reqd: 1,
		},
		{
			fieldname: "report_type",
			label: __("Report Type"),
			fieldtype: "Select",
			options: ["Summary", "Detail"],
			default: "Detail",
			reqd: 1,
		},
		{
			fieldname: "control_account",
			label: __("Control A/c."),
			fieldtype: "Link",
			options: "Account",
			get_query: () => ({
				filters: [
					["company", "=", frappe.query_report.get_filter_value("company")],
					["root_type", "=", "Asset"],
					["account_type", "in", ["Receivable", ""]],
				],
			}),
			on_change: () => pc_sales_report_set_title("control_account", "control_account_title", "Account", "account_name"),
		},
		{
			fieldname: "control_account_title",
			label: __("Control A/c. Title"),
			fieldtype: "Data",
			read_only: 1,
			on_change: () => {},
		},
		{
			fieldname: "territory",
			label: __("Region"),
			fieldtype: "Link",
			options: "Territory",
			// Drops a City / Area / Customer outside the new Region, then runs the report.
			on_change: (report) => pc_sf_on_change(report || frappe.query_report, "territory"),
		},
		// City: a Link on the City master (Address.city); Area: a Link on the Area master
		// (Address.custom_area). Both narrow to the selected Region (Area also to the City).
		pc_sf_link("city", __("City"), "City"),
		pc_sf_link("area", __("Area"), "Area"),
		// Brand: multi-select on the Brand master (Select All / Clear All); none ticked = every
		// brand. Filters the invoice lines and the brand columns of the Detail print.
		pc_sf_multi("brand", __("Brand"), "Brand"),
		{
			fieldname: "sales_person",
			label: __("Sales Man"),
			fieldtype: "Link",
			options: "Sales Person",
		},
		{
			fieldname: "customer",
			label: __("A/c. Code"),
			fieldtype: "Link",
			options: "Customer",
			// Searches the ID, name and A/C Code (the standard Customer search skips the A/C Code);
			// only customers of the selected Region, sub-regions included (report_utils).
			get_query: () => {
				const territory = frappe.query_report.get_filter_value("territory");
				const query = "pc_production.pc_production.report_utils.get_customer_link_options";
				// No empty filters: the dropdown would show a blank "Filtered by" line.
				return territory ? { query, filters: { territory } } : { query };
			},
			// Removed (with a message) when a new Region / City excludes it.
			pc_doctype: "Customer",
			// While a parent change prunes it, the report runs once at the end (pc_sf_on_change).
			on_change: () =>
				pc_sales_report_set_title(
					"customer",
					"customer_title",
					"Customer",
					"customer_name",
					!frappe.query_report.__pc_sf_busy
				),
		},
		{
			fieldname: "customer_title",
			label: __("Account Title"),
			fieldtype: "Data",
			read_only: 1,
			on_change: () => {},
		},
		{
			fieldname: "sort_by",
			label: __("Sort By"),
			fieldtype: "Select",
			options: ["Name", "Amount", "Date"],
			default: "Name",
		},
		{
			fieldname: "sort_order",
			label: __("Sorting Order"),
			fieldtype: "Select",
			options: ["Ascending", "Descending"],
			default: "Ascending",
		},
		{
			fieldname: "sales_basis",
			label: __("Sales Basis"),
			fieldtype: "Select",
			options: ["Net Sales", "Gross Sales"],
			default: "Net Sales",
		},
		{
			fieldname: "include_returns",
			label: __("Include Returns"),
			// Select, not Check: unchecked (0) filter values are never sent to the server.
			fieldtype: "Select",
			options: ["Yes", "No"],
			default: "Yes",
		},
	],

	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (!data) return value;

		if (data.row_type === "sales_person" && column.fieldname === "customer_name") {
			return `<b style="color: var(--blue-600); text-decoration: underline;">${value}</b>`;
		}
		if (data.row_type === "invoice_total" && column.fieldname === "item_name") {
			return `<div style="text-align: right;"><b>${value}</b></div>`;
		}
		if (data.bold) {
			return `<b>${value}</b>`;
		}
		return value;
	},

	onload(report) {
		pc_sf_dropdowns(report);
		// Restore titles when filters come pre-filled (route options / saved filters).
		pc_sales_report_set_title("control_account", "control_account_title", "Account", "account_name", false);
		pc_sales_report_set_title("customer", "customer_title", "Customer", "customer_name", false);

		// Print / PDF through the shared print engine (public/js/pc_report_print.bundle.js).
		// Summary has 8 columns and fits Portrait. Detail prints the daily sales sheet (a row per
		// invoice, quantities per brand and size, sales_report.html) from the server
		// (get_print_sheet, fetched when the preview opens): Landscape, on A3 when the brands do not
		// all fit side by side on A4.
		const is_detail = (ctx) => ctx.filters.report_type === "Detail";
		pc_report_print.setup(report, {
			title: (ctx) =>
				is_detail(ctx)
					? pc_sales_report_print_title(ctx.filters.from_date, ctx.filters.to_date)
					: __("Sales Report"),
			orientation: (ctx) => (is_detail(ctx) ? "Landscape" : "Portrait"),
			page_sizes: ["A4", "A3"],
			load: (ctx) =>
				is_detail(ctx)
					? frappe.xcall(
							"pc_production.pc_production.report.sales_report.sales_report.get_print_sheet",
							{ filters: ctx.filters }
					  )
					: null,
			key_columns: 6,
			font_size: 8,
			subtitle: (ctx) =>
				[
					__("Basis: {0}", [ctx.filters.sales_basis || __("Net Sales")]),
					["No", 0, "0"].includes(ctx.filters.include_returns)
						? __("Returns excluded")
						: __("Returns included"),
				].join("  ·  "),
			filters: [
				["control_account", "Control A/c."],
				["control_account_title", "Control A/c. Title"],
				["territory", "Region"],
				["city", "City"],
				["area", "Area"],
				["brand", "Brand"],
				["sales_person", "Sales Man"],
				["customer", "A/c. Code"],
				["customer_title", "Account Title"],
			],
		});
	},
};

// "DAILY SALES REPORT - NOVEMBER 2024" for dates within one month; across months
// "... - NOVEMBER - DECEMBER 2024" or "... - DECEMBER 2024 - JANUARY 2025"; one day "... - 2-DEC-2024".
function pc_sales_report_print_title(from_date, to_date) {
	const from = moment(from_date);
	const to = moment(to_date || from_date);
	let period;
	if (from.isSame(to, "day")) {
		period = from.format("D-MMM-YYYY");
	} else if (from.isSame(to, "month")) {
		period = from.format("MMMM YYYY");
	} else if (from.isSame(to, "year")) {
		period = `${from.format("MMMM")} - ${to.format("MMMM YYYY")}`;
	} else {
		period = `${from.format("MMMM YYYY")} - ${to.format("MMMM YYYY")}`;
	}
	return `${__("Daily Sales Report")} - ${period}`.toUpperCase();
}

function pc_sales_report_set_title(source, target, doctype, title_field, refresh = true) {
	const report = frappe.query_report;
	const name = report.get_filter_value(source);
	const apply = (title) => {
		report.get_filter(target).set_value(title || "");
		if (refresh) report.refresh();
	};

	if (!name) return apply("");

	frappe.db.get_value(doctype, name, title_field).then((r) => apply(r.message?.[title_field]));
}
