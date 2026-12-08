"""Summary parameters must not filter on hidden or credential columns.

A signed-in lab member can open a summary of rows in their groups. A column
marked not visible is left out of the JSON and the CSV. The same request
must not use that column, or a credential column, as a query criterion.
Which rows come back would otherwise show whether a guess matched.

These tests fail while a query parameter or the search parameter list is
copied into the criteria for a hidden or credential column. They pass once
those parameters are ignored and a visible column can still be filtered.

Saved table-query summaries are not covered. Loading their fields raises
before any row filter runs, so that screen does not return rows.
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
os.environ["DATA_DB_NAME"] = "iggybase_sec_hidden_summary"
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
        _cur.execute("DROP DATABASE IF EXISTS iggybase_sec_hidden_summary")
        _cur.execute(
            "CREATE DATABASE iggybase_sec_hidden_summary CHARACTER SET utf8mb4 "
            "COLLATE utf8mb4_unicode_ci"
        )
        _cur.execute(
            "GRANT ALL PRIVILEGES ON iggybase_sec_hidden_summary.* "
            "TO 'iggybase'@'%'"
        )
        _cur.execute("FLUSH PRIVILEGES")
    _conn.commit()
finally:
    _conn.close()

from flask_security.utils import hash_password
from iggybase import create_app
from iggybase.admin import models
from iggybase.database import db_session, init_db

# Obvious placeholder. The stored password column is the hash of this value.
PLACEHOLDER = "placeholder-password"
READER_EMAIL = "reader@example.com"
COLLEAGUE_EMAIL = "colleague@example.com"
FACILITY = "lab"
ROW_A = "record-alpha"
ROW_B = "record-beta"
ROW_OUT = "record-outsider"
NOTE_A = "hidden-note-alpha"
NOTE_B = "hidden-note-beta"
NOTE_OUT = "hidden-note-outsider"
READER_NAME = "reader-user"
COLLEAGUE_NAME = "colleague-user"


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


def _field(name, display_name, table, data_type, org_id, order):
    return _add(
        models.Field,
        name=name,
        active=True,
        organization_id=org_id,
        display_name=display_name,
        table_object_id=table.id,
        data_type_id=data_type.id,
        primary_key=False,
        unique=False,
        length=80,
        default="",
        order=order,
    )


def _field_role(role, field, org_id, visible, search_field, order):
    return _add(
        models.FieldRole,
        name="%s-%s" % (role.name, field.name),
        active=True,
        organization_id=org_id,
        role_id=role.id,
        field_id=field.id,
        display_name=field.display_name,
        visible=visible,
        search_field=search_field,
        required=False,
        order=order,
    )


def _seed_world(app):
    with app.app_context():
        root = _add(models.Organization, name="facility-root", active=True)
        db_session.flush()
        root.organization_id = root.id
        everyone = _add(
            models.Organization,
            name="Everyone",
            active=True,
            organization_id=root.id,
            parent_id=root.id,
        )
        org_x = _add(
            models.Organization,
            name="org-x",
            active=True,
            organization_id=root.id,
            parent_id=root.id,
        )
        outsider = _add(
            models.Organization,
            name="outsider-org",
            active=True,
            organization_id=root.id,
            parent_id=root.id,
        )
        db_session.flush()
        outsider.organization_id = outsider.id
        for name, note in (
            (ROW_A, NOTE_A),
            (ROW_B, NOTE_B),
        ):
            _add(
                models.Organization,
                name=name,
                description=note,
                active=True,
                organization_id=org_x.id,
            )
        _add(
            models.Organization,
            name=ROW_OUT,
            description=NOTE_OUT,
            active=True,
            organization_id=outsider.id,
        )

        level = _add(
            models.Level, name="user", active=True, order=1, organization_id=root.id
        )
        facility = _add(
            models.Facility,
            name=FACILITY,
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

        def make_user(name, email):
            return _add(
                models.User,
                name=name,
                email=email,
                password=hash_password(PLACEHOLDER),
                fs_uniquifier=uuid.uuid4().hex,
                active=True,
                verified=True,
                organization_id=org_x.id,
            )

        reader = make_user(READER_NAME, READER_EMAIL)
        make_user(COLLEAGUE_NAME, COLLEAGUE_EMAIL)
        db_session.flush()
        membership = _add(
            models.UserRole,
            name="reader-lab-user",
            active=True,
            organization_id=root.id,
            user_id=reader.id,
            role_id=role.id,
        )
        db_session.flush()
        reader.current_user_role_id = membership.id
        _add(
            models.UserOrganization,
            name="reader-org-x",
            active=True,
            organization_id=root.id,
            user_id=reader.id,
            user_organization_id=org_x.id,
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
        for url_path in (
            "summary",
            "detail",
            "get_row",
            "search",
            "search_results",
        ):
            route = _add(
                models.Route,
                name="core-" + url_path,
                active=True,
                organization_id=root.id,
                module_id=module.id,
                url_path=url_path,
            )
            db_session.flush()
            _add(
                models.RouteRole,
                name="role-" + url_path,
                active=True,
                organization_id=root.id,
                role_id=role.id,
                route_id=route.id,
            )

        for menu_name in ("AdminNavBar", "AdminSideBar"):
            _add(
                models.Menu,
                name=menu_name,
                active=True,
                organization_id=root.id,
                display_name=menu_name,
            )
        _add(
            models.PageForm,
            name="detail",
            active=True,
            organization_id=root.id,
            page_title="Detail",
            page_header="Detail",
            page_template="detail.html",
        )

        data_type = _add(
            models.DataType,
            name="string",
            active=True,
            organization_id=root.id,
            db_data_type="varchar",
        )
        tables = {}
        for table_name, admin in (
            ("table_object", True),
            ("table_object_role", True),
            ("organization", True),
            ("user", True),
            ("widget", False),
        ):
            tables[table_name] = _add(
                models.TableObject,
                name=table_name,
                active=True,
                organization_id=root.id,
                admin_table=admin,
                display_name=table_name,
            )
        db_session.flush()
        for table_name in ("organization", "user", "table_object", "widget"):
            _add(
                models.TableObjectRole,
                name="tor-" + table_name,
                active=True,
                organization_id=root.id,
                role_id=role.id,
                table_object_id=tables[table_name].id,
                display_name=table_name,
            )

        org_name = _field(
            "organization-name", "name", tables["organization"], data_type, root.id, 1
        )
        org_note = _field(
            "organization-description",
            "description",
            tables["organization"],
            data_type,
            root.id,
            2,
        )
        user_name = _field("user-name", "name", tables["user"], data_type, root.id, 1)
        user_email = _field(
            "user-email", "email", tables["user"], data_type, root.id, 2
        )
        user_password = _field(
            "user-password", "password", tables["user"], data_type, root.id, 3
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
            primary_key=False,
            unique=False,
            length=80,
            default="",
            order=1,
        )
        db_session.flush()
        _field_role(role, org_name, root.id, True, True, 1)
        # Loaded for the summary and the search dialog. The role is not
        # allowed to see the note.
        _field_role(role, org_note, root.id, False, True, 2)
        _field_role(role, user_name, root.id, True, True, 1)
        _field_role(role, user_email, root.id, True, False, 2)
        _field_role(role, user_password, root.id, False, False, 3)
        _field_role(role, widget_org, root.id, True, False, 1)
        db_session.commit()


class HiddenSummaryFilterTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _seed_module()
        cls.app = create_app()
        cls.app.testing = True
        cls.app.config["PROPAGATE_EXCEPTIONS"] = True
        cls.app.config["WTF_CSRF_ENABLED"] = False
        import flask_excel
        flask_excel.init_excel(cls.app)
        _seed_world(cls.app)

    @classmethod
    def tearDownClass(cls):
        db_session.remove()

    def setUp(self):
        db_session.remove()
        self.app.cache.store.clear()
        self.app.cache.version.clear()
        self.app.cache.refresh_key.clear()
        self.client = self.app.test_client()
        login = self.client.post(
            "/login",
            data={"email": READER_EMAIL, "password": PLACEHOLDER, "submit": "Login"},
        )
        self.assertIn(login.status_code, (302, 303), login.get_data(as_text=True)[:1500])

    def test_summary_ajax_ignores_hidden_column_equality(self):
        plain = self._summary("summary", "organization", None)
        self._assert_org_rows(plain, (ROW_A, ROW_B), "unfiltered summary")

        visible = self._summary(
            "summary", "organization", {"organization|name": ROW_A}
        )
        self._assert_org_rows(visible, (ROW_A,), "visible name filter")

        guessed = self._summary(
            "summary", "organization", {"organization|description": NOTE_A}
        )
        self._assert_org_rows(
            guessed, (ROW_A, ROW_B), "hidden description equality"
        )

        # A visible filter stays. The hidden column must not remove the row
        # whose visible name matched and whose hidden note did not.
        both = self._summary(
            "summary",
            "organization",
            {"organization|name": ROW_A, "organization|description": NOTE_B},
        )
        self._assert_org_rows(both, (ROW_A,), "visible name plus hidden description")

    def test_summary_search_list_ignores_hidden_column(self):
        guessed = self._summary(
            "summary",
            "organization",
            {"search": "organization|description=%s" % NOTE_A},
        )
        self._assert_org_rows(guessed, (ROW_A, ROW_B), "search list hidden description")

        both = self._summary(
            "summary",
            "organization",
            {"search": "organization|name=%s&organization|description=%s" % (ROW_A, NOTE_B)},
        )
        self._assert_org_rows(
            both, (ROW_A,), "search list visible name plus hidden description"
        )

    def test_summary_download_ignores_hidden_column(self):
        plain = self._download(None)
        self._assert_org_rows(plain, (ROW_A, ROW_B), "unfiltered download")

        guessed = self._download({"organization|description": NOTE_A})
        self._assert_org_rows(guessed, (ROW_A, ROW_B), "download hidden equality")

        listed = self._download(
            {"search": "organization|description=%s" % NOTE_B}
        )
        self._assert_org_rows(listed, (ROW_A, ROW_B), "download search list")

        visible = self._download({"organization|name": ROW_B})
        self._assert_org_rows(visible, (ROW_B,), "download visible name filter")

    def test_summary_ignores_credential_column(self):
        plain = self._summary("summary", "user", None)
        self._assert_user_rows(plain, "unfiltered user summary")

        guessed = self._summary(
            "summary", "user", {"user|password": PLACEHOLDER}
        )
        self._assert_user_rows(guessed, "password equality")

        listed = self._summary(
            "summary",
            "user",
            {"search": "user|password=%s" % PLACEHOLDER},
        )
        self._assert_user_rows(listed, "password search list")

        both = self._summary(
            "summary",
            "user",
            {"user|name": COLLEAGUE_NAME, "user|password": PLACEHOLDER},
        )
        self._assert_user_rows(
            both, "visible name plus password", names=(COLLEAGUE_NAME,)
        )

    def test_detail_ignores_hidden_column(self):
        plain = self._detail(ROW_A, None)
        wrong = self._detail(ROW_A, {"organization|description": NOTE_B})
        right = self._detail(ROW_A, {"organization|description": NOTE_A})
        for label, response in (
            ("detail", plain),
            ("detail wrong note", wrong),
            ("detail matching note", right),
        ):
            body = response.get_data(as_text=True)
            self.assertEqual(200, response.status_code, "%s %s" % (label, body[:2000]))
            self.assertIn(ROW_A, body, label)
            self.assertNotIn(NOTE_A, body, label)
            self.assertNotIn(NOTE_B, body, label)
            self.assertNotIn(NOTE_OUT, body, label)
            self.assertNotIn(ROW_OUT, body, label)

    def test_search_results_ignore_hidden_column(self):
        vals = {
            "table_name": "widget",
            "input_id": "widget-org-1",
            "display_name": "org",
            "value": "",
            "field_key": "widget|org",
            "modal_open": True,
            "search_name": "record-",
            "search_description": NOTE_A,
        }
        response = self.client.post(
            "/%s/core/search_results" % FACILITY,
            query_string={"search_vals": json.dumps(vals)},
        )
        body = response.get_data(as_text=True)
        self.assertEqual(200, response.status_code, body[:2000])
        self.assertIn(ROW_A, body)
        self.assertIn(ROW_B, body)
        self.assertNotIn(ROW_OUT, body)
        self.assertNotIn(NOTE_A, body)
        self.assertNotIn(NOTE_B, body)
        self.assertNotIn(NOTE_OUT, body)

    def test_get_row_rejects_hidden_column_criteria(self):
        response = self.client.post(
            "/%s/core/get_row/organization/ajax" % FACILITY,
            json={
                "criteria": {"description": NOTE_A},
                "fields": ["name", "description"],
            },
        )
        body = response.get_data(as_text=True)
        self.assertEqual(200, response.status_code, body[:2000])
        self.assertEqual({}, json.loads(body))
        self.assertNotIn(NOTE_A, body)
        self.assertNotIn(ROW_A, body)

        visible = self.client.post(
            "/%s/core/get_row/organization/ajax" % FACILITY,
            json={"criteria": {"name": ROW_A}, "fields": ["name", "description"]},
        )
        visible_body = visible.get_data(as_text=True)
        self.assertEqual(200, visible.status_code, visible_body[:2000])
        data = json.loads(visible_body)
        self.assertEqual(ROW_A, data.get("name"))
        self.assertNotIn("description", data)
        self.assertNotIn(NOTE_A, visible_body)

    def _summary(self, screen, table, params):
        response = self.client.get(
            "/%s/core/%s/%s/ajax" % (FACILITY, screen, table),
            query_string=params or {},
        )
        response.get_data()
        return response

    def _download(self, params):
        response = self.client.get(
            "/%s/core/summary/organization/download/" % FACILITY,
            query_string=params or {},
        )
        response.get_data()
        return response

    def _detail(self, row_name, params):
        try:
            response = self.client.get(
                "/%s/core/detail/organization/%s" % (FACILITY, row_name),
                query_string=params or {},
            )
            response.get_data()
        except Exception as exc:
            self.fail(
                "detail %s %s raised %s" % (row_name, params, exc.__class__.__name__)
            )
        return response

    def _assert_org_rows(self, response, names, label):
        body = response.get_data(as_text=True)
        self.assertEqual(200, response.status_code, "%s %s" % (label, body[:2000]))
        for name in (ROW_A, ROW_B):
            if name in names:
                self.assertIn(name, body, label)
            else:
                self.assertNotIn(name, body, label)
        self.assertNotIn(ROW_OUT, body, label)
        self.assertNotIn(NOTE_A, body, label)
        self.assertNotIn(NOTE_B, body, label)
        self.assertNotIn(NOTE_OUT, body, label)

    def _assert_user_rows(self, response, label, names=(READER_NAME, COLLEAGUE_NAME)):
        body = response.get_data(as_text=True)
        self.assertEqual(200, response.status_code, "%s %s" % (label, body[:2000]))
        for name in (READER_NAME, COLLEAGUE_NAME):
            if name in names:
                self.assertIn(name, body, label)
            else:
                self.assertNotIn(name, body, label)
        for email in (READER_EMAIL, COLLEAGUE_EMAIL):
            if (READER_NAME if email == READER_EMAIL else COLLEAGUE_NAME) in names:
                self.assertIn(email, body, label)
            else:
                self.assertNotIn(email, body, label)
        self.assertNotIn(PLACEHOLDER, body, label)


if __name__ == "__main__":
    unittest.main()
