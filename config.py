import os
from urllib.parse import quote


class MissingConfig(RuntimeError):
    """Raised when a required environment variable is missing or blank."""


def _required(name):
    value = os.environ.get(name)
    if value is None or value.strip() == "":
        raise MissingConfig("Missing required environment variable: %s" % name)
    return value


def _optional(name, default=None):
    value = os.environ.get(name)
    if value is None or value.strip() == "":
        return default
    return value


def _as_bool(value):
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def _database_uri():
    explicit = _optional("SQLALCHEMY_DATABASE_URI")
    if explicit:
        uri = explicit
    else:
        user = quote(_required("DB_USER"), safe="")
        password = quote(_required("DB_PASSWORD"), safe="")
        host = _required("DB_HOST")
        port = _optional("DB_PORT", "3306")
        uri = "mysql+pymysql://%s:%s@%s:%s/" % (user, password, host, port)
    if not uri.endswith("/"):
        uri += "/"
    return uri


def _extension_set(value):
    return {part.strip() for part in value.split(",") if part.strip()}


class Config:
    SECRET_KEY = _required("SECRET_KEY")
    SECURITY_PASSWORD_SALT = _required("SECURITY_PASSWORD_SALT")
    SECURITY_PASSWORD_HASH = _optional("SECURITY_PASSWORD_HASH", "argon2")

    # Browsers send cookies to every port on a host. The default name "session"
    # collides with other local apps, and a login POST then has no CSRF token.
    SESSION_COOKIE_NAME = "iggybase_session"
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_NAME = "iggybase_remember"
    # The header Logout control is a GET link. Flask-Security 5 registers
    # /logout as POST only, so that link returns 405 and iggybase_session
    # and iggybase_remember stay. /login then treats the browser as signed
    # in and sends it to /, and the before-request hook sends / to the
    # user's home page.
    SECURITY_LOGOUT_METHODS = ["GET", "POST"]
    SECURITY_POST_LOGOUT_VIEW = "security.login"
    # Without this a failed login says "Specified user does not exist" for an
    # unknown email and "Invalid password" for a stored one.
    SECURITY_RETURN_GENERIC_RESPONSES = True

    DB_USER = _required("DB_USER")
    DB_PASSWORD = _required("DB_PASSWORD")
    DB_HOST = _required("DB_HOST")
    DB_PORT = _optional("DB_PORT", "3306")
    DATA_DB_NAME = _required("DATA_DB_NAME")
    SEMANTIC_DB_NAME = _optional("SEMANTIC_DB_NAME")
    SQLALCHEMY_DATABASE_URI = _database_uri()

    UPLOAD_FOLDER = _required("UPLOAD_FOLDER")
    FILE_FOLDER = _required("FILE_FOLDER")
    ALLOWED_EXTENSIONS = _extension_set(_required("ALLOWED_EXTENSIONS"))

    # Werkzeug refuses larger request bodies with 413 while parsing, including
    # chunked bodies that carry no Content-Length.
    MAX_CONTENT_LENGTH = int(_optional("MAX_CONTENT_LENGTH", str(16 * 1024 * 1024)))
    # Lipid analysis holds every parsed value in memory, and its per-row work
    # grows with line length and the number of sample groups.
    LIPID_MAX_UPLOAD_BYTES = int(_optional("LIPID_MAX_UPLOAD_BYTES", str(4 * 1024 * 1024)))
    LIPID_MAX_ROWS = int(_optional("LIPID_MAX_ROWS", "10000"))
    LIPID_MAX_CELLS = int(_optional("LIPID_MAX_CELLS", "2000000"))
    LIPID_MAX_LINE_LENGTH = int(_optional("LIPID_MAX_LINE_LENGTH", "65536"))
    LIPID_MAX_GROUPS = int(_optional("LIPID_MAX_GROUPS", "20"))

    SPINAL_DATABASE_URI = _optional("SPINAL_DATABASE_URI")
    SPINAL_DB_NAME = _optional("SPINAL_DB_NAME")


_mail_server = _optional("MAIL_SERVER")
if _mail_server:
    Config.MAIL_SERVER = _mail_server
    Config.MAIL_PORT = int(_optional("MAIL_PORT", "25"))
    Config.MAIL_USE_TLS = _as_bool(_optional("MAIL_USE_TLS", ""))
    _mail_username = _optional("MAIL_USERNAME")
    if _mail_username:
        Config.MAIL_USERNAME = _mail_username
    _mail_password = _optional("MAIL_PASSWORD")
    if _mail_password:
        Config.MAIL_PASSWORD = _mail_password
    _mail_sender = _optional("MAIL_DEFAULT_SENDER")
    if _mail_sender:
        Config.MAIL_DEFAULT_SENDER = _mail_sender
