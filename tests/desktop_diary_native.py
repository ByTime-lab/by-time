"""Windows-only smoke test. Isolated local database and intercepted WebView2 responses."""
from contextlib import closing
from datetime import date
import json
from pathlib import Path
import sys
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import traceback

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from desktop import desktop_service, DesktopPaths
from desktop_diary import AccountWindow, DesktopDiary
from backend.store import Store

ORIGIN = "https://synthetic.example.chatgpt.site"
DAY = date.today().isoformat()
DOCUMENT = """<!doctype html><meta charset="utf-8"><title>步时 · 模拟授权</title>
<script>
const origin=location.origin, day=DAY_STRING, identity={account:'a'.repeat(64),origin,protocol:'bytime/1',autoVersion:'bytime-auto/1'};
const host=window.chrome.webview;
const send=(kind,value,id)=>host.postMessage({kind,value,id,version:identity.autoVersion});
const read=()=>JSON.parse(localStorage.getItem('sample'));
host.addEventListener('message',({data:{kind,id,value:v}})=>{
  if(kind==='propose'){
    localStorage.setItem('sample',JSON.stringify({access:{...identity,...v},version:1,data:{sleepHours:7.5}}));
    send('authorized',read().access,id);
    return;
  }
  const item=read();
  const ok=payload=>send('response',{...item.access,...payload},id);
  if(v.action==='index')return ok({versions:[{day,version:item.version}],more:false});
  if(v.action==='download')return ok({result:{...identity,...v.args,days:[{date:day,version:item.version,
    records:Object.entries(item.data).map(([id,value])=>({kind:'metric',id,value}))}]}});
  if(v.action==='upload'){
    const {batch,days:[{changes,version}]}=v.args;
    if(version!==item.version||v.args.analysis)throw Error();
    if(changes.length){
      if(changes.length!==1||changes[0].kind!=='metric'||!["weightKg","sleepHours"].includes(changes[0].id))throw Error();
      item.version++;
      item.data[changes[0].id]=changes[0].value;
    }
    const result={...identity,batch,receipts:[{date:day,batch,status:'ok',version:item.version}]};
    if(item.data.weightKg===72&&item.data.sleepHours===7.5){
      item.version++;item.data.sleepHours=8;
    }
    localStorage.setItem('sample',JSON.stringify(item));
    return ok({result});
  }
  if(v.action==='forget'){
    localStorage.removeItem('sample');
    return ok({revoked:true});
  }
});
send('ready',identity);
</script>""".replace("DAY_STRING",json.dumps(DAY))


class Intercepted(AccountWindow):
    starts = []
    expired = False

    def initialized(self, sender, args):
        from Microsoft.Web.WebView2.Core import CoreWebView2WebResourceContext
        assert self.url == ORIGIN + "/sync/desktop"
        assert args.IsSuccess
        core = sender.CoreWebView2
        core.AddWebResourceRequestedFilter("*", CoreWebView2WebResourceContext.All)
        core.WebResourceRequested += self.respond
        self.starts.append(self.interactive)
        super().initialized(sender, args)

    def respond(self, sender, event):
        from System import Array, Byte
        from System.IO import MemoryStream
        body = DOCUMENT if str(event.Request.Uri)==self.url else ""
        status=200
        if self.expired and str(event.Request.Uri)==self.url:
            status,body=401,"<!doctype html><title>请登录</title>"
            if self.interactive:
                # The real gateway returns a sign-in document with HTTP 401.
                # Simulate a successful sign-in and return to the requested URL.
                type(self).expired=False
                body+="<script>setTimeout(()=>location.reload(),350)</script>"
        event.Response = sender.Environment.CreateWebResourceResponse(
            MemoryStream(Array[Byte](body.encode())), status, "OK" if status==200 else "Unauthorized",
            "Content-Type: text/html; charset=utf-8")


