"""Calendar, turn interpreter, live speech endpoint and optional phone channel."""

import asyncio
import json
import os
import re
import secrets
import threading
import time
import unicodedata
from datetime import datetime, timedelta
from functools import lru_cache
from typing import Literal
from xml.etree import ElementTree as ET
from zoneinfo import ZoneInfo

from fastapi import (
    Depends,
    HTTPException,
    Request,
    Response,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.concurrency import run_in_threadpool
from platform_api import (
    Data,
    allowed_origin,
    app,
    check,
    cookie,
    db,
    limited,
    resolve,
    root,
    user,
)
from pydantic import Field
from twilio.request_validator import RequestValidator
from vosk import KaldiRecognizer, Model, SetLogLevel

SetLogLevel(-1)
speech = Model(str(root / "models" / "speech"))
capacity = threading.BoundedSemaphore(3)
zone = ZoneInfo(os.getenv("TZ_NAME", "Asia/Kolkata"))
with db() as c:
    c.executescript("""
create table if not exists bookings(id text primary key,owner integer not null references accounts on delete cascade,
start integer not null,guest text not null,channel text not null,revision text not null,unique(owner,start));
create table if not exists calls(sid text primary key,owner integer not null references accounts on delete cascade, step integer,expires integer,state text,reply text);
""")


def now():
    return datetime.now(zone)


def label(stamp):
    return datetime.fromtimestamp(stamp, zone).strftime("%a %d %b, %I:%M %p")


@lru_cache(maxsize=8)
def calendar_window(first, timezone):
    """Only cache the time grid. Owners and occupancy never enter this cache."""
    days, grid = [], []
    for i in range(14):
        day = first + timedelta(days=i)
        noon = datetime(day.year, day.month, day.day, 12, tzinfo=timezone)
        days.append(int(noon.timestamp()))
        if day.weekday() != 6:
            grid.extend(
                int(noon.replace(hour=h).timestamp())
                for h in (9, 10, 11, 12, 14, 15, 16, 17)
            )
    return tuple(days), tuple(grid)


def free_slots(c, uid):
    current = now()
    _, grid = calendar_window(current.date(), zone)
    minimum = current.timestamp() + 600
    taken = {
        row[0]
        for row in c.execute(
            "select start from bookings where owner=? and start>=? and start<=?",
            (uid, minimum, grid[-1]),
        )
    }
    return [v for v in grid if v >= minimum and v not in taken]


def schedule(c, uid):
    current = now()
    minimum = current.timestamp() + 600
    days, grid = calendar_window(current.date(), zone)
    bookings = [
        dict(r)
        for r in c.execute(
            "select id,start,guest,channel,revision from bookings where owner=? and start>=? order by start",
            (uid, int(current.timestamp()) - 1800),
        )
    ]
    taken = {r["start"] for r in bookings}
    slots = [v for v in grid if v >= minimum and v not in taken]
    return dict(
        slots=slots,
        bookings=bookings,
        days=days,
        zone=str(zone),
        today=current.date().isoformat(),
    )


def valid(s):
    return (
        2 <= len(s) <= 64
        and sum(ch.isalpha() for ch in s) >= 2
        and all(
            ch.isalpha() or unicodedata.category(ch).startswith("M") or ch in " .’-'"
            for ch in s
        )
    )


def book(c, uid, start, guest, channel="Desk", old=None):
    check(valid(guest), "Use a full name, up to 64 characters.")
    check(
        start >= time.time() + 600
        and start in calendar_window(now().date(), zone)[1]
        and not c.execute(
            "select 1 from bookings where owner=? and start=?", (uid, start)
        ).fetchone(),
        "That time is no longer available. Choose another.",
        409,
    )
    revision = secrets.token_hex(12)
    if old:
        rid, rev = old
        check(
            c.execute(
                "update bookings set start=?,revision=? where id=? and owner=? and revision=? and start>?",
                (start, revision, rid, uid, rev, int(time.time())),
            ).rowcount,
            "Appointment changed. Refresh and retry.",
            409,
        )
    else:
        rid = secrets.token_hex(12)
        c.execute(
            "insert into bookings values(?,?,?,?,?,?)",
            (rid, uid, start, guest, channel, revision),
        )
    return rid


def seed(c, uid):
    slots = free_slots(c, uid)
    for i, n in [(1, "Aisha Rao"), (4, "Leo Chen"), (6, "Mira Sen")]:
        book(c, uid, slots[i], n, "Sample")


app.state.seed = seed


class Input(Data):
    action: Literal["list", "book", "move", "cancel", "turn"]
    start: int = Field(0, strict=True, ge=0, le=4102444800)
    name: str = Field("", max_length=64)
    ref: str = Field("", max_length=32)
    revision: str = Field("", max_length=32)
    text: str = Field("", max_length=240)
    language: Literal["en", "hi", "te"] = "en"
    choices: list[int] = Field(default_factory=list, max_length=8)


messages = {
    "pick": (
        "What time works for you?",
        "आपको कौन सा समय ठीक लगेगा?",
        "మీకు ఏ సమయం కావాలి?",
    ),
    "name": (
        "Who should I book it for?",
        "किस नाम से बुक करूँ?",
        "ఎవరి పేరుతో బుక్ చేయాలి?",
    ),
    "check": (
        "Say yes to confirm, or restart.",
        "पुष्टि के लिए हाँ कहें या फिर से शुरू करें।",
        "నిర్ధారించడానికి అవును చెప్పండి లేదా మళ్లీ ప్రారంభించండి.",
    ),
    "done": (
        "Your appointment is confirmed.",
        "आपकी बुकिंग हो गई।",
        "మీ అపాయింట్‌మెంట్ ఖరారైంది.",
    ),
    "retry": (
        "Please choose an available time.",
        "कृपया उपलब्ध समय चुनें।",
        "దయచేసి అందుబాటులో ఉన్న సమయాన్ని ఎంచుకోండి.",
    ),
    "full": (
        "There are no openings in the next two weeks.",
        "अगले दो हफ्तों में समय उपलब्ध नहीं है।",
        "రాబోయే రెండు వారాల్లో ఖాళీలు లేవు.",
    ),
}
hours = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "एक": 1,
    "दो": 2,
    "तीन": 3,
    "चार": 4,
    "पांच": 5,
    "ఒకటి": 1,
    "రెండు": 2,
    "మూడు": 3,
    "నాలుగు": 4,
    "ఐదు": 5,
    "छह": 6,
    "सात": 7,
    "आठ": 8,
    "नौ": 9,
    "दस": 10,
    "ग्यारह": 11,
    "बारह": 12,
    "ఆరు": 6,
    "ఏడు": 7,
    "ఎనిమిది": 8,
    "తొమ్మిది": 9,
    "పది": 10,
    "పదకొండు": 11,
    "పన్నెండు": 12,
}
number_word = re.compile(r"(?<!\w)(" + "|".join(hours) + r")(?!\w)")
relative_days = {
    "today": 0,
    "आज": 0,
    "ఈ రోజు": 0,
    "tomorrow": 1,
    "कल": 1,
    "రేపు": 1,
    "day after tomorrow": 2,
}
weekdays = (
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
)
day_pattern = re.compile(
    r"(?<!\w)(?:(?:on|for) )?("
    + "|".join(sorted((*relative_days, *weekdays), key=len, reverse=True))
    + r")(?!\w)"
)
clock = re.compile(r"(?:(at) )?(\d{1,2})(:00)?(?:\s*([ap])\.?m\.?|\s*(बजे|గంటలకు))?")
first_free = re.compile(
    r"(?:the )?(?:earliest|first available|next available|soonest)(?: (?:time|appointment|slot))?"
)
guest_pattern = re.compile(
    r"\b(?:my name is|i am|i'm|for) ([^,0-9]+?)(?=,| (?:at|on|today|tomorrow|next|this|day after tomorrow)\b|$)",
    re.I,
)


