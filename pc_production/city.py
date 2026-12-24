# Copyright (c) 2026, TRPL Solutions and contributors
# For license information, please see license.txt

"""City master helpers.

Every City field links to the City master (pc_production/doctype/city):
	App DocTypes: Area.city, Monthly Sales Target City.city, Delivery Note (Gate Pass).custom_city
	(custom field, fetched from the Area).
	Standard DocTypes, made Links by Property Setters in custom/<doctype>.json (no core file is
	changed): Address.city, Lead.city, Opportunity.city, Warehouse.city, Tax Rule.billing_city and
	Tax Rule.shipping_city.
	Forms outside a DocType that fill Address.city: the Customer / Supplier quick entry
	(public/js/pc_city.bundle.js) and the portal "addresses" Web Form (link_web_form_city_fields).
	Link fields on City clean their spacing in the browser too (pc_city.bundle.js).

normalize_city_fields runs on the documents that hold a City just before Frappe checks their
links (CityLinkNormalizer, added to their classes by extend_doctype_class in hooks.py: the link
check comes before before_insert / before_validate, so a document hook would be too late). It
cleans the spacing and replaces any capitalisation of an existing city with the
master's spelling, so " lahore " from a form, Data Import or the API is stored as "Lahore". A city
that is not in the master is left for Frappe's link check, which refuses it ("Could not find
City"); the user then picks the city or creates it from the dropdown.
"""

import unicodedata

import frappe

# {DocType: City fieldnames on the document itself}
CITY_FIELDS = {
	"Address": ("city",),
	"Area": ("city",),
	"Delivery Note": ("custom_city",),
	"Lead": ("city",),
	"Opportunity": ("city",),
	"Warehouse": ("city",),
	"Tax Rule": ("billing_city", "shipping_city"),
}
# {DocType: (child table fieldname, City fieldname of its rows)}
CITY_TABLE_FIELDS = {
	"Monthly Sales Target": (("cities", "city"),),
}


def normalize_city_name(value):
	"""Trimmed, with each run of whitespace inside reduced to one space ("" for nothing)."""
	return " ".join(str(value or "").split())


def find_city(value, exclude=None):
	"""Name of the City record matching `value` regardless of capitalisation and spacing, or None.
	exclude: a City name to ignore (the record being saved or renamed)."""
	value = normalize_city_name(value)
	if not value:
		return None
	key = value.casefold()
	# The database comparison is already case-insensitive; the check below also holds on a
	# case-sensitive collation and for names stored before spacing was normalised.
	candidates = frappe.get_all(
		"City",
		filters={"name": ["like", value.replace("%", "\\%").replace("_", "\\_")]},
		pluck="name",
	)
	if not candidates:
		candidates = frappe.get_all("City", pluck="name")
	for name in candidates:
		if name != exclude and normalize_city_name(name).casefold() == key:
			return name
	return None


def canonical_city(value):
	"""The master's spelling of `value` when the city exists, else `value` with clean spacing."""
	value = normalize_city_name(value)
	return (find_city(value) or value) if value else value


class CityLinkNormalizer:
	"""Mixin for the DocTypes in CITY_FIELDS / CITY_TABLE_FIELDS (extend_doctype_class)."""

	def _validate_links(self):
		normalize_city_fields(self)
		return super()._validate_links()


def normalize_city_fields(doc):
	for fieldname in CITY_FIELDS.get(doc.doctype, ()):
		if doc.get(fieldname):
			doc.set(fieldname, canonical_city(doc.get(fieldname)))
	for table, fieldname in CITY_TABLE_FIELDS.get(doc.doctype, ()):
		for row in doc.get(table) or []:
			if row.get(fieldname):
				row.set(fieldname, canonical_city(row.get(fieldname)))


@frappe.whitelist()
def get_existing_city(city_name: str, exclude: str | None = None):
	"""For the City form: the existing city that `city_name` duplicates, if any."""
	frappe.has_permission("City", "read", throw=True)
	return find_city(city_name, exclude=exclude)


# ============================================================
# MIGRATION OF THE FREE-TEXT CITIES (patches/create_city_master.py)
# ============================================================

# (DocType, City column) holding the cities before the City master: every field of CITY_FIELDS
# and CITY_TABLE_FIELDS (the Delivery Note column is the Gate Pass's City, a custom field).
CITY_SOURCES = (
	("Address", "city"),
	("Area", "city"),
	("Delivery Note", "custom_city"),
	("Monthly Sales Target City", "city"),
	("Lead", "city"),
	("Opportunity", "city"),
	("Warehouse", "city"),
	("Tax Rule", "billing_city"),
	("Tax Rule", "shipping_city"),
)


def preferred_spelling(counts):
	"""The spelling a city is created with, from {spelling: rows using it}: the most used one;
	on a tie the one with capitals mixed in ("Lahore" over "lahore" / "LAHORE"), then by name."""

	def rank(spelling):
		mixed = spelling not in (spelling.lower(), spelling.upper())
		return (-counts[spelling], not mixed, spelling)

	return min(counts, key=rank)


