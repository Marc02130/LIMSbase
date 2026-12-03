"""Bulk row update must not write columns the caller cannot write.

The oligo receive, order, and cancel screens POST JSON to
/<facility>/core/update_table_rows/<table>. These tests sign in as a user
whose role includes that route and a writable oligo status, then send the
same JSON shape as iggybase/static/action_summary.js. They expect the
handler to leave every other column alone.

A signed-in caller can read the CSRF token, so these requests send one.
The assertions read the database after the response. A write that is
committed and then rejected by the message builder is still a failure.

update_obj_rows and the workflow calls of update_rows are not covered.
Those callers pass fixed column names from server code (invoice amounts
and workflow step or status), not columns named in the request.
"""
import hashlib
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
os.environ["DATA_DB_NAME"] = "iggybase_sec_bulk"
os.environ.setdefault("UPLOAD_FOLDER", "/tmp/iggybase-uploads")
os.environ.setdefault("FILE_FOLDER", "/tmp/iggybase-files")
os.environ.setdefault("ALLOWED_EXTENSIONS", "pdf,csv")

import pymysql
from itsdangerous import URLSafeTimedSerializer
from sqlalchemy import text

_ROOT_PASSWORD = os.environ.get("MYSQL_ROOT_PASSWORD", "change-me")
_conn = pymysql.connect(
    host=os.environ["DB_HOST"],
    port=int(os.environ["DB_PORT"]),
    user="root",
    password=_ROOT_PASSWORD,
)
try:
    with _conn.cursor() as _cur:
        _cur.execute("DROP DATABASE IF EXISTS iggybase_sec_bulk")
        _cur.execute(
            "CREATE DATABASE iggybase_sec_bulk CHARACTER SET utf8mb4 "
            "COLLATE utf8mb4_unicode_ci"
        )
        _cur.execute(
            "GRANT ALL PRIVILEGES ON iggybase_sec_bulk.* TO 'iggybase'@'%'"
        )
        _cur.execute("FLUSH PRIVILEGES")
    _conn.commit()
finally:
    _conn.close()

from flask_security.utils import hash_password, verify_password
from iggybase import create_app
from iggybase.admin import models
from iggybase.database import Base, db_session, engine
from iggybase.web_files.constants import READ_ONLY, READ_WRITE

ATTACKER_EMAIL = "attacker@example.com"
ATTACKER_PASSWORD = "attacker-placeholder"
VICTIM_EMAIL = "victim@example.com"
VICTIM_PASSWORD = "victim-placeholder"
REPLACEMENT_PASSWORD = "replacement-placeholder"
EVERYONE_EMAIL = "everyone-user@example.com"
OUTSIDER_EMAIL = "outsider@example.com"
NOROUTE_EMAIL = "noroute@example.com"
TAKEN_EMAIL = "taken-over@example.com"
STRING_TYPE_ID = 2
_FORM_TOKEN = re.compile(
    r'name="csrf_token"[^>]*value="([^"]+)"|value="([^"]+)"[^>]*name="csrf_token"'
)
_COLUMNS = {
    "user": {
        "password",
        "email",
        "organization_id",
        "current_user_role_id",
        "first_name",
    },
    "user_role": {"role_id"},
    "oligo": {"status", "sequence"},
    "sample": {"barcode"},
    "service_order": {"po_number"},
    "line_item": {"memo"},
}


def _add(model, **kwargs):
    row = model()
    for key, value in kwargs.items():
        setattr(row, key, value)
    db_session.add(row)
    return row


def _field(table, display_name, organization_id):
    return _add(
        models.Field,
        name=table.name + "-" + display_name,
        active=True,
        organization_id=organization_id,
        display_name=display_name,
        table_object_id=table.id,
        data_type_id=STRING_TYPE_ID,
        primary_key=False,
        unique=False,
        default="",
        length=80,
    )


