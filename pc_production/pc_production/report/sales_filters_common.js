// Copyright (c) 2026, TRPL Solutions and contributors. Keep this first line a comment: reports pull this file in through an include directive written as a JS comment (Frappe still expands it after the //).
// For license information, please see license.txt

// Common filters of the sales reports, pulled in with an include directive: the sales comparison
// reports (Customer Sales Comparison, Interior Sindh City Wise Sales, Year Wise Sale Summary,
// Sales Person Target Achievement), the reports built on city_wise_common.js, SKU Wise Sales
// Analysis, Sales Report, Recovery Report and Sales Vs Recovery Report. Function declarations
// only: the file is evaluated once per report that includes it (twice is harmless).
//
// Period     From Month + From Year to To Month + To Year, ONE continuous range (report_utils.
//            get_month_range). Opens on January to the current month of the current year.
// Multi      MultiSelectList filters fed by report_utils.get_sales_filter_options with every
//            matching option, so the dropdown's own search, "Select All" and "Clear All" work
//            on all records. Empty = all records. On a master: "Advanced Search" and "Create a
//            new" (pc_sf_enhance_multi). Options follow the user's read permissions.
// Single     pc_sf_link: a native Link on the master (open, Advanced Search, Create a new) for
//            filters that take one value; pc_sf_single (Autocomplete) where there is no master (City).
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

// The parent filters' current values (only those the report has and that are set). A Link /
// Autocomplete parent holds one name, a MultiSelectList several: both go as a JSON list.
function pc_sf_parent_args(fieldname) {
	const args = {};
	for (const parent of pc_sf_dependencies()[fieldname] || []) {
		const value = pc_sf_values(frappe.query_report.get_filter_value(parent, false));
		if (value.length) args[parent] = JSON.stringify(value);
	}
	return args;
}

// A filter value as a list: MultiSelectList [..], Link / Autocomplete "name" or "".
function pc_sf_values(value) {
	if (Array.isArray(value)) return value.filter(Boolean);
	return value ? [value] : [];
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
		get_data: (txt) => {
			pc_sf_enhance_multi(fieldname);
			return pc_sf_fetch_options(fieldname, doctype, txt).then((options) => {
				// Once the control has listed them: the whole dropdown in view (actions, footer).
				setTimeout(() => pc_sf_reveal_dropdown(fieldname), 0);
				return options;
			});
		},
		on_change: (report) => pc_sf_on_change(report || frappe.query_report, fieldname),
	};
}

// Master actions of a multi-select filter, laid out like a native Link dropdown: the records,
// then "Create a new <master>" (only for users who may create it) and "Advanced Search" (Frappe's
// Select dialog over the same options) as full-width rows with their icons, then the "Select All"
// / "Clear All" footer. The records scroll on their own, so the actions stay in view. Added when
// the dropdown first opens or by pc_sf_dropdowns (the MultiSelectList control has no hook for
// them). City has no master: no actions. The search text is cleared when the dropdown closes, so
// it reopens on every option. Arrow keys move from the records onto the actions, Enter runs one.
function pc_sf_enhance_multi(fieldname) {
	const report = frappe.query_report;
	const filter = report && report.get_filter(fieldname, false);
	if (!filter || !filter.$list_wrapper || filter.__pc_sf_enhanced) return;
	filter.__pc_sf_enhanced = true;
	pc_sf_dropdown_style();
	const $wrapper = filter.$list_wrapper.addClass("pc-sf-multi");
	// Room for the dropdown is judged against the window (Bootstrap's default, the scroll parent,
	// keeps it below the field even with no room there once the page has scrolled).
	$wrapper.find('[data-toggle="dropdown"]').attr("data-boundary", "viewport");
	$wrapper.on("hidden.bs.dropdown", () => {
		filter.$filter_input.val("");
		$wrapper.find(".pc-sf-action").removeClass("highlighted");
	});
	$wrapper.find(".select-all-options").closest("li").addClass("pc-sf-footer");

	const doctype = filter.df.pc_doctype;
	if (!doctype || !(frappe.boot.user.can_read || []).includes(doctype)) return;

	const $actions = $(`<div class="pc-sf-actions"></div>`);
	const action = (cls, icon, label, run) =>
		$(`<li class="pc-sf-action ${cls}" role="option"></li>`)
			.append(
				$(`<span class="link-option"></span>`)
					.html(frappe.utils.icon(icon, "sm", "", "margin-right: 5px;"))
					.append(document.createTextNode(" " + label))
			)
			.on("mousedown", (e) => e.preventDefault())
			.on("click", () => {
				$wrapper.find('[data-toggle="dropdown"]').dropdown("hide");
				run();
			})
			.appendTo($actions);
	if (frappe.model.can_create(doctype)) {
		action("pc-sf-create-new", "plus", __("Create a new {0}", [__(doctype)]), () =>
			pc_sf_create_new(report, fieldname)
		);
	}
	action("pc-sf-advanced-search", "search", __("Advanced Search"), () =>
		pc_sf_advanced_search(report, fieldname)
	);
	$wrapper.find(".selectable-items").after($actions);

	// Keyboard: past the last record onto the actions, and back; Enter runs the highlighted one.
	filter.$filter_input.get(0).addEventListener(
		"keydown",
		(e) => {
			if (!["ArrowDown", "ArrowUp", "Enter"].includes(e.key)) return;
			const $rows = $actions.children();
			const at = $rows.index($rows.filter(".highlighted"));
			const $items = $wrapper.find(".selectable-item");
			const on_last = !$items.length || $items.last().hasClass("highlighted");
			const move = (index) => {
				$rows.removeClass("highlighted");
				$items.removeClass("highlighted");
				filter._$last_highlighted = null;
				if (index < 0) return;
				const row = $rows.eq(index).addClass("highlighted")[0];
				row.scrollIntoView({ block: "nearest" });
			};
			if (at < 0 && !(e.key === "ArrowDown" && on_last)) return;
			e.preventDefault();
			e.stopImmediatePropagation();
			if (e.key === "Enter") return $rows.eq(at).trigger("click");
			if (at < 0) return move(0);
			if (e.key === "ArrowDown") return move(Math.min(at + 1, $rows.length - 1));
			if (at > 0) return move(at - 1);
			// Up from the first action: back onto the last record.
			move(-1);
			filter.highlighted = $items.length;
			filter.highlight_item(-1);
		},
		true
	);
}

