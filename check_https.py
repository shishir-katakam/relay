"""Boot a new private instance and local HTTPS proxy. Never contacts a provider."""

import argparse
import json
import os
from pathlib import Path
import secrets
import ssl
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack

import httpx
from verify_live import verify


def wait_for(proc, func):
    for _ in range(200):
        if proc.poll() is not None:
            raise RuntimeError("Service exited. Check that ports are available.")
        try:
            if func():
                return
        except (httpx.TransportError, OSError):
            pass
        time.sleep(0.15)
    raise RuntimeError("Service startup timed out.")


def stop(proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def simulated_call(c, report, env, account, secret):
    from twilio.request_validator import RequestValidator
    from xml.etree import ElementTree as ET
    from check_call import confirm

    sid = "CA" + secrets.token_hex(16)
    url = env["TWILIO_URL"]

    def send(n, code=200, sign=True, **data):
        path = url + ("?step=" + str(n) if n else "")
        payload = dict(CallSid=sid, AccountSid=account)
        payload.update(data)
        sig = (
            RequestValidator(secret).compute_signature(path, payload)
            if sign
            else "invalid"
        )
        r = c.post(path, data=payload, headers={"X-Twilio-Signature": sig})
        assert r.status_code == code, (n, r.status_code)
        if code == 200:
            xml = ET.fromstring(r.content)
            gather = xml.find("Gather")
            if gather is not None:
                assert (
                    gather.get("action") == url + "?step=" + str(n + 1)
                    and gather.get("method") == "POST"
                )
            return r.text

    send(0, 403, False)
    send(0, 403, AccountSid="AC" + secrets.token_hex(16))
    assert "Gather" in send(0)
    send(2, 409, Digits="1")
    assert "Who should" in send(1, Digits="1")
    assert "Meera" in send(2, SpeechResult="Meera")
    assert "Kavya" in send(3, SpeechResult="Change the name to Kavya")
    assert not c.post("/api", json={"action": "list"}).json()["bookings"]
    final = send(4, SpeechResult="Yes")
    assert (
        "confirmed" in final
        and "Hangup" in final
        and send(4, SpeechResult="Yes") == final
    )
    rows = c.post("/api", json={"action": "list"}).json()["bookings"]
    assert (
        len(rows) == 1 and rows[0]["guest"] == "Kavya" and rows[0]["channel"] == "Phone"
    )
    send(5, 409, SpeechResult="Yes")
    report["signed_callbacks"] = {
        "transport": "HTTPS",
        "source": "local Twilio SDK signatures, no carrier",
        "checks": [
            "bad signature denied",
            "wrong account denied",
            "out-of-order turn denied",
            "DTMF selection",
            "spoken name correction",
            "explicit confirmation",
            "retry idempotent",
            "one matching booking",
            "extra turn denied",
        ],
    }

    def reply(request):
        assert (
            request.method == "GET"
            and request.url.host == "api.twilio.com"
            and request.url.path.endswith(sid + ".json")
        )
        return httpx.Response(
            200,
            json=dict(
                account_sid=account,
                sid=sid,
                direction="inbound",
                status="completed",
                duration="30",
            ),
        )

    with httpx.Client(transport=httpx.MockTransport(reply)) as mock:
        assert confirm(env["DB_PATH"], "checker", account, secret, sid, mock)[
            "matching_booking"
        ]
    report["call_lookup"] = "Contract test with a simulated provider response only"


def scenario(c, report):
    assert c.post("/api", json={"action": "list"}).is_success


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--caddy", default="caddy", help="Caddy executable")
    parser.add_argument(
        "--clips",
        nargs=3,
        help="Choice, name and yes WAV files for the optional browser test",
    )
    args = parser.parse_args()
    cwd = Path(__file__).resolve().parent
    name = (cwd / "name.txt").read_text().strip()
    index = {"Relay": 1, "Sieve": 2, "Ledger": 3}[name]
    port = 8100 + index
    domain = f"localhost:{8440+index}"
    url = "https://" + domain
    secret = secrets.token_hex(26)
    account = "AC" + secrets.token_hex(16)
    password = secrets.token_hex(18)
    with tempfile.TemporaryDirectory() as t, ExitStack() as stack:
        env = dict(
            os.environ,
            DB_PATH=t + "/check.db",
            PUBLIC_ORIGIN=url,
            ALLOW_DEMO="0",
            SECURE_COOKIE="1",
            PHONE_OWNER="checker",
            TWILIO_URL=url + "/phone",
            TWILIO_ACCOUNT_SID=account,
            TWILIO_AUTH_TOKEN=secret,
            TZ_NAME="Asia/Kolkata",
            OLLAMA_URL="",
            XDG_CONFIG_HOME=t,
            XDG_DATA_HOME=t,
            HOME=t,
        )
        env[name.upper() + "_DOMAIN"] = domain
        subprocess.run(
            [
                sys.executable,
                "-c",
                "import platform_api as p,sys;p.provision('checker',sys.stdin.read())",
            ],
            input=password.encode(),
            cwd=cwd,
            env=env,
            check=True,
        )
        proc = subprocess.Popen(
            [sys.executable, "manage.py", "run", "--port", str(port)],
            cwd=cwd,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        stack.callback(stop, proc)
        with httpx.Client(trust_env=False, timeout=2) as test:
            wait_for(
                proc, lambda: test.get(f"http://127.0.0.1:{port}/health").is_success
            )
        config = Path(t) / "Caddyfile"
        config.write_text(
            "{\n admin off\n local_certs\n skip_install_trust\n auto_https disable_redirects\n}\n"
            + (cwd / "Caddyfile")
            .read_text()
            .replace("    encode gzip", "    bind 127.0.0.1\n    encode gzip")
        )
        proxy = subprocess.Popen(
            [args.caddy, "run", "--config", str(config), "--adapter", "caddyfile"],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        stack.callback(stop, proxy)
        ca = Path(t) / "caddy/pki/authorities/local/root.crt"
        wait_for(proxy, ca.exists)
        with httpx.Client(
            verify=ssl.create_default_context(cafile=str(ca)),
            trust_env=False,
            base_url=url,
            headers={"Origin": url},
            timeout=20,
        ) as c:
            wait_for(proxy, lambda: c.get("/health").is_success)
            report = verify(url, "checker", str(ca), password)
            report["scope"] = (
                "Local HTTPS, temporary database, private CA, no public traffic"
            )
            c.post(
                "/auth", json={"name": "checker", "password": password}
            ).raise_for_status()
            scenario(c, report)
            simulated_call(c, report, env, account, secret)
            if args.clips:
                from audio_check import secure_browser_test

                secure_browser_test(url, password, args.clips, report)
            c.post("/logout", json={}).raise_for_status()
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
