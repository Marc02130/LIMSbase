"""Signed-in Home must not send the browser to another site.

The navbar Home link is /home. That route redirects to the signed-in user's
home_page, or to the role's default_home when home_page is empty. A person
whose role may edit another user in the same groups can save that address
through /<facility>/core/update_table_rows/user, the same JSON the summary
screens post.

These tests sign in as that editor, save an address on another site, then
sign in as the person whose row was saved and open /home. The browser must
stay on this application. They fail while /home redirects to the stored
address.
"""
import hashlib
import os
import re
import unittest
import uuid
from urllib.parse import urlparse

os.environ.setdefault("SECRET_KEY", "test-secret")
os.environ.setdefault("SECURITY_PASSWORD_SALT", "test-salt")
os.environ.setdefault("DB_USER", "iggybase")
os.environ.setdefault("DB_PASSWORD", "change-me")
os.environ.setdefault("DB_HOST", "127.0.0.1")
os.environ.setdefault("DB_PORT", "3306")
os.environ["DATA_DB_NAME"] = "iggybase_sec_home"
os.environ.setdefault("UPLOAD_FOLDER", "/tmp/iggybase-uploads")
os.environ.setdefault("FILE_FOLDER", "/tmp/iggybase-files")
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
        _cur.execute("DROP DATABASE IF EXISTS iggybase_sec_home")
        _cur.execute(
            "CREATE DATABASE iggybase_sec_home CHARACTER SET utf8mb4 "
            "COLLATE utf8mb4_unicode_ci"
        )
        _cur.execute(
            "GRANT ALL PRIVILEGES ON iggybase_sec_home.* TO 'iggybase'@'%'"
        )
        _cur.execute(
            "GRANT ALL PRIVILEGES ON iggybase_sec_home.* TO 'iggybase'@'localhost'"
        )
        _cur.execute("FLUSH PRIVILEGES")
    _conn.commit()
finally:
    _conn.close()

from flask_security.utils import hash_password
from iggybase import create_app
from iggybase.admin import models
from iggybase.database import Base, db_session, engine
from iggybase.web_files.constants import READ_ONLY, READ_WRITE

# Obvious placeholders. The stored column is the hash of each value.
EDITOR_EMAIL = "editor@example.com"
EDITOR_PASSWORD = "editor-placeholder"
VICTIM_EMAIL = "victim@example.com"
VICTIM_PASSWORD = "victim-placeholder"
OTHER_EMAIL = "other@example.com"
OTHER_PASSWORD = "other-placeholder"
STRING_TYPE_ID = 2
SAFE_HOME = "/lab/core/home/"
# Each value fits the home_page column (varchar 50). Opening /home with
# one of these stored sends the browser to attacker.example.
OFF_SITE = (
    "https://attacker.example/",
    "http://attacker.example/",
    "//attacker.example/",
    "https://user@attacker.example/",
    " https://attacker.example/",
)
_FORM_TOKEN = re.compile(
    r'name="csrf_token"[^>]*value="([^"]+)"|value="([^"]+)"[^>]*name="csrf_token"'
)
_LOCAL_HOSTS = {"localhost", "127.0.0.1"}


def _add(model, **kwargs):
    row = model()
    for key, value in kwargs.items():
        setattr(row, key, value)
    db_session.add(row)
    return row


def _seed_before_models():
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
    db_session.commit()
    db_session.remove()


def _user(name, email, password_hash, organization_id, role_id, home_page):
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
        home_page=home_page,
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
    _add(
        models.UserOrganization,
        name=name + "-org",
        active=True,
        organization_id=organization_id,
        user_id=user.id,
        user_organization_id=organization_id,
        default_organization=True,
    )
    return user