def select_time(slots, x, text):
    # Strip a matched name, then insist the ENTIRE remaining phrase is supported.
    # A date, quantity, or second clock cannot be mistaken for the requested hour.
    name = x.name.strip()
    g = guest_pattern.search(text)
    if (
        g
        and valid(g[1])
        and not day_pattern.search(g[1].casefold())
        and not first_free.fullmatch(g[1].casefold())
        and not number_word.search(g[1].casefold())
        and g[1].casefold() not in ("me", "a meeting", "an appointment")
    ):
        name = g[1]
        text = text[: g.start()] + " " + text[g.end() :]
    t = " ".join(text.casefold().replace(",", " ").split())
    t = re.sub(
        r"^(?:please )?(?:(?:can i |i'd like to )?(?:book|schedule|reserve)(?: (?:me |a |an |the )*(?:meeting|appointment|slot))? )?",
        "",
        t,
    )
    t = t.removesuffix(" please").strip()
    t = number_word.sub(lambda m: str(hours[m[1]]), t)
    option = re.fullmatch(r"(?:(?:option|slot|number) )?(\d{1,2})", t)
    if option:
        choices = x.choices or slots[:8]
        i = int(option[1])
        return (choices[i - 1] if 1 <= i <= len(choices) else 0), name
    day = None
    d = day_pattern.search(t)
    if d:
        today = now().date()
        offset = (
            relative_days[d[1]]
            if d[1] in relative_days
            else (weekdays.index(d[1]) - today.weekday()) % 7
        )
        day = today + timedelta(days=offset)
        t = " ".join((t[: d.start()] + " " + t[d.end() :]).split())
    if first_free.fullmatch(t):
        return (
            next(
                (
                    v
                    for v in slots
                    if day is None or datetime.fromtimestamp(v, zone).date() == day
                ),
                0,
            ),
            name,
        )
    match = clock.fullmatch(t)
    if not match:
        return 0, name
    hour = int(match[2])
    if match[4]:
        if not 1 <= hour <= 12:
            return 0, name
        hour = hour % 12 + (12 if match[4] == "p" else 0)
    elif 1 <= hour <= 5:
        hour += 12
    # If the user referenced a displayed clock, never silently move it to another day.
    pool = slots if day or not x.choices else [v for v in x.choices if v in slots]
    for stamp in pool:
        candidate = datetime.fromtimestamp(stamp, zone)
        if (not day or candidate.date() == day) and candidate.hour == hour:
            return stamp, name
    return 0, name


