"""Exercise the same local HTTP routes as the browser, with a disposable database."""
from __future__ import annotations

import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, ProxyHandler, build_opener


ROOT = Path(__file__).resolve().parents[1]
DATE = '2026-03-01'


class LocalApp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix='bytime-test-')
        cls.addClassCleanup(cls.temp.cleanup)
        cls.db = Path(cls.temp.name) / 'test.sqlite3'
        cls.opener = build_opener(ProxyHandler({}))
        cls.start()
        cls.addClassCleanup(cls.stop)

    @classmethod
    def start(cls):
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0))
            cls.port = s.getsockname()[1]
        cls.base = f'http://127.0.0.1:{cls.port}'
        cls.proc = subprocess.Popen([sys.executable, str(ROOT / 'server.py'), '--port',
                                     str(cls.port), '--db', str(cls.db)], cwd=ROOT,
                                    env={**os.environ, 'PYTHONUTF8': '1'},
                                    stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        last = None
        for _ in range(100):
            if cls.proc.poll() is not None:
                raise AssertionError(cls.proc.stderr.read().decode('utf-8', 'replace'))
            try:
                cls.call('GET', '/api/state')
                return
            except HTTPError as exc:
                raise AssertionError(f'启动时接口返回 {exc.code}：{exc.read().decode()}') from exc
            except (URLError, TimeoutError, ConnectionError) as exc:
                last = exc
                time.sleep(.05)
        cls.stop()
        raise AssertionError(f'测试服务未就绪（{last}）')

    @classmethod
    def stop(cls):
        if cls.proc.poll() is None:
            cls.proc.terminate()
            cls.proc.wait(timeout=10)
        cls.proc.stderr.close()

    @classmethod
    def call(cls, method, endpoint, data=None, mode='personal', **params):
        url = cls.base + endpoint + '?' + urlencode({'mode': mode, **params})
        body = None if data is None else json.dumps(data, ensure_ascii=False).encode()
        req = Request(url, data=body, method=method, headers={'Content-Type': 'application/json'})
        with cls.opener.open(req, timeout=4) as response:
            return json.load(response)

    def test_demo_is_distinct_from_personal_records(self):
        demo = self.call('GET', '/api/state', mode='demo')
        self.assertTrue(demo['meals'])
        self.assertTrue(demo['workouts'])
        item = self.call('POST', '/api/metrics', {'date':'2024-01-08','weight':82.4})
        snapshot = self.call('GET', '/api/metrics', mode='demo', date='2024-01-08')['items']
        self.assertFalse(any(r['id'] == item['id'] for r in snapshot))
        # 删除操作亦不得跨越档案。
        with self.assertRaises(HTTPError) as fail:
            self.call('DELETE', '/api/metrics/' + str(item['id']), mode='demo')
        self.assertEqual(fail.exception.code, 404)
        self.call('DELETE', '/api/metrics/' + str(item['id']))

    def test_goals_and_profile_survive_restart(self):
        profile = {'name':'回归测试','age':32,'sex':'男','height':176,'weight':79,
                   'targetWeight':75,'goals':['提升力量','减脂'],'energyTarget':2300}
        self.call('PUT', '/api/profile', dict(profile,profileRevision=self.call('GET','/api/state')['profileRevision']))
        self.stop()
        self.start()
        saved = self.call('GET', '/api/state')['profile']
        for k in ('name', 'age', 'height', 'weight', 'targetWeight', 'energyTarget', 'goals'):
            self.assertEqual(saved[k], profile[k])

    def test_food_parse_portion_correction_and_delete(self):
        state = self.call('GET', '/api/state')
        food = next(f for f in state['foods'] if f['name']=='米饭')
        parsed = self.call('POST', '/api/parse', {'text':'米饭150克'})
        self.assertEqual(parsed['items'][0]['foodId'], food['id'])
        self.assertEqual(parsed['items'][0]['grams'], 150)
        new = {'date':DATE,'name':'午餐','items':[{'foodId':food['id'],'grams':150}]}
        key = self.call('POST','/api/meals',new)['id']
        meal = next(m for m in self.call('GET','/api/meals',date=DATE)['items'] if m['id']==key)
        self.assertAlmostEqual(meal['totals']['kcal'], 174, delta=.01)
        new['items'][0]['grams'] = 200
        self.call('PUT',f'/api/meals/{key}',new)
        meal = next(m for m in self.call('GET','/api/meals',date=DATE)['items'] if m['id']==key)
        for nutrient in ('kcal','protein','carbs','fat'):
            self.assertAlmostEqual(meal['totals'][nutrient], food[nutrient] * 2, delta=.01)
        day = self.call('GET','/api/state',date=DATE)
        self.assertEqual(day['selectedDate'], DATE)
        self.call('DELETE',f'/api/meals/{key}')
        self.assertFalse(any(m['id']==key for m in self.call('GET','/api/meals',date=DATE)['items']))

    def test_workout_completion_and_calculations(self):
        exercise = self.call('GET','/api/state')['exercises'][0]
        target = {'date':DATE,'exerciseId':exercise['id'],'sets':3,'reps':5,'weight':60,'done':False}
        key = self.call('POST','/api/workouts',target)['id']
        self.call('PUT',f'/api/workouts/{key}',{'done':True})
        row = next(w for w in self.call('GET','/api/workouts',date=DATE)['items'] if w['id']==key)
        self.assertTrue(row['done'])
        self.assertAlmostEqual(row['volume'], 900)
        self.assertAlmostEqual(row['e1rm'], 70, delta=.1)
        self.call('DELETE',f'/api/workouts/{key}')

    def test_recovery_and_coach_without_key(self):
        for d, weight, hours in [('2026-03-20',70,7.5), ('2026-03-21',70.8,5.5)]:
            self.call('POST','/api/metrics',{'date':d,'weight':weight,'sleep':hours,'fatigue':3})
        rows = self.call('GET','/api/metrics',**{'from':'2026-03-20','to':'2026-03-21'})['items']
        self.assertEqual({(r['date'],r['weight'],r['sleep']) for r in rows},
                         {('2026-03-20',70,7.5),('2026-03-21',70.8,5.5)})
        state = self.call('GET','/api/state',date='2026-03-21')
        self.assertTrue(state['coach'])
        reply = self.call('POST','/api/coach',{'text':'今天的训练怎么安排？'})
        self.assertTrue(any(isinstance(v,str) and len(v)>5 for v in reply.values()))
        with self.assertRaises(HTTPError) as fail:
            self.call('POST','/api/photo',{})
        self.assertEqual(fail.exception.code,503)

    def test_invalid_portion_rejected_without_saving(self):
        food = self.call('GET','/api/state')['foods'][0]
        before = self.call('GET','/api/meals',date=DATE)['items']
        with self.assertRaises(HTTPError) as fail:
            self.call('POST','/api/meals',{'date':DATE,'name':'晚餐',
                      'items':[{'foodId':food['id'],'grams':-1}]})
        self.assertIn(fail.exception.code,(400,422))
        self.assertEqual(before,self.call('GET','/api/meals',date=DATE)['items'])

    def test_week_summary_excludes_missing_days_and_export_is_scoped(self):
        d='2025-08-10'
        rice=next(f for f in self.call('GET','/api/state')['foods'] if f['name']=='米饭')
        self.call('POST','/api/meals',{'date':d,'name':'周报校验',
                  'items':[{'foodId':rice['id'],'grams':100}]})
        report=self.call('GET','/api/weekly',date=d)
        self.assertEqual((report['foodDays'],report['validDays'],report['averageKcal']), (1,0,None))
        self.call('PUT','/api/nutrition-day',{'date':d,'completed':True})
        report=self.call('GET','/api/weekly',date=d)
        self.assertEqual((report['foodDays'],report['validDays'],report['averageKcal']), (1,1,116))
        self.assertEqual(report['start'],'2025-08-04')
        exported=self.call('GET','/api/export')
        self.assertEqual(exported['mode'],'personal')
        self.assertTrue(any(m['name']=='周报校验' for m in exported['meals']))
        self.assertFalse(any(m['name']=='周报校验' for m in self.call('GET','/api/export',mode='demo')['meals']))

    def test_same_day_metrics_merge_and_rules_respond(self):
        d='2025-07-09'
        first=self.call('POST','/api/metrics',{'date':d,'weight':74})
        second=self.call('POST','/api/metrics',{'date':d,'sleep':5})
        self.assertEqual(first['id'],second['id'])
        rows=self.call('GET','/api/metrics',date=d)['items']
        self.assertEqual([(r['weight'],r['sleep']) for r in rows], [(74,5)])
        self.assertIn('恢复',self.call('GET','/api/coach',date=d)['title'])


    def test_training_planner_preview_uses_pending_split_without_saving(self):
        path = '/api/training-planner'
        scope = {'mode': 'demo', 'date': DATE}
        before = self.call('GET', path, **scope)
        workouts = self.call('GET', '/api/workouts', mode='demo')
        days = [['shoulders', 'chest'], ['glutes', 'core']]
        pending = {'split': 'upper-lower', 'splitDays': {'upper-lower': days}, 'goal': 'max-strength'}

        draft = self.call('POST', path + '/preview', pending, **scope)
        self.assertEqual(draft['settings']['splitDays']['upper-lower'], days)
        self.assertEqual(draft['draft']['goal']['id'], 'max-strength')
        self.assertEqual({tuple(day['bodyPartIds']) for day in draft['draft']['days']}, {tuple(day) for day in days})

        pending['splitDays']['upper-lower'] = [['shoulders'], ['shoulders']]
        with self.assertRaises(HTTPError) as error:
            self.call('POST', path + '/preview', pending, **scope)
        self.assertEqual(error.exception.code, 400)
        self.assertEqual(self.call('GET', path, **scope), before)
        self.assertEqual(self.call('GET', '/api/workouts', mode='demo'), workouts)


if __name__ == '__main__':
    unittest.main()
