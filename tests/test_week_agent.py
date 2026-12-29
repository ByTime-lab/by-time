"""Synthetic local diary only. Test rolling weeks, reversible writes and stale approval."""
from contextlib import closing
from datetime import date, datetime, time, timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from backend import daily_tasks, exercise_catalog, next_training, schedule, week_agent, workout_sets
from backend.store import EXERCISES, Store


class WeekAgentTests(unittest.TestCase):
    def setUp(self):
        self.today = date.today()
        self.now = datetime.combine(self.today, time(8))
        temp = self.enterContext(TemporaryDirectory())
        self.store = Store(Path(temp) / "week.sqlite3")
        self.db = self.enterContext(closing(self.store.connect()))
        self.uid = 2
        self.ball = exercise_catalog.register(
            self.db, 2, dict(name="羽毛球比赛", kind="有氧", confirm=True), EXERCISES, {})

    def day(self, offset=0):
        return (self.today + timedelta(days=offset)).isoformat()

    def record(self, offset, eid=1, **fields):
        workout = dict(exerciseId=eid, date=self.day(offset), sets=4, reps=5, weight=100, completedSets=0)
        return self.store.write(self.db, self.uid, "workouts", "POST", None, {**workout, **fields})["id"]

    def request(self, action="preview", **data):
        return week_agent.dispatch(self.store, self.db, self.uid, action, data, now=self.now)

    def rows(self):
        return self.store.records(self.db, self.uid, "workouts")

    def choose(self, draft, kind, offset=-1):
        return next(choice for change in draft["changes"] if change["date"] == self.day(offset)
                    for choice in change["choices"] if choice["kind"] == kind)

    def accept(self, draft, kind, offset=-1, key="accept-0001"):
        choice = self.choose(draft, kind, offset)
        return self.request("apply", token=draft["token"], choice=choice["key"], confirm=True,
                            requestId=key, constraints=draft["constraints"])

    def undo(self, receipt):
        return self.request("undo", undoToken=receipt["undoToken"], confirm=True)

    def test_read_only_mixed_load_different_measures_and_sleep_coverage(self):
        a = self.record(-6, completedSets=1, sets=1, weight=105, notes="private-note", pain="private-comment")
        b = self.record(-6, completedSets=3, sets=3, weight=95, effort=8)
        self.record(-7, completedSets=2)
        self.record(-27, completedSets=1)
        self.record(-28, completedSets=4)
        self.record(-2, self.ball, completedSets=1, sets=1, minutes=45, weight=55)
        self.record(-3, 10, completedSets=1, sets=1, measure="seconds", distanceMeters=3000, durationSeconds=1200)
        self.record(-4, phase="warmup", completedSets=4)
        self.record(-2, failed=True)
        self.record(1)
        self.store.write(self.db,2,"metrics","POST",None,dict(date=self.day(-5),sleep=5.5))
        self.store.write(self.db,2,"metrics","POST",None,dict(date=self.day(-7),sleep=8))
        before = self.db.total_changes
        draft = self.request()
        self.assertEqual(before, self.db.total_changes)
        self.assertEqual(draft, self.request())
        self.assertNotIn("private-", json.dumps(draft))
        week, month = draft["load"]["7"], draft["load"]["28"]
        self.assertEqual((week["strengthSets"], month["strengthSets"]), (4,7))
        self.assertEqual((week["volume"], month["volume"]), (1950,3450))
        self.assertEqual((week["sportMinutes"], week["sportDays"]), (45,1))
        self.assertEqual((week["runMinutes"], week["runMeters"]), (20,3000))
        self.assertEqual((week["sleepDays"],month["sleepDays"]), (1,2))
        self.assertEqual((week["sleepHours"],month["sleepHours"]), (5.5,6.75))
        self.assertEqual([r["id"] for r in week["sources"] if r["type"]=="strength"], [a,b])
        self.assertEqual([d["date"] for d in draft["days"]], [self.day(i) for i in range(7)])

    def test_sport_on_neighboring_day_moves_only_the_lower_body_conflict(self):
        self.record(0, self.ball, measure="seconds", durationSeconds=3600, sets=1, weight=0)
        lower = self.record(1)
        upper = self.record(4, 4)
        draft = self.request()
        self.assertEqual(draft["days"][0]["state"], "fixed")
        self.assertEqual([r["date"] for r in draft["changes"]], [self.day(1)])
        self.assertIn("球", draft["changes"][0]["reason"])
        choice = self.choose(draft,"move",1)
        self.assertGreaterEqual(choice["to"]["date"], self.day(2))
        self.assertNotEqual(choice["to"]["date"], self.day(4))
        receipt = self.accept(draft,"move",1)
        moved = {r["id"]:r for r in self.rows()}
        self.assertEqual(moved[upper]["date"], self.day(4))
        self.assertEqual(moved[lower]["date"], choice["to"]["date"])
        self.undo(receipt)
        self.assertEqual(next(r for r in self.rows() if r["id"] == lower)["date"], self.day(1))

    def test_missed_day_three_alternatives_are_not_executed_together(self):
        self.record(-1, sets=6, rest=180)
        draft = self.request()
        alternatives = [self.choose(draft,kind) for kind in ("move","shorten","skip")]
        self.assertLess(alternatives[1]["afterSets"], alternatives[0]["afterSets"])
        self.assertEqual(alternatives[2]["afterSets"], 0)
        before = self.rows()
        receipt = self.accept(draft,"shorten")
        self.assertEqual(len(self.rows()),1)
        self.assertEqual(self.rows()[0]["sets"],alternatives[1]["afterSets"])
        self.assertTrue(self.accept(draft,"shorten")["repeated"])
        with self.assertRaises(ValueError):
            self.accept(draft,"move")
        self.undo(receipt)
        self.assertEqual(self.rows(), before)
        self.assertTrue(self.undo(receipt)["repeated"])
        with self.assertRaises(ValueError):
            self.accept(draft,"shorten")

    def test_lock_then_unlock_invalidates_prior_proposal(self):
        self.record(-1)
        first=self.request()
        self.request("lock",token=first["token"],date=self.day(-1),locked=True,confirm=True)
        self.assertTrue(week_agent.locked(self.db, 2, self.day(-1)))
        self.assertFalse(week_agent.locked(self.db, 1, self.day(-1)))
        changed=self.request()
        self.assertFalse(changed["changes"])
        self.request("lock",token=changed["token"],date=self.day(-1),locked=False,confirm=True)
        with self.assertRaises(workout_sets.StaleWorkout):
            self.accept(first,"move")
        self.assertFalse(week_agent.locked(self.db, 2, self.day(-1)))

    def test_completed_attempts_and_later_changes_cannot_be_reverted(self):
        row=self.record(-1)
        draft=self.request()
        saved=self.accept(draft,"move")
        self.store.write(self.db,2,"workouts","PUT",row,{"completedSets":1})
        with self.assertRaises(workout_sets.StaleWorkout):
            self.undo(saved)
        self.assertEqual(self.rows()[0]["completedSets"],1)
        with self.assertRaises(workout_sets.StaleWorkout):
            self.accept(draft,"move")

    def test_other_day_edit_survives_undo_and_profile_change_cannot_reuse_receipt(self):
        row=self.record(-1)
        saved=self.accept(self.request(),"move")
        other=self.record(4,4)
        self.uid=1
        with self.assertRaises(ValueError):
            self.undo(saved)
        self.uid=2
        self.undo(saved)
        self.assertEqual({r["id"]:r["date"] for r in self.rows()}, {row:self.day(-1),other:self.day(4)})

    def test_unchanged_existing_fixed_slot_and_meal_conflicts(self):
        self.record(1)
        self.record(3,4)
        daily_tasks.update(self.db,2,self.day(1),dict(task="training",clock="18:00"))
        daily_tasks.update(self.db,2,self.day(1),dict(task="dinner",clock="18:05"))
        schedule.add_busy(self.db,2,self.day(3),dict(start="17:45",end="18:20"))
        draft=self.request()
        self.assertEqual(draft["days"][1]["state"],"fixed")
        self.assertTrue(draft["days"][1]["conflict"])
        self.assertNotIn(self.day(1), [r["date"] for r in draft["changes"]])
        moved=self.choose(draft,"move",3)
        self.assertEqual(moved["to"]["date"], self.day(3))
        self.assertGreaterEqual(moved["to"]["clock"], "18:35")

    def test_unknown_sleep_is_not_bad_sleep_and_pending_plans_are_not_actual(self):
        self.record(1, sets=3)
        self.record(4, 4, sets=2)
        draft=self.request()
        self.assertEqual(draft["load"]["7"]["sleepDays"],0)
        self.assertIsNone(draft["load"]["7"]["sleepHours"])
        self.assertFalse(draft["load"]["7"]["strengthSets"])
        self.assertFalse(draft["changes"])
        self.assertEqual(draft["days"][1]["state"],"tentative")

    def test_owner_bound_revisions_include_manual_constraints_and_availability(self):
        self.record(-1)
        constrained = self.request(constraints={"ballDates":[self.day(1)]})
        choice=self.choose(constrained,"move")
        self.assertGreaterEqual(choice["to"]["date"],self.day(3))
        with self.assertRaises(ValueError):
            self.request("apply",token=constrained["token"],choice=choice["key"],confirm=True,requestId="replay-0001")
        self.db.execute("INSERT INTO training_windows VALUES(?,?,?)",(2,self.day(3),30))
        self.db.execute("DELETE FROM training_windows WHERE user_id=? AND date=?",(2,self.day(3)))
        with self.assertRaises(ValueError):
            self.accept(constrained,"move")
        self.assertEqual(self.rows()[0]["date"], self.day(-1))

    def test_rollback_injected_failure_preserves_every_row(self):
        self.record(-1)
        self.record(-1,4)
        before=self.rows()
        draft=self.request()
        with patch.object(daily_tasks,"update",side_effect=RuntimeError("rollback test")):
            with self.assertRaises(RuntimeError):
                self.accept(draft,"move")
        self.assertEqual(before,self.rows())
        self.assertEqual(self.db.execute("SELECT count(*) FROM week_task_receipts").fetchone()[0],0)

    def test_skipped_day_is_not_the_next_session(self):
        self.record(0)
        self.record(2, 4)
        daily_tasks.update(self.db,2,self.day(),dict(task="training",status="skipped"))
        next_plan=next_training.preview_for_db(self.db,2,self.store,self.day())
        self.assertFalse(next_plan["canStart"])
        self.assertEqual(next_plan["date"],self.day(2))
        self.assertEqual(next_plan["items"][0]["exerciseId"],4)

    def test_week_lock_blocks_an_open_next_session_authorization(self):
        self.record(0)
        before=next_training.preview_for_db(self.db,2,self.store,self.day(),{"fatigue":9})
        self.assertTrue(before["items"][0]["canApply"])
        self.request("lock",token=self.request()["token"],date=self.day(),locked=True,confirm=True)
        old=dict(token=before["token"],preferences={"fatigue":9},items=[before["items"][0]["key"]],
                 requestId="op-before-lock",confirm=True)
        with self.assertRaises(workout_sets.StaleWorkout):
            next_training.apply(self.db,2,self.store,self.day(),old)
        current=next_training.preview_for_db(self.db,2,self.store,self.day(),{"fatigue":9})
        self.assertTrue(current["canStart"])
        self.assertTrue(current["context"]["schedule"]["locked"])
        self.assertEqual(current["items"][0]["proposal"]["sets"],4)
        self.assertFalse(current["items"][0]["canApply"])

    def test_fresh_proposal_only_saves_one_day_and_reversible(self):
        self.store.write(self.db,2,"profile","PUT",None,{
            "trainingDays":3,"equipment":"杠铃","experience":"进阶","goals":["提升力量"],
            "trainingPlanner":{"split":"custom","customDays":[["quadriceps"],["chest"],["back"]],"goal":"max-strength"}})
        self.record(-2,sets=3,weight=95,completedSets=3)
        draft=self.request()
        self.assertEqual(len(draft["changes"]),3)
        self.assertTrue(all(x["choices"][0]["kind"]=="add" for x in draft["changes"]))
        self.assertEqual(draft["changes"][0]["choices"][0]["workouts"][0]["weight"],95)
        before=self.rows()
        saved=self.accept(draft,"add",0)
        self.assertEqual({r["date"] for r in self.rows()}, {self.day(-2), self.day()})
        self.assertTrue(all(not r["completedSets"] for r in self.rows() if r["date"] == self.day()))
        pending=self.request()
        self.assertEqual([r["choices"][0]["workouts"][0]["exerciseId"] for r in pending["changes"]],
                         [r["choices"][0]["workouts"][0]["exerciseId"] for r in draft["changes"][1:]])
        self.undo(saved)
        self.assertEqual(before,self.rows())

    def test_lock_explicitly_unlocks_manual_slot_and_preserves_meal(self):
        self.record(2)
        daily_tasks.update(self.db,2,self.day(2),dict(task="training",clock="18:00"))
        daily_tasks.update(self.db,2,self.day(2),dict(task="dinner",clock="18:15"))
        draft=self.request()
        self.assertTrue(draft["days"][2]["locked"])
        self.request("lock",token=draft["token"],date=self.day(2),locked=False,confirm=True)
        updated=self.request()
        choice=self.choose(updated,"move",2)
        self.assertGreaterEqual(choice["to"]["clock"],"18:45")
        self.accept(updated,"move",2)
        meal=self.db.execute("SELECT clock FROM daily_tasks WHERE user_id=2 AND date=? AND task='dinner'",
                             (self.day(2),)).fetchone()[0]
        self.assertEqual(meal,"18:15")

    def test_newly_inserted_calendar_item_cannot_be_overwritten(self):
        self.record(-1)
        draft=self.request()
        target = self.choose(draft,"move")["to"]["date"]
        daily_tasks.update(self.db,2,target,dict(task="training",clock="20:00"))
        with self.assertRaises(workout_sets.StaleWorkout):
            self.accept(draft,"move")
        self.assertEqual(self.rows()[0]["date"],self.day(-1))

    def test_attempts_are_fixed_and_warmups_not_removed_from_shortening(self):
        self.record(-1, phase="warmup", sets=1, weight=20)
        self.record(-1, sets=6, rest=180)
        self.record(0, completedSets=1)
        result=self.request()
        short=self.choose(result,"shorten")
        self.assertEqual(short["workouts"][0]["phase"],"warmup")
        self.assertEqual(short["workouts"][0]["sets"],1)
        self.assertFalse(result["days"][0]["canLock"])
        self.assertNotEqual(short["to"]["date"],self.day())

    def test_numeric_and_unknown_parameter_guards(self):
        for constraints in (None, [], {"minutes":{self.day():True}}, {"minutes":{self.day(-2):60}},
                            {"unavailable":{self.day():["未知器械"]}}, {"ballDates":[{}]}, {"uid":1}):
            with self.subTest(constraints=constraints), self.assertRaises(ValueError):
                self.request(constraints=constraints)
        for action, data in (("preview",{"uid":1}),("apply",{}),("undo",{"confirm":True}),
                             ("lock",{"date":self.day(),"locked":True,"token":None})):
            with self.subTest(action=action), self.assertRaises(ValueError):
                self.request(action,**data)

    def test_multiple_missed_sessions_never_preview_the_same_destination(self):
        self.record(-2,4)
        self.record(-1,6)
        changes=self.request()["changes"]
        self.assertEqual(len(changes),2)
        days=[c["choices"][0]["to"]["date"] for c in changes]
        self.assertEqual(len(days),len(set(days)))

    def test_adjacent_lower_days_do_not_both_move_when_one_is_enough(self):
        self.record(1)
        self.record(2)
        changes=self.request()["changes"]
        self.assertEqual(len(changes),1)
        self.assertEqual(changes[0]["choices"][0]["kind"],"move")

    def test_shortened_slot_uses_shared_minimum_and_records_a_real_set(self):
        self.record(-1,4,sets=2)
        shot=self.choose(self.request(),"shorten")
        self.assertEqual(shot["afterSets"],1)
        self.assertGreaterEqual(shot["to"]["minutes"],7)

    def test_more_sensitive_ledger_dates_block_midnight_retry_and_undo(self):
        self.record(-1)
        draft=self.request()
        saved=self.accept(draft,"move")
        self.now+=timedelta(days=1)
        with self.assertRaises(workout_sets.StaleWorkout):
            self.undo(saved)
        with self.assertRaises(workout_sets.StaleWorkout):
            self.accept(draft,"move")

    def test_changed_workout_owner_binding_after_sync_blocks_creation_undo(self):
        self.store.write(self.db,2,"profile","PUT",None,{
            "trainingDays":1, "equipment":"杠铃", "goals":["提升力量"],
            "trainingPlanner":{"split":"custom","customDays":[["quadriceps"]],"goal":"max-strength"}})
        draft=self.request()
        saved=self.accept(draft,"add",0)
        row=self.rows()[0]
        self.db.execute("INSERT INTO diary_identity VALUES (?, 'work', ?, ?)",(2,str(row["id"]),"day-1-test"))
        with self.assertRaises(workout_sets.StaleWorkout):
            self.undo(saved)
        self.assertEqual(self.rows()[0]["id"],row["id"])

    def test_unknown_activity_time_has_no_fictitious_option(self):
        self.record(2,10,measure="activity",sets=1,weight=0)
        draft=self.request()
        self.assertFalse(draft["changes"])
        self.assertIn("缺少", draft["blocked"][0]["reason"])

    def test_respect_profile_time_and_older_exertion_history(self):
        self.store.write(self.db,2,"profile","PUT",None,{"sessionMinutes":12})
        self.record(1,sets=6,rest=180)
        draft=self.request()
        self.assertEqual(draft["days"][1]["limit"],12)
        self.assertTrue(draft["changes"])
        self.assertTrue(all(choice["to"] is None or choice["to"]["minutes"]<=12
                            for choice in draft["changes"][0]["choices"]))

    def test_new_training_explains_latest_compatible_dose_outside_current_week(self):
        self.store.write(self.db,2,"profile","PUT",None,{
            "trainingDays":1, "equipment":"杠铃", "experience":"进阶","goals":["提升力量"],
            "trainingPlanner":{"split":"custom","customDays":[["quadriceps"]],"goal":"max-strength"}})
        self.record(-21,sets=1,completedSets=1,weight=105,effort=8)
        old=self.record(-21,sets=3,completedSets=3,weight=95,effort=7,reserve=2)
        self.record(-28,sets=1,completedSets=1,weight=50)
        draft=self.request()
        main=self.choose(draft,"add",0)["workouts"][0]
        self.assertEqual((main["weight"],main["sets"]), (95,3))
        self.assertEqual(main["reference"]["recordIds"],[old])
        self.assertEqual(main["reference"]["date"],self.day(-21))
        self.assertEqual(main["reference"]["weight"],95)

    def test_highest_recorded_week_and_increased_fatigue_offer_a_single_small_change(self):
        for offset in (-27,-19,-12):
            self.record(offset,sets=3,completedSets=3,fatigue=4)
        self.record(-3,sets=7,completedSets=7,fatigue=6)
        self.record(1,sets=6,rest=180)
        self.record(4,4,sets=3)
        draft=self.request()
        self.assertEqual(draft["load"]["7"]["fatigue"],6)
        self.assertEqual(draft["load"]["7"]["fatigueDays"],1)
        self.assertEqual(draft["comparison"]["sets"],[3,3,3,7])
        self.assertEqual([item["date"] for item in draft["changes"]],[self.day(1)])
        self.assertEqual(draft["changes"][0]["choices"][0]["kind"],"shorten")
        self.assertIn("疲劳",draft["changes"][0]["reason"])
        self.assertIn("7 组",draft["changes"][0]["reason"])
        saved=self.accept(draft,"shorten",1)
        self.assertFalse(self.request()["blocked"])
        self.undo(saved)

    def test_incomplete_baseline_cannot_be_interpreted_as_zero_or_automatic_overload(self):
        self.record(-27,sets=3,completedSets=3,fatigue=2)
        self.record(-12,sets=3,completedSets=3,fatigue=4)
        self.record(-3,sets=7,completedSets=7,fatigue=6)
        self.record(1,sets=6,rest=180)
        data=self.request()
        self.assertEqual(data["comparison"]["sets"],[3,None,3,7])
        self.assertFalse(data["changes"])

    def test_recorded_fatigue_wins_over_a_same_day_group_and_is_not_counted_twice(self):
        self.record(-1,sets=4,completedSets=4,fatigue=4)
        self.record(-1,sets=1,completedSets=1,fatigue=2)
        self.store.write(self.db,2,"metrics","POST",None,dict(date=self.day(-1),fatigue=6))
        self.record(-4,sets=1,completedSets=1,fatigue=4)
        load=self.request()["load"]["7"]
        self.assertEqual((load["fatigue"],load["fatigueDays"]),(5,2))

    def test_equal_14_day_study_retains_more_original_slots(self):
        from scripts.week_study import run
        output=run()
        self.assertEqual(len(output["events"]),14)
        for method in output["summary"].values():
            self.assertEqual(tuple(method[k] for k in ("infeasible","locked","omitted")), (0,0,0))
        self.assertLess(output["summary"]["local"]["unnecessary"],output["summary"]["full"]["unnecessary"])
