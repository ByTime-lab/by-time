"""Optional test with the private Site build in a separate local checkout.

The only Site origin is synthetic. Every WebView request is intercepted. Node
receives the request over a local pipe and uses a temporary in-memory database.
"""
from base64 import b64decode
from contextlib import closing
import json
from pathlib import Path
from subprocess import Popen, PIPE
import sys
from tempfile import TemporaryDirectory
from threading import Lock
from time import monotonic, sleep
import traceback

from desktop_diary_native import ROOT, ORIGIN, DAY, Intercepted, Store, DesktopDiary, DesktopPaths, desktop_service


class BuiltSite(Intercepted):
    runner = None
    mutex = Lock()
    errors = []
    kinds = []

    @classmethod
    def exchange(cls,**message):
        with cls.mutex:
            cls.runner.stdin.write(json.dumps(message)+"\n")
            cls.runner.stdin.flush()
            result=json.loads(cls.runner.stdout.readline())
            if result.get("error"):
                raise AssertionError(result["error"])
            return result

    def respond(self, sender, event):
        from System import Array, Byte
        from System.IO import MemoryStream, StreamReader
        request = event.Request
        status, body, mime = 500, b"", "text/plain"
        try:
            assert str(request.Uri).startswith(ORIGIN+"/")
            payload=StreamReader(request.Content).ReadToEnd() if request.Content is not None else None
            if payload:
                self.kinds.append(json.loads(payload)["action"])
            headers={}
            for key in ("Content-Type","Origin","X-ByTime","Sec-Fetch-Site","Accept"):
                if request.Headers.Contains(key):
                    headers[key]=str(request.Headers.GetHeader(key))
            r=self.exchange(url=str(request.Uri),method=str(request.Method),headers=headers,body=payload)
            mime, body, status=r["type"],b64decode(r["data"]),r["status"]
            if status >= 400:
                self.errors.append(("unexpected response",status))
        except Exception as e:
            self.errors.append(("request failed",type(e).__name__))
        event.Response = sender.Environment.CreateWebResourceResponse(
            MemoryStream(Array[Byte](body)), status, "OK", "Content-Type: "+mime+"\r\nCache-Control: no-store")

    def post(self, kind, value, future=None):
        super().post(kind,value,future)
        if kind=="propose":
            # Only on the intercepted, synthetic origin, simulate a user's click.
            assert self.interactive and self.url==ORIGIN+"/sync/desktop"
            self.browser.CoreWebView2.ExecuteScriptAsync("""
              const buttonTimer=setInterval(()=>{
                const b=document.querySelector('button.primary');
                if(b?.textContent==='允许自动同步'){clearInterval(buttonTimer);b.click();}
              },80)
            """)


