"""Only synthetic per-profile rows. No desktop, notification or external services."""
from contextlib import closing
from datetime import date, timedelta
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from backend import activity_trends, daily_tasks, diary_reviews, diary_sync, workout_sets
from backend.store import Store


class ActivityTrends(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cache = Path(__file__).resolve().parents[1] / ".cache" / "test-tmp"
        cache.mkdir(parents=True, exist_ok=True)
        root = cls.enterClassContext(TemporaryDirectory(dir=cache))
        cls.store = Store(Path(root) / "fixture.sqlite3")
        cls.seed = cls.enterClassContext(closing(cls.store.connect()))

    def setUp(self):
        self.db = self.enterContext(closing(sqlite3.connect(":memory:")))
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.seed.backup(self.db)
        self.end = "2024-03-01"

    def report(self, span=7, uid=2, end=None):
        before = self.db.total_changes
        result = activity_trends.report(self.store, self.db, uid, end or self.end, span)
        self.assertEqual(self.db.total_changes, before, "浏览分析不能写回数据库")
        return result

    def workout(self, when=None, uid=2, **updates):
        values = dict(date=when or self.end, exerciseId=4, sets=1, reps=5, weight=57.5, completedSets=1)
        return self.store.write(self.db, uid, "workouts", "POST", None, {**values, **updates})["id"]

    def metric(self, when=None, uid=2, **updates):
        return self.store.write(self.db, uid, "metrics", "POST", None, dict(date=when or self.end, **updates))["id"]

    def test_dates_empty_series_and_exact_periods(self):
        short = self.report("7")
        self.assertEqual((short["mode"], short["start"], short["end"]), ("personal", "2024-02-24", self.end))
        self.assertEqual(len(short["rows"]), 7)
        self.assertEqual(short["rows"][-2]["date"], "2024-02-29")
        self.assertEqual(len(self.report("28")["rows"]), 28)
        self.assertEqual(short["summary"]["sleepDays"], 0)
        self.assertEqual(short["summary"]["workDays"], 0)
        self.assertIsNone(short["summary"]["averageSleep"])
        for item in short["rows"]:
            for field in ("sleep", "weight", "task", "totalSets", "completedSets", "formalSets", "volume"):
                self.assertIsNone(item[field])
            self.assertFalse(item["moves"])
        for bad in (0, 7.0, 27, "07", "7 ", True, [], None):
            with self.subTest(span=bad), self.assertRaises(ValueError):
                self.report(bad)
        for bad in ("2023-02-29", "20240229", "1900-01-02", (date.today()+timedelta(days=1)).isoformat()):
            with self.subTest(day=bad), self.assertRaises(ValueError):
                self.report(end=bad)
        for bad in (0, "1", True, 3):
            with self.subTest(uid=bad), self.assertRaises(ValueError):
                self.report(uid=bad)

    def test_zero_sleep_weight_gaps_and_mutation(self):
        self.metric("2024-02-26", sleep=0, completedWorkouts=2)
        self.metric("2024-02-27", bedtime="21:30", wakeTime="06:30")
        first = self.metric("2024-02-28", sleep=7.5, weight=70)
        self.metric(weight=71, sleepQuality=6, fatigue=3)
        report = self.report()
        self.assertEqual([r["sleep"] for r in report["rows"]], [None, None, 0, None, 7.5, None, None])
        self.assertEqual([r["weight"] for r in report["rows"]], [None, None, None, None, 70, None, 71])
        self.assertEqual(report["rows"][-3]["metricId"], first)
        self.assertEqual(report["rows"][-1]["fatigue"], 3)
        self.assertEqual(report["rows"][2]["completedWorkouts"], 2)
        self.assertIsNone(report["rows"][2]["completedSets"])
        self.assertEqual(report["summary"]["sleepDays"], 2)
        self.assertEqual(report["summary"]["averageSleep"], 3.75)
        self.assertEqual(report["summary"]["weightDays"], 2)
        self.store.write(self.db, 2, "metrics", "PUT", first, {"sleep": 8, "weight": None})
        edited = self.report()
        self.assertEqual(edited["summary"]["averageSleep"], 4)
        self.assertEqual(edited["summary"]["weightDays"], 1)
        self.store.write(self.db, 2, "metrics", "DELETE", first, {})
        deleted = self.report()
        self.assertIsNone(deleted["rows"][-3]["metricId"])
        self.assertEqual(deleted["summary"]["averageSleep"], 0)

    def test_schedule_matches_timeline_but_never_adds_measured_sets(self):
        self.workout("2024-02-26", completedSets=0, sets=3)
        daily_tasks.update(self.db, 2, "2024-02-27", dict(task="training", status="done", clock="13:30"))
        self.workout("2024-02-28", sets=3, completedSets=1)
        daily_tasks.update(self.db, 2, "2024-02-28", dict(task="training", status="skipped"))
        self.workout("2024-02-29", failed=True, completedSets=0, weight=115)
        self.workout(sets=3)
        report = self.report()
        scheduled, manual, partial, failed, active = report["rows"][-5:]
        self.assertEqual((scheduled["task"]["status"], scheduled["totalSets"], scheduled["completedSets"]),
                         ("planned", 3, 0))
        self.assertIsNone(scheduled["task"]["clock"])
        self.assertEqual((manual["task"]["status"], manual["task"]["manual"], manual["task"]["clock"]),
                         ("done", True, "13:30"))
        self.assertIsNone(manual["completedSets"])
        self.assertEqual((partial["task"]["status"], partial["completedSets"], partial["volume"]),
                         ("skipped", 1, 287.5))
        self.assertEqual((failed["failedSets"], failed["completedSets"], failed["volume"]), (1, 0, None))
        self.assertEqual(active["task"]["status"], "active")
        self.assertEqual(report["summary"]["workDays"], 2)
        self.assertEqual(report["summary"]["completedSets"], 2)
        self.assertEqual(report["summary"]["totalSets"], 9)
        self.assertEqual(report["summary"]["doneTasks"], 1)

    def test_volume_uses_only_actual_formal_repetitions_and_preserves_unknown(self):
        self.workout("2024-02-28", weight=0)
        self.workout("2024-02-29", weight=0, weightUnknown=True)
        self.workout(phase="warmup", weight=35)
        self.workout(phase="mobility", weight=5)
        self.workout(sets=2, completedSets=1, perSide=True, weight=30, effort=7, rest=0,
                     targets={"weight": [25, 35], "effort": [6, 8]})
        self.workout(measure="seconds", durationSeconds=75, weight=40)
        self.workout(failed=True, completedSets=0, weight=130)
        missing = self.workout(weight=0, weightUnknown=True)
        zero, unknown, mixed = self.report()["rows"][-3:]
        self.assertEqual(zero["volume"], 0)
        self.assertIsNone(unknown["volume"])
        self.assertIsNone(unknown["knownVolume"])
        self.assertEqual(mixed["formalSets"], 3)
        self.assertEqual(mixed["completedSets"], 5)
        self.assertEqual(mixed["totalSets"], 6)
        self.assertEqual(mixed["unknownSets"], 1)
        self.assertIsNone(mixed["volume"])
        self.assertEqual(mixed["knownVolume"], 300)
        rows = [w for move in mixed["moves"] for w in move["rows"]]
        self.assertEqual(rows[2]["targets"]["weight"], [25, 35])
        self.assertEqual(rows[2]["rest"], 0)
        self.assertEqual(rows[3]["durationSeconds"], 75)
        self.assertIsNone(rows[-1]["weight"])
        self.assertFalse(any(w["previous"] for w in rows))
        self.store.write(self.db, 2, "workouts", "PUT", missing, dict(weight=47))
        self.assertEqual(self.report()["rows"][-1]["volume"], 535)
        self.store.write(self.db, 2, "workouts", "DELETE", missing, {})
        self.assertEqual(self.report()["rows"][-1]["volume"], 300)

    def test_compare_nearest_matching_dose_and_role_never_same_day_or_other_profile(self):
        self.workout("2023-05-09", weight=90)
        previous = self.workout("2024-01-09", weight=55)
        self.workout("2024-01-09", weight=51)
        for change in (dict(weight=0, weightUnknown=True), dict(failed=True, completedSets=0),
                       dict(phase="warmup"), dict(exerciseId=5), dict(perSide=True), dict(setRole="top"),
                       dict(reps=4), dict(completedSets=0), dict(uid=1)):
            self.workout("2024-02-29", **change)
        self.workout(weight=50)
        self.workout(weight=60)
        first, second = self.report()["rows"][-1]["moves"]
        self.assertEqual(first["rows"][0]["previous"],
                         dict(date="2024-01-09", id=previous, weight=55, delta=-5))
        self.assertEqual(second["rows"][0]["previous"]["delta"], 5)
        self.store.write(self.db, 2, "workouts", "DELETE", previous, {})
        self.assertEqual(self.report()["rows"][-1]["moves"][1]["rows"][0]["previous"]["delta"], 9)

    def test_group_order_and_confirmed_video_links_without_payload(self):
        first = self.workout(notes="私密训练备注", pain="私密描述")
        second = self.workout()
        session = self.db.execute("INSERT INTO workout_set_sessions(user_id) VALUES (2)").lastrowid
        for position, rid in enumerate([second, first], 1):
            self.db.execute("INSERT INTO workout_set_members VALUES (?,?,?,?)", (rid, session, position, "work"))
        clip = dict(name="平板卧推", duration=12, view="私密机位描述", sampleSeconds=.08, marks=[],
                    reps=[dict(start=1, bottom=2, rise=2.1, end=3)])
        diary_reviews.dispatch(self.store, self.db, 2, "review-video", dict(date=self.end, id="local-clip", clip=clip))
        report = self.report()
        move, = report["rows"][-1]["moves"]
        self.assertEqual([r["id"] for r in move["rows"]], [second, first])
        self.assertEqual((move["reviewCount"], move["videos"]), (1, 1))
        self.assertTrue(move["inferred"])
        self.assertEqual(report["rows"][-1]["completedSets"], 2)
        wire = json.dumps(report, ensure_ascii=False)
        for private in ("私密", "local-clip", "bottom", "notes", "pain", "recordIds", "revision"):
            self.assertNotIn(private, wire)
        third = self.workout()
        ambiguous = self.report()["rows"][-1]
        self.assertEqual(ambiguous["reviewCount"], 1)
        self.assertFalse(any(m["reviewCount"] for m in ambiguous["moves"]))
        diary_reviews.dispatch(self.store, self.db, 2, "review-link",
                               dict(date=self.end, source="local", id="local-clip", rowId=third,
                                    revision=diary_reviews.dispatch(self.store,self.db,2,"reviews",dict(date=self.end))["revision"]))
        self.assertEqual([m["videos"] for m in self.report()["rows"][-1]["moves"]], [0, 1])
        self.assertFalse(self.report()["rows"][-1]["moves"][1]["inferred"])
        self.store.write(self.db, 2, "workouts", "PUT", third, dict(date="2024-02-29"))
        old, new = self.report()["rows"][-2:]
        self.assertEqual((old["reviewCount"], new["reviewCount"]), (0, 1))
        self.assertEqual(old["moves"][0]["videos"], 0)

    def test_no_demo_leakage_or_false_average(self):
        self.metric(uid=1, weight=78, sleep=7)
        self.workout(uid=1)
        daily_tasks.update(self.db, 1, self.end, dict(task="training", status="done"))
        clean = self.report()
        self.assertIsNone(clean["rows"][-1]["task"])
        self.assertIsNone(clean["summary"]["averageSleep"])
        self.assertEqual(clean["summary"]["workDays"], 0)
        demo = self.report(uid=1)
        self.assertEqual(demo["mode"], "demo")
        self.assertEqual(demo["summary"]["averageSleep"], 7)
        self.assertEqual(demo["summary"]["workDays"], 1)

    def test_comparison_survives_long_history_without_query_per_set(self):
        previous = self.workout("2002-01-20", weight=45)
        self.workout("2002-01-21", weight=75, completedSets=0)
        stored = json.dumps(dict(exerciseId=5, sets=1, weight=45, reps=5, done=True))
        self.db.executemany("INSERT INTO workouts(user_id,date,data) VALUES(2,?,?)",
                            (((date(2008, 3, 1)+timedelta(days=i//4)).isoformat(), stored) for i in range(10_000)))
        self.workout()
        trace = []
        self.db.set_trace_callback(lambda _: trace.append(1))
        result = self.report(28)
        self.db.set_trace_callback(None)
        reads = len(trace)
        self.assertEqual(result["rows"][-1]["moves"][0]["rows"][0]["previous"]["id"], previous)
        for i in range(100):
            self.workout(weight=i)
        trace.clear()
        self.db.set_trace_callback(lambda _: trace.append(1))
        result = self.report(28)
        self.db.set_trace_callback(None)
        self.assertLessEqual(len(trace), reads+1)
        self.assertEqual(len(result["rows"][-1]["moves"]), 101)
        self.assertLess(len(json.dumps(result)), 65_000)

    def test_squat_timing_only_visible_on_completed_set(self):
        timing = dict(source="manual", segments=[dict(descent=1, hold=None, ascent=2)])
        rid = self.workout(exerciseId=13, reps=1, weight=0, videoTiming=timing)
        done = self.report()["rows"][-1]["moves"][0]["rows"][0]
        self.assertTrue(done["hasTiming"])
        self.assertNotIn("videoTiming", done)
        self.store.write(self.db, 2, "workouts", "PUT", rid, dict(done=False))
        undone = self.report()["rows"][-1]["moves"][0]["rows"][0]
        self.assertFalse(undone.get("hasTiming"))
        self.assertIsNone(undone["previous"])

    def test_one_clip_is_not_the_day_and_two_clips_are_not_added_together(self):
        # Synthetic annotations only. These values test linkage, never recognition accuracy.
        clip = dict(name="平板卧推", duration=22, view="侧面", sampleSeconds=.1, marks=[],
                    reps=[dict(start=i*3, bottom=i*3+1, end=i*3+2) for i in range(6)])
        diary_reviews.dispatch(self.store, self.db, 2, "review-video", dict(date=self.end, id="clip-a", clip=clip))
        alone = self.report()["rows"][-1]
        self.assertEqual(alone["reviewCount"], 1)
        self.assertIsNone(alone["volume"])
        self.assertIsNone(alone["completedSets"])
        self.workout(sets=3, completedSets=3, reps=6, weight=62.5)
        single = self.report()["rows"][-1]
        self.assertEqual((single["volume"], single["completedSets"]), (1125, 3))
        self.assertEqual(single["moves"][0]["videoReps"], 6)
        self.assertEqual(single["moves"][0]["completedSets"], 3)
        diary_reviews.dispatch(self.store, self.db, 2, "review-video", dict(date=self.end, id="clip-b", clip=clip))
        both = self.report()["rows"][-1]
        self.assertEqual((both["volume"], both["completedSets"]), (1125, 3))
        self.assertEqual(both["moves"][0]["videos"], 2)
        self.assertIsNone(both["moves"][0]["videoReps"])

    def test_complete_replay_undo_reopen_and_move_recompute_both_windows(self):
        root = Path(self.enterContext(TemporaryDirectory(dir=self.store.path.parent)))
        store = Store(root / "reopen.sqlite3")
        with closing(store.connect()) as db, db:
            rid = store.write(db, 2, "workouts", "POST", None,
                              dict(date=self.end, exerciseId=4, reps=3, sets=4, weight=65))["id"]

            def step(action):
                current = store.records(db, 2, "workouts")
                command = dict(id=rid, date=self.end, action=action, requestId="activity-step-"+action,
                               revision=workout_sets.revision(db, 2, current))
                self.assertFalse(workout_sets.step(store, db, 2, command)["alreadySaved"])
                self.assertTrue(workout_sets.step(store, db, 2, command)["alreadySaved"])

            def snapshot():
                weekly, monthly = [activity_trends.report(store, db, 2, self.end, n) for n in (7, 28)]
                self.assertEqual(weekly["rows"], monthly["rows"][-7:])
                return weekly

            plan = snapshot()
            step("complete")
            one = snapshot()
            self.assertEqual((one["rows"][-1]["volume"], one["summary"]["completedSets"]), (195, 1))
            step("undo")
            self.assertEqual(snapshot(), plan)
            store.write(db, 2, "workouts", "PUT", rid, dict(date="2024-02-29", completedSets=3))
            moved = snapshot()
            self.assertEqual(moved["rows"][-2]["volume"], 585)
            self.assertIsNone(moved["rows"][-1]["totalSets"])
        fresh = Store(store.path)
        with closing(fresh.connect()) as reopened:
            self.assertEqual(activity_trends.report(fresh, reopened, 2, self.end), moved)

    def test_offline_diary_receipt_is_the_only_boundary_for_chart_updates(self):
        info = dict(origin="https://synthetic.example.chatgpt.site", protocol=diary_sync.PROTOCOL, account="6"*64)
        config = dict(first=self.end, last=self.end, scopes=["reviews", "training", "recovery"], analysis=False)

        def send(action, payload):
            return diary_sync.dispatch(self.store, self.db, 2, action, payload)

        def stage(version, workout, sleep):
            review = dict(id="exercise-review", state="已记入", recordIds=["test-set"], kind="训练内容",
                          status="已训练", summary="隔离分析", limits="未核实", moves=[dict(name="卧推", sets=2, reps=4)])
            remote = dict(date=self.end, version=version, reviews=[review], records=[
                dict(kind="work", id="test-set", value=workout),
                dict(kind="metric", id="sleepHours", value=sleep)])
            command = dict(config, bundle={**info, **config, "days": [remote]})
            plan = send("preview", command)
            packet = send("confirm", dict(command, confirm=True, token=plan["token"]))
            batch = packet["batch"]
            self.assertEqual(send("retry", dict(batch=batch, confirm=True)), packet)
            self.assertEqual(packet["days"][0]["changes"], [])
            return dict(info, batch=batch, receipts=[dict(date=self.end, version=version, batch=batch, status="ok")])

        send("authorize", dict(info, confirm=True))
        workout = dict(name="平板卧推", sets=2, completedSets=2, reps=4, phase="正式", measure="reps")
        first = stage(1, workout, 0)
        self.assertIsNone(self.report()["rows"][-1]["sleep"])
        self.assertEqual(self.report()["rows"][-1]["moves"], [])
        send("receipt", first)
        send("receipt", first)
        initial = self.report()
        day = initial["rows"][-1]
        self.assertEqual(day["sleep"], 0)
        self.assertEqual(day["unknownSets"], 2)
        self.assertIsNone(day["volume"])
        self.assertEqual(day["reviewCount"], 1)
        self.assertEqual(len(day["moves"]), 1)
        self.assertEqual(day["moves"][0]["reviewCount"], 1)
        self.assertNotIn("隔离分析", json.dumps(initial, ensure_ascii=False))
        update = stage(2, {**workout, "kg": 67.5}, 7.4)
        self.assertEqual(self.report(), initial)
        send("receipt", update)
        send("receipt", first)
        edited = self.report(28)["rows"][-1]
        self.assertEqual(edited, self.report(7)["rows"][-1])
        self.assertEqual((edited["sleep"], edited["completedSets"], edited["volume"]), (7.4, 2, 540))
        self.assertEqual(len(edited["moves"]), 1)
        self.assertEqual(edited["moves"][0]["reviewCount"], 1)
        self.assertEqual(len(self.store.records(self.db, 2, "workouts")), 1)
