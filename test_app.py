import os
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from fastapi.testclient import TestClient

tmp = tempfile.TemporaryDirectory()
os.environ.update(
    DB_PATH=tmp.name + "/unit.db",
    ALLOW_DEMO="1",
    SECURE_COOKIE="0",
    PUBLIC_ORIGIN="",
    METRICS_KEY=secrets.token_hex(24),
)
import platform_api as base
from app import app


def post(c, action, **kwargs):
    return c.post("/api", json=dict(action=action, **kwargs))


def good(c, action, **kwargs):
    r = post(c, action, **kwargs)
    assert r.status_code == 200, (r.status_code, r.text[:140])
    return r.json()


def client(guest=True):
    c = TestClient(app)
    r = c.post(
        "/auth",
        json={"guest": True} if guest else {"name": "tester", "password": password},
    )
    assert r.status_code == 200, r.text
    return c


password = secrets.token_hex(16)
base.provision("tester", password)


class Common(unittest.TestCase):
    def setUp(self):
        base.buckets.clear()

    def test_private_cache_and_asset_revalidation(self):
        c = client()
        self.assertEqual(c.get("/session").headers["cache-control"], "no-store")
        self.assertEqual(post(c, "list").headers["cache-control"], "no-store")
        res = c.get("/static/client.js")
        self.assertEqual(res.headers["cache-control"], "public, no-cache")
        self.assertEqual(
            c.get(
                "/static/client.js", headers={"If-None-Match": res.headers["etag"]}
            ).status_code,
            304,
        )

    def test_disabling_demo_revokes_guest_access(self):
        c = client()
        with patch.object(base, "demo", False):
            self.assertEqual(post(c, "list").status_code, 401)
            self.assertEqual(c.post("/auth", json={"guest": True}).status_code, 403)
            self.assertEqual(post(client(False), "list").status_code, 200)

    def test_successful_auth_clears_account_strikes(self):
        for _ in range(7):
            base.limited(("login", "tester"), 8)
        c = client(False)
        self.assertNotIn(("login", "tester"), base.buckets)
        self.assertIn(("auth", "testclient"), base.buckets)
        self.assertEqual(c.post("/auth", json={"guest": "false"}).status_code, 422)

    def test_password_change_revokes_all_sessions(self):
        name = "private_" + secrets.token_hex(6)
        base.provision(name, password)
        users = [TestClient(app), TestClient(app)]
        for c in users:
            self.assertEqual(
                c.post("/auth", json=dict(name=name, password=password)).status_code,
                200,
            )
        base.provision(name, secrets.token_hex(21), reset=True)
        for c in users:
            self.assertEqual(post(c, "list").status_code, 401)

    def test_readiness(self):
        c = TestClient(app)
        self.assertTrue(c.get("/health").json()["ready"])
        self.assertIn("frame-ancestors", c.get("/").headers["content-security-policy"])

    def test_login_and_logout(self):
        c = client(False)
        self.assertTrue(c.get("/session").json()["account"])
        self.assertEqual(post(c, "list").status_code, 200)
        c.post("/logout", json={})
        self.assertEqual(post(c, "list").status_code, 401)

    def test_password_not_logged_in_validation(self):
        c = TestClient(app)
        self.assertNotIn(
            password, c.post("/auth", json={"password": password * 12}).text
        )
        self.assertEqual(
            c.post("/auth", json={"name": "tester", "password": "bad"}).status_code, 401
        )

    def test_abuse_throttle(self):
        c = TestClient(app)
        for i in range(8):
            base.limited(("login", "tester"), 8)
        self.assertEqual(
            c.post("/auth", json={"name": "tester", "password": "bad"}).status_code, 429
        )

    def test_origin(self):
        self.assertEqual(
            client()
            .post(
                "/api",
                json={"action": "list"},
                headers={"Origin": "https://other.test"},
            )
            .status_code,
            403,
        )

    def test_invalid_payload(self):
        c = client()
        self.assertEqual(post(c, "list", extra=1).status_code, 422)
        self.assertEqual(c.post("/api", json={"x": "q" * 1800000}).status_code, 413)

    def test_session_expiry(self):
        c = client()
        with base.db(True) as db:
            db.execute(
                "update sessions set expires=0 where hash=?",
                (base.digest(c.cookies[base.cookie]),),
            )
        self.assertEqual(post(c, "list").status_code, 401)

    def test_metrics(self):
        c = TestClient(app)
        self.assertEqual(c.get("/metrics").status_code, 403)
        self.assertEqual(
            c.get(
                "/metrics",
                headers={"authorization": "Bearer " + os.environ["METRICS_KEY"]},
            ).status_code,
            200,
        )

    def test_guest_delete(self):
        c = client()
        owner = c.get("/session").json()["account"]["id"]
        c.post("/logout", json={})
        with base.db() as db:
            self.assertIsNone(
                db.execute("select id from accounts where id=?", (owner,)).fetchone()
            )

    def test_backup_restore(self):
        dest = tmp.name + "/backup.db"
        subprocess.run([sys.executable, "manage.py", "backup", dest], check=True)
        from contextlib import closing

        with closing(sqlite3.connect(dest)) as c:
            self.assertEqual(c.execute("pragma integrity_check").fetchone()[0], "ok")
            self.assertEqual(
                c.execute("select count(*) from sessions").fetchone()[0], 0
            )
            self.assertEqual(
                c.execute(
                    'select count(*) from accounts where name="tester"'
                ).fetchone()[0],
                1,
            )
        subprocess.run(
            [
                sys.executable,
                "-c",
                'from platform_api import resolve,db; from app import app; from fastapi.testclient import TestClient; import os; c=TestClient(app); assert c.post("/auth",json={"name":"tester","password":os.environ["RESTORE_PASSWORD"]}).status_code==200; assert c.post("/api",json={"action":"list"}).status_code==200',
            ],
            env=dict(os.environ, DB_PATH=dest, RESTORE_PASSWORD=password),
            check=True,
        )


