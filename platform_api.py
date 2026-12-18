"""Private workspaces. One process, one database, one origin per install."""

import hashlib
import json
import logging
import os
import re
import secrets
import sqlite3
import threading
import time
from collections import Counter, OrderedDict, deque
from contextlib import contextmanager
from pathlib import Path

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

root = Path(__file__).resolve().parent
APP = (root / "name.txt").read_text().strip()
dbfile = os.getenv("DB_PATH", str(root / "state.db"))
demo = os.getenv("ALLOW_DEMO") == "1"
secure = os.getenv("SECURE_COOKIE", "1") == "1"
origin = os.getenv("PUBLIC_ORIGIN", "").rstrip("/")
cookie = ("__Host-" if secure else "") + APP.lower() + "_session"
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=root / "static"))
ph = PasswordHasher(time_cost=3, memory_cost=32768, parallelism=1)
dummy = ph.hash(secrets.token_hex(24))
logger = logging.getLogger("uvicorn.error")
counter = Counter()
buckets = OrderedDict()
mutex = threading.Lock()
auth_workers = threading.BoundedSemaphore(3)


def check(condition, reason, status=422):
    if not condition:
        raise HTTPException(status, reason)


@contextmanager
def db(write=False):
    c = sqlite3.connect(dbfile, timeout=6)
    c.row_factory = sqlite3.Row
    try:
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("PRAGMA secure_delete=ON")
        c.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        with c:
            yield c
    finally:
        c.close()


with db() as c:
    c.executescript("""
    pragma journal_mode=WAL;
    create table if not exists accounts(
        id integer primary key autoincrement, name text not null unique,
        password text, expires integer);
    create table if not exists sessions(
        hash text primary key, owner integer not null references accounts on delete cascade, expires integer not null);
    create index if not exists sessions_owner on sessions(owner);
    """)


def digest(t):
    return hashlib.sha256(t.encode()).hexdigest()


def limited(bucket, cap):
    with mutex:
        now = time.monotonic()
        q = buckets.pop(bucket, deque())
        while q and now - q[0] >= 60:
            q.popleft()
        buckets[bucket] = q
        if len(buckets) > 5000:
            buckets.popitem(last=False)
        if len(q) >= cap:
            return True
        q.append(now)
        return False


def allowed_origin(request):
    incoming = request.headers.get("origin")
    if not incoming:
        return request.scope["type"] != "websocket"
    return incoming == (
        origin
        or request.url.scheme.replace("ws", "http")
        + "://"
        + request.headers.get("host", "")
    )


@app.middleware("http")
async def middleware(r: Request, call_next):
    start = time.perf_counter()
    rid = secrets.token_hex(6)
    err = None
    if r.method == "POST":
        size = r.headers.get("content-length", "")
        if not re.fullmatch("[0-9]{1,8}", size) or int(size) > 1800000:
            err = (413, "Payload too large or missing content length")
        elif r.url.path != "/phone" and (
            not allowed_origin(r)
            or r.headers.get("content-type", "").split(";")[0] != "application/json"
        ):
            err = (403, "Use same-origin JSON")
        elif r.url.path == "/auth" and limited(
            ("auth", r.client.host if r.client else "-"), 30
        ):
            err = (429, "Too many attempts. Retry in one minute.")
    res = JSONResponse({"detail": err[1]}, err[0]) if err else await call_next(r)
    ms = round((time.perf_counter() - start) * 1000, 2)
    cache = "no-store"
    if (
        r.url.path.startswith("/static/")
        and r.method in ("GET", "HEAD")
        and res.status_code in (200, 304)
    ):
        cache = (
            "public, max-age=604800"
            if r.url.path.endswith(".woff2")
            else "public, no-cache"
        )
    res.headers.update(
        {
            "Cache-Control": cache,
            "X-Request-ID": rid,
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
            "Permissions-Policy": "camera=(), geolocation=(), microphone=(self)",
            "Server-Timing": f"app;dur={ms}",
            "Content-Security-Policy": "default-src 'self'; object-src 'none'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
        }
    )
    if r.url.path.startswith(("/api", "/auth", "/phone")):
        with mutex:
            counter[f"http_{res.status_code}"] += 1
            counter["total_ms"] += ms
        logger.info(json.dumps(dict(id=rid, status=res.status_code, ms=ms)))
    return res


@app.exception_handler(RequestValidationError)
async def validation(r, e):
    return JSONResponse({"detail": "Check the fields, format and input limits."}, 422)


@app.exception_handler(sqlite3.OperationalError)
async def db_failure(r, e):
    return JSONResponse({"detail": "Storage unavailable. Please retry."}, 503)


@app.get("/")
def home():
    return FileResponse(root / "static" / "index.html")


@app.get("/health")
def health():
    with db() as c:
        c.execute("select 1 from accounts limit 1")
    return {"ready": True, "app": APP}


