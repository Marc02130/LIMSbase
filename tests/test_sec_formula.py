"""Summary CSV download must not emit spreadsheet formulas (formula injection).

A signed-in user can store a visible text value that starts with =, +, -, or @.
GET /<facility>/core/summary/<table>/download/ builds a CSV from those cells
with links turned off, then flask_excel writes the text as stored.

These tests fail while that file still contains a parsed cell whose text starts
with one of those characters. A fix passes when every such cell is neutralized
(for example by a leading single quote) and the original text is still present.
Ordinary values stay unchanged. A row outside the user's organizations is absent.

Two downloads are covered:

* oligo has a name column (rendered as a link on the summary, left raw on
  download), a plain text column, and a file column. The file column is the
  stored name joined to the file name, so a formula name is a formula there too.
* plain_label has only a non-link text column, so format_results does not rebuild
  the rows before the CSV writer.

Not covered here: the browser CSV button on the summary page
(iggybase/static/summary.js buttons:['csv']), table-query calculations, and
smallmolecule lipid_analysis.write_csv.
"""
import csv
import io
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
os.environ["DATA_DB_NAME"] = "iggybase_sec_formula"
os.environ.setdefault("UPLOAD_FOLDER", "/tmp/iggybase-uploads")
os.environ.setdefault("FILE_FOLDER", "/tmp/iggybase-formula-files")
os.environ.setdefault("ALLOWED_EXTENSIONS", "pdf,csv,txt")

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
        _cur.execute("DROP DATABASE IF EXISTS iggybase_sec_formula")
        _cur.execute(
            "CREATE DATABASE iggybase_sec_formula CHARACTER SET utf8mb4 "
            "COLLATE utf8mb4_unicode_ci"
        )
        _cur.execute(
            "GRANT ALL PRIVILEGES ON iggybase_sec_formula.* TO 'iggybase'@'%'"
        )
        _cur.execute("FLUSH PRIVILEGES")
    _conn.commit()
finally:
    _conn.close()

from flask_security.utils import hash_password
from iggybase import create_app
from iggybase.admin import models
from iggybase.database import Base, db_session, engine

PASSWORD = "formula-secret"
EMAIL = "formula@example.com"
OLIGO = "oligo"
PLAIN = "plain_label"
# Factory treats id 2 as a varchar and id 6 as a file column.
STRING_TYPE_ID = 2
FILE_TYPE_ID = 6

# Stored by a lab user. Each begins with a character a spreadsheet treats as a
# formula. The hyperlink uses a reserved domain and is never requested.
CELL_REF = "=A1"
CALLOUT = '=HYPERLINK("http://example.invalid/a","x")'
PLUS = "+2+2"
MINUS = "-3+3"
AT = "@SUM(1)"
SAFE_NAME = "oligo-ok"
SAFE_NOTE = "kept-text"
SAFE_LABEL = "plain-ok"
OUTSIDER_NAME = "=9+9"
FILE_FOR_CELL_REF = "notes.txt"
FILE_FOR_CALLOUT = "sheet.txt"

_TRIGGERS = ("=", "+", "-", "@")


def _add(model, **kwargs):
    row = model()
    for key, value in kwargs.items():
        setattr(row, key, value)
    db_session.add(row)
    return row


def _string_field(table, display_name, order, organization_id, table_id):
    return _add(
        models.Field,
        name=table + "-" + display_name,
        active=True,
        organization_id=organization_id,
        display_name=display_name,
        table_object_id=table_id,
        data_type_id=STRING_TYPE_ID,
        primary_key=False,
        unique=False,
        length=255,
        default="",
        order=order,
    )


