"""Stored step notes must be escaped for every later viewer.

A role that can update the step table stores the notes. A different
signed-in user then opens the step detail page and the step summary.
Both insert the stored notes as HTML. The workflow step template does
the same with the safe filter.

These tests fail while that markup is returned unchanged.
"""
import json
import os
import unittest
import uuid
from types import SimpleNamespace

os.environ.setdefault("SECRET_KEY", "test-secret")
os.environ.setdefault("SECURITY_PASSWORD_SALT", "test-salt")
os.environ.setdefault("DB_USER", "iggybase")
os.environ.setdefault("DB_PASSWORD", "change-me")
os.environ.setdefault("DB_HOST", "127.0.0.1")
os.environ.setdefault("DB_PORT", "3306")
os.environ["DATA_DB_NAME"] = "iggybase_sec_notes"
os.environ.setdefault("UPLOAD_FOLDER", "/tmp/iggybase-uploads")
os.environ.setdefault("FILE_FOLDER", "/tmp/iggybase-sec-notes-files")
os.environ.setdefault("ALLOWED_EXTENSIONS", "pdf,csv,txt")

import pymysql
from jinja2 import ChoiceLoader, DictLoader
from markupsafe import escape

_ROOT_PASSWORD = os.environ.get("MYSQL_ROOT_PASSWORD", "change-me")
_conn = pymysql.connect(
    host=os.environ["DB_HOST"],
    port=int(os.environ["DB_PORT"]),
    user="root",
    password=_ROOT_PASSWORD,
)
try:
    with _conn.cursor() as _cur:
        _cur.execute("DROP DATABASE IF EXISTS iggybase_sec_notes")
        _cur.execute(
            "CREATE DATABASE iggybase_sec_notes CHARACTER SET utf8mb4 "
            "COLLATE utf8mb4_unicode_ci"
        )
        _cur.execute(
            "GRANT ALL PRIVILEGES ON iggybase_sec_notes.* TO 'iggybase'@'%'"
        )
        _cur.execute("FLUSH PRIVILEGES")
    _conn.commit()
finally:
    _conn.close()

from flask_security.utils import hash_password
from iggybase import create_app
from iggybase.admin import models
from iggybase.database import Base, db_session, engine

# Event handler and a script element. The column is varchar(255).
PAYLOAD = 'lab-note<img src=x onerror=alert(1)><script>alert(1)</script>'
ESCAPED = str(escape(PAYLOAD))
EDITOR_EMAIL = "notes-editor@example.com"
EDITOR_PASSWORD = "editor-secret"
ADMIN_EMAIL = "notes-admin@example.com"
ADMIN_PASSWORD = "admin-secret"
STEP_NAME = "prep-step"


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
        models.Module,
        name="core",
        blueprint=True,
        active=True,
        organization_id=root.id,
    )
    _add(
        models.DataType,
        id=2,
        name="string",
        active=True,
        organization_id=root.id,
        db_data_type="varchar",
    )
    _add(
        models.Permission,
        id=1,
        name="read_only",
        active=True,
        organization_id=root.id,
    )
    _add(
        models.Permission,
        id=2,
        name="read_write",
        active=True,
        organization_id=root.id,
    )
    db_session.commit()
    db_session.remove()


def _user(root, facility, level, role_name, email, password):
    role = _add(
        models.Role,
        name=role_name,
        active=True,
        organization_id=root.id,
        facility_id=facility.id,
        level_id=level.id,
    )
    db_session.flush()
    user = _add(
        models.User,
        name=role_name,
        email=email,
        password=hash_password(password),
        fs_uniquifier=uuid.uuid4().hex,
        active=True,
        verified=True,
        organization_id=root.id,
    )
    db_session.flush()
    user_role = _add(
        models.UserRole,
        name=role_name + "-link",
        active=True,
        organization_id=root.id,
        user_id=user.id,
        role_id=role.id,
    )
    db_session.flush()
    user.current_user_role_id = user_role.id
    _add(
        models.UserOrganization,
        name=role_name + "-org",
        active=True,
        organization_id=root.id,
        user_id=user.id,
        user_organization_id=root.id,
        default_organization=True,
    )
    return role


