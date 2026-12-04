"""Record edit forms must not reveal columns the role cannot see.

A signed-in lab user who may open data entry can request a row in one of
their organizations. The form is built from every column on the table. A
column with visibility turned off, a column with no field role, a column
inherited from the extended table, and a column on a child row are filled
with the stored value and emitted as hidden inputs.

Single-row data entry loads child rows. Multiple entry uses the same form
builder for the requested rows and does not load those children.

These tests fail while those stored values are still in the HTML.
"""
import os
import re
import sys
import unittest
import uuid
from urllib.parse import quote

os.environ.setdefault("SECRET_KEY", "test-secret")
os.environ.setdefault("SECURITY_PASSWORD_SALT", "test-salt")
os.environ.setdefault("DB_USER", "iggybase")
os.environ.setdefault("DB_PASSWORD", "change-me")
os.environ.setdefault("DB_HOST", "127.0.0.1")
os.environ.setdefault("DB_PORT", "3306")
os.environ["DATA_DB_NAME"] = "iggybase_sec_formhide"
os.environ.setdefault("UPLOAD_FOLDER", "/tmp/iggybase-uploads")
os.environ.setdefault("FILE_FOLDER", "/tmp/iggybase-formhide-files")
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
        _cur.execute("DROP DATABASE IF EXISTS iggybase_sec_formhide")
        _cur.execute(
            "CREATE DATABASE iggybase_sec_formhide CHARACTER SET utf8mb4 "
            "COLLATE utf8mb4_unicode_ci"
        )
        _cur.execute(
            "GRANT ALL PRIVILEGES ON iggybase_sec_formhide.* TO 'iggybase'@'%'"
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

# Obvious placeholder. The stored column is the hash of this value.
PASSWORD = "placeholder-password"
EMAIL = "form-reader@example.com"
RECORD = "lab_record"
RECORD_EXTRA = "record_extra"
COMMENT = "lab_comment"
COMMENT_EXTRA = "comment_extra"
SHEET_BASE = "sheet_base"
SHEET = "lab_sheet"
RECORD_NAME = "record-one"
SHEET_NAME = "sheet-one"
STRING_TYPE_ID = 2
INTEGER_TYPE_ID = 1

SHOWN_TITLE = "shown-title-alpha"
SHOWN_COMMENT = "shown-comment-label"
SHOWN_SHEET = "shown-sheet-title"
HIDDEN_NOTE = "hidden-note-beta"
UNASSIGNED_NOTE = "unassigned-note-gamma"
COMMENT_BODY = "hidden-comment-body"
INHERITED_NOTE = "inherited-staff-note"


def _add(model, **kwargs):
    row = model()
    for key, value in kwargs.items():
        setattr(row, key, value)
    db_session.add(row)
    return row


def _string_field(table, display_name, order, org_id):
    return _add(
        models.Field,
        name="%s-%s" % (table.name, display_name),
        active=True,
        organization_id=org_id,
        display_name=display_name,
        table_object_id=table.id,
        data_type_id=STRING_TYPE_ID,
        primary_key=False,
        unique=False,
        length=120,
        default="",
        order=order,
    )


def _seed_before_models():
    """Metadata the dynamic table factory reads at import time."""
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

    record = _add(
        models.TableObject,
        name=RECORD,
        display_name="Lab Record",
        active=True,
        organization_id=root.id,
        admin_table=False,
        order=1,
    )
    # set_columns reads __mapper_args__ before it builds the form. The
    # factory adds that only when another table extends this one.
    record_extra = _add(
        models.TableObject,
        name=RECORD_EXTRA,
        display_name="Record Extra",
        active=True,
        organization_id=root.id,
        admin_table=False,
        order=2,
    )
    comment = _add(
        models.TableObject,
        name=COMMENT,
        display_name="Lab Comment",
        active=True,
        organization_id=root.id,
        admin_table=False,
        order=3,
    )
    comment_extra = _add(
        models.TableObject,
        name=COMMENT_EXTRA,
        display_name="Comment Extra",
        active=True,
        organization_id=root.id,
        admin_table=False,
        order=7,
    )
    sheet_base = _add(
        models.TableObject,
        name=SHEET_BASE,
        display_name="Sheet Base",
        active=True,
        organization_id=root.id,
        admin_table=False,
        order=4,
    )
    sheet = _add(
        models.TableObject,
        name=SHEET,
        display_name="Lab Sheet",
        active=True,
        organization_id=root.id,
        admin_table=False,
        order=5,
    )
    history = _add(
        models.TableObject,
        name="history",
        display_name="History",
        active=True,
        organization_id=root.id,
        admin_table=False,
        order=6,
    )
    db_session.flush()
    record_extra.extends_table_object_id = record.id
    comment_extra.extends_table_object_id = comment.id
    sheet.extends_table_object_id = sheet_base.id

    _string_field(record, "title", 1, root.id)
    _string_field(record, "internal_note", 2, root.id)
    _string_field(record, "private_code", 3, root.id)
    _string_field(record, "type", 4, root.id)
    # The child link looks up a name field on the parent when the foreign
    # key has no display column of its own.
    _string_field(record, "name", 5, root.id)
    _string_field(record_extra, "extra_marker", 1, root.id)
    record_id_field = _add(
        models.Field,
        name=RECORD + "-id",
        active=True,
        organization_id=root.id,
        display_name="id",
        table_object_id=record.id,
        data_type_id=INTEGER_TYPE_ID,
        primary_key=True,
        unique=False,
        default="",
        order=20,
    )
    db_session.flush()
    _add(
        models.Field,
        name=COMMENT + "-record_id",
        active=True,
        organization_id=root.id,
        display_name="record_id",
        table_object_id=comment.id,
        data_type_id=INTEGER_TYPE_ID,
        primary_key=False,
        unique=False,
        default="",
        order=1,
        foreign_key_table_object_id=record.id,
        foreign_key_field_id=record_id_field.id,
    )
    _string_field(comment, "comment_label", 2, root.id)
    _string_field(comment, "comment_body", 3, root.id)
    _string_field(comment, "type", 4, root.id)
    _string_field(comment_extra, "extra_marker", 1, root.id)

    # type is the polymorphic discriminator. staff_note is only on the
    # extended table, so the form includes it through that loop.
    _string_field(sheet_base, "staff_note", 3, root.id)
    _string_field(sheet_base, "type", 2, root.id)
    _string_field(sheet, "sheet_title", 1, root.id)
    _string_field(history, "note", 1, root.id)
    db_session.commit()
    db_session.remove()


def _field_role(role, field, org_id, visible, order):
    _add(
        models.FieldRole,
        name="%s-%s" % (role.name, field.name),
        active=True,
        organization_id=org_id,
        role_id=role.id,
        field_id=field.id,
        display_name=field.display_name,
        visible=visible,
        search_field=False,
        required=False,
        permission_id=constants.READ_WRITE,
        order=order,
    )


def _seed_world(app):
    with app.app_context():
        root = db_session.query(models.Organization).filter_by(name="facility-root").one()
        lab = _add(
            models.Organization,
            name="visible-lab",
            active=True,
            organization_id=root.id,
            parent_id=root.id,
        )
        db_session.flush()

        level = _add(
            models.Level,
            name="user",
            active=True,
            order=2,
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
            name="form-reader",
            email=EMAIL,
            password=hash_password(PASSWORD),
            fs_uniquifier=uuid.uuid4().hex,
            active=True,
            verified=True,
            organization_id=lab.id,
        )
        db_session.flush()
        membership = _add(
            models.UserRole,
            name="form-reader-lab-user",
            active=True,
            organization_id=root.id,
            user_id=user.id,
            role_id=role.id,
        )
        db_session.flush()
        user.current_user_role_id = membership.id
        _add(
            models.UserOrganization,
            name="form-reader-lab",
            active=True,
            organization_id=root.id,
            user_id=user.id,
            user_organization_id=lab.id,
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
        for url_path in ("data_entry", "multiple_entry"):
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
                name="rr-" + url_path,
                active=True,
                organization_id=root.id,
                role_id=role.id,
                route_id=route.id,
            )

        _add(
            models.PageForm,
            name="data_entry",
            active=True,
            organization_id=root.id,
            page_title="Data Entry",
            page_header="Data Entry",
            page_template="data_entry.html",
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
            models.Permission,
            id=constants.READ_WRITE,
            name="read_write",
            active=True,
            organization_id=root.id,
        )
        db_session.flush()

        tables = {
            row.name: row
            for row in db_session.query(models.TableObject).filter(
                models.TableObject.name.in_(
                    [RECORD, RECORD_EXTRA, COMMENT, COMMENT_EXTRA, SHEET_BASE, SHEET, "history"]
                )
            )
        }
        for table in tables.values():
            _add(
                models.TableObjectRole,
                name="tor-%s" % table.name,
                active=True,
                organization_id=root.id,
                role_id=role.id,
                table_object_id=table.id,
                display_name=table.display_name,
            )

        fields = {
            (row.table_object_id, row.display_name): row
            for row in db_session.query(models.Field).all()
        }

        def role_for(table_name, display_name, visible, order):
            field = fields[(tables[table_name].id, display_name)]
            _field_role(role, field, root.id, visible, order)

        # private_code and staff_note are left without a field role.
        role_for(RECORD, "title", True, 1)
        role_for(RECORD, "internal_note", False, 2)
        role_for(RECORD, "type", True, 4)
        role_for(RECORD, "name", True, 5)
        role_for(RECORD, "id", False, 20)
        role_for(COMMENT, "record_id", False, 1)
        role_for(COMMENT, "comment_label", True, 2)
        role_for(COMMENT, "comment_body", False, 3)
        role_for(COMMENT, "type", True, 4)
        role_for(SHEET, "sheet_title", True, 1)
        role_for(SHEET_BASE, "type", True, 2)

        record_link = fields[(tables[COMMENT].id, "record_id")]
        _add(
            models.TableObjectChildren,
            name="record-comments",
            active=True,
            organization_id=root.id,
            table_object_id=tables[RECORD].id,
            child_table_object_id=tables[COMMENT].id,
            child_link_field_id=record_link.id,
            order=1,
        )

        import iggybase.models as dynamic

        record = dynamic.LabRecord(
            name=RECORD_NAME,
            active=True,
            organization_id=lab.id,
            title=SHOWN_TITLE,
            internal_note=HIDDEN_NOTE,
            private_code=UNASSIGNED_NOTE,
        )
        db_session.add(record)
        db_session.flush()
        db_session.add(dynamic.LabComment(
            name="comment-one",
            active=True,
            organization_id=lab.id,
            record_id=record.id,
            comment_label=SHOWN_COMMENT,
            comment_body=COMMENT_BODY,
        ))
        db_session.add(dynamic.LabSheet(
            name=SHEET_NAME,
            active=True,
            organization_id=lab.id,
            sheet_title=SHOWN_SHEET,
            staff_note=INHERITED_NOTE,
        ))
        db_session.commit()


class FormHiddenColumnTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _seed_before_models()
        cls.app = create_app()
        cls.app.testing = True
        cls.app.config["PROPAGATE_EXCEPTIONS"] = True
        _seed_world(cls.app)

    def setUp(self):
        db_session.remove()

    @classmethod
    def tearDownClass(cls):
        db_session.remove()

    def test_data_entry_omits_hidden_and_unassigned_columns(self):
        body = self._page("/lab/core/data_entry/%s/%s" % (RECORD, RECORD_NAME))
        self._assert_record_form(body)
        # Single-row data entry also loads child rows. Multiple entry does not.
        self.assertIn(SHOWN_COMMENT, body)
        self.assertNotIn(COMMENT_BODY, body)

    def test_multiple_entry_omits_hidden_and_unassigned_columns(self):
        body = self._page(self._multiple_url(RECORD, RECORD_NAME))
        self._assert_record_form(body)

    def test_data_entry_omits_columns_inherited_from_the_extended_table(self):
        body = self._page("/lab/core/data_entry/%s/%s" % (SHEET, SHEET_NAME))
        self._assert_sheet_form(body)

    def test_multiple_entry_omits_columns_inherited_from_the_extended_table(self):
        body = self._page(self._multiple_url(SHEET, SHEET_NAME))
        self._assert_sheet_form(body)

    def _assert_record_form(self, body):
        self.assertIn(SHOWN_TITLE, body)
        self.assertNotIn(HIDDEN_NOTE, body)
        self.assertNotIn(UNASSIGNED_NOTE, body)

    def _assert_sheet_form(self, body):
        self.assertIn(SHOWN_SHEET, body)
        self.assertNotIn(INHERITED_NOTE, body)

    def _multiple_url(self, table_name, row_name):
        return "/lab/core/multiple_entry/%s/%s" % (
            table_name,
            quote('["%s"]' % row_name, safe=""),
        )

    def _page(self, path):
        client = self.app.test_client()
        self._login(client)
        response = client.get(path)
        body = response.get_data(as_text=True)
        self.assertEqual(200, response.status_code, body[:1500])
        return body

    def _login(self, client):
        page = client.get("/login")
        html = page.get_data(as_text=True)
        self.assertEqual(200, page.status_code, html[:800])
        found = re.search(
            r'name="csrf_token"[^>]*value="([^"]+)"|value="([^"]+)"[^>]*name="csrf_token"',
            html,
        )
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
        self.assertIn(
            signed_in.status_code,
            (302, 303),
            signed_in.get_data(as_text=True)[:800],
        )


if __name__ == "__main__":
    unittest.main()
