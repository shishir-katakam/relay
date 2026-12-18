"""Run inside a fresh isolated test container, using its actual running web service."""

import http.cookiejar
import json
import os
from pathlib import Path
import sys
import time
from urllib import request


def main():
    if os.environ.get("ALLOW_DEMO") != "1" or os.environ.get("SECURE_COOKIE") != "0":
        sys.exit("Use docker_smoke.sh on a disposable offline container.")
    name = Path(__file__).with_name("name.txt").read_text().strip()
    client = request.build_opener(
        request.ProxyHandler({}),
        request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
    )

    def call(route, data=None):
        req = request.Request(
            "http://127.0.0.1:8000/" + route,
            data=json.dumps(data).encode() if data is not None else None,
            headers={"Content-Type": "application/json"},
        )
        with client.open(req, timeout=45) as r:
            assert r.status == 200
            return json.load(r)

    for _ in range(180):
        try:
            health = call("health")
            assert health == {"ready": True, "app": name}
            break
        except OSError:
            time.sleep(1)
    else:
        raise RuntimeError("Startup timeout")
    assert os.getuid() == 10001 and os.stat("/data/state.db").st_size
    assert os.statvfs("/").f_flag & os.ST_RDONLY
    print(name, "ready, UID 10001, read-only root, database present")
    call("auth", dict(guest=True))
    workspace = call("api", dict(action="list"))
    print("Guest session and authenticated list OK")
    turn = call("api", dict(action="turn", text="first available"))
    assert turn["start"] in workspace["slots"] and turn["stage"] == "name"
    response = call("api", dict(action="book", start=turn["start"], name="Ava Parker"))
    assert len(response["bookings"]) == len(workspace["bookings"]) + 1
    print("Conversation and booking OK")
    call("logout", {})
    assert call("session")["account"] is None
    print("Logout OK")


if __name__ == "__main__":
    main()
