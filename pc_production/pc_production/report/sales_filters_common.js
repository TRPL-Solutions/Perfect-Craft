// Copyright (c) 2026, TRPL Solutions and contributors. Keep this first line a comment: reports pull this file in through an include directive written as a JS comment (Frappe still expands it after the //).
// For license information, please see license.txt

// Common filters of the sales comparison reports (Customer Sales Comparison, Interior Sindh City
// Wise Sales, Year Wise Sale Summary, Sales Person Target Achievement), pulled in with an include
// directive. Function declarations only: the file is evaluated once per report that includes it.
//
// Period     From Month + From Year to To Month + To Year, ONE continuous range (report_utils.
//            get_month_range). Opens on January to the current month of the current year.
// Multi      MultiSelectList filters fed by report_utils.get_sales_filter_options with every
//            matching option, so the dropdown's own search, "Select All" and "Clear All" work
//            on all records. Empty = all records.
// Depends    Region -> City -> Customer / Area, Brand / Sub-Category -> SKU: a child lists only options
//            valid for its parents, and selections that a parent change makes invalid are removed
//            (with a message) before the report runs again.
// Defaults   Company and the Sales Report Settings defaults (Brand, Region, Sales Officer,
//            Sub-Category) are applied once, when the report opens; they stay editable, a refresh
//            never re-applies them, and "Reset to Defaults" restores them.

function pc_sf_option_method() {
	return "pc_production.pc_production.report_utils.get_sales_filter_options";
}

