"""Organization lookup search must use membership, not the owner column.

The search dialog loads the foreign-key table name from table_object.name.
That stored name is lowercase ("organization"). get_search_results only
switches to the organization id list when the name is exactly "Organization",
so the request keeps rows whose organization_id is already in the caller's
list. That list always includes the shared Everyone organization.

These checks fail while that comparison is case-sensitive. They pass when an
organization lookup returns only rows whose own id is in the caller's
organization list: the caller's org, its descendants, and Everyone itself.
A row owned by Everyone, or by the caller's org, stays hidden when the caller
is not a member of that row.
"""
import json
import os
import unittest
import uuid

os.environ.setdefault("SECRET_KEY", "test-secret")
os.environ.setdefault("SECURITY_PASSWORD_SALT", "test-salt")
os.environ.setdefault("DB_USER", "iggybase")
os.environ.setdefault("DB_PASSWORD", "change-me")
os.environ.setdefault("DB_HOST", "127.0.0.1")
os.environ.setdefault("DB_PORT", "3306")
os.environ["DATA_DB_NAME"] = "iggybase_orglookup"
os.environ.setdefault("UPLOAD_FOLDER", "/tmp/iggybase-uploads")
os.environ.setdefault("FILE_FOLDER", "/tmp/iggybase-files")
os.environ.setdefault("ALLOWED_EXTENSIONS", "pdf,csv")

import pymysql

_ROOT_PASSWORD = os.environ.get("MYSQL_ROOT_PASSWORD", "change-me")
_conn = pymysql.connect(
    host=os.environ["DB_HOST"],
    port=int(os.environ["DB_PORT"]),
    user="root",
    password=_ROOT_PASSWORD,
)
try:
    with _conn.cursor() as _cur:
        _cur.execute("DROP DATABASE IF EXISTS iggybase_orglookup")
        _cur.execute(
            "CREATE DATABASE iggybase_orglookup CHARACTER SET utf8mb4 "
            "COLLATE utf8mb4_unicode_ci"
        )
        _cur.execute(
            "GRANT ALL PRIVILEGES ON iggybase_orglookup.* TO 'iggybase'@'%'"
        )
        _cur.execute("FLUSH PRIVILEGES")
    _conn.commit()
finally:
    _conn.close()

from flask_security.utils import hash_password
from iggybase import create_app
from iggybase.admin import models
from iggybase.database import db_session, init_db

PASSWORD = "lookup-secret"
EMAIL = "lookup-user@example.com"

# Names and notes that must not come back for a caller who is not a member.
SEALED_EVERYONE = "sealed-everyone-lab"
SEALED_EVERYONE_NOTE = "sealed-everyone-note"
SEALED_OWNED = "sealed-caller-owned-lab"
SEALED_OWNED_NOTE = "sealed-caller-owned-note"
SEALED_OUTSIDER = "sealed-outsider-lab"
# Names the caller belongs to, including a child whose owner column is not.
MEMBER_CALLER = "member-caller-lab"
MEMBER_CHILD = "member-child-lab"
MEMBER_CHILD_NOTE = "member-child-note"


def _add(model, **kwargs):
    row = model()
    for key, value in kwargs.items():
        setattr(row, key, value)
    db_session.add(row)
    return row


def _seed_module():
    init_db()
    _add(models.Module, name="core", blueprint=True, active=True)
    db_session.commit()


