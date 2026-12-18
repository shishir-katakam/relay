"""Check one real HTTPS deployment with strict system trust. No demo data is created."""

from argparse import ArgumentParser
from getpass import getpass
import json
from pathlib import Path
import ssl
import http.cookiejar
from urllib.parse import urlsplit
from urllib.request import (
    HTTPRedirectHandler,
    HTTPSHandler,
    HTTPCookieProcessor,
    Request,
    build_opener,
)
from urllib.error import HTTPError, URLError


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def verify(url, login=None, ca=None, password=None):
    app = Path(__file__).with_name("name.txt").read_text().strip()
    url = url.rstrip("/")
    parsed = urlsplit(url)
    require(
        parsed.scheme == "https"
        and parsed.hostname
        and not parsed.username
        and not parsed.password
        and not parsed.path
        and not parsed.query
        and not parsed.fragment,
        "Supply one HTTPS origin without credentials, path or query.",
    )
    jar = http.cookiejar.CookieJar()
    c = build_opener(
        HTTPSHandler(context=ssl.create_default_context(cafile=ca)),
        NoRedirect(),
        HTTPCookieProcessor(jar),
    )
    steps = []

    def fetch(route, data=None, status=200, origin=url):
        headers = {"Origin": origin, "Content-Type": "application/json"}
        try:
            resp = c.open(
                Request(
                    url + route,
                    headers=headers,
                    data=None if data is None else json.dumps(data).encode(),
                ),
                timeout=20,
            )
        except HTTPError as e:
            resp = e
        with resp:
            require(
                resp.code == status, f"{route} expected {status}, received {resp.code}"
            )
            body = resp.read(3_000_000)
            return resp.headers, (
                json.loads(body) if status == 200 and route != "/" else None
            )

    h, _ = fetch("/")
    require(
        h.get("Strict-Transport-Security")
        and "frame-ancestors 'none'" in h.get("Content-Security-Policy", ""),
        "Check HSTS and frame protection.",
    )
    h, v = fetch("/health")
    require(
        v == {"ready": True, "app": app} and h.get("Cache-Control") == "no-store",
        "Wrong instance or unhealthy service.",
    )
    steps.extend(["trusted HTTPS", "response headers", "database readiness"])
    require(
        fetch("/session")[1] == {"account": None, "demo": False},
        "Production must start signed out with demo disabled.",
    )
    fetch("/auth", {"guest": True}, 403)
    fetch("/metrics", status=403)
    fetch("/api", {"action": "list"}, 401)
    fetch("/api", {"action": "list"}, 403, origin="https://cross-origin.invalid")
    steps.extend(
        [
            "demo disabled",
            "private metrics",
            "unauthenticated request denied",
            "foreign origin rejected",
        ]
    )
    if login:
        h, v = fetch(
            "/auth",
            {
                "name": login,
                "password": (
                    password if password is not None else getpass("Account password: ")
                ),
            },
        )
        try:
            cookie = h.get("Set-Cookie", "").lower()
            require(
                all(
                    x in cookie
                    for x in (
                        "__host-",
                        "httponly",
                        "secure",
                        "samesite=strict",
                        "path=/",
                    )
                ),
                "Expected a secure, host-only session.",
            )
            require(
                fetch("/session")[1]["account"]["name"] == login, "Session missing."
            )
            fetch("/api", {"action": "list"})
        finally:
            fetch("/logout", {})
        require(fetch("/session")[1]["account"] is None, "Session still active.")
        steps.extend(["secure sign-in", "authenticated workspace", "logout"])
    return {"app": app, "origin": url, "passed": steps}


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("origin")
    parser.add_argument("--login")
    parser.add_argument("--ca", help="Optional PEM file for your private CA")
    args = parser.parse_args()
    try:
        print(json.dumps(verify(args.origin, args.login, args.ca), indent=2))
    except (URLError, TimeoutError, OSError, ValueError, KeyError) as e:
        raise SystemExit(
            f"Deployment verification failed ({type(e).__name__}). Check DNS, HTTPS, login and service logs."
        )