def migrate_city_values(dry_run=False):
	"""Create a City for every city in CITY_SOURCES and store each value in the City's spelling.

	Values are grouped regardless of capitalisation and spacing; an existing City record decides
	the spelling of its group, otherwise preferred_spelling does. Only City values change (written
	without touching `modified`, also on submitted Gate Passes); blank values stay blank. Running
	it again creates and changes nothing. Names that only look alike (another script, or spelt with
	other spaces / punctuation) are never merged: they are listed under "review" for a person to
	decide (City Rename -> Merge). dry_run also works before the City DocType exists (audit).

	Returns what it did (or would do, with dry_run): {"created": [City], "updated":
	{"DocType.column": rows}, "spellings": {City: [other spellings]}, "review": {"non_latin":
	[City], "look_alike": [[City, ...]]}}.
	"""
	has_master = frappe.db.table_exists("City")
	sources = [
		(dt, col) for dt, col in CITY_SOURCES if frappe.db.table_exists(dt) and frappe.db.has_column(dt, col)
	]
	rows = {}  # (doctype, column) -> [(name, value)]
	groups = {}  # casefold key -> {clean spelling: rows}
	for doctype, column in sources:
		values = frappe.db.sql(
			f"select name, `{column}` from `tab{doctype}` where ifnull(`{column}`, '') != ''"
		)
		rows[(doctype, column)] = values
		for _name, value in values:
			clean = normalize_city_name(value)
			if clean:
				counts = groups.setdefault(clean.casefold(), {})
				counts[clean] = counts.get(clean, 0) + 1

	created, canonical = [], {}
	for key, counts in groups.items():
		existing = find_city(next(iter(counts))) if has_master else None
		name = existing or preferred_spelling(counts)
		canonical[key] = name
		if not existing:
			created.append(name)
			if not dry_run:
				frappe.get_doc({"doctype": "City", "city_name": name}).insert(ignore_permissions=True)

	updated = {}
	for (doctype, column), values in rows.items():
		for name, value in values:
			clean = normalize_city_name(value)
			target = canonical.get(clean.casefold()) if clean else None
			if target is None or value == target:
				continue
			key = f"{doctype}.{column}"
			updated[key] = updated.get(key, 0) + 1
			if not dry_run:
				frappe.db.set_value(doctype, name, column, target, update_modified=False)

	spellings = {
		canonical[key]: sorted(s for s in counts if s != canonical[key])
		for key, counts in groups.items()
		if any(s != canonical[key] for s in counts)
	}
	names = set(canonical.values()) | (set(frappe.get_all("City", pluck="name")) if has_master else set())
	return {
		"created": sorted(created, key=str.casefold),
		"updated": updated,
		"spellings": spellings,
		"review": cities_to_review(names),
	}


def is_non_latin(name):
	"""True when a letter of `name` is not a Latin letter (e.g. Urdu "لاہور")."""
	return any(ch.isalpha() and not unicodedata.name(ch, "").startswith("LATIN") for ch in name)


def cities_to_review(names):
	"""Cities a person should look at; nothing here is merged automatically.
	non_latin: names written in another script (an Urdu name may be the same city as an English
	one, which cannot be decided safely by a program). look_alike: names equal once spaces and
	punctuation are ignored ("Mirpur Khas" / "Mirpurkhas", "D.G. Khan" / "DG Khan")."""
	squashed = {}
	for name in names:
		key = "".join(ch for ch in name.casefold() if ch.isalnum())
		squashed.setdefault(key, []).append(name)
	return {
		"non_latin": sorted(n for n in names if is_non_latin(n)),
		"look_alike": sorted(sorted(group) for group in squashed.values() if len(group) > 1),
	}


def link_web_form_city_fields():
	"""Web Forms on the DocTypes above (ERPNext's portal "addresses" form): their City field as a
	Link to City, like the DocType field. Web Form fields carry their own type, so the Property
	Setter does not reach them. Runs after every migrate (an ERPNext update re-syncs the form)."""
	fields = frappe.get_all(
		"Web Form Field",
		filters={"parenttype": "Web Form", "fieldtype": ["!=", "Link"]},
		fields=["name", "parent", "fieldname"],
	)
	changed = set()
	for field in fields:
		doctype = frappe.db.get_value("Web Form", field.parent, "doc_type")
		if field.fieldname in CITY_FIELDS.get(doctype, ()):
			frappe.db.set_value(
				"Web Form Field", field.name, {"fieldtype": "Link", "options": "City"}, update_modified=False
			)
			changed.add(field.parent)
	for web_form in changed:
		frappe.clear_document_cache("Web Form", web_form)
	return sorted(changed)


def print_migration_report(result):
	"""The migrate log's account of migrate_city_values (patches)."""
	print(
		"City master: {} cities created, values updated: {}".format(
			len(result["created"]), result["updated"] or "none"
		)
	)
	for city, others in result["spellings"].items():
		print(f"  {city}: merged {', '.join(repr(s) for s in others)}")
	review = result["review"]
	if review["non_latin"] or review["look_alike"]:
		print("City master: for manual review (not merged; use City > Rename > Merge if they are one city):")
		for name in review["non_latin"]:
			print(f"  other script: {name}")
		for group in review["look_alike"]:
			print(f"  look alike: {' / '.join(group)}")
