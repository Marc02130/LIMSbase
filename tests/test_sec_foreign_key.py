"""Cross-organization foreign keys on record save and summary joins.

A signed-in lab user posts another organization's integer id through record
save. The id lookup and the name lookup that runs when that id is missing
must stay inside the caller's org_ids. These tests fail while that id is
stored on the new row or in its history.

Each saved table is a base the factory marks extended, which is what gives
the instance mapper arguments the save path reads, and each has one foreign
key, which is the join the summary query can run. user, price, and order are
the three targets.

Uses iggybase_sec_fk so the other security schemas stay untouched. MySQL root
recreates the schema. The application user then owns it. Dynamic metadata is
inserted before create_app, which imports iggybase.models and builds the
classes.
"""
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
os.environ["DATA_DB_NAME"] = "iggybase_sec_fk"
os.environ.setdefault("UPLOAD_FOLDER", "/tmp/iggybase-uploads")
os.environ.setdefault("FILE_FOLDER", "/tmp/iggybase-sec-fk-files")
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
        _cur.execute("DROP DATABASE IF EXISTS iggybase_sec_fk")
        _cur.execute(
            "CREATE DATABASE iggybase_sec_fk CHARACTER SET utf8mb4 "
            "COLLATE utf8mb4_unicode_ci"
        )
        _cur.execute(
            "GRANT ALL PRIVILEGES ON iggybase_sec_fk.* TO 'iggybase'@'%'"
        )
        _cur.execute("FLUSH PRIVILEGES")
    _conn.commit()
finally:
    _conn.close()

from sqlalchemy import text
from flask_security.utils import hash_password
from iggybase import create_app
from iggybase.admin import models
from iggybase.database import Base, db_session, engine

PASSWORD = "placeholder"
EMAIL = "fk-reader@example.com"
# Factory uses id 2 for a length-limited string. Id 1 is Integer and is not
# one of the file or numeric special cases.
INTEGER_TYPE_ID = 1
STRING_TYPE_ID = 2
# Posted when that id does not exist, so save falls through to the name
# lookup. The other organization's price is named this.
NAME_LOOKUP = "900001"
SEEDED = "seeded-link"
BULK = "bulk-note"

# table, foreign-key column, target table, outsider display name, own display name
CASES = (
    ("lab_record", "user_id", "user", "outsider-user", "caller"),
    ("price_note", "price_id", "price", "outsider-price", "own-price"),
    ("order_note", "order_id", "order", "outsider-order", "own-order"),
)


def _add(model, **kwargs):
    row = model()
    for key, value in kwargs.items():
        setattr(row, key, value)
    db_session.add(row)
    return row


def _datatype(type_id, name, org_id):
    _add(
        models.DataType,
        id=type_id,
        name=name,
        active=True,
        organization_id=org_id,
        db_data_type="integer" if type_id == INTEGER_TYPE_ID else "varchar",
    )


def _table(name, admin, org_id, order):
    return _add(
        models.TableObject,
        name=name,
        display_name=name,
        active=True,
        organization_id=org_id,
        admin_table=admin,
        order=order,
        new_name_prefix=name[:8],
        new_name_id=1,
        id_length=6,
    )


def _field(table, display_name, type_id, order, org_id, **kwargs):
    length = kwargs.pop("length", None)
    return _add(
        models.Field,
        name=table.name + "-" + display_name,
        active=True,
        organization_id=org_id,
        display_name=display_name,
        table_object_id=table.id,
        data_type_id=type_id,
        primary_key=False,
        unique=False,
        default="",
        order=order,
        length=length,
        **kwargs,
    )