def _grant_route(root, role, module, url_path):
    route = _add(
        models.Route,
        name="core-" + role.name + "-" + url_path,
        active=True,
        organization_id=root.id,
        module_id=module.id,
        url_path=url_path,
    )
    db_session.flush()
    _add(
        models.RouteRole,
        name="rr-" + role.name + "-" + url_path,
        active=True,
        organization_id=root.id,
        role_id=role.id,
        route_id=route.id,
    )
    return route


def _grant_field(root, role, table, display_name, data_type, permission_id):
    field = _add(
        models.Field,
        name=table.name + "-" + role.name + "-" + display_name,
        active=True,
        organization_id=root.id,
        display_name=display_name,
        table_object_id=table.id,
        data_type_id=data_type.id,
        primary_key=False,
        unique=False,
        length=255,
        default="",
        order=1,
    )
    db_session.flush()
    _add(
        models.FieldRole,
        name="fr-" + field.name,
        active=True,
        organization_id=root.id,
        role_id=role.id,
        field_id=field.id,
        display_name=display_name,
        visible=True,
        search_field=False,
        required=False,
        permission_id=permission_id,
        order=1,
    )


def _seed_world(app):
    with app.app_context():
        root = db_session.query(models.Organization).filter_by(name="facility-root").one()
        string_type = db_session.query(models.DataType).filter_by(name="string").one()
        user_level = _add(
            models.Level,
            name="user",
            active=True,
            order=2,
            organization_id=root.id,
        )
        admin_level = _add(
            models.Level,
            name="admin",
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
            table_suffix="",
        )
        db_session.flush()
        editor = _user(
            root, facility, user_level, "lab-user", EDITOR_EMAIL, EDITOR_PASSWORD
        )
        admin = _user(
            root, facility, admin_level, "facility-admin", ADMIN_EMAIL, ADMIN_PASSWORD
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
        _grant_route(root, editor, module, "update_table_rows")
        summary = _grant_route(root, admin, module, "summary")
        _grant_route(root, admin, module, "detail")

        for meta_name in ("table_object", "table_object_role"):
            _add(
                models.TableObject,
                name=meta_name,
                active=True,
                organization_id=root.id,
                admin_table=True,
            )
        step_table = _add(
            models.TableObject,
            name="step",
            display_name="Step",
            active=True,
            organization_id=root.id,
            admin_table=True,
        )
        db_session.flush()
        for role in (editor, admin):
            _add(
                models.TableObjectRole,
                name="tor-" + role.name,
                active=True,
                organization_id=root.id,
                role_id=role.id,
                table_object_id=step_table.id,
                display_name="Step",
            )
            for display_name in ("name", "notes"):
                # The editor can write notes. The admin who reviews the step
                # only needs to see them.
                permission = 2 if role is editor else 1
                _grant_field(root, role, step_table, display_name, string_type, permission)

        for page_name, template in (("summary", "summary.html"), ("detail", "detail.html")):
            _add(
                models.PageForm,
                name=page_name,
                active=True,
                organization_id=root.id,
                page_title="Page",
                page_header="Header",
                page_template=template,
            )
        for menu_name in ("AdminNavBar", "AdminSideBar"):
            _add(
                models.Menu,
                name=menu_name,
                active=True,
                organization_id=root.id,
                display_name=menu_name,
            )
        workflow = _add(
            models.Workflow,
            name="prep",
            display_name="Prep",
            active=True,
            organization_id=root.id,
        )
        db_session.flush()
        step = _add(
            models.Step,
            name=STEP_NAME,
            display_name="Collect",
            active=True,
            organization_id=root.id,
            workflow_id=workflow.id,
            route_id=summary.id,
            table_object_id=step_table.id,
            order=1,
            notes="plain start",
        )
        db_session.commit()
        return step.id


def _assert_notes_escaped(testcase, text):
    testcase.assertIn(ESCAPED, text)
    testcase.assertNotIn(PAYLOAD, text)
    testcase.assertNotIn("<img", text)
    testcase.assertNotIn("<script>alert(1)</script>", text)


class StepNotesHtmlTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _seed_before_models()
        cls.app = create_app()
        cls.app.testing = True
        cls.app.config["PROPAGATE_EXCEPTIONS"] = True
        cls.app.config["WTF_CSRF_ENABLED"] = False
        cls.step_id = _seed_world(cls.app)

    def setUp(self):
        db_session.remove()

    @classmethod
    def tearDownClass(cls):
        db_session.remove()

    def test_editor_save_is_escaped_on_the_admin_detail_page(self):
        self._save_notes()
        client = self._login(ADMIN_EMAIL, ADMIN_PASSWORD)
        response = client.get("/lab/core/detail/step/%s" % STEP_NAME)
        body = response.get_data(as_text=True)
        response.close()
        self.assertEqual(200, response.status_code, body[:2000])
        _assert_notes_escaped(self, body)

    def test_editor_save_is_escaped_in_the_summary_payload(self):
        self._save_notes()
        client = self._login(ADMIN_EMAIL, ADMIN_PASSWORD)
        response = client.get("/lab/core/summary/step/ajax")
        body = response.get_data(as_text=True)
        response.close()
        self.assertEqual(200, response.status_code, body[:2000])
        cells = [
            cell
            for row in json.loads(body)["data"]
            for cell in row
            if isinstance(cell, str)
        ]
        notes = [cell for cell in cells if "lab-note" in cell]
        self.assertEqual(1, len(notes), cells)
        _assert_notes_escaped(self, notes[0])
        # The linked name is already escaped before it is marked safe.
        # That anchor must stay an anchor.
        anchors = [cell for cell in cells if cell.startswith("<a ")]
        self.assertEqual(1, len(anchors), cells)
        self.assertIn(STEP_NAME, anchors[0])

    def test_workflow_step_template_escapes_notes(self):
        """The step page template marks notes safe.

        Opening /workflow/... currently raises in workflow_steps before
        render_template, so this renders that template through the app
        environment. Detail and summary above are the requests that
        return the same column today.
        """
        parent = (
            "{% block content_title %}{% endblock %}"
            "{% block bottombuttonbar %}{% endblock %}"
            "{% block scripts %}{% endblock %}"
        )
        env = self.app.jinja_env.overlay(
            loader=ChoiceLoader(
                [DictLoader({"_notes_parent.html": parent}), self.app.jinja_env.loader]
            )
        )
        wig = SimpleNamespace(
            workflow=SimpleNamespace(
                display_name="Prep",
                Workflow=SimpleNamespace(notes=None),
            ),
            parent_work_item=None,
            show_step_num=1,
            step=SimpleNamespace(
                Step=SimpleNamespace(display_name="Collect", notes=PAYLOAD)
            ),
            is_complete=lambda: False,
            is_previous_step=lambda: False,
            WorkItemGroup=SimpleNamespace(notes=None),
            saved_rows="",
            get_breadcrumbs=lambda: {},
            url="/lab/core/workflow/prep/1/wig-1",
        )
        with self.app.test_request_context("/"):
            html = env.get_template("work_item_group.html").render(
                template="_notes_parent.html",
                page_title="Step",
                page_header="Header",
                wig=wig,
            )
        _assert_notes_escaped(self, html)

    def _save_notes(self):
        client = self._login(EDITOR_EMAIL, EDITOR_PASSWORD)
        try:
            response = client.post(
                "/lab/core/update_table_rows/step",
                json={
                    "updates": {"step": {"notes": PAYLOAD}},
                    "message_fields": ["name"],
                    "ids": ["step-%s" % self.step_id],
                },
            )
            response.close()
        except Exception:
            # The update commits, then looks up a message dict that this
            # table does not fill. The stored notes are what the next
            # request renders.
            pass
        db_session.remove()
        with self.app.app_context():
            stored = db_session.query(models.Step).filter_by(name=STEP_NAME).one()
            self.assertEqual(PAYLOAD, stored.notes)

    def _login(self, email, password):
        client = self.app.test_client()
        login = client.post(
            "/login",
            data={"email": email, "password": password, "submit": "Login"},
        )
        self.assertIn(login.status_code, (302, 303), login.get_data(as_text=True)[:1500])
        return client


if __name__ == "__main__":
    unittest.main()
