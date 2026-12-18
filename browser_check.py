"""Launch the app with a fresh temporary database and exercise the UI."""

import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

root = Path(__file__).parent
product = (root / "name.txt").read_text().strip()


def exercise(p):
    c = p.click

    def fill(id, v):
        p.fill("#" + id, v)

    def text(id, s):
        expect(p.locator("#" + id)).to_contain_text(s)

    p.wait_for_selector("#times button")
    c("#speaker")
    c("#keyboard")

    def turn(s):
        fill("answer", s)
        p.press("#answer", "Enter")

    # Pause a real turn response until after reset. It must not resurrect the draft.
    p.evaluate("""() => {
      const real = window.fetch;
      window.fetch = async (...args) => {
        const res=await real(...args);
        if(args[0]==='/api' && JSON.parse(args[1].body).action==='turn'){
          window.fetch=real;
          await new Promise(resolve=>{window.releaseTurn=resolve;});
        }
        return res;
      };
    }""")
    turn("earliest")

    def wait_for_state(check):
        end = time.monotonic() + 10
        while time.monotonic() < end:
            if p.evaluate(check):
                return
            p.wait_for_timeout(25)
        raise AssertionError("Timed out waiting for the turn lifecycle")

    wait_for_state("typeof window.releaseTurn==='function'")
    c("#reset")
    p.evaluate("window.releaseTurn()")
    wait_for_state("!working")
    text("reply", "When would")
    turn("earliest")
    text("reply", "Who should")
    turn("Mira Das")
    text("reply", "Mira Das")
    turn("Change the name to Meera Rao")
    text("reply", "Meera Rao")
    c("#editDraft")
    fill("draftGuest", "Meera Das")
    p.select_option("#draftTime", index=1)
    c("#reviewDraft")
    text("reply", "Meera Das")
    assert "Meera Das" not in p.inner_text("#next")
    c("#confirm")
    text("reply", "confirmed")
    c("#detail")
    with p.expect_download() as dl:
        c("#ics")
    assert "BEGIN:VEVENT" in dl.value.path().read_text()
    c("#move")
    c("#times button")
    c("#confirm")
    text("reply", "confirmed")
    c("#agenda")
    fill("search", "Meera Das")
    text("schedule", "Meera Das")
    c("#schedule button")
    c("#cancel")
    c("#erase")
    text("schedule", "No matching")
    c("#desk")
    c("#transcript")
    text("translog", "Meera Das")
    c("#wipe")
    c("#prefs")
    p.select_option("#lang", "te")
    c("#save")
    text("reply", "సమయం")
    c("#prefs")
    p.select_option("#lang", "en")
    c("#save")
    c("#forward")
    c("#back")
    c("#times button")
    turn("Sana Khan")
    text("reply", "Sana Khan")
    c("#retryTime")
    text("reply", "When would")
    c("#account")
    c("#exit")
    p.wait_for_selector("#login")
    fill_login = p.locator("input[name=username]")
    fill_login.fill("unknown")
    p.fill("input[name=password]", "invalid")
    c("#login button")
    text("issue", "Check your")
    c("#try")
    p.wait_for_selector(".avatar")


def run():
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        port = int(os.getenv("TEST_PORT", "8749"))
        url = f"http://127.0.0.1:{port}"
        proc = subprocess.Popen(
            [sys.executable, "manage.py", "demo", "--port", str(port)],
            cwd=root,
            env=dict(
                os.environ,
                DB_PATH=tmp + "/test.db",
                SECURE_COOKIE="0",
                PUBLIC_ORIGIN="",
            ),
            stdout=open(tmp + "/server.log", "w"),
            stderr=subprocess.STDOUT,
        )
        try:
            for _ in range(250):
                try:
                    urllib.request.urlopen(url + "/health", timeout=1)
                    break
                except OSError:
                    time.sleep(0.1)
            for browser in os.getenv("BROWSERS", "chromium,firefox").split(","):
                path = os.getenv("CHROMIUM_PATH") if browser == "chromium" else None
                b = getattr(pw, browser).launch(executable_path=path)
                for w in [1440, 390]:
                    page = b.new_page(
                        viewport=dict(width=w, height=960),
                        reduced_motion="reduce" if w == 390 else "no-preference",
                    )
                    errors = []
                    page.on("pageerror", lambda ex: errors.append(str(ex)))
                    page.set_default_timeout(11000)
                    page.goto(url)
                    page.wait_for_selector("#times button")
                    page.wait_for_timeout(650)
                    if os.getenv("SHOTS"):
                        page.screenshot(
                            path=os.environ["SHOTS"] + "/" + product + str(w) + ".png",
                            full_page=True,
                        )
                    if os.getenv("AXE"):
                        page.evaluate(Path(os.environ["AXE"]).read_text())
                        results = page.evaluate(
                            "async()=> (await axe.run()).violations.map(v=>[v.id,v.impact,v.nodes.map(n=>n.target.join()).slice(0,8)])"
                        )
                        print(product, browser, w, "axe", results, flush=True)
                        assert not results, results
                    for width in (
                        [320, 360, 375, 390]
                        if w == 390
                        else [768, 820, 1024, 1280, 1440]
                    ):
                        page.set_viewport_size(dict(width=width, height=960))
                        assert page.evaluate(
                            "document.documentElement.scrollWidth<=innerWidth"
                        ), width
                    exercise(page)
                    assert not errors, errors
                    print(product, browser, w, "PASS", flush=True)
                    page.close()
                b.close()
        except Exception:
            print(Path(tmp + "/server.log").read_text()[-600:])
            if "page" in locals():
                print(errors)
                print(page.locator("body").inner_text(timeout=1500)[-650:])
            raise
        finally:
            proc.terminate()
            proc.wait()


if __name__ == "__main__":
    run()
