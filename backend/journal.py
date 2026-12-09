"""有生效日期的能量目标、完成确认与按实际训练量生成的练后复盘。"""
from collections import defaultdict
from datetime import date, timedelta
from hashlib import sha256
from itertools import groupby

TABLES = """
CREATE TABLE IF NOT EXISTS energy_targets(user_id INTEGER NOT NULL REFERENCES users(id),date TEXT NOT NULL,kcal INTEGER NOT NULL,source TEXT NOT NULL,PRIMARY KEY(user_id,date));
CREATE TABLE IF NOT EXISTS meal_days(user_id INTEGER NOT NULL REFERENCES users(id),date TEXT NOT NULL,PRIMARY KEY(user_id,date));
"""


def write_target(db,uid,d,kcal,source):
    db.execute("INSERT INTO energy_targets VALUES(?,?,?,?) ON CONFLICT(user_id,date) DO UPDATE SET kcal=excluded.kcal,source=excluded.source",(uid,d,kcal,source))


def history(db,uid):
    return [dict(date=d,energyTarget=k,source=s) for d,k,s in db.execute("SELECT date,kcal,source FROM energy_targets WHERE user_id=? ORDER BY date",(uid,))]


def energy_days(db,uid,meals,end,days):
    targets=history(db,uid)
    totals=defaultdict(float)
    meal_dates=set()
    unknown_dates=set()
    for m in meals:
        meal_dates.add(m["date"])
        if not m.get("totalsKnown",True):
            unknown_dates.add(m["date"])
        if m.get("items") or m.get("totalsKnown",True):
            totals[m["date"]]+=m["totals"]["kcal"]
    complete={r[0] for r in db.execute("SELECT date FROM meal_days WHERE user_id=?",(uid,))}
    result=[]
    for i in reversed(range(days)):
        d=(date.fromisoformat(end)-timedelta(days=i)).isoformat()
        t=next((t["energyTarget"] for t in reversed(targets) if t["date"]<=d),None)
        low,high=(round(t*.9),round(t*1.1)) if t is not None else (None,None)
        k=round(totals[d]) if d in totals else None
        status="empty" if d not in meal_dates else "partial" if d not in complete else "unknown" if t is None or d in unknown_dates else "below" if k<low else "above" if k>high else "within"
        result.append(dict(date=d,kcal=k,target=t,low=low,high=high,status=status,completed=d in complete,
                           nutritionComplete=d in meal_dates and d not in unknown_dates))
    return result


def _reps(workouts):
    return sum(w["completedSets"]*w["reps"]*(2 if w.get("perSide") else 1) for w in workouts
               if w.get("measure", "reps") == "reps" and w.get("phase", "work") == "work")


def _review_duration(workouts):
    return sum(w.get("durationSeconds",0)*w["completedSets"]/60 if w.get("durationSeconds") else w.get("minutes") or 0
               for w in workouts)


def _review_detail(workout):
    name = {"warmup":"热身 ", "mobility":"活动度 "}.get(workout.get("phase"), "")
    detail = name + f"{workout['completedSets']} 组"
    if workout.get("measure", "reps") == "reps":
        detail += f" × {workout['reps']} 次" + ("／侧" if workout.get("perSide") else "")
    if workout.get("distanceMeters"):
        detail += f" × {workout['distanceMeters']:g} 米"
    if workout.get("durationSeconds"):
        detail += f" × {workout['durationSeconds']:g} 秒"
    elif workout.get("minutes"):
        detail += f"（{workout['minutes']:g} 分钟）"
    if workout.get("weight"):
        detail += f" × {workout['weight']:g} 公斤"
    return detail


