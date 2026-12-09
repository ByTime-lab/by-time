"""升级、能量日历、目标采纳和练后复盘的实际持久化流程。"""
from datetime import date,timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import sqlite3
import unittest

from backend import journal,planning
from backend.store import Store,EXERCISES,SCHEMA,DEFAULT_PROFILE,pack


class JournalTests(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/"journal.db"
        self.store=Store(self.path)
        self.db=self.store.connect()
        self.addCleanup(self.db.close)
        self.today=date.today().isoformat()
        self.yesterday=(date.today()-timedelta(days=1)).isoformat()

    def state(self,uid=2):
        return self.store.state(self.db,uid,self.today)

    def test_legacy_profile_and_records_retained_on_upgrade(self):
        path=Path(self.temp.name)/"old.db"
        db=sqlite3.connect(path);db.executescript(SCHEMA)
        db.execute("INSERT INTO users VALUES(2,'personal')")
        db.execute("INSERT INTO user_profiles VALUES(2,?)",(pack({**DEFAULT_PROFILE,"name":"已有用户","goals":["专项自选"],"energyTarget":2600}),))
        db.execute("INSERT INTO workouts(user_id,date,data) VALUES(2,?,?)",(self.yesterday,pack(dict(exerciseId=1,weight=40,sets=3,reps=5,name="杠铃深蹲",done=True)),))
        db.commit();db.close()
        for _ in range(2):
            store=Store(path);c=store.connect()
            try:
                s=store.state(c,2,self.today)
                self.assertEqual(s["profile"]["name"],"已有用户")
                self.assertEqual(s["profile"]["goals"],["专项自选"])
                self.assertEqual(s["workouts"][0]["completedSets"],3)
                self.assertEqual(s["workouts"][0]["volume"],600)
                self.assertEqual(s["targetHistory"],[dict(date=self.today,energyTarget=2600,source="升级时的目标")])
                self.assertIsNone(journal.energy_days(c,2,[],self.yesterday,1)[0]["target"])
            finally:c.close()

    def test_mode_switch_keeps_goals_and_records(self):
        before=self.state(1)
        self.store.write(self.db,1,"profile","PUT",None,{"viewMode":"goal"})
        after=self.state(1)
        self.assertEqual(after["profile"]["viewMode"],"goal")
        for key in ("meals","workouts","targetHistory","metrics"):
            self.assertEqual(before[key],after[key])
        self.assertEqual(self.state()["profile"]["viewMode"],"record")

    def test_goals_catalog_and_equipment_filter(self):
        self.assertEqual(len(planning.GOALS),7)
        ids = [exercise["id"] for exercise in EXERCISES]
        self.assertEqual(len(ids),len(set(ids)))
        self.assertTrue(set(range(1,61)).issubset(ids))
        with self.assertRaises(ValueError):
            self.store.write(self.db,2,"profile","PUT",None,{"goals":["未知目标"]})
        ex={e["id"]:e for e in EXERCISES}
        opts={}
        for goal in planning.GOALS:
            p={**self.state(1)["profile"],"goals":[goal],"trainingDays":3,"equipment":"仅徒手"}
            out=planning.suggest(p,EXERCISES,[],self.today)
            self.assertTrue(out["workouts"]);self.assertGreater(out["energyTarget"],0)
            self.assertTrue(all(ex[w["exerciseId"]]["equipment"]=="徒手" for w in out["workouts"]))
            opts[goal]={w["exerciseId"] for w in out["workouts"]}
        self.assertNotEqual(opts["提升耐力"],opts["提升力量"])
        blank=planning.suggest(self.state()["profile"],EXERCISES,[],self.today)
        self.assertIsNone(blank["energyTarget"]);self.assertFalse(blank["workouts"])

    def test_partial_sets_compared_with_prior_day_without_private_notes(self):
        base=dict(exerciseId=1,weight=50,sets=4,reps=5)
        self.store.write(self.db,2,"workouts","POST",None,{**base,"date":self.yesterday,"done":True})
        key=self.store.write(self.db,2,"workouts","POST",None,{**base,"date":self.today,"completedSets":2,"pain":"不应发送的私人备注"})["id"]
        s=self.state();r=journal.review(s)
        self.assertEqual((r["done"],r["sets"],r["volume"]),(0,2,500))
        self.assertIn("减少 500 公斤",r["comparisons"][0]["text"])
        self.assertNotIn("私人备注",r["outboundSummary"])
        self.store.write(self.db,2,"workouts","PUT",key,{"done":True})
        self.assertEqual(journal.review(self.state())["volume"],1000)
        with self.assertRaises(ValueError):
            self.store.write(self.db,2,"workouts","PUT",key,{"completedSets":5})

    def test_three_colors_missing_unknown_and_partial(self):
        days=journal.energy_days(self.db,1,self.state(1)["meals"],self.today,7)
        self.assertEqual({d["status"] for d in days},{"below","above","within","partial"})
        self.assertEqual(self.state()["energyDay"]["status"],"empty")
        m={"date":self.yesterday,"name":"一餐","items":[{"foodId":1,"grams":100}]}
        k=self.store.write(self.db,2,"meals","POST",None,m)["id"]
        self.db.execute("INSERT INTO meal_days VALUES(?,?)",(2,self.yesterday))
        d=journal.energy_days(self.db,2,self.state()["meals"],self.yesterday,1)[0]
        self.assertEqual(d["status"],"unknown")
        self.store.write(self.db,2,"meals","PUT",k,m)
        d=journal.energy_days(self.db,2,self.state()["meals"],self.yesterday,1)[0]
        self.assertEqual(d["status"],"partial")

    def test_new_target_does_not_rewrite_past(self):
        journal.write_target(self.db,2,self.yesterday,1850,"手动设置")
        self.store.write(self.db,2,"profile","PUT",None,{"energyTarget":2400})
        before,after=journal.energy_days(self.db,2,[],self.today,2)
        self.assertEqual((before["target"],after["target"]),(1850,2400))
        self.assertEqual((after["low"],after["high"]),(2160,2640))