class Domain(unittest.TestCase):
    def setUp(self):
        base.buckets.clear()
        self.c = client()

    def test_write_race(self):
        t = good(self.c, "list")["slots"][0]
        with ThreadPoolExecutor(5) as p:
            statuses = sorted(
                p.map(
                    lambda _: post(
                        self.c, "book", name="Meera Das", start=t
                    ).status_code,
                    range(5),
                )
            )
        self.assertEqual(statuses, [200, 409, 409, 409, 409])

    def test_revisions(self):
        j = good(self.c, "list")
        b = j["bookings"][0]
        info = dict(ref=b["id"], revision=b["revision"])
        z = good(self.c, "move", **info, start=j["slots"][0])
        self.assertEqual(post(self.c, "cancel", **info).status_code, 409)
        self.assertIn(b["start"], z["slots"])

    def test_foreign_cancel(self):
        b = good(self.c, "list")["bookings"][0]
        self.assertEqual(
            post(client(), "cancel", ref=b["id"], revision=b["revision"]).status_code,
            409,
        )

    def test_validation(self):
        t = good(self.c, "list")["slots"][0]
        self.assertEqual(post(self.c, "book", start=t, name="<>").status_code, 422)
        self.assertEqual(post(self.c, "book", start=32, name="Meera").status_code, 409)

    def test_voice_state(self):
        j = good(self.c, "list")
        a = good(self.c, "turn", text="Earliest")
        self.assertEqual(a["start"], j["slots"][0])
        b = good(self.c, "turn", text="My name is Mira Sen.", start=a["start"])
        self.assertEqual(b["name"], "Mira Sen")
        self.assertEqual(
            good(self.c, "turn", text="yes", start=a["start"], name=b["name"])["stage"],
            "ready",
        )
        self.assertEqual(j, good(self.c, "list"))

    def test_localized(self):
        for lang, name, yes in [("te", "సురేష్", "అవును"), ("hi", "दीपक", "हाँ")]:
            t = good(self.c, "list")["slots"][0]
            self.assertEqual(
                good(self.c, "turn", start=t, text=name, language=lang)["stage"],
                "check",
            )
            self.assertEqual(
                good(self.c, "turn", start=t, name=name, text=yes, language=lang)[
                    "stage"
                ],
                "ready",
            )
            good(self.c, "book", start=t, name=name)

    def test_silence_stream(self):
        with self.c.websocket_connect(
            "/listen", headers={"Origin": "http://testserver"}
        ) as ws:
            ws.send_bytes(bytes(4096))
            ws.send_bytes(b"")
            self.assertEqual(ws.receive_json(), {"final": ""})

    def test_phone(self):
        from twilio.request_validator import RequestValidator

        key = secrets.token_hex(24)
        url = "https://example.test/phone"
        sid = "CA" + secrets.token_hex(16)
        c = client(False)
        with patch.dict(
            os.environ, TWILIO_URL=url, TWILIO_AUTH_TOKEN=key, PHONE_OWNER="tester"
        ):

            def send(step, text):
                params = {"CallSid": sid, "SpeechResult": text}
                path = "/phone?step=" + str(step)
                sig = RequestValidator(key).compute_signature(
                    url + "?step=" + str(step), params
                )
                result = c.post(path, data=params, headers={"X-Twilio-Signature": sig})
                self.assertEqual(result.status_code, 200, result.text)
                return result.text

            self.assertEqual(c.post("/phone", data={"CallSid": sid}).status_code, 403)
            self.assertIn("Gather", send(0, ""))
            self.assertIn("Who should", send(1, "one"))
            self.assertIn("Meera", send(2, "Meera"))
            self.assertIn("confirmed", send(3, "yes"))
            self.assertIn("confirmed", send(3, "yes"))
            self.assertEqual(len(good(c, "list")["bookings"]), 1)

    def test_conflicting_slot_is_not_substituted(self):
        t = good(self.c, "list")["slots"][0]
        good(self.c, "book", start=t, name="Noor")
        r = post(self.c, "turn", choices=[t], text="one")
        self.assertEqual(r.status_code, 409)

    def test_first_available_and_restart(self):
        t = good(self.c, "turn", text="First available.")["start"]
        self.assertGreater(t, 0)
        j = good(self.c, "turn", start=t, name="Sam Lee", text="No")
        self.assertEqual((j["stage"], j["start"], j["name"]), ("pick", 0, ""))

    def test_ambiguous_times_never_substitute(self):
        from app import now, interpret, Input

        times = [
            int(now().replace(hour=h, minute=0, second=0, microsecond=0).timestamp())
            for h in (10, 15)
        ]
        for phrase in [
            "book on May 3",
            "option 3",
            "slot three",
            "15pm",
            "3:30 pm",
            "3 PM or 10 AM",
            "10:15",
            "for 3 people",
            "2029-02-15",
            "month 10",
            "no, not at 3 pm",
            "3:0",
        ]:
            with self.subTest(phrase=phrase):
                self.assertEqual(
                    interpret(times, Input(action="turn", text=phrase, choices=times))[
                        "start"
                    ],
                    0,
                )

    def test_voice_day_and_language(self):
        from app import now, interpret, Input
        from datetime import timedelta

        today = now().replace(hour=10, minute=0, second=0, microsecond=0)
        slots = [int((today + timedelta(days=i)).timestamp()) for i in range(3)]
        for phrase in [
            "tomorrow at ten",
            "రేపు పది గంటలకు",
            "कल दस बजे",
            "tomorrow 10 AM",
            "tomorrow at 10:00",
            "the first available tomorrow",
        ]:
            with self.subTest(phrase=phrase):
                self.assertEqual(
                    interpret(
                        slots, Input(action="turn", text=phrase, choices=slots[:1])
                    )["start"],
                    slots[1],
                )
        self.assertEqual(
            interpret(slots, Input(action="turn", text="Book for tomorrow at ten"))[
                "name"
            ],
            "",
        )
        self.assertEqual(
            interpret(
                slots, Input(action="turn", text="Book for Mira tomorrow at 10 AM")
            )["name"],
            "Mira",
        )
        self.assertEqual(
            interpret(slots, Input(action="turn", text="day after tomorrow at 10 am"))[
                "start"
            ],
            slots[2],
        )

    def test_stale_time_list_must_refresh(self):
        from app import now, interpret, Input
        from datetime import timedelta

        tomorrow = now().replace(
            hour=15, minute=0, second=0, microsecond=0
        ) + timedelta(days=1)
        stale = int((tomorrow - timedelta(days=1)).timestamp())
        out = interpret(
            [int(tomorrow.timestamp())],
            Input(action="turn", text="3 pm", choices=[stale]),
        )
        self.assertEqual(out["start"], 0)

    def test_client_identity_rejects_coerced_input(self):
        self.assertEqual(
            post(self.c, "book", name="Someone", start=True).status_code, 422
        )

    def test_calendar_window_tracks_local_days_across_offset_changes(self):
        from app import calendar_window
        from datetime import date, datetime, timedelta
        from zoneinfo import ZoneInfo

        for region in [
            "America/Los_Angeles",
            "Asia/Kolkata",
            "Pacific/Kiritimati",
            "Pacific/Pago_Pago",
        ]:
            tz = ZoneInfo(region)
            for start in [date(2026, 3, 5), date(2026, 10, 28)]:
                with self.subTest(region=region, start=start):
                    days, slots = calendar_window(start, tz)
                    self.assertEqual(
                        [datetime.fromtimestamp(t, tz).date() for t in days],
                        [start + timedelta(days=i) for i in range(14)],
                    )
                    self.assertEqual(len(set(slots)), 96)
                    for stamp in slots:
                        dt = datetime.fromtimestamp(stamp, tz)
                        self.assertLess(dt.weekday(), 6)
                        self.assertIn(dt.hour, (9, 10, 11, 12, 14, 15, 16, 17))

    def test_corrections_require_another_confirmation(self):
        from app import now, interpret, Input

        start, later = [
            int(now().replace(hour=h, minute=0, second=0, microsecond=0).timestamp())
            for h in [10, 15]
        ]

        def change(text, t=start, name="Ria"):
            return interpret(
                [start, later], Input(action="turn", start=t, name=name, text=text)
            )

        changed = change("Actually, make it three PM")
        self.assertEqual(
            (changed["stage"], changed["name"], changed["start"]),
            ("check", "Ria", later),
        )
        renamed = change("Change the name to Riya Sen", later)
        self.assertEqual(
            (renamed["stage"], renamed["name"], renamed["start"]),
            ("check", "Riya Sen", later),
        )
        self.assertEqual(change("yes", later, "Riya Sen")["stage"], "ready")
        self.assertEqual(change("change the time to 3:30 PM")["stage"], "pick")

    def test_clock_correction_cannot_roll_over_to_another_date(self):
        from app import now, interpret, Input
        from datetime import timedelta

        base_time = now().replace(hour=10, minute=0, second=0, microsecond=0)
        s = int(base_time.timestamp())
        next_day = int((base_time + timedelta(days=1, hours=5)).timestamp())
        state = Input(action="turn", start=s, name="Ria", text="move it to three PM")
        self.assertEqual(interpret([s, next_day], state)["start"], 0)
        corrected = interpret(
            [s, next_day],
            state.model_copy(update={"text": "move it to tomorrow at three PM"}),
        )
        self.assertEqual((corrected["start"], corrected["stage"]), (next_day, "check"))

    def test_phone_rejects_wrong_account_and_unexpected_body(self):
        from twilio.request_validator import RequestValidator

        key = secrets.token_hex(28)
        url = "https://example.test/phone"
        with patch.dict(
            os.environ,
            TWILIO_URL=url,
            TWILIO_ACCOUNT_SID="AC" + secrets.token_hex(16),
            TWILIO_AUTH_TOKEN=key,
            PHONE_OWNER="tester",
        ):
            body = dict(
                CallSid="CA" + secrets.token_hex(16),
                AccountSid="AC" + secrets.token_hex(16),
            )
            sig = RequestValidator(key).compute_signature(url, body)
            self.assertEqual(
                self.c.post(
                    "/phone", data=body, headers={"X-Twilio-Signature": sig}
                ).status_code,
                403,
            )
            self.assertEqual(self.c.post("/phone", json=body).status_code, 415)
            self.assertEqual(
                self.c.post("/phone", data={"SpeechResult": "X" * 65536}).status_code,
                413,
            )

    def test_call_without_booking_does_not_query_provider(self):
        from check_call import confirm
        from unittest.mock import Mock

        provider = Mock()
        with self.assertRaises(ValueError):
            confirm(
                base.dbfile,
                "tester",
                "AC" + secrets.token_hex(16),
                secrets.token_hex(32),
                "CA" + secrets.token_hex(16),
                provider,
            )
        provider.get.assert_not_called()
