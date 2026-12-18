"""Route three prerecorded English WAVs through the browser audio input."""

import base64
import pathlib


def install_audio(page, paths):
    clips = [base64.b64encode(pathlib.Path(p).read_bytes()).decode() for p in paths]
    page.evaluate(
        """clips=>{
    const recorded=clips.slice()
    navigator.mediaDevices.getUserMedia=async()=>{
        const ctx=new AudioContext()
        const encoded=recorded.shift()
        if(!encoded)throw Error('No input left')
        const buf=await ctx.decodeAudioData(Uint8Array.from(atob(encoded),x=>x.charCodeAt(0)).buffer)
        const source=ctx.createBufferSource()
        source.buffer=buf
        const dest=ctx.createMediaStreamDestination()
        source.connect(dest)
        await ctx.resume()
        source.start(ctx.currentTime+0.25)
        source.onended=()=>setTimeout(()=>ctx.close(),2200)
        return dest.stream
    }
    }""",
        clips,
    )


def test_voice_booking(page, paths, click=None):
    install_audio(page, paths)
    if click is None:
        click = page.click
    page.wait_for_selector("#times button")
    click("#speaker")
    for pattern in [
        "Who should I book",
        "Say yes to confirm",
        "appointment is confirmed",
    ]:
        click("#mic")
        page.wait_for_function(
            "s=>document.getElementById('reply').innerText.includes(s)",
            arg=pattern,
            timeout=12000,
        )
        print(page.inner_text("#reply"), flush=True)


if __name__ == "__main__":
    import sys

    from playwright.sync_api import sync_playwright

    if len(sys.argv) != 5:
        sys.exit(
            "Use audio_check.py URL first-available.wav name.wav yes.wav against a disposable local demo."
        )
    import os

    with sync_playwright() as pw:
        b = pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH"))
        p = b.new_page()
        p.goto(sys.argv[1])
        p.wait_for_selector("#times button")
        if not p.evaluate("Boolean(account?.guest)"):
            sys.exit("Requires a guest workspace.")
        test_voice_booking(p, sys.argv[2:])
        b.close()


def secure_browser_test(url, password, paths, report):
    """Private-CA browser test. The Python HTTP checks already verify the CA."""
    import os
    import json
    import contextlib
    import io
    from playwright.sync_api import sync_playwright

    assert url == "https://localhost:8441"
    with sync_playwright() as pw:
        b = pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH"))
        p = b.new_page(
            ignore_https_errors=True,
            viewport={"width": 390, "height": 850},
            accept_downloads=True,
        )
        errors = []
        sockets = []
        p.on("pageerror", lambda e: errors.append(str(e)))
        p.on("websocket", lambda ws: sockets.append(ws.url))
        p.goto(url)
        p.fill("[name=username]", "checker")
        p.fill("[name=password]", password)
        p.click("#login button")
        p.wait_for_selector("#times button")
        p.click("#prefs")
        p.evaluate(
            """() => { navigator.mediaDevices.getUserMedia = async () => {throw new DOMException("Denied","NotAllowedError")}}"""
        )
        p.click("#testMic")
        p.wait_for_function(
            "() => document.querySelector('#micResult').innerText.includes('denied')"
        )
        install_audio(p, [paths[1]])
        p.evaluate(
            """()=>{const orig = navigator.mediaDevices.getUserMedia;
          navigator.mediaDevices.getUserMedia=async()=>{const s=await orig();window.testTrack=s.getAudioTracks()[0];return s}}"""
        )
        p.click("#testMic")
        p.wait_for_selector("#micPlayback", timeout=10000)
        assert p.evaluate("testTrack.readyState==='ended'")
        assert not sockets
        assert p.evaluate(
            "document.documentElement.scrollWidth<=innerWidth && document.querySelector('#dialog').scrollWidth<=document.querySelector('#dialog').clientWidth"
        )
        with p.expect_download() as dl:
            p.click("#micReport")
        stats = json.loads(dl.value.path().read_text())
        assert stats["frames"] == 64000 and stats["result"] == "signal", stats
        p.click("#micPlayback")
        if os.getenv("SHOTS"):
            p.screenshot(path=os.path.join(os.environ["SHOTS"], "relay-mic.png"))
        p.click("#close")
        p.click("#prefs")
        p.evaluate("""() => { navigator.mediaDevices.getUserMedia = async () => {
            const ctx=window.testContext=new AudioContext();
            const dest=ctx.createMediaStreamDestination();
            window.streamProbe = dest.stream.getAudioTracks()[0];
            return dest.stream;
        }}""")
        p.click("#testMic")
        p.wait_for_function("() => window.streamProbe?.readyState==='live'")
        p.click("#close")
        p.wait_for_function("() => streamProbe.readyState==='ended'")
        p.evaluate("testContext.close()")
        with contextlib.redirect_stdout(io.StringIO()):
            test_voice_booking(p, paths)
        assert len(sockets) == 3 and all(
            s == "wss://localhost:8441/listen" for s in sockets
        ), sockets
        assert not errors, errors
        assert p.evaluate("""async ()=> (await api('list')).bookings.length===2""")
        report["browser"] = {
            "injected_audio": "synthetic WAVs, not physical hardware",
            "mic_check": [
                "denied access",
                "signal detected",
                "64000 PCM frames",
                "local playback control",
                "tracks stopped after capture and on close",
                "no voice socket during test",
            ],
            "transport": "3 authenticated WSS streams, temporary private-CA browser context",
            "outcome": "one additional booking after spoken confirmation",
        }
        b.close()
