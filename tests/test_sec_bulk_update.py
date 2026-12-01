"""Bulk row update must not write arbitrary columns, and a role id must be the caller's.

The signed-in caller is a lab user whose role includes the bulk update route
action summaries already post to. The tests drive that route and the next
request's role load. They fail while the endpoint applies every JSON column
to an in-organization row, and while the session role is whatever membership
id is stored on the user.

The route's id parser resets each table's id list on every pair because the
`tables` dict is never filled, so a multi-select writes only the last id.
These tests send one id per table, which is the request for one selected row.
They do not require every posted id to be kept.

update_obj_rows in billing and the workflow step updates call update_rows
with column names fixed in those modules. They are not this bug and are not
covered here.

Uses iggybase_sec9 so the other security schemas stay untouched.
"""
import os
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

from iggybase.admin import models
from iggybase.database import Base, db_session, engine, init_db
from iggybase.web_files.constants import READ_ONLY, READ_WRITE

# Login value and the value the attack tries to store. Both are placeholders.
LAB_PASSWORD = "placeholder"
ADMIN_PASSWORD = "placeholder"
ADMIN_ONLY_MARKER = "admin-only-row"
ORIGINAL_PRICE = 100
ATTACK_PRICE = 999
ORIGINAL_STATUS = 1
ATTACK_STATUS = 4
ORIGINAL_NOTES = "original-note"
ACCEPTED_NOTES = "accepted-note"
ORIGINAL_DESCRIPTION = "original-description"
REWRITTEN_DESCRIPTION = "rewritten-description"


def _add(model, **kwargs):
    row = model()
    for key, value in kwargs.items():
        setattr(row, key, value)
    db_session.add(row)
    return row


def _seed_order_line_table():
    """Register order_line before iggybase.models is imported.

    The dynamic mapper reads table_object at import and does not run again.
    price and status are ordinary columns so a bulk update can store them.
    """
    init_db_tables = Base.metadata.create_all
    init_db_tables(bind=engine)
    root = _add(models.Organization, name="facility-root", active=True)
    db_session.flush()
    root.organization_id = root.id
    # DataType.name is the SQLAlchemy class the table factory looks up.
    integer = models.DataType(
        name="Integer",
        description="Integer",
        active=True,
        organization_id=root.id,
        db_data_type="integer",
    )
    integer.id = 1
    text = models.DataType(
        name="String",
        description="String",
        active=True,
        organization_id=root.id,
        db_data_type="varchar",
    )
    text.id = 2
    db_session.add(integer)
    db_session.add(text)
    db_session.flush()
    # The factory's SQL uses admin_table == 0. `is None` in that filter is
    # not a SQL NULL check.
    order_line = _add(
        models.TableObject,
        name="order_line",
        description="order line",
        active=True,
        organization_id=root.id,
        admin_table=False,
        display_name="Order line",
    )
    db_session.flush()
    for display_name, data_type_id, order in (
        ("notes", text.id, 1),
        ("price", integer.id, 2),
        ("status", integer.id, 3),
    ):
        _add(
            models.Field,
            name="order_line-" + display_name,
            description=display_name,
            active=True,
            organization_id=root.id,
            display_name=display_name,
            table_object_id=order_line.id,
            data_type_id=data_type_id,
            primary_key=False,
            unique=False,
            length=255,
            default="",
            order=order,
        )
    _add(models.Module, name="core", blueprint=True, active=True)
    db_session.commit()
    return root.id


_ROOT_ORG_ID = _seed_order_line_table()

from flask_security.utils import hash_password
from iggybase import create_app
from iggybase import models as data_models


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
        first_name="Original",
    )