// The report's filter dropdowns, made alike (call from the report's onload): Link filters without
// Frappe's "Filtered by" line (the narrowing itself stays in the query), multi-select filters with
// their master actions. Report filters only; Frappe's controls stay as they are elsewhere.
function pc_sf_dropdowns(report) {
	pc_sf_dropdown_style();
	for (const filter of report.filters || []) {
		if (filter.df.fieldtype === "Link") pc_sf_clean_link(filter);
		if (filter.df.fieldtype === "MultiSelectList") pc_sf_enhance_multi(filter.df.fieldname);
	}
}

// A Link filter's dropdown without the "Filtered by: ..." row Frappe adds when the query has
// filters: the list of this control's Awesomplete is set through a setter that leaves it out.
function pc_sf_clean_link(filter) {
	const awesomplete = filter && filter.awesomplete;
	if (!awesomplete || awesomplete.__pc_sf_clean) return;
	let proto = Object.getPrototypeOf(awesomplete);
	let descriptor;
	while (proto && !(descriptor = Object.getOwnPropertyDescriptor(proto, "list"))) {
		proto = Object.getPrototypeOf(proto);
	}
	if (!descriptor || !descriptor.set) return;
	awesomplete.__pc_sf_clean = true;
	Object.defineProperty(awesomplete, "list", {
		configurable: true,
		set(list) {
			if (Array.isArray(list)) {
				const description = "filter_description__link_option";
				list = list.filter((item) => !(item && item.value === description));
			}
			descriptor.set.call(this, list);
		},
	});
}

