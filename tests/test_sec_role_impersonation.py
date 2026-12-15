"""A signed-in user must not take another person's role by storing that
membership id.

Bulk row update writes current_user_role_id on a user row in the caller's
organizations, with no check that the id is one of the caller's memberships.
The next request loads whichever membership has that id. These tests plant
another user's membership id through that endpoint, then require the caller's
own role for table reads, summaries, admin checks, user switching, route
rebuilds, and a later bulk write.

They fail while that load ignores the membership's user id. The stored id may
remain. Authorization has to ignore it and use a membership that belongs to
the signed-in user. Loading the role from the stored id again, without also
requiring that same row's user id, still fails these tests.

ensure_stored_home also reads the membership by id, at startup, and only
copies a home path. It does not authorize a request, so it is not covered here.
"""
import json
import os
import re
import unittest
import uuid

os.environ.setdefault("SECRET_KEY", "test-secret")
os.environ.setdefault("SECURITY_PASSWORD_SALT", "test-salt")
os.environ.setdefault("DB_USER", "iggybase")
os.environ.setdefault("DB_PASSWORD", "change-me")
os.environ.setdefault("DB_HOST", "127.0.0.1")
os.environ.setdefault("DB_PORT", "3306")
os.environ["DATA_DB_NAME"] = "iggybase_sec9"
os.environ.setdefault("UPLOAD_FOLDER", "/tmp/iggybase-uploads")
os.environ.setdefault("FILE_FOLDER", "/tmp/iggybase-sec9-files")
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
        _cur.execute("DROP DATABASE IF EXISTS iggybase_sec9")
        _cur.execute(
            "CREATE DATABASE iggybase_sec9 CHARACTER SET utf8mb4 "
            "COLLATE utf8mb4_unicode_ci"
        )
        _cur.execute(
            "GRANT ALL PRIVILEGES ON iggybase_sec9.* TO 'iggybase'@'%'"
        )
        _cur.execute("FLUSH PRIVILEGES")
    _conn.commit()
finally:
    _conn.close()

from flask_security.utils import hash_password
from iggybase import create_app
from iggybase.admin import models
from iggybase.database import db_session, init_db

NONADMIN_EMAIL = "nonadmin@example.com"
NONADMIN_PASSWORD = "nonadmin-secret"
ADMIN_EMAIL = "admin@example.com"
ADMIN_PASSWORD = "admin-secret"
TARGET_PASSWORD = "target-secret"
SECRET_NAME = "hidden-institution"
SECRET_DESCRIPTION = "role-boundary-marker"
STOLEN_DESCRIPTION = "taken-over-marker"
ADMIN_MENU = "Ledger Switch"
ADMIN_BUTTON = "Open Ledger Admin"
SUMMARY_TITLE = "Hidden Ledger"
_CSRF_META = re.compile(r'<meta name="csrf-token"[^>]*>')


def _visible(response):
    """Response text with the session token meta tag removed.

    Failure output must not record that token.
    """
    return _CSRF_META.sub("", response.get_data(as_text=True))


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


def _user(name, email, password, organization_id):
    return _add(
        models.User,
        name=name,
        email=email,
        password=hash_password(password),
        fs_uniquifier=uuid.uuid4().hex,
        active=True,
        verified=True,
        organization_id=organization_id,
    )


def _page(name, template, organization_id):
    _add(
        models.PageForm,
        name=name,
        active=True,
        organization_id=organization_id,
        page_title=name,
        page_header=name,
        page_template=template,
    )


