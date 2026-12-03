"""Lipid analysis must refuse oversized uploads before saving them, and must
not keep every data row from the files it does read.

These checks fail while that behavior is missing. A normal result file under
the limits is still accepted.
"""
import io
import os
import unittest
import uuid

os.environ.setdefault("SECRET_KEY", "test-secret")
os.environ.setdefault("SECURITY_PASSWORD_SALT", "test-salt")
os.environ.setdefault("DB_USER", "iggybase")
os.environ.setdefault("DB_PASSWORD", "change-me")
os.environ.setdefault("DB_HOST", "127.0.0.1")
os.environ.setdefault("DB_PORT", "3306")
os.environ["DATA_DB_NAME"] = "iggybase_lipid"
os.environ["UPLOAD_FOLDER"] = "/tmp/iggybase-lipid-uploads"
os.environ["FILE_FOLDER"] = "/tmp/iggybase-lipid-files"
os.environ.setdefault("ALLOWED_EXTENSIONS", "txt,csv,tsv")

import pymysql
from itsdangerous import URLSafeTimedSerializer
from werkzeug.test import EnvironBuilder

_ROOT_PASSWORD = os.environ.get("MYSQL_ROOT_PASSWORD", "change-me")
_conn = pymysql.connect(
    host=os.environ["DB_HOST"],
    port=int(os.environ["DB_PORT"]),
    user="root",
    password=_ROOT_PASSWORD,
)
try:
    with _conn.cursor() as _cur:
        _cur.execute("DROP DATABASE IF EXISTS iggybase_lipid")
        _cur.execute(
            "CREATE DATABASE iggybase_lipid CHARACTER SET utf8mb4 "
            "COLLATE utf8mb4_unicode_ci"
        )
        _cur.execute(
            "GRANT ALL PRIVILEGES ON iggybase_lipid.* TO 'iggybase'@'%'"
        )
        _cur.execute("FLUSH PRIVILEGES")
    _conn.commit()
finally:
    _conn.close()

from flask_security.utils import hash_password
from iggybase import create_app
from iggybase.admin import models
from iggybase.database import db_session, init_db

# Dynamic models query table_object as soon as the lipid route package is
# imported. The admin tables have to exist first.
init_db()
from iggybase.smallmolecule.lipid_analysis import LipidAnalysis

# A few megabytes. Larger lipid uploads must be refused.
MAX_LIPID_UPLOAD_BYTES = 4 * 1024 * 1024
# Combined data rows kept from the uploaded result files.
MAX_RETAINED_LIPID_ROWS = 10000

UPLOAD_DIR = os.path.join(os.environ["UPLOAD_FOLDER"], "lipid_analysis")
FILE1 = os.path.join(UPLOAD_DIR, "file1.txt")
FILE2 = os.path.join(UPLOAD_DIR, "file2.txt")
SENTINEL = b"sentinel-not-the-upload\n"
EMAIL = "lipid@example.com"
OTHER_EMAIL = "other@example.com"
PASSWORD = "placeholder"
HEADER = (
    b"LipidIon\tGroupTopPos\tRej.\tGroupPQ\tGroupS/N\tArea[c-1]\tNote\n"
)
URL = "/lab/smallmolecule/lipid_analysis/"


def _add(model, **kwargs):
    row = model()
    for key, value in kwargs.items():
        setattr(row, key, value)
    db_session.add(row)
    return row


def _seed_module():
    init_db()
    _add(models.Module, name="smallmolecule", blueprint=True, active=True)
    db_session.commit()


def _result_tsv(row_count):
    parts = [HEADER]
    for i in range(row_count):
        parts.append(
            ("Ion%s\t%s.5\t0\t0.9\t200\t10\trow\n" % (i, i)).encode()
        )
    return b"".join(parts)


def _oversized_tsv():
    prefix = b"Ion1\t1.5\t0\t0.9\t200\t10\t"
    pad = MAX_LIPID_UPLOAD_BYTES + 1 - len(HEADER) - len(prefix) - 1
    return HEADER + prefix + (b"x" * pad) + b"\n"


