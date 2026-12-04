"""MySQL-backed checks for role membership and role active flags.

Uses iggybase_sec9 so the other security schemas stay untouched.

An administrator turns a membership or a role off. The account must not keep
that role's screens, and it must not be able to switch back to it. These
checks fail until loading the current role and switching roles both require
an active membership and an active role that belong to the caller.
"""
import json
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
from iggybase.database import db_session, init_db

EMAIL = "role-active@example.com"
PASSWORD = "placeholder-password"
ADMIN_SCREEN = "/lab/core/cache/"
VAULT_SCREEN = "/vault/core/cache/"
SWITCH_URL = "/lab/core/change_role"
PRIVILEGED_ROUTE = "core.cache"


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


def _seed_world(app):
    with app.app_context():
        root = _add(models.Organization, name="facility-root", active=True)
        everyone = _add(models.Organization, name="Everyone", active=True)
        db_session.flush()
        root.organization_id = root.id
        everyone.organization_id = root.id
        lab_org = _add(
            models.Organization,
            name="lab-org",
            active=True,
            organization_id=root.id,
            parent_id=root.id,
        )
        db_session.flush()
        user_level = _add(
            models.Level, name="user", active=True, order=2, organization_id=root.id
        )
        admin_level = _add(
            models.Level, name="admin", active=True, order=1, organization_id=root.id
        )
        lab = _add(
            models.Facility,
            name="lab",
            active=True,
            organization_id=root.id,
            root_organization_id=root.id,
        )
        vault = _add(
            models.Facility,
            name="vault",
            active=True,
            organization_id=root.id,
            root_organization_id=root.id,
        )
        db_session.flush()
        lab_user = _add(
            models.Role,
            name="lab-user",
            active=True,
            organization_id=root.id,
            facility_id=lab.id,
            level_id=user_level.id,
        )
        lab_admin = _add(
            models.Role,
            name="lab-admin",
            active=True,
            organization_id=root.id,
            facility_id=lab.id,
            level_id=admin_level.id,
        )
        vault_admin = _add(
            models.Role,
            name="vault-admin",
            active=True,
            organization_id=root.id,
            facility_id=vault.id,
            level_id=admin_level.id,
        )
        # Membership can stay on while the role itself is turned off.
        retired = _add(
            models.Role,
            name="retired-admin",
            active=False,
            organization_id=root.id,
            facility_id=lab.id,
            level_id=admin_level.id,
        )
        db_session.flush()
        user = _add(
            models.User,
            name="role-active-user",
            email=EMAIL,
            password=hash_password(PASSWORD),
            fs_uniquifier=uuid.uuid4().hex,
            active=True,
            verified=True,
            organization_id=lab_org.id,
        )
        holder = _add(
            models.User,
            name="role-active-holder",
            email="role-active-holder@example.com",
            password=hash_password(PASSWORD),
            fs_uniquifier=uuid.uuid4().hex,
            active=True,
            verified=True,
            organization_id=lab_org.id,
        )
        db_session.flush()
        link_lab_user = _add(
            models.UserRole,
            name="link-lab-user",
            active=True,
            organization_id=root.id,
            user_id=user.id,
            role_id=lab_user.id,
        )
        link_lab_admin = _add(
            models.UserRole,
            name="link-lab-admin",
            active=True,
            organization_id=root.id,
            user_id=user.id,
            role_id=lab_admin.id,
        )
        link_vault = _add(
            models.UserRole,
            name="link-vault-admin",
            active=True,
            organization_id=root.id,
            user_id=user.id,
            role_id=vault_admin.id,
        )
        link_retired = _add(
            models.UserRole,
            name="link-retired-admin",
            active=True,
            organization_id=root.id,
            user_id=user.id,
            role_id=retired.id,
        )
        db_session.flush()
        user.current_user_role_id = link_lab_admin.id
        _add(
            models.UserOrganization,
            name="role-active-user-org",
            active=True,
            organization_id=root.id,
            user_id=user.id,
            user_organization_id=lab_org.id,
            default_organization=True,
        )
        module = db_session.query(models.Module).filter_by(name="core").one()
        for facility, label in ((lab, "lab"), (vault, "vault")):
            _add(
                models.ModuleFacility,
                name=label + "-core",
                active=True,
                organization_id=root.id,
                facility_id=facility.id,
                module_id=module.id,
            )
        change_role = _add(
            models.Route,
            name="core-change-role",
            active=True,
            organization_id=root.id,
            module_id=module.id,
            url_path="change_role",
        )
        cache = _add(
            models.Route,
            name="core-cache",
            active=True,
            organization_id=root.id,
            module_id=module.id,
            url_path="cache",
        )
        db_session.flush()
        # The ordinary role can switch. Only admin roles receive the cache screen.
        grants = (
            (lab_user, change_role, "user-switch"),
            (lab_admin, change_role, "admin-switch"),
            (lab_admin, cache, "admin-cache"),
            (vault_admin, change_role, "vault-switch"),
            (vault_admin, cache, "vault-cache"),
            (retired, change_role, "retired-switch"),
            (retired, cache, "retired-cache"),
        )
        for role, route, label in grants:
            _add(
                models.RouteRole,
                name="rr-" + label,
                active=True,
                organization_id=root.id,
                role_id=role.id,
                route_id=route.id,
            )
        # The cache screen and the 404/403 pages render only when these rows
        # exist. A missing page form makes the error handler raise, so the
        # status code would no longer show whether the route was granted.
        for name, template, title in (
            ("cache", "cache.html", "Cache"),
            ("not_authorized", "errors/page_not_found.html", "Not Found"),
            ("forbidden", "errors/forbidden_page.html", "Forbidden"),
        ):
            _add(
                models.PageForm,
                name=name,
                active=True,
                organization_id=root.id,
                page_title=title,
                page_header=title,
                page_template=template,
            )
        _add(
            models.Menu,
            name="AdminNavBar",
            active=True,
            organization_id=root.id,
            display_name="Nav",
        )
        _add(
            models.Menu,
            name="AdminSideBar",
            active=True,
            organization_id=root.id,
            display_name="Side",
        )
        db_session.commit()
        return {
            "user_id": user.id,
            "holder_id": holder.id,
            "lab_user_role_id": lab_user.id,
            "lab_admin_role_id": lab_admin.id,
            "vault_role_id": vault_admin.id,
            "retired_role_id": retired.id,
            "link_lab_user_id": link_lab_user.id,
            "link_lab_admin_id": link_lab_admin.id,
            "link_vault_id": link_vault.id,
            "link_retired_id": link_retired.id,
        }


class RoleActiveTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _seed_module()
        cls.app = create_app()
        cls.app.testing = True
        cls.app.config["PROPAGATE_EXCEPTIONS"] = True
        cls.app.config["WTF_CSRF_ENABLED"] = False
        ids = _seed_world(cls.app)
        for key, value in ids.items():
            setattr(cls, key, value)
        cls.link_ids = (
            cls.link_lab_user_id,
            cls.link_lab_admin_id,
            cls.link_vault_id,
            cls.link_retired_id,
        )
        cls.role_baseline = {
            cls.lab_user_role_id: True,
            cls.lab_admin_role_id: True,
            cls.vault_role_id: True,
            cls.retired_role_id: False,
        }

    @classmethod
    def tearDownClass(cls):
        db_session.remove()

    def setUp(self):
        self._restore()

    def test_active_admin_membership_reaches_the_admin_screen(self):
        client = self._signed_in()
        response = client.get(ADMIN_SCREEN)
        self.assertEqual(200, response.status_code)
        self.assertIn(PRIVILEGED_ROUTE, self._routes(client))
        self.assertEqual(self.link_lab_admin_id, self._current())

    def test_ordinary_role_does_not_reach_the_admin_screen(self):
        self._current(self.link_lab_user_id)
        client = self._signed_in()
        response = client.get(ADMIN_SCREEN)
        self.assertEqual(404, response.status_code)
        self.assertNotIn(PRIVILEGED_ROUTE, self._routes(client))
        self.assertEqual(self.link_lab_user_id, self._current())

    def test_turned_off_membership_does_not_keep_the_admin_screen(self):
        # The saved current role is the admin membership. Turning that
        # membership off must not leave its screens in place. Another active
        # membership exists, so access can fall back to that one.
        self._link_active(self.link_lab_admin_id, False)
        client = self._signed_in()
        response = client.get(ADMIN_SCREEN)
        self._assert_admin_screen_closed(client, response)
        self.assertIn(self._current(), (self.link_lab_user_id, None, self.link_lab_admin_id))
        self.assertNotEqual(self.link_vault_id, self._current())
        self.assertNotEqual(self.link_retired_id, self._current())

    def test_turned_off_membership_after_sign_in_drops_cached_screens(self):
        client = self._signed_in()
        opened = client.get(ADMIN_SCREEN)
        self.assertEqual(200, opened.status_code)
        self.assertIn(PRIVILEGED_ROUTE, self._routes(client))
        self._link_active(self.link_lab_admin_id, False)
        closed = client.get(ADMIN_SCREEN)
        self._assert_admin_screen_closed(client, closed)

    def test_turned_off_role_does_not_keep_the_admin_screen(self):
        # The membership is still on. The role record is off, which is what
        # the role menu already hides.
        self._current(self.link_retired_id)
        client = self._signed_in()
        response = client.get(ADMIN_SCREEN)
        self._assert_admin_screen_closed(client, response)
        self.assertNotEqual(self.link_vault_id, self._current())

    def test_role_switch_rejects_turned_off_membership(self):
        self._current(self.link_lab_user_id)
        self._link_active(self.link_lab_admin_id, False)
        client = self._signed_in()
        response = self._switch(client, self.lab_admin_role_id)
        self.assertEqual(200, response.status_code)
        self.assertIs(False, json.loads(response.get_data(as_text=True))["success"])
        # The posted role is not applied, including when a check looks up a
        # different active membership and then uses the posted id.
        self.assertEqual(self.link_lab_user_id, self._current())
        closed = client.get(ADMIN_SCREEN)
        self._assert_admin_screen_closed(client, closed)

    def test_role_switch_rejects_turned_off_role(self):
        self._current(self.link_lab_user_id)
        client = self._signed_in()
        response = self._switch(client, self.retired_role_id)
        self.assertEqual(200, response.status_code)
        self.assertIs(False, json.loads(response.get_data(as_text=True))["success"])
        self.assertEqual(self.link_lab_user_id, self._current())
        closed = client.get(ADMIN_SCREEN)
        self._assert_admin_screen_closed(client, closed)

    def test_role_switch_to_an_active_role_uses_that_membership(self):
        self._current(self.link_lab_user_id)
        client = self._signed_in()
        response = self._switch(client, self.lab_admin_role_id)
        self.assertEqual(200, response.status_code)
        self.assertEqual("lab", json.loads(response.get_data(as_text=True))["success"])
        self.assertEqual(self.link_lab_admin_id, self._current())
        opened = client.get(ADMIN_SCREEN)
        self.assertEqual(200, opened.status_code)
        self.assertIn(PRIVILEGED_ROUTE, self._routes(client))

    def test_other_facility_does_not_restore_turned_off_membership(self):
        self._current(self.link_lab_user_id)
        self._link_active(self.link_vault_id, False)
        client = self._signed_in()
        response = client.get(VAULT_SCREEN)
        self.assertEqual(404, response.status_code)
        self.assertEqual(self.link_lab_user_id, self._current())
        self.assertNotIn(PRIVILEGED_ROUTE, self._routes(client))

    def test_other_facility_does_not_restore_turned_off_role(self):
        self._current(self.link_lab_user_id)
        self._role_active(self.vault_role_id, False)
        client = self._signed_in()
        response = client.get(VAULT_SCREEN)
        self.assertEqual(404, response.status_code)
        self.assertEqual(self.link_lab_user_id, self._current())
        self.assertNotIn(PRIVILEGED_ROUTE, self._routes(client))

    def test_unset_current_role_does_not_take_a_turned_off_membership(self):
        # No saved current role, and the only membership left is off. The
        # first-load path must not adopt it.
        self._owners(
            {
                self.link_lab_user_id: self.holder_id,
                self.link_vault_id: self.holder_id,
                self.link_retired_id: self.holder_id,
            }
        )
        self._link_active(self.link_lab_admin_id, False)
        self._current(None)
        client = self._signed_in()
        response = client.get(ADMIN_SCREEN)
        self._assert_admin_screen_closed(client, response)
        self.assertNotEqual(self.link_lab_admin_id, self._current())

    def _assert_admin_screen_closed(self, client, response):
        self.assertEqual(404, response.status_code)
        self.assertNotIn(PRIVILEGED_ROUTE, self._routes(client))

    def _switch(self, client, role_id):
        return client.post(SWITCH_URL, json={"role_id": role_id})

    def _signed_in(self):
        client = self.app.test_client()
        login = client.post(
            "/login",
            data={"email": EMAIL, "password": PASSWORD, "submit": "Login"},
        )
        self.assertIn(login.status_code, (302, 303))
        return client

    def _routes(self, client):
        with client.session_transaction() as sess:
            routes = sess.get("routes") or {}
        return routes

    def _current(self, link_id=...):
        with self.app.app_context():
            db_session.rollback()
            db_session.expire_all()
            user = db_session.query(models.User).filter_by(id=self.user_id).one()
            if link_id is ...:
                return user.current_user_role_id
            user.current_user_role_id = link_id
            db_session.commit()
            return link_id

    def _link_active(self, link_id, active):
        with self.app.app_context():
            db_session.rollback()
            db_session.expire_all()
            link = db_session.query(models.UserRole).filter_by(id=link_id).one()
            link.active = active
            db_session.commit()

    def _role_active(self, role_id, active):
        with self.app.app_context():
            db_session.rollback()
            db_session.expire_all()
            role = db_session.query(models.Role).filter_by(id=role_id).one()
            role.active = active
            db_session.commit()

    def _owners(self, owners):
        with self.app.app_context():
            db_session.rollback()
            db_session.expire_all()
            for link_id, user_id in owners.items():
                link = db_session.query(models.UserRole).filter_by(id=link_id).one()
                link.user_id = user_id
            db_session.commit()

    def _restore(self):
        with self.app.app_context():
            db_session.rollback()
            db_session.expire_all()
            user = db_session.query(models.User).filter_by(id=self.user_id).one()
            user.current_user_role_id = self.link_lab_admin_id
            for link_id in self.link_ids:
                link = db_session.query(models.UserRole).filter_by(id=link_id).one()
                link.user_id = self.user_id
                link.active = True
            for role_id, active in self.role_baseline.items():
                role = db_session.query(models.Role).filter_by(id=role_id).one()
                role.active = active
            db_session.commit()


if __name__ == "__main__":
    unittest.main()
