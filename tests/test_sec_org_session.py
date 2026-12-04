"""Same-session reads and updates after a group membership is taken away.

A signed-in request copies the caller's organization ids into the session.
Later requests reuse that copy unless the query string asks for set_orgs.
These tests sign in, prove the member can read and change the group's rows,
then take the membership away in the database and repeat the same requests
with no set_orgs parameter.

They fail while that session copy is still what filters and writes rows.
They pass when each request resolves organizations from current membership.

Not covered here: data-entry load and save (get_instance_data,
get_descendant_data), new-row insert_row / set_work_items, and the foreign-key
dropdown list (get_foreign_key_data), because those routes need a page-form
menu or a configured action. update_rows is only called from work-item
workflows, and workflow_steps fails while building its joins on the SQLAlchemy
version this project pins, so that write is not reached. get_line_items does
not filter on the session organization list.
"""
import json
import os
import shutil
import unittest
import uuid

os.environ.setdefault("SECRET_KEY", "test-secret")
os.environ.setdefault("SECURITY_PASSWORD_SALT", "test-salt")
os.environ.setdefault("DB_USER", "iggybase")
os.environ.setdefault("DB_PASSWORD", "change-me")
os.environ.setdefault("DB_HOST", "127.0.0.1")
os.environ.setdefault("DB_PORT", "3306")
os.environ["DATA_DB_NAME"] = "iggybase_orgcache"
os.environ.setdefault("UPLOAD_FOLDER", "/tmp/iggybase-orgcache-uploads")
os.environ["FILE_FOLDER"] = "/tmp/iggybase-orgcache-files"
os.environ.setdefault("ALLOWED_EXTENSIONS", "pdf,txt")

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
        _cur.execute("DROP DATABASE IF EXISTS iggybase_orgcache")
        _cur.execute(
            "CREATE DATABASE iggybase_orgcache CHARACTER SET utf8mb4 "
            "COLLATE utf8mb4_unicode_ci"
        )
        _cur.execute(
            "GRANT ALL PRIVILEGES ON iggybase_orgcache.* TO 'iggybase'@'%'"
        )
        _cur.execute("FLUSH PRIVILEGES")
    _conn.commit()
finally:
    _conn.close()

from flask_security.utils import hash_password
from iggybase import create_app
from iggybase.admin import models
from iggybase.database import Base, db_session, engine
from iggybase.web_files.constants import READ_WRITE

EMAIL = "member@example.com"
PASSWORD = "member-secret"
FILE_NAME = "result.txt"
OLD_FILE_BODY = "old-sample-file-body"
OUTSIDER_FILE_BODY = "outsider-sample-file-body"
STRING_TYPE_ID = 2
INTEGER_TYPE_ID = 3
KEPT_NOTE = "kept-sample-note"
OLD_NOTE = "old-sample-note"
CHILD_NOTE = "old-child-sample-note"
OUTSIDER_NOTE = "outsider-sample-note"
EVERYONE_NOTE = "everyone-sample-note"
KEPT_PO = "kept-order-po"
OLD_PO = "old-order-po"
OUTSIDER_PO = "outsider-order-po"
MEMBER_NOTE = "member-edit"
MEMBER_PO = "member-order-edit"
REVOKED_NOTE = "revoked-edit"
REVOKED_PO = "revoked-order-edit"
KEPT_AFTER_NOTE = "kept-still-editable"


def _add(model, **kwargs):
    row = model()
    for key, value in kwargs.items():
        setattr(row, key, value)
    db_session.add(row)
    return row


def _field(table_id, name, display_name, data_type_id, org_id, **extra):
    values = dict(
        name=name,
        active=True,
        organization_id=org_id,
        display_name=display_name,
        table_object_id=table_id,
        data_type_id=data_type_id,
        primary_key=False,
        unique=False,
        default="",
        length=100,
    )
    values.update(extra)
    return _add(models.Field, **values)