// Multi-select dropdowns styled like the native Link dropdown (Awesomplete): same spacing, option
// padding, radius, hover, typography and widths; theme variables only (light and dark).
function pc_sf_dropdown_style() {
	if (document.getElementById("pc-sf-dropdown-style")) return;
	$(`<style id="pc-sf-dropdown-style"></style>`)
		.text(
			`.multiselect-list.pc-sf-multi .dropdown-menu { padding: var(--padding-xs); min-width: 250px;
				scroll-margin-bottom: var(--margin-md);
				border-radius: var(--radius); box-shadow: var(--shadow-md); border: 1px solid var(--border-color); }
			.multiselect-list.pc-sf-multi ul { min-width: 250px; }
			.multiselect-list.pc-sf-multi .dropdown-input-wrapper { padding: 0 0 var(--padding-xs); }
			.multiselect-list.pc-sf-multi .selectable-items { max-height: min(40vh, 220px); }
			.multiselect-list.pc-sf-multi .selectable-item,
			.multiselect-list.pc-sf-multi .selectable-items > li.text-muted,
			.multiselect-list.pc-sf-multi .pc-sf-action { padding: var(--padding-sm); border-radius: var(--radius);
				font-size: var(--text-sm); line-height: 1.5; color: var(--text-color); }
			.multiselect-list.pc-sf-multi .selectable-items > li.text-muted { color: var(--text-muted); }
			.multiselect-list.pc-sf-multi .selectable-item:not(:last-child) { margin-bottom: var(--margin-xs); }
			.multiselect-list.pc-sf-multi .selectable-item > div:first-child { min-width: 0; overflow-wrap: anywhere; }
			.multiselect-list.pc-sf-multi .selectable-item strong { font-weight: 600; }
			.multiselect-list.pc-sf-multi .selectable-item .small { color: var(--text-muted); font-size: var(--text-xs); }
			.multiselect-list.pc-sf-multi .selectable-item .multiselect-check { flex-shrink: 0; }
			.multiselect-list.pc-sf-multi .selectable-item:hover,
			.multiselect-list.pc-sf-multi .selectable-item.highlighted,
			.multiselect-list.pc-sf-multi .pc-sf-action:hover,
			.multiselect-list.pc-sf-multi .pc-sf-action.highlighted { background-color: var(--awesomplete-hover-bg); }
			.multiselect-list.pc-sf-multi .selectable-item.selected { background-color: var(--yellow-highlight-color); }
			.multiselect-list.pc-sf-multi .pc-sf-actions { border-top: 1px solid var(--border-color);
				margin-top: var(--margin-xs); padding-top: var(--padding-xs); }
			.multiselect-list.pc-sf-multi .pc-sf-action { cursor: pointer; display: block; white-space: nowrap;
				overflow: hidden; text-overflow: ellipsis; }
			.multiselect-list.pc-sf-multi .pc-sf-action:not(:last-child) { margin-bottom: var(--margin-xs); }
			.multiselect-list.pc-sf-multi .pc-sf-action .link-option { font-weight: normal; color: var(--text-color); }
			.multiselect-list.pc-sf-multi .pc-sf-footer { border-top: 1px solid var(--border-color);
				margin-top: var(--margin-xs); padding: var(--padding-sm) 0 var(--padding-xs); }
			@media (max-width: 767px) {
				.multiselect-list.pc-sf-multi .selectable-items { max-height: min(28vh, 180px); }
				.multiselect-list.pc-sf-multi .dropdown-menu { scroll-margin-bottom: 80px; }
			}`
		)
		.appendTo(document.head);
}

// An open multi-select dropdown placed again once its records are listed (Bootstrap placed it
// while it was still empty, so it opens upward when there is no room below), then scrolled into
// view if it still runs past the window (or under the mobile tab bar: scroll-margin-bottom).
function pc_sf_reveal_dropdown(fieldname) {
	const filter = frappe.query_report && frappe.query_report.get_filter(fieldname, false);
	const $wrapper = filter && filter.$list_wrapper;
	const menu = $wrapper && $wrapper.find(".dropdown-menu.show")[0];
	if (!menu) return;
	$wrapper.find('[data-toggle="dropdown"]').dropdown("update");
	if (menu.scrollIntoView) menu.scrollIntoView({ block: "nearest" });
}

// Add names to a multi-select filter's selection; its change runs the report (and prunes).
function pc_sf_add_to_multi(report, fieldname, names) {
	const filter = report.get_filter(fieldname, false);
	if (!filter || !names.length) return;
	const values = pc_sf_values(filter.get_value());
	const merged = values.concat(names.filter((name) => !values.includes(name)));
	if (merged.length !== values.length) filter.set_value(merged);
}

function pc_sf_advanced_search(report, fieldname) {
	const filter = report.get_filter(fieldname);
	const doctype = filter.df.pc_doctype;
	const query = "pc_production.pc_production.report_utils.get_link_filter_options";
	const dialog = new frappe.ui.form.MultiSelectDialog({
		doctype,
		target: {},
		setters: {},
		columns: ["name", "description"],
		primary_action_label: __("Add Selected"),
		// Parent filters as JSON lists: the dialog sends a list value as [operator, value].
		get_query: () => ({ query, filters: pc_sf_parent_args(fieldname) }),
		action(selections) {
			dialog.dialog.hide();
			pc_sf_add_to_multi(report, fieldname, selections || []);
		},
	});
	// The dialog offers "Make <doctype>" to everyone: only to users who may create the master.
	const hide_make = () => {
		if (!dialog.dialog) return setTimeout(hide_make, 100);
		if (!frappe.model.can_create(doctype)) dialog.dialog.get_secondary_btn().addClass("hide");
	};
	hide_make();
	return dialog;
}

// Same as a Link filter's "Create a new": Frappe's Quick Entry (or the full form where the master
// has none), with the search text as the name; once saved, the record is added to the selection.
function pc_sf_create_new(report, fieldname) {
	const filter = report.get_filter(fieldname);
	frappe.route_options = { name_field: filter.$filter_input.val() || "" };
	return frappe.ui.form.make_quick_entry(filter.df.pc_doctype, (doc) =>
		pc_sf_add_to_multi(report, fieldname, [doc.name])
	);
}

