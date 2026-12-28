import unittest

from backend.reports import build_report, card_report, load_card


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


    def test_card_projection_does_not_reuse_personal_notebook_details(self):
        self.state['meals'][0].update(name='隐藏餐名')
        self.state['workouts'][0].update(name='隐藏动作名',notes='隐藏备注',effort=9)
        self.state['workouts'].append(dict(workout("用户自定义标题",100004,"2026-01-06",12,3),
                                            notes="隐私内容",effort=9,videoTiming={"raw":"原片路径"}))
        self.state['workouts'].append(workout("仅有安排",100005,"2026-01-06",90,0))
        result=card_report(self.state,'2026-01-01','2026-01-07','week')
        self.assertNotIn('dishes',result)
        self.assertIn('自定义动作',[m['name'] for m in result['movements']])
        self.assertNotIn(100005,[m['exerciseId'] for m in result['movements']])
        self.assertTrue(all(m['effort'] is None for m in result['movements']))
        self.assertNotRegex(str(result),'隐藏|小炒|鸡蛋面|用户自定义标题|隐私内容|仅有安排|原片路径|清蒸鱼')
        self.assertEqual(result['days'][4]['meals'],1)
        self.assertEqual(self.state['meals'][0]['name'],'隐藏餐名')
        self.assertEqual(self.state['workouts'][0]['name'],'隐藏动作名')
        self.assertEqual(result['summary']['sets'],sum(row['completedSets'] for row in self.state['workouts']))


    def test_card_sections_require_explicit_fields_before_reading(self):
        from unittest.mock import Mock
        store = Mock()
        store.records.return_value = self.state["workouts"]
        db = Mock()
        db.execute.side_effect = AssertionError("展示训练不能读取体重或饮食")
        result = load_card(store,db,2,"2026-01-05","2026-01-06","day","training")
        store.records.assert_called_once_with(db,2,"workouts","2026-01-05","2026-01-06")
        self.assertFalse(result["improvements"] or result["loadChanges"])
        self.assertEqual(result["weight"]["count"],0)
        self.assertFalse(result["summary"]["meals"])
        with self.assertRaises(ValueError):
            load_card(store,db,2,"2026-01-05","2026-01-06","day","notes,profile")


    def test_unmeasured_prior_day_cannot_support_an_all_time_record(self):
        result = self.state["workouts"]
        partial = workout("深蹲",1,"2026-01-04",0,1)
        result.append({**partial, "weightUnknown":True})
        card = card_report(self.state,"2026-01-06","2026-01-06")
        self.assertFalse(card["improvements"])
        # The two endpoints themselves remain measured and comparable.
        self.assertEqual(card["loadChanges"][0]["delta"],1)
        result[-1].update(weight=68, weightUnknown=False)
        self.assertEqual(card_report(self.state,"2026-01-06","2026-01-06")["improvements"][0]["delta"],1)
