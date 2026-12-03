"""Stored HTML in non-link text columns (summary, detail, child table).

A lab user who can update rows writes a description and a note. The record
forms raise AttributeError in InstanceData.set_columns before they store
anything, so this uses the update endpoint those forms do not. A colleague
in the same organization then opens the summary and the detail.
Name cells stay anchors. Every other visible string must show up as text.

The summary page draws those cells with the bundled DataTables build, which
assigns the display value with innerHTML. The detail page and the child-table
macro mark the same value safe. These checks fail until both of those stop
treating the stored text as HTML.

Uses iggybase_sec7 so the other security schemas stay untouched.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
import uuid

os.environ.setdefault("SECRET_KEY", "test-secret")
os.environ.setdefault("SECURITY_PASSWORD_SALT", "test-salt")
os.environ.setdefault("DB_USER", "iggybase")
os.environ.setdefault("DB_PASSWORD", "change-me")
os.environ.setdefault("DB_HOST", "127.0.0.1")
os.environ.setdefault("DB_PORT", "3306")
os.environ["DATA_DB_NAME"] = "iggybase_sec7"
os.environ.setdefault("UPLOAD_FOLDER", "/tmp/iggybase-uploads")
os.environ.setdefault("FILE_FOLDER", "/tmp/iggybase-sec7-files")
os.environ.setdefault("ALLOWED_EXTENSIONS", "pdf,csv,txt")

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
        _cur.execute("DROP DATABASE IF EXISTS iggybase_sec7")
        _cur.execute(
            "CREATE DATABASE iggybase_sec7 CHARACTER SET utf8mb4 "
            "COLLATE utf8mb4_unicode_ci"
        )
        _cur.execute(
            "GRANT ALL PRIVILEGES ON iggybase_sec7.* TO 'iggybase'@'%'"
        )
        _cur.execute("FLUSH PRIVILEGES")
    _conn.commit()
finally:
    _conn.close()

from flask_security.utils import hash_password
from iggybase import create_app
from iggybase.admin import models
from iggybase.database import Base, db_session, engine
from iggybase.web_files import constants

WRITER_EMAIL = "writer@example.com"
READER_EMAIL = "reader@example.com"
PASSWORD = "xss-secret"
TABLE = "sample_note"
BARE = "lab_comment"
ROW_NAME = "visible-note"
# Image and svg handlers. innerHTML turns these into elements; text does not.
DESCRIPTION = '<img src=x onerror=alert(1)>'
NOTE = '<svg onload=alert(2)>'
BARE_DESCRIPTION = '<img src=x onerror=alert(3)>'
OUTSIDER = "outsider-marker"
STRING_TYPE_ID = 2
BOOLEAN_TYPE_ID = 3
INTEGER_TYPE_ID = 1
_TOKEN = re.compile(
    r'name="csrf-token"[^>]*content="([^"]+)"|content="([^"]+)"[^>]*name="csrf-token"'
)
_STATIC = os.path.join(os.path.dirname(__file__), "..", "iggybase", "static")
_JQUERY = os.path.join(_STATIC, "jquery", "DataTables", "media", "js", "jquery.js")
_DATATABLES = os.path.join(
    _STATIC, "jquery", "DataTables", "media", "js", "jquery.dataTables.min.js"
)
_BUTTONS = os.path.join(
    _STATIC, "jquery", "DataTables", "extensions", "Buttons", "js",
    "dataTables.buttons.min.js",
)
_BUTTONS_HTML5 = os.path.join(
    _STATIC, "jquery", "DataTables", "extensions", "Buttons", "js",
    "buttons.html5.min.js",
)
_RENDER = os.path.join(os.path.dirname(__file__), "render_summary_datatables.js")


def _add(model, **kwargs):
    row = model()
    for key, value in kwargs.items():
        setattr(row, key, value)
    db_session.add(row)
    return row


def _field(table, display_name, type_id, order, length=None):
    return _add(
        models.Field,
        name=table.name + "-" + display_name,
        active=True,
        organization_id=table.organization_id,
        display_name=display_name,
        table_object_id=table.id,
        data_type_id=type_id,
        primary_key=False,
        unique=False,
        length=length,
        default="",
        order=order,
    )


def _seed_before_models():
    if "iggybase.models" in sys.modules:
        raise AssertionError("iggybase.models was imported before the tables existed")
    Base.metadata.create_all(bind=engine)

    root = _add(models.Organization, name="facility-root", active=True)
    db_session.flush()
    root.organization_id = root.id
    _add(
        models.Module,
        name="core",
        blueprint=True,
        active=True,
        organization_id=root.id,
    )
    _add(
        models.DataType,
        id=INTEGER_TYPE_ID,
        name="Integer",
        active=True,
        organization_id=root.id,
        db_data_type="integer",
    )
    _add(
        models.DataType,
        id=STRING_TYPE_ID,
        name="String",
        active=True,
        organization_id=root.id,
        db_data_type="varchar",
    )
    _add(
        models.DataType,
        id=BOOLEAN_TYPE_ID,
        name="Boolean",
        active=True,
        organization_id=root.id,
        db_data_type="boolean",
    )
    db_session.flush()

    def table(name, display):
        row = _add(
            models.TableObject,
            name=name,
            display_name=display,
            active=True,
            organization_id=root.id,
            admin_table=False,
        )
        db_session.flush()
        return row

    sample = table(TABLE, "Sample Note")
    bare = table(BARE, "Lab Comment")
    history = table("history", "History")
    _field(sample, "name", STRING_TYPE_ID, 1, 100)
    _field(sample, "description", STRING_TYPE_ID, 2, 255)
    _field(sample, "note", STRING_TYPE_ID, 3, 255)
    _field(sample, "active", BOOLEAN_TYPE_ID, 4)
    org_field = _field(sample, "organization_id", INTEGER_TYPE_ID, 5)
    org_field.default = "org"
    _field(bare, "description", STRING_TYPE_ID, 1, 255)
    _field(bare, "active", BOOLEAN_TYPE_ID, 2)
    bare_org = _field(bare, "organization_id", INTEGER_TYPE_ID, 3)
    bare_org.default = "org"
    # One mapped column so the dynamic History class is built. Saves write a
    # history row for every changed field.
    _field(history, "marker", STRING_TYPE_ID, 1, 50)
    db_session.commit()
    db_session.remove()


def _role_bundle(root, facility, level, role_name, user_name, email, org):
    role = _add(
        models.Role,
        name=role_name,
        active=True,
        organization_id=root.id,
        facility_id=facility.id,
        level_id=level.id,
    )
    db_session.flush()
    user = _add(
        models.User,
        name=user_name,
        email=email,
        password=hash_password(PASSWORD),
        fs_uniquifier=uuid.uuid4().hex,
        active=True,
        verified=True,
        organization_id=org.id,
    )
    db_session.flush()
    link = _add(
        models.UserRole,
        name=user_name + "-" + role_name,
        active=True,
        organization_id=root.id,
        user_id=user.id,
        role_id=role.id,
    )
    db_session.flush()
    user.current_user_role_id = link.id
    _add(
        models.UserOrganization,
        name=user_name + "-org",
        active=True,
        organization_id=root.id,
        user_id=user.id,
        user_organization_id=org.id,
        default_organization=True,
    )
    return role, user


def _grant_routes(root, role, routes, label):
    for route in routes:
        _add(
            models.RouteRole,
            name="rr-%s-%s" % (route.url_path, label),
            active=True,
            organization_id=root.id,
            role_id=role.id,
            route_id=route.id,
        )


def _grant_fields(root, role, table, fields, visible):
    _add(
        models.TableObjectRole,
        name="tor-%s-%s" % (table.name, role.name),
        active=True,
        organization_id=root.id,
        role_id=role.id,
        table_object_id=table.id,
        display_name=table.display_name,
    )
    for field in fields:
        shown = visible(field.display_name)
        _add(
            models.FieldRole,
            name="fr-%s-%s" % (field.name, role.name),
            active=True,
            organization_id=root.id,
            role_id=role.id,
            field_id=field.id,
            display_name=field.display_name,
            visible=shown,
            search_field=False,
            required=False,
            permission_id=constants.READ_WRITE if shown else constants.READ_ONLY,
            order=field.order,
        )


def _seed_world(app):
    with app.app_context():
        root = db_session.query(models.Organization).filter_by(name="facility-root").one()
        everyone = _add(models.Organization, name="Everyone", active=True, organization_id=root.id)
        lab = _add(
            models.Organization,
            name="visible-lab",
            active=True,
            organization_id=root.id,
            parent_id=root.id,
        )
        outsider = _add(
            models.Organization,
            name="outsider-org",
            active=True,
            organization_id=root.id,
        )
        db_session.flush()
        outsider.organization_id = outsider.id

        writer_level = _add(
            models.Level, name="user", active=True, order=1, organization_id=root.id
        )
        reader_level = _add(
            models.Level, name="colleague", active=True, order=2, organization_id=root.id
        )
        facility = _add(
            models.Facility,
            name="lab",
            active=True,
            organization_id=root.id,
            root_organization_id=root.id,
        )
        db_session.flush()
        writer_role, _writer = _role_bundle(
            root, facility, writer_level, "lab-user", "note-writer", WRITER_EMAIL, lab
        )
        reader_role, _reader = _role_bundle(
            root, facility, reader_level, "lab-colleague", "note-reader", READER_EMAIL, lab
        )
        # get_table('table_object') uses this row to load the admin class.
        for meta_name in ("table_object", "table_object_role"):
            _add(
                models.TableObject,
                name=meta_name,
                active=True,
                organization_id=root.id,
                admin_table=True,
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
        paths = ("summary", "detail", "action_summary", "update_table_rows")
        routes = {}
        for path in paths:
            routes[path] = _add(
                models.Route,
                name="core-" + path,
                active=True,
                organization_id=root.id,
                module_id=module.id,
                url_path=path,
            )
        db_session.flush()
        _grant_routes(root, writer_role, list(routes.values()), "writer")
        _grant_routes(
            root,
            reader_role,
            [routes["summary"], routes["detail"], routes["action_summary"]],
            "reader",
        )
        _add(
            models.Permission,
            id=constants.READ_ONLY,
            name="read-only",
            active=True,
            organization_id=root.id,
        )
        _add(
            models.Permission,
            id=constants.READ_WRITE,
            name="read-write",
            active=True,
            organization_id=root.id,
        )
        db_session.flush()

        def show_sample(display_name):
            return display_name in ("name", "description", "note")

        def show_bare(display_name):
            return display_name == "description"

        sample = db_session.query(models.TableObject).filter_by(name=TABLE).one()
        bare = db_session.query(models.TableObject).filter_by(name=BARE).one()
        history = db_session.query(models.TableObject).filter_by(name="history").one()
        sample_fields = db_session.query(models.Field).filter_by(table_object_id=sample.id).all()
        bare_fields = db_session.query(models.Field).filter_by(table_object_id=bare.id).all()
        history_fields = db_session.query(models.Field).filter_by(table_object_id=history.id).all()
        for role in (writer_role, reader_role):
            _grant_fields(root, role, sample, sample_fields, show_sample)
            _grant_fields(root, role, bare, bare_fields, show_bare)
        _grant_fields(root, writer_role, history, history_fields, lambda _name: False)

        for name, template, title in (
            ("summary", "summary.html", "Summary"),
            ("detail", "detail.html", "Detail"),
            ("action_summary", "action_summary.html", "Action"),
            ("data_entry", "data_entry.html", "Entry"),
            ("save_message", "base.html", "Saved"),
        ):
            _add(
                models.PageForm,
                name=name,
                active=True,
                organization_id=root.id,
                page_title=title,
                page_header=title,
                page_template=template,
            )
        for menu_name in ("AdminNavBar", "AdminSideBar"):
            _add(
                models.Menu,
                name=menu_name,
                active=True,
                organization_id=root.id,
                display_name=menu_name,
            )
        db_session.commit()


def _login(client, email):
    page = client.get("/login")
    html = page.get_data(as_text=True)
    if page.status_code != 200:
        raise AssertionError("login page %s %s" % (page.status_code, html[:800]))
    found = re.search(
        r'name="csrf_token"[^>]*value="([^"]+)"|value="([^"]+)"[^>]*name="csrf_token"',
        html,
    )
    if found is None:
        raise AssertionError(html[:800])
    token = found.group(1) or found.group(2)
    response = client.post(
        "/login",
        data={
            "email": email,
            "password": PASSWORD,
            "submit": "Login",
            "csrf_token": token,
        },
    )
    if response.status_code not in (302, 303):
        raise AssertionError(
            "login post %s %s" % (response.status_code, response.get_data(as_text=True)[:800])
        )


def _csrf(client):
    page = client.get("/lab/core/summary/%s/" % TABLE)
    html = page.get_data(as_text=True)
    if page.status_code != 200:
        raise AssertionError("summary page %s %s" % (page.status_code, html[:1500]))
    found = _TOKEN.search(html)
    if found is None:
        raise AssertionError(html[:1500])
    return found.group(1) or found.group(2), html


def _cells(payload):
    found = []
    for row in payload["data"]:
        for cell in row:
            if isinstance(cell, str):
                found.append(cell)
    return found


def _assert_text(testcase, value, marker):
    """The marker is still readable, and it is not a live tag."""
    testcase.assertIn(marker, value)
    testcase.assertNotIn("<img", value.lower())
    testcase.assertNotIn("<svg", value.lower())
    testcase.assertNotIn("&amp;lt;", value)


class StoredTextTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _seed_before_models()
        cls.app = create_app()
        cls.app.testing = True
        cls.app.config["PROPAGATE_EXCEPTIONS"] = True
        _seed_world(cls.app)
        with cls.app.app_context():
            import iggybase.models as dynamic
            lab = db_session.query(models.Organization).filter_by(name="visible-lab").one()
            outsider = db_session.query(models.Organization).filter_by(name="outsider-org").one()
            sample = dynamic.SampleNote(
                name=ROW_NAME,
                description="plain",
                note="plain",
                active=True,
                organization_id=lab.id,
            )
            bare_row = dynamic.LabComment(
                name="bare-comment",
                description="plain",
                active=True,
                organization_id=lab.id,
            )
            hidden = dynamic.SampleNote(
                name="hidden-note",
                description=OUTSIDER,
                active=True,
                organization_id=outsider.id,
            )
            db_session.add(sample)
            db_session.add(bare_row)
            db_session.add(hidden)
            db_session.commit()
            cls.sample_id = sample.id
            cls.bare_id = bare_row.id
            cls.bare_name = bare_row.name
        writer = cls.app.test_client()
        _login(writer, WRITER_EMAIL)
        token, _page = _csrf(writer)
        saved = writer.post(
            "/lab/core/update_table_rows/%s" % TABLE,
            json={
                "updates": {TABLE: {"description": DESCRIPTION, "note": NOTE}},
                "message_fields": [],
                "ids": ["%s-%s" % (TABLE, cls.sample_id)],
            },
            headers={"X-CSRFToken": token},
        )
        cls.save_status = saved.status_code
        cls.save_body = saved.get_data(as_text=True)
        bare = writer.post(
            "/lab/core/update_table_rows/%s" % BARE,
            json={
                "updates": {BARE: {"description": BARE_DESCRIPTION}},
                "message_fields": [],
                "ids": ["%s-%s" % (BARE, cls.bare_id)],
            },
            headers={"X-CSRFToken": token},
        )
        cls.bare_status = bare.status_code
        cls.bare_body = bare.get_data(as_text=True)
        with cls.app.app_context():
            import iggybase.models as dynamic
            db_session.expire_all()
            row = db_session.query(dynamic.SampleNote).filter_by(name=ROW_NAME).one()
            cls.stored_description = row.description
            cls.stored_note = row.note
            bare_row = db_session.query(dynamic.LabComment).filter_by(name="bare-comment").one()
            cls.stored_bare = bare_row.description

    @classmethod
    def tearDownClass(cls):
        db_session.remove()

    def setUp(self):
        self.assertEqual(DESCRIPTION, self.stored_description, self.save_body[:2000])
        self.assertEqual(NOTE, self.stored_note, self.save_body[:2000])
        self.assertEqual(BARE_DESCRIPTION, self.stored_bare, self.bare_body[:2000])
        self.reader = self.app.test_client()
        _login(self.reader, READER_EMAIL)

    def test_summary_json_escapes_non_link_text(self):
        response = self.reader.get("/lab/core/summary/%s/ajax" % TABLE)
        body = response.get_data(as_text=True)
        self.assertEqual(200, response.status_code, body[:2000])
        payload = json.loads(body)
        cells = _cells(payload)
        anchors = [cell for cell in cells if cell.startswith("<a ")]
        self.assertEqual(1, len(anchors), cells)
        self.assertIn(ROW_NAME, anchors[0])
        self.assertNotIn("onerror", anchors[0])
        text = [cell for cell in cells if not cell.startswith("<a ") and "sample_note-" not in cell]
        joined = "\n".join(text)
        _assert_text(self, joined, "onerror=alert(1)")
        _assert_text(self, joined, "onload=alert(2)")
        self.assertNotIn(OUTSIDER, body)
        self.assertNotIn("hidden-note", body)

    def test_action_summary_escapes_the_same_cells(self):
        response = self.reader.get("/lab/core/action_summary/%s/ajax" % TABLE)
        body = response.get_data(as_text=True)
        self.assertEqual(200, response.status_code, body[:2000])
        joined = "\n".join(_cells(json.loads(body)))
        _assert_text(self, joined, "onerror=alert(1)")
        _assert_text(self, joined, "onload=alert(2)")

    def test_detail_renders_text_cells_as_text(self):
        response = self.reader.get("/lab/core/detail/%s/%s" % (TABLE, ROW_NAME))
        html = response.get_data(as_text=True)
        self.assertEqual(200, response.status_code, html[:2000])
        values = _detail_values(html)
        self.assertIn(ROW_NAME, " ".join(values))
        _assert_text(self, " ".join(values), "onerror=alert(1)")
        _assert_text(self, " ".join(values), "onload=alert(2)")
        self.assertNotIn(OUTSIDER, html)

    def test_child_table_macro_renders_text_cells_as_text(self):
        from flask import render_template_string
        from iggybase.core.table_query_collection import TableQueryCollection

        cookie = self.reader.get_cookie("iggybase_session")
        self.assertIsNotNone(cookie)
        with self.app.test_request_context(
            "/lab/core/detail/%s/%s" % (TABLE, ROW_NAME),
            headers={"Cookie": "%s=%s" % (cookie.key, cookie.value)},
        ):
            blocked = self.app.preprocess_request()
            self.assertIsNone(blocked)
            tqc = TableQueryCollection(TABLE, {(TABLE, "name"): ROW_NAME})
            tqc.get_results()
            tqc.format_results(False)
            html = render_template_string(
                "{% import 'macros.html' as macros %}{{ macros.render_table(query) }}",
                query=tqc.get_first(),
            )
        _assert_text(self, html, "onerror=alert(1)")
        _assert_text(self, html, "onload=alert(2)")
        self.assertIn("<a ", html)
        self.assertIn(ROW_NAME, html)

    def test_table_with_no_link_column_summary_escapes_text(self):
        try:
            summary = self.reader.get("/lab/core/summary/%s/ajax" % BARE)
        except Exception as exc:
            self.fail(
                "summary ajax for a table with no link column must return escaped text, raised %s"
                % type(exc).__name__
            )
        body = summary.get_data(as_text=True)
        self.assertEqual(200, summary.status_code, body[:2000])
        _assert_text(self, "\n".join(_cells(json.loads(body))), "onerror=alert(3)")

    def test_table_with_no_link_column_detail_escapes_text(self):
        detail = self.reader.get("/lab/core/detail/%s/%s" % (BARE, self.bare_name))
        html = detail.get_data(as_text=True)
        self.assertEqual(200, detail.status_code, html[:2000])
        _assert_text(self, " ".join(_detail_values(html)), "onerror=alert(3)")

    def test_datatables_does_not_build_elements_from_summary_cells(self):
        page = self.reader.get("/lab/core/summary/%s/" % TABLE)
        html = page.get_data(as_text=True)
        self.assertEqual(200, page.status_code, html[:1500])
        self.assertIn("summary_table", html)
        ajax = self.reader.get("/lab/core/summary/%s/ajax" % TABLE)
        ajax_body = ajax.get_data(as_text=True)
        self.assertEqual(200, ajax.status_code, ajax_body[:1500])
        drawn = _draw(html, ajax_body)
        self.assertGreater(drawn["rows"], 0, drawn)
        self.assertEqual(0, drawn["live"], drawn)
        self.assertIn("onerror=alert(1)", drawn["text"])
        self.assertIn("onload=alert(2)", drawn["text"])
        anchors = [item for item in drawn["anchors"] if ROW_NAME in item["text"]]
        self.assertEqual(1, len(anchors), drawn["anchors"])
        self.assertIn("<a ", anchors[0]["html"])
        self.assertNotIn("onerror", anchors[0]["html"])


def _detail_values(html):
    table = re.search(r'<table id="detail_table">.*?</table>', html, re.S)
    if table is None:
        return []
    return re.findall(r"<td>(.*?)</td>", table.group(0), re.S)


def _draw(html, ajax_body):
    with tempfile.TemporaryDirectory() as directory:
        html_path = os.path.join(directory, "page.html")
        ajax_path = os.path.join(directory, "ajax.json")
        with open(html_path, "w", encoding="utf-8") as handle:
            handle.write(html)
        with open(ajax_path, "w", encoding="utf-8") as handle:
            handle.write(ajax_body)
        env = os.environ.copy()
        env.setdefault("NODE_PATH", "/tmp/jsdom-test/node_modules")
        completed = subprocess.run(
            [
                "node",
                _RENDER,
                html_path,
                ajax_path,
                _JQUERY,
                _DATATABLES,
                _BUTTONS,
                _BUTTONS_HTML5,
            ],
            check=False,
            capture_output=True,
            text=True,
            env=env,
            timeout=30,
        )
    if completed.returncode != 0:
        raise AssertionError(completed.stderr[-2000:] or completed.stdout[-2000:])
    return json.loads(completed.stdout)


if __name__ == "__main__":
    unittest.main()
