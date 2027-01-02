from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from backend import daily_tasks
from backend.store import Store


class DailyTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name) / 'day.db')
        self.db = self.store.connect()
        self.addCleanup(self.db.close)
        self.day = date.today().isoformat()
        self.state = self.store.state(self.db, 2, self.day)

    def at(self, hour, minute=0):
        return daily_tasks.timeline(self.db, 2, self.state, datetime.now().replace(hour=hour, minute=minute))

    def test_clock_and_completed_tasks(self):
        self.assertEqual(self.at(6)['current'], 'recovery')
        self.assertEqual(self.at(12)['current'], 'lunch')
        self.assertEqual(self.at(22, 30)['current'], 'bed')
        self.state['meals'] = [dict(date=self.day, name='午餐')]
        self.assertNotEqual(self.at(12)['current'], 'lunch')
        self.state['workouts'] = [dict(date=self.day, id=5, sets=3, done=False, completedSets=0)]
        self.assertEqual(self.at(17, 45)['current'], 'training')
        self.state['workouts'][0].update(completedSets=1)
        self.assertEqual(self.at(19, 30)['current'], 'training')
        self.state['workouts'][0].update(completedSets=3, done=True)
        self.assertEqual(self.at(19, 30)['current'], 'dinner')

    def test_meal_detail_link_belongs_to_one_actual_entry_on_this_day(self):
        def lunch():
            return next(t for t in self.at(12)['items'] if t['key'] == 'lunch')
        self.state['meals'] = [dict(date=self.day, name='中餐', id=11),
                               dict(date='2000-01-01', name='午饭', id=12),
                               dict(date=self.day, name='早饭', id=13)]
        self.assertEqual(lunch()['mealId'], 11)
        self.state['meals'].append(dict(date=self.day, name='午餐', id=14))
        self.assertIsNone(lunch().get('mealId'))
        self.assertTrue(lunch()['actual'])
        self.state['meals'] = []
        self.assertFalse(lunch()['actual'])
        self.assertIsNone(lunch().get('mealId'))

    def test_status_is_a_checklist_only(self):
        for status in ('done', 'skipped', None):
            daily_tasks.update(self.db, 2, self.day, dict(task='training', status=status, clock='06:12'))
            self.assertEqual(self.at(6)['items'][0]['status'], status or 'planned')
            self.assertEqual(self.store.records(self.db, 2, 'workouts'), [])
        self.assertEqual(daily_tasks.timeline(self.db, 1, self.state)['items'][0]['key'], 'recovery')
        for bad in (dict(task='invalid', status='done'), dict(task='measure', clock='24:01'),
                    dict(task='bed', status='active'), dict(task='measure', clock=812)):
            with self.assertRaises(ValueError):
                daily_tasks.update(self.db, 2, self.day, bad)
