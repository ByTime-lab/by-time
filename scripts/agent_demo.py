"""Run a disposable, loopback-only morning scenario. Never opens a configured diary."""
from argparse import ArgumentParser
from contextlib import closing
from datetime import date, datetime, timedelta
from functools import partial
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import urlsplit

BASE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(BASE))
from backend import daily_tasks, day_agent, meal_plans, schedule
from backend.store import Store
from server import Handler, LocalHTTPServer


class ExampleStore(Store):
    @staticmethod
    def seed(db):
        # Use an empty demonstration profile. Never point this helper at a desktop DB.
        pass


class Morning(datetime):
    @classmethod
    def now(cls,tz=None):
        return super().now(tz).replace(hour=9,minute=10,second=0,microsecond=0)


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
    def demo(self):
        path=urlsplit(self.path).path
        # Guard the example even if a browser profile already has app permissions.
        if path=="/api/reminders/claim":
            self.close_connection=True
            self.json_out(200,dict(event=None))
            return
        if path.startswith(("/api/diary/","/api/model","/api/ai/","/api/training-planner/model","/api/photo/recognize")):
            self.close_connection=True
            self.json_out(403,{"error":"演示仅用于本机临时数据，不支持连接外部服务。"})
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
              patch.object(day_agent,"datetime",Morning),patch.object(daily_tasks,"datetime",Morning),
              patch.object(schedule,"datetime",Morning)):
            print(f"临时演示 http://127.0.0.1:{service.server_port}/  模拟上午 9 点 10 分，无系统提醒。",flush=True)
            try:
                service.serve_forever()
            except KeyboardInterrupt:
                pass


if __name__=="__main__":
    main()