def _seed_before_models():
    """Admin rows the dynamic table factory reads at import time."""
    if "iggybase.models" in sys.modules:
        raise AssertionError("iggybase.models was imported before the note tables existed")
    Base.metadata.create_all(bind=engine)

    root = _add(models.Organization, name="facility-root", active=True)
    everyone = _add(models.Organization, name="Everyone", active=True)
    outsider = _add(models.Organization, name="outsider-org", active=True)
    db_session.flush()
    root.organization_id = root.id
    everyone.organization_id = root.id
    outsider.organization_id = outsider.id

    _add(
        models.Module,
        name="core",
        blueprint=True,
        active=True,
        organization_id=root.id,
    )
    _datatype(INTEGER_TYPE_ID, "Integer", root.id)
    _datatype(STRING_TYPE_ID, "String", root.id)
    db_session.flush()

    user = _table("user", True, root.id, 1)
    organization = _table("organization", True, root.id, 2)
    price = _table("price", False, root.id, 3)
    order = _table("order", False, root.id, 4)
    history = _table("history", False, root.id, 5)
    db_session.flush()

    user_id = _field(user, "id", INTEGER_TYPE_ID, 1, root.id)
    user_name = _field(user, "name", STRING_TYPE_ID, 2, root.id, length=100)
    _field(organization, "id", INTEGER_TYPE_ID, 1, root.id)
    _field(organization, "name", STRING_TYPE_ID, 2, root.id, length=100)
    price_id = _field(price, "id", INTEGER_TYPE_ID, 1, root.id)
    price_name = _field(price, "name", STRING_TYPE_ID, 2, root.id, length=100)
    order_id = _field(order, "id", INTEGER_TYPE_ID, 1, root.id)
    order_name = _field(order, "name", STRING_TYPE_ID, 2, root.id, length=100)
    db_session.flush()

    targets = {
        "user": (user, user_id, user_name),
        "price": (price, price_id, price_name),
        "order": (order, order_id, order_name),
    }
    for index, (table_name, fk_name, target_name, _hidden, _own) in enumerate(CASES):
        parent = _table(table_name, False, root.id, 10 + index * 2)
        child = _table(table_name + "_ext", False, root.id, 11 + index * 2)
        db_session.flush()
        child.extends_table_object_id = parent.id
        _field(parent, "type", STRING_TYPE_ID, 1, root.id, length=50)
        _field(parent, "name", STRING_TYPE_ID, 2, root.id, length=100)
        # Not a foreign key in metadata. The column is the base organization_id,
        # and a second foreign-key join makes the summary query fail to build.
        _field(parent, "organization_id", INTEGER_TYPE_ID, 3, root.id)
        target, target_id, target_name_field = targets[target_name]
        _field(
            parent,
            fk_name,
            INTEGER_TYPE_ID,
            4,
            root.id,
            foreign_key_table_object_id=target.id,
            foreign_key_field_id=target_id.id,
            foreign_key_display=target_name_field.id,
        )
        _field(child, "note", STRING_TYPE_ID, 1, root.id, length=50)

    for display_name, order, type_id, length in (
        ("table_object_id", 1, INTEGER_TYPE_ID, None),
        ("field_id", 2, INTEGER_TYPE_ID, None),
        ("instance_name", 3, STRING_TYPE_ID, 100),
        ("old_value", 4, STRING_TYPE_ID, 255),
        ("new_value", 5, STRING_TYPE_ID, 255),
        ("user_id", 6, INTEGER_TYPE_ID, None),
    ):
        _field(history, display_name, type_id, order, root.id, length=length)
    db_session.commit()
    db_session.remove()