def run_phase(tmp, stage):
    import webview
    from urllib.parse import urlsplit

    paths = DesktopPaths(tmp/"test.sqlite3",tmp,tmp,tmp/"ui")
    store = Store(paths.database)
    passed = []
    old_port = int((tmp/"port").read_text()) if stage=="resume" else 0
    with desktop_service(paths,old_port,store) as url:
        if stage=="enroll":
            (tmp/"port").write_text(str(urlsplit(url).port))
        window = webview.create_window("步时 · 独立测试", url, hidden=True)
        controller = DesktopDiary(store,paths.cache,url,Intercepted)
        window.expose(controller.auto_diary)
        tray=[]
        def attach():
            from System.Windows import Forms
            from desktop_tray import WindowsTray
            tray.append(WindowsTray(window.native,Forms))
            tray[0].attach()
            controller.attach(window)
        window.events.before_show += attach

        def drive():
            def call(action,**kw):
                snap=controller.auto_diary(action,kw)
                assert snap and not snap.get("error"),snap
                return snap

            def wait(fn):
                deadline=monotonic()+25
                while monotonic()<deadline:
                    state=controller.auto_diary("status",{})
                    if state is None:
                        sleep(.2)
                        continue
                    if fn(state):
                        return state
                    if state["status"]:
                        raise AssertionError(state)
                    sleep(.2)
                raise AssertionError((state,controller.personal,controller.host is not None))

            try:
                assert window.events.loaded.wait(20)
                if stage=="enroll":
                    window.evaluate_js("localStorage.setItem('bytime-mode','personal');location.reload()")
                    wait(lambda s:s["code"]=="off")
                    assert not Intercepted.starts
                    Intercepted.expired=True
                    call("enable",first=DAY,scopes=["recovery"],origin=ORIGIN,confirm=True)
                    wait(lambda s:s["incoming"]==1 and s["enabled"])
                    assert not Intercepted.expired
                    # Close the whole process after committing an unsent local edit.
                    call("editing",open=True)
                    with closing(store.connect()) as db, db:
                        assert store.records(db,2,"metrics")[0]["sleep"]==7.5
                        store.write(db,2,"metrics","POST",None,{"date":DAY,"weight":72,"sleep":7.5})
                    assert Intercepted.starts==[True]
                    passed.append(True)
                    return

                # No mode, enable or login call after the real process restart.
                wait(lambda s:s["outgoing"]==1)
                from System import Action
                controller.host.Invoke(Action(lambda:controller.host.Close()))
                assert tray[0].active and not controller.closed and controller.link.ready
                assert Intercepted.starts==[False]
                call("mode",mode="demo")
                sleep(.6)
                call("mode",mode="personal")
                wait(lambda s:s["incoming"]==1)
                with closing(store.connect()) as db:
                    assert store.records(db,2,"metrics")[0]["sleep"]==8
                assert Intercepted.starts==[False,False],Intercepted.starts
                # A logged-out response is HTML at the same URL. It must pause,
                # leave the record in SQLite and wait for an explicit re-login.
                call("mode",mode="demo")
                sleep(.6)
                Intercepted.expired=True
                call("mode",mode="personal")
                wait(lambda s:s["code"]=="login" and s["enabled"])
                assert Intercepted.starts==[False,False,False]
                assert controller.link is None
                with closing(store.connect()) as db, db:
                    store.write(db,2,"metrics","POST",None,{"date":DAY,"weight":72,"sleep":7.5})
                call("login")
                wait(lambda s:s["checked"] and s["code"]=="on" and s["outgoing"]==1)
                assert not Intercepted.expired
                assert Intercepted.starts==[False,False,False,True]
                assert not call("disable",confirm=True)["enabled"]
                wait(lambda _:not controller.link)
                passed.append(True)
            except Exception:
                traceback.print_exc()
            finally:
                if tray and tray[0].active:
                    from System import Action
                    controller.host.Invoke(Action(lambda:tray[0].quit()))
                else:
                    window.destroy()
        import faulthandler
        faulthandler.dump_traceback_later(45)
        webview.start(drive,gui="edgechromium",private_mode=False,storage_path=str(paths.webview_profile))
    faulthandler.cancel_dump_traceback_later()
    assert passed and controller.closed and not tray[0].active
    print("OK: Windows WebView2",stage,flush=True)


if __name__=="__main__":
    base=ROOT/".cache"/"desktop-tests"
    base.mkdir(exist_ok=True,parents=True)
    assert base.resolve()==base
    if len(sys.argv)==3:
        folder=(base/sys.argv[1]).resolve(strict=True)
        assert folder.parent==base and folder.name.startswith("native-diary-")
        assert sys.argv[2] in ("enroll","resume")
        run_phase(folder,sys.argv[2])
    else:
        with TemporaryDirectory(dir=base,prefix="native-diary-",ignore_cleanup_errors=True) as directory:
            for stage in ("enroll","resume"):
                subprocess.run([sys.executable,"-B",__file__,Path(directory).name,stage],check=True,timeout=95)
                sleep(1)
            print("OK: tray exit, process restart, unsent edit, inbound, hidden sync, expiry, re-login and disable.")