name_change = re.compile(
    r"^(?:(?:actually|no)[, ]+)?(?:change (?:the |my )?name to|my name is|use the name|मेरा नाम|నా పేరు) (.+)$",
    re.I,
)
time_change = re.compile(
    r"^(?:(?:actually|no)[, ]+)?(?:make it|move it to|change (?:the )?time to|change it to|switch to|reschedule (?:it )?to) (.+)$",
    re.I,
)


def corrected_time(slots, x, phrase):
    # A clock correction without a new date refers to the pending appointment.
    # Never jump to a different day to find an open hour.
    text = phrase.removesuffix(" instead").strip()
    if day_pattern.search(text.casefold()) or first_free.fullmatch(text.casefold()):
        return select_time(slots, x, text)[0]
    target = datetime.fromtimestamp(x.start, zone).date()
    same_day = [t for t in slots if datetime.fromtimestamp(t, zone).date() == target]
    if not same_day:
        return 0
    if re.fullmatch(r"\d{1,2}", text) or text.casefold() in hours:
        text = "at " + text
    return select_time(same_day, x.model_copy(update={"choices": same_day}), text)[0]


def interpret(slots, x):
    """Never writes. Both transports require a separate explicit confirmation."""

    def say(k):
        return messages[k][["en", "hi", "te"].index(x.language)]

    s = " ".join(x.text.split()).strip(" .!?।")
    t = s.casefold()
    if not slots:
        return dict(stage="full", message=say("full"), start=0, name="")
    if t in (
        "restart",
        "reset",
        "start over",
        "no",
        "cancel",
        "नहीं",
        "లేదు",
        "फिर से",
        "మళ్ళీ",
    ):
        return dict(stage="pick", message=say("pick"), start=0, name="")
    start = x.start
    name = x.name.strip()
    if not start:
        start, name = select_time(slots, x, s)
        if not start:
            return dict(stage="pick", start=0, name="", message=say("retry"))
    elif correction := name_change.fullmatch(s):
        if x.ref:
            return dict(
                stage="check",
                name=name,
                start=start,
                message=label(start) + ". " + name + ". " + say("check"),
            )
        proposed = correction[1].strip()
        name = proposed if valid(proposed) else ""
    elif (
        (change := time_change.fullmatch(s))
        or day_pattern.search(t)
        or (
            t not in ("1", "yes")
            and clock.fullmatch(number_word.sub(lambda match: str(hours[match[1]]), t))
            and (" " in t or ":" in t or t.endswith(("am", "pm")))
        )
    ):
        start = corrected_time(slots, x, change[1] if change else t)
        if not start:
            return dict(stage="pick", start=0, name="", message=say("retry"))
    elif not name:
        name = re.sub(
            r"^(my name is|i am|i'm|book for|मेरा नाम|నా పేరు)\s+", "", s, flags=re.I
        ).strip()
        if not valid(name) or t in ("yes", "confirm", "ok", "हाँ", "అవును"):
            name = ""
    elif t in (
        "yes",
        "yes please",
        "confirm",
        "book it",
        "हाँ",
        "हां",
        "అవును",
        "1",
    ) and valid(name):
        check(start in slots, "That time is no longer available. Choose another.", 409)
        return dict(stage="ready", message=say("done"), start=start, name=name)
    check(start in slots, "That time is no longer available. Choose another.", 409)
    return dict(
        stage="check" if name else "name",
        start=start,
        name=name,
        message=label(start)
        + (". " + name + ". " + say("check") if name else ". " + say("name")),
    )