def _seed_before_models():
    """Admin rows the dynamic table factory reads at import time."""
    if "iggybase.models" in sys.modules:
        raise AssertionError("iggybase.models was imported before the tables existed")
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
        id=FILE_TYPE_ID,
        name="file",
        active=True,
        organization_id=root.id,
        db_data_type="varchar",
    )
    oligo = _add(
        models.TableObject,
        name=OLIGO,
        display_name="Oligo",
        active=True,
        organization_id=root.id,
        admin_table=False,
    )
    plain = _add(
        models.TableObject,
        name=PLAIN,
        display_name="Plain Label",
        active=True,
        organization_id=root.id,
        admin_table=False,
    )
    db_session.flush()
    _string_field(OLIGO, "name", 1, root.id, oligo.id)
    _string_field(OLIGO, "note", 2, root.id, oligo.id)
    _add(
        models.Field,
        name=OLIGO + "-attachment",
        active=True,
        organization_id=root.id,
        display_name="attachment",
        table_object_id=oligo.id,
        data_type_id=FILE_TYPE_ID,
        primary_key=False,
        unique=False,
        default="",
        order=3,
    )
    # Not the name column, so it is not a link and format_results does not
    # rebuild the row before the CSV writer.
    _string_field(PLAIN, "label", 1, root.id, plain.id)
    db_session.commit()
    db_session.remove()


def _field_role(root_id, role_id, field, order):
    _add(
        models.FieldRole,
        name="fr-" + field.name,
        active=True,
        organization_id=root_id,
        role_id=role_id,
        field_id=field.id,
        display_name=field.display_name,
        visible=True,
        search_field=False,
        required=False,
        order=order,
    )


