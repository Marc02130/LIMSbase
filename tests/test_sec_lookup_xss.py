"""Lookup search must not treat stored columns or query values as HTML.

These tests fail while the dialog is built by concatenating those strings.
They pass when every inserted value is escaped, or when a direct response is
not an HTML document and the fragment the dialog appends is escaped.

A signed-in lab user can open the lookup. Another person can store text in a
searched column, or send a search link. The tests use a placeholder password
and markup that is only a marker, not a credential.
"""
import json
import os
import re
import unittest
import uuid
from html.parser import HTMLParser

os.environ.setdefault("SECRET_KEY", "test-secret")
os.environ.setdefault("SECURITY_PASSWORD_SALT", "test-salt")
os.environ.setdefault("DB_USER", "iggybase")
os.environ.setdefault("DB_PASSWORD", "change-me")
os.environ.setdefault("DB_HOST", "127.0.0.1")
os.environ.setdefault("DB_PORT", "3306")
os.environ["DATA_DB_NAME"] = "iggybase_xss"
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
from iggybase.database import db_session, init_db

PASSWORD = "placeholder-password"
EMAIL = "lookup@example.com"
# Breaks out of a quoted attribute and is also a tag in element text.
STORED_BUTTON = '"><img src=x onerror=alert(1)>'
STORED_CELL = '"><img src=x onerror=alert(2)>'
INPUT_ID = '"><img src=x onerror=alert(3)>'
REFLECTED_VALUE = '"><img src=x onerror=alert(4)>'
HIDDEN_MARKER = "hidden-marker-not-in-response"
_FORM_TOKEN = re.compile(
    r'name="csrf_token"[^>]*value="([^"]+)"|value="([^"]+)"[^>]*name="csrf_token"'
)


