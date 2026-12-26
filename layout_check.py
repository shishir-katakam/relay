"""Exercise the real demo at phone, tablet, and desktop widths without external data."""
import os,sys,socket,subprocess,tempfile,time,urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright
root=Path(__file__).parent
product=(root/'name.txt').read_text().strip()
ready={'Ledger':'.node','Sieve':'#approve','Relay':'#times button'}[product]
with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
    with socket.socket() as sc:
        sc.bind(('127.0.0.1',0))
        port=sc.getsockname()[1]
    url='http://127.0.0.1:'+str(port)
    with open(Path(tmp)/'server.log','w') as log:
        proc=subprocess.Popen([sys.executable,'manage.py','demo','--port',str(port)],cwd=root,
            env=dict(os.environ,DB_PATH=tmp+'/test.db',SECURE_COOKIE='0',PUBLIC_ORIGIN=''),stdout=log,stderr=log)
        try:
            for _ in range(250):
                try:
                    urllib.request.urlopen(url+'/health',timeout=1)
                    break
                except OSError:time.sleep(.1)
            for browser in os.getenv('BROWSERS','chromium,firefox').split(','):
                b=getattr(pw,browser).launch(executable_path=os.getenv("CHROMIUM_PATH") if browser=='chromium' else None)
                errors=[]
                page=b.new_page()
                page.on('pageerror',lambda e:errors.append(str(e)))
                page.on('request',lambda r:errors.append(r.url) if r.url.startswith('http') and not r.url.startswith(url+'/') else None)
                page.goto(url)
                page.wait_for_selector(ready)
                for width in (320,360,390,430,600,768,810,1024,1280,1440,1920):
                    page.set_viewport_size(dict(width=width,height=844))
                    page.wait_for_timeout(160)
                    issue=page.evaluate("""() => {
                      const out=[];
                      if (document.documentElement.scrollWidth > innerWidth+1) out.push('page');
                      for (const el of document.querySelectorAll('header button,main button:not(.node),nav button')) {
                        const r=el.getBoundingClientRect();
                        if (r.width && (r.x < -1 || r.right > innerWidth+1)) out.push(el.id || el.innerText);
                      }
                      return out
                    }""")
                    assert not issue,(product,browser,width,issue)
                page.emulate_media(reduced_motion='reduce')
                page.wait_for_timeout(400)
                assert not page.evaluate("document.getAnimations().some(a=>a.playState==='running')"),'animation persisted'
                assert not errors,errors
                print(product,browser,'11 widths, reduced motion and network origin PASS',flush=True)
                b.close()
        finally:
            proc.terminate()
            proc.wait(timeout=15)
