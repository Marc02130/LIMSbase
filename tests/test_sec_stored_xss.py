"""Stored markup in non-link summary columns (detail, grid JSON, child table).

A signed-in user saves a visible text column that is not the linked name.
Another signed-in user opens the summary and the detail page. The summary
JSON is what summary.js hands to DataTables, which writes each cell with
innerHTML. The detail page marks those cells safe.

These checks fail while that markup is returned unchanged. They pass when
every non-link cell is escaped once. Download stays raw text: escaping it
would change the file.

Saved table-query child tables are not covered. Their field lookup raises
before a cell is rendered. The data-entry form raises before it writes a
non-extended table. Calculated columns and the billing, murray, and
smallmolecule wrappers of the same summary JSON builder are not covered.
"""
import json
import os
import sys
import unittest
import uuid
from html import unescape
from html.parser import HTMLParser

os.environ.setdefault("SECRET_KEY", "test-secret")
os.environ.setdefault("SECURITY_PASSWORD_SALT", "test-salt")
os.environ.setdefault("DB_USER", "iggybase")
os.environ.setdefault("DB_PASSWORD", "change-me")
os.environ.setdefault("DB_HOST", "127.0.0.1")
os.environ.setdefault("DB_PORT", "3306")
os.environ["DATA_DB_NAME"] = "iggybase_xss"
os.environ.setdefault("UPLOAD_FOLDER", "/tmp/iggybase-uploads")
os.environ.setdefault("FILE_FOLDER", "/tmp/iggybase-xss-files")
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
        _cur.execute("DROP DATABASE IF EXISTS iggybase_xss")
        _cur.execute(
            "CREATE DATABASE iggybase_xss CHARACTER SET utf8mb4 "
            "COLLATE utf8mb4_unicode_ci"
        )
        _cur.execute(
            "GRANT ALL PRIVILEGES ON iggybase_xss.* TO 'iggybase'@'%'"
        )
        _cur.execute("FLUSH PRIVILEGES")
    _conn.commit()
finally:
    _conn.close()

from flask_security.utils import hash_password
from iggybase import create_app
from iggybase.admin import models
from iggybase.database import Base, db_session, engine

# Obvious placeholder for the local accounts this file creates.
PASSWORD = "placeholder-password"
TABLE = "sample_note"
STRING_TYPE_ID = 2
# Image with an error handler, and a script element. Both are visible text,
# not the linked name and not a file link.
NOTE = '<img src="x" onerror="storedxss">'
SCRIPT = "<script>storedxss</script>"
EMAIL = '<img src="x" onerror="storedemail">'


def _add(model, **kwargs):
    row = model()
    for key, value in kwargs.items():
        setattr(row, key, value)
    db_session.add(row)
    return row


def _seed_before_models():
    """Admin rows the dynamic table factory reads at import time."""
    if "iggybase.models" in sys.modules:
        raise AssertionError("iggybase.models was imported before sample_note existed")
    Base.metadata.create_all(bind=engine)

    root = _add(models.Organization, name="facility-root", active=True)
    everyone = _add(models.Organization, name="Everyone", active=True)
    db_session.flush()
    root.organization_id = root.id
    everyone.organization_id = root.id

    _add(
        models.Module,
        name="core",
        blueprint=True,
        active=True,
        organization_id=root.id,
    )
    _add(
        models.DataType,
        id=STRING_TYPE_ID,
        name="String",
        active=True,
        organization_id=root.id,
        db_data_type="varchar",
    )
    sample = _add(
        models.TableObject,
        name=TABLE,
        display_name="Sample Note",
        active=True,
        organization_id=root.id,
        admin_table=False,
    )
    db_session.flush()
    for display_name, order, length in (
        ("name", 1, 100),
        ("note", 2, 255),
        ("description", 3, 255),
    ):
        _add(
            models.Field,
            name="%s-%s" % (TABLE, display_name),
            active=True,
            organization_id=root.id,
            display_name=display_name,
            table_object_id=sample.id,
            data_type_id=STRING_TYPE_ID,
            primary_key=False,
            unique=False,
            length=length,
            default="",
            order=order,
        )
    for meta_name in ("table_object", "table_object_role"):
        _add(
            models.TableObject,
            name=meta_name,
            active=True,
            organization_id=root.id,
            admin_table=True,
        )
    db_session.commit()
    db_session.remove()


def _user(root, role, name, email):
    user = _add(
        models.User,
        name=name,
        email=email,
        password=hash_password(PASSWORD),
        fs_uniquifier=uuid.uuid4().hex,
        active=True,
        verified=True,
        organization_id=root.id,
    )
    db_session.flush()
    link = _add(
        models.UserRole,
        name="%s-%s" % (name, role.name),
        active=True,
        organization_id=root.id,
        user_id=user.id,
        role_id=role.id,
    )
    db_session.flush()
    user.current_user_role_id = link.id
    _add(
        models.UserOrganization,
        name="%s-root" % name,
        active=True,
        organization_id=root.id,
        user_id=user.id,
        user_organization_id=root.id,
        default_organization=True,
    )
    return user


