// Copyright (c) 2026, TRPL Solutions and contributors
// For license information, please see license.txt

// Monthly target vs achieved cartons per Sales Officer, Region or overall (Monthly Sales Target);
// City Wise: per Sales Officer and target city over the range, with the sales per Area.
// Filters: sales_filters_common.js (pc_sf_*).
// {% include "pc_production/pc_production/report/sales_filters_common.js" %}

frappe.query_reports["Sales Person Target Achievement"] = {
	filters: [
		...pc_sf_period_filters(),
		pc_sf_company_filter(),
		{
			fieldname: "report_view",
			label: __("Report View"),
			fieldtype: "Select",
			options: ["Sales Officer Wise", "Region Wise", "Overall", "City Wise"],
			default: "Sales Officer Wise",
			reqd: 1,
		},
		...pc_sf_common_multi(["sales_person", "territory", "city", "area"]),
	],

	onload(report) {
		pc_sf_dropdowns(report);
		pc_sf_setup(report, { fields: ["sales_person", "territory"] });
		pc_spta_add_actions(report);

		const info = (ctx) => (ctx.data || []).find((r) => r && r.report_title) || {};
		pc_report_print.setup(report, {
			title: (ctx) => info(ctx).report_title || __("Sales Officer Target Achievement"),
			orientation: "Portrait",
			font_size: 8.5,
			subtitle: __("Cartons"),
			period: pc_sf_print_period,
			filters: [
				["sales_person", "Sales Officer"],
				["territory", "Region"],
				["city", "City"],
				["area", "Area"],
				["report_view", "View"],
			],
		});
	},

	formatter(value, row, column, data, default_formatter) {
		// Block heading rows (S/O ..., REGION: ...) carry no figures: no "0.000" / "0%" under them.
		if (data && data.row_type === "heading" && !["month", "sales_person"].includes(column.fieldname)) return "";
		// City Wise: Area rows (sales only) indented under their city.
		if (data && data.row_type === "area" && column.fieldname === "area") {
			return `<span style="padding-left: 16px; color: var(--text-muted)">↳ ${default_formatter(value, row, column, data)}</span>`;
		}
		value = pc_sf_formatter(value, row, column, data, default_formatter);
		if (!data) return value;
		if (column.fieldname === "status" && data.status) {
			const status = String(data.status);
			const color = status.startsWith("Achieved")
				? "var(--green-600)"
				: status.startsWith("Not Achieved")
				? "var(--red-600)"
				: "var(--orange-600)";
			return `<span style="color: ${color}; font-weight: 600">${value}</span>`;
		}
		const tint = { target: "--blue-50", achieved: "--green-50", achievement_pct: "--green-50", excess: "--yellow-50", remaining: "--yellow-50" }[
			column.fieldname
		];
		if (tint && data.row_type !== "heading") {
			return `<div style="background: var(${tint}); margin: -4px -8px; padding: 4px 8px">${value}</div>`;
		}
		return value;
	},

	after_datatable_render() {
		pc_sf_add_styles();
	},
};

function pc_spta_method(name) {
	return `pc_production.pc_production.report.sales_person_target_achievement.sales_person_target_achievement.${name}`;
}

function pc_spta_add_actions(report) {
	const doctype = "Monthly Sales Target";
	const group = __("Monthly Targets");
	if (frappe.model.can_create(doctype) || frappe.model.can_write(doctype)) {
		report.page.add_inner_button(__("Set / Update Monthly Targets"), () => pc_spta_target_dialog(report), group);
	}
	if (frappe.model.can_read(doctype)) {
		report.page.add_inner_button(
			__("View Monthly Targets"),
			() => {
				const filters = { company: report.get_filter_value("company") };
				const officers = report.get_filter_value("sales_person") || [];
				if (officers.length === 1) filters.sales_person = officers[0];
				frappe.set_route("List", doctype, filters);
			},
			group
		);
		report.page.add_inner_button(
			__("Target History"),
			() => frappe.set_route("List", "Version", { ref_doctype: doctype }),
			group
		);
	}
}

function pc_spta_target_dialog(report) {
	const officers = report.get_filter_value("sales_person") || [];
	const regions = report.get_filter_value("territory") || [];
	const period = {
		from_month: report.get_filter_value("from_month"),
		from_year: report.get_filter_value("from_year"),
		to_month: report.get_filter_value("to_month"),
		to_year: report.get_filter_value("to_year"),
	};

	const dialog = new frappe.ui.Dialog({
		title: __("Set / Update Monthly Targets ({0} {1} – {2} {3})", [
			period.from_month,
			period.from_year,
			period.to_month,
			period.to_year,
		]),
		size: "large",
		fields: [
			{
				fieldname: "company",
				label: __("Company"),
				fieldtype: "Link",
				options: "Company",
				reqd: 1,
				default: report.get_filter_value("company"),
			},
			{ fieldtype: "Column Break" },
			{
				fieldname: "sales_person",
				label: __("Sales Officer"),
				fieldtype: "Link",
				options: "Sales Person",
				reqd: 1,
				default: officers.length === 1 ? officers[0] : "",
				get_query: () => ({ filters: { is_group: 0, enabled: 1 } }),
				onchange: () => load(),
			},
			{ fieldtype: "Column Break" },
			{
				fieldname: "territory",
				label: __("Region"),
				fieldtype: "Link",
				options: "Territory",
				default: regions.length === 1 ? regions[0] : "",
				description: __("Empty: a target for all of the officer's sales"),
				onchange: () => load(),
			},
			{ fieldtype: "Section Break", label: __("Target Cartons per Month (blank: unchanged)") },
			{
				fieldname: "targets",
				fieldtype: "Table",
				cannot_add_rows: true,
				cannot_delete_rows: true,
				in_place_edit: true,
				data: [],
				fields: [
					{ fieldname: "label", label: __("Month"), fieldtype: "Data", read_only: 1, in_list_view: 1 },
					{ fieldname: "target_qty", label: __("Target Cartons"), fieldtype: "Float", in_list_view: 1 },
					{ fieldname: "year", fieldtype: "Data", hidden: 1 },
					{ fieldname: "month", fieldtype: "Data", hidden: 1 },
				],
			},
		],
		primary_action_label: __("Save Targets"),
		primary_action(values) {
			frappe
				.call({
					method: pc_spta_method("save_month_targets"),
					args: {
						company: values.company,
						sales_person: values.sales_person,
						territory: values.territory || null,
						rows: (values.targets || []).map((r) => ({
							year: r.year,
							month: r.month,
							target_qty: r.target_qty,
						})),
					},
					freeze: true,
				})
				.then((r) => {
					const result = r.message || {};
					frappe.show_alert({
						message: __("Targets saved: {0} created, {1} updated", [result.created || 0, result.updated || 0]),
						indicator: "green",
					});
					dialog.hide();
					report.refresh();
				});
		},
	});

	function load() {
		const values = dialog.get_values(true);
		if (!values.company || !values.sales_person) return;
		frappe
			.call({
				method: pc_spta_method("get_month_targets"),
				args: { company: values.company, sales_person: values.sales_person, territory: values.territory || null, ...period },
			})
			.then((r) => {
				const field = dialog.fields_dict.targets;
				field.df.data = (r.message || []).map((row) => ({
					// City-wise targets: the total comes from their cities (change them in the target).
					label: row.city_wise ? `${row.label} (${__("city-wise: edit the target")})` : row.label,
					year: row.year,
					month: row.month,
					target_qty: row.target_qty,
				}));
				field.grid.refresh();
			});
	}

	dialog.show();
	load();
}
