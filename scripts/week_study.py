"""Replay fourteen synthetic diary checkpoints. No network or external diary access.

Run from the project root: python -B -m scripts.week_study
"""
from collections import Counter
from contextlib import closing
from datetime import date, datetime, time, timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from backend import daily_tasks, day_fit, exercise_catalog, schedule, week_agent
from backend.store import EXERCISES, Store


START = date(2024, 1, 8)
LOG = (
    "正常", "加班", "球赛", "少睡", "漏练", "器械不可用", "全天忙碌",
    "正常", "器械不可用", "漏练", "球赛", "加班", "少睡", "临时时长",
)


def _seed(store, db, anchor, event):
    def day(n):
        return (anchor+timedelta(days=n)).isoformat()

    def row(offset, exercise, **data):
        value=dict(exerciseId=exercise,date=day(offset),weight=60,sets=6,reps=5,
                   rest=180,completedSets=0)
        return store.write(db,2,"workouts","POST",None,{**value,**data})["id"]

    # Four sessions, one fixed. The last session is protected even if moving
    # it would allow a more compact sequence.
    due = -1 if event=="漏练" else 0
    main = row(due,1)
    row(2,4)
    row(4,6)
    row(6,4)
    daily_tasks.update(db,2,day(6),dict(task="training",clock="18:30"))
    row(-3,4,completedSets=6,effort=7)
    constraints={}
    if event in {"加班","全天忙碌"}:
        schedule.add_busy(db,2,day(0),dict(start="17:00",end="20:15" if event=="加班" else "22:00"))
    if event=="球赛":
        ball=exercise_catalog.register(db,2,dict(name="篮球比赛",kind="有氧",confirm=True),EXERCISES,{})
        row(1,ball,weight=0,sets=1,reps=1,measure="seconds",durationSeconds=3600)
    if event=="少睡":
        store.write(db,2,"metrics","POST",None,dict(date=day(0),sleep=5.5))
    if event=="器械不可用":
        constraints["unavailable"]={day(0):["杠铃"]}
    if event=="临时时长":
        constraints["minutes"]={day(0):18}
    return main, constraints


def _baseline(store, db, now, constraints):
    """Only rebuild on a disruption. Ordered earliest-fit, retain locks first."""
    origin=now.date().isoformat()
    dates=[week_agent._day(origin,i) for i in range(7)]
    catalog=store.exercise_map(db,2)
    limits=week_agent._constraints(constraints,set(dates),catalog)
    plan=schedule.settings(db,2)
    days={}
    rows=store.records(db,2,"workouts",week_agent._day(origin,-1),dates[-1])
    for d in [week_agent._day(origin,-1),*dates]:
        entries=[r for r in rows if r["date"]==d]
        days[d]=week_agent._day_info(db,2,d,entries,now,plan,{},catalog,limits)
        days[d]["missed"]=d<origin
    metrics=store.records(db,2,"metrics",origin,origin)
    short=any(r.get("sleep") is not None and r["sleep"]<6 for r in metrics)
    if not any(week_agent._issue(d,days,origin,catalog,short) for d in days.values()):
        return _observed(store,db)
    fixed=[d for d in days.values() if d["state"]=="fixed" and d["rows"]]
    pending=[d for d in days.values() if d["state"]!="fixed" and d["rows"]]
    assigned={item["rows"][0]["id"]:(item["date"],item["clock"],item["minutes"],item["rows"][0]["sets"])
              for item in fixed}
    slots={key:dict(d) if d["state"]=="fixed" else dict(d,rows=[],parts=set()) for key,d in days.items()}
    for source in pending:
        for d in dates:
            slot=slots[d]
            if slot["rows"] or slot["state"]=="fixed":
                continue
            if week_agent._blocked(slot,source["rows"],catalog):
                continue
            if week_agent._overlap(source["parts"],week_agent._adjacent(slots,d)):
                continue
            kept=source["rows"]
            if short and d<=dates[1] or week_agent._required(kept)>slot["limit"]:
                kept=week_agent._short(kept,slot["limit"])
            if not kept:
                continue
            fit=day_fit.fit(kept,slot["limit"])
            if not fit["feasible"] or fit["removed"]:
                continue
            length=slot["limit"] if kept==source["rows"] else fit["totalMinutes"]
            at=schedule.first_free(slot["busy"],daily_tasks.minutes(slot["clock"]),slot["end"],length)
            if at is None:
                continue
            assigned[kept[0]["id"]]=(d,schedule.clock(at),length,kept[0]["sets"])
            slots[d]=dict(slot,rows=kept,parts=source["parts"],missed=False)
            break
    return assigned


