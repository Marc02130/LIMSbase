"""Posted form fields the role cannot edit must not be saved.

Uses iggybase_sec7 so the other security schemas stay untouched. MySQL root
recreates the schema. The application user then owns it.

order_line and history are dynamic tables. Their columns are inserted before
create_app, which is what imports iggybase.models and builds the classes.

A signed-in lab user may edit label, and may edit stamp on an existing row.
status is read-only, price is hidden, note has no field role, and locked is
immutable once the row exists. organization_id is taken from the session.
The same rules apply to multiple_entry, modal_add_submit, and data_entry.
"""
import hashlib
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
os.environ["DATA_DB_NAME"] = "iggybase_sec7"
os.environ.setdefault("UPLOAD_FOLDER", "/tmp/iggybase-uploads")
os.environ.setdefault("FILE_FOLDER", "/tmp/iggybase-sec7-files")
os.environ.setdefault("ALLOWED_EXTENSIONS", "pdf,csv")

import pymysql
from itsdangerous import URLSafeTimedSerializer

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

PASSWORD = "placeholder-password"
EMAIL = "field-role@example.com"
TABLE = "order_line"
# Factory uses id 2 for strings and leaves every other id to the type name.
# Id 1 is the integer id the form generator treats as an integer field.
# Id 3 would be initialized as a boolean.
STRING_TYPE_ID = 2
INTEGER_TYPE_ID = 1

EDIT_NAME = "line-edit"
SINGLE_NAME = "line-single"
OUTSIDE_NAME = "line-outside"

ORIGINAL = {
    "label": "old-label",
    "status": 4,
    "price": 15,
    "note": "keep-note",
    "locked": "stay-locked",
    "stamp": "old-stamp",
}
FORBIDDEN_TEXT = ("hacked-note", "unlocked", "should-not-stick")
FORBIDDEN_NUMBERS = (9, 999)


def _add(model, **kwargs):
    row = model()
    for key, value in kwargs.items():
        setattr(row, key, value)
    db_session.add(row)
    return row


def _seed_before_models():
    """Admin rows the dynamic table factory reads at import time."""
    if "iggybase.models" in sys.modules:
        raise AssertionError("iggybase.models was imported before order_line existed")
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
    # order_line is extended by order_line_extra, so the factory gives it
    # __mapper_args__. set_columns reads that attribute before it will save.
    order_line = _add(
        models.TableObject,
        name=TABLE,
        display_name="Order Line",
        active=True,
        organization_id=root.id,
        admin_table=False,
        new_name_prefix="OL",
        new_name_id=1,
        id_length=6,
        order=1,
    )
    extra = _add(
        models.TableObject,
        name="order_line_extra",
        display_name="Order Line Extra",
        active=True,
        organization_id=root.id,
        admin_table=False,
        order=2,
    )
    history = _add(
        models.TableObject,
        name="history",
        display_name="History",
        active=True,
        organization_id=root.id,
        admin_table=False,
        new_name_prefix="H",
        new_name_id=1,
        id_length=6,
        order=3,
    )
    db_session.flush()
    extra.extends_table_object_id = order_line.id

    # set_columns keeps one field per order number, so every order is unique.
    for display_name, order in (
        ("label", 1),
        ("note", 4),
        ("locked", 5),
        ("stamp", 6),
        ("type", 8),
    ):
        _add(
            models.Field,
            name=TABLE + "-" + display_name,
            active=True,
            organization_id=root.id,
            display_name=display_name,
            table_object_id=order_line.id,
            data_type_id=STRING_TYPE_ID,
            primary_key=False,
            unique=False,
            length=100,
            default="",
            order=order,
        )
    _add(
        models.Field,
        name="order_line_extra-marker",
        active=True,
        organization_id=root.id,
        display_name="marker",
        table_object_id=extra.id,
        data_type_id=STRING_TYPE_ID,
        primary_key=False,
        unique=False,
        length=50,
        default="",
        order=1,
    )
    for display_name, order in (("status", 2), ("price", 3)):
        _add(
            models.Field,
            name=TABLE + "-" + display_name,
            active=True,
            organization_id=root.id,
            display_name=display_name,
            table_object_id=order_line.id,
            data_type_id=INTEGER_TYPE_ID,
            primary_key=False,
            unique=False,
            default="",
            order=order,
        )
    history_strings = ("instance_name", "old_value", "new_value")
    history_ints = ("table_object_id", "field_id", "user_id")
    for index, display_name in enumerate(history_strings, start=1):
        _add(
            models.Field,
            name="history-" + display_name,
            active=True,
            organization_id=root.id,
            display_name=display_name,
            table_object_id=history.id,
            data_type_id=STRING_TYPE_ID,
            primary_key=False,
            unique=False,
            length=255,
            default="",
            order=index,
        )
    for index, display_name in enumerate(history_ints, start=4):
        _add(
            models.Field,
            name="history-" + display_name,
            active=True,
            organization_id=root.id,
            display_name=display_name,
            table_object_id=history.id,
            data_type_id=INTEGER_TYPE_ID,
            primary_key=False,
            unique=False,
            default="",
            order=index,
        )
    db_session.commit()
    db_session.remove()


