import binascii
import ipaddress
import logging
import os
from functools import wraps
from urllib.parse import urlsplit

from flask import Response, abort, current_app, jsonify, request, session

logger = logging.getLogger(__file__)


def normalize_allowed_host(host):
    if not host or any(ch.isspace() or ch in "/\\?#@" for ch in host):
        return None
    try:
        parsed = urlsplit("//" + host)
        if (
            not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
        ):
            return None
        parsed.port
    except ValueError:
        return None
    return parsed.hostname.lower()


def parse_allowed_hosts(value):
    hosts = []
    for host in value.split(","):
        normalized = normalize_allowed_host(host.strip())
        if normalized and normalized not in hosts:
            hosts.append(normalized)
    return hosts


def add_csrf_token_to_session():
    if "csrf_token" not in session:
        session["csrf_token"] = binascii.hexlify(os.urandom(20)).decode("utf-8")


def is_allowed_host(host):
    hostname = normalize_allowed_host(host)
    if hostname is None:
        return False
    if hostname == "localhost":
        return True
    try:
        ipaddress.ip_address(hostname)
        return True
    except ValueError:
        pass
    allowed_hosts = current_app.config.get("gdbgui_allowed_hosts", [])
    if isinstance(allowed_hosts, str):
        allowed_hosts = [allowed_hosts]
    return any(hostname == normalize_allowed_host(allowed) for allowed in allowed_hosts)


def is_cross_origin(request):
    """Compare headers HOST and ORIGIN. Remove protocol prefix from ORIGIN, then
    compare. Return true if they are not equal
    example HTTP_HOST: '127.0.0.1:5000'
    example HTTP_ORIGIN: 'http://127.0.0.1:5000'
    """
    origin = request.environ.get("HTTP_ORIGIN")
    host = request.environ.get("HTTP_HOST")
    if not is_allowed_host(host):
        return True
    if origin is None:
        # origin is sometimes omitted by the browser when origin and host are equal
        return False

    try:
        parsed_origin = urlsplit(origin)
        parsed_origin.port
    except ValueError:
        return True
    if (
        parsed_origin.scheme.lower() not in ("http", "https")
        or not parsed_origin.netloc
        or parsed_origin.username is not None
        or parsed_origin.password is not None
    ):
        return True
    return host.lower() != parsed_origin.netloc.lower()


def csrf_protect(f):
    """A decorator to add csrf protection by validing the X_CSRFTOKEN
    field in request header"""

    @wraps(f)
    def wrapper(*args, **kwargs):
        token = session.get("csrf_token", None)
        if token is None or token != request.environ.get("HTTP_X_CSRFTOKEN"):
            logger.warning("Received invalid csrf token. Aborting")
            abort(403)
        # call original request handler
        return f(*args, **kwargs)

    return wrapper


def client_error(obj):
    return jsonify(obj), 400


def authenticate(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if current_app.config.get("gdbgui_auth_user_credentials") is not None:
            auth = request.authorization
            if (
                not auth
                or not auth.username
                or not auth.password
                or not credentials_are_valid(auth.username, auth.password)
            ):
                return Response(
                    "You must log in to continue.",
                    401,
                    {"WWW-Authenticate": 'Basic realm="gdbgui_login"'},
                )

        return f(*args, **kwargs)

    return wrapper


def credentials_are_valid(username, password):
    user_credentials = current_app.config.get("gdbgui_auth_user_credentials")
    if user_credentials is None:
        return False

    elif len(user_credentials) < 2:
        return False

    return user_credentials[0] == username and user_credentials[1] == password
