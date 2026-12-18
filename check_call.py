"""Match one recent, completed inbound Twilio call to its confirmed Relay booking."""

import json
import os
import re
import sqlite3
import time
from getpass import getpass
from pathlib import Path

import httpx


def confirm(dbfile, owner, account, token, sid, client):
    if (
        not re.fullmatch(r"AC[0-9a-fA-F]{32}", account)
        or not re.fullmatch(r"CA[0-9a-fA-F]{32}", sid)
        or not token
        or not owner
    ):
        raise ValueError("Missing phone configuration or invalid account or call SID.")
    con = sqlite3.connect(Path(dbfile).resolve().as_uri() + "?mode=ro", uri=True)
    try:
        row = con.execute(
            """select c.state,c.owner,c.step from calls c join accounts a on a.id=c.owner
            where c.sid=? and a.name=? and c.expires>? and a.expires is null""",
            (sid, owner, int(time.time())),
        ).fetchone()
        if not row:
            raise ValueError("No matching unexpired call in this workspace.")
        state = json.loads(row[0])
        if (
            state.get("stage") != "done"
            or not con.execute(
                "select 1 from bookings where owner=? and id=? and channel='Phone'",
                (row[1], state.get("booking")),
            ).fetchone()
        ):
            raise ValueError("The call has no matching confirmed phone booking.")
    finally:
        con.close()
    response = client.get(
        f"https://api.twilio.com/2010-04-01/Accounts/{account}/Calls/{sid}.json",
        auth=(account, token),
    )
    response.raise_for_status()
    v = response.json()
    if (
        v.get("account_sid") != account
        or v.get("sid") != sid
        or v.get("direction") != "inbound"
        or v.get("status") != "completed"
        or int(v.get("duration") or 0) <= 0
    ):
        raise ValueError(
            "Twilio has not confirmed a completed inbound call with positive duration."
        )
    return {
        "provider": "Twilio",
        "inbound": "completed",
        "duration_seconds": int(v["duration"]),
        "relay_steps": row[2],
        "matching_booking": True,
    }


def main():
    with httpx.Client(trust_env=False, timeout=10, follow_redirects=False) as client:
        try:
            print(
                json.dumps(
                    confirm(
                        os.getenv("DB_PATH", str(Path(__file__).with_name("state.db"))),
                        os.getenv("PHONE_OWNER", ""),
                        os.getenv("TWILIO_ACCOUNT_SID", ""),
                        os.getenv("TWILIO_AUTH_TOKEN", ""),
                        getpass("Call SID (hidden): ").strip(),
                        client,
                    ),
                    indent=2,
                )
            )
        except (
            ValueError,
            TypeError,
            AttributeError,
            sqlite3.Error,
            httpx.HTTPError,
        ) as exc:
            raise SystemExit(
                f"Call unverified ({type(exc).__name__}). Check credentials, recent call status and matching phone booking."
            ) from None


if __name__ == "__main__":
    main()