def _field_role(name, role_id, field_id, organization_id, permission_id):
    return _add(
        models.FieldRole,
        name=name,
        active=True,
        organization_id=organization_id,
        role_id=role_id,
        field_id=field_id,
        visible=True,
        permission_id=permission_id,
    )


def _seed_before_models():
    """Rows the dynamic table factory reads while importing iggybase.models."""
    Base.metadata.create_all(bind=engine)
    root = _add(models.Organization, name="facility-root", active=True)
    everyone = _add(models.Organization, name="Everyone", active=True)
    db_session.flush()
    root.organization_id = root.id
    everyone.organization_id = root.id
    _add(
        models.DataType,
        id=STRING_TYPE_ID,
        name="String",
        active=True,
        organization_id=root.id,
        db_data_type="varchar",
    )
    _add(
        models.Module,
        name="core",
        blueprint=True,
        active=True,
        organization_id=root.id,
    )
    dynamic_columns = {
        "oligo": ("status", "sequence"),
        "sample": ("barcode",),
        "service_order": ("po_number",),
        "line_item": ("memo",),
    }
    for table_name, columns in dynamic_columns.items():
        table = _add(
            models.TableObject,
            name=table_name,
            active=True,
            organization_id=root.id,
            admin_table=False,
        )
        db_session.flush()
        for column in columns:
            _field(table, column, root.id)
    db_session.commit()
    db_session.remove()


def _user(name, email, password_hash, organization_id, role_id):
    user = _add(
        models.User,
        name=name,
        email=email,
        password=password_hash,
        fs_uniquifier=uuid.uuid4().hex,
        active=True,
        verified=True,
        organization_id=organization_id,
        first_name="Pat",
    )
    db_session.flush()
    link = _add(
        models.UserRole,
        name=name + "-link",
        active=True,
        organization_id=organization_id,
        user_id=user.id,
        role_id=role_id,
    )
    db_session.flush()
    user.current_user_role_id = link.id
    return user, link


