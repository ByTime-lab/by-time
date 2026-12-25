"""Dated profile observations and optional meal planning estimates. Never issue a target on read."""
from datetime import date, timedelta
import json
import math

SCHEMA = """
CREATE TABLE IF NOT EXISTS diary_personal_fields(
 user_id INTEGER NOT NULL REFERENCES users(id),date TEXT NOT NULL,field TEXT NOT NULL,value TEXT NOT NULL,
 PRIMARY KEY(user_id,date,field)
);
CREATE TABLE IF NOT EXISTS diary_target_coverage(
 user_id INTEGER NOT NULL REFERENCES users(id),date TEXT NOT NULL,
 PRIMARY KEY(user_id,date)
);
CREATE TABLE IF NOT EXISTS diary_target_modes(
 user_id INTEGER NOT NULL REFERENCES users(id),date TEXT NOT NULL,mode TEXT NOT NULL,
 PRIMARY KEY(user_id,date)
);
"""
FIELDS = {"heightCm":"height","age":"age","sex":"sex"}
VALUES = ("固定","自动")


def first_exchange(db,uid):
    # Once actual dated values have been exchanged, a missing value or a deletion
    # must remain unknown, even if there was a first-run template on this machine.
    return db.execute("SELECT MIN(date) FROM diary_target_coverage WHERE user_id=?",(uid,)).fetchone()[0]


def mode_on(db, uid, day):
    item=db.execute("SELECT mode FROM diary_target_modes WHERE user_id=? AND date<=? ORDER BY date DESC LIMIT 1",
                    (uid,day)).fetchone()
    return item[0] if item else None


def set_mode(db, uid, day, mode):
    if mode is None:
        db.execute("DELETE FROM diary_target_modes WHERE user_id=? AND date=?", (uid,day))
    elif mode in VALUES:
        db.execute("INSERT OR REPLACE INTO diary_target_modes VALUES(?,?,?)",(uid,day,mode))
    else:
        raise ValueError("请选择自动估算或固定配餐目标。")


def observations(db, uid, first, last):
    for day,field,v in db.execute("SELECT date,field,value FROM diary_personal_fields "
                                  "WHERE user_id=? AND date BETWEEN ? AND ? ORDER BY date",(uid,first,last)):
        yield day,field,json.loads(v)


def remember(db, uid, day, field, value):
    # Keep explicit clears as local markers, so older measurements cannot resurface after clearing a field.
    db.execute("INSERT OR REPLACE INTO diary_personal_fields VALUES(?,?,?,?)",
               (uid,day,field,json.dumps(value,ensure_ascii=False)))


def track_edit(db,uid,day,old,current):
    for field,k in FIELDS.items():
        if current[k]!=old[k]:
            remember(db,uid,day,field,current[k] if current[k]!="未填写" else None)


def collect(db,uid,profile,first,last,add,hidden):
    observed=set()
    for day,field,value in observations(db,uid,first,last):
        observed.add(field)
        if value is None:
            continue
        if field=="heightCm" and value<80:
            hidden.add((day,"bio",field))
        else:
            add(day,"bio",field,value)
    today=date.today().isoformat()
    if first<=today<=last:
        # Existing desktop profiles lack dated entries. Present each once as a present-day confirmation.
        for field,k in FIELDS.items():
            value=profile.get(k)
            if field in observed or value in ("未填写",None):
                continue
            if db.execute("SELECT 1 FROM diary_personal_fields WHERE user_id=? AND field=?",(uid,field)).fetchone():
                continue
            if field=="heightCm" and value<80:
                hidden.add((today,"bio",field))
            else:
                add(today,"bio",field,value)


def apply_observations(store,db,uid,day,values):
    from .store import pack,profile_update
    p=store.read_profile(db,uid)
    updates={}
    for field,value in values.items():
        k=FIELDS[field]
        # A dated incoming measurement must not replace an undated present-day profile in the background.
        if day<date.today().isoformat() and p.get(k) not in ("未填写",None) and not db.execute(
            "SELECT 1 FROM diary_personal_fields WHERE user_id=? AND field=?",(uid,field)).fetchone():
            remember(db,uid,date.today().isoformat(),field,p[k])
        remember(db,uid,day,field,value)
        latest=db.execute("SELECT value FROM diary_personal_fields WHERE user_id=? AND field=? ORDER BY date DESC LIMIT 1",
                          (uid,field)).fetchone()
        v=json.loads(latest[0])
        updates[k]="未填写" if k=="sex" and v is None else v
    if updates:
        db.execute("UPDATE user_profiles SET data=? WHERE user_id=?",(pack(profile_update(p,updates)),uid))