def _seed_world(app):
    with app.app_context():
        root = _add(models.Organization, name="facility-root", active=True)
        everyone = _add(models.Organization, name="Everyone", active=True)
        outsider = _add(models.Organization, name="outsider-org", active=True)
        db_session.flush()
        root.organization_id = root.id
        everyone.organization_id = everyone.id
        outsider.organization_id = outsider.id

        # Owned by the facility root, the same way new_group stores a lab.
        # The caller is a member of this row, not of the root.
        caller = _add(
            models.Organization,
            name=MEMBER_CALLER,
            active=True,
            organization_id=root.id,
            parent_id=root.id,
        )
        db_session.flush()
        # Descendant of the caller's lab, but the owner column is an org the
        # caller does not belong to. Membership is the id, not the owner.
        child = _add(
            models.Organization,
            name=MEMBER_CHILD,
            description=MEMBER_CHILD_NOTE,
            active=True,
            organization_id=outsider.id,
            parent_id=caller.id,
        )
        # Not a member and not a descendant. Owner is Everyone, which is
        # always in org_ids, so the owner-column filter returns this row.
        sealed_everyone = _add(
            models.Organization,
            name=SEALED_EVERYONE,
            description=SEALED_EVERYONE_NOTE,
            active=True,
            organization_id=everyone.id,
        )
        # Not a member and not a descendant. Owner is the caller's own lab,
        # which is already in org_ids.
        sealed_owned = _add(
            models.Organization,
            name=SEALED_OWNED,
            description=SEALED_OWNED_NOTE,
            active=True,
            organization_id=caller.id,
        )
        sealed_outsider = _add(
            models.Organization,
            name=SEALED_OUTSIDER,
            active=True,
            organization_id=outsider.id,
        )
        db_session.flush()

        level = _add(
            models.Level,
            name="user",
            active=True,
            order=1,
            organization_id=root.id,
        )
        facility = _add(
            models.Facility,
            name="lab",
            active=True,
            organization_id=root.id,
            root_organization_id=root.id,
        )
        db_session.flush()
        role = _add(
            models.Role,
            name="lab-user",
            active=True,
            organization_id=root.id,
            facility_id=facility.id,
            level_id=level.id,
        )
        db_session.flush()
        user = _add(
            models.User,
            name="lookup-user",
            email=EMAIL,
            password=hash_password(PASSWORD),
            fs_uniquifier=uuid.uuid4().hex,
            active=True,
            verified=True,
            organization_id=caller.id,
        )
        db_session.flush()
        user_role = _add(
            models.UserRole,
            name="lookup-user-role",
            active=True,
            organization_id=root.id,
            user_id=user.id,
            role_id=role.id,
        )
        db_session.flush()
        user.current_user_role_id = user_role.id
        _add(
            models.UserOrganization,
            name="lookup-user-caller",
            active=True,
            organization_id=root.id,
            user_id=user.id,
            user_organization_id=caller.id,
            default_organization=True,
        )

        module = db_session.query(models.Module).filter_by(name="core").one()
        _add(
            models.ModuleFacility,
            name="lab-core",
            active=True,
            organization_id=root.id,
            facility_id=facility.id,
            module_id=module.id,
        )
        for path in ("search", "search_results"):
            route = _add(
                models.Route,
                name="core-" + path,
                active=True,
                organization_id=root.id,
                module_id=module.id,
                url_path=path,
            )
            db_session.flush()
            _add(
                models.RouteRole,
                name="role-" + path,
                active=True,
                organization_id=root.id,
                role_id=role.id,
                route_id=route.id,
            )

        data_type = _add(
            models.DataType,
            name="string",
            active=True,
            organization_id=root.id,
            db_data_type="varchar",
        )
        for table_name, admin in (
            ("table_object", True),
            ("table_object_role", True),
            ("organization", True),
            ("widget", False),
        ):
            _add(
                models.TableObject,
                name=table_name,
                active=True,
                organization_id=root.id,
                admin_table=admin,
            )
        db_session.flush()
        tables = {
            row.name: row
            for row in db_session.query(models.TableObject).all()
        }
        # The product stores the lowercase table name. The search special
        # case compares it to the capitalized class name.
        assert tables["organization"].name == "organization"
        assert tables["organization"].name != "Organization"

        for table in tables.values():
            _add(
                models.TableObjectRole,
                name="tor-" + table.name,
                active=True,
                organization_id=root.id,
                role_id=role.id,
                table_object_id=table.id,
            )
        org_name = _add(
            models.Field,
            name="organization-name",
            active=True,
            organization_id=root.id,
            display_name="name",
            table_object_id=tables["organization"].id,
            data_type_id=data_type.id,
        )
        org_description = _add(
            models.Field,
            name="organization-description",
            active=True,
            organization_id=root.id,
            display_name="description",
            table_object_id=tables["organization"].id,
            data_type_id=data_type.id,
        )
        widget_org = _add(
            models.Field,
            name="widget-org",
            active=True,
            organization_id=root.id,
            display_name="org",
            table_object_id=tables["widget"].id,
            data_type_id=data_type.id,
            foreign_key_table_object_id=tables["organization"].id,
        )
        db_session.flush()
        for field, search in (
            (org_name, True),
            (org_description, True),
            (widget_org, False),
        ):
            _add(
                models.FieldRole,
                name="fr-" + field.name,
                active=True,
                organization_id=root.id,
                role_id=role.id,
                field_id=field.id,
                display_name=field.display_name,
                visible=True,
                search_field=search,
                order=1,
            )
        db_session.commit()
        # Keep the rows referenced so the filter targets are obvious.
        assert child.name == MEMBER_CHILD
        assert sealed_everyone.organization_id == everyone.id
        assert sealed_owned.organization_id == caller.id
        assert sealed_outsider.organization_id == outsider.id


class OrganizationLookupColumnTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _seed_module()
        cls.app = create_app()
        cls.app.testing = True
        cls.app.config["PROPAGATE_EXCEPTIONS"] = True
        cls.app.config["WTF_CSRF_ENABLED"] = False
        _seed_world(cls.app)

    @classmethod
    def tearDownClass(cls):
        db_session.remove()

    def setUp(self):
        self.client = self.app.test_client()
        login = self.client.post(
            "/login",
            data={"email": EMAIL, "password": PASSWORD, "submit": "Login"},
        )
        self.assertIn(
            login.status_code,
            (302, 303),
            login.get_data(as_text=True)[:1500],
        )

    def test_name_search_returns_membership_only(self):
        response = self._search(value="lab", modal_open=True)
        self.assertEqual(200, response.status_code, response.get_data(as_text=True)[:2000])
        body = response.get_data(as_text=True)

        self.assertIn(MEMBER_CALLER, body)
        self.assertIn(MEMBER_CHILD, body)
        self.assertIn(MEMBER_CHILD_NOTE, body)

        self.assertNotIn(SEALED_EVERYONE, body)
        self.assertNotIn(SEALED_EVERYONE_NOTE, body)
        self.assertNotIn(SEALED_OWNED, body)
        self.assertNotIn(SEALED_OWNED_NOTE, body)
        self.assertNotIn(SEALED_OUTSIDER, body)

    def test_description_search_does_not_return_unowned_orgs(self):
        leaked = self._search(
            value="",
            modal_open=True,
            extra={"search_description": SEALED_EVERYONE_NOTE},
            by_field=False,
        )
        self.assertEqual(200, leaked.status_code, leaked.get_data(as_text=True)[:2000])
        leaked_body = leaked.get_data(as_text=True)
        self.assertNotIn(SEALED_EVERYONE, leaked_body)
        self.assertNotIn(SEALED_EVERYONE_NOTE, leaked_body)
        self.assertNotIn(SEALED_OWNED, leaked_body)

        owned_by_caller = self._search(
            value="",
            modal_open=True,
            extra={"search_description": SEALED_OWNED_NOTE},
            by_field=False,
        )
        owned_body = owned_by_caller.get_data(as_text=True)
        self.assertEqual(200, owned_by_caller.status_code, owned_body[:2000])
        self.assertNotIn(SEALED_OWNED, owned_body)
        self.assertNotIn(SEALED_OWNED_NOTE, owned_body)

        member = self._search(
            value="",
            modal_open=True,
            extra={"search_description": MEMBER_CHILD_NOTE},
            by_field=False,
        )
        member_body = member.get_data(as_text=True)
        self.assertEqual(200, member.status_code, member_body[:2000])
        self.assertIn(MEMBER_CHILD, member_body)
        self.assertIn(MEMBER_CHILD_NOTE, member_body)

    def _search(self, value, modal_open, extra=None, by_field=True):
        # table_name is the source table. The dialog resolves the foreign
        # key and searches table_object.name, which is "organization".
        vals = {
            "table_name": "widget",
            "input_id": "widget-org-1",
            "display_name": "org",
            "value": value,
            "field_key": "widget|org",
            "modal_open": modal_open,
        }
        if by_field:
            vals["by_field"] = value
        if extra:
            vals.update(extra)
        return self.client.post(
            "/lab/core/search_results",
            query_string={"search_vals": json.dumps(vals)},
        )


if __name__ == "__main__":
    unittest.main()