@app.get("/metrics")
def metrics(r: Request):
    token = os.getenv("METRICS_KEY", "")
    check(
        len(token) >= 24
        and secrets.compare_digest(
            r.headers.get("authorization", "").encode(), ("Bearer " + token).encode()
        ),
        "Disabled or unauthorized",
        403,
    )
    with mutex:
        return dict(counter)


def resolve(token):
    if not token or len(token) != 48:
        return None
    with db() as c:
        a = c.execute(
            "select id,name,accounts.expires as guest from sessions join accounts on owner=id where hash=? and sessions.expires>? and (accounts.expires is null or accounts.expires>?)",
            (digest(token), time.time(), time.time()),
        ).fetchone()
        return dict(a) if a and (demo or a["guest"] is None) else None


def user(r: Request):
    bearer = r.headers.get("authorization", "")
    a = resolve(
        bearer[7:] if bearer.startswith("Bearer ") else r.cookies.get(cookie, "")
    )
    check(a, "Sign in to continue.", 401)
    check(
        not limited(("api", a["id"]), 240), "Request limit reached. Wait a minute.", 429
    )
    return a


class Data(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=False)


class Login(Data):
    name: str = Field("", max_length=48)
    password: str = Field("", max_length=256)
    guest: bool = False


def provision(name, password, reset=False):
    check(
        re.fullmatch("[a-z][a-z0-9_-]{2,39}", name) and 12 <= len(password) <= 256,
        "Use a 3–40 character lowercase username and a password of 12–256 characters.",
    )
    h = ph.hash(password)
    with db(True) as c:
        if reset:
            check(
                c.execute(
                    "update accounts set password=? where name=? and expires is null",
                    (h, name),
                ).rowcount,
                "Unknown account",
            )
            c.execute(
                "delete from sessions where owner=(select id from accounts where name=?)",
                (name,),
            )
        else:
            c.execute("insert into accounts(name,password) values(?,?)", (name, h))


def purge(c):
    c.execute("delete from sessions where expires<=?", (time.time(),))
    c.execute("delete from accounts where expires<=?", (time.time(),))
    if c.execute(
        "select 1 from sqlite_master where type='table' and name='calls'"
    ).fetchone():
        c.execute("delete from calls where expires<=?", (time.time(),))


@app.get("/session")
def session(r: Request):
    a = resolve(r.cookies.get(cookie, ""))
    return dict(account=a, demo=demo)


@app.post("/auth")
def auth(x: Login, r: Request, response: Response):
    existing = resolve(r.cookies.get(cookie, ""))
    if x.guest:
        check(demo, "Demo disabled", 403)
        if existing:
            return existing
    else:
        name = x.name.strip().lower()
        check(not limited(("login", name), 8), "Retry in one minute.", 429)
        check(auth_workers.acquire(False), "Sign-in service busy.", 503)
        try:
            with db() as c:
                a = c.execute(
                    "select * from accounts where name=? and expires is null", (name,)
                ).fetchone()
            try:
                ph.verify(a["password"] if a else dummy, x.password)
            except VerifyMismatchError:
                raise HTTPException(401, "Check your username and password.")
            check(a, "Invalid login", 401)
        finally:
            auth_workers.release()
    token = secrets.token_urlsafe(36)
    lifetime = 3600 if x.guest else 43200
    exp = int(time.time()) + lifetime
    with db(True) as c:
        purge(c)
        if x.guest:
            check(
                c.execute(
                    "select count(*) from accounts where expires is not null"
                ).fetchone()[0]
                < 50,
                "Demo is at capacity.",
                503,
            )
            name = "demo." + secrets.token_hex(8)
            uid = c.execute(
                "insert into accounts(name,expires) values(?,?)", (name, exp)
            ).lastrowid
            app.state.seed(c, uid)
        else:
            uid = a["id"]
            check(
                c.execute(
                    "select 1 from accounts where id=? and password=?",
                    (uid, a["password"]),
                ).fetchone(),
                "Sign in again.",
                401,
            )
        c.execute(
            "delete from sessions where hash=?", (digest(r.cookies.get(cookie, "")),)
        )
        c.execute("insert into sessions values(?,?,?)", (digest(token), uid, exp))
    if not x.guest:
        with mutex:
            buckets.pop(("login", name), None)
    response.set_cookie(
        cookie,
        token,
        httponly=True,
        secure=secure,
        samesite="strict",
        max_age=lifetime,
        path="/",
    )
    return dict(id=uid, name=name, guest=exp if x.guest else None)


@app.post("/logout")
def logout(r: Request, response: Response):
    with db(True) as c:
        tok = digest(r.cookies.get(cookie, ""))
        c.execute(
            "delete from accounts where expires is not null and id=(select owner from sessions where hash=?)",
            (tok,),
        )
        c.execute("delete from sessions where hash=?", (tok,))
    response.delete_cookie(cookie, secure=secure, httponly=True, samesite="strict")
    return {"ok": True}
