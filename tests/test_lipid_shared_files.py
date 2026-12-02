"""Two signed-in analysts must not receive each other's lipid results.

docker-compose.yml mounts one volume at both UPLOAD_FOLDER and FILE_FOLDER.
Those paths differ in .env.example. This module reproduces that layout by
bind-mounting one directory onto both paths, then drives the lipid analysis
form and the download link the page returns.

The checks fail while every run stores file1.txt, file2.txt, and
lipid_results.zip under the same directory and the download serves that zip
for a lipid_analysis row named lipid_results.
"""
import hashlib
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid
import zipfile

_VOLUME = tempfile.mkdtemp(prefix="lipid-volume-")
_UPLOAD = tempfile.mkdtemp(prefix="lipid-upload-")
_FILES = tempfile.mkdtemp(prefix="lipid-files-")


def _bind(source, target):
    # A named volume mounted at two paths is two mounts of one tree.
    subprocess.check_call(["sudo", "mount", "--bind", source, target])


_bind(_VOLUME, _UPLOAD)
_bind(_VOLUME, _FILES)

os.environ.setdefault("SECRET_KEY", "test-secret")
os.environ.setdefault("SECURITY_PASSWORD_SALT", "test-salt")
os.environ.setdefault("DB_USER", "iggybase")
os.environ.setdefault("DB_PASSWORD", "change-me")
os.environ.setdefault("DB_HOST", "127.0.0.1")
os.environ.setdefault("DB_PORT", "3306")
os.environ["DATA_DB_NAME"] = "iggybase_lipid"
os.environ["UPLOAD_FOLDER"] = _UPLOAD
os.environ["FILE_FOLDER"] = _FILES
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
from iggybase.admin import constants as admin_consts
from iggybase.admin import models
from iggybase.database import Base, db_session, engine

# Placeholder only. Not a credential from any deployment.
PASSWORD = "placeholder-password"
# Not 6, 8, or 9. Id 2 is the String(length) branch in TableFactory.
STRING_TYPE_ID = 2
LAB_ORG = "facility-root"
OUTSIDER_ORG = "outsider-org"
SHARED_DOWNLOAD = "/smallmolecule/core/file/lipid_analysis/lipid_results.zip"


def _add(model, **kwargs):
    row = model()
    for key, value in kwargs.items():
        setattr(row, key, value)
    db_session.add(row)
    return row


def _seed_before_models():
    """Admin rows the dynamic table factory reads at import time."""
    if "iggybase.models" in sys.modules:
        raise AssertionError("iggybase.models was imported before lipid_analysis existed")
    Base.metadata.create_all(bind=engine)

    root = _add(models.Organization, name=LAB_ORG, active=True)
    everyone = _add(models.Organization, name="Everyone", active=True)
    outsider = _add(models.Organization, name=OUTSIDER_ORG, active=True)
    db_session.flush()
    root.organization_id = root.id
    everyone.organization_id = root.id
    outsider.organization_id = outsider.id

    for name, blueprint in (("core", True), ("smallmolecule", True)):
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
    lipid_table = _add(
        models.TableObject,
        name="lipid_analysis",
        active=True,
        organization_id=root.id,
        admin_table=False,
    )
    db_session.flush()
    _add(
        models.Field,
        name="lipid-note",
        active=True,
        organization_id=root.id,
        display_name="note",
        table_object_id=lipid_table.id,
        data_type_id=STRING_TYPE_ID,
        primary_key=False,
        unique=False,
        length=100,
        default="",
    )
    db_session.commit()
    db_session.remove()


def _user(name, email, role, organization):
    user = _add(
        models.User,
        name=name,
        email=email,
        password=hash_password(PASSWORD),
        fs_uniquifier=uuid.uuid4().hex,
        active=True,
        verified=True,
        organization_id=organization.id,
    )
    db_session.flush()
    user_role = _add(
        models.UserRole,
        name=name + "-" + role.name,
        active=True,
        organization_id=organization.id,
        user_id=user.id,
        role_id=role.id,
    )
    db_session.flush()
    user.current_user_role_id = user_role.id
    _add(
        models.UserOrganization,
        name=name + "-org",
        active=True,
        organization_id=organization.id,
        user_id=user.id,
        user_organization_id=organization.id,
        default_organization=True,
    )
    return user