@app.post("/api")
def api(x: Input, a=Depends(user)):
    uid = a["id"]
    with db(x.action not in ("list", "turn")) as c:
        rid = ""
        if x.action == "turn":
            return interpret(free_slots(c, uid), x)
        if x.action == "book":
            rid = book(c, uid, x.start, x.name.strip())
        if x.action == "move":
            prev = c.execute(
                "select guest from bookings where id=? and owner=?", (x.ref, uid)
            ).fetchone()
            check(prev, "Appointment unavailable.", 404)
            rid = book(c, uid, x.start, prev[0], old=(x.ref, x.revision))
        if x.action == "cancel":
            check(
                c.execute(
                    "delete from bookings where id=? and owner=? and revision=?",
                    (x.ref, uid, x.revision),
                ).rowcount,
                "Booking already changed. Refresh the desk.",
                409,
            )
        return dict(**schedule(c, uid), saved=rid)


@app.websocket("/listen")
async def listen(ws: WebSocket):
    account = await run_in_threadpool(resolve, ws.cookies.get(cookie, ""))
    if (
        not account
        or not allowed_origin(ws)
        or limited(("voice", account["id"]), 30)
        or not capacity.acquire(False)
    ):
        await ws.close(code=1008)
        return
    try:
        await ws.accept()
        rec = await run_in_threadpool(KaldiRecognizer, speech, 16000)
        last = ""
        total = 0
        async with asyncio.timeout(35):
            while True:
                packet = await ws.receive_bytes()
                total += len(packet)
                if len(packet) > 64000 or len(packet) % 2 or total > 960000:
                    break
                if not packet or await run_in_threadpool(rec.AcceptWaveform, packet):
                    break
                p = json.loads(rec.PartialResult()).get("partial", "")
                if p != last:
                    await ws.send_json({"partial": p})
                    last = p
        text = json.loads(await run_in_threadpool(rec.FinalResult)).get("text", "")
        await ws.send_json({"final": text[:240]})
        await ws.close()
    except (WebSocketDisconnect, TimeoutError, KeyError, RuntimeError):
        try:
            await ws.close(code=1000)
        except RuntimeError:
            pass
    finally:
        capacity.release()


