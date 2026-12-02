"""Lipid analysis must refuse oversized uploads before keeping the table.

The handler at /<facility>/smallmolecule/lipid_analysis/ saves both files and
LipidAnalysis.get_rows_from_files stores every data row before any filter.
These limits are the contract for a fix:

- Reject a lipid upload whose body is larger than MAX_LIPID_UPLOAD_BYTES.
  Do not open the destination files for writing on the way to that refusal.
- Stop reading once MAX_LIPID_DATA_ROWS data rows have been stored, including
  when the extra rows are in the second file. Do not read the rest of the
  table, and do not leave the destination files behind.

A table under both limits is still parsed. The tests expect a client error
(400 or 413) for a table over either limit. They fail while the handler
accepts and retains the whole table.

Run from the repository root:

    python -m unittest tests.test_sec_lipid_upload -v
"""
import builtins
import io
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
os.environ["DATA_DB_NAME"] = "iggybase_lipid"
os.environ["UPLOAD_FOLDER"] = "/tmp/iggybase-lipid-uploads"
os.environ["FILE_FOLDER"] = "/tmp/iggybase-lipid-files"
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

# core.routes imports iggybase.models, which queries table_object at import.
# The admin tables have to exist before that import.
init_db()
from iggybase.smallmolecule import lipid_analysis as lipid_mod
from iggybase.smallmolecule.lipid_analysis import LipidAnalysis

# A result table of a few thousand lipids fits. A multi-gigabyte upload does not.
MAX_LIPID_UPLOAD_BYTES = 8 * 1024 * 1024
MAX_LIPID_DATA_ROWS = 20000
# One header line, plus the single data row that crosses the cap.
_READ_SLACK = 2

EMAIL = "lipid@example.com"
OTHER_EMAIL = "lipid-other@example.com"
PASSWORD = "placeholder"
_ROUTE = "/lab/smallmolecule/lipid_analysis/"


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


def _seed_world(app):
    with app.app_context():
        root = _add(models.Organization, name="facility-root", active=True)
        everyone = _add(models.Organization, name="Everyone", active=True)
        db_session.flush()
        root.organization_id = root.id
        everyone.organization_id = root.id
        db_session.flush()
        level = _add(
            models.Level, name="user", active=True, order=1, organization_id=root.id
        )
        facility = _add(
            models.Facility,
            name="lab",
            active=True,
            organization_id=root.id,
            root_organization_id=root.id,
        )
        db_session.flush()
        allowed = _add(
            models.Role,
            name="lab-user",
            active=True,
            organization_id=root.id,
            facility_id=facility.id,
            level_id=level.id,
        )
        denied = _add(
            models.Role,
            name="lab-other",
            active=True,
            organization_id=root.id,
            facility_id=facility.id,
            level_id=level.id,
        )
        db_session.flush()
        analyst = _add(
            models.User,
            name="analyst",
            email=EMAIL,
            password=hash_password(PASSWORD),
            fs_uniquifier=uuid.uuid4().hex,
            active=True,
            verified=True,
            organization_id=root.id,
        )
        outsider = _add(
            models.User,
            name="outsider",
            email=OTHER_EMAIL,
            password=hash_password(PASSWORD),
            fs_uniquifier=uuid.uuid4().hex,
            active=True,
            verified=True,
            organization_id=root.id,
        )
        db_session.flush()
        analyst_role = _add(
            models.UserRole,
            name="analyst-lab-user",
            active=True,
            organization_id=root.id,
            user_id=analyst.id,
            role_id=allowed.id,
        )
        outsider_role = _add(
            models.UserRole,
            name="outsider-lab-other",
            active=True,
            organization_id=root.id,
            user_id=outsider.id,
            role_id=denied.id,
        )
        db_session.flush()
        analyst.current_user_role_id = analyst_role.id
        outsider.current_user_role_id = outsider_role.id
        for user, label in ((analyst, "analyst"), (outsider, "outsider")):
            _add(
                models.UserOrganization,
                name=label + "-root",
                active=True,
                organization_id=root.id,
                user_id=user.id,
                user_organization_id=root.id,
                default_organization=True,
            )
        module = db_session.query(models.Module).filter_by(name="smallmolecule").one()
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
        # Only lab-user may open the screen. lab-other is signed in at the
        # same facility and has no RouteRole for it.
        _add(
            models.RouteRole,
            name="lab-user-lipid-analysis",
            active=True,
            organization_id=root.id,
            role_id=allowed.id,
            route_id=route.id,
        )
        db_session.commit()