def _seed_world(app):
    with app.app_context():
        root = db_session.query(models.Organization).filter_by(name=LAB_ORG).one()
        outsider = db_session.query(models.Organization).filter_by(name=OUTSIDER_ORG).one()
        modules = {
            row.name: row for row in db_session.query(models.Module).all()
        }
        level = _add(
            models.Level,
            name="user",
            active=True,
            order=1,
            organization_id=root.id,
        )
        facility = _add(
            models.Facility,
            name="smallmolecule",
            active=True,
            organization_id=root.id,
            root_organization_id=root.id,
        )
        db_session.flush()
        analyst = _add(
            models.Role,
            name="lab-analyst",
            active=True,
            organization_id=root.id,
            facility_id=facility.id,
            level_id=level.id,
        )
        outsider_role = _add(
            models.Role,
            name="outsider-analyst",
            active=True,
            organization_id=outsider.id,
            facility_id=facility.id,
            level_id=level.id,
        )
        reader = _add(
            models.Role,
            name="file-reader",
            active=True,
            organization_id=root.id,
            facility_id=facility.id,
            level_id=level.id,
        )
        db_session.flush()
        for module_name in ("core", "smallmolecule"):
            _add(
                models.ModuleFacility,
                name="lab-" + module_name,
                active=True,
                organization_id=root.id,
                facility_id=facility.id,
                module_id=modules[module_name].id,
            )
        # url_path is unique. The file route is shared by every role that may download.
        file_route = _add(
            models.Route,
            name="core-file",
            active=True,
            organization_id=root.id,
            module_id=modules["core"].id,
            url_path="file",
        )
        lipid_route = _add(
            models.Route,
            name="smallmolecule-lipid-analysis",
            active=True,
            organization_id=root.id,
            module_id=modules["smallmolecule"].id,
            url_path="lipid_analysis",
        )
        db_session.flush()
        for role in (analyst, outsider_role, reader):
            _add(
                models.RouteRole,
                name="role-" + role.name + "-file",
                active=True,
                organization_id=role.organization_id,
                role_id=role.id,
                route_id=file_route.id,
            )
        for role in (analyst, outsider_role):
            _add(
                models.RouteRole,
                name="role-" + role.name + "-lipid",
                active=True,
                organization_id=role.organization_id,
                role_id=role.id,
                route_id=lipid_route.id,
            )
        _user("alpha", "alpha@example.com", analyst, root)
        _user("beta", "beta@example.com", analyst, root)
        _user("gamma", "gamma@example.com", outsider_role, outsider)
        _user("delta", "delta@example.com", reader, root)

        _add(
            models.PageForm,
            name="lipid_analysis",
            active=True,
            organization_id=root.id,
            page_title="Lipid Analysis",
            page_header="Lipid Analysis",
            page_template="lipid_analysis.html",
        )
        _add(
            models.Menu,
            name=admin_consts.MENU_NAVBAR_ROOT,
            active=True,
            organization_id=root.id,
            display_name="nav",
        )
        _add(
            models.Menu,
            name=admin_consts.MENU_SIDEBAR_ROOT,
            active=True,
            organization_id=root.id,
            display_name="side",
        )

        import iggybase.models as dynamic

        db_session.add(dynamic.LipidAnalysis(
            name="lipid_results",
            active=True,
            organization_id=root.id,
            note="download",
        ))
        db_session.commit()


def _tsv(ion):
    # Columns the analysis keeps: Rej. is 0, retention time is above the
    # default filter, and GroupPQ / GroupS/N clear the default thresholds.
    header = "LipidIon\tClass\tRej.\tGroupTopPos\tGroupPQ\tGroupS/N\tArea[c-1]\n"
    row = "%s\tPC\t0\t5.5\t0.95\t250\t1000\n" % ion
    return (header + row).encode()


def _analysis_dir():
    path = os.path.join(os.environ["UPLOAD_FOLDER"], "lipid_analysis")
    os.makedirs(path, exist_ok=True)
    key = os.path.join(path, "lipidKey.csv")
    if not os.path.exists(key):
        with open(key, "w", encoding="utf-8") as handle:
            handle.write("key,class\nPC,Glycerophospholipid\n")
    return path


