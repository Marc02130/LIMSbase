"""Signed-in route grants must follow the database, not the session copy.

A signed-in request is allowed when the route name is in the list copied
into the session. That list is loaded again only when the requested name
is absent, so a grant removed afterwards stays allowed. These tests fail
while that copy is treated as authorization. They pass when each request
uses the role's current grants.

Run:
    python -m unittest tests.test_sec_route_cache
"""
import datetime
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
os.environ.setdefault("FILE_FOLDER", "/tmp/iggybase-sec9-files")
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

EMAIL = "reader@example.com"
PASSWORD = "route-secret"
INTEGER_TYPE_ID = 3
STRING_TYPE_ID = 2
BOOLEAN_TYPE_ID = 4
DATE_TYPE_ID = 5
NUMERIC_TYPE_ID = 8
VISIBLE_ITEM = 42
INVOICE_URL = "/lab/billing/invoice/2026/11/"
OUTSIDER_GROUP = "outsider-billing-group"
LINE_ITEM_NAME = "outsider-line"


def _add(model, **kwargs):
    row = model()
    for key, value in kwargs.items():
        setattr(row, key, value)
    db_session.add(row)
    return row


def _field(table, display_name, data_type_id, organization_id, length=None):
    return _add(
        models.Field,
        name=table.name + "-" + display_name,
        active=True,
        organization_id=organization_id,
        display_name=display_name,
        table_object_id=table.id,
        data_type_id=data_type_id,
        primary_key=False,
        unique=False,
        default="",
        length=length,
    )


def _seed_before_models():
    """Admin rows and dynamic tables the model import builds from."""
    if "iggybase.models" in sys.modules:
        raise AssertionError("iggybase.models was imported before the tables existed")
    Base.metadata.create_all(bind=engine)

    root = _add(models.Organization, name="facility-root", active=True)
    everyone = _add(models.Organization, name="Everyone", active=True)
    outsider = _add(models.Organization, name=OUTSIDER_GROUP, active=True)
    db_session.flush()
    root.organization_id = root.id
    everyone.organization_id = root.id
    everyone.parent_id = root.id
    outsider.organization_id = outsider.id
    outsider.parent_id = outsider.id
    _add(
        models.Organization,
        name="visible-lab",
        active=True,
        organization_id=everyone.id,
        parent_id=root.id,
    )
    db_session.flush()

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
    _add(
        models.DataType,
        id=DATE_TYPE_ID,
        name="Date",
        active=True,
        organization_id=root.id,
        db_data_type="date",
    )
    _add(
        models.DataType,
        id=NUMERIC_TYPE_ID,
        name="Numeric",
        active=True,
        organization_id=root.id,
        db_data_type="decimal",
    )
    db_session.flush()

    def table(name):
        row = _add(
            models.TableObject,
            name=name,
            active=True,
            organization_id=root.id,
            admin_table=False,
        )
        db_session.flush()
        return row

    specs = {
        "price_list": (
            ("price_item_id", INTEGER_TYPE_ID, None),
            ("organization_type_id", INTEGER_TYPE_ID, None),
            ("amount", NUMERIC_TYPE_ID, None),
        ),
        "line_item": (
            ("price_per_unit", NUMERIC_TYPE_ID, None),
            ("quantity", INTEGER_TYPE_ID, None),
            ("order_id", INTEGER_TYPE_ID, None),
            ("invoice_id", INTEGER_TYPE_ID, None),
            ("price_item_id", INTEGER_TYPE_ID, None),
        ),
        "price_item": (("service_type_id", INTEGER_TYPE_ID, None),),
        "service_type": (("invoice_prefix", STRING_TYPE_ID, 20),),
        "order": (
            ("billable", BOOLEAN_TYPE_ID, None),
            ("submitter_id", INTEGER_TYPE_ID, None),
        ),
        "order_charge_method": (
            ("order_id", INTEGER_TYPE_ID, None),
            ("charge_method_id", INTEGER_TYPE_ID, None),
            ("percent", NUMERIC_TYPE_ID, None),
        ),
        "charge_method": (
            ("charge_method_type_id", INTEGER_TYPE_ID, None),
            ("code", STRING_TYPE_ID, 50),
            ("remaining_value", NUMERIC_TYPE_ID, None),
        ),
        "charge_method_type": (("note", STRING_TYPE_ID, 20),),
        "invoice": (
            ("invoice_organization_id", INTEGER_TYPE_ID, None),
            ("amount", INTEGER_TYPE_ID, None),
            ("order_id", INTEGER_TYPE_ID, None),
            ("invoice_month", DATE_TYPE_ID, None),
            ("service_type_id", INTEGER_TYPE_ID, None),
            ("invoice_number", INTEGER_TYPE_ID, None),
            ("pdf", STRING_TYPE_ID, 255),
        ),
    }
    for name, columns in specs.items():
        created = table(name)
        for display_name, data_type_id, length in columns:
            _field(created, display_name, data_type_id, root.id, length)
    db_session.commit()
    db_session.remove()


