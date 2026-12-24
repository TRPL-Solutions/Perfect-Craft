// Copyright (c) 2026, TRPL Solutions and contributors
// For license information, please see license.txt

// Shared print engine of the PC Production script reports (loaded on every desk page through
// app_include_js). A report calls pc_report_print.setup(report, config) in its onload; "Print
// Report" (and Menu > Print / PDF) then open a full-screen preview of real A4 pages built from the
// rows and filters currently on screen, with Print (browser) and Download PDF (wkhtmltopdf, see
// report_print.py).
//
// Each report only supplies its config and its .html template. The template renders the table
// (colgroup, thead, tbody rows, optional blocks before / notes after it) with the shared classes
// below; the engine adds the page header, page footer and theme, sizes the columns to their
// content, picks the font and splits the rows into pages.
// Template context: data, columns, filters, report, cfg (the config), extra (config.load), pp
// (helpers).
//
// Fitting (never hides or clips data):
//   1. Column widths: every column gets at least the room its widest number / longest word needs;
//      what is left is shared in the proportions of the template's colgroup.
//   2. The font goes down from font_size in 0.25pt steps until every column fits, but never
//      below min_font (readable floor).
//   3. A table still too wide at min_font is split into column parts printed one after the
//      other: the key columns (e.g. Month, A/C Title) repeat in every part, grouped columns
//      (pp.thead group_label) stay together, and a caption row in the table header says which
//      part it is ("Columns part 1 of 3: ...") on every page.
//
// config:
//   title         string or fn(ctx) -> report title on the page
//   orientation   "Portrait" (default) | "Landscape" | "Auto" (Portrait when the table fits it
//                 at font_size, else Landscape) | fn(ctx) returning one of these. The preview
//                 always offers both; the choice is the report's default.
//   font_size     table font size in pt (default 8): the largest size used
//   min_font      readable floor in pt (default 6.5); wider tables are split into column parts
//   key_columns   number of leading columns repeated in every column part (default: the leading
//                 text columns, at most 40% of the width)
//   subtitle      string or fn(ctx), shown after the period (e.g. "Cartons")
//   period        fn(filters, data) -> {from_date, to_date, label}; default: from_date / to_date
//   filters       [[fieldname, label], ...] listed in the header when set
//   page_sizes    paper sizes to try, in order (default ["A4"]): the first one on which the table
//                 fits without column parts is used, else the last one (e.g. ["A4", "A3"]: A3 only
//                 when the table is too wide for A4)
//   load          async fn(ctx) -> data the template needs besides the report rows (e.g. a print
//                 only layout fetched from the server when the preview opens); the template gets
//                 it as `extra`. A failure stops the preview with its message (no blank print).
//   print_filters fieldname of a Check filter: list the filters only when it is ticked
//
// Row classes for templates: pp-line (dotted line), pp-group (group heading), pp-band (coloured
// group heading bar; add pp-band-0..3 for its colour), pp-subtotal (bold, ruled figures),
// pp-total (bold, ruled row), pp-grand (double underlined figures), pp-foot (bold, no rules),
// pp-empty. pp-keep-next keeps a row with the next one on the page
// (group headings), pp-keep-prev with the previous one (totals). Cell classes: pp-num, pp-c,
// pp-good, pp-bad, pp-label.
// pp.thead(columns, options) builds a one or two row header from the columns' group_label /
// sub_label.

frappe.provide("pc_report_print");