def _observed(store, db):
    config=schedule.settings(db,2)
    result={}
    for row in store.records(db,2,"workouts"):
        if row["completedSets"]:
            continue
        d=row["date"]
        if db.execute("SELECT 1 FROM daily_tasks WHERE user_id=2 AND date=? AND task='training' "
                      "AND status='skipped'",(d,)).fetchone():
            continue
        result[row["id"]]=(d,*schedule.window(db,2,d,config),row["sets"])
    return result


def _local(store, db, now, constraints):
    """Call the production solver and actually accept one proposed change."""
    draft=week_agent.dispatch(store,db,2,"preview",dict(constraints=constraints),now=now)
    for change in draft["changes"]:
        choice=change["choices"][0]
        body=dict(confirm=True,requestId="week-replay",token=draft["token"],choice=choice["key"],
                  constraints=constraints)
        week_agent.dispatch(store,db,2,"apply",body,now=now)
        break
    return _observed(store,db)


def _score(before, after, today, event, main):
    """Independent event constraints. Omitting a task is never a free success."""
    due=today.isoformat()
    locked={k for k,v in before.items() if v[0]==week_agent._day(due,6)
            or event=="球赛" and v[0]==week_agent._day(due,1)}
    changed={k for k,v in before.items() if after.get(k)!=v}
    affected={main} if event!="正常" else set()
    bad=set(before)-set(after)
    dates={}
    for k,(d,clock,length,sets) in after.items():
        if d<due or d>week_agent._day(due,6) or daily_tasks.minutes(clock)+length>22*60:
            bad.add(k)
        # Validate whole-set time independently of either search order.
        # Six 5-rep sets, 3 min rest, 5 min prep + 1 min setup.
        if k not in locked and length*60 < 360 + sets*30 + (sets-1)*180:
            bad.add(k)
        if d in dates:
            bad.add(k)
        dates[d]=k
        if event=="球赛" and k==main and abs((date.fromisoformat(d)-today).days-1)<=1:
            bad.add(k)
        if d==due:
            if event=="全天忙碌" or event=="加班" and clock<"20:15":
                bad.add(k)
            if event=="器械不可用" and k not in locked:
                bad.add(k)
            if event=="临时时长" and length>18:
                bad.add(k)
        if event=="少睡" and d<=week_agent._day(due,1) and sets>=6:
            bad.add(k)
    return dict(infeasible=len(bad), locked=len(locked&changed), unnecessary=len(changed-affected-locked),
                omitted=len(set(before)-set(after)), changed=len(changed))


def run():
    log=[]
    totals={"full":Counter(),"local":Counter()}
    cache=Path(__file__).resolve().parents[1]/".cache"/"week-study"
    if cache.resolve()!=cache:
        raise RuntimeError("周计划实验目录不能指向其他位置。")
    cache.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=cache,prefix="week-") as tmp:
        store=Store(Path(tmp)/"synthetic-week.sqlite3")
        with closing(store.connect()) as db:
            for i,event in enumerate(LOG):
                db.execute("SAVEPOINT checkpoint")
                try:
                    anchor=START+timedelta(days=i)
                    now=datetime.combine(anchor,time(8))
                    main,constraints=_seed(store,db,anchor,event)
                    before=_observed(store,db)
                    entry=dict(day=anchor.isoformat(),event=event)
                    for key,model in (("full",_baseline),("local",_local)):
                        after=model(store,db,now,constraints)
                        result=_score(before,after,anchor,event,main)
                        totals[key].update(result)
                        entry[key]=result
                    log.append(entry)
                finally:
                    db.execute("ROLLBACK TO checkpoint")
                    db.execute("RELEASE checkpoint")
    return dict(events=log,summary={k:dict(c) for k,c in totals.items()})


if __name__=="__main__":
    print(json.dumps(run(),ensure_ascii=False,indent=2))