def _seed_world(app):
    with app.app_context():
        root = db_session.query(models.Organization).filter_by(name="facility-root").one()
        everyone = db_session.query(models.Organization).filter_by(name="Everyone").one()
        outsider = db_session.query(models.Organization).filter_by(name=OUTSIDER_GROUP).one()

        org_type = _add(
            models.OrganizationType,
            name="lab-type",
            active=True,
            organization_id=root.id,
        )
        db_session.flush()
        root.organization_type_id = org_type.id
        outsider.organization_type_id = org_type.id

        level = _add(
            models.Level, name="user", active=True, order=1, organization_id=root.id
        )
        facility = _add(
            models.Facility,
            name="lab",
            active=True,
            organization_id=root.id,
            root_organization_id=root.id,
            banner_title="Lab",
            table_suffix="lab",
        )
        db_session.flush()
        user_role = _add(
            models.Role,
            name="lab-user",
            active=True,
            organization_id=root.id,
            facility_id=facility.id,
            level_id=level.id,
        )
        viewer_role = _add(
            models.Role,
            name="lab-viewer",
            active=True,
            organization_id=root.id,
            facility_id=facility.id,
            level_id=level.id,
        )
        # Nobody holds this role. Moving a grant here removes it from the user.
        orphan_role = _add(
            models.Role,
            name="unused-role",
            active=True,
            organization_id=root.id,
            facility_id=facility.id,
            level_id=level.id,
        )
        db_session.flush()
        user = _add(
            models.User,
            name="reader",
            email=EMAIL,
            password=hash_password(PASSWORD),
            fs_uniquifier=uuid.uuid4().hex,
            active=True,
            verified=True,
            organization_id=root.id,
        )
        db_session.flush()
        user_link = _add(
            models.UserRole,
            name="reader-lab-user",
            active=True,
            organization_id=root.id,
            user_id=user.id,
            role_id=user_role.id,
        )
        viewer_link = _add(
            models.UserRole,
            name="reader-lab-viewer",
            active=True,
            organization_id=root.id,
            user_id=user.id,
            role_id=viewer_role.id,
        )
        db_session.flush()
        user.current_user_role_id = user_link.id
        _add(
            models.UserOrganization,
            name="reader-root",
            active=True,
            organization_id=root.id,
            user_id=user.id,
            user_organization_id=root.id,
            default_organization=True,
        )

        modules = {row.name: row for row in db_session.query(models.Module).all()}
        for module_name in ("core", "billing"):
            _add(
                models.ModuleFacility,
                name="lab-" + module_name,
                active=True,
                organization_id=root.id,
                facility_id=facility.id,
                module_id=modules[module_name].id,
            )

        routes = {}
        for module_name, path in (
            ("core", "get_row"),
            ("core", "change_role"),
            ("billing", "get_price"),
            ("billing", "invoice"),
        ):
            route = _add(
                models.Route,
                name=module_name + "-" + path,
                active=True,
                organization_id=root.id,
                module_id=modules[module_name].id,
                url_path=path,
            )
            db_session.flush()
            routes[path] = route

        def grant(role, path, label):
            _add(
                models.RouteRole,
                name="role-" + path + "-" + label,
                active=True,
                organization_id=root.id,
                role_id=role.id,
                route_id=routes[path].id,
            )

        for path in ("get_row", "change_role", "get_price", "invoice"):
            grant(user_role, path, "user")
        # The role switch refreshes the session list for the destination role.
        grant(viewer_role, "change_role", "viewer")
        grant(viewer_role, "get_row", "viewer")

        organization_table = _add(
            models.TableObject,
            name="organization",
            active=True,
            organization_id=root.id,
            admin_table=True,
        )
        price_list = db_session.query(models.TableObject).filter_by(name="price_list").one()
        db_session.flush()
        for role in (user_role, viewer_role):
            for table in (organization_table, price_list):
                _add(
                    models.TableObjectRole,
                    name="tor-%s-%s" % (role.name, table.name),
                    active=True,
                    organization_id=root.id,
                    role_id=role.id,
                    table_object_id=table.id,
                )
        org_name = _add(
            models.Field,
            name="organization-name",
            active=True,
            organization_id=root.id,
            display_name="name",
            table_object_id=organization_table.id,
            data_type_id=INTEGER_TYPE_ID,
            primary_key=False,
            unique=False,
            default="",
        )
        amount = db_session.query(models.Field).filter_by(
            table_object_id=price_list.id, display_name="amount"
        ).one()
        db_session.flush()
        for role in (user_role, viewer_role):
            for field in (org_name, amount):
                _add(
                    models.FieldRole,
                    name="fr-%s-%s" % (role.name, field.name),
                    active=True,
                    organization_id=root.id,
                    role_id=role.id,
                    field_id=field.id,
                    display_name=field.display_name,
                    visible=True,
                    search_field=False,
                    required=False,
                    order=1,
                )

        for page_name, template in (
            ("not_authorized", "errors/page_not_found.html"),
            ("forbidden", "errors/forbidden_page.html"),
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

        import iggybase.models as dynamic

        db_session.add(dynamic.PriceList(
            name="visible-price",
            active=True,
            organization_id=everyone.id,
            price_item_id=VISIBLE_ITEM,
            organization_type_id=org_type.id,
            amount=10,
        ))
        service_type = dynamic.ServiceType(
            name="core-service",
            active=True,
            organization_id=outsider.id,
            invoice_prefix="svc",
        )
        price_item = dynamic.PriceItem(
            name="outsider-price-item",
            active=True,
            organization_id=outsider.id,
        )
        charge_type = dynamic.ChargeMethodType(
            name="code",
            active=True,
            organization_id=outsider.id,
        )
        db_session.add(service_type)
        db_session.add(price_item)
        db_session.add(charge_type)
        db_session.flush()
        price_item.service_type_id = service_type.id
        charge_method = dynamic.ChargeMethod(
            name="outsider-code",
            active=True,
            organization_id=outsider.id,
            charge_method_type_id=charge_type.id,
            code="325-00001",
            remaining_value=0,
        )
        order = dynamic.Order(
            name="outsider-order",
            active=True,
            organization_id=outsider.id,
            billable=True,
            submitter_id=user.id,
        )
        db_session.add(charge_method)
        db_session.add(order)
        db_session.flush()
        db_session.add(dynamic.OrderChargeMethod(
            name="outsider-order-code",
            active=True,
            organization_id=outsider.id,
            order_id=order.id,
            charge_method_id=charge_method.id,
            percent=100,
        ))
        db_session.add(dynamic.LineItem(
            name=LINE_ITEM_NAME,
            active=True,
            organization_id=outsider.id,
            date_created=datetime.datetime(2026, 11, 15, 12, 0, 0),
            price_per_unit=25,
            quantity=2,
            order_id=order.id,
            price_item_id=price_item.id,
        ))
        db_session.commit()
        return {
            "user_role_id": user_role.id,
            "viewer_role_id": viewer_role.id,
            "orphan_role_id": orphan_role.id,
            "user_link_id": user_link.id,
            "viewer_link_id": viewer_link.id,
            "user_id": user.id,
        }


class CachedRouteGrantTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _seed_before_models()
        cls.app = create_app()
        cls.app.testing = True
        cls.app.config["PROPAGATE_EXCEPTIONS"] = True
        cls.app.config["WTF_CSRF_ENABLED"] = False
        ids = _seed_world(cls.app)
        cls.user_role_id = ids["user_role_id"]
        cls.viewer_role_id = ids["viewer_role_id"]
        cls.orphan_role_id = ids["orphan_role_id"]
        cls.user_link_id = ids["user_link_id"]
        cls.viewer_link_id = ids["viewer_link_id"]
        cls.user_id = ids["user_id"]

    @classmethod
    def tearDownClass(cls):
        db_session.remove()

    def test_deactivated_route_is_not_read_from_the_session_copy(self):
        client = self.app.test_client()
        self._login(client)
        granted = self._get_row(client)
        self.assertEqual(200, granted.status_code, granted.get_data(as_text=True)[:1500])
        self.assertEqual({"name": "visible-lab"}, json.loads(granted.get_data(as_text=True)))
        with client.session_transaction() as sess:
            self.assertIn("core.get_row", sess["routes"])
            self.assertIn("billing.get_price", sess["routes"])

        self._set_active("role-get_row-user", False)
        try:
            denied = self._get_row(client)
            body = denied.get_data(as_text=True)
            self.assertEqual(404, denied.status_code, body[:1500])
            self.assertNotIn("visible-lab", body)
            # A grant that is still in the database stays allowed.
            kept = self._get_price(client)
            kept_body = kept.get_data(as_text=True)
            self.assertEqual(200, kept.status_code, kept_body[:1500])
            self.assertEqual({"amount": "10.00"}, json.loads(kept_body))
        finally:
            self._set_active("role-get_row-user", True)

    def test_deactivated_route_does_not_apply_the_role_change(self):
        client = self.app.test_client()
        self._login(client)
        primed = self._get_row(client)
        self.assertEqual(200, primed.status_code, primed.get_data(as_text=True)[:1500])
        switched = self._change_role(client, self.viewer_role_id)
        self.assertEqual(200, switched.status_code, switched.get_data(as_text=True)[:1500])
        self.assertEqual(self.viewer_link_id, self._current_link_id())
        with client.session_transaction() as sess:
            # The switch reloads routes for the destination role, grant intact.
            self.assertIn("core.change_role", sess["routes"])

        self._set_active("role-change_role-viewer", False)
        try:
            denied = self._change_role(client, self.user_role_id)
            body = denied.get_data(as_text=True)
            self.assertEqual(self.viewer_link_id, self._current_link_id())
            self.assertEqual(404, denied.status_code, body[:1500])
            self.assertNotIn('"success": "lab"', body)
        finally:
            self._set_active("role-change_role-viewer", True)
            self._set_current_link(self.user_link_id)

    def test_deleted_and_reassigned_grants_are_not_served_from_the_session_copy(self):
        client = self.app.test_client()
        self._login(client)
        row = self._get_row(client)
        price = self._get_price(client)
        self.assertEqual({"name": "visible-lab"}, json.loads(row.get_data(as_text=True)))
        self.assertEqual({"amount": "10.00"}, json.loads(price.get_data(as_text=True)))
        with client.session_transaction() as sess:
            self.assertIn("core.get_row", sess["routes"])
            self.assertIn("billing.get_price", sess["routes"])
            self.assertIn("core.change_role", sess["routes"])

        price_grant = self._grant_values("role-get_price-user")
        self._delete_grant("role-get_price-user")
        self._set_grant_role("role-get_row-user", self.orphan_role_id)
        try:
            denied_row = self._get_row(client)
            denied_price = self._get_price(client)
            row_body = denied_row.get_data(as_text=True)
            price_body = denied_price.get_data(as_text=True)
            self.assertEqual(404, denied_row.status_code, row_body[:1500])
            self.assertNotIn("visible-lab", row_body)
            self.assertEqual(404, denied_price.status_code, price_body[:1500])
            self.assertNotIn("10.00", price_body)
            self.assertNotIn("visible-price", price_body)
            # The role change was not removed. It still runs, and only it does.
            kept = self._change_role(client, self.viewer_role_id)
            self.assertEqual(200, kept.status_code, kept.get_data(as_text=True)[:1500])
            self.assertEqual(self.viewer_link_id, self._current_link_id())
        finally:
            self._set_current_link(self.user_link_id)
            self._set_grant_role("role-get_row-user", self.user_role_id)
            self._restore_grant(price_grant)

    def test_removed_billing_route_does_not_read_or_write_another_group(self):
        client = self.app.test_client()
        self._login(client)
        primed = self._get_row(client)
        self.assertEqual(200, primed.status_code, primed.get_data(as_text=True)[:1500])
        with client.session_transaction() as sess:
            self.assertIn("billing.invoice", sess["routes"])
        before = self._invoice_ids()
        self.assertIsNone(self._line_invoice_id())

        self._set_active("role-invoice-user", False)
        try:
            denied, exc = self._open_invoice(client)
            self.assertEqual(before, self._invoice_ids())
            self.assertIsNone(self._line_invoice_id())
            self.assertIsNone(exc, exc)
            body = denied.get_data(as_text=True)
            self.assertEqual(404, denied.status_code, body[:1500])
            self.assertNotIn(OUTSIDER_GROUP, body)
            self.assertNotIn(LINE_ITEM_NAME, body)
            # The screen that was not removed still returns its own row.
            kept = self._get_row(client)
            self.assertEqual(200, kept.status_code, kept.get_data(as_text=True)[:1500])
            self.assertEqual({"name": "visible-lab"}, json.loads(kept.get_data(as_text=True)))
        finally:
            self._set_active("role-invoice-user", True)

    def _login(self, client):
        login = client.post(
            "/login",
            data={"email": EMAIL, "password": PASSWORD, "submit": "Login"},
        )
        self.assertIn(login.status_code, (302, 303), login.get_data(as_text=True)[:1500])

    def _get_row(self, client):
        return client.post(
            "/lab/core/get_row/organization/ajax",
            json={"criteria": {"name": "visible-lab"}, "fields": ["name"]},
        )

    def _get_price(self, client):
        return client.post(
            "/lab/billing/get_price/ajax",
            json={"criteria": {"price_item_id": VISIBLE_ITEM}, "fields": ["amount"]},
        )

    def _change_role(self, client, role_id):
        return client.post(
            "/lab/core/change_role",
            json={"role_id": role_id},
        )

    def _open_invoice(self, client):
        try:
            return client.get(INVOICE_URL), None
        except Exception as exc:
            return None, exc

    def _set_active(self, name, active):
        with self.app.app_context():
            link = db_session.query(models.RouteRole).filter_by(name=name).one()
            link.active = active
            db_session.commit()
            db_session.remove()

    def _set_grant_role(self, name, role_id):
        with self.app.app_context():
            link = db_session.query(models.RouteRole).filter_by(name=name).one()
            link.role_id = role_id
            db_session.commit()
            db_session.remove()

    def _grant_values(self, name):
        with self.app.app_context():
            link = db_session.query(models.RouteRole).filter_by(name=name).one()
            values = {
                "name": link.name,
                "active": link.active,
                "organization_id": link.organization_id,
                "role_id": link.role_id,
                "route_id": link.route_id,
            }
            db_session.remove()
            return values

    def _delete_grant(self, name):
        with self.app.app_context():
            link = db_session.query(models.RouteRole).filter_by(name=name).one()
            db_session.delete(link)
            db_session.commit()
            db_session.remove()

    def _restore_grant(self, values):
        with self.app.app_context():
            found = db_session.query(models.RouteRole).filter_by(name=values["name"]).first()
            if found is None:
                db_session.add(models.RouteRole(**values))
                db_session.commit()
            db_session.remove()

    def _current_link_id(self):
        with self.app.app_context():
            user = db_session.query(models.User).filter_by(id=self.user_id).one()
            link_id = user.current_user_role_id
            db_session.remove()
            return link_id

    def _set_current_link(self, link_id):
        with self.app.app_context():
            user = db_session.query(models.User).filter_by(id=self.user_id).one()
            user.current_user_role_id = link_id
            db_session.commit()
            db_session.remove()

    def _invoice_ids(self):
        with self.app.app_context():
            import iggybase.models as dynamic
            ids = [row.id for row in db_session.query(dynamic.Invoice).all()]
            db_session.remove()
            return ids

    def _line_invoice_id(self):
        with self.app.app_context():
            import iggybase.models as dynamic
            row = db_session.query(dynamic.LineItem).filter_by(name=LINE_ITEM_NAME).one()
            invoice_id = row.invoice_id
            db_session.remove()
            return invoice_id


if __name__ == "__main__":
    unittest.main()