def _seed_world(app, editor_hash, victim_hash, other_hash):
    with app.app_context():
        root = db_session.query(models.Organization).filter_by(name="facility-root").one()
        lab = _add(
            models.Organization,
            name="lab-org",
            active=True,
            organization_id=root.id,
            parent_id=root.id,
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
        role = _add(
            models.Role,
            name="lab-editor",
            active=True,
            organization_id=root.id,
            facility_id=facility.id,
            level_id=level.id,
            default_home=SAFE_HOME,
        )
        db_session.flush()
        editor = _user("editor", EDITOR_EMAIL, editor_hash, lab.id, role.id, SAFE_HOME)
        victim = _user("victim", VICTIM_EMAIL, victim_hash, lab.id, role.id, SAFE_HOME)
        other = _user("other", OTHER_EMAIL, other_hash, lab.id, role.id, SAFE_HOME)
        core = db_session.query(models.Module).filter_by(name="core").one()
        _add(
            models.ModuleFacility,
            name="lab-core",
            active=True,
            organization_id=root.id,
            facility_id=facility.id,
            module_id=core.id,
        )
        update_route = _add(
            models.Route,
            name="core-update-table-rows",
            active=True,
            organization_id=root.id,
            module_id=core.id,
            url_path="update_table_rows",
        )
        entry_route = _add(
            models.Route,
            name="core-multiple-entry",
            active=True,
            organization_id=root.id,
            module_id=core.id,
            url_path="multiple_entry",
        )
        db_session.flush()
        for route, label in ((update_route, "update"), (entry_route, "entry")):
            _add(
                models.RouteRole,
                name="editor-" + label,
                active=True,
                organization_id=root.id,
                role_id=role.id,
                route_id=route.id,
            )

        def table_object(name):
            row = _add(
                models.TableObject,
                name=name,
                active=True,
                organization_id=root.id,
                admin_table=True,
                display_name=name,
            )
            db_session.flush()
            return row

        # get_table and the summary query resolve these rows.
        for name in ("table_object", "table_object_role", "user", "role"):
            row = table_object(name)
            _add(
                models.TableObjectRole,
                name="tor-" + name,
                active=True,
                organization_id=root.id,
                role_id=role.id,
                table_object_id=row.id,
                display_name=name,
            )
            if name == "user":
                user_table = row
            elif name == "role":
                role_table = row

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
            default="",
            length=50,
            order=1,
        )
        name_field = _add(
            models.Field,
            name="user-name",
            active=True,
            organization_id=root.id,
            display_name="name",
            table_object_id=user_table.id,
            data_type_id=STRING_TYPE_ID,
            primary_key=False,
            unique=False,
            default="",
            length=50,
            order=2,
        )
        default_field = _add(
            models.Field,
            name="role-default-home",
            active=True,
            organization_id=root.id,
            display_name="default_home",
            table_object_id=role_table.id,
            data_type_id=STRING_TYPE_ID,
            primary_key=False,
            unique=False,
            default="",
            length=100,
            order=1,
        )
        db_session.flush()
        _add(
            models.FieldRole,
            name="fr-home",
            active=True,
            organization_id=root.id,
            role_id=role.id,
            field_id=home_field.id,
            visible=True,
            permission_id=READ_WRITE,
            display_name="home_page",
            order=1,
        )
        _add(
            models.FieldRole,
            name="fr-name",
            active=True,
            organization_id=root.id,
            role_id=role.id,
            field_id=name_field.id,
            visible=True,
            permission_id=READ_ONLY,
            display_name="name",
            order=2,
        )
        _add(
            models.FieldRole,
            name="fr-default-home",
            active=True,
            organization_id=root.id,
            role_id=role.id,
            field_id=default_field.id,
            visible=True,
            permission_id=READ_WRITE,
            display_name="default_home",
            order=1,
        )
        db_session.commit()
        return {
            "editor_id": editor.id,
            "victim_id": victim.id,
            "other_id": other.id,
            "role_id": role.id,
        }


def _browser_leaves(location):
    """True when a browser that follows this Location leaves this application.

    A same-site path starts with one slash. Two slashes, a backslash, or an
    absolute URL whose host is not this application all load another site.
    """
    if location is None:
        return False
    text = str(location)
    stripped = text.lstrip()
    if stripped.startswith("\\") or stripped.startswith("/\\") or stripped.startswith("//"):
        return True
    if any(mark in text for mark in ("\\", "\t", "\r", "\n")):
        return True
    parsed = urlparse(stripped)
    if parsed.scheme and parsed.scheme not in ("http", "https"):
        return True
    host = (parsed.hostname or "").lower()
    if host:
        return host not in _LOCAL_HOSTS
    return False


class HomeRedirectTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _seed_before_models()
        cls.app = create_app()
        cls.app.testing = True
        cls.app.config["PROPAGATE_EXCEPTIONS"] = True
        with cls.app.app_context():
            editor_hash = hash_password(EDITOR_PASSWORD)
            victim_hash = hash_password(VICTIM_PASSWORD)
            other_hash = hash_password(OTHER_PASSWORD)
        ids = _seed_world(cls.app, editor_hash, victim_hash, other_hash)
        for key, value in ids.items():
            setattr(cls, key, value)

    @classmethod
    def tearDownClass(cls):
        db_session.remove()

    def tearDown(self):
        self._restore()

    def test_saved_home_page_does_not_leave_the_application(self):
        for address in OFF_SITE:
            with self.subTest(address=address):
                saved = self._save_user_column(self.victim_id, "home_page", address)
                response = self._open_home(VICTIM_EMAIL, VICTIM_PASSWORD)
                self.assertFalse(
                    _browser_leaves(response.headers.get("Location")),
                    "opening /home followed %s after the editor saved %s "
                    "(update status %s, stored %s)"
                    % (
                        response.headers.get("Location"),
                        address,
                        saved.status_code,
                        self._column("user", self.victim_id, "home_page"),
                    ),
                )
                self._restore()

    def test_same_site_home_page_stays_on_this_application(self):
        saved = self._save_user_column(self.victim_id, "home_page", SAFE_HOME)
        response = self._open_home(VICTIM_EMAIL, VICTIM_PASSWORD)
        self.assertLess(response.status_code, 400, saved.get_data(as_text=True)[:500])
        self.assertFalse(_browser_leaves(response.headers.get("Location")))

    def test_editing_one_user_does_not_send_another_user_off_site(self):
        # The editor is allowed to change the victim. The other account was
        # not the row in that request, so opening Home as that account must
        # stay on this application even when the victim's address is off site.
        self._save_user_column(self.victim_id, "home_page", OFF_SITE[0])
        response = self._open_home(OTHER_EMAIL, OTHER_PASSWORD)
        self.assertFalse(
            _browser_leaves(response.headers.get("Location")),
            response.headers.get("Location"),
        )
        self.assertEqual(SAFE_HOME, self._column("user", self.other_id, "home_page"))

    def test_empty_home_page_does_not_follow_an_off_site_role_default(self):
        # home() uses the role default when the user's home page is empty.
        # The editor can clear the user's address. The role column is the
        # other value that same route redirects to.
        for address in ("https://attacker.example/", "//attacker.example/"):
            with self.subTest(address=address):
                cleared = self._save_user_column(self.victim_id, "home_page", None)
                role_update = self._save_role_default(address)
                # Bulk update refuses the role table, and the form path errors
                # before it saves. The route still reads the stored column, so
                # the address is placed there and /home is opened.
                self._store_role_default(address)
                self._store_user_home(self.victim_id, None)
                response = self._open_home(VICTIM_EMAIL, VICTIM_PASSWORD)
                self.assertFalse(
                    _browser_leaves(response.headers.get("Location")),
                    "opening /home followed %s from role default %s "
                    "(user update %s, role update %s)"
                    % (
                        response.headers.get("Location"),
                        address,
                        cleared.status_code,
                        role_update.status_code,
                    ),
                )
                self._restore()

    def _save_user_column(self, user_id, column, value):
        client = self.app.test_client()
        signed_in = self._login(client, EDITOR_EMAIL, EDITOR_PASSWORD)
        self.assertIn(signed_in.status_code, (302, 303), signed_in.get_data(as_text=True)[:500])
        return client.post(
            "/lab/core/update_table_rows/user",
            json={
                "updates": {"user": {column: value}},
                "ids": ["user-%s" % user_id],
                "message_fields": [],
            },
            headers={"X-CSRFToken": self._csrf(client)},
        )

    def _save_role_default(self, address):
        # Bulk update refuses every admin table except user. The form save
        # is the other path that accepts a role field the role may write.
        client = self.app.test_client()
        self._login(client, EDITOR_EMAIL, EDITOR_PASSWORD)
        bulk = client.post(
            "/lab/core/update_table_rows/role",
            json={
                "updates": {"role": {"default_home": address}},
                "ids": ["role-%s" % self.role_id],
                "message_fields": [],
            },
            headers={"X-CSRFToken": self._csrf(client)},
        )
        previous = self.app.config["PROPAGATE_EXCEPTIONS"]
        self.app.config["PROPAGATE_EXCEPTIONS"] = False
        try:
            form = client.post(
                "/lab/core/multiple_entry/role/%5B%22lab-editor%22%5D",
                data={
                    "max_depth": "0",
                    "main_table": "role",
                    "base_instance": "lab-editor",
                    "row_counter": "1",
                    "csrf_token": self._csrf(client),
                    "data_entry-role-default_home-%s-1" % self.role_id: address,
                },
            )
        finally:
            self.app.config["PROPAGATE_EXCEPTIONS"] = previous
        form.bulk_status = bulk.status_code
        return form

    def _store_role_default(self, address):
        with self.app.app_context():
            db_session.remove()
            role = db_session.get(models.Role, self.role_id)
            role.default_home = address
            db_session.commit()

    def _store_user_home(self, user_id, address):
        with self.app.app_context():
            db_session.remove()
            user = db_session.get(models.User, user_id)
            user.home_page = address
            db_session.commit()

    def _open_home(self, email, password):
        client = self.app.test_client()
        signed_in = self._login(client, email, password)
        self.assertIn(signed_in.status_code, (302, 303), signed_in.get_data(as_text=True)[:500])
        return client.get("/home")

    def _login(self, client, email, password):
        page = client.get("/login")
        html = page.get_data(as_text=True)
        self.assertEqual(200, page.status_code, html[:800])
        found = _FORM_TOKEN.search(html)
        self.assertIsNotNone(found, html[:800])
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

    def _column(self, table, row_id, column):
        with self.app.app_context():
            db_session.remove()
            model = {"user": models.User, "role": models.Role}[table]
            row = db_session.get(model, row_id)
            return getattr(row, column)

    def _restore(self):
        with self.app.app_context():
            db_session.remove()
            for user_id in (self.editor_id, self.victim_id, self.other_id):
                user = db_session.get(models.User, user_id)
                user.home_page = SAFE_HOME
            role = db_session.get(models.Role, self.role_id)
            role.default_home = SAFE_HOME
            db_session.commit()
            db_session.remove()


if __name__ == "__main__":
    unittest.main()
