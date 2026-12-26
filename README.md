# Relay · Voice receptionist

Pick a time by voice, type or calendar. Confirm an appointment, move it without losing the original slot, cancel it, or save an iCalendar file. Each operator has an independent schedule.

**Interface update 2.3** · Independent, single-host application

The voice desk now pairs a layered horizon with an audio-responsive waveform. The landscape is cached on resize. When the desk is hidden, its animation stops. You can still book entirely by typing or selecting a time. Motion follows your device’s reduced-motion setting.

## Quick start

Use Linux x86-64 or Ubuntu under WSL2, Python 3.12 with venv, and a current browser. The first install needs access to PyPI. All model weights, vocabulary files, fonts and icons used by the default workflow are bundled. No API key or JavaScript build step is required.

From the extracted project folder run `bash start.sh` and open [the local app](http://127.0.0.1:8101). The script installs pinned dependencies into .venv and starts a demo server on loopback. Later starts verify the installed versions and reuse a matching environment without fetching packages. Demo workspaces use synthetic data, expire after one hour, and are erased at sign-out. Do not use them for anything you need to keep.

For a persistent workspace, stop the demo with Ctrl+C and run the following commands in that same folder. The username is an example. Each account gets a separate private workspace.

```bash
source .venv/bin/activate
python manage.py add shishir
python manage.py run
```

Use a unique password of at least 12 characters. Regular mode disables guest access, including previously issued guest sessions. Use a persistent account for work you need to keep.

## Try it in under a minute

1. Choose **First available** by speaking or typing those words. A browser microphone requires localhost or HTTPS. The keyboard button opens text input.
2. Say your name and wait for the date and name to be read back. Confirm with **Yes**. If the name is wrong, start over. A single word such as “one” is interpreted as an option number.
3. Select the new appointment, save the calendar event, then try rescheduling. The daily times are 09, 10, 11, 12, 14, 15, 16 and 17 in the configured time zone. Appointments last 30 minutes. Sundays are closed and the minimum lead is ten minutes.
4. Use the voice settings to switch between English, Hindi and Telugu prompts, local English recognition or the device speech service, and automatic listening after spoken turns. Tapping the microphone interrupts playback. The microphone stops on page hide. Close a voice session before giving the device to anyone else.

## How a booking works

An AudioWorklet sends 16 kHz mono signed PCM to the authenticated WebSocket at /listen. Vosk returns partial and final text. The server interprets scheduling phrases, explicit times, names, confirmations and restarts. The browser state machine asks for a separate confirmation. The operator API can also book directly. A unique database constraint and an immediate write transaction protect each slot. Moving or deleting requires the current revision. Transaction conflicts return HTTP 409.

The assistant is designed for short scheduling turns. It has no general conversational model. Recognition quality varies with accents, names, ambient noise and browser support. A matching local voice may be needed for spoken replies. Local English recognition runs on the application host. Browser speech recognition and synthesis may contact third parties. The server does not persist raw audio. The desk transcript is held in browser memory. Vosk is limited to three simultaneous input streams, 30 seconds of audio per turn.

## Optional inbound phone calls

Create a persistent operator, then set PHONE_OWNER to its username, TWILIO_ACCOUNT_SID to the provider account SID, TWILIO_AUTH_TOKEN to the provider secret and TWILIO_URL to the exact public HTTPS address ending in /phone. Configure Twilio Voice to POST incoming calls to that address, without a query string. Keep proxy query strings intact. The handler verifies Twilio signatures, accepts English speech or a single keypad digit, prompts for a name, confirms the booking and caches the last response to handle duplicate deliveries. A call has a ten-turn limit. Call steps may contain names and expire in one hour. Expired records are removed on subsequent calls or scheduled cleanup. Live numbers and calls may cost money. Obtain consent and set a retention policy before using customer details. There are no outbound calls, automatic reminders or two-way calendar sync.

Set TZ_NAME before first use. The default is Asia/Kolkata. Changing zones after creating bookings changes their displayed local times.

## Corrections before confirmation

Say or type “Actually, make it three PM” to revise a pending appointment on the same day. “Change the name to Riya Sen” corrects the name. **Edit** lets you review both fields. Only a separate confirmation saves the booking. A reschedule keeps the original guest.

Try “tomorrow at ten”, “today at 3 PM”, “day after tomorrow at 10 AM” or “first available”. Option numbers refer to the offered list. For other dates, choose a day and time in the calendar. A reset discards pending replies. A booking request already sent after confirmation may still finish. Check **Schedule** before retrying.

The server caches the calendar grid by local day and time zone. It reads availability from the database for each turn and checks it again under the write lock. The browser groups slots on refresh. The waveform reuses precomputed angles and pauses outside the visible desk.

## API examples

POST /api with JSON. Start with {"action":"list"}. Times are Unix seconds. Try {"action":"turn","text":"first available","language":"en"}. A booking uses {"action":"book","name":"Mira Rao","start":SLOT}. For move and cancel, pass ref and revision from the appointment, plus start for a move.

## Voice test

Open Voice settings and select **Test microphone**. Speak for four seconds, listen to the local playback and optionally save a level report. Audio stays in the tab for this diagnostic and is cleared when settings close. A carrier call can be checked after completion with `python check_call.py` in the configured workspace.

The optional browser harness accepts three English WAV clips. Start an isolated demo and use a fresh URL with a temporary database. Run `python audio_check.py http://127.0.0.1:8101 choice.wav name.wav confirmation.wav`. Supply clips saying “first available”, “my name is Sarah Jones” and “yes”. Include a brief lead-in and silence after each phrase. The harness delivers prerecorded audio into the browser and uses the normal application transport and recognizer. It does not test a physical microphone.

For scripted requests, run `python manage.py token shishir` in the activated environment. Use the resulting secret only in the HTTP Authorization header as a Bearer token. Set Content-Type to application/json. Tokens expire after 24 hours. See [operations](OPERATIONS.md) for account recovery, backups and deployment.

## Verification

Run the following in the activated environment. The tests and benchmark start with disposable databases.

```bash
python -m unittest -v
python benchmark.py
python scale_check.py
python -m pip install playwright==1.62.0
python -m playwright install chromium firefox
python browser_check.py
python layout_check.py
```

Set AXE to a local axe.min.js path before running the browser check to include automated accessibility scans. Browser checks exercise the main flow at desktop and mobile widths, check layout overflow at nine widths between 320 and 1440 CSS pixels, and use reduced motion on mobile.

A full booking succeeded with three synthetic English clips generated locally for testing and routed through Chromium’s audio input. The separate eight-phrase synthetic run is transcribed in evidence/audio.txt. Earlier runs occasionally misheard words. These clips are smoke tests for one synthesized voice. English playback, physical microphones, browser recognition for Hindi and Telugu and a live phone network remain unverified. Tests use signed phone requests and verify idempotent confirmation.

One local run measured an authenticated text scheduling turn, excluding speech recognition. With 6 concurrent clients and 80 completed scenarios, median elapsed time was 20.46 ms and the 95th percentile was 29.14 ms. These are loopback measurements after warm-up, including HTTP. They exclude network latency outside the test machine and are not a service guarantee.

### Larger workload

**Workload** · 60 extra appointments, find next available by text

Each version ran three times on the same host with the order reversed for the middle pair. Each run timed 120 sequential scenarios after one warm-up. The median of the three run medians was **3.82 ms for 2.0** and **3.52 ms for 2.1**. One of the three release runs was slower than the baseline runs. The absolute difference is small. This includes loopback HTTP and response decoding. Startup, sample creation and browser rendering are excluded. See [the measurements](evidence/scale.json) for all runs. To repeat the comparison, run the bundled scale_check.py from each version using the same dependencies and machine.

Historical 2.1 measurements are in [evidence](evidence/). See [release verification](VERIFICATION.md) for the 2.2 scope and remaining deployment checks. See [operations](OPERATIONS.md) before handling live data.