def _seed_world(app, attacker_hash, victim_hash):
    with app.app_context():
        root = db_session.query(models.Organization).filter_by(name="facility-root").one()
        everyone = db_session.query(models.Organization).filter_by(name="Everyone").one()
        lab = _add(
            models.Organization,
            name="lab-org",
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
        for permission_id, permission_name in (
            (READ_ONLY, "read-only"),
            (READ_WRITE, "read-write"),
        ):
            _add(
                models.Permission,
                id=permission_id,
                name=permission_name,
                active=True,
                organization_id=root.id,
            )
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
        oligo_role = _add(
            models.Role,
            name="oligo-user",
            active=True,
            organization_id=root.id,
            facility_id=facility.id,
            level_id=level.id,
        )
        other_role = _add(
            models.Role,
            name="other-role",
            active=True,
            organization_id=root.id,
            facility_id=facility.id,
            level_id=level.id,
        )
        plain_role = _add(
            models.Role,
            name="no-route",
            active=True,
            organization_id=root.id,
            facility_id=facility.id,
            level_id=level.id,
        )
        db_session.flush()

        attacker, _attacker_link = _user(
            "attacker", ATTACKER_EMAIL, attacker_hash, lab.id, oligo_role.id
        )
        victim, victim_link = _user(
            "victim", VICTIM_EMAIL, victim_hash, lab.id, oligo_role.id
        )
        everyone_user, _everyone_link = _user(
            "everyone-user", EVERYONE_EMAIL, victim_hash, everyone.id, oligo_role.id
        )
        outsider_user, _outsider_link = _user(
            "outsider-user", OUTSIDER_EMAIL, victim_hash, outsider.id, oligo_role.id
        )
        noroute, _noroute_link = _user(
            "noroute", NOROUTE_EMAIL, attacker_hash, lab.id, plain_role.id
        )
        other_link = _add(
            models.UserRole,
            name="victim-other-link",
            active=True,
            organization_id=lab.id,
            user_id=victim.id,
            role_id=other_role.id,
        )
        _add(
            models.UserOrganization,
            name="attacker-lab",
            active=True,
            organization_id=root.id,
            user_id=attacker.id,
            user_organization_id=lab.id,
            default_organization=True,
        )
        db_session.flush()

        core = db_session.query(models.Module).filter_by(name="core").one()
        _add(
            models.ModuleFacility,
            name="lab-core",
            active=True,
            organization_id=root.id,
            facility_id=facility.id,
            module_id=core.id,
        )
        route = _add(
            models.Route,
            name="core-update-table-rows",
            active=True,
            organization_id=root.id,
            module_id=core.id,
            url_path="update_table_rows",
        )
        db_session.flush()
        _add(
            models.RouteRole,
            name="oligo-update-rows",
            active=True,
            organization_id=root.id,
            role_id=oligo_role.id,
            route_id=route.id,
        )

        def table_object(name, admin):
            row = _add(
                models.TableObject,
                name=name,
                active=True,
                organization_id=root.id,
                admin_table=admin,
            )
            db_session.flush()
            return row

        def existing_table(name):
            return db_session.query(models.TableObject).filter_by(name=name).one()

        # get_role_row resolves these class names through table_object rows.
        table_object("table_object", True)
        table_object("table_object_role", True)
        user_table = table_object("user", True)
        role_table = table_object("user_role", True)
        oligo_table = existing_table("oligo")
        for table in (user_table, role_table, oligo_table):
            _add(
                models.TableObjectRole,
                name="tor-" + table.name,
                active=True,
                organization_id=root.id,
                role_id=oligo_role.id,
                table_object_id=table.id,
            )

        user_fields = {}
        for display_name in (
            "password",
            "email",
            "organization_id",
            "current_user_role_id",
            "first_name",
        ):
            user_fields[display_name] = _field(user_table, display_name, root.id)
        role_field = _field(role_table, "role_id", root.id)
        oligo_fields = {
            row.display_name: row
            for row in db_session.query(models.Field)
            .filter_by(table_object_id=oligo_table.id)
            .all()
        }
        db_session.flush()
        # password, role, and organization stay forbidden on this path even
        # when the field role says read-write. email is only read-only.
        _field_role(
            "fr-password", oligo_role.id, user_fields["password"].id, root.id, READ_WRITE
        )
        _field_role(
            "fr-email", oligo_role.id, user_fields["email"].id, root.id, READ_ONLY
        )
        _field_role(
            "fr-org",
            oligo_role.id,
            user_fields["organization_id"].id,
            root.id,
            READ_WRITE,
        )
        _field_role(
            "fr-current-role",
            oligo_role.id,
            user_fields["current_user_role_id"].id,
            root.id,
            READ_WRITE,
        )
        _field_role(
            "fr-first",
            oligo_role.id,
            user_fields["first_name"].id,
            root.id,
            READ_WRITE,
        )
        _field_role(
            "fr-role-id", oligo_role.id, role_field.id, root.id, READ_WRITE
        )
        _field_role(
            "fr-status",
            oligo_role.id,
            oligo_fields["status"].id,
            root.id,
            READ_WRITE,
        )
        _field_role(
            "fr-sequence",
            oligo_role.id,
            oligo_fields["sequence"].id,
            root.id,
            READ_ONLY,
        )

        import iggybase.models as dynamic

        visible_oligo = dynamic.Oligo(
            name="visible-oligo",
            active=True,
            organization_id=lab.id,
            status="requested",
            sequence="ACGT",
        )
        hidden_oligo = dynamic.Oligo(
            name="inactive-oligo",
            active=False,
            organization_id=lab.id,
            status="requested",
            sequence="ACGT",
        )
        foreign_oligo = dynamic.Oligo(
            name="foreign-oligo",
            active=True,
            organization_id=outsider.id,
            status="requested",
            sequence="ACGT",
        )
        sample = dynamic.Sample(
            name="visible-sample",
            active=True,
            organization_id=lab.id,
            barcode="S-1",
        )
        service_order = dynamic.ServiceOrder(
            name="visible-order",
            active=True,
            organization_id=lab.id,
            po_number="PO-1",
        )
        line_item = dynamic.LineItem(
            name="visible-line",
            active=True,
            organization_id=lab.id,
            memo="bill-1",
        )
        db_session.add_all(
            [
                visible_oligo,
                hidden_oligo,
                foreign_oligo,
                sample,
                service_order,
                line_item,
            ]
        )
        db_session.commit()
        return {
            "lab_id": lab.id,
            "outsider_org_id": outsider.id,
            "attacker_id": attacker.id,
            "victim_id": victim.id,
            "everyone_id": everyone_user.id,
            "outsider_id": outsider_user.id,
            "noroute_id": noroute.id,
            "victim_link_id": victim_link.id,
            "other_link_id": other_link.id,
            "oligo_role_id": oligo_role.id,
            "other_role_id": other_role.id,
            "oligo_id": visible_oligo.id,
            "inactive_oligo_id": hidden_oligo.id,
            "foreign_oligo_id": foreign_oligo.id,
            "sample_id": sample.id,
            "order_id": service_order.id,
            "line_id": line_item.id,
        }


class BulkUpdateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _seed_before_models()
        cls.app = create_app()
        cls.app.testing = True
        cls.app.config["PROPAGATE_EXCEPTIONS"] = False
        with cls.app.app_context():
            attacker_hash = hash_password(ATTACKER_PASSWORD)
            victim_hash = hash_password(VICTIM_PASSWORD)
            cls.replacement_hash = hash_password(REPLACEMENT_PASSWORD)
        ids = _seed_world(cls.app, attacker_hash, victim_hash)
        for key, value in ids.items():
            setattr(cls, key, value)

    @classmethod
    def tearDownClass(cls):
        db_session.remove()

    def tearDown(self):
        self._restore()

    def test_same_org_password_is_not_replaced(self):
        self._post(
            "oligo",
            {"user": {"password": self.replacement_hash}},
            ["user-%s" % self.victim_id],
        )
        self._assert_password_unchanged(self.victim_id)

    def test_password_stays_when_the_user_row_was_returned(self):
        # Opening the user table returns this row. The column is still forbidden.
        self._post(
            "user",
            {"user": {"password": self.replacement_hash}},
            ["user-%s" % self.victim_id],
        )
        self._assert_password_unchanged(self.victim_id)

    def test_password_write_survives_the_message_error(self):
        # The message is built after the commit. A later error must not leave
        # the hash in place, and restoring it afterwards does not count.
        self._post(
            "oligo",
            {"user": {"password": self.replacement_hash}},
            ["user-%s" % self.victim_id],
            ["oligo|status"],
        )
        self._assert_password_unchanged(self.victim_id)

    def test_everyone_org_password_is_not_replaced(self):
        self._post(
            "oligo",
            {"user": {"password": self.replacement_hash}},
            ["user-%s" % self.everyone_id],
        )
        self._assert_password_unchanged(self.everyone_id)

    def test_read_only_email_is_not_replaced(self):
        self._post(
            "oligo",
            {"user": {"email": TAKEN_EMAIL}},
            ["user-%s" % self.victim_id],
        )
        self.assertEqual(VICTIM_EMAIL, self._value("user", self.victim_id, "email"))
        client = self.app.test_client()
        signed_in = self._login(client, TAKEN_EMAIL, VICTIM_PASSWORD)
        self.assertNotIn(signed_in.status_code, (302, 303))

    def test_organization_column_is_not_replaced(self):
        self._post(
            "user",
            {"user": {"organization_id": self.outsider_org_id}},
            ["user-%s" % self.victim_id],
        )
        self.assertEqual(
            self.lab_id, self._value("user", self.victim_id, "organization_id")
        )

    def test_current_user_role_is_not_replaced(self):
        self._post(
            "oligo",
            {"user": {"current_user_role_id": self.other_link_id}},
            ["user-%s" % self.victim_id],
        )
        self.assertEqual(
            self.victim_link_id,
            self._value("user", self.victim_id, "current_user_role_id"),
        )

    def test_user_role_id_is_not_replaced(self):
        self._post(
            "oligo",
            {"user_role": {"role_id": self.other_role_id}},
            ["user_role-%s" % self.victim_link_id],
        )
        self.assertEqual(
            self.oligo_role_id,
            self._value("user_role", self.victim_link_id, "role_id"),
        )

    def test_user_column_is_not_written_from_the_oligo_screen(self):
        # first_name is writable on the user table. This request was authorized
        # for oligo, and the user id is not one of the oligo rows returned.
        self._post(
            "oligo",
            {"user": {"first_name": "Stolen"}},
            ["user-%s" % self.victim_id],
        )
        self.assertEqual("Pat", self._value("user", self.victim_id, "first_name"))

    def test_returned_user_first_name_is_writable(self):
        self._post(
            "user",
            {"user": {"first_name": "Edited"}},
            ["user-%s" % self.victim_id],
        )
        self.assertEqual("Edited", self._value("user", self.victim_id, "first_name"))

    def test_read_only_oligo_sequence_is_not_written(self):
        self._post(
            "oligo",
            {"oligo": {"sequence": "REWRITE"}},
            ["oligo-%s" % self.oligo_id],
        )
        self.assertEqual("ACGT", self._value("oligo", self.oligo_id, "sequence"))

    def test_returned_oligo_status_is_writable(self):
        self._post(
            "oligo",
            {"oligo": {"status": "received"}},
            ["oligo-%s" % self.oligo_id],
        )
        self.assertEqual("received", self._value("oligo", self.oligo_id, "status"))

    def test_inactive_oligo_is_not_updated(self):
        # The summary query skips inactive rows, so this id was not returned.
        self._post(
            "oligo",
            {"oligo": {"status": "received"}},
            ["oligo-%s" % self.inactive_oligo_id],
        )
        self.assertEqual(
            "requested", self._value("oligo", self.inactive_oligo_id, "status")
        )

    def test_out_of_org_row_is_not_updated(self):
        self._post(
            "oligo",
            {"oligo": {"status": "received"}},
            ["oligo-%s" % self.foreign_oligo_id],
        )
        self.assertEqual(
            "requested", self._value("oligo", self.foreign_oligo_id, "status")
        )
        self._post(
            "user",
            {"user": {"first_name": "Stolen"}},
            ["user-%s" % self.outsider_id],
        )
        self.assertEqual("Pat", self._value("user", self.outsider_id, "first_name"))

    def test_sample_barcode_is_not_written(self):
        self._post(
            "oligo",
            {"sample": {"barcode": "S-HACK"}},
            ["sample-%s" % self.sample_id],
        )
        self.assertEqual("S-1", self._value("sample", self.sample_id, "barcode"))

    def test_service_order_is_not_written(self):
        self._post(
            "oligo",
            {"service_order": {"po_number": "PO-HACK"}},
            ["service_order-%s" % self.order_id],
        )
        self.assertEqual(
            "PO-1", self._value("service_order", self.order_id, "po_number")
        )

    def test_line_item_memo_is_not_written(self):
        self._post(
            "oligo",
            {"line_item": {"memo": "bill-hack"}},
            ["line_item-%s" % self.line_id],
        )
        self.assertEqual("bill-1", self._value("line_item", self.line_id, "memo"))

    def test_missing_route_does_not_write(self):
        client = self.app.test_client()
        signed_in = self._login(client, NOROUTE_EMAIL, ATTACKER_PASSWORD)
        self.assertIn(signed_in.status_code, (302, 303))
        response = client.post(
            "/lab/core/update_table_rows/oligo",
            json={
                "updates": {"user": {"password": self.replacement_hash}},
                "ids": ["user-%s" % self.victim_id],
                "message_fields": [],
            },
            headers={"X-CSRFToken": self._csrf(client)},
        )
        self.assertGreaterEqual(response.status_code, 400)
        self._assert_password_unchanged(self.victim_id)

    def _post(self, url_table, updates, row_ids, message_fields=None):
        client = self.app.test_client()
        signed_in = self._login(client, ATTACKER_EMAIL, ATTACKER_PASSWORD)
        self.assertIn(signed_in.status_code, (302, 303))
        return client.post(
            "/lab/core/update_table_rows/" + url_table,
            json={
                "updates": updates,
                "ids": row_ids,
                "message_fields": [] if message_fields is None else message_fields,
            },
            headers={"X-CSRFToken": self._csrf(client)},
        )

    def _assert_password_unchanged(self, user_id):
        client = self.app.test_client()
        signed_in = self._login(client, self._email(user_id), REPLACEMENT_PASSWORD)
        self.assertNotIn(signed_in.status_code, (302, 303))
        with self.app.app_context():
            stored = self._value("user", user_id, "password")
            self.assertTrue(verify_password(VICTIM_PASSWORD, stored))
            self.assertFalse(verify_password(REPLACEMENT_PASSWORD, stored))

    def _email(self, user_id):
        if user_id == self.victim_id:
            return VICTIM_EMAIL
        if user_id == self.everyone_id:
            return EVERYONE_EMAIL
        raise AssertionError("no email for user %s" % user_id)

    def _login(self, client, email, password):
        page = client.get("/login")
        html = page.get_data(as_text=True)
        self.assertEqual(200, page.status_code)
        found = _FORM_TOKEN.search(html)
        self.assertIsNotNone(found)
        token = found.group(1) or found.group(2)
        return client.post(
            "/login",
            data={
                "email": email,
                "password": password,
                "submit": "Login",
                "csrf_token": token,
            },
        )

    def _csrf(self, client):
        with client.session_transaction() as sess:
            raw = sess.get("csrf_token")
            if not raw:
                raw = hashlib.sha1(os.urandom(64)).hexdigest()
                sess["csrf_token"] = raw
        serializer = URLSafeTimedSerializer(self.app.secret_key, salt="wtf-csrf-token")
        return serializer.dumps(raw)

    def _value(self, table, row_id, column):
        if column not in _COLUMNS[table]:
            raise AssertionError(column)
        sql = "SELECT `%s` FROM `%s` WHERE id = :id" % (column, table)
        with engine.connect() as conn:
            return conn.execute(text(sql), {"id": row_id}).scalar()

    def _restore(self):
        assignments = (
            ("user", self.victim_id, "email", VICTIM_EMAIL),
            ("user", self.victim_id, "organization_id", self.lab_id),
            ("user", self.victim_id, "current_user_role_id", self.victim_link_id),
            ("user", self.victim_id, "first_name", "Pat"),
            ("user", self.outsider_id, "first_name", "Pat"),
            ("user_role", self.victim_link_id, "role_id", self.oligo_role_id),
            ("oligo", self.oligo_id, "status", "requested"),
            ("oligo", self.oligo_id, "sequence", "ACGT"),
            ("oligo", self.inactive_oligo_id, "status", "requested"),
            ("oligo", self.foreign_oligo_id, "status", "requested"),
            ("sample", self.sample_id, "barcode", "S-1"),
            ("service_order", self.order_id, "po_number", "PO-1"),
            ("line_item", self.line_id, "memo", "bill-1"),
        )
        with self.app.app_context():
            victim_hash = hash_password(VICTIM_PASSWORD)
        with engine.begin() as conn:
            for table, row_id, column, value in assignments:
                conn.execute(
                    text(
                        "UPDATE `%s` SET `%s` = :value WHERE id = :id"
                        % (table, column)
                    ),
                    {"value": value, "id": row_id},
                )
            for row_id in (self.victim_id, self.everyone_id):
                conn.execute(
                    text("UPDATE `user` SET `password` = :value WHERE id = :id"),
                    {"value": victim_hash, "id": row_id},
                )


if __name__ == "__main__":
    unittest.main()
