"""Row fetch and price lookup must not return hidden or credential columns.

The handlers accept a caller-supplied field list. A column is returned only
when that role's field role marks it visible. The password column and the
account-token column (fs_uniquifier) are never returned, including when a
field role marks them visible.

These tests fail while those columns are still copied into the response.
"""
import json
import os
import sys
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
from iggybase.database import Base, db_session, engine

# Obvious placeholder. The stored column is the hash of this value.
PLACEHOLDER = "placeholder-password"
READER_EMAIL = "reader@example.com"
ADMIN_EMAIL = "admin-reader@example.com"
VICTIM_EMAIL = "colleague@example.com"
VICTIM_NAME = "colleague"
OUTSIDER_EMAIL = "outsider@example.com"
OUTSIDER_NAME = "outsider-user"
HIDDEN_HOME = "not-on-the-user-screen"
HIDDEN_DESCRIPTION = "not-a-visible-column"
STAFF_NOTE = "staff-only-note"
OTHER_ORG_NOTE = "other-org-note"
STRING_TYPE_ID = 2
INTEGER_TYPE_ID = 3
VISIBLE_ITEM = 42
HIDDEN_ITEM = 43
CREDENTIAL_COLUMNS = ("password", "fs_uniquifier")
REQUESTED_USER_FIELDS = [
    "password",
    "email",
    "password",
    "name",
    "home_page",
    "fs_uniquifier",
    "description",
]


def _add(model, **kwargs):
    row = model()
    for key, value in kwargs.items():
        setattr(row, key, value)
    db_session.add(row)
    return row


