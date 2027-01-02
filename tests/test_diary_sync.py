"""Local diary contract. Every test uses a fresh temporary profile, never the installed diary."""
from contextlib import closing
from datetime import date, timedelta
from functools import partial
from http.client import HTTPConnection
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest

from backend import canteen, diary_sync, next_meal, meal_plans, diary_targets, next_training, performance
from backend.store import Store
from server import Handler, LocalHTTPServer


TODAY = date.today().isoformat()
YESTERDAY = (date.today()-timedelta(days=1)).isoformat()
INFO = {"origin": "https://synthetic.example.chatgpt.site", "protocol": diary_sync.PROTOCOL, "account": "1"*64}
CONFIG = {"first": TODAY, "last": TODAY, "scopes": ["training", "meals", "recovery"], "analysis": False}


def row(kind, key, value):
    return {"kind": kind, "id": key, "value": value}


class Sync(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(TemporaryDirectory()))
        self.store = Store(self.tmp/"isolated.sqlite3")
        self.db = self.enterContext(closing(self.store.connect()))

    def call(self, action, data=None, user=2):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            return diary_sync.dispatch(self.store, self.db, user, action, data or {})

    def write(self, kind, data, record=None):
        with self.db:
            return self.store.write(self.db, 2, kind, "PUT" if record else "POST", record,
                                    {"date": TODAY, **data})["id"]

    def bind(self):
        self.call("authorize", dict(INFO, confirm=True))

    def preview(self, *rows, version=0, cfg=CONFIG, **extra):
        day = dict(date=TODAY, version=version, records=list(rows), **extra)
        self.data = dict(cfg, bundle={**INFO, **cfg, "days": [day]})
        self.view = self.call("preview", self.data)
        return self.view["changes"]

    def send(self, **options):
        self.packet = self.call("confirm", {**self.data, "token": self.view["token"], "confirm": True, **options})
        return self.packet["days"][0]["changes"]

    def ack(self, status="ok", version=None):
        batch = self.packet["batch"]
        day = self.packet["days"][0]
        if version is None:
            version = day["version"]+int(bool(day["changes"]))
        receipt = {"date": TODAY, "version": version, "batch": batch, "status": status}
        return self.call("receipt", {**INFO, "batch": batch, "receipts": [receipt]})

    def test_review_receipts_link_by_id_no_double_entry_or_stale_copy(self):
        self.bind()
        cfg = dict(CONFIG, scopes=["training","reviews"])
        bench = dict(name="平板卧推", sets=1, completedSets=1, reps=5, kg=50, phase="正式", measure="reps")
        item = dict(id="alpha", state="待确认", recordIds=[], kind="训练内容", status="已训练",
                    moves=[dict(name="卧推", sets=1, reps=5, kg=50, rpe=7.5)], summary="逐组", limits="自报")
        read = lambda: self.call("reviews", {"date": TODAY})["items"]
        self.preview(version=1, cfg=cfg, reviews=[item])
        self.assertEqual(self.view["reviewDays"], [TODAY])
        self.assertEqual(self.send(), [])
        self.assertNotIn("alpha", json.dumps(self.packet))
        self.assertEqual(read(), [])
        self.ack("stale")
        self.assertEqual(read(), [])
        self.preview(version=1, cfg=cfg, reviews=[item])
        self.send()
        self.assertEqual(self.call("retry", dict(batch=self.packet["batch"], confirm=True)), self.packet)
        self.ack()
        self.assertEqual(len(read()), 1)
        self.assertEqual(self.store.records(self.db, 2, "workouts"), [])
        item.update(state="已记入", recordIds=["right"])
        rows = [row("work", rid, bench) for rid in ("left","right")]
        self.preview(*rows, version=2, cfg=cfg, reviews=[item])
        self.assertFalse(self.send())
        self.ack()
        self.ack()
        records = self.store.records(self.db, 2, "workouts")
        self.assertEqual(len(records), 2)
        self.assertEqual(read()[0]["via"], "编号")
        self.assertEqual(read()[0]["linked"], [records[1]["id"]])
        self.preview(*rows, version=3, cfg=cfg, reviews=[])
        self.send()
        self.ack()
        self.assertEqual(read(), [])
        self.assertEqual(len(self.store.records(self.db, 2, "workouts")), 2)

    def test_review_meal_collision_holds_before_consent_then_preserves_both_ids(self):
        self.bind()
        cfg = dict(CONFIG, scopes=["meals", "reviews"])
        local_id = self.write("meals", dict(name="午餐", items=[dict(foodId=1, grams=140)]))
        self.write("meals", dict(name="晚餐", items=[dict(foodId=3, grams=70)]))
        meal = row("meal", "photo", dict(slot="午餐", dishes=[
            dict(name="米饭", items=[dict(foodId=1, grams=160)], amountSource="photo")]))
        review = dict(id="r", kind="餐食照片", state="已记入", recordIds=["photo"], slot="午餐",
                      summary="米饭", basis=["碗"], limits="目测", items=[dict(foodId=1, name="米饭", grams=160)])
        hidden = [dict(kind="meal", id="photo"), dict(kind="complete", id="all")]
        self.preview(version=1, cfg=cfg, reviews=[review], hidden=hidden)
        self.assertEqual(self.view["heldMeals"], [TODAY])
        [dinner] = self.send()
        self.assertEqual(dinner["value"]["slot"], "晚餐")
        self.ack()
        cfg["analysis"] = True
        [issue] = self.preview(meal, dinner, version=2, cfg=cfg, reviews=[review])
        self.assertEqual((issue["kind"], issue["action"]), ("meal", "overlap"))
        with self.assertRaises(ValueError):
            self.send(confirmAnalysis=True)
        self.assertFalse(self.send(confirmAnalysis=True, choices={issue["key"]: "cloud"}))
        self.ack()
        self.assertFalse(self.preview(meal, dinner, version=2, cfg=cfg, reviews=[review]))
        self.assertEqual(len(self.store.records(self.db,2,"meals")), 2)
        [link] = self.call("reviews", dict(date=TODAY))["items"]
        self.assertEqual(link["linked"], [local_id])
        self.assertEqual(link["via"], "编号")

    def test_local_photo_guard_works_without_review_scope(self):
        self.bind()
        self.write("meals", dict(name="晚餐", dishes=[dict(name="鸡蛋", amountSource="photo",
                   items=[dict(foodId=3, grams=70)])]))
        other = row("meal","egg",dict(slot="晚餐",dishes=[dict(name="煎蛋",items=[dict(foodId=3,grams=80)])]))
        self.assertEqual(self.preview(other, version=1), [])
        self.assertEqual(self.view["heldMeals"], [TODAY])
        cfg=dict(CONFIG,analysis=True)
        [issue]=self.preview(other, version=1,cfg=cfg)
        [op]=self.send(confirmAnalysis=True,choices={issue["key"]:"local"})
        self.assertEqual((op["id"],op["value"]["slot"]),("egg","晚餐"))
        self.ack()
        self.assertFalse(self.preview(op,version=2,cfg=cfg))
        self.assertEqual(len(self.store.records(self.db,2,"meals")),1)

    def test_review_matches_exercise_session_but_does_not_guess_between_sessions(self):
        self.bind()
        cfg = dict(CONFIG, scopes=["reviews"])
        bench = dict(exerciseId=4, sets=1, reps=5, weight=50, done=True)
        ids = [self.write("workouts", bench) for _ in range(3)]
        self.write("workouts",dict(bench,done=False))
        with self.db:
            sess = self.db.execute("INSERT INTO workout_set_sessions(user_id) VALUES (2)").lastrowid
            for index, rid in enumerate(ids,1):
                self.db.execute("INSERT INTO workout_set_members VALUES (?,?,?,?)",(rid,sess,index,"work"))
        review = dict(id="bench", state="仅分析", recordIds=[], status="待核实", kind="训练内容",
                      summary="训练组", limits="自报", moves=[dict(name="卧推",sets=3,reps=5)])
        self.preview(version=1,cfg=cfg,reviews=[review])
        self.send()
        self.ack()
        read = lambda: self.call("reviews", {"date": TODAY})["items"][0]
        self.assertCountEqual(read()["linked"],ids)
        self.write("workouts", bench)
        self.assertEqual(read()["linked"],[])

    def test_review_parse_and_local_video_privacy(self):
        cfg = dict(CONFIG, scopes=["reviews"])
        clip = dict(name="平板卧推", duration=12, view="侧面", sampleSeconds=.08, marks=[],
                    reps=[dict(start=1, bottom=2, rise=2.1, end=3)])
        command = dict(date=TODAY,id="l1",clip=clip)
        self.call("review-video", command)
        self.assertEqual(len(self.call("review-video", command)["items"]), 1)
        for bad in [dict(clip, path="a.mp4"), dict(clip, reps=[dict(start=4,bottom=1,end=6)]),
                    dict(clip, reps=[dict(start=1,bottom=2,end=14)])]:
            with self.assertRaises(ValueError):
                self.call("review-video", dict(command,clip=bad))
        self.bind()
        photo = dict(id="p", state="待确认", kind="餐食照片", recordIds=[], slot="午餐",
                     basis=["按碗"], summary="米饭", limits="目测", items=[dict(foodId=2, name="米饭", grams=100)])
        for bad in [[photo, photo], [dict(photo,raw="x")], [dict(photo, basis=["data:image/png;base64,AA"])],
                    [dict(photo, recordIds=["p"])], [dict(photo, items=[dict(foodId=1,name="米饭",grams=-1)])]]:
            with self.assertRaises(ValueError):
                self.preview(version=1, cfg=cfg, reviews=bad)
        with self.assertRaises(ValueError):
            self.preview(version=1, reviews=[photo])
        with self.assertRaises(ValueError):
            self.preview(version=1, cfg=cfg)
        self.preview(version=1,cfg=cfg,reviews=[photo])
        self.send()
        self.ack()
        self.assertEqual(len(self.call("reviews",{"date":TODAY})["items"]),2)
        self.assertFalse(self.store.records(self.db,2,"meals"))
        self.call("revoke",{"confirm":True})
        self.assertEqual([v["source"] for v in self.call("reviews",{"date":TODAY})["items"]],["local"])
        w = dict(exerciseId=4,sets=1,reps=3,weight=70,done=True)
        first = self.write("workouts", w)
        second = self.write("workouts", w)
        self.assertFalse(self.call("reviews",dict(date=TODAY))["items"][0]["linked"])
        pair = dict(date=TODAY,source="local",id="l1",rowId=second,
                    revision=self.call("reviews", {"date": TODAY})["revision"])
        linked = self.call("review-link",pair)["items"][0]
        self.assertEqual(linked["linked"], [second])
        self.assertEqual(linked["via"], "手动")
        with self.assertRaises(ValueError):
            self.call("review-link", dict(pair, date=YESTERDAY))
        with self.assertRaises(ValueError):
            self.call("review-link", dict(pair, rowId=1000))
        with self.db:
            self.db.execute("DELETE FROM workouts WHERE id=? AND user_id=2",(second,))
        self.write("workouts",w)
        self.assertFalse(self.call("reviews",dict(date=TODAY))["items"][0]["linked"])
        self.assertFalse(self.call("review-delete",dict(date=TODAY,id="l1",source="local",
            revision=self.call("reviews", {"date": TODAY})["revision"]))["items"])
        self.assertEqual(len(self.store.records(self.db,2,"workouts")),2)

    def test_personal_and_origin_binding_revoke(self):
        self.assertIsNone(self.call("status")["connection"])
        for key, args in (("query", CONFIG), ("authorize", INFO),
                          ("authorize", dict(INFO, confirm=True, origin="http://localhost:3000")),
                          ("authorize", dict(INFO, confirm=True, origin=INFO["origin"]+".example.com")),
                          ("authorize", dict(INFO, confirm=True, origin=INFO["origin"]+"/path"))):
            with self.assertRaises(ValueError):
                self.call(key, args)
        with self.assertRaises(ValueError):
            self.call("authorize", dict(INFO, confirm=True), 1)
        self.bind()
        with self.assertRaises(ValueError):
            self.call("authorize", dict(INFO, account="2"*64, confirm=True))
        self.write("metrics", {"sleep": 7})
        self.preview()
        self.send()
        self.assertTrue(self.call("status")["pending"])
        self.call("revoke", {"confirm": True})
        self.assertFalse(self.call("status")["pending"])
        self.assertIsNone(self.call("status")["connection"])
        self.assertEqual(self.store.records(self.db, 2, "metrics")[0]["sleep"], 7)
        with self.assertRaises(ValueError):
            self.ack()

    def test_server_loopback_same_origin_header_and_no_cache(self):
        class Quiet(Handler):
            def log_message(self, *args):
                pass
        server = self.enterContext(LocalHTTPServer(("127.0.0.1", 0), partial(Quiet, store=self.store, cache_dir=self.tmp)))
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": .03}, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.shutdown)
        (self.tmp/"diary-site.txt").write_text(INFO["origin"], encoding="utf-8")
        origin = f"http://127.0.0.1:{server.server_port}"

        def request(status, changes=None, method="POST", mode="personal"):
            with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=4)) as c:
                headers = {"Origin": origin, "X-ByTime": "diary", "Content-Type": "application/json", **(changes or {})}
                c.request(method, "/api/diary/status?mode="+mode, b"{}", headers)
                r = c.getresponse()
                obj = json.loads(r.read())
                self.assertEqual(r.status, status, obj)
                self.assertIn("no-store", r.getheader("Cache-Control"))
                self.assertIsNone(r.getheader("Access-Control-Allow-Origin"))
                return obj

        from urllib.parse import quote
        marker="测试隐私查询字段"
        for path in ("energy?days=", "body-heatmap?days=", "body-heatmap?exercise="):
            with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=4)) as c:
                c.request("GET","/api/"+path+quote(marker))
                res=c.getresponse()
                self.assertEqual(res.status,400)
                self.assertNotIn(marker,json.loads(res.read())["error"])
        self.assertEqual(request(200)["suggestedOrigin"], INFO["origin"])
        request(403, mode="demo")
        request(403, method="GET")
        for change in ({"Origin": INFO["origin"]}, {"Origin": ""}, {"X-ByTime": ""},
                       {"Content-Type": "text/plain"}, {"Sec-Fetch-Site": "cross-site"},
                       {"X-Forwarded-For": "192.0.2.25"}):
            request(403, change)

    def test_invalid_or_truncated_input_does_not_create_tombstones(self):
        self.bind()
        for cfg in (dict(CONFIG, first=(date.today()-timedelta(days=31)).isoformat()),
                    dict(CONFIG, scopes=["meals", "meals"]), dict(CONFIG, scopes=["photos"]),
                    dict(CONFIG, scopes=[]), dict(CONFIG, analysis=1)):
            with self.assertRaises(ValueError):
                self.call("query", cfg)
        self.write("metrics", {"weight": 72})
        self.preview()
        self.send()
        self.ack()
        invalid = [{"days": []}, {"account": "b"*64}, {"last": YESTERDAY}, {"unchanged": {TODAY: 99}}]
        for override in invalid:
            with self.assertRaises(ValueError):
                self.call("preview", dict(self.data, bundle={**self.data["bundle"], **override}))
        for bad in (row("metric", "weightKg", 500), row("metric", "sleepHours", True),
                    row("metric", "note", "任意文字"), row("work", "x", {"file": "original"}),
                    row("meal", "x", {"slot": "午餐", "dishes": [{"name": "https://example.com"}]}),
                    row("slot", "training", {"clock": "19:00"})):
            with self.assertRaises(ValueError):
                self.preview(bad)
        self.assertEqual(self.store.records(self.db, 2, "metrics")[0]["weight"], 72)

    def test_pending_survives_restart_no_stale_overwrite(self):
        self.bind()
        self.write("metrics", {"weight": 72})
        value = row("metric", "sleepHours", 7)
        self.preview(value, version=4)
        self.assertEqual(self.send(), [row("metric", "weightKg", 72)])
        self.assertIsNone(self.store.records(self.db, 2, "metrics")[0]["sleep"])
        self.db.close()
        self.store = Store(self.tmp/"isolated.sqlite3")
        self.db = self.enterContext(closing(self.store.connect()))
        self.assertEqual(self.call("retry", {"batch": self.packet["batch"], "confirm": True}), self.packet)
        with self.assertRaises(ValueError):
            self.call("retry", {"batch": self.packet["batch"]})
        self.write("metrics", {"weight": 74, "sleep": 8})
        with self.assertRaisesRegex(ValueError, "待发送的记录已经变化"):
            self.call("retry", {"batch": self.packet["batch"], "confirm": True})
        self.assertEqual(self.ack()["stale"], [TODAY])
        self.assertEqual(self.store.records(self.db, 2, "metrics")[0]["sleep"], 8)
        self.assertFalse(self.call("status")["pending"])
        self.assertEqual(self.ack()["already"], [TODAY])

    def test_concurrent_changes_require_new_preview_and_conflict_resolution(self):
        self.bind()
        self.preview(row("metric", "sleepHours", 7), version=1)
        self.assertFalse(self.store.records(self.db, 2, "metrics"))
        self.write("metrics", {"sleep": 6})
        with self.assertRaisesRegex(ValueError, "预览"):
            self.send()
        change = self.preview(row("metric", "sleepHours", 7), version=1)[0]
        self.assertEqual(change["action"], "conflict")
        with self.assertRaises(ValueError):
            self.send()
        self.assertFalse(self.send(choices={change["key"]: "cloud"}))
        self.ack()
        self.assertEqual(self.store.records(self.db, 2, "metrics")[0]["sleep"], 7)
        self.assertEqual(self.call("query", CONFIG)["known"], {TODAY: 1})
        self.assertEqual(self.preview(row("metric", "sleepHours", 7), version=1), [])
        removal = self.preview(version=2)[0]
        self.assertEqual(removal["action"], "delete")
        self.send(choices={removal["key"]: "cloud"})
        self.ack()
        self.assertFalse(self.store.records(self.db, 2, "metrics"))

    def test_protected_analysis_and_local_only_data(self):
        self.bind()
        timing = {"source": "video", "segments": [{"descent": 1.4, "hold": .1, "ascent": .7}]}
        self.write("workouts", dict(exerciseId=1, sets=1, reps=1, completedSets=1, weight=40,
                                    notes="本机笔记", pain="本机感受", videoTiming=timing))
        self.write("meals", dict(name="晚餐", dishes=[
            {"name": "煎蛋", "amountSource": "photo", "portionGrams": 75,
             "ingredients": [{"name": "鸡蛋", "foodId": 3, "ratio": 100}]}]))
        self.write("metrics", {"sleep": 7.5})
        self.assertEqual([r["kind"] for r in self.preview()], ["metric"])
        self.assertGreaterEqual(self.view["excluded"], 2)
        self.preview(cfg=dict(CONFIG, analysis=True))
        with self.assertRaises(ValueError):
            self.send()
        ops = self.send(confirmAnalysis=True)
        self.assertEqual(next(x for x in ops if x["kind"]=="work")["value"]["timing"], timing)
        wire = json.dumps(self.packet, ensure_ascii=False)
        for excluded in ("本机笔记", "本机感受", "fitness_photos", "filePath", "base64", "apiKey"):
            self.assertNotIn(excluded, wire)
        self.ack()
        self.assertEqual(self.preview(row("metric", "sleepHours", 7.5), version=1), [])

    def test_unmatched_meal_label_is_editable_and_incomplete_macros_stay_unknown(self):
        self.bind()
        meal = {"slot": "午餐", "dishes": [{"name": "三明治", "items": []}],
                "nutrients": {"kcal": 350}, "source": "标签"}
        self.preview(row("meal", "a", meal), version=1)
        self.send()
        self.ack()
        state = self.store.state(self.db, 2, TODAY)
        self.assertEqual(state["summary"]["kcal"], 350)
        self.assertTrue(state["summary"]["nutritionIncomplete"])
        self.assertEqual(state["summary"]["missingMacros"],["protein","carbs","fat"])
        suggestion=next_meal.recommend(self.db, 2, TODAY, state["meals"])
        self.assertEqual(suggestion["status"], "intake_missing")
        self.assertIsNone(suggestion["remaining"]["protein"])
        self.assertIsNone(suggestion["intake"]["amountSources"]["label"]["fat"])
        data = dict(name="午餐", dishes=meal["dishes"], labelSource="标签",
                    labelValues={"kcal": 370, "protein": 14, "carbs": 45, "fat": 15})
        self.write("meals", data, state["meals"][0]["id"])
        self.assertTrue(self.store.state(self.db, 2, TODAY)["meals"][0]["totalsKnown"])
        self.assertEqual(self.preview(row("meal", "a", meal), version=1)[0]["action"], "push")
        with self.assertRaises(ValueError):
            self.write("meals", dict(data, dishes=[{"name": "饭", "items": [{"foodId": 1, "grams": 50}]}]))
        with self.assertRaises(ValueError):
            self.write("meals", dict(data, labelValues={"kcal": 100, "unrelated": "拒绝附带字段"}))

    def test_identical_rows_preserve_multiplicity_and_hidden_history(self):
        self.bind()
        for _ in range(3):
            self.write("workouts", dict(exerciseId=4, sets=1, reps=5, weight=50, done=True))
        worked = dict(name="平板卧推", sets=1, completedSets=1, reps=5, kg=50, phase="正式", measure="reps")
        rows = [row("work", key, worked) for key in ("first", "second")]
        self.assertEqual(len(self.preview(*rows, version=1)), 1)
        new = self.send()
        self.assertEqual(len(new), 1)
        self.ack()
        self.assertEqual(self.preview(*rows, *new, version=2), [])
        self.assertEqual(self.preview(*new, version=3, hidden=[
            {"kind": "work", "id": "first"}, {"kind": "work", "id": "second"}]), [])
        self.assertEqual(len(self.store.records(self.db, 2, "workouts")), 3)

    def test_redate_keeps_the_moved_row_and_revocation_rotates_its_identity(self):
        self.bind()
        meal=dict(name="午餐",dishes=[{"name":"米饭","items":[{"foodId":1,"grams":130}]}])
        rid=self.write("meals",meal)
        self.preview()
        [sent]=self.send()
        self.ack()
        self.write("meals",dict(meal,date=YESTERDAY),rid)
        [removal]=self.preview(sent,version=1)
        self.assertEqual(removal["action"],"delete")
        [delete]=self.send(choices={removal["key"]:"local"})
        self.assertIsNone(delete["value"])
        self.ack()
        [moved]=self.store.records(self.db,2,"meals")
        self.assertEqual((rid,moved["date"]),(moved["id"],YESTERDAY))
        from backend.diary_records import local_key
        before=local_key(self.db,2,"meal",rid)
        self.assertNotEqual(before,sent["id"])
        self.db.commit()
        self.call("revoke",{"confirm":True})
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM diary_identity").fetchone()[0],0)
        self.assertNotEqual(before,local_key(self.db,2,"meal",rid))

    def test_remote_id_is_scoped_to_its_day(self):
        self.bind()
        cfg=dict(CONFIG,first=YESTERDAY,scopes=["meals"])
        record=row("meal","same",{"slot":"午餐","dishes":[{"name":"豆腐","items":[]}]})
        self.data=dict(cfg,bundle={**INFO,**cfg,"days":[dict(date=d,version=1,records=[record])
                                                for d in (YESTERDAY,TODAY)]})
        self.view=self.call("preview",self.data)
        self.assertEqual(len(self.view["changes"]),2)
        self.send()
        batch=self.packet["batch"]
        receipts=[dict(date=d,batch=batch,version=1,status="ok") for d in (YESTERDAY,TODAY)]
        self.call("receipt",{**INFO,"batch":batch,"receipts":receipts})
        self.assertEqual(len(self.store.records(self.db,2,"meals")),2)
        self.assertFalse(self.call("preview",self.data)["changes"])

    def test_aggregate_and_single_rows_need_one_explicit_decision(self):
        self.bind()
        for _ in range(3):
            self.write("workouts", dict(exerciseId=4, sets=1, reps=5, weight=50, done=True))
        grouped = row("work", "aggregate", dict(name="平板卧推", sets=3, completedSets=3,
                        reps=5, kg=50, phase="正式", measure="reps"))
        [change] = self.preview(grouped, version=1)
        self.assertEqual(change["action"], "overlap")
        self.assertEqual(len(change["local"]), 3)
        with self.assertRaises(ValueError):
            self.send()
        self.assertEqual(self.send(choices={change["key"]: "cloud"}), [])
        self.ack()
        self.assertEqual(self.preview(grouped, version=1), [])
        actual = self.store.records(self.db, 2, "workouts")
        self.assertEqual([x["completedSets"] for x in actual], [3])

    def test_basic_fields_are_separate_and_automatic_targets_are_not_history(self):
        self.bind()
        cfg = dict(CONFIG, scopes=["personal", "goals"])
        with self.db:
            self.store.write(self.db,2,"profile","PUT",None,{"name":"本机称呼","height":172,"sex":"女",
                "age":30,"goals":["增肌"],"trainingDays":3,"nutritionMode":"自动"})
        self.assertEqual(self.preview(), [])
        self.assertEqual({v["id"] for v in self.preview(cfg=cfg) if v["kind"]=="bio"},{"heightCm","sex","age"})
        self.assertNotIn("本机称呼",json.dumps(self.view,ensure_ascii=False))
        self.assertEqual(self.store.state(self.db,2,TODAY)["dailyTargets"]["kcal"],None)
        self.write("metrics",dict(weight=68))
        s=self.store.state(self.db,2,TODAY)
        self.assertEqual(s["dailyTargets"],next_meal.recommend(self.db,2,TODAY,[])["targets"])
        self.assertTrue(s["dailyTargets"]["kcal"])
        self.assertIsNone(s["energyDay"]["target"])
        with self.assertRaises(ValueError):
            self.preview(row("metric","age",28),version=1)
        with self.assertRaises(ValueError):
            self.preview(row("bio","age",17),version=1,cfg=cfg)
        with self.assertRaises(ValueError):
            self.call("preview",{**cfg,"bundle":{**INFO,**cfg,"days":[dict(date=TODAY,version=1,
                records=[row("bio","name","不应发送")])]}})
        with self.db:
            diary_targets.set_mode(self.db,2,TODAY,"固定")
        self.assertEqual(self.store.state(self.db,2,TODAY)["energyDay"]["target"],2000)

    def test_canteen_price_weights_match_shared_contract(self):
        price={"yuanPerUnit":2.5,"unitGrams":100,"riceGramsPerBowl":160}
        plate={"dishes":[{"yuan":6.25,"parts":[{"name":"豆腐","percent":60},{"name":"青菜","percent":40}]}],
               "riceBowls":.5}
        value=canteen.weigh(plate,price)
        self.assertEqual([i["grams"] for i in value["items"]],[150,100,80])
        self.assertEqual(value["totalGrams"],330)
        self.assertIsNone(canteen.weigh({"dishes":[{"yuan":3}]},price)["items"])
        self.assertEqual(canteen.weigh({"dishes":[{"yuan":.01}]},{"yuanPerUnit":8,"unitGrams":100})["dishGrams"],.13)
        self.assertEqual([i["grams"] for i in canteen.split_mass(11,[{"name":"甲","percent":50},{"name":"乙","percent":50}])],[.06,.05])
        for parts in ([],[{"name":"白米饭"}],[{"name":"饭","foodId":1}],[{"name":"甲","percent":99}]):
            with self.assertRaises(ValueError):
                canteen.weigh({"dishes":[{"yuan":1,"parts":parts}],"riceBowls":1},price)
        for value in (True,"1",0,-2,1.011,None,float("inf")):
            with self.assertRaises(ValueError):
                canteen.weigh(plate,dict(price,yuanPerUnit=value))
        self.assertFalse(self.store.records(self.db,2,"meals"))

    def test_menu_weight_confirmation_and_replay(self):
        data=dict(date=TODAY,key="lunch",action="add",items=[dict(foodId=1,grams=130)],confirm=True)
        def change(**patch):
            with self.db:
                return meal_plans.change(self.store,self.db,2,{**data,**patch})
        change()
        [entry]=meal_plans.display(self.db,2)
        self.assertEqual(self.store.records(self.db,2,"meals"),[])
        for patch in ({"confirm":False},{"items":[dict(foodId=1,grams=True)]},
                      {"items":[dict(foodId=2,grams=70)]},{"items":[dict(foodId=1,grams=-1)]}):
            with self.assertRaises(ValueError):
                change(action="eat",token=entry["token"],**patch)
        change(action="eat",token=entry["token"],items=[dict(foodId=1,grams=85)])
        with self.assertRaises(ValueError):
            change(action="eat",token=entry["token"])
        self.assertEqual(meal_plans.display(self.db,2),[])
        self.assertEqual(self.store.records(self.db,2,"meals")[0]["items"][0]["grams"],85)
        tomorrow=(date.today()+timedelta(days=1)).isoformat()
        change(date=tomorrow)
        [next_day]=meal_plans.display(self.db,2)
        with self.assertRaises(ValueError):
            change(date=tomorrow,action="eat",token=next_day["token"])
        change(date=tomorrow,action="skip",token=next_day["token"])
        self.assertEqual(len(self.store.records(self.db,2,"meals")),1)

    def test_lift_reference_respects_recovery_and_declared_equipment(self):
        with self.db:
            self.store.write(self.db,2,"profile","PUT",None,{"trainingDays":3,"trainingPlanner":{"goal":"bench"}})
            performance.write(self.db,2,"POST",None,dict(date=YESTERDAY,metric="bench-max",value=80))
        def options(**prefs):
            return next_training.preview(self.store.state(self.db,2,TODAY),TODAY,prefs)["items"]
        self.assertEqual(options()[0]["proposal"]["weight"],55)
        self.assertLess(options(fatigue=9)[0]["proposal"]["weight"],55)
        self.assertFalse(self.store.records(self.db,2,"workouts"))
        with self.db:
            self.store.write(self.db,2,"profile","PUT",None,{"equipment":"徒手"})
        self.assertNotIn(4,[x["exerciseId"] for x in options()])

    def test_scope_boundaries_and_explicit_profile_only(self):
        self.bind()
        self.write("metrics", {"weight": 75})
        goals = dict(CONFIG, scopes=["goals"])
        self.assertEqual(self.preview(cfg=goals), [])
        with self.db:
            self.store.write(self.db, 2, "profile", "PUT", None, {"trainingDays": 4, "goals": ["增肌", "提升力量"]})
        changed = self.preview(cfg=goals)
        self.assertEqual({r["id"] for r in changed}, {"trainingDays", "goal", "priorities"})
        self.assertTrue(all(c["kind"]=="setting" for c in changed))
        self.assertEqual(self.preview()[0]["kind"], "metric")

    def test_single_macro_does_not_leak_initial_reference(self):
        self.bind()
        cfg = dict(CONFIG, scopes=["goals"])
        protein = row("target", "protein", 135)
        self.preview(protein, cfg=cfg, version=1)
        self.assertEqual(self.send(), [])
        self.ack()
        values = next_meal.dated_targets(self.db, 2, TODAY)
        self.assertEqual([values[k] for k in next_meal.MACROS], [135, None, None])
        self.assertIsNone(values["kcal"])
        self.assertIsNone(self.store.state(self.db,2,TODAY)["energyDay"]["target"])
        self.assertEqual(self.preview(protein, cfg=cfg, version=1), [])
        self.assertEqual(next_meal.recommend(self.db, 2, TODAY, [])["status"], "target_missing")
        rows = [protein, row("target","carbs",202), row("target","fat",65)]
        self.preview(*rows, cfg=cfg, version=2)
        self.send()
        self.ack()
        self.assertEqual(self.preview(*rows, cfg=cfg, version=2), [])
        deletion = self.preview(protein, cfg=cfg, version=3)
        self.assertEqual({r["action"] for r in deletion}, {"delete"})
        self.send(choices={r["key"]:"cloud" for r in deletion})
        self.ack()
        self.assertIsNone(next_meal.dated_targets(self.db, 2, TODAY)["fat"])
        self.assertEqual(self.preview(protein, cfg=cfg, version=3), [])

    def test_target_deletion_after_restart_does_not_seed_old_values(self):
        self.bind()
        cfg=dict(CONFIG,scopes=["goals"])
        calories=row("target","kcal",2300)
        self.preview(calories,cfg=cfg,version=1)
        self.send()
        self.ack()
        self.assertEqual(self.store.state(self.db,2,TODAY)["dailyTargets"],
                         {"kcal":2300,"protein":None,"carbs":None,"fat":None})
        with self.db:
            self.store.write(self.db,2,"profile","PUT",None,{"proteinTarget":100,"fatTarget":65,
                                                            "carbsTarget":250,"name":"甲"})
        deletion=self.preview(cfg=cfg,version=2)
        self.assertEqual([r["action"] for r in deletion],["delete"])
        self.send(choices={deletion[0]["key"]:"cloud"})
        self.ack()
        self.db.close()
        self.store=Store(self.tmp/"isolated.sqlite3")
        self.db=self.enterContext(closing(self.store.connect()))
        state=self.store.state(self.db,2,TODAY)
        self.assertFalse(any(state["dailyTargets"].values()))
        self.assertIsNone(state["energyDay"]["target"])
        self.assertEqual(self.preview(cfg=cfg,version=2),[])
        with self.db:
            self.store.write(self.db,2,"profile","PUT",None,{"nutritionMode":"固定","proteinTarget":100,
                                    "fatTarget":65,"carbsTarget":250,"energyTarget":2300})
        self.assertEqual(self.store.state(self.db,2,TODAY)["dailyTargets"]["kcal"],2300)
        self.assertEqual(len([r for r in self.preview(cfg=cfg,version=2) if r["kind"]=="target"]),4)

    def test_profile_persists_across_midnight_without_replaying_old_dates(self):
        from unittest.mock import patch
        self.bind()
        goals = dict(CONFIG, scopes=["goals"])
        self.preview(row("setting", "trainingDays", 3), cfg=goals, version=4)
        self.send()
        self.ack()
        self.assertEqual(self.db.execute("SELECT day FROM diary_base WHERE kind='setting'").fetchone()[0], "profile")
        class Tomorrow(date):
            @classmethod
            def today(cls):
                return date.today()+timedelta(days=1)
        tomorrow = Tomorrow.today().isoformat()
        with patch("backend.diary_sync.date",Tomorrow),patch("backend.diary_records.date",Tomorrow):
            self.assertEqual(self.preview(version=4,cfg=goals),[])
            self.assertEqual(self.send(),[])
            self.ack()
            cfg = dict(goals, first=tomorrow, last=tomorrow)
            bundle = {**INFO,**cfg,"profileDate":tomorrow,"days":[dict(date=tomorrow,version=1,
                      records=[row("setting","trainingDays",4)])]}
            diff = self.call("preview",dict(cfg,bundle=bundle))
            self.assertEqual([c["action"] for c in diff["changes"]],["pull"])
            with self.assertRaisesRegex(ValueError, "日期不同"):
                self.call("preview",dict(cfg,bundle={**bundle,"profileDate":TODAY}))

    def test_reject_stale_day_and_invalid_sleep_time(self):
        self.bind()
        rows = [row("metric","wakeTime","06:40"),row("metric","bedtime","22:50")]
        self.preview(*rows,version=3)
        self.send()
        self.ack()
        saved=self.store.records(self.db,2,"metrics")[0]
        self.assertEqual((saved["wakeTime"],saved["bedtime"]), ("06:40","22:50"))
        with self.assertRaisesRegex(ValueError,"版本更早"):
            self.preview(version=2)
        with self.assertRaises(ValueError):
            self.preview(row("metric","bedtime","99:00"),version=4)
        self.assertFalse(self.preview(*rows,version=3))

    def test_old_partial_import_and_ranged_exertion(self):
        self.bind()
        for rest in (60,90):
            self.write("workouts",dict(exerciseId=4,sets=1,reps=5,weight=50,done=True,rest=rest))
        work=dict(name="平板卧推",phase="正式",sets=1,completedSets=1,measure="reps",kg=50,reps=5)
        accurate=row("work","accurate",{**work,"restSeconds":60})
        older=row("work","import",{**work,"rpe":7,"rpeMax":8})
        changes=self.preview(older,accurate,version=1)
        self.assertEqual([(x["action"],x["local"]["restSeconds"]) for x in changes],[("conflict",90)])
        self.assertFalse(self.send(choices={changes[0]["key"]:"cloud"}))
        self.ack()
        saved=self.store.records(self.db,2,"workouts")
        self.assertEqual(len(saved),2)
        self.assertTrue(any(r.get("effort")==7 and r.get("effortMax")==8 for r in saved))
        self.assertFalse(self.preview(older,accurate,version=1))
        for extra in (dict(rpeMax=7),dict(rpe=8,rpeMax=6)):
            with self.assertRaisesRegex(ValueError,"强度区间"):
                self.preview(row("work","test",{**work,**extra}),version=2)

    def test_legacy_day_and_independent_training(self):
        self.bind()
        self.write("meals", {"name": "午餐", "items": [{"foodId": 3, "grams": 100}]})
        self.write("workouts", dict(exerciseId=4, sets=1, reps=5, weight=50, done=True))
        pending = self.preview(version=1, warnings=["legacy-meals"],
                               hidden=[{"kind": "meal", "id": "old"}, {"kind": "complete", "id": "all"}])
        self.assertEqual(self.view["legacyMeals"], [TODAY])
        self.assertEqual([r["kind"] for r in pending], ["work"])
        self.assertEqual([r["kind"] for r in self.send()], ["work"])
        ack=self.ack()
        self.assertEqual(ack["done"],[TODAY])
        self.assertEqual(ack["review"],{"legacyMeals":[TODAY]})
        self.assertEqual(self.ack()["review"],{})

    def test_manual_completed_plan_requires_projection_readback_then_stabilizes(self):
        self.bind()
        work=dict(name="平板卧推",sets=2,completedSets=0,kg=60,reps=5,measure="reps",phase="正式")
        pending=row("work","plan",work)
        self.preview(pending,version=1)
        self.send()
        self.assertEqual(self.ack()["review"],{})
        [local]=self.store.records(self.db,2,"workouts")
        self.write("workouts",{"completedSets":2},local["id"])
        self.preview(pending,version=1)
        [outgoing]=self.send()
        self.assertEqual(outgoing["value"]["completedSets"],2)
        ack=self.ack()
        self.assertEqual(ack["review"],{"training":[TODAY]})
        self.assertFalse(ack["pending"])
        split=[row("work",key,dict(work,sets=1,completedSets=1)) for key in ("first","plan")]
        self.assertEqual([r["action"] for r in self.preview(*split,version=2)],["pull","pull"])
        self.assertEqual(self.send(),[])
        self.assertEqual(self.ack()["review"],{})
        self.assertEqual(self.preview(*split,version=2),[])
        self.assertEqual([r["completedSets"] for r in self.store.records(self.db,2,"workouts")],[1,1])


if __name__ == "__main__":
    unittest.main()