// Single-select counterpart of pc_sf_multi, for reports whose server takes one value (e.g. the
// Sales Report's City and Area): an Autocomplete that lists the options on focus, searches on
// the server as the user types, narrows by the parent filters and prunes its children.
// Autocomplete shows an option's label and description, not its value: description=1 makes the
// server send {value, label: value, description: e.g. "A/C Code · name"}.
function pc_sf_single(fieldname, label, doctype, extra) {
	return Object.assign(
		{
			fieldname,
			label,
			fieldtype: "Autocomplete",
			pc_doctype: doctype,
			get_query: () => ({
				query: pc_sf_option_method(),
				params: { doctype, description: 1, ...pc_sf_parent_args(fieldname) },
			}),
			on_change: (report) => pc_sf_on_change(report || frappe.query_report, fieldname),
		},
		extra || {}
	);
}

// Native Link filter on a master (Customer, Region, Area, Sales Person, ...): the standard
// dropdown with the record's open arrow, "Advanced Search" and "Create a new" (only for users
// who may create it). Options from report_utils.get_link_filter_options, narrowed by the parent
// filters like pc_sf_single; Frappe validates the chosen value through the same query.
// extra: more df properties; extra.link_filters: fn -> more query filters (e.g. company).
function pc_sf_link(fieldname, label, doctype, extra) {
	extra = extra || {};
	return Object.assign(
		{
			fieldname,
			label,
			fieldtype: "Link",
			options: doctype,
			pc_doctype: doctype,
			get_query: () =>
				pc_sf_link_query(fieldname, extra.link_filters ? extra.link_filters() : {}),
			on_change: (report) => pc_sf_on_change(report || frappe.query_report, fieldname),
		},
		extra
	);
}

function pc_sf_link_query(fieldname, more) {
	const report = frappe.query_report;
	const filters = {};
	for (const parent of pc_sf_dependencies()[fieldname] || []) {
		const values = pc_sf_values(report.get_filter_value(parent, false));
		if (values.length) filters[parent] = values;
	}
	Object.assign(filters, more || {});
	// No "Filtered by" row in the dropdown (pc_sf_clean_link; also when onload has not run yet).
	pc_sf_clean_link(report.get_filter(fieldname, false));
	const query = "pc_production.pc_production.report_utils.get_link_filter_options";
	return Object.keys(filters).length ? { query, filters } : { query };
}

// Region, City, Customer, Sales Officer, Brand, Sub-Category, SKU (only those in `include`).
// Area only when `include` names it (pc_sf_all_multi: every filter, Area included).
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

// Every common multi-select filter, Area included (Customer Sales Comparison, Interior Sindh City
// Wise Sales: report_utils.SALES_FILTERS).
function pc_sf_all_multi() {
	return pc_sf_common_multi([
		"territory",
		"city",
		"area",
		"customer",
		"sales_person",
		"brand",
		"item_group",
		"sku",
	]);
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

// Children of `fieldname` (pc_sf_dependencies) that this report has, with a pc_doctype: their
// selections no longer valid for the new parent values are removed. Works for multi-select
// (list) and single-select (Link / Autocomplete: one name) children.
function pc_sf_prune_children(report, fieldname) {
	const deps = pc_sf_dependencies();
	const children = Object.keys(deps).filter((child) => deps[child].includes(fieldname));
	let chain = Promise.resolve();
	for (const child of children) {
		const filter = report.get_filter(child, false);
		if (!filter || !filter.df.pc_doctype) continue;
		const value = filter.get_value();
		const single = !Array.isArray(value);
		const selected = pc_sf_values(value);
		if (!selected.length) continue;
		chain = chain
			// One name: search for it (a full list could stop at the option limit).
			.then(() =>
				pc_sf_fetch_options(child, filter.df.pc_doctype, single ? selected[0] : "")
			)
			.then((options) => {
				const valid = new Set(options.map((o) => o.value));
				const kept = selected.filter((value) => valid.has(value));
				if (kept.length === selected.length) return;
				const removed = selected.filter((value) => !valid.has(value));
				const parents = deps[child]
					.map((p) => report.get_filter(p, false))
					.filter((f) => f && pc_sf_values(f.get_value()).length)
					.map((f) => __(f.df.label));
				frappe.show_alert({
					message: __("{0}: removed {1} (not in the selected {2})", [
						__(filter.df.label),
						removed.join(", "),
						parents.join(" / "),
					]),
					indicator: "orange",
				});
				return Promise.resolve(filter.set_value(single ? "" : kept)).then(() =>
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
		["area", "Area"],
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