def _seed_before_models():
    """Metadata the dynamic table factory and the startup seed read."""
    if "iggybase.models" in sys.modules:
        raise AssertionError("iggybase.models was imported before price_list existed")
    Base.metadata.create_all(bind=engine)

    root = _add(models.Organization, name="facility-root", active=True)
    everyone = _add(models.Organization, name="Everyone", active=True)
    outsider = _add(models.Organization, name="outsider-org", active=True)
    db_session.flush()
    root.organization_id = root.id
    everyone.organization_id = root.id
    outsider.organization_id = outsider.id

    for name, blueprint in (("core", True), ("billing", True)):
        _add(
            models.Module,
            name=name,
            blueprint=blueprint,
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
    _add(
        models.DataType,
        id=INTEGER_TYPE_ID,
        name="Integer",
        active=True,
        organization_id=root.id,
        db_data_type="integer",
    )
    price_list = _add(
        models.TableObject,
        name="price_list",
        active=True,
        organization_id=root.id,
        admin_table=False,
    )
    db_session.flush()
    for display_name, type_id in (
        ("price_item_id", INTEGER_TYPE_ID),
        ("organization_type_id", INTEGER_TYPE_ID),
        ("amount", INTEGER_TYPE_ID),
        ("staff_note", STRING_TYPE_ID),
    ):
        _add(
            models.Field,
            name="price-" + display_name,
            active=True,
            organization_id=root.id,
            display_name=display_name,
            table_object_id=price_list.id,
            data_type_id=type_id,
            primary_key=False,
            unique=False,
            length=80,
            default="",
        )

    level = _add(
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
    _add(
        models.Role,
        name="lab-admin",
        active=True,
        organization_id=root.id,
        facility_id=facility.id,
        level_id=level.id,
    )
    db_session.commit()
    db_session.remove()


def _field_role(role, field, org_id, visible):
    _add(
        models.FieldRole,
        name="%s-%s" % (role.name, field.display_name),
        active=True,
        organization_id=org_id,
        role_id=role.id,
        field_id=field.id,
        display_name=field.display_name,
        visible=visible,
        search_field=False,
        required=False,
        order=field.order or 1,
    )


def _seed_world(app):
    with app.app_context():
        root = db_session.query(models.Organization).filter_by(name="facility-root").one()
        everyone = db_session.query(models.Organization).filter_by(name="Everyone").one()
        outsider = db_session.query(models.Organization).filter_by(name="outsider-org").one()
        facility = db_session.query(models.Facility).filter_by(name="lab").one()
        admin_role = db_session.query(models.Role).filter_by(name="lab-admin").one()
        user_table = db_session.query(models.TableObject).filter_by(name="user").one()

        org_type = _add(
            models.OrganizationType,
            name="lab-type",
            active=True,
            organization_id=root.id,
        )
        db_session.flush()
        root.organization_type_id = org_type.id

        user_level = _add(
            models.Level,
            name="user",
            active=True,
            order=2,
            organization_id=root.id,
        )
        db_session.flush()
        reader_role = _add(
            models.Role,
            name="lab-user",
            active=True,
            organization_id=root.id,
            facility_id=facility.id,
            level_id=user_level.id,
        )
        db_session.flush()

        def make_user(name, email, organization):
            user = _add(
                models.User,
                name=name,
                email=email,
                password=hash_password(PLACEHOLDER),
                fs_uniquifier=uuid.uuid4().hex,
                active=True,
                verified=True,
                organization_id=organization.id,
                home_page=HIDDEN_HOME,
                description=HIDDEN_DESCRIPTION,
            )
            return user

        reader = make_user("reader", READER_EMAIL, root)
        admin = make_user("admin-reader", ADMIN_EMAIL, root)
        make_user(VICTIM_NAME, VICTIM_EMAIL, root)
        make_user(OUTSIDER_NAME, OUTSIDER_EMAIL, outsider)
        db_session.flush()

        for user, role, label in (
            (reader, reader_role, "reader-lab-user"),
            (admin, admin_role, "admin-lab-admin"),
        ):
            membership = _add(
                models.UserRole,
                name=label,
                active=True,
                organization_id=root.id,
                user_id=user.id,
                role_id=role.id,
            )
            db_session.flush()
            user.current_user_role_id = membership.id
            _add(
                models.UserOrganization,
                name=label + "-org",
                active=True,
                organization_id=root.id,
                user_id=user.id,
                user_organization_id=root.id,
                default_organization=True,
            )

        modules = {
            row.name: row for row in db_session.query(models.Module).all()
        }
        _add(
            models.ModuleFacility,
            name="lab-billing",
            active=True,
            organization_id=root.id,
            facility_id=facility.id,
            module_id=modules["billing"].id,
        )
        for module_name, path in (("core", "get_row"), ("billing", "get_price")):
            route = _add(
                models.Route,
                name=module_name + "-" + path,
                active=True,
                organization_id=root.id,
                module_id=modules[module_name].id,
                url_path=path,
            )
            db_session.flush()
            for role in (reader_role, admin_role):
                _add(
                    models.RouteRole,
                    name="%s-%s" % (role.name, path),
                    active=True,
                    organization_id=root.id,
                    role_id=role.id,
                    route_id=route.id,
                )

        price_list = db_session.query(models.TableObject).filter_by(name="price_list").one()
        org_table = db_session.query(models.TableObject).filter_by(name="organization").first()
        if org_table is None:
            _add(
                models.TableObject,
                name="organization",
                active=True,
                organization_id=root.id,
                admin_table=True,
            )
        _add(
            models.TableObjectRole,
            name="tor-lab-user-user",
            active=True,
            organization_id=root.id,
            role_id=reader_role.id,
            table_object_id=user_table.id,
        )
        admin_user_grant = db_session.query(models.TableObjectRole).filter_by(
            role_id=admin_role.id, table_object_id=user_table.id
        ).first()
        if admin_user_grant is None:
            _add(
                models.TableObjectRole,
                name="tor-lab-admin-user",
                active=True,
                organization_id=root.id,
                role_id=admin_role.id,
                table_object_id=user_table.id,
            )
        _add(
            models.TableObjectRole,
            name="tor-lab-user-price",
            active=True,
            organization_id=root.id,
            role_id=reader_role.id,
            table_object_id=price_list.id,
        )

        name_field = db_session.query(models.Field).filter_by(name="user-name").one()
        email_field = db_session.query(models.Field).filter_by(name="user-email").one()
        home_field = _add(
            models.Field,
            name="user-home-page",
            active=True,
            organization_id=root.id,
            display_name="home_page",
            table_object_id=user_table.id,
            data_type_id=STRING_TYPE_ID,
            primary_key=False,
            unique=False,
            length=50,
            default="",
            order=3,
        )
        db_session.flush()
        for field, visible in ((name_field, True), (email_field, True), (home_field, False)):
            _field_role(reader_role, field, root.id, visible)

        amount = db_session.query(models.Field).filter_by(name="price-amount").one()
        staff_note = db_session.query(models.Field).filter_by(name="price-staff_note").one()
        _field_role(reader_role, amount, root.id, True)
        _field_role(reader_role, staff_note, root.id, False)

        import iggybase.models as dynamic
        db_session.add(dynamic.PriceList(
            name="visible-price",
            active=True,
            organization_id=everyone.id,
            price_item_id=VISIBLE_ITEM,
            organization_type_id=org_type.id,
            amount=10,
            staff_note=STAFF_NOTE,
        ))
        db_session.add(dynamic.PriceList(
            name="hidden-price",
            active=True,
            organization_id=outsider.id,
            price_item_id=HIDDEN_ITEM,
            organization_type_id=org_type.id,
            amount=99,
            staff_note=OTHER_ORG_NOTE,
        ))
        db_session.commit()


class HiddenColumnTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _seed_before_models()
        cls.app = create_app()
        cls.app.testing = True
        cls.app.config["PROPAGATE_EXCEPTIONS"] = True
        cls.app.config["WTF_CSRF_ENABLED"] = False
        import iggybase.models as dynamic
        columns = set(dynamic.PriceList.__table__.columns.keys())
        missing = {"amount", "staff_note", "organization_id"} - columns
        if missing:
            raise AssertionError("price_list columns missing %s" % (missing,))
        _seed_world(cls.app)
        with cls.app.app_context():
            admin_role = db_session.query(models.Role).filter_by(name="lab-admin").one()
            visible = {
                row.Field.display_name
                for row in db_session.query(models.FieldRole, models.Field)
                .join(models.Field, models.Field.id == models.FieldRole.field_id)
                .join(models.TableObject, models.TableObject.id == models.Field.table_object_id)
                .filter(
                    models.FieldRole.role_id == admin_role.id,
                    models.TableObject.name == "user",
                    models.FieldRole.visible == True,  # noqa: E712
                )
                .all()
            }
        if visible != {"name", "email"}:
            raise AssertionError("admin seed visible user fields are %s" % (visible,))

    @classmethod
    def tearDownClass(cls):
        db_session.remove()

    def test_non_admin_row_fetch_hides_credentials_and_unmarked_columns(self):
        self._set_credential_field_roles(None)
        client = self.app.test_client()
        self._login(client, READER_EMAIL)
        body = self._row_body(client, {"name": VICTIM_NAME}, REQUESTED_USER_FIELDS)
        self._assert_credentials_absent(body)
        self.assertFalse(HIDDEN_HOME in body, "response included a column marked not visible")
        self.assertFalse(
            HIDDEN_DESCRIPTION in body,
            "response included a column with no field role",
        )
        data = json.loads(body)
        self.assertEqual(VICTIM_EMAIL, data.get("email"))
        self.assertEqual(VICTIM_NAME, data.get("name"))
        self.assertFalse("password" in data, "response included the password column")
        self.assertFalse("fs_uniquifier" in data, "response included the account token column")
        self.assertNotIn("home_page", data)
        self.assertNotIn("description", data)

    def test_admin_seed_role_row_fetch_hides_credentials(self):
        client = self.app.test_client()
        self._login(client, ADMIN_EMAIL)
        body = self._row_body(client, {"email": VICTIM_EMAIL}, REQUESTED_USER_FIELDS)
        self._assert_credentials_absent(body)
        data = json.loads(body)
        self.assertEqual(VICTIM_EMAIL, data.get("email"))
        self.assertEqual(VICTIM_NAME, data.get("name"))
        self.assertNotIn("home_page", data)

    def test_credential_columns_stay_hidden_when_marked_visible(self):
        self._set_credential_field_roles(True)
        client = self.app.test_client()
        self._login(client, READER_EMAIL)
        body = self._row_body(
            client,
            {"name": VICTIM_NAME},
            ["password", "fs_uniquifier", "email", "name"],
        )
        self._assert_credentials_absent(body)
        data = json.loads(body)
        self.assertEqual(VICTIM_EMAIL, data.get("email"))
        self.assertEqual(VICTIM_NAME, data.get("name"))
        self.assertFalse("password" in data, "response included the password column")
        self.assertFalse("fs_uniquifier" in data, "response included the account token column")

    def test_other_organization_row_is_not_returned(self):
        client = self.app.test_client()
        self._login(client, READER_EMAIL)
        body = self._row_body(client, {"name": OUTSIDER_NAME}, REQUESTED_USER_FIELDS)
        self._assert_credentials_absent(body)
        self.assertEqual({}, json.loads(body))
        self.assertFalse(OUTSIDER_EMAIL in body, "response included an out-of-org email")

    def test_price_lookup_hides_columns_the_role_cannot_see(self):
        client = self.app.test_client()
        self._login(client, READER_EMAIL)
        visible = self._price_body(
            client,
            {"price_item_id": VISIBLE_ITEM},
            ["amount", "staff_note", "password", "fs_uniquifier"],
        )
        self._assert_credentials_absent(visible)
        self.assertFalse(STAFF_NOTE in visible, "response included a column marked not visible")
        data = json.loads(visible)
        self.assertEqual({"amount": "10"}, data)

        hidden = self._price_body(
            client,
            {"price_item_id": HIDDEN_ITEM},
            ["amount", "staff_note", "name"],
        )
        self.assertEqual({}, json.loads(hidden))
        self.assertFalse(OTHER_ORG_NOTE in hidden, "response included an out-of-org price")
        self.assertFalse("99" in hidden, "response included an out-of-org amount")

    def _set_credential_field_roles(self, visible):
        """visible True marks the columns visible. None removes those field roles."""
        with self.app.app_context():
            role = db_session.query(models.Role).filter_by(name="lab-user").one()
            root = db_session.query(models.Organization).filter_by(name="facility-root").one()
            user_table = db_session.query(models.TableObject).filter_by(name="user").one()
            for display_name in CREDENTIAL_COLUMNS:
                field = db_session.query(models.Field).filter_by(
                    table_object_id=user_table.id, display_name=display_name
                ).first()
                if visible is None:
                    if field is not None:
                        db_session.query(models.FieldRole).filter_by(
                            role_id=role.id, field_id=field.id
                        ).delete()
                    continue
                if field is None:
                    field = _add(
                        models.Field,
                        name="user-" + display_name,
                        active=True,
                        organization_id=root.id,
                        display_name=display_name,
                        table_object_id=user_table.id,
                        data_type_id=STRING_TYPE_ID,
                        primary_key=False,
                        unique=False,
                        length=255,
                        default="",
                        order=9,
                    )
                    db_session.flush()
                link = db_session.query(models.FieldRole).filter_by(
                    role_id=role.id, field_id=field.id
                ).first()
                if link is None:
                    _field_role(role, field, root.id, visible)
                else:
                    link.visible = visible
                    link.active = True
            db_session.commit()

    def _assert_credentials_absent(self, body):
        self.assertFalse(PLACEHOLDER in body, "response included the password placeholder")
        try:
            data = json.loads(body)
        except json.JSONDecodeError:
            data = None
        if isinstance(data, dict):
            leaked = [key for key in CREDENTIAL_COLUMNS if key in data]
            self.assertFalse(
                leaked, "response included credential columns %s" % leaked
            )
        with self.app.app_context():
            stored = []
            for password, token in db_session.query(
                models.User.password, models.User.fs_uniquifier
            ).all():
                if password:
                    stored.append(password)
                if token:
                    stored.append(token)
        for value in stored:
            self.assertFalse(value in body, "response included a credential column")

    def _login(self, client, email):
        login = client.post(
            "/login",
            data={"email": email, "password": PLACEHOLDER, "submit": "Login"},
        )
        self.assertIn(login.status_code, (302, 303))

    def _row_body(self, client, criteria, fields):
        response = client.post(
            "/lab/core/get_row/user/ajax",
            json={"criteria": criteria, "fields": fields},
        )
        body = response.get_data(as_text=True)
        self.assertEqual(200, response.status_code)
        return body

    def _price_body(self, client, criteria, fields):
        response = client.post(
            "/lab/billing/get_price/ajax",
            json={"criteria": criteria, "fields": fields},
        )
        body = response.get_data(as_text=True)
        self.assertEqual(200, response.status_code)
        return body


if __name__ == "__main__":
    unittest.main()