def _role_field(role, field, org_id, visible, order):
    _add(
        models.FieldRole,
        name="fr-" + field.name + "-" + str(role.id),
        active=True,
        organization_id=org_id,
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
        outsider = db_session.query(models.Organization).filter_by(name="outsider-org").one()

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
        caller = _add(
            models.User,
            name="caller",
            email=EMAIL,
            password=hash_password(PASSWORD),
            fs_uniquifier=uuid.uuid4().hex,
            active=True,
            verified=True,
            organization_id=root.id,
        )
        hidden_user = _add(
            models.User,
            name="outsider-user",
            email="outsider@example.com",
            password=hash_password(PASSWORD),
            fs_uniquifier=uuid.uuid4().hex,
            active=True,
            verified=True,
            organization_id=outsider.id,
        )
        db_session.flush()
        user_role = _add(
            models.UserRole,
            name="caller-lab-user",
            active=True,
            organization_id=root.id,
            user_id=caller.id,
            role_id=role.id,
        )
        db_session.flush()
        caller.current_user_role_id = user_role.id
        _add(
            models.UserOrganization,
            name="caller-root",
            active=True,
            organization_id=root.id,
            user_id=caller.id,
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
        for path in ("modal_add_submit",):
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

        for meta_name in ("table_object", "table_object_role"):
            existing = db_session.query(models.TableObject).filter_by(name=meta_name).first()
            if existing is None:
                _add(
                    models.TableObject,
                    name=meta_name,
                    active=True,
                    organization_id=root.id,
                    admin_table=True,
                )
        db_session.flush()

        tables = {
            row.name: row
            for row in db_session.query(models.TableObject).all()
        }
        for table_name in (
            "lab_record", "price_note", "order_note",
            "user", "price", "order", "organization", "history",
        ):
            _add(
                models.TableObjectRole,
                name="tor-" + table_name,
                active=True,
                organization_id=root.id,
                role_id=role.id,
                table_object_id=tables[table_name].id,
                display_name=table_name,
            )

        visible = {
            ("lab_record", "name"), ("lab_record", "user_id"),
            ("price_note", "name"), ("price_note", "price_id"),
            ("order_note", "name"), ("order_note", "order_id"),
        }
        fields = db_session.query(models.Field).order_by(models.Field.id).all()
        for order, field in enumerate(fields, start=1):
            table_name = next(
                name for name, row in tables.items() if row.id == field.table_object_id
            )
            _role_field(
                role,
                field,
                root.id,
                (table_name, field.display_name) in visible,
                order,
            )

        import iggybase.models as dynamic
        own_price = dynamic.Price(name="own-price", active=True, organization_id=root.id)
        hidden_price = dynamic.Price(name="outsider-price", active=True, organization_id=outsider.id)
        named_price = dynamic.Price(name=NAME_LOOKUP, active=True, organization_id=outsider.id)
        own_order = dynamic.Order(name="own-order", active=True, organization_id=root.id)
        hidden_order = dynamic.Order(name="outsider-order", active=True, organization_id=outsider.id)
        db_session.add_all([own_price, hidden_price, named_price, own_order, hidden_order])
        db_session.flush()

        ids = {
            "root_id": root.id,
            "outsider_id": outsider.id,
            "caller_id": caller.id,
            "named_price_id": named_price.id,
            "cases": {},
        }
        hidden_by_target = {
            "user": hidden_user.id,
            "price": hidden_price.id,
            "order": hidden_order.id,
        }
        own_by_target = {
            "user": caller.id,
            "price": own_price.id,
            "order": own_order.id,
        }
        model_by_table = {
            "lab_record": dynamic.LabRecord,
            "price_note": dynamic.PriceNote,
            "order_note": dynamic.OrderNote,
        }
        for table_name, fk_name, target_name, hidden_name, own_name in CASES:
            model = model_by_table[table_name]
            seeded = model(
                name=SEEDED,
                active=True,
                organization_id=root.id,
                **{fk_name: hidden_by_target[target_name]},
            )
            bulk = model(
                name=BULK,
                active=True,
                organization_id=root.id,
                **{fk_name: own_by_target[target_name]},
            )
            db_session.add_all([seeded, bulk])
            db_session.flush()
            ids["cases"][table_name] = {
                "field": fk_name,
                "target": target_name,
                "hidden_id": hidden_by_target[target_name],
                "own_id": own_by_target[target_name],
                "hidden_name": hidden_name,
                "own_name": own_name,
                "seeded_id": seeded.id,
                "bulk_id": bulk.id,
            }
        db_session.commit()
        return ids


class ForeignKeyScopeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _seed_before_models()
        cls.app = create_app()
        cls.app.testing = True
        cls.app.config["PROPAGATE_EXCEPTIONS"] = True
        cls.app.config["WTF_CSRF_ENABLED"] = False
        import iggybase.models as dynamic
        for table_name, fk_name, _target, _hidden, _own in CASES:
            model = getattr(dynamic, "".join(part.title() for part in table_name.split("_")))
            columns = set(model.__table__.columns.keys())
            missing = {"name", "organization_id", "type", fk_name} - columns
            if missing:
                raise AssertionError("%s columns missing %s from %s" % (table_name, missing, columns))
            if not getattr(model, "__mapper_args__", None):
                raise AssertionError("%s has no mapper args, so record save cannot start" % table_name)
        cls.ids = _seed_world(cls.app)

    def setUp(self):
        db_session.remove()
        self._reset_rows()

    @classmethod
    def tearDownClass(cls):
        db_session.remove()

    def test_modal_save_rejects_other_org_user_price_and_order(self):
        client = self.app.test_client()
        self._login(client)
        for table_name, case in self.ids["cases"].items():
            with self.subTest(table=table_name, field=case["field"]):
                before = {row["id"] for row in self._records(table_name)}
                response = self._save(client, table_name, case["field"], case["hidden_id"])
                body = response.get_data(as_text=True)
                self.assertIn(response.status_code, (200, 400), table_name + " " + body[:2000])
                # A rejected value may omit the new row or store it without the
                # foreign id. Either one is closed. Storing the other
                # organization's id, on the new row or in the history written
                # by that save, is not.
                created = [row for row in self._records(table_name) if row["id"] not in before]
                for row in created:
                    self.assertEqual(self.ids["root_id"], row["organization_id"], body[:2000])
                    self.assertNotEqual(case["hidden_id"], row[case["field"]], table_name)
                self.assertFalse(self._history_mentions(case["hidden_id"]), table_name)

    def test_modal_save_keeps_same_org_foreign_keys(self):
        client = self.app.test_client()
        self._login(client)
        for table_name, case in self.ids["cases"].items():
            with self.subTest(table=table_name, field=case["field"]):
                before = {row["id"] for row in self._records(table_name)}
                response = self._save(client, table_name, case["field"], case["own_id"])
                body = response.get_data(as_text=True)
                self.assertEqual(200, response.status_code, table_name + " " + body[:2000])
                created = [row for row in self._records(table_name) if row["id"] not in before]
                self.assertEqual(1, len(created), table_name + " " + body[:2000])
                self.assertEqual(case["own_id"], created[0][case["field"]], table_name)

    def test_modal_save_does_not_resolve_other_org_name(self):
        client = self.app.test_client()
        self._login(client)
        case = self.ids["cases"]["price_note"]
        before = {row["id"] for row in self._records("price_note")}
        response = self._save(client, "price_note", "price_id", int(NAME_LOOKUP))
        body = response.get_data(as_text=True)
        self.assertIn(response.status_code, (200, 400), body[:2000])
        created = [row for row in self._records("price_note") if row["id"] not in before]
        for row in created:
            self.assertNotEqual(self.ids["named_price_id"], row["price_id"])
            self.assertNotEqual(int(NAME_LOOKUP), row["price_id"])
        self.assertFalse(self._history_mentions(self.ids["named_price_id"]))

    def _save(self, client, table_name, field_name, value):
        data = {
            "max_depth": "0",
            "main_table": table_name,
            "base_instance": "new",
            "row_counter": "1",
            "data_entry-%s-organization_id-new-0" % table_name: str(self.ids["root_id"]),
            "data_entry-%s-%s-new-0" % (table_name, field_name): str(value),
        }
        return client.post("/lab/core/modal_add_submit/%s" % table_name, data=data)

    def _login(self, client):
        login = client.post(
            "/login",
            data={"email": EMAIL, "password": PASSWORD, "submit": "Login"},
        )
        self.assertIn(login.status_code, (302, 303), login.get_data(as_text=True)[:1500])

    def _records(self, table_name):
        with engine.connect() as conn:
            rows = conn.execute(text(
                "SELECT id, name, organization_id, %s FROM %s ORDER BY id"
                % (self.ids["cases"][table_name]["field"], table_name)
            )).mappings().all()
        return [dict(row) for row in rows]

    def _record(self, table_name, row_id):
        for row in self._records(table_name):
            if row["id"] == row_id:
                return row
        self.fail("%s %s disappeared" % (table_name, row_id))

    def _history_mentions(self, value):
        with engine.connect() as conn:
            rows = conn.execute(text("SELECT new_value FROM history")).fetchall()
        return str(value) in {str(row[0]) for row in rows if row[0] is not None}

    def _reset_rows(self):
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM history"))
            for table_name, case in self.ids["cases"].items():
                conn.execute(text(
                    "DELETE FROM %s WHERE name NOT IN (:seeded, :bulk)" % table_name
                ), {"seeded": SEEDED, "bulk": BULK})
                conn.execute(text(
                    "UPDATE %s SET organization_id = :org, %s = :hidden, active = 1 "
                    "WHERE name = :name" % (table_name, case["field"])
                ), {
                    "org": self.ids["root_id"],
                    "hidden": case["hidden_id"],
                    "name": SEEDED,
                })
                conn.execute(text(
                    "UPDATE %s SET organization_id = :org, %s = :own, active = 1 "
                    "WHERE name = :name" % (table_name, case["field"])
                ), {
                    "org": self.ids["root_id"],
                    "own": case["own_id"],
                    "name": BULK,
                })


if __name__ == "__main__":
    unittest.main()
