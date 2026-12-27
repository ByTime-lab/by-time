import unittest

from backend.reports import build_report


def workout(name, exercise_id, day, weight, actual):
    return {"date":day,"exerciseId":exercise_id,"name":name,"sets":4,"reps":6,
            "weight":weight,"completedSets":actual,"done":actual==4,"volume":weight*actual*6}


class Reports(unittest.TestCase):
    def setUp(self):
        self.state={
            "mode":"personal",
            "meals":[
                {"date":"2026-01-05","name":"午餐","dishes":[{"name":"小炒黄牛肉"}],"totals":{"kcal":635}},
                {"date":"2026-01-06","name":"晚餐","dishes":[{"name":"番茄鸡蛋面"}],"totals":{"kcal":0},"totalsKnown":False},
                {"date":"2026-01-06","name":"午餐","dishes":[{"name":"清蒸鱼"}],"totals":{"kcal":210},"totalsKnown":False}
            ],
            "workouts":[
                workout("杠铃深蹲",1,"2026-01-01",65,4),
                workout("杠铃深蹲",1,"2026-01-05",70,2),
                workout("杠铃深蹲",1,"2026-01-06",69,3),
                workout("杠铃深蹲",1,"2026-01-06",130,0),
                workout("杠铃深蹲",1,"2026-01-06",71,1),
                workout("哑铃划船",2,"2026-01-05",20,4),
                workout("哑铃划船",2,"2026-01-05",23,4),
                workout("自重深蹲",3,"2026-01-07",0,2),
            ],
            "metrics":[
                {"date":"2026-01-04","weight":72.2},
                {"date":"2026-01-06","weight":71.6},
                {"date":"2026-01-07","weight":71.5},
            ],
        }

    def test_share_pairs_dated_data_and_preserves_gaps(self):
        result=build_report(self.state,"2026-01-05","2026-01-08","week")
        self.assertEqual(len(result["days"]),4)
        self.assertEqual(result["days"][0]["meals"][0]["dishes"],["小炒黄牛肉"])
        self.assertEqual(result["days"][0]["workouts"][0]["actualSets"],2)
        self.assertEqual(result["days"][1]["meals"][0]["kcal"],None)
        self.assertEqual(result["summary"]["kcal"],845)
        self.assertEqual(result["summary"]["incompleteMeals"],2)
        self.assertEqual(result["trend"][1]["kcal"],210)
        self.assertTrue(result["trend"][1]["partial"])
        self.assertEqual(result["trend"][2]["volume"],0)
        self.assertIsNone(result["trend"][3]["volume"])
        self.assertEqual(result["weight"]["change"],-0.1)
        self.assertEqual(result["weight"]["firstDate"],"2026-01-06")

    def test_only_real_historical_improvements_count(self):
        result=build_report(self.state,"2026-01-05","2026-01-08","week")
        self.assertEqual(result["improvements"],[{"exerciseId":1,"name":"杠铃深蹲","date":"2026-01-06",
                        "previous":65,"weight":71,"delta":6}])
        day=build_report(self.state,"2026-01-06","2026-01-06")
        self.assertEqual(day["improvements"][0]["previous"],70)
        self.assertIsNone(day["weight"]["change"])

    def test_load_change_uses_first_and_last_or_latest_prior_day(self):
        week=build_report(self.state,"2026-01-05","2026-01-08","week")
        self.assertEqual(week["loadChanges"],[{"exerciseId":1,"name":"杠铃深蹲","firstDate":"2026-01-05",
                         "lastDate":"2026-01-06","first":70,"last":71,"delta":1}])
        daily=build_report(self.state,"2026-01-05","2026-01-05")
        self.assertEqual(daily["loadChanges"][0]["firstDate"],"2026-01-01")
        self.assertEqual(daily["loadChanges"][0]["delta"],5)

    def test_year_rollup_uses_calendar_months_and_validates_span(self):
        result=build_report(self.state,"2026-01-01","2026-12-31","year")
        self.assertEqual(len(result["trend"]),12)
        self.assertIsNone(result["trend"][0]["kcal"])
        self.assertEqual(result["summary"]["validDays"],0)
        self.state["completedMealDays"]=["2026-01-05","2026-01-06"]
        result=build_report(self.state,"2026-01-01","2026-12-31","year")
        self.assertEqual(result["trend"][0]["kcal"],635)
        self.assertEqual(result["summary"]["validDays"],1)
        self.assertEqual(result["trend"][0]["validDays"],1)
        self.assertIsNone(result["trend"][1]["kcal"])
        self.assertEqual(result["summary"]["energyDays"],2)
        with self.assertRaises(ValueError):
            build_report(self.state,"2026-02-01","2026-01-01")
        with self.assertRaises(ValueError):
            build_report(self.state,"2025-01-01","2026-02-01")