class _MarkupCollector(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tags = []
        self.handlers = []
        self.values = []

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag.lower())
        for name, value in attrs:
            if name.lower().startswith("on"):
                self.handlers.append((tag.lower(), name.lower(), value))
            if value:
                self.values.append(value)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def handle_data(self, data):
        if data:
            self.values.append(data)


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
        everyone.organization_id = root.id
        outsider.organization_id = outsider.id

        level = _add(
            models.Level, name="user", active=True, order=1, organization_id=root.id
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
            organization_id=root.id,
        )
        db_session.flush()
        user_role = _add(
            models.UserRole,
            name="lookup-lab-user",
            active=True,
            organization_id=root.id,
            user_id=user.id,
            role_id=role.id,
        )
        db_session.flush()
        user.current_user_role_id = user_role.id
        _add(
            models.UserOrganization,
            name="lookup-root",
            active=True,
            organization_id=root.id,
            user_id=user.id,
            user_organization_id=root.id,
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
        for meta_name in ("table_object", "table_object_role"):
            _add(
                models.TableObject,
                name=meta_name,
                active=True,
                organization_id=root.id,
                admin_table=True,
            )
        organization_table = _add(
            models.TableObject,
            name="organization",
            active=True,
            organization_id=root.id,
            admin_table=True,
        )
        widget = _add(
            models.TableObject,
            name="widget",
            active=True,
            organization_id=root.id,
            admin_table=False,
        )
        db_session.flush()
        for table in (organization_table, widget):
            _add(
                models.TableObjectRole,
                name="tor-" + table.name,
                active=True,
                organization_id=root.id,
                role_id=role.id,
                table_object_id=table.id,
            )
        name_field = _add(
            models.Field,
            name="organization-name",
            active=True,
            organization_id=root.id,
            display_name="name",
            table_object_id=organization_table.id,
            data_type_id=data_type.id,
        )
        description_field = _add(
            models.Field,
            name="organization-description",
            active=True,
            organization_id=root.id,
            display_name="description",
            table_object_id=organization_table.id,
            data_type_id=data_type.id,
        )
        org_field = _add(
            models.Field,
            name="widget-org",
            active=True,
            organization_id=root.id,
            display_name="org",
            table_object_id=widget.id,
            data_type_id=data_type.id,
            foreign_key_table_object_id=organization_table.id,
        )
        db_session.flush()
        alt_field = _add(
            models.Field,
            name="widget-alt",
            active=True,
            organization_id=root.id,
            display_name="alt",
            table_object_id=widget.id,
            data_type_id=data_type.id,
            foreign_key_table_object_id=organization_table.id,
            foreign_key_display=description_field.id,
        )
        db_session.flush()
        for field, search_field, order in (
            (name_field, True, 1),
            (description_field, False, 2),
            (org_field, False, 1),
            (alt_field, False, 2),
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
                search_field=search_field,
                order=order,
            )

        # description is the foreign-key display and is not a search field,
        # so the dialog's second input branch inserts the query value.
        # name is a search field, so it is rendered in its own cell.
        # The first description is a prefix of neither sibling, so a search
        # for it returns one row. A search for STORED_BUTTON returns both.
        _add(
            models.Organization,
            name=STORED_CELL,
            description=STORED_BUTTON + "1",
            active=True,
            organization_id=root.id,
            parent_id=root.id,
        )
        _add(
            models.Organization,
            name="second-lab",
            description=STORED_BUTTON + "b",
            active=True,
            organization_id=root.id,
            parent_id=root.id,
        )
        _add(
            models.Organization,
            name=HIDDEN_MARKER,
            description=STORED_BUTTON,
            active=True,
            organization_id=outsider.id,
        )
        db_session.commit()


class LookupXssTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _seed_module()
        cls.app = create_app()
        cls.app.testing = True
        cls.app.config["PROPAGATE_EXCEPTIONS"] = True
        _seed_world(cls.app)

    @classmethod
    def tearDownClass(cls):
        db_session.remove()

    def _collect(self, fragment):
        collector = _MarkupCollector()
        collector.feed(fragment)
        collector.close()
        return collector

    def assert_no_markup_handlers(self, fragment):
        collector = self._collect(fragment)
        self.assertNotIn("img", collector.tags, fragment[:1500])
        self.assertNotIn("script", collector.tags, fragment[:1500])
        self.assertEqual([], collector.handlers, fragment[:1500])

    def assert_inert(self, fragment, payload):
        collector = self._collect(fragment)
        self.assertNotIn("img", collector.tags, fragment[:1500])
        self.assertNotIn("script", collector.tags, fragment[:1500])
        self.assertEqual([], collector.handlers, fragment[:1500])
        self.assertTrue(
            any(payload in value for value in collector.values),
            (payload, collector.values[:12], fragment[:1500]),
        )

    def assert_html_response_inert(self, response, payload):
        body = response.get_data(as_text=True)
        self.assertEqual(200, response.status_code, body[:1500])
        self.assertNotIn(HIDDEN_MARKER, body)
        if response.mimetype == "text/html":
            self.assert_inert(body, payload)
        return body

    def _login(self, client):
        page = client.get("/login")
        html = page.get_data(as_text=True)
        self.assertEqual(200, page.status_code, html[:800])
        found = _FORM_TOKEN.search(html)
        self.assertIsNotNone(found, html[:800])
        token = found.group(1) or found.group(2)
        signed_in = client.post(
            "/login",
            data={
                "email": EMAIL,
                "password": PASSWORD,
                "submit": "Login",
                "csrf_token": token,
            },
        )
        self.assertIn(signed_in.status_code, (302, 303), signed_in.get_data(as_text=True)[:800])
        return client

    def _vals(self, display_name, value, modal_open, input_id=INPUT_ID):
        return {
            "table_name": "widget",
            "input_id": input_id,
            "display_name": display_name,
            "value": value,
            "by_field": value,
            "field_key": "widget|" + display_name,
            "modal_open": modal_open,
        }

    def _get(self, client, path, vals):
        return client.get(
            "/lab/core/" + path,
            query_string={"search_vals": json.dumps(vals)},
        )

    def test_anonymous_search_redirects(self):
        client = self.app.test_client()
        vals = self._vals("org", REFLECTED_VALUE, True)
        for path in ("search", "search_results"):
            response = client.get(
                "/lab/core/" + path,
                query_string={"search_vals": json.dumps(vals)},
            )
            self.assertEqual(302, response.status_code, path)
            self.assertIn("/login", response.headers.get("Location", ""))
            self.assert_no_markup_handlers(response.get_data(as_text=True))

    def test_search_form_escapes_value_and_input_id(self):
        client = self._login(self.app.test_client())
        response = self._get(
            client,
            "search",
            self._vals("org", REFLECTED_VALUE, False),
        )
        body = self.assert_html_response_inert(response, REFLECTED_VALUE)
        self.assert_inert(body, INPUT_ID)

    def test_search_form_escapes_value_for_display_field_outside_search_fields(self):
        client = self._login(self.app.test_client())
        response = self._get(
            client,
            "search",
            self._vals("alt", REFLECTED_VALUE, False),
        )
        body = self.assert_html_response_inert(response, REFLECTED_VALUE)
        self.assertIn("search_description", body)

    def test_post_without_csrf_token_is_rejected(self):
        client = self._login(self.app.test_client())
        response = client.post(
            "/lab/core/search",
            query_string={
                "search_vals": json.dumps(self._vals("org", REFLECTED_VALUE, False))
            },
        )
        body = response.get_data(as_text=True)
        self.assertEqual(400, response.status_code, body[:800])
        self.assertNotIn("onerror", body)
        self.assertNotIn(REFLECTED_VALUE, body)

    def test_search_results_escape_stored_columns_and_input_id(self):
        client = self._login(self.app.test_client())
        # One description matches, so the modal-open path returns the table.
        response = self._get(
            client,
            "search_results",
            self._vals("alt", STORED_BUTTON + "1", True),
        )
        body = response.get_data(as_text=True)
        self.assertEqual(200, response.status_code, body[:1500])
        self.assertNotIn(HIDDEN_MARKER, body)
        fragment = json.loads(body)
        self.assertIsInstance(fragment, str, body[:500])
        for payload in (STORED_BUTTON, STORED_CELL, INPUT_ID):
            self.assert_inert(fragment, payload)
        # Direct GET is a document when the type is HTML. JSON quoting around
        # an escaped fragment still breaks the attributes, so the type has to
        # change or the bytes themselves have to stay free of handlers.
        if response.mimetype == "text/html":
            self.assert_no_markup_handlers(body)

    def test_closed_modal_with_several_hits_escapes_the_table(self):
        client = self._login(self.app.test_client())
        response = self._get(
            client,
            "search_results",
            self._vals("alt", STORED_BUTTON, False),
        )
        body = response.get_data(as_text=True)
        self.assertEqual(200, response.status_code, body[:1500])
        fragment = json.loads(body)
        self.assertIsInstance(fragment, str, body[:500])
        self.assert_inert(fragment, STORED_BUTTON)
        self.assert_inert(fragment, STORED_CELL)
        self.assert_inert(fragment, INPUT_ID)
        if response.mimetype == "text/html":
            self.assert_no_markup_handlers(body)

    def test_single_hit_document_does_not_parse_the_stored_value_as_markup(self):
        client = self._login(self.app.test_client())
        # modal_open false and one hit returns a JSON array. The dialog
        # assigns that text with .val(). A direct GET is still a document
        # when the response type is HTML, so the bytes must not parse as a tag.
        response = self._get(
            client,
            "search_results",
            self._vals("alt", STORED_BUTTON + "1", False, input_id="widget-alt-1"),
        )
        body = response.get_data(as_text=True)
        self.assertEqual(200, response.status_code, body[:1500])
        self.assertNotIn(HIDDEN_MARKER, body)
        parsed = json.loads(body)
        self.assertIsInstance(parsed, list, body[:500])
        self.assertEqual(STORED_BUTTON + "1", parsed[1])
        # .val() keeps this text. The bytes are still a document when the
        # type is HTML, including a JSON unicode escape of the tag.
        if response.mimetype == "text/html":
            self.assert_no_markup_handlers(body)