def main(tmp):
    import webview
    paths = DesktopPaths(tmp/"test.sqlite3",tmp,tmp,tmp/"ui")
    (tmp/"diary-site.txt").write_text(ORIGIN)
    store = Store(paths.database)
    passed = []
    cloud=BuiltSite.exchange
    cloud(name="log_day",args={"date":DAY,"meals":[{"slot":"午餐","items":[{"name":"米饭","grams":200}]}]})
    cloud(name="save_analysis",args={"date":DAY,"summary":"卧推逐次复盘","limits":"看不清脚部",
        "analysis":dict(kind="动作视频",name="卧推",view="侧面",duration=6,sampleSeconds=.1,
                        reps=[dict(start=1,bottom=2,rise=2.5,end=3.5)],
                        marks=[dict(at=2,label="最低点",observation="手腕停止下移")])})
    with desktop_service(paths,0,store) as url:
        window = webview.create_window("步时 · 隔离测试", url, hidden=True)
        controller = DesktopDiary(store,paths.cache,url,BuiltSite)
        window.expose(controller.auto_diary)
        window.events.before_show += lambda: controller.attach(window)

        def drive():
            def wait(fn, timeout=22):
                deadline=monotonic()+timeout
                while monotonic()<deadline:
                    state=controller.auto_diary("status",{})
                    if BuiltSite.errors:
                        raise AssertionError(BuiltSite.errors)
                    if state and fn(state):
                        return state
                    if state and state.get("status"):
                        raise AssertionError(state.get("code"))
                    sleep(.15)
                details={k:state.get(k) for k in ("code","verified","holds","count","checkMeals","invalid","legacy")}
                raise AssertionError((details,BuiltSite.starts,BuiltSite.kinds,client(".ad-proof"),client(".ad-proof[hidden]")))

            def client(selector):
                return window.evaluate_js("Boolean(document.querySelector("+json.dumps(selector)+"))")

            def history():
                return cloud(name="history",args={"end":DAY,"days":1,"details":True})["daily"][0]

            try:
                assert window.events.loaded.wait(20)
                window.evaluate_js("localStorage.setItem('bytime-mode','personal');location.replace('/?test=1#profile')")
                wait(lambda s:s["code"]=="off" and client("[data-auto-row]:not([hidden])"))
                assert not BuiltSite.starts
                window.evaluate_js("document.querySelector('[data-auto-row] button').click()")
                wait(lambda _:client("#ad-form"))
                assert window.evaluate_js("document.querySelector('#ad-form [name=origin]').value")==ORIGIN
                window.evaluate_js("document.querySelector('#ad-form [value=reviews]').click()")
                window.evaluate_js("document.querySelector('#ad-form').requestSubmit()")
                wait(lambda s:s["incoming"]==1 and s["enabled"])
                assert BuiltSite.starts==[True]
                # Hidden WebView2 suppresses visibility-based polling. Reopen as
                # a user would after completing consent in another window.
                wait(lambda s:s.get("verified"))
                window.evaluate_js("document.querySelector('.ad-dialog [data-close]').click()")
                wait(lambda _:not client(".ad-dialog[open]"))
                window.evaluate_js("document.querySelector('[data-auto-row] button').click()")
                wait(lambda s:s.get("verified") and client(".ad-dialog[open] .ad-proof:not([hidden])"))
                window.evaluate_js("document.querySelector('.ad-proof summary').click()")
                wait(lambda s:s.get("verified") and client('[data-proof="diary"][data-ok=true]'))
                details=window.evaluate_js("document.querySelector('.ad-proof').innerText")
                assert "内置窗口" in details and "手机推送" in details and "状态未知" in details
                assert "尚未验证" in details and "复制只读检查指令" in details and ORIGIN not in details
                window.evaluate_js("document.querySelector('.ad-dialog [data-close]').click()")
                with closing(store.connect()) as db, db:
                    from backend import diary_sync
                    report=diary_sync.dispatch(store,db,2,"reviews",dict(date=DAY))
                    assert report["auto"] and report["items"][0]["reps"][0]["bottom"]==2
                    assert not store.records(db,2,"workouts")
                    meals=store.records(db,2,"meals")
                    assert len(meals)==1 and meals[0]["date"]==DAY
                    store.write(db,2,"workouts","POST",None,dict(exerciseId=4,sets=3,weight=70,
                                date=DAY,reps=5,done=True,notes="这是一条本机备注"))
                wait(lambda s:s["outgoing"]==1)
                remote=history()
                assert len(remote["meals"])==len(remote["workouts"])==1
                assert remote["training"]["completedSets"]==3 and remote["training"]["volumeKg"]==1050
                assert "本机备注" not in json.dumps(remote,ensure_ascii=False)
                controller.auto_diary("mode",{"mode":"demo"})
                sleep(.6)
                cloud(name="log_day",args={"date":DAY,"workouts":[dict(name="深蹲",sets=2,kg=40,reps=5)]})
                controller.auto_diary("mode",{"mode":"personal"})
                wait(lambda s:s["incoming"]==1)
                with closing(store.connect()) as db:
                    assert len(store.records(db,2,"workouts"))==2
                    report=diary_sync.dispatch(store,db,2,"reviews",dict(date=DAY))
                    assert len(report["items"])==1 and len(report["items"][0]["linked"])==1
                assert BuiltSite.starts==[True,False]
                assert not controller.auto_diary("disable",{"confirm":True})["enabled"]
                wait(lambda _:not controller.link)
                assert BuiltSite.kinds.count("enroll")==1 and BuiltSite.kinds[-1]=="forget"
                print("OK: isolated Site tools → native Windows WebView2 → SQLite → Site history, silent reconnect and revocation.")
                passed.append(True)
            except Exception:
                traceback.print_exc()
            finally:
                window.destroy()
        webview.start(drive,gui="edgechromium",private_mode=False,storage_path=str(paths.webview_profile))
    assert passed


if __name__=="__main__":
    checkout=Path(sys.argv[1]).resolve(strict=True)
    assert (checkout/"dist/server/index.js").is_file()
    base=ROOT/".cache"/"desktop-tests"
    base.mkdir(exist_ok=True,parents=True)
    assert base.resolve()==base
    with TemporaryDirectory(dir=base,prefix="native-site-",ignore_cleanup_errors=True) as directory:
        with Popen(["node","--no-warnings",str(ROOT/"tests"/"desktop_site_worker.mjs")],cwd=checkout,
                   stdin=PIPE,stdout=PIPE,text=True,encoding="utf8") as proc:
            BuiltSite.runner=proc
            main(Path(directory))
        sleep(1)