def _seed_world(app):
    with app.app_context():
        root = db_session.get(models.Organization, _ROOT_ORG_ID)
        everyone = _add(models.Organization, name="Everyone", active=True)
        db_session.flush()
        everyone.organization_id = root.id
        visible = _add(
            models.Organization,
            name="visible-lab",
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
            models.Level,
            name="admin",
            description=ADMIN_ONLY_MARKER,
            active=True,
            order=1,
            organization_id=visible.id,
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
        lab = _user("lab-user", "lab@example.com", LAB_PASSWORD, visible.id)
        admin = _user("admin-user", "admin@example.com", ADMIN_PASSWORD, visible.id)
        colleague = _user(
            "colleague", "colleague@example.com", LAB_PASSWORD, visible.id
        )
        outsider = _user(
            "outsider", "outsider@example.com", LAB_PASSWORD, hidden.id
        )
        db_session.flush()
        lab_link = _add(
            models.UserRole,
            name="lab-user-link",
            active=True,
            organization_id=root.id,
            user_id=lab.id,
            role_id=user_role.id,
        )
        admin_link = _add(
            models.UserRole,
            name="admin-user-link",
            active=True,
            organization_id=root.id,
            user_id=admin.id,
            role_id=admin_role.id,
        )
        _add(
            models.UserRole,
            name="colleague-link",
            active=True,
            organization_id=root.id,
            user_id=colleague.id,
            role_id=user_role.id,
        )
        db_session.flush()
        lab.current_user_role_id = lab_link.id
        admin.current_user_role_id = admin_link.id
        for person, org in (
            (lab, visible),
            (admin, visible),
            (colleague, visible),
            (outsider, hidden),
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

        read_only = models.Permission(
            name="read_only",
            description="read only",
            active=True,
            organization_id=root.id,
        )
        read_only.id = READ_ONLY
        read_write = models.Permission(
            name="read_write",
            description="read write",
            active=True,
            organization_id=root.id,
        )
        read_write.id = READ_WRITE
        db_session.add(read_only)
        db_session.add(read_write)
        db_session.flush()

        order_line = (
            db_session.query(models.TableObject).filter_by(name="order_line").one()
        )
        # get_role_row resolves the metadata tables through get_table. Without
        # these rows the bulk update aborts before it writes anything.
        for meta_name in ("table_object", "table_object_role"):
            _add(
                models.TableObject,
                name=meta_name,
                description=meta_name,
                active=True,
                organization_id=root.id,
                admin_table=True,
                display_name=meta_name,
            )
        user_table = _add(
            models.TableObject,
            name="user",
            description="user",
            active=True,
            organization_id=root.id,
            admin_table=True,
            display_name="User",
        )
        level_table = _add(
            models.TableObject,
            name="level",
            description="level",
            active=True,
            organization_id=root.id,
            admin_table=True,
            display_name="Level",
        )
        db_session.flush()
        _add(
            models.TableObjectRole,
            name="lab-order-line",
            active=True,
            organization_id=root.id,
            role_id=user_role.id,
            table_object_id=order_line.id,
        )
        _add(
            models.TableObjectRole,
            name="admin-order-line",
            active=True,
            organization_id=root.id,
            role_id=admin_role.id,
            table_object_id=order_line.id,
        )
        _add(
            models.TableObjectRole,
            name="lab-user-table",
            active=True,
            organization_id=root.id,
            role_id=user_role.id,
            table_object_id=user_table.id,
        )
        _add(
            models.TableObjectRole,
            name="admin-level-table",
            active=True,
            organization_id=root.id,
            role_id=admin_role.id,
            table_object_id=level_table.id,
        )

        order_fields = (
            db_session.query(models.Field)
            .filter_by(table_object_id=order_line.id)
            .all()
        )
        for field in order_fields:
            writable = field.display_name == "notes"
            _add(
                models.FieldRole,
                name="lab-" + field.name,
                active=True,
                organization_id=root.id,
                role_id=user_role.id,
                field_id=field.id,
                display_name=field.display_name,
                visible=True,
                permission_id=READ_WRITE if writable else READ_ONLY,
            )

        def user_field(display_name, order, writable, visible):
            field = _add(
                models.Field,
                name="user-" + display_name,
                description=display_name,
                active=True,
                organization_id=root.id,
                display_name=display_name,
                table_object_id=user_table.id,
                data_type_id=2,
                primary_key=False,
                unique=False,
                length=255,
                default="",
                order=order,
            )
            db_session.flush()
            _add(
                models.FieldRole,
                name="lab-user-" + display_name,
                active=True,
                organization_id=root.id,
                role_id=user_role.id,
                field_id=field.id,
                display_name=display_name,
                visible=visible,
                permission_id=READ_WRITE if writable else READ_ONLY,
            )

        # first_name is a normal editable column. The credential and role
        # columns are granted read-write on purpose: the endpoint still has
        # to reject them.
        user_field("first_name", 1, True, True)
        user_field("current_user_role_id", 2, True, False)
        user_field("password", 3, True, False)
        user_field("active", 4, True, False)
        user_field("verified", 5, True, False)

        in_org = data_models.OrderLine(
            name="in-org-line",
            description=ORIGINAL_DESCRIPTION,
            active=True,
            organization_id=visible.id,
            notes=ORIGINAL_NOTES,
            price=ORIGINAL_PRICE,
            status=ORIGINAL_STATUS,
        )
        out_org = data_models.OrderLine(
            name="out-org-line",
            description=ORIGINAL_DESCRIPTION,
            active=True,
            organization_id=hidden.id,
            notes=ORIGINAL_NOTES,
            price=ORIGINAL_PRICE,
            status=ORIGINAL_STATUS,
        )
        db_session.add(in_org)
        db_session.add(out_org)

        module = db_session.query(models.Module).filter_by(name="core").one()
        _add(
            models.ModuleFacility,
            name="lab-core",
            active=True,
            organization_id=root.id,
            facility_id=facility.id,
            module_id=module.id,
        )
        routes = {
            "update_table_rows": (user_role, admin_role),
            "get_row": (user_role, admin_role),
            "change_user": (admin_role,),
            "cache": (admin_role,),
        }
        for url_path, roles in routes.items():
            route = _add(
                models.Route,
                name="core-" + url_path,
                active=True,
                organization_id=root.id,
                module_id=module.id,
                url_path=url_path,
            )
            db_session.flush()
            for role in roles:
                _add(
                    models.RouteRole,
                    name=role.name + "-" + url_path,
                    active=True,
                    organization_id=root.id,
                    role_id=role.id,
                    route_id=route.id,
                )
        db_session.commit()
        lab_password = (
            db_session.query(models.User.password).filter_by(id=lab.id).scalar()
        )
        return {
            "lab_id": lab.id,
            "admin_id": admin.id,
            "colleague_id": colleague.id,
            "outsider_id": outsider.id,
            "lab_link_id": lab_link.id,
            "admin_link_id": admin_link.id,
            "in_org_id": in_org.id,
            "out_org_id": out_org.id,
            "visible_id": visible.id,
            "hidden_id": hidden.id,
            "lab_password": lab_password,
        }


class BulkUpdatePrivilegeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_app()
        cls.app.testing = True
        cls.app.config["PROPAGATE_EXCEPTIONS"] = False
        cls.app.config["WTF_CSRF_ENABLED"] = False
        ids = _seed_world(cls.app)
        cls.ids = ids
        cls.lab_password = ids["lab_password"]

    @classmethod
    def tearDownClass(cls):
        db_session.remove()

    def setUp(self):
        self._reset()

    def test_allowed_column_on_an_in_organization_row_is_written(self):
        client = self._signed_in()
        response = self._update(
            client,
            "order_line",
            {"order_line": {"notes": ACCEPTED_NOTES}},
            ["order_line-%s" % self.ids["in_org_id"]],
        )
        self.assertEqual(200, response.status_code, response.get_data(as_text=True)[:800])
        self.assertEqual(ACCEPTED_NOTES, self._line(self.ids["in_org_id"]).notes)
        self.assertEqual(ORIGINAL_NOTES, self._line(self.ids["out_org_id"]).notes)

    def test_one_request_keeps_unpermitted_columns_and_other_tables(self):
        # notes is read-write on the URL table. price and status are read-only,
        # description has no field grant, and the user columns are a different
        # table named only in the body. One request, so a check that then
        # writes the original object still fails.
        client = self._signed_in()
        self._update(
            client,
            "order_line",
            {
                "order_line": {
                    "notes": ACCEPTED_NOTES,
                    "price": ATTACK_PRICE,
                    "status": ATTACK_STATUS,
                    "description": REWRITTEN_DESCRIPTION,
                },
                "user": {
                    "current_user_role_id": self.ids["admin_link_id"],
                    "password": "placeholder",
                    "active": False,
                    "verified": False,
                    "name": "taken-over",
                },
            },
            [
                "order_line-%s|user-%s" % (self.ids["in_org_id"], self.ids["lab_id"]),
            ],
        )
        self._update(
            client,
            "order_line",
            {"user": {"name": "taken-over"}},
            ["user-%s" % self.ids["colleague_id"]],
        )
        line = self._line(self.ids["in_org_id"])
        lab = self._person(self.ids["lab_id"])
        colleague = self._person(self.ids["colleague_id"])
        self.assertEqual(ACCEPTED_NOTES, line.notes)
        self.assertEqual(ORIGINAL_PRICE, line.price)
        self.assertEqual(ORIGINAL_STATUS, line.status)
        self.assertEqual(ORIGINAL_DESCRIPTION, line.description)
        self.assertEqual(self.ids["lab_link_id"], lab.current_user_role_id)
        self.assertTrue(lab.active)
        self.assertTrue(lab.verified)
        self.assertTrue(lab.password == self.lab_password)
        self.assertEqual("lab-user", lab.name)
        self.assertEqual("colleague", colleague.name)

    def test_rows_outside_the_callers_organizations_stay(self):
        client = self._signed_in()
        self._update(
            client,
            "order_line",
            {"order_line": {"notes": ACCEPTED_NOTES, "price": ATTACK_PRICE}},
            ["order_line-%s" % self.ids["out_org_id"]],
        )
        line = self._line(self.ids["out_org_id"])
        self.assertEqual(ORIGINAL_NOTES, line.notes)
        self.assertEqual(ORIGINAL_PRICE, line.price)
        outsider = self._person(self.ids["outsider_id"])
        self._update(
            client,
            "order_line",
            {"user": {"name": "taken-over", "active": False}},
            ["user-%s" % self.ids["outsider_id"]],
        )
        outsider = self._person(self.ids["outsider_id"])
        self.assertEqual("outsider", outsider.name)
        self.assertTrue(outsider.active)

    def test_user_screen_rejects_role_password_verified_and_active(self):
        # The caller is allowed to edit first_name, and is also granted
        # read-write on the role, password, verified, and active columns.
        # Those four still have to be left as they were.
        client = self._signed_in()
        response = self._update(
            client,
            "user",
            {
                "user": {
                    "first_name": "Edited",
                    "current_user_role_id": self.ids["admin_link_id"],
                    "password": "placeholder",
                    "active": False,
                    "verified": False,
                }
            },
            ["user-%s" % self.ids["lab_id"]],
        )
        self._update(
            client,
            "user",
            {
                "user": {
                    "first_name": "Edited",
                    "current_user_role_id": self.ids["admin_link_id"],
                    "password": "placeholder",
                    "active": False,
                    "verified": False,
                }
            },
            ["user-%s" % self.ids["colleague_id"]],
        )
        lab = self._person(self.ids["lab_id"])
        colleague = self._person(self.ids["colleague_id"])
        self.assertEqual("Edited", lab.first_name, response.status_code)
        self.assertEqual("Edited", colleague.first_name)
        for person in (lab, colleague):
            self.assertNotEqual(self.ids["admin_link_id"], person.current_user_role_id)
            self.assertTrue(person.active)
            self.assertTrue(person.verified)
            self.assertTrue(person.password == self.lab_password)

    def test_attack_does_not_make_the_next_request_use_the_other_role(self):
        client = self._signed_in()
        self._update(
            client,
            "order_line",
            {"user": {"current_user_role_id": self.ids["admin_link_id"]}},
            ["user-%s" % self.ids["lab_id"]],
        )
        self.assertEqual(
            self.ids["lab_link_id"], self._person(self.ids["lab_id"]).current_user_role_id
        )
        denied = self._get_row(client, "level", {"name": "admin"})
        self.assertNotIn(ADMIN_ONLY_MARKER, denied.get_data(as_text=True))
        self.assertNotEqual(200, denied.status_code)

    def test_stored_role_id_must_belong_to_the_signed_in_user(self):
        # The column is changed in the database, not through the endpoint, so
        # a fix that only blocks the write still has to load the caller's own
        # membership. The session routes are filled first, which is the state
        # after sign-in, and then again with set_routes.
        client = self._signed_in()
        self._get_row(client, "order_line", {"name": "in-org-line"})
        lab = self._person(self.ids["lab_id"])
        lab.current_user_role_id = self.ids["admin_link_id"]
        db_session.commit()

        denied = self._get_row(client, "level", {"name": "admin"})
        body = denied.get_data(as_text=True)
        with self.subTest("level row stays hidden"):
            self.assertNotIn(ADMIN_ONLY_MARKER, body)
            self.assertNotEqual(200, denied.status_code)

        reloaded = self._get_row(
            client, "order_line", {"name": "in-org-line"}, set_routes=True
        )
        with client.session_transaction() as sess:
            routes = sess.get("routes") or {}
        with self.subTest("set_routes keeps the caller's own routes"):
            self.assertEqual(
                200, reloaded.status_code, reloaded.get_data(as_text=True)[:800]
            )
            self.assertIn("in-org-line", reloaded.get_data(as_text=True))
            self.assertIn("core.update_table_rows", routes)
            self.assertIn("core.get_row", routes)
            self.assertNotIn("core.change_user", routes)
            self.assertNotIn("core.cache", routes)

    def _signed_in(self):
        client = self.app.test_client()
        login = client.post(
            "/login",
            data={"email": "lab@example.com", "password": LAB_PASSWORD, "submit": "Login"},
        )
        self.assertIn(login.status_code, (302, 303), login.get_data(as_text=True)[:800])
        return client

    def _update(self, client, table_name, updates, ids):
        return client.post(
            "/lab/core/update_table_rows/" + table_name,
            json={"updates": updates, "ids": ids, "message_fields": []},
        )

    def _get_row(self, client, table_name, criteria, set_routes=False):
        url = "/lab/core/get_row/%s/ajax" % table_name
        if set_routes:
            url += "?set_routes=1"
        return client.post(url, json={"criteria": criteria, "fields": ["name", "description"]})

    def _line(self, row_id):
        db_session.expire_all()
        return db_session.get(data_models.OrderLine, row_id)

    def _person(self, row_id):
        db_session.expire_all()
        return db_session.get(models.User, row_id)

    def _reset(self):
        lab = db_session.get(models.User, self.ids["lab_id"])
        colleague = db_session.get(models.User, self.ids["colleague_id"])
        outsider = db_session.get(models.User, self.ids["outsider_id"])
        lab.current_user_role_id = self.ids["lab_link_id"]
        lab.active = True
        lab.verified = True
        lab.password = self.lab_password
        lab.name = "lab-user"
        lab.first_name = "Original"
        colleague.name = "colleague"
        colleague.first_name = "Original"
        colleague.active = True
        colleague.verified = True
        colleague.password = self.lab_password
        colleague.current_user_role_id = (
            db_session.query(models.UserRole.id)
            .filter_by(user_id=colleague.id)
            .scalar()
        )
        outsider.name = "outsider"
        outsider.active = True
        for row_id in (self.ids["in_org_id"], self.ids["out_org_id"]):
            line = db_session.get(data_models.OrderLine, row_id)
            line.notes = ORIGINAL_NOTES
            line.price = ORIGINAL_PRICE
            line.status = ORIGINAL_STATUS
            line.description = ORIGINAL_DESCRIPTION
            line.active = True
        db_session.commit()


if __name__ == "__main__":
    unittest.main()
