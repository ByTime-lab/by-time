"""Planned meals are separate from consumption. One current plan per date and slot."""
from datetime import date
import json

from . import daily_tasks
from .formulas import meal_totals, number

SCHEMA = """
CREATE TABLE IF NOT EXISTS planned_meals(
    user_id INTEGER NOT NULL REFERENCES users(id), date TEXT NOT NULL, slot TEXT NOT NULL,
    data TEXT NOT NULL, PRIMARY KEY(user_id,date,slot)
);
"""
SLOTS = {"breakfast":"早餐","lunch":"午餐","dinner":"晚餐","snack":"加餐","other":"其他"}


def validate(key, value):
    from .store import FOOD_MAP
    if key not in SLOTS or not isinstance(value,dict) or value.keys()-{"items","status","start","end"}:
        raise ValueError("请核对餐次和计划内容。")
    items=value.get("items")
    if not isinstance(items,list) or not 1<=len(items)<=30 or value.get("status") not in ("planned","done","skipped"):
        raise ValueError("每餐计划请填写 1 至 30 项食物，确认安排状态。")
    for item in items:
        if (not isinstance(item,dict) or set(item)!={"foodId","grams"} or type(item["foodId"]) is not int
                or item["foodId"] not in FOOD_MAP or type(item["grams"]) not in (int,float)
                or number(item["grams"],"计划份量",.1,10000)!=item["grams"]):
            raise ValueError("请核对食物编号和计划克数。")
    if "start" in value:
        daily_tasks.minutes(value["start"])
    if "end" in value and ("start" not in value or daily_tasks.minutes(value["end"])<=daily_tasks.minutes(value["start"])):
        raise ValueError("用餐计划的结束时间应晚于开始时间。")


def set_plan(db,uid,day,key,value):
    if key not in SLOTS:
        raise ValueError("餐次无效。")
    if value is None:
        db.execute("DELETE FROM planned_meals WHERE user_id=? AND date=? AND slot=?",(uid,day,key))
        return
    validate(key,value)
    if day>date.today().isoformat() and value["status"]=="done":
        raise ValueError("未来的餐食不能提前记为已吃。")
    db.execute("INSERT INTO planned_meals VALUES(?,?,?,?) ON CONFLICT(user_id,date,slot) "
               "DO UPDATE SET data=excluded.data",(uid,day,key,json.dumps(value,sort_keys=True)))


def entries(db,uid,first,last):
    for day,key,data in db.execute("SELECT date,slot,data FROM planned_meals WHERE user_id=? "
                                   "AND date BETWEEN ? AND ? ORDER BY date,slot",(uid,first,last)):
        yield day,key,json.loads(data)


def display(db,uid):
    from .store import FOOD_MAP
    from .diary_sync import digest
    result=[]
    for day,key,p in entries(db,uid,"0001-01-01","9999-12-31"):
        if p["status"]!="planned":
            continue
        result.append({"date":day,"key":key,"name":SLOTS[key],"start":p.get("start"),"token":digest(p),
                       "items":[{**v,"name":FOOD_MAP[v["foodId"]]["name"]} for v in p["items"]],
                       "totals":meal_totals(p["items"],FOOD_MAP)})
    return result


def change(store,db,uid,data):
    from .store import FOOD_MAP,DISH_REFERENCES,day
    from .diary_sync import digest
    if not isinstance(data,dict) or data.get("confirm") is not True:
        raise ValueError("请核对日期、餐次和份量后确认。")
    selected=day(data.get("date"))
    key=data.get("key")
    if not isinstance(key,str) or key not in SLOTS:
        raise ValueError("请选择餐次。")
    previous=db.execute("SELECT data FROM planned_meals WHERE user_id=? AND date=? AND slot=?",
                        (uid,selected,key)).fetchone()
    plan=json.loads(previous[0]) if previous else None
    action=data.get("action")
    if action=="add":
        if plan and plan["status"]=="planned":
            raise ValueError("这餐已有计划。可在饮食页核对或取消后再安排。")
        set_plan(db,uid,selected,key,{"items":data.get("items"),"status":"planned"})
        return {"ok":True}
    if not plan or plan["status"]!="planned" or data.get("token")!=digest(plan):
        raise ValueError("这餐已有变化，请刷新后再核对。")
    if action=="skip":
        set_plan(db,uid,selected,key,{**plan,"status":"skipped"})
        return {"ok":True}
    if action!="eat" or selected>date.today().isoformat():
        raise ValueError("只有已吃过的餐食可以记入摄入。")
    items=data.get("items",plan["items"])
    validate(key,{**plan,"items":items})
    if [v["foodId"] for v in items]!=[v["foodId"] for v in plan["items"]]:
        raise ValueError("菜品发生变化，请重新核对。")
    dishes=[]
    for item in items:
        fid=item["foodId"]
        dish=dict(name=FOOD_MAP[fid]["name"],portionGrams=item["grams"])
        if fid in DISH_REFERENCES:
            dish["referenceDishId"]=fid
        else:
            dish["items"]=[item]
        dishes.append(dish)
    result=store.write(db,uid,"meals","POST",None,dict(date=selected,name=SLOTS[key],dishes=dishes))
    set_plan(db,uid,selected,key,{**plan,"status":"done"})
    return result
