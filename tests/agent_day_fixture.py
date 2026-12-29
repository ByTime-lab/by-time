"""Disposable companion for agent_worker_contract. No network, device or desktop process."""
from contextlib import closing
from datetime import date, datetime
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend import (activity_trends, daily_tasks, day_agent, diary_auto, journal, meal_budget, next_meal,
                     reminders, schedule, workout_sets)
from backend.store import Store


def emit(obj):
    print(json.dumps(obj, ensure_ascii=True, allow_nan=False), flush=True)


def receive():
    return json.loads(input())


def transfer(payload):
    # IO stays on the test pipes. No profile, device id or handshake data in diagnostics.
    emit(dict(request=payload))
    return receive()


def start(store, db, day, adjust=False):
    assert day == date.today().isoformat()
    info = transfer(dict(action="identity"))
    scopes = ["meals", "training", "schedule", "reviews"]
    if adjust:
        scopes.append("recovery")
    cfg = {**diary_auto.new_grant(info["origin"], day, scopes), "account":info["account"]}
    response = transfer({k:v for k,v in dict(cfg, confirm=True, action="enroll").items() if k != "origin"})
    with db:
        diary_auto.bind(db, cfg, response)
        store.write(db,2,"profile","PUT",None,dict(nutritionMode="固定", energyTarget=2140,
                    proteinTarget=119,carbsTarget=250,fatTarget=66))
        schedule.save(db,2,dict(notifyTraining=True,training="20:40"))


def sync(store, db, now):
    store.reminder_sync_status = lambda: dict(code="syncing", enabled=True, verified=False)
    for _ in range(4):
        result = diary_auto.Cycle(store,diary_auto.grant(db),transfer).run()
        for name in ("invalid","legacy","holds","conflicts","checkMeals"):
            if result[name]:
                raise ValueError(name)
        if not result["again"]:
            # Stand in for the desktop's live session after this synthetic
            # cycle has verified its owner, versions and outstanding changes.
            store.reminder_sync_status = lambda: dict(code="on", enabled=True, verified=True,
                                                       checked=result["checked"],checkedSince=now.astimezone().isoformat())
            return
    raise ValueError("loop")


def view(store, db, day, now):
    state = store.state(db,2,day)
    a = daily_tasks.timeline(db,2,state,now)
    task = next(row for row in a["items"] if row["key"]=="training")
    row = activity_trends.report(store,db,2,day,28)["rows"][-1]
    assert row == activity_trends.report(store,db,2,day,7)["rows"][-1]
    assert (row["completedSets"] or 0) == a["completed"]
    assert row["volume"] == state["summary"]["volume"] == journal.review(state)["volume"]
    if row["task"]:
        assert task["status"] == row["task"]["status"]
    balance = next_meal.recommend(db,2,day,state["meals"])
    energy = state["energyDay"]
    kcal = energy["known"]["kcal"]
    assert kcal == state["summary"]["known"]["kcal"]
    assert energy["kcal"] == (None if kcal is None else round(kcal))
    if state["meals"]:
        assert balance["remaining"]["kcal"] == energy["remaining"]["kcal"] == round(2140-kcal,2)
    version=db.execute("SELECT version FROM diary_head WHERE user_id=2 AND day=?",(day,)).fetchone()
    pending=[r["at"][11:16] for r in reminders.events(store,db,2,now)
             if r["task"]=="training" and r["date"]==day and r["status"] in ("scheduled","later")]
    assert len(pending)<=1
    budget = meal_budget.for_day(db,2,day,state["meals"])
    sleep = next((r.get("sleep") for r in state["metrics"] if r["date"]==day),None)
    window = schedule.window(db,2,day,schedule.settings(db,2))
    return dict(minutes=window[1],sleep=sleep,reserved=budget["reserved"],available=budget["available"],
                version=version[0] if version else 0, meals=len(state["meals"]),kcal=kcal,known=energy["known"],
                remaining=balance["remaining"]["kcal"], workouts=len(state["workouts"]),sets=a["total"],
                completed=a["completed"],volume=row["volume"],reviews=row["reviewCount"],
                start=task["time"] if task["customTime"] else None, status=task["status"] if row["task"] else None,
                reminder=pending[0] if pending else None)