def _route(root, module, role, url_path):
    row = db_session.query(models.Route).filter_by(url_path=url_path).first()
    if row is None:
        row = _add(
            models.Route,
            name="core-%s" % url_path,
            active=True,
            organization_id=root.id,
            module_id=module.id,
            url_path=url_path,
            display_name=url_path,
        )
        db_session.flush()
    link = db_session.query(models.RouteRole).filter_by(
        role_id=role.id, route_id=row.id
    ).first()
    if link is None:
        link = _add(
            models.RouteRole,
            name="%s-%s" % (role.name, url_path),
            active=True,
            organization_id=root.id,
            role_id=role.id,
            route_id=row.id,
        )
        db_session.flush()
    return row, link


def _field_role(root, role, field, order, visible):
    _add(
        models.FieldRole,
        name="fr-%s-%s" % (role.name, field.name),
        active=True,
        organization_id=root.id,
        role_id=role.id,
        field_id=field.id,
        display_name=field.display_name,
        visible=visible,
        search_field=False,
        required=False,
        order=order,
    )


def _seed_world(app):
    with app.app_context():
        root = db_session.query(models.Organization).filter_by(name="facility-root").one()
        everyone = db_session.query(models.Organization).filter_by(name="Everyone").one()
        module = db_session.query(models.Module).filter_by(name="core").one()

        user_level = _add(
            models.Level,
            name="user",
            active=True,
            order=2,
            organization_id=root.id,
        )
        admin_level = _add(
            models.Level,
            name="admin",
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
        lab_role = _add(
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
        writer = _user(root, lab_role, "note-writer", "writer@example.com")
        colleague = _user(root, lab_role, "note-colleague", "colleague@example.com")
        admin = _user(root, admin_role, "note-admin", "admin@example.com")
        _add(
            models.ModuleFacility,
            name="lab-core",
            active=True,
            organization_id=root.id,
            facility_id=facility.id,
            module_id=module.id,
        )

        from iggybase.user_summary import ensure_user_summary
        db_session.commit()
        writer_id = writer.id
        ensure_user_summary()

        root = db_session.query(models.Organization).filter_by(name="facility-root").one()
        everyone = db_session.query(models.Organization).filter_by(name="Everyone").one()
        module = db_session.query(models.Module).filter_by(name="core").one()
        lab_role = db_session.query(models.Role).filter_by(name="lab-user").one()
        admin_role = db_session.query(models.Role).filter_by(name="lab-admin").one()

        for url_path in (
            "summary",
            "detail",
            "action_summary",
            "update_table_rows",
        ):
            for role in (lab_role, admin_role):
                _route(root, module, role, url_path)

        sample = db_session.query(models.TableObject).filter_by(name=TABLE).one()
        for role in (lab_role, admin_role):
            _add(
                models.TableObjectRole,
                name="tor-%s-%s" % (role.name, sample.name),
                active=True,
                organization_id=root.id,
                role_id=role.id,
                table_object_id=sample.id,
                display_name="Sample Note",
            )
        fields = {
            row.display_name: row
            for row in db_session.query(models.Field).filter_by(table_object_id=sample.id)
        }
        for role in (lab_role, admin_role):
            _field_role(root, role, fields["name"], 1, True)
            _field_role(root, role, fields["note"], 2, True)
            _field_role(root, role, fields["description"], 3, True)

        # The lab user can edit the user row the admin summary shows.
        # update_table_rows loads the table through the same role check as
        # the summary, so the writer needs that grant to save the email.
        user_table = db_session.query(models.TableObject).filter_by(name="user").one()
        _add(
            models.TableObjectRole,
            name="tor-lab-user-user",
            active=True,
            organization_id=root.id,
            role_id=lab_role.id,
            table_object_id=user_table.id,
            display_name="User",
        )
        user_fields = {
            row.display_name: row
            for row in db_session.query(models.Field).filter_by(table_object_id=user_table.id)
        }
        _field_role(root, lab_role, user_fields["name"], 1, True)
        _field_role(root, lab_role, user_fields["email"], 2, True)

        summary_page = db_session.query(models.PageForm).filter_by(name="summary").one()
        script = db_session.query(models.PageFormJavascript).filter_by(
            page_form_id=summary_page.id,
            page_javascript="summary.js",
        ).first()
        if script is None:
            _add(
                models.PageFormJavascript,
                name="summary-script",
                active=True,
                organization_id=root.id,
                page_form_id=summary_page.id,
                page_javascript="summary.js",
            )

        db_session.commit()
        StoredXssTest.everyone_id = everyone.id
        StoredXssTest.writer_id = writer_id
        StoredXssTest.writer_email = "writer@example.com"
        StoredXssTest.colleague_email = "colleague@example.com"
        StoredXssTest.admin_email = "admin@example.com"


class _CellParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = []
        self.texts = []
        self._capture = 0
        self._buf = []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag.lower(), {key.lower(): value for key, value in attrs}))
        if tag.lower() == "td":
            if self._capture:
                self.texts.append("".join(self._buf))
            self._capture = 1
            self._buf = []

    def handle_endtag(self, tag):
        if tag.lower() == "td" and self._capture:
            self.texts.append("".join(self._buf))
            self._capture = 0
            self._buf = []

    def handle_data(self, data):
        if self._capture:
            self._buf.append(data)


