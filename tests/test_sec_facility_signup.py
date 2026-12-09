"""Anonymous registration must not publish facility model text.

/register is open without a login. Its facility dropdown lists every facility
with public set, including inactive ones. The option text has to be the
facility name alone. A description, and the organization id carried in the
model representation, must not be in the page.

/new_group uses the same facility field, but its template raises before that
field is rendered, so this file does not request that page.

These tests fail while the registration page still renders the model text.
They pass once that page shows facility names only.
"""
import os
import unittest
from html.parser import HTMLParser

os.environ.setdefault("SECRET_KEY", "test-secret")
os.environ.setdefault("SECURITY_PASSWORD_SALT", "test-salt")
os.environ.setdefault("DB_USER", "iggybase")
os.environ.setdefault("DB_PASSWORD", "change-me")
os.environ.setdefault("DB_HOST", "127.0.0.1")
os.environ.setdefault("DB_PORT", "3306")
os.environ["DATA_DB_NAME"] = "iggybase_sec_facsignup"
os.environ.setdefault("UPLOAD_FOLDER", "/tmp/iggybase-uploads")
os.environ.setdefault("FILE_FOLDER", "/tmp/iggybase-sec-facsignup-files")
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
        _cur.execute("DROP DATABASE IF EXISTS iggybase_sec_facsignup")
        _cur.execute(
            "CREATE DATABASE iggybase_sec_facsignup CHARACTER SET utf8mb4 "
            "COLLATE utf8mb4_unicode_ci"
        )
        _cur.execute(
            "GRANT ALL PRIVILEGES ON iggybase_sec_facsignup.* TO 'iggybase'@'%'"
        )
        _cur.execute("FLUSH PRIVILEGES")
    _conn.commit()
finally:
    _conn.close()

from iggybase import create_app
from iggybase.admin import models
from iggybase.database import db_session

# Distinct from every name, so a name-only label cannot contain these.
PUBLIC_NOTE = "INTERNALNOTE public facility billing setup"
PAUSED_NOTE = "INTERNALNOTE paused facility billing setup"
PRIVATE_NOTE = "INTERNALNOTE private facility billing setup"
ORG_NOTE = "INTERNALNOTE public organization billing setup"

PUBLIC_NAME = "Public Core"
PAUSED_NAME = "Paused Core"
PRIVATE_NAME = "Hidden Core"
ORG_NAME = "Visible Lab"
TYPE_NAME = "Academic Group"


def _add(model, **kwargs):
    row = model()
    for key, value in kwargs.items():
        setattr(row, key, value)
    db_session.add(row)
    return row


class _SelectParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.selects = {}
        self._select_id = None
        self._value = None
        self._parts = None

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "select":
            self._select_id = attributes.get("id")
            self.selects.setdefault(self._select_id, [])
        elif tag == "option" and self._select_id is not None:
            self._value = attributes.get("value", "")
            self._parts = []

    def handle_endtag(self, tag):
        if tag == "option" and self._parts is not None:
            text = "".join(self._parts).strip()
            self.selects[self._select_id].append((self._value, text))
            self._value = None
            self._parts = None
        elif tag == "select":
            self._select_id = None

    def handle_data(self, data):
        if self._parts is not None:
            self._parts.append(data)


def _selects(html):
    parser = _SelectParser()
    parser.feed(html)
    return parser.selects


def _labels(html, select_id):
    options = _selects(html).get(select_id)
    if options is None:
        raise AssertionError("no select#%s in page" % select_id)
    return [text for _value, text in options]


class FacilitySignupDisclosureTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_app()
        cls.app.testing = True
        cls.app.config["PROPAGATE_EXCEPTIONS"] = True
        with cls.app.app_context():
            root = _add(models.Organization, name="facility-root", active=True)
            db_session.flush()
            root.organization_id = root.id
            # Register hides organizations whose type id is 1. The listed
            # group uses a different type so it is eligible for that dropdown.
            org_type = _add(
                models.OrganizationType,
                id=2,
                name=TYPE_NAME,
                description="academic type",
                active=True,
                organization_id=root.id,
            )
            db_session.flush()
            visible = _add(
                models.Organization,
                name=ORG_NAME,
                description=ORG_NOTE,
                active=True,
                public=True,
                organization_id=root.id,
                parent_id=root.id,
                organization_type_id=org_type.id,
            )
            public = _add(
                models.Facility,
                name=PUBLIC_NAME,
                description=PUBLIC_NOTE,
                active=True,
                public=True,
                organization_id=root.id,
                root_organization_id=root.id,
            )
            paused = _add(
                models.Facility,
                name=PAUSED_NAME,
                description=PAUSED_NOTE,
                active=False,
                public=True,
                organization_id=root.id,
                root_organization_id=root.id,
            )
            private = _add(
                models.Facility,
                name=PRIVATE_NAME,
                description=PRIVATE_NOTE,
                active=True,
                public=False,
                organization_id=root.id,
                root_organization_id=root.id,
            )
            db_session.commit()
            cls.root_id = root.id
            cls.private_id = private.id
        db_session.remove()

    def setUp(self):
        db_session.remove()
        self.client = self.app.test_client()

    @classmethod
    def tearDownClass(cls):
        db_session.remove()

    def _anonymous_page(self, path):
        response = self.client.get(path)
        self.assertEqual(
            200,
            response.status_code,
            "signed-out GET %s returned %s" % (path, response.status_code),
        )
        self.assertNotIn(b"Please log in", response.data)
        return response.get_data(as_text=True)

    def _assert_name_only(self, html, select_id, names, secrets):
        labels = _labels(html, select_id)
        visible = [label for label in labels if label]
        self.assertCountEqual(names, visible, labels)
        for label in labels:
            self.assertNotIn("organization_id=", label)
            self.assertNotIn("description=", label)
            for secret in secrets:
                self.assertNotIn(secret, label)
        for secret in secrets:
            self.assertNotIn(secret, html)
        self.assertNotIn("organization_id=%d" % self.root_id, html)

    def test_anonymous_register_facility_labels_are_names_only(self):
        html = self._anonymous_page("/register")
        self._assert_name_only(
            html,
            "facility",
            [PUBLIC_NAME, PAUSED_NAME],
            [PUBLIC_NOTE, PAUSED_NOTE, PRIVATE_NOTE],
        )
        self.assertNotIn(PRIVATE_NAME, html)
        # The group dropdown already uses the organization name. Its note stays hidden.
        org_labels = _labels(html, "organization")
        self.assertIn(ORG_NAME, org_labels)
        self.assertNotIn(ORG_NOTE, html)
        facility_values = [
            value
            for value, text in _selects(html)["facility"]
            if text in (PUBLIC_NAME, PAUSED_NAME)
        ]
        # The option value may be the facility id. The private id must not be offered.
        self.assertNotIn(str(self.private_id), facility_values)
