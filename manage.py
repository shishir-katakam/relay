import argparse
import os
import secrets
import sqlite3
from getpass import getpass
from pathlib import Path

os.umask(0o077)
parser = argparse.ArgumentParser()
parser.add_argument(
    "action",
    choices=["demo", "run", "add", "reset", "backup", "purge", "token", "revoke"],
)
parser.add_argument("name", nargs="?")
parser.add_argument("--port", type=int, default=8101)
args = parser.parse_args()
if args.action in ("demo", "run"):
    os.environ.setdefault("SECURE_COOKIE", "0")
    if args.action == "demo":
        os.environ["ALLOW_DEMO"] = "1"
    import uvicorn

    uvicorn.run(
        "app:app",
        host="127.0.0.1",
        port=args.port,
        proxy_headers=False,
        access_log=False,
        ws_max_size=64000,
    )
else:
    import time

    from platform_api import db, dbfile, digest, provision, purge

    if args.action == "purge":
        with db(True) as c:
            purge(c)
    elif args.action == "backup":
        if not args.name:
            parser.error("Specify a new database filename.")
        Path(args.name).touch(exist_ok=False)
        from contextlib import closing

        with closing(sqlite3.connect(dbfile)) as c, closing(
            sqlite3.connect(args.name)
        ) as out:
            c.backup(out)
            if out.execute("pragma integrity_check").fetchone()[0] != "ok":
                raise RuntimeError("Integrity check failed")
            out.execute("pragma foreign_keys=on")
            out.execute("delete from sessions")
            out.execute("delete from accounts where expires is not null")
            out.commit()
    else:
        if not args.name:
            parser.error("Specify a user.")
        if args.action in ("add", "reset"):
            pw = getpass("New password: ")
            if pw != getpass("Repeat: "):
                parser.error("Mismatch")
            provision(args.name, pw, args.action == "reset")
        else:
            with db(True) as c:
                row = c.execute(
                    "select id from accounts where name=? and expires is null",
                    (args.name,),
                ).fetchone()
                if not row:
                    parser.error("Unknown account")
                if args.action == "token":
                    token = secrets.token_urlsafe(36)
                    c.execute(
                        "insert into sessions values(?,?,?)",
                        (digest(token), row[0], int(time.time()) + 86400),
                    )
                    print(token)
                else:
                    c.execute("delete from sessions where owner=?", (row[0],))
