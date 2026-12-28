"""Offline daily health summaries. Keep source metadata local and separate from model input."""
from datetime import datetime, date, timedelta, timezone
import json
from hashlib import sha256
import re
from statistics import mean

SCHEMA = '''
CREATE TABLE IF NOT EXISTS device_readings(
    user_id INTEGER NOT NULL REFERENCES users(id), metric_id INTEGER NOT NULL REFERENCES body_metrics(id) ON DELETE CASCADE,
    field TEXT NOT NULL, source TEXT NOT NULL, collected TEXT NOT NULL, imported TEXT NOT NULL,
    PRIMARY KEY(user_id,metric_id,field)
);
CREATE TABLE IF NOT EXISTS device_receipts(
    user_id INTEGER NOT NULL REFERENCES users(id), fingerprint TEXT NOT NULL,
    metric_id INTEGER NOT NULL REFERENCES body_metrics(id) ON DELETE CASCADE,
    PRIMARY KEY(user_id,fingerprint)
);
'''
# Each observation is a daily total or daily summary, never an incremental counter.
UNITS = {'sleep':('小时',{'h':1,'min':1/60}), 'sleepQuality':('级',{'score':1}),
         'pulse':('次／分',{'bpm':1}), 'hrv':('毫秒',{'ms':1,'s':1000}),
         'respiratoryRate':('次／分',{'rpm':1}), 'steps':('步',{'count':1}),
         'activeEnergy':('千卡',{'kcal':1,'kJ':1/4.184}), 'activeMinutes':('分钟',{'min':1,'s':1/60}),
         'completedWorkouts':('次',{'count':1})}


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def fields():
    from .store import METRIC_NUMS
    return {k:{'name': METRIC_NUMS[k][0], 'unit': unit} for k,(unit,_) in UNITS.items()}


def samples(data):
    from .store import prepare_metric, label
    if not isinstance(data, dict) or set(data) != {'source','records'}:
        raise ValueError('请选择含设备来源和每日汇总的健康文件。')
    source = label(data['source'], 60)
    if not source or any(ord(c)<32 for c in source):
        raise ValueError('请提供设备来源。')
    records = data['records']
    if not isinstance(records,list) or not 1 <= len(records) <= 366:
        raise ValueError('一次可导入一至三百六十六条每日汇总。')
    chosen = {}
    count = 0
    for row in records:
        if not isinstance(row,dict) or set(row) != {'at','values'} or not isinstance(row['values'], dict):
            raise ValueError('请核对每条记录的采集时间和指标。')
        stamp = row['at']
        if not isinstance(stamp,str) or not re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d(?::\d\d)?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])',stamp):
            raise ValueError('采集时间必须包含日期、时分和时区偏移。')
        try:
            at = datetime.fromisoformat(stamp.replace('Z','+00:00'))
            local = at.astimezone().date().isoformat()
        except (ValueError, OverflowError, OSError):
            raise ValueError('健康数据的采集时间无效。') from None
        if at > datetime.now(timezone.utc):
            raise ValueError('实际数据的采集时间不能在未来。')
        for key, raw in row['values'].items():
            if key not in UNITS:
                raise ValueError('健康文件包含未支持的指标，请核对格式。')
            if raw is None or (isinstance(raw,list) and len(raw)==2 and raw[0] is None):
                continue
            if (not isinstance(raw, list) or len(raw)!=2 or type(raw[0]) not in (float,int)
                    or not isinstance(raw[1],str) or raw[1] not in UNITS[key][1] or abs(raw[0])>100000000):
                raise ValueError('健康指标应为数值与对应单位，空值请留空。')
            value = prepare_metric({'date':local, key:raw[0]*UNITS[key][1][raw[1]]})[key]
            obs = dict(date=local, field=key, value=value, at=at.isoformat(), source=source,
                       fingerprint=digest([source,at.astimezone(timezone.utc).isoformat(),key,value]))
            previous = chosen.get((local,key))
            if previous:
                before = datetime.fromisoformat(previous['at'])
                if at == before and previous['value'] != value:
                    raise ValueError('同一采集时刻出现不同数值，请先核对文件。')
            if not previous or at>before:
                chosen[local,key] = obs
            count += 1
    if not chosen:
        raise ValueError('文件中没有有效指标。')
    return list(chosen.values()), count-len(chosen)


