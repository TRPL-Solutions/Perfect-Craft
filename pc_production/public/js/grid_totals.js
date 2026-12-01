// Column totals in the footer of a form's child table grid (display only, nothing is saved).
//
//   pc_grid_totals.setup(frm, { items: ["qty", "amount"], taxes: ["amount"] });
//
// Call it from the form's refresh. The totals row is a copy of the grid's own header row, so
// column widths, sticky columns and the user's column settings line up by themselves. It is
// redrawn after every grid refresh (rows added, removed, fetched, refresh_field) and after a
// listed field is edited in a row. Totals cover all rows of the table, not only the visible
// page, and appear only under listed fields that are visible columns.

window.pc_grid_totals = window.pc_grid_totals || {
	bound: {},

	setup(frm, tables) {
		frm._pc_grid_totals = tables;
		pc_grid_totals.add_style();

		Object.keys(tables).forEach((table) => {
			const grid = frm.fields_dict[table] && frm.fields_dict[table].grid;
			if (!grid || !grid.wrapper) return;

			// Grid.refresh() ends with wrapper.trigger("change"); input changes bubble up too
			grid.wrapper.off("change.pc_grid_totals").on("change.pc_grid_totals", () => {
				pc_grid_totals.schedule(frm, table);
			});

			// Child field events (a cell edit doesn't refresh the whole grid), registered once
			const handlers = {};
			tables[table].forEach((fieldname) => {
				const key = `${grid.doctype}:${fieldname}`;
				if (pc_grid_totals.bound[key]) return;
				pc_grid_totals.bound[key] = true;
				handlers[fieldname] = (frm) => pc_grid_totals.schedule(frm, table);
			});
			if (Object.keys(handlers).length) frappe.ui.form.on(grid.doctype, handlers);

			pc_grid_totals.render(frm, table);
		});
	},

	schedule(frm, table) {
		frm._pc_grid_totals_timer = frm._pc_grid_totals_timer || {};
		clearTimeout(frm._pc_grid_totals_timer[table]);
		frm._pc_grid_totals_timer[table] = setTimeout(() => pc_grid_totals.render(frm, table), 50);
	},

	render(frm, table) {
		const fields = (frm._pc_grid_totals || {})[table];
		const grid = frm.fields_dict[table] && frm.fields_dict[table].grid;
		if (!fields || !grid || !grid.wrapper) return;

		const $form_grid = grid.wrapper.find(".form-grid:first");
		$form_grid.children(".pc-grid-totals").remove();

		const rows = frm.doc[table] || [];
		const $header = $form_grid.find(".grid-heading-row .grid-row:not(.filter-row):first");
		if (!rows.length || !$header.length) return;

		const $row = $header.clone(false);
		// Keep the checkbox and settings icon (hidden) so every column keeps the header's width
		$row.find(".grid-col-resize-handle").remove();
		$row.find(".row-check input").prop("disabled", true).css("visibility", "hidden");
		$row.find(".row-index").html(`<span>${__("Total")}</span>`);
		$row.find(".grid-static-col:not(.row-index):not([data-fieldname])")
			.children()
			.css("visibility", "hidden");
		$row.find(".col")
			.removeAttr("tabindex title")
			.removeClass("pointer sortable-handle")
			.off();

		$row.find(".grid-static-col[data-fieldname]").each(function () {
			const $col = $(this);
			const fieldname = $col.attr("data-fieldname");
			const $area = $col.find(".static-area").removeClass("reqd").empty();
			if (!fields.includes(fieldname)) return;

			const df = grid.docfields.find((d) => d.fieldname === fieldname);
			if (!df) return;
			const total = pc_grid_totals.total(rows, fieldname);
			$area.html(frappe.format(total, df, { inline: true }, frm.doc));
			$col.attr("title", __("Total {0}", [__(df.label, null, grid.doctype)]));
		});

		$('<div class="pc-grid-totals"></div>')
			.append($row)
			.insertAfter($form_grid.find(".grid-body:first"));
	},

	total(rows, fieldname) {
		let total = 0;
		rows.forEach((row) => (total += flt(row[fieldname])));
		return flt(total, precision(fieldname, rows[0]));
	},

	add_style() {
		if (document.getElementById("pc-grid-totals-style")) return;
		$(`<style id="pc-grid-totals-style">
			.form-grid .pc-grid-totals { border-top: 1px solid var(--table-border-color); }
			.form-grid .pc-grid-totals .grid-row { background-color: var(--subtle-fg); }
			.form-grid .pc-grid-totals .grid-static-col,
			.form-grid .pc-grid-totals .row-check,
			.form-grid .pc-grid-totals .row-index {
				height: 32px;
				padding: 6px 8px !important;
				background-color: var(--subtle-fg);
				color: var(--text-color);
				font-weight: var(--weight-semibold, 600);
				cursor: default;
			}
			.form-grid .pc-grid-totals .row-check,
			.form-grid .pc-grid-totals .row-index { position: sticky; left: 0; z-index: 1; }
			.form-grid .pc-grid-totals .row-index { left: 31px; }
		</style>`).appendTo("head");
	},
};