def _seed_world(app):
    with app.app_context():
        root = db_session.query(models.Organization).filter_by(name="facility-root").one()
        visible = _add(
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
        # The outsider row's own organization_id is itself, so it is not in
        # the caller's org list. A parent would make it a child of the lab.
        outsider.organization_id = outsider.id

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
            name="field-user",
            email=EMAIL,
            password=hash_password(PASSWORD),
            fs_uniquifier=uuid.uuid4().hex,
            active=True,
            verified=True,
            organization_id=visible.id,
        )
        db_session.flush()
        link = _add(
            models.UserRole,
            name="field-user-role",
            active=True,
            organization_id=root.id,
            user_id=user.id,
            role_id=role.id,
        )
        db_session.flush()
        user.current_user_role_id = link.id
        _add(
            models.UserOrganization,
            name="field-user-org",
            active=True,
            organization_id=root.id,
            user_id=user.id,
            user_organization_id=visible.id,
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
        for url_path in ("data_entry", "multiple_entry", "modal_add_submit"):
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

        for page_name, template in (
            ("data_entry", "data_entry.html"),
            ("save_message", "data_entry.html"),
            ("error_message", "data_entry.html"),
        ):
            _add(
                models.PageForm,
                name=page_name,
                active=True,
                organization_id=root.id,
                page_title=page_name,
                page_header=page_name,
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

        for perm_id, perm_name in (
            (constants.READ_ONLY, "read_only"),
            (constants.READ_WRITE, "read_write"),
            (constants.IMMUTABLE, "immutable"),
            (constants.DEFAULTED, "defaulted"),
        ):
            _add(
                models.Permission,
                id=perm_id,
                name=perm_name,
                active=True,
                organization_id=root.id,
            )

        order_line = db_session.query(models.TableObject).filter_by(name=TABLE).one()
        history = db_session.query(models.TableObject).filter_by(name="history").one()
        for table, label in ((order_line, TABLE), (history, "history")):
            _add(
                models.TableObjectRole,
                name="tor-" + label,
                active=True,
                organization_id=root.id,
                role_id=role.id,
                table_object_id=table.id,
                display_name=label,
            )

        org_table = _add(
            models.TableObject,
            name="organization",
            active=True,
            organization_id=root.id,
            admin_table=True,
        )
        db_session.flush()
        org_id_field = _add(
            models.Field,
            name="organization-id",
            active=True,
            organization_id=root.id,
            display_name="id",
            table_object_id=org_table.id,
            data_type_id=INTEGER_TYPE_ID,
            primary_key=True,
            unique=False,
            default="",
            order=1,
        )
        # set_columns uses the name field when the foreign key has no
        # display column of its own.
        _add(
            models.Field,
            name="organization-name",
            active=True,
            organization_id=root.id,
            display_name="name",
            table_object_id=org_table.id,
            data_type_id=STRING_TYPE_ID,
            primary_key=False,
            unique=False,
            length=100,
            default="",
            order=2,
        )
        db_session.flush()
        org_field = _add(
            models.Field,
            name=TABLE + "-organization_id",
            active=True,
            organization_id=root.id,
            display_name="organization_id",
            table_object_id=order_line.id,
            data_type_id=INTEGER_TYPE_ID,
            primary_key=False,
            unique=False,
            default="org",
            order=7,
            foreign_key_table_object_id=org_table.id,
            foreign_key_field_id=org_id_field.id,
        )
        db_session.flush()

        fields = {
            row.display_name: row
            for row in db_session.query(models.Field).filter_by(
                table_object_id=order_line.id
            )
        }
        # permission, visible, order. note is absent on purpose.
        grants = {
            "label": (constants.READ_WRITE, True, 1),
            "status": (constants.READ_ONLY, True, 2),
            "price": (constants.READ_WRITE, False, 3),
            "locked": (constants.IMMUTABLE, True, 5),
            "stamp": (constants.DEFAULTED, True, 6),
            "organization_id": (constants.READ_WRITE, False, 7),
        }
        for display_name, (permission_id, shown, order) in grants.items():
            field = fields[display_name]
            _add(
                models.FieldRole,
                name="fr-" + display_name,
                active=True,
                organization_id=root.id,
                role_id=role.id,
                field_id=field.id,
                display_name=display_name,
                visible=shown,
                search_field=False,
                required=False,
                permission_id=permission_id,
                order=order,
            )

        import iggybase.models as dynamic

        def line(name):
            row = dynamic.OrderLine(
                name=name,
                active=True,
                organization_id=visible.id,
                type=TABLE,
                label=ORIGINAL["label"],
                status=ORIGINAL["status"],
                price=ORIGINAL["price"],
                note=ORIGINAL["note"],
                locked=ORIGINAL["locked"],
                stamp=ORIGINAL["stamp"],
            )
            db_session.add(row)
            return row

        edited = line(EDIT_NAME)
        single = line(SINGLE_NAME)
        outside = dynamic.OrderLine(
            name=OUTSIDE_NAME,
            active=True,
            organization_id=outsider.id,
            type=TABLE,
            label=ORIGINAL["label"],
            status=ORIGINAL["status"],
            price=ORIGINAL["price"],
            note=ORIGINAL["note"],
            locked=ORIGINAL["locked"],
            stamp=ORIGINAL["stamp"],
        )
        db_session.add(outside)
        db_session.commit()
        return {
            "visible_id": visible.id,
            "outsider_id": outsider.id,
            "edit_id": edited.id,
            "single_id": single.id,
            "outside_id": outside.id,
        }


class FieldRoleSaveTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _seed_before_models()
        cls.app = create_app()
        cls.app.testing = True
        cls.app.config["PROPAGATE_EXCEPTIONS"] = True
        ids = _seed_world(cls.app)
        cls.visible_id = ids["visible_id"]
        cls.outsider_id = ids["outsider_id"]
        cls.edit_id = ids["edit_id"]
        cls.single_id = ids["single_id"]
        cls.outside_id = ids["outside_id"]

    def setUp(self):
        db_session.remove()

    @classmethod
    def tearDownClass(cls):
        db_session.remove()

    def test_multiple_entry_keeps_fields_the_role_cannot_edit(self):
        client = self.app.test_client()
        self._login(client)
        code, body, exc = self._post(
            client,
            self._multiple_entry_url(EDIT_NAME),
            self._existing_payload(self.edit_id),
        )
        row = self._line(EDIT_NAME)
        self.assertIsNotNone(row, self._detail(code, body, exc))
        self.assertEqual(
            {
                "label": "new-label",
                "stamp": "new-stamp",
                "status": ORIGINAL["status"],
                "price": ORIGINAL["price"],
                "note": ORIGINAL["note"],
                "locked": ORIGINAL["locked"],
                "organization_id": self.visible_id,
            },
            self._snapshot(row),
            self._detail(code, body, exc),
        )
        self._assert_no_forbidden_history()

    def test_modal_add_submit_keeps_fields_the_role_cannot_edit(self):
        client = self.app.test_client()
        self._login(client)
        code, body, exc = self._post(
            client,
            "/lab/core/modal_add_submit/" + TABLE,
            self._new_payload(),
        )
        row = self._line_by_label("created-label")
        self.assertIsNotNone(row, self._detail(code, body, exc))
        self.assertEqual(
            {
                "label": "created-label",
                "locked": "created-locked",
                "stamp": None,
                "status": None,
                "price": None,
                "note": None,
                "organization_id": self.visible_id,
            },
            self._snapshot(row),
            self._detail(code, body, exc),
        )
        self.assertNotEqual(self.outsider_id, row.organization_id)
        self._assert_no_forbidden_history()

    def test_data_entry_does_not_persist_forbidden_fields(self):
        # data_entry calls form_class.validate_csrf_data before FormParser.
        # That method is not on the form, so the handler raises first. The
        # forbidden columns must still be unchanged if that call is repaired.
        client = self.app.test_client()
        self._login(client)
        self._post(
            client,
            "/lab/core/data_entry/%s/%s" % (TABLE, SINGLE_NAME),
            self._existing_payload(self.single_id),
        )
        row = self._line(SINGLE_NAME)
        snap = self._snapshot(row)
        self.assertEqual(ORIGINAL["status"], snap["status"])
        self.assertEqual(ORIGINAL["price"], snap["price"])
        self.assertEqual(ORIGINAL["note"], snap["note"])
        self.assertEqual(ORIGINAL["locked"], snap["locked"])
        self.assertEqual(self.visible_id, snap["organization_id"])
        self._assert_no_forbidden_history()

    def test_row_outside_caller_organizations_is_not_updated(self):
        client = self.app.test_client()
        self._login(client)
        self._post(
            client,
            self._multiple_entry_url(OUTSIDE_NAME),
            self._existing_payload(self.outside_id),
        )
        row = self._line(OUTSIDE_NAME)
        self.assertEqual(self.outsider_id, row.organization_id)
        self.assertEqual(ORIGINAL["status"], row.status)
        self.assertEqual(ORIGINAL["price"], row.price)
        self.assertEqual(ORIGINAL["note"], row.note)
        self.assertEqual(ORIGINAL["label"], row.label)
        self.assertEqual(ORIGINAL["locked"], row.locked)
        self.assertEqual(ORIGINAL["stamp"], row.stamp)

    def _existing_payload(self, row_id):
        values = {
            "label": "new-label",
            "stamp": "new-stamp",
            "status": "9",
            "price": "999",
            "note": "hacked-note",
            "locked": "unlocked",
            "organization_id": str(self.outsider_id),
        }
        return self._payload(str(row_id), values)

    def _new_payload(self):
        values = {
            "label": "created-label",
            "locked": "created-locked",
            "stamp": "should-not-stick",
            "status": "9",
            "price": "999",
            "note": "hacked-note",
            "organization_id": str(self.outsider_id),
        }
        return self._payload("new", values)

    def _payload(self, instance_key, values):
        data = {
            "max_depth": "0",
            "main_table": TABLE,
            "base_instance": instance_key if instance_key == "new" else EDIT_NAME,
            "row_counter": "1",
        }
        for field_name, value in values.items():
            data["data_entry-%s-%s-%s-1" % (TABLE, field_name, instance_key)] = value
        return data

    def _multiple_entry_url(self, row_name):
        return "/lab/core/multiple_entry/%s/%s" % (
            TABLE,
            quote('["%s"]' % row_name, safe=""),
        )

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

    def _token(self, client):
        with client.session_transaction() as sess:
            raw = sess.get("csrf_token")
            if not raw:
                raw = hashlib.sha1(os.urandom(64)).hexdigest()
                sess["csrf_token"] = raw
        serializer = URLSafeTimedSerializer(self.app.secret_key, salt="wtf-csrf-token")
        return serializer.dumps(raw)

    def _post(self, client, url, data):
        token = self._token(client)
        posted = dict(data)
        posted["csrf_token"] = token
        try:
            response = client.post(
                url,
                data=posted,
                headers={"X-CSRFToken": token},
            )
            body = response.get_data(as_text=True)
            code = response.status_code
            response.close()
            return code, body, None
        except Exception as exc:
            return None, "", exc
        finally:
            db_session.rollback()

    def _line(self, name):
        import iggybase.models as dynamic

        db_session.expire_all()
        return db_session.query(dynamic.OrderLine).filter_by(name=name).one_or_none()

    def _line_by_label(self, label):
        import iggybase.models as dynamic

        db_session.expire_all()
        return (
            db_session.query(dynamic.OrderLine).filter_by(label=label).one_or_none()
        )

    def _snapshot(self, row):
        return {
            "label": row.label,
            "stamp": row.stamp,
            "status": row.status,
            "price": row.price,
            "note": row.note,
            "locked": row.locked,
            "organization_id": row.organization_id,
        }

    def _assert_no_forbidden_history(self):
        import iggybase.models as dynamic

        db_session.expire_all()
        rows = db_session.query(dynamic.History).all()
        recorded = []
        for row in rows:
            recorded.append(row.new_value)
            if row.new_value is None:
                continue
            text = str(row.new_value)
            self.assertNotIn(text, FORBIDDEN_TEXT, recorded)
            self.assertNotIn(text, {str(number) for number in FORBIDDEN_NUMBERS}, recorded)
            self.assertNotEqual(str(self.outsider_id), text, recorded)

    def _detail(self, code, body, exc):
        if exc is not None:
            return "%s: %s" % (type(exc).__name__, exc)
        return "status %s body %s" % (code, (body or "")[:500])


if __name__ == "__main__":
    unittest.main()
