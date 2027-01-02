"""Only explicit, current profile entries may fill missing dietary goals."""
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from backend import activity_trends, diary_records, journal, next_meal
from backend.store import Store
from server import Handler

TODAY = date.today().isoformat()
PRIOR = (date.today() - timedelta(days=1)).isoformat()
PARTIAL = dict(kcal=None, protein=145.25, carbs=None, fat=None)
FULL = dict(kcal=2000, protein=145.25, carbs=250, fat=65)


class FixedTargets(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / "targets.sqlite3"
        self.store = Store(self.path)
        self.db = self.enterContext(closing(self.store.connect()))

    def receive(self, day=PRIOR, mode="固定"):
        with self.db:
            diary_records.apply_day(self.store, self.db, 2, day, [
                dict(kind="mode", id="nutrition", value=mode),
                dict(kind="target", id="protein", value=145.25),
            ], False)

    def receive_mode(self, mode, day=TODAY):
        with self.db:
            diary_records.apply_day(self.store, self.db, 2, day, [
                dict(kind="mode", id="nutrition", value=mode),
            ], False)

    def call(self, data=None, status=200, mode="personal", day=TODAY, route=None):
        handler = Handler.__new__(Handler)
        handler.headers = {"Host": "localhost"}
        handler.command = "POST" if route=="plan/apply" else "PUT" if data is not None else "GET"
        path = route or ("profile" if data is not None else "state")
        handler.path = f"/api/{path}?mode={mode}&date={day}"
        handler.store = self.store
        handler.data = lambda *args: dict(data)
        reply = []
        handler.json_out = lambda code, body, *args: reply.append((code, body))
        handler.run()
        self.assertEqual([r[0] for r in reply], [status])
        return reply[0][1]

    def form(self, **data):
        return dict(profileRevision=self.call()["profileRevision"], fixedTargetDate=TODAY, **data)

    def apply(self, draft, status=200, **changes):
        state = self.call()
        post = dict(confirm=True, journalVersion=state["journalVersion"], workoutRevision=state["workoutRevision"],
                    planRevision=draft["planRevision"], **changes)
        return self.call(post, status, route="plan/apply")

    def test_same_numbers_as_template_fill_only_explicit_fields_and_start_today(self):
        self.receive()
        self.assertEqual(self.call()["dailyTargets"], PARTIAL)
        self.call(self.form(nutritionMode="固定", energyTarget=2000, carbsTarget=250))
        state = self.call()
        self.assertEqual(state["dailyTargets"], dict(FULL, fat=None))
        self.assertEqual(state["fixedTargets"], state["dailyTargets"])
        self.assertEqual(next_meal.recommend(self.db, 2, TODAY, [])["status"], "target_missing")
        projected, _ = diary_records.collect(self.store, self.db, 2, TODAY, TODAY, ["goals"], False)
        values = {key:v for (kind,key),v in projected[TODAY].items() if kind=="target"}
        self.assertEqual(values, {"kcal":2000, "carbs":250})
        self.call(self.form(fatTarget=65))
        with self.db:
            for day in (PRIOR, TODAY):
                self.store.write(self.db, 2, "meals", "POST", None, dict(date=day, name="午餐",
                    dishes=[dict(name="米饭", items=[dict(foodId=1, grams=150)])]))
        self.assertEqual(self.call()["dailyTargets"], FULL)
        self.assertEqual(self.call(day=PRIOR)["fixedTargets"], FULL)
        self.assertEqual(self.call(day=PRIOR)["dailyTargets"], PARTIAL)
        days = journal.energy_days(self.db, 2, self.store.records(self.db, 2, "meals"), TODAY, 7)
        self.assertEqual(days[-1]["budget"]["remaining"]["kcal"], 1826)
        self.assertEqual(days[-1]["targetEvidence"]["protein"]["date"], PRIOR)
        self.assertNotEqual(days[-1]["targetEvidence"]["fat"]["source"], "私有日记")
        self.assertIsNone(days[-2]["targetEvidence"]["kcal"])
        self.assertIsNone(days[-2]["budget"]["available"]["kcal"])
        report = activity_trends.report(self.store, self.db, 2, TODAY, 7)
        self.assertEqual(report["rows"][-1]["nutrition"]["targets"], FULL)
        self.assertEqual(report["rows"][-2]["nutrition"]["targets"], PARTIAL)
        self.assertEqual(next_meal.recommend(self.db, 2, TODAY, self.call()["meals"])["status"], "ready")
        self.store = Store(self.path)
        self.assertEqual(self.call()["fixedTargets"], FULL)

    def test_legacy_or_unrelated_form_must_not_confirm_hidden_template_goals(self):
        self.receive(TODAY)
        self.call(dict(profileRevision=self.call()["profileRevision"], name="样例",
                       nutritionMode="固定", energyTarget=2000, proteinTarget=145.25, carbsTarget=250, fatTarget=65))
        self.assertEqual(self.call()["dailyTargets"], PARTIAL)
        self.call(self.form(fatTarget=65))
        self.assertEqual(self.call()["dailyTargets"], dict(PARTIAL, fat=65))
        self.assertEqual(self.call()["profile"]["name"], "样例")
        self.assertNotIn("fixedTargetDate", self.call()["profile"])

    def test_explicit_fixed_mode_without_values_does_not_promote_template(self):
        self.receive_mode("自动")
        original = self.call()["fixedTargets"]
        self.assertEqual(original, dict(FULL, protein=100))
        unknown = dict.fromkeys(PARTIAL)
        self.receive_mode("固定")
        self.receive_mode("固定")
        self.assertEqual(self.call()["dailyTargets"], unknown)
        self.assertEqual(self.call()["fixedTargets"], unknown)
        self.assertEqual(self.call()["energyDay"]["targets"], unknown)
        self.assertEqual(self.call(day=PRIOR)["dailyTargets"], unknown)
        self.store = Store(self.path)
        self.assertEqual(self.call()["dailyTargets"], unknown)
        self.call(self.form(proteinTarget=100))
        self.assertEqual(self.call()["dailyTargets"], dict(unknown, protein=100))
        projected, _ = diary_records.collect(self.store, self.db, 2, TODAY, TODAY, ["goals"], False)
        self.assertEqual({k:v for (t,k),v in projected[TODAY].items() if t=="target"}, {"protein":100})

    def test_mode_only_keeps_known_local_goals_including_confirmed_reference_values(self):
        confirmed = dict(FULL, protein=100)
        self.call(self.form(nutritionMode="固定", energyTarget=2000,
                            proteinTarget=100, carbsTarget=250, fatTarget=65))
        self.receive_mode("自动")
        self.receive_mode("固定")
        self.assertEqual(self.call()["dailyTargets"], confirmed)
        self.assertEqual(self.call()["energyDay"]["targets"], confirmed)
        self.assertEqual(self.call(day=PRIOR)["dailyTargets"], dict.fromkeys(PARTIAL))

    def test_mode_switch_never_seeds_missing_targets_from_estimates(self):
        self.receive(mode="自动")
        with self.db:
            self.store.write(self.db, 2, "profile", "PUT", None,
                             dict(height=170, age=29, sex="女", trainingDays=3, goals=["提升力量"]))
            self.store.write(self.db, 2, "metrics", "POST", None, dict(date=TODAY, weight=66))
        auto = self.call()
        self.assertTrue(all(auto["dailyTargets"].values()))
        self.assertEqual(auto["fixedTargets"], PARTIAL)
        self.call(self.form(nutritionMode="固定", carbsTarget=250, proteinTarget=145.25))
        self.assertEqual(self.call()["dailyTargets"], dict(PARTIAL, carbs=250))
        self.assertEqual(self.call()["energyDay"]["targetEvidence"]["protein"]["date"], PRIOR)
        self.call(dict(profileRevision=self.call()["profileRevision"], nutritionMode="自动"))
        self.assertEqual(self.call()["dailyTargets"], auto["dailyTargets"])
        self.assertEqual(self.call()["fixedTargets"], dict(PARTIAL, carbs=250))
        self.assertEqual(self.call(day=PRIOR)["dailyTargets"], dict.fromkeys(PARTIAL))

    def test_recheck_profile_day_grant_and_variant_before_write(self):
        self.receive()
        post = self.form(energyTarget=2000)
        self.call(post, 409, mode="demo")
        for bad in (dict(fixedTargetDate=PRIOR), dict(fixedTargetDate=None),
                    dict(energyTarget=True), dict(energyTarget="2000"),
                    dict(nutritionMode="自动"), dict(fatTarget=0)):
            self.call({**post, **bad}, 400)
        self.assertEqual(self.call()["dailyTargets"], PARTIAL)
        with self.db:
            self.db.execute("INSERT INTO diary_consent VALUES (2,'local','synthetic','grant')")
        self.call(post, 409)
        post = self.form(energyTarget=2000)
        with self.db:
            diary_records.apply_targets(self.store, self.db, 2, TODAY, dict(kcal=2180))
        self.call(post, 409)
        self.assertEqual(self.call()["dailyTargets"], dict(PARTIAL, kcal=2180))

    def test_automatic_uses_same_measured_weight_as_next_meal_and_allows_training_only(self):
        self.receive(mode="自动")
        with self.db:
            self.store.write(self.db, 2, "profile", "PUT", None,
                dict(height=170, age=29, sex="女", weight=86, trainingDays=3, goals=["提升力量"]))
        missing = self.call(route="plan")
        self.assertIsNone(missing["currentEnergy"])
        self.assertIsNone(missing["energyTarget"])
        self.assertIn("近三十天", missing["reason"])
        with self.db:
            self.store.write(self.db, 2, "metrics", "POST", None, dict(date=TODAY, weight=66))
        draft = self.call(route="plan")
        self.assertEqual(draft["nutritionMode"], "自动")
        expected = self.call()["dailyTargets"]["kcal"]
        self.assertEqual((draft["currentEnergy"],draft["energyTarget"]), (expected, expected))
        self.assertEqual(next_meal.recommend(self.db, 2, TODAY, [])["targets"]["kcal"], expected)
        self.assertIn("66 公斤", draft["reason"])
        self.apply(draft, 400, energyTarget=expected)
        self.apply(draft, 400, energyTarget=expected, workouts=draft["workouts"][:1])
        self.assertFalse(self.call()["workouts"])
        self.assertEqual(self.apply(draft, workouts=draft["workouts"][:1])["created"], 1)
        self.assertEqual(self.call()["fixedTargets"], PARTIAL)

    def test_fixed_plan_rejects_outdated_view_and_only_adds_one_energy_goal_today(self):
        self.receive()
        with self.db:
            self.store.write(self.db, 2, "profile", "PUT", None,
                dict(height=170, age=29, sex="女", weight=66, trainingDays=3, goals=["提升力量"]))
        draft = self.call(route="plan")
        self.assertIsNone(draft["currentEnergy"])
        self.assertGreater(draft["energyTarget"], 0)
        self.call(dict(profileRevision=draft["profileRevision"], viewMode="goal"))
        self.apply(draft, 409, energyTarget=draft["energyTarget"])
        fresh = self.call(route="plan")
        self.apply(fresh, energyTarget=fresh["energyTarget"])
        self.assertEqual(self.call()["dailyTargets"], dict(PARTIAL, kcal=fresh["energyTarget"]))
        self.assertEqual(self.call(route="plan")["currentEnergy"], fresh["energyTarget"])
        self.assertEqual(self.call(day=PRIOR)["dailyTargets"], PARTIAL)
        # Even when previewing a different workout day, adopted energy takes
        # effect today. Its comparison baseline must never be a historical goal.
        comparison = self.call(route="plan", day=PRIOR)
        self.assertEqual(comparison["currentEnergy"], fresh["energyTarget"])
        self.assertEqual(comparison["energyDate"], TODAY)
        self.assertEqual(self.call()["energyDay"]["targetEvidence"]["kcal"]["source"], "已采纳建议")

    def test_current_explicit_values_can_equal_older_cache_when_dated_goals_took_effect(self):
        self.receive()
        # A future target can take effect overnight without a profile edit.
        tomorrow=date.today()+timedelta(days=1)
        with self.db:
            diary_records.apply_targets(self.store, self.db, 2, tomorrow.isoformat(),
                                        dict(kcal=2250, carbs=283, fat=72))
        post = self.form(energyTarget=2000)
        class Tomorrow(date):
            @classmethod
            def today(cls):
                return cls.fromordinal(tomorrow.toordinal())
        class NextClock(datetime):
            @classmethod
            def now(cls, tz=None):
                return cls.combine(tomorrow, cls.min.time(), tzinfo=tz)
        with (patch("datetime.date", Tomorrow), patch("backend.store.date", Tomorrow),
              patch("backend.store.datetime", NextClock), patch("server.date", Tomorrow)):
            self.call(post, 409, day=tomorrow.isoformat())
            current=self.call(day=tomorrow.isoformat())
            self.assertEqual(current["fixedTargets"], dict(FULL, kcal=2250, carbs=283, fat=72))
            self.call(dict(profileRevision=current["profileRevision"], fixedTargetDate=tomorrow.isoformat(),
                           energyTarget=2000, carbsTarget=250), day=tomorrow.isoformat())
            self.assertEqual(self.call(day=tomorrow.isoformat())["fixedTargets"], dict(FULL, fat=72))
            self.assertEqual(self.call()["dailyTargets"], PARTIAL)
