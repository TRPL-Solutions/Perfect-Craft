# Copyright (c) 2026, TRPL Solutions and contributors
# For license information, please see license.txt

"""Every pc_production DocType that has permission rules can be managed through Role Permission
Manager. Child tables have no rules of their own and are skipped.

Frappe refuses a rule that grants Import on a DocType without "Allow Import", and it re-validates
every rule of the DocType whenever one rule is added or changed. A single inconsistent standard
rule therefore blocks all permission management for that DocType.

Everything runs in one transaction, rolled back per DocType; nothing is committed. The role used
is a throwaway one created inside that transaction.
"""

import frappe
from frappe.core.doctype.doctype.doctype import validate_permissions
from frappe.core.page.permission_manager import permission_manager
from frappe.tests.utils import FrappeTestCase

PTYPES = (
	"read", "write", "create", "delete", "submit", "cancel", "amend",
	"report", "import", "export", "print", "email", "share",
)  # fmt: skip


def app_doctypes_with_permissions():
	modules = frappe.get_all("Module Def", filters={"app_name": "pc_production"}, pluck="name")
	return [
		dt
		for dt in frappe.get_all("DocType", filters={"module": ["in", modules], "istable": 0}, pluck="name")
		if frappe.db.exists("DocPerm", {"parent": dt})
	]


def rules(doctype, table):
	"""{(role, permlevel, if_owner): {ptype: 0/1}} for a DocType's DocPerm or Custom DocPerm rows."""
	fields = ["role", "permlevel", "if_owner", *[f"`{ptype}`" for ptype in PTYPES]]
	return {
		(p.role, p.permlevel, p.if_owner): {ptype: p.get(ptype) or 0 for ptype in PTYPES}
		for p in frappe.get_all(table, filters={"parent": doctype}, fields=fields)
	}


class TestRolePermissions(FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.doctypes = app_doctypes_with_permissions()
		self.assertIn("Transporter Rate", self.doctypes)

	def tearDown(self):
		frappe.db.rollback()

	def test_standard_permissions_are_valid(self):
		for doctype in self.doctypes:
			with self.subTest(doctype=doctype):
				meta = frappe.get_meta(doctype)
				for perm in meta.permissions:
					if perm.get("import"):
						self.assertTrue(meta.allow_import, f"{perm.role} has Import but Allow Import is off")
				validate_permissions(frappe.get_doc("DocType", doctype))

	def test_administrator_can_manage_permissions(self):
		for doctype in self.doctypes:
			with self.subTest(doctype=doctype):
				frappe.db.savepoint("role_permissions")
				try:
					self.assert_manageable(doctype)
				finally:
					frappe.db.rollback(save_point="role_permissions")
					frappe.clear_cache(doctype=doctype)

	def assert_manageable(self, doctype):
		"""Add a rule for a new role, change it, change a pre-existing rule, remove the new rule."""
		# the rules in force: a site's own customisation if it has one, else the standard rules
		customised = frappe.db.exists("Custom DocPerm", {"parent": doctype})
		before = rules(doctype, "Custom DocPerm" if customised else "DocPerm")

		role_name = f"_Test Perm Role {frappe.generate_hash(length=6)}"
		role = frappe.get_doc({"doctype": "Role", "role_name": role_name, "desk_access": 1}).insert().name

		permission_manager.add(doctype, role, 0)
		added = rules(doctype, "Custom DocPerm")
		self.assertEqual(added[(role, 0, 0)]["read"], 1)
		# every pre-existing rule is carried over unchanged, Import included
		self.assertEqual({key: value for key, value in added.items() if key[0] != role}, before)

		# Import may only be granted where the DocType allows import (Frappe refuses it otherwise)
		importable = int(bool(frappe.get_meta(doctype).allow_import))
		for ptype in ("write", "create", "export", *(("import",) if importable else ())):
			permission_manager.update(doctype, role, 0, ptype, 1)
		permission_manager.update(doctype, role, 0, "write", 0)
		updated = rules(doctype, "Custom DocPerm")[(role, 0, 0)]
		self.assertEqual(
			(updated["write"], updated["create"], updated["export"], updated["import"]), (0, 1, 1, importable)
		)

		existing_role = next(iter(before))[0]
		permission_manager.update(doctype, existing_role, 0, "print", 0)
		self.assertEqual(rules(doctype, "Custom DocPerm")[(existing_role, 0, 0)]["print"], 0)

		permission_manager.remove(doctype, role, 0)
		self.assertNotIn((role, 0, 0), rules(doctype, "Custom DocPerm"))
