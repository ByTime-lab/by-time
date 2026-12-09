from contextlib import closing
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from backend import modelservice, training_plan_model, training_planner
from backend.store import Store


class TrainingPlanModelTests(TestCase):
    def setUp(self):
        temporary = self.enterContext(TemporaryDirectory())
        self.store = Store(Path(temporary) / "planner.sqlite")
        self.db = self.enterContext(closing(self.store.connect()))
        self.date = date.today().isoformat()
        self.store.write(self.db, 2, "profile", "PUT", None, {
            "name":"本地测试姓名", "weight":82, "trainingDays":2, "goals":["提升力量"],
            "trainingPlanner":{"goal":"max-strength", "split":"full-body"},
        })
        self.store.write(self.db, 2, "workouts", "POST", None, {
            "date":self.date, "exerciseId":27, "sets":2, "reps":8, "effort":8, "done":True,
            "notes":"本机私人备注", "pain":"本机私人不适描述",
        })
        self.store.write(self.db, 2, "metrics", "POST", None, {"date":self.date,"sleep":5.5})
        modelservice.update(self.db, 2, {"baseUrl":"http://127.0.0.1:3456/v1", "model":"plan-test"})

    def bound(self):
        state = self.store.state(self.db, 2, self.date)
        return training_plan_model.preview(self.db, 2, self.date, training_planner.recommend(state,self.date))

    def test_preview_binds_exact_destination_and_summary_without_upload(self):
        with patch.object(modelservice,"complete_text") as call:
            preview = self.bound()
            call.assert_not_called()
            self.assertTrue(preview["destination"]["configured"])
            for hidden in ("本地测试姓名", "本机私人备注", "本机私人不适描述", "82"):
                self.assertNotIn(hidden,preview["outboundSummary"])
            self.assertIn("5.5",preview["outboundSummary"])
            for confirm, token in ((False,preview["previewToken"]),(True,"stale")):
                with self.assertRaises(ValueError):
                    training_plan_model.generate(preview["_connection"],{"confirm":confirm,"previewToken":token},preview)
            modelservice.update(self.db,2,{"baseUrl":"http://127.0.0.1:9876/v1","model":"plan-test"})
            moved = self.bound()
            with self.assertRaises(ValueError):
                training_plan_model.generate(moved["_connection"],{"confirm":True,"previewToken":preview["previewToken"]},moved)
            call.assert_not_called()

    def test_confirmed_draft_uses_existing_rows_and_never_saves(self):
        preview = self.bound()
        original = self.store.records(self.db,2,"workouts")
        with patch.object(modelservice,"complete_text",return_value='{"goalId":"power","goalReason":"目标明确","choices":[{"candidate":1,"sets":1}]}') as call:
            result = training_plan_model.generate(preview["_connection"],{"confirm":True,"previewToken":preview["previewToken"]},preview)
            self.assertEqual(call.call_args.args[1][-1]["content"],preview["outboundSummary"])
        self.assertEqual(result["goalId"],"power")
        self.assertEqual(result["workouts"],[{**preview["_candidates"][0],"sets":1}])
        self.assertEqual(original,self.store.records(self.db,2,"workouts"))
        self.assertEqual(self.store.read_profile(self.db,2)["trainingPlanner"]["goal"],"max-strength")

    def test_rejects_out_of_scope_index_new_goal_and_increased_dose(self):
        preview = self.bound()
        for answer in ('{"goalId":"unknown","choices":[]}', '{"choices":[{"candidate":0,"sets":1}]}',
                       '{"choices":[{"candidate":1,"sets":99}]}',
                       '{"choices":[{"candidate":1,"sets":1},{"candidate":1,"sets":1}]}'):
            with self.subTest(answer=answer), self.assertRaises(ValueError):
                training_plan_model.parse_answer(answer,preview)
