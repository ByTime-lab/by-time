"""Use disposable personal diaries and constructed foods, never a model or a photo."""
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import patch
from uuid import uuid4

from backend import (daily_tasks, diary_guard, diary_records, journal, meal_changes, meal_photo_review,
                     meal_plans, meal_preview, reminders, schedule)
from backend.store import Store


TODAY = date.today().isoformat()
YESTERDAY = (date.today() - timedelta(days=1)).isoformat()


class MealBalancePreview(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.store = Store(root / "preview.sqlite3")
        self.db = self.enterContext(closing(self.store.connect()))
        with self.db:
            diary_records.apply_targets(self.store, self.db, 2, YESTERDAY,
                                        dict(kcal=2200, protein=140, carbs=270, fat=70))
        self.plan("dinner", 15, 560)

    def plan(self, key, food, grams):
        with self.db:
            meal_plans.set_plan(self.db, 2, TODAY, key,
                                dict(status="planned", items=[dict(foodId=food, grams=grams)]))

    def rice(self, grams, slot="午餐"):
        return dict(date=TODAY, name=slot, dishes=[
            dict(name="米饭", portionGrams=grams, amountSource="weighed", items=[dict(foodId=1, grams=grams)])])

    def photo(self, slot="晚餐"):
        return dict(date=TODAY, name=slot, photoEstimate=dict(netGrams=330, dishes=[
            dict(name="米饭", grams=150, per100=dict(kcal=132, protein=8, carbs=16, fat=4)),
            dict(name="临时合成菜", grams=180, per100=dict(kcal=130, protein=10, carbs=13, fat=5))]))

    def submit(self, body, row=None, photo=False):
        with self.db:
            return meal_changes.change(self.store, self.db, 2, "PUT" if row else "POST", row, body, photo=photo)

    def preview(self, data, existing=None):
        if existing:
            data = dict(data, editId=existing["id"], revision=existing["revision"])
        changes = self.db.total_changes
        view = meal_preview.for_day(self.store, self.db, 2, data)["dayPreview"]
        self.assertEqual(changes, self.db.total_changes)
        self.compare(view["before"], self.budget(view["date"]))
        return view

    def payload(self, body, view, existing=None):
        fields = {"revision":existing["revision"]} if existing else {}
        return dict(body, **fields, requestId=uuid4().hex, journalVersion=diary_guard.journal_version(self.db, 2),
                    dayRevision=view["revision"], budgetRevision=view["budgetRevision"])

    def save(self, body, existing=None):
        view = self.preview(body, existing)
        saved = self.submit(self.payload(body, view, existing), existing and existing["id"])
        self.compare(view["after"], self.budget(view["date"]))
        return saved

    def budget(self, day=TODAY):
        meals = self.store.records(self.db, 2, "meals")
        return journal.energy_days(self.db, 2, meals, day, 1)[0]["budget"]

    def compare(self, preview, actual):
        self.assertEqual(preview["known"], actual["actual"])
        for field in ("remaining", "available", "reserved", "completeByNutrient", "estimated", "mealCount"):
            self.assertEqual(preview[field], actual[field], field)

    def menu(self, key="lunch", grams=100):
        plan = next(p for p in meal_plans.display(self.db, 2) if p["key"] == key)
        return dict(date=TODAY, key=key, token=plan["token"], extra=bool(plan["matchedMealIds"]),
                    items=[dict(foodId=p["foodId"], grams=grams) for p in plan["items"]])

    def consume(self, data, preview):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            return meal_plans.change(self.store, self.db, 2, dict(data, action="eat", confirm=True,
                                                                previewId=preview["previewId"]))

    def confirm_menu(self):
        self.plan("lunch", 1, 200)
        data = self.menu()
        data["items"][0]["amountSource"] = "estimate"
        view = meal_plans.preview(self.store, self.db, 2, data)
        return data, view, self.consume(data, view)

    def revert(self, saved, uid=2, **fields):
        request = dict(confirm=True, undo=saved["undo"], requestId=uuid4().hex,
                       journalVersion=diary_guard.journal_version(self.db, uid))
        with self.db:
            return meal_changes.change(self.store, self.db, uid, "UNDO", None, {**request, **fields})

    def manual_lunch(self):
        self.plan("lunch", 1, 200)
        draft = self.rice(150)
        view = self.preview(draft)
        self.assertIsNone(view["released"])
        self.assertEqual(view["after"]["reserved"]["kcal"], 932)
        match = view["matchingPlan"]
        self.assertEqual((match["key"], match["name"], match["kcal"]), ("lunch", "午餐", 232))
        self.assertEqual(match["foods"], ["米饭"])
        chosen = dict(draft, completeMealPlan=match["token"])
        checked = self.preview(chosen)
        self.assertEqual(checked["released"]["key"], "lunch")
        self.assertEqual(checked["after"]["reserved"]["kcal"], 700)
        self.assertEqual(checked["after"]["available"]["kcal"], 1326)
        self.assertEqual(checked["matchingPlan"], match)
        return self.payload(chosen, checked), checked

    def test_manual_selection_retry_and_one_undo_release_only_the_confirmed_plan(self):
        packet, checked = self.manual_lunch()
        saved = self.submit(packet)
        self.compare(checked["after"], self.budget())
        self.assertEqual(saved["completedPlan"], "lunch")
        self.assertEqual(saved["undo"]["planMeal"], saved["id"])
        receipt = {k:packet[k] for k in ("journalVersion", "requestId")}
        for replay in (self.submit(packet), meal_changes.check_receipt(self.db, 2, receipt)):
            self.assertTrue(replay["replayed"])
            self.assertEqual(replay["completedPlan"], "lunch")
            self.assertEqual(replay["undo"], saved["undo"])
        self.assertEqual(self.budget()["mealCount"], 1)
        request = uuid4().hex
        self.assertTrue(self.revert(saved, requestId=request)["removed"])
        self.assertTrue(self.revert(saved, requestId=request)["replayed"])
        self.assertTrue(self.submit(packet)["changed"])
        self.assertEqual(self.budget()["mealCount"], 0)
        self.assertEqual(self.budget()["reserved"]["kcal"], 932)
        # No implicit selection on a later serving even with the same date and amounts.
        separate = self.save(self.rice(150))
        self.assertNotIn("completedPlan", separate)
        self.assertNotIn("undo", separate)
        self.assertEqual(self.budget()["reserved"]["kcal"], 932)

    def test_manual_choice_requires_same_food_no_photo_and_an_unambiguous_empty_slot(self):
        self.plan("lunch", 1, 200)
        mismatch = self.rice(150)
        mismatch["dishes"][0]["items"][0]["foodId"] = 2
        partial = self.rice(150)
        partial["dishes"].append(dict(name="待补", items=[]))
        photo = self.rice(150)
        photo["dishes"][0]["amountSource"] = "photo"
        for data in (mismatch, partial, photo, self.rice(150, "其他"), self.rice(150,"晚餐")):
            view = self.preview(data)
            self.assertNotIn("token", view.get("matchingPlan", {}))
            self.assertEqual(view["after"]["reserved"]["kcal"], 932)
            with self.assertRaises(ValueError):
                self.preview(dict(data, completeMealPlan="0"*64))
        self.assertEqual(self.preview(mismatch)["matchingPlan"]["kcal"], 232)
        item = self.save(mismatch)
        self.assertNotIn("token", self.preview(self.rice(150)).get("matchingPlan", {}))
        self.assertNotIn("matchingPlan", self.preview(self.rice(150), item))
        self.assertEqual(self.budget()["mealCount"], 1)
        self.assertEqual(self.budget()["reserved"]["kcal"], 932)

    def test_old_single_food_payload_cannot_downgrade_recipe_to_a_weighed_ingredient(self):
        # A whole recipe cannot be a raw ingredient. Weighing its mass
        # does not turn its reference composition into a measurement.
        recipe = dict(name="番茄炒蛋", amountSource="weighed", items=[dict(foodId=2000000037,grams=150)])
        data = dict(date=TODAY, name="午餐", dishes=[recipe])
        with self.assertRaises(ValueError):
            self.preview(data)
        with self.assertRaises(ValueError):
            self.submit(data)
        recipe.pop("items")
        recipe.update(referenceDishId=2000000037,portionGrams=150)
        checked = self.preview(data)
        self.assertTrue(checked["after"]["estimated"])
        item = self.save(data)
        self.assertEqual(self.budget()["status"], "estimated")
        self.save(self.rice(130), item)
        self.assertEqual(self.budget()["status"], "complete")

    def test_manual_choice_is_bound_to_offered_portion_day_profile_and_grant(self):
        packet, _ = self.manual_lunch()
        for change in (dict(completeMealPlan=True), dict(completeMealPlan=None), self.rice(151),
                       dict(name="晚餐"), dict(date=YESTERDAY)):
            with self.assertRaises(meal_changes.StaleMeal):
                self.submit(dict(packet, **change))
        for removed in ("journalVersion", "budgetRevision", "dayRevision", "requestId"):
            with self.assertRaises(ValueError):
                self.submit({k:v for k,v in packet.items() if k != removed})
        with self.db, self.assertRaises(meal_changes.StaleMeal):
            meal_changes.change(self.store, self.db, 1, "POST", None, packet)
        with self.db:
            self.db.execute("INSERT INTO diary_grant_stamps VALUES(2,?)", (uuid4().hex,))
        with self.assertRaises(meal_changes.StaleMeal):
            self.submit(packet)
        self.assertEqual(self.budget()["mealCount"], 0)
        self.assertEqual(self.budget()["reserved"]["kcal"], 932)

    def test_manual_choice_rechecks_reschedule_and_remote_completion_and_rolls_back_both(self):
        packet, _ = self.manual_lunch()
        with self.db:
            daily_tasks.update(self.db,2,TODAY,dict(task="lunch",clock="13:20"))
        with self.assertRaises(meal_changes.StaleMeal):
            self.submit(packet)
        meal = self.rice(150)
        match = self.preview(meal)["matchingPlan"]
        self.assertEqual(match["start"], "13:20")
        meal["completeMealPlan"] = match["token"]
        packet = self.payload(meal, self.preview(meal))
        with patch.object(meal_plans, "_complete", side_effect=ValueError("暂不能绑定")):
            with self.assertRaisesRegex(ValueError, "暂不能绑定"):
                self.submit(packet)
        self.assertEqual(self.budget()["mealCount"], 0)
        self.assertEqual(self.budget()["reserved"]["kcal"], 932)
        with self.db:
            daily_tasks.update(self.db,2,TODAY,dict(task="lunch",status="done"))
        with self.assertRaises(meal_changes.StaleMeal):
            self.submit(packet)
        self.assertNotIn("token", self.preview(self.rice(150)).get("matchingPlan",{}))
        with self.db:
            meal_plans.set_plan(self.db,2,TODAY,"lunch",dict(status="done", items=[dict(foodId=1, grams=200)]))
        with self.assertRaises(meal_changes.StaleMeal):
            self.submit(packet)
        self.assertNotIn("matchingPlan",self.preview(self.rice(150)))
        self.assertEqual(self.budget()["mealCount"], 0)
        self.assertEqual(self.budget()["reserved"]["kcal"], 700)

    def test_plan_undo_replayed_lost_response_preserves_preexisting_food_and_completion(self):
        existing = self.save(self.rice(90))
        with self.db:
            self.db.execute("INSERT INTO meal_days VALUES(2,?)", (TODAY,))
        data, view, saved = self.confirm_menu()
        self.assertTrue(data["extra"])
        self.assertNotIn("米饭", str(saved))
        self.assertFalse(self.budget()["completed"])
        self.assertEqual(self.budget()["mealCount"], 2)
        self.store = Store(self.store.path)
        replay = self.consume(data, view)
        self.assertTrue(replay["replayed"])
        self.assertEqual(replay["undo"], saved["undo"])
        key = uuid4().hex
        undone = self.revert(replay, requestId=key)
        self.assertIsNone(undone["revision"])
        self.assertTrue(self.revert(replay, requestId=key)["replayed"])
        with self.assertRaises(meal_changes.StaleMeal):
            self.revert(replay)
        with self.assertRaises(ValueError):
            self.consume(data, view)
        meal, = self.store.records(self.db, 2, "meals")
        self.assertEqual((meal["id"], meal["revision"]), (existing["id"], existing["revision"]))
        self.assertTrue(self.budget()["completed"])
        self.assertEqual(self.budget()["reserved"]["kcal"], 932)
        self.assertFalse(self.db.execute("SELECT 1 FROM meal_plan_undo").fetchone())
        with self.db:
            linked = meal_plans.change(self.store, self.db, 2, dict(date=TODAY, key="lunch",
                action="link", confirm=True, mealId=existing["id"], token=self.menu()["token"]))
        self.assertNotIn("undo", linked)
        self.assertEqual(self.budget()["mealCount"], 1)
        self.assertEqual(self.budget()["reserved"]["kcal"], 700)

    def test_plan_undo_is_bound_to_local_record_and_can_only_execute_once(self):
        data, view, result = self.confirm_menu()
        with self.assertRaises(ValueError):
            self.revert(result, uid=1)
        with self.assertRaises(ValueError):
            self.revert(result, undo=dict(result["undo"], date=YESTERDAY))
        with self.assertRaises(ValueError):
            self.revert(result, undo=dict(result["undo"], planMeal=True))
        with self.assertRaises(ValueError):
            self.revert(result, confirm=1)
        with patch.object(meal_changes, "time", return_value=meal_changes.time()+301):
            self.assertNotIn("undo", self.consume(data, view))
            with self.assertRaises(meal_changes.StaleMeal):
                self.revert(result)
        barrier = Barrier(2)
        def revert_one(_):
            with closing(self.store.connect()) as db, db:
                barrier.wait(timeout=5)
                try:
                    return meal_changes.change(self.store, db, 2, "UNDO", None,
                        dict(confirm=True, undo=result["undo"], requestId=uuid4().hex))["ok"]
                except meal_changes.StaleMeal:
                    return False
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sum(pool.map(revert_one, range(2))), 1)
        self.assertEqual(self.budget()["mealCount"], 0)
        self.assertEqual(self.budget()["reserved"]["kcal"], 932)
        new = self.save(self.rice(205))
        self.assertNotEqual(new["revision"], result["revision"])
        with self.assertRaises(meal_changes.StaleMeal):
            self.revert(result)
        self.assertEqual(self.budget()["mealCount"], 1)

    def test_plan_undo_does_not_cross_grant_sync_day_or_reminder_changes(self):
        data, view, result = self.confirm_menu()
        changes = (
            ("grant", "INSERT INTO diary_grant_stamps VALUES(2,?)", (uuid4().hex,)),
            ("head", "INSERT INTO diary_head VALUES(2,?,'meals',1,'hash','fixture')", (TODAY,)),
            ("pending", "INSERT INTO diary_outbox VALUES(2,'local',?,'{}')", (TODAY,)),
            ("linked", "INSERT INTO diary_identity VALUES(2,'meal',?,?)", (str(result["id"]), uuid4().hex)),
            ("day", "INSERT INTO meal_days VALUES(2,?)", (TODAY,)),
            ("reminder", "INSERT INTO reminder_state VALUES(2,?,'lunch','12:00','later')", (TODAY,)),
            ("detach", "UPDATE meal_plan_links SET receipt=NULL WHERE meal_id=?", (result["id"],)),
        )
        for name, sql, fields in changes:
            with self.subTest(name=name), self.assertRaises(meal_changes.StaleMeal), self.db:
                # Rollback also restores the base fixture for the next isolated check.
                self.db.execute(sql, fields)
                self.revert(result)
        with self.assertRaises(meal_changes.StaleMeal), self.db:
            daily_tasks.update(self.db, 2, TODAY, dict(task="lunch", clock="13:20"))
            daily_tasks.update(self.db, 2, TODAY, dict(task="lunch", clock=None))
            self.assertNotIn("undo", meal_plans.change(self.store, self.db, 2, dict(data, action="eat",
                confirm=True, previewId=view["previewId"])))
            self.revert(result)
        with self.assertRaises(meal_changes.StaleMeal), self.db:
            schedule.save(self.db, 2, dict(notifyMeal=True))
            self.revert(result)
        self.save(self.rice(150), result)
        with self.assertRaises(meal_changes.StaleMeal):
            self.revert(result)
        self.assertNotIn("undo", self.consume(data, view))
        self.assertEqual(self.budget()["actual"]["kcal"], 174)

    def test_plan_undo_is_not_exposed_for_pending_exchange_or_legacy_call(self):
        with self.db:
            self.db.execute("INSERT INTO diary_outbox VALUES(2,'local',?,'{}')", (TODAY,))
        data, view, saved = self.confirm_menu()
        self.assertNotIn("undo", saved)
        with self.db:
            self.db.execute("DELETE FROM diary_outbox WHERE user_id=2")
        self.assertNotIn("undo", self.consume(data, view))
        with self.db:
            legacy = meal_plans.change(self.store, self.db, 2,
                dict(self.menu("dinner"), action="eat", confirm=True))
        self.assertNotIn("undo", legacy)

    def test_plan_undo_before_exchange_is_local_only_after_handoff_never_deletes(self):
        from backend import diary_auto
        from test_diary_auto import Journal, ORIGIN

        grant = diary_auto.new_grant(ORIGIN, YESTERDAY, ["meals"])
        peer = Journal(grant)
        with self.db:
            config = diary_auto.bind(self.db, grant, peer.policy)
        def cycle(transport=peer):
            return diary_auto.Cycle(self.store, config, transport).run()
        self.plan("lunch", 1, 200)
        cycle()
        self.assertEqual(peer.records()["records"]["menu", "lunch"]["status"], "planned")
        _, _, result = self.confirm_menu()
        self.revert(result)
        self.assertEqual(cycle()["outgoing"], 0)
        self.assertEqual(peer.records()["records"]["menu", "lunch"]["status"], "planned")
        data, view, result = self.confirm_menu()
        def lost(q):
            answer = peer(q)
            if q["action"] == "upload":
                raise diary_auto.LinkError("合成回执丢失")
            return answer
        with self.assertRaises(diary_auto.LinkError):
            cycle(lost)
        with self.assertRaises(meal_changes.StaleMeal):
            self.revert(result)
        self.assertNotIn("undo", self.consume(data, view))
        cycle()
        with self.assertRaises(meal_changes.StaleMeal):
            self.revert(result)
        self.assertEqual(peer.records()["records"]["menu", "lunch"]["status"], "done")
        meal, = [v for (kind,_),v in peer.records()["records"].items() if kind=="meal"]
        self.assertEqual(meal["dishes"][0]["amountSource"], "estimate")
        self.assertNotIn("planMeal", str(meal))
        self.assertEqual(self.budget()["mealCount"], 1)
        self.assertEqual(cycle()["outgoing"], 0)

    def test_plan_undo_cannot_erase_an_independent_completed_lunch(self):
        from backend import diary_auto
        from test_diary_auto import Journal, ORIGIN

        grant = diary_auto.new_grant(ORIGIN, YESTERDAY, ["meals"])
        peer = Journal(grant)
        with self.db:
            config = diary_auto.bind(self.db, grant, peer.policy)
        def cycle(**fields):
            return diary_auto.Cycle(self.store, config, peer, **fields).run()
        self.plan("lunch", 1, 200)
        cycle()
        _, _, saved = self.confirm_menu()
        peer.change("menu", "lunch", dict(items=[dict(foodId=1, grams=200)], status="done"))
        peer.change("meal", "another-lunch", dict(slot="午餐", dishes=[
            dict(name="米饭", portionGrams=150, items=[dict(foodId=1, grams=150)])]))
        conflict, = cycle()["conflicts"]
        self.assertEqual(conflict["action"], "overlap")
        with self.assertRaises(meal_changes.StaleMeal):
            self.revert(saved)
        cycle(choices={conflict["token"]:"cloud"})
        with self.assertRaises(meal_changes.StaleMeal):
            self.revert(saved)
        self.assertEqual(self.budget()["mealCount"], 1)
        self.assertEqual(self.budget()["actual"]["kcal"], 174)
        self.assertEqual(self.budget()["reserved"]["kcal"], 700)
        self.assertEqual(cycle()["outgoing"], 0)
        rows = peer.records()["records"]
        self.assertEqual(rows["menu","lunch"]["status"], "done")
        self.assertEqual(rows["meal","another-lunch"]["dishes"][0]["portionGrams"], 150)

    def lunch_alert(self):
        self.plan("lunch", 1, 200)
        with self.db:
            schedule.save(self.db, 2, dict(notifyMeal=True))
        return datetime.fromisoformat(TODAY+"T12:00")

    def claim(self, at):
        with self.db:
            return reminders.claim(self.store, self.db, 2, at, "test")

    def test_plan_undo_snoozed_lunch_alert_returns_once_without_repeating_acceptance(self):
        now = self.lunch_alert()
        first = self.claim(now)
        with self.db:
            reminders.change(self.store, self.db, 2, dict(first, action="later"), now)
        _, _, saved = self.confirm_menu()
        self.assertIsNone(self.claim(now+timedelta(minutes=1)))
        key = uuid4().hex
        self.revert(saved, requestId=key)
        self.assertTrue(self.revert(saved, requestId=key)["replayed"])
        self.assertIsNone(self.claim(now+timedelta(minutes=2)))
        later = now+timedelta(minutes=10)
        second = self.claim(later)
        self.assertIsNotNone(second)
        self.assertEqual(second["task"], "lunch")
        self.assertIsNone(self.claim(later))
        with self.db:
            reminders.receipt(self.store, self.db, 2, dict(second, outcome="accepted"), later)
        _, _, again = self.confirm_menu()
        self.revert(again)
        self.assertIsNone(self.claim(later+timedelta(minutes=1)))

    def test_plan_undo_keeps_missed_lunch_silent_and_rejects_next_local_day(self):
        now = self.lunch_alert()+timedelta(minutes=1)
        with self.db:
            for muted in (True, False):
                reminders.mute(self.db, 2, dict(date=TODAY, muted=muted), now)
        self.assertIsNone(self.claim(now))
        data, view, saved = self.confirm_menu()
        with patch.object(meal_changes, "date") as clock:
            clock.today.return_value = date.today()+timedelta(days=1)
            self.assertNotIn("undo", self.consume(data, view))
            with self.assertRaises(meal_changes.StaleMeal):
                self.revert(saved)
        self.assertEqual(self.budget()["mealCount"], 1)
        self.revert(saved)
        self.assertIsNone(self.claim(now+timedelta(minutes=1)))

    def test_half_rice_preview_is_read_only_releases_just_lunch_and_replays(self):
        self.plan("lunch", 1, 200)
        self.assertEqual([p["key"] for p in meal_plans.display(self.db, 2)], ["lunch", "dinner"])
        item = self.menu()
        before = self.db.total_changes
        preview = meal_plans.preview(self.store, self.db, 2, item)
        self.assertEqual(preview["totals"]["kcal"], 116)
        self.assertEqual(preview["dayPreview"]["released"]["totals"]["kcal"], 232)
        self.assertEqual(preview["dayPreview"]["planNames"], ["晚餐"])
        self.assertEqual(preview["dayPreview"]["after"]["available"]["kcal"], 1384)
        self.assertEqual(self.db.total_changes, before)
        self.compare(preview["dayPreview"]["before"], self.budget())
        with self.assertRaises(meal_changes.StaleMeal):
            self.consume(self.menu(grams=150), preview)
        first = self.consume(item, preview)
        self.assertEqual(first["id"], self.consume(item, preview)["id"])
        self.compare(preview["dayPreview"]["after"], self.budget())
        self.assertEqual(len(self.store.records(self.db, 2, "meals")), 1)
        self.assertIsNone(self.store.records(self.db, 2, "meals")[0]["dishes"][0]["amountSource"])

    def test_explicit_estimate_stays_with_the_portion_not_the_plan(self):
        plan = [dict(foodId=1, grams=200), dict(foodId=2, grams=100)]
        with self.db:
            meal_plans.set_plan(self.db, 2, TODAY, "lunch", dict(status="planned", items=plan))
        old = self.menu()
        data = dict(old, items=[dict(old["items"][0], amountSource="estimate"), old["items"][1]])
        changes = self.db.total_changes
        for bad in ("weighed", "photo", "recipe", "label", False, None, [], {}):
            with self.subTest(source=bad), self.assertRaises(ValueError):
                meal_plans.preview(self.store, self.db, 2,
                    dict(data, items=[dict(data["items"][0], amountSource=bad), data["items"][1]]))
        with self.assertRaises(ValueError):
            meal_plans.validate("lunch", dict(status="planned", items=data["items"]))
        preview = meal_plans.preview(self.store, self.db, 2, data)
        self.assertTrue(preview["dayPreview"]["after"]["estimated"])
        self.assertFalse(meal_plans.preview(self.store, self.db, 2, old)["dayPreview"]["after"]["estimated"])
        self.assertEqual(self.db.total_changes, changes)
        with self.assertRaises(meal_changes.StaleMeal):
            self.consume(old, preview)
        with self.assertRaises(ValueError), self.db:
            meal_plans.change(self.store, self.db, 2, dict(data, confirm=True, action="eat"))
        result = self.consume(data, preview)
        self.assertEqual(self.consume(data, preview)["revision"], result["revision"])
        self.compare(preview["dayPreview"]["after"], self.budget())
        self.assertEqual(self.budget()["status"], "estimated")
        with self.db:
            meals, hidden = diary_records.collect(self.store, self.db, 2, TODAY, TODAY, ["meals"], False)
        self.assertFalse(hidden)
        self.assertEqual(meals[TODAY]["menu","lunch"], dict(items=plan, status="done"))
        meal, = [v for (kind,_),v in meals[TODAY].items() if kind=="meal"]
        self.assertEqual(meal["dishes"][0]["amountSource"], "estimate")
        self.assertNotIn("amountSource", meal["dishes"][0]["items"][0])
        self.assertNotIn("amountSource", meal["dishes"][1])
        self.assertEqual(diary_records.checked_meal(meal,TODAY)["dishes"],meal["dishes"])
        with self.assertRaises(ValueError):
            self.consume(old,preview)

    def test_estimate_does_not_follow_the_same_plan_to_another_day_or_grant(self):
        self.plan("lunch", 1, 200)
        with self.db:
            meal_plans.set_plan(self.db, 2, YESTERDAY, "lunch",
                                dict(status="planned", items=[dict(foodId=1, grams=200)]))

        def request(day):
            plan = next(p for p in meal_plans.display(self.db, 2) if p["date"] == day and p["key"] == "lunch")
            return dict(date=day, key="lunch", token=plan["token"],
                        items=[dict(foodId=1, grams=100, amountSource="estimate")])

        today = request(TODAY)
        preview = meal_plans.preview(self.store, self.db, 2, today)
        with self.assertRaises(meal_changes.StaleMeal):
            self.consume(request(YESTERDAY), preview)
        with self.db:
            self.db.execute("INSERT INTO diary_grant_stamps VALUES(2,?)", (uuid4().hex,))
        with self.assertRaises(ValueError):
            meal_plans.preview(self.store, self.db, 2, today)
        with self.assertRaises(ValueError):
            self.consume(today, preview)
        self.assertEqual(self.budget()["mealCount"], 0)
        fresh = request(TODAY)
        verified = meal_plans.preview(self.store, self.db, 2, fresh)
        saved = self.consume(fresh, verified)
        self.assertEqual(self.consume(fresh, verified)["revision"], saved["revision"])
        with self.db:
            self.db.execute("UPDATE diary_grant_stamps SET version=? WHERE user_id=2", (uuid4().hex,))
        with self.assertRaises(ValueError):
            self.consume(fresh, verified)
        self.assertEqual(self.budget()["mealCount"], 1)
        self.assertTrue(self.budget()["estimated"])
        self.assertEqual(self.budget(YESTERDAY)["mealCount"], 0)
        self.assertEqual(self.budget(YESTERDAY)["reserved"]["kcal"], 232)

    def test_menu_preview_rechecks_preferences_targets_and_authority(self):
        self.plan("lunch", 2000000037, 200)
        item = self.menu()
        preview = meal_plans.preview(self.store, self.db, 2, item)
        with self.db:
            diary_records.apply_profile(self.store, self.db, 2, dict(allergens=["蛋类"]))
        with self.assertRaises(meal_changes.StaleMeal):
            self.consume(item, preview)
        changed = meal_plans.preview(self.store, self.db, 2, item)
        self.assertEqual(changed["planExclusions"], ["蛋类"])
        with self.db:
            diary_records.apply_targets(self.store, self.db, 2, TODAY,
                                        dict(kcal=2100, protein=140, carbs=270, fat=70))
        with self.assertRaises(meal_changes.StaleMeal):
            self.consume(item, changed)
        for wrong in (dict(items=[dict(foodId=1, grams=100)]), dict(items=[]),
                      dict(confirmed=True), dict(extra=True), dict(extra=1), dict(date=YESTERDAY)):
            with self.assertRaises(ValueError):
                meal_plans.preview(self.store, self.db, 2, dict(item, **wrong))
        with self.assertRaises(ValueError):
            meal_plans.preview(self.store, self.db, 1, item)
        self.assertEqual(self.budget()["mealCount"], 0)
        final = meal_plans.preview(self.store, self.db, 2, item)
        self.consume(item, final)
        self.compare(final["dayPreview"]["after"], self.budget())

    def test_menu_duplicate_needs_explicit_extra_even_in_preview(self):
        self.plan("lunch", 1, 200)
        first = self.menu()
        preview = meal_plans.preview(self.store, self.db, 2, first)
        self.save(self.rice(150))
        with self.assertRaises(ValueError):
            self.consume(first, preview)
        with self.assertRaises(ValueError):
            meal_plans.preview(self.store, self.db, 2, first)
        extra = self.menu()
        self.assertTrue(extra["extra"])
        with self.assertRaisesRegex(ValueError, "关联"):
            meal_plans.preview(self.store, self.db, 2, dict(extra, extra=False))
        more = meal_plans.preview(self.store, self.db, 2, extra)
        self.assertEqual(more["dayPreview"]["after"]["known"]["kcal"], 290)
        self.consume(extra, more)
        self.compare(more["dayPreview"]["after"], self.budget())

    def test_manual_add_edit_and_substitution_of_a_linked_meal(self):
        self.plan("lunch", 1, 200)
        saved = self.save(self.rice(200))
        self.assertEqual(self.budget()["reserved"]["kcal"], 932)
        plan = next(p for p in meal_plans.display(self.db,2) if p["key"] == "lunch")
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            meal_plans.change(self.store, self.db, 2, dict(action="link", key="lunch", token=plan["token"],
                              date=TODAY, confirm=True, mealId=saved["id"]))
        saved = self.save(self.rice(150), saved)
        self.assertEqual(self.budget()["reserved"]["kcal"], 700)
        self.assertEqual(self.budget()["available"]["kcal"], 1326)
        # Replacing the only dish detaches the old plan. A preview cannot spend its returned reserve.
        food = dict(date=TODAY, name="午餐", dishes=[dict(name="新菜", items=[dict(foodId=2, grams=80)])])
        self.save(food, saved)
        self.assertEqual(self.budget()["reserved"]["kcal"], 932)

    def test_missing_meal_never_converts_a_lower_bound_to_exact_allowance(self):
        partial = self.rice(150)
        partial["dishes"].append(dict(name="还没补全的菜",items=[]))
        self.save(partial)
        view = self.preview(self.rice(100))
        self.assertEqual(view["after"]["known"]["kcal"], 290)
        self.assertIsNone(view["after"]["remaining"]["kcal"])
        self.assertIsNone(view["after"]["available"]["protein"])
        self.assertEqual(view["after"]["reserved"]["kcal"], 700)

    def test_budget_precondition_is_local_to_its_day_and_supports_replay(self):
        body = self.rice(125)
        first = self.preview(body)
        stale = self.payload(body, first)
        with self.db:
            diary_records.apply_targets(self.store, self.db, 2, TODAY, dict(kcal=2300))
        self.assertEqual(self.preview(body)["revision"], first["revision"])
        with self.assertRaises(meal_changes.StaleMeal):
            self.submit(stale)
        view = self.preview(body)
        packet = self.payload(body, view)
        with self.db:
            self.store.write(self.db, 2, "profile", "PUT", None, dict(trainingDays=2))
            self.store.write(self.db, 2, "meals", "POST", None, dict(self.rice(160), date=YESTERDAY))
        saved = self.submit(packet)
        self.compare(view["after"], self.budget())
        self.plan("dinner", 1, 300)
        replay = self.submit(packet)
        self.assertTrue(replay["replayed"])
        self.assertEqual(replay["id"], saved["id"])
        self.assertEqual(self.budget()["mealCount"], 1)

    def test_photo_completion_releases_only_its_plan_and_confirm_rechecks(self):
        self.plan("snack", 1, 200)
        self.save(self.rice(80, "早餐"))
        data = self.photo()
        with self.db:
            self.db.execute("INSERT INTO meal_days VALUES(2,?)", (TODAY,))
        old = self.db.total_changes
        quoted = meal_photo_review.preview(self.store, self.db, 2, data)
        self.assertEqual(self.db.total_changes, old)
        self.assertEqual(quoted["dayPreview"]["before"]["reserved"]["kcal"], 932)
        self.assertEqual(quoted["dayPreview"]["after"]["reserved"]["kcal"], 232)
        self.assertEqual(quoted["dayPreview"]["released"]["name"], "晚餐")
        packet = dict(data, requestId=uuid4().hex, journalVersion=diary_guard.journal_version(self.db,2),
                      previewId=quoted["previewId"], planToken=quoted["plan"]["token"], syncPhotoMeal=False)
        with self.assertRaises(meal_changes.StaleMeal):
            self.submit(dict(packet, planToken="invalid"), photo=True)
        self.submit(packet, photo=True)
        self.compare(quoted["dayPreview"]["after"], self.budget())
        self.assertTrue(self.submit(packet, photo=True)["replayed"])
        self.assertEqual(self.budget()["mealCount"], 2)
        self.assertFalse(self.budget()["completed"])

    def local_photo(self):
        data = self.photo()
        preview = meal_photo_review.preview(self.store, self.db, 2, data)
        return dict(data, requestId=uuid4().hex, journalVersion=diary_guard.journal_version(self.db, 2),
                    previewId=preview["previewId"], planToken=preview["plan"]["token"], syncPhotoMeal=False)

    def test_local_photo_plan_undo_replays_once_and_preserves_a_private_breakdown(self):
        from backend import mealmedia
        with self.db:
            mealmedia.set_consent(self.db,2,True)
            image=mealmedia.save(self.db,2,TODAY,"image/jpeg",b"\xff\xd8\xffsynthetic plate\xff\xd9")
        self.save(self.rice(140, "早餐"))
        with self.db:
            self.db.execute("INSERT INTO meal_days VALUES(2,?)", (TODAY,))
        before = self.budget()
        packet = self.local_photo()
        saved = self.submit(packet, photo=True)
        self.assertEqual(set(saved["undo"]), {"date", "key", "planMeal", "receipt"})
        self.assertEqual(saved["undo"]["key"], "dinner")
        self.assertEqual(saved["completedPlan"], "dinner")
        self.assertEqual(self.db.execute("SELECT receipt FROM meal_plan_links WHERE meal_id=?",
                         (saved["id"],)).fetchone()[0], "photo:"+saved["revision"])
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM meal_photo_parts").fetchone()[0], 1)
        receipt = {k:packet[k] for k in ("requestId","journalVersion")}
        for replay in (self.submit(packet, photo=True),meal_changes.check_receipt(self.db,2,receipt)):
            self.assertTrue(replay["replayed"])
            self.assertEqual(replay["undo"], saved["undo"])
            self.assertEqual(replay["completedPlan"], "dinner")
        with self.db:
            visible, hidden = diary_records.collect(self.store,self.db,2,TODAY,TODAY,["meals"],False)
        self.assertIn((TODAY,"menu","dinner"),hidden)
        self.assertNotIn(("menu","dinner"),visible.get(TODAY,{}))
        self.assertNotIn("临时合成菜", repr(visible))
        self.assertNotIn(saved["undo"]["receipt"],repr(visible))
        request = uuid4().hex
        self.assertTrue(self.revert(saved,requestId=request)["removed"])
        self.assertTrue(self.revert(saved,requestId=request)["replayed"])
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM meal_photo_parts").fetchone()[0], 0)
        self.assertEqual(mealmedia.list_images(self.db,2),[dict(date=TODAY,id=image)])
        self.assertEqual(self.budget(),before)
        self.assertTrue(self.submit(packet,photo=True)["changed"])
        self.assertNotIn("undo",meal_changes.check_receipt(self.db,2,receipt))
        # SQLite may reuse an id after undo. An old receipt cannot touch its replacement.
        new = self.submit(self.local_photo(),photo=True)
        self.assertNotEqual(new["revision"],saved["revision"])
        with self.assertRaises(meal_changes.StaleMeal):
            self.revert(saved)
        self.assertNotIn("undo",self.submit(packet,photo=True))
        self.assertEqual(self.budget()["mealCount"], 2)

    def test_local_photo_undo_stops_after_grant_revision_handoff_delete_or_restore(self):
        packet = self.local_photo()
        saved = self.submit(packet,photo=True)
        self.assertIn("undo",saved)
        with self.assertRaises(meal_changes.StaleMeal):
            self.revert(saved,uid=1)
        with self.assertRaises(meal_changes.StaleMeal),self.db:
            self.db.execute("INSERT INTO diary_grant_stamps VALUES(2,?)", (uuid4().hex,))
            self.revert(saved)
        with self.assertRaises(meal_changes.StaleMeal),self.db:
            diary_records.collect(self.store,self.db,2,TODAY,TODAY,["meals"],True)
            receipt = {k:packet[k] for k in ("requestId","journalVersion")}
            self.assertNotIn("undo",meal_changes.check_receipt(self.db,2,receipt))
            self.revert(saved)
        with self.db:
            removed=meal_changes.change(self.store,self.db,2,"DELETE",saved["id"],
                                         dict(requestId=uuid4().hex,revision=saved["revision"]))
        self.revert(removed)
        self.assertEqual(self.budget()["mealCount"],1)
        self.assertEqual(self.budget()["reserved"]["kcal"],0)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM meal_photo_parts").fetchone()[0], 1)
        self.assertNotIn("undo",self.submit(packet,photo=True))
        with self.assertRaises(meal_changes.StaleMeal):
            self.revert(saved)

    def test_single_use_photo_approval_never_replays_as_local_undo(self):
        from backend import diary_auto
        from test_diary_photo_dispatch import Site, ORIGIN
        grant = diary_auto.new_grant(ORIGIN,TODAY,["meals"])
        peer = Site(grant)
        peer.features["photoMealTask"]="explicit/1"
        with self.db:
            cfg = diary_auto.bind(self.db,grant,peer.policy)
        diary_auto.Cycle(self.store,cfg,peer).run()
        packet = dict(self.local_photo(),syncPhotoMeal=True)
        saved = self.submit(packet,photo=True)
        self.assertTrue(saved["photoQueued"])
        self.assertNotIn("undo",saved)
        self.assertNotIn("undo",self.submit(packet,photo=True))
        self.assertFalse(self.db.execute("SELECT 1 FROM meal_plan_undo").fetchone())
        self.assertFalse(peer.sent)
        with self.assertRaises(meal_changes.StaleMeal):
            self.submit(dict(packet,syncPhotoMeal=False),photo=True)

    def test_extra_same_slot_photo_cannot_release_unrelated_plan(self):
        self.save(self.rice(200, "晚餐"))
        data = self.photo()
        quote = meal_photo_review.preview(self.store, self.db, 2, data)
        self.assertTrue(quote["collision"])
        self.assertNotIn("plan", quote)
        self.assertEqual(quote["dayPreview"]["after"]["reserved"]["kcal"], 700)
        packet = dict(data, requestId=uuid4().hex, journalVersion=diary_guard.journal_version(self.db,2),
                      previewId=quote["previewId"], syncPhotoMeal=False)
        with self.assertRaises(meal_changes.StaleMeal):
            self.submit(packet, photo=True)
        self.submit(dict(packet, extraMeal=True), photo=True)
        self.compare(quote["dayPreview"]["after"], self.budget())

    def test_moved_slot_invalidates_only_its_uncommitted_photo_and_plan(self):
        self.plan("lunch", 1, 200)
        data, lunch, dinner = self.photo(), self.menu(), self.menu("dinner")
        photo = meal_photo_review.preview(self.store, self.db, 2, data)
        keep = meal_plans.preview(self.store, self.db, 2, lunch)
        moved = meal_plans.preview(self.store, self.db, 2, dinner)
        packet = dict(data, requestId=uuid4().hex, journalVersion=diary_guard.journal_version(self.db,2),
                      previewId=photo["previewId"], planToken=photo["plan"]["token"], syncPhotoMeal=False)
        before = self.budget()
        with self.db:
            daily_tasks.update(self.db, 2, TODAY, dict(task="dinner", clock="21:10"))
        with self.assertRaises(meal_changes.StaleMeal):
            self.submit(packet, photo=True)
        with self.assertRaises(meal_changes.StaleMeal):
            self.consume(dinner, moved)
        with self.assertRaises(meal_changes.StaleMeal):
            meal_plans.preview(self.store, self.db, 2, dinner)
        now = meal_photo_review.preview(self.store, self.db, 2, data)
        self.assertEqual(now["plan"]["start"], "21:10")
        self.assertEqual(self.budget(), before)
        self.consume(lunch, keep)
        self.assertEqual(self.budget()["reserved"]["kcal"], 700)
        self.assertEqual(self.budget()["mealCount"], 1)

    def test_removed_or_replaced_plan_reports_a_conflict_before_testing_old_portions(self):
        dinner = self.menu("dinner")
        view = meal_plans.preview(self.store, self.db, 2, dinner)
        for menu in (None, dict(status="planned", items=[dict(foodId=1, grams=120)])):
            with self.db:
                meal_plans.set_plan(self.db, 2, TODAY, "dinner", menu)
            with self.assertRaises(meal_changes.StaleMeal):
                self.consume(dinner, view)
            with self.assertRaises(meal_changes.StaleMeal):
                meal_plans.preview(self.store, self.db, 2, dinner)
            self.assertEqual(self.budget()["mealCount"], 0)

    def test_move_previews_both_days_and_binds_previous_day_until_confirmation(self):
        self.plan("lunch", 1, 160)
        original = self.save(self.rice(120))
        plan = next(p for p in meal_plans.display(self.db, 2) if p["key"] == "lunch")
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            meal_plans.change(self.store, self.db, 2, dict(action="link", key="lunch", token=plan["token"],
                              date=TODAY, confirm=True, mealId=original["id"]))
            meal_plans.set_plan(self.db, 2, YESTERDAY, "lunch",
                                dict(status="planned",items=[dict(foodId=1, grams=100)]))
        moved = dict(self.rice(150), date=YESTERDAY)
        estimate = self.preview(moved, original)
        self.assertEqual(estimate["previous"]["date"], TODAY)
        self.compare(estimate["previous"]["before"], self.budget())
        self.assertEqual(estimate["previous"]["reopened"], "午餐")
        self.assertIsNone(estimate["previous"]["after"]["known"]["kcal"])
        self.assertEqual(estimate["previous"]["after"]["reserved"]["kcal"], 885.6)
        self.assertEqual(estimate["after"]["reserved"]["kcal"], 116)
        self.assertEqual(estimate["after"]["available"]["kcal"], 1910)
        packet = self.payload(moved, estimate, original)
        self.plan("snack", 1, 200)
        with self.assertRaises(meal_changes.StaleMeal):
            self.submit(packet, original["id"])
        self.assertEqual(self.budget()["mealCount"], 1)
        self.assertEqual(self.budget(YESTERDAY)["mealCount"], 0)
        refreshed = self.preview(moved, original)
        self.assertEqual(refreshed["revision"], estimate["revision"])
        self.assertNotEqual(refreshed["budgetRevision"], estimate["budgetRevision"])
        changed = self.submit(self.payload(moved, refreshed, original), original["id"])
        self.compare(refreshed["previous"]["after"], self.budget())
        self.compare(refreshed["after"], self.budget(YESTERDAY))
        with self.db:
            meal_changes.change(self.store, self.db, 2, "UNDO", None, dict(
                requestId=uuid4().hex, journalVersion=diary_guard.journal_version(self.db, 2),
                confirm=True, undo=changed["undo"]))
        self.compare(refreshed["previous"]["before"], self.budget())
        self.compare(refreshed["before"], self.budget(YESTERDAY))

    def test_preview_wont_offer_a_move_or_source_change_that_cannot_be_saved(self):
        fields = dict(date=TODAY, name="午餐", dishes=[dict(name="合成估算", items=[])],
                      labelValues=dict(kcal=260, protein=12), labelSource="照片估算")
        original = self.save(fields)
        with self.db:
            self.db.execute("INSERT INTO diary_identity VALUES(2,'meal',?,?)", (str(original["id"]), uuid4().hex))
        changes = self.db.total_changes
        with self.assertRaisesRegex(meal_changes.StaleMeal, "跨日"):
            self.preview(dict(fields, date=YESTERDAY), original)
        with self.assertRaisesRegex(ValueError, "保留照片估算来源"):
            self.preview(dict(fields, labelSource="实测"), original)
        with self.assertRaisesRegex(ValueError, "保留照片估算来源"):
            self.preview(self.rice(120), original)
        corrected = self.preview(dict(fields, labelValues=dict(kcal=255)), original)
        self.assertEqual(corrected["after"]["known"]["kcal"], 255)
        self.assertTrue(corrected["after"]["estimated"])
        self.assertEqual(self.db.total_changes, changes)

    def test_nutrition_label_zero_has_budget_and_missing_macros_do_not(self):
        fields = dict(date=TODAY, name="午餐", dishes=[dict(name="样例饮料",items=[])],
                      labelValues=dict(kcal=0, fat=0), labelSource="实测")
        first = self.save(fields)
        self.assertEqual(self.budget()["available"]["kcal"], 1500)
        self.assertIsNone(self.budget()["available"]["protein"])
        changed = dict(fields, labelValues=dict(kcal=83.5, protein=5.4))
        self.save(changed, first)
        self.assertEqual(self.budget()["available"]["kcal"], 1416.5)
        self.assertEqual(self.budget()["available"]["protein"], 11.4)
        self.assertIsNone(self.budget()["available"]["fat"])
        for invalid in (dict(labelValues=dict(kcal=True)), dict(labelSource="未知"),
                        dict(dishes=self.rice(50)["dishes"]),dict(labelValues=dict(kcal=30, fat=-1))):
            with self.assertRaises(ValueError):
                self.preview(dict(fields, **invalid))