def _seed_before_models():
    """Rows the dynamic table factory reads while importing iggybase.models."""
    Base.metadata.create_all(bind=engine)

    root = _add(models.Organization, name="facility-root", active=True)
    db_session.flush()
    root.organization_id = root.id
    everyone = _add(
        models.Organization,
        name="Everyone",
        active=True,
        organization_id=root.id,
        parent_id=root.id,
    )
    # Closer to the facility root than the lab the user keeps, so the first
    # request selects it as the current organization. Its child is visible
    # only because membership expands downward.
    old = _add(
        models.Organization,
        name="old-lab",
        active=True,
        organization_id=root.id,
        parent_id=root.id,
    )
    db_session.flush()
    kept = _add(
        models.Organization,
        name="kept-lab",
        active=True,
        organization_id=root.id,
        parent_id=old.id,
    )
    child = _add(
        models.Organization,
        name="old-child",
        active=True,
        organization_id=root.id,
        parent_id=old.id,
    )
    outsider = _add(
        models.Organization,
        name="outsider-org",
        active=True,
        organization_id=root.id,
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
    sample = _add(
        models.TableObject,
        name="sample",
        active=True,
        organization_id=root.id,
        admin_table=False,
    )
    service_order = _add(
        models.TableObject,
        name="service_order",
        active=True,
        organization_id=root.id,
        admin_table=False,
    )
    price_list = _add(
        models.TableObject,
        name="price_list",
        active=True,
        organization_id=root.id,
        admin_table=False,
    )
    widget = _add(
        models.TableObject,
        name="widget",
        active=True,
        organization_id=root.id,
        admin_table=False,
    )
    db_session.flush()
    _field(sample.id, "sample-name", "name", STRING_TYPE_ID, root.id)
    _field(sample.id, "sample-note", "note", STRING_TYPE_ID, root.id)
    _field(service_order.id, "order-name", "name", STRING_TYPE_ID, root.id)
    _field(service_order.id, "order-po", "po", STRING_TYPE_ID, root.id)
    for display_name in ("price_item_id", "organization_type_id", "amount"):
        _field(
            price_list.id,
            "price-" + display_name,
            display_name,
            INTEGER_TYPE_ID,
            root.id,
        )
    _field(
        widget.id,
        "widget-sample",
        "sample",
        INTEGER_TYPE_ID,
        root.id,
        foreign_key_table_object_id=sample.id,
    )
    db_session.commit()
    ids = {
        "root": root.id,
        "everyone": everyone.id,
        "old": old.id,
        "kept": kept.id,
        "child": child.id,
        "outsider": outsider.id,
    }
    db_session.remove()
    return ids


def _seed_world(app, ids):
    with app.app_context():
        root_id = ids["root"]
        org_type = _add(
            models.OrganizationType,
            name="lab-type",
            active=True,
            organization_id=root_id,
        )
        db_session.flush()
        for org_id in (root_id, ids["old"], ids["kept"], ids["child"], ids["everyone"]):
            org = db_session.get(models.Organization, org_id)
            org.organization_type_id = org_type.id

        level = _add(
            models.Level, name="user", active=True, order=1, organization_id=root_id
        )
        facility = _add(
            models.Facility,
            name="lab",
            active=True,
            organization_id=root_id,
            root_organization_id=root_id,
        )
        db_session.flush()
        role = _add(
            models.Role,
            name="lab-user",
            active=True,
            organization_id=root_id,
            facility_id=facility.id,
            level_id=level.id,
        )
        db_session.flush()
        user = _add(
            models.User,
            name="member",
            email=EMAIL,
            password=hash_password(PASSWORD),
            fs_uniquifier=uuid.uuid4().hex,
            active=True,
            verified=True,
            organization_id=ids["kept"],
        )
        db_session.flush()
        user_role = _add(
            models.UserRole,
            name="member-lab-user",
            active=True,
            organization_id=root_id,
            user_id=user.id,
            role_id=role.id,
        )
        db_session.flush()
        user.current_user_role_id = user_role.id
        old_membership = _add(
            models.UserOrganization,
            name="member-old-lab",
            active=True,
            organization_id=root_id,
            user_id=user.id,
            user_organization_id=ids["old"],
            default_organization=False,
        )
        _add(
            models.UserOrganization,
            name="member-kept-lab",
            active=True,
            organization_id=root_id,
            user_id=user.id,
            user_organization_id=ids["kept"],
            default_organization=True,
        )

        modules = {
            row.name: row for row in db_session.query(models.Module).all()
        }
        for module_name in ("core", "billing"):
            _add(
                models.ModuleFacility,
                name="lab-" + module_name,
                active=True,
                organization_id=root_id,
                facility_id=facility.id,
                module_id=modules[module_name].id,
            )
        for module_name, paths in (
            ("core", (
                "get_row", "summary", "search", "search_results",
                "update_table_rows", "files",
            )),
            ("billing", ("get_price",)),
        ):
            for path in paths:
                route = _add(
                    models.Route,
                    name=module_name + "-" + path,
                    active=True,
                    organization_id=root_id,
                    module_id=modules[module_name].id,
                    url_path=path,
                )
                db_session.flush()
                _add(
                    models.RouteRole,
                    name="role-" + path,
                    active=True,
                    organization_id=root_id,
                    role_id=role.id,
                    route_id=route.id,
                )

        _add(
            models.Permission,
            id=READ_WRITE,
            name="read-write",
            active=True,
            organization_id=root_id,
        )
        table_names = (
            "sample", "service_order", "price_list", "widget",
            "organization", "table_object", "table_object_role",
        )
        tables = {}
        for name in table_names:
            row = db_session.query(models.TableObject).filter_by(name=name).first()
            if row is None:
                row = _add(
                    models.TableObject,
                    name=name,
                    active=True,
                    organization_id=root_id,
                    admin_table=True,
                )
                db_session.flush()
            tables[name] = row
            _add(
                models.TableObjectRole,
                name="tor-" + name,
                active=True,
                organization_id=root_id,
                role_id=role.id,
                table_object_id=row.id,
            )
        fields = db_session.query(models.Field).all()
        for field in fields:
            writable = field.display_name in ("note", "po")
            _add(
                models.FieldRole,
                name="fr-" + field.name,
                active=True,
                organization_id=root_id,
                role_id=role.id,
                field_id=field.id,
                display_name=field.display_name,
                visible=True,
                search_field=(field.display_name == "name"),
                required=False,
                permission_id=READ_WRITE if writable else None,
                order=1,
            )

        import iggybase.models as dynamic

        def _sample(name, org_id, note):
            db_session.add(dynamic.Sample(
                name=name, active=True, organization_id=org_id, note=note,
            ))

        def _order(name, org_id, po):
            db_session.add(dynamic.ServiceOrder(
                name=name, active=True, organization_id=org_id, po=po,
            ))

        _sample("kept-sample", ids["kept"], KEPT_NOTE)
        _sample("old-sample", ids["old"], OLD_NOTE)
        _sample("old-child-sample", ids["child"], CHILD_NOTE)
        _sample("outsider-sample", ids["outsider"], OUTSIDER_NOTE)
        _sample("everyone-sample", ids["everyone"], EVERYONE_NOTE)
        _order("kept-order", ids["kept"], KEPT_PO)
        _order("old-order", ids["old"], OLD_PO)
        _order("outsider-order", ids["outsider"], OUTSIDER_PO)
        db_session.add(dynamic.PriceList(
            name="old-price",
            active=True,
            organization_id=ids["old"],
            price_item_id=701,
            organization_type_id=org_type.id,
            amount=77,
        ))
        db_session.add(dynamic.PriceList(
            name="kept-price",
            active=True,
            organization_id=ids["kept"],
            price_item_id=702,
            organization_type_id=org_type.id,
            amount=11,
        ))
        db_session.add(dynamic.PriceList(
            name="outsider-price",
            active=True,
            organization_id=ids["outsider"],
            price_item_id=703,
            organization_type_id=org_type.id,
            amount=99,
        ))

        db_session.commit()
        ids.update({
            "user": user.id,
            "old_membership": old_membership.id,
            "org_type": org_type.id,
        })


def _write_files():
    root = os.environ["FILE_FOLDER"]
    shutil.rmtree(root, ignore_errors=True)
    for row_name, body in (
        ("old-sample", OLD_FILE_BODY),
        ("outsider-sample", OUTSIDER_FILE_BODY),
    ):
        directory = os.path.join(root, "sample", row_name)
        os.makedirs(directory, exist_ok=True)
        with open(os.path.join(directory, FILE_NAME), "w", encoding="utf-8") as handle:
            handle.write(body)


class CachedOrganizationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ids = _seed_before_models()
        cls.app = create_app()
        cls.app.testing = True
        cls.app.config["PROPAGATE_EXCEPTIONS"] = True
        cls.app.config["WTF_CSRF_ENABLED"] = False
        # The summary download route writes CSV through flask_excel. The app
        # does not initialize that extension; do it here so the response is a file.
        import flask_excel
        flask_excel.init_excel(cls.app)
        _seed_world(cls.app, ids)
        cls.ids = ids
        _write_files()

    @classmethod
    def tearDownClass(cls):
        db_session.remove()

    def setUp(self):
        self._restore()
        self._clear_cache()

    def test_deactivated_membership_keeps_group_records(self):
        self._assert_stale_session(self._deactivate_membership)

    def test_removed_membership_keeps_group_records(self):
        self._assert_stale_session(self._delete_membership)

    def test_deactivated_group_keeps_group_records(self):
        self._assert_stale_session(self._deactivate_group)

    def _assert_stale_session(self, revoke):
        client = self.app.test_client()
        self._login(client)
        self._assert_member_access(client)
        self._assert_member_writes(client)
        revoke()
        # Drop the summary response cache so the next read runs the query.
        self._clear_cache()
        self._assert_revoked_access(client)
        self._assert_revoked_writes(client)

    def _assert_member_access(self, client):
        old = self._get_row(client, "sample", {"name": "old-sample"}, ["name", "note"])
        self.assertEqual({"name": "old-sample", "note": OLD_NOTE}, self._json(old))
        child = self._get_row(
            client, "sample", {"name": "old-child-sample"}, ["name", "note"]
        )
        self.assertEqual(
            {"name": "old-child-sample", "note": CHILD_NOTE}, self._json(child)
        )
        kept = self._get_row(client, "sample", {"name": "kept-sample"}, ["name", "note"])
        self.assertEqual({"name": "kept-sample", "note": KEPT_NOTE}, self._json(kept))
        everyone = self._get_row(
            client, "sample", {"name": "everyone-sample"}, ["name", "note"]
        )
        self.assertEqual(
            {"name": "everyone-sample", "note": EVERYONE_NOTE}, self._json(everyone)
        )
        outsider = self._get_row(
            client, "sample", {"name": "outsider-sample"}, ["name", "note"]
        )
        self.assertEqual({}, self._json(outsider))
        order = self._get_row(
            client, "service_order", {"name": "old-order"}, ["name", "po"]
        )
        self.assertEqual({"name": "old-order", "po": OLD_PO}, self._json(order))
        hidden_order = self._get_row(
            client, "service_order", {"name": "outsider-order"}, ["name", "po"]
        )
        self.assertEqual({}, self._json(hidden_order))

        summary = self._summary(client, "sample")
        self.assertEqual(200, summary.status_code, summary.get_data(as_text=True)[:2000])
        summary_body = summary.get_data(as_text=True)
        for token in (OLD_NOTE, CHILD_NOTE, KEPT_NOTE, EVERYONE_NOTE):
            self.assertIn(token, summary_body)
        self.assertNotIn(OUTSIDER_NOTE, summary_body)
        orders = self._summary(client, "service_order")
        order_body = orders.get_data(as_text=True)
        self.assertIn(OLD_PO, order_body)
        self.assertIn(KEPT_PO, order_body)
        self.assertNotIn(OUTSIDER_PO, order_body)

        download = self._download(client, "sample")
        self.assertEqual(200, download.status_code, download.get_data(as_text=True)[:2000])
        download_body = download.get_data(as_text=True)
        self.assertIn(OLD_NOTE, download_body)
        self.assertIn(CHILD_NOTE, download_body)
        self.assertNotIn(OUTSIDER_NOTE, download_body)

        old_price = self._get_price(client, 701)
        self.assertEqual({"amount": "77"}, self._json(old_price))
        kept_price = self._get_price(client, 702)
        self.assertEqual({"amount": "11"}, self._json(kept_price))
        hidden_price = self._get_price(client, 703)
        self.assertEqual({}, self._json(hidden_price))

        found = self._search(client, "old-sample")
        self.assertIn("old-sample", found.get_data(as_text=True))
        self.assertNotIn("outsider-sample", self._search(client, "outsider-sample").get_data(as_text=True))
        child_found = self._search(client, "old-child-sample")
        self.assertIn("old-child-sample", child_found.get_data(as_text=True))

        owned = self._file(client, "old-sample")
        self.assertEqual(200, owned.status_code, owned.get_data(as_text=True)[:500])
        self.assertEqual(OLD_FILE_BODY, owned.get_data(as_text=True))
        hidden_file = self._file(client, "outsider-sample")
        self.assertEqual(404, hidden_file.status_code)
        self.assertNotIn(OUTSIDER_FILE_BODY, hidden_file.get_data(as_text=True))

    def _assert_member_writes(self, client):
        sample_id = self._row_id("sample", "old-sample")
        updated = self._update(client, "sample", sample_id, {"note": MEMBER_NOTE})
        self.assertEqual(200, updated.status_code, updated.get_data(as_text=True)[:2000])
        self.assertEqual(MEMBER_NOTE, self._column("sample", "old-sample", "note"))
        # The grid refuses a row the summary did not return. An outsider row
        # must stay unchanged while the member is still in the old group.
        outsider_id = self._row_id("sample", "outsider-sample")
        denied = self._update(client, "sample", outsider_id, {"note": REVOKED_NOTE})
        self.assertNotEqual(REVOKED_NOTE, self._column("sample", "outsider-sample", "note"))
        self.assertIn(denied.status_code, (200, 403))

        order_id = self._row_id("service_order", "old-order")
        order_updated = self._update(client, "service_order", order_id, {"po": MEMBER_PO})
        self.assertEqual(200, order_updated.status_code, order_updated.get_data(as_text=True)[:2000])
        self.assertEqual(MEMBER_PO, self._column("service_order", "old-order", "po"))

    def _assert_revoked_access(self, client):
        old = self._get_row(client, "sample", {"name": "old-sample"}, ["name", "note"])
        self.assertEqual({}, self._json(old))
        self.assertNotIn(OLD_NOTE, old.get_data(as_text=True))
        self.assertNotIn("old-sample", old.get_data(as_text=True))
        child = self._get_row(
            client, "sample", {"name": "old-child-sample"}, ["name", "note"]
        )
        self.assertEqual({}, self._json(child))
        self.assertNotIn(CHILD_NOTE, child.get_data(as_text=True))
        kept = self._get_row(client, "sample", {"name": "kept-sample"}, ["name", "note"])
        self.assertEqual({"name": "kept-sample", "note": KEPT_NOTE}, self._json(kept))
        everyone = self._get_row(
            client, "sample", {"name": "everyone-sample"}, ["name", "note"]
        )
        self.assertEqual(
            {"name": "everyone-sample", "note": EVERYONE_NOTE}, self._json(everyone)
        )
        order = self._get_row(
            client, "service_order", {"name": "old-order"}, ["name", "po"]
        )
        self.assertEqual({}, self._json(order))
        self.assertNotIn(OLD_PO, order.get_data(as_text=True))
        self.assertNotIn(MEMBER_PO, order.get_data(as_text=True))
        kept_order = self._get_row(
            client, "service_order", {"name": "kept-order"}, ["name", "po"]
        )
        self.assertEqual({"name": "kept-order", "po": KEPT_PO}, self._json(kept_order))

        summary = self._summary(client, "sample")
        self.assertEqual(200, summary.status_code, summary.get_data(as_text=True)[:2000])
        summary_body = summary.get_data(as_text=True)
        self.assertNotIn(OLD_NOTE, summary_body)
        self.assertNotIn(MEMBER_NOTE, summary_body)
        self.assertNotIn(CHILD_NOTE, summary_body)
        self.assertNotIn("old-sample", summary_body)
        self.assertNotIn("old-child-sample", summary_body)
        self.assertIn(KEPT_NOTE, summary_body)
        self.assertIn(EVERYONE_NOTE, summary_body)
        self.assertNotIn(OUTSIDER_NOTE, summary_body)
        orders = self._summary(client, "service_order")
        order_body = orders.get_data(as_text=True)
        self.assertNotIn(OLD_PO, order_body)
        self.assertNotIn(MEMBER_PO, order_body)
        self.assertNotIn("old-order", order_body)
        self.assertIn(KEPT_PO, order_body)
        self.assertNotIn(OUTSIDER_PO, order_body)

        download = self._download(client, "sample")
        self.assertEqual(200, download.status_code, download.get_data(as_text=True)[:2000])
        download_body = download.get_data(as_text=True)
        self.assertNotIn(OLD_NOTE, download_body)
        self.assertNotIn(CHILD_NOTE, download_body)
        self.assertIn(KEPT_NOTE, download_body)

        old_price = self._get_price(client, 701)
        self.assertEqual({}, self._json(old_price))
        self.assertNotIn("77", old_price.get_data(as_text=True))
        kept_price = self._get_price(client, 702)
        self.assertEqual({"amount": "11"}, self._json(kept_price))

        hidden = self._search(client, "old-sample")
        hidden_body = hidden.get_data(as_text=True)
        self.assertNotIn("old-sample", hidden_body)
        self.assertNotIn(OLD_NOTE, hidden_body)
        child_hidden = self._search(client, "old-child-sample")
        self.assertNotIn("old-child-sample", child_hidden.get_data(as_text=True))
        kept_found = self._search(client, "kept-sample")
        self.assertIn("kept-sample", kept_found.get_data(as_text=True))

        owned = self._file(client, "old-sample")
        self.assertEqual(404, owned.status_code)
        self.assertNotIn(OLD_FILE_BODY, owned.get_data(as_text=True))

    def _assert_revoked_writes(self, client):
        sample_id = self._row_id("sample", "old-sample")
        rejected = self._update(client, "sample", sample_id, {"note": REVOKED_NOTE})
        self.assertNotEqual(REVOKED_NOTE, self._column("sample", "old-sample", "note"))
        self.assertEqual(MEMBER_NOTE, self._column("sample", "old-sample", "note"))
        self.assertNotIn(REVOKED_NOTE, rejected.get_data(as_text=True))

        order_id = self._row_id("service_order", "old-order")
        self._update(client, "service_order", order_id, {"po": REVOKED_PO})
        self.assertEqual(MEMBER_PO, self._column("service_order", "old-order", "po"))
        self.assertNotEqual(REVOKED_PO, self._column("service_order", "old-order", "po"))

        kept_id = self._row_id("sample", "kept-sample")
        kept = self._update(client, "sample", kept_id, {"note": KEPT_AFTER_NOTE})
        self.assertEqual(200, kept.status_code, kept.get_data(as_text=True)[:2000])
        self.assertEqual(KEPT_AFTER_NOTE, self._column("sample", "kept-sample", "note"))

    def _deactivate_membership(self):
        with self.app.app_context():
            row = db_session.get(models.UserOrganization, self.ids["old_membership"])
            row.active = False
            db_session.commit()
            fresh = db_session.get(models.UserOrganization, self.ids["old_membership"])
            self.assertFalse(bool(fresh.active))

    def _delete_membership(self):
        with self.app.app_context():
            row = db_session.get(models.UserOrganization, self.ids["old_membership"])
            db_session.delete(row)
            db_session.commit()
            self.assertIsNone(
                db_session.get(models.UserOrganization, self.ids["old_membership"])
            )

    def _deactivate_group(self):
        with self.app.app_context():
            org = db_session.get(models.Organization, self.ids["old"])
            org.active = False
            db_session.commit()
            fresh = db_session.get(models.Organization, self.ids["old"])
            self.assertFalse(bool(fresh.active))

    def _restore(self):
        with self.app.app_context():
            import iggybase.models as dynamic

            org = db_session.get(models.Organization, self.ids["old"])
            org.active = True
            membership = db_session.get(
                models.UserOrganization, self.ids["old_membership"]
            )
            if membership is None:
                membership = _add(
                    models.UserOrganization,
                    id=self.ids["old_membership"],
                    name="member-old-lab",
                    active=True,
                    organization_id=self.ids["root"],
                    user_id=self.ids["user"],
                    user_organization_id=self.ids["old"],
                    default_organization=False,
                )
            membership.active = True
            for model, name, column, value in (
                (dynamic.Sample, "old-sample", "note", OLD_NOTE),
                (dynamic.Sample, "kept-sample", "note", KEPT_NOTE),
                (dynamic.Sample, "outsider-sample", "note", OUTSIDER_NOTE),
                (dynamic.ServiceOrder, "old-order", "po", OLD_PO),
            ):
                row = db_session.query(model).filter_by(name=name).one()
                setattr(row, column, value)
            db_session.commit()

    def _clear_cache(self):
        self.app.cache.store.clear()
        self.app.cache.refresh_key.clear()
        self.app.cache.version.clear()

    def _login(self, client):
        login = client.post(
            "/login",
            data={"email": EMAIL, "password": PASSWORD, "submit": "Login"},
        )
        self.assertIn(login.status_code, (302, 303), login.get_data(as_text=True)[:1500])

    def _get_row(self, client, table, criteria, fields):
        return client.post(
            "/lab/core/get_row/%s/ajax" % table,
            json={"criteria": criteria, "fields": fields},
        )

    def _summary(self, client, table):
        return client.get("/lab/core/summary/%s/ajax" % table)

    def _download(self, client, table):
        return client.get("/lab/core/summary/%s/download/" % table)

    def _get_price(self, client, price_item_id):
        return client.post(
            "/lab/billing/get_price/ajax",
            json={"criteria": {"price_item_id": price_item_id}, "fields": ["amount"]},
        )

    def _search(self, client, value):
        vals = {
            "table_name": "widget",
            "input_id": "widget-sample-1",
            "display_name": "sample",
            "value": value,
            "by_field": value,
            "field_key": "widget|sample",
            "modal_open": True,
        }
        return client.post(
            "/lab/core/search_results",
            query_string={"search_vals": json.dumps(vals)},
        )

    def _file(self, client, row_name):
        return client.get("/lab/core/files/sample/%s/%s" % (row_name, FILE_NAME))

    def _update(self, client, table, row_id, columns):
        return client.post(
            "/lab/core/update_table_rows/%s" % table,
            json={
                "updates": {table: columns},
                "ids": ["%s-%s" % (table, row_id)],
                "message_fields": [],
            },
        )

    def _json(self, response):
        self.assertEqual(200, response.status_code, response.get_data(as_text=True)[:2000])
        return json.loads(response.get_data(as_text=True))

    def _row_id(self, table, name):
        with self.app.app_context():
            import iggybase.models as dynamic
            model = {"sample": dynamic.Sample, "service_order": dynamic.ServiceOrder}[table]
            return db_session.query(model).filter_by(name=name).one().id

    def _column(self, table, name, column):
        with self.app.app_context():
            import iggybase.models as dynamic
            model = {"sample": dynamic.Sample, "service_order": dynamic.ServiceOrder}[table]
            row = db_session.query(model).filter_by(name=name).one()
            db_session.refresh(row)
            return getattr(row, column)

if __name__ == "__main__":
    unittest.main()