def _seed_world(app):
    with app.app_context():
        root = _add(models.Organization, name="facility-root", active=True)
        everyone = _add(models.Organization, name="Everyone", active=True)
        db_session.flush()
        root.organization_id = root.id
        everyone.organization_id = root.id
        lab = _add(
            models.Organization,
            name="visible-lab",
            active=True,
            organization_id=root.id,
            parent_id=root.id,
        )
        db_session.flush()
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
            name="lab-user",
            active=True,
            organization_id=root.id,
            facility_id=facility.id,
            level_id=level.id,
        )
        outsider_role = _add(
            models.Role,
            name="lab-outsider",
            active=True,
            organization_id=root.id,
            facility_id=facility.id,
            level_id=level.id,
        )
        db_session.flush()
        user = _add(
            models.User,
            name="lipid-user",
            email=EMAIL,
            password=hash_password(PASSWORD),
            fs_uniquifier=uuid.uuid4().hex,
            active=True,
            verified=True,
            organization_id=lab.id,
        )
        outsider = _add(
            models.User,
            name="other-user",
            email=OTHER_EMAIL,
            password=hash_password(PASSWORD),
            fs_uniquifier=uuid.uuid4().hex,
            active=True,
            verified=True,
            organization_id=lab.id,
        )
        db_session.flush()
        link = _add(
            models.UserRole,
            name="lipid-user-role",
            active=True,
            organization_id=root.id,
            user_id=user.id,
            role_id=role.id,
        )
        outsider_link = _add(
            models.UserRole,
            name="other-user-role",
            active=True,
            organization_id=root.id,
            user_id=outsider.id,
            role_id=outsider_role.id,
        )
        db_session.flush()
        user.current_user_role_id = link.id
        outsider.current_user_role_id = outsider_link.id
        for person, label in ((user, "lipid"), (outsider, "other")):
            _add(
                models.UserOrganization,
                name=label + "-org",
                active=True,
                organization_id=root.id,
                user_id=person.id,
                user_organization_id=lab.id,
                default_organization=True,
            )
        module = db_session.query(models.Module).filter_by(
            name="smallmolecule"
        ).one()
        _add(
            models.ModuleFacility,
            name="lab-smallmolecule",
            active=True,
            organization_id=root.id,
            facility_id=facility.id,
            module_id=module.id,
        )
        route = _add(
            models.Route,
            name="smallmolecule-lipid-analysis",
            active=True,
            organization_id=root.id,
            module_id=module.id,
            url_path="lipid_analysis",
        )
        db_session.flush()
        # Only the ordinary lab user who can open the screen is granted it.
        _add(
            models.RouteRole,
            name="lab-user-lipid-analysis",
            active=True,
            organization_id=root.id,
            role_id=role.id,
            route_id=route.id,
        )
        db_session.commit()


class LipidUploadLimitTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.makedirs(UPLOAD_DIR, exist_ok=True)
        _seed_module()
        cls.app = create_app()
        cls.app.testing = True
        cls.app.config["PROPAGATE_EXCEPTIONS"] = False
        _seed_world(cls.app)
        cls.small = _result_tsv(3)
        cls.many = _result_tsv(MAX_RETAINED_LIPID_ROWS + 1)
        cls.oversized = _oversized_tsv()
        cls.one_row = _result_tsv(1).replace(b"Ion0\t", b"Extra0\t")

    @classmethod
    def tearDownClass(cls):
        db_session.remove()

    def setUp(self):
        for path in (FILE1, FILE2):
            with open(path, "wb") as handle:
                handle.write(SENTINEL)

    def test_small_result_file_is_accepted(self):
        client = self._signed_in(EMAIL)
        self._post(client, self.small, self.one_row)
        # The screen template looks up other modules after the files are
        # saved. Acceptance is the saved bytes and the rows parsed from them.
        self.assertEqual(self.small, self._read(FILE1))
        self.assertEqual(self.one_row, self._read(FILE2))
        self.assertEqual(4, len(self._parse(FILE1, FILE2)))

    def test_parser_does_not_keep_every_data_row(self):
        # One more unique row than the cap, split across the two result files
        # the handler always passes to the parser.
        extra = _result_tsv(1).replace(b"Ion0\t", b"Extra0\t")
        first = os.path.join(UPLOAD_DIR, "rows-a.txt")
        second = os.path.join(UPLOAD_DIR, "rows-b.txt")
        with open(first, "wb") as handle:
            handle.write(self.many)
        with open(second, "wb") as handle:
            handle.write(extra)
        try:
            with self.app.test_request_context(URL):
                parsed = LipidAnalysis([first, second])
        except Exception as exc:
            self.assertNotIsInstance(
                exc, (KeyError, ValueError, FileNotFoundError, OSError)
            )
            return
        self.assertLessEqual(
            len(parsed.rows),
            MAX_RETAINED_LIPID_ROWS,
            "parser kept %s data rows" % len(parsed.rows),
        )

    def test_oversized_first_file_is_not_saved(self):
        client = self._signed_in(EMAIL)
        status, error = self._post(client, self.oversized, self.one_row)
        self._assert_refused(status, error)

    def test_oversized_second_file_is_not_saved(self):
        client = self._signed_in(EMAIL)
        status, error = self._post(client, self.one_row, self.oversized)
        self._assert_refused(status, error)

    def test_chunked_oversized_upload_is_not_saved(self):
        # gunicorn marks the stream terminated and chunked requests have no
        # usable Content-Length. Refusing only when that header is large
        # still saves the file.
        client = self._signed_in(EMAIL)
        token = self._signed_token(client)
        builder = EnvironBuilder(
            method="POST",
            path=URL,
            data=self._form(token, self.oversized, self.one_row),
        )
        environ = builder.get_environ()
        body = environ["wsgi.input"].read()
        builder.close()
        environ.pop("CONTENT_LENGTH", None)
        environ["HTTP_TRANSFER_ENCODING"] = "chunked"
        environ["wsgi.input_terminated"] = True
        environ["wsgi.input"] = io.BytesIO(body)
        environ["HTTP_COOKIE"] = self._cookie_header(client)
        status, error = self._call_wsgi(environ)
        self._assert_refused(status, error)

    def test_user_without_the_screen_does_not_write(self):
        client = self._signed_in(OTHER_EMAIL)
        self._post(client, self.small, self.one_row)
        self.assertEqual(SENTINEL, self._read(FILE1))
        self.assertEqual(SENTINEL, self._read(FILE2))

    def _assert_refused(self, status, error):
        file1 = self._read(FILE1)
        file2 = self._read(FILE2)
        self.assertEqual(
            (SENTINEL, SENTINEL),
            (file1, file2),
            "upload was saved (status=%s, error=%s, file1=%s bytes, file2=%s bytes)"
            % (status, error, len(file1), len(file2)),
        )
        self.assertIn(status, (400, 413), (status, error))

    def _parse(self, *paths):
        with self.app.test_request_context(URL):
            return LipidAnalysis(list(paths)).rows

    def _post(self, client, file1, file2):
        token = self._signed_token(client)
        try:
            response = client.post(URL, data=self._form(token, file1, file2))
        except Exception as exc:
            return None, exc
        return response.status_code, None

    def _form(self, token, file1, file2):
        return {
            "csrf_token": token,
            "retention_time_filter": "3",
            "group_pq_filter": "0.8",
            "group_sn_filter": "100",
            "group_area_filter": "0",
            "group_height_filter": "0",
            "file1": (io.BytesIO(file1), "results.txt"),
            "file2": (io.BytesIO(file2), "results-2.txt"),
            "blank": "",
            "mult_factor": "3",
            "remove_cols": "Height",
            "normalize": "none",
            "class_stats": "",
            "submit": "Submit",
        }

    def _call_wsgi(self, environ):
        captured = {}

        def start_response(status, headers, exc_info=None):
            captured["status"] = status
            return lambda data: None

        try:
            chunks = self.app.wsgi_app(environ, start_response)
            b"".join(chunks)
            if hasattr(chunks, "close"):
                chunks.close()
        except Exception as exc:
            return None, exc
        code = int(captured["status"].split()[0])
        return code, None

    def _cookie_header(self, client):
        parts = []
        for cookie in client._cookies.values():
            parts.append("%s=%s" % (cookie.key, cookie.value))
        return "; ".join(parts)

    def _signed_in(self, email):
        client = self.app.test_client()
        page = client.get("/login")
        html = page.get_data(as_text=True)
        self.assertEqual(200, page.status_code, html[:500])
        token = self._form_token(html)
        signed_in = client.post(
            "/login",
            data={
                "email": email,
                "password": PASSWORD,
                "submit": "Login",
                "csrf_token": token,
            },
        )
        self.assertIn(signed_in.status_code, (302, 303), signed_in.status_code)
        return client

    def _form_token(self, html):
        marker = 'name="csrf_token"'
        self.assertIn(marker, html)
        start = html.find(marker)
        value = 'value="'
        at = html.find(value, start)
        if at == -1 or at > start + 200:
            at = html.rfind(value, 0, start)
        at += len(value)
        return html[at:html.find('"', at)]

    def _signed_token(self, client):
        with client.session_transaction() as sess:
            raw = sess.get("csrf_token")
            if not raw:
                raw = "csrf-placeholder"
                sess["csrf_token"] = raw
        serializer = URLSafeTimedSerializer(
            self.app.secret_key, salt="wtf-csrf-token"
        )
        return serializer.dumps(raw)

    def _read(self, path):
        with open(path, "rb") as handle:
            return handle.read()


if __name__ == "__main__":
    unittest.main()
