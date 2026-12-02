"""Summary cache must not hand one user's rows to another user.

Two people share a facility role. One also belongs to a second group.
An unfiltered summary is cached from the route, the role, the current
organization, and the table name. The query itself uses every organization
the caller belongs to. The second person must not receive rows from a group
they are not in.

These tests fail while that cache is shared. They pass once a cached summary
is reused only for a caller who may see every organization in it.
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
os.environ["DATA_DB_NAME"] = "iggybase_sec8"
os.environ.setdefault("UPLOAD_FOLDER", "/tmp/iggybase-uploads")
os.environ.setdefault("FILE_FOLDER", "/tmp/iggybase-sec8-files")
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
        _cur.execute("DROP DATABASE IF EXISTS iggybase_sec8")
        _cur.execute(
            "CREATE DATABASE iggybase_sec8 CHARACTER SET utf8mb4 "
            "COLLATE utf8mb4_unicode_ci"
        )
        _cur.execute(
            "GRANT ALL PRIVILEGES ON iggybase_sec8.* TO 'iggybase'@'%'"
        )
        _cur.execute("FLUSH PRIVILEGES")
    _conn.commit()
finally:
    _conn.close()

from flask_security.utils import hash_password
from iggybase import create_app
from iggybase.admin import models
from iggybase.database import db_session, init_db

BROAD_EMAIL = "broad@example.com"
NARROW_EMAIL = "narrow@example.com"
PASSWORD = "placeholder-password"
OWN_RECORD = "record-x-visible"
OTHER_RECORD = "record-y-secret"
FACILITY = "lab"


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


def _user(name, email, organization_id):
    return _add(
        models.User,
        name=name,
        email=email,
        password=hash_password(PASSWORD),
        fs_uniquifier=uuid.uuid4().hex,
        active=True,
        verified=True,
        organization_id=organization_id,
    )


def _seed_world(app):
    with app.app_context():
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
        org_x = _add(
            models.Organization,
            name="org-x",
            active=True,
            organization_id=root.id,
            parent_id=root.id,
        )
        org_z = _add(
            models.Organization,
            name="org-z",
            active=True,
            organization_id=root.id,
            parent_id=root.id,
        )
        db_session.flush()
        # Farther from the facility root than org-x, so org-x stays current
        # for a person who belongs to both.
        org_y = _add(
            models.Organization,
            name="org-y",
            active=True,
            organization_id=root.id,
            parent_id=org_z.id,
        )
        db_session.flush()
        _add(
            models.Organization,
            name=OWN_RECORD,
            active=True,
            organization_id=org_x.id,
            parent_id=None,
        )
        _add(
            models.Organization,
            name=OTHER_RECORD,
            active=True,
            organization_id=org_y.id,
            parent_id=None,
        )

        level = _add(
            models.Level, name="user", active=True, order=1, organization_id=root.id
        )
        facility = _add(
            models.Facility,
            name=FACILITY,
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

        # organization_id is Everyone, which is not org-x. The current
        # organization is then the closest facility group, org-x, for both
        # people. The broad user also belongs to org-y.
        broad = _user("broad-user", BROAD_EMAIL, everyone.id)
        narrow = _user("narrow-user", NARROW_EMAIL, everyone.id)
        db_session.flush()
        for person in (broad, narrow):
            link = _add(
                models.UserRole,
                name=person.name + "-role",
                active=True,
                organization_id=root.id,
                user_id=person.id,
                role_id=role.id,
            )
            db_session.flush()
            person.current_user_role_id = link.id
            _add(
                models.UserOrganization,
                name=person.name + "-org-x",
                active=True,
                organization_id=root.id,
                user_id=person.id,
                user_organization_id=org_x.id,
                default_organization=True,
            )
        _add(
            models.UserOrganization,
            name="broad-user-org-y",
            active=True,
            organization_id=root.id,
            user_id=broad.id,
            user_organization_id=org_y.id,
            default_organization=False,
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
        for url_path in ("summary", "action_summary"):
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

        data_type = _add(
            models.DataType,
            name="string",
            active=True,
            organization_id=root.id,
            db_data_type="varchar",
        )
        for table_name in ("table_object", "table_object_role", "organization"):
            _add(
                models.TableObject,
                name=table_name,
                active=True,
                organization_id=root.id,
                admin_table=True,
            )
        db_session.flush()
        organization_table = db_session.query(models.TableObject).filter_by(
            name="organization"
        ).one()
        name_field = _add(
            models.Field,
            name="organization-name",
            active=True,
            organization_id=root.id,
            display_name="name",
            table_object_id=organization_table.id,
            data_type_id=data_type.id,
        )
        db_session.flush()
        _add(
            models.TableObjectRole,
            name="tor-organization",
            active=True,
            organization_id=root.id,
            role_id=role.id,
            table_object_id=organization_table.id,
            display_name="Organization",
        )
        _add(
            models.FieldRole,
            name="fr-organization-name",
            active=True,
            organization_id=root.id,
            role_id=role.id,
            field_id=name_field.id,
            display_name="name",
            visible=True,
        )
        db_session.commit()
        SummaryCacheTest.org_x_id = org_x.id
        SummaryCacheTest.org_y_id = org_y.id


class SummaryCacheTest(unittest.TestCase):
    org_x_id = None
    org_y_id = None

    @classmethod
    def setUpClass(cls):
        _seed_module()
        cls.app = create_app()
        cls.app.testing = True
        cls.app.config["PROPAGATE_EXCEPTIONS"] = True
        cls.app.config["WTF_CSRF_ENABLED"] = False
        _seed_world(cls.app)

    @classmethod
    def tearDownClass(cls):
        db_session.remove()

    def setUp(self):
        db_session.remove()
        self._clear_cache()

    def _clear_cache(self):
        self.app.cache.store.clear()
        self.app.cache.version.clear()
        self.app.cache.refresh_key.clear()

    def test_summary_ajax_does_not_reuse_another_users_organizations(self):
        self._assert_unfiltered_summary_is_scoped("summary")

    def test_action_summary_ajax_does_not_reuse_another_users_organizations(self):
        self._assert_unfiltered_summary_is_scoped("action_summary")

    def _assert_unfiltered_summary_is_scoped(self, screen):
        narrow = self.app.test_client()
        broad = self.app.test_client()
        self._login(narrow, NARROW_EMAIL)
        self._login(broad, BROAD_EMAIL)

        # Cold query: the narrow user is not a member of org-y, so their own
        # summary must not contain that group's row. This is cleared before
        # the broad user opens the screen, which is the cache write in the
        # attack.
        cold = self._summary(narrow, screen)
        cold_body = cold.get_data(as_text=True)
        self.assertEqual(200, cold.status_code, cold_body[:2000])
        self.assertIn(OWN_RECORD, cold_body)
        self.assertNotIn(OTHER_RECORD, cold_body)
        self._assert_orgs(narrow, includes_y=False)
        self._clear_cache()

        opened = self._summary(broad, screen)
        opened_body = opened.get_data(as_text=True)
        self.assertEqual(200, opened.status_code, opened_body[:2000])
        self.assertIn(OWN_RECORD, opened_body)
        self.assertIn(OTHER_RECORD, opened_body)
        self._assert_orgs(broad, includes_y=True)
        self.assertTrue(
            any(OTHER_RECORD in body for body in self._cached_bodies()),
            "the broader summary was not stored, so the cache was not exercised",
        )

        reused = self._summary(narrow, screen)
        reused_body = reused.get_data(as_text=True)
        self.assertEqual(200, reused.status_code, reused_body[:2000])
        self.assertIn(OWN_RECORD, reused_body)
        self.assertNotIn(OTHER_RECORD, reused_body)

        # The other order shares the key too. A summary stored for the narrow
        # user must not replace the rows the broad user is allowed to see.
        self._clear_cache()
        self._summary(narrow, screen)
        again = self._summary(broad, screen)
        again_body = again.get_data(as_text=True)
        self.assertEqual(200, again.status_code, again_body[:2000])
        self.assertIn(OWN_RECORD, again_body)
        self.assertIn(OTHER_RECORD, again_body)

    def _assert_orgs(self, client, includes_y):
        with client.session_transaction() as sess:
            org = sess["org_id"]
        self.assertEqual(self.org_x_id, org["current_org_id"])
        self.assertIn(self.org_x_id, org["org_ids"])
        if includes_y:
            self.assertIn(self.org_y_id, org["org_ids"])
        else:
            self.assertNotIn(self.org_y_id, org["org_ids"])

    def _cached_bodies(self):
        bodies = []
        for key in list(self.app.cache.store._cache):
            value = self.app.cache.store.get(key)
            if isinstance(value, bytes):
                value = value.decode()
            bodies.append("" if value is None else str(value))
        return bodies

    def _summary(self, client, screen):
        return client.get("/%s/core/%s/organization/ajax" % (FACILITY, screen))

    def _login(self, client, email):
        login = client.post(
            "/login",
            data={"email": email, "password": PASSWORD, "submit": "Login"},
        )
        self.assertIn(login.status_code, (302, 303), login.get_data(as_text=True)[:1500])


if __name__ == "__main__":
    unittest.main()
