"""有生效日期的能量目标、完成确认与按实际训练量生成的练后复盘。"""
from collections import defaultdict
from datetime import date, timedelta
from hashlib import sha256

from .workout_summary import comparison, movements, performed
from . import diary_targets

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
    since=diary_targets.first_exchange(db,uid)
    modes=list(db.execute("SELECT date,mode FROM diary_target_modes WHERE user_id=? AND date<=? ORDER BY date",(uid,end)))
    totals=defaultdict(float)
    meal_dates=set()
    unknown_dates=set()
    for m in meals:
        meal_dates.add(m["date"])
        if not m.get("totalsKnown",True):
            unknown_dates.add(m["date"])
        if m.get("items") or m.get("labelValues") or m.get("totalsKnown",True):
            totals[m["date"]]+=m["totals"]["kcal"]
    complete={r[0] for r in db.execute("SELECT date FROM meal_days WHERE user_id=?",(uid,))}
    result=[]
    for i in reversed(range(days)):
        d=(date.fromisoformat(end)-timedelta(days=i)).isoformat()
        t=next((t["energyTarget"] for t in reversed(targets) if t["date"]<=d
                and (not since or d<since or t["source"] not in ("初始参考","升级时的目标"))),None)
        if next((m for day,m in reversed(modes) if day<=d),None)=="自动":
            t=None
        low,high=(round(t*.9),round(t*1.1)) if t is not None else (None,None)
        k=round(totals[d]) if d in totals else None
        status="empty" if d not in meal_dates else "partial" if d not in complete else "unknown" if t is None or d in unknown_dates else "below" if k<low else "above" if k>high else "within"
        result.append(dict(date=d,kcal=k,target=t,low=low,high=high,status=status,completed=d in complete,
                           nutritionComplete=d in meal_dates and d not in unknown_dates))
    return result


def review(state):
    day = state["selectedDate"]
    today = defaultdict(list)
    previous = defaultdict(list)
    for w in state["workouts"]:
        if w["date"] == day:
            today[w["exerciseId"]].append(w)
        elif w["date"] < day and performed(w):
            previous[w["exerciseId"], w.get("phase", "work")].append(w)
    recorded = [w for group in today.values() for w in group if performed(w)]
    actions = movements(recorded)
    sets = sum(m["sets"] for m in actions)
    volume = round(sum(m["volume"] for m in actions), 1)
    done = sum(all(performed(w) == w["sets"] for w in group) for group in today.values())
    title = f"{len(actions)} 个动作 · {sets} 组" if actions else "当天还没有完成的训练"
    items = []
    discomfort = any(w.get("pain") and w["pain"].strip() not in ("无", "无不适", "没有", "无疼痛") for w in recorded)
    tired = any((w.get("fatigue") or 0) >= 8 for w in recorded)
    if discomfort:
        items.append("已记录不适。请暂停引起不适的动作，持续或明显的疼痛应咨询专业人员。")
    elif tired:
        items.append("本次疲劳较高，下次训练前留意恢复情况。")
    lines = [f"{day} · {title} · 负重训练量 {volume:g} 公斤"]
    if discomfort or tired:
        lines.append("本次记录了不适或较高疲劳，未附个人备注内容。")
    for m in actions:
        eid = m["exerciseId"]
        m["planned"] = sum(w["sets"] for w in today[eid])
        prior = previous[eid, m["phase"]]
        m["change"] = None
        if prior:
            d = max(w["date"] for w in prior)
            before = movements(w for w in prior if w["date"] == d)[0]
            m["change"] = comparison(m, before, d)
        m["text"] = m["detail"]
        if m["change"]:
            m["text"] += "　" + m["change"]["text"]
        lines.append(m["name"] + "　" + m["text"])
    out = "\n".join(lines)
    return dict(date=day, total=len(today), done=done, logged=len(actions), sets=sets,
                volume=volume, title=title, items=items, comparisons=actions,
                warmup=sum(m["warmup"] for m in actions), work=sum(m["work"] for m in actions),
                mobility=sum(m["mobility"] for m in actions), outboundSummary=out,
                previewToken=sha256(out.encode()).hexdigest())