def _fingerprint():
    digest = hashlib.sha256()
    root = _VOLUME
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        for name in sorted(filenames):
            full = os.path.join(dirpath, name)
            relative = os.path.relpath(full, root)
            digest.update(relative.encode())
            with open(full, "rb") as handle:
                digest.update(handle.read())
    return digest.hexdigest()


def _contains(root, needle):
    for dirpath, _dirnames, filenames in os.walk(root):
        for name in filenames:
            with open(os.path.join(dirpath, name), "rb") as handle:
                if needle in handle.read():
                    return True
    return False


class LipidSharedFileTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        upload_stat = os.stat(_UPLOAD)
        file_stat = os.stat(_FILES)
        if (upload_stat.st_dev, upload_stat.st_ino) != (file_stat.st_dev, file_stat.st_ino):
            raise AssertionError("UPLOAD_FOLDER and FILE_FOLDER are not one volume")
        _analysis_dir()
        _seed_before_models()
        cls.app = create_app()
        cls.app.testing = True
        cls.app.config["PROPAGATE_EXCEPTIONS"] = True
        cls.app.config["WTF_CSRF_ENABLED"] = False
        _seed_world(cls.app)

    @classmethod
    def tearDownClass(cls):
        db_session.remove()
        for path in (_UPLOAD, _FILES):
            subprocess.call(["sudo", "umount", path])
        shutil.rmtree(_VOLUME, ignore_errors=True)
        shutil.rmtree(_UPLOAD, ignore_errors=True)
        shutil.rmtree(_FILES, ignore_errors=True)

    def test_each_download_returns_only_that_run(self):
        alpha = self._client("alpha@example.com")
        beta = self._client("beta@example.com")
        gamma = self._client("gamma@example.com")

        alpha_page = self._submit(alpha, "ALPHA_ION", "ALPHA_PAIR")
        alpha_href = self._download_href(alpha_page.get_data(as_text=True))
        alpha_own = self._get(alpha, alpha_href)
        self.assertEqual(200, alpha_own.status_code, alpha_own.get_data()[:500])
        self._assert_only(alpha_own.get_data(), present=("ALPHA_ION", "ALPHA_PAIR"))

        beta_page = self._submit(beta, "BETA_ION", "BETA_PAIR")
        beta_href = self._download_href(beta_page.get_data(as_text=True))
        # The link from the first run must still be that run after another
        # analyst submits. Re-checking the lipid_results row and sending the
        # shared zip fails this.
        alpha_again = self._get(alpha, alpha_href)
        self.assertEqual(200, alpha_again.status_code, alpha_again.get_data()[:500])
        self._assert_only(
            alpha_again.get_data(),
            present=("ALPHA_ION", "ALPHA_PAIR"),
            absent=("BETA_ION", "BETA_PAIR"),
        )
        beta_own = self._get(beta, beta_href)
        self.assertEqual(200, beta_own.status_code, beta_own.get_data()[:500])
        self._assert_only(
            beta_own.get_data(),
            present=("BETA_ION", "BETA_PAIR"),
            absent=("ALPHA_ION", "ALPHA_PAIR"),
        )

        # Same shared names, caller outside the row's organization.
        gamma_page = self._submit(gamma, "GAMMA_ION", "GAMMA_PAIR")
        alpha_after_gamma = self._get(alpha, alpha_href)
        self.assertEqual(200, alpha_after_gamma.status_code, alpha_after_gamma.get_data()[:500])
        self._assert_only(
            alpha_after_gamma.get_data(),
            present=("ALPHA_ION", "ALPHA_PAIR"),
            absent=("GAMMA_ION", "GAMMA_PAIR", "BETA_ION", "BETA_PAIR"),
        )
        gamma_href = self._download_href(gamma_page.get_data(as_text=True))
        gamma_download = self._get(gamma, gamma_href)
        self.assertEqual(200, gamma_download.status_code, gamma_download.get_data()[:500])
        self._assert_only(
            gamma_download.get_data(),
            present=("GAMMA_ION", "GAMMA_PAIR"),
            absent=("ALPHA_ION", "ALPHA_PAIR", "BETA_ION", "BETA_PAIR"),
        )

        # The flat file route the template builds. A later run must not be
        # what an earlier caller's organizations are allowed to receive.
        shared = self._get(alpha, SHARED_DOWNLOAD)
        if shared.status_code == 200:
            self._assert_only(
                shared.get_data(),
                present=("ALPHA_ION", "ALPHA_PAIR"),
                absent=("BETA_ION", "BETA_PAIR", "GAMMA_ION", "GAMMA_PAIR"),
            )
        else:
            self.assertEqual(404, shared.status_code, shared.get_data()[:500])
            self._assert_only(
                shared.get_data(),
                absent=("ALPHA_ION", "BETA_ION", "GAMMA_ION", "ALPHA_PAIR", "BETA_PAIR", "GAMMA_PAIR"),
            )

    def test_route_without_lipid_analysis_does_not_store_a_file(self):
        self._rejects_without_writing("delta@example.com", b"DELTA_ION")

    def test_anonymous_post_does_not_store_a_file(self):
        self._rejects_without_writing(None, b"ANON_ION")

    def _rejects_without_writing(self, email, needle):
        before = _fingerprint()
        client = self.app.test_client()
        if email:
            self._login(client, email)
        # Post straight at the route. The page render is a different check.
        # A missing route aborts in before_request. The 404 renderer can raise
        # after that abort; the stored files still must be unchanged.
        try:
            response = client.post(
                "/smallmolecule/smallmolecule/lipid_analysis/",
                data={
                    "retention_time_filter": "3",
                    "group_pq_filter": "0.8",
                    "group_sn_filter": "100",
                    "group_area_filter": "0",
                    "group_height_filter": "0",
                    "blank": "",
                    "mult_factor": "3",
                    "remove_cols": "Height",
                    "normalize": "none",
                    "class_stats": "y",
                    "file1": (io.BytesIO(_tsv(needle.decode())), "one.txt"),
                    "file2": (io.BytesIO(_tsv(needle.decode() + "_PAIR")), "two.txt"),
                },
                content_type="multipart/form-data",
            )
        except Exception:
            response = None
        self.assertEqual(before, _fingerprint())
        self.assertFalse(_contains(_VOLUME, needle))
        if response is not None:
            response.get_data()
            response.close()
            self.assertNotEqual(200, response.status_code)
            self.assertNotIn(needle, response.get_data())

    def _submit(self, client, ion, pair):
        page = client.get("/smallmolecule/smallmolecule/lipid_analysis/")
        self.assertEqual(200, page.status_code, page.get_data()[:1500])
        html = page.get_data(as_text=True)
        action = re.search(r'<form action="([^"]+)"', html)
        self.assertIsNotNone(action, html[:1500])
        from iggybase.smallmolecule.forms import LipidAnalysisForm

        response = client.post(
            action.group(1),
            data={
                "retention_time_filter": "3",
                "group_pq_filter": "0.8",
                "group_sn_filter": "100",
                "group_area_filter": "0",
                "group_height_filter": "0",
                "blank": "",
                "mult_factor": "3",
                "remove_cols": ", ".join(LipidAnalysisForm.cols_to_remove),
                "normalize": "none",
                "class_stats": "y",
                "file1": (io.BytesIO(_tsv(ion)), "alpha.txt"),
                "file2": (io.BytesIO(_tsv(pair)), "beta.txt"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(200, response.status_code, response.get_data()[:1500])
        return response

    def _download_href(self, html):
        match = re.search(
            r'<a href="([^"]+)"[^>]*>\s*Download Lipid Analysis File',
            html,
        )
        self.assertIsNotNone(match, html[-1500:])
        return match.group(1)

    def _assert_only(self, body, present=(), absent=()):
        text = self._zip_text(body)
        for ion in present:
            self.assertIn(ion.encode(), text)
        for ion in absent:
            self.assertNotIn(ion.encode(), text)

    def _zip_text(self, body):
        try:
            with zipfile.ZipFile(io.BytesIO(body)) as archive:
                text = b""
                for name in archive.namelist():
                    text += archive.read(name)
                return text
        except zipfile.BadZipFile:
            return body

    def _get(self, client, path):
        response = client.get(path)
        response.get_data()
        response.close()
        return response

    def _client(self, email):
        client = self.app.test_client()
        self._login(client, email)
        return client

    def _login(self, client, email):
        login = client.post(
            "/login",
            data={"email": email, "password": PASSWORD, "submit": "Login"},
        )
        self.assertIn(login.status_code, (302, 303), login.get_data(as_text=True)[:1500])


if __name__ == "__main__":
    unittest.main()
