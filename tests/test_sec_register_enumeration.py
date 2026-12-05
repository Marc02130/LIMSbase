"""Anonymous registration must not reveal which accounts are already stored.

The public /register form runs unique_field on the submitted username and
email and renders that validator's error. These tests submit the real form,
including its CSRF token, and compare that response with the same submission
for a value that is not stored. They fail while a stored value adds an error
the unknown value does not.

/new_group calls the same validator for an organization name. Rendering
that page raises UndefinedError on organization_type, and the anonymous
response is a redirect to login that does not include the unique-field
sentence, so that page is not asserted here. Login uses Flask-Security's
login form, not this validator, and is not covered here.
"""
import difflib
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
os.environ["DATA_DB_NAME"] = "iggybase_regenum"
os.environ.setdefault("UPLOAD_FOLDER", "/tmp/iggybase-uploads")
os.environ.setdefault("FILE_FOLDER", "/tmp/iggybase-regenum-files")
os.environ.setdefault("ALLOWED_EXTENSIONS", "pdf,csv")

import pymysql

_SCHEMA = os.environ["DATA_DB_NAME"]
_SCHEMA_SQL = (
    "DROP DATABASE IF EXISTS %s; "
    "CREATE DATABASE %s CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
) % (_SCHEMA, _SCHEMA)


def _recreate_schema():
    attempts = (
        {
            "user": "root",
            "password": os.environ.get("MYSQL_ROOT_PASSWORD", "change-me"),
            "host": os.environ["DB_HOST"],
            "port": int(os.environ["DB_PORT"]),
        },
        {
            "user": os.environ["DB_USER"],
            "password": os.environ["DB_PASSWORD"],
            "host": os.environ["DB_HOST"],
            "port": int(os.environ["DB_PORT"]),
        },
    )
    errors = []
    for kwargs in attempts:
        try:
            conn = pymysql.connect(**kwargs)
        except pymysql.Error as exc:
            errors.append(str(exc))
            continue
        try:
            with conn.cursor() as cursor:
                for statement in _SCHEMA_SQL.split(";"):
                    if statement.strip():
                        cursor.execute(statement)
            conn.commit()
            return
        except pymysql.Error as exc:
            errors.append(str(exc))
        finally:
            conn.close()
    raise RuntimeError("could not recreate %s: %s" % (_SCHEMA, "; ".join(errors)))


_recreate_schema()

from iggybase import create_app
from iggybase.admin import models
from iggybase.database import db_session, init_db

STORED_EMAIL = "enum-stored-user@example.com"
STORED_NAME = "enumstoreduser"
# Form filler only. Not a stored credential.
_PLACEHOLDER_PASSWORD = "placeholder-password"

_FORM_TOKEN = re.compile(
    r'name="csrf_token"[^>]*value="([^"]+)"|value="([^"]+)"[^>]*name="csrf_token"'
)
_CSRF_VALUE = re.compile(
    r'(name="csrf_token"[^>]*value=")[^"]+(")|'
    r'(value=")[^"]+("[^>]*name="csrf_token")|'
    r'(name="csrf-token" content=")[^"]+(")'
)
# Phrases the unique-field validator, or Flask-Security's own uniqueness
# errors, use to tell a visitor the submitted value is already stored.
_ORACLE = (
    "this email exists",
    "this name exists",
    "please choose a different",
    "reset your password",
    "already associated with an account",
    "already exists",
    "duplicate entry",
)


def _add(model, **kwargs):
    row = model()
    for key, value in kwargs.items():
        setattr(row, key, value)
    db_session.add(row)
    return row


def _csrf(html):
    match = _FORM_TOKEN.search(html)
    if match is None:
        raise AssertionError("registration page did not include a form token")
    return next(group for group in match.groups() if group)


def _canonical(html, email, name):
    redacted = _CSRF_VALUE.sub(
        lambda match: "%sTOKEN%s" % (match.group(1) or match.group(3) or match.group(5),
                                     match.group(2) or match.group(4) or match.group(6)),
        html,
    )
    return redacted.replace(email, "CANDIDATE_EMAIL").replace(name, "CANDIDATE_NAME")


def _fresh(prefix):
    return prefix + uuid.uuid4().hex[:12]


class RegisterEnumerationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        init_db()
        cls.app = create_app()
        cls.app.testing = True
        with cls.app.app_context():
            root = _add(models.Organization, name="facility-root", active=True, public=False)
            db_session.flush()
            root.organization_id = root.id
            _add(
                models.User,
                name=STORED_NAME,
                email=STORED_EMAIL,
                first_name="Stored",
                last_name="Account",
                fs_uniquifier=uuid.uuid4().hex,
                active=True,
                verified=True,
                organization_id=root.id,
            )
            db_session.commit()
            cls.user_count = db_session.query(models.User).count()

    @classmethod
    def tearDownClass(cls):
        db_session.remove()

    def test_known_email_matches_unknown_email(self):
        known = self._register(STORED_NAME + "x", STORED_EMAIL)
        unknown = self._register(_fresh("freshname"), _fresh("fresh") + "@example.com")
        self._assert_indistinguishable(known, unknown)

    def test_known_username_matches_unknown_username(self):
        known = self._register(STORED_NAME, _fresh("fresh") + "@example.com")
        unknown = self._register(_fresh("freshname"), _fresh("other") + "@example.com")
        self._assert_indistinguishable(known, unknown)

    def test_known_email_case_variant_matches_unknown_email(self):
        known = self._register(STORED_NAME + "y", STORED_EMAIL.upper())
        unknown = self._register(_fresh("freshname"), _fresh("case") + "@example.com")
        self._assert_indistinguishable(known, unknown)

    def test_known_username_case_variant_matches_unknown_username(self):
        known = self._register(STORED_NAME.upper(), _fresh("case") + "@example.com")
        unknown = self._register(_fresh("freshname"), _fresh("other") + "@example.com")
        self._assert_indistinguishable(known, unknown)

    def test_two_unknown_registrations_match(self):
        left = self._register(_fresh("freshname"), _fresh("left") + "@example.com")
        right = self._register(_fresh("freshname"), _fresh("right") + "@example.com")
        self._assert_indistinguishable(left, right)

    def test_probing_registration_does_not_insert_an_account(self):
        before = self._counts()
        self._register(STORED_NAME, STORED_EMAIL)
        self._register(_fresh("freshname"), _fresh("fresh") + "@example.com")
        after = self._counts()
        self.assertEqual(before, after)

    def _register(self, name, email):
        client = self.app.test_client()
        page = client.get("/register")
        html = page.get_data(as_text=True)
        self.assertEqual(200, page.status_code, html[:800])
        self.assertNotIn("/login", page.headers.get("Location", ""))
        response = client.post(
            "/register",
            data={
                "csrf_token": _csrf(html),
                "name": name,
                "email": email,
                "first_name": "Ada",
                "last_name": "Lovelace",
                "address_1": "1 Lab Road",
                "city": "Cambridge",
                "state": "MA",
                "postcode": "02139",
                "password": _PLACEHOLDER_PASSWORD,
                "password_confirm": _PLACEHOLDER_PASSWORD,
                "submit": "Register",
            },
        )
        return _Outcome(response, email, name)

    def _counts(self):
        with self.app.app_context():
            return db_session.query(models.User).count()

    def _assert_indistinguishable(self, known, unknown, form_name="register_user_form"):
        known_html = known.response.get_data(as_text=True)
        unknown_html = unknown.response.get_data(as_text=True)
        self.assertEqual(
            200,
            known.response.status_code,
            known_html[:800],
        )
        self.assertEqual(known.response.status_code, unknown.response.status_code)
        self.assertIn(form_name, known_html)
        self.assertIn(form_name, unknown_html)
        known_view = _canonical(known_html, known.email, known.name)
        unknown_view = _canonical(unknown_html, unknown.email, unknown.name)
        if known_view != unknown_view:
            diff = "".join(
                difflib.unified_diff(
                    unknown_view.splitlines(keepends=True),
                    known_view.splitlines(keepends=True),
                    fromfile="unknown",
                    tofile="stored",
                )
            )
            self.fail("stored and unknown submissions are distinguishable:\n" + diff)
        folded = (known_html + unknown_html).lower()
        for phrase in _ORACLE:
            self.assertNotIn(phrase, folded)


class _Outcome(object):
    def __init__(self, response, email, name):
        self.response = response
        self.email = email
        self.name = name


if __name__ == "__main__":
    unittest.main()