def twiml(c, uid, sid, step, text, url):
    row = c.execute(
        "select * from calls where sid=? and owner=?", (sid, uid)
    ).fetchone()
    if row and row["step"] == step:
        return row["reply"]
    check(step == (row["step"] + 1 if row else 0), "Unexpected call step.", 409)
    state = json.loads(row["state"]) if row else {}
    check(state.get("stage") != "done", "Call complete.", 409)
    slots = free_slots(c, uid)
    root_xml = ET.Element("Response")
    if not slots or step >= 10:
        msg = "No openings or turn limit reached. Please try again later."
        state = {"stage": "done"}
    else:
        if not row:
            state = {"stage": "pick", "start": 0, "name": "", "choices": slots[:3]}
            msg = "Welcome to Relay. Choose a time by number."
        else:
            try:
                state = interpret(
                    slots,
                    Input(
                        action="turn",
                        text=text[:240],
                        start=state["start"],
                        name=state["name"],
                        choices=state["choices"],
                    ),
                )
                msg = state["message"]
                if state["stage"] == "ready":
                    booking = book(c, uid, state["start"], state["name"], "Phone")
                    state = {"stage": "done", "booking": booking}
            except HTTPException:
                state = {"stage": "pick", "start": 0, "name": ""}
                msg = "That selection is no longer available."
        if state["stage"] == "pick":
            state["choices"] = slots[:3]
            msg += (
                " "
                + " ".join(f"{i+1}. {label(t)}." for i, t in enumerate(slots[:3]))
                + " "
                + str(zone).replace("/", " ")
            )
        else:
            state["choices"] = []
    if state["stage"] == "done":
        ET.SubElement(root_xml, "Say").text = msg
        ET.SubElement(root_xml, "Hangup")
    else:
        gather = ET.SubElement(
            root_xml,
            "Gather",
            input="speech dtmf",
            numDigits="1",
            timeout="6",
            speechTimeout="auto",
            actionOnEmptyResult="true",
            action=url + "?step=" + str(step + 1),
            method="POST",
            language="en-IN",
        )
        ET.SubElement(gather, "Say").text = msg
    reply = ET.tostring(root_xml, encoding="unicode")
    c.execute(
        "insert or replace into calls values(?,?,?,?,?,?)",
        (sid, uid, step, int(time.time()) + 3600, json.dumps(state), reply),
    )
    return reply


@app.post("/phone")
async def phone(request: Request, step: int = 0):
    url = os.getenv("TWILIO_URL", "")
    token = os.getenv("TWILIO_AUTH_TOKEN", "")
    check(url.startswith("https://") and token, "Phone channel disabled.", 404)
    check(
        request.headers.get("content-type", "").partition(";")[0].strip().lower()
        == "application/x-www-form-urlencoded",
        "Expected a URL-encoded provider callback.",
        415,
    )
    check(
        int(request.headers.get("content-length", 0)) <= 65536,
        "Callback too large.",
        413,
    )
    body = await request.form()
    full = url + ("?" + request.url.query if request.url.query else "")
    check(
        RequestValidator(token).validate(
            full, body, request.headers.get("X-Twilio-Signature", "")
        ),
        "Invalid signature.",
        403,
    )
    expected = os.getenv("TWILIO_ACCOUNT_SID", "")
    check(
        not expected or body.get("AccountSid") == expected, "Wrong phone account.", 403
    )
    sid = body.get("CallSid", "")
    check(re.fullmatch(r"CA[0-9a-fA-F]{32}", sid) and 0 <= step <= 10, "Invalid call.")

    def deliver():
        with db(True) as c:
            owner = c.execute(
                "select id from accounts where name=? and expires is null",
                (os.getenv("PHONE_OWNER", ""),),
            ).fetchone()
            check(owner, "Phone owner is not configured.", 503)
            c.execute("delete from calls where expires<?", (time.time(),))
            return twiml(
                c,
                owner[0],
                sid,
                step,
                body.get("SpeechResult") or body.get("Digits", ""),
                url,
            )

    return Response(await run_in_threadpool(deliver), media_type="application/xml")
