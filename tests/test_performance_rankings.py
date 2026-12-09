import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from backend.performance_rankings import public_boards, rank_board


class PerformanceRankingsTests(unittest.TestCase):
    def setUp(self):
        self.metric = {"key": "test-lift", "unit": "公斤", "min": 1, "max": 1000, "smaller": False}
        self.board = {
            "id": "fixture-adult-lift", "metric": self.metric["key"], "title": "示例比赛",
            "protocol": "比赛当天通过裁判判定的单次重量", "cohort": "示例公开组", "loadKg": None,
            "source": {"name": "示例成绩页", "url": "https://example.test/results#page=1", "date": "2025-01-07"},
            "entries": [{"name": "甲", "value": 200}, {"name": "乙", "value": 220, "origin": "verified"},
                        {"name": "丙", "value": 220}],
        }

    def test_orders_by_direction_preserving_numeric_ties_and_source(self):
        heavy = rank_board(self.board, self.metric)
        self.assertEqual([(r["name"], r["rank"]) for r in heavy["entries"]], [("乙", 1), ("丙", 1), ("甲", 3)])
        self.assertEqual(heavy["topValue"], 220)
        self.assertEqual(heavy["source"], self.board["source"])
        self.assertTrue(all(r["origin"] == "public" for r in heavy["entries"]))

        timed = rank_board(self.board, {**self.metric, "smaller": True, "unit": "秒"})
        self.assertEqual([r["rank"] for r in timed["entries"]], [1, 2, 2])
        self.assertEqual((timed["topValue"], timed["unit"]), (200, "秒"))

    def test_keeps_ties_at_top_cutoff(self):
        board = {**self.board, "entries": [
            {"name": str(i), "value": value}
            for i, value in enumerate([*range(400, 391, -1), 300, 300, 299])
        ]}
        result = rank_board(board, self.metric)
        self.assertEqual(len(result["entries"]), 11)
        self.assertEqual([item["rank"] for item in result["entries"]][-2:], [10, 10])

    def test_keeps_load_boards_separate_and_rejects_missing_or_wrong_load(self):
        metric = {**self.metric, "loadLabel": "总重", "loadOptions": (40, 60), "smaller": True}
        light = {**self.board, "id": "test-light", "loadKg": 40}
        heavy = {**self.board, "id": "test-heavy", "loadKg": 60,
                 "entries": [{"name": "丁", "value": 230}]}

        with TemporaryDirectory() as temp:
            path = Path(temp) / "leaderboards.json"
            path.write_text(json.dumps({"boards": [light, heavy]}), encoding="utf-8")
            boards = public_boards({metric["key"]: metric}, path)[metric["key"]]
            self.assertEqual([(board["loadKg"], board["topValue"]) for board in boards], [(40, 200), (60, 230)])
            for invalid in ([light, light], [{**light, "metric": "unknown"}]):
                path.write_text(json.dumps({"boards": invalid}), encoding="utf-8")
                with self.assertRaises(ValueError):
                    public_boards({metric["key"]: metric}, path)

        for load in (None, 50, 0, True, "40"):
            with self.subTest(load=load), self.assertRaises(ValueError):
                rank_board({**light, "loadKg": load}, metric)

    def test_accepts_only_verified_entries_for_the_exact_protocol_and_cohort(self):
        exact = {"participantId": "fixture-user-a", "boardId": self.board["id"], "metric": self.metric["key"],
                 "protocol": self.board["protocol"], "cohort": self.board["cohort"], "loadKg": None,
                 "name": "同组测试记录", "value": 240}
        ranked = rank_board(self.board, self.metric, [exact, {**exact, "value": 210}])["entries"]
        self.assertEqual((ranked[0]["value"], ranked[0]["origin"]), (240, "verified"))
        self.assertNotIn("participantId", ranked[0])
        self.assertEqual(sum(item["origin"] == "verified" for item in ranked), 1)

        for key, value in (("boardId", "unknown"), ("metric", "other"), ("cohort", "其他组"),
                           ("protocol", "不同计量方式"), ("loadKg", 40)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                rank_board(self.board, self.metric, [{**exact, key: value}])

    def test_validates_open_weight_classes_and_rejects_cross_class_entries(self):
        weight_class = {"division": "women", "weightClassKg": 84, "weightClassOpen": True}
        board = {**self.board, **weight_class}
        exact = {"participantId": "fixture-user-a", "boardId": board["id"], "metric": board["metric"],
                 "protocol": board["protocol"], "cohort": board["cohort"], "loadKg": None,
                 "name": "同级别测试记录", "value": 240, **weight_class}

        ranked = rank_board(board, self.metric, [exact])
        self.assertEqual({key: ranked[key] for key in weight_class}, weight_class)
        self.assertEqual(ranked["topValue"], 240)
        for key, value in (("division", "men"), ("weightClassKg", 76), ("weightClassOpen", False)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                rank_board(board, self.metric, [{**exact, key: value}])
        with self.assertRaises(ValueError):
            rank_board(board, self.metric, [{key: val for key, val in exact.items() if key != "weightClassOpen"}])

        for metadata in ({"division": "unknown"}, {"weightClassKg": 84},
                         {**weight_class, "weightClassKg": True}, {**weight_class, "weightClassOpen": 1}):
            with self.subTest(metadata=metadata), self.assertRaises(ValueError):
                rank_board({**self.board, **metadata}, self.metric)

    def test_validates_results_identity_and_url_fields(self):
        for value in (True, "220", float("inf"), float("nan"), 10**500, -1):
            with self.subTest(value=str(value)[:30]), self.assertRaises(ValueError):
                rank_board({**self.board, "entries": [{"name": "甲", "value": value}]}, self.metric)
        self.assertRaises(ValueError, rank_board, {**self.board, "id": 123}, self.metric)
        for url in ("javascript:alert(1)", "https://user@example.test", "https://bad\\host.example"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                rank_board({**self.board, "source": {**self.board["source"], "url": url}}, self.metric)


if __name__ == "__main__":
    unittest.main()