def _table(data_rows, start=0):
    """TSV the parser stores: one header and one dictionary per data row.

    ``start`` keeps LipidIon values unique across the two files. The parser
    keys rows by ion and retention time, so a repeated ion replaces the
    earlier row instead of adding one.
    """
    lines = ["LipidIon\tGroupTopPos\tRej.\tGroupPQ\tGroupS/N"]
    for offset in range(data_rows):
        lines.append("ion%06d\t4.5\t0\t0.9\t200" % (start + offset))
    return ("\n".join(lines) + "\n").encode("ascii")


class _FailedResponse:
    """Stand-in when the error page itself raises after the handler ran."""

    status_code = 500

    def __init__(self, exc):
        self._body = str(exc).encode("utf-8", "replace")

    def get_data(self, as_text=False):
        if as_text:
            return self._body.decode("utf-8", "replace")
        return self._body


def _form(file1, file2):
    return {
        "retention_time_filter": "3",
        "group_pq_filter": "0.8",
        "group_sn_filter": "100",
        "group_area_filter": "0",
        "group_height_filter": "0",
        "blank": "",
        "mult_factor": "3",
        "remove_cols": "",
        "normalize": "none",
        "file1": (io.BytesIO(file1), "results.txt"),
        "file2": (io.BytesIO(file2), "results2.txt"),
    }


class _ReadCounter:
    """Counts lines the lipid parser actually pulls from each upload."""

    def __init__(self):
        self.lines = {"file1.txt": 0, "file2.txt": 0}
        self.writes = []
        self._real_open = builtins.open
        self._previous = lipid_mod.__dict__.get("open", None)
        self._had_open = "open" in lipid_mod.__dict__

    def __enter__(self):
        counter = self

        def counting_open(path, mode="r", *args, **kwargs):
            handle = counter._real_open(path, mode, *args, **kwargs)
            name = os.path.basename(os.fspath(path))
            text_read = "r" in mode and "b" not in mode
            if name in counter.lines and text_read:
                return _CountingText(handle, counter.lines, name)
            return handle

        def write_open(path, mode="r", *args, **kwargs):
            if isinstance(path, (str, os.PathLike)):
                text = os.fspath(path)
                name = os.path.basename(text)
                if name in counter.lines and any(
                    flag in mode for flag in ("w", "a", "x")
                ):
                    counter.writes.append(text)
            return counter._real_open(path, mode, *args, **kwargs)

        lipid_mod.open = counting_open
        builtins.open = write_open
        return self

    def __exit__(self, exc_type, exc, tb):
        builtins.open = self._real_open
        if self._had_open:
            lipid_mod.open = self._previous
        elif "open" in lipid_mod.__dict__:
            del lipid_mod.open
        return False


class _CountingText:
    def __init__(self, handle, lines, name):
        self._handle = handle
        self._lines = lines
        self._name = name

    def __iter__(self):
        return self

    def __next__(self):
        line = self._handle.__next__()
        self._lines[self._name] += 1
        return line

    def readline(self, *args):
        line = self._handle.readline(*args)
        if line:
            self._lines[self._name] += 1
        return line

    def readlines(self, *args):
        rows = self._handle.readlines(*args)
        self._lines[self._name] += len(rows)
        return rows

    def read(self, *args):
        data = self._handle.read(*args)
        if data:
            self._lines[self._name] += data.count("\n")
            if not data.endswith("\n"):
                self._lines[self._name] += 1
        return data

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return self._handle.__exit__(exc_type, exc, tb)

    def __getattr__(self, name):
        return getattr(self._handle, name)


class LipidUploadTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _seed_module()
        cls.app = create_app()
        cls.app.testing = True
        cls.app.config["PROPAGATE_EXCEPTIONS"] = False
        cls.app.config["WTF_CSRF_ENABLED"] = False
        _seed_world(cls.app)
        cls.lipid_dir = os.path.join(os.environ["UPLOAD_FOLDER"], "lipid_analysis")
        # The handler saves into this directory and does not create it. A
        # deployment that runs the screen has the directory already.
        os.makedirs(cls.lipid_dir, exist_ok=True)

    @classmethod
    def tearDownClass(cls):
        db_session.remove()
        shutil.rmtree(os.environ["UPLOAD_FOLDER"], ignore_errors=True)
        shutil.rmtree(os.environ["FILE_FOLDER"], ignore_errors=True)

    def setUp(self):
        for name in ("file1.txt", "file2.txt"):
            path = os.path.join(self.lipid_dir, name)
            if os.path.exists(path):
                os.remove(path)

    def test_small_table_is_parsed_from_both_files(self):
        file1 = _table(2)
        file2 = _table(1, start=2)
        directory = os.path.join(self.lipid_dir, "small")
        os.makedirs(directory, exist_ok=True)
        path1 = os.path.join(directory, "file1.txt")
        path2 = os.path.join(directory, "file2.txt")
        with open(path1, "wb") as handle:
            handle.write(file1)
        with open(path2, "wb") as handle:
            handle.write(file2)
        with _ReadCounter() as seen:
            rows = LipidAnalysis.get_rows_from_files(
                LipidAnalysis.__new__(LipidAnalysis), [path1, path2]
            )
        self.assertEqual(3, len(rows))
        self.assertEqual(3, seen.lines["file1.txt"])
        self.assertEqual(2, seen.lines["file2.txt"])

        client = self._client(EMAIL)
        with _ReadCounter() as seen:
            response = self._post(client, file1, file2)
        self.assertEqual(3, seen.lines["file1.txt"], response.status_code)
        self.assertEqual(2, seen.lines["file2.txt"], response.status_code)
        self.assertGreater(os.path.getsize(self._dest("file1.txt")), 0)
        self.assertGreater(os.path.getsize(self._dest("file2.txt")), 0)

    def test_parser_stops_when_the_first_file_exceeds_the_row_cap(self):
        extra = 200
        file1 = _table(MAX_LIPID_DATA_ROWS + extra)
        file2 = _table(5, start=MAX_LIPID_DATA_ROWS + extra)
        self.assertLess(len(file1) + len(file2), MAX_LIPID_UPLOAD_BYTES)
        self._assert_parser_stops(file1, file2, _READ_SLACK + MAX_LIPID_DATA_ROWS, 0)

    def test_parser_stops_when_the_second_file_exceeds_the_row_cap(self):
        extra = 200
        first_rows = 5
        file1 = _table(first_rows)
        file2 = _table(MAX_LIPID_DATA_ROWS + extra, start=first_rows)
        self.assertLess(len(file1) + len(file2), MAX_LIPID_UPLOAD_BYTES)
        remaining = MAX_LIPID_DATA_ROWS - first_rows
        self._assert_parser_stops(
            file1, file2, first_rows + 1, _READ_SLACK + remaining
        )

    def test_upload_over_the_byte_limit_is_refused_before_saving(self):
        # Newlines keep the parser from treating the payload as one giant
        # line. The refusal has to happen before either destination is opened.
        payload = b"x\n" * ((MAX_LIPID_UPLOAD_BYTES // 2) + 2)
        self.assertGreater(len(payload), MAX_LIPID_UPLOAD_BYTES)
        client = self._client(EMAIL)
        with _ReadCounter() as seen:
            response = self._post(client, payload, _table(1))
        self.assertEqual(
            [],
            seen.writes,
            "destination files were opened before the upload was refused",
        )
        self.assertFalse(os.path.exists(self._dest("file1.txt")))
        self.assertFalse(os.path.exists(self._dest("file2.txt")))
        self.assertIn(response.status_code, (400, 413), response.get_data()[:500])

    def test_first_file_over_the_row_cap_is_refused_on_the_route(self):
        extra = 200
        file1 = _table(MAX_LIPID_DATA_ROWS + extra)
        file2 = _table(1, start=MAX_LIPID_DATA_ROWS + extra)
        self.assertLess(len(file1) + len(file2), MAX_LIPID_UPLOAD_BYTES)
        self._assert_route_stops(file1, file2, _READ_SLACK + MAX_LIPID_DATA_ROWS, 0)

    def test_second_file_over_the_row_cap_is_refused_on_the_route(self):
        extra = 200
        first_rows = 5
        file1 = _table(first_rows)
        file2 = _table(MAX_LIPID_DATA_ROWS + extra, start=first_rows)
        self.assertLess(len(file1) + len(file2), MAX_LIPID_UPLOAD_BYTES)
        remaining = MAX_LIPID_DATA_ROWS - first_rows
        self._assert_route_stops(
            file1, file2, first_rows + 1, _READ_SLACK + remaining
        )

    def test_anonymous_post_does_not_save(self):
        client = self.app.test_client()
        with _ReadCounter() as seen:
            response = self._post(client, _table(1), _table(1))
        self.assertEqual([], seen.writes)
        self.assertNotEqual(200, response.status_code)
        self.assertFalse(os.path.exists(self._dest("file1.txt")))

    def test_signed_in_user_without_the_route_does_not_save(self):
        client = self._client(OTHER_EMAIL)
        with _ReadCounter() as seen:
            response = self._post(client, _table(1), _table(1))
        self.assertEqual([], seen.writes)
        self.assertNotEqual(200, response.status_code)
        self.assertFalse(os.path.exists(self._dest("file1.txt")))

    def _assert_parser_stops(self, file1, file2, allowed1, allowed2):
        directory = os.path.join(self.lipid_dir, "parser")
        shutil.rmtree(directory, ignore_errors=True)
        os.makedirs(directory)
        path1 = os.path.join(directory, "file1.txt")
        path2 = os.path.join(directory, "file2.txt")
        with open(path1, "wb") as handle:
            handle.write(file1)
        with open(path2, "wb") as handle:
            handle.write(file2)
        kept = None
        with _ReadCounter() as seen:
            try:
                kept = LipidAnalysis.get_rows_from_files(
                    LipidAnalysis.__new__(LipidAnalysis), [path1, path2]
                )
            except Exception:
                kept = None
            self.assertLessEqual(
                seen.lines["file1.txt"],
                allowed1,
                "file1 read %d lines (cap %d data rows)"
                % (seen.lines["file1.txt"], MAX_LIPID_DATA_ROWS),
            )
            self.assertLessEqual(
                seen.lines["file2.txt"],
                allowed2,
                "file2 read %d lines (cap %d data rows)"
                % (seen.lines["file2.txt"], MAX_LIPID_DATA_ROWS),
            )
        self.assertIsNone(
            kept,
            "parser returned %d rows after the cap"
            % (0 if kept is None else len(kept)),
        )

    def _assert_route_stops(self, file1, file2, allowed1, allowed2):
        client = self._client(EMAIL)
        with _ReadCounter() as seen:
            response = self._post(client, file1, file2)
            self.assertLessEqual(
                seen.lines["file1.txt"],
                allowed1,
                "route read %d lines from file1" % seen.lines["file1.txt"],
            )
            self.assertLessEqual(
                seen.lines["file2.txt"],
                allowed2,
                "route read %d lines from file2" % seen.lines["file2.txt"],
            )
            self.assertEqual(
                [],
                seen.writes,
                "destination files were opened before the upload was refused",
            )
        self.assertFalse(os.path.exists(self._dest("file1.txt")))
        self.assertFalse(os.path.exists(self._dest("file2.txt")))
        self.assertIn(response.status_code, (400, 413), response.get_data()[:500])

    def _dest(self, name):
        return os.path.join(self.lipid_dir, name)

    def _post(self, client, file1, file2):
        # The 500 template builds a core.detail URL. That blueprint is not
        # registered in this fixture, so a handler exception escapes the test
        # client. The upload has already been saved and parsed by then.
        try:
            return client.post(_ROUTE, data=_form(file1, file2))
        except Exception as exc:
            return _FailedResponse(exc)

    def _client(self, email):
        client = self.app.test_client()
        login = client.post(
            "/login",
            data={"email": email, "password": PASSWORD, "submit": "Login"},
        )
        self.assertIn(login.status_code, (302, 303), login.get_data(as_text=True)[:1500])
        return client


if __name__ == "__main__":
    unittest.main()