def automatic(db,uid,day):
    """Same adult-only estimates as the plugin's profile. Never used to grade diary history."""
    from . import training_planner as plan
    from .store import Store
    as_of=min(date.today().isoformat(),day)
    missing={k:None for k in ("kcal","protein","carbs","fat")}
    p=Store.read_profile(db,uid)
    g=plan.GOAL_BY_ID.get(plan.settings(p)["goal"]) or next(
        (plan.GOAL_BY_LEGACY[k] for k in p.get("goals",[]) if k in plan.GOAL_BY_LEGACY),None)
    recent=(date.fromisoformat(as_of)-timedelta(days=29)).isoformat()
    since=(date.fromisoformat(as_of)-timedelta(days=364)).isoformat()
    values={}
    for d,k,v in observations(db,uid,"0001-01-01",as_of):
        values[k]=None if k=="age" and d<since else v
    h,age,sex=(values.get(k) for k in ("heightCm","age","sex"))
    weights=[json.loads(r[0]).get("weight") for r in db.execute(
        "SELECT data FROM body_metrics WHERE user_id=? AND date BETWEEN ? AND ? ORDER BY date DESC",
        (uid,recent,as_of))]
    w=next((v for v in weights if v),None)
    f=p.get("trainingDays")
    if not all((w,h,age,sex,f,g)):
        return missing,"请核对近三十天体重、一年内年龄、身高、性别、训练目标与每周天数。"
    if not 19<=age<=78 or not 120<=h<=230:
        return missing,"资料超出估算范围，可使用固定目标。"
    cut,gain=g["id"]=="fat-loss",g["id"]=="muscle-gain"
    target=p.get("targetWeight")
    if cut and min(w,target or w)/(h/100)**2<18.5:
        return missing,"当前或目标体重偏低，暂停自动减量。"
    reached=target and ((cut and w<=target) or (gain and w>=target))
    delta=0 if reached else -.05 if cut else .05 if gain else 0
    rest=10*w+6.25*h-5*age+(5 if sex=="男" else -161)
    factor=1.35 if f<=2 else 1.45 if f<=4 else 1.55
    kcal=round(rest*factor*(1+delta)/10)*10
    lifts=bool(db.execute("SELECT 1 FROM performance_benchmarks WHERE user_id=? AND date BETWEEN ? AND ? "
                          "AND metric IN ('squat-max','bench-max','deadlift-max') LIMIT 1",(uid,recent,as_of)).fetchone())
    if not lifts:
        for row, in db.execute("SELECT data FROM workouts WHERE user_id=? AND date BETWEEN ? AND ?",(uid,recent,as_of)):
            r=json.loads(row)
            if (r.get("exerciseId") in (1,4,5) and r.get("weight") and 1<=r.get("reps",0)<=10 and
                    not r.get("perSide") and not r.get("failed") and r.get("completedSets") and
                    r.get("measure","reps")=="reps" and r.get("phase","work")=="work"):
                lifts=True
                break
    rate=1.8 if cut or gain or g["kind"] in ("strength","hypertrophy") or lifts else 1.6
    protein,fat=math.floor(w*rate+.5),math.floor(kcal*.28/9+.5)
    carbs=math.floor((kcal-protein*4-fat*9)/4+.5)
    if not (1400<=kcal<=5000 and 10<=protein<=400 and 10<=fat<=350 and 10<=carbs<=1000):
        return missing,"估算值超出可用范围，请核对档案或使用固定目标。"
    return dict(kcal=kcal,protein=protein,fat=fat,carbs=carbs),(
        f"按近期体重 {w:g} 公斤、每周训练 {f} 天及{g['name']}目标估算，仅用于配餐。")