def review(state):
    day=state["selectedDate"]
    ws=state["workouts"]
    onday=[w for w in ws if w["date"]==day]
    logged=[w for w in onday if w["completedSets"]>0]
    volume=round(sum(w["volume"] for w in logged),1)
    sets=sum(w["completedSets"] for w in logged)
    done=sum(w["done"] for w in onday)
    title=f"完成 {sets} 组，已练 {len(logged)} 项" if logged else "这天还没有已完成的训练"
    items=([f"已完成全部组数的动作有 {done} 项。按实际完成组数计算，负重训练量共 {volume:g} 公斤。"] if logged else ["先记录一个动作的实际完成组数，再查看复盘。"])
    discomfort=any(w.get("pain") and w["pain"].strip() not in ("无","无不适","没有","无疼痛") for w in logged)
    tired=any((w.get("fatigue") or 0)>=8 for w in logged)
    if discomfort:
        items.append("你记录了训练不适。请暂停引起不适的动作，持续或明显的疼痛应咨询专业人员。")
    elif tired:
        items.append("本次记录有较高疲劳，下次安排前先回顾睡眠和主观感受。")
    elif logged:
        partial=next((w for w in logged if w["completedSets"]<w["sets"]),None)
        if partial:
            items.append(f"「{partial['name']}」已做 {partial['completedSets']} 组，原计划 {partial['sets']} 组。可以编辑这项记录，补记提前结束的原因，供下次安排训练时参考。")
        elif all(w.get("effort") is None and w.get("reserve") is None for w in logged):
            items.append(f"「{logged[0]['name']}」已记下组数和次数。再补一项主观强度或剩余次数，下次就能判断相同负重是否比这次轻松。")
    comparisons=[]
    lines=[f"训练日期：{day}。已练动作条目 {len(logged)} 项，完成 {sets} 组，外部负重训练量 {volume:g} 公斤。"]
    if discomfort or tired:
        lines.append("本次记录了不适或较高疲劳，未附个人备注内容。")
    for eid,records in groupby(sorted(logged,key=lambda w:w["exerciseId"]),key=lambda w:w["exerciseId"]):
        group=list(records)
        previous=[w for w in ws if w["exerciseId"]==eid and w["date"]<day and w["completedSets"]]
        name=group[0]["name"]
        v=sum(w["volume"] for w in group)
        count=sum(w["completedSets"] for w in group)
        if previous:
            d=max(w["date"] for w in previous)
            prior=[w for w in previous if w["date"]==d]
            delta=v-sum(w["volume"] for w in prior)
            reps,pd=_reps(group),_reps(prior)
            if not v and all(w.get("minutes") or w.get("durationSeconds") for w in group+prior):
                a,b=_review_duration(group),_review_duration(prior)
                text=f"此次记录 {a:.2f} 分钟，上次（{d}）{b:.2f} 分钟。"
            elif not any((reps,pd,v)):
                text=f"此次 {count} 组，上次 {sum(w['completedSets'] for w in prior)} 组。"
            else:
                comparison=("持平" if abs(delta)<.05 else ("增加 " if delta>0 else "减少 ")+f"{abs(delta):g} 公斤") if v or any(w["volume"] for w in prior) else ("持平" if reps==pd else ("增加 " if reps>pd else "减少 ")+f"{abs(reps-pd)} 次")
                metric="负重训练量" if v or any(w["volume"] for w in prior) else "实际次数"
                text=f"此次 {count} 组，共 {reps} 次。与上次（{d}）相比，{metric}{comparison}。"
        else:
            text=f"此次 {count} 组。没有更早的同动作记录，暂不比较。"
        actual="、".join(_review_detail(w) for w in group)
        text=actual+"。"+text
        comparisons.append({"name":name,"text":text})
        lines.append(name+"："+text)
    if logged and not previous_available(comparisons):
        items.append("这次记录会成为下次比较的起点。")
    out="\n".join(lines)
    return dict(date=day,total=len(onday),done=done,logged=len(logged),sets=sets,volume=volume,title=title,items=items,comparisons=comparisons,outboundSummary=out,previewToken=sha256(out.encode()).hexdigest())

def previous_available(comparisons):
    return any("没有更早" not in c["text"] for c in comparisons)
