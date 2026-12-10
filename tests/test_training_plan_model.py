from contextlib import closing
from datetime import date
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from backend import modelservice, training_engine, training_plan_model, training_planner
from backend.store import Store


class TrainingPlanModelTests(TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {training_engine.PORT_ENV: ""}))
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
        return training_plan_model.preview(self.db, 2, self.date, training_planner.recommend(state,self.date), state)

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

    def test_private_engine_uses_only_bound_numerical_inputs_and_keeps_draft_read_only(self):
        with patch.dict(os.environ, {training_engine.PORT_ENV: "8776"}), \
                patch.object(modelservice, "complete_text") as external, \
                patch.object(training_engine, "recommendation",
                             return_value='{"choices":[{"candidate":1,"sets":1}]}') as local:
            before = self.db.total_changes
            bound = self.bound()
            self.assertEqual(bound["destination"]["kind"], "local-training")
            self.assertEqual(bound["destination"]["baseUrl"], "http://127.0.0.1:8776")
            self.assertIn("呼吸频率（次／分钟） 暂无", bound["outboundSummary"])
            for text in ("本地测试姓名", "本机私人备注", "本机私人不适描述"):
                self.assertNotIn(text, str(bound))
            local.assert_not_called()
            external.assert_not_called()
            with self.assertRaisesRegex(ValueError, "重新核对"):
                training_plan_model.generate(None, {"confirm": True, "previewToken": "wrong"}, bound)
            local.assert_not_called()
            result = training_plan_model.generate(None, {"confirm": True, "previewToken": bound["previewToken"]}, bound)
            port, body = local.call_args.args
            self.assertEqual(port, 8776)
            self.assertEqual(set(body), {"schemaVersion", "goals", "candidates", "signals"})
            self.assertIsNone(body["signals"]["energyAdequacy"])
            self.assertIsNone(body["signals"]["respiratoryRate"])
            self.assertEqual(len(result["workouts"]), 1)
            self.assertEqual(self.db.total_changes, before)
            external.assert_not_called()

    def test_changing_snapshot_invalidates_confirmation_and_failed_local_service_stays_local(self):
        with patch.dict(os.environ, {training_engine.PORT_ENV: "8776"}), \
                patch.object(modelservice, "complete_text") as external, \
                patch.object(training_engine, "recommendation", side_effect=ValueError("本机服务暂不可用")) as local:
            original = self.bound()
            self.store.write(self.db, 2, "metrics", "POST", None, {"date": self.date, "pulse": 62})
            changed = self.bound()
            with self.assertRaisesRegex(ValueError, "重新核对"):
                training_plan_model.generate(None, {"confirm": True, "previewToken": original["previewToken"]}, changed)
            local.assert_not_called()
            with self.assertRaisesRegex(ValueError, "本机服务暂不可用"):
                training_plan_model.generate(None, {"confirm": True, "previewToken": changed["previewToken"]}, changed)
            external.assert_not_called()
        with patch.dict(os.environ, {training_engine.PORT_ENV: "https://example.org:8776"}):
            self.assertIsNone(training_engine.port())
