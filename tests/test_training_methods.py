"""Scope of the public research templates and deterministic on-device fallbacks."""
from datetime import date,timedelta
from unittest import TestCase

from backend import next_training,training_planner
from backend.store import EXERCISES, EX_MAP, DEFAULT_PROFILE, prepare_workout

TODAY='2026-12-12'


def day(days):
    return (date.fromisoformat(TODAY)+timedelta(days=days)).isoformat()


def record(exercise=1, offset=-2, **values):
    return prepare_workout({**dict(date=day(offset),exerciseId=exercise,sets=3,reps=5,weight=60,done=True,
                                   effort=6), **values})


def state(method, *, goal="max-strength", workouts=None, metrics=None, parts=None, experience="进阶",
          equipment="杠铃、哑铃、固定自行车"):
    settings=dict(split='custom',customDays=parts or [['quadriceps'],['quadriceps'],['quadriceps']],
                  goal=goal,method=method)
    return dict(today=TODAY,mode="personal",exercises=EXERCISES,workouts=workouts or [],metrics=metrics or [],
                profile={**DEFAULT_PROFILE,"trainingPlanner":settings,"equipment":equipment,"experience":experience,
                         "trainingDays":3,"goals":["提升力量"]})


def draft(s):
    return training_planner.recommend(s,TODAY)["draft"]


class MethodsTests(TestCase):
    def test_guides_are_separate_from_saved_settings_and_validated(self):
        cls=training_planner
        plan=state("auto")
        self.assertEqual(draft(plan)["method"]["active"],"strength")
        catalog=cls.catalog()
        self.assertEqual(len(catalog["methods"]),7)
        for row in [catalog["splitEvidence"],*catalog["methods"]]:
            self.assertIn(row["grade"],("较强","中等","有限"))
            for field in ("primary","review"):
                self.assertIsInstance(row[field],int)
            self.assertNotEqual(row["primary"],row["review"])
            for field in ("outcome","trial","finding","caveat"):
                self.assertTrue(row[field])
        for invalid in (True,False,[],None,{},"力量","",42):
            with self.subTest(value=invalid),self.assertRaises(ValueError):
                cls.update_settings({},dict(method=invalid),EX_MAP)
        preview=cls.preview(plan,TODAY,dict(method='volume'))
        self.assertEqual(preview["settings"]["method"],"volume")
        self.assertEqual(plan["profile"]["trainingPlanner"]["method"],"auto")

    def test_loads_match_reps_and_recovery(self):
        s=state("auto",workouts=[record()])
        first=draft(s)["workouts"][0]
        self.assertEqual((first["reps"],first["weight"],first["rest"]),(5,60,180))
        v=state("auto",goal="muscle-gain",workouts=[record()])
        result=draft(v)
        self.assertEqual(result["method"]["active"],"volume")
        self.assertEqual(result["workouts"][0]["weight"],0)
        self.assertIn("手选",result["workouts"][0]["reason"])
        v["workouts"].append(record(offset=-3,reps=10,weight=45))
        self.assertEqual(draft(v)["workouts"][0]["weight"],45)
        s["workouts"][0]["effort"]=9
        result=draft(s)
        self.assertEqual(result["method"]["active"],"effort")
        self.assertEqual(result["workouts"][0]["sets"],2)
        self.assertEqual(result["workouts"][0]["weight"],54)
        self.assertEqual(result["workouts"][0]["rest"],150)

    def test_wave_only_for_repeated_lifts_and_not_when_tired(self):
        s=state("wave",workouts=[record(),record(offset=-5,reps=8,weight=60)])
        rows=draft(s)["workouts"]
        self.assertEqual([w["reps"] for w in rows],[4,6,4])
        self.assertEqual([w["weight"] for w in rows],[60,54,60])
        self.assertEqual(next_training.preview(s,TODAY)["items"][0]["proposal"]["reps"],4)
        self.assertEqual(next_training.preview(s,TODAY,dict(fatigue=9))["method"]["active"],"base")
        s["profile"]["experience"]="刚开始"
        self.assertEqual(draft(s)["method"]["active"],"base")
        s["profile"]["experience"]="进阶"
        s["workouts"][1]["phase"]="warmup"
        self.assertEqual(draft(s)["method"]["active"],"base")
        s["workouts"][1]["phase"]="work"
        s["profile"]["trainingPlanner"]["customDays"]=[["quadriceps"],["chest"]]
        self.assertEqual(draft(s)["method"]["active"],"base")

    def test_wave_advances_only_on_an_actual_session(self):
        s=state("wave",workouts=[record(reps=4),record(offset=-5,reps=6,weight=55),
                                 record(offset=-1,reps=6,completedSets=0,done=False)])
        rows=draft(s)["workouts"]
        self.assertEqual([w["reps"] for w in rows],[6,4,6])
        self.assertEqual(next_training.preview(s,TODAY)["items"][0]["proposal"]["reps"],6)
        s["workouts"].append(record(offset=-1,reps=6,weight=54))
        self.assertEqual(draft(s)["workouts"][0]["reps"],4)

    def test_circuit_and_time_limits(self):
        s=state("circuit",parts=[["chest","quadriceps","shoulders"]])
        p=next_training.preview(s,TODAY)
        self.assertEqual(p["method"]["active"],"circuit")
        self.assertTrue(all(opt["proposal"]["sets"]<=2 for opt in p["items"]))
        self.assertTrue(all("轮换" in opt["proposal"]["notes"] for opt in p["items"]))
        p=next_training.preview(s,TODAY,{"parts":["chest"]})
        self.assertEqual(p["method"]["active"],"base")
        self.assertNotIn("notes",p["items"][0]["proposal"])

    def test_endurance_templates_require_specific_experience_and_time(self):
        s=state("interval",goal="running",parts=[["aerobic"],["aerobic"]])
        self.assertEqual(draft(s)["method"]["active"],"base")
        for offset in (-3,-7):
            s["workouts"].append(record(10,offset,sets=1,weight=0,measure="seconds",durationSeconds=1400))
        output=draft(s)
        self.assertEqual(output["method"]["active"],"interval")
        self.assertIn("三轮",output["workouts"][0]["notes"])
        self.assertNotIn("notes",output["workouts"][1])
        brief=next_training.preview(s,TODAY,{"minutes":10})
        self.assertLessEqual(brief["estimatedMinutes"],10)
        self.assertNotIn("notes",brief["items"][0]["proposal"])
        self.assertEqual(brief["method"]["active"],"base")
        s["profile"]["trainingPlanner"].update(method="block",goal="aerobic")
        self.assertEqual(draft(s)["method"]["active"],"base")
        for offset in (-2,-5,-10,-15):
            s["workouts"].append(record(52,offset,sets=1,weight=0,measure="seconds",durationSeconds=1400))
        result=draft(s)
        self.assertEqual(result["method"]["active"],"block")
        self.assertEqual([r["exerciseId"] for r in result["workouts"]],[52,52])
        self.assertEqual([r["minutes"] for r in result["workouts"]],[20,12])
        s["profile"]["equipment"]="无固定自行车"
        self.assertEqual(draft(s)["method"]["active"],"base")

    def test_saved_calendar_takes_precedence_over_template(self):
        plan=dict(record(offset=1,done=False,sets=2,reps=7,weight=43,rest=100),id=7)
        s=state("volume",workouts=[plan])
        candidate=next_training.preview(s,TODAY)
        item=candidate["items"][0]
        self.assertIsNone(candidate["method"])
        self.assertEqual(item["planned"],item["proposal"])
        self.assertFalse(item["canApply"])
