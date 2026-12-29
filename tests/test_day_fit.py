"""Synthetic wall-clock and movement budgets. No wall clock is consulted."""
from copy import deepcopy
import unittest

from backend import day_fit


def row(n, **kw):
    return {"id":n,"exerciseId":4,"sets":1,"reps":5,"weight":95,"completedSets":0,
            "rest":120,"name":"平板卧推","equipment":"杠铃",**kw}


class TimePlan(unittest.TestCase):
    def test_split_remainder_precedes_later_movement_for_iterators(self):
        rows=[row(1,completedSets=1,flowStart=1,flowPosition=1),row(2,exerciseId=13),
              row(3,sets=2,flowStart=1,flowPosition=2)]
        self.assertEqual([r["id"] for r in day_fit.ordered(iter(rows))],[1,3,2])

    def test_whole_set_cost_with_prep_switches_rests_and_commute(self):
        work=[row(1,sets=4,rest=240),row(2,exerciseId=13,name="坐姿划船",sets=4,rest=100),
              row(3,exerciseId=17,name="提踵",sets=3)]
        initial=deepcopy(work)
        draft=day_fit.fit(work,35,keep=4,commute=5)
        self.assertEqual(work,initial)
        self.assertTrue(draft["feasible"])
        self.assertTrue(draft["removed"])
        self.assertEqual(draft["kept"][0]["sets"],4)
        self.assertEqual(draft["minutes"],(draft["seconds"]+59)//60)
        self.assertEqual(sum(s["seconds"] for s in draft["segments"]),draft["seconds"])
        self.assertLessEqual(draft["seconds"],1800)
        self.assertEqual(sum(s["seconds"] for s in draft["segments"]
                             if s["type"]=="rest" and s["exerciseId"]==4),
                         960 if len(draft["kept"])>1 else 720)
        self.assertGreaterEqual(sum(s["seconds"] for s in draft["segments"] if s["type"]=="prepare"),300)
        self.assertEqual(draft["totalMinutes"],draft["minutes"]+5)
        self.assertGreaterEqual(draft["fullMinutes"],draft["totalMinutes"])
        self.assertEqual(sum(r["sets"] for r in draft["kept"]+draft["removed"]),11)

    def test_do_not_omit_warmup_or_squeeze_rest(self):
        rows=[row(7,phase="warmup",weight=20,rest=90),row(8,phase="warmup",weight=60,rest=120),
              row(9,weight=100,sets=3)]
        rejected=day_fit.fit(rows,4,keep=4)
        self.assertFalse(rejected["feasible"])
        self.assertFalse(rejected["kept"])
        enough=day_fit.fit(rows,rejected["required"],keep=4)
        self.assertEqual([r["id"] for r in enough["kept"]],[7,8,9])
        self.assertEqual([s["seconds"] for s in enough["segments"] if s["type"]=="rest"],[90,120])
        self.assertEqual(enough["removed"][0]["sets"],2)

    def test_continue_from_the_last_set_without_losing_a_success_or_failure(self):
        work=[row(1,completedSets=1),row(2,reps=4,failedReps=1,rest=180,completedSets=1),
              row(3,sets=2),row(4,failed=True,completedSets=0)]
        left=day_fit.fit(work,12,keep=4,rest_remaining=95)
        self.assertEqual([r["id"] for r in left["kept"]],[3])
        self.assertEqual(left["segments"][0]["seconds"],95)
        self.assertNotIn("prepare",[x["type"] for x in left["segments"]])
        self.assertEqual(left["removed"],[])
        partial=day_fit.fit([row(5,sets=5,completedSets=2,rest=240)],6)
        self.assertEqual(partial["kept"][0]["sets"],1)
        self.assertEqual(partial["kept"][0]["completedSets"],0)
        self.assertEqual(partial["removed"][0]["sets"],2)

    def test_timed_per_side_unknown_duration_and_missing_equipment(self):
        timed=day_fit.fit([row(1,measure="seconds",sets=2,durationSeconds=65.1,perSide=True)],20)
        self.assertEqual(sum(s["seconds"] for s in timed["segments"] if s["type"]=="set"),262)
        missing=day_fit.fit([row(2,measure="activity")],30)
        self.assertFalse(missing["feasible"])
        self.assertIn("时长",missing["reason"])
        self.assertFalse(day_fit.fit([row(3)],30,keep=4,equipment={"徒手"})["feasible"])
        self.assertFalse(day_fit.fit([row(4)],30,keep=999)["feasible"])
        for minutes in (True,0,-1,1.5,1500):
            with self.assertRaises(ValueError):
                day_fit.fit([],minutes)

    def test_real_alternative_preserves_main_and_explicit_same_group_order(self):
        rows=[row(2,weight=80,setGroup=7,setIndex=2,rest=220),
              row(1,weight=60,setGroup=7,setIndex=1,rest=240),
              row(3,sets=5,setGroup=7,setIndex=3,rest=220),
              row(5,exerciseId=10,name="划船",sets=3)]
        focused=day_fit.fit(rows,20,keep=4)
        varied=day_fit.fit(rows,20,keep=4,strategy="balance")
        self.assertEqual(focused["kept"][0]["id"],1)
        self.assertNotEqual(focused["kept"],varied["kept"])
        self.assertEqual({r["exerciseId"] for r in varied["kept"]},{4,10})
        self.assertTrue(all(0<v["minutes"]<=20 for v in [focused,varied]))