def run(path):
    request = receive()
    day = request["day"]
    store = Store(path)
    old = None
    with closing(store.connect()) as db:
        start(store,db,day,request.get("adjust") is True)
    emit(dict(ready=True))
    for line in sys.stdin:
        step=json.loads(line)
        now=datetime.fromisoformat(day+"T"+step["clock"])
        op=step["op"]
        if op=="restart":
            store=Store(path)
        with closing(store.connect()) as db:
            if op in ("sync","restart","snooze","claim","dismiss-old","silent","complete-bench","shorten"):
                sync(store,db,now)
            if op in ("sync","restart"):
                pass
            elif op=="shorten":
                state=store.state(db,2,day)
                timeline=daily_tasks.timeline(db,2,state,now)
                row=next(w for w in state["workouts"] if w["id"]==timeline["exercise"])
                frame=dict(date=day,constraints=dict(minutes=12,remaining=True,keep=row["exerciseId"]))
                options=day_agent.dispatch(store,db,2,"preview",frame,now=now)
                primary=options["options"][0]
                assert primary["seconds"]==step["seconds"]==620
                assert primary["keptSets"]==2 and primary["removedSets"]==2
                result=day_agent.dispatch(store,db,2,"apply",dict(frame,confirm=True,choice=primary["id"],
                        requestId="desktop-remaining-bench",token=options["token"]),now=now)
                assert result["applied"]
                sync(store,db,now)
            elif op=="complete-bench":
                state=store.state(db,2,day)
                timeline=daily_tasks.timeline(db,2,state,now)
                row=next(w for w in state["workouts"] if w["id"]==timeline["exercise"])
                assert row["weight"]==95 and row["reps"]==5 and not row["done"]
                assert timeline["completed"]==5 and state["summary"]["volume"]==855
                with db:
                    payload=dict(date=day,id=row["id"],action="complete",reps=5,weight=95,
                                 requestId="desktop-completes-bench",
                                 revision=workout_sets.revision(db,2,state["workouts"]))
                    workout_sets.step(store,db,2,payload)
                    assert workout_sets.step(store,db,2,payload)["alreadySaved"]
                sync(store,db,now)
            elif op=="snooze":
                with db:
                    old=reminders.claim(store,db,2,now,"test")
                    assert old and old["task"]=="training"
                    accepted=reminders.receipt(store,db,2,dict(old,outcome="accepted"),now)
                    reminders.change(store,db,2,dict(accepted,claimId=old["claimId"],action="later"),now)
            elif op=="dismiss-old":
                assert old
                with db:
                    try:
                        reminders.change(store,db,2,dict(old,action="dismiss"),now)
                    except ValueError:
                        pass
                    else:
                        raise AssertionError("stale")
                    assert reminders.claim(store,db,2,now,"test") is None
            elif op=="claim":
                with db:
                    latest=reminders.claim(store,db,2,now,"test")
                    assert latest and latest["task"]=="training"
                    assert not reminders.claim(store,db,2,now,"web")
                    accepted=reminders.receipt(store,db,2,dict(latest,outcome="accepted"),now)
                    reminders.change(store,db,2,dict(accepted,action="dismiss"),now)
            elif op=="silent":
                with db:
                    assert reminders.claim(store,db,2,now,"test") is None
            else:
                raise ValueError("unexpected")
            emit(dict(view=view(store,db,day,now)))


if __name__=="__main__":
    if not __debug__:
        raise SystemExit(2)
    try:
        tmp=ROOT/".cache"/"test-tmp"
        if tmp.resolve()!=tmp:
            raise ValueError("unexpected")
        tmp.mkdir(parents=True,exist_ok=True)
        with TemporaryDirectory(dir=tmp) as root:
            run(Path(root)/"isolated.sqlite3")
    except Exception as error:
        # Never print an exchange payload, local pathname or a returned URL.
        tag = str(error) if str(error) in ("invalid","legacy","holds","conflicts","checkMeals","loop") else type(error).__name__
        tb = error.__traceback__
        while tb.tb_next is not None:
            tb = tb.tb_next
        emit(dict(failure=tag,line=tb.tb_lineno))
        raise SystemExit(1)
