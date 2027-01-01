"""Page-context segment must not become live markup in page buttons.

Detail copies that URL segment into button tags and the button template
marks the string safe. The save response does the same with the segment
data entry and multiple entry pass through. These tests open those paths
as a signed-in user who can already see the row. They fail while a
breakout is rendered as an event handler, and they pass when the segment
is escaped or rejected.

Summary uses the same URL shape but drops the segment before the button
helper. That case is asserted so a later change cannot start copying it
through unescaped.
"""
import os
import sys
import unittest
import uuid
from html.parser import HTMLParser
from urllib.parse import quote

os.environ.setdefault("SECRET_KEY", "test-secret")
os.environ.setdefault("SECURITY_PASSWORD_SALT", "test-salt")
os.environ.setdefault("DB_USER", "iggybase")
os.environ.setdefault("DB_PASSWORD", "change-me")
os.environ.setdefault("DB_HOST", "127.0.0.1")
os.environ.setdefault("DB_PORT", "3306")
os.environ["DATA_DB_NAME"] = "iggybase_sec_pc"
os.environ.setdefault("UPLOAD_FOLDER", "/tmp/iggybase-uploads")
os.environ.setdefault("FILE_FOLDER", "/tmp/iggybase-sec-pc-files")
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
        _cur.execute("DROP DATABASE IF EXISTS iggybase_sec_pc")
        _cur.execute(
            "CREATE DATABASE iggybase_sec_pc CHARACTER SET utf8mb4 "
            "COLLATE utf8mb4_unicode_ci"
        )
        _cur.execute(
            "GRANT ALL PRIVILEGES ON iggybase_sec_pc.* TO 'iggybase'@'%'"
        )
        _cur.execute("FLUSH PRIVILEGES")
    _conn.commit()
finally:
    _conn.close()

from flask_security.utils import hash_password
from iggybase import create_app
from iggybase.admin import models
from iggybase.database import Base, db_session, engine

PASSWORD = "placeholder-password"
EMAIL = "page-context@example.com"
TABLE = "sample_note"
STRING_TYPE_ID = 2
ROW_NAME = "visible-note"
KNOWN_CONTEXT = "ctx-review"
# Closes the double-quoted attribute written by html_button and inserts a tag.
TAG_BREAK = '"><img src=x onerror=alert(1)>'
# Closes that attribute and adds a handler without a new tag.
ATTR_BREAK = '" onfocus="alert(1)" autofocus="'


def _add(model, **kwargs):
    row = model()
    for key, value in kwargs.items():
        setattr(row, key, value)
    db_session.add(row)
    return row


def _seed_before_models():
    """Admin rows the dynamic table factory reads at import time."""
    if "iggybase.models" in sys.modules:
        raise AssertionError("iggybase.models was imported before the tables existed")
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
    for table_name, display_name in ((TABLE, "Sample Note"),):
        sample = _add(
            models.TableObject,
            name=table_name,
            display_name=display_name,
            active=True,
            organization_id=root.id,
            admin_table=False,
        )
        db_session.flush()
        _add(
            models.Field,
            name=table_name + "-name",
            active=True,
            organization_id=root.id,
            display_name="name",
            table_object_id=sample.id,
            data_type_id=STRING_TYPE_ID,
            primary_key=False,
            unique=False,
            length=100,
            default="",
            order=1,
        )
    db_session.commit()
    db_session.remove()


def _page_button(root_id, role_id, page_form, context_row, location, suffix):
    button = _add(
        models.PageFormButton,
        name="btn-" + suffix,
        active=True,
        organization_id=root_id,
        button_type="button",
        button_class="btn btn-secondary",
        button_value="Save",
        button_id="btn-" + suffix,
        special_props="",
        submit_action_url="",
    )
    db_session.flush()
    _add(
        models.PageFormButtonRole,
        name="pbr-" + suffix,
        active=True,
        organization_id=root_id,
        role_id=role_id,
        page_form_button_id=button.id,
    )
    _add(
        models.PageFormButtonContext,
        name="pfbc-" + suffix,
        active=True,
        organization_id=root_id,
        page_form_id=page_form.id,
        page_form_button_id=button.id,
        page_form_context_id=context_row.id,
        button_location_id=location.id,
        table_object_id=None,
    )
    return button


