"""Run a disposable, loopback-only morning scenario. Never opens a configured diary."""
from argparse import ArgumentParser
from contextlib import closing
from datetime import date, datetime, timedelta
from functools import partial
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import parse_qs, unquote, urlsplit

BASE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(BASE))
from backend import daily_tasks, day_agent, meal_plans, schedule, week_agent
from backend.store import Store
from server import Handler, LocalHTTPServer, Problem


class ExampleStore(Store):
    @staticmethod
    def seed(db):
        # Use an empty demonstration profile. Never point this helper at a desktop DB.
        pass


class DemoTime(datetime):
    """Only this disposable server advances schedule time. Rest uses real elapsed time."""
    clock="09:10"

    @classmethod
    def now(cls,tz=None):
        hour,minute=map(int,cls.clock.split(":"))
        return super().now(tz).replace(hour=hour,minute=minute,second=0,microsecond=0)


def training_time(state):
    task=next((t for t in state["agenda"]["items"] if t["key"]=="training"),None)
    if (task and task["status"]=="planned" and not task.get("timeHeld")
            and state["agenda"]["total"] and task["time"]>DemoTime.clock):
        return task["time"]
    return None


def populate(store):
    uid=1
    today=date.today()
    day=today.isoformat()
    with closing(store.connect()) as db,db:
        store.write(db,uid,"profile","PUT",None,
                    dict(name="演示档案",equipment="健身房",goals=["提升力量"],energyTarget=2200,
                         proteinTarget=140,carbsTarget=260,fatTarget=67,nutritionMode="固定"))
        schedule.save(db,uid,dict(duration=90,dinner="20:30"))
        def train(eid,weight,sets,reps,rest,ago=0,**other):
            store.write(db,uid,"workouts","POST",None,dict(
                date=(today-timedelta(days=ago)).isoformat(),exerciseId=eid,
                weight=weight,sets=sets,reps=reps,rest=rest,done=bool(ago),**other))
        train(4,105,1,5,240,7,effort=8)
        train(4,95,3,5,180,7,effort=8)
        train(4,55,3,5,90,phase="warmup")
        train(4,95,6,5,240)
        train(9,40,5,10,150)
        train(30,15,4,10,150)
        for n,hours in enumerate((7,7.5,7,8),1):
            store.write(db,uid,"metrics","POST",None,dict(date=(today-timedelta(days=n)).isoformat(),
                                                        sleep=hours,fatigue=4))
        def items(*rows):
            return [dict(foodId=food,grams=grams) for food,grams in rows]
        store.write(db,uid,"meals","POST",None,dict(date=day,name="早餐",items=items((3,100),(4,250),(5,60))))
        meal_plans.set_plan(db,uid,day,"lunch",dict(status="planned",start="12:00",
                                                    items=items((1,200),(2,120),(6,100))))
        meal_plans.set_plan(db,uid,day,"dinner",dict(status="planned",start="20:30",
                                                     items=items((1,200),(15,160),(6,120))))
    return store


class LocalExample(Handler):
    def json_out(self,status,obj,extra=None):
        if status==200 and isinstance(obj,dict) and obj.get("mode")=="demo" and "agenda" in obj:
            obj={**obj,"simulation":{"clock":DemoTime.clock,"training":training_time(obj)}}
        super().json_out(status,obj,extra)

    def bytes_out(self,status,body,kind,extra=None):
        # Only this disposable server marks its HTML. Do not persist preferences
        # or skip the first-run tour for a regular desktop installation.
        if status==200 and kind.startswith("text/html"):
            body=body.replace(b'<html lang="zh-CN">',b'<html lang="zh-CN" data-disposable>',1)
            body=body.replace(b'<main id="content"',(
                '<div class="day-sandbox" data-disposable-label><b>临时演示</b>'
                '<span>样例数据 · 关闭服务即清空</span>'
                '<button class="fx-btn fx-secondary" type="button" hidden>跳到开练</button></div>'
                '<main id="content"').encode(),1)
        super().bytes_out(status,body,kind,extra)

    def jump(self):
        host=self.headers.get("Host")
        self.close_connection=True
        if (self.command!="POST" or host!=f"127.0.0.1:{self.server.server_port}"
                or self.headers.get("Origin")!="http://"+host):
            return self.json_out(403,{"error":"请从本机临时演示打开。"})
        try:
            request=self.data(limit=128)
            with closing(self.store.connect()) as db,db:
                # Compare the selected time while edits from other tabs are excluded.
                db.execute("BEGIN IMMEDIATE")
                day=date.today().isoformat()
                state=self.store.state(db,1,day)
                state["agenda"]=daily_tasks.timeline(db,1,state)
                clock=training_time(state)
                if not clock or request!={"date":day,"clock":clock}:
                    return self.json_out(409,{"error":"开练时间已变化，请刷新后重新选择。"})
                DemoTime.clock=clock
        except Problem as error:
            return self.json_out(error.status,{"error":error.message})
        return self.json_out(200,{"clock":clock})

    def demo(self):
        url=urlsplit(self.path)
        path=unquote(url.path).rstrip("/")
        profiles=parse_qs(url.query).get("mode",[])
        if (any(x!="demo" for x in profiles) or path.endswith("/diary.html") or
                path.startswith(("/api/diary","/api/model","/api/ai/","/api/training-planner/model",
                                 "/api/food-vision","/api/photo/recognize","/api/review/generate"))):
            self.close_connection=True
            self.json_out(403,{"error":"临时演示只使用样例档案，不连接外部服务。"})
            return
        if path=="/api/demo/time":
            return self.jump()
        # Guard the example even if a browser profile already has app permissions.
        if path=="/api/reminders/claim":
            self.close_connection=True
            self.json_out(200,dict(event=None))
            return
        super().run()
    do_GET=do_POST=do_PUT=do_DELETE=do_HEAD=demo


def main():
    parser=ArgumentParser(description="只在本机创建一次性步时演示，关闭服务时自动清理。")
    parser.add_argument("--port",type=int,default=0)
    parser.add_argument("--temporary-root",type=Path,help="浏览器测试的独立临时目录")
    options=parser.parse_args()
    root=BASE/".cache"/"demo"
    if options.temporary_root:
        root=options.temporary_root.resolve()
        if root.parent!=BASE/".cache"/"test-browser" or not root.name.startswith("bytime-browser-"):
            raise SystemExit("浏览器临时目录不在测试工作区。")
    root.mkdir(exist_ok=True,parents=True)
    if root.resolve()!=root:
        raise SystemExit("演示临时目录不能指向其他位置。")
    with TemporaryDirectory(dir=root,prefix="day-") as folder:
        store=populate(ExampleStore(Path(folder)/"demo.sqlite3"))
        with (LocalHTTPServer(("127.0.0.1",options.port),partial(LocalExample,store=store,cache_dir=Path(folder))) as service,
              patch.object(day_agent,"datetime",DemoTime),patch.object(daily_tasks,"datetime",DemoTime),
              patch.object(schedule,"datetime",DemoTime),patch.object(week_agent,"datetime",DemoTime)):
            print(f"临时演示 http://127.0.0.1:{service.server_port}/  模拟上午 9 点 10 分，无系统提醒。",flush=True)
            try:
                service.serve_forever()
            except KeyboardInterrupt:
                pass


if __name__=="__main__":
    main()