(() => {
	const MM = 96 / 25.4; // CSS px per mm
	const PT = 96 / 72; // CSS px per pt
	const PAPER = { A4: [210, 297], A3: [297, 420] }; // mm, portrait
	// [width, height] in mm of a sheet of that paper size in that orientation.
	const sheet_mm = (size, orientation) => {
		const [w, h] = PAPER[size] || PAPER.A4;
		return orientation === "Landscape" ? [h, w] : [w, h];
	};
	const MARGIN = { top: 8, side: 9, gap: 3, bottom: 6, footer: 5 }; // mm, kept in sync with report_print.py
	const MIN_FONT = 6.5; // pt, default readable floor
	const PART_FONT_DROP = 1; // pt: column parts print at font_size - 1 (never below min_font)
	const KEY_SHARE = 0.4; // key columns of a column part take at most this share of the width
	const FIT_SLACK = 1.04; // text measured 4% wider than in Chrome (wkhtmltopdf rounds glyph advances)
	const FONT_FAMILY = "PC Print Sans";
	const FONT_URL = "/assets/pc_production/fonts/";
	const HEADER_METHOD = "pc_production.pc_production.report_print.get_print_header";
	const PDF_METHOD = "/api/method/pc_production.pc_production.report_print.get_report_pdf";

	const THEME = `
		.pp-doc { font-family: "${FONT_FAMILY}", Arial, Helvetica, sans-serif; color: #000; font-size: 8pt;
			line-height: 1.25; text-align: left; -webkit-print-color-adjust: exact; print-color-adjust: exact;
			/* The desk sets letter-spacing etc. on body: reset, or the preview is wider than the PDF. */
			letter-spacing: normal; word-spacing: normal; text-transform: none; font-feature-settings: normal;
			font-variant: normal; font-kerning: auto; -webkit-font-smoothing: auto;
			/* Unhinted (fractional) glyph widths in Chrome, as in wkhtmltopdf: same line breaks. */
			text-rendering: geometricPrecision; }
		.pp-doc table { border-collapse: collapse; border-spacing: 0; }
		.pp-doc * { box-sizing: border-box; }
		.pp-header { width: 100%; table-layout: fixed; }
		.pp-header td { vertical-align: top; padding: 0; border: none; }
		.pp-header .pp-h-side { width: 21%; font-size: 7.5pt; line-height: 1.4; }
		.pp-header .pp-h-right { text-align: right; }
		.pp-header .pp-h-muted { color: #555; }
		.pp-header .pp-logo { max-height: 15mm; max-width: 100%; display: block; }
		.pp-company { font-size: 14pt; font-weight: bold; text-decoration: underline; text-align: center; line-height: 1.2; }
		.pp-location { font-size: 9pt; font-weight: bold; text-align: center; margin-top: 1px; }
		.pp-title { font-size: 12pt; font-weight: bold; text-decoration: underline; text-align: center; margin-top: 3px; }
		.pp-period { font-size: 8.5pt; text-align: center; margin-top: 2px; }
		.pp-filters { font-size: 7pt; text-align: center; color: #333; margin-top: 2px; }
		/* Separate borders (inside the cells): a collapsed border sticks out half above the table and
		   wkhtmltopdf clips it at the top of every page. */
		.pp-doc table.pp-table { width: 100%; table-layout: fixed; border-collapse: separate; border-spacing: 0; }
		.pp-table thead { display: table-header-group; }
		.pp-table tr { page-break-inside: avoid; break-inside: avoid; }
		/* Long names wrap between words, and inside a word only when the word alone is wider than its column. */
		.pp-table th, .pp-table td { padding: 2px 4px; vertical-align: top; text-align: left; word-wrap: break-word; overflow-wrap: break-word; }
		.pp-table thead th { background: #e3e3e3; font-weight: bold; vertical-align: bottom;
			border-top: 1.5px solid #000; border-bottom: 1.5px solid #000; border-right: 1px solid #8c8c8c; }
		.pp-table thead th:first-child { border-left: 1.5px solid #000; }
		.pp-table thead th:last-child { border-right: 1.5px solid #000; }
		.pp-table thead tr.pp-head-top th { text-align: center; }
		.pp-table thead tr.pp-head-top th[colspan] { border-bottom: 1px solid #8c8c8c; }
		.pp-table thead tr + tr th { border-top: none; }
		.pp-table thead tr + tr th:first-child { border-left: none; }
		.pp-table thead tr + tr th.pp-last-group { border-right: 1px solid #8c8c8c; }
		.pp-table thead tr.pp-part-row th { background: #fff; border: none; font-weight: normal; font-style: italic;
			text-align: left; padding: 0 0 2px 0; color: #333; }
		.pp-table thead tr.pp-part-row + tr th { border-top: 1.5px solid #000; }
		.pp-table thead tr.pp-part-row + tr th:first-child { border-left: 1.5px solid #000; }
		.pp-table thead th.pp-num, .pp-table thead tr.pp-head-top th.pp-num { text-align: right; }
		.pp-table thead th.pp-c, .pp-table thead tr.pp-head-top th.pp-c { text-align: center; }
		.pp-table td.pp-num { text-align: right; white-space: nowrap; }
		.pp-table td.pp-c { text-align: center; }
		.pp-table td.pp-label { text-align: right; }
		.pp-table tr.pp-line td { border-bottom: 1px dotted #8c8c8c; }
		.pp-table tr.pp-group td { font-weight: bold; text-decoration: underline; color: #1a3fb3; padding-top: 7px; font-size: 1.1em; }
		.pp-table tr.pp-band td { font-weight: bold; background: #fbe5b6; border-top: 1px solid #000;
			border-bottom: 1px solid #000; padding-top: 3px; padding-bottom: 3px; }
		.pp-table tr.pp-band td:first-child { border-left: 1px solid #000; }
		.pp-table tr.pp-band td:last-child { border-right: 1px solid #000; }
		.pp-table tr.pp-band-1 td { background: #d6e4f5; }
		.pp-table tr.pp-band-2 td { background: #d9eed5; }
		.pp-table tr.pp-band-3 td { background: #f2d9e6; }
		.pp-table tr.pp-subtotal td { font-weight: bold; padding-top: 3px; padding-bottom: 5px; }
		.pp-table tr.pp-subtotal td.pp-num { border-top: 1px solid #000; }
		.pp-table tr.pp-total td { font-weight: bold; border-top: 1px solid #000; background: #f2f2f2; }
		.pp-table tr.pp-grand td { font-weight: bold; padding-top: 5px; }
		.pp-table tr.pp-grand td.pp-num { border-top: 1.5px solid #000; border-bottom: 4px double #000; }
		.pp-table tr.pp-foot td { font-weight: bold; }
		.pp-table tr.pp-empty td { text-align: center; font-style: italic; padding: 18px; border: 1px dotted #8c8c8c; }
		.pp-table td.pp-good { color: #1e7b34; font-weight: bold; }
		.pp-table td.pp-bad { color: #b03a2e; font-style: italic; }
		.pp-notes { margin-top: 5px; padding-right: 5%; /* wkhtmltopdf draws long lines ~3% wider than it measures */ font-size: 6.8pt; color: #333; line-height: 1.45; }
		.pp-footer { width: 100%; table-layout: fixed; font-size: 6.5pt; color: #555; border-top: 0.5px solid #999; }
		.pp-footer td { padding: 2px 0 0 0; border: none; vertical-align: top; }
		.pp-footer .pp-f-center { text-align: center; }
		.pp-footer .pp-f-right { text-align: right; }
	`;

	const PREVIEW_CSS = `
		.pp-overlay { position: fixed; inset: 0; z-index: 1060; display: flex; flex-direction: column; background: #525659; }
		.pp-toolbar { flex: none; display: flex; align-items: center; gap: 8px; padding: 8px 16px; background: #323639;
			color: #f1f1f1; box-shadow: 0 1px 4px rgba(0, 0, 0, .4); }
		.pp-toolbar .pp-tb-title { font-weight: 600; margin-right: auto; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
		.pp-toolbar .pp-tb-info { color: #bbb; font-size: 12px; margin-right: 8px; white-space: nowrap; }
		.pp-toolbar .btn-group .btn.active { background: var(--gray-700); color: #fff; }
		.pp-pages { flex: 1; overflow: auto; padding: 24px 16px; }
		.pp-pages .pp-sheet { margin: 0 auto 24px auto; box-shadow: 0 2px 10px rgba(0, 0, 0, .5); }
		.pp-sheet { position: relative; background: #fff; overflow: hidden; }
		.pp-sheet .pp-sheet-footer { position: absolute; left: ${MARGIN.side}mm; right: ${MARGIN.side}mm; }
		.pp-measure { position: absolute; left: -100000px; top: 0; visibility: hidden; }
		body.pp-preview-open { overflow: hidden; }
	`;

	// Report name -> config of the reports set up for the engine.
	const configs = {};

	pc_report_print.setup = function (report, config) {
		configs[report.report_name] = config;
		report.page.set_primary_action(
			__("Print Report"),
			() => pc_report_print.open(report, config),
			"printer"
		);
		report.__pc_print_button = true;
		route_print_entry_points(report);
	};

	// Every other print entry point of the report page opens the same preview: Menu > Print and the
	// printer icon (open_print_view), the older print_report / pdf_report, and Frappe's report-print
	// page opened by its URL (get_print_html: back to the report, with the preview). Frappe's own
	// print page would render the template without the engine (and fail on `pp`).
	// frappe.query_report is one object shared by every report the user opens, so the methods are
	// patched once and keep Frappe's behaviour for any report that is not set up here.
	function route_print_entry_points(report) {
		if (report.__pc_print_routed) return;
		report.__pc_print_routed = true;
		const engine = (self) => configs[self.report_name];
		const open = (self) => pc_report_print.open(self, configs[self.report_name]);
		for (const method of ["open_print_view", "print_report", "pdf_report"]) {
			const original = report[method];
			report[method] = function (...args) {
				if (engine(this)) return open(this);
				return original && original.apply(this, args);
			};
		}
		// Frappe keeps the page's primary button when another report loads: take "Print Report"
		// away first (the next report sets it again in its onload if it uses the engine).
		const original_load_report = report.load_report;
		report.load_report = function (...args) {
			if (this.__pc_print_button) {
				this.page.clear_primary_action();
				this.__pc_print_button = false;
			}
			return original_load_report.apply(this, args);
		};
		const original_print_html = report.get_print_html;
		report.get_print_html = async function (...args) {
			if (!engine(this)) return original_print_html.apply(this, args);
			frappe.set_route("query-report", this.report_name);
			open(this);
			return null;
		};
	}

	pc_report_print.open = async function (report, config) {
		const template = report.report_settings && report.report_settings.html_format;
		if (!template) {
			frappe.throw(__("This report has no print template."));
		}
		const filters = report.get_filter_values(true);
		if (!filters) return;

		const data = report.get_data_for_print();
		const columns = report.datatable ? report.get_visible_columns() : report.columns || [];
		const period = (config.period || pc_report_print.date_period)(filters, data);
		frappe.dom.freeze(__("Preparing print preview..."));
		try {
			const [info, , extra] = await Promise.all([
				frappe.xcall(HEADER_METHOD, {
					company: filters.company,
					from_date: period.from_date,
					to_date: period.to_date,
				}),
				load_fonts(),
				config.load ? config.load({ report, config, filters, data }) : null,
			]);
			const ctx = {
				report,
				config,
				filters,
				data,
				columns,
				template,
				period,
				extra,
				info: info || {},
				printed_at: moment(),
				printed_by: frappe.session.user_fullname || frappe.session.user,
			};
			ctx.title = value_of(config.title, ctx) || report.report_name;
			new Preview(ctx).show();
		} finally {
			frappe.dom.unfreeze();
		}
	};

	// Default period: the From Date / To Date filters.
	pc_report_print.date_period = function (filters) {
		const fmt = (d) => (d ? moment(d).format("DD-MMM-YYYY") : "");
		return {
			from_date: filters.from_date,
			to_date: filters.to_date,
			label: `From : ${fmt(filters.from_date)}    To : ${fmt(filters.to_date)}`,
		};
	};

	// Month reports (From Year / To Year / From Month / To Month, see report_utils.get_period):
	// a From Month after the To Month runs into the next year.
	pc_report_print.month_period = function (filters, data) {
		const month = (name) => Math.max(moment(name || "January", "MMMM").month(), 0);
		const start = month(filters.from_month);
		const end = month(filters.to_month);
		const from_year = cint(filters.from_year) || moment().year();
		const to_year = (cint(filters.to_year) || from_year) + (start > end ? 1 : 0);
		const from = moment({ year: from_year, month: start, day: 1 });
		const to = moment({ year: to_year, month: end, day: 1 }).endOf("month");
		const row = (data || []).find((r) => r && r.period_label);
		return {
			from_date: from.format("YYYY-MM-DD"),
			to_date: to.format("YYYY-MM-DD"),
			label:
				(row && row.period_label) ||
				`${from.format("MMM YYYY")} – ${to.format("MMM YYYY")}`,
		};
	};

	// Helpers available to the templates as `pp`.
	const pp = {
		esc: (v) => frappe.utils.escape_html(v == null ? "" : String(v)),
		blank: (v) => v == null || v === "",
		num: (v, decimals) =>
			v == null || v === "" ? "" : format_number(flt(v), null, decimals || 0),
		pct: (v, decimals) =>
			v == null || v === ""
				? ""
				: `${format_number(flt(v), null, decimals == null ? 2 : decimals)}%`,
		is_num: (c) => ["Currency", "Float", "Int", "Percent"].includes(c && c.fieldtype),
		list: (v) => (Array.isArray(v) ? v.join(", ") : v || ""),
		// <thead>: consecutive columns with the same group_label share one top cell, their
		// sub_label (else label) goes in a second row; the other columns span both rows.
		// options: label(c) -> header text (default c.label), cls(c) -> class of an ungrouped
		// header (default pp-num for numbers), sub_cls -> class of the second row (default pp-num).
		thead(cols, options) {
			const opts = options || {};
			const label = opts.label || ((c) => c.label);
			const cls = opts.cls || ((c) => (pp.is_num(c) ? "pp-num" : ""));
			const sub_cls = opts.sub_cls || "pp-num";
			const groups = [];
			for (const c of cols) {
				const group = c.group_label || "";
				const last = groups[groups.length - 1];
				if (group && last && last.label === group) last.span += 1;
				else groups.push({ label: group, span: 1, col: c });
			}
			const has_groups = groups.some((g) => g.label);
			// Last cell of the second row: the outer right border only when it is the last column.
			let last_grouped = -1;
			cols.forEach((c, i) => {
				if (c.group_label) last_grouped = i;
			});
			const top = groups
				.map((g) =>
					g.label
						? `<th colspan="${g.span}" class="pp-c">${pp.esc(g.label)}</th>`
						: `<th rowspan="${has_groups ? 2 : 1}" class="${cls(g.col)}">${pp.esc(
								label(g.col)
						  )}</th>`
				)
				.join("");
			const second = has_groups
				? `<tr>${cols
						.map((c, i) =>
							c.group_label
								? `<th class="${sub_cls}${
										i === last_grouped && i < cols.length - 1
											? " pp-last-group"
											: ""
								  }">${pp.esc(c.sub_label || c.label)}</th>`
								: ""
						)
						.join("")}</tr>`
				: "";
			return `<thead><tr class="${
				has_groups ? "pp-head-top" : ""
			}">${top}</tr>${second}</thead>`;
		},
		// <colgroup>: fixed % per fieldname (widths), the other columns share what is left; scaled to
		// 100%. These are the preferred proportions: the engine widens a column its content needs.
		colgroup(cols, widths, other) {
			widths = widths || {};
			const fixed = cols.reduce((sum, c) => sum + (widths[c.fieldname] || 0), 0);
			const free = cols.filter((c) => !widths[c.fieldname]).length;
			const share = other || (free ? Math.max(100 - fixed, free * 3) / free : 0);
			const raw = cols.map((c) => widths[c.fieldname] || share);
			const total = raw.reduce((a, b) => a + b, 0) || 1;
			return `<colgroup>${raw
				.map((w) => `<col style="width: ${((w * 100) / total).toFixed(3)}%;">`)
				.join("")}</colgroup>`;
		},
	};
	pc_report_print.helpers = pp;

	class Preview {
		constructor(ctx) {
			this.ctx = ctx;
			const wanted = value_of(ctx.config.orientation, ctx);
			this.auto = wanted === "Auto";
			this.orientation = wanted === "Landscape" ? "Landscape" : "Portrait";
			const sizes = (ctx.config.page_sizes || []).filter((size) => PAPER[size]);
			this.page_sizes = sizes.length ? sizes : ["A4"];
		}

		show() {
			add_style("pp-theme", THEME);
			add_style("pp-preview", PREVIEW_CSS);
			const ctx = this.ctx;
			this.$overlay = $(`
				<div class="pp-overlay" role="dialog" aria-modal="true">
					<div class="pp-toolbar">
						<span class="pp-tb-title">${pp.esc(ctx.title)}</span>
						<span class="pp-tb-info"></span>
						<div class="btn-group btn-group-sm" role="group">
							<button class="btn btn-default btn-sm" data-orientation="Portrait">${__("Portrait")}</button>
							<button class="btn btn-default btn-sm" data-orientation="Landscape">${__("Landscape")}</button>
						</div>
						<button class="btn btn-default btn-sm" data-action="print">
							${frappe.utils.icon("printer", "xs")} ${__("Print")}</button>
						<button class="btn btn-primary btn-sm" data-action="pdf">${__("Download PDF")}</button>
						<button class="btn btn-default btn-sm" data-action="close" title="${__("Close")} (Esc)">
							${frappe.utils.icon("close", "sm")}</button>
					</div>
					<div class="pp-pages"></div>
				</div>`).appendTo(document.body);
			$(document.body).addClass("pp-preview-open");

			this.$overlay.on("click", "[data-orientation]", (e) => {
				this.orientation = $(e.currentTarget).attr("data-orientation");
				this.auto = false;
				this.render();
			});
			this.$overlay.on("click", "[data-action=print]", () => this.print());
			this.$overlay.on("click", "[data-action=pdf]", () => this.download_pdf());
			this.$overlay.on("click", "[data-action=close]", () => this.close());
			this.on_key = (e) => e.key === "Escape" && this.close();
			document.addEventListener("keydown", this.on_key);
			this.on_resize = frappe.utils.debounce(() => this.zoom(), 150);
			window.addEventListener("resize", this.on_resize);
			this.render();
		}

		close() {
			document.removeEventListener("keydown", this.on_key);
			window.removeEventListener("resize", this.on_resize);
			$(document.body).removeClass("pp-preview-open");
			this.$overlay.remove();
		}

		render() {
			let layout = this.sized_layout(this.orientation);
			if (this.auto && this.orientation === "Portrait" && !layout.comfortable) {
				// "Auto": Landscape when the table does not fit Portrait at its normal font.
				this.orientation = "Landscape";
				layout = this.sized_layout("Landscape");
			}
			this.auto = false;
			Object.assign(this, layout);

			this.$overlay.find("[data-orientation]").each((i, el) => {
				$(el).toggleClass("active", $(el).attr("data-orientation") === this.orientation);
			});
			const $pages = this.$overlay.find(".pp-pages").empty();
			this.pages.forEach((page, i) =>
				$pages.append(this.sheet_html(page, i + 1, this.pages.length))
			);
			const parts =
				this.part_count > 1 ? ` · ${__("{0} column parts", [this.part_count])}` : "";
			this.$overlay
				.find(".pp-tb-info")
				.text(
					`${this.page_size} ${__(this.orientation)} · ${__("{0} page(s)", [
						this.pages.length,
					])} · ${__("font {0}pt", [this.font_size])}${parts}`
				);
			this.zoom();
		}

		// The layout on the first of config.page_sizes where the table needs no column parts, else
		// on the last one.
		sized_layout(orientation) {
			let layout;
			for (const size of this.page_sizes) {
				layout = this.layout(orientation, size);
				if (layout.part_count === 1) break;
			}
			return layout;
		}

		// Header height, column widths, font, column parts and pages for one orientation and paper.
		layout(orientation, page_size = "A4") {
			const config = this.ctx.config;
			const [w, h] = sheet_mm(page_size, orientation);
			const content_w = w - 2 * MARGIN.side;
			const base = config.font_size || 8;
			const floor = Math.min(config.min_font || MIN_FONT, base);
			const measure = $(`<div class="pp-doc pp-measure"></div>`)
				.css("width", `${content_w}mm`)
				.appendTo(document.body)[0];
			try {
				measure.innerHTML = this.header_html();
				const header_h =
					Math.ceil((measure.firstElementChild.offsetHeight / MM) * 10) / 10 + 0.5;
				const body_h = (h - MARGIN.top - header_h - MARGIN.gap - this.footer_space()) * MM;

				measure.innerHTML = this.body_html();
				const fit = fit_table(measure, { base, floor, key_columns: config.key_columns });
				const pages = [];
				const bodies = [];
				fit.parts.forEach((part, i) => {
					measure.innerHTML = part;
					pages.push(...paginate(measure, body_h));
					bodies.push(
						i ? `<div style="page-break-before: always;">${part}</div>` : part
					);
				});
				return {
					orientation,
					page_size,
					header_h,
					font_size: fit.font,
					part_count: fit.parts.length,
					comfortable: fit.parts.length === 1 && fit.font >= base,
					pages,
					body: bodies.join(""),
				};
			} finally {
				measure.remove();
			}
		}

		zoom() {
			const $pages = this.$overlay.find(".pp-pages");
			const sheet_px = sheet_mm(this.page_size, this.orientation)[0] * MM;
			const zoom = Math.min(1, ($pages.innerWidth() - 32) / sheet_px);
			$pages.find(".pp-sheet").css("zoom", zoom > 0 ? zoom : 1);
		}

		footer_space() {
			return MARGIN.footer + MARGIN.bottom;
		}

		body_html() {
			const ctx = this.ctx;
			return frappe.render_template(ctx.template, {
				data: ctx.data,
				columns: ctx.columns,
				filters: ctx.filters,
				report: ctx.report,
				cfg: ctx.config,
				extra: ctx.extra,
				pp,
			});
		}

		header_html() {
			const ctx = this.ctx;
			const info = ctx.info;
			const company = [
				info.company_name || ctx.filters.company || "",
				info.fiscal_year || "",
			]
				.join(" ")
				.trim();
			const location = info.company_location || info.company_city || "";
			const subtitle = value_of(ctx.config.subtitle, ctx);
			const period = [ctx.period.label, subtitle].filter(Boolean).join("  ·  ");
			const applied = this.applied_filters();
			const logo = info.company_logo
				? `<img class="pp-logo" src="${pp.esc(info.company_logo)}" alt="">`
				: "";
			return `
				<table class="pp-header"><tr>
					<td class="pp-h-side">${logo}</td>
					<td>
						<div class="pp-company">${pp.esc(company)}</div>
						${location ? `<div class="pp-location">${pp.esc(location)}</div>` : ""}
						<div class="pp-title">${pp.esc(ctx.title)}</div>
						<div class="pp-period">${pp.esc(period).replace(/ {2,}/g, (s) => "&nbsp;".repeat(s.length))}</div>
						${applied.length ? `<div class="pp-filters">${pp.esc(applied.join("   |   "))}</div>` : ""}
					</td>
					<td class="pp-h-side pp-h-right"><span class="pp-h-muted">${__(
						"Printed on"
					)}</span><br>${ctx.printed_at.format(
				"DD-MMM-YYYY h:mm A"
			)}<br><span class="pp-h-muted">${__("Printed by")}</span><br>${pp.esc(
				ctx.printed_by
			)}</td>
				</tr></table>`;
		}

		applied_filters() {
			const { config, filters } = this.ctx;
			const toggle = config.print_filters;
			if (toggle && (!filters[toggle] || filters[toggle] === "0")) return [];
			return (config.filters || [])
				.filter(([fieldname]) => pp.list(filters[fieldname]))
				.map(([fieldname, label]) => `${__(label)}: ${pp.list(filters[fieldname])}`);
		}

		footer_html(page, pages) {
			const ctx = this.ctx;
			const number =
				page == null
					? `${__("Page")} <span class="page"></span> ${__(
							"of"
					  )} <span class="topage"></span>`
					: __("Page {0} of {1}", [page, pages]);
			return `
				<table class="pp-footer"><tr>
					<td>${__("Generated by Thru ERP")}</td>
					<td class="pp-f-center">${pp.esc(ctx.title)}</td>
					<td class="pp-f-right">${number}</td>
				</tr></table>`;
		}

		sheet_html(page_html, page, pages, height) {
			const [w, h] = sheet_mm(this.page_size, this.orientation);
			return `
				<div class="pp-doc pp-sheet" style="width: ${w}mm; height: ${height || h}mm; padding: ${
				MARGIN.top
			}mm ${MARGIN.side}mm 0 ${MARGIN.side}mm;">
					<div style="height: ${this.header_h}mm; overflow: hidden;">${this.header_html()}</div>
					<div style="height: ${MARGIN.gap}mm;"></div>
					<div>${page_html}</div>
					<div class="pp-sheet-footer" style="bottom: ${MARGIN.bottom}mm; height: ${MARGIN.footer}mm;">
						${this.footer_html(page, pages)}</div>
				</div>`;
		}

		// Browser print: the preview's sheets, one per page of the chosen paper size.
		print() {
			const [w, h] = sheet_mm(this.page_size, this.orientation);
			// A hair under A4: a sheet of exactly 297mm can round to a little more than the page and
			// push an empty page after every sheet. The footer sits at the same place.
			const sheet_h = h - 0.4;
			const sheets = this.pages
				.map((page, i) => this.sheet_html(page, i + 1, this.pages.length, sheet_h))
				.join("");
			const html = `<!DOCTYPE html><html><head><meta charset="utf-8"><title>${pp.esc(
				this.filename("")
			)}</title>
				<style>${font_faces(location.origin + FONT_URL)}${THEME}
					@page { size: ${this.page_size} ${this.orientation.toLowerCase()}; margin: 0; }
					html, body { margin: 0; padding: 0; background: #fff; }
					.pp-sheet { position: relative; overflow: hidden; page-break-after: always; break-after: page;
						page-break-inside: avoid; break-inside: avoid; }
					.pp-sheet:last-child { page-break-after: auto; break-after: auto; }
					.pp-sheet .pp-sheet-footer { position: absolute; left: ${MARGIN.side}mm; right: ${MARGIN.side}mm; }
					.pp-sheet { width: ${w}mm; height: ${sheet_h}mm; }
				</style></head><body>${sheets}</body></html>`;

			$("#pp-print-frame").remove();
			const frame =
				$(`<iframe id="pp-print-frame" title="print" style="position: fixed; right: 0; bottom: 0;
				width: 0; height: 0; border: 0;"></iframe>`).appendTo(document.body)[0];
			const doc = frame.contentWindow.document;
			doc.open();
			doc.write(html);
			doc.close();
			const go = () => {
				frame.contentWindow.focus();
				frame.contentWindow.print();
			};
			(doc.fonts ? doc.fonts.ready : Promise.resolve()).then(() => setTimeout(go, 50));
		}

		// Download PDF: the same body as one flowing document; wkhtmltopdf breaks the pages, repeats
		// the table header and puts the page header / footer (with page numbers) on every page.
		pdf_html() {
			return `<!DOCTYPE html><html><head><meta charset="utf-8">
				<style>${THEME}
					html, body { margin: 0 !important; padding: 0 !important; background: #fff; }
					.print-format { padding: 0 !important; margin: 0 !important; max-width: none !important;
						min-height: 0 !important; width: auto !important; }
					/* wkhtmltopdf bottom-aligns the header in the top margin: the gap goes below it. */
					.pp-pdf-header { padding-bottom: ${MARGIN.gap}mm; }
					.pp-pdf-footer { padding-top: 1mm; }
				</style></head><body>
				<div id="header-html"><div class="pp-doc pp-pdf-header">${this.header_html()}</div></div>
				<div class="pp-doc">${this.body}</div>
				<div id="footer-html"><div class="pp-doc pp-pdf-footer">${this.footer_html()}</div></div>
				</body></html>`;
		}

		filename(extension = ".pdf") {
			const { period, title } = this.ctx;
			const fmt = (d) => (d ? moment(d).format("DD.MM.YYYY") : "");
			const range = [fmt(period.from_date), fmt(period.to_date)].filter(Boolean).join("-");
			return `${title}${range ? ` ${range}` : ""}${extension}`;
		}

		async download_pdf() {
			const $button = this.$overlay.find("[data-action=pdf]").prop("disabled", true);
			try {
				const response = await fetch(PDF_METHOD, {
					method: "POST",
					headers: {
						"X-Frappe-CSRF-Token": frappe.csrf_token,
						"Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
					},
					body: new URLSearchParams({
						report_name: this.ctx.report.report_name,
						html: this.pdf_html(),
						orientation: this.orientation,
						page_size: this.page_size,
						margin_top: (MARGIN.top + this.header_h + MARGIN.gap).toFixed(1),
						margin_bottom: this.footer_space().toFixed(1),
						filename: this.filename(),
					}),
				});
				const type = response.headers.get("Content-Type") || "";
				if (!response.ok || !type.includes("pdf")) {
					throw new Error(await error_message(response));
				}
				const url = URL.createObjectURL(await response.blob());
				const link = Object.assign(document.createElement("a"), {
					href: url,
					download: this.filename(),
				});
				document.body.appendChild(link);
				link.click();
				link.remove();
				setTimeout(() => URL.revokeObjectURL(url), 10000);
			} catch (e) {
				frappe.msgprint({
					title: __("PDF failed"),
					message: pp.esc(e.message || e),
					indicator: "red",
				});
			} finally {
				$button.prop("disabled", false);
			}
		}
	}

	// ------------------------------------------------------------------ fitting

	// Sizes the columns of the template's table to their content and picks the font (see the top
	// of this file). Returns {font, parts: [html of the content for each column part]}; with one
	// part the content is the template's, with its colgroup rewritten.
	function fit_table(root, opts) {
		const table = root.querySelector("table.pp-table");
		if (!table) return { font: opts.base, parts: [root.innerHTML] };
		const model = column_model(table);
		const room = table.parentElement.clientWidth;
		const all = model.columns.map((c, i) => i);

		// 1. All columns, at the largest font from base down to the floor.
		for (let f = opts.base; f >= opts.floor - 1e-6; f -= 0.25) {
			const widths = solve_widths(model, all, f, room);
			if (!widths) continue;
			set_widths(table, widths);
			table.style.fontSize = `${f}pt`;
			if (fits(table)) return { font: f, parts: [root.innerHTML] };
		}

		// 2. Too wide at the floor: column parts, each with the key columns.
		const font = Math.max(opts.floor, opts.base - PART_FONT_DROP);
		const keys = key_columns(model, opts.key_columns, font, room);
		const units = model.units.filter((u) => !u.some((c) => keys.includes(c)));
		const parts = [];
		let current = [];
		const room_for = (cols) => solve_widths(model, [...keys, ...cols], font, room);
		for (const unit of units) {
			if (room_for([...current, ...unit])) {
				current.push(...unit);
				continue;
			}
			if (current.length) parts.push(current);
			current = [];
			// A group wider than a page on its own is split column by column.
			for (const c of room_for(unit) ? [unit] : unit.map((c) => [c])) {
				if (current.length && !room_for([...current, ...c])) {
					parts.push(current);
					current = [];
				}
				current.push(...c);
			}
		}
		if (current.length) parts.push(current);

		// Every part at the same font: the largest that all of them fit.
		const before = Array.from(root.children).filter(
			(el) => el.compareDocumentPosition(table) & 4
		);
		const after = Array.from(root.children).filter(
			(el) => el.compareDocumentPosition(table) & 2
		);
		const sliced = parts.map((cols, i) =>
			slice_table(
				table,
				model,
				keys,
				[...keys, ...cols].sort((a, b) => a - b),
				i,
				parts.length
			)
		);
		// Never below the readable floor: each part was packed to fit at `font`, so the floor is
		// only a backstop for header words measured wider in the real layout.
		const apply = (f) => {
			let ok = true;
			for (const s of sliced) {
				root.replaceChildren(s.table);
				const widths = solve_widths(model, s.cols, f, room) || even_widths(s.cols.length);
				set_widths(s.table, widths);
				s.table.style.fontSize = `${f}pt`;
				if (!fits(s.table)) ok = false;
			}
			return ok;
		};
		let f = font;
		while (!apply(f) && f - 0.25 >= opts.floor - 1e-6) f -= 0.25;
		const html = (els) => els.map((el) => el.outerHTML).join("");
		return {
			font: f,
			parts: sliced.map(
				(s, i) =>
					(i === 0 ? html(before) : "") +
					s.table.outerHTML +
					(i === sliced.length - 1 ? html(after) : "")
			),
		};
	}

	// Per logical column: preferred weight (template colgroup), the strings that must fit on one
	// line (numbers whole, headers and text word by word) and whether it holds figures. Units are
	// the groups of columns under one group header (kept together in column parts).
	function column_model(table) {
		const grid = table_grid(table);
		const count = grid.count;
		const cols = Array.from(table.querySelectorAll(":scope > colgroup > col"));
		const weights = Array.from({ length: count }, (_, i) =>
			cols[i] ? parseFloat(cols[i].style.width) || 0 : 0
		);
		const fallback = weights.some((w) => w > 0)
			? Math.min(...weights.filter((w) => w > 0))
			: 1;
		const columns = weights.map((w) => ({
			weight: w > 0 ? w : fallback,
			strings: new Map(), // text -> rough width, the widest few kept
			nums: 0,
			texts: 0,
			label: "",
		}));
		const keep = (col, text, bold) => {
			if (!text) return;
			const width = text.length * (bold ? 1.1 : 1);
			const map = col.strings;
			if (map.has(text)) return;
			map.set(text, width);
			if (map.size > 12) {
				let min_key = null;
				let min_w = Infinity;
				for (const [k, v] of map) {
					if (v < min_w) {
						min_w = v;
						min_key = k;
					}
				}
				map.delete(min_key);
			}
		};
		for (const cell of grid.cells) {
			if (cell.span !== 1) continue;
			const col = columns[cell.start];
			const el = cell.el;
			const text = el.textContent.replace(/\s+/g, " ").trim();
			if (!text) continue;
			const is_head = el.tagName === "TH";
			if (is_head) col.label = text;
			const nowrap = !is_head && el.classList.contains("pp-num");
			if (!is_head) {
				if (nowrap) col.nums += 1;
				else col.texts += 1;
			}
			if (nowrap) keep(col, text, true);
			else for (const word of text.split(" ")) keep(col, word, true);
		}
		// Units: the column ranges of the top header row's cells.
		const units = [];
		const top = grid.cells.filter((c) => c.row === grid.head_first);
		let next = 0;
		for (const c of top.sort((a, b) => a.start - b.start)) {
			for (; next < c.start; next++) units.push([next]);
			units.push(Array.from({ length: c.span }, (_, k) => c.start + k));
			next = c.start + c.span;
		}
		for (; next < count; next++) units.push([next]);
		return { columns, units, grid, padding: cell_padding(table) };
	}

	// Width a column needs at font f (pt): its widest unbreakable string, as Chrome and as
	// wkhtmltopdf lay it out, plus the cell padding.
	function needed(model, c, f) {
		let widest = 0;
		for (const text of model.columns[c].strings.keys()) {
			widest = Math.max(widest, text_width(text, f));
		}
		return widest + model.padding + 1;
	}

	// Pixel widths for the given columns at font f, filling `room`; null when they cannot fit.
	// Each column gets what it needs; the rest goes by the template's weights.
	function solve_widths(model, cols, f, room) {
		const need = cols.map((c) => needed(model, c, f));
		if (need.reduce((a, b) => a + b, 0) > room) return null;
		const weight = cols.map((c) => model.columns[c].weight);
		const widths = new Array(cols.length);
		const fixed = new Set();
		for (;;) {
			const free = cols.map((c, i) => i).filter((i) => !fixed.has(i));
			const used = [...fixed].reduce((a, i) => a + need[i], 0);
			const total_w = free.reduce((a, i) => a + weight[i], 0) || 1;
			let changed = false;
			for (const i of free) {
				const share = ((room - used) * weight[i]) / total_w;
				if (share < need[i]) {
					fixed.add(i);
					changed = true;
				}
			}
			if (!changed) {
				for (const i of free) widths[i] = ((room - used) * weight[i]) / total_w;
				for (const i of fixed) widths[i] = need[i];
				break;
			}
		}
		const sum = widths.reduce((a, b) => a + b, 0) || 1;
		return widths.map((w) => (w * 100) / sum);
	}

	function even_widths(n) {
		return Array.from({ length: n }, () => 100 / (n || 1));
	}

	function set_widths(table, percents) {
		let colgroup = table.querySelector(":scope > colgroup");
		if (!colgroup) {
			colgroup = document.createElement("colgroup");
			table.insertBefore(colgroup, table.firstChild);
		}
		colgroup.innerHTML = percents
			.map((w) => `<col style="width: ${w.toFixed(3)}%;">`)
			.join("");
	}

	// Key columns repeated in every column part: config.key_columns, else the leading text columns
	// (no figures), as long as they take at most KEY_SHARE of the width.
	function key_columns(model, wanted, f, room) {
		const leading = [];
		if (wanted != null) {
			for (let i = 0; i < Math.min(wanted, model.columns.length); i++) leading.push(i);
		} else {
			for (let i = 0; i < model.columns.length; i++) {
				const col = model.columns[i];
				if (col.nums > col.texts) break;
				leading.push(i);
			}
		}
		const keys = [];
		let used = 0;
		for (const c of leading) {
			const w = needed(model, c, f);
			if (keys.length && used + w > room * KEY_SHARE) break;
			keys.push(c);
			used += w;
		}
		// Never split a header group.
		const unit_of = (c) => model.units.find((u) => u.includes(c)) || [c];
		return [...new Set(keys.flatMap(unit_of))].sort((a, b) => a - b);
	}

	// Copy of the table with only the given logical columns: cells outside them are dropped, cells
	// spanning them keep the right colspan. A caption row on top of the header names the part and
	// its first / last column; the header repeats on every page, so does the caption.
	function slice_table(table, model, keys, cols, index, total) {
		const keep = new Set(cols);
		const copy = table.cloneNode(true);
		for (const cell of table_grid(copy).cells) {
			let kept = 0;
			for (let c = cell.start; c < cell.start + cell.span; c++) if (keep.has(c)) kept += 1;
			if (!kept) cell.el.remove();
			else if (kept !== cell.span) cell.el.setAttribute("colspan", kept);
		}
		const colgroup = copy.querySelector(":scope > colgroup");
		if (colgroup) {
			Array.from(colgroup.children).forEach((col, i) => !keep.has(i) && col.remove());
		}
		const data = cols.filter((c) => !keys.includes(c));
		const first = model.columns[data[0]]?.label || "";
		const last = model.columns[data[data.length - 1]]?.label || "";
		const thead = copy.tHead || copy.createTHead();
		const caption = document.createElement("tr");
		caption.className = "pp-part-row";
		caption.innerHTML = `<th colspan="${cols.length}">${pp.esc(
			__("Columns part {0} of {1}", [index + 1, total])
		)}${
			first ? `: ${pp.esc(first)}${last && last !== first ? ` – ${pp.esc(last)}` : ""}` : ""
		}</th>`;
		thead.insertBefore(caption, thead.firstChild);
		return { table: copy, cols };
	}

	// Logical grid of a table (rowspan / colspan aware): cells with their row, first column and span.
	function table_grid(table) {
		const rows = [];
		if (table.tHead) rows.push(...table.tHead.rows);
		for (const body of table.tBodies) rows.push(...body.rows);
		if (table.tFoot) rows.push(...table.tFoot.rows);
		const taken = [];
		const cells = [];
		let count = 0;
		rows.forEach((tr, r) => {
			taken[r] = taken[r] || [];
			let c = 0;
			for (const el of Array.from(tr.cells)) {
				while (taken[r][c]) c++;
				const span = Math.max(1, parseInt(el.getAttribute("colspan")) || 1);
				const rowspan = Math.max(1, parseInt(el.getAttribute("rowspan")) || 1);
				for (let dr = 0; dr < rowspan; dr++) {
					taken[r + dr] = taken[r + dr] || [];
					for (let dc = 0; dc < span; dc++) taken[r + dr][c + dc] = true;
				}
				cells.push({ el, row: r, start: c, span });
				c += span;
				count = Math.max(count, c);
			}
		});
		const cols = table.querySelectorAll(":scope > colgroup > col").length;
		const head_first = table.tHead && table.tHead.rows.length ? 0 : -1;
		return { cells, count: Math.max(count, cols), head_first };
	}

	function cell_padding(table) {
		const cell = table.querySelector("td, th");
		if (!cell) return 8;
		const style = getComputedStyle(cell);
		return parseFloat(style.paddingLeft) + parseFloat(style.paddingRight);
	}

	// Width of a string at f pt (bold, the widest case): the larger of the browser's and
	// wkhtmltopdf's layout (see pdf_width).
	let measure_ctx;
	function text_width(text, f) {
		measure_ctx = measure_ctx || document.createElement("canvas").getContext("2d");
		const px = f * PT;
		measure_ctx.font = `bold ${px}px "${FONT_FAMILY}", Arial, sans-serif`;
		const chrome = measure_ctx.measureText(text).width * FIT_SLACK;
		return Math.max(
			chrome,
			pdf_width(text, {
				fontWeight: "bold",
				fontSize: `${px}px`,
				fontFamily: `"${FONT_FAMILY}", Arial, sans-serif`,
			})
		);
	}

	// Check of the final layout in the real DOM: no number, and no column header word, wider than
	// its column, here and in the PDF (see pdf_width).
	function fits(table) {
		if (table.scrollWidth > table.parentElement.clientWidth + 1) return false;
		const range = document.createRange();
		for (const cell of table.querySelectorAll("td.pp-num, th")) {
			if (cell.closest("tr.pp-part-row")) continue;
			const style = getComputedStyle(cell);
			const room =
				cell.clientWidth -
				parseFloat(style.paddingLeft) -
				parseFloat(style.paddingRight) +
				0.5;
			// Headers wrap between words, not inside them: each word must fit. Numbers never wrap.
			const pieces = cell.tagName === "TH" ? words_of(cell, range) : [text_of(cell, range)];
			for (const [text, width] of pieces) {
				if (Math.max(width * FIT_SLACK, pdf_width(text, style)) > room) return false;
			}
		}
		return true;
	}

	// [[word, width in px], ...] of a header cell.
	function words_of(cell, range) {
		const words = [];
		const walker = document.createTreeWalker(cell, NodeFilter.SHOW_TEXT);
		while (walker.nextNode()) {
			const node = walker.currentNode;
			const re = /\S+/g;
			let m;
			while ((m = re.exec(node.nodeValue))) {
				range.setStart(node, m.index);
				range.setEnd(node, m.index + m[0].length);
				words.push([m[0], range.getBoundingClientRect().width]);
			}
		}
		return words;
	}

	function text_of(cell, range) {
		range.selectNodeContents(cell);
		return [cell.textContent.trim(), range.getBoundingClientRect().width];
	}

	// Width of the text as wkhtmltopdf lays it out: hinted glyphs at a whole-pixel font size, each
	// advance rounded to whole pixels (e.g. bold "without" at 9.67px: 31px here, 35px in the PDF).
	const glyph_widths = new Map();
	let glyph_ctx;
	function pdf_width(text, style) {
		const font = `${style.fontWeight} ${Math.round(parseFloat(style.fontSize))}px ${
			style.fontFamily
		}`;
		glyph_ctx = glyph_ctx || document.createElement("canvas").getContext("2d");
		glyph_ctx.font = font;
		let total = 0;
		for (const ch of text) {
			const key = `${font}|${ch}`;
			let width = glyph_widths.get(key);
			if (width == null) {
				width = Math.round(glyph_ctx.measureText(ch).width);
				glyph_widths.set(key, width);
			}
			total += width;
		}
		return total;
	}

	// ------------------------------------------------------------------ pages

	// Splits the content into pages of at most `avail` px each: what comes before the table goes on
	// the first page, every page repeats the colgroup and thead, and what comes after the table goes
	// on the last page when it fits, else on pages of its own. Rows are never split.
	function paginate(root, avail) {
		const table = root.querySelector("table.pp-table");
		if (!table) return [root.innerHTML];
		const children = Array.from(root.children);
		const before = children.filter((el) => el.compareDocumentPosition(table) & 4);
		const after = children.filter((el) => el.compareDocumentPosition(table) & 2);
		const thead = table.tHead;
		const head_h = thead ? thead.getBoundingClientRect().height : 0;
		const shell = table.cloneNode(false).outerHTML.replace(/<\/table>$/, "");
		const colgroup = table.querySelector(":scope > colgroup");
		const top = `${shell}${colgroup ? colgroup.outerHTML : ""}${
			thead ? thead.outerHTML : ""
		}<tbody>`;
		const rows = Array.from(table.tBodies).flatMap((b) => Array.from(b.rows));
		const heights = new Map(rows.map((r) => [r, r.getBoundingClientRect().height]));
		const sum = (list) => list.reduce((a, r) => a + heights.get(r), 0);
		const lead_h = before.reduce((a, el) => a + outer_height(el), 0);

		const groups = [];
		let current = [];
		let used = lead_h + head_h;
		for (const row of rows) {
			const h = heights.get(row);
			if (current.length && used + h > avail) {
				const carry = [];
				// A heading stays with its first row; a total with the row above it.
				while (
					current.length > 1 &&
					current[current.length - 1].classList.contains("pp-keep-next")
				) {
					carry.unshift(current.pop());
				}
				let pull = row.classList.contains("pp-keep-prev");
				while (pull && current.length > 1 && !carry.length) {
					const moved = current.pop();
					carry.unshift(moved);
					pull = moved.classList.contains("pp-keep-prev");
				}
				groups.push(current);
				current = carry;
				used = head_h + sum(carry);
			}
			current.push(row);
			used += h;
		}
		if (current.length || !groups.length) groups.push(current);

		const pages = groups.map(
			(g) => `${top}${g.map((r) => r.outerHTML).join("")}</tbody></table>`
		);
		pages[0] = before.map((el) => el.outerHTML).join("") + pages[0];

		// Notes etc. after the table: on the last page when they fit, else on pages of their own.
		let left = avail - used;
		let page = null;
		for (const el of after) {
			const h = outer_height(el);
			if (page === null && h <= left) {
				pages[pages.length - 1] += el.outerHTML;
				left -= h;
				continue;
			}
			if (page === null || h > left) {
				pages.push("");
				page = pages.length - 1;
				left = avail;
			}
			pages[page] += el.outerHTML;
			left -= h;
		}
		return pages;
	}

	function outer_height(el) {
		const style = getComputedStyle(el);
		return (
			el.getBoundingClientRect().height +
			parseFloat(style.marginTop) +
			parseFloat(style.marginBottom)
		);
	}

	function value_of(value, ctx) {
		return typeof value === "function" ? value(ctx) : value;
	}

	function font_faces(base) {
		return [
			["normal", "LiberationSans-Regular.ttf"],
			["bold", "LiberationSans-Bold.ttf"],
		]
			.map(
				([weight, file]) =>
					`@font-face { font-family: "${FONT_FAMILY}"; font-weight: ${weight}; font-style: normal;
					src: url("${base}${file}") format("truetype"); }`
			)
			.join("\n");
	}

	function load_fonts() {
		add_style("pp-fonts", font_faces(FONT_URL));
		if (!document.fonts) return Promise.resolve();
		return Promise.all([
			document.fonts.load(`8pt "${FONT_FAMILY}"`),
			document.fonts.load(`bold 8pt "${FONT_FAMILY}"`),
		]).catch(() => null);
	}

	function add_style(id, css) {
		if (!document.getElementById(id)) {
			$("<style>").attr("id", id).text(css).appendTo(document.head);
		}
	}

	async function error_message(response) {
		try {
			const r = await response.json();
			const messages = r._server_messages ? JSON.parse(r._server_messages) : [];
			const text = messages.map((m) => {
				try {
					return JSON.parse(m).message;
				} catch {
					return m;
				}
			});
			return $("<div>")
				.html(text.join("\n") || r.exception || r.exc_type || response.statusText)
				.text();
		} catch {
			return `${response.status} ${response.statusText}`;
		}
	}
})();
