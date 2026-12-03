from flask import abort, request, current_app
from markupsafe import Markup
from collections import OrderedDict
from importlib import import_module
from dateutil.relativedelta import relativedelta
from iggybase.admin.models import TableObject
from iggybase.database import db_session
import datetime, decimal
import re
import logging
import urllib
import json

FACILITY = 0
MODULE = 1
ROUTE = 2
DYNAMIC = 3

# Spreadsheets run a cell whose text starts with one of these as a formula,
# including the full-width forms and after leading whitespace.
_FORMULA_START = ('=', '+', '-', '@', '\uff1d', '\uff0b', '\uff0d', '\uff20')
_NUMBER = re.compile(r'[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?')


def spreadsheet_safe(value):
    """A CSV cell value a spreadsheet shows as text rather than running.

    Text that would start a formula gets a leading single quote. A plain
    number such as -1.5 is not a formula and is left as is, as are values
    that are not text.
    """
    if not isinstance(value, str):
        return value
    text = str.__str__(value)
    stripped = text.lstrip()
    if _NUMBER.fullmatch(stripped):
        return value
    if stripped[:1] in _FORMULA_START:
        return "'" + text
    return value


def spreadsheet_safe_row(row):
    return [spreadsheet_safe(cell) for cell in row]


def get_column(module, table_name, display_name):
    table_model = get_table(table_name)
    return getattr(table_model, display_name)


def get_table(table, attr = 'name'):
    session = db_session()
    filters = [getattr(TableObject, attr) == table]
    row = session.query(TableObject).filter(*filters).first()

    try:
        if hasattr(row, 'admin_table') and row.admin_table == 1:
            module_model = import_module('iggybase.admin.models')
        else:
            module_model = import_module('iggybase.models')
        table_object = getattr(module_model, to_camel_case(table))

    except AttributeError:
        print('Abort' + table)
        logging.info('abort ' + table)
        abort(403)

    return table_object


# Password hashes and Flask-Security login/token secrets. Never returned for a
# caller-supplied field list, even when a field role marks them visible.
CREDENTIAL_COLUMNS = frozenset((
    'password',
    'fs_uniquifier',
    'fs_token_uniquifier',
    'fs_webauthn_user_handle',
    'tf_totp_secret',
    'us_totp_secrets',
    'mf_recovery_codes',
))


def column_values(row, fields, visible):
    """Values for requested names that are columns of this row and in visible.

    visible is the set of column names the caller's role may see. Names that
    are not columns are omitted, including relationships and other attributes
    on the mapped instance. Credential columns are always omitted.
    """
    if row is None or not fields or not visible:
        return {}
    columns = row.__table__.columns
    values = {}
    for field in fields:
        if (isinstance(field, str) and field in columns
                and field in visible and field not in CREDENTIAL_COLUMNS):
            values[field] = str(getattr(row, field))
    return values

def get_func(module_name, func_name):
    """Return function from it's name.
    Returns None if unsuccessful.
    """
    if not module_name or not func_name:
        return None
    # Imported here so this module can load before the core package finishes.
    # Same allowlist as Action.execute_action. A rejected name is not imported.
    from iggybase.core.action_allowlist import action_allowed
    if not action_allowed(module_name, func_name):
        logging.info(
            'rejected action namespace=%s function=%s',
            module_name,
            func_name,
        )
        return None
    try:
        module = import_module(module_name)
        func = getattr(module, func_name, None)
        return func
    except Exception:
        logging.info('could not import module_name ' + module_name)
        func = None

    return func  # Possible None


def get_field_attr(field, table_query_field, attr):
    if table_query_field and getattr(table_query_field, attr):
        value = getattr(table_query_field, attr)
    else:
        value = getattr(field, attr)
    return value


def get_filters():
    req = request.args
    filters = {}
    for key, val in req.items():
        # datatables ajax calls will post to search
        if key == 'search':
            if val:
                search = val.replace('?', '').split('&')
                for param in search:
                    pair = param.split('=')
                    if len(pair) > 1:
                        f_val = urllib.parse.unquote(pair[1]).split(',')
                    else:
                        f_val = True
                    f_key = pair[0]
                    filters[f_key] = f_val
        elif key not in ['_']: # datatables passed date with key _
            filters[key] = urllib.parse.unquote(val)
    return filters


def to_camel_case(snake_str):
    components = snake_str.split('_')

    return "".join(x.title() for x in components)

def get_path(part):
    path = request.path.strip('/')
    path = path.split('/')
    return path[part]

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1] in current_app.config['ALLOWED_EXTENSIONS']

def get_last_x_years(x = 10):
    now = datetime.datetime.now()
    years = list(range(now.year, (now.year - x), -1))
    return years

def get_months_dict():
    months = OrderedDict()
    for i in range(1, 13):
        month = datetime.date(1900, i, 1).strftime('%b')
        months[month] = i
    return months

def zero_pad(num, length):
    num_str = str(num)
    num_len = len(num_str)
    if num_len > length:
        return False
    ret = ''
    for x in range(num_len, length):
        ret += '0'
    ret += num_str
    return ret

_BUTTON_ATTRIBUTES = ('value', 'id', 'name', 'type', 'context', 'class')


def html_buttons(buttons):
    html = Markup('')
    for button in buttons:
        if button:
            html += html_button(button)
    return html

def html_button(button):
    """Input tag for a button dict.

    Every attribute value is escaped. special_props is written as markup only
    when it is already Markup, meaning whoever built it escaped the values in
    it. A plain string is escaped like the other values.
    """
    attributes = Markup('').join(
        Markup(' {}="{}"').format(attr, button[attr] or '')
        for attr in _BUTTON_ATTRIBUTES
    )
    return Markup('<input{} {}>').format(attributes, button['special_props'] or '')

class DictObject(dict):
    def __init__(self, dict):
        self.__dict__ = dict


def to_snake_case(camel_str):
    s1 = re.sub('(.)([A-Z][a-z]+)', r'\1_\2', camel_str)
    return re.sub('([a-z0-9])([A-Z])', r'\1_\2', s1).lower()

def get_last_month():
    return datetime.datetime.now() + relativedelta(months=-1)

def start_and_end_month(year, month):
    from_date = datetime.date(year=year, month=month, day=1)
    to_date = from_date + relativedelta(months=1)
    return from_date, to_date

def clean_billing_code(code):
    # replace non numbers and dots with dashes
    clean_code = re.sub(r'[^0-9\-]', '', code.replace('.', '-'))
    # replace prefix dash
    clean_code = re.sub(r'^\-+', '', clean_code)
    return clean_code

def format_money(num):
    return "${:.2f}".format(num)

class CustomEncoder(json.JSONEncoder):
    def default(self, obj):
        if isinstance(obj, datetime.datetime):
            return obj.strftime('%Y-%d-%m')
        elif isinstance(obj, datetime.date):
            return obj.strftime('%d-%m-%Y')
        elif isinstance(obj, decimal.Decimal):
            return str(obj)
        return json.JSONEncoder.default(self, obj)