def preview(store, db, uid, data):
    from . import diary_guard, metric_changes
    rows, duplicates = samples(data)
    relevant = {x['date'] for x in rows}
    existing = store.records(db, uid, 'metrics', min(relevant), max(relevant))
    saved = {m['date']:m for m in metric_changes.decorate(db, uid, [m for m in existing if m['date'] in relevant])}
    outstanding = []
    for x in rows:
        found = db.execute('SELECT 1 FROM device_receipts WHERE user_id=? AND fingerprint=?',
                           (uid,x['fingerprint'])).fetchone()
        old = saved.get(x['date'],{}).get(x['field'])
        if found or old == x['value']:
            duplicates += 1
        else:
            outstanding.append({**x,'old':old})
    # Equal values are not proof that a user is still editing the same
    # reading. Reject a late preview after replacement or reauthorization.
    marks = [(d, saved[d]['metricIdentity'], saved[d]['metricVersion']) for d in sorted(saved)]
    return dict(rows=outstanding,fields=fields(),duplicates=duplicates,
                token=digest([uid, diary_guard.stamp(db,uid), marks, outstanding, duplicates]))


def apply(store, db, uid, data):
    if data.get('confirm') is not True or type(data.get('overwrite',False)) is not bool:
        raise ValueError('请先核对本次健康数据。')
    if not db.in_transaction:
        db.execute('BEGIN IMMEDIATE')
    batch = preview(store,db,uid,data.get('file'))
    if data.get('token') != batch['token']:
        raise ValueError('健康记录已变化，请重新预览。')
    grouped = {}
    for x in batch['rows']:
        if x['old'] is None or data.get('overwrite'):
            grouped.setdefault(x['date'],[]).append(x)
    imported = datetime.now().astimezone().isoformat(timespec='seconds')
    saved = 0
    for selected, rows in grouped.items():
        entry = {'date':selected, **{x['field']:x['value'] for x in rows}}
        ident = store.write(db,uid,'metrics','POST',None,entry)['id']
        for x in rows:
            db.execute('INSERT OR REPLACE INTO device_readings VALUES(?,?,?,?,?,?)',
                       (uid,ident,x['field'],x['source'],x['at'],imported))
            db.execute('INSERT INTO device_receipts VALUES(?,?,?)',(uid,x['fingerprint'],ident))
            saved += 1
    return dict(saved=saved,skipped=len(batch['rows'])-saved,duplicates=batch['duplicates'])


def status(db, uid):
    rows = db.execute('SELECT d.source,d.collected,d.imported,m.date,d.field FROM device_readings d '
                      'JOIN body_metrics m ON m.id=d.metric_id AND m.user_id=d.user_id WHERE d.user_id=? '
                      'ORDER BY d.imported DESC,d.collected DESC LIMIT 50',(uid,)).fetchall()
    return dict(connected=False, history=[dict(r) for r in rows], fields=fields())


def trends(metrics, today):
    end = date.fromisoformat(today)
    days = [(end-timedelta(days=n)).isoformat() for n in (0,2,9)]
    result = []
    for key in ('pulse','respiratoryRate','hrv','sleep','fatigue'):
        rows = [r for r in metrics if days[2]<=r['date']<=days[0] and r.get(key) is not None]
        current = [r[key] for r in rows if r['date']>=days[1]]
        previous = [r[key] for r in rows if r['date']<days[1]]
        if len(current)>=2 and len(previous)>=3:
            result.append(dict(field=key,current=round(mean(current),1),previous=round(mean(previous),1),
                               counts=[len(current),len(previous)]))
    return result