def _assert_escaped_text(testcase, value, original):
    """One escape. The grid assigns this string to innerHTML."""
    testcase.assertIsInstance(value, str)
    testcase.assertNotIn("<", value)
    testcase.assertNotIn(">", value)
    testcase.assertIn("&lt;", value)
    testcase.assertNotIn("&amp;lt;", value)
    testcase.assertEqual(original, unescape(value))


def _table_fragment(html, table_id):
    marker = 'id="%s"' % table_id
    idx = html.find(marker)
    if idx < 0:
        raise AssertionError("missing table %s in %s" % (table_id, html[:1500]))
    start = html.rfind("<table", 0, idx)
    end = html.find("</table>", idx)
    if start < 0 or end < 0:
        raise AssertionError("unclosed table %s" % table_id)
    return html[start:end + len("</table>")]


def _assert_fragment_text(testcase, fragment, original):
    parser = _CellParser()
    parser.feed(fragment)
    tags = [tag for tag, _attrs in parser.tags]
    testcase.assertNotIn("img", tags, fragment[:1500])
    testcase.assertNotIn("script", tags, fragment[:1500])
    for _tag, attrs in parser.tags:
        testcase.assertNotIn("onerror", attrs, fragment[:1500])
    testcase.assertIn(original, parser.texts, parser.texts)


def _matching_cells(rows, original):
    found = []
    for row in rows:
        for cell in row:
            if isinstance(cell, str) and (cell == original or unescape(cell) == original):
                found.append(cell)
    return found


