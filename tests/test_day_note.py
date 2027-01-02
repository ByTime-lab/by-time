"""A local note can set review fields, never authorize a diary write."""
import unittest

from backend.day_note import describe


class DayNoteReview(unittest.TestCase):
    rows=[dict(exerciseId=4,name="平板卧推",sets=6,completedSets=0)]

    def test_retracted_conditions_in_one_note_never_survive(self):
        for clause in ("睡眠不用记", "不记录睡眠", "睡眠别记", "不确认昨晚睡了多久"):
            with self.subTest(clause=clause):
                r=describe(f"昨晚睡了六小时，{clause}，只能练35分钟",self.rows)
                self.assertEqual(r["fields"],{"minutes":35})
        for clause in ("今天不开会了","不用开会","晚上没有会议","会议取消了","不再开会了","会议不开了"):
            with self.subTest(clause=clause):
                r=describe(f"晚上开会到19:00，{clause}，只能练35分钟",self.rows)
                self.assertEqual(r["fields"],{"minutes":35})
                self.assertNotIn("会议时间",r["unresolved"])

    def test_uncertain_or_contradictory_sleep_cannot_be_saved(self):
        for clause in ("昨晚睡了五到七小时","昨晚睡了5小时，还是6小时",
                       "昨晚睡了六小时，昨晚睡了五小时","昨晚可能只睡了6小时",
                       "昨晚睡了6小时，睡了多久记不清了"):
            with self.subTest(clause=clause):
                r=describe(f"{clause}，训练35分钟",self.rows)
                self.assertEqual(r["fields"],{"minutes":35})
                self.assertIn("睡眠",r["unresolved"])

    def test_uncertain_meeting_does_not_retain_a_previous_end_time(self):
        for clause in ("开会到19:00，可能19:30结束","会议到19:00，会议结束时间还不确定",
                       "会议到19:00，会议到20:00","会议从19:00到18:00"):
            with self.subTest(clause=clause):
                r=describe(clause+"，只能练35分钟",self.rows)
                self.assertEqual(r["fields"],{"minutes":35})
                self.assertIn("会议时间",r["unresolved"])
        self.assertEqual(describe("今晚加班到19:10，19:45开练",self.rows)["fields"],
                         {"meeting":{"end":"19:10"},"clock":"19:45"})

    def test_previous_or_proposed_dates_do_not_set_today(self):
        for clause in ("昨天睡了5小时，昨天晚上开会到19:00","明晚练35分钟",
                       "昨天19:30开练，保留卧推","12月5日练一小时"):
            with self.subTest(clause=clause):
                self.assertEqual(describe(clause,self.rows),dict(fields={},unresolved=["日期"]))
        self.assertEqual(describe("昨晚只睡了五个半小时，晚上有会，七点半开练",self.rows)["fields"],
                         {"sleep":5.5,"meeting":{}})