def _seed_world(app):
    with app.app_context():
        root = db_session.query(models.Organization).filter_by(name="facility-root").one()
        everyone = db_session.query(models.Organization).filter_by(name="Everyone").one()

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
            name="page-reader",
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
            name="page-reader-lab-user",
            active=True,
            organization_id=root.id,
            user_id=user.id,
            role_id=role.id,
        )
        db_session.flush()
        user.current_user_role_id = user_role.id
        _add(
            models.UserOrganization,
            name="page-reader-root",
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
        for url_path in ("summary", "detail"):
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

        for meta_name in ("table_object", "table_object_role"):
            _add(
                models.TableObject,
                name=meta_name,
                active=True,
                organization_id=root.id,
                admin_table=True,
            )
        db_session.flush()
        for table_name in (TABLE,):
            sample = db_session.query(models.TableObject).filter_by(name=table_name).one()
            _add(
                models.TableObjectRole,
                name="tor-" + table_name,
                active=True,
                organization_id=root.id,
                role_id=role.id,
                table_object_id=sample.id,
                display_name=sample.display_name,
            )
            field = (
                db_session.query(models.Field)
                .filter_by(table_object_id=sample.id, display_name="name")
                .one()
            )
            _add(
                models.FieldRole,
                name="fr-" + field.name,
                active=True,
                organization_id=root.id,
                role_id=role.id,
                field_id=field.id,
                display_name="name",
                visible=True,
                search_field=False,
                required=False,
                order=1,
            )

        bottom = _add(
            models.SelectListItem,
            name="loc-bottom",
            active=True,
            organization_id=root.id,
            display_name="bottom",
        )
        top = _add(
            models.SelectListItem,
            name="loc-top",
            active=True,
            organization_id=root.id,
            display_name="top",
        )
        base_context = _add(
            models.PageFormContext,
            name="base-context",
            active=True,
            organization_id=root.id,
        )
        _add(
            models.PageFormContext,
            name=KNOWN_CONTEXT,
            active=True,
            organization_id=root.id,
        )
        db_session.flush()

        pages = (
            ("detail", "detail.html", "Detail"),
            ("summary", "summary.html", "Summary"),
            ("save_message", "base.html", "Saved"),
            ("error_message", "base.html", "Error"),
        )
        page_rows = {}
        for name, template, header in pages:
            page_rows[name] = _add(
                models.PageForm,
                name=name,
                active=True,
                organization_id=root.id,
                page_title=header,
                page_header=header,
                page_template=template,
            )
        db_session.flush()
        for name, page in page_rows.items():
            _page_button(root.id, role.id, page, base_context, bottom, name + "-bottom")
            _page_button(root.id, role.id, page, base_context, top, name + "-top")

        for menu_name in ("AdminNavBar", "AdminSideBar"):
            _add(
                models.Menu,
                name=menu_name,
                active=True,
                organization_id=root.id,
                display_name=menu_name,
            )

        import iggybase.models as dynamic

        db_session.add(
            dynamic.SampleNote(
                name=ROW_NAME,
                active=True,
                organization_id=everyone.id,
            )
        )
        db_session.commit()


class _HandlerParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.handlers = []

    def handle_starttag(self, tag, attrs):
        for name, value in attrs:
            if name and name.lower().startswith("on"):
                self.handlers.append((tag.lower(), name.lower()))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)


def _event_handlers(html):
    parser = _HandlerParser()
    parser.feed(html)
    parser.close()
    return parser.handlers


class PageContextButtonTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _seed_before_models()
        cls.app = create_app()
        cls.app.testing = True
        cls.app.config["PROPAGATE_EXCEPTIONS"] = True
        cls.app.config["WTF_CSRF_ENABLED"] = False
        _seed_world(cls.app)

    def setUp(self):
        db_session.remove()
        self.client = self.app.test_client()
        login = self.client.post(
            "/login",
            data={"email": EMAIL, "password": PASSWORD, "submit": "Login"},
        )
        self.assertIn(login.status_code, (302, 303))

    @classmethod
    def tearDownClass(cls):
        db_session.remove()

    def test_detail_known_context_renders_bottom_button(self):
        status, body = self._get(self._detail(KNOWN_CONTEXT))
        self.assertEqual(200, status)
        self._assert_in('id="btn-detail-bottom"', body)
        self._assert_in(KNOWN_CONTEXT, body)
        self._assert_in('name="csrf-token"', body)
        self.assertEqual([], _event_handlers(body))

    def test_detail_tag_breakout_is_not_live_markup(self):
        status, body = self._get(self._detail(TAG_BREAK))
        self._assert_not_live(status, body, TAG_BREAK)

    def test_detail_attribute_breakout_is_not_a_handler(self):
        status, body = self._get(self._detail(ATTR_BREAK))
        self._assert_not_live(status, body, ATTR_BREAK)

    def test_detail_known_context_cannot_carry_a_breakout(self):
        # A known name beside an unknown one is still the attacker's segment.
        status, body = self._get(self._detail(KNOWN_CONTEXT + "," + TAG_BREAK))
        self._assert_not_live(status, body, TAG_BREAK)

    def test_save_known_context_renders_both_button_bars(self):
        status, body = self._save_page(KNOWN_CONTEXT, error=False)
        self.assertEqual(200, status)
        self._assert_in('id="btn-save_message-top"', body)
        self._assert_in('id="btn-save_message-bottom"', body)
        self._assert_in(KNOWN_CONTEXT, body)
        self.assertEqual([], _event_handlers(body))

    def test_save_response_tag_breakout_is_not_live_markup(self):
        status, body = self._save_page(TAG_BREAK, error=False)
        self._assert_not_live(status, body, TAG_BREAK)

    def test_save_response_attribute_breakout_is_not_a_handler(self):
        status, body = self._save_page(ATTR_BREAK, error=False)
        self._assert_not_live(status, body, ATTR_BREAK)

    def test_error_known_context_renders_bottom_button(self):
        status, body = self._save_page(KNOWN_CONTEXT, error=True)
        self.assertEqual(200, status)
        self._assert_in('id="btn-error_message-bottom"', body)
        self._assert_in(KNOWN_CONTEXT, body)
        self.assertEqual([], _event_handlers(body))

    def test_error_response_tag_breakout_is_not_live_markup(self):
        status, body = self._save_page(TAG_BREAK, error=True)
        self._assert_not_live(status, body, TAG_BREAK)

    def test_summary_does_not_copy_the_url_segment_into_buttons(self):
        status, body = self._get("/lab/core/summary/%s/%s" % (TABLE, quote(TAG_BREAK, safe="")))
        self.assertEqual(200, status)
        self._assert_in('id="btn-summary-bottom"', body)
        self._assert_not_live(status, body, TAG_BREAK)
        status, body = self._get(
            "/lab/core/summary/%s/%s" % (TABLE, quote(KNOWN_CONTEXT, safe=""))
        )
        self.assertEqual(200, status)
        if KNOWN_CONTEXT in body:
            self.fail("summary copied the url segment into the page")

    def _assert_in(self, fragment, body):
        if fragment not in body:
            self.fail("expected %r in the response" % fragment)

    def _assert_not_live(self, status, body, fragment):
        self.assertIn(status, (200, 400, 403, 404))
        if fragment in body:
            self.fail(
                "page context was written into the response without escaping (status %s)"
                % status
            )
        handlers = _event_handlers(body)
        if handlers:
            self.fail(
                "response has event-handler attributes %s (status %s)"
                % (handlers, status)
            )

    def _get(self, path):
        response = self.client.get(path)
        body = response.get_data(as_text=True)
        status = response.status_code
        response.close()
        return status, body

    def _detail(self, segment):
        return "/lab/core/detail/%s/%s/%s/" % (TABLE, ROW_NAME, quote(segment, safe=""))

    def _save_page(self, segment, error):
        """Render the real save/error page for a segment data entry would pass through."""
        from flask import render_template
        from iggybase.core.routes import saved_data
        from werkzeug.exceptions import HTTPException

        cookie = self.client.get_cookie("iggybase_session")
        if cookie is None:
            self.fail("session cookie was not set")
        if error:
            rows = {1: {"id": 1, "name": "error", "table": TABLE}}
        else:
            rows = {1: {"id": 1, "name": ROW_NAME, "table": TABLE}}
        with self.app.test_request_context(
            self._detail(KNOWN_CONTEXT),
            headers={"Cookie": "%s=%s" % (cookie.key, cookie.value)},
        ):
            blocked = self.app.preprocess_request()
            self.assertIsNone(blocked)
            try:
                context = saved_data("lab", "core", TABLE, rows, segment, None)
                body = render_template(context["template"], **context)
            except HTTPException as exc:
                return exc.code or 500, ""
        return 200, body


if __name__ == "__main__":
    unittest.main()