class StoredXssTest(unittest.TestCase):
    everyone_id = None
    writer_id = None
    saved_name = None

    @classmethod
    def setUpClass(cls):
        _seed_before_models()
        cls.app = create_app()
        cls.app.testing = True
        cls.app.config["PROPAGATE_EXCEPTIONS"] = True
        cls.app.config["WTF_CSRF_ENABLED"] = False
        import flask_excel
        flask_excel.init_excel(cls.app)
        _seed_world(cls.app)
        cls.saved_name = cls._save_note()
        cls._save_email()

    def setUp(self):
        db_session.remove()

    @classmethod
    def tearDownClass(cls):
        db_session.remove()

    @classmethod
    def _login(cls, email):
        client = cls.app.test_client()
        login = client.post(
            "/login",
            data={"email": email, "password": PASSWORD, "submit": "Login"},
        )
        body = login.get_data(as_text=True)
        if login.status_code not in (302, 303):
            raise AssertionError("login failed %s %s" % (login.status_code, body[:1500]))
        return client

    @classmethod
    def _save_note(cls):
        """Writer stores the markup through the summary row update.

        The row already exists with plain text. The image and script are
        supplied on the update the action summary sends, not by the fixture.
        """
        with cls.app.app_context():
            import iggybase.models as dynamic
            row = dynamic.SampleNote(
                name="visible-note",
                active=True,
                organization_id=cls.everyone_id,
                note="plain",
                description="plain",
            )
            db_session.add(row)
            db_session.commit()
            row_id = row.id
        client = cls._login(cls.writer_email)
        response = client.post(
            "/lab/core/update_table_rows/%s" % TABLE,
            json={
                "updates": {TABLE: {"note": NOTE, "description": SCRIPT}},
                "message_fields": [],
                "ids": ["%s-%s" % (TABLE, row_id)],
            },
        )
        body = response.get_data(as_text=True)
        if response.status_code != 200:
            raise AssertionError("save failed %s %s" % (response.status_code, body[:2000]))
        import iggybase.models as dynamic
        saved = db_session.query(dynamic.SampleNote).filter_by(id=row_id).one()
        if saved.note != NOTE or saved.description != SCRIPT:
            raise AssertionError(
                "save stored note=%r description=%r body=%s"
                % (saved.note, saved.description, body[:1500])
            )
        return saved.name

    @classmethod
    def _save_email(cls):
        """Writer sets the user email through the summary row update."""
        client = cls._login(cls.writer_email)
        response = client.post(
            "/lab/core/update_table_rows/user",
            json={
                "updates": {"user": {"email": EMAIL}},
                "message_fields": [],
                "ids": ["user-%s" % cls.writer_id],
            },
        )
        body = response.get_data(as_text=True)
        if response.status_code != 200:
            raise AssertionError("email save failed %s %s" % (response.status_code, body[:2000]))
        user = db_session.query(models.User).filter_by(id=cls.writer_id).one()
        if user.email != EMAIL:
            raise AssertionError("email save stored %r body %s" % (user.email, body[:1500]))

    def _json_rows(self, client, url):
        response = client.get(url)
        body = response.get_data(as_text=True)
        self.assertEqual(200, response.status_code, body[:2000])
        payload = json.loads(body)
        self.assertIn("data", payload, body[:1500])
        return payload["data"], body

    def _assert_note_rows(self, rows):
        self.assertEqual(1, len(rows), rows)
        note_cells = _matching_cells(rows, NOTE)
        script_cells = _matching_cells(rows, SCRIPT)
        self.assertEqual(1, len(note_cells), rows)
        self.assertEqual(1, len(script_cells), rows)
        _assert_escaped_text(self, note_cells[0], NOTE)
        _assert_escaped_text(self, script_cells[0], SCRIPT)
        anchors = [
            cell for row in rows for cell in row
            if isinstance(cell, str) and cell.startswith("<a ")
        ]
        self.assertEqual(1, len(anchors), rows)
        self.assertIn(self.saved_name, anchors[0])
        self.assertIn("</a>", anchors[0])
        self.assertNotIn(NOTE, anchors[0])

    def test_summary_page_uses_the_grid_and_exposes_the_token(self):
        client = self._login(self.colleague_email)
        response = client.get("/lab/core/summary/%s/" % TABLE)
        html = response.get_data(as_text=True)
        self.assertEqual(200, response.status_code, html[:2000])
        self.assertIn("summary.js", html)
        self.assertIn('name="csrf-token"', html)
        self.assertNotIn(NOTE, html)
        self.assertNotIn(SCRIPT, html)

    def test_summary_ajax_escapes_non_link_text(self):
        client = self._login(self.colleague_email)
        rows, _body = self._json_rows(client, "/lab/core/summary/%s/ajax" % TABLE)
        self._assert_note_rows(rows)

    def test_action_summary_ajax_escapes_non_link_text(self):
        client = self._login(self.colleague_email)
        rows, _body = self._json_rows(
            client, "/lab/core/action_summary/%s/ajax" % TABLE
        )
        self._assert_note_rows(rows)

    def test_detail_escapes_non_link_text(self):
        client = self._login(self.colleague_email)
        response = client.get("/lab/core/detail/%s/%s" % (TABLE, self.saved_name))
        html = response.get_data(as_text=True)
        self.assertEqual(200, response.status_code, html[:2000])
        self.assertIn('name="csrf-token"', html)
        detail = _table_fragment(html, "detail_table")
        _assert_fragment_text(self, detail, NOTE)
        _assert_fragment_text(self, detail, SCRIPT)
        self.assertIn("<a ", detail)
        self.assertIn(self.saved_name, detail)

    def test_download_keeps_non_link_text_raw(self):
        client = self._login(self.colleague_email)
        response = client.get("/lab/core/summary/%s/download/" % TABLE)
        body = response.get_data(as_text=True)
        self.assertEqual(200, response.status_code, body[:2000])
        # The CSV writer quotes the field and doubles quotes inside it.
        # The tags themselves stay in the file.
        self.assertIn("<img", body)
        self.assertIn("onerror", body)
        self.assertIn(SCRIPT, body)
        self.assertNotIn("&lt;", body)
        self.assertNotIn("<a ", body)

    def test_user_summary_ajax_escapes_the_email_column(self):
        client = self._login(self.admin_email)
        rows, body = self._json_rows(client, "/lab/core/summary/user/ajax")
        email_cells = _matching_cells(rows, EMAIL)
        self.assertGreaterEqual(len(email_cells), 1, body[:2000])
        for cell in email_cells:
            _assert_escaped_text(self, cell, EMAIL)
        self.assertNotIn("<img", body.lower())

    def test_user_detail_escapes_the_email_column(self):
        client = self._login(self.admin_email)
        response = client.get("/lab/core/detail/user/note-writer")
        html = response.get_data(as_text=True)
        self.assertEqual(200, response.status_code, html[:2000])
        detail = _table_fragment(html, "detail_table")
        _assert_fragment_text(self, detail, EMAIL)
        self.assertIn('name="csrf-token"', html)


if __name__ == "__main__":
    unittest.main()
