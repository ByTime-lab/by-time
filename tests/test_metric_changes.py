"""Synthetic local profiles only. No connection to a live diary or device."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date, datetime, timedelta
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest

from backend import device_data, diary_guard, diary_records, metric_changes as metrics, store


FIRST = "2023-03-09"
SECOND = "2023-03-10"
UID = 2


def baseline(row):
    return {k: row[k] for k in ("date", "metricIdentity", "metricVersion")}


def patch(row, **changes):
    fields = set(changes)
    if fields & metrics.SLEEP:
        fields.update(metrics.SLEEP)
    return dict(baseline(row), changes=changes, before={k: row.get(k) for k in fields})


class MetricChangesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = cls.enterClassContext(TemporaryDirectory())
        cls.store = store.Store(Path(root) / "isolated.sqlite3")
        cls.seed = cls.enterClassContext(closing(cls.store.connect()))

    def setUp(self):
        self.db = self.enterContext(closing(sqlite3.connect(":memory:")))
        self.seed.backup(self.db)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript(metrics.SCHEMA)

    def change(self, method, rec, data, uid=UID):
        if isinstance(data, dict) and diary_guard.stamp(self.db, uid):
            data = dict(data, journalVersion=diary_guard.journal_version(self.db, uid))
        return metrics.change(self.store, self.db, uid, method, rec, data)

    def post(self, selected=FIRST, **values):
        return self.change("POST", None, dict(date=selected, before={}, changes=values))

    def read(self, selected=FIRST):
        rows = self.store.records(self.db, UID, "metrics", selected, selected)
        return metrics.decorate(self.db, UID, rows)[0]

    def edit(self, row, **values):
        return self.change("PUT", row["id"], patch(row, **values))

    def edits(self):
        return [json.loads(r[0]) for r in self.db.execute(
            "SELECT fields FROM edits WHERE user_id=? AND kind='metrics' ORDER BY id", (UID,))]

    def source(self, rid, field="steps"):
        self.db.execute("INSERT INTO device_readings VALUES(?,?,?,?,?,?)",
                        (UID, rid, field, "本地", FIRST, FIRST))

    def sync_field(self, field, value):
        diary_records.apply_day(self.store, self.db, UID, FIRST,
                                [dict(kind="metric", id=diary_records.METRICS.get(field, field), value=value)], False)

    def enable_sync(self, scope="recovery"):
        self.db.execute("INSERT INTO diary_consent VALUES(?,?,?,?)", (UID, "local", "local", FIRST))
        self.db.execute("INSERT INTO diary_auto(user_id,device,first,scopes) VALUES(?,?,?,?)",
                        (UID, "local", FIRST, json.dumps([scope])))

    def test_backfill_is_stable_and_preserves_a_legacy_date(self):
        self.assertEqual(set(store.METRIC_NUMS) | {"bedtime", "wakeTime"}, set(metrics.FIELDS))
        with closing(sqlite3.connect(":memory:")) as db:
            db.row_factory = sqlite3.Row
            db.executescript(store.SCHEMA + device_data.SCHEMA)
            db.executescript(diary_guard.STAMP_TABLE)
            db.execute("INSERT INTO users VALUES(2,'personal')")
            db.execute("INSERT INTO body_metrics VALUES(1,2,?,?)", (FIRST, store.pack(dict(sleep=6.375))))
            def read():
                db.executescript(metrics.SCHEMA)
                return metrics.decorate(db, UID, self.store.records(db, UID, "metrics"))[0]
            old = read()
            self.assertEqual(read(), old)
            self.assertNotEqual(old["metricVersion"], old["metricIdentity"])
            metrics.change(self.store, db, UID, "PUT", 1, patch(old, fatigue=4))
            row = read()
            self.assertEqual((row["date"], row["sleep"], row["fatigue"]), (FIRST, 6.375, 4))
            self.assertNotEqual(old["metricVersion"], row["metricVersion"])
            self.assertEqual(old["metricIdentity"], row["metricIdentity"])

    def test_different_fields_can_merge_but_same_field_cannot(self):
        self.post(weight=67.42, fatigue=3)
        base = self.read()
        self.assertFalse(self.edit(base, fatigue=4)["merged"])
        self.assertTrue(self.edit(base, weight=67.51)["merged"])
        self.assertEqual((self.read()["weight"], self.read()["fatigue"]), (67.51, 4))
        with self.assertRaises(metrics.StaleMetric):
            self.edit(base, fatigue=8)
        with self.assertRaises(metrics.StaleMetric):
            self.change("DELETE", base["id"], baseline(base))
        self.assertEqual(self.edits(), [["date", "fatigue", "weight"], ["fatigue"], ["weight"]])

    def test_old_form_detects_intervening_changes_even_if_value_returns(self):
        self.post(fatigue=5)
        stale = self.read()
        self.sync_field("fatigue", 6)
        self.sync_field("fatigue", 5)
        self.assertEqual(self.read()["fatigue"], 5)
        with self.assertRaises(metrics.StaleMetric):
            self.edit(stale, fatigue=7)
        self.assertTrue(self.edit(stale, weight=72)["merged"])

    def test_blank_form_only_fills_missing_fields_and_preserves_zero(self):
        rid = self.post(steps=0, hrv=0)["id"]
        self.assertTrue(self.post(steps=0)["repeated"])
        result = self.post(steps=0, fatigue=3)
        self.assertEqual((result["id"], result["merged"]), (rid, True))
        with self.assertRaises(metrics.StaleMetric):
            self.post(steps=8, weight=80)
        self.assertEqual([self.read()[k] for k in ("steps", "hrv", "fatigue", "weight")], [0, 0, 3, None])
        self.assertEqual(len(self.edits()), 2)
        self.edit(self.read(), hrv=None)
        self.assertIsNone(self.read()["hrv"])

    def test_sleep_clocks_and_duration_share_one_guard(self):
        self.post(bedtime="22:24")
        base = self.read()
        with self.assertRaises(metrics.StaleMetric):
            self.post(wakeTime="06:44")
        with self.assertRaises(metrics.StaleMetric):
            self.change("PUT", base["id"], dict(baseline(base), changes={"sleep": 7}, before={"sleep": None}))
        self.edit(base, wakeTime="06:44", sleep=7.75)
        with self.assertRaises(metrics.StaleMetric):
            self.edit(base, bedtime="22:31")
        self.assertTrue(self.edit(base, sleepQuality=7)["merged"])
        self.edit(self.read(), bedtime=None)
        self.assertIsNone(self.read().get("bedtime"))
        self.assertEqual(self.read()["sleep"], 7.75)

    def test_moving_only_the_date_changes_identity_and_invalidates_old_form(self):
        self.post(fatigue=5)
        base = self.read()
        self.edit(base, date=SECOND)
        moved = self.read(SECOND)
        self.assertNotEqual(moved["metricIdentity"], base["metricIdentity"])
        self.assertEqual(moved["fatigue"], 5)
        self.edit(moved, date=FIRST, weight=64)
        with self.assertRaises(metrics.StaleMetric):
            self.edit(base, motivation=4)
        self.assertEqual(self.read()["weight"], 64)

    def test_existing_destination_or_stale_source_disallows_move(self):
        self.post(weight=57)
        base = self.read()
        self.edit(base, fatigue=3)
        with self.assertRaises(metrics.StaleMetric):
            self.edit(base, date=SECOND)
        self.post(SECOND, fatigue=6)
        with self.assertRaises(metrics.StaleMetric):
            self.edit(self.read(), date=SECOND)
        self.assertEqual((self.read()["fatigue"], self.read(SECOND)["fatigue"]), (3, 6))

    def test_sync_history_queue_and_pending_policy_block_date_moves(self):
        self.post(weight=61)
        base = self.read()
        self.enable_sync("training")
        for sql, args in (
            ("INSERT INTO diary_base VALUES(?,?,?,?,?,?,?,?)", (UID, FIRST, "metric", "a", "a", "", "", 0)),
            ("INSERT INTO diary_outbox VALUES(?,?,?,?)", (UID, "", SECOND, "")),
            ("INSERT INTO diary_policy VALUES(?,?,?)", (UID, FIRST, '["recovery"]')),
            ("UPDATE diary_auto SET scopes=? WHERE user_id=?", ('["recovery"]', UID)),
        ):
            with self.subTest(sql=sql):
                self.db.execute("SAVEPOINT blocked")
                self.db.execute(sql, args)
                with self.assertRaises(metrics.StaleMetric):
                    self.edit(base, date=SECOND)
                self.db.execute("ROLLBACK TO blocked")
                self.db.execute("RELEASE blocked")
        self.edit(base, date=SECOND)
        self.assertEqual(self.read(SECOND)["weight"], 61)

    def test_watch_metadata_changes_block_stale_overwrite_and_deletion(self):
        rid = self.post(steps=42)["id"]
        base = self.read()
        self.source(rid)
        with self.assertRaises(metrics.StaleMetric):
            self.edit(base, steps=100)
        with self.assertRaises(metrics.StaleMetric):
            self.change("DELETE", rid, baseline(base))
        fresh = self.read()
        self.db.execute("UPDATE device_readings SET collected=? WHERE metric_id=?", (SECOND, rid))
        with self.assertRaises(metrics.StaleMetric):
            self.edit(fresh, steps=43)
        self.assertTrue(self.edit(fresh, fatigue=2)["merged"])
        with self.assertRaises(metrics.StaleMetric):
            self.edit(self.read(), date=SECOND)
        self.db.execute("INSERT INTO device_receipts VALUES(?,?,?)", (UID, "sample", rid))
        self.edit(self.read(), steps=50)
        self.assertIsNone(self.db.execute("SELECT 1 FROM device_readings WHERE metric_id=?", (rid,)).fetchone())
        with self.assertRaises(metrics.StaleMetric):
            self.edit(self.read(), date=SECOND)

    def test_untouched_precision_and_attribution_survive_app_and_diary_updates(self):
        rid = self.post(sleep=6.37)["id"]
        row = store.prepare_metric(dict(date=FIRST, sleep=6.37))
        row["sleep"] = 6.375
        self.db.execute("UPDATE body_metrics SET data=? WHERE id=?", (store.pack(row), rid))
        self.source(rid, "sleep")
        self.assertTrue(self.edit(self.read(), sleep=6.375)["repeated"])
        self.edit(self.read(), weight=63.4)
        self.assertEqual(self.read()["sleep"], 6.375)
        self.sync_field("fatigue", 3)
        self.assertEqual(self.read()["sleep"], 6.375)
        self.assertTrue(self.db.execute("SELECT 1 FROM device_readings WHERE metric_id=?", (rid,)).fetchone())
        self.change("DELETE", rid, baseline(self.read()))
        for table in ("device_readings", "metric_revisions"):
            self.assertIsNone(self.db.execute(f"SELECT 1 FROM {table} WHERE metric_id=?", (rid,)).fetchone())

    def test_post_put_delete_retries_and_recycled_id_are_safe(self):
        payload = dict(date=FIRST, changes={"weight": 59}, requestId="example-add")
        rid = self.change("POST", None, payload)["id"]
        self.assertTrue(self.change("POST", None, payload)["repeated"])
        with self.assertRaises(metrics.StaleMetric):
            self.change("POST", None, dict(payload, changes={"fatigue": 5}))
        update = dict(patch(self.read(), fatigue=4), requestId="example-edit")
        self.change("PUT", rid, update)
        self.assertTrue(self.change("PUT", rid, update)["repeated"])
        remove = dict(baseline(self.read()), requestId="example-remove")
        self.change("DELETE", rid, remove)
        self.assertTrue(self.change("DELETE", rid, remove)["repeated"])
        with self.assertRaises(metrics.StaleMetric):
            self.change("POST", None, payload)
        self.assertEqual(self.post(weight=59)["id"], rid)
        for method, body in (("PUT", update), ("DELETE", remove)):
            with self.assertRaises(metrics.StaleMetric):
                self.change(method, rid, body)
            body.pop("requestId")
            with self.assertRaises(metrics.StaleMetric):
                self.change(method, rid, body)
        self.assertEqual(self.read()["weight"], 59)
        self.assertEqual(len(self.edits()), 4)

    def test_local_tokens_and_receipts_do_not_project_or_enter_user_records(self):
        self.enable_sync()
        payload = dict(date=FIRST, changes={"weight": 82}, requestId="local-sample")
        rid = self.change("POST", None, payload)["id"]
        first = self.read()
        self.edit(first, soreness=2)
        rows = self.store.records(self.db, UID, "metrics")
        enriched = metrics.decorate(self.db, UID, rows)
        self.assertNotIn("metricVersion", rows[0])
        self.assertIn("metricVersion", enriched[0])
        wire, _ = diary_records.collect(self.store, self.db, UID, FIRST, FIRST, ["recovery"], False)
        self.assertEqual(wire[FIRST], {("metric", "weightKg"): 82, ("metric", "soreness"): 2})
        self.assertTrue(self.db.execute("SELECT 1 FROM diary_dirty WHERE user_id=? AND day=?", (UID, FIRST)).fetchone())
        saved = self.db.execute("SELECT data FROM body_metrics WHERE id=?", (rid,)).fetchone()[0]
        for fragment in (*baseline(first).keys() - {"date"}, first["metricIdentity"], first["metricVersion"],
                         "before", "changes", "requestId", payload["requestId"]):
            self.assertNotIn(fragment, saved + str(self.edits()))
        receipt = tuple(self.db.execute("SELECT * FROM metric_requests WHERE user_id=?", (UID,)).fetchone())
        self.assertNotIn(payload["requestId"], receipt)

    def test_revision_history_bounded_and_stale_older_form_rejected(self):
        self.post(steps=0)
        base = self.read()
        for i in range(metrics.MAX_HISTORY + 4):
            self.store.write(self.db, UID, "metrics", "PUT", base["id"], {"steps": i})
        count = self.db.execute("SELECT COUNT(*) FROM metric_revisions WHERE metric_id=?", (base["id"],)).fetchone()
        self.assertEqual(count[0], metrics.MAX_HISTORY)
        with self.assertRaises(metrics.StaleMetric):
            self.edit(base, weight=75)
        self.edit(self.read(), weight=75)

    def test_wrong_user_stale_or_forged_baselines_never_write(self):
        rid = self.post(weight=89)["id"]
        base = self.read()
        update = patch(base, weight=92)
        with self.assertRaises(metrics.StaleMetric):
            self.change("PUT", rid, update, uid=1)
        with self.assertRaises(metrics.StaleMetric):
            metrics.decorate(self.db, 1, [base])
        for bad in ({"before": {"weight": 90}}, {"before": {}}, {"metricVersion": "0"*32},
                    {"metricIdentity": "0"*32}, {"date": SECOND}):
            with self.assertRaises(metrics.StaleMetric):
                self.change("PUT", rid, dict(update, **bad))
        self.assertEqual(self.read(), base)
        self.edit(base, weight=87)
        with self.assertRaises(metrics.StaleMetric):
            metrics.decorate(self.db, UID, [base])

    def test_bad_types_unsupported_keys_invalid_clock_and_empty_records_are_atomic(self):
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        for args in (dict(weight=True), dict(weight=[55]), dict(weight=float("nan")), dict(fatigue=2.5),
                     dict(steps=0, source="x"), dict(wakeTime="1:00"), dict(sleep=None), {}, dict(weight="55")):
            with self.assertRaises(ValueError):
                self.post(**args)
        with self.assertRaises(ValueError):
            self.post(tomorrow, fatigue=3)
        self.assertEqual(self.edits(), [])
        self.post(weight=60)
        base = self.read()
        for bad in (None, True, -1, 1.0, "1", 2**64):
            with self.assertRaises(ValueError):
                self.change("PUT", bad, patch(base, weight=64))
        with self.assertRaises(ValueError):
            self.edit(base, weight=None)
        with self.assertRaises(ValueError):
            self.change("PUT", base["id"], dict(patch(base, weight=65), requestId="invalid id"))
        self.assertEqual(self.read(), base)

    def test_receipt_write_error_rolls_back_even_when_caller_catches_failure(self):
        self.db.execute("""CREATE TRIGGER fail_receipt BEFORE INSERT ON metric_requests
                           BEGIN SELECT RAISE(ABORT,'test'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.change("POST", None, dict(date=FIRST, changes=dict(steps=12), requestId="error-test"))
        self.assertFalse(self.store.records(self.db, UID, "metrics"))
        self.assertEqual(self.edits(), [])

    def test_independent_connections_compete_on_the_same_day_with_one_receipt(self):
        root = self.enterContext(TemporaryDirectory())
        st = store.Store(Path(root) / "parallel.sqlite3")
        db = self.enterContext(closing(st.connect()))
        db.executescript(metrics.SCHEMA)

        def race(method, rid, a, b):
            ready = Barrier(2)
            def send(data):
                with closing(st.connect()) as worker, worker:
                    ready.wait(timeout=5)
                    worker.execute("BEGIN IMMEDIATE")
                    try:
                        return metrics.change(st, worker, UID, method, rid, data)
                    except metrics.StaleMetric:
                        return None
            with ThreadPoolExecutor(max_workers=2) as executor:
                return list(executor.map(send, (a, b)))

        def load():
            return metrics.decorate(db, UID, st.records(db, UID, "metrics"))[0]

        payload = dict(date=FIRST, changes=dict(weight=70), requestId="parallel-add")
        new = race("POST", None, payload, payload)
        self.assertEqual(sorted(r["repeated"] for r in new), [False, True])
        base = load()
        rid = base["id"]
        result = race("PUT", rid, patch(base, fatigue=5), patch(base, weight=71))
        self.assertEqual(sorted(r["merged"] for r in result), [False, True])
        base = load()
        self.assertEqual((base["fatigue"], base["weight"]), (5, 71))
        result = race("PUT", rid, patch(base, weight=72), patch(base, weight=73))
        self.assertEqual(result.count(None), 1)
        self.assertIn(load()["weight"], [72, 73])
        with self.assertRaises(metrics.StaleMetric):
            metrics.change(st, db, UID, "DELETE", rid, baseline(base))
        db.rollback()
        removed = dict(baseline(load()), requestId="parallel-delete")
        result = race("DELETE", rid, removed, removed)
        self.assertEqual(sorted(r["repeated"] for r in result), [False, True])
        self.assertFalse(st.records(db, UID, "metrics"))
        self.assertEqual(db.execute("SELECT COUNT(*) FROM edits WHERE user_id=? AND kind='metrics'",
                                    (UID,)).fetchone()[0], 5)
        with closing(store.Store(st.path).connect()) as restarted:
            self.assertTrue(metrics.change(st, restarted, UID, "DELETE", rid, removed)["repeated"])
            with self.assertRaises(metrics.StaleMetric):
                metrics.change(st, restarted, UID, "POST", None, payload)

    def test_each_profile_has_its_own_versions_and_request_namespace(self):
        one = dict(date=FIRST, changes={"weight": 78}, requestId="two-profiles")
        self.change("POST", None, one)
        self.change("POST", None, dict(one, changes={"weight": 88}), uid=1)
        row = self.read()
        demo = metrics.decorate(self.db, 1, self.store.records(self.db, 1, "metrics", FIRST, FIRST))[0]
        with self.assertRaises(metrics.StaleMetric):
            self.change("PUT", demo["id"], patch(row, fatigue=4), uid=1)
        with self.assertRaises(metrics.StaleMetric):
            self.change("DELETE", row["id"], baseline(demo))
        self.assertNotEqual(row["metricIdentity"], demo["metricIdentity"])
        self.assertEqual((row["weight"], demo["weight"]), (78, 88))
        for bad in (True, None, 3, "2"):
            with self.assertRaises(ValueError):
                self.change("POST", None, one, uid=bad)
        self.assertEqual(self.read(), row)

    def test_replay_after_another_session_changes_same_day_fails_closed(self):
        self.post(weight=70)
        row = self.read()
        body = dict(patch(row, fatigue=3), requestId="replay-edit")
        self.change("PUT", row["id"], body)
        self.enable_sync()
        self.sync_field("fatigue", 6)
        with self.assertRaises(metrics.StaleMetric):
            self.change("PUT", row["id"], body)
        self.assertEqual(self.read()["fatigue"], 6)
        self.assertNotIn(body["requestId"], str(self.edits()))

    def test_malformed_and_sensitive_fields_never_enter_sql_or_errors(self):
        self.post(weight=70)
        row = self.read()
        sample = "丢弃测试字段"
        payload = patch(row, fatigue=3)
        for extras in ({"before": {sample: 4}}, {"changes": {sample: 5}}, {"metricIdentity": sample},
                       {"metricVersion": sample}, {"requestId": sample}, {sample: True},
                       {"before": {"fatigue": sample}}, {"changes": {"fatigue": sample}}):
            with self.assertRaises(ValueError) as ctx:
                self.change("PUT", row["id"], dict(payload, **extras))
            self.assertNotIn(sample, str(ctx.exception))
        self.assertEqual(self.read(), row)
        self.assertEqual(self.edits(), [["date", "weight"]])
        self.assertFalse(self.db.execute("SELECT 1 FROM metric_requests").fetchone())

    def test_device_import_changes_baseline_and_its_replay_keeps_the_manual_correction(self):
        self.post(weight=63)
        old = self.read()
        stamp = datetime.fromisoformat(FIRST + "T11:17:00").astimezone().isoformat()
        test_file = dict(source="测试设备", records=[dict(at=stamp, values={
            "sleep": [390, "min"], "steps": [135, "count"]})])

        def apply():
            plan = device_data.preview(self.store, self.db, UID, test_file)
            return device_data.apply(self.store, self.db, UID,
                dict(confirm=True, overwrite=True, file=test_file, token=plan["token"]))

        self.assertEqual(apply()["saved"], 2)
        with self.assertRaises(metrics.StaleMetric):
            self.edit(old, bedtime="23:45")
        self.assertTrue(self.edit(old, fatigue=4)["merged"])
        fresh = self.read()
        self.assertEqual((fresh["sleep"], fresh["steps"]), (6.5, 135))
        self.edit(fresh, steps=144)
        corrected = self.read()
        self.assertEqual(apply(), {"duplicates": 2, "saved": 0, "skipped": 0})
        self.assertEqual(self.read(), corrected)
        self.assertEqual(corrected["steps"], 144)
        self.assertEqual([r["field"] for r in device_data.status(self.db, UID)["history"]], ["sleep"])

    def test_large_histories_keep_order_and_scope_without_bind_limits(self):
        first = date(2004, 1, 1)
        dates = [(first + timedelta(days=i)).isoformat() for i in range(1200)]
        self.db.executemany("INSERT INTO body_metrics(user_id,date,data) VALUES(?,?,?)", [
            (UID, day, store.pack(dict(date=day, weight=65.5))) for day in dates])
        items = self.store.records(self.db, UID, "metrics")
        result = metrics.decorate(self.db, UID, items[::-1])
        self.assertEqual([r["date"] for r in result], dates[::-1])
        self.assertEqual(len({r["metricIdentity"] for r in result}), len(dates))
        self.assertEqual(len({r["metricVersion"] for r in result}), len(dates))
        self.assertEqual(metrics.decorate(self.db, UID, items[30:35]), result[::-1][30:35])
        self.assertEqual(metrics.decorate(self.db, UID, []), [])
