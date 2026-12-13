import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import Mock

from backend.companion import summarize
from desktop_companion import Companion, decode_frames, preferences
from desktop_tray import WindowsTray


TODAY="2026-12-12"


def view(workouts=(), metrics=(), **profile):
    return summarize(dict(today=TODAY, workouts=workouts, metrics=metrics, profile=profile))


def work(day=TODAY, weight=90, exercise=1, **changes):
    return dict(dict(date=day, exerciseId=exercise, name="深蹲" if exercise==1 else "卧推",
                     completedSets=1, phase="work", e1rm=weight), **changes)


class CompanionTests(unittest.TestCase):
    def test_personal_empty_and_incomplete_data(self):
        c=view()["current"]
        self.assertEqual(c["stage"],"初遇")
        self.assertEqual(c["appearance"],dict(stage=0,build=0,softness=0,height=0,power=0,load=0,mood="idle"))
        self.assertFalse(any(c[k] is not None for k in ("weight","bodyFat","strength","fatigue")))
        dated=view(metrics=[dict(date="2026-11-20",fatigue=9)],weight=69,height=172)
        self.assertEqual(dated["current"]["weight"],69)
        self.assertIsNone(dated["history"][0]["weight"])
        self.assertEqual(dated["history"][0]["appearance"]["mood"],"rest")
        self.assertEqual(dated["current"]["appearance"]["mood"],"idle")

    def test_actions_do_not_cross_or_count_plans_attempts_or_warmups(self):
        skipped=[work(completedSets=0),work(failed=True),work(phase="warmup"),work("2026-12-15")]
        self.assertEqual(view(skipped),view())
        rows=[work("2026-12-04",70),work("2026-12-06",74),work(weight=73),work(weight=84),
              work("2026-12-09",170,exercise=4),work(weight=330,perSide=True),*skipped]
        c=view(rows)["current"]
        self.assertEqual(c["days"],4)
        self.assertEqual(c["strength"]["estimate"],84)
        self.assertEqual(c["strength"]["gain"],20)
        self.assertEqual(c["appearance"]["power"],3)
        self.assertEqual(view(rows),view(list(reversed(rows))))
        self.assertIsNone(view([work("2026-08-12")])["current"]["strength"])

    def test_lift_uses_contemporaneous_weight_and_never_retrofits_a_later_entry(self):
        day="2026-12-07"
        lifted=[work(day,120)]
        later=dict(date=TODAY,weight=90)
        unknown=view(lifted,[later],weight=78)["current"]
        self.assertIsNone(unknown["strength"]["relative"])
        weighed=[dict(date=day,id=2,weight=80),dict(date=day,id=1,weight=78),later]
        known=view(lifted,weighed)["current"]
        self.assertEqual(known["strength"]["relative"],1.5)
        self.assertEqual(known["strength"]["weightDate"],day)
        self.assertEqual(known["weight"],90)
        self.assertGreater(known["appearance"]["load"],unknown["appearance"]["load"])
        self.assertEqual(view([work(weight=80)],weight=100)["current"]["strength"]["relative"],.8)

    def test_stages_and_each_signal_are_independent(self):
        end=date.fromisoformat(TODAY)
        rows=[work((end-timedelta(days=j)).isoformat()) for j in range(60)]
        for length,expected in ((0,0),(1,1),(7,1),(8,2),(24,3),(60,4)):
            self.assertEqual(view(rows[:length])["current"]["appearance"]["stage"],expected)
        data=[dict(date="2026-12-11",bodyFat=14,weight=70,fatigue=9),
              dict(date=TODAY,bodyFat=22,weight=88,fatigue=2),
              dict(date="2026-12-13",weight=103,bodyFat=40,fatigue=7)]
        c=view(rows,data,height=180)
        now=c["current"]
        self.assertEqual(len(c["history"]),8)
        self.assertEqual(now["weight"],88)
        self.assertEqual(now["bodyFat"],22)
        self.assertEqual(now["appearance"]["mood"],"bright")
        before=view(rows,data[:1],height=180)["current"]["appearance"]
        for key in ("softness","build","mood"):
            self.assertNotEqual(now["appearance"][key],before[key])
        self.assertEqual(before["stage"],now["appearance"]["stage"])
        self.assertNotEqual(now["appearance"]["height"],view(rows,data,height=160)["current"]["appearance"]["height"])
        self.assertNotIn("photos",now)

    def test_fatigue_uses_the_latest_explicit_check_in_only(self):
        rows = [work("2026-12-11", fatigue=3), work(id=2, fatigue=8), work(id=1, fatigue=5)]
        c = view(rows, [dict(date="2026-12-11", fatigue=2)])["current"]
        self.assertEqual((c["fatigue"], c["fatigueSource"], c["appearance"]["mood"]), (8,"训练自评","rest"))
        c = view(rows, [dict(date=TODAY, fatigue=4)])["current"]
        self.assertEqual((c["fatigue"], c["fatigueSource"], c["appearance"]["mood"]), (4,"日常自评","steady"))
        c = view([work(effort=10), work(fatigue=9,failed=True), work(phase="warmup",fatigue=7),
                  work("2026-12-10",fatigue=9)])["current"]
        self.assertIsNone(c["fatigue"])
        self.assertEqual(c["appearance"]["mood"],"idle")

    def test_desktop_shortcuts_only_target_the_local_window(self):
        with tempfile.TemporaryDirectory() as directory:
            pet=Companion(Path(directory)/"settings.json","http://127.0.0.1:8734/")
            pet.host,pet.tray=Mock(),Mock()
            pet.tray.quitting=False
            pet._path_part=Mock(return_value="path")
            source=pet.host.webview.Source.GetLeftPart
            run=pet.host.webview.CoreWebView2.ExecuteScriptAsync
            source.return_value=pet.url
            for handler,key in ((pet.open_growth,"growth"),(pet.open_meal,"meal"),(pet.open_training,"training")):
                handler()
                self.assertIn('detail:"'+key+'"',run.call_args.args[0])
            self.assertEqual(run.call_count,3)
            source.return_value=pet.url+"not-main"
            pet.open_meal()
            pet.tray.quitting=True
            pet.open_training()
            self.assertEqual(run.call_count,3)
            self.assertEqual(pet.tray.restore.call_count,4)

    def test_desktop_settings_and_invalid_data(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"state.json"
            self.assertEqual(preferences(path),(True,None))
            path.write_text('{"visible":false,"left":20,"top":-80}')
            self.assertEqual(preferences(path),(False,(20,-80)))
            path.write_text('{"visible":true,"left":true,"top":-80}')
            self.assertEqual(preferences(path),(True,None))
            instance=Companion(path,"http://127.0.0.1/")
            self.assertIsNone(instance.pet_toggle("yes"))
            self.assertIsNone(instance.pet_sync(None,"no"))
            self.assertIsNone(instance.pet_status())
            for pixels in ("",None,"a"*60,"?"*80):
                with self.assertRaises(ValueError):
                    decode_frames(pixels)
        companion=Mock()
        tray=WindowsTray(Mock(),Mock(),companion)
        tray.dispose()
        companion.dispose.assert_called_once()