def _seed_world(app):
    with app.app_context():
        root = db_session.query(models.Organization).filter_by(name="facility-root").one()
        everyone = db_session.query(models.Organization).filter_by(name="Everyone").one()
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
        user = _add(
            models.User,
            name="formula-reader",
            email=EMAIL,
            password=hash_password(PASSWORD),
            fs_uniquifier=uuid.uuid4().hex,
            active=True,
            verified=True,
            organization_id=root.id,
        )
        db_session.flush()
        user_role = _add(
            models.UserRole,
            name="formula-reader-lab-user",
            active=True,
            organization_id=root.id,
            user_id=user.id,
            role_id=role.id,
        )
        db_session.flush()
        user.current_user_role_id = user_role.id
        _add(
            models.UserOrganization,
            name="formula-reader-root",
            active=True,
            organization_id=root.id,
            user_id=user.id,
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
        route = _add(
            models.Route,
            name="core-summary",
            active=True,
            organization_id=root.id,
            module_id=module.id,
            url_path="summary",
        )
        db_session.flush()
        _add(
            models.RouteRole,
            name="role-summary",
            active=True,
            organization_id=root.id,
            role_id=role.id,
            route_id=route.id,
        )

        for meta_name in ("table_object", "table_object_role"):
            _add(
                models.TableObject,
                name=meta_name,
                active=True,
                organization_id=root.id,
                admin_table=True,
            )
        db_session.flush()

        oligo = db_session.query(models.TableObject).filter_by(name=OLIGO).one()
        plain = db_session.query(models.TableObject).filter_by(name=PLAIN).one()
        _add(
            models.TableObjectRole,
            name="tor-" + OLIGO,
            active=True,
            organization_id=root.id,
            role_id=role.id,
            table_object_id=oligo.id,
            display_name="Oligo",
        )
        _add(
            models.TableObjectRole,
            name="tor-" + PLAIN,
            active=True,
            organization_id=root.id,
            role_id=role.id,
            table_object_id=plain.id,
            display_name="Plain Label",
        )
        oligo_fields = {
            row.display_name: row
            for row in db_session.query(models.Field).filter_by(table_object_id=oligo.id)
        }
        for display_name, order in (("name", 1), ("note", 2), ("attachment", 3)):
            _field_role(root.id, role.id, oligo_fields[display_name], order)
        plain_label = db_session.query(models.Field).filter_by(
            table_object_id=plain.id, display_name="label"
        ).one()
        _field_role(root.id, role.id, plain_label, 1)

        import iggybase.models as dynamic

        # Everyone is in org_ids. The outsider org is not.
        rows = [
            dynamic.Oligo(
                name=CELL_REF,
                note=SAFE_NOTE,
                attachment=FILE_FOR_CELL_REF,
                active=True,
                organization_id=everyone.id,
            ),
            dynamic.Oligo(
                name=CALLOUT,
                note="kept-too",
                attachment=FILE_FOR_CALLOUT,
                active=True,
                organization_id=everyone.id,
            ),
            dynamic.Oligo(
                name=SAFE_NAME,
                note=PLUS,
                attachment="a.txt",
                active=True,
                organization_id=everyone.id,
            ),
            dynamic.Oligo(
                name="oligo-minus",
                note=MINUS,
                attachment="b.txt",
                active=True,
                organization_id=everyone.id,
            ),
            dynamic.Oligo(
                name="oligo-at",
                note=AT,
                attachment="c.txt",
                active=True,
                organization_id=everyone.id,
            ),
            dynamic.Oligo(
                name=OUTSIDER_NAME,
                note="hidden-note",
                attachment="hidden.txt",
                active=True,
                organization_id=outsider.id,
            ),
            dynamic.PlainLabel(
                name="plain-formula",
                label=CELL_REF,
                active=True,
                organization_id=everyone.id,
            ),
            dynamic.PlainLabel(
                name="plain-at",
                label=AT,
                active=True,
                organization_id=everyone.id,
            ),
            dynamic.PlainLabel(
                name="plain-safe",
                label=SAFE_LABEL,
                active=True,
                organization_id=everyone.id,
            ),
        ]
        db_session.add_all(rows)
        db_session.commit()


def _parsed_cells(body):
    text = body.lstrip("\ufeff")
    return [cell for row in csv.reader(io.StringIO(text)) for cell in row]


def _assert_neutralized(testcase, body, payloads, exact_safe):
    """Parsed CSV cells must not start with a formula character.

    Quoting alone is not neutralization: csv.reader returns the stored text.
    The original payload must remain inside a cell so the value is not dropped.
    """
    cells = _parsed_cells(body)
    live = [cell for cell in cells if cell[:1] in _TRIGGERS]
    testcase.assertEqual([], live, body)
    for payload in payloads:
        testcase.assertTrue(
            any(payload in cell and cell[:1] not in _TRIGGERS for cell in cells),
            (payload, cells),
        )
    for safe in exact_safe:
        testcase.assertIn(safe, cells, cells)


class FormulaDownloadTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _seed_before_models()
        cls.app = create_app()
        cls.app.testing = True
        cls.app.config["PROPAGATE_EXCEPTIONS"] = True
        cls.app.config["WTF_CSRF_ENABLED"] = False
        # The download route writes CSV through flask_excel. The app does not
        # initialize that extension; the test does, so the response is a file.
        import flask_excel
        flask_excel.init_excel(cls.app)
        _seed_world(cls.app)

    def setUp(self):
        db_session.remove()

    @classmethod
    def tearDownClass(cls):
        db_session.remove()

    def test_summary_download_neutralizes_formula_text_and_file_cells(self):
        body = self._download(OLIGO)
        # The file column is "<name>/<file>". A formula name is a formula there.
        _assert_neutralized(
            self,
            body,
            [
                CELL_REF,
                CELL_REF + "/" + FILE_FOR_CELL_REF,
                CALLOUT,
                CALLOUT + "/" + FILE_FOR_CALLOUT,
                PLUS,
                MINUS,
                AT,
            ],
            [SAFE_NAME, SAFE_NOTE],
        )
        cells = _parsed_cells(body)
        self.assertFalse(any(OUTSIDER_NAME in cell for cell in cells), cells)
        self.assertFalse(any("hidden-note" in cell for cell in cells), cells)
        self.assertFalse(any("hidden.txt" in cell for cell in cells), cells)

    def test_summary_download_neutralizes_when_rows_are_not_reformatted(self):
        body = self._download(PLAIN)
        _assert_neutralized(self, body, [CELL_REF, AT], [SAFE_LABEL])
        cells = _parsed_cells(body)
        # The row name is not a visible column on this table.
        self.assertNotIn("plain-formula", cells)
        self.assertNotIn("plain-safe", cells)

    def _download(self, table):
        client = self.app.test_client()
        self._login(client)
        response = client.get("/lab/core/summary/%s/download/" % table)
        body = response.get_data(as_text=True)
        response.close()
        self.assertEqual(200, response.status_code, body[:2000])
        self.assertNotIn("<html", body.lower())
        return body

    def _login(self, client):
        login = client.post(
            "/login",
            data={"email": EMAIL, "password": PASSWORD, "submit": "Login"},
        )
        self.assertIn(login.status_code, (302, 303), login.get_data(as_text=True)[:1500])


if __name__ == "__main__":
    unittest.main()