function pc_sf_months() {
	return [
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
}

function pc_sf_years() {
	const current = moment().year();
	const years = [];
	for (let year = current - 6; year <= current + 1; year++) years.push(String(year));
	return years;
}

// {child filter: [parent filters]}
function pc_sf_dependencies() {
	return { city: ["territory"], customer: ["territory", "city"], area: ["territory", "city"], sku: ["brand", "item_group"] };
}

// The period's opening values: January to the current month of the current year.
function pc_sf_period_defaults() {
	const months = pc_sf_months();
	return {
		from_month: months[0],
		from_year: String(moment().year()),
		to_month: months[moment().month()],
		to_year: String(moment().year()),
	};
}

function pc_sf_period_filters() {
	const defaults = pc_sf_period_defaults();
	const select = (fieldname, label, options) => ({
		fieldname,
		label,
		fieldtype: "Select",
		options,
		default: defaults[fieldname],
		reqd: 1,
	});
	return [
		select("from_month", __("From Month"), pc_sf_months()),
		select("from_year", __("From Year"), pc_sf_years()),
		select("to_month", __("To Month"), pc_sf_months()),
		select("to_year", __("To Year"), pc_sf_years()),
	];
}

function pc_sf_company_filter() {
	return {
		fieldname: "company",
		label: __("Company"),
		fieldtype: "Link",
		options: "Company",
		default: frappe.defaults.get_user_default("Company"),
		reqd: 1,
	};
}

function pc_sf_parent_args(fieldname) {
	const args = {};
	for (const parent of pc_sf_dependencies()[fieldname] || []) {
		const value = frappe.query_report.get_filter_value(parent);
		if (value && value.length) args[parent] = JSON.stringify(value);
	}
	return args;
}

function pc_sf_fetch_options(fieldname, doctype, txt) {
	return frappe
		.call({
			method: pc_sf_option_method(),
			args: { doctype, txt: txt || "", all: 1, ...pc_sf_parent_args(fieldname) },
		})
		.then((r) =>
			(r.message || []).map((option) =>
				typeof option === "string"
					? { value: option, description: "" }
					: { value: option.value, description: option.label || "" }
			)
		);
}

function pc_sf_multi(fieldname, label, doctype) {
	return {
		fieldname,
		label,
		fieldtype: "MultiSelectList",
		pc_doctype: doctype,
		get_data: (txt) => pc_sf_fetch_options(fieldname, doctype, txt),
		on_change: (report) => pc_sf_on_change(report || frappe.query_report, fieldname),
	};
}

// Region, City, Customer, Sales Officer, Brand, Sub-Category, SKU (only those in `include`).
// Area only when `include` names it (the reports that take every filter do not filter by Area).
function pc_sf_common_multi(include) {
	const area = pc_sf_multi("area", __("Area"), "Area");
	const all = [
		pc_sf_multi("territory", __("Region"), "Territory"),
		pc_sf_multi("city", __("City"), "City"),
		...(include && include.includes("area") ? [area] : []),
		pc_sf_multi("customer", __("Customer"), "Customer"),
		pc_sf_multi("sales_person", __("Sales Officer"), "Sales Person"),
		pc_sf_multi("brand", __("Brand"), "Brand"),
		pc_sf_multi("item_group", __("Sub-Category (Item Group)"), "Item Group"),
		pc_sf_multi("sku", __("SKU"), "SKU"),
	];
	return include ? all.filter((df) => include.includes(df.fieldname)) : all;
}

// A filter changed: drop child selections its new value made invalid, then run the report once.
function pc_sf_on_change(report, fieldname) {
	if (report._no_refresh || report.__pc_sf_busy) return;
	report.__pc_sf_busy = true;
	pc_sf_prune_children(report, fieldname)
		.catch(() => null)
		.then(() => {
			report.__pc_sf_busy = false;
			report.refresh();
		});
}

function pc_sf_prune_children(report, fieldname) {
	const deps = pc_sf_dependencies();
	const children = Object.keys(deps).filter((child) => deps[child].includes(fieldname));
	let chain = Promise.resolve();
	for (const child of children) {
		const filter = report.get_filter(child);
		const selected = (filter && filter.get_value()) || [];
		if (!selected.length) continue;
		chain = chain
			.then(() => pc_sf_fetch_options(child, filter.df.pc_doctype, ""))
			.then((options) => {
				const valid = new Set(options.map((o) => o.value));
				const kept = selected.filter((value) => valid.has(value));
				if (kept.length === selected.length) return;
				const removed = selected.filter((value) => !valid.has(value));
				frappe.show_alert({
					message: __("{0}: removed {1} (not in the selected {2})", [
						__(filter.df.label),
						removed.join(", "),
						deps[child].map((p) => __(report.get_filter(p).df.label)).join(" / "),
					]),
					indicator: "orange",
				});
				return Promise.resolve(filter.set_value(kept)).then(() =>
					// A pruned City can in turn invalidate Customers.
					pc_sf_prune_children(report, child)
				);
			});
	}
	return chain;
}

// opts: fields (filters that take Sales Report Settings defaults, e.g. ["brand", "territory"]),
// period_defaults (fn -> {from_month, from_year, to_month, to_year} for Reset; default
// pc_sf_period_defaults).
function pc_sf_setup(report, opts) {
	opts = opts || {};
	const fields = opts.fields || [];
	report.__pc_sf_period_defaults = opts.period_defaults || pc_sf_period_defaults;

	report.page.add_inner_button(__("Reset to Defaults"), () => pc_sf_apply_defaults(report, fields, true));

	// Once per page, and only into filters still empty (route options, e.g. from a link, win).
	if (!report.__pc_sf_defaults_loaded) {
		report.__pc_sf_defaults_loaded = true;
		pc_sf_apply_defaults(report, fields, false);
	}
}

function pc_sf_apply_defaults(report, fields, reset) {
	return frappe.call("pc_production.pc_production.report_utils.get_report_defaults").then((r) => {
		const defaults = r.message || {};
		const values = {};

		if (reset) {
			Object.assign(values, (report.__pc_sf_period_defaults || pc_sf_period_defaults)());
			for (const filter of report.filters || []) {
				if (filter.df.fieldtype === "MultiSelectList") values[filter.df.fieldname] = [];
			}
		}
		const company = report.get_filter("company");
		if (company && defaults.company && (reset || !company.get_value())) {
			values.company = defaults.company;
		}
		for (const fieldname of fields) {
			const filter = report.get_filter(fieldname);
			if (!filter) continue;
			const current = filter.get_value() || [];
			if (reset || !current.length) values[fieldname] = defaults[fieldname] || [];
		}

		// Only what actually changes; one refresh at the end.
		const changed = {};
		for (const [fieldname, value] of Object.entries(values)) {
			const filter = report.get_filter(fieldname);
			if (!filter) continue;
			if (JSON.stringify(filter.get_value() || (Array.isArray(value) ? [] : "")) !== JSON.stringify(value)) {
				changed[fieldname] = value;
			}
		}
		if (!Object.keys(changed).length) {
			if (reset) report.refresh();
			return;
		}
		report.__pc_sf_busy = true;
		report.set_filter_value(changed);
		report.__pc_sf_busy = false;
		report.refresh();
	});
}

// Whole numbers on screen for Float columns with precision 0, bold summary rows, red negatives.
function pc_sf_formatter(value, row, column, data, default_formatter) {
	const raw = value;
	if (column.fieldtype === "Float" && column.precision === 0 && value != null && value !== "") {
		value = `<div style="text-align: right">${format_number(value, null, 0)}</div>`;
	} else {
		value = default_formatter(value, row, column, data);
	}
	if (!data) return value;
	if (typeof raw === "number" && raw < 0 && (column.fieldtype === "Float" || column.fieldtype === "Percent")) {
		value = `<span style="color: var(--red-600)">${value}</span>`;
	}
	if (data.bold) value = `<b>${value}</b>`;
	if (data.row_type && data.row_type !== "line") {
		value = `<span class="pc-sf-${data.row_type}">${value}</span>`;
	}
	return value;
}

function pc_sf_add_styles() {
	if (document.getElementById("pc-sf-styles")) return;
	$("<style id='pc-sf-styles'>")
		.text(
			`.dt-row:has(.pc-sf-total) .dt-cell { background-color: var(--subtle-fg); font-weight: 600;
				border-top: 2px solid var(--border-color); }
			.dt-row:has(.pc-sf-average) .dt-cell, .dt-row:has(.pc-sf-max) .dt-cell,
			.dt-row:has(.pc-sf-min) .dt-cell { background-color: var(--subtle-accent); font-weight: 600; }
			.dt-row:has(.pc-sf-heading) .dt-cell { background-color: var(--control-bg); font-weight: 700; }`
		)
		.appendTo(document.head);
}

// Filters listed in the print header (pc_report_print config.filters).
function pc_sf_print_filters() {
	return [
		["territory", "Region"],
		["city", "City"],
		["customer", "Customer"],
		["sales_person", "Sales Officer"],
		["brand", "Brand"],
		["item_group", "Sub-Category"],
		["sku", "SKU"],
	];
}

// Print period from the From / To Month + Year filters.
function pc_sf_print_period(filters, data) {
	const months = pc_sf_months();
	const index = (name) => Math.max(months.indexOf(name), 0);
	const from = moment({ year: cint(filters.from_year), month: index(filters.from_month), day: 1 });
	const to = moment({ year: cint(filters.to_year), month: index(filters.to_month), day: 1 }).endOf("month");
	const info = (data || []).find((r) => r && r.report_title) || {};
	return {
		from_date: from.format("YYYY-MM-DD"),
		to_date: to.format("YYYY-MM-DD"),
		label: info.period_label || `${from.format("MMM YYYY")} – ${to.format("MMM YYYY")}`,
	};
}
