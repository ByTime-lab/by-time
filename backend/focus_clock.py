"""One transient workout clock per local profile. Never exported or synced."""
from datetime import date
from secrets import token_hex
from time import time

from . import diary_guard
from .diary_sync import digest

SCHEMA = """
CREATE TABLE IF NOT EXISTS focus_clock(
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE, day TEXT NOT NULL,
    started INTEGER NOT NULL, last_id INTEGER, rest_until INTEGER NOT NULL,
    evidence TEXT NOT NULL, version TEXT NOT NULL
);
"""


def _evidence(db, uid, day):
    # Any edit to actual work (including delete and reuse of a local ID) makes
    # a wall-clock inference unsafe. A change only to future sets need not.
    marks = [tuple(x) for x in db.execute("""
        SELECT w.id, s.version FROM workouts w JOIN workout_stamps s ON s.workout_id=w.id
        WHERE w.user_id=? AND w.date=? AND (json_extract(data,'$.completedSets')>0
          OR json_extract(data,'$.done') OR json_extract(data,'$.failed'))
        ORDER BY w.id""", (uid, day))]
    return digest([uid, day, diary_guard.stamp(db, uid), marks])


def read(db, uid, day):
    if day != date.today().isoformat():
        return None
    row = db.execute("""SELECT started,last_id,rest_until,evidence,version FROM focus_clock
                       WHERE user_id=? AND day=?""", (uid, day)).fetchone()
    if not row or row[0] > time() or row[3] != _evidence(db, uid, day):
        return None
    return dict(startedAt=row[0],lastId=row[1],restUntil=row[2],version=row[4])


def _write(db, uid, day, started, last=None, rest=0):
    db.execute("INSERT OR REPLACE INTO focus_clock VALUES(?,?,?,?,?,?,?)",
               (uid, day, started, last, rest, _evidence(db, uid, day), token_hex(16)))


def stop(db, uid, day):
    db.execute("DELETE FROM focus_clock WHERE user_id=? AND day=?", (uid, day))


def planning(db, uid, day):
    cursor=read(db,uid,day)
    if not cursor:
        return None
    now=int(time())
    return dict(elapsed=(now-cursor['startedAt'])//60,
                due=max(0,cursor['restUntil']-now) if cursor['lastId'] else None,
                version=cursor['version'])


def resting(clock):
    return clock and clock["restUntil"]>time()


def _pending(db, uid, day):
    return db.execute("""SELECT 1 FROM workouts WHERE user_id=? AND date=?
        AND NOT COALESCE(json_extract(data,'$.failed'),0)
        AND NOT COALESCE(json_extract(data,'$.done'),0) LIMIT 1""",(uid, day)).fetchone()


def task(db, uid, day, status):
    if status != 'active':
        stop(db, uid, day)
    elif day == date.today().isoformat() and not read(db, uid, day):
        if _pending(db, uid, day):
            _write(db,uid,day,int(time()))


def after_step(db, uid, day, previous, action, original, saved):
    if not previous:
        return
    if not _pending(db, uid, day):
        stop(db,uid,day)
        return
    last, rest = previous['lastId'], previous['restUntil']
    if action in ('complete','fail'):
        seconds = original.get('rest')
        if seconds is None:
            seconds = 60 if original.get('phase') == 'mobility' else 90
        last, rest = saved, int(time())+seconds if seconds else 0
    elif action == 'undo' and last == saved:
        last, rest = None, 0
    _write(db, uid, day, previous['startedAt'], last, rest)


def adjust(db, uid, day, data):
    current = read(db, uid, day)
    if (not current or not isinstance(data, dict) or data.keys() != {'version','action'}
        or current['version'] != data['version'] or data['action'] not in ('extend','skip')
        or current['restUntil'] <= time()):
        raise ValueError('休息已结束或训练已更新，请重新读取。')
    until = current['restUntil']+15 if data['action']=='extend' else 0
    if until > time()+3600:
        raise ValueError('休息不能超过 60 分钟。')
    _write(db, uid, day, current['startedAt'], current['lastId'], until)
    return read(db, uid, day)
