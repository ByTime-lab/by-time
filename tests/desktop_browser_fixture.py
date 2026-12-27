"""Pipe-driven, disposable desktop for the optional real-browser round trip."""
from contextlib import closing
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from concurrent.futures import Future
from time import sleep, monotonic
import json
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from desktop import desktop_service, DesktopPaths
from desktop_browser import BrowserRelay
from desktop_diary import DesktopDiary
from backend.store import Store

ORIGIN="https://synthetic.example.chatgpt.site"
DAY=date.today().isoformat()


def run(tmp):
    paths=DesktopPaths(tmp/"only-test.sqlite3",tmp,tmp,tmp/"ui")
    store=Store(paths.database)
    with closing(store.connect()) as db, db:
        store.write(db,2,"profile","PUT",None,dict(nutritionMode="固定",energyTarget=2150,
                    proteinTarget=110,carbsTarget=260,fatTarget=70))
    relay=BrowserRelay()
    def start():
        client=DesktopDiary(store,tmp,url,relay=relay)
        client.attach(window)
        client.command("mode",dict(mode="personal"))
        client.tick()
        return client

    def act(name):
        nonlocal pc
        if name.startswith("{"):
            payload=json.loads(name)
            command=payload["action"]
            assert command in ("mode","status","open","policy","editing","sync")
            return pc.command(command,payload["data"])
        if name=="start":
            return pc.command("enable",dict(origin=ORIGIN,target="copy",confirm=True,
                scopes=["training","meals","reviews"],first=DAY))["loginUrl"]
        if name=="tick":
            pc.tick()
            return pc.snapshot(True)
        if name=="restart":
            pc.close()
            pc=start()
            return True
        if name=="reconnect":
            return pc.command("login",dict(target="copy"))["loginUrl"]
        if name=="disable":
            return pc.command("disable",dict(confirm=True))
        if name=="write":
            with closing(store.connect()) as db,db:
                return store.write(db,2,"workouts","POST",None,dict(date=DAY,exerciseId=4,weight=70,
                                    sets=2,reps=5,done=True,notes="不要上传这条备注"))["id"]
        if name=="inspect":
            with closing(store.connect()) as db:
                return dict(meals=len(store.records(db,2,"meals")),training=len(store.records(db,2,"workouts")),
                            reviews=db.execute("SELECT COUNT(*) FROM diary_reviews WHERE user_id=2").fetchone()[0])
        raise ValueError("unknown fixture operation")

    def drive():
        nonlocal pc
        try:
            assert window.events.loaded.wait(25)
            deadline=monotonic()+20
            while not pc.personal and monotonic()<deadline:
                sleep(.1)
            assert pc.personal
            print(json.dumps(dict(local=url,day=DAY)),flush=True)
            for line in sys.stdin:
                name=line.strip()
                result=Future()
                def action():
                    try:
                        result.set_result(act(name))
                    except Exception as error:
                        result.set_exception(error)
                pc.dispatch(action)
                print(json.dumps(result.result(timeout=8)),flush=True)
        finally:
            window.destroy()

    import webview
    with desktop_service(paths,0,store,relay) as url:
        window=webview.create_window("步时 · 浏览器连接测试",url,hidden=True)
        pc=DesktopDiary(store,tmp,url,relay=relay)
        def attach():
            pc.attach(window)
            pc.command("mode",dict(mode="personal"))
        window.events.before_show+=attach
        webview.start(drive,gui="edgechromium",private_mode=False,storage_path=str(paths.webview_profile))
        assert pc.closed


if __name__=="__main__":
    base=ROOT/".cache"/"desktop-tests"
    base.mkdir(exist_ok=True,parents=True)
    assert base.resolve()==base
    folder=TemporaryDirectory(dir=base,prefix="diary-browser-")
    try:
        run(Path(folder.name))
    finally:
        # Windows can keep the WebView cache open briefly after FormClosed.
        for retry in range(20):
            try:
                folder.cleanup()
                break
            except OSError as error:
                # Edge may also create a final session file (directory not empty).
                if retry==19 or getattr(error,'winerror',None) not in (5,32,145):
                    raise
                sleep(.25)
