"""CVE-2020-11022: stored field HTML must not run when search results are shown.

These tests fail while the application loads jQuery 1.12.4 and
ModalForm.search_results places another user's stored column in a table
cell that data_entry.js appends with jQuery. They pass once that string
no longer executes, which jQuery 3.5.0 does by leaving the HTML unchanged
in htmlPrefilter.

The update-message path in action_summary.js is checked too. It does not
return stored columns today, because table_dict is never filled.
"""
import json
import os
import re
import subprocess
import tempfile
import unittest
import urllib.request

os.environ.setdefault("SECRET_KEY", "test-secret")
os.environ.setdefault("SECURITY_PASSWORD_SALT", "test-salt")
os.environ.setdefault("DB_USER", "iggybase")
os.environ.setdefault("DB_PASSWORD", "change-me")
os.environ.setdefault("DB_HOST", "127.0.0.1")
os.environ.setdefault("SQLALCHEMY_DATABASE_URI", "sqlite:////tmp/")
os.environ.setdefault("DATA_DB_NAME", "iggybase-cve-2020-11022.sqlite")
os.environ.setdefault("UPLOAD_FOLDER", "/tmp/iggybase-cve-uploads")
os.environ.setdefault("FILE_FOLDER", "/tmp/iggybase-cve-files")
os.environ.setdefault("ALLOWED_EXTENSIONS", "txt")

from iggybase.database import Base, engine
import iggybase.admin.models  # noqa: F401  registers admin tables
Base.metadata.create_all(bind=engine)

import iggybase.core.routes  # noqa: F401  finishes the modal_form import cycle
import iggybase.web_files.modal_form as modal_form
from flask import Flask
from iggybase.extensions import bootstrap, bootstrap_find_resource

# Executes only after jQuery's htmlPrefilter expands the self-closing style
# tag. The same string assigned with innerHTML does not run.
STORED = '<style><style/><script>window.hits.push("cve")</script>'

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_DATA_ENTRY = os.path.join(_ROOT, "iggybase", "static", "data_entry.js")


class _Column:
    def __init__(self, display_name, field_id, searchable):
        self.display_name = display_name
        self.Field = type("Field", (), {})()
        self.Field.display_name = display_name
        self.Field.id = field_id
        self.Field.foreign_key_display = None
        self.Field.foreign_key_table_object_id = 1
        self.FieldRole = type("Role", (), {"search_field": searchable})()
        self.FK_TableObject = type("Table", (), {"name": "sample", "id": 1})()
        self.is_foreign_key = False


class _LookupFields:
    """Field metadata search_results reads. The lookup shows `label`, not name.

    search_results always puts `name` in the column list. When the foreign
    key's display column is something else, `name` is written into a td with
    format(), not into an attribute.
    """

    def __init__(self, table_query_id=None, table_name=None, criteria=None,
                 role_filter=True):
        self.table_name = table_name
        self.extends_table_name = None
        if table_name == "order_line":
            shown = _Column("sample", 1, False)
            shown.Field.foreign_key_display = 2
            shown.FK_TableObject = type("Table", (), {"name": "sample", "id": 1})()
            self.fields = {"order_line|sample": shown}
        else:
            self.fields = {
                "sample|name": _Column("name", 1, True),
                "sample|label": _Column("label", 2, True),
            }

    def set_fk_fields(self):
        return None

    def get_search_fields(self):
        found = [field for field in self.fields.values() if field.FieldRole.search_field]
        if found:
            return found
        return [self.fields[self.table_name + "|name"]]


class _StoredRow:
    def __init__(self, name, label):
        self.name = name
        self.label = label
        self.id = 4


class _SearchAccess:
    def get_search_results(self, table_name, params):
        # Same shape OrganizationAccessControl.get_search_results returns:
        # the stored column, with no escaping.
        return [_StoredRow(STORED, "tube-4")]


def _search_html():
    modal_form.FieldCollection = _LookupFields
    modal_form.g_helper.get_org_access_control = lambda: _SearchAccess()
    raw = modal_form.ModalForm({
        "input_id": "data_entry-order_line-sample-new-0",
        "table_name": "order_line",
        "display_name": "sample",
        "modal_open": True,
        "value": "tube",
        "by_field": "tube",
    }).search_results()
    return json.loads(raw)


def _jquery_file(directory):
    app = Flask(__name__)
    bootstrap.init_app(app)
    with app.app_context():
        url = bootstrap_find_resource("jquery.js", cdn="jquery")
    if url.startswith("//"):
        url = "https:" + url
    destination = os.path.join(directory, "jquery.js")
    urllib.request.urlretrieve(url, destination)
    return destination, url


def _append_hits(html):
    """Run data_entry.js displaySearchResults against `html`. Return hit list."""
    with tempfile.TemporaryDirectory(prefix="cve-2020-11022-") as directory:
        jquery_path, jquery_url = _jquery_file(directory)
        cases = os.path.join(directory, "cases.js")
        with open(cases, "w", encoding="utf-8") as handle:
            encoded = json.dumps(html).replace("<", "\\u003c")
            handle.write("window.SEARCH_HTML = %s;\n" % encoded)
        page = os.path.join(directory, "page.html")
        with open(page, "w", encoding="utf-8") as handle:
            handle.write(
                "<!DOCTYPE html><html><head><meta charset=\"utf-8\"></head><body>"
                "<div id=\"modal_search_results\"></div>"
                "<div id=\"out\"></div>"
                "<script src=\"jquery.js\"></script>"
                "<script src=\"%s\"></script>"
                "<script src=\"cases.js\"></script>"
                "<script>"
                "window.hits=[];"
                "var err='';"
                "try { $.fn.displaySearchResults(window.SEARCH_HTML); }"
                "catch (e) { err = String(e); }"
                "var node = document.createElement('div');"
                "node.id = 'result';"
                "node.textContent = 'err=' + err + ' hits=' + JSON.stringify(window.hits)"
                " + ' url=%s';"
                "document.getElementById('out').appendChild(node);"
                "</script></body></html>" % (_DATA_ENTRY, jquery_url)
            )
        dom_path = os.path.join(directory, "dom.html")
        with open(dom_path, "w", encoding="utf-8") as dom:
            process = subprocess.Popen(
                [
                    "google-chrome",
                    "--headless=new",
                    "--disable-gpu",
                    "--no-sandbox",
                    "--disable-dev-shm-usage",
                    "--virtual-time-budget=2000",
                    "--dump-dom",
                    "file://" + page,
                ],
                stdout=dom,
                stderr=subprocess.DEVNULL,
            )
            try:
                process.wait(timeout=30)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        with open(dom_path, encoding="utf-8", errors="replace") as dom:
            text = dom.read()
        match = re.search(r'id="result">(.*?)</div>', text)
        if match is None:
            raise AssertionError(
                "browser did not run displaySearchResults\n%s" % text[-2000:]
            )
        return match.group(1), jquery_path


class JqueryHtmlPrefilterTest(unittest.TestCase):
    def test_stored_search_cell_does_not_execute(self):
        html = _search_html()
        self.assertIn("<td>" + STORED + "</td>", html)
        result, _jquery_path = _append_hits(html)
        self.assertIn("hits=[]", result, result)
        self.assertNotIn("cve", result, result)


if __name__ == "__main__":
    unittest.main()
