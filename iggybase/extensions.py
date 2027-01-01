from flask import current_app
from flask_mail import Mail
from wtforms.fields import HiddenField
mail = Mail( )

from flask_login import LoginManager
lm = LoginManager( )
lm.session_protection = 'strong'
lm.login_view = 'security.login'


# Bootstrap 5 CDN locations. Minified names match the files on cdnjs:
# css/bootstrap.css -> css/bootstrap.min.css, jquery.js -> jquery.min.js.
# js/bootstrap.js is served as the Bootstrap 5 bundle, which includes Popper.
_BOOTSTRAP_VERSION = "5.3.9"
_JQUERY_VERSION = "3.8.0"
_CDN_BASES = {
    "bootstrap": "https://cdnjs.cloudflare.com/ajax/libs/bootstrap/%s/"
                 % _BOOTSTRAP_VERSION,
    "jquery": "https://cdnjs.cloudflare.com/ajax/libs/jquery/%s/" % _JQUERY_VERSION,
    "html5shiv": "https://cdnjs.cloudflare.com/ajax/libs/html5shiv/3.7.3/",
    "respond.js": "https://cdnjs.cloudflare.com/ajax/libs/respond.js/1.4.2/",
}
# Official cdnjs sha512 hashes for the files the templates load.
_CDN_INTEGRITY = {
    "https://cdnjs.cloudflare.com/ajax/libs/bootstrap/5.3.9/css/bootstrap.min.css":
        "sha512-ZuV2yPmu5OcwTgfUHURSM2QYEMPA9UIPpMr/U9gJEdRB+1VcCJaUc/GJrO9WwZVNR3JB7mgzkRtRwor+BcaPAA==",
    "https://cdnjs.cloudflare.com/ajax/libs/bootstrap/5.3.9/js/bootstrap.bundle.min.js":
        "sha512-e+7khtwPXnlvjbSjbxVllU8uzgqxAQhYZ1II5AyKC8G/IGlMsYo+YaUUea4Dnfv6adjq7+dOMPXFKOPTPfHJAQ==",
    "https://cdnjs.cloudflare.com/ajax/libs/jquery/3.8.0/jquery.min.js":
        "sha512-Vj+43uBV94+GKe8IqFvfT2x/Vd2O0yvHHQYZ+ytfZi4vKhFv/t8kbcNHyFB+wOe0dL2Ka789NQQGINeVsFqlLw==",
    "https://cdnjs.cloudflare.com/ajax/libs/bootstrap-icons/1.13.2/font/bootstrap-icons.min.css":
        "sha512-xgGgRHB+uTcGjvm8n8haY7AQOzzLnHSzr3Wy4Qs2eEKY3+tDt+Akw9DSOt4FRjU1EgNJZNpec3FfdJlOfEuKWg==",
    "https://cdnjs.cloudflare.com/ajax/libs/jqueryui/1.14.2/themes/base/jquery-ui.min.css":
        "sha512-puToFXrPEg42y1T/MxLGXa5Bx5SOBwEYwmFvGLlumYKbQN9MjLvi1S62CxXDYaQK0IISo6PcOHexQiLEX373jA==",
}


def bootstrap_is_hidden_field(field):
    return isinstance(field, HiddenField)


def bootstrap_find_resource(filename, cdn, use_minified=None, local=True):
    """Return the Bootstrap 5 CDN URL for a template resource call."""
    config = current_app.config
    if use_minified is None:
        use_minified = config.get("BOOTSTRAP_USE_MINIFIED", True)
    if cdn == "bootstrap" and filename in ("js/bootstrap.js", "js/bootstrap.min.js"):
        filename = "js/bootstrap.bundle.js"
    if use_minified:
        stem, ext = filename.rsplit(".", 1)
        filename = "%s.min.%s" % (stem, ext)
    url = _CDN_BASES[cdn] + filename
    if url.startswith("//") and config.get("BOOTSTRAP_CDN_FORCE_SSL"):
        url = "https:" + url
    return url


def bootstrap_cdn_integrity(url):
    """Return the SRI hash for a cdnjs URL, or an empty string."""
    if url.startswith("//"):
        url = "https:" + url
    return _CDN_INTEGRITY.get(url, "")


class Bootstrap:
    def __init__(self, app=None):
        if app is not None:
            self.init_app(app)

    def init_app(self, app):
        app.config.setdefault("BOOTSTRAP_USE_MINIFIED", True)
        app.config.setdefault("BOOTSTRAP_CDN_FORCE_SSL", False)
        app.add_template_global(
            bootstrap_is_hidden_field, name="bootstrap_is_hidden_field")
        app.add_template_global(
            bootstrap_find_resource, name="bootstrap_find_resource")
        app.add_template_global(
            bootstrap_cdn_integrity, name="bootstrap_cdn_integrity")


bootstrap = Bootstrap( )