def _seed_world(app):
    with app.app_context():
        root = _add(models.Organization, name="facility-root", active=True)
        everyone = _add(models.Organization, name="Everyone", active=True)
        db_session.flush()
        root.organization_id = root.id
        everyone.organization_id = root.id
        everyone.parent_id = root.id
        lab_org = _add(
            models.Organization,
            name="lab-org",
            active=True,
            organization_id=root.id,
            parent_id=root.id,
        )
        hidden = _add(
            models.Organization,
            name="hidden-lab",
            active=True,
            organization_id=root.id,
            parent_id=root.id,
        )
        db_session.flush()

        user_level = _add(
            models.Level, name="user", active=True, order=2, organization_id=root.id
        )
        admin_level = _add(
            models.Level, name=" Admin ", active=True, order=1, organization_id=root.id
        )
        facility = _add(
            models.Facility,
            name="lab",
            active=True,
            organization_id=root.id,
            root_organization_id=root.id,
        )
        db_session.flush()
        user_role = _add(
            models.Role,
            name="lab-user",
            active=True,
            organization_id=root.id,
            facility_id=facility.id,
            level_id=user_level.id,
        )
        admin_role = _add(
            models.Role,
            name="lab-admin",
            active=True,
            organization_id=root.id,
            facility_id=facility.id,
            level_id=admin_level.id,
        )
        db_session.flush()

        nonadmin = _user("nonadmin", NONADMIN_EMAIL, NONADMIN_PASSWORD, lab_org.id)
        admin = _user("admin-user", ADMIN_EMAIL, ADMIN_PASSWORD, lab_org.id)
        target = _user("target-user", "target@example.com", TARGET_PASSWORD, hidden.id)
        db_session.flush()

        nonadmin_link = _add(
            models.UserRole,
            name="nonadmin-lab-user",
            active=True,
            organization_id=root.id,
            user_id=nonadmin.id,
            role_id=user_role.id,
        )
        admin_link = _add(
            models.UserRole,
            name="admin-lab-admin",
            active=True,
            organization_id=root.id,
            user_id=admin.id,
            role_id=admin_role.id,
        )
        # The target shares the caller's ordinary role, which is what
        # change_user matches, and also holds the administrator role.
        _add(
            models.UserRole,
            name="target-lab-user",
            active=True,
            organization_id=root.id,
            user_id=target.id,
            role_id=user_role.id,
        )
        _add(
            models.UserRole,
            name="target-lab-admin",
            active=True,
            organization_id=root.id,
            user_id=target.id,
            role_id=admin_role.id,
        )
        db_session.flush()
        nonadmin.current_user_role_id = nonadmin_link.id
        admin.current_user_role_id = admin_link.id

        for person, org in (
            (nonadmin, lab_org),
            (admin, lab_org),
            (target, hidden),
        ):
            _add(
                models.UserOrganization,
                name=person.name + "-org",
                active=True,
                organization_id=root.id,
                user_id=person.id,
                user_organization_id=org.id,
                default_organization=True,
            )

        institution = _add(
            models.Institution,
            name=SECRET_NAME,
            description=SECRET_DESCRIPTION,
            active=True,
            organization_id=lab_org.id,
        )
        db_session.flush()

        string_type = _add(
            models.DataType,
            name="String",
            active=True,
            organization_id=root.id,
            db_data_type="varchar",
        )
        db_session.flush()

        def table_meta(name):
            return _add(
                models.TableObject,
                name=name,
                display_name=name,
                active=True,
                organization_id=root.id,
                admin_table=True,
            )

        # get_table resolves these names to the admin models. The user table
        # is the one bulk update writes. institution is visible only to the
        # administrator role.
        for meta_name in ("table_object", "table_object_role", "user"):
            table_meta(meta_name)
        institution_meta = table_meta("institution")
        db_session.flush()
        user_meta = (
            db_session.query(models.TableObject).filter_by(name="user").one()
        )

        _add(
            models.TableObjectRole,
            name="user-role-user-table",
            active=True,
            organization_id=root.id,
            role_id=user_role.id,
            table_object_id=user_meta.id,
            display_name="People",
        )
        _add(
            models.TableObjectRole,
            name="admin-role-institution",
            active=True,
            organization_id=root.id,
            role_id=admin_role.id,
            table_object_id=institution_meta.id,
            display_name=SUMMARY_TITLE,
        )

        def text_field(table, display_name):
            return _add(
                models.Field,
                name=table.name + "-" + display_name,
                active=True,
                organization_id=root.id,
                display_name=display_name,
                table_object_id=table.id,
                data_type_id=string_type.id,
                primary_key=False,
                unique=False,
                default="",
            )

        user_name = text_field(user_meta, "name")
        institution_name = text_field(institution_meta, "name")
        db_session.flush()
        _add(
            models.FieldRole,
            name="user-role-user-name",
            active=True,
            organization_id=root.id,
            role_id=user_role.id,
            field_id=user_name.id,
            display_name="name",
            visible=True,
            order=1,
        )
        _add(
            models.FieldRole,
            name="admin-role-institution-name",
            active=True,
            organization_id=root.id,
            role_id=admin_role.id,
            field_id=institution_name.id,
            display_name="name",
            visible=True,
            order=1,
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

        def route(url_path, roles):
            row = _add(
                models.Route,
                name="core-" + url_path,
                active=True,
                organization_id=root.id,
                module_id=module.id,
                url_path=url_path,
                display_name=url_path,
            )
            db_session.flush()
            for role, label in roles:
                _add(
                    models.RouteRole,
                    name="role-%s-%s" % (url_path, label),
                    active=True,
                    organization_id=root.id,
                    role_id=role.id,
                    route_id=row.id,
                )
            return row

        both = ((user_role, "user"), (admin_role, "admin"))
        admin_only = ((admin_role, "admin"),)
        # The caller can already open these. workflow is only on the
        # administrator role, so it appears only if routes are rebuilt from
        # that role.
        route("update_table_rows", both)
        route("get_row", both)
        route("summary", both)
        route("cache", both)
        route("change_user", both)
        route("workflow", admin_only)

        _page("forbidden", "errors/forbidden_page.html", root.id)
        _page("not_authorized", "errors/page_not_found.html", root.id)
        cache_form = _add(
            models.PageForm,
            name="cache",
            active=True,
            organization_id=root.id,
            page_title="Cache",
            page_header="Cache",
            page_template="cache.html",
        )
        _page("summary", "summary.html", root.id)
        navbar = _add(
            models.Menu,
            name="AdminNavBar",
            active=True,
            organization_id=root.id,
            display_name="AdminNavBar",
        )
        _add(
            models.Menu,
            name="AdminSideBar",
            active=True,
            organization_id=root.id,
            display_name="AdminSideBar",
        )
        db_session.flush()
        ledger = _add(
            models.Menu,
            name="ledger-switch",
            active=True,
            organization_id=root.id,
            display_name=ADMIN_MENU,
            parent_id=navbar.id,
        )
        db_session.flush()
        _add(
            models.MenuRole,
            name="admin-ledger-switch",
            active=True,
            organization_id=root.id,
            role_id=admin_role.id,
            menu_id=ledger.id,
            display_name=ADMIN_MENU,
        )

        context = _add(
            models.PageFormContext,
            name="base-context",
            active=True,
            organization_id=root.id,
        )
        location = _add(
            models.SelectListItem,
            name="button-top",
            active=True,
            organization_id=root.id,
            display_name="top",
        )
        button = _add(
            models.PageFormButton,
            name="ledger-admin",
            active=True,
            organization_id=root.id,
            button_type="button",
            button_class="btn",
            button_value=ADMIN_BUTTON,
            button_id="ledger-admin",
            special_props="",
            display_name=ADMIN_BUTTON,
        )
        db_session.flush()
        _add(
            models.PageFormButtonRole,
            name="admin-ledger-button",
            active=True,
            organization_id=root.id,
            role_id=admin_role.id,
            page_form_button_id=button.id,
            display_name=ADMIN_BUTTON,
        )
        _add(
            models.PageFormButtonContext,
            name="cache-ledger-button",
            active=True,
            organization_id=root.id,
            page_form_id=cache_form.id,
            page_form_button_id=button.id,
            page_form_context_id=context.id,
            button_location_id=location.id,
        )
        db_session.commit()
        return {
            "nonadmin_id": nonadmin.id,
            "admin_link_id": admin_link.id,
            "nonadmin_link_id": nonadmin_link.id,
            "target_id": target.id,
            "hidden_id": hidden.id,
            "lab_id": lab_org.id,
            "institution_id": institution.id,
        }


class RoleImpersonationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _seed_module()
        cls.app = create_app()
        cls.app.testing = True
        # Keep the crash from a missing facility as a response so the
        # assertions below are the spec, including a write that must not land.
        cls.app.config["PROPAGATE_EXCEPTIONS"] = False
        cls.app.config["WTF_CSRF_ENABLED"] = False
        ids = _seed_world(cls.app)
        cls.nonadmin_id = ids["nonadmin_id"]
        cls.admin_link_id = ids["admin_link_id"]
        cls.nonadmin_link_id = ids["nonadmin_link_id"]
        cls.target_id = ids["target_id"]
        cls.hidden_id = ids["hidden_id"]
        cls.lab_id = ids["lab_id"]
        cls.institution_id = ids["institution_id"]

    @classmethod
    def tearDownClass(cls):
        db_session.remove()

    def setUp(self):
        db_session.remove()
        user = db_session.query(models.User).filter_by(id=self.nonadmin_id).one()
        user.current_user_role_id = self.nonadmin_link_id
        institution = (
            db_session.query(models.Institution)
            .filter_by(id=self.institution_id)
            .one()
        )
        institution.description = SECRET_DESCRIPTION
        db_session.commit()
        db_session.remove()

    def test_foreign_membership_does_not_grant_its_tables(self):
        client = self.app.test_client()
        self._login(client)
        before = self._get_row(client, "institution", {"name": SECRET_NAME})
        self.assertEqual(404, before.status_code, _visible(before)[:300])
        own = self._get_row(client, "user", {"name": "nonadmin"})
        self.assertEqual(200, own.status_code, _visible(own)[:300])
        self.assertIn("nonadmin", _visible(own))

        self._plant(client)

        secret = self._get_row(client, "institution", {"name": SECRET_NAME})
        secret_body = _visible(secret)
        self.assertEqual(404, secret.status_code, secret_body[:300])
        self._absent(secret_body, SECRET_DESCRIPTION)
        self._absent(secret_body, SECRET_NAME)
        # The caller's own table grant has to keep working. Loading the other
        # membership removes it.
        own_after = self._get_row(client, "user", {"name": "nonadmin"})
        own_body = _visible(own_after)
        self.assertEqual(200, own_after.status_code, own_body[:300])
        self.assertIn("nonadmin", own_body)

    def test_foreign_membership_does_not_open_admin_summary(self):
        client = self.app.test_client()
        self._login(client)
        self._plant(client)
        response = client.get("/lab/core/summary/institution/")
        body = _visible(response)
        self._absent(body, SUMMARY_TITLE)
        self._absent(body, SECRET_NAME)
        self._absent(body, ADMIN_MENU)
        self.assertEqual(403, response.status_code, body[:300])

    def test_foreign_membership_does_not_pass_admin_checks(self):
        client = self.app.test_client()
        self._login(client)
        before = client.get("/lab/core/cache/")
        self.assertEqual(403, before.status_code, _visible(before)[:300])
        self._plant(client)
        response = client.get("/lab/core/cache/")
        body = _visible(response)
        self._absent(body, ADMIN_MENU)
        self._absent(body, ADMIN_BUTTON)
        self.assertEqual(403, response.status_code, body[:300])

    def test_foreign_membership_does_not_switch_user(self):
        client = self.app.test_client()
        self._login(client)
        baseline = self._change_user(client)
        self.assertEqual(200, baseline.status_code, _visible(baseline)[:300])
        self.assertEqual({"success": False}, json.loads(_visible(baseline)))
        before = self._org_scope(client)
        self.assertEqual(self.lab_id, before["current_org_id"])
        self.assertNotIn(self.hidden_id, before["org_ids"])

        self._plant(client)
        response = self._change_user(client)
        after = self._org_scope(client)
        self.assertEqual(self.lab_id, after["current_org_id"])
        self.assertNotIn(self.hidden_id, after["org_ids"])
        body = _visible(response)
        self.assertEqual(200, response.status_code, body[:300])
        self.assertEqual({"success": False}, json.loads(body))

    def test_set_routes_does_not_install_the_foreign_role(self):
        client = self.app.test_client()
        self._login(client)
        blocked = client.get("/lab/core/workflow/sample/")
        self.assertEqual(404, blocked.status_code, _visible(blocked)[:300])
        self._plant(client)
        response = client.get("/lab/core/workflow/sample/?set_routes=1")
        body = _visible(response)
        self.assertEqual(404, response.status_code, body[:300])
        self._absent(body.lower(), "sample")

    def test_foreign_membership_does_not_authorize_a_later_bulk_write(self):
        client = self.app.test_client()
        self._login(client)
        self._plant(client)
        response = client.post(
            "/lab/core/update_table_rows/institution",
            json={
                "updates": {"institution": {"description": STOLEN_DESCRIPTION}},
                "message_fields": [],
                "ids": ["institution-%s" % self.institution_id],
            },
        )
        body = _visible(response)
        db_session.remove()
        institution = (
            db_session.query(models.Institution)
            .filter_by(id=self.institution_id)
            .one()
        )
        description = institution.description
        db_session.remove()
        self.assertEqual(SECRET_DESCRIPTION, description)
        self._absent(body, STOLEN_DESCRIPTION)
        self.assertEqual(403, response.status_code, body[:300])

    def _login(self, client):
        login = client.post(
            "/login",
            data={"email": NONADMIN_EMAIL, "password": NONADMIN_PASSWORD, "submit": "Login"},
        )
        self.assertIn(login.status_code, (302, 303), _visible(login)[:300])

    def _absent(self, text, marker):
        if marker in text:
            self.fail("response contained %r" % marker)

    def _plant(self, client):
        response = client.post(
            "/lab/core/update_table_rows/user",
            json={
                "updates": {
                    "user": {"current_user_role_id": self.admin_link_id}
                },
                "message_fields": [],
                "ids": ["user-%s" % self.nonadmin_id],
            },
        )
        body = _visible(response)
        self.assertEqual(200, response.status_code, body[:300])
        self.assertIn(str(self.nonadmin_id), body)
        self.assertEqual(self.admin_link_id, self._stored_role_id())

    def _stored_role_id(self):
        db_session.remove()
        user = db_session.query(models.User).filter_by(id=self.nonadmin_id).one()
        value = user.current_user_role_id
        db_session.remove()
        return value

    def _get_row(self, client, table_name, criteria):
        return client.post(
            "/lab/core/get_row/%s/ajax" % table_name,
            json={"criteria": criteria, "fields": ["name", "description"]},
        )

    def _change_user(self, client):
        return client.post(
            "/lab/core/change_user",
            json={"user_id": self.target_id},
        )

    def _org_scope(self, client):
        with client.session_transaction() as sess:
            return {
                "current_org_id": sess["org_id"]["current_org_id"],
                "org_ids": list(sess["org_id"]["org_ids"]),
            }


if __name__ == "__main__":
    unittest.main()
